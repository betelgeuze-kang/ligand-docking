#!/usr/bin/env python3
"""Stage 2.5.8 W2 P0-3 post-hoc position dependency and abstention audit.

This module re-reads the frozen Stage 2.5.6 W2 (M56) and Stage 2.5.5 W2 (M55)
pair/position evidence without modifying any frozen artifact.  It performs three
separate jobs:

1. Preserve and verify the frozen pair-level denominators and labels.
2. Audit M56_P01 and M56_P02 position-level support, dependency,
   selection completeness, and abstention mechanics, linking their raw
   MMseqs2 alignment anchors to the frozen position evidence.
3. Compare post-hoc diagnostic policies R2-R5 against the frozen R0/R1
   behavior on existing controls, and record zero-failure Clopper-Pearson
   sample-size proposals.

The protocol in ``p0_3_preanalysis_protocol.json`` was committed before this
analysis (commit 24203bd6b7a525bc0b4f88464c09c1388ed30410) and explicitly marks
this work as post-hoc with no threshold tuning, no site reselection, and no
adoption of new official criteria.
"""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import io
import json
import math
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence


class AuditError(RuntimeError):
    """Raised when frozen-input, denominator, or integrity verification fails."""


REPO_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = (
    REPO_ROOT / "benchmarks" / "docking_search_v2" / "evidence" / "step11_stage2_5_8" / "w2"
)
M56_DIR = (
    REPO_ROOT / "benchmarks" / "docking_search_v2" / "evidence" / "step11_stage2_5_6" / "w2"
)
M55_DIR = (
    REPO_ROOT / "benchmarks" / "docking_search_v2" / "evidence" / "step11_stage2_5_5" / "w2"
)
ALIGNMENT_DIR = (
    Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5_6" / "w2" / "alignments"
)

PROTOCOL_JSON = EVIDENCE_DIR / "p0_3_preanalysis_protocol.json"
PROTOCOL_MD = EVIDENCE_DIR / "p0_3_preanalysis_protocol.md"
OUT_DEPENDENCY_JSON = EVIDENCE_DIR / "p0_3_dependency_audit.json"
OUT_POLICY_JSON = EVIDENCE_DIR / "p0_3_control_policy_comparison.json"
OUT_PAIR_TSV = EVIDENCE_DIR / "p0_3_pair_summary.tsv"
OUT_POSITION_TSV = EVIDENCE_DIR / "p0_3_position_metrics.tsv"
OUT_REPORT_MD = EVIDENCE_DIR / "p0_3_REPORT.ko.md"
OUT_MANIFEST_JSON = EVIDENCE_DIR / "p0_3_sha256_manifest.json"

TASK_ID = "P0-3"
STAGE = "Stage 2.5.8 W2"
BASE_COMMIT_AT_TASK_START = "8313b42173444d5d37fd662f85c8a3e2d6c8f4cd"
PROTOCOL_COMMIT = "24203bd6b7a525bc0b4f88464c09c1388ed30410"
P0_1_COMMIT = "fc6ed4e803d3509b826521f8d11435445de57088"
PROTOCOL_SHA256 = {
    "p0_3_preanalysis_protocol.json": "9ca559c95bcd0d5177cf30117c2a8fc1a5f2b705583fa95a009589acb254ba36",
    "p0_3_preanalysis_protocol.md": "1396c244e1661ea4110d22c1e11f18542cb9aef73bed9c8fc2d6e330f16de628",
}

SUPPORTED = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
UNKNOWN = "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
UNRESOLVED = "UNRESOLVED_DATA"
FOCUS_PAIR_IDS = ("M56_P01", "M56_P02")
PANELS = ("m56", "m55")

CALL_CLASS = {
    "SUPPORTED_DOMAIN_POCKET_OVERLAP": "supported",
    "PARTIAL_DOMAIN_POCKET_OVERLAP": "partial",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP": "aligned_no_pocket",
    "INDETERMINATE_WEAK_DOMAIN_POCKET": "weak_or_indeterminate",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT": "weak_or_indeterminate",
    "NO_DOMAIN_HIT": "no_domain_hit",
    "NONCONTACT_CANDIDATE_CHAIN": "noncontact",
    "UNRESOLVED_DATA": "weak_or_indeterminate",
}

CALL_SET_BY_CLASS = {
    "supported": "supported",
    "partial": "partial",
    "weak_or_indeterminate": "weak_or_indeterminate",
    "aligned_no_pocket": "aligned_no_pocket",
    "no_domain_hit": "no_domain_hit",
    "noncontact": "noncontact",
}

FROZEN_EXPECTED_RESULTS = {
    "m56": {"gate_pass": 6, "label_success": 4, "joint_success": 4},
    "m55": {"gate_pass": 15, "label_success": 13, "joint_success": 13},
    "combined": {"gate_pass": 21, "label_success": 17, "joint_success": 17},
}

FROZEN_INPUT_PATHS = {
    "m56_pre_registration.json": M56_DIR / "pre_registration.json",
    "m56_pair_results.tsv": M56_DIR / "pair_results.tsv",
    "m56_position_results.tsv": M56_DIR / "position_results.tsv",
    "m56_candidate_position_ledger.tsv": M56_DIR / "candidate_position_ledger.tsv",
    "m56_sha256_manifest.json": M56_DIR / "sha256_manifest.json",
    "m55_pre_registration.json": M55_DIR / "pre_registration.json",
    "m55_pair_results.tsv": M55_DIR / "pair_results.tsv",
    "m55_position_results.tsv": M55_DIR / "position_results.tsv",
    "m55_sha256_manifest.json": M55_DIR / "sha256_manifest.json",
}

OUTPUT_FILES = (
    OUT_DEPENDENCY_JSON,
    OUT_POLICY_JSON,
    OUT_PAIR_TSV,
    OUT_POSITION_TSV,
    OUT_REPORT_MD,
)
MANIFEST_MEMBER_NAMES = (
    "p0_3_preanalysis_protocol.json",
    "p0_3_preanalysis_protocol.md",
    "p0_3_dependency_audit.json",
    "p0_3_control_policy_comparison.json",
    "p0_3_pair_summary.tsv",
    "p0_3_position_metrics.tsv",
    "p0_3_REPORT.ko.md",
)

POLICY_DEFINITIONS = {
    "R0_frozen_gate_pass": "frozen pair_results.gate_pass",
    "R1_frozen_label_supported": (
        "observed_primary_label == SUPPORTED_DOMAIN_POCKET_OVERLAP"
    ),
    "R2_unanimous_selected_supported": (
        "all selected position calls are SUPPORTED_DOMAIN_POCKET_OVERLAP"
    ),
    "R3_any_selected_supported": (
        "at least one selected position call is SUPPORTED_DOMAIN_POCKET_OVERLAP"
    ),
    "R4_strict_majority_selected_supported": (
        "2 * n_supported_calls > n_selected_calls (ties are not positive)"
    ),
    "R5_frozen_gate_and_label_supported": (
        "gate_pass AND observed_primary_label == SUPPORTED_DOMAIN_POCKET_OVERLAP"
    ),
}
POLICY_NAMES = tuple(POLICY_DEFINITIONS)

SCOPE_DEFINITIONS = (
    ("combined_all", lambda f: True),
    ("m56_all", lambda f: f["panel"] == "m56"),
    ("m55_all", lambda f: f["panel"] == "m55"),
    ("combined_expected_positive", lambda f: f["expected_positive"]),
    ("combined_expected_nonpositive", lambda f: not f["expected_positive"]),
    ("combined_expected_unknown", lambda f: f["expected_unknown"]),
    (
        "combined_expected_definite_negative",
        lambda f: f["expected_definite_negative"],
    ),
    (
        "combined_rule_multiposition_positive_support",
        lambda f: f["success_rule_id"] == "multiposition_positive_support",
    ),
    (
        "combined_rule_exact_expected_call",
        lambda f: f["success_rule_id"] == "exact_expected_call",
    ),
)

PAIR_SUMMARY_COLUMNS = (
    "panel",
    "panel_id",
    "pair_id",
    "group",
    "pair_type",
    "success_rule_id",
    "expected_primary_call",
    "observed_primary_label",
    "observed_status",
    "observed_call",
    "gate_pass",
    "label_success",
    "joint_success",
    "expected_positive",
    "expected_unknown",
    "observed_abstention",
    "heterogeneous_selected_calls",
    "gate_pass_while_label_abstains",
    "query_pdb",
    "reference_pdb",
    "query_chain",
    "reference_chain",
    "query_sequence_id",
    "reference_sequence_id",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "query_site_count",
    "reference_site_count",
    "site_combinations_total",
    "site_combinations_evaluated",
    "selected_site_combination_count",
    "selected_position_rows",
    "n_selected_supported",
    "n_selected_uncertain",
    "n_selected_definite_negative",
    "n_selected_supported_fraction",
    "distinct_selected_call_count",
    "selected_call_counts",
    "naive_cartesian_combinations",
    "non_reused_one_to_one_site_pair_upper_bound",
    "pair_level_independent_upper_bound",
    "selected_rows_form_full_cartesian",
    "max_supported_share_query_site",
    "max_supported_share_reference_site",
    "max_single_cell_supported_share",
    "leave_one_query_site_flip_count",
    "leave_one_reference_site_flip_count",
    "leave_one_cell_flip_count",
    "cells_to_delete_for_uniform_any_call",
    "cells_to_delete_for_uniform_supported",
    "R0_frozen_gate_pass",
    "R1_frozen_label_supported",
    "R2_unanimous_selected_supported",
    "R3_any_selected_supported",
    "R4_strict_majority_selected_supported",
    "R5_frozen_gate_and_label_supported",
)

POSITION_SUMMARY_COLUMNS = (
    "panel",
    "panel_id",
    "pair_id",
    "group",
    "expected_primary_call",
    "observed_primary_label",
    "success_rule_id",
    "gate_pass",
    "label_success",
    "joint_success",
    "observed_abstention",
    "pair_position_id",
    "query_pdb",
    "reference_pdb",
    "query_site_key",
    "reference_site_key",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "query_chain",
    "reference_chain",
    "query_site_instance_id",
    "reference_site_instance_id",
    "position_status",
    "position_primary_call",
    "call_class",
    "is_supported",
    "is_uncertain",
    "is_definite_negative",
    "primary_pocket_overlap",
    "ca_rmsd_angstrom",
    "domain_structurally_supported",
    "alignment_fraction_resolved",
    "fraction_ca_within_5A",
    "n_resolved_ca_pairs",
    "query_contact_count",
    "reference_contact_count",
    "query_ligand_heavy_atoms",
    "reference_ligand_heavy_atoms",
    "n_both_contact",
    "chain_pairing_ambiguous",
    "unresolved_reason",
    "site_scope",
    "selected_for_primary",
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _canonical_json_bytes(payload: Any) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        + "\n"
    ).encode("utf-8")


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AuditError(f"cannot read JSON {path}: {exc}") from exc


def read_tsv(path: Path) -> list[dict[str, str]]:
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            if reader.fieldnames is None:
                raise AuditError(f"missing TSV header: {path}")
            if len(reader.fieldnames) != len(set(reader.fieldnames)):
                raise AuditError(f"duplicate TSV header in {path}")
            rows = list(reader)
    except OSError as exc:
        raise AuditError(f"cannot read TSV {path}: {exc}") from exc
    for index, row in enumerate(rows, start=2):
        if None in row:
            raise AuditError(f"extra TSV fields in {path} line {index}")
        if any(value is None for value in row.values()):
            raise AuditError(f"missing TSV fields in {path} line {index}")
    return rows


def _tsv_bytes(fieldnames: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer,
        fieldnames=list(fieldnames),
        delimiter="\t",
        lineterminator="\n",
        extrasaction="raise",
    )
    writer.writeheader()
    for row in rows:
        missing = [name for name in fieldnames if name not in row]
        if missing:
            raise AuditError(f"missing TSV columns: {missing}")
        writer.writerow({name: _tsv_cell(row[name]) for name in fieldnames})
    return buffer.getvalue().encode("utf-8")


def _tsv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        if not math.isfinite(value):
            raise AuditError(f"non-finite float in TSV output: {value!r}")
        return repr(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _strict_bool(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if value == "True":
        return True
    if value == "False":
        return False
    raise AuditError(f"non-boolean {field}: {value!r}")


def _optional_bool(value: Any, field: str) -> bool | None:
    if value is None or value == "":
        return None
    return _strict_bool(value, field)


def _strict_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise AuditError(f"boolean is not integer {field}: {value!r}")
    try:
        text = str(value).strip()
        if text == "" or any(ch in text for ch in ".eE"):
            raise ValueError(text)
        return int(text)
    except (TypeError, ValueError) as exc:
        raise AuditError(f"non-integer {field}: {value!r}") from exc


def _optional_int(value: Any, field: str) -> int | None:
    if value is None or value == "":
        return None
    return _strict_int(value, field)


def _strict_float(value: Any, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise AuditError(f"non-numeric {field}: {value!r}") from exc
    if not math.isfinite(result):
        raise AuditError(f"non-finite {field}: {value!r}")
    return result


def _optional_float(value: Any, field: str) -> float | None:
    if value is None or value == "":
        return None
    return _strict_float(value, field)


def _require_column(row: Mapping[str, Any], field: str, context: str) -> Any:
    if field not in row:
        raise AuditError(f"missing column {field!r} in {context}")
    return row[field]


def _clean_required(row: Mapping[str, Any], field: str, context: str) -> str:
    value = _require_column(row, field, context)
    if not isinstance(value, str) or value == "":
        raise AuditError(f"empty/non-string {field!r} in {context}: {value!r}")
    return value


def load_protocol(path: Path = PROTOCOL_JSON) -> dict[str, Any]:
    expected = PROTOCOL_SHA256[path.name]
    actual = sha256_file(path)
    if actual != expected:
        raise AuditError(
            f"protocol hash mismatch for {path.name}: expected {expected}, got {actual}"
        )
    protocol = load_json(path)
    if not isinstance(protocol, dict):
        raise AuditError("protocol JSON is not an object")
    for key in (
        "fixed_denominators",
        "dependency_metric_definitions",
        "control_policy_comparison",
        "abstention_audit_definitions",
        "independent_validation_sample_conditions_proposed",
        "stop_failure_and_abstention_conditions",
    ):
        if key not in protocol:
            raise AuditError(f"protocol missing key {key!r}")
    return protocol


def _verify_upstream_manifest(manifest_path: Path, evidence_dir: Path) -> None:
    manifest = load_json(manifest_path)
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise AuditError(f"upstream manifest has no files: {manifest_path}")
    for entry in files:
        rel = entry.get("path")
        if not isinstance(rel, str) or rel.startswith("/") or ".." in Path(rel).parts:
            raise AuditError(f"unsafe upstream manifest path: {rel!r}")
        target = evidence_dir / rel
        if not target.is_file():
            raise AuditError(f"upstream manifest file missing: {target}")
        if target.stat().st_size != int(entry["bytes"]):
            raise AuditError(f"upstream manifest byte mismatch: {target}")
        if sha256_file(target) != entry["sha256"]:
            raise AuditError(f"upstream manifest hash mismatch: {target}")


def verify_frozen_inputs(protocol: Mapping[str, Any]) -> dict[str, str]:
    frozen = protocol["frozen_inputs"]
    observed: dict[str, str] = {}
    for key, path in FROZEN_INPUT_PATHS.items():
        if key not in frozen:
            raise AuditError(f"protocol lacks frozen input hash for {key}")
        actual = sha256_file(path)
        expected = frozen[key]
        if actual != expected:
            raise AuditError(
                f"frozen input mismatch {key}: expected {expected}, observed {actual}"
            )
        observed[key] = actual
    _verify_upstream_manifest(M56_DIR / "sha256_manifest.json", M56_DIR)
    _verify_upstream_manifest(M55_DIR / "sha256_manifest.json", M55_DIR)
    return observed


def load_controls() -> dict[str, dict[str, Any]]:
    controls: dict[str, dict[str, Any]] = {}
    for panel, directory in (("m56", M56_DIR), ("m55", M55_DIR)):
        controls[panel] = {
            "pairs": read_tsv(directory / "pair_results.tsv"),
            "positions": read_tsv(directory / "position_results.tsv"),
            "pre_registration": load_json(directory / "pre_registration.json"),
        }
    return controls


def _diagnostic_consensus(calls: Sequence[str]) -> str:
    if not calls:
        return UNRESOLVED
    unique = set(calls)
    if len(unique) == 1:
        return next(iter(unique))
    return UNKNOWN


def _normalize_pair_row(row: Mapping[str, Any], context: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    string_fields = (
        "panel_id",
        "pair_id",
        "group",
        "pair_type",
        "query_pdb",
        "reference_pdb",
        "query_chain",
        "reference_chain",
        "query_sequence_id",
        "reference_sequence_id",
        "query_target_ligand_ccd",
        "reference_target_ligand_ccd",
        "success_rule_id",
        "expected_primary_call",
        "observed_primary_label",
        "observed_call",
        "observed_status",
        "selected_site_calls",
    )
    for field in string_fields:
        out[field] = _clean_required(row, field, context)
    int_fields = (
        "query_sequence_length",
        "reference_sequence_length",
        "query_site_count",
        "reference_site_count",
        "site_combinations_total",
        "site_combinations_evaluated",
        "selected_site_combination_count",
    )
    for field in int_fields:
        out[field] = _strict_int(_require_column(row, field, context), field)
    out["gate_pass"] = _strict_bool(_require_column(row, "gate_pass", context), "gate_pass")
    out["frozen_baseline_preserved"] = _strict_bool(
        _require_column(row, "frozen_baseline_preserved", context),
        "frozen_baseline_preserved",
    )
    return out


def _normalize_position_row(row: Mapping[str, Any], context: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    string_fields = (
        "panel_id",
        "pair_id",
        "pair_position_id",
        "query_site_key",
        "reference_site_key",
        "query_pdb",
        "reference_pdb",
        "query_target_ligand_ccd",
        "reference_target_ligand_ccd",
        "query_chain",
        "reference_chain",
        "position_status",
        "position_primary_call",
        "site_scope",
        "query_site_instance_id",
        "reference_site_instance_id",
        "query_contact_residues",
        "reference_contact_residues",
    )
    for field in string_fields:
        out[field] = _clean_required(row, field, context)
    unresolved_reason = _require_column(row, "unresolved_reason", context)
    if not isinstance(unresolved_reason, str):
        raise AuditError(f"non-string unresolved_reason in {context}")
    out["unresolved_reason"] = unresolved_reason
    call = out["position_primary_call"]
    if call not in CALL_CLASS:
        raise AuditError(f"unclassified position call {call!r} at {context}")
    out["call_class"] = CALL_CLASS[call]
    out["call_set"] = CALL_SET_BY_CLASS[out["call_class"]]
    out["selected_for_primary"] = _strict_bool(
        _require_column(row, "selected_for_primary", context), "selected_for_primary"
    )
    out["chain_pairing_ambiguous"] = _strict_bool(
        _require_column(row, "chain_pairing_ambiguous", context),
        "chain_pairing_ambiguous",
    )
    out["domain_structurally_supported"] = _optional_bool(
        _require_column(row, "domain_structurally_supported", context),
        "domain_structurally_supported",
    )
    int_fields = (
        "query_contact_count",
        "reference_contact_count",
        "query_ligand_heavy_atoms",
        "reference_ligand_heavy_atoms",
        "n_both_contact",
        "n_resolved_ca_pairs",
    )
    for field in int_fields:
        out[field] = _optional_int(_require_column(row, field, context), field)
    float_fields = (
        "primary_pocket_overlap",
        "legacy_pocket_overlap",
        "ca_rmsd_angstrom",
        "alignment_fraction_resolved",
        "fraction_ca_within_5A",
    )
    for field in float_fields:
        out[field] = _optional_float(_require_column(row, field, context), field)
    out["legacy_call"] = _require_column(row, "legacy_call", context)
    return out


def _validate_pair_gate(
    pair: Mapping[str, Any], selected_rows: Sequence[Mapping[str, Any]]
) -> bool:
    rule = pair["success_rule_id"]
    expected = pair["expected_primary_call"]
    observed = pair["observed_primary_label"]
    calls = [row["position_primary_call"] for row in selected_rows]
    if rule == "exact_expected_call":
        gate = observed == expected
    elif rule == "multiposition_positive_support":
        all_evaluated = (
            pair["site_combinations_evaluated"] == pair["site_combinations_total"]
        )
        any_supported = any(call == SUPPORTED for call in calls)
        all_supported = bool(calls) and all(call == SUPPORTED for call in calls)
        unknown_ambiguous = pair["observed_status"] == UNKNOWN
        gate = all_evaluated and any_supported and (all_supported or unknown_ambiguous)
    else:
        raise AuditError(f"unknown success rule {rule!r} for {pair['pair_id']}")
    if pair["gate_pass"] is not gate:
        raise AuditError(
            f"gate_pass inconsistency for {pair['pair_id']}: "
            f"frozen={pair['gate_pass']}, recomputed={gate}"
        )
    return gate


def _pair_fact(
    panel: str,
    pair: Mapping[str, Any],
    selected_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    calls = [row["position_primary_call"] for row in selected_rows]
    call_counts = dict(sorted(Counter(calls).items()))
    class_counts = Counter(row["call_class"] for row in selected_rows)
    n_selected = len(selected_rows)
    n_supported = class_counts.get("supported", 0)
    n_partial = class_counts.get("partial", 0)
    n_weak = class_counts.get("weak_or_indeterminate", 0)
    n_uncertain = n_partial + n_weak
    n_definite_negative = (
        class_counts.get("aligned_no_pocket", 0)
        + class_counts.get("no_domain_hit", 0)
        + class_counts.get("noncontact", 0)
    )
    if n_selected == 0:
        raise AuditError(f"no selected position rows for {pair['pair_id']}")
    expected_positive = pair["expected_primary_call"] == SUPPORTED
    expected_unknown = pair["expected_primary_call"].startswith("UNKNOWN_")
    expected_definite_negative = (
        not expected_positive and not expected_unknown
    )
    observed_abstention = (
        pair["observed_primary_label"].startswith("UNKNOWN_")
        or pair["observed_status"].startswith("UNKNOWN_")
        or pair["observed_call"] == UNRESOLVED
    )
    label_success = pair["observed_primary_label"] == pair["expected_primary_call"]
    joint_success = pair["gate_pass"] and label_success
    heterogeneous = len(call_counts) > 1
    gate_pass_while_label_abstains = pair["gate_pass"] and pair[
        "observed_primary_label"
    ].startswith("UNKNOWN_")
    fact: dict[str, Any] = {
        "panel": panel,
        "panel_id": pair["panel_id"],
        "pair_id": pair["pair_id"],
        "group": pair["group"],
        "pair_type": pair["pair_type"],
        "success_rule_id": pair["success_rule_id"],
        "expected_primary_call": pair["expected_primary_call"],
        "observed_primary_label": pair["observed_primary_label"],
        "observed_call": pair["observed_call"],
        "observed_status": pair["observed_status"],
        "gate_pass": pair["gate_pass"],
        "label_success": label_success,
        "joint_success": joint_success,
        "expected_positive": expected_positive,
        "expected_nonpositive": not expected_positive,
        "expected_unknown": expected_unknown,
        "expected_definite_negative": expected_definite_negative,
        "observed_abstention": observed_abstention,
        "observed_label_is_unknown": pair["observed_primary_label"].startswith("UNKNOWN_"),
        "heterogeneous_selected_calls": heterogeneous,
        "gate_pass_while_label_abstains": gate_pass_while_label_abstains,
        "query_pdb": pair["query_pdb"],
        "reference_pdb": pair["reference_pdb"],
        "query_chain": pair["query_chain"],
        "reference_chain": pair["reference_chain"],
        "query_sequence_id": pair["query_sequence_id"],
        "reference_sequence_id": pair["reference_sequence_id"],
        "query_sequence_length": pair["query_sequence_length"],
        "reference_sequence_length": pair["reference_sequence_length"],
        "query_target_ligand_ccd": pair["query_target_ligand_ccd"],
        "reference_target_ligand_ccd": pair["reference_target_ligand_ccd"],
        "query_site_count": pair["query_site_count"],
        "reference_site_count": pair["reference_site_count"],
        "site_combinations_total": pair["site_combinations_total"],
        "site_combinations_evaluated": pair["site_combinations_evaluated"],
        "selected_site_combination_count": pair["selected_site_combination_count"],
        "selected_position_rows": n_selected,
        "n_selected_supported": n_supported,
        "n_selected_partial": n_partial,
        "n_selected_weak_or_indeterminate": n_weak,
        "n_selected_uncertain": n_uncertain,
        "n_selected_definite_negative": n_definite_negative,
        "n_selected_supported_fraction": n_supported / n_selected,
        "n_selected_uncertain_fraction": n_uncertain / n_selected,
        "distinct_selected_call_count": len(call_counts),
        "selected_call_counts": call_counts,
        "class_counts": dict(sorted(class_counts.items())),
        "frozen_baseline_preserved": pair["frozen_baseline_preserved"],
    }
    return fact


def analyze_controls(
    controls: Mapping[str, Mapping[str, Any]],
    protocol: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate every frozen pair/position row and return derived facts."""

    expected_den = protocol["fixed_denominators"]
    pair_facts: dict[str, dict[str, Any]] = {}
    selected_rows_by_pair: dict[str, list[dict[str, Any]]] = {}
    all_rows_by_pair: dict[str, list[dict[str, Any]]] = {}
    normalized_pairs: dict[str, dict[str, Any]] = {}
    facts_by_panel: dict[str, list[dict[str, Any]]] = {}
    selected_rows_by_panel: dict[str, list[dict[str, Any]]] = {}
    reference_data: dict[str, Any] = {}

    for panel in PANELS:
        raw_pairs = controls[panel]["pairs"]
        raw_positions = controls[panel]["positions"]
        if not isinstance(raw_pairs, list) or not isinstance(raw_positions, list):
            raise AuditError(f"{panel}: pairs/positions must be lists")
        seen_pair_ids: set[str] = set()
        panel_pairs: dict[str, dict[str, Any]] = {}
        for raw_pair in raw_pairs:
            pair = _normalize_pair_row(raw_pair, f"{panel} pair")
            pid = pair["pair_id"]
            if pid in seen_pair_ids:
                raise AuditError(f"duplicate pair_id {pid}")
            seen_pair_ids.add(pid)
            panel_pairs[pid] = pair
            normalized_pairs[pid] = pair
        if len(panel_pairs) != len(raw_pairs):
            raise AuditError(f"{panel}: pair count mismatch after normalization")

        raw_by_pair: dict[str, list[dict[str, Any]]] = defaultdict(list)
        seen_position_ids: set[str] = set()
        for raw_pos in raw_positions:
            pos = _normalize_position_row(raw_pos, f"{panel} position")
            ppid = pos["pair_position_id"]
            if ppid in seen_position_ids:
                raise AuditError(f"duplicate pair_position_id {ppid}")
            seen_position_ids.add(ppid)
            pid = pos["pair_id"]
            if pid not in panel_pairs:
                raise AuditError(f"{panel}: position references unknown pair {pid}")
            raw_by_pair[pid].append(pos)

        panel_facts: list[dict[str, Any]] = []
        panel_selected_rows: list[dict[str, Any]] = []
        for pid in sorted(panel_pairs):
            pair = panel_pairs[pid]
            rows = sorted(raw_by_pair.get(pid, []), key=lambda r: r["pair_position_id"])
            if not rows:
                raise AuditError(f"{panel}: no position rows for {pid}")
            if len(rows) != pair["site_combinations_total"]:
                raise AuditError(
                    f"{panel}: position row count {len(rows)} != "
                    f"site_combinations_total {pair['site_combinations_total']} for {pid}"
                )
            if pair["site_combinations_evaluated"] != pair["site_combinations_total"]:
                # Frozen controls all evaluated every combination; missing evaluation
                # is a closed failure condition.
                raise AuditError(
                    f"{panel}: not every site combination evaluated for {pid}: "
                    f"{pair['site_combinations_evaluated']}/"
                    f"{pair['site_combinations_total']}"
                )
            selected = [r for r in rows if r["selected_for_primary"]]
            if len(selected) != pair["selected_site_combination_count"]:
                raise AuditError(
                    f"{panel}: selected_for_primary count {len(selected)} != "
                    f"pair selected_site_combination_count "
                    f"{pair['selected_site_combination_count']} for {pid}"
                )
            if not selected:
                raise AuditError(f"{panel}: no selected_for_primary rows for {pid}")
            qkeys = sorted({r["query_site_key"] for r in rows})
            rkeys = sorted({r["reference_site_key"] for r in rows})
            if len(qkeys) != pair["query_site_count"]:
                raise AuditError(
                    f"{panel}: query site count {len(qkeys)} != "
                    f"{pair['query_site_count']} for {pid}"
                )
            if len(rkeys) != pair["reference_site_count"]:
                raise AuditError(
                    f"{panel}: reference site count {len(rkeys)} != "
                    f"{pair['reference_site_count']} for {pid}"
                )
            combos = [(r["query_site_key"], r["reference_site_key"]) for r in rows]
            if len(set(combos)) != len(combos):
                raise AuditError(f"{panel}: duplicate site combination in {pid}")
            if len(combos) != pair["query_site_count"] * pair["reference_site_count"]:
                raise AuditError(
                    f"{panel}: Cartesian site coverage mismatch for {pid}: "
                    f"rows={len(combos)}, q*r="
                    f"{pair['query_site_count'] * pair['reference_site_count']}"
                )
            for row in rows:
                for field in (
                    "query_pdb",
                    "reference_pdb",
                    "query_target_ligand_ccd",
                    "reference_target_ligand_ccd",
                ):
                    if row[field] != pair[field]:
                        raise AuditError(
                            f"{panel}: row {row['pair_position_id']} field {field} "
                            f"mismatch with pair {pid}"
                        )
            calls = [r["position_primary_call"] for r in selected]
            consensus = _diagnostic_consensus(calls)
            if consensus != pair["observed_primary_label"]:
                raise AuditError(
                    f"{panel}: observed_primary_label consensus mismatch for {pid}: "
                    f"selected_calls={calls}, consensus={consensus}, "
                    f"frozen={pair['observed_primary_label']}"
                )
            _validate_pair_gate(pair, selected)
            # Frozen baseline preservation flag must remain true.
            if pair["frozen_baseline_preserved"] is not True:
                raise AuditError(f"{panel}: frozen_baseline_preserved is false for {pid}")
            # Validate focus/standard field semantics on every selected row where
            # threshold fields are present.
            for row in selected:
                _validate_position_threshold_fields(row)
            fact = _pair_fact(panel, pair, selected)
            panel_facts.append(fact)
            pair_facts[pid] = fact
            selected_rows_by_pair[pid] = selected
            all_rows_by_pair[pid] = rows
            panel_selected_rows.extend(selected)

        if len(panel_facts) != expected_den[panel]["pair_records"]:
            raise AuditError(
                f"{panel}: pair record count {len(panel_facts)} != "
                f"{expected_den[panel]['pair_records']}"
            )
        if len(raw_positions) != expected_den[panel]["position_rows"]:
            raise AuditError(
                f"{panel}: position row count {len(raw_positions)} != "
                f"{expected_den[panel]['position_rows']}"
            )
        n_selected_true = sum(1 for r in raw_positions if _strict_bool(
            _require_column(r, "selected_for_primary", f"{panel} raw position"),
            "selected_for_primary",
        ))
        n_selected_false = len(raw_positions) - n_selected_true
        if n_selected_true != expected_den[panel]["selected_for_primary_true"]:
            raise AuditError(f"{panel}: selected true count mismatch")
        if n_selected_false != expected_den[panel]["selected_for_primary_false"]:
            raise AuditError(f"{panel}: selected false count mismatch")
        unique_pairs = {
            tuple(sorted((f["query_pdb"], f["reference_pdb"]))) for f in panel_facts
        }
        if len(unique_pairs) != expected_den[panel]["unique_pdb_pairs"]:
            raise AuditError(
                f"{panel}: unique PDB pair count {len(unique_pairs)} != "
                f"{expected_den[panel]['unique_pdb_pairs']}"
            )
        expected_counts = dict(sorted(Counter(
            f["expected_primary_call"] for f in panel_facts
        ).items()))
        if expected_counts != expected_den[panel]["expected_label_counts"]:
            raise AuditError(
                f"{panel}: expected_label_counts mismatch: {expected_counts} != "
                f"{expected_den[panel]['expected_label_counts']}"
            )
        success_counts = dict(sorted(Counter(
            f["success_rule_id"] for f in panel_facts
        ).items()))
        if success_counts != expected_den[panel]["success_rule_counts"]:
            raise AuditError(
                f"{panel}: success_rule_counts mismatch: {success_counts} != "
                f"{expected_den[panel]['success_rule_counts']}"
            )
        facts_by_panel[panel] = panel_facts
        selected_rows_by_panel[panel] = panel_selected_rows
        reference_data[panel] = {
            "pairs": panel_pairs,
            "rows_by_pair": all_rows_by_pair,
            "selected_rows_by_pair": selected_rows_by_pair,
        }
        # Validate panel-specific M56 focus counts in the frozen denominator block.
        if panel == "m56":
            focus_expected = expected_den["m56"].get("focus_pairs", {})
            for fpid, counts in focus_expected.items():
                if fpid not in pair_facts:
                    raise AuditError(f"missing focus pair {fpid}")
                fact = pair_facts[fpid]
                if (
                    fact["query_site_count"] != counts["query_site_count"]
                    or fact["reference_site_count"] != counts["reference_site_count"]
                    or fact["selected_position_rows"] != counts["selected_position_rows"]
                ):
                    raise AuditError(f"focus pair denominator mismatch for {fpid}")

    all_facts = [
        f
        for panel in PANELS
        for f in sorted(facts_by_panel[panel], key=lambda item: item["pair_id"])
    ]
    combined_expected = expected_den["combined_controls"]
    computed_combined = {
        "pair_records": len(all_facts),
        "expected_positive_pairs": sum(f["expected_positive"] for f in all_facts),
        "expected_nonpositive_pairs": sum(
            f["expected_nonpositive"] for f in all_facts
        ),
        "expected_nonpositive_split": {
            "expected_unknown_abstention": sum(
                f["expected_unknown"] for f in all_facts
            ),
            "expected_definite_negative": sum(
                f["expected_definite_negative"] for f in all_facts
            ),
        },
        "multiposition_positive_support_pairs": sum(
            f["success_rule_id"] == "multiposition_positive_support" for f in all_facts
        ),
        "exact_expected_call_pairs": sum(
            f["success_rule_id"] == "exact_expected_call" for f in all_facts
        ),
        "selected_position_rows": sum(
            len(selected_rows_by_panel[p]) for p in PANELS
        ),
    }
    for key, value in computed_combined.items():
        if combined_expected.get(key) != value:
            raise AuditError(
                f"combined denominator mismatch {key}: "
                f"protocol={combined_expected.get(key)!r}, computed={value!r}"
            )
    return {
        "pair_facts": pair_facts,
        "facts_by_panel": facts_by_panel,
        "all_facts": all_facts,
        "selected_rows_by_pair": selected_rows_by_pair,
        "all_rows_by_pair": all_rows_by_pair,
        "pairs_by_id": normalized_pairs,
        "panel_reference": reference_data,
        "computed_combined_denominators": computed_combined,
    }


def _validate_position_threshold_fields(row: Mapping[str, Any]) -> None:
    call = row["position_primary_call"]
    overlap = row["primary_pocket_overlap"]
    rmsd = row["ca_rmsd_angstrom"]
    domain = row["domain_structurally_supported"]
    if call == SUPPORTED:
        if overlap is None or rmsd is None or domain is None:
            raise AuditError(
                f"supported row missing numeric threshold field: {row['pair_position_id']}"
            )
        # Supported classification requires structural domain support and >=0.5
        # pocket overlap; record rather than silently accept inconsistent fields.
        if domain is not True or overlap < 0.5:
            raise AuditError(
                f"supported row contradicts domain/overlap threshold: "
                f"{row['pair_position_id']} domain={domain}, overlap={overlap}"
            )
    if call == "INDETERMINATE_WEAK_DOMAIN_POCKET":
        if overlap is None or rmsd is None or domain is None:
            raise AuditError(
                f"indeterminate row missing numeric threshold field: "
                f"{row['pair_position_id']}"
            )
        if domain is not False or overlap < 0.5:
            raise AuditError(
                f"indeterminate row contradicts threshold fields: "
                f"{row['pair_position_id']}"
            )
    # Any non-blank numeric field must already have parsed as a finite value in
    # _normalize_position_row; here we also reject missing threshold numbers on
    # other evaluated overlap-bearing calls when fields exist in a broken state.
    if call in (
        "PARTIAL_DOMAIN_POCKET_OVERLAP",
        "WEAK_DOMAIN_NO_POCKET_SUPPORT",
        "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    ):
        if overlap is None or rmsd is None:
            raise AuditError(
                f"evaluated row missing numeric threshold field: "
                f"{row['pair_position_id']}"
            )


def _marginal_entries(
    cells: Sequence[Mapping[str, Any]], key: str
) -> list[dict[str, Any]]:
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for cell in cells:
        grouped[cell[key]].append(cell)
    result = []
    for site in sorted(grouped):
        site_cells = grouped[site]
        supported = sum(c["call"] == SUPPORTED for c in site_cells)
        result.append(
            {
                "site_key": site,
                "total_cells": len(site_cells),
                "supported_cells": supported,
                "supported_fraction": supported / len(site_cells),
            }
        )
    return result


def _leave_one_group(
    cells: Sequence[Mapping[str, Any]],
    key: str,
    frozen_label: str,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for site in sorted({c[key] for c in cells}):
        remaining = [c for c in cells if c[key] != site]
        calls = [c["call"] for c in remaining]
        consensus = _diagnostic_consensus(calls)
        supported = sum(call == SUPPORTED for call in calls)
        entries.append(
            {
                "removed_site_key": site,
                "remaining_cells": len(remaining),
                "remaining_supported_cells": supported,
                "remaining_supported_fraction": (
                    supported / len(remaining) if remaining else None
                ),
                "diagnostic_consensus_label": consensus,
                "frozen_label_flip": consensus != frozen_label,
            }
        )
    return entries


def compute_dependency_metrics(
    pair: Mapping[str, Any],
    selected_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Compute dependency diagnostics from one pair's selected cells."""

    if not selected_rows:
        raise AuditError(f"no selected rows for dependency metrics: {pair['pair_id']}")
    frozen_label = pair["observed_primary_label"]
    cells = []
    for row in sorted(selected_rows, key=lambda r: r["pair_position_id"]):
        cells.append(
            {
                "pair_position_id": row["pair_position_id"],
                "q_site_key": row["query_site_key"],
                "r_site_key": row["reference_site_key"],
                "call": row["position_primary_call"],
                "call_class": row["call_class"],
            }
        )
    call_counts = dict(sorted(Counter(c["call"] for c in cells).items()))
    class_counts = dict(sorted(Counter(c["call_class"] for c in cells).items()))
    n = len(cells)
    n_supported = class_counts.get("supported", 0)
    q_sites = sorted({c["q_site_key"] for c in cells})
    r_sites = sorted({c["r_site_key"] for c in cells})
    q_count = pair["query_site_count"]
    r_count = pair["reference_site_count"]
    full_cartesian = len(cells) == q_count * r_count
    if full_cartesian:
        expected_combos = {(q, r) for q in q_sites for r in r_sites}
        actual_combos = {(c["q_site_key"], c["r_site_key"]) for c in cells}
        full_cartesian = expected_combos == actual_combos
    query_marginals = _marginal_entries(cells, "q_site_key")
    reference_marginals = _marginal_entries(cells, "r_site_key")
    max_q_supported = max((m["supported_cells"] for m in query_marginals), default=0)
    max_r_supported = max(
        (m["supported_cells"] for m in reference_marginals), default=0
    )
    max_single_cell_supported = 1 if n_supported else 0
    q_share = max_q_supported / n_supported if n_supported else 0.0
    r_share = max_r_supported / n_supported if n_supported else 0.0
    cell_share = max_single_cell_supported / n_supported if n_supported else 0.0
    query_loo = _leave_one_group(cells, "q_site_key", frozen_label)
    reference_loo = _leave_one_group(cells, "r_site_key", frozen_label)
    cell_loo_fractions: list[float] = []
    cell_loo_flips: list[dict[str, Any]] = []
    for removed_id in sorted(c["pair_position_id"] for c in cells):
        remaining = [c for c in cells if c["pair_position_id"] != removed_id]
        calls = [c["call"] for c in remaining]
        consensus = _diagnostic_consensus(calls)
        supported = sum(call == SUPPORTED for call in calls)
        fraction = supported / len(remaining) if remaining else None
        if fraction is not None:
            cell_loo_fractions.append(fraction)
        if consensus != frozen_label:
            cell_loo_flips.append(
                {
                    "removed_pair_position_id": removed_id,
                    "remaining_cells": len(remaining),
                    "remaining_supported_cells": supported,
                    "remaining_supported_fraction": fraction,
                    "diagnostic_consensus_label": consensus,
                }
            )
    max_call_count = max(call_counts.values()) if call_counts else 0
    cells_to_delete_any = n - max_call_count if call_counts else None
    cells_to_delete_supported = n - n_supported
    return {
        "pair_id": pair["pair_id"],
        "pair_level_independent_unit": 1,
        "query_site_count_pair_row": q_count,
        "reference_site_count_pair_row": r_count,
        "selected_unique_query_site_count": len(q_sites),
        "selected_unique_reference_site_count": len(r_sites),
        "selected_rows_form_full_cartesian": full_cartesian,
        "naive_cartesian_combinations": q_count * r_count,
        "non_reused_one_to_one_site_pair_upper_bound": min(q_count, r_count),
        "pair_level_independent_upper_bound": 1,
        "n_selected_position_rows": n,
        "selected_call_counts": call_counts,
        "selected_class_counts": class_counts,
        "n_supported_cells": n_supported,
        "n_unsupported_cells": n - n_supported,
        "selected_supported_fraction": n_supported / n,
        "distinct_call_count": len(call_counts),
        "heterogeneous_selected_calls": len(call_counts) > 1,
        "site_reuse": {
            "cells_per_query_site_if_full_cartesian": r_count,
            "cells_per_reference_site_if_full_cartesian": q_count,
            "query_site_reuse_factor": r_count,
            "reference_site_reuse_factor": q_count,
            "selected_cells_per_query_site_observed": (
                n / len(q_sites) if q_sites else None
            ),
            "selected_cells_per_reference_site_observed": (
                n / len(r_sites) if r_sites else None
            ),
        },
        "row_and_column_marginals": {
            "query_sites": query_marginals,
            "reference_sites": reference_marginals,
        },
        "support_axis_concentration": {
            "max_supported_cells_in_one_query_site": max_q_supported,
            "max_supported_cells_in_one_reference_site": max_r_supported,
            "query_site_share": q_share,
            "reference_site_share": r_share,
            "max_single_cell_supported_share": cell_share,
        },
        "leave_one_query_site_out": query_loo,
        "leave_one_query_site_flip_count": sum(
            int(entry["frozen_label_flip"]) for entry in query_loo
        ),
        "leave_one_reference_site_out": reference_loo,
        "leave_one_reference_site_flip_count": sum(
            int(entry["frozen_label_flip"]) for entry in reference_loo
        ),
        "leave_one_cell_out": {
            "min_remaining_supported_fraction": (
                min(cell_loo_fractions) if cell_loo_fractions else None
            ),
            "max_remaining_supported_fraction": (
                max(cell_loo_fractions) if cell_loo_fractions else None
            ),
            "flip_count": len(cell_loo_flips),
            "flipping_cells": cell_loo_flips,
        },
        "cell_removal_counts": {
            "cells_to_delete_for_uniform_any_call": cells_to_delete_any,
            "cells_to_delete_for_uniform_supported": cells_to_delete_supported,
            "cells_needing_support_for_all_supported": cells_to_delete_supported,
        },
        "frozen_label": frozen_label,
        "diagnostic_consensus_label": _diagnostic_consensus(
            [c["call"] for c in cells]
        ),
    }


def _read_single_fasta(path: Path) -> tuple[str, str]:
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(lines) != 2 or not lines[0].startswith(">"):
        raise AuditError(f"expected one-record FASTA: {path}")
    return lines[0][1:], lines[1]


def _validate_anchor_record(
    anchor: Mapping[str, Any],
    pair: Mapping[str, Any],
    expected_hashes: Mapping[str, str],
) -> None:
    required_keys = {
        "pair_id",
        "expected_sha256",
        "observed_sha256",
        "all_sha256_verified",
        "original",
        "extended",
        "consistency_with_frozen_pair_row",
    }
    if not set(anchor).issuperset(required_keys):
        raise AuditError(f"anchor record missing keys for {pair['pair_id']}")
    if anchor["pair_id"] != pair["pair_id"]:
        raise AuditError(f"anchor pair mismatch: {anchor['pair_id']} != {pair['pair_id']}")
    if dict(anchor["expected_sha256"]) != dict(expected_hashes):
        raise AuditError(f"anchor expected hashes differ from protocol for {pair['pair_id']}")
    if dict(anchor["observed_sha256"]) != dict(expected_hashes):
        raise AuditError(f"anchor observed hashes differ for {pair['pair_id']}")
    if anchor["all_sha256_verified"] is not True:
        raise AuditError(f"anchor not verified for {pair['pair_id']}")
    original = anchor["original"]
    extended = anchor["extended"]
    if extended["aligned_columns"] != extended["aligned_query_length"]:
        raise AuditError("anchor aligned query length mismatch")
    if extended["aligned_columns"] != extended["aligned_reference_length"]:
        raise AuditError("anchor aligned reference length mismatch")
    if extended["aligned_columns"] != original["alnlen"]:
        raise AuditError("anchor alnlen mismatch")
    if extended["aligned_query_length"] != len(extended["aligned_query_sequence"]):
        raise AuditError("stored aligned query sequence length mismatch")
    if extended["aligned_reference_length"] != len(extended["aligned_reference_sequence"]):
        raise AuditError("stored aligned reference sequence length mismatch")
    checks = {}
    field_pairs = (
        ("alignment_fident", original["fident"], "float"),
        ("alignment_alnlen", original["alnlen"], "int"),
        ("alignment_qstart", original["qstart"], "int"),
        ("alignment_qend", original["qend"], "int"),
        ("alignment_tstart", original["tstart"], "int"),
        ("alignment_tend", original["tend"], "int"),
        ("alignment_evalue", original["evalue"], "float"),
        ("alignment_bits", original["bits"], "float"),
    )
    for pair_field, anchor_value, kind in field_pairs:
        if pair_field not in pair:
            continue
        if kind == "float":
            matches = math.isclose(
                _strict_float(pair[pair_field], pair_field),
                float(anchor_value),
                rel_tol=1e-9,
                abs_tol=1e-12,
            )
        else:
            matches = _strict_int(pair[pair_field], pair_field) == int(anchor_value)
        checks[pair_field] = bool(matches)
        if not matches:
            raise AuditError(
                f"anchor mismatch {pair_field} for {pair['pair_id']}: "
                f"pair={pair[pair_field]!r}, anchor={anchor_value!r}"
            )
    stored_checks = anchor["consistency_with_frozen_pair_row"]
    for field, match in checks.items():
        if stored_checks.get(field) is not match:
            raise AuditError(f"stored anchor check differs for {field}")
    # Internal alignment arithmetic must be self-consistent.
    if (
        extended["identical_columns"] + extended["mismatch_columns"]
        != extended["paired_residue_columns"]
    ):
        raise AuditError("anchor identical/mismatch counts inconsistent")
    if (
        extended["paired_residue_columns"] + extended["gap_columns"]
        != extended["aligned_columns"]
    ):
        raise AuditError("anchor gap counts inconsistent")
    if extended["aligned_query_length"] != len(extended["aligned_query_sequence"]):
        raise AuditError("anchor query length inconsistent")
    if extended["aligned_reference_length"] != len(
        extended["aligned_reference_sequence"]
    ):
        raise AuditError("anchor reference length inconsistent")
    if extended["aligned_identity_fraction"] != (
        extended["identical_columns"] / extended["aligned_columns"]
    ):
        raise AuditError("anchor identity fraction inconsistent")
    if abs(
        extended["aligned_identity_fraction"] - original["fident"]
    ) > 0.0015:
        raise AuditError("anchor identity differs from reported fident")


def extract_alignment_anchor(
    pair_id: str,
    expected_hashes: Mapping[str, str],
    pair: Mapping[str, Any],
    alignment_dir: Path = ALIGNMENT_DIR,
) -> dict[str, Any]:
    """Verify and summarize the raw alignment files for one focus pair."""

    directory = alignment_dir / pair_id
    required_files = ("query.fasta", "reference.fasta", "original.tsv", "extended.tsv")
    observed: dict[str, str] = {}
    for filename in required_files:
        path = directory / filename
        if not path.is_file():
            raise AuditError(f"missing local raw alignment anchor: {path}")
        actual = sha256_file(path)
        expected = expected_hashes[filename]
        if actual != expected:
            raise AuditError(
                f"raw alignment hash mismatch {path}: expected {expected}, got {actual}"
            )
        observed[filename] = actual
    query_header, query_seq = _read_single_fasta(directory / "query.fasta")
    reference_header, reference_seq = _read_single_fasta(
        directory / "reference.fasta"
    )
    original_rows = [
        line.split("\t")
        for line in (directory / "original.tsv").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    extended_rows = [
        line.split("\t")
        for line in (directory / "extended.tsv").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(original_rows) != 1 or len(original_rows[0]) != 10:
        raise AuditError(f"unexpected original.tsv shape for {pair_id}")
    if len(extended_rows) != 1 or len(extended_rows[0]) != 14:
        raise AuditError(f"unexpected extended.tsv shape for {pair_id}")
    original_fields = original_rows[0]
    extended_fields = extended_rows[0]
    if original_fields[:10] != extended_fields[:10]:
        raise AuditError(f"original/extended summary columns differ for {pair_id}")
    original = {
        "query_id": original_fields[0],
        "target_id": original_fields[1],
        "fident": _strict_float(original_fields[2], "fident"),
        "alnlen": _strict_int(original_fields[3], "alnlen"),
        "qstart": _strict_int(original_fields[4], "qstart"),
        "qend": _strict_int(original_fields[5], "qend"),
        "tstart": _strict_int(original_fields[6], "tstart"),
        "tend": _strict_int(original_fields[7], "tend"),
        "evalue": _strict_float(original_fields[8], "evalue"),
        "bits": _strict_float(original_fields[9], "bits"),
    }
    qseq = extended_fields[10]
    tseq = extended_fields[11]
    aligned_q = extended_fields[12]
    aligned_t = extended_fields[13]
    if qseq != query_seq:
        raise AuditError(f"extended query sequence does not match query.fasta: {pair_id}")
    if tseq != reference_seq:
        raise AuditError(
            f"extended reference sequence does not match reference.fasta: {pair_id}"
        )
    if qseq[original["qstart"] - 1 : original["qend"]].replace("-", "") != aligned_q.replace("-", ""):
        raise AuditError(f"aligned query coordinates inconsistent for {pair_id}")
    if tseq[original["tstart"] - 1 : original["tend"]].replace("-", "") != aligned_t.replace("-", ""):
        raise AuditError(f"aligned reference coordinates inconsistent for {pair_id}")
    if len(aligned_q) != len(aligned_t) or len(aligned_q) != original["alnlen"]:
        raise AuditError(f"aligned sequence length inconsistency for {pair_id}")
    paired = 0
    identical = 0
    mismatches = 0
    gaps = 0
    for a, b in zip(aligned_q, aligned_t):
        if a == "-" or b == "-":
            gaps += 1
        else:
            paired += 1
            if a == b:
                identical += 1
            else:
                mismatches += 1
    if paired + gaps != len(aligned_q):
        raise AuditError(f"alignment column accounting failed for {pair_id}")
    if paired != identical + mismatches:
        raise AuditError(f"alignment mismatch accounting failed for {pair_id}")
    identity_fraction = identical / len(aligned_q)
    if abs(identity_fraction - original["fident"]) > 0.0015:
        raise AuditError(
            f"extended alignment identity {identity_fraction} differs from "
            f"reported fident {original['fident']} for {pair_id}"
        )
    consistency: dict[str, bool] = {}
    for field, anchor_value, kind in (
        ("alignment_fident", original["fident"], "float"),
        ("alignment_alnlen", original["alnlen"], "int"),
        ("alignment_qstart", original["qstart"], "int"),
        ("alignment_qend", original["qend"], "int"),
        ("alignment_tstart", original["tstart"], "int"),
        ("alignment_tend", original["tend"], "int"),
        ("alignment_evalue", original["evalue"], "float"),
        ("alignment_bits", original["bits"], "float"),
        ("alignment_original_rows", 1, "int"),
        ("alignment_extended_rows", 1, "int"),
    ):
        if field not in pair:
            continue
        if kind == "float":
            matched = math.isclose(
                _strict_float(pair[field], field),
                float(anchor_value),
                rel_tol=1e-9,
                abs_tol=1e-12,
            )
        else:
            matched = _strict_int(pair[field], field) == int(anchor_value)
        consistency[field] = bool(matched)
        if not matched:
            raise AuditError(
                f"raw anchor disagrees with frozen pair {field} for {pair_id}"
            )
    anchor = {
        "pair_id": pair_id,
        "alignment_files": list(required_files),
        "expected_sha256": dict(expected_hashes),
        "observed_sha256": observed,
        "all_sha256_verified": True,
        "query_fasta_header": query_header,
        "reference_fasta_header": reference_header,
        "query_fasta_sequence_length": len(query_seq),
        "reference_fasta_sequence_length": len(reference_seq),
        "original": original,
        "extended": {
            "extended_rows": 1,
            "query_full_sequence_length": len(qseq),
            "reference_full_sequence_length": len(tseq),
            "aligned_query_length": len(aligned_q),
            "aligned_reference_length": len(aligned_t),
            "aligned_columns": len(aligned_q),
            "paired_residue_columns": paired,
            "gap_columns": gaps,
            "identical_columns": identical,
            "mismatch_columns": mismatches,
            "aligned_identity_fraction": identity_fraction,
            "identity_fraction_abs_diff_from_reported": abs(
                identity_fraction - original["fident"]
            ),
            "aligned_query_sequence": aligned_q,
            "aligned_reference_sequence": aligned_t,
        },
        "consistency_with_frozen_pair_row": consistency,
    }
    _validate_anchor_record(anchor, pair, expected_hashes)
    return anchor


def _numeric_stats(values: Iterable[float | None]) -> dict[str, Any]:
    parsed = [value for value in values if value is not None]
    if not parsed:
        return {"n": 0, "min": None, "max": None}
    return {"n": len(parsed), "min": min(parsed), "max": max(parsed)}


def _focus_position_view(row: Mapping[str, Any]) -> dict[str, Any]:
    call = row["position_primary_call"]
    call_class = row["call_class"]
    return {
        "pair_position_id": row["pair_position_id"],
        "query_site_key": row["query_site_key"],
        "reference_site_key": row["reference_site_key"],
        "query_site_instance_id": row["query_site_instance_id"],
        "reference_site_instance_id": row["reference_site_instance_id"],
        "query_chain": row["query_chain"],
        "reference_chain": row["reference_chain"],
        "query_target_ligand_ccd": row["query_target_ligand_ccd"],
        "reference_target_ligand_ccd": row["reference_target_ligand_ccd"],
        "position_status": row["position_status"],
        "position_primary_call": call,
        "call_class": call_class,
        "is_supported": call_class == "supported",
        "is_uncertain": call_class in ("partial", "weak_or_indeterminate"),
        "is_definite_negative": call_class
        in ("aligned_no_pocket", "no_domain_hit", "noncontact"),
        "primary_pocket_overlap": row["primary_pocket_overlap"],
        "ca_rmsd_angstrom": row["ca_rmsd_angstrom"],
        "domain_structurally_supported": row["domain_structurally_supported"],
        "alignment_fraction_resolved": row["alignment_fraction_resolved"],
        "fraction_ca_within_5A": row["fraction_ca_within_5A"],
        "n_resolved_ca_pairs": row["n_resolved_ca_pairs"],
        "query_contact_count": row["query_contact_count"],
        "reference_contact_count": row["reference_contact_count"],
        "query_contact_residues": row["query_contact_residues"],
        "reference_contact_residues": row["reference_contact_residues"],
        "query_ligand_heavy_atoms": row["query_ligand_heavy_atoms"],
        "reference_ligand_heavy_atoms": row["reference_ligand_heavy_atoms"],
        "n_both_contact": row["n_both_contact"],
        "chain_pairing_ambiguous": row["chain_pairing_ambiguous"],
        "unresolved_reason": row["unresolved_reason"],
        "site_scope": row["site_scope"],
        "selected_for_primary": row["selected_for_primary"],
    }


def build_focus_audit(
    pair_id: str,
    analysis: Mapping[str, Any],
    protocol: Mapping[str, Any],
    pre_registration: Mapping[str, Any],
    anchor_records: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    pair = analysis["pairs_by_id"][pair_id]
    fact = analysis["pair_facts"][pair_id]
    selected = analysis["selected_rows_by_pair"][pair_id]
    all_rows = analysis["all_rows_by_pair"][pair_id]
    expected_focus = protocol["fixed_denominators"]["m56"]["focus_pairs"][pair_id]
    if len(all_rows) != expected_focus["selected_position_rows"]:
        raise AuditError(f"focus row count mismatch for {pair_id}")
    if len(selected) != len(all_rows):
        raise AuditError(f"focus pair contains unselected rows: {pair_id}")
    if fact["expected_primary_call"] != SUPPORTED:
        raise AuditError(f"focus pair expected label changed: {pair_id}")
    if fact["success_rule_id"] != "multiposition_positive_support":
        raise AuditError(f"focus pair success rule changed: {pair_id}")
    if fact["observed_primary_label"] != UNKNOWN:
        raise AuditError(f"focus pair observed label changed: {pair_id}")
    if fact["observed_status"] != UNKNOWN:
        raise AuditError(f"focus pair observed status changed: {pair_id}")
    if fact["gate_pass"] is not True:
        raise AuditError(f"focus pair gate_pass changed: {pair_id}")
    if fact["n_selected_supported"] != (6 if pair_id == "M56_P01" else 3):
        raise AuditError(f"focus pair supported count changed: {pair_id}")
    dependency = compute_dependency_metrics(pair, selected)
    if not dependency["selected_rows_form_full_cartesian"]:
        raise AuditError(f"focus pair selected rows not Cartesian-complete: {pair_id}")
    thresholds = pre_registration.get("evaluation_protocol", {}).get(
        "fixed_thresholds", {}
    )
    if not thresholds:
        raise AuditError("M56 pre-registration lacks fixed_thresholds")
    ca_rmsd_max = _strict_float(
        thresholds["ca_rmsd_max_angstrom"], "ca_rmsd_max_angstrom"
    )
    pocket_overlap_min = _strict_float(
        thresholds["pocket_overlap_supported_min"], "pocket_overlap_supported_min"
    )
    if callable(anchor_records):
        anchor = anchor_records(pair_id)
    else:
        anchor = anchor_records[pair_id]
    _validate_anchor_record(
        anchor, pair, protocol["frozen_inputs"]["raw_alignment_anchors"][pair_id]
    )
    views = [_focus_position_view(row) for row in selected]
    supported_views = [v for v in views if v["is_supported"]]
    uncertain_views = [v for v in views if v["is_uncertain"]]
    overlap_all = [v["primary_pocket_overlap"] for v in views]
    if any(value is None for value in overlap_all):
        raise AuditError(f"missing pocket overlap in focus pair {pair_id}")
    all_overlaps_ge_threshold = all(
        value is not None and value >= pocket_overlap_min for value in overlap_all
    )
    if not all_overlaps_ge_threshold:
        raise AuditError(f"focus pair overlap below supported threshold: {pair_id}")
    supported_domain_values = {v["domain_structurally_supported"] for v in supported_views}
    uncertain_domain_values = {v["domain_structurally_supported"] for v in uncertain_views}
    supported_rmsd = [v["ca_rmsd_angstrom"] for v in supported_views]
    uncertain_rmsd = [v["ca_rmsd_angstrom"] for v in uncertain_views]
    if any(value is None for value in supported_rmsd + uncertain_rmsd):
        raise AuditError(f"missing CA RMSD in focus pair {pair_id}")
    supported_rmsd_stats = _numeric_stats(supported_rmsd)
    uncertain_rmsd_stats = _numeric_stats(uncertain_rmsd)
    threshold_separation = bool(
        supported_rmsd_stats["max"] is not None
        and uncertain_rmsd_stats["min"] is not None
        and supported_rmsd_stats["max"] <= ca_rmsd_max
        and uncertain_rmsd_stats["min"] > ca_rmsd_max
    )
    if supported_domain_values != {True} or uncertain_domain_values != {False}:
        raise AuditError(f"domain support does not separate focus calls: {pair_id}")
    if not threshold_separation:
        raise AuditError(f"CA RMSD threshold does not separate focus calls: {pair_id}")
    query_sites = sorted({row["query_site_key"] for row in selected})
    reference_sites = sorted({row["reference_site_key"] for row in selected})
    if len(query_sites) != expected_focus["query_site_count"]:
        raise AuditError(f"focus query site count mismatch: {pair_id}")
    if len(reference_sites) != expected_focus["reference_site_count"]:
        raise AuditError(f"focus reference site count mismatch: {pair_id}")
    call_counts = dict(sorted(Counter(v["position_primary_call"] for v in views).items()))
    uncertain_call_counts = dict(
        sorted(Counter(v["position_primary_call"] for v in uncertain_views).items())
    )
    supported_call_counts = dict(
        sorted(Counter(v["position_primary_call"] for v in supported_views).items())
    )
    selection_audit = {
        "query_site_count": expected_focus["query_site_count"],
        "reference_site_count": expected_focus["reference_site_count"],
        "cartesian_combination_count": (
            expected_focus["query_site_count"] * expected_focus["reference_site_count"]
        ),
        "total_position_rows": len(all_rows),
        "selected_for_primary_rows": len(selected),
        "unselected_rows": len(all_rows) - len(selected),
        "all_rows_selected_for_primary": len(all_rows) == len(selected),
        "all_cartesian_combinations_present": True,
        "all_position_rows_evaluated": all(
            row["position_status"].startswith("OK_") for row in all_rows
        ),
        "site_or_combination_reselection_observed": False,
        "selection_rule": (
            "All pre-registered Cartesian query-site x reference-site combinations "
            "retained; selected_for_primary true for every row."
        ),
        "query_site_keys": query_sites,
        "reference_site_keys": reference_sites,
    }
    if not selection_audit["all_position_rows_evaluated"]:
        raise AuditError(f"focus row not OK_EVALUATED: {pair_id}")
    gate_mechanism = {
        "success_rule_id": fact["success_rule_id"],
        "gate_pass": fact["gate_pass"],
        "observed_primary_label": fact["observed_primary_label"],
        "observed_status": fact["observed_status"],
        "all_physical_site_combinations_evaluated": (
            pair["site_combinations_evaluated"] == pair["site_combinations_total"]
        ),
        "at_least_one_selected_supported": fact["n_selected_supported"] > 0,
        "all_selected_supported": fact["n_selected_supported"] == fact["selected_position_rows"],
        "pair_status_unknown_ambiguous_ligand_position": fact["observed_status"] == UNKNOWN,
        "selected_calls_heterogeneous": fact["heterogeneous_selected_calls"],
        "gate_pass_because_unknown_status_branch": bool(
            fact["gate_pass"]
            and fact["heterogeneous_selected_calls"]
            and fact["observed_status"] == UNKNOWN
        ),
        "frozen_gate_rule_evaluated_without_modification": True,
    }
    abstention = {
        "observed_primary_label_is_abstention": fact["observed_primary_label"].startswith(
            "UNKNOWN_"
        ),
        "selected_call_counts": call_counts,
        "supported_selected_count": len(supported_views),
        "supported_selected_fraction": len(supported_views) / len(views),
        "uncertain_selected_count": len(uncertain_views),
        "uncertain_selected_fraction": len(uncertain_views) / len(views),
        "uncertain_call_counts": uncertain_call_counts,
        "supported_call_counts": supported_call_counts,
        "heterogeneous_position_calls": fact["heterogeneous_selected_calls"],
        "all_selected_pocket_overlaps_ge_supported_threshold": all_overlaps_ge_threshold,
        "supported_threshold_pocket_overlap_supported_min": pocket_overlap_min,
        "pocket_overlap_stats_supported": _numeric_stats(
            [v["primary_pocket_overlap"] for v in supported_views]
        ),
        "pocket_overlap_stats_uncertain": _numeric_stats(
            [v["primary_pocket_overlap"] for v in uncertain_views]
        ),
        "domain_structurally_supported_values_supported": sorted(
            str(value) for value in supported_domain_values
        ),
        "domain_structurally_supported_values_uncertain": sorted(
            str(value) for value in uncertain_domain_values
        ),
        "ca_rmsd_stats_supported": supported_rmsd_stats,
        "ca_rmsd_stats_uncertain": uncertain_rmsd_stats,
        "frozen_ca_rmsd_max_angstrom": ca_rmsd_max,
        "threshold_separates_supported_and_uncertain": threshold_separation,
        "all_supported_chain_pairing_ambiguous": sorted(
            {v["chain_pairing_ambiguous"] for v in supported_views}
        ),
        "all_uncertain_chain_pairing_ambiguous": sorted(
            {v["chain_pairing_ambiguous"] for v in uncertain_views}
        ),
        "mechanism_summary": (
            "All selected combinations pass the frozen pocket-overlap threshold, "
            "so the split between SUPPORTED and INDETERMINATE_WEAK_DOMAIN_POCKET "
            "is driven by domain structural support / CA RMSD crossing the frozen "
            "4.0 A threshold. Heterogeneous selected calls produce the frozen "
            "UNKNOWN_AMBIGUOUS_LIGAND_POSITION pair label, while the frozen "
            "multiposition_positive_support gate passes through its unknown-status "
            "branch because at least one selected call is SUPPORTED."
        ),
        "post_hoc_diagnostic_only": True,
    }
    return {
        "pair_id": pair_id,
        "frozen_pair_summary": fact,
        "site_combination_matrix": views,
        "position_selection_audit": selection_audit,
        "dependency_metrics": dependency,
        "gate_and_abstention_mechanism": {
            "gate": gate_mechanism,
            "abstention": abstention,
        },
        "raw_alignment_anchor": anchor,
        "frozen_position_evidence_links": {
            "position_source_file": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/position_results.tsv",
            "pair_source_file": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pair_results.tsv",
            "pair_position_ids": [row["pair_position_id"] for row in selected],
            "source_sha256_from_protocol": {
                "position_results.tsv": protocol["frozen_inputs"][
                    "m56_position_results.tsv"
                ],
                "pair_results.tsv": protocol["frozen_inputs"]["m56_pair_results.tsv"],
                "pre_registration.json": protocol["frozen_inputs"][
                    "m56_pre_registration.json"
                ],
            },
            "anchor_sha256": dict(anchor["observed_sha256"]),
        },
    }


def _policy_predictions(fact: Mapping[str, Any]) -> dict[str, bool]:
    n = fact["selected_position_rows"]
    supported = fact["n_selected_supported"]
    gate = fact["gate_pass"]
    label_supported = fact["observed_primary_label"] == SUPPORTED
    return {
        "R0_frozen_gate_pass": gate,
        "R1_frozen_label_supported": label_supported,
        "R2_unanimous_selected_supported": n > 0 and supported == n,
        "R3_any_selected_supported": supported > 0,
        "R4_strict_majority_selected_supported": 2 * supported > n,
        "R5_frozen_gate_and_label_supported": gate and label_supported,
    }


def _comparison_row(
    policy: str,
    scope: str,
    facts: Sequence[Mapping[str, Any]],
    predictions: Mapping[str, bool],
) -> dict[str, Any]:
    expected_positive_n = sum(f["expected_positive"] for f in facts)
    expected_nonpositive_n = sum(f["expected_nonpositive"] for f in facts)
    tp = sum(
        f["expected_positive"] and predictions[f["pair_id"]] for f in facts
    )
    fn = sum(
        f["expected_positive"] and not predictions[f["pair_id"]] for f in facts
    )
    fp = sum(
        f["expected_nonpositive"] and predictions[f["pair_id"]] for f in facts
    )
    tn = sum(
        f["expected_nonpositive"] and not predictions[f["pair_id"]] for f in facts
    )
    if tp + fn != expected_positive_n or fp + tn != expected_nonpositive_n:
        raise AuditError(f"policy confusion matrix denominator mismatch {policy}/{scope}")
    denominator_zero = []
    if expected_positive_n == 0:
        sensitivity = None
        denominator_zero.append("sensitivity")
    else:
        sensitivity = tp / expected_positive_n
    if expected_nonpositive_n == 0:
        false_positive_rate = None
        denominator_zero.append("false_positive_rate")
    else:
        false_positive_rate = fp / expected_nonpositive_n
    return {
        "policy": policy,
        "scope": scope,
        "n_pairs": len(facts),
        "expected_positive_n": expected_positive_n,
        "expected_nonpositive_n": expected_nonpositive_n,
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": tn,
        "sensitivity": sensitivity,
        "false_positive_rate": false_positive_rate,
        "fp_on_expected_unknown": sum(
            f["expected_unknown"] and predictions[f["pair_id"]] for f in facts
        ),
        "fp_on_expected_definite_negative": sum(
            f["expected_definite_negative"] and predictions[f["pair_id"]]
            for f in facts
        ),
        "fn_observed_unknown": sum(
            f["expected_positive"]
            and not predictions[f["pair_id"]]
            and f["observed_abstention"]
            for f in facts
        ),
        "fn_observed_definite_negative": sum(
            f["expected_positive"]
            and not predictions[f["pair_id"]]
            and not f["observed_abstention"]
            for f in facts
        ),
        "denominator_zero": sorted(denominator_zero),
    }


def build_policy_payload(
    all_facts: Sequence[Mapping[str, Any]],
    protocol: Mapping[str, Any],
) -> dict[str, Any]:
    predictions_by_pair = {
        fact["pair_id"]: _policy_predictions(fact) for fact in all_facts
    }
    comparisons: list[dict[str, Any]] = []
    for policy in POLICY_NAMES:
        predictions = {
            pid: values[policy] for pid, values in predictions_by_pair.items()
        }
        for scope, selector in SCOPE_DEFINITIONS:
            sub_facts = [fact for fact in all_facts if selector(fact)]
            comparisons.append(
                _comparison_row(policy, scope, sub_facts, predictions)
            )
    pair_rows = []
    for fact in sorted(
        all_facts, key=lambda item: (PANELS.index(item["panel"]), item["pair_id"])
    ):
        row = {
            "panel": fact["panel"],
            "pair_id": fact["pair_id"],
            "success_rule_id": fact["success_rule_id"],
            "expected_primary_call": fact["expected_primary_call"],
            "observed_primary_label": fact["observed_primary_label"],
            "expected_positive": fact["expected_positive"],
            "expected_unknown": fact["expected_unknown"],
            "expected_definite_negative": fact["expected_definite_negative"],
            "n_selected_position_rows": fact["selected_position_rows"],
            "n_selected_supported": fact["n_selected_supported"],
        }
        row.update(predictions_by_pair[fact["pair_id"]])
        pair_rows.append(row)
    return {
        "schema_id": "betelgeuze.step11_stage2_5_8_w2_p0_3_control_policy_comparison/1.0.0",
        "task_id": TASK_ID,
        "stage": STAGE,
        "status": "POST_HOC_DIAGNOSTIC_ONLY_NOT_OFFICIAL_CRITERION",
        "protocol_commit": PROTOCOL_COMMIT,
        "scope_statement": {
            "post_hoc": True,
            "no_threshold_tuning": True,
            "no_site_or_combination_reselection": True,
            "no_official_rule_replacement": True,
            "alternative_policies_R2_R5_are_proposals_only": True,
            "frozen_results_R0_R1_preserved": True,
        },
        "policies": {
            name: {
                "definition": definition,
                "official_criterion": False,
                "adopted": False,
            }
            for name, definition in POLICY_DEFINITIONS.items()
        },
        "evaluation_denominators": protocol["control_policy_comparison"][
            "evaluation_denominators"
        ],
        "comparisons": comparisons,
        "pair_policy_predictions": pair_rows,
        "interpretation_boundary": (
            "R0 and R1 are the frozen observed gate/label results. R2-R5 are "
            "post-hoc diagnostics evaluated on the same frozen controls after "
            "the Stage 2.5.7 review; none is adopted as an official criterion, "
            "and no threshold or selected-site set was changed."
        ),
    }


def build_abstention_payload(
    all_facts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    strata: dict[str, list[Mapping[str, Any]]] = {
        "m56": [f for f in all_facts if f["panel"] == "m56"],
        "m55": [f for f in all_facts if f["panel"] == "m55"],
        "combined": list(all_facts),
        "multiposition_positive_support": [
            f for f in all_facts if f["success_rule_id"] == "multiposition_positive_support"
        ],
        "exact_expected_call": [
            f for f in all_facts if f["success_rule_id"] == "exact_expected_call"
        ],
    }
    result: dict[str, Any] = {}
    for name, facts in strata.items():
        observed_abstention = [f for f in facts if f["observed_abstention"]]
        expected_abstention = [f for f in facts if f["expected_unknown"]]
        gate_while_abstain = [f for f in facts if f["gate_pass_while_label_abstains"]]
        unexpected_abstention = [
            f for f in facts if f["observed_abstention"] and not f["expected_unknown"]
        ]
        expected_missed = [
            f for f in facts if f["expected_unknown"] and not f["observed_abstention"]
        ]
        n_selected = sum(f["selected_position_rows"] for f in facts)
        n_supported = sum(f["n_selected_supported"] for f in facts)
        n_uncertain = sum(f["n_selected_uncertain"] for f in facts)
        n_definite_negative = sum(
            f["n_selected_definite_negative"] for f in facts
        )
        result[name] = {
            "pair_count": len(facts),
            "expected_positive_n": sum(f["expected_positive"] for f in facts),
            "expected_nonpositive_n": sum(f["expected_nonpositive"] for f in facts),
            "expected_unknown_n": len(expected_abstention),
            "expected_definite_negative_n": sum(
                f["expected_definite_negative"] for f in facts
            ),
            "gate_pass_n": sum(f["gate_pass"] for f in facts),
            "gate_fail_n": sum(not f["gate_pass"] for f in facts),
            "label_success_n": sum(f["label_success"] for f in facts),
            "label_mismatch_n": sum(not f["label_success"] for f in facts),
            "joint_success_n": sum(f["joint_success"] for f in facts),
            "joint_failure_n": sum(not f["joint_success"] for f in facts),
            "observed_abstention_n": len(observed_abstention),
            "observed_abstention_pair_ids": [f["pair_id"] for f in observed_abstention],
            "expected_abstention_n": len(expected_abstention),
            "expected_abstention_preserved_n": sum(
                f["observed_abstention"] for f in expected_abstention
            ),
            "expected_abstention_preserved_pair_ids": [
                f["pair_id"] for f in expected_abstention if f["observed_abstention"]
            ],
            "expected_abstention_missed_n": len(expected_missed),
            "expected_abstention_missed_pair_ids": [
                f["pair_id"] for f in expected_missed
            ],
            "unexpected_abstention_n": len(unexpected_abstention),
            "unexpected_abstention_pair_ids": [
                f["pair_id"] for f in unexpected_abstention
            ],
            "heterogeneous_selected_calls_n": sum(
                f["heterogeneous_selected_calls"] for f in facts
            ),
            "heterogeneous_selected_calls_pair_ids": [
                f["pair_id"] for f in facts if f["heterogeneous_selected_calls"]
            ],
            "gate_pass_while_label_abstains_n": len(gate_while_abstain),
            "gate_pass_while_label_abstains_pair_ids": [
                f["pair_id"] for f in gate_while_abstain
            ],
            "selected_position_rows": n_selected,
            "selected_supported_positions": n_supported,
            "selected_uncertain_positions": n_uncertain,
            "selected_definite_negative_positions": n_definite_negative,
            "selected_supported_fraction": (
                n_supported / n_selected if n_selected else None
            ),
            "selected_uncertain_fraction": (
                n_uncertain / n_selected if n_selected else None
            ),
        }
    return result


def zero_failure_sensitivity_lower_bound(
    n: int, *, two_sided: bool = True, confidence: float = 0.95
) -> float:
    if n <= 0:
        return 0.0
    alpha = (1.0 - confidence) / 2.0 if two_sided else (1.0 - confidence)
    return alpha ** (1.0 / n)


def zero_failure_fp_upper_bound(
    n: int, *, two_sided: bool = True, confidence: float = 0.95
) -> float:
    if n <= 0:
        return 1.0
    alpha = (1.0 - confidence) / 2.0 if two_sided else (1.0 - confidence)
    return 1.0 - alpha ** (1.0 / n)


def min_n_zero_failure_sensitivity(
    target: float, *, two_sided: bool = True, confidence: float = 0.95
) -> int:
    n = 1
    while zero_failure_sensitivity_lower_bound(
        n, two_sided=two_sided, confidence=confidence
    ) < target:
        n += 1
        if n > 10_000_000:
            raise AuditError("failed to bracket sample size")
    return n


def min_n_zero_failure_fp(
    target: float, *, two_sided: bool = True, confidence: float = 0.95
) -> int:
    n = 1
    while zero_failure_fp_upper_bound(
        n, two_sided=two_sided, confidence=confidence
    ) > target:
        n += 1
        if n > 10_000_000:
            raise AuditError("failed to bracket sample size")
    return n


def validate_zero_failure_proposals(protocol: Mapping[str, Any]) -> dict[str, Any]:
    proposal = protocol["independent_validation_sample_conditions_proposed"]
    expected = proposal["clopper_pearson_zero_failure_bounds"]
    computed = {
        "one_sided_95_lower_ge_0.90_min_n": min_n_zero_failure_sensitivity(
            0.90, two_sided=False
        ),
        "one_sided_95_lower_ge_0.95_min_n": min_n_zero_failure_sensitivity(
            0.95, two_sided=False
        ),
        "two_sided_95_lower_ge_0.90_min_n": min_n_zero_failure_sensitivity(
            0.90, two_sided=True
        ),
        "two_sided_95_lower_ge_0.95_min_n": min_n_zero_failure_sensitivity(
            0.95, two_sided=True
        ),
        "one_sided_95_upper_le_0.10_min_n": min_n_zero_failure_fp(
            0.10, two_sided=False
        ),
        "one_sided_95_upper_le_0.05_min_n": min_n_zero_failure_fp(
            0.05, two_sided=False
        ),
        "two_sided_95_upper_le_0.10_min_n": min_n_zero_failure_fp(
            0.10, two_sided=True
        ),
        "two_sided_95_upper_le_0.05_min_n": min_n_zero_failure_fp(
            0.05, two_sided=True
        ),
    }
    if computed != expected:
        raise AuditError(
            f"Clopper-Pearson zero-failure minima disagree with protocol: "
            f"computed={computed}, protocol={expected}"
        )
    return {
        "status": proposal["status"],
        "unit_requirement": proposal["unit_requirement"],
        "clopper_pearson_zero_failure_bounds_protocol": expected,
        "clopper_pearson_zero_failure_bounds_recomputed": computed,
        "recomputed_matches_protocol": True,
        "proposed_minimums": proposal["proposed_minimums"],
        "official_criterion": False,
        "adopted": False,
    }


def run_tamper_counterexamples(
    controls: Mapping[str, Mapping[str, Any]],
    protocol: Mapping[str, Any],
) -> list[dict[str, Any]]:
    cases: list[tuple[str, str, Callable[[dict[str, Any], dict[str, Any]], None]]] = []

    def find_pos(data: dict[str, Any], pid: str = "M56_P01") -> dict[str, Any]:
        for row in data["m56"]["positions"]:
            if row["pair_id"] == pid and row["selected_for_primary"] == "True":
                return row
        raise AuditError(f"tamper fixture cannot find {pid}")

    def find_pair(data: dict[str, Any], pid: str = "M56_P01") -> dict[str, Any]:
        for row in data["m56"]["pairs"]:
            if row["pair_id"] == pid:
                return row
        raise AuditError(f"tamper fixture cannot find pair {pid}")

    def remove_selected_position(data: dict[str, Any], proto: dict[str, Any]) -> None:
        del proto
        row = find_pos(data)
        data["m56"]["positions"].remove(row)

    def duplicate_position(data: dict[str, Any], proto: dict[str, Any]) -> None:
        del proto
        row = copy.deepcopy(find_pos(data, "M56_P02"))
        data["m56"]["positions"].append(row)

    def unclassified_call(data: dict[str, Any], proto: dict[str, Any]) -> None:
        del proto
        find_pos(data)["position_primary_call"] = "NEW_UNCLASSIFIED_CALL"

    def corrupt_pair_label(data: dict[str, Any], proto: dict[str, Any]) -> None:
        del proto
        find_pair(data)["observed_primary_label"] = SUPPORTED

    def flip_gate(data: dict[str, Any], proto: dict[str, Any]) -> None:
        del proto
        row = find_pair(data)
        row["gate_pass"] = "False" if row["gate_pass"] == "True" else "True"

    def corrupt_denominator(data: dict[str, Any], proto: dict[str, Any]) -> None:
        del data
        proto["fixed_denominators"]["m56"]["selected_for_primary_true"] += 1

    def corrupt_numeric_threshold(data: dict[str, Any], proto: dict[str, Any]) -> None:
        del proto
        find_pos(data)["ca_rmsd_angstrom"] = "not_a_number"

    cases = [
        (
            "delete_selected_position_row",
            "remove one selected M56_P01 position row",
            remove_selected_position,
        ),
        (
            "duplicate_position_row",
            "duplicate one selected M56_P02 position row",
            duplicate_position,
        ),
        (
            "unclassified_position_call",
            "replace a selected position call with NEW_UNCLASSIFIED_CALL",
            unclassified_call,
        ),
        (
            "tamper_observed_pair_label",
            "replace M56_P01 observed_primary_label with SUPPORTED",
            corrupt_pair_label,
        ),
        (
            "flip_frozen_gate_pass",
            "flip M56_P01 gate_pass",
            flip_gate,
        ),
        (
            "tamper_protocol_denominator",
            "increment protocol m56 selected_for_primary_true",
            corrupt_denominator,
        ),
        (
            "nonnumeric_threshold_field",
            "replace M56_P01 ca_rmsd_angstrom with text",
            corrupt_numeric_threshold,
        ),
    ]
    results: list[dict[str, Any]] = []
    for name, mutation, mutate in cases:
        mutated_controls = copy.deepcopy(controls)
        mutated_protocol = copy.deepcopy(protocol)
        mutate(mutated_controls, mutated_protocol)
        try:
            analyze_controls(mutated_controls, mutated_protocol)
        except AuditError as exc:
            results.append(
                {
                    "name": name,
                    "mutation": mutation,
                    "rejected": True,
                    "error_type": "AuditError",
                    "error": str(exc),
                }
            )
        else:
            raise AuditError(f"tamper counterexample was not rejected: {name}")
    return results


def build_pair_summary_rows(
    analysis: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    dependencies: dict[str, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    for fact in analysis["all_facts"]:
        pid = fact["pair_id"]
        pair = analysis["pairs_by_id"][pid]
        selected = analysis["selected_rows_by_pair"][pid]
        dep = compute_dependency_metrics(pair, selected)
        dependencies[pid] = dep
        pred = _policy_predictions(fact)
        row = dict(fact)
        row.update(
            {
                "naive_cartesian_combinations": dep["naive_cartesian_combinations"],
                "non_reused_one_to_one_site_pair_upper_bound": dep[
                    "non_reused_one_to_one_site_pair_upper_bound"
                ],
                "pair_level_independent_upper_bound": dep[
                    "pair_level_independent_upper_bound"
                ],
                "selected_rows_form_full_cartesian": dep[
                    "selected_rows_form_full_cartesian"
                ],
                "max_supported_share_query_site": dep["support_axis_concentration"][
                    "query_site_share"
                ],
                "max_supported_share_reference_site": dep[
                    "support_axis_concentration"
                ]["reference_site_share"],
                "max_single_cell_supported_share": dep[
                    "support_axis_concentration"
                ]["max_single_cell_supported_share"],
                "leave_one_query_site_flip_count": dep[
                    "leave_one_query_site_flip_count"
                ],
                "leave_one_reference_site_flip_count": dep[
                    "leave_one_reference_site_flip_count"
                ],
                "leave_one_cell_flip_count": dep["leave_one_cell_out"]["flip_count"],
                "cells_to_delete_for_uniform_any_call": dep["cell_removal_counts"][
                    "cells_to_delete_for_uniform_any_call"
                ],
                "cells_to_delete_for_uniform_supported": dep["cell_removal_counts"][
                    "cells_to_delete_for_uniform_supported"
                ],
            }
        )
        row.update(pred)
        rows.append(row)
    rows.sort(key=lambda row: (PANELS.index(row["panel"]), row["pair_id"]))
    return rows, dependencies


def build_position_summary_rows(
    analysis: Mapping[str, Any],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for panel in PANELS:
        for fact in sorted(
            analysis["facts_by_panel"][panel], key=lambda item: item["pair_id"]
        ):
            pid = fact["pair_id"]
            selected = analysis["selected_rows_by_pair"][pid]
            for pos in sorted(selected, key=lambda row: row["pair_position_id"]):
                call_class = pos["call_class"]
                rows.append(
                    {
                        "panel": panel,
                        "panel_id": fact["panel_id"],
                        "pair_id": pid,
                        "group": fact["group"],
                        "expected_primary_call": fact["expected_primary_call"],
                        "observed_primary_label": fact["observed_primary_label"],
                        "success_rule_id": fact["success_rule_id"],
                        "gate_pass": fact["gate_pass"],
                        "label_success": fact["label_success"],
                        "joint_success": fact["joint_success"],
                        "observed_abstention": fact["observed_abstention"],
                        "pair_position_id": pos["pair_position_id"],
                        "query_pdb": pos["query_pdb"],
                        "reference_pdb": pos["reference_pdb"],
                        "query_site_key": pos["query_site_key"],
                        "reference_site_key": pos["reference_site_key"],
                        "query_target_ligand_ccd": pos["query_target_ligand_ccd"],
                        "reference_target_ligand_ccd": pos[
                            "reference_target_ligand_ccd"
                        ],
                        "query_chain": pos["query_chain"],
                        "reference_chain": pos["reference_chain"],
                        "query_site_instance_id": pos["query_site_instance_id"],
                        "reference_site_instance_id": pos[
                            "reference_site_instance_id"
                        ],
                        "position_status": pos["position_status"],
                        "position_primary_call": pos["position_primary_call"],
                        "call_class": call_class,
                        "is_supported": call_class == "supported",
                        "is_uncertain": call_class
                        in ("partial", "weak_or_indeterminate"),
                        "is_definite_negative": call_class
                        in ("aligned_no_pocket", "no_domain_hit", "noncontact"),
                        "primary_pocket_overlap": pos["primary_pocket_overlap"],
                        "ca_rmsd_angstrom": pos["ca_rmsd_angstrom"],
                        "domain_structurally_supported": pos[
                            "domain_structurally_supported"
                        ],
                        "alignment_fraction_resolved": pos[
                            "alignment_fraction_resolved"
                        ],
                        "fraction_ca_within_5A": pos["fraction_ca_within_5A"],
                        "n_resolved_ca_pairs": pos["n_resolved_ca_pairs"],
                        "query_contact_count": pos["query_contact_count"],
                        "reference_contact_count": pos["reference_contact_count"],
                        "query_ligand_heavy_atoms": pos[
                            "query_ligand_heavy_atoms"
                        ],
                        "reference_ligand_heavy_atoms": pos[
                            "reference_ligand_heavy_atoms"
                        ],
                        "n_both_contact": pos["n_both_contact"],
                        "chain_pairing_ambiguous": pos["chain_pairing_ambiguous"],
                        "unresolved_reason": pos["unresolved_reason"],
                        "site_scope": pos["site_scope"],
                        "selected_for_primary": pos["selected_for_primary"],
                    }
                )
    rows.sort(key=lambda row: (PANELS.index(row["panel"]), row["pair_id"], row["pair_position_id"]))
    return rows


def _position_call_summary(selected_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    n = len(selected_rows)
    call_counts = dict(
        sorted(Counter(r["position_primary_call"] for r in selected_rows).items())
    )
    class_counts = dict(
        sorted(Counter(r["call_class"] for r in selected_rows).items())
    )
    supported = class_counts.get("supported", 0)
    partial = class_counts.get("partial", 0)
    weak = class_counts.get("weak_or_indeterminate", 0)
    definite = (
        class_counts.get("aligned_no_pocket", 0)
        + class_counts.get("no_domain_hit", 0)
        + class_counts.get("noncontact", 0)
    )
    return {
        "selected_rows": n,
        "call_counts": call_counts,
        "class_counts": class_counts,
        "n_supported": supported,
        "supported_fraction": supported / n if n else None,
        "n_uncertain": partial + weak,
        "uncertain_fraction": (partial + weak) / n if n else None,
        "n_partial": partial,
        "n_weak_or_indeterminate": weak,
        "n_definite_negative": definite,
        "definite_negative_fraction": definite / n if n else None,
    }


def _fmt_float(value: Any, digits: int = 3) -> str:
    if value is None:
        return "NA"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    return f"{float(value):.{digits}f}"


def _fmt_rate(value: Any) -> str:
    if value is None:
        return "NA(0 denom)"
    return f"{value:.3f}"


def _short_call(call: str) -> str:
    return {
        "SUPPORTED_DOMAIN_POCKET_OVERLAP": "SUP",
        "PARTIAL_DOMAIN_POCKET_OVERLAP": "PART",
        "DOMAIN_ALIGNED_NO_POCKET_OVERLAP": "ALIGN",
        "INDETERMINATE_WEAK_DOMAIN_POCKET": "INDET",
        "WEAK_DOMAIN_NO_POCKET_SUPPORT": "WEAK",
        "NO_DOMAIN_HIT": "NOHIT",
        "NONCONTACT_CANDIDATE_CHAIN": "NONCT",
        "UNRESOLVED_DATA": "UNRES",
    }.get(call, call)


def _site_short_label(site_key: str) -> str:
    parts = site_key.split("|")
    if len(parts) >= 6:
        label = f"{parts[0]}:{parts[2]}:{parts[4]}:{parts[5]}"
        extras = [part for part in parts[6:] if part and part != "blank"]
        return label + (f":{':'.join(extras)}" if extras else "")
    return site_key


def render_report(
    *,
    protocol: Mapping[str, Any],
    dependency_payload: Mapping[str, Any],
    policy_payload: Mapping[str, Any],
    pair_rows: Sequence[Mapping[str, Any]],
) -> str:
    lines: list[str] = []
    lines.append("# Stage 2.5.8 W2 · P0-3 위치 의존성·기권 감사 (사후 분석)")
    lines.append("")
    lines.append("## 범위와 고정 기준")
    lines.append("")
    lines.append(
        "- 이 보고서는 2.5.7 중앙 검토 이후의 **사후 분석**이며 새 공식 기준이 아니다. "
        "임계값 조정, 위치·조합 재선택, 공식 규칙 교체는 하지 않았다."
    )
    lines.append(
        f"- 시작 기준 커밋 `{BASE_COMMIT_AT_TASK_START}`, P0-1 커밋 `{P0_1_COMMIT}`, "
        f"사전 분석기록 커밋 `{PROTOCOL_COMMIT}`."
    )
    lines.append(
        f"- 사전 분석기록 SHA-256: `p0_3_preanalysis_protocol.json` "
        f"`{PROTOCOL_SHA256['p0_3_preanalysis_protocol.json']}`; "
        f"`p0_3_preanalysis_protocol.md` "
        f"`{PROTOCOL_SHA256['p0_3_preanalysis_protocol.md']}`."
    )
    lines.append(
        "- 동결 입력: M56(Stage 2.5.6 W2) 8쌍/88선택 위치, M55(Stage 2.5.5 W2) "
        "17쌍/104선택 위치(총 134행, 미선택 30행은 원장에 보존하고 위치 분모에서 제외)."
    )
    lines.append("- 합계 고정 분모: 25쌍, 기대 양성 13, 기대 비양성 12(기대 기권 5, 확정 음성 7), 선택 위치 192.")
    lines.append("")
    lines.append("## 동결 결과 보존")
    lines.append("")
    lines.append("|패널|쌍|선택 위치|게이트 통과|라벨 일치|동시 성공(게이트∧라벨)|")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for panel, label in (("m56", "M56"), ("m55", "M55"), ("combined", "합계")):
        s = dependency_payload["frozen_results_preserved"][panel]
        lines.append(
            f"|{label}|{s['pair_records']}|{s['selected_position_rows']}|"
            f"{s['gate_pass_n']}/{s['pair_records']}|"
            f"{s['label_success_n']}/{s['pair_records']}|"
            f"{s['joint_success_n']}/{s['pair_records']}|"
        )
    lines.append("")
    lines.append(
        "M56의 6/8 게이트, 4/8 라벨 일치, 4/8 동시 성공은 변경되지 않았다. "
        "기대 라벨 8쌍(UNKNOWN 3, SUPPORTED 3, DOMAIN_ALIGNED 1, NO_DOMAIN_HIT 1)과 "
        "규칙별 6 exact / 2 multiposition_positive_support도 그대로 보존된다."
    )
    lines.append("")
    lines.append("## 위치별 지지·불확실성 (선택 위치 분모)")
    lines.append("")
    lines.append("|패널|선택 위치|SUP|PART|INDET/WEAK|ALIGN/NOHIT/NONCT|지지율|불확실률|")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for panel, label in (("m56", "M56"), ("m55", "M55"), ("combined", "합계")):
        s = dependency_payload["position_summary"][panel]
        weak_calls = {
            k: v
            for k, v in s["call_counts"].items()
            if k
            in {
                "INDETERMINATE_WEAK_DOMAIN_POCKET",
                "WEAK_DOMAIN_NO_POCKET_SUPPORT",
                "UNRESOLVED_DATA",
            }
        }
        weak_n = sum(weak_calls.values())
        lines.append(
            f"|{label}|{s['selected_rows']}|{s['n_supported']}|{s['n_partial']}|"
            f"{weak_n}|{s['n_definite_negative']}|"
            f"{_fmt_rate(s['supported_fraction'])}|{_fmt_rate(s['uncertain_fraction'])}|"
        )
    lines.append("")
    lines.append("## P01·P02 위치별 원자료 연결과 의존성")
    lines.append("")
    lines.append(
        "각 초점 쌍은 MMseqs2 원본 정렬 행과 1:1 해시로 연결했고, 사전등록된 모든 "
        "q-site × r-site 조합이 선택되었다(재선택 없음). 아래 행렬은 원장의 실제 "
        "`position_primary_call`, CA RMSD, 포켓 중첩, 도메인 구조 지지 여부를 축약한 것이다."
    )
    lines.append("")
    focus_audits = dependency_payload["focus_pair_dependency_audit"]
    for pid in FOCUS_PAIR_IDS:
        entry = focus_audits[pid]
        frozen = entry["frozen_pair_summary"]
        anchor = entry["raw_alignment_anchor"]
        dep = entry["dependency_metrics"]
        mech = entry["gate_and_abstention_mechanism"]
        abst = mech["abstention"]
        lines.append(f"### {pid}: {frozen['query_pdb']} → {frozen['reference_pdb']}")
        lines.append("")
        lines.append(
            f"- 고정 결과: selected {frozen['selected_position_rows']}, "
            f"SUP {frozen['n_selected_supported']}/{frozen['selected_position_rows']}, "
            f"비지지 {frozen['selected_position_rows'] - frozen['n_selected_supported']}/{frozen['selected_position_rows']}, "
            f"gate={frozen['gate_pass']}, observed_label={frozen['observed_primary_label']}, "
            f"expected={frozen['expected_primary_call']}."
        )
        lines.append(
            f"- 원자료 정렬: fident={anchor['original']['fident']}, "
            f"alnlen={anchor['original']['alnlen']}, "
            f"q={anchor['original']['qstart']}..{anchor['original']['qend']}, "
            f"t={anchor['original']['tstart']}..{anchor['original']['tend']}, "
            f"evalue={anchor['original']['evalue']:.3E}, bits={anchor['original']['bits']}; "
            f"aligned columns={anchor['extended']['aligned_columns']}, "
            f"gaps={anchor['extended']['gap_columns']}, "
            f"identical={anchor['extended']['identical_columns']}, "
            f"mismatch={anchor['extended']['mismatch_columns']}."
        )
        lines.append(
            f"- 원자료 파일 SHA-256 검증: original.tsv `{anchor['observed_sha256']['original.tsv']}`, "
            f"extended.tsv `{anchor['observed_sha256']['extended.tsv']}`; "
            f"query/reference FASTA 해시도 모두 일치."
        )
        lines.append(
            f"- 조합 의존성: naive q×r={dep['naive_cartesian_combinations']}, "
            f"비재사용 1:1 상한={dep['non_reused_one_to_one_site_pair_upper_bound']}, "
            f"쌍 독립 단위 상한={dep['pair_level_independent_upper_bound']}; "
            f"지지 위치 비율={_fmt_rate(dep['selected_supported_fraction'])}; "
            f"q-site 지지 집중도={_fmt_rate(dep['support_axis_concentration']['query_site_share'])}, "
            f"r-site 지지 집중도={_fmt_rate(dep['support_axis_concentration']['reference_site_share'])}."
        )
        lines.append(
            f"- 민감도: q-site 하나 제거 시 라벨 전환 {dep['leave_one_query_site_flip_count']}건, "
            f"r-site 하나 제거 시 전환 {dep['leave_one_reference_site_flip_count']}건, "
            f"셀 하나 제거 시 전환 {dep['leave_one_cell_out']['flip_count']}건; "
            f"균일 라벨로 만들기 위해 삭제할 최소 셀={dep['cell_removal_counts']['cells_to_delete_for_uniform_any_call']}, "
            f"전부 SUPPORTED로 만들기 위해 필요한 비지지 셀={dep['cell_removal_counts']['cells_needing_support_for_all_supported']}."
        )
        lines.append("")
        qkeys = entry["position_selection_audit"]["query_site_keys"]
        rkeys = entry["position_selection_audit"]["reference_site_keys"]
        qidx = {key: f"Q{i + 1}" for i, key in enumerate(qkeys)}
        ridx = {key: f"R{i + 1}" for i, key in enumerate(rkeys)}
        lines.append("사이트 매핑: " + ", ".join(
            f"{qidx[k]}={_site_short_label(k)}" for k in qkeys
        ) + "; " + ", ".join(f"{ridx[k]}={_site_short_label(k)}" for k in rkeys))
        lines.append("")
        lines.append("| | " + " | ".join(f"{ridx[k]} ({_site_short_label(k)})" for k in rkeys) + " |")
        lines.append("|---|" + "---|" * len(rkeys))
        cell_by_qr = {
            (v["query_site_key"], v["reference_site_key"]): v
            for v in entry["site_combination_matrix"]
        }
        for q in qkeys:
            cells = []
            for r in rkeys:
                v = cell_by_qr[(q, r)]
                cells.append(
                    f"{_short_call(v['position_primary_call'])} "
                    f"({_fmt_float(v['ca_rmsd_angstrom'])}Å, "
                    f"ov={_fmt_float(v['primary_pocket_overlap'], 3)}, "
                    f"dom={v['domain_structurally_supported']})"
                )
            lines.append(f"|{qidx[q]} ({_site_short_label(q)})|" + " | ".join(cells) + " |")
        lines.append("")
        lines.append(
            f"- 기권 조건: 모든 선택 조합의 포켓 중첩이 동결 임계값 "
            f"({_fmt_float(abst['supported_threshold_pocket_overlap_supported_min'], 2)}) 이상이고, "
            f"도메인 구조 지지값이 SUPPORTED={abst['domain_structurally_supported_values_supported']} vs "
            f"불확실={abst['domain_structurally_supported_values_uncertain']}로 갈린다. "
            f"CA RMSD 범위는 SUPPORTED {_fmt_float(abst['ca_rmsd_stats_supported']['min'], 3)}–"
            f"{_fmt_float(abst['ca_rmsd_stats_supported']['max'], 3)}Å, 불확실 "
            f"{_fmt_float(abst['ca_rmsd_stats_uncertain']['min'], 3)}–"
            f"{_fmt_float(abst['ca_rmsd_stats_uncertain']['max'], 3)}Å이며 "
            f"동결 임계값 {_fmt_float(abst['frozen_ca_rmsd_max_angstrom'], 1)}Å가 두 집단을 분리한다."
        )
        lines.append(
            f"- 게이트·기권 분리: 선택 호출이 이질적이어서(서로 다른 호출 "
            f"{frozen['distinct_selected_call_count']}종) 쌍 라벨은 UNKNOWN이 되었지만, "
            f"동결 multiposition_positive_support 규칙은 전체 물리 조합 평가, ≥1 SUPPORTED, "
            f"UNKNOWN_AMBIGUOUS_LIGAND_POSITION 상태 분기를 통해 gate=True이다. "
            "이것은 기존 규칙의 작동이며 새 기준이 아니다."
        )
        lines.append("")
    lines.append("## 기권 감사 (고정 분모)")
    lines.append("")
    lines.append("|층|쌍|게이트 통과|라벨 일치|동시 성공|관측 기권|기대 기권 보존|기대 기권 누락|예상 밖 기권|게이트 통과·라벨 기권|")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for key in (
        "m56",
        "m55",
        "combined",
        "multiposition_positive_support",
        "exact_expected_call",
    ):
        s = dependency_payload["abstention_audit"][key]
        lines.append(
            f"|{key}|{s['pair_count']}|{s['gate_pass_n']}|{s['label_success_n']}|"
            f"{s['joint_success_n']}|{s['observed_abstention_n']}|"
            f"{s['expected_abstention_preserved_n']}/{s['expected_abstention_n']}|"
            f"{s['expected_abstention_missed_n']}|{s['unexpected_abstention_n']}|"
            f"{s['gate_pass_while_label_abstains_n']}|"
        )
    lines.append("")
    combined_abs = dependency_payload["abstention_audit"]["combined"]
    lines.append(
        f"- 기대 기권 누락: `{', '.join(combined_abs['expected_abstention_missed_pair_ids']) or '없음'}`; "
        f"예상 밖 기권: `{', '.join(combined_abs['unexpected_abstention_pair_ids']) or '없음'}`; "
        f"게이트 통과·라벨 기권: `{', '.join(combined_abs['gate_pass_while_label_abstains_pair_ids']) or '없음'}`."
    )
    lines.append(
        "- UNKNOWN 라벨과 UNRESOLVED_DATA는 기권으로 그대로 보고하며 양성·음성으로 변환하지 않는다."
    )
    lines.append("")
    lines.append("## 기존 대조군에서의 사후 정책 비교 (제안, 공식 기준 아님)")
    lines.append("")
    lines.append(
        "R0/R1은 동결 결과이고 R2~R5는 같은 동결 대조군에 대한 사후 민감도·오판 비용 진단일 뿐이다. "
        "어떤 정책도 공식 기준으로 채택하지 않았다."
    )
    lines.append("")
    lines.append("|정책|전체 25쌍 TP/FN/FP/TN|민감도|거짓양성률|기대 UNKNOWN FP|기대 확정음성 FP|관측 기권 FN|관측 확정음성 FN|")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    comparisons = {
        (row["policy"], row["scope"]): row
        for row in policy_payload["comparisons"]
    }
    for policy in POLICY_NAMES:
        row = comparisons[(policy, "combined_all")]
        lines.append(
            f"|{policy}|{row['tp']}/{row['fn']}/{row['fp']}/{row['tn']}|"
            f"{_fmt_rate(row['sensitivity'])}|{_fmt_rate(row['false_positive_rate'])}|"
            f"{row['fp_on_expected_unknown']}|{row['fp_on_expected_definite_negative']}|"
            f"{row['fn_observed_unknown']}|{row['fn_observed_definite_negative']}|"
        )
    lines.append("")
    lines.append("### 패널별 참고 (동일 R0~R5)")
    lines.append("")
    lines.append("|정책|M56 민감도/FPR|M55 민감도/FPR|기대 양성층 민감도|기대 비양성층 FPR|UNKNOWN층 FPR|확정음성층 FPR|")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for policy in POLICY_NAMES:
        m56 = comparisons[(policy, "m56_all")]
        m55 = comparisons[(policy, "m55_all")]
        pos = comparisons[(policy, "combined_expected_positive")]
        non = comparisons[(policy, "combined_expected_nonpositive")]
        unk = comparisons[(policy, "combined_expected_unknown")]
        neg = comparisons[(policy, "combined_expected_definite_negative")]
        lines.append(
            f"|{policy}|{_fmt_rate(m56['sensitivity'])}/{_fmt_rate(m56['false_positive_rate'])}|"
            f"{_fmt_rate(m55['sensitivity'])}/{_fmt_rate(m55['false_positive_rate'])}|"
            f"{_fmt_rate(pos['sensitivity'])}|{_fmt_rate(non['false_positive_rate'])}|"
            f"{_fmt_rate(unk['false_positive_rate'])}|{_fmt_rate(neg['false_positive_rate'])}|"
        )
    lines.append("")
    lines.append("## 독립 검증 표본 조건 (제안만; 공식 채택 아님)")
    lines.append("")
    sample = dependency_payload["independent_validation_sample_conditions"]
    bounds = sample["clopper_pearson_zero_failure_bounds_protocol"]
    lines.append(
        "쌍 단위 관측은 서로 다른 구조쌍/표적군이어야 하며 사이트 조합은 독립 표본으로 세지 않는다. "
        "제로 실패일 때의 양측 95% Clopper-Pearson 최소 N은 다음과 같이 계산·검산되었고, "
        "이는 제안일 뿐 공식 기준이 아니다."
    )
    lines.append("")
    lines.append("|목표|단측 95% 최소 N|양측 95% 최소 N|")
    lines.append("|---|---:|---:|")
    lines.append(
        f"|민감도 ≥0.90|{bounds['one_sided_95_lower_ge_0.90_min_n']}|"
        f"{bounds['two_sided_95_lower_ge_0.90_min_n']}|"
    )
    lines.append(
        f"|민감도 ≥0.95|{bounds['one_sided_95_lower_ge_0.95_min_n']}|"
        f"{bounds['two_sided_95_lower_ge_0.95_min_n']}|"
    )
    lines.append(
        f"|거짓양성률 ≤0.10|{bounds['one_sided_95_upper_le_0.10_min_n']}|"
        f"{bounds['two_sided_95_upper_le_0.10_min_n']}|"
    )
    lines.append(
        f"|거짓양성률 ≤0.05|{bounds['one_sided_95_upper_le_0.05_min_n']}|"
        f"{bounds['two_sided_95_upper_le_0.05_min_n']}|"
    )
    lines.append("")
    lines.append(
        "- 양성·비양성·기대 모호성 층을 각각 사전에 정의하고, pooled 사이트 조합으로 표본 수를 채우지 않는다. "
        "현재 동결 대조군은 25쌍으로 이 제안 최소치에 미달하므로 독립 검증 자료가 더 필요하다."
    )
    lines.append("")
    lines.append("## 재현·검증 및 변조 반례")
    lines.append("")
    lines.append("- 실행: `python3 benchmarks/docking_search_v2/step11_stage2_5_8_w2_p0_3_position_dependency_audit.py audit --require-git`")
    lines.append("- 검증: `python3 benchmarks/docking_search_v2/step11_stage2_5_8_w2_p0_3_position_dependency_audit.py verify --require-git`")
    lines.append(
        "- 단위 테스트: `python3 -m pytest -q "
        "tests/unit/test_step11_stage2_5_8_w2_p0_3_position_dependency_audit.py`"
    )
    lines.append(
        "- 정적 검사: `python3 -m ruff check "
        "benchmarks/docking_search_v2/step11_stage2_5_8_w2_p0_3_position_dependency_audit.py "
        "tests/unit/test_step11_stage2_5_8_w2_p0_3_position_dependency_audit.py`"
    )
    counterexamples = dependency_payload["tamper_counterexamples"]
    lines.append(
        f"- 변조 반례 {len(counterexamples)}종 모두 AuditError로 거부됨: "
        + ", ".join(
            f"`{item['name']}` ({item['rejected']})" for item in counterexamples
        )
    )
    lines.append("")
    lines.append("## 한계와 경계")
    lines.append("")
    lines.append(
        "- 이는 새 독립 대조군이나 새 공식 기준이 아니라 **동일 동결 대조군에 대한 사후 분석**이다. "
        "위치 조합 간 의존성 때문에 9개/8개 조합을 독립 반복으로 해석하면 안 된다."
    )
    lines.append(
        "- P01/P02 초점 쌍의 기권은 포켓 중첩 부족이 아니라 동결 도메인 CA RMSD/구조 지지 임계값 분기에서 발생한다. "
        "이 설명은 새 임계값 제안이나 임계값 재조정이 아니다."
    )
    lines.append(
        "- 표본 수 제안은 제로 실패 가정의 이론적 Clopper-Pearson 계산이며, 독립 검증 표본이 확보되기 전까지는 제안에 머문다."
    )
    lines.append(
        "- 로컬 정렬 원자료 캐시가 없는 환경에서는 `verify`가 코어 재계산과 증적 해시를 검증하되, "
        "원자료 파일 재독은 로컬 캐시가 있을 때만 수행한다(부재를 허위 검증으로 표기하지 않음)."
    )
    lines.append("")
    return "\n".join(lines)


def build_dependency_payload(
    protocol: Mapping[str, Any],
    analysis: Mapping[str, Any],
    focus_audits: Mapping[str, Mapping[str, Any]],
    pair_rows: Sequence[Mapping[str, Any]],
    tamper_counterexamples: Sequence[Mapping[str, Any]],
    frozen_input_hashes: Mapping[str, str],
) -> dict[str, Any]:
    position_summary = {}
    for panel in PANELS:
        combined_rows = [
            row
            for fact in analysis["facts_by_panel"][panel]
            for row in analysis["selected_rows_by_pair"][fact["pair_id"]]
        ]
        position_summary[panel] = _position_call_summary(combined_rows)
    all_selected = [
        row
        for panel in PANELS
        for fact in analysis["facts_by_panel"][panel]
        for row in analysis["selected_rows_by_pair"][fact["pair_id"]]
    ]
    position_summary["combined"] = _position_call_summary(all_selected)
    frozen_preserved: dict[str, Any] = {}
    for panel in PANELS:
        facts = analysis["facts_by_panel"][panel]
        frozen_preserved[panel] = {
            "pair_records": len(facts),
            "selected_position_rows": sum(f["selected_position_rows"] for f in facts),
            "gate_pass_n": sum(f["gate_pass"] for f in facts),
            "label_success_n": sum(f["label_success"] for f in facts),
            "joint_success_n": sum(f["joint_success"] for f in facts),
            "gate_fail_n": sum(not f["gate_pass"] for f in facts),
            "label_mismatch_n": sum(not f["label_success"] for f in facts),
            "joint_failure_n": sum(not f["joint_success"] for f in facts),
            "gate_pass_pair_ids": [f["pair_id"] for f in facts if f["gate_pass"]],
            "label_success_pair_ids": [f["pair_id"] for f in facts if f["label_success"]],
            "joint_success_pair_ids": [f["pair_id"] for f in facts if f["joint_success"]],
        }
    combined_facts = analysis["all_facts"]
    frozen_preserved["combined"] = {
        "pair_records": len(combined_facts),
        "selected_position_rows": sum(
            f["selected_position_rows"] for f in combined_facts
        ),
        "gate_pass_n": sum(f["gate_pass"] for f in combined_facts),
        "label_success_n": sum(f["label_success"] for f in combined_facts),
        "joint_success_n": sum(f["joint_success"] for f in combined_facts),
        "gate_fail_n": sum(not f["gate_pass"] for f in combined_facts),
        "label_mismatch_n": sum(not f["label_success"] for f in combined_facts),
        "joint_failure_n": sum(not f["joint_success"] for f in combined_facts),
    }
    for panel, expected in FROZEN_EXPECTED_RESULTS.items():
        actual = frozen_preserved[panel]
        for key, value in expected.items():
            if actual[f"{key}_n"] != value:
                raise AuditError(
                    f"frozen result changed for {panel} {key}: "
                    f"expected {value}, got {actual[f'{key}_n']}"
                )
    abstention_audit = build_abstention_payload(combined_facts)
    sample_conditions = validate_zero_failure_proposals(protocol)
    # Pair-level dependency summary for all 25 pairs, without huge per-cell lists.
    dependency_summary_rows = []
    for row in pair_rows:
        dependency_summary_rows.append(
            {
                "panel": row["panel"],
                "pair_id": row["pair_id"],
                "selected_position_rows": row["selected_position_rows"],
                "n_selected_supported": row["n_selected_supported"],
                "selected_supported_fraction": row["n_selected_supported_fraction"],
                "naive_cartesian_combinations": row["naive_cartesian_combinations"],
                "non_reused_one_to_one_site_pair_upper_bound": row[
                    "non_reused_one_to_one_site_pair_upper_bound"
                ],
                "pair_level_independent_upper_bound": row[
                    "pair_level_independent_upper_bound"
                ],
                "selected_rows_form_full_cartesian": row[
                    "selected_rows_form_full_cartesian"
                ],
                "distinct_selected_call_count": row["distinct_selected_call_count"],
                "heterogeneous_selected_calls": row["heterogeneous_selected_calls"],
                "max_supported_share_query_site": row[
                    "max_supported_share_query_site"
                ],
                "max_supported_share_reference_site": row[
                    "max_supported_share_reference_site"
                ],
                "max_single_cell_supported_share": row[
                    "max_single_cell_supported_share"
                ],
                "leave_one_query_site_flip_count": row[
                    "leave_one_query_site_flip_count"
                ],
                "leave_one_reference_site_flip_count": row[
                    "leave_one_reference_site_flip_count"
                ],
                "leave_one_cell_flip_count": row["leave_one_cell_flip_count"],
                "cells_to_delete_for_uniform_any_call": row[
                    "cells_to_delete_for_uniform_any_call"
                ],
                "cells_to_delete_for_uniform_supported": row[
                    "cells_to_delete_for_uniform_supported"
                ],
            }
        )
    return {
        "schema_id": "betelgeuze.step11_stage2_5_8_w2_p0_3_dependency_audit/1.0.0",
        "task_id": TASK_ID,
        "stage": STAGE,
        "status": "POST_HOC_FROZEN_INPUT_AUDIT_COMPLETE",
        "base_commit_at_task_start": BASE_COMMIT_AT_TASK_START,
        "p0_1_commit": P0_1_COMMIT,
        "protocol_commit": PROTOCOL_COMMIT,
        "protocol_file_hashes": dict(PROTOCOL_SHA256),
        "frozen_input_hashes_sha256": dict(sorted(frozen_input_hashes.items())),
        "scope_statement": protocol.get("scope_statement", {}),
        "frozen_results_preserved": frozen_preserved,
        "fixed_denominators_protocol": protocol["fixed_denominators"],
        "fixed_denominators_computed": analysis["computed_combined_denominators"],
        "position_summary": position_summary,
        "abstention_audit": abstention_audit,
        "pair_dependency_summary": dependency_summary_rows,
        "focus_pair_dependency_audit": dict(focus_audits),
        "independent_validation_sample_conditions": sample_conditions,
        "tamper_counterexamples": list(tamper_counterexamples),
        "integrity_checks": {
            "all_frozen_input_hashes_verified": True,
            "upstream_manifests_verified": True,
            "all_frozen_pair_denominators_verified": True,
            "all_position_rows_classified_and_unique": True,
            "all_required_cartesian_combinations_present": True,
            "all_selected_site_combinations_match_pair_counts": True,
            "all_pair_observed_labels_match_selected_consensus": True,
            "all_pair_gate_pass_values_match_frozen_rules": True,
            "all_threshold_numeric_fields_valid": True,
            "raw_alignment_anchors_hash_verified_and_linked": True,
            "all_tamper_counterexamples_rejected": True,
        },
    }


def build_artifacts(
    protocol: Mapping[str, Any],
    controls: Mapping[str, Mapping[str, Any]],
    *,
    anchor_records: Mapping[str, Mapping[str, Any]] | None = None,
    alignment_dir: Path = ALIGNMENT_DIR,
) -> dict[str, bytes]:
    analysis = analyze_controls(controls, protocol)
    frozen_input_hashes = verify_frozen_inputs(protocol)
    tamper = run_tamper_counterexamples(controls, protocol)
    focus_audits: dict[str, dict[str, Any]] = {}
    for pair_id in FOCUS_PAIR_IDS:
        if anchor_records is None:
            anchors = protocol["frozen_inputs"]["raw_alignment_anchors"]
            anchor = extract_alignment_anchor(
                pair_id,
                anchors[pair_id],
                analysis["pairs_by_id"][pair_id],
                alignment_dir=alignment_dir,
            )
        else:
            anchor = anchor_records[pair_id]
        focus_audits[pair_id] = build_focus_audit(
            pair_id,
            analysis,
            protocol,
            controls["m56"]["pre_registration"],
            {pair_id: anchor},
        )
    pair_rows, _dependencies = build_pair_summary_rows(analysis)
    position_rows = build_position_summary_rows(analysis)
    policy_payload = build_policy_payload(analysis["all_facts"], protocol)
    dependency_payload = build_dependency_payload(
        protocol,
        analysis,
        focus_audits,
        pair_rows,
        tamper,
        frozen_input_hashes,
    )
    report = render_report(
        protocol=protocol,
        dependency_payload=dependency_payload,
        policy_payload=policy_payload,
        pair_rows=pair_rows,
    )
    outputs = {
        OUT_DEPENDENCY_JSON.name: _canonical_json_bytes(dependency_payload),
        OUT_POLICY_JSON.name: _canonical_json_bytes(policy_payload),
        OUT_PAIR_TSV.name: _tsv_bytes(PAIR_SUMMARY_COLUMNS, pair_rows),
        OUT_POSITION_TSV.name: _tsv_bytes(POSITION_SUMMARY_COLUMNS, position_rows),
        OUT_REPORT_MD.name: (report + "\n").encode("utf-8"),
    }
    manifest = build_manifest_bytes(outputs)
    outputs[OUT_MANIFEST_JSON.name] = manifest
    return outputs


def build_manifest_bytes(outputs: Mapping[str, bytes]) -> bytes:
    entries = []
    for filename in MANIFEST_MEMBER_NAMES:
        if filename in PROTOCOL_SHA256:
            path = EVIDENCE_DIR / filename
            data = path.read_bytes()
        else:
            if filename not in outputs:
                raise AuditError(f"manifest member missing from outputs: {filename}")
            data = outputs[filename]
        entries.append(
            {
                "path": filename,
                "bytes": len(data),
                "sha256": sha256_bytes(data),
            }
        )
    payload = {
        "schema_id": "betelgeuze.step11_stage2_5_8_w2_p0_3_sha256_manifest/1.0.0",
        "task_id": TASK_ID,
        "stage": STAGE,
        "protocol_commit": PROTOCOL_COMMIT,
        "files": entries,
        "file_count": len(entries),
        "total_bytes": sum(entry["bytes"] for entry in entries),
    }
    return _canonical_json_bytes(payload)


def write_evidence(outputs: Mapping[str, bytes], evidence_dir: Path = EVIDENCE_DIR) -> None:
    evidence_dir.mkdir(parents=True, exist_ok=True)
    for filename in (
        OUT_DEPENDENCY_JSON.name,
        OUT_POLICY_JSON.name,
        OUT_PAIR_TSV.name,
        OUT_POSITION_TSV.name,
        OUT_REPORT_MD.name,
    ):
        (evidence_dir / filename).write_bytes(outputs[filename])
    # Recompute manifest only after all member files are on disk, using the exact
    # generated output bytes.
    manifest = build_manifest_bytes(outputs)
    (evidence_dir / OUT_MANIFEST_JSON.name).write_bytes(manifest)


def _verify_local_protocol_files(protocol_path: Path = PROTOCOL_JSON) -> None:
    for name, expected in PROTOCOL_SHA256.items():
        path = protocol_path.parent / name
        actual = sha256_file(path)
        if actual != expected:
            raise AuditError(
                f"protocol file hash mismatch {name}: expected {expected}, got {actual}"
            )


def _git_ancestor_check() -> bool:
    try:
        completed = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "merge-base", "--is-ancestor", PROTOCOL_COMMIT, "HEAD"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        raise AuditError(f"git invocation failed: {exc}") from exc
    if completed.returncode != 0:
        raise AuditError(
            f"protocol commit {PROTOCOL_COMMIT} is not an ancestor of HEAD: "
            f"{completed.stderr.strip()}"
        )
    return True


def verify_evidence(
    *,
    evidence_dir: Path = EVIDENCE_DIR,
    alignment_dir: Path = ALIGNMENT_DIR,
    require_git: bool = False,
) -> dict[str, Any]:
    protocol_path = evidence_dir / PROTOCOL_JSON.name
    _verify_local_protocol_files(protocol_path)
    protocol = load_protocol(protocol_path)
    controls = load_controls()
    # Verify manifest existence and exact member set/hash/bytes.
    manifest_path = evidence_dir / OUT_MANIFEST_JSON.name
    manifest = load_json(manifest_path)
    entries = manifest.get("files")
    if not isinstance(entries, list):
        raise AuditError("manifest missing files list")
    entry_paths = {entry["path"] for entry in entries}
    expected_members = set(MANIFEST_MEMBER_NAMES)
    if entry_paths != expected_members:
        raise AuditError(
            f"manifest member set mismatch: actual={sorted(entry_paths)}, "
            f"expected={sorted(expected_members)}"
        )
    for entry in entries:
        path = evidence_dir / entry["path"]
        if not path.is_file():
            raise AuditError(f"manifest member missing: {path}")
        actual = path.read_bytes()
        if len(actual) != int(entry["bytes"]) or sha256_bytes(actual) != entry["sha256"]:
            raise AuditError(f"manifest hash/byte mismatch: {path}")
    dependency_payload = load_json(evidence_dir / OUT_DEPENDENCY_JSON.name)
    focus_audit = dependency_payload["focus_pair_dependency_audit"]
    stored_anchors = {
        pair_id: focus_audit[pair_id]["raw_alignment_anchor"]
        for pair_id in FOCUS_PAIR_IDS
    }
    local_anchor_rechecked = True
    missing_local_anchor_files: list[str] = []
    anchors = protocol["frozen_inputs"]["raw_alignment_anchors"]
    for pair_id in FOCUS_PAIR_IDS:
        pair = load_pair_for_anchor(pair_id, controls)
        _validate_anchor_record(
            stored_anchors[pair_id], pair, anchors[pair_id]
        )
        directory = alignment_dir / pair_id
        missing = [
            name
            for name in ("query.fasta", "reference.fasta", "original.tsv", "extended.tsv")
            if not (directory / name).is_file()
        ]
        if missing:
            local_anchor_rechecked = False
            missing_local_anchor_files.extend(str(directory / name) for name in missing)
            continue
        fresh = extract_alignment_anchor(
            pair_id,
            anchors[pair_id],
            pair,
            alignment_dir=alignment_dir,
        )
        if fresh != stored_anchors[pair_id]:
            raise AuditError(f"stored raw alignment anchor differs from local cache: {pair_id}")
    # Rebuild all deterministic outputs from frozen inputs plus committed anchors
    # and compare every committed byte.
    rebuilt = build_artifacts(
        protocol,
        controls,
        anchor_records=stored_anchors,
        alignment_dir=alignment_dir,
    )
    for filename in (
        OUT_DEPENDENCY_JSON.name,
        OUT_POLICY_JSON.name,
        OUT_PAIR_TSV.name,
        OUT_POSITION_TSV.name,
        OUT_REPORT_MD.name,
        OUT_MANIFEST_JSON.name,
    ):
        on_disk = (evidence_dir / filename).read_bytes()
        if on_disk != rebuilt[filename]:
            raise AuditError(f"recomputed evidence differs from committed bytes: {filename}")
    git_checked = False
    if require_git:
        _git_ancestor_check()
        git_checked = True
    return {
        "status": (
            "VERIFIED_FULL_INCLUDING_LOCAL_ALIGNMENT_ANCHORS"
            if local_anchor_rechecked
            else "VERIFIED_CORE_LOCAL_ALIGNMENT_CACHE_ABSENT"
        ),
        "protocol_commit": PROTOCOL_COMMIT,
        "protocol_hashes_verified": True,
        "manifest_member_count": len(entries),
        "recomputed_files_byte_identical": True,
        "local_alignment_cache_rechecked": local_anchor_rechecked,
        "missing_local_alignment_files": missing_local_anchor_files,
        "protocol_commit_ancestor_verified": git_checked,
        "tamper_counterexamples_rejected": len(
            dependency_payload["tamper_counterexamples"]
        ),
    }


def load_pair_for_anchor(
    pair_id: str, controls: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    for row in controls["m56"]["pairs"]:
        if row["pair_id"] == pair_id:
            return _normalize_pair_row(row, f"m56 pair {pair_id}")
    raise AuditError(f"missing pair {pair_id}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("audit", "verify"):
        sub = subparsers.add_parser(command)
        sub.add_argument(
            "--require-git",
            action="store_true",
            help="verify that the protocol commit is an ancestor of HEAD",
        )
        sub.add_argument(
            "--alignment-dir",
            type=Path,
            default=ALIGNMENT_DIR,
            help="local raw alignment cache directory",
        )
    args = parser.parse_args(argv)
    try:
        if args.command == "audit":
            protocol = load_protocol()
            if args.require_git:
                _git_ancestor_check()
            verify_frozen_inputs(protocol)
            controls = load_controls()
            outputs = build_artifacts(
                protocol,
                controls,
                alignment_dir=args.alignment_dir,
            )
            write_evidence(outputs)
            summary = verify_evidence(
                alignment_dir=args.alignment_dir,
                require_git=args.require_git,
            )
            print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        summary = verify_evidence(
            alignment_dir=args.alignment_dir,
            require_git=args.require_git,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except AuditError as exc:
        print(f"AUDIT_ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
