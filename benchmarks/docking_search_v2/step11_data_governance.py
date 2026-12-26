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
import math
import re
import stat
from itertools import combinations
from pathlib import Path
from typing import Any, Mapping, Sequence

try:
    from . import step11_sequence_alignment_core as _core
except ImportError:  # pragma: no cover - package vs sys.path import modes
    try:
        import step11_sequence_alignment_core as _core
    except ImportError:
        import importlib.util

        _core_path = Path(__file__).resolve().with_name(
            "step11_sequence_alignment_core.py"
        )
        _spec = importlib.util.spec_from_file_location(
            "step11_sequence_alignment_core", _core_path
        )
        if _spec is None or _spec.loader is None:  # pragma: no cover
            raise
        _core = importlib.util.module_from_spec(_spec)
        import sys as _sys

        _sys.modules.setdefault("step11_sequence_alignment_core", _core)
        _spec.loader.exec_module(_core)

__all__ = [
    "ALLOWED_SOURCE_LICENSES",
    "AFFINITY_TYPES",
    "CLAIM_FLAGS",
    "DEFAULT_MMSEQS_RECEIPT_PATH",
    "EXPECTED_MMSEQS_RELEASE",
    "EXPECTED_MMSEQS_VERSION",
    "EXPECTED_VAULT_LOCK_STATE",
    "G4_ALLOWED_ASSAY_KEYS",
    "G4_OFFICIAL_MIN_EVAL_N",
    "G6_ALLOWED_EVIDENCE_STATUSES",
    "REJECTED_SOURCE_LICENSES",
    "REQUIRED_VAULT_RUN_COUNTERS",
    "GovernanceError",
    "detect_vault_tampering",
    "diagnose_g4_gate_sensitivity",
    "evaluate_g4_promotion_gate",
    "evaluate_g6_evidence_integrity",
    "normalize_assay_type",
    "validate_kd_ki_separation",
    "validate_no_surrogate_affinity",
    "validate_source_license",
    "verify_unified_split_independence",
    "verify_mmseqs2_attestation",
    "verify_sealed_r5_vault_lock1",
]

G4_ALLOWED_ASSAY_KEYS: frozenset[str] = frozenset({"Kd", "Ki"})
G4_OFFICIAL_MIN_EVAL_N: int = 200
G6_ALLOWED_EVIDENCE_STATUSES: frozenset[str] = frozenset({"SEALED", "BLOCKED"})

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
        if vault_root.is_symlink():
            findings.append(
                {
                    "code": "symlink_directory",
                    "kind": "symlink_directory",
                    "path": ".",
                }
            )
        else:
            root_mode = stat.S_IMODE(vault_root.stat().st_mode)
            if root_mode & 0o222:
                findings.append(
                    {
                        "code": "writable_directory",
                        "kind": "writable_directory",
                        "path": ".",
                        "mode": oct(root_mode),
                    }
                )
        actual_files: list[Path] = []
        for candidate in sorted(vault_root.rglob("*")):
            if candidate.is_dir() and not candidate.is_symlink():
                dir_mode = stat.S_IMODE(candidate.stat().st_mode)
                if dir_mode & 0o222:
                    findings.append(
                        {
                            "code": "writable_directory",
                            "kind": "writable_directory",
                            "path": candidate.relative_to(vault_root).as_posix(),
                            "mode": oct(dir_mode),
                        }
                    )
                continue
            if not candidate.is_file() and not candidate.is_symlink():
                continue
            if candidate.resolve() == ignored_manifest:
                rel_manifest = candidate.relative_to(vault_root).as_posix()
                if candidate.is_symlink():
                    findings.append(
                        {
                            "code": "symlink_file",
                            "kind": "symlink_file",
                            "path": rel_manifest,
                        }
                    )
                elif not candidate.is_file():
                    findings.append(
                        {
                            "code": "not_regular_file",
                            "kind": "not_regular_file",
                            "path": rel_manifest,
                        }
                    )
                else:
                    manifest_mode = stat.S_IMODE(candidate.stat().st_mode)
                    if manifest_mode & 0o222:
                        findings.append(
                            {
                                "code": "writable_file",
                                "kind": "writable_file",
                                "path": rel_manifest,
                                "mode": oct(manifest_mode),
                            }
                        )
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
        "all_dirs_read_only": True,
        "all_sha256_match": True,
        "all_files_read_only_mode_mask": "mode & 0o222 == 0",
        **CLAIM_FLAGS,
    }


# ---------------------------------------------------------------------------
# 6. Step 11 Stage 1.1 frozen governance functions (contract v1.0.0)
# ---------------------------------------------------------------------------

_SPLIT_INDEX = {name: idx for idx, name in enumerate(_core.SPLIT_NAMES)}

_UNIFIED_SPLIT_COUNT_KEYS = (
    "records_checked",
    "unique_groups_checked",
    "splits_present",
    "split_pairs_checked",
    "pdb_id_overlap",
    "ligand_exact_inchikey_overlap",
    "ligand_exact_canonical_smiles_overlap",
    "ligand_ecfp4_tanimoto_overlap",
    "sequence_component_overlap",
    "binding_site_overlap",
    "group_id_split_conflict",
    "duplicate_group_id",
    "empty_records_prohibited",
    "expected_group_id_mismatch",
    "record_schema_violation",
    "unresolved_edge_violation",
    "records_without_canonical_smiles",
    "violations_total",
)


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _safe_mapping_get(mapping: Any, key: str, default: Any = None) -> Any:
    if not isinstance(mapping, Mapping):
        return default
    try:
        return mapping.get(key, default)
    except Exception:  # pragma: no cover - hostile Mapping implementation
        return default


def _split_sort_key(split: Any) -> int:
    return _SPLIT_INDEX.get(split, len(_core.SPLIT_NAMES))


def _ordered_split_pair(split_a: str, split_b: str) -> tuple[str, str]:
    if _SPLIT_INDEX[split_a] <= _SPLIT_INDEX[split_b]:
        return split_a, split_b
    return split_b, split_a


def _make_violation(
    violation_type: str,
    split_a: Any,
    split_b: Any,
    details: Mapping[str, Any],
) -> dict[str, Any]:
    if (
        isinstance(split_a, str)
        and isinstance(split_b, str)
        and split_a in _SPLIT_INDEX
        and split_b in _SPLIT_INDEX
    ):
        split_a, split_b = _ordered_split_pair(split_a, split_b)
    return {
        "type": violation_type,
        "split_a": split_a,
        "split_b": split_b,
        "details": dict(details),
    }


def _violation_sort_key(violation: Mapping[str, Any]) -> tuple[Any, ...]:
    details = violation.get("details", {})
    try:
        details_text = json.dumps(
            details, sort_keys=True, ensure_ascii=False, default=str
        )
    except (TypeError, ValueError):  # pragma: no cover - defensive
        details_text = repr(details)
    return (
        _split_sort_key(violation.get("split_a")),
        _split_sort_key(violation.get("split_b")),
        str(violation.get("type", "")),
        details_text,
    )


def _display_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _record_context(
    groups: Mapping[str, Mapping[str, Any]],
    group_ids: Sequence[str],
    *,
    split_groups: Mapping[str, Any] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    ordered_group_ids = sorted({str(gid) for gid in group_ids})
    by_split: dict[str, set[str]] = {}
    if split_groups is None:
        for gid in ordered_group_ids:
            info = groups.get(gid)
            if info is None:
                continue
            for split in info.get("splits", ()):
                by_split.setdefault(str(split), set()).add(gid)
    else:
        for split, gids in split_groups.items():
            for gid in gids:
                if str(gid) in groups:
                    by_split.setdefault(str(split), set()).add(str(gid))
    details: dict[str, Any] = {
        "group_ids": ordered_group_ids,
        "group_ids_by_split": {
            split: sorted(by_split[split])
            for split in sorted(by_split, key=_split_sort_key)
        },
        "tiers": sorted(
            {
                str(tier)
                for gid in ordered_group_ids
                for tier in groups.get(gid, {}).get("tiers", ())
            }
        ),
        "assay_types": sorted(
            {
                str(assay)
                for gid in ordered_group_ids
                for assay in groups.get(gid, {}).get("assays", ())
            }
        ),
    }
    if extra:
        details.update(extra)
    return details


def _parse_untyped_edge(
    edge: Any,
    *,
    edge_kind: str,
    edge_index: int,
) -> tuple[str | None, str | None, str | None]:
    source: Any = None
    target: Any = None
    if isinstance(edge, Mapping):
        if "source" in edge:
            source = edge.get("source")
        elif "a" in edge:
            source = edge.get("a")
        elif "node_a" in edge:
            source = edge.get("node_a")
        if "target" in edge:
            target = edge.get("target")
        elif "b" in edge:
            target = edge.get("b")
        elif "node_b" in edge:
            target = edge.get("node_b")
        if source is None or target is None:
            return (
                _display_value(source),
                _display_value(target),
                f"{edge_kind}_edge_missing_source_or_target",
            )
    elif isinstance(edge, (list, tuple)):
        if len(edge) != 2:
            return (
                None,
                None,
                f"{edge_kind}_edge_must_be_pair_or_mapping",
            )
        source, target = edge[0], edge[1]
    else:
        return (
            None,
            None,
            f"{edge_kind}_edge_must_be_pair_or_mapping",
        )
    if (
        not isinstance(source, str)
        or not source.strip()
        or not isinstance(target, str)
        or not target.strip()
    ):
        return (
            _display_value(source),
            _display_value(target),
            f"{edge_kind}_edge_invalid_endpoint_type",
        )
    return source.strip(), target.strip(), None


def _parse_tanimoto_edge(
    edge: Any,
    *,
    edge_index: int,
) -> tuple[Any, Any, float | None, str | None]:
    source: Any = None
    target: Any = None
    raw_tanimoto: Any = None
    has_tanimoto = False
    if isinstance(edge, Mapping):
        source = edge.get("source", edge.get("a"))
        target = edge.get("target", edge.get("b"))
        if "tanimoto" in edge:
            has_tanimoto = True
            raw_tanimoto = edge.get("tanimoto")
        reason = "ligand_tanimoto_edge_missing_tanimoto"
    elif isinstance(edge, (list, tuple)):
        if len(edge) != 3:
            return (
                None,
                None,
                None,
                "ligand_tanimoto_edge_must_be_triple_or_mapping",
            )
        source, target, raw_tanimoto = edge[0], edge[1], edge[2]
        has_tanimoto = True
        reason = "ligand_tanimoto_edge_invalid_tanimoto"
    else:
        return (
            None,
            None,
            None,
            "ligand_tanimoto_edge_must_be_triple_or_mapping",
        )
    if source is None or target is None:
        return (
            _display_value(source),
            _display_value(target),
            None,
            "ligand_tanimoto_edge_missing_source_or_target",
        )
    if (
        not isinstance(source, str)
        or not source.strip()
        or not isinstance(target, str)
        or not target.strip()
    ):
        return (
            _display_value(source),
            _display_value(target),
            None,
            "ligand_tanimoto_edge_invalid_endpoint_type",
        )
    if not has_tanimoto:
        return (
            source.strip(),
            target.strip(),
            None,
            reason,
        )
    if isinstance(raw_tanimoto, bool) or not isinstance(
        raw_tanimoto, (int, float)
    ):
        return (
            source.strip(),
            target.strip(),
            None,
            "ligand_tanimoto_edge_invalid_tanimoto",
        )
    value = float(raw_tanimoto)
    if not math.isfinite(value) or value < 0.0 or value > 1.0:
        return (
            source.strip(),
            target.strip(),
            None,
            "ligand_tanimoto_edge_invalid_tanimoto",
        )
    return source.strip(), target.strip(), value, None


def _coerce_edge_sequence(raw_edges: Any) -> list[Any] | None:
    if raw_edges is None or isinstance(raw_edges, (str, bytes, Mapping)):
        return None
    try:
        return list(raw_edges)
    except TypeError:
        return None


def verify_unified_split_independence(
    records: Any,
    *,
    sequence_edges: Any,
    site_edges: Any,
    ligand_tanimoto_edges: Any,
    min_tanimoto: Any = _core.MORGAN_TANIMOTO_MIN,
    expected_group_ids: Any = None,
) -> dict[str, Any]:
    """Verify global split independence and dataset integrity over every split pair.

    Enforces:
    - non-empty records (empty dataset promotion prohibited),
    - exact 1-to-1 correspondence between rows and unique group_ids (duplicates
      within or across splits fail closed),
    - optional exact match against ``expected_group_ids`` (missing or extra
      group_ids fail closed),
    - zero PDB ID, exact InChIKey, exact canonical SMILES, ECFP4 Tanimoto,
      sequence-component, and binding-site overlaps across every split pair,
    - unique-group count recomputation for splits and Tier-A independent_eval.
    """

    if isinstance(min_tanimoto, bool) or not isinstance(
        min_tanimoto, (int, float)
    ):
        raise GovernanceError(
            "invalid_min_tanimoto",
            f"min_tanimoto must be a finite number in [0, 1], got {min_tanimoto!r}",
        )
    min_tanimoto_value = float(min_tanimoto)
    if (
        not math.isfinite(min_tanimoto_value)
        or min_tanimoto_value < 0.0
        or min_tanimoto_value > 1.0
    ):
        raise GovernanceError(
            "invalid_min_tanimoto",
            f"min_tanimoto must be a finite number in [0, 1], got {min_tanimoto!r}",
        )

    violations: list[dict[str, Any]] = []

    raw_records: list[Any] | None
    if (
        records is None
        or isinstance(records, (str, bytes, Mapping))
    ):
        raw_records = None
    else:
        try:
            raw_records = list(records)
        except TypeError:
            raw_records = None

    if raw_records is None:
        violations.append(
            _make_violation(
                "record_schema_violation",
                None,
                None,
                {
                    "record_index": None,
                    "group_id": None,
                    "split": None,
                    "invalid_fields": ["records"],
                    "field_errors": {
                        "records": "records must be a sequence of mappings"
                    },
                    "group_ids": [],
                    "group_ids_by_split": {},
                    "tiers": [],
                    "assay_types": [],
                },
            )
        )
        raw_records = []

    records_checked = len(raw_records)
    if records_checked == 0 and not violations:
        violations.append(
            _make_violation(
                "empty_records_prohibited",
                None,
                None,
                {
                    "reason": "empty_records_dataset_cannot_pass",
                    "records_checked": 0,
                    "group_ids": [],
                    "group_ids_by_split": {},
                    "tiers": [],
                    "assay_types": [],
                },
            )
        )
    records_without_canonical_smiles = 0
    groups: dict[str, dict[str, Any]] = {}
    group_occurrence_indices: dict[str, list[int]] = {}
    pdb_map: dict[str, dict[str, set[str]]] = {}
    ik_map: dict[str, dict[str, set[str]]] = {}
    smiles_map: dict[str, dict[str, set[str]]] = {}
    valid_splits_seen: set[str] = set()

    def _ensure_group(group_id: str) -> dict[str, Any]:
        info = groups.get(group_id)
        if info is None:
            info = {
                "splits": set(),
                "pdbs": set(),
                "iks": set(),
                "smiles": set(),
                "seq_hashes": set(),
                "site_hashes": set(),
                "tiers": set(),
                "assays": set(),
            }
            groups[group_id] = info
        return info

    for record_index, record in enumerate(raw_records):
        if not isinstance(record, Mapping):
            records_without_canonical_smiles += 1
            violations.append(
                _make_violation(
                    "record_schema_violation",
                    None,
                    None,
                    {
                        "record_index": record_index,
                        "group_id": None,
                        "split": None,
                        "invalid_fields": ["record"],
                        "field_errors": {
                            "record": (
                                "record must be a mapping, got "
                                f"{type(record).__name__}"
                            )
                        },
                        "group_ids": [],
                        "group_ids_by_split": {},
                        "tiers": [],
                        "assay_types": [],
                    },
                )
            )
            continue

        field_errors: dict[str, str] = {}

        raw_group_id = record.get("group_id")
        if isinstance(raw_group_id, str) and raw_group_id.strip():
            group_id: str | None = raw_group_id.strip()
        else:
            group_id = None
            field_errors["group_id"] = "group_id must be a non-empty string"

        raw_split = record.get("split")
        if isinstance(raw_split, str) and raw_split in _SPLIT_INDEX:
            split: str | None = raw_split
            valid_splits_seen.add(raw_split)
        else:
            split = None
            field_errors["split"] = (
                "split must be one of " + ", ".join(_core.SPLIT_NAMES)
            )

        raw_pdbs = record.get("verified_pdb_ids")
        pdbs: list[str] | None = None
        if not isinstance(raw_pdbs, list) or any(
            not isinstance(item, str) or not item.strip()
            for item in raw_pdbs
        ):
            field_errors["verified_pdb_ids"] = (
                "verified_pdb_ids must be a list of non-empty strings"
            )
        else:
            pdbs = [item.strip().lower() for item in raw_pdbs]

        raw_ik = record.get("ligand_inchikey")
        if isinstance(raw_ik, str) and raw_ik.strip():
            ligand_inchikey: str | None = raw_ik.strip()
        else:
            ligand_inchikey = None
            field_errors["ligand_inchikey"] = (
                "ligand_inchikey must be a non-empty string"
            )

        seq_hashes: list[str] | None = None
        raw_seq_hashes = record.get("target_sequence_hashes")
        seq_error: str | None = None
        if raw_seq_hashes is not None:
            if not isinstance(raw_seq_hashes, list):
                seq_error = (
                    "target_sequence_hashes must be a list of non-empty strings"
                )
            elif any(
                not isinstance(item, str) or not item.strip()
                for item in raw_seq_hashes
            ):
                seq_error = (
                    "target_sequence_hashes must contain non-empty strings"
                )
            elif raw_seq_hashes:
                seq_hashes = [item.strip() for item in raw_seq_hashes]
        if seq_hashes is None and seq_error is None:
            fallback_hash = record.get("target_seq_sha256")
            if isinstance(fallback_hash, str) and fallback_hash.strip():
                seq_hashes = [fallback_hash.strip()]
            else:
                seq_error = (
                    "target_sequence_hashes or target_seq_sha256 must be provided"
                )
        if seq_error is not None:
            field_errors["target_sequence_hashes"] = seq_error

        site_hashes: list[str] | None = None
        raw_site_hashes = record.get("binding_site_sequence_hashes")
        site_error: str | None = None
        if raw_site_hashes is not None:
            if not isinstance(raw_site_hashes, list) or any(
                not isinstance(item, str) or not item.strip()
                for item in raw_site_hashes
            ):
                site_error = (
                    "binding_site_sequence_hashes must be a list of "
                    "non-empty strings"
                )
            else:
                site_hashes = [item.strip() for item in raw_site_hashes]
        if site_error is not None:
            field_errors["binding_site_sequence_hashes"] = site_error

        raw_smiles = record.get("ligand_canonical_smiles")
        if isinstance(raw_smiles, str) and raw_smiles.strip():
            canonical_smiles: str | None = raw_smiles.strip()
        else:
            canonical_smiles = None
        if canonical_smiles is None:
            records_without_canonical_smiles += 1

        raw_tier = record.get("tier")
        tier = raw_tier.strip() if isinstance(raw_tier, str) and raw_tier.strip() else None
        raw_assay = record.get("assay_type")
        assay_type = (
            raw_assay.strip()
            if isinstance(raw_assay, str) and raw_assay.strip()
            else None
        )

        if field_errors:
            violations.append(
                _make_violation(
                    "record_schema_violation",
                    split,
                    split,
                    {
                        "record_index": record_index,
                        "group_id": group_id,
                        "split": split,
                        "invalid_fields": sorted(field_errors),
                        "field_errors": {
                            key: field_errors[key]
                            for key in sorted(field_errors)
                        },
                        "group_ids": [group_id] if group_id else [],
                        "group_ids_by_split": (
                            {split: [group_id]} if split and group_id else {}
                        ),
                        "tiers": [tier] if tier else [],
                        "assay_types": [assay_type] if assay_type else [],
                    },
                )
            )

        if group_id is not None:
            group_occurrence_indices.setdefault(group_id, []).append(
                record_index
            )
        if group_id is None or split is None:
            continue
        info = _ensure_group(group_id)
        info["splits"].add(split)
        if tier:
            info["tiers"].add(tier)
        if assay_type:
            info["assays"].add(assay_type)
        if pdbs is not None:
            for pdb_id in pdbs:
                info["pdbs"].add(pdb_id)
                pdb_map.setdefault(pdb_id, {}).setdefault(split, set()).add(
                    group_id
                )
        if ligand_inchikey is not None:
            info["iks"].add(ligand_inchikey)
            ik_map.setdefault(ligand_inchikey, {}).setdefault(
                split, set()
            ).add(group_id)
        if canonical_smiles is not None:
            info["smiles"].add(canonical_smiles)
            smiles_map.setdefault(canonical_smiles, {}).setdefault(
                split, set()
            ).add(group_id)
        if seq_hashes is not None:
            info["seq_hashes"].update(seq_hashes)
        if site_hashes is not None:
            info["site_hashes"].update(site_hashes)

    present_splits = sorted(valid_splits_seen, key=_split_sort_key)
    split_pairs = [
        [split_a, split_b]
        for split_a, split_b in combinations(present_splits, 2)
    ]

    # Group_id split conflicts.
    for group_id in sorted(groups):
        splits = sorted(groups[group_id]["splits"], key=_split_sort_key)
        if len(splits) > 1:
            split_a, split_b = splits[0], splits[1]
            violations.append(
                _make_violation(
                    "group_id_split_conflict",
                    split_a,
                    split_b,
                    _record_context(
                        groups,
                        [group_id],
                        split_groups={split: [group_id] for split in splits},
                        extra={
                            "group_id": group_id,
                            "splits": splits,
                        },
                    ),
                )
            )

    # Exact overlap maps across every unordered split pair.
    for overlap_type, key_name, overlap_map in (
        ("pdb_id_overlap", "pdb_id", pdb_map),
        (
            "ligand_exact_inchikey_overlap",
            "ligand_inchikey",
            ik_map,
        ),
        (
            "ligand_exact_canonical_smiles_overlap",
            "ligand_canonical_smiles",
            smiles_map,
        ),
    ):
        for item in sorted(overlap_map):
            split_map = overlap_map[item]
            item_splits = sorted(split_map, key=_split_sort_key)
            if len(item_splits) < 2:
                continue
            for split_a, split_b in combinations(item_splits, 2):
                pair_split_groups = {
                    split_a: split_map[split_a],
                    split_b: split_map[split_b],
                }
                involved = set(split_map[split_a]) | set(split_map[split_b])
                violations.append(
                    _make_violation(
                        overlap_type,
                        split_a,
                        split_b,
                        _record_context(
                            groups,
                            involved,
                            split_groups=pair_split_groups,
                            extra={
                                key_name: item,
                                "splits": [split_a, split_b],
                            },
                        ),
                    )
                )

    # Sequence token resolution + components.
    seq_token_groups: dict[str, set[str]] = {}
    seq_hash_groups: dict[str, set[str]] = {}
    for group_id, info in groups.items():
        seq_token_groups.setdefault(group_id, set()).add(group_id)
        for seq_hash in info["seq_hashes"]:
            seq_token_groups.setdefault(seq_hash, set()).add(group_id)
            seq_hash_groups.setdefault(seq_hash, set()).add(group_id)

    seq_group_edges: set[tuple[str, str]] = set()
    for seq_hash in sorted(seq_hash_groups):
        members = sorted(seq_hash_groups[seq_hash])
        for other in members[1:]:
            seq_group_edges.add((members[0], other))
    seq_explicit_pairs: set[tuple[str, str]] = set()

    sequence_edge_list = _coerce_edge_sequence(sequence_edges)
    unresolved_edge_records: list[dict[str, Any]] = []
    if sequence_edge_list is None:
        unresolved_edge_records.append(
            {
                "edge_kind": "sequence",
                "edge_index": None,
                "source": None,
                "target": None,
                "reason": "sequence_edges_not_iterable",
                "unresolved_endpoints": [],
            }
        )
        sequence_edge_list = []
    for edge_index, edge in enumerate(sequence_edge_list):
        source, target, error = _parse_untyped_edge(
            edge, edge_kind="sequence", edge_index=edge_index
        )
        if error is not None:
            unresolved_edge_records.append(
                {
                    "edge_kind": "sequence",
                    "edge_index": edge_index,
                    "source": source,
                    "target": target,
                    "reason": error,
                    "unresolved_endpoints": [],
                }
            )
            continue
        source_groups = seq_token_groups.get(str(source))
        target_groups = seq_token_groups.get(str(target))
        unresolved = []
        if not source_groups:
            unresolved.append(str(source))
        if not target_groups:
            unresolved.append(str(target))
        if unresolved:
            unresolved_edge_records.append(
                {
                    "edge_kind": "sequence",
                    "edge_index": edge_index,
                    "source": source,
                    "target": target,
                    "reason": "sequence_edge_unresolved_endpoints",
                    "unresolved_endpoints": sorted(set(unresolved)),
                }
            )
            continue
        for left in sorted(source_groups):
            for right in sorted(target_groups):
                if left == right:
                    continue
                pair = (
                    (left, right) if left < right else (right, left)
                )
                seq_group_edges.add(pair)
                seq_explicit_pairs.add(pair)

    sequence_components = _core.build_connected_components(
        sorted(groups), sorted(seq_group_edges)
    )
    component_id_by_members = {
        tuple(members): component_id
        for component_id, members in sequence_components[
            "components_by_id"
        ].items()
    }
    for component in sequence_components["components"]:
        if len(component) < 2:
            continue
        component_split_groups: dict[str, set[str]] = {}
        for group_id in component:
            for split in groups[group_id]["splits"]:
                component_split_groups.setdefault(split, set()).add(group_id)
        component_splits = sorted(
            component_split_groups, key=_split_sort_key
        )
        if len(component_splits) < 2:
            continue
        component_set = set(component)
        sequence_hashes_union = sorted(
            {
                seq_hash
                for group_id in component
                for seq_hash in groups[group_id]["seq_hashes"]
            }
        )
        hash_splits: dict[str, set[str]] = {}
        for seq_hash in sequence_hashes_union:
            for group_id in seq_hash_groups.get(seq_hash, set()):
                hash_splits.setdefault(seq_hash, set()).update(
                    groups[group_id]["splits"]
                )
        cross_split_hashes = [
            seq_hash
            for seq_hash in sequence_hashes_union
            if len(hash_splits.get(seq_hash, set())) > 1
        ]
        component_edges = [
            [left, right]
            for left, right in sorted(seq_explicit_pairs)
            if left in component_set and right in component_set
        ]
        component_id = component_id_by_members.get(tuple(component), "")
        for split_a, split_b in combinations(component_splits, 2):
            pair_split_groups = {
                split_a: component_split_groups[split_a],
                split_b: component_split_groups[split_b],
            }
            violations.append(
                _make_violation(
                    "sequence_component_overlap",
                    split_a,
                    split_b,
                    _record_context(
                        groups,
                        component,
                        split_groups=pair_split_groups,
                        extra={
                            "component_id": component_id,
                            "component_size": len(component),
                            "component_group_ids": list(component),
                            "component_group_ids_by_split": {
                                split: sorted(
                                    component_split_groups[split]
                                )
                                for split in component_splits
                            },
                            "sequence_hashes": sequence_hashes_union,
                            "cross_split_sequence_hashes": (
                                cross_split_hashes
                            ),
                            "sequence_edges": component_edges,
                        },
                    ),
                )
            )

    # Binding-site token resolution + components.
    site_token_groups: dict[str, set[str]] = {}
    site_hash_groups: dict[str, set[str]] = {}
    for group_id, info in groups.items():
        site_token_groups.setdefault(group_id, set()).add(group_id)
        for seq_hash in info["seq_hashes"]:
            site_token_groups.setdefault(seq_hash, set()).add(group_id)
        for site_hash in info["site_hashes"]:
            site_token_groups.setdefault(site_hash, set()).add(group_id)
            site_hash_groups.setdefault(site_hash, set()).add(group_id)

    site_group_edges: set[tuple[str, str]] = set()
    for site_hash in sorted(site_hash_groups):
        members = sorted(site_hash_groups[site_hash])
        for other in members[1:]:
            site_group_edges.add((members[0], other))
    site_explicit_pairs: set[tuple[str, str]] = set()

    site_edge_list = _coerce_edge_sequence(site_edges)
    if site_edge_list is None:
        unresolved_edge_records.append(
            {
                "edge_kind": "binding_site",
                "edge_index": None,
                "source": None,
                "target": None,
                "reason": "site_edges_not_iterable",
                "unresolved_endpoints": [],
            }
        )
        site_edge_list = []
    for edge_index, edge in enumerate(site_edge_list):
        source, target, error = _parse_untyped_edge(
            edge, edge_kind="binding_site", edge_index=edge_index
        )
        if error is not None:
            unresolved_edge_records.append(
                {
                    "edge_kind": "binding_site",
                    "edge_index": edge_index,
                    "source": source,
                    "target": target,
                    "reason": error,
                    "unresolved_endpoints": [],
                }
            )
            continue
        source_groups = site_token_groups.get(str(source))
        target_groups = site_token_groups.get(str(target))
        unresolved = []
        if not source_groups:
            unresolved.append(str(source))
        if not target_groups:
            unresolved.append(str(target))
        if unresolved:
            unresolved_edge_records.append(
                {
                    "edge_kind": "binding_site",
                    "edge_index": edge_index,
                    "source": source,
                    "target": target,
                    "reason": "binding_site_edge_unresolved_endpoints",
                    "unresolved_endpoints": sorted(set(unresolved)),
                }
            )
            continue
        for left in sorted(source_groups):
            for right in sorted(target_groups):
                if left == right:
                    continue
                pair = (
                    (left, right) if left < right else (right, left)
                )
                site_group_edges.add(pair)
                site_explicit_pairs.add(pair)

    site_components = _core.build_connected_components(
        sorted(groups), sorted(site_group_edges)
    )
    site_component_id_by_members = {
        tuple(members): component_id
        for component_id, members in site_components[
            "components_by_id"
        ].items()
    }
    for component in site_components["components"]:
        if len(component) < 2:
            continue
        component_split_groups = {}
        for group_id in component:
            for split in groups[group_id]["splits"]:
                component_split_groups.setdefault(split, set()).add(group_id)
        component_splits = sorted(
            component_split_groups, key=_split_sort_key
        )
        if len(component_splits) < 2:
            continue
        component_set = set(component)
        site_hashes_union = sorted(
            {
                site_hash
                for group_id in component
                for site_hash in groups[group_id]["site_hashes"]
            }
        )
        site_hash_splits: dict[str, set[str]] = {}
        for site_hash in site_hashes_union:
            for group_id in site_hash_groups.get(site_hash, set()):
                site_hash_splits.setdefault(site_hash, set()).update(
                    groups[group_id]["splits"]
                )
        cross_split_site_hashes = [
            site_hash
            for site_hash in site_hashes_union
            if len(site_hash_splits.get(site_hash, set())) > 1
        ]
        component_edges = [
            [left, right]
            for left, right in sorted(site_explicit_pairs)
            if left in component_set and right in component_set
        ]
        component_id = site_component_id_by_members.get(
            tuple(component), ""
        )
        for split_a, split_b in combinations(component_splits, 2):
            pair_split_groups = {
                split_a: component_split_groups[split_a],
                split_b: component_split_groups[split_b],
            }
            violations.append(
                _make_violation(
                    "binding_site_overlap",
                    split_a,
                    split_b,
                    _record_context(
                        groups,
                        component,
                        split_groups=pair_split_groups,
                        extra={
                            "component_id": component_id,
                            "component_size": len(component),
                            "component_group_ids": list(component),
                            "component_group_ids_by_split": {
                                split: sorted(
                                    component_split_groups[split]
                                )
                                for split in component_splits
                            },
                            "binding_site_sequence_hashes": (
                                site_hashes_union
                            ),
                            "cross_split_binding_site_sequence_hashes": (
                                cross_split_site_hashes
                            ),
                            "site_edges": component_edges,
                        },
                    ),
                )
            )

    # ECFP4 Tanimoto edges resolved via group_id or ligand_inchikey.
    ligand_token_groups: dict[str, set[str]] = {}
    for group_id, info in groups.items():
        ligand_token_groups.setdefault(group_id, set()).add(group_id)
        for ik in info["iks"]:
            ligand_token_groups.setdefault(ik, set()).add(group_id)

    tanimoto_edge_list = _coerce_edge_sequence(ligand_tanimoto_edges)
    if tanimoto_edge_list is None:
        unresolved_edge_records.append(
            {
                "edge_kind": "ligand_tanimoto",
                "edge_index": None,
                "source": None,
                "target": None,
                "reason": "ligand_tanimoto_edges_not_iterable",
                "unresolved_endpoints": [],
            }
        )
        tanimoto_edge_list = []

    for edge_index, edge in enumerate(tanimoto_edge_list):
        source, target, tanimoto, error = _parse_tanimoto_edge(
            edge, edge_index=edge_index
        )
        if error is not None:
            unresolved_edge_records.append(
                {
                    "edge_kind": "ligand_tanimoto",
                    "edge_index": edge_index,
                    "source": source,
                    "target": target,
                    "reason": error,
                    "unresolved_endpoints": [],
                }
            )
            continue
        source_groups = ligand_token_groups.get(str(source))
        target_groups = ligand_token_groups.get(str(target))
        unresolved = []
        if not source_groups:
            unresolved.append(str(source))
        if not target_groups:
            unresolved.append(str(target))
        if unresolved:
            unresolved_edge_records.append(
                {
                    "edge_kind": "ligand_tanimoto",
                    "edge_index": edge_index,
                    "source": source,
                    "target": target,
                    "reason": (
                        "ligand_tanimoto_edge_unresolved_endpoints"
                    ),
                    "unresolved_endpoints": sorted(set(unresolved)),
                    "tanimoto": tanimoto,
                }
            )
            continue
        if tanimoto is None or tanimoto < min_tanimoto_value:
            continue
        pairs_by_split_pair: dict[
            tuple[str, str], set[tuple[str, str]]
        ] = {}
        for left in sorted(source_groups):
            for right in sorted(target_groups):
                if left == right:
                    continue
                for left_split in groups[left]["splits"]:
                    for right_split in groups[right]["splits"]:
                        if left_split == right_split:
                            continue
                        split_pair = _ordered_split_pair(
                            left_split, right_split
                        )
                        pairs_by_split_pair.setdefault(
                            split_pair, set()
                        ).add((left, right))
        for (split_a, split_b), group_pairs in sorted(
            pairs_by_split_pair.items(), key=lambda item: (
                _split_sort_key(item[0][0]),
                _split_sort_key(item[0][1]),
            )
        ):
            involved = sorted(
                {gid for pair in group_pairs for gid in pair}
            )
            split_groups = {
                split_a: {
                    gid
                    for gid in involved
                    if split_a in groups[gid]["splits"]
                },
                split_b: {
                    gid
                    for gid in involved
                    if split_b in groups[gid]["splits"]
                },
            }
            violations.append(
                _make_violation(
                    "ligand_ecfp4_tanimoto_overlap",
                    split_a,
                    split_b,
                    _record_context(
                        groups,
                        involved,
                        split_groups=split_groups,
                        extra={
                            "edge_index": edge_index,
                            "source": source,
                            "target": target,
                            "source_group_ids": sorted(source_groups),
                            "target_group_ids": sorted(target_groups),
                            "resolved_group_pairs": [
                                [left, right]
                                for left, right in sorted(group_pairs)
                            ],
                            "tanimoto": tanimoto,
                            "min_tanimoto": min_tanimoto_value,
                        },
                    ),
                )
            )

    for unresolved in unresolved_edge_records:
        violations.append(
            _make_violation(
                "unresolved_edge_violation",
                None,
                None,
                {
                    **unresolved,
                    "group_ids": [],
                    "group_ids_by_split": {},
                    "tiers": [],
                    "assay_types": [],
                },
            )
        )

    for group_id, occ_indices in sorted(group_occurrence_indices.items()):
        if len(occ_indices) > 1:
            info = groups.get(group_id)
            occ_splits = (
                sorted(info["splits"], key=_split_sort_key)
                if info is not None
                else []
            )
            violations.append(
                _make_violation(
                    "duplicate_group_id",
                    occ_splits[0] if occ_splits else None,
                    occ_splits[-1] if occ_splits else None,
                    {
                        "group_id": group_id,
                        "occurrence_count": len(occ_indices),
                        "record_indices": list(occ_indices),
                        "splits": occ_splits,
                        "group_ids": [group_id],
                        "group_ids_by_split": {
                            sp: [group_id] for sp in occ_splits
                        },
                        "tiers": sorted(info["tiers"]) if info else [],
                        "assay_types": sorted(info["assays"]) if info else [],
                    },
                )
            )

    if expected_group_ids is not None:
        if isinstance(expected_group_ids, (str, bytes, Mapping)):
            expected_set: set[str] | None = None
        else:
            try:
                expected_list = list(expected_group_ids)
                if all(isinstance(x, str) and x.strip() for x in expected_list):
                    expected_set = {x.strip() for x in expected_list}
                else:
                    expected_set = None
            except TypeError:
                expected_set = None
        if expected_set is None:
            violations.append(
                _make_violation(
                    "expected_group_id_mismatch",
                    None,
                    None,
                    {
                        "reason": "expected_group_ids_invalid",
                        "missing_group_ids": [],
                        "extra_group_ids": [],
                        "group_ids": [],
                        "group_ids_by_split": {},
                        "tiers": [],
                        "assay_types": [],
                    },
                )
            )
        else:
            observed_set = set(groups.keys())
            missing_ids = sorted(expected_set - observed_set)
            extra_ids = sorted(observed_set - expected_set)
            if missing_ids or extra_ids:
                violations.append(
                    _make_violation(
                        "expected_group_id_mismatch",
                        None,
                        None,
                        {
                            "reason": "group_id_universe_mismatch",
                            "expected_count": len(expected_set),
                            "observed_count": len(observed_set),
                            "missing_group_ids": missing_ids,
                            "extra_group_ids": extra_ids,
                            "group_ids": sorted(set(missing_ids) | set(extra_ids)),
                            "group_ids_by_split": {},
                            "tiers": [],
                            "assay_types": [],
                        },
                    )
                )

    unique_counts_by_split: dict[str, int] = {
        sp: 0 for sp in _core.SPLIT_NAMES
    }
    unique_tier_a_eval_group_ids: dict[str, set[str]] = {"Kd": set(), "Ki": set()}
    for gid, info in groups.items():
        if len(info["splits"]) == 1:
            sp = next(iter(info["splits"]))
            if sp in unique_counts_by_split:
                unique_counts_by_split[sp] += 1
            if (
                sp == "independent_eval"
                and info["tiers"] == {"Tier-A_Strict"}
                and len(info["assays"]) == 1
            ):
                assay_val = next(iter(info["assays"]))
                if assay_val in unique_tier_a_eval_group_ids:
                    unique_tier_a_eval_group_ids[assay_val].add(gid)
    unique_tier_a_eval_counts = {
        assay: len(gids)
        for assay, gids in unique_tier_a_eval_group_ids.items()
    }

    violations.sort(key=_violation_sort_key)
    counts_by_type = {key: 0 for key in _UNIFIED_SPLIT_COUNT_KEYS}
    counts_by_type["records_checked"] = records_checked
    counts_by_type["unique_groups_checked"] = len(groups)
    counts_by_type["splits_present"] = len(present_splits)
    counts_by_type["split_pairs_checked"] = len(split_pairs)
    counts_by_type["records_without_canonical_smiles"] = (
        records_without_canonical_smiles
    )
    for violation in violations:
        violation_type = str(violation.get("type", ""))
        if violation_type in counts_by_type:
            counts_by_type[violation_type] += 1
    counts_by_type["violations_total"] = len(violations)
    rec_digest, _rec_cnt, _rec_tier_a, rec_digest_ok = (
        _compute_records_split_digest(records)
    )
    content_digest, content_digest_ok = _compute_records_content_digest(records)
    audit_inputs_digest = _compute_audit_inputs_digest(
        sequence_edges=sequence_edges,
        site_edges=site_edges,
        ligand_tanimoto_edges=ligand_tanimoto_edges,
        min_tanimoto=min_tanimoto,
        expected_group_ids=expected_group_ids,
    )
    audit_protocol_digest = _compute_audit_protocol_digest(min_tanimoto)
    records_valid_unique = bool(
        records_checked > 0 and records_checked == len(groups)
    )
    records_split_digest_sha256 = (
        rec_digest if (rec_digest_ok and records_valid_unique) else None
    )
    records_content_digest_sha256 = (
        content_digest
        if (content_digest_ok and records_valid_unique)
        else None
    )
    return {
        "pass": len(violations) == 0,
        "violations": violations,
        "counts_by_type": counts_by_type,
        "split_pairs": split_pairs,
        "unique_group_count": len(groups),
        "records_match_unique_groups": records_valid_unique,
        "unique_counts_by_split": unique_counts_by_split,
        "unique_tier_a_eval_counts": unique_tier_a_eval_counts,
        "records_split_digest_sha256": records_split_digest_sha256,
        "records_content_digest_sha256": records_content_digest_sha256,
        "audit_inputs_digest_sha256": audit_inputs_digest,
        "audit_protocol_digest_sha256": audit_protocol_digest,
        "claim_flags": dict(CLAIM_FLAGS),
    }


_G4_FAILED_CHECK_CODES = (
    ("license_cleared", "license_not_cleared"),
    ("license_rejected_leaked_zero", "license_rejected_leaked_nonzero"),
    ("mmseqs_attestation_ok", "mmseqs_attestation_not_ok"),
    ("leakage_audit_executed", "leakage_audit_not_executed"),
    ("retained_leakage_zero", "retained_leakage_nonzero"),
    ("unified_split_audit_pass", "unified_split_audit_not_pass"),
    (
        "unified_split_violations_zero",
        "unified_split_violations_present",
    ),
    (
        "binding_site_coverage_verified_3d_complete",
        "binding_site_coverage_not_verified_3d_complete",
    ),
    ("tier_a_eval_assays_valid", "tier_a_eval_assays_invalid"),
    ("min_eval_n_official_valid", "min_eval_n_below_official_floor"),
    (
        "tier_a_eval_unique_groups_consistent",
        "tier_a_eval_unique_groups_inconsistent",
    ),
    ("tier_a_eval_min_n_met", "tier_a_eval_min_n_not_met"),
)

_G4_BLOCKING_REASONS = {
    "license_not_cleared": "license_result.cleared is not True",
    "license_rejected_leaked_nonzero": (
        "license_result.rejected_leaked is not strict int 0"
    ),
    "mmseqs_attestation_not_ok": "mmseqs_attestation.ok is not True",
    "leakage_audit_not_executed": (
        "leakage_audit_result.executed is not True"
    ),
    "retained_leakage_nonzero": (
        "leakage_audit_result.retained_violations is not strict int 0"
    ),
    "unified_split_audit_not_pass": (
        "unified_split_audit.pass is not True"
    ),
    "unified_split_violations_present": (
        "unified_split_audit.violations is not an empty list"
    ),
    "binding_site_coverage_not_verified_3d_complete": (
        "binding_site_coverage_status is not VERIFIED_3D_COMPLETE"
    ),
    "tier_a_eval_assays_invalid": (
        "tier_a_eval_counts must be a non-empty mapping with keys strictly in {'Kd', 'Ki'} and non-negative int values"
    ),
    "min_eval_n_below_official_floor": (
        f"official promotion path requires strict int min_eval_n >= {G4_OFFICIAL_MIN_EVAL_N}"
    ),
    "tier_a_eval_unique_groups_inconsistent": (
        "tier_a_eval_counts does not match recomputed unique group_id counts"
    ),
    "tier_a_eval_min_n_not_met": (
        f"max valid Kd/Ki Tier-A independent_eval count < required min_eval_n (official floor {G4_OFFICIAL_MIN_EVAL_N})"
    ),
}


def _is_valid_sha256_hex(value: Any) -> bool:
    return bool(
        isinstance(value, str)
        and re.fullmatch(r"[0-9a-f]{64}", value.strip().lower()) is not None
    )


def _compute_records_split_digest(
    records: Any,
) -> tuple[str | None, int, dict[str, int] | None, bool]:
    """Compute canonical SHA-256 digest and unique Tier-A eval counts over records.

    Binds the exact universe of unique ``group_id`` values, their assigned
    splits, tiers, and assay types so ``verify_unified_split_independence`` and
    ``evaluate_g4_promotion_gate`` prove they evaluated the exact same dataset.
    """
    if records is None or isinstance(records, (str, bytes, Mapping)):
        return None, 0, None, False
    try:
        seq = list(records)
    except TypeError:
        return None, 0, None, False
    if not seq:
        return None, 0, None, False
    seen_group_ids: set[str] = set()
    counts: dict[str, int] = {"Kd": 0, "Ki": 0}
    canonical_rows: list[list[str]] = []
    for row in seq:
        if not isinstance(row, Mapping):
            return None, 0, None, False
        gid = row.get("group_id")
        split = row.get("split")
        if (
            not isinstance(gid, str)
            or not gid.strip()
            or not isinstance(split, str)
            or split not in _SPLIT_INDEX
        ):
            return None, 0, None, False
        gid_clean = gid.strip()
        if gid_clean in seen_group_ids:
            return None, 0, None, False
        seen_group_ids.add(gid_clean)
        tier_val = row.get("tier")
        tier_str = tier_val.strip() if isinstance(tier_val, str) else ""
        assay_val = row.get("assay_type")
        assay_str = assay_val.strip() if isinstance(assay_val, str) else ""
        canonical_rows.append([gid_clean, split, tier_str, assay_str])
        if split == "independent_eval" and tier_str == "Tier-A_Strict":
            if assay_str in G4_ALLOWED_ASSAY_KEYS:
                counts[assay_str] += 1
    canonical_rows.sort()
    payload = json.dumps(
        canonical_rows, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    return digest, len(seen_group_ids), counts, True


def _compute_records_content_digest(
    records: Any,
) -> tuple[str | None, bool]:
    """Compute canonical SHA-256 digest over full leakage-relevant record content.

    Binds ``group_id``, ``split``, ``tier``, ``assay_type``, ``ligand_inchikey``,
    ``ligand_canonical_smiles``, ``verified_pdb_ids``,
    ``target_sequence_hashes``, and ``binding_site_sequence_hashes`` so mutating
    any molecular or sequence field under an unchanged ``group_id`` invalidates
    the previously computed split audit.
    """
    if records is None or isinstance(records, (str, bytes, Mapping)):
        return None, False
    try:
        seq = list(records)
    except TypeError:
        return None, False
    if not seq:
        return None, False
    seen_group_ids: set[str] = set()
    canonical_rows: list[dict[str, Any]] = []
    for row in seq:
        if not isinstance(row, Mapping):
            return None, False
        gid = row.get("group_id")
        split = row.get("split")
        ik = row.get("ligand_inchikey")
        if (
            not isinstance(gid, str)
            or not gid.strip()
            or not isinstance(split, str)
            or split not in _SPLIT_INDEX
            or not isinstance(ik, str)
            or not ik.strip()
        ):
            return None, False
        gid_clean = gid.strip()
        if gid_clean in seen_group_ids:
            return None, False
        seen_group_ids.add(gid_clean)
        raw_pdbs = row.get("verified_pdb_ids")
        if not isinstance(raw_pdbs, (list, tuple, set)):
            return None, False
        pdbs = sorted(
            {
                str(p).strip().upper()
                for p in raw_pdbs
                if isinstance(p, str) and p.strip()
            }
        )
        raw_seqs = row.get("target_sequence_hashes")
        if isinstance(raw_seqs, (list, tuple, set)):
            seq_hashes = sorted(
                {
                    str(s).strip()
                    for s in raw_seqs
                    if isinstance(s, str) and s.strip()
                }
            )
        elif (
            isinstance(row.get("target_seq_sha256"), str)
            and row["target_seq_sha256"].strip()
        ):
            seq_hashes = [row["target_seq_sha256"].strip()]
        else:
            return None, False
        raw_sites = row.get("binding_site_sequence_hashes")
        site_hashes = (
            sorted(
                {
                    str(s).strip()
                    for s in raw_sites
                    if isinstance(s, str) and s.strip()
                }
            )
            if isinstance(raw_sites, (list, tuple, set))
            else []
        )
        tier_val = row.get("tier")
        assay_val = row.get("assay_type")
        smiles_val = row.get("ligand_canonical_smiles")
        canonical_rows.append(
            {
                "group_id": gid_clean,
                "split": split,
                "tier": tier_val.strip() if isinstance(tier_val, str) else "",
                "assay_type": (
                    assay_val.strip() if isinstance(assay_val, str) else ""
                ),
                "ligand_inchikey": ik.strip(),
                "ligand_canonical_smiles": (
                    smiles_val.strip() if isinstance(smiles_val, str) else ""
                ),
                "verified_pdb_ids": pdbs,
                "target_sequence_hashes": seq_hashes,
                "binding_site_sequence_hashes": site_hashes,
            }
        )
    canonical_rows.sort(key=lambda item: item["group_id"])
    payload = json.dumps(
        canonical_rows,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest(), True


def _canonicalize_edges_for_digest(edges: Any) -> list[str]:
    if edges is None or isinstance(edges, (str, bytes, Mapping)):
        return [f"__non_iterable__:{type(edges).__name__}"]
    try:
        seq = list(edges)
    except TypeError:
        return [f"__non_iterable__:{type(edges).__name__}"]
    encoded: list[str] = []
    for item in seq:
        if isinstance(item, Mapping):
            encoded.append(
                json.dumps(
                    dict(item),
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=True,
                    default=str,
                )
            )
        elif isinstance(item, (list, tuple)):
            encoded.append(
                json.dumps(
                    list(item),
                    separators=(",", ":"),
                    ensure_ascii=True,
                    default=str,
                )
            )
        else:
            encoded.append(repr(item))
    encoded.sort()
    return encoded


def _compute_audit_inputs_digest(
    *,
    sequence_edges: Any,
    site_edges: Any,
    ligand_tanimoto_edges: Any,
    min_tanimoto: Any,
    expected_group_ids: Any,
) -> str:
    exp_norm: list[str] | None
    if expected_group_ids is None:
        exp_norm = None
    elif isinstance(expected_group_ids, (str, bytes, Mapping)):
        exp_norm = [f"__invalid__:{type(expected_group_ids).__name__}"]
    else:
        try:
            exp_norm = sorted(str(x).strip() for x in expected_group_ids)
        except TypeError:
            exp_norm = [f"__invalid__:{type(expected_group_ids).__name__}"]
    payload = json.dumps(
        {
            "sequence_edges": _canonicalize_edges_for_digest(sequence_edges),
            "site_edges": _canonicalize_edges_for_digest(site_edges),
            "ligand_tanimoto_edges": _canonicalize_edges_for_digest(
                ligand_tanimoto_edges
            ),
            "min_tanimoto": float(min_tanimoto)
            if isinstance(min_tanimoto, (int, float))
            and not isinstance(min_tanimoto, bool)
            else str(min_tanimoto),
            "expected_group_ids": exp_norm,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _compute_audit_protocol_digest(min_tanimoto: Any) -> str:
    payload = json.dumps(
        {
            "schema": "betelgeuze.verify_unified_split_independence/stage1.2.2",
            "split_names": list(_core.SPLIT_NAMES),
            "allowed_assay_keys": sorted(G4_ALLOWED_ASSAY_KEYS),
            "official_min_eval_n": G4_OFFICIAL_MIN_EVAL_N,
            "min_tanimoto": float(min_tanimoto)
            if isinstance(min_tanimoto, (int, float))
            and not isinstance(min_tanimoto, bool)
            else str(min_tanimoto),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


G4_OFFICIAL_AUDIT_PROTOCOL_DIGEST_SHA256 = _compute_audit_protocol_digest(
    _core.MORGAN_TANIMOTO_MIN
)


def _recompute_unique_tier_a_eval_counts(
    records: Any,
) -> tuple[dict[str, int] | None, bool]:
    """Recompute unique group_id counts for Tier-A Strict independent_eval Kd/Ki."""
    _digest, _cnt, counts, ok = _compute_records_split_digest(records)
    return counts, ok


def evaluate_g4_promotion_gate(
    *,
    license_result: Any,
    mmseqs_attestation: Any,
    leakage_audit_result: Any,
    unified_split_audit: Any,
    binding_site_coverage_status: Any,
    tier_a_eval_counts: Any,
    min_eval_n: Any = G4_OFFICIAL_MIN_EVAL_N,
    records: Any = None,
) -> dict[str, Any]:
    """Dynamic fail-closed G4 Tier-A strict official promotion gate.

    Every condition is evaluated dynamically from the supplied inputs:
    - Allowed assay keys are strictly restricted to ``{'Kd', 'Ki'}``
      (``IC50``, ``EC50``, and arbitrary keys fail closed).
    - Official promotion floor enforces ``min_eval_n >= 200`` (values below
      200 fail closed; use ``diagnose_g4_gate_sensitivity`` for non-official
      threshold sensitivity experiments).
    - When ``records`` or ``unified_split_audit['unique_tier_a_eval_counts']``
      is present, ``tier_a_eval_counts`` is cross-checked against unique
      ``group_id`` counts.
    """

    checks: dict[str, bool] = {}

    checks["license_cleared"] = bool(
        isinstance(license_result, Mapping)
        and _safe_mapping_get(license_result, "cleared") is True
    )
    rejected_leaked = _safe_mapping_get(license_result, "rejected_leaked")
    checks["license_rejected_leaked_zero"] = bool(
        _is_strict_int(rejected_leaked) and rejected_leaked == 0
    )
    checks["mmseqs_attestation_ok"] = bool(
        isinstance(mmseqs_attestation, Mapping)
        and _safe_mapping_get(mmseqs_attestation, "ok") is True
    )
    checks["leakage_audit_executed"] = bool(
        isinstance(leakage_audit_result, Mapping)
        and _safe_mapping_get(leakage_audit_result, "executed") is True
    )
    retained_violations = _safe_mapping_get(
        leakage_audit_result, "retained_violations"
    )
    checks["retained_leakage_zero"] = bool(
        _is_strict_int(retained_violations) and retained_violations == 0
    )
    unified_is_mapping = isinstance(unified_split_audit, Mapping)
    checks["unified_split_audit_pass"] = bool(
        unified_is_mapping
        and _safe_mapping_get(unified_split_audit, "pass") is True
    )
    raw_unified_violations = (
        _safe_mapping_get(unified_split_audit, "violations")
        if unified_is_mapping
        else None
    )
    if isinstance(raw_unified_violations, list):
        unified_split_violations_count: int | None = len(
            raw_unified_violations
        )
        checks["unified_split_violations_zero"] = (
            unified_split_violations_count == 0
        )
    else:
        unified_split_violations_count = None
        checks["unified_split_violations_zero"] = False
    checks["binding_site_coverage_verified_3d_complete"] = bool(
        isinstance(binding_site_coverage_status, str)
        and binding_site_coverage_status
        == _core.BINDING_SITE_STATUS_VERIFIED
    )

    if isinstance(tier_a_eval_counts, Mapping):
        try:
            counts_copy = dict(tier_a_eval_counts)
        except Exception:  # pragma: no cover - hostile Mapping
            counts_copy = {}
    else:
        counts_copy = {}

    min_eval_n_valid = bool(
        _is_strict_int(min_eval_n) and int(min_eval_n) >= G4_OFFICIAL_MIN_EVAL_N
    )
    min_eval_n_out = (
        int(min_eval_n) if _is_strict_int(min_eval_n) else G4_OFFICIAL_MIN_EVAL_N
    )
    counts_all_valid = bool(
        counts_copy
        and all(
            isinstance(key, str) and key in G4_ALLOWED_ASSAY_KEYS
            for key in counts_copy
        )
        and all(
            _is_strict_int(value) and value >= 0
            for value in counts_copy.values()
        )
    )
    valid_kd_ki_values = [
        int(value)
        for key, value in counts_copy.items()
        if isinstance(key, str)
        and key in G4_ALLOWED_ASSAY_KEYS
        and _is_strict_int(value)
        and value >= 0
    ]
    max_tier_a_eval_count: int | None = (
        max(valid_kd_ki_values)
        if counts_all_valid and valid_kd_ki_values
        else None
    )
    checks["tier_a_eval_assays_valid"] = counts_all_valid
    checks["min_eval_n_official_valid"] = min_eval_n_valid

    # Fail-closed unique-group evidence & dataset-identity binding (P0-01):
    # - Never default to True when unique-group evidence is absent.
    # - Require structured unique-group audit metadata + canonical split digest
    #   on unified_split_audit.
    # - When records are also supplied, recompute digest/counts from records
    #   and require exact equality with unified_split_audit (prevents mixing
    #   a passing audit from one dataset with synthetic records from another).
    unique_consistent = False
    recomputed_unique_counts: dict[str, int] | None = None
    audit_unique_norm: dict[str, int] | None = None
    audit_group_count: int | None = None
    audit_digest_norm: str | None = None
    audit_content_digest_norm: str | None = None
    audit_inputs_digest_norm: str | None = None
    audit_protocol_digest_norm: str | None = None
    audit_binding_valid = False

    if unified_is_mapping:
        raw_audit_unique = _safe_mapping_get(
            unified_split_audit, "unique_tier_a_eval_counts"
        )
        raw_audit_group_count = _safe_mapping_get(
            unified_split_audit, "unique_group_count"
        )
        raw_audit_match_flag = _safe_mapping_get(
            unified_split_audit, "records_match_unique_groups"
        )
        raw_audit_digest = _safe_mapping_get(
            unified_split_audit, "records_split_digest_sha256"
        )
        raw_audit_content_digest = _safe_mapping_get(
            unified_split_audit, "records_content_digest_sha256"
        )
        raw_audit_inputs_digest = _safe_mapping_get(
            unified_split_audit, "audit_inputs_digest_sha256"
        )
        raw_audit_protocol_digest = _safe_mapping_get(
            unified_split_audit, "audit_protocol_digest_sha256"
        )
        raw_audit_cbt = _safe_mapping_get(unified_split_audit, "counts_by_type")
        audit_cbt_records = (
            _safe_mapping_get(raw_audit_cbt, "records_checked")
            if isinstance(raw_audit_cbt, Mapping)
            else None
        )
        audit_unique_keys_ok = bool(
            isinstance(raw_audit_unique, Mapping)
            and raw_audit_unique
            and all(
                isinstance(k, str)
                and k in G4_ALLOWED_ASSAY_KEYS
                and _is_strict_int(v)
                and v >= 0
                for k, v in raw_audit_unique.items()
            )
        )
        if audit_unique_keys_ok:
            audit_unique_norm = {
                "Kd": int(raw_audit_unique.get("Kd", 0)),
                "Ki": int(raw_audit_unique.get("Ki", 0)),
            }
        if _is_strict_int(raw_audit_group_count) and raw_audit_group_count >= 1:
            audit_group_count = int(raw_audit_group_count)
        if _is_valid_sha256_hex(raw_audit_digest):
            audit_digest_norm = str(raw_audit_digest).strip().lower()
        if _is_valid_sha256_hex(raw_audit_content_digest):
            audit_content_digest_norm = (
                str(raw_audit_content_digest).strip().lower()
            )
        if _is_valid_sha256_hex(raw_audit_inputs_digest):
            audit_inputs_digest_norm = (
                str(raw_audit_inputs_digest).strip().lower()
            )
        if _is_valid_sha256_hex(raw_audit_protocol_digest):
            audit_protocol_digest_norm = (
                str(raw_audit_protocol_digest).strip().lower()
            )
        expected_official_protocol_digest = _compute_audit_protocol_digest(
            _core.MORGAN_TANIMOTO_MIN
        )
        cbt_consistent = (
            audit_cbt_records is None
            or (
                _is_strict_int(audit_cbt_records)
                and audit_group_count is not None
                and int(audit_cbt_records) == audit_group_count
            )
        )
        audit_binding_valid = bool(
            audit_unique_norm is not None
            and audit_group_count is not None
            and raw_audit_match_flag is True
            and audit_digest_norm is not None
            and audit_content_digest_norm is not None
            and audit_inputs_digest_norm is not None
            and audit_protocol_digest_norm == expected_official_protocol_digest
            and cbt_consistent
            and sum(audit_unique_norm.values()) <= audit_group_count
        )

    def _counts_match_claimed(actual: Mapping[str, int]) -> bool:
        if not counts_all_valid:
            return False
        for key, val in counts_copy.items():
            if actual.get(key) != val:
                return False
        for assay_key in G4_ALLOWED_ASSAY_KEYS:
            if assay_key not in counts_copy and actual.get(assay_key, 0) != 0:
                return False
        return True

    if records is not None:
        rec_digest, rec_count, rec_counts, rec_ok = _compute_records_split_digest(
            records
        )
        rec_content_digest, rec_content_ok = _compute_records_content_digest(
            records
        )
        recomputed_unique_counts = rec_counts if rec_ok else None
        if (
            rec_ok
            and rec_content_ok
            and rec_digest is not None
            and rec_content_digest is not None
            and rec_counts is not None
            and audit_binding_valid
            and audit_unique_norm is not None
            and audit_group_count == rec_count
            and audit_digest_norm == rec_digest
            and audit_content_digest_norm == rec_content_digest
            and audit_unique_norm == rec_counts
            and _counts_match_claimed(rec_counts)
        ):
            unique_consistent = True
    elif audit_binding_valid and audit_unique_norm is not None:
        recomputed_unique_counts = dict(audit_unique_norm)
        if _counts_match_claimed(audit_unique_norm):
            unique_consistent = True

    checks["tier_a_eval_unique_groups_consistent"] = bool(unique_consistent)
    checks["tier_a_eval_min_n_met"] = bool(
        counts_all_valid
        and min_eval_n_valid
        and unique_consistent
        and max_tier_a_eval_count is not None
        and max_tier_a_eval_count >= max(G4_OFFICIAL_MIN_EVAL_N, int(min_eval_n))
    )

    ordered_checks = {
        name: bool(checks[name])
        for name, _code in _G4_FAILED_CHECK_CODES
    }
    failed_checks: list[str] = []
    blocking_reasons: list[str] = []
    for name, code in _G4_FAILED_CHECK_CODES:
        if not ordered_checks[name]:
            failed_checks.append(code)
            blocking_reasons.append(
                f"{code}: {_G4_BLOCKING_REASONS.get(code, 'check failed')}"
            )
    passed = bool(all(ordered_checks.values()))
    verdict = "PASS" if passed else "BLOCKED"
    return {
        "gate": "G4_TIER_A_STRICT",
        "verdict": verdict,
        "G4_TIER_A_STRICT": verdict,
        "G4_TIER_A_STRICT_PASS": passed,
        "passed": passed,
        "failed_checks": failed_checks,
        "blocking_reasons": blocking_reasons,
        "checks": ordered_checks,
        "binding_site_coverage_status": binding_site_coverage_status,
        "tier_a_eval_counts": counts_copy,
        "recomputed_unique_tier_a_eval_counts": recomputed_unique_counts,
        "max_tier_a_eval_count": max_tier_a_eval_count,
        "min_eval_n": min_eval_n_out,
        "official_min_eval_n_floor": G4_OFFICIAL_MIN_EVAL_N,
        "allowed_assay_keys": sorted(G4_ALLOWED_ASSAY_KEYS),
        "unified_split_violations_count": unified_split_violations_count,
        "claim_flags": dict(CLAIM_FLAGS),
    }


def diagnose_g4_gate_sensitivity(
    *,
    license_result: Any,
    mmseqs_attestation: Any,
    leakage_audit_result: Any,
    unified_split_audit: Any,
    binding_site_coverage_status: Any,
    tier_a_eval_counts: Any,
    diagnostic_min_eval_n: int,
    records: Any = None,
) -> dict[str, Any]:
    """Diagnostic-only threshold sensitivity helper (NEVER authorizes official G4 PASS)."""
    official = evaluate_g4_promotion_gate(
        license_result=license_result,
        mmseqs_attestation=mmseqs_attestation,
        leakage_audit_result=leakage_audit_result,
        unified_split_audit=unified_split_audit,
        binding_site_coverage_status=binding_site_coverage_status,
        tier_a_eval_counts=tier_a_eval_counts,
        min_eval_n=G4_OFFICIAL_MIN_EVAL_N,
        records=records,
    )
    diag_floor_valid = bool(
        _is_strict_int(diagnostic_min_eval_n) and diagnostic_min_eval_n >= 1
    )
    max_count = official.get("max_tier_a_eval_count")
    would_meet_diagnostic_floor = bool(
        diag_floor_valid
        and official["checks"]["tier_a_eval_assays_valid"]
        and official["checks"]["tier_a_eval_unique_groups_consistent"]
        and max_count is not None
        and max_count >= int(diagnostic_min_eval_n)
    )
    return {
        "diagnostic_only": True,
        "official_promotion_authorized": False,
        "official_verdict": official["verdict"],
        "official_failed_checks": list(official["failed_checks"]),
        "diagnostic_min_eval_n": diagnostic_min_eval_n,
        "diagnostic_floor_valid": diag_floor_valid,
        "would_meet_diagnostic_floor": would_meet_diagnostic_floor,
        "max_tier_a_eval_count": max_count,
        "claim_flags": dict(CLAIM_FLAGS),
    }


def evaluate_g6_evidence_integrity(
    evidence: Any,
    *,
    vault_verification: Any = None,
) -> dict[str, Any]:
    """Single canonical fail-closed G6 evidence integrity evaluator.

    Rules:
    - Allowed ``status`` values are explicitly ``{'SEALED', 'BLOCKED'}``;
      ``UNKNOWN``, ``FAIL``, empty string, or any unrecognized value forces
      ``BLOCKED``.
    - Missing ``runs`` keys are reported as ``"UNKNOWN"`` (never silently 0).
    - ``claim_flags`` must contain all 5 required keys as strict bool ``False``.
    - Conflicting top-level vs ``vault.locked_v1_exists`` flags force ``BLOCKED``.
    - ``status == 'SEALED'`` requires explicit ``lock_state == 'LOCK1_UNTOUCHED'``,
      ``locked_v1_exists is True``, valid 64-hex ``sealed_r5_manifest_sha256``,
      and explicit physical vault/manifest verification ``ok is True``.
    """

    required_top_fields = ("status", "vault", "runs", "claim_flags")
    required_run_keys = tuple(_core.G6_REQUIRED_RUN_KEYS)
    required_claim_keys = tuple(_core.REQUIRED_CLAIM_FLAGS)

    is_mapping = isinstance(evidence, Mapping)
    missing_fields: list[str] = []
    field_type_issues: list[str] = []
    issues: list[str] = []

    if not is_mapping:
        missing_fields = sorted(required_top_fields)
        issues.append("evidence_not_mapping")
        for field in missing_fields:
            issues.append(f"missing_field:{field}")
    else:
        for field in sorted(required_top_fields):
            try:
                present = field in evidence
                value = evidence.get(field) if present else None
            except Exception:  # pragma: no cover - hostile Mapping
                present = False
                value = None
            if not present or value is None:
                missing_fields.append(field)
                issues.append(f"missing_field:{field}")
        if "status" not in missing_fields and not isinstance(
            evidence.get("status"), str
        ):
            field_type_issues.append("status")
            issues.append("invalid_field_type:status")
        if "vault" not in missing_fields and not isinstance(
            evidence.get("vault"), Mapping
        ):
            field_type_issues.append("vault")
            issues.append("invalid_field_type:vault")
        if "runs" not in missing_fields and not isinstance(
            evidence.get("runs"), Mapping
        ):
            field_type_issues.append("runs")
            issues.append("invalid_field_type:runs")
        if "claim_flags" not in missing_fields and not isinstance(
            evidence.get("claim_flags"), Mapping
        ):
            field_type_issues.append("claim_flags")
            issues.append("invalid_field_type:claim_flags")

    raw_runs = (
        evidence.get("runs")
        if is_mapping and "runs" not in missing_fields
        else None
    )
    runs_mapping = raw_runs if isinstance(raw_runs, Mapping) else None
    runs_output: dict[str, Any] = {}
    missing_runs_keys: list[str] = []
    runs_verified = bool(runs_mapping is not None)
    for key in required_run_keys:
        if runs_mapping is None or key not in runs_mapping:
            runs_output[key] = "UNKNOWN"
            missing_runs_keys.append(key)
            runs_verified = False
            issues.append(f"missing_run_key:{key}")
            continue
        value = runs_mapping.get(key)
        if not _is_strict_int(value) or value < 0:
            runs_output[key] = "UNKNOWN"
            runs_verified = False
            issues.append(f"invalid_run_value:{key}")
        elif value != 0:
            runs_output[key] = value
            runs_verified = False
            issues.append(f"nonzero_run_value:{key}")
        else:
            runs_output[key] = 0
    missing_runs_keys.sort()

    raw_claim_flags = (
        evidence.get("claim_flags")
        if is_mapping and "claim_flags" not in missing_fields
        else None
    )
    claim_mapping = (
        raw_claim_flags if isinstance(raw_claim_flags, Mapping) else None
    )
    if claim_mapping is not None:
        try:
            claim_flags_copy = dict(claim_mapping)
        except Exception:  # pragma: no cover - hostile Mapping
            claim_flags_copy = {}
            claim_mapping = None
    else:
        claim_flags_copy = {}
    claim_flags_missing_keys: list[str] = []
    claim_flags_invalid_keys: list[str] = []
    for key in sorted(required_claim_keys):
        if claim_mapping is None or key not in claim_mapping:
            claim_flags_missing_keys.append(key)
            issues.append(f"missing_claim_flag:{key}")
            continue
        value = claim_mapping.get(key)
        if not (isinstance(value, bool) and value is False):
            claim_flags_invalid_keys.append(key)
            issues.append(f"invalid_claim_flag:{key}")
    claim_flags_all_false = bool(
        claim_mapping is not None
        and not claim_flags_missing_keys
        and not claim_flags_invalid_keys
    )

    vault_value = (
        evidence.get("vault")
        if is_mapping and "vault" not in missing_fields
        else None
    )
    vault_mapping = (
        vault_value if isinstance(vault_value, Mapping) else None
    )

    # Check BOTH top-level locked_v1_exists and vault.locked_v1_exists for conflicts.
    locked_candidates: list[Any] = []
    if is_mapping and "locked_v1_exists" in evidence:
        locked_candidates.append(evidence.get("locked_v1_exists"))
    if vault_mapping is not None and "locked_v1_exists" in vault_mapping:
        locked_candidates.append(vault_mapping.get("locked_v1_exists"))

    locked_valid = True
    locked_v1_exists = False
    if not locked_candidates:
        locked_valid = False
        issues.append("locked_v1_exists_missing")
    elif any(type(val) is not bool for val in locked_candidates):
        locked_valid = False
        issues.append("locked_v1_exists_invalid")
    elif len(set(locked_candidates)) > 1:
        locked_valid = False
        issues.append("locked_v1_exists_conflict")
    else:
        locked_v1_exists = bool(locked_candidates[0])

    # Check top-level and vault lock_state for conflicts.
    lock_state_candidates: list[str] = []
    if is_mapping and isinstance(evidence.get("lock_state"), str) and evidence["lock_state"].strip():
        lock_state_candidates.append(evidence["lock_state"].strip())
    if (
        vault_mapping is not None
        and isinstance(vault_mapping.get("lock_state"), str)
        and vault_mapping["lock_state"].strip()
    ):
        lock_state_candidates.append(vault_mapping["lock_state"].strip())

    lock_state_conflict = len(set(lock_state_candidates)) > 1
    if lock_state_conflict:
        issues.append("lock_state_conflict")
        lock_state = lock_state_candidates[0]
    elif lock_state_candidates:
        lock_state = lock_state_candidates[0]
    elif locked_v1_exists is False:
        lock_state = "LOCK1_NOT_SEALED_BLOCKED"
    else:
        lock_state = "UNKNOWN"

    evidence_status_raw = (
        evidence.get("status") if is_mapping else None
    )
    observed_status = (
        evidence_status_raw.strip()
        if isinstance(evidence_status_raw, str)
        else ""
    )
    status_allowed = observed_status in G6_ALLOWED_EVIDENCE_STATUSES
    if "status" not in missing_fields and not status_allowed:
        issues.append("status_unrecognized_or_invalid")

    if locked_valid and locked_v1_exists is True and lock_state != EXPECTED_VAULT_LOCK_STATE:
        issues.append("vault_lock_state_conflict")
    if observed_status == "SEALED" and lock_state != EXPECTED_VAULT_LOCK_STATE:
        issues.append("status_lock_state_conflict")
    if observed_status == "SEALED" and (not locked_valid or locked_v1_exists is not True):
        issues.append("status_vault_existence_conflict")

    # Manifest SHA-256 and structured physical vault verification required for SEALED (P0-02).
    # Standalone boolean vault_verified=True is NEVER accepted; ALL declared SHAs
    # (top-level, vault, and vault_verification) must agree, and vault_verification
    # must supply non-empty vault_dir AND manifest_path.
    declared_sha_raw: list[Any] = []
    if is_mapping and "sealed_r5_manifest_sha256" in evidence:
        declared_sha_raw.append(evidence.get("sealed_r5_manifest_sha256"))
    if vault_mapping is not None and "sealed_r5_manifest_sha256" in vault_mapping:
        declared_sha_raw.append(vault_mapping.get("sealed_r5_manifest_sha256"))

    manifest_sha_conflict = False
    manifest_sha_norm: str | None = None
    manifest_sha_valid = False
    if declared_sha_raw:
        if all(_is_valid_sha256_hex(s) for s in declared_sha_raw):
            norm_shas = {str(s).strip().lower() for s in declared_sha_raw}
            if len(norm_shas) == 1:
                manifest_sha_norm = next(iter(norm_shas))
                manifest_sha_valid = True
            else:
                manifest_sha_conflict = True
                issues.append("sealed_manifest_sha256_conflict")
        else:
            if len(declared_sha_raw) > 1:
                manifest_sha_conflict = True
                issues.append("sealed_manifest_sha256_conflict")

    raw_vv = (
        vault_verification
        if vault_verification is not None
        else (
            evidence.get("vault_verification")
            if is_mapping and "vault_verification" in evidence
            else None
        )
    )
    vv_mapping = raw_vv if isinstance(raw_vv, Mapping) else None
    vv_manifest_sha = (
        vv_mapping.get("manifest_sha256") if vv_mapping is not None else None
    )
    vv_manifest_sha_valid = _is_valid_sha256_hex(vv_manifest_sha)
    vv_manifest_sha_norm = (
        str(vv_manifest_sha).strip().lower() if vv_manifest_sha_valid else None
    )
    vv_vault_dir = (
        vv_mapping.get("vault_dir") if vv_mapping is not None else None
    )
    vv_vault_dir_valid = bool(
        isinstance(vv_vault_dir, str) and vv_vault_dir.strip()
    )
    vv_manifest_path = (
        vv_mapping.get("manifest_path") if vv_mapping is not None else None
    )
    vv_manifest_path_valid = bool(
        isinstance(vv_manifest_path, str) and vv_manifest_path.strip()
    )
    vv_runs = vv_mapping.get("runs") if vv_mapping is not None else None
    vv_runs_zero = bool(
        isinstance(vv_runs, Mapping)
        and all(
            _is_strict_int(vv_runs.get(k)) and vv_runs.get(k) == 0
            for k in required_run_keys
        )
    )
    vv_claims_false = bool(
        vv_mapping is not None
        and all(
            isinstance(vv_mapping.get(k), bool) and vv_mapping.get(k) is False
            for k in required_claim_keys
        )
    )
    vv_structural_ok = bool(
        vv_mapping is not None
        and vv_mapping.get("ok") is True
        and vv_mapping.get("lock_state") == EXPECTED_VAULT_LOCK_STATE
        and vv_mapping.get("all_files_exist") is True
        and vv_mapping.get("all_files_read_only") is True
        and vv_mapping.get("all_sha256_match") is True
        and _is_strict_int(vv_mapping.get("files_checked"))
        and int(vv_mapping["files_checked"]) >= 1
        and vv_manifest_sha_valid
        and vv_vault_dir_valid
        and vv_manifest_path_valid
        and vv_runs_zero
        and vv_claims_false
    )
    vv_sha_matches = bool(
        not manifest_sha_conflict
        and manifest_sha_norm is not None
        and vv_manifest_sha_norm is not None
        and vv_manifest_sha_norm == manifest_sha_norm
    )

    declared_vault_dirs: list[str] = []
    if is_mapping and isinstance(evidence.get("vault_dir"), str) and evidence["vault_dir"].strip():
        declared_vault_dirs.append(str(Path(evidence["vault_dir"].strip())))
    if vault_mapping is not None:
        for pkey in ("vault_dir", "locked_v1_dir", "path"):
            pval = vault_mapping.get(pkey)
            if isinstance(pval, str) and pval.strip():
                declared_vault_dirs.append(str(Path(pval.strip())))
    declared_manifest_paths: list[str] = []
    if is_mapping and isinstance(evidence.get("manifest_path"), str) and evidence["manifest_path"].strip():
        declared_manifest_paths.append(str(Path(evidence["manifest_path"].strip())))
    if vault_mapping is not None and isinstance(vault_mapping.get("manifest_path"), str) and vault_mapping["manifest_path"].strip():
        declared_manifest_paths.append(str(Path(vault_mapping["manifest_path"].strip())))

    vv_paths_match = True
    if declared_vault_dirs:
        if not vv_vault_dir_valid or len(set(declared_vault_dirs)) > 1:
            vv_paths_match = False
        else:
            norm_vv_dir = str(Path(str(vv_vault_dir).strip()))
            if any(d != norm_vv_dir for d in declared_vault_dirs):
                vv_paths_match = False
    if declared_manifest_paths:
        if not vv_manifest_path_valid or len(set(declared_manifest_paths)) > 1:
            vv_paths_match = False
        else:
            norm_vv_mpath = str(Path(str(vv_manifest_path).strip()))
            if any(mp != norm_vv_mpath for mp in declared_manifest_paths):
                vv_paths_match = False

    vault_verified_ok = bool(
        vv_structural_ok and vv_sha_matches and vv_paths_match
    )

    if observed_status == "SEALED" and not manifest_sha_valid:
        issues.append("sealed_manifest_sha256_missing_or_invalid")
    if observed_status == "SEALED" and vv_mapping is not None and not vv_manifest_path_valid:
        issues.append("vault_verification_manifest_path_missing")
    if observed_status == "SEALED" and vv_mapping is not None and manifest_sha_valid and vv_manifest_sha_valid and not vv_sha_matches:
        issues.append("vault_verification_manifest_sha256_mismatch")
    if observed_status == "SEALED" and vv_mapping is not None and not vv_paths_match:
        issues.append("vault_verification_path_mismatch")
    if observed_status == "SEALED" and not vault_verified_ok:
        issues.append("physical_vault_verification_missing_or_failed")

    integrity_ok = bool(
        is_mapping
        and not missing_fields
        and not field_type_issues
        and not issues
        and status_allowed
        and locked_valid
        and runs_verified
        and claim_flags_all_false
        and not missing_runs_keys
        and not claim_flags_missing_keys
        and not claim_flags_invalid_keys
    )
    can_seal = bool(
        integrity_ok
        and observed_status == "SEALED"
        and locked_v1_exists is True
        and lock_state == EXPECTED_VAULT_LOCK_STATE
        and manifest_sha_valid
        and vault_verified_ok
    )
    status = "SEALED" if can_seal else "BLOCKED"
    blocked = bool(status == "BLOCKED")
    return {
        "ok": bool(integrity_ok),
        "integrity_ok": bool(integrity_ok),
        "status": status,
        "observed_status": observed_status or None,
        "blocked": blocked,
        "lock_state": lock_state,
        "missing_fields": sorted(missing_fields),
        "runs": runs_output,
        "missing_runs_keys": missing_runs_keys,
        "runs_verified": bool(runs_verified),
        "claim_flags": claim_flags_copy,
        "claim_flags_all_false": bool(claim_flags_all_false),
        "claim_flags_missing_keys": sorted(claim_flags_missing_keys),
        "claim_flags_invalid_keys": sorted(claim_flags_invalid_keys),
        "locked_v1_exists": bool(locked_v1_exists),
        "sealed_manifest_sha256_valid": bool(manifest_sha_valid),
        "vault_verified": bool(vault_verified_ok),
        "issues": sorted(set(issues)),
        **CLAIM_FLAGS,
    }
