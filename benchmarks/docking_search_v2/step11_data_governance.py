"""Step 11 Stage 1 G4/G6 data-governance helpers (pure stdlib, zero-Torch).

This module is fail-closed by construction:
- only explicit commercial-clean data sources are license-whitelisted;
- Kd and Ki affinity pools may never be pooled, and IC50/EC50/unknown assays
  are rejected;
- surrogate `-e_v040` / docking-energy affinity labels are prohibited;
- MMseqs2 attestation receipts must bind an existing binary's SHA-256 and
  the frozen release `15-6f452`;
- Sealed-R5 Lock-1 vault manifests must be untouched (`LOCK1_UNTOUCHED`),
  with zero docking/model/RMSD executions, matching SHA-256 digests, and
  non-writable locked files.

All claim flags are False. No torch/RDKit import is required; RDKit is not
imported by this module.
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
from pathlib import Path
from typing import Any, Mapping, Sequence

__all__ = [
    "ALLOWED_SOURCE_LICENSES",
    "AFFINITY_TYPES",
    "CLAIM_FLAGS",
    "DEFAULT_MMSEQS_RECEIPT_PATH",
    "EXPECTED_MMSEQS_RELEASE",
    "EXPECTED_MMSEQS_VERSION",
    "EXPECTED_VAULT_LOCK_STATE",
    "REJECTED_SOURCE_LICENSES",
    "REQUIRED_VAULT_RUN_COUNTERS",
    "GovernanceError",
    "detect_vault_tampering",
    "normalize_assay_type",
    "validate_kd_ki_separation",
    "validate_no_surrogate_affinity",
    "validate_source_license",
    "verify_mmseqs2_attestation",
    "verify_sealed_r5_vault_lock1",
]

CLAIM_FLAGS: dict[str, bool] = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

EXPECTED_MMSEQS_RELEASE = "15-6f452"
EXPECTED_MMSEQS_VERSION = "15-6f452"
DEFAULT_MMSEQS_RECEIPT_PATH = Path("/tmp/step11_stage1/mmseqs_ready.json")

EXPECTED_VAULT_LOCK_STATE = "LOCK1_UNTOUCHED"
REQUIRED_VAULT_RUN_COUNTERS = (
    "docking_runs_executed",
    "model_inferences_executed",
    "rmsd_evaluations_executed",
)

ALLOWED_SOURCE_LICENSES: dict[str, dict[str, Any]] = {
    "bindingdb_direct": {
        "canonical_source": "BindingDB_direct",
        "curation_data_source": "BindingDB",
        "license": "CC BY 4.0",
        "commercial_use": True,
        "attribution_required": True,
        "direct_curated_required": True,
        "excluded_rows": ["ChEMBL-imported rows"],
    },
    "bindingdb": {
        "canonical_source": "BindingDB_direct",
        "curation_data_source": "BindingDB",
        "license": "CC BY 4.0",
        "commercial_use": True,
        "attribution_required": True,
        "direct_curated_required": True,
        "excluded_rows": ["ChEMBL-imported rows"],
    },
    "rcsb_pdb": {
        "canonical_source": "RCSB_PDB",
        "license": "CC0 1.0",
        "commercial_use": True,
        "attribution_required": False,
    },
    "rcsb_pdb_cc0": {
        "canonical_source": "RCSB_PDB",
        "license": "CC0 1.0",
        "commercial_use": True,
        "attribution_required": False,
    },
}

REJECTED_SOURCE_LICENSES: dict[str, dict[str, Any]] = {
    "chembl": {
        "license": "CC BY-SA 3.0",
        "error_code": "license_sharealike_or_noncommercial",
        "reason": "share-alike source (ChEMBL CC BY-SA 3.0); excluded from commercial-clean G4 pool",
    },
    "biolip": {
        "license": "NC (BioLiP upstream)",
        "error_code": "license_sharealike_or_noncommercial",
        "reason": "non-commercial restrictions",
    },
    "biolip2": {
        "license": "NC (BioLiP2 / BioLiP NC upstream)",
        "error_code": "license_sharealike_or_noncommercial",
        "reason": "non-commercial restrictions",
    },
    "hiqbind": {
        "license": "BioLiP NC upstream",
        "error_code": "license_sharealike_or_noncommercial",
        "reason": "non-commercial restrictions inherited from BioLiP",
    },
    "pdbbind": {
        "license": "NC (PDBbind v2020)",
        "error_code": "license_sharealike_or_noncommercial",
        "reason": "non-commercial restrictions",
    },
    "pubchem": {
        "license": "rejected/not whitelisted",
        "error_code": "license_not_whitelisted",
        "reason": "not on explicit commercial-clean whitelist",
    },
    "pdsp": {
        "license": "rejected/not whitelisted",
        "error_code": "license_not_whitelisted",
        "reason": "not on explicit commercial-clean whitelist",
    },
    "unknown": {
        "license": "unknown/blank",
        "error_code": "license_not_whitelisted",
        "reason": "blank or unknown license is fail-closed rejected",
    },
}

AFFINITY_TYPES = ("Kd", "Ki")


class GovernanceError(ValueError):
    """Structured fail-closed governance error."""

    def __init__(
        self,
        error_code: str,
        message: str = "",
        *,
        error_codes: Sequence[str] | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        self.error_code = str(error_code)
        self.code = self.error_code
        ordered_codes: list[str] = []
        for code in (self.error_code, *(error_codes or ())):
            text = str(code)
            if text and text not in ordered_codes:
                ordered_codes.append(text)
        self.error_codes = ordered_codes
        self.details = dict(details or {})
        base_message = (
            f"{self.error_code}: {message}" if message else self.error_code
        )
        if len(ordered_codes) > 1:
            base_message = (
                f"{base_message} (error_codes={','.join(ordered_codes)})"
            )
        super().__init__(base_message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error_code": self.error_code,
            "error_codes": list(self.error_codes),
            "message": str(self),
            "details": dict(self.details),
            **CLAIM_FLAGS,
        }


def _fail(
    error_code: str,
    message: str,
    *,
    error_codes: Sequence[str] | None = None,
    details: Mapping[str, Any] | None = None,
) -> None:
    raise GovernanceError(
        error_code,
        message,
        error_codes=error_codes,
        details=details,
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_key(value: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower())
    return text.strip("_")


# ---------------------------------------------------------------------------
# 1. Source license whitelist
# ---------------------------------------------------------------------------


def validate_source_license(source_name: Any) -> dict[str, Any]:
    """Allow only commercial-clean direct sources; fail closed otherwise.

    Allowed: BindingDB direct-curated rows (CC BY 4.0; ChEMBL-imported rows
    excluded) and RCSB PDB / RCSB PDB CC0 structures (CC0 1.0).
    Rejected: ChEMBL (CC BY-SA 3.0), BioLiP/BioLiP2/HiQBind/PDBbind (NC),
    PubChem/PDSP, blank or unknown sources.
    """

    if not isinstance(source_name, str):
        _fail(
            "license_not_whitelisted",
            f"source_name must be a non-empty string, got {type(source_name).__name__}",
            details={"source_name": source_name, "license": None},
        )
    original = source_name
    key = _normalize_key(source_name)
    if not key:
        _fail(
            "license_not_whitelisted",
            "blank source_name is fail-closed rejected",
            details={"source_name": original, "license": None},
        )
    if "chembl" in key:
        rejected = REJECTED_SOURCE_LICENSES["chembl"]
        _fail(
            "license_sharealike_or_noncommercial",
            (
                "ChEMBL / ChEMBL-imported rows are rejected for G4: "
                f"{rejected['license']} ({rejected['reason']})"
            ),
            error_codes=("license_not_whitelisted",),
            details={
                "source_name": original,
                "normalized_key": key,
                "license": rejected["license"],
                "reason": rejected["reason"],
            },
        )
    if key in REJECTED_SOURCE_LICENSES:
        rejected = REJECTED_SOURCE_LICENSES[key]
        error_code = str(rejected["error_code"])
        _fail(
            error_code,
            (
                f"source {original!r} is rejected for G4: "
                f"{rejected['license']} ({rejected['reason']})"
            ),
            error_codes=(
                ("license_not_whitelisted",)
                if error_code != "license_not_whitelisted"
                else ()
            ),
            details={
                "source_name": original,
                "normalized_key": key,
                "license": rejected["license"],
                "reason": rejected["reason"],
            },
        )
    entry = ALLOWED_SOURCE_LICENSES.get(key)
    if entry is None:
        _fail(
            "license_not_whitelisted",
            (
                f"source {original!r} is not on the explicit commercial-clean "
                "whitelist (BindingDB direct CC BY 4.0 / RCSB PDB CC0 1.0)"
            ),
            details={
                "source_name": original,
                "normalized_key": key,
                "license": "unknown",
            },
        )
    result: dict[str, Any] = {
        "ok": True,
        "whitelisted": True,
        "source_name": original,
        "normalized_key": key,
        **entry,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    if entry["canonical_source"] == "BindingDB_direct":
        result["excluded_imported_rows"] = ["ChEMBL"]
        result["curation_rule"] = (
            "Curation/DataSource must be BindingDB direct-curated; "
            "ChEMBL-imported rows are excluded/quarantined"
        )
    return result


# ---------------------------------------------------------------------------
# 2. Kd / Ki separation
# ---------------------------------------------------------------------------


def normalize_assay_type(value: Any) -> str:
    """Normalize affinity assay type to Kd, Ki, IC50, EC50, or unknown."""

    if not isinstance(value, str):
        return "unknown"
    token = re.sub(r"[^a-z0-9]+", "", value.strip().lower())
    if token in {"kd", "dissociationconstant"}:
        return "Kd"
    if token in {"ki", "inhibitionconstant"}:
        return "Ki"
    if token == "ic50":
        return "IC50"
    if token == "ec50":
        return "EC50"
    return "unknown"


_ASSAY_FIELD_KEYS = {
    "assay_type",
    "assay",
    "measurement_type",
    "affinity_type",
    "label_type",
    "metric",
    "type",
}


def _looks_like_assay_key(key: str) -> str | None:
    normalized = re.sub(r"[^a-z0-9]+", "", key.lower())
    mapping = {
        "kd": "Kd",
        "ki": "Ki",
        "ic50": "IC50",
        "ec50": "EC50",
    }
    return mapping.get(normalized)


def _collect_assay_types(
    value: Any,
    *,
    path: str,
    found: list[tuple[str, str]],
    depth: int = 0,
) -> None:
    if depth > 8:
        return
    if isinstance(value, Mapping):
        for raw_key, item in value.items():
            key = str(raw_key)
            key_norm = _normalize_key(key)
            if key_norm in _ASSAY_FIELD_KEYS and isinstance(item, str):
                found.append((normalize_assay_type(item), f"{path}.{key}"))
                continue
            if key_norm == "assay_types" and isinstance(
                item, (list, tuple)
            ):
                for idx, entry in enumerate(item):
                    found.append(
                        (
                            normalize_assay_type(entry),
                            f"{path}.{key}[{idx}]",
                        )
                    )
                continue
            assay_from_key = _looks_like_assay_key(key)
            if assay_from_key is not None and isinstance(
                item, (int, float, list, tuple, Mapping)
            ):
                if isinstance(item, (int, float)) and not isinstance(
                    item, bool
                ):
                    if item <= 0:
                        continue
                elif isinstance(item, (list, tuple, Mapping)) and not item:
                    continue
                found.append((assay_from_key, f"{path}.{key}"))
            if isinstance(item, (Mapping, list, tuple)):
                _collect_assay_types(
                    item,
                    path=f"{path}.{key}",
                    found=found,
                    depth=depth + 1,
                )
    elif isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            _collect_assay_types(
                item,
                path=f"{path}[{idx}]",
                found=found,
                depth=depth + 1,
            )


def validate_kd_ki_separation(records: Any) -> dict[str, Any]:
    """Fail closed if Kd/Ki are pooled or IC50/EC50/unknown appears."""

    datasets: list[tuple[str, Any]] = []
    if isinstance(records, Mapping):
        container: Any = None
        container_key: str | None = None
        for candidate in ("datasets", "aggregates", "groups"):
            value = records.get(candidate)
            if isinstance(value, (list, tuple)):
                container = value
                container_key = candidate
                break
            if isinstance(value, Mapping):
                values = [
                    value[key]
                    for key in value
                    if isinstance(value.get(key), (Mapping, list, tuple))
                ]
                if values:
                    container = values
                    container_key = candidate
                    break
        if container is not None:
            if not container:
                _fail(
                    "kd_ki_separation_empty",
                    f"{container_key} must not be empty",
                )
            for idx, item in enumerate(container):
                datasets.append((f"{container_key}[{idx}]", item))
        else:
            datasets.append(("root", records))
    elif isinstance(records, (list, tuple)):
        if not records:
            _fail(
                "kd_ki_separation_empty",
                "records must not be empty",
            )
        datasets.append(("root", records))
    else:
        _fail(
            "kd_ki_separation_invalid",
            (
                "records must be a mapping or sequence of affinity records, "
                f"got {type(records).__name__}"
            ),
        )

    counts: dict[str, int] = {"Kd": 0, "Ki": 0}
    all_types: set[str] = set()
    for label, dataset in datasets:
        found: list[tuple[str, str]] = []
        _collect_assay_types(dataset, path=label, found=found)
        if not found:
            _fail(
                "assay_type_missing",
                (
                    f"{label}: no assay_type/affinity_type field found; "
                    "fail-closed (requires separated Kd or Ki)"
                ),
                details={"dataset": label},
            )
        prohibited = [
            (assay_type, item_path)
            for assay_type, item_path in found
            if assay_type in {"IC50", "EC50", "unknown"}
        ]
        if prohibited:
            assay_type, item_path = prohibited[0]
            _fail(
                "prohibited_assay_type",
                (
                    f"{label}: prohibited assay type {assay_type!r} at "
                    f"{item_path}; only exact Kd or Ki pools are allowed "
                    "(IC50/EC50/unknown rejected)"
                ),
                error_codes=("prohibited_assay_type_ic50_ec50_unknown",),
                details={
                    "dataset": label,
                    "assay_type": assay_type,
                    "path": item_path,
                    "prohibited_types": sorted(
                        {item[0] for item in prohibited}
                    ),
                },
            )
        types = {assay_type for assay_type, _ in found}
        if "Kd" in types and "Ki" in types:
            _fail(
                "kd_ki_pooled",
                (
                    f"{label}: Kd and Ki are pooled in the same dataset/"
                    "aggregate; Kd and Ki must NEVER be pooled"
                ),
                details={
                    "dataset": label,
                    "assay_types": sorted(types),
                    "paths": [item_path for _, item_path in found],
                },
            )
        unknown_other = types - set(AFFINITY_TYPES)
        if unknown_other:
            _fail(
                "prohibited_assay_type",
                (
                    f"{label}: unsupported assay types "
                    f"{sorted(unknown_other)}; only Kd or Ki allowed"
                ),
                details={"dataset": label, "assay_types": sorted(types)},
            )
        for assay_type in types:
            counts[assay_type] += 1
        all_types.update(types)

    return {
        "ok": True,
        "pooled": False,
        "kd_ki_pooling_prohibited": True,
        "datasets_checked": len(datasets),
        "assay_types": sorted(all_types),
        "counts": counts,
        "records": records,
        **CLAIM_FLAGS,
    }


# ---------------------------------------------------------------------------
# 3. Surrogate affinity ban
# ---------------------------------------------------------------------------


_SURROGATE_EXPLICIT_RE = re.compile(
    r"(?i)(-?e[_\-\s]?v040|v040|docking[_\-\s]?energy|docking[_\-\s]?score|"
    r"surrogate[_\-\s]?(?:affinity|energy|label|score|docking|target))"
)
_SURROGATE_WORD_RE = re.compile(r"(?i)\bsurrogate\b")
_LABEL_CONTEXT_WORDS = (
    "affinity",
    "label",
    "target",
    "source",
    "value",
    "field",
    "energy",
    "score",
    "type",
    "assay",
    "method",
    "kind",
)
_PROHIBITION_WORDS = (
    "prohibit",
    "forbid",
    "ban",
    "disallow",
    "exclude",
    "banned",
    "not_allowed",
    "not allowed",
    "prohibited",
    "forbidden",
    "disabled",
)


def _string_is_prohibition(value: str) -> bool:
    lowered = value.strip().lower()
    return any(word in lowered for word in _PROHIBITION_WORDS)


def _key_is_affinity_label_context(key: str) -> bool:
    lowered = key.lower()
    return any(word in lowered for word in _LABEL_CONTEXT_WORDS)


def validate_no_surrogate_affinity(manifest: Any) -> dict[str, Any]:
    """Fail closed if `-e_v040`, `e_v040`, docking energy, or surrogate
    fields appear as affinity labels in the manifest."""

    checked_leaves = 0
    findings: list[dict[str, Any]] = []

    def _is_prohibition_key(key: str) -> bool:
        lowered = key.lower()
        return any(
            word in lowered
            for word in (
                "ban",
                "prohibit",
                "forbid",
                "disallow",
                "exclude",
                "disabled",
                "policy",
                "note",
                "description",
                "comment",
                "rationale",
            )
        )

    def _scan(value: Any, path: str, depth: int = 0) -> None:
        nonlocal checked_leaves
        if depth > 12:
            return
        if isinstance(value, Mapping):
            for raw_key, item in value.items():
                key = str(raw_key)
                key_lower = key.lower()
                child_path = f"{path}.{key}" if path else key
                prohibition_key = _is_prohibition_key(key_lower)
                mentions_surrogate_key = (
                    "surrogate" in key_lower or "v040" in key_lower
                )
                if isinstance(item, (Mapping, list, tuple)):
                    if mentions_surrogate_key and not prohibition_key:
                        findings.append(
                            {
                                "path": child_path,
                                "token": "surrogate_affinity_field",
                                "value_type": type(item).__name__,
                            }
                        )
                    _scan(item, child_path, depth + 1)
                    continue
                checked_leaves += 1
                key_has_surrogate_token = bool(
                    _SURROGATE_EXPLICIT_RE.search(key_lower)
                ) or (mentions_surrogate_key and not prohibition_key)
                if key_has_surrogate_token and not (
                    isinstance(item, bool) and not item
                ) and item is not None:
                    if isinstance(item, str):
                        lowered_item = item.strip().lower()
                        if prohibition_key and _string_is_prohibition(item):
                            continue
                        if lowered_item in {
                            "",
                            "none",
                            "null",
                            "false",
                            "no",
                            "0",
                        }:
                            continue
                    findings.append(
                        {
                            "path": child_path,
                            "token": "surrogate_affinity_field",
                            "value_type": type(item).__name__,
                        }
                    )
                    continue
                if isinstance(item, bool) and item and (
                    mentions_surrogate_key and not prohibition_key
                ):
                    findings.append(
                        {
                            "path": child_path,
                            "token": "surrogate_field_true",
                        }
                    )
                    continue
                if isinstance(item, str):
                    lowered_value = item.strip().lower()
                    if _string_is_prohibition(item) and prohibition_key:
                        continue
                    if _key_is_affinity_label_context(key) or mentions_surrogate_key:
                        if _SURROGATE_EXPLICIT_RE.search(item) or (
                            _SURROGATE_WORD_RE.search(item)
                            and lowered_value
                            not in {
                                "",
                                "none",
                                "null",
                                "false",
                                "no",
                                "0",
                            }
                        ):
                            findings.append(
                                {
                                    "path": child_path,
                                    "token": _SURROGATE_EXPLICIT_RE.search(
                                        item
                                    ).group(0)
                                    if _SURROGATE_EXPLICIT_RE.search(item)
                                    else "surrogate",
                                    "value": item[:120],
                                }
                            )
                    elif _SURROGATE_EXPLICIT_RE.search(item):
                        if not _string_is_prohibition(item):
                            findings.append(
                                {
                                    "path": child_path,
                                    "token": _SURROGATE_EXPLICIT_RE.search(
                                        item
                                    ).group(0),
                                    "value": item[:120],
                                }
                            )
                continue
        elif isinstance(value, (list, tuple)):
            for idx, item in enumerate(value):
                _scan(item, f"{path}[{idx}]", depth + 1)
            return
        else:
            checked_leaves += 1
            if isinstance(value, str) and _SURROGATE_EXPLICIT_RE.search(
                value
            ):
                findings.append(
                    {
                        "path": path,
                        "token": _SURROGATE_EXPLICIT_RE.search(value).group(0),
                        "value": value[:120],
                    }
                )

    _scan(manifest, "manifest")
    if findings:
        primary = findings[0]
        _fail(
            "surrogate_affinity_prohibited",
            (
                "prohibited surrogate/-e_v040/docking-energy affinity label "
                f"detected at {primary['path']} (token={primary['token']}); "
                "surrogate fallback is PROHIBITED for G4"
            ),
            error_codes=("surrogate_affinity_detected",),
            details={"findings": findings[:20]},
        )
    return {
        "ok": True,
        "surrogate_affinity_detected": False,
        "surrogate_fallback_allowed": False,
        "fallback_to_e_v040_surrogate_prohibited": True,
        "checked_leaves": checked_leaves,
        **CLAIM_FLAGS,
    }


# ---------------------------------------------------------------------------
# 4. MMseqs2 attestation
# ---------------------------------------------------------------------------


def _load_json_file(
    path: Path,
    *,
    missing_code: str,
    invalid_code: str,
    label: str,
) -> Any:
    if not path.is_file():
        _fail(
            missing_code,
            f"{label} missing: {path}",
            details={"path": str(path)},
        )
    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        _fail(
            invalid_code,
            f"{label} unreadable/invalid JSON at {path}: {exc}",
            details={"path": str(path)},
        )


def _walk_mapping_leaves(
    value: Any,
    path: str = "",
    depth: int = 0,
) -> list[tuple[str, str, Any]]:
    """Return (path, normalized_key, value) for scalar mapping leaves."""
    rows: list[tuple[str, str, Any]] = []
    if depth > 8:
        return rows
    if isinstance(value, Mapping):
        for raw_key, item in value.items():
            key = str(raw_key)
            child = f"{path}.{key}" if path else key
            if isinstance(item, Mapping):
                rows.extend(_walk_mapping_leaves(item, child, depth + 1))
            elif isinstance(item, (list, tuple)):
                for idx, entry in enumerate(item):
                    rows.extend(
                        _walk_mapping_leaves(
                            entry, f"{child}[{idx}]", depth + 1
                        )
                    )
            else:
                rows.append((child, _normalize_key(key), item))
    return rows


def _first_receipt_value(
    leaves: Sequence[tuple[str, str, Any]],
    keys: Sequence[str],
) -> tuple[str, Any] | None:
    wanted = {_normalize_key(item) for item in keys}
    for path, key, value in leaves:
        if key in wanted:
            return path, value
    return None


def verify_mmseqs2_attestation(
    receipt_path: str | Path = DEFAULT_MMSEQS_RECEIPT_PATH,
) -> dict[str, Any]:
    """Verify MMseqs2 15-6f452 receipt, binary existence, SHA-256, version."""

    path = Path(receipt_path).expanduser()
    receipt = _load_json_file(
        path,
        missing_code="mmseqs_attestation_missing",
        invalid_code="mmseqs_attestation_corrupted",
        label="MMseqs2 attestation receipt",
    )
    if not isinstance(receipt, Mapping):
        _fail(
            "mmseqs_attestation_schema_invalid",
            "MMseqs2 attestation receipt must be a JSON object",
            details={"path": str(path)},
        )
    leaves = _walk_mapping_leaves(receipt)
    schema_row = _first_receipt_value(
        leaves,
        ("schema", "schema_id", "receipt_schema", "attestation_schema"),
    )
    if schema_row is None:
        # Real w1/w3 Stage-1 handoff receipts may carry structural ready
        # fields (`status: ready`, `release: 15-6f452`) instead of a literal
        # schema key; accept that shape while still failing closed if the
        # structured handoff fields are absent (see the binary/version checks
        # below which remain mandatory).
        status_row = _first_receipt_value(
            leaves, ("status", "ready_status", "attestation_status")
        )
        release_row = _first_receipt_value(
            leaves,
            ("release", "mmseqs_release", "expected_release"),
        )
        status_value = (
            status_row[1].strip().lower()
            if status_row is not None and isinstance(status_row[1], str)
            else None
        )
        release_value = (
            release_row[1].strip()
            if release_row is not None and isinstance(release_row[1], str)
            else None
        )
        if status_value != "ready" or not (
            isinstance(release_value, str)
            and EXPECTED_MMSEQS_VERSION in release_value
        ):
            _fail(
                "mmseqs_attestation_schema_invalid",
                (
                    "MMseqs2 attestation receipt missing schema/schema_id "
                    "and lacks ready handoff fields (status=ready + "
                    f"release containing {EXPECTED_MMSEQS_VERSION!r})"
                ),
                details={
                    "path": str(path),
                    "status": status_value,
                    "release": release_value,
                },
            )
        schema_value = (
            "betelgeuze.step11_stage1_mmseqs_ready/1.0.0 "
            "(implicit handoff status/release fields)"
        )
    else:
        if not isinstance(schema_row[1], str):
            _fail(
                "mmseqs_attestation_schema_invalid",
                "MMseqs2 attestation receipt schema/schema_id must be a string",
                details={"path": str(path)},
            )
        schema_value = str(schema_row[1]).strip()
        schema_lower = schema_value.lower()
        if not (
            "mmseqs" in schema_lower
            and ("ready" in schema_lower or "attestation" in schema_lower)
        ):
            _fail(
                "mmseqs_attestation_schema_invalid",
                f"unexpected MMseqs2 attestation schema: {schema_value!r}",
                details={"path": str(path), "schema": schema_value},
            )

    binary_row = _first_receipt_value(
        leaves,
        (
            "binary_path",
            "mmseqs_binary",
            "mmseqs_path",
            "executable_path",
            "binary",
            "executable",
        ),
    )
    if binary_row is None:
        # Nested {"binary": {"path": ...}} still yields key "path";
        # only accept a nested path when parent context mentions mmseqs/binary.
        for leaf_path, key, value in leaves:
            if key == "path" and isinstance(value, str) and (
                "mmseqs" in leaf_path.lower()
                or "binary" in leaf_path.lower()
                or "mmseqs" in value.lower()
            ):
                binary_row = (leaf_path, value)
                break
    if binary_row is None or not isinstance(binary_row[1], str) or not (
        str(binary_row[1]).strip()
    ):
        _fail(
            "mmseqs_binary_missing",
            "MMseqs2 attestation receipt missing binary path",
            details={"path": str(path)},
        )
    binary_path = Path(str(binary_row[1])).expanduser()
    if not binary_path.is_file():
        _fail(
            "mmseqs_binary_missing",
            f"MMseqs2 binary does not exist: {binary_path}",
            details={
                "path": str(path),
                "binary_path": str(binary_path),
            },
        )

    sha_row = _first_receipt_value(
        leaves,
        (
            "binary_sha256",
            "mmseqs_sha256",
            "mmseqs_binary_sha256",
            "binary_sha",
            "executable_sha256",
            "binary_hash",
            "sha256",
        ),
    )
    if sha_row is None or not isinstance(sha_row[1], str):
        _fail(
            "mmseqs_attestation_schema_invalid",
            "MMseqs2 attestation receipt missing binary SHA-256",
            details={"path": str(path), "binary_path": str(binary_path)},
        )
    recorded_sha = str(sha_row[1]).strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", recorded_sha):
        _fail(
            "mmseqs_attestation_schema_invalid",
            f"recorded MMseqs2 binary SHA-256 is invalid: {sha_row[1]!r}",
            details={"path": str(path), "recorded_sha256": str(sha_row[1])},
        )
    actual_sha = _sha256_file(binary_path)
    if actual_sha != recorded_sha:
        _fail(
            "mmseqs_binary_sha256_mismatch",
            (
                "MMseqs2 binary SHA-256 mismatch: "
                f"recorded={recorded_sha} actual={actual_sha}"
            ),
            details={
                "path": str(path),
                "binary_path": str(binary_path),
                "recorded_sha256": recorded_sha,
                "actual_sha256": actual_sha,
            },
        )

    version_rows = [
        (item_path, value)
        for item_path, key, value in leaves
        if key
        in {
            "version",
            "mmseqs_version",
            "mmseqs2_version",
            "release",
            "mmseqs_release",
            "tool_version",
        }
        and isinstance(value, str)
    ]
    matched_version: tuple[str, str] | None = None
    for item_path, value in version_rows:
        if EXPECTED_MMSEQS_VERSION in str(value):
            matched_version = (item_path, str(value))
            break
    if matched_version is None:
        recorded_versions = [value for _path, value in version_rows]
        _fail(
            "mmseqs_version_mismatch",
            (
                f"MMseqs2 version must contain/equal "
                f"{EXPECTED_MMSEQS_VERSION!r}; got {recorded_versions!r}"
            ),
            details={
                "path": str(path),
                "expected_version": EXPECTED_MMSEQS_VERSION,
                "recorded_versions": recorded_versions,
            },
        )
    return {
        "ok": True,
        "schema": schema_value,
        "receipt_path": str(path),
        "binary_path": str(binary_path),
        "binary_exists": True,
        "binary_sha256": actual_sha,
        "recorded_binary_sha256": recorded_sha,
        "version": matched_version[1],
        "expected_version": EXPECTED_MMSEQS_VERSION,
        "expected_release": EXPECTED_MMSEQS_RELEASE,
        **CLAIM_FLAGS,
    }


# ---------------------------------------------------------------------------
# 5. Sealed-R5 Lock-1 vault verification / tamper detection
# ---------------------------------------------------------------------------


def _extract_first_nested(
    data: Any,
    keys: Sequence[str],
    *,
    depth: int = 0,
) -> tuple[str, Any] | None:
    if depth > 6:
        return None
    wanted = {_normalize_key(item) for item in keys}
    if isinstance(data, Mapping):
        for raw_key, value in data.items():
            key = _normalize_key(raw_key)
            if key in wanted:
                return str(raw_key), value
        for raw_key, value in data.items():
            if isinstance(value, Mapping):
                found = _extract_first_nested(
                    value, keys, depth=depth + 1
                )
                if found is not None:
                    return f"{raw_key}.{found[0]}", found[1]
    return None


def _parse_vault_manifest_entries(
    manifest: Mapping[str, Any],
    vault_dir: Path,
) -> list[dict[str, Any]]:
    files_field = None
    files_path = ""
    for candidate in (
        "files",
        "locked_files",
        "vault_files",
        "entries",
        "artifacts",
    ):
        row = _extract_first_nested(manifest, (candidate,))
        if row is not None:
            files_field = row[1]
            files_path = row[0]
            break
    if files_field is None:
        _fail(
            "vault_manifest_invalid",
            "Sealed-R5 Lock-1 manifest missing files/locked_files list",
        )
    entries: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    def _add_entry(path_value: Any, sha_value: Any, meta: Any) -> None:
        if not isinstance(path_value, str) or not path_value.strip():
            _fail(
                "vault_manifest_invalid",
                "vault manifest entry missing non-empty file path",
                details={"files_path": files_path},
            )
        raw_path = Path(path_value)
        if raw_path.is_absolute():
            try:
                relative = raw_path.resolve().relative_to(
                    vault_dir.resolve()
                )
            except ValueError:
                _fail(
                    "vault_manifest_invalid",
                    (
                        "vault manifest entry path escapes vault_dir: "
                        f"{path_value!r}"
                    ),
                    details={"path": path_value},
                )
                raise
            relative_text = relative.as_posix()
        else:
            if ".." in raw_path.parts:
                _fail(
                    "vault_manifest_invalid",
                    f"vault manifest entry contains '..': {path_value!r}",
                    details={"path": path_value},
                )
            relative_text = raw_path.as_posix()
        if not relative_text or relative_text in seen_paths:
            _fail(
                "vault_manifest_invalid",
                f"duplicate or empty vault manifest path: {relative_text!r}",
                details={"path": relative_text},
            )
        seen_paths.add(relative_text)
        if not isinstance(sha_value, str) or not re.fullmatch(
            r"[0-9a-fA-F]{64}", sha_value.strip()
        ):
            _fail(
                "vault_manifest_invalid",
                (
                    "vault manifest entry missing valid SHA-256 for "
                    f"{relative_text!r}"
                ),
                details={"path": relative_text, "sha256": sha_value},
            )
        entry: dict[str, Any] = {
            "path": relative_text,
            "sha256": sha_value.strip().lower(),
            "source_meta": meta,
        }
        if isinstance(meta, Mapping):
            for key in ("mode", "permissions", "expected_mode"):
                if key in meta:
                    entry["declared_mode"] = meta[key]
        entries.append(entry)

    if isinstance(files_field, Mapping):
        for name, meta in files_field.items():
            if isinstance(meta, str):
                _add_entry(name, meta, meta)
            elif isinstance(meta, Mapping):
                path_value = (
                    meta.get("path")
                    or meta.get("filename")
                    or meta.get("relative_path")
                    or meta.get("name")
                    or meta.get("file")
                    or name
                )
                sha_value = (
                    meta.get("sha256")
                    or meta.get("sha256_hex")
                    or meta.get("sha")
                    or meta.get("hash")
                    or meta.get("digest")
                )
                _add_entry(path_value, sha_value, meta)
            else:
                _fail(
                    "vault_manifest_invalid",
                    f"unsupported vault file entry for {name!r}",
                    details={"name": str(name)},
                )
    elif isinstance(files_field, (list, tuple)):
        for idx, item in enumerate(files_field):
            if not isinstance(item, Mapping):
                _fail(
                    "vault_manifest_invalid",
                    f"vault manifest files[{idx}] must be a mapping",
                    details={"index": idx},
                )
            path_value = (
                item.get("path")
                or item.get("filename")
                or item.get("relative_path")
                or item.get("name")
                or item.get("file")
            )
            sha_value = (
                item.get("sha256")
                or item.get("sha256_hex")
                or item.get("sha")
                or item.get("hash")
                or item.get("digest")
            )
            _add_entry(path_value, sha_value, item)
    else:
        _fail(
            "vault_manifest_invalid",
            "vault manifest files must be a mapping or list",
        )
    if not entries:
        _fail(
            "vault_manifest_invalid",
            "vault manifest files list must not be empty",
        )
    return entries


def _vault_manifest_state(manifest: Mapping[str, Any]) -> dict[str, Any]:
    state_row = _extract_first_nested(
        manifest,
        (
            "lock_state",
            "lock1_state",
            "lock_1_state",
            "vault_lock_state",
            "lock_state_name",
            "lock_name",
            "lock_status",
        ),
    )
    if state_row is None and isinstance(manifest.get("lock"), str):
        state_row = ("lock", manifest.get("lock"))
    if state_row is None:
        # Support nested {"lock": {"state": "LOCK1_UNTOUCHED"}} shapes.
        def _find_lock_state(value: Any, path: str = "", depth: int = 0) -> tuple[str, Any] | None:
            if depth > 5 or not isinstance(value, Mapping):
                return None
            for raw_key, item in value.items():
                key = _normalize_key(raw_key)
                if key in {"state", "status"} and isinstance(
                    item, str
                ) and (
                    "lock" in path
                    or "vault" in path
                    or item.startswith("LOCK")
                ):
                    return f"{path}.{raw_key}" if path else str(raw_key), item
                if isinstance(item, Mapping):
                    found = _find_lock_state(
                        item,
                        f"{path}.{raw_key}" if path else str(raw_key),
                        depth + 1,
                    )
                    if found is not None:
                        return found
            return None

        state_row = _find_lock_state(manifest)
    if state_row is None:
        _fail(
            "vault_lock_state_missing",
            "Sealed-R5 Lock-1 manifest missing lock_state",
        )
    state_value = state_row[1]
    if state_value != EXPECTED_VAULT_LOCK_STATE:
        _fail(
            "vault_lock_state_invalid",
            (
                f"lock_state must be {EXPECTED_VAULT_LOCK_STATE!r}, "
                f"got {state_value!r} at {state_row[0]}"
            ),
            details={
                "path": state_row[0],
                "lock_state": state_value,
                "expected": EXPECTED_VAULT_LOCK_STATE,
            },
        )
    runs: dict[str, int] = {}
    for counter in REQUIRED_VAULT_RUN_COUNTERS:
        row = _extract_first_nested(manifest, (counter,))
        if row is None:
            _fail(
                "vault_run_counter_missing",
                f"Sealed-R5 Lock-1 manifest missing {counter}",
                details={"counter": counter},
            )
        value = row[1]
        if isinstance(value, bool) or not isinstance(value, int):
            _fail(
                "vault_run_counter_invalid",
                f"{counter} must be an integer, got {value!r}",
                details={"counter": counter, "value": value},
            )
        if value != 0:
            _fail(
                "vault_runs_nonzero",
                (
                    f"Sealed-R5 Lock-1 {counter} must be 0, got {value}; "
                    "LOCK1_UNTOUCHED violated"
                ),
                details={"counter": counter, "value": value},
            )
        runs[counter] = value
    return {
        "lock_state": state_value,
        "lock_state_path": state_row[0],
        "runs": runs,
    }


def detect_vault_tampering(
    manifest_path: str | Path,
    vault_dir: str | Path,
) -> dict[str, Any]:
    """Detect Sealed-R5 vault tampering; return structured findings.

    Detects tampered bytes (SHA-256 mismatch), writable files (mode & 0o222),
    extra files, missing files, symlinks, and unreadable/invalid manifests.
    """

    manifest_file = Path(manifest_path).expanduser()
    vault_root = Path(vault_dir).expanduser()
    findings: list[dict[str, Any]] = []
    manifest_obj: Any = None
    manifest_entries: list[dict[str, Any]] = []
    manifest_error: GovernanceError | None = None
    if not vault_root.is_dir():
        findings.append(
            {
                "code": "vault_dir_missing",
                "kind": "vault_dir_missing",
                "path": str(vault_root),
            }
        )
    try:
        manifest_obj = _load_json_file(
            manifest_file,
            missing_code="vault_manifest_missing",
            invalid_code="vault_manifest_invalid",
            label="Sealed-R5 Lock-1 manifest",
        )
        if not isinstance(manifest_obj, Mapping):
            _fail(
                "vault_manifest_invalid",
                "Sealed-R5 Lock-1 manifest must be a JSON object",
            )
        manifest_entries = _parse_vault_manifest_entries(
            manifest_obj, vault_root
        )
    except GovernanceError as exc:
        manifest_error = exc
        findings.append(
            {
                "code": exc.error_code,
                "kind": "manifest_invalid",
                "path": str(manifest_file),
                "error_codes": list(exc.error_codes),
                "message": str(exc),
            }
        )
    if isinstance(manifest_obj, Mapping):
        try:
            _vault_manifest_state(manifest_obj)
        except GovernanceError as exc:
            findings.append(
                {
                    "code": exc.error_code,
                    "kind": "manifest_state_invalid",
                    "path": str(manifest_file),
                    "error_codes": list(exc.error_codes),
                    "message": str(exc),
                }
            )
    ignored_manifest = manifest_file.resolve()
    listed_paths: set[str] = set()
    for entry in manifest_entries:
        relative = str(entry["path"])
        listed_paths.add(relative)
        target = vault_root / relative
        if not target.exists():
            findings.append(
                {
                    "code": "missing_file",
                    "kind": "missing_file",
                    "path": relative,
                    "expected_sha256": entry["sha256"],
                }
            )
            continue
        if target.is_symlink():
            findings.append(
                {
                    "code": "symlink_file",
                    "kind": "symlink_file",
                    "path": relative,
                }
            )
            continue
        if not target.is_file():
            findings.append(
                {
                    "code": "not_regular_file",
                    "kind": "not_regular_file",
                    "path": relative,
                }
            )
            continue
        mode = stat.S_IMODE(target.stat().st_mode)
        if mode & 0o222:
            findings.append(
                {
                    "code": "writable_file",
                    "kind": "writable_file",
                    "path": relative,
                    "mode": oct(mode),
                }
            )
        actual_sha = _sha256_file(target)
        if actual_sha != entry["sha256"]:
            findings.append(
                {
                    "code": "tampered_byte",
                    "kind": "tampered_byte",
                    "path": relative,
                    "expected_sha256": entry["sha256"],
                    "actual_sha256": actual_sha,
                }
            )
    if vault_root.is_dir() and manifest_error is None:
        actual_files: list[Path] = []
        for candidate in sorted(vault_root.rglob("*")):
            if not candidate.is_file() and not candidate.is_symlink():
                continue
            if candidate.resolve() == ignored_manifest:
                continue
            actual_files.append(candidate)
        for candidate in actual_files:
            relative = candidate.relative_to(vault_root).as_posix()
            if relative not in listed_paths:
                findings.append(
                    {
                        "code": "extra_file",
                        "kind": "extra_file",
                        "path": relative,
                    }
                )
    tampered = bool(findings)
    error_codes = sorted({str(item["code"]) for item in findings})
    return {
        "ok": not tampered,
        "tampered": tampered,
        "status": "TAMPERED" if tampered else "CLEAN",
        "fail_closed": True,
        "finding_count": len(findings),
        "findings": findings,
        "issues": list(findings),
        "error_codes": error_codes,
        "manifest_path": str(manifest_file),
        "vault_dir": str(vault_root),
        "manifest_file_count": len(manifest_entries),
        **CLAIM_FLAGS,
    }


def verify_sealed_r5_vault_lock1(
    manifest_path: str | Path,
    vault_dir: str | Path,
) -> dict[str, Any]:
    """Verify Sealed-R5 Lock-1 manifest/state/files/read-only permissions."""

    manifest_file = Path(manifest_path).expanduser()
    vault_root = Path(vault_dir).expanduser()
    manifest = _load_json_file(
        manifest_file,
        missing_code="vault_manifest_missing",
        invalid_code="vault_manifest_invalid",
        label="Sealed-R5 Lock-1 manifest",
    )
    if not isinstance(manifest, Mapping):
        _fail(
            "vault_manifest_invalid",
            "Sealed-R5 Lock-1 manifest must be a JSON object",
        )
    state = _vault_manifest_state(manifest)
    entries = _parse_vault_manifest_entries(manifest, vault_root)
    if not vault_root.is_dir():
        _fail(
            "vault_dir_missing",
            f"Sealed-R5 vault directory missing: {vault_root}",
            details={"vault_dir": str(vault_root)},
        )
    findings = detect_vault_tampering(manifest_file, vault_root)
    file_findings = [
        item
        for item in findings.get("findings", [])
        if item.get("kind")
        not in {"manifest_invalid", "manifest_state_invalid"}
    ]
    if file_findings:
        first = file_findings[0]
        _fail(
            str(first.get("code") or "vault_tampering_detected"),
            (
                "Sealed-R5 vault tampering/mismatch detected: "
                + ", ".join(
                    f"{item.get('code')}@{item.get('path')}"
                    for item in file_findings[:10]
                )
            ),
            error_codes=tuple(
                sorted(
                    {
                        str(item.get("code"))
                        for item in file_findings
                        if item.get("code")
                    }
                )
            ),
            details={"findings": file_findings[:50]},
        )
    if findings.get("tampered"):
        _fail(
            "vault_tampering_detected",
            "Sealed-R5 vault detection reported tampering",
            error_codes=tuple(findings.get("error_codes", ())),
            details={"findings": findings.get("findings", [])[:50]},
        )
    return {
        "ok": True,
        "lock_state": state["lock_state"],
        "runs": dict(state["runs"]),
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
        "manifest_path": str(manifest_file),
        "manifest_sha256": _sha256_file(manifest_file),
        "vault_dir": str(vault_root),
        "files_checked": len(entries),
        "all_files_exist": True,
        "all_files_read_only": True,
        "all_sha256_match": True,
        "all_files_read_only_mode_mask": "mode & 0o222 == 0",
        **CLAIM_FLAGS,
    }
