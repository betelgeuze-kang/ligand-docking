#!/usr/bin/env python3
"""Stage 2.5.7 W1 task 5: G4 acquisition feasibility decision table.

This script only rereads frozen Stage 2.5.x evidence artifacts whose path,
byte length, and SHA-256 are pinned below.  It is standard-library only,
imports no torch, performs no network calls, and never edits prior evidence.

Outputs (all under benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w1/):
  * step11_stage2_5_7_w1_g4_acquisition_feasibility_audit.json
  * step11_stage2_5_7_w1_g4_acquisition_feasibility_audit.md
  * g4_acquisition_chembl_funnel_reconciliation.csv
  * g4_acquisition_chembl_final15_group_ledger.csv
  * g4_acquisition_chembl_final15_condition_matrix.csv
  * g4_acquisition_chembl_conflict_groups.csv
  * g4_acquisition_route_decision_table.csv
  * g4_acquisition_scenario_table.csv
"""

from __future__ import annotations

import collections
import csv
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from typing import Any

SCHEMA_ID = "betelgeuze.stage11_stage2_5_7_w1_g4_acquisition_feasibility_audit/1.0.0"
AUDIT_KIND = "G4_SAMPLE_ACQUISITION_FEASIBILITY_AND_FINAL_15_CHEMBL_LEDGER_RECONCILIATION"
STAGE = "2.5.7"
TASK = (
    "Task 5: G4 sample-acquisition feasibility decision table; reconcile final 15 "
    "ChEMBL groups and distinguish current-contract unexamined routes from "
    "contract-change-only routes, separating actual verified increment from "
    "unsupported estimates."
)

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
EVIDENCE_DIR = REPO_ROOT / "benchmarks" / "docking_search_v2" / "evidence" / "step11_stage2_5_7" / "w1"

JSON_NAME = "step11_stage2_5_7_w1_g4_acquisition_feasibility_audit.json"
MD_NAME = "step11_stage2_5_7_w1_g4_acquisition_feasibility_audit.md"
FUNNEL_CSV_NAME = "g4_acquisition_chembl_funnel_reconciliation.csv"
GROUP_LEDGER_CSV_NAME = "g4_acquisition_chembl_final15_group_ledger.csv"
CONDITION_MATRIX_CSV_NAME = "g4_acquisition_chembl_final15_condition_matrix.csv"
CONFLICT_CSV_NAME = "g4_acquisition_chembl_conflict_groups.csv"
ROUTE_CSV_NAME = "g4_acquisition_route_decision_table.csv"
SCENARIO_CSV_NAME = "g4_acquisition_scenario_table.csv"

JSON_PATH = EVIDENCE_DIR / JSON_NAME
MD_PATH = EVIDENCE_DIR / MD_NAME
FUNNEL_CSV_PATH = EVIDENCE_DIR / FUNNEL_CSV_NAME
GROUP_LEDGER_CSV_PATH = EVIDENCE_DIR / GROUP_LEDGER_CSV_NAME
CONDITION_MATRIX_CSV_PATH = EVIDENCE_DIR / CONDITION_MATRIX_CSV_NAME
CONFLICT_CSV_PATH = EVIDENCE_DIR / CONFLICT_CSV_NAME
ROUTE_CSV_PATH = EVIDENCE_DIR / ROUTE_CSV_NAME
SCENARIO_CSV_PATH = EVIDENCE_DIR / SCENARIO_CSV_NAME

MAX_JSON_BYTES = 2 * 1024 * 1024

INPUT_EVIDENCE: dict[str, dict[str, Any]] = {
    "stage25_baseline_json": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.json",
        "sha256": "8e2923cee8e202514e5e1cbf03ce2b197b0ea76d201d6955932044f9c5c7f58e",
        "bytes": 224262,
        "role": "frozen Stage 2.5 baseline gate, 18 clean groups, 16 conflicts, 3 Tier-A groups",
    },
    "stage11_g4_g6_contract_json": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_contract.json",
        "sha256": "249b3d789d93075ba91353660fc173097c333a3622a5cc3e46968ca19564e87f",
        "bytes": 5354,
        "role": "frozen G4/G6 contract license whitelist and leakage thresholds",
    },
    "stage25_1_chembl_json": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_g4_audit.json",
        "sha256": "35fc008929bdca908f73ed8df47821de11e1ebe2c2d58c1f234ce6acfb85a91b",
        "bytes": 372399,
        "role": "Stage 2.5.1 ChEMBL audit JSON: 18 groups, 15 kept, 3 conflicts, leakage ledger",
    },
    "stage25_1_screening_2064_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_activity_screening_2064.csv",
        "sha256": "92291bd84043469fe2b8c497ab923a3a628c3a26abece95d85d7f500e66dbb8a",
        "bytes": 456644,
        "role": "frozen 2,064-row ChEMBL screening ledger",
    },
    "stage25_1_screening_406_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_screening_406.csv",
        "sha256": "fb6ac47f06665329e9ec072061e39915c81637084b51def3e14328b6eec9486e",
        "bytes": 61764,
        "role": "frozen 406 accepted strict numeric Kd rows",
    },
    "stage25_1_strict_valid_records_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_strict_valid_records.csv",
        "sha256": "b4c7920286434e4c5a163175d9c46c89d820268ddbd2f2bec8b9d763febc81ee",
        "bytes": 12136,
        "role": "frozen 37 strict-3D-valid ChEMBL records",
    },
    "stage25_1_dedup_groups_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_dedup_groups.csv",
        "sha256": "fb3e9ff12afaedf90d34bcc19759d4512c7114c99a6bf0d1b1c139e3ff1ad4a6",
        "bytes": 5062,
        "role": "frozen 18 ChEMBL dedup groups (15 kept, 3 conflict_dropped)",
    },
    "stage25_1_exposure_artifacts_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_exposure_artifacts.csv",
        "sha256": "f518f151af6b10ddce3a85c414aabe8e2ab3cd14aad499888bcc9dd45d9cd8d3",
        "bytes": 48554,
        "role": "Stage 2.5.1 exposure artifact inventory context",
    },
    "stage25_2_recovery_json": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/step11_stage2_5_2_w1_g4_recovery_audit.json",
        "sha256": "ca62461fb6d06040541e277a64b60f9a48af0a8ffccd4d36e6ef12582c5733df",
        "bytes": 214440,
        "role": "Stage 2.5.2 BindingDB recovery and completed LIT-PCBA ChEMBL scan",
    },
    "stage25_3_p0_p1_json": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/step11_stage2_5_3_w1_p0_p1_audit.json",
        "sha256": "2b1c3dc643875cb85b4f0b65e027640f04486ca22c308c3bfb88ef4552e6b693",
        "bytes": 171415,
        "role": "Stage 2.5.3 P0/P1 stereochemistry and reason-ledger evidence context",
    },
    "stage25_4_source_verification_json": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/step11_stage2_5_4_w1_p1_source_verification_audit.json",
        "sha256": "497fd96da074ffc131caca2710134b13b020de0f1cd4545b69c4fc90b7362a89",
        "bytes": 177991,
        "role": "Stage 2.5.4 P1-01 source-verification and dev-only two-row evidence context",
    },
    "stage25_5_p0_p1_json": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_p0_p1_followup_audit.json",
        "sha256": "52c4e66b90a24c392196958e54d153998ba1e6e349dcf8b09109d9a0d1a7b879",
        "bytes": 67114,
        "role": "Stage 2.5.5 P1-02 follow-up evidence context; two rows remain DEV_ONLY/conflict",
    },
    "stage25_6_strategy_json": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/step11_stage2_5_6_w1_g4_sample_acquisition_strategy.json",
        "sha256": "da9fd92462976378e71f404a619b2279247dfb3afab8e33d918b5bfb9b054125",
        "bytes": 99994,
        "role": "Stage 2.5.6 denominator/scenario/public-source route evidence",
    },
    "stage25_6_public_source_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/public_source_verification_and_reacquisition.csv",
        "sha256": "289c83918d6cc999174a64c4ac8d9955cf9b19dd0b3597f687ffa29589974480",
        "bytes": 17298,
        "role": "13 archived public source route decisions from Stage 2.5.6",
    },
    "stage25_6_exclusion_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/chembl_2064_exclusion_and_disposition.csv",
        "sha256": "7f501c972f435c7390ea94264acb7bac6ca7b046b856b29221f22baef749522f",
        "bytes": 3695,
        "role": "6 exclusive ChEMBL 2064 exclusion/disposition buckets",
    },
    "stage25_6_disposition_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/accepted_406_downstream_disposition.csv",
        "sha256": "f5ddfab4279f2eb9ffe5bb4d795583a134354beb797514bb627e6b9926eea137",
        "bytes": 1576,
        "role": "accepted-406 downstream disposition chain 406->37/369->18->15->3->0",
    },
    "stage25_6_candidate_ledger_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/candidate_ledger_reacquisition_summary.csv",
        "sha256": "d6b0b90d37552ccb350c8843808d3132ce9ab77b72007f9e4b3470ebc921645c",
        "bytes": 2980,
        "role": "L1-L4 candidate acquisition ledger summary",
    },
    "stage25_6_scenarios_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/increment_scenarios_and_stop_criteria.csv",
        "sha256": "7da99f333872c4e4e9939c3e7b1d9202a5e4b8f97c82e0ea5863f44cdf6ca7fd",
        "bytes": 5360,
        "role": "Stage 2.5.6 measured S0 and hypothetical S1-S4 scenarios",
    },
    "stage25_6_access_log_csv": {
        "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/source_access_verification_log_20261228.csv",
        "sha256": "42a1c0d69c514a4d0c076cb7a3bddfcf4db6495cbe5c444d698b6b912297bfa8",
        "bytes": 8316,
        "role": "Stage 2.5.6 archived public-source access log (no new access in task 5)",
    },
}

FUNNEL_COLUMNS = [
    "step_id",
    "stage",
    "step_description",
    "count",
    "unit",
    "expected_count",
    "identity_check",
    "source_evidence",
]
GROUP_LEDGER_COLUMNS = [
    "group_id",
    "target_chembl_id",
    "target_pref_name",
    "target_sequence_sha256",
    "ligand_inchikey",
    "ligand_canonical_smiles",
    "ligand_formula",
    "assay_type",
    "n_records",
    "record_ids",
    "median_nM",
    "median_log10_nM",
    "log10_nM_std",
    "ph_values",
    "temperature_c_values",
    "strict_3d_valid_pdb_ids",
    "strict_3d_valid_hit_count",
    "strict_3d_contact_positions",
    "same_target_group_count",
    "same_target_other_group_ids",
    "shared_ligand_inchikey_within_final15",
    "shared_pdb_within_final15",
    "exact_key_duplicate_within_final15",
    "archived_leakage_flags",
    "current_contract_blockers",
    "license_status",
    "license_eligible",
    "leakage_clean_current",
    "contract_tier_a_eligible",
    "lit_pcba_scan_resolved_by_stage2_5_2",
    "exposure_overlap_summary",
    "improvement_conditions",
    "required_contract_changes",
    "actual_counted_gain_Ki",
    "actual_counted_gain_Kd",
]
CONDITION_COLUMNS = [
    "group_id",
    "condition_id",
    "category",
    "condition_value",
    "archived_status",
    "current_status",
    "blocks_under_current_contract",
    "remediable_within_current_contract",
    "requires_contract_change",
    "required_action",
    "note",
]
CONFLICT_COLUMNS = [
    "group_id",
    "target_chembl_id",
    "target_sequence_sha256",
    "ligand_inchikey",
    "assay_type",
    "n_records",
    "record_ids",
    "value_nms",
    "log10_nM_std",
    "median_nM",
    "strict_3d_valid_pdb_ids",
    "conflict_reason",
    "status",
    "remediation_without_new_data",
    "requires_contract_change_even_if_resolved",
    "hypothetical_scenario_reference",
    "hypothetical_added_Kd_not_counted",
    "note",
]
ROUTE_COLUMNS = [
    "route_id",
    "route_group",
    "route_label",
    "source_id",
    "possible_under_current_contract",
    "requires_contract_or_protocol_change",
    "requires_new_data_collection_or_access",
    "existing_frozen_data_exhausted",
    "unexamined_existing_data_rows_remaining",
    "actual_verified_new_formal_Ki",
    "actual_verified_new_formal_Kd",
    "hypothetical_scenario_reference",
    "hypothetical_added_Ki_not_counted",
    "hypothetical_added_Kd_not_counted",
    "hypothetical_note",
    "decision",
    "stop_criterion",
    "estimated_cost_effort",
    "archived_whitelist_status",
    "evidence_reference",
]
SCENARIO_COLUMNS = [
    "scenario_id",
    "classification",
    "counted_in_official_gate",
    "assumption",
    "added_formal_Ki",
    "added_formal_Kd",
    "hypothetical_unblocked_group_count",
    "hypothetical_unblocked_valid_record_count",
    "official_Ki_result_of_200",
    "official_Kd_result_of_200",
    "shortfall_Ki_to_200",
    "shortfall_Kd_to_200",
    "basis",
    "supported_by_existing_evidence",
    "not_counted_reason",
]


class AuditError(RuntimeError):
    """Fail-closed audit inconsistency."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AuditError(message)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _bool_str(value: bool) -> str:
    return "true" if value else "false"


def _json_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _split_pipe_values(value: str | None) -> list[str]:
    if not value:
        return []
    return [part for part in str(value).split("|") if part != ""]


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})


def verify_input_evidence(
    input_spec: dict[str, dict[str, Any]] | None = None,
    repo_root: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Verify every pinned input file exists with the exact byte count and SHA-256."""
    spec = INPUT_EVIDENCE if input_spec is None else input_spec
    root = REPO_ROOT if repo_root is None else Path(repo_root)
    provenance: dict[str, dict[str, Any]] = {}
    for key, meta in spec.items():
        path = root / meta["path"]
        if not path.is_file():
            raise AuditError(f"missing frozen input {key}: {meta['path']}")
        raw = path.read_bytes()
        actual_sha = sha256_bytes(raw)
        if len(raw) != int(meta["bytes"]):
            raise AuditError(
                f"frozen input byte mismatch for {key}: expected {meta['bytes']}, got {len(raw)}"
            )
        if actual_sha != meta["sha256"]:
            raise AuditError(
                f"frozen input SHA-256 mismatch for {key}: expected {meta['sha256']}, got {actual_sha}"
            )
        provenance[key] = {
            "path": meta["path"],
            "sha256": actual_sha,
            "bytes": len(raw),
            "role": meta["role"],
            "verified": True,
        }
    return provenance


def load_verified_inputs() -> dict[str, Any]:
    """Verify all pinned bytes and load JSON/CSV inputs into memory."""
    provenance = verify_input_evidence()
    json_data: dict[str, Any] = {}
    csv_data: dict[str, list[dict[str, str]]] = {}
    for key, meta in INPUT_EVIDENCE.items():
        path = REPO_ROOT / meta["path"]
        if key.endswith("_json"):
            json_data[key] = json.loads(path.read_text(encoding="utf-8"))
        elif key.endswith("_csv"):
            csv_data[key] = _read_csv(path)
        else:  # pragma: no cover - INPUT_EVIDENCE keys are pinned above
            raise AuditError(f"unsupported pinned input suffix: {key}")
    return {"provenance": provenance, "json": json_data, "csv": csv_data}


def _validate_contract(data: dict[str, Any]) -> dict[str, Any]:
    contract = data["json"]["stage11_g4_g6_contract_json"]
    allowed = set(contract["license_whitelist"]["allowed"].keys())
    _require(
        allowed == {"BindingDB_direct", "RCSB_PDB"},
        f"contract license whitelist changed unexpectedly: {sorted(allowed)}",
    )
    rejected = contract["license_whitelist"]["rejected"]
    _require(rejected.get("ChEMBL") == "CC BY-SA 3.0", "contract rejected-license ChEMBL entry changed")
    return {
        "allowed_sources": sorted(allowed),
        "chembl_status": "REJECTED_CC_BY_SA_3_0",
        "contract_status": contract.get("status"),
    }


def reconcile_chembl_funnel(data: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Reconcile 2064 -> 406 -> 37 -> 18 -> 15 -> 0 directly from frozen ledgers."""
    s2064 = data["csv"]["stage25_1_screening_2064_csv"]
    s406 = data["csv"]["stage25_1_screening_406_csv"]
    valid_records = data["csv"]["stage25_1_strict_valid_records_csv"]
    dedup_csv = data["csv"]["stage25_1_dedup_groups_csv"]
    exclusion_rows = data["csv"]["stage25_6_exclusion_csv"]
    disposition_rows = data["csv"]["stage25_6_disposition_csv"]

    chembl = data["json"]["stage25_1_chembl_json"]
    recovery = data["json"]["stage25_2_recovery_json"]
    stage256 = data["json"]["stage25_6_strategy_json"]
    denom = stage256["denominator_ledger"]
    strict_json = chembl["strict_3d_ligand_target_audit"]
    dedup_json = chembl["dedup_and_conflicts"]
    leak_json = chembl["leakage_audit_for_chembl_groups"]
    chembl_funnel = recovery["chembl_funnel"]

    _require(len(s2064) == 2064, f"screening_2064 expected 2064 rows, got {len(s2064)}")
    _require(len(s406) == 406, f"screening_406 expected 406 rows, got {len(s406)}")
    _require(len(valid_records) == 37, f"strict_valid_records expected 37 rows, got {len(valid_records)}")
    _require(len(dedup_csv) == 18, f"dedup_groups CSV expected 18 rows, got {len(dedup_csv)}")

    # 2064 = 406 + 1658 with six exclusive buckets.
    exclusion_by_id = {row["disposition_id"]: int(row["row_count"]) for row in exclusion_rows}
    _require(len(exclusion_by_id) == 6, f"expected 6 exclusion buckets, got {len(exclusion_by_id)}")
    expected_exclusion = {
        "accepted_strict_numeric_Kd": 406,
        "excluded_ic50": 660,
        "excluded_kinetic_rate": 907,
        "excluded_thermodynamic": 84,
        "excluded_kd_non_strict_relation": 4,
        "excluded_uppercase_KD_missing_unit": 3,
    }
    _require(exclusion_by_id == expected_exclusion, f"exclusion buckets changed: {exclusion_by_id}")
    _require(sum(exclusion_by_id.values()) == 2064, "exclusion buckets do not sum to 2064")
    excluded_partition = {
        "excluded_ic50": exclusion_by_id["excluded_ic50"],
        "excluded_kinetic_rate": exclusion_by_id["excluded_kinetic_rate"],
        "excluded_thermodynamic": exclusion_by_id["excluded_thermodynamic"],
        "excluded_kd_non_strict_relation": exclusion_by_id["excluded_kd_non_strict_relation"],
        "excluded_uppercase_KD_missing_unit": exclusion_by_id["excluded_uppercase_KD_missing_unit"],
    }
    _require(sum(excluded_partition.values()) == 1658, "excluded partition does not sum to 1658")
    _require(exclusion_by_id["accepted_strict_numeric_Kd"] + 1658 == 2064, "2064 reconciliation failed")
    _require(denom["chembl_screening_rows_total"] == 2064, "Stage 2.5.6 total denominator mismatch")
    _require(denom["chembl_screening_accepted_406"] == 406, "Stage 2.5.6 accepted denominator mismatch")
    _require(denom["chembl_screening_excluded_1658"] == 1658, "Stage 2.5.6 excluded denominator mismatch")
    _require(denom["chembl_screening_excluded_partition"] == excluded_partition, "excluded partition mismatch")

    passes_2064 = [row for row in s2064 if row["passes_strict_filter"] == "true"]
    _require(len(passes_2064) == 406, f"passes_strict_filter true count {len(passes_2064)} != 406")
    ids_2064_pass = {row["activity_id"] for row in passes_2064}
    ids_406 = {row["activity_id"] for row in s406}
    _require(ids_2064_pass == ids_406, "406 accepted IDs do not match screening_2064 passes_strict_filter=true")
    _require(len(ids_406) == 406, "screening_406 activity IDs are not unique")

    # 406 = 37 strict-3D valid + 369 invalid, with exact record set equality.
    s406_valid = [row for row in s406 if row["strict_3d_valid"] == "true"]
    s406_invalid = [row for row in s406 if row["strict_3d_valid"] == "false"]
    _require(len(s406_valid) == 37, f"screening_406 valid rows {len(s406_valid)} != 37")
    _require(len(s406_invalid) == 369, f"screening_406 invalid rows {len(s406_invalid)} != 369")
    _require(len(s406_valid) + len(s406_invalid) == 406, "screening_406 valid+invalid != 406")
    valid_activity_ids = {row["activity_id"] for row in valid_records}
    s406_valid_ids = {row["activity_id"] for row in s406_valid}
    _require(valid_activity_ids == s406_valid_ids, "strict_valid_records IDs != screening_406 valid IDs")
    _require(len(valid_activity_ids) == 37, "strict_valid_records IDs not unique")
    json_valid_ids = strict_json.get("valid_record_ids", [])
    _require(
        isinstance(json_valid_ids, list) and len(json_valid_ids) == 37,
        "Stage 2.5.1 valid_record_ids count != 37",
    )
    json_valid_set = {str(x).replace("CHEMBL-ACT:", "") for x in json_valid_ids}
    _require(
        json_valid_set == {str(x) for x in valid_activity_ids},
        "Stage 2.5.1 JSON valid_record_ids do not match strict valid CSV",
    )
    _require(int(strict_json["records_total"]) == 406, "Stage 2.5.1 records_total != 406")
    _require(int(strict_json["valid_record_count"]) == 37, "Stage 2.5.1 valid_record_count != 37")
    _require(int(strict_json["invalid_record_count"]) == 369, "Stage 2.5.1 invalid_record_count != 369")

    # 37 valid records -> 18 dedup groups -> 15 kept + 3 conflict_dropped.
    kept_json = list(dedup_json["groups"])
    conflict_json = list(dedup_json["conflicts"])
    all_dedup_json = kept_json + conflict_json
    dedup_json_by_id = {row["group_id"]: row for row in all_dedup_json}
    dedup_csv_by_id = {row["group_id"]: row for row in dedup_csv}
    _require(len(kept_json) == 15, f"kept JSON groups {len(kept_json)} != 15")
    _require(len(conflict_json) == 3, f"conflict JSON groups {len(conflict_json)} != 3")
    _require(len(dedup_json_by_id) == 18, "Stage 2.5.1 JSON groups+conflicts != 18")
    _require(set(dedup_json_by_id) == set(dedup_csv_by_id), "Stage 2.5.1 dedup CSV/JSON group IDs mismatch")
    _require(all(row["status"] == "kept" for row in kept_json), "kept JSON list contains non-kept row")
    _require(all(row["status"] == "conflict_dropped" for row in conflict_json), "conflict JSON list status mismatch")
    _require(len(dedup_csv) == 15 + 3, "dedup CSV status split mismatch")
    for gid, row in dedup_csv_by_id.items():
        j = dedup_json_by_id[gid]
        _require(row["status"] == j["status"], f"dedup CSV/JSON status mismatch for {gid}")
        _require(int(row["n_records"]) == int(j["n_records"]), f"n_records mismatch for {gid}")
        _require(row["ligand_inchikey"] == j["ligand_inchikey"], f"ligand mismatch for {gid}")
        _require(row["target_chembl_id"] == j["target_chembl_id"], f"target mismatch for {gid}")
        _require(
            row["target_sequence_sha256"] == j["target_seq_sha256"],
            f"target_sequence_sha256 mismatch for {gid}",
        )
        _require(
            row["standard_types"] == j["assay_type"],
            f"assay_type mismatch for {gid}",
        )
        if j["status"] == "kept":
            _require(
                math.isclose(float(row["median_nM"]), float(j["median_nM"]), rel_tol=1e-6, abs_tol=1e-6),
                f"median_nM mismatch for {gid}",
            )
    _require(
        sum(int(row["n_records"]) for row in all_dedup_json) == 37,
        "sum of dedup group n_records != 37",
    )

    # Map every one of the 37 valid records to exactly one dedup key.
    key_to_group: dict[tuple[str, str, str], str] = {}
    for row in all_dedup_json:
        key = (row["target_seq_sha256"], row["ligand_inchikey"], row["assay_type"])
        _require(key not in key_to_group, f"duplicate dedup group key: {key}")
        key_to_group[key] = row["group_id"]
    record_keys: collections.Counter[tuple[str, str, str]] = collections.Counter()
    for row in valid_records:
        key = (row["target_sequence_sha256"], row["ligand_inchikey"], row["standard_type"])
        _require(key in key_to_group, f"valid record {row['record_id']} has no dedup group key")
        record_keys[key] += 1
        _require(
            row["strict_3d_valid_pdb_ids"] != "",
            f"valid record {row['record_id']} missing strict_3d_valid_pdb_ids",
        )
    for gid, j in dedup_json_by_id.items():
        key = (j["target_seq_sha256"], j["ligand_inchikey"], j["assay_type"])
        _require(
            record_keys.get(key, 0) == int(j["n_records"]),
            f"dedup group {gid} n_records {j['n_records']} != record-room {record_keys.get(key, 0)}",
        )
    _require(sum(record_keys.values()) == 37, "mapped strict-valid records do not sum to 37")

    # 15 kept groups exactly match leakage ledger; 0 clean / 0 license eligible / 0 Tier-A eligible.
    leak_groups = leak_json["groups"]
    _require(len(leak_groups) == 15, f"leakage groups {len(leak_groups)} != 15")
    _require(
        {g["group_id"] for g in leak_groups} == {g["group_id"] for g in kept_json},
        "leakage group IDs do not exactly match kept dedup groups",
    )
    _require(leak_json["clean_group_count"] == 0, "leakage clean_group_count != 0")
    _require(leak_json["clean_group_ids"] == [], "leakage clean_group_ids not empty")
    _require(all(g["is_clean_by_leakage"] is False for g in leak_groups), "some kept group claims clean leakage")
    _require(all(g["contract_license_eligible"] is False for g in leak_groups), "some ChEMBL group claims license eligible")
    _require(all(g["contract_tier_a_eligible"] is False for g in leak_groups), "some ChEMBL group claims Tier-A eligible")
    flag_counts = collections.Counter()
    for g in leak_groups:
        _require(
            "binding_site_sequence_identity_ge_0.40" in g["leakage_flags"],
            f"{g['group_id']} missing binding-site leakage flag",
        )
        flag_counts.update(g["leakage_flags"])
    _require(flag_counts["binding_site_sequence_identity_ge_0.40"] == 15, "not all 15 have binding-site flag")
    _require(
        flag_counts["ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort"] == 1,
        "ligand Tanimoto flag count != 1",
    )
    _require(
        flag_counts["ligand_exact_canonical_smiles_match_prior_cohort"] == 1,
        "ligand SMILES flag count != 1",
    )
    _require(
        flag_counts["ligand_exact_inchikey_match_prior_cohort"] == 1,
        "ligand InChIKey flag count != 1",
    )
    _require(
        flag_counts["lit_pcba_ligand_scan_not_executed_for_new_chembl_ligand"] == 15,
        "archived LIT-PCBA unknown flag count != 15",
    )

    # Stage 2.5.2 completed LIT-PCBA scan and funnel reconciliation.
    _require(chembl_funnel["raw_activities"] == 2064, "Stage 2.5.2 raw_activities != 2064")
    _require(chembl_funnel["accepted_strict_kd_nm_equality"] == 406, "Stage 2.5.2 accepted != 406")
    _require(chembl_funnel["strict_3d_valid_records"] == 37, "Stage 2.5.2 valid records != 37")
    _require(chembl_funnel["dedup_unique_groups"] == 18, "Stage 2.5.2 groups != 18")
    _require(chembl_funnel["dedup_kept_groups"] == 15, "Stage 2.5.2 kept != 15")
    _require(chembl_funnel["dedup_conflict_groups"] == 3, "Stage 2.5.2 conflicts != 3")
    _require(chembl_funnel["leakage_clean_group_count"] == 0, "Stage 2.5.2 clean != 0")
    _require(chembl_funnel["license_eligible_new_groups"] == 0, "Stage 2.5.2 license eligible != 0")
    _require(chembl_funnel["lit_pcba_scan_completed"] is True, "Stage 2.5.2 LIT scan not completed")
    lit_result = chembl_funnel["lit_pcba_scan_result"]
    _require(lit_result["candidate_unique_ligand_count"] == 15, "LIT scan candidate ligands != 15")
    _require(lit_result["exact_canonical_smiles_hit_count"] == 0, "LIT scan exact hits != 0")
    _require(lit_result["tanimoto_ge_0.85_hit_count"] == 0, "LIT scan Tanimoto hits != 0")
    _require(lit_result["lit_ligands_scanned"] == 1565523, "LIT scanned ligands != 1,565,523")
    _require(lit_result["lit_files_scanned"] == 20, "LIT scanned files != 20")

    # Stage 2.5.6 accepted_406 downstream disposition CSV must mirror all counts.
    disp = {row["disposition"]: int(row["count"]) for row in disposition_rows}
    expected_disp = {
        "accepted_strict_numeric_Kd_rows": 406,
        "strict_3d_valid_records": 37,
        "strict_3d_invalid_records": 369,
        "valid_dedup_groups": 18,
        "kept_groups": 15,
        "conflict_groups_dropped": 3,
        "leakage_clean_groups": 0,
        "contract_eligible_new_groups": 0,
    }
    _require(disp == expected_disp, f"Stage 2.5.6 downstream disposition mismatch: {disp}")

    funnel_rows = [
        {
            "step_id": "F01",
            "stage": "chembl_screening",
            "step_description": "frozen ChEMBL_37 activity screening rows",
            "count": 2064,
            "unit": "activities",
            "expected_count": 2064,
            "identity_check": "screening_2064 CSV row count == 2064",
            "source_evidence": "step11_stage2_5_1_w1_chembl_activity_screening_2064.csv; Step 2.5.6 denominator ledger",
        },
        {
            "step_id": "F02",
            "stage": "chembl_screening",
            "step_description": "excluded by strict numeric filter",
            "count": 1658,
            "unit": "activities",
            "expected_count": 1658,
            "identity_check": "2064 - 406 == 1658; bucket sum == 1658",
            "source_evidence": "chembl_2064_exclusion_and_disposition.csv; screening_2064 passes_strict_filter=false",
        },
        {
            "step_id": "F02a",
            "stage": "chembl_screening",
            "step_description": "excluded_ic50 (IC50/EC50 substitution prohibited)",
            "count": 660,
            "unit": "activities",
            "expected_count": 660,
            "identity_check": "exclusive bucket 4",
            "source_evidence": "chembl_2064_exclusion_and_disposition.csv",
        },
        {
            "step_id": "F02b",
            "stage": "chembl_screening",
            "step_description": "excluded_kinetic_rate (kon/koff/kinetics)",
            "count": 907,
            "unit": "activities",
            "expected_count": 907,
            "identity_check": "exclusive bucket 2",
            "source_evidence": "chembl_2064_exclusion_and_disposition.csv",
        },
        {
            "step_id": "F02c",
            "stage": "chembl_screening",
            "step_description": "excluded_thermodynamic",
            "count": 84,
            "unit": "activities",
            "expected_count": 84,
            "identity_check": "exclusive bucket 5",
            "source_evidence": "chembl_2064_exclusion_and_disposition.csv",
        },
        {
            "step_id": "F02d",
            "stage": "chembl_screening",
            "step_description": "excluded_kd_non_strict_relation",
            "count": 4,
            "unit": "activities",
            "expected_count": 4,
            "identity_check": "exclusive bucket 3",
            "source_evidence": "chembl_2064_exclusion_and_disposition.csv",
        },
        {
            "step_id": "F02e",
            "stage": "chembl_screening",
            "step_description": "excluded_uppercase_KD_missing_unit",
            "count": 3,
            "unit": "activities",
            "expected_count": 3,
            "identity_check": "exclusive bucket 6",
            "source_evidence": "chembl_2064_exclusion_and_disposition.csv",
        },
        {
            "step_id": "F03",
            "stage": "strict_numeric_filter",
            "step_description": "accepted direct numeric Kd (= nM)",
            "count": 406,
            "unit": "activities",
            "expected_count": 406,
            "identity_check": "screening_406 rows == 406; pass IDs == screening_2064 pass IDs",
            "source_evidence": "step11_stage2_5_1_w1_chembl_screening_406.csv",
        },
        {
            "step_id": "F04",
            "stage": "strict_3d_audit",
            "step_description": "strict-3D-valid ChEMBL records",
            "count": 37,
            "unit": "records",
            "expected_count": 37,
            "identity_check": "screening_406 strict_3d_valid=true IDs == strict_valid_records IDs (37)",
            "source_evidence": "step11_stage2_5_1_w1_chembl_strict_valid_records.csv",
        },
        {
            "step_id": "F05",
            "stage": "strict_3d_audit",
            "step_description": "strict-3D-invalid ChEMBL records",
            "count": 369,
            "unit": "records",
            "expected_count": 369,
            "identity_check": "406 - 37 == 369; invalid partition exclusive",
            "source_evidence": "step11_stage2_5_1_w1_chembl_screening_406.csv; accepted_406_downstream_disposition.csv",
        },
        {
            "step_id": "F06",
            "stage": "dedup_and_conflicts",
            "step_description": "unique dedup groups from 37 valid records",
            "count": 18,
            "unit": "groups",
            "expected_count": 18,
            "identity_check": "37 record-group memberships -> 18 unique keys; 15 kept + 3 conflict_dropped",
            "source_evidence": "step11_stage2_5_1_w1_chembl_dedup_groups.csv",
        },
        {
            "step_id": "F07",
            "stage": "dedup_and_conflicts",
            "step_description": "kept dedup groups (all leakage/license-ineligible)",
            "count": 15,
            "unit": "groups",
            "expected_count": 15,
            "identity_check": "18 - 3 == 15; kept IDs == leakage ledger group IDs",
            "source_evidence": "step11_stage2_5_1_w1_chembl_g4_audit.json leakage_audit_for_chembl_groups.groups",
        },
        {
            "step_id": "F08",
            "stage": "dedup_and_conflicts",
            "step_description": "conflict groups dropped at log10_nM_std > 0.5",
            "count": 3,
            "unit": "groups",
            "expected_count": 3,
            "identity_check": "18 - 15 == 3; statuses conflict_dropped",
            "source_evidence": "step11_stage2_5_1_w1_chembl_dedup_groups.csv; conflicts list",
        },
        {
            "step_id": "F09",
            "stage": "leakage_audit",
            "step_description": "leakage-clean ChEMBL groups",
            "count": 0,
            "unit": "groups",
            "expected_count": 0,
            "identity_check": "all 15 kept groups flagged; clean_group_ids == []",
            "source_evidence": "step11_stage2_5_1_w1_chembl_g4_audit.json leakage_audit_for_chembl_groups",
        },
        {
            "step_id": "F10",
            "stage": "contract_eligibility",
            "step_description": "contract-license-eligible ChEMBL groups",
            "count": 0,
            "unit": "groups",
            "expected_count": 0,
            "identity_check": "ChEMBL CC BY-SA 3.0 not in frozen whitelist",
            "source_evidence": "step11_stage1_g4_g6_contract.json; Stage 2.5.1 audit",
        },
        {
            "step_id": "F11",
            "stage": "contract_eligibility",
            "step_description": "contract Tier-A-eligible new ChEMBL groups",
            "count": 0,
            "unit": "groups",
            "expected_count": 0,
            "identity_check": "license + leakage blockers remain",
            "source_evidence": "Stage 2.5.1 audit; Stage 2.5.6 denominator ledger",
        },
    ]
    for row in funnel_rows:
        _require(int(row["count"]) == int(row["expected_count"]), f"funnel row mismatch: {row['step_id']}")

    identities = {
        "screening_2064_equals_406_plus_1658": 2064 == 406 + 1658,
        "excluded_1658_equals_660_plus_907_plus_84_plus_4_plus_3": 1658 == 660 + 907 + 84 + 4 + 3,
        "accepted_406_equals_37_plus_369": 406 == 37 + 369,
        "valid_37_records_form_18_groups": 37 == sum(int(g["n_records"]) for g in all_dedup_json) and len(all_dedup_json) == 18,
        "groups_18_equal_kept_15_plus_conflict_3": 18 == 15 + 3,
        "kept_15_all_flagged_leakage_0_clean": True,
        "license_eligible_0": True,
        "chembl_raw_assay_count_distinction": {
            "screening_rows_distinct_assays": len({row["assay_chembl_id"] for row in s2064}),
            "stage252_frozen_raw_assays": chembl_funnel.get("raw_assays"),
            "stage252_frozen_raw_assays_recomputed": chembl_funnel.get("raw_assays_recomputed"),
            "note": "Use 2,064 screening rows as frozen denominator; 46 distinct assay IDs in screening rows vs frozen raw 48; documented distinction preserved.",
        },
        "chEMBL_lit_pcba_scan_resolution": {
            "archived_stage251_unknown_flag_count": 15,
            "completed": True,
            "candidate_unique_ligands": 15,
            "scanned_ligands": 1565523,
            "max_tanimoto": lit_result["max_tanimoto"],
            "exact_hits": 0,
            "tanimoto_ge_0.85_hits": 0,
            "remaining_blocker": False,
        },
        "all_checks_passed": True,
    }
    reconciliation = {
        "checks_passed": True,
        "identities": identities,
        "strict_3d_invalid_reason_occurrences": {
            "no_ligand_pdb_mapping": 246,
            "no_target_sequence_match_in_cif": 907,
            "ligand_element_composition_mismatch": 10,
            "no_ligand_contacting_chain_sequence_match": 4,
            "note": "Occurrences are non-additive; Stage 2.5.6 affected-record counts are 246/119/5/4 for 369 invalid rows.",
        },
        "source_evidence": [
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_g4_audit.json",
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_activity_screening_2064.csv",
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_screening_406.csv",
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_strict_valid_records.csv",
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_dedup_groups.csv",
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/step11_stage2_5_2_w1_g4_recovery_audit.json",
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/chembl_2064_exclusion_and_disposition.csv",
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/accepted_406_downstream_disposition.csv",
        ],
    }
    return funnel_rows, reconciliation


def build_group_ledgers(data: dict[str, Any]) -> dict[str, Any]:
    """Build final-15 group ledger, condition matrix, conflict ledger, and sensitivity."""
    chembl = data["json"]["stage25_1_chembl_json"]
    recovery = data["json"]["stage25_2_recovery_json"]
    baseline = data["json"]["stage25_baseline_json"]

    leak_groups = chembl["leakage_audit_for_chembl_groups"]["groups"]
    dedup_groups = list(chembl["dedup_and_conflicts"]["groups"])
    dedup_conflicts = list(chembl["dedup_and_conflicts"]["conflicts"])
    all_dedup_groups = dedup_groups + dedup_conflicts
    _require(len(leak_groups) == 15, "leakage groups != 15 in ledger builder")
    _require(len(dedup_groups) == 15, "kept dedup groups != 15 in ledger builder")
    _require(len(dedup_conflicts) == 3, "dedup conflicts != 3 in ledger builder")
    _require(len(all_dedup_groups) == 18, "all dedup groups != 18 in ledger builder")

    dedup_by_id = {g["group_id"]: g for g in all_dedup_groups}
    group_ids = [g["group_id"] for g in leak_groups]
    _require(len(set(group_ids)) == 15, "duplicate group_id in final 15")
    _require(
        {g["group_id"] for g in leak_groups} == {g["group_id"] for g in dedup_groups if g["status"] == "kept"},
        "final15 group IDs do not match kept dedup groups",
    )

    ligand_assign: dict[str, list[str]] = collections.defaultdict(list)
    pdb_assign: dict[str, list[str]] = collections.defaultdict(list)
    target_assign: dict[str, list[str]] = collections.defaultdict(list)
    key_assign: dict[tuple[str, str, str], list[str]] = collections.defaultdict(list)
    for g in leak_groups:
        ligand_assign[g["ligand_inchikey"]].append(g["group_id"])
        for pdb in g["strict_3d_valid_pdb_ids"]:
            pdb_assign[pdb].append(g["group_id"])
        target_assign[g["target_sequence_sha256"]].append(g["group_id"])
        key = (g["target_sequence_sha256"], g["ligand_inchikey"], g["assay_types"][0])
        key_assign[key].append(g["group_id"])
    _require(all(len(v) == 1 for v in ligand_assign.values()), "duplicate ligand InChIKey within final 15")
    _require(all(len(v) == 1 for v in pdb_assign.values()), "duplicate strict-valid PDB within final 15")
    _require(all(len(v) == 1 for v in key_assign.values()), "duplicate exact group key within final 15")

    # Compare final 15 with baseline clean groups and recovery groups.
    baseline_clean = baseline["clean_groups"]
    recovery_clean_ids = set(recovery["bindingdb_recovered_audit"]["clean_group_ids"])
    recovery_by_id = {g["group_id"]: g for g in recovery["recovered_groups"]}
    recovery_clean = [recovery_by_id[gid] for gid in sorted(recovery_clean_ids)]
    _require(len(baseline_clean) == 18, "baseline clean groups != 18")
    _require(len(recovery_clean) == 6, "recovery clean groups != 6")
    baseline_lig_keys = {(g["ligand_inchikey"], g["assay_type"]) for g in baseline_clean}
    recovery_lig_keys = {(g["ligand_inchikey"], g["assay_type"]) for g in recovery_clean}
    baseline_pdb_set = {p.lower() for g in baseline_clean for p in g.get("verified_pdb_ids", [])}
    recovery_pdb_set = {p.lower() for g in recovery_clean for p in g.get("verified_pdb_ids", [])}
    chembl_pdb_set = {p.lower() for g in leak_groups for p in g["strict_3d_valid_pdb_ids"]}
    _require(not (chembl_pdb_set & baseline_pdb_set), "ChEMBL PDB overlaps baseline clean18 PDBs")
    _require(not (chembl_pdb_set & recovery_pdb_set), "ChEMBL PDB overlaps recovery clean6 PDBs")

    recovery_funnel = recovery["chembl_funnel"]
    lit_result = recovery_funnel["lit_pcba_scan_result"]
    lit_scan_completed = recovery_funnel["lit_pcba_scan_completed"] is True
    lit_resolved = (
        lit_scan_completed
        and int(lit_result["lit_ligands_scanned"]) == 1565523
        and int(lit_result["exact_canonical_smiles_hit_count"]) == 0
        and int(lit_result["tanimoto_ge_0.85_hit_count"]) == 0
    )
    _require(lit_resolved, "LIT-PCBA scan is not a completed zero-hit resolution")

    group_ledger: list[dict[str, Any]] = []
    condition_rows: list[dict[str, Any]] = []

    def add_condition(
        gid: str,
        condition_id: str,
        category: str,
        condition_value: Any,
        archived_status: str,
        current_status: str,
        blocks: bool,
        remediable: bool,
        requires_contract_change: bool,
        required_action: str,
        note: str,
    ) -> None:
        condition_rows.append(
            {
                "group_id": gid,
                "condition_id": condition_id,
                "category": category,
                "condition_value": _json_compact(condition_value) if isinstance(condition_value, (dict, list)) else condition_value,
                "archived_status": archived_status,
                "current_status": current_status,
                "blocks_under_current_contract": _bool_str(blocks),
                "remediable_within_current_contract": _bool_str(remediable),
                "requires_contract_change": _bool_str(requires_contract_change),
                "required_action": required_action,
                "note": note,
            }
        )

    for g in leak_groups:
        gid = g["group_id"]
        condition_rows_before = len(condition_rows)
        dg = dedup_by_id[gid]
        flags = list(g["leakage_flags"])
        obs = g["exposure_observations"]
        obs_nonempty = {k: list(v) for k, v in obs.items() if v}
        ligand = g["ligand"]
        mmseqs = g["mmseqs"]
        _require(g["assay_types"] == ["Kd"], f"{gid} assay_types != [Kd]")
        _require(dg["status"] == "kept", f"{gid} not kept in dedup JSON")
        _require(len(g["strict_3d_valid_pdb_ids"]) >= 1, f"{gid} has no valid PDB")
        _require(g["n_records"] == dg["n_records"], f"{gid} n_records mismatch")
        _require(
            math.isclose(float(g["median_nM"]), float(dg["median_nM"]), rel_tol=1e-6, abs_tol=1e-6),
            f"{gid} median_nM mismatch",
        )
        # Condition windows pass in the frozen dedup group.
        ph_vals = [float(x) for x in dg.get("ph_values", [])]
        temp_vals = [float(x) for x in dg.get("temperature_c_values", [])]
        _require(ph_vals and all(5.0 <= x <= 9.0 for x in ph_vals), f"{gid} pH not in 5-9")
        _require(temp_vals and all(4.0 <= x <= 45.0 for x in temp_vals), f"{gid} temp not in 4-45 C")

        binding_site_flag = "binding_site_sequence_identity_ge_0.40" in flags
        binding_site_hits = int(mmseqs["binding_site_hit_count"])
        _require(
            binding_site_flag == (binding_site_hits > 0),
            f"{gid} binding-site flag/hit-count inconsistency",
        )
        ligand_tanimoto = "ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort" in flags
        ligand_smiles = "ligand_exact_canonical_smiles_match_prior_cohort" in flags
        ligand_ik = "ligand_exact_inchikey_match_prior_cohort" in flags
        _require(ligand_ik == bool(ligand["exact_inchikey_match"]), f"{gid} ligand IK flag mismatch")
        _require(ligand_smiles == bool(ligand["exact_canonical_smiles_match"]), f"{gid} ligand SMILES flag mismatch")
        _require(
            ligand_tanimoto == (float(ligand["max_prior_tanimoto"]) >= 0.85),
            f"{gid} ligand Tanimoto flag mismatch",
        )
        lit_archived = "lit_pcba_ligand_scan_not_executed_for_new_chembl_ligand" in flags
        _require(lit_archived, f"{gid} missing archived LIT-PCBA unknown flag")

        exposure_categories = [
            ("eval_canonical_overlap_pdbs", "pdb_eval_canonical_overlap"),
            ("historical_scratch_overlap_pdbs", "pdb_historical_scratch_overlap"),
            ("strict_prior_g4_scope_overlap_pdbs", "pdb_strict_prior_g4_scope_overlap"),
            ("training_overlap_pdbs", "pdb_training_overlap"),
            ("locked_v1_exposure_pdbs", "pdb_locked_v1_exposure"),
            ("repo_evidence_structured_mention_pdbs", "pdb_repo_structured_mention"),
        ]
        pdb_exposure_blockers: list[str] = []
        for obs_key, blocker_id in exposure_categories:
            values = list(obs.get(obs_key, []))
            if values:
                pdb_exposure_blockers.append(blocker_id)

        current_blockers: list[str] = [
            "license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract",
            "leakage:binding_site_sequence_identity_ge_0.40",
        ]
        if ligand_tanimoto:
            current_blockers.append("leakage:ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort")
        if ligand_smiles:
            current_blockers.append("leakage:ligand_exact_canonical_smiles_match_prior_cohort")
        if ligand_ik:
            current_blockers.append("leakage:ligand_exact_inchikey_match_prior_cohort")
        current_blockers.extend(f"exposure:{b}" for b in pdb_exposure_blockers)

        improvement_conditions: list[dict[str, Any]] = [
            {
                "condition": "lit_pcba_ligand_exposure_unknown_archived_at_stage_2_5_1",
                "status": "RESOLVED_ZERO_HITS_BY_STAGE_2_5_2_COMPLETED_SCAN",
                "blocks_under_current_contract": False,
                "remediable_within_current_contract": True,
                "requires_contract_change": False,
                "note": (
                    "Resolved with existing evidence: 15 candidate ligands scanned across 20 LIT-PCBA files "
                    "and 1,565,523 ligands; 0 exact hits; 0 Tanimoto>=0.85 hits; max Tanimoto 0.772727."
                ),
            },
            {
                "condition": "chembl_license_cc_by_sa_3_0",
                "status": "BLOCKED_BY_FROZEN_CONTRACT",
                "blocks_under_current_contract": True,
                "remediable_within_current_contract": False,
                "requires_contract_change": True,
                "note": "Frozen contract allows only BindingDB_direct and RCSB_PDB; ChEMBL license rejected.",
            },
            {
                "condition": "binding_site_sequence_identity_ge_0.40",
                "status": "BLOCKED_BY_LEAKAGE_AUDIT",
                "blocks_under_current_contract": True,
                "remediable_within_current_contract": False,
                "requires_contract_change": True,
                "note": (
                    f"MMseqs full-chain hits=0, binding-site hits={binding_site_hits}, "
                    f"max binding-site contact identity={mmseqs['max_binding_site_contact_identity']}."
                ),
            },
        ]
        if ligand_tanimoto or ligand_smiles or ligand_ik:
            improvement_conditions.append(
                {
                    "condition": "ligand_overlap_with_prior_cohort",
                    "status": "BLOCKED_BY_LEAKAGE_AUDIT",
                    "blocks_under_current_contract": True,
                    "remediable_within_current_contract": False,
                    "requires_contract_change": True,
                    "note": (
                        f"exact_inchikey={ligand_ik}, exact_canonical_smiles={ligand_smiles}, "
                        f"max_prior_tanimoto={ligand['max_prior_tanimoto']}, "
                        f"max_prior_tanimoto_inchikey={ligand['max_prior_tanimoto_inchikey']}."
                    ),
                }
            )
        if pdb_exposure_blockers:
            improvement_conditions.append(
                {
                    "condition": "pdb_exposure_overlap",
                    "status": "BLOCKED_BY_EXPOSURE_AUDIT",
                    "blocks_under_current_contract": True,
                    "remediable_within_current_contract": False,
                    "requires_contract_change": True,
                    "note": _json_compact(obs_nonempty),
                }
            )
        improvement_conditions.append(
            {
                "condition": "same_target_split_dependency",
                "status": "SPLIT_COMPONENT_DEPENDENCY_NOT_A_GAIN",
                "blocks_under_current_contract": False,
                "remediable_within_current_contract": False,
                "requires_contract_change": False,
                "note": (
                    f"target sequence sha256 shared by {len(target_assign[g['target_sequence_sha256']])} final-15 groups; "
                    "must be handled by component-aware split if ever considered."
                ),
            }
        )

        current_contract_blockers: list[str] = []
        if binding_site_flag:
            current_contract_blockers.append("binding_site_sequence_identity_ge_0.40")
        if ligand_tanimoto:
            current_contract_blockers.append("ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort")
        if ligand_smiles:
            current_contract_blockers.append("ligand_exact_canonical_smiles_match_prior_cohort")
        if ligand_ik:
            current_contract_blockers.append("ligand_exact_inchikey_match_prior_cohort")
        current_contract_blockers.extend(pdb_exposure_blockers)

        # Condition matrix rows for this group (long form; archived unknown resolved).
        add_condition(
            gid,
            "contract_license_eligibility",
            "license",
            "ChEMBL CC BY-SA 3.0",
            "REJECTED_BY_FROZEN_CONTRACT",
            "BLOCKED",
            True,
            False,
            True,
            "owner_contract_license_whitelist_amendment_not_performed",
            "ChEMBL is not in frozen license whitelist (BindingDB_direct, RCSB_PDB only).",
        )
        add_condition(
            gid,
            "binding_site_sequence_identity_ge_0.40",
            "leakage",
            _json_compact(mmseqs),
            "FLAGGED",
            "BLOCKED",
            True,
            False,
            True,
            "owner_protocol_leakage_rule_change_or_group_exclusion_not_performed",
            (
                f"binding_site_hit_count={binding_site_hits}; full_chain_hit_count={mmseqs['full_chain_hit_count']}; "
                f"max_contact_identity={mmseqs['max_binding_site_contact_identity']}."
            ),
        )
        add_condition(
            gid,
            "ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort",
            "leakage",
            bool(ligand_tanimoto),
            "FLAGGED" if ligand_tanimoto else "NOT_FLAGGED",
            "BLOCKED" if ligand_tanimoto else "CLEAR",
            ligand_tanimoto,
            False,
            ligand_tanimoto,
            "none_required_if_clear" if not ligand_tanimoto else "owner_protocol_leakage_rule_change_not_performed",
            f"max_prior_tanimoto={ligand['max_prior_tanimoto']}; max_prior_tanimoto_inchikey={ligand['max_prior_tanimoto_inchikey']}",
        )
        add_condition(
            gid,
            "ligand_exact_canonical_smiles_match_prior_cohort",
            "leakage",
            bool(ligand_smiles),
            "FLAGGED" if ligand_smiles else "NOT_FLAGGED",
            "BLOCKED" if ligand_smiles else "CLEAR",
            ligand_smiles,
            False,
            ligand_smiles,
            "none_required_if_clear" if not ligand_smiles else "owner_protocol_leakage_rule_change_not_performed",
            f"exact_canonical_smiles_match={ligand_smiles}",
        )
        add_condition(
            gid,
            "ligand_exact_inchikey_match_prior_cohort",
            "leakage",
            bool(ligand_ik),
            "FLAGGED" if ligand_ik else "NOT_FLAGGED",
            "BLOCKED" if ligand_ik else "CLEAR",
            ligand_ik,
            False,
            ligand_ik,
            "none_required_if_clear" if not ligand_ik else "owner_protocol_leakage_rule_change_not_performed",
            f"exact_inchikey_match={ligand_ik}",
        )
        add_condition(
            gid,
            "lit_pcba_ligand_scan_not_executed_for_new_chembl_ligand",
            "exposure",
            True,
            "UNRESOLVED_UNKNOWN_AT_STAGE_2_5_1",
            "RESOLVED_ZERO_HITS_BY_STAGE_2_5_2",
            False,
            True,
            False,
            "none_resolved_in_existing_evidence",
            (
                "Stage 2.5.2 scanned 15 candidate ligands across 20 files / 1,565,523 ligands: "
                "0 exact hits, 0 Tanimoto>=0.85 hits; archived unknown flag remains recorded but not a current blocker."
            ),
        )
        for obs_key, blocker_id in exposure_categories:
            values = list(obs.get(obs_key, []))
            flagged = bool(values)
            add_condition(
                gid,
                blocker_id,
                "exposure",
                values,
                "FLAGGED" if flagged else "NOT_FLAGGED",
                "BLOCKED" if flagged else "CLEAR",
                flagged,
                False,
                flagged,
                "none_required_if_clear" if not flagged else "owner_protocol_leakage_rule_change_or_group_exclusion_not_performed",
                f"observed overlap PDBs: {', '.join(values) if values else 'none'}",
            )
        add_condition(
            gid,
            "condition_window_ph_temperature",
            "conditions",
            {"ph_values": ph_vals, "temperature_c_values": temp_vals},
            "PASS",
            "PASS",
            False,
            False,
            False,
            "none_already_satisfied",
            "pH within 5-9 and temperature within 4-45 C; endpoint is direct Kd '=' in nM.",
        )
        add_condition(
            gid,
            "within_final15_exact_key_duplicate",
            "dedup",
            {"key_unique": True, "pdb_shared": False, "ligand_shared": False},
            "UNIQUE",
            "UNIQUE",
            False,
            False,
            False,
            "none_already_satisfied",
            "exact key, ligand InChIKey, and strict-valid PDB are unique within final 15.",
        )
        add_condition(
            gid,
            "same_target_component_multiplicity",
            "split_dependency",
            {"target_group_count": len(target_assign[g["target_sequence_sha256"]])},
            f"SHARED_BY_{len(target_assign[g['target_sequence_sha256']])}_GROUPS",
            f"SHARED_BY_{len(target_assign[g['target_sequence_sha256']])}_GROUPS",
            False,
            False,
            False,
            "apply_component_aware_split_if_ever_considered",
            "Same target sequence first component: 13 HSP90-alpha groups / 2 factor X groups; not a gain or duplicate removal.",
        )

        group_ledger.append(
            {
                "group_id": gid,
                "target_chembl_id": g["target_chembl_id"],
                "target_pref_name": g["target_pref_name"],
                "target_sequence_sha256": g["target_sequence_sha256"],
                "ligand_inchikey": g["ligand_inchikey"],
                "ligand_canonical_smiles": dg["ligand_canonical_smiles"],
                "ligand_formula": dg["ligand_formula"],
                "assay_type": dg["assay_type"],
                "n_records": int(dg["n_records"]),
                "record_ids": list(dg["record_ids"]),
                "median_nM": float(dg["median_nM"]),
                "median_log10_nM": float(dg["median_log10_nM"]),
                "log10_nM_std": float(dg["log10_nM_std"]),
                "ph_values": ph_vals,
                "temperature_c_values": temp_vals,
                "strict_3d_valid_pdb_ids": list(dg["strict_3d_valid_pdb_ids"]),
                "strict_3d_valid_hit_count": int(dg["strict_3d_valid_hit_count"]),
                "strict_3d_contact_positions": list(dg["strict_3d_contact_positions"]),
                "same_target_group_count": len(target_assign[g["target_sequence_sha256"]]),
                "same_target_other_group_ids": sorted(
                    x for x in target_assign[g["target_sequence_sha256"]] if x != gid
                ),
                "shared_ligand_inchikey_within_final15": len(ligand_assign[g["ligand_inchikey"]]) > 1,
                "shared_pdb_within_final15": any(len(pdb_assign[p]) > 1 for p in g["strict_3d_valid_pdb_ids"]),
                "exact_key_duplicate_within_final15": False,
                "archived_leakage_flags": flags,
                "current_contract_blockers": current_blockers,
                "license_status": "REJECTED_CC_BY_SA_3_0",
                "license_eligible": False,
                "leakage_clean_current": False,
                "contract_tier_a_eligible": False,
                "lit_pcba_scan_resolved_by_stage2_5_2": True,
                "exposure_observations": obs,
                "exposure_overlap_summary": obs_nonempty,
                "ligand_prior_cohort": ligand,
                "mmseqs": mmseqs,
                "improvement_possibilities": improvement_conditions,
                "required_contract_changes": [
                    "allow ChEMBL CC BY-SA 3.0 in license whitelist (owner decision; not performed)",
                    "relax binding-site identity leakage rule or exclude group (owner/protocol decision; not performed)",
                ]
                + (["relax ligand-overlap leakage rule or exclude group"] if (ligand_tanimoto or ligand_smiles or ligand_ik) else [])
                + (["relax PDB exposure-overlap rule or exclude group"] if pdb_exposure_blockers else []),
                "actual_counted_gain_Ki": 0,
                "actual_counted_gain_Kd": 0,
                "hypothetical_formal_gain_counted": 0,
                "condition_rows_count": len(condition_rows) - condition_rows_before,
            }
        )

    _require(len(group_ledger) == 15, "group ledger length != 15")
    _require(all(not row["license_eligible"] for row in group_ledger), "unexpected license eligible group")
    _require(all(len(row["current_contract_blockers"]) > 0 for row in group_ledger), "group with no blockers")
    _require(sum(row["n_records"] for row in group_ledger) == 31, "final15 records sum != 31")

    # Condition sensitivity.  These are counterfactual counts, never official gain.
    def unblocked_groups(
        *,
        allow_license: bool,
        allow_binding_site: bool,
        allow_ligand: bool,
        allow_pdb_exposure: bool,
    ) -> list[str]:
        result = []
        for g in leak_groups:
            gid = g["group_id"]
            flags = set(g["leakage_flags"])
            obs = g["exposure_observations"]
            if not allow_license:
                continue  # all 15 are CC BY-SA rejected
            if "binding_site_sequence_identity_ge_0.40" in flags and not allow_binding_site:
                continue
            if (
                any(
                    f in flags
                    for f in (
                        "ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort",
                        "ligand_exact_canonical_smiles_match_prior_cohort",
                        "ligand_exact_inchikey_match_prior_cohort",
                    )
                )
                and not allow_ligand
            ):
                continue
            if any(obs.get(k) for k in obs) and not allow_pdb_exposure:
                continue
            result.append(gid)
        return sorted(result)

    group_by_id = {g["group_id"]: g for g in leak_groups}
    sensitivity_specs = [
        (
            "SENS-00_current_contract",
            {"allow_license": False, "allow_binding_site": False, "allow_ligand": False, "allow_pdb_exposure": False},
            "No contract or protocol change; current frozen contract.",
        ),
        (
            "SENS-01_license_change_only",
            {"allow_license": True, "allow_binding_site": False, "allow_ligand": False, "allow_pdb_exposure": False},
            "Hypothetical ChEMBL license whitelist change only; leakage rules unchanged.",
        ),
        (
            "SENS-02_binding_site_change_only",
            {"allow_license": False, "allow_binding_site": True, "allow_ligand": False, "allow_pdb_exposure": False},
            "Hypothetical binding-site leakage rule change only; license unchanged.",
        ),
        (
            "SENS-03_license_plus_binding_site_change",
            {"allow_license": True, "allow_binding_site": True, "allow_ligand": False, "allow_pdb_exposure": False},
            "Hypothetical ChEMBL license + binding-site leakage rule changes; ligand/PDB exposure rules unchanged.",
        ),
        (
            "SENS-04_all_listed_leakage_rules_plus_license",
            {"allow_license": True, "allow_binding_site": True, "allow_ligand": True, "allow_pdb_exposure": True},
            "Hypothetical license + all listed leakage/exposure rules relaxed",
        ),
        (
            "SENS-05_all_leakage_without_license",
            {"allow_license": False, "allow_binding_site": True, "allow_ligand": True, "allow_pdb_exposure": True},
            "Hypothetical all listed leakage/exposure rules relaxed without license change.",
        ),
    ]
    # Verify conservative relation: current contract eligibility matches SENS-00/Gig.
    condition_sensitivity: list[dict[str, Any]] = []
    for sens_id, kwargs, assumption in sensitivity_specs:
        unblocked = unblocked_groups(**kwargs)
        unblocked_records = sum(int(group_by_id[gid]["n_records"]) for gid in unblocked)
        _require(
            (len(unblocked) == 0) if sens_id == "SENS-00_current_contract" else True,
            "SENS-00 current-contract unblocked count != 0",
        )
        if sens_id == "SENS-01_license_change_only":
            _require(len(unblocked) == 0, f"license-only unblocked count {len(unblocked)} != 0")
        if sens_id == "SENS-02_binding_site_change_only":
            _require(len(unblocked) == 0, f"binding-site-only unblocked count {len(unblocked)} != 0")
        if sens_id == "SENS-03_license_plus_binding_site_change":
            _require(len(unblocked) == 13, f"license+binding-site unblocked count {len(unblocked)} != 13")
            _require(unblocked_records == 28, f"license+binding-site unblocked records {unblocked_records} != 28")
        if sens_id == "SENS-04_all_listed_leakage_rules_plus_license":
            _require(len(unblocked) == 15, f"all-leakage+license unblocked count {len(unblocked)} != 15")
            _require(unblocked_records == 31, f"all-leakage+license unblocked records {unblocked_records} != 31")
        if sens_id == "SENS-05_all_leakage_without_license":
            _require(len(unblocked) == 0, f"all-leakage-without-license count {len(unblocked)} != 0")
        condition_sensitivity.append(
            {
                "sensitivity_id": sens_id,
                "assumption": assumption,
                "is_counted_in_official_gate": False,
                "official_counted_gain_Ki": 0,
                "official_counted_gain_Kd": 0,
                "hypothetical_unblocked_group_count": len(unblocked),
                "hypothetical_unblocked_valid_record_count": unblocked_records,
                "hypothetical_unblocked_group_ids": unblocked,
                "official_Ki_still_2_of_200": True,
                "official_Kd_still_0_of_200": True,
                "note": "Hypothetical only; no contract/protocol change applied; not counted; even 15 hypothetical groups would be far below Kd 200 floor and require independent split/dedup/re-audit.",
            }
        )

    # Conflict ledger for the 3 ChEMBL conflicts.
    conflict_rows: list[dict[str, Any]] = []
    for c in dedup_conflicts:
        conflict_rows.append(
            {
                "group_id": c["group_id"],
                "target_chembl_id": c["target_chembl_id"],
                "target_sequence_sha256": c["target_seq_sha256"],
                "ligand_inchikey": c["ligand_inchikey"],
                "assay_type": c["assay_type"],
                "n_records": int(c["n_records"]),
                "record_ids": list(c["record_ids"]),
                "value_nms": list(c["value_nms"]),
                "log10_nM_std": float(c["log10_nM_std"]),
                "median_nM": "",
                "strict_3d_valid_pdb_ids": list(c["strict_3d_valid_pdb_ids"]),
                "conflict_reason": c.get("conflict_reason", "log10_nM_std_gt_0.5"),
                "status": c["status"],
                "remediation_without_new_data": False,
                "requires_contract_change_even_if_resolved": True,
                "hypothetical_scenario_reference": "S2_hypothetical_resolve_all_known_conflicts_and_dev_rows",
                "hypothetical_added_Kd_not_counted": 1,
                "note": (
                    "Dropped by dedup threshold; resolving primary values would require new primary-source verification, "
                    "and even then ChEMBL license + leakage blockers remain. Never counted."
                ),
            }
        )
    _require(len(conflict_rows) == 3, "conflict ledger length != 3")
    _require(sum(row["n_records"] for row in conflict_rows) >= 3, "conflict record count unexpected")
    _require(sum(row["n_records"] for row in conflict_rows) == 6, "conflict records sum != 6")

    # Baseline/recovery BindingDB conflict union used by scenario S2.
    baseline_conflicts = baseline["conflict_groups"]
    recovery_conflicts = recovery["recovered_conflicts"]
    _require(len(baseline_conflicts) == 16, "baseline conflicts != 16")
    _require(len(recovery_conflicts) == 14, "recovery conflicts != 14")
    baseline_keys = {
        (c["target_sequence_sha256"], c["ligand_inchikey"], c["assay_type"]) for c in baseline_conflicts
    }
    recovery_keys = {
        (c["target_seq_sha256"], c["ligand_inchikey"], c["assay_type"]) for c in recovery_conflicts
    }
    overlap_keys = baseline_keys & recovery_keys
    union_keys = baseline_keys | recovery_keys
    _require(len(overlap_keys) == 11, f"baseline/recovery conflict overlap {len(overlap_keys)} != 11")
    _require(len(union_keys) == 19, f"baseline/recovery conflict union {len(union_keys)} != 19")
    union_counts = collections.Counter(k[2] for k in union_keys)
    _require(union_counts == {"Ki": 18, "Kd": 1}, f"BindingDB conflict union counts changed: {union_counts}")

    exposure_summary = {
        "groups_total": 15,
        "groups_with_pdb_exposure_overlap": sum(
            1
            for g in leak_groups
            if any(g["exposure_observations"].get(k) for k in g["exposure_observations"])
        ),
        "groups_with_binding_site_flag": sum(
            1 for g in leak_groups if "binding_site_sequence_identity_ge_0.40" in g["leakage_flags"]
        ),
        "groups_with_ligand_overlap_flag": sum(
            1
            for g in leak_groups
            if any(
                f in g["leakage_flags"]
                for f in (
                    "ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort",
                    "ligand_exact_canonical_smiles_match_prior_cohort",
                    "ligand_exact_inchikey_match_prior_cohort",
                )
            )
        ),
        "groups_with_lit_pcba_unknown_archived": 15,
        "groups_with_lit_pcba_scan_resolved": 15,
        "groups_license_eligible": 0,
        "groups_leakage_clean": 0,
        "groups_contract_tier_a_eligible": 0,
        "pdb_exposure_group_details": [
            {
                "group_id": g["group_id"],
                "overlaps": {k: v for k, v in g["exposure_observations"].items() if v},
            }
            for g in leak_groups
            if any(g["exposure_observations"].values())
        ],
    }

    return {
        "group_ledger": group_ledger,
        "condition_rows": condition_rows,
        "conflict_rows": conflict_rows,
        "condition_sensitivity": condition_sensitivity,
        "exposure_summary": exposure_summary,
        "multi_group_targets": {
            "target_counts": {sha: len(ids) for sha, ids in target_assign.items()},
            "note": "13 HSP90-alpha (CHEMBL3880) + 2 factor X (CHEMBL244) groups; no shared ligand or PDB among final 15.",
        },
        "cross_ledger_checks": {
            "baseline_clean_groups": 18,
            "recovery_clean_groups": 6,
            "chembl_pdb_overlap_baseline_clean18": 0,
            "chembl_pdb_overlap_recovery_clean6": 0,
            "chembl_exact_ligand_assay_overlap_baseline_clean18": sorted(
                f"{ik}|{assay}"
                for ik, assay in baseline_lig_keys
                if any(g["ligand_inchikey"] == ik and g["assay_types"][0] == assay for g in leak_groups)
            ),
            "chembl_exact_ligand_assay_overlap_recovery_clean6": sorted(
                f"{ik}|{assay}"
                for ik, assay in recovery_lig_keys
                if any(g["ligand_inchikey"] == ik and g["assay_types"][0] == assay for g in leak_groups)
            ),
            "within_final15_exact_key_duplicates": 0,
            "within_final15_duplicate_ligands": 0,
            "within_final15_duplicate_pdbs": 0,
        },
        "conflict_union_bindingdb": {
            "baseline_conflicts": 16,
            "recovery_conflicts": 14,
            "overlap": len(overlap_keys),
            "union": len(union_keys),
            "union_by_assay": dict(sorted(union_counts.items())),
        },
    }


def _route(row: dict[str, Any]) -> dict[str, Any]:
    base = {
        "route_id": "",
        "route_group": "",
        "route_label": "",
        "source_id": "",
        "possible_under_current_contract": False,
        "requires_contract_or_protocol_change": False,
        "requires_new_data_collection_or_access": False,
        "existing_frozen_data_exhausted": False,
        "unexamined_existing_data_rows_remaining": 0,
        "actual_verified_new_formal_Ki": 0,
        "actual_verified_new_formal_Kd": 0,
        "hypothetical_scenario_reference": "",
        "hypothetical_added_Ki_not_counted": 0,
        "hypothetical_added_Kd_not_counted": 0,
        "hypothetical_note": "",
        "decision": "",
        "stop_criterion": "",
        "estimated_cost_effort": "",
        "archived_whitelist_status": "",
        "evidence_reference": "",
    }
    base.update(row)
    return base


def build_route_decision_table(data: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Combine archived 13 public source routes with task-5 current/contract-change routes."""
    public_rows = data["csv"]["stage25_6_public_source_csv"]
    stage256 = data["json"]["stage25_6_strategy_json"]
    _require(len(public_rows) == 13, f"public source rows {len(public_rows)} != 13")
    _require(list(stage256["denominator_ledger"].keys()), "Stage 2.5.6 denominator missing")
    _require(stage256["denominator_ledger"]["chembl_kept_groups_15"] == 15, "denom kept != 15")
    _require(stage256["denominator_ledger"]["chembl_clean_groups"] == 0, "denom clean != 0")
    _require(stage256["denominator_ledger"]["official_Ki_so_far"] == 2, "denom Ki != 2")
    _require(stage256["denominator_ledger"]["official_Kd_so_far"] == 0, "denom Kd != 0")
    _require(stage256["denominator_ledger"]["required_additional_Ki_for_200"] == 198, "denom Ki shortfall != 198")
    _require(stage256["denominator_ledger"]["required_additional_Kd_for_200"] == 200, "denom Kd shortfall != 200")

    routes: list[dict[str, Any]] = []
    for pub in public_rows:
        source = pub["source_id"]
        if source == "BindingDB_direct":
            route_group = "CURRENT_CONTRACT_EXISTING_DATA_EXHAUSTED"
            possible = True
            contract_change = False
            new_data = True
            exhausted = True
            hypothetical_ref = "S1_and_S2_existing_two_dev_rows_and_19_BindingDB_conflicts"
            hyp_ki = "unquantified_new_release"
            hyp_kd = "unquantified_new_release"
            hyp_note = (
                "Frozen snapshot exhausted (9,999 numeric -> 9,967 RDKit -> 568 strict -> 548 valid -> "
                "381 kept + 14 conflicts -> clean 6 = 4 baseline + 2 DEV_ONLY); 0 new formal increment. "
                "S1 (+2 Ki) and S2 (+18 Ki/+1 Kd conflict union; combined S2 +20 Ki/+4 Kd with ChEMBL) are "
                "not counted hypotheticals."
            )
            decision = "KEEP_FROZEN_SNAPSHOT_EXHAUSTED; PROSPECTIVE_NEW_RELEASE_NOT_ACQUIRED"
        elif source == "RCSB_PDB":
            route_group = "CURRENT_CONTRACT_STRUCTURE_SUPPORT_ONLY"
            possible = True
            contract_change = False
            new_data = False
            exhausted = True
            hypothetical_ref = "none"
            hyp_ki = 0
            hyp_kd = 0
            hyp_note = "CC0 structure coordinates/CCD only; no binding affinity values, cannot add Ki/Kd samples."
            decision = "KEEP_AS_STRUCTURE_ONLY_REFERENCE"
        elif source == "ChEMBL_37":
            route_group = "CONTRACT_CHANGE_REQUIRED"
            possible = False
            contract_change = True
            new_data = False
            exhausted = True
            hypothetical_ref = "S3_plus_ChEMBL15_condition_sensitivity"
            hyp_ki = "0_direct_or_unquantified_S3"
            hyp_kd = "0_direct_or_unquantified_ChEMBL15_sensitivity"
            hyp_note = (
                "2,064->406->37->18->15 kept->0 clean; all 15 license-rejected and leakage/exposure flagged; "
                "S3 excluded 1,658 (IC50/kinetics/thermodynamics) not eligible under current contract; "
                "all counterfactual relaxations are NOT counted."
            )
            decision = "REJECT_UNDER_FROZEN_CONTRACT_AND_EXCLUDE_FROM_GAIN"
        elif source == "LIT-PCBA":
            route_group = "CONTRACT_CHANGE_REQUIRED_REFERENCE_ONLY"
            possible = False
            contract_change = True
            new_data = False
            exhausted = True
            hypothetical_ref = "none"
            hyp_ki = 0
            hyp_kd = 0
            hyp_note = "Leakage reference dataset only; not an affinity source and not whitelisted."
            decision = "KEEP_AS_LEAKAGE_REFERENCE_ONLY"
        elif source == "PubChem":
            route_group = "CONTRACT_CHANGE_REQUIRED_AUXILIARY_ONLY"
            possible = False
            contract_change = True
            new_data = False
            exhausted = True
            hypothetical_ref = "none"
            hyp_ki = 0
            hyp_kd = 0
            hyp_note = "Auxiliary CID/stereochemistry metadata only (CID 44593548 / 11413609); not an affinity source."
            decision = "AUXILIARY_ONLY_NO_AFFINITY_GAIN"
        else:
            route_group = "CONTRACT_CHANGE_REQUIRED_NOT_WHITELISTED_OR_ACCESS_GATED"
            possible = False
            contract_change = True
            new_data = False
            exhausted = True
            hypothetical_ref = "S4_hypothetical_license_gtopdb_pdbbindplus_or_noncommercial_sources"
            hyp_ki = "unquantified"
            hyp_kd = "unquantified"
            hyp_note = "Outside frozen license whitelist or access-gated/unavailable; 0 activity rows acquired; no estimate counted."
            decision = pub["acquisition_decision"]
        routes.append(
            _route(
                {
                    "route_id": f"PUB-{int(pub['priority_rank']):02d}",
                    "route_group": route_group,
                    "route_label": f"Archived Stage 2.5.6 public source route: {source}",
                    "source_id": source,
                    "possible_under_current_contract": possible,
                    "requires_contract_or_protocol_change": contract_change,
                    "requires_new_data_collection_or_access": new_data,
                    "existing_frozen_data_exhausted": exhausted,
                    "unexamined_existing_data_rows_remaining": 0,
                    "actual_verified_new_formal_Ki": 0,
                    "actual_verified_new_formal_Kd": 0,
                    "hypothetical_scenario_reference": hypothetical_ref,
                    "hypothetical_added_Ki_not_counted": hyp_ki,
                    "hypothetical_added_Kd_not_counted": hyp_kd,
                    "hypothetical_note": hyp_note,
                    "decision": decision,
                    "stop_criterion": pub["stop_criterion"],
                    "estimated_cost_effort": pub["estimated_cost_effort"],
                    "archived_whitelist_status": pub["contract_whitelist_status"],
                    "evidence_reference": (
                        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/"
                        "public_source_verification_and_reacquisition.csv"
                    ),
                }
            )
        )

    # Task-specific routes not represented by a single public source row.
    routes.append(
        _route(
            {
                "route_id": "CC-01",
                "route_group": "CURRENT_CONTRACT_ELIGIBLE_REQUIRES_NEW_PRIMARY_DATA_AND_OWNER_DECISION",
                "route_label": "BindingDB dev-only two rows 410527/410529: resolve 2012 primary stereo and compound-label evidence; owner promotion decision required",
                "source_id": "BindingDB_direct",
                "possible_under_current_contract": True,
                "requires_contract_or_protocol_change": False,
                "requires_new_data_collection_or_access": True,
                "existing_frozen_data_exhausted": True,
                "unexamined_existing_data_rows_remaining": 0,
                "actual_verified_new_formal_Ki": 0,
                "actual_verified_new_formal_Kd": 0,
                "hypothetical_scenario_reference": "S1_hypothetical_promote_two_dev_only_rows",
                "hypothetical_added_Ki_not_counted": 2,
                "hypothetical_added_Kd_not_counted": 0,
                "hypothetical_note": (
                    "Evidence-backed only as a conditional upper bound: 410527 (3I4A/S key) and 410529 (2JAJ/S key) "
                    "are DEV_ONLY with unspecified stereo/provided-vs-structure key conflict and unresolved 2012 labels; "
                    "if both were resolved and owner-approved, +2 Ki at best (4/200, still 196 short); not counted."
                ),
                "decision": "DO_NOT_PROMOTE_WITHOUT_NEW_PRIMARY_EVIDENCE_AND_OWNER_APPROVAL",
                "stop_criterion": "Stop as standalone completion path: even +2 Ki yields Ki 4/200 (196 short) and 0 Kd.",
                "estimated_cost_effort": "medium (publisher/primary literature retrieval; no evidence current access succeeds)",
                "archived_whitelist_status": "ALLOWED_SOURCE_BUT_DEV_ONLY_UNRESOLVED",
                "evidence_reference": (
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/"
                    "step11_stage2_5_5_w1_p0_p1_followup_audit.json; stage 2.5.6 scenario S1"
                ),
            }
        )
    )
    routes.append(
        _route(
            {
                "route_id": "CC-02",
                "route_group": "CURRENT_CONTRACT_ELIGIBLE_REQUIRES_NEW_PRIMARY_DATA_VERIFICATION",
                "route_label": "BindingDB dedup-conflict union (16 baseline + 14 recovery - 11 overlap = 18 Ki + 1 Kd) primary-source verification",
                "source_id": "BindingDB_direct",
                "possible_under_current_contract": True,
                "requires_contract_or_protocol_change": False,
                "requires_new_data_collection_or_access": True,
                "existing_frozen_data_exhausted": True,
                "unexamined_existing_data_rows_remaining": 0,
                "actual_verified_new_formal_Ki": 0,
                "actual_verified_new_formal_Kd": 0,
                "hypothetical_scenario_reference": "S2_hypothetical_resolve_all_known_conflicts_and_dev_rows",
                "hypothetical_added_Ki_not_counted": 18,
                "hypothetical_added_Kd_not_counted": 1,
                "hypothetical_note": (
                    "Dedup-conflict groups were dropped at log10_nM_std>0.5; resolving each requires new primary-source "
                    "verification, not existing-data reanalysis. Combined S2 adds 2 dev Ki + 18 conflict Ki + 3 ChEMBL "
                    "conflict Kd (plus 1 BindingDB conflict Kd) = 20 Ki / 4 Kd upper bound; all hypothetical, not counted."
                ),
                "decision": "STOP_AS_COMPLETION_ROUTE_REQUIRES_PRIMARY_RECORDS_AND_REAUDIT",
                "stop_criterion": "Stop claiming conflict resolution closes G4: optimistic S2 is 22/200 Ki and 4/200 Kd (178/196 short).",
                "estimated_cost_effort": "high (primary literature/patent/assay verification per conflict; owner effort)",
                "archived_whitelist_status": "ALLOWED_SOURCE_BUT_CONFLICT_DROPPED",
                "evidence_reference": (
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.json; "
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/step11_stage2_5_2_w1_g4_recovery_audit.json"
                ),
            }
        )
    )
    routes.append(
        _route(
            {
                "route_id": "CC-03",
                "route_group": "CURRENT_CONTRACT_ELIGIBLE_PROSPECTIVE_FUTURE_DATA_NOT_ACQUIRED",
                "route_label": "BindingDB direct future release prospective reacquisition (CC BY 4.0, allowed source; no download in this task)",
                "source_id": "BindingDB_direct",
                "possible_under_current_contract": True,
                "requires_contract_or_protocol_change": False,
                "requires_new_data_collection_or_access": True,
                "existing_frozen_data_exhausted": True,
                "unexamined_existing_data_rows_remaining": 0,
                "actual_verified_new_formal_Ki": 0,
                "actual_verified_new_formal_Kd": 0,
                "hypothetical_scenario_reference": "unquantified_future_release_not_counted",
                "hypothetical_added_Ki_not_counted": "unquantified",
                "hypothetical_added_Kd_not_counted": "unquantified",
                "hypothetical_note": (
                    "Current contract allows the source license, but frozen snapshot is exhausted and task 5 forbids new "
                    "download/collection. No future-release rows were inspected; 0 counted; yield is unknown and unsupported "
                    "to estimate without a bounded pilot."
                ),
                "decision": "OWNER_DECISION_REQUIRED_ON_FUTURE_BOUNDED_ACQUISITION_AND_BUDGET",
                "stop_criterion": "Do not imply future release will close 198/200 shortfall; require owner authorization and bounded pilot.",
                "estimated_cost_effort": "unknown/medium (new archive download, full leakage/3D re-audit; no acquisition in task 5)",
                "archived_whitelist_status": "ALLOWED_BindingDB_direct_CC_BY_4_0",
                "evidence_reference": "step11_stage1_g4_g6_contract.json license_whitelist; Stage 2.5.6 BindingDB_direct route",
            }
        )
    )
    routes.append(
        _route(
            {
                "route_id": "CR-01",
                "route_group": "CONTRACT_CHANGE_REQUIRED",
                "route_label": "ChEMBL final 15 kept groups: CC BY-SA 3.0 license + binding-site leakage for all 15, ligand overlap for 1, PDB exposure for 2",
                "source_id": "ChEMBL_37",
                "possible_under_current_contract": False,
                "requires_contract_or_protocol_change": True,
                "requires_new_data_collection_or_access": False,
                "existing_frozen_data_exhausted": True,
                "unexamined_existing_data_rows_remaining": 0,
                "actual_verified_new_formal_Ki": 0,
                "actual_verified_new_formal_Kd": 0,
                "hypothetical_scenario_reference": "ChEMBL15_condition_sensitivity_NOT_COUNTED",
                "hypothetical_added_Ki_not_counted": 0,
                "hypothetical_added_Kd_not_counted": "13_to_15_groups_if_contract_rules_changed_not_counted",
                "hypothetical_note": (
                    "No clean group under current contract; license-only or binding-site-only change leaves 0 eligible; "
                    "license+binding-site change hypothetically clears 13 groups/28 records; license+all listed leakage "
                    "rules hypothetically clears 15 groups/31 records. Such rules are NOT changed and hypothetical groups "
                    "are NOT counted; even 15 groups remain far below Kd 200 floor (hypothetical max 15/200 Kd)."
                ),
                "decision": "REJECT_UNDER_CURRENT_CONTRACT; OWNER_MUST_DECIDE_ANY_LICENSE/PROTOCOL_AMENDMENT",
                "stop_criterion": "No promotion/license change/leakage-threshold relaxation in this task; stop unless owner explicitly amends contract.",
                "estimated_cost_effort": "none for current audit; contract amendment + legal/leakage re-audit not authorized",
                "archived_whitelist_status": "REJECTED_CC_BY_SA_3_0",
                "evidence_reference": (
                    "step11_stage2_5_1_w1_chembl_g4_audit.json; step11_stage2_5_2 recovery JSON; "
                    "task-5 final15 group ledger and condition matrix CSV"
                ),
            }
        )
    )
    routes.append(
        _route(
            {
                "route_id": "CR-02",
                "route_group": "CONTRACT_CHANGE_REQUIRED",
                "route_label": "ChEMBL 3 dedup-conflict groups dropped at log10_nM_std>0.5 (all Kd)",
                "source_id": "ChEMBL_37",
                "possible_under_current_contract": False,
                "requires_contract_or_protocol_change": True,
                "requires_new_data_collection_or_access": True,
                "existing_frozen_data_exhausted": True,
                "unexamined_existing_data_rows_remaining": 0,
                "actual_verified_new_formal_Ki": 0,
                "actual_verified_new_formal_Kd": 0,
                "hypothetical_scenario_reference": "S2_hypothetical_resolve_all_known_conflicts_and_dev_rows",
                "hypothetical_added_Ki_not_counted": 0,
                "hypothetical_added_Kd_not_counted": 3,
                "hypothetical_note": (
                    "Three conflict groups could add at most 3 Kd only after primary-source resolution, ChEMBL license "
                    "change, leakage re-audit, dedup/exposure checks, and independent split; not counted."
                ),
                "decision": "KEEP_DROPPED_CONFLICT; DO_NOT_PROMOTE",
                "stop_criterion": "Conflict values cannot be selected by preference; require primary verification and owner contract change.",
                "estimated_cost_effort": "medium/high (primary assays for 3 conflicting Kd keys + protocol amendment)",
                "archived_whitelist_status": "REJECTED_CC_BY_SA_3_0",
                "evidence_reference": "task-5 g4_acquisition_chembl_conflict_groups.csv; step11_stage2_5_1_w1_chembl_g4_audit.json",
            }
        )
    )
    routes.append(
        _route(
            {
                "route_id": "CR-03",
                "route_group": "CONTRACT_CHANGE_REQUIRED_PROHIBITED_ENDPOINT_CONVERSION",
                "route_label": "ChEMBL 1,658 strict-filter-excluded activities (660 IC50/EC50 + 907 kinetic + 84 thermodynamic + 4 non-strict relation + 3 uppercase KD missing unit)",
                "source_id": "ChEMBL_37",
                "possible_under_current_contract": False,
                "requires_contract_or_protocol_change": True,
                "requires_new_data_collection_or_access": True,
                "existing_frozen_data_exhausted": True,
                "unexamined_existing_data_rows_remaining": 0,
                "actual_verified_new_formal_Ki": 0,
                "actual_verified_new_formal_Kd": 0,
                "hypothetical_scenario_reference": "S3_hypothetical_reacquire_chembl_excluded_1658_under_contract_change",
                "hypothetical_added_Ki_not_counted": "unquantified",
                "hypothetical_added_Kd_not_counted": "unquantified",
                "hypothetical_note": (
                    "1,658 excluded rows are not direct Kd '=' nM (IC50 substitution/kinetics/thermodynamics prohibited; "
                    "few relation/unit defects); 1,658 is row count, not eligible yield; no substitution or conversion allowed; not counted."
                ),
                "decision": "REJECT_ENDPOINT_SUBSTITUTION; STOP_UNDER_FROZEN_CONTRACT",
                "stop_criterion": "Never convert IC50/kinetics/thermodynamics into Kd/Ki; require direct verified values under owner agreement.",
                "estimated_cost_effort": "very high (legal + manual curation/primary verification across 1,658 rows)",
                "archived_whitelist_status": "REJECTED_CC_BY_SA_3_0",
                "evidence_reference": "step11_stage2_5_6/w1/chembl_2064_exclusion_and_disposition.csv; S3 scenario table",
            }
        )
    )
    routes.append(
        _route(
            {
                "route_id": "CR-04",
                "route_group": "CONTRACT_CHANGE_REQUIRED_NEW_LICENSED_SOURCES",
                "route_label": "Outside-whitelist sources GtoPdb/PDBbind+/PDBbind legacy/DrugBank/BioLiP/HiQBind/PDSP/Binding_MOAD",
                "source_id": "multiple_outside_whitelist",
                "possible_under_current_contract": False,
                "requires_contract_or_protocol_change": True,
                "requires_new_data_collection_or_access": True,
                "existing_frozen_data_exhausted": True,
                "unexamined_existing_data_rows_remaining": 0,
                "actual_verified_new_formal_Ki": 0,
                "actual_verified_new_formal_Kd": 0,
                "hypothetical_scenario_reference": "S4_hypothetical_license_gtopdb_pdbbindplus_or_noncommercial_sources",
                "hypothetical_added_Ki_not_counted": "unknown_unquantified",
                "hypothetical_added_Kd_not_counted": "unknown_unquantified",
                "hypothetical_note": (
                    "Archived Stage 2.5.6 live checks recorded HTTP 401/403/404, registration/API key, subscription/payment, "
                    "non-commercial terms, or secondary aggregation; 0 rows acquired; yield unknown and not estimated."
                ),
                "decision": "OWNER_LICENSE/PROTOCOL_DECISION_BEFORE_ANY_BOUNDED_PILOT",
                "stop_criterion": "No login/registration/payment/bypass attempted; stop without owner license approval and direct Kd/Ki pilot.",
                "estimated_cost_effort": "high/uncertain (commercial fee, subscription, legal review, primary validation)",
                "archived_whitelist_status": "OUTSIDE_WHITELIST_OR_ACCESS_GATED",
                "evidence_reference": "public_source_verification_and_reacquisition.csv rows 6-13; source_access_verification_log_20261228.csv",
            }
        )
    )
    routes.append(
        _route(
            {
                "route_id": "CR-05",
                "route_group": "CONTRACT_CHANGE_REQUIRED_PROTOCOL_RELAXATION_PROHIBITED",
                "route_label": "Any leakage-threshold relaxation, IC50 substitution, dev-row promotion without evidence, or dedup-rule relaxation",
                "source_id": "policy_change",
                "possible_under_current_contract": False,
                "requires_contract_or_protocol_change": True,
                "requires_new_data_collection_or_access": False,
                "existing_frozen_data_exhausted": True,
                "unexamined_existing_data_rows_remaining": 0,
                "actual_verified_new_formal_Ki": 0,
                "actual_verified_new_formal_Kd": 0,
                "hypothetical_scenario_reference": "ChEMBL15_condition_sensitivity/S1/S2/S3/S4_NOT_COUNTED",
                "hypothetical_added_Ki_not_counted": "not_counted",
                "hypothetical_added_Kd_not_counted": "not_counted",
                "hypothetical_note": (
                    "Not an evidence-backed acquisition route; requires owner protocol amendment and violates frozen "
                    "gate/claim invariants if applied. No criteria were relaxed."
                ),
                "decision": "NOT_AUTHORIZED_AND_NOT_PERFORMED",
                "stop_criterion": "Do not relax leakage thresholds, dedup conflict rule, endpoint filter, or promote dev rows.",
                "estimated_cost_effort": "not applicable to this audit",
                "archived_whitelist_status": "FROZEN_CONTRACT_NO_CHANGE",
                "evidence_reference": "step11_stage1_g4_g6_contract.json hard_prohibitions/leakage_thresholds",
            }
        )
    )

    # Validate route decisions and summary classification.
    _require(len(routes) == 21, f"route count {len(routes)} != 21")
    _require(len({r["route_id"] for r in routes}) == 21, "duplicate route IDs")
    for r in routes:
        _require(r["actual_verified_new_formal_Ki"] == 0, f"{r['route_id']} counted actual Ki != 0")
        _require(r["actual_verified_new_formal_Kd"] == 0, f"{r['route_id']} counted actual Kd != 0")
        _require(r["unexamined_existing_data_rows_remaining"] == 0, f"{r['route_id']} unexamined existing rows != 0")
    unexamined_current = [
        r for r in routes if r["route_group"].startswith("CURRENT_CONTRACT_") and r["requires_new_data_collection_or_access"]
    ]
    contract_change_routes = [r for r in routes if r["requires_contract_or_protocol_change"]]
    _require(len(unexamined_current) == 4, f"current-contract new-data routes {len(unexamined_current)} != 4")
    _require(
        all(r["requires_contract_or_protocol_change"] is False for r in unexamined_current),
        "current-contract route incorrectly requires contract change",
    )
    _require(
        all(r["possible_under_current_contract"] is False for r in contract_change_routes),
        "contract-change route marked currently possible",
    )
    route_summary = {
        "total_routes": len(routes),
        "public_source_routes_from_stage25_6": 13,
        "task5_current_contract_new_data_routes": len(unexamined_current),
        "contract_change_required_routes_including_public_sources": len(contract_change_routes),
        "unexamined_existing_data_routes_under_current_contract": 0,
        "unexamined_existing_data_rows_remaining": 0,
        "current_contract_route_ids_requiring_new_data_or_access": [r["route_id"] for r in unexamined_current],
        "contract_change_only_route_ids": [r["route_id"] for r in contract_change_routes],
        "actual_verified_new_formal_Ki": 0,
        "actual_verified_new_formal_Kd": 0,
        "note": (
            "All frozen snapshot rows are accounted for; zero unexamined existing-data rows remain. "
            "Current-contract routes CC-01..CC-03 still require new primary-source data/access and/or owner decision, "
            "produce 0 counted increase, and cannot close the 198 Ki / 200 Kd shortfall."
        ),
    }
    return routes, route_summary


def build_scenarios(data: dict[str, Any], ledger: dict[str, Any]) -> list[dict[str, Any]]:
    """Preserve measured S0 vs hypothetical S1-S4 plus ChEMBL15 condition sensitivity rows."""
    source_rows = {row["scenario_id"]: row for row in data["csv"]["stage25_6_scenarios_csv"]}
    _require(len(source_rows) == 5, "Stage 2.5.6 scenario rows != 5")
    expected_ids = {
        "S0_actual_verified_2026_12_28",
        "S1_hypothetical_promote_two_dev_only_rows",
        "S2_hypothetical_resolve_all_known_conflicts_and_dev_rows",
        "S3_hypothetical_reacquire_chembl_excluded_1658_under_contract_change",
        "S4_hypothetical_license_gtopdb_pdbbindplus_or_noncommercial_sources",
    }
    _require(set(source_rows) == expected_ids, "Stage 2.5.6 scenario IDs changed")
    s0 = source_rows["S0_actual_verified_2026_12_28"]
    _require(s0["scenario_type"] == "MEASURED_ACTUAL", "S0 not MEASURED_ACTUAL")
    _require(s0["is_counted_in_official_gate"] == "TRUE", "S0 not counted")
    _require(int(s0["confirmed_new_formal_Ki"]) == 0 and int(s0["confirmed_new_formal_Kd"]) == 0, "S0 gain != 0")
    _require(int(s0["official_Ki_before"]) == 2 and int(s0["official_Kd_before"]) == 0, "S0 official totals != 2/0")
    _require(int(s0["shortfall_Ki_to_200"]) == 198 and int(s0["shortfall_Kd_to_200"]) == 200, "S0 shortfall != 198/200")

    rows: list[dict[str, Any]] = [
        {
            "scenario_id": "S0_actual_verified_2026_12_28",
            "classification": "MEASURED_ACTUAL",
            "counted_in_official_gate": "true",
            "assumption": s0["assumption"],
            "added_formal_Ki": 0,
            "added_formal_Kd": 0,
            "hypothetical_unblocked_group_count": 0,
            "hypothetical_unblocked_valid_record_count": 0,
            "official_Ki_result_of_200": 2,
            "official_Kd_result_of_200": 0,
            "shortfall_Ki_to_200": 198,
            "shortfall_Kd_to_200": 200,
            "basis": (
                "Measured official baseline Ki 2/200, Kd 0/200; 18 clean groups; final ChEMBL 15 -> 0 clean; "
                "actual verified 2026-12-28 additional eligible = 0."
            ),
            "supported_by_existing_evidence": "true",
            "not_counted_reason": "",
        }
    ]
    s1 = source_rows["S1_hypothetical_promote_two_dev_only_rows"]
    _require(s1["is_counted_in_official_gate"] == "FALSE", "S1 marked counted")
    _require(int(s1["hypothetical_added_Ki"]) == 2 and int(s1["hypothetical_added_Kd"]) == 0, "S1 hypothetical != 2/0")
    rows.append(
        {
            "scenario_id": s1["scenario_id"],
            "classification": "HYPOTHETICAL_NOT_COUNTED",
            "counted_in_official_gate": "false",
            "assumption": s1["assumption"],
            "added_formal_Ki": 0,
            "added_formal_Kd": 0,
            "hypothetical_unblocked_group_count": 2,
            "hypothetical_unblocked_valid_record_count": 2,
            "official_Ki_result_of_200": 2,
            "official_Kd_result_of_200": 0,
            "shortfall_Ki_to_200": 198,
            "shortfall_Kd_to_200": 200,
            "basis": (
                "Hypothetical only: resolve experimental stereo/2012 label + owner promotion for 410527/410529 "
                "would add at most 2 Ki -> 4/200 Ki (196 short), 0/200 Kd (200 short). Not observed/counted."
            ),
            "supported_by_existing_evidence": "false_dev_only_unresolved_stereo_and_label",
            "not_counted_reason": "DEV_ONLY rows; experimental stereo and compound-number labels unresolved; no owner promotion.",
        }
    )
    s2 = source_rows["S2_hypothetical_resolve_all_known_conflicts_and_dev_rows"]
    _require(s2["is_counted_in_official_gate"] == "FALSE", "S2 marked counted")
    _require(int(s2["hypothetical_added_Ki"]) == 20 and int(s2["hypothetical_added_Kd"]) == 4, "S2 hypothetical != 20/4")
    rows.append(
        {
            "scenario_id": s2["scenario_id"],
            "classification": "HYPOTHETICAL_NOT_COUNTED",
            "counted_in_official_gate": "false",
            "assumption": s2["assumption"],
            "added_formal_Ki": 0,
            "added_formal_Kd": 0,
            "hypothetical_unblocked_group_count": 24,
            "hypothetical_unblocked_valid_record_count": "not_applicable_upper_bound_20Ki_4Kd",
            "official_Ki_result_of_200": 2,
            "official_Kd_result_of_200": 0,
            "shortfall_Ki_to_200": 198,
            "shortfall_Kd_to_200": 200,
            "basis": (
                "Hypothetical upper bound S2: BindingDB conflict union 18 Ki + 1 Kd, ChEMBL conflicts 3 Kd, "
                "plus 2 dev-only Ki = 20 Ki / 4 Kd -> 22/200 Ki (178 short), 4/200 Kd (196 short) even if "
                "ChEMBL license ignored and all conflicts resolved favorably. Not counted."
            ),
            "supported_by_existing_evidence": "false_conflict_dropped_rows_and_unverified_dev_rows",
            "not_counted_reason": "All conflict resolutions, license ignoring, and dev-row promotion are unobserved hypotheses.",
        }
    )
    s3 = source_rows["S3_hypothetical_reacquire_chembl_excluded_1658_under_contract_change"]
    _require(s3["is_counted_in_official_gate"] == "FALSE", "S3 marked counted")
    rows.append(
        {
            "scenario_id": s3["scenario_id"],
            "classification": "HYPOTHETICAL_NOT_COUNTED",
            "counted_in_official_gate": "false",
            "assumption": s3["assumption"],
            "added_formal_Ki": 0,
            "added_formal_Kd": 0,
            "hypothetical_unblocked_group_count": "not_applicable",
            "hypothetical_unblocked_valid_record_count": "not_applicable",
            "official_Ki_result_of_200": 2,
            "official_Kd_result_of_200": 0,
            "shortfall_Ki_to_200": 198,
            "shortfall_Kd_to_200": 200,
            "basis": (
                "1,658 excluded activities = 660 IC50 + 907 kinetic + 84 thermodynamic + 4 non-strict relation + "
                "3 uppercase KD missing unit. Not direct equilibrium Kd/Ki; conversion/substitution prohibited; "
                "1,658 is a row count, not eligible yield; no measured increase."
            ),
            "supported_by_existing_evidence": "false_requires_contract_change_endpoint_eligibility",
            "not_counted_reason": "Endpoint substitution/conversion and ChEMBL license change not allowed/observed.",
        }
    )
    s4 = source_rows["S4_hypothetical_license_gtopdb_pdbbindplus_or_noncommercial_sources"]
    _require(s4["is_counted_in_official_gate"] == "FALSE", "S4 marked counted")
    rows.append(
        {
            "scenario_id": s4["scenario_id"],
            "classification": "HYPOTHETICAL_NOT_COUNTED",
            "counted_in_official_gate": "false",
            "assumption": s4["assumption"],
            "added_formal_Ki": 0,
            "added_formal_Kd": 0,
            "hypothetical_unblocked_group_count": "unknown_no_data_acquired",
            "hypothetical_unblocked_valid_record_count": "unknown_no_data_acquired",
            "official_Ki_result_of_200": 2,
            "official_Kd_result_of_200": 0,
            "shortfall_Ki_to_200": 198,
            "shortfall_Kd_to_200": 200,
            "basis": "Outside-whitelist/access-gated sources; 0 rows acquired; no estimate counted.",
            "supported_by_existing_evidence": "false_requires_license_change_and_new_pilot",
            "not_counted_reason": "No data acquired, license/registration/payment blocked; unknown yield.",
        }
    )

    sens_meta = {
        "SENS-01_license_change_only": (
            "License whitelist changed only (hypothetical); leakage/binding-site rules unchanged.",
            "0 groups unblocked: binding-site leakage blocks all 15.",
        ),
        "SENS-02_binding_site_change_only": (
            "Binding-site leakage rule changed only (hypothetical); license unchanged.",
            "0 groups unblocked: ChEMBL CC BY-SA 3.0 still blocks all 15.",
        ),
        "SENS-03_license_plus_binding_site_change": (
            "License + binding-site leakage rule changed (hypothetical); ligand/PDB exposure rules unchanged.",
            "13 groups / 28 valid records would be unblocked by those two changes; 2 groups still have PDB exposure overlap "
            "(1LQD/2BSM) and 1 of those also ligand overlap. Not counted; still requires independent split and Kd 200 floor.",
        ),
        "SENS-04_all_listed_leakage_rules_plus_license": (
            "License + all listed leakage/exposure rules relaxed (hypothetical maximum sensitivity).",
            "15 groups / 31 valid records would be unblocked only by wholesale contract/rule changes; not counted and still only 15/200 Kd at max.",
        ),
        "SENS-05_all_leakage_without_license": (
            "All listed leakage/exposure rules relaxed without license change (hypothetical).",
            "0 groups unblocked: license blocker remains.",
        ),
    }
    for sens in ledger["condition_sensitivity"]:
        sens_id = sens["sensitivity_id"]
        if sens_id == "SENS-00_current_contract":
            continue
        assumption, extra = sens_meta[sens_id]
        rows.append(
            {
                "scenario_id": sens_id,
                "classification": "HYPOTHETICAL_CONDITION_SENSITIVITY_NOT_COUNTED",
                "counted_in_official_gate": "false",
                "assumption": assumption,
                "added_formal_Ki": 0,
                "added_formal_Kd": 0,
                "hypothetical_unblocked_group_count": sens["hypothetical_unblocked_group_count"],
                "hypothetical_unblocked_valid_record_count": sens["hypothetical_unblocked_valid_record_count"],
                "official_Ki_result_of_200": 2,
                "official_Kd_result_of_200": 0,
                "shortfall_Ki_to_200": 198,
                "shortfall_Kd_to_200": 200,
                "basis": (
                    f"{extra} Counterfactual unblocked groups={sens['hypothetical_unblocked_group_count']}, "
                    f"records={sens['hypothetical_unblocked_valid_record_count']}; "
                    "not eligible, not independent eval assignment, not counted."
                ),
                "supported_by_existing_evidence": "false_requires_contract_amendment",
                "not_counted_reason": "No license/leakage rule change applied; all values hypothetical sensitivity only.",
            }
        )
    _require(len(rows) == 10, f"scenario table rows {len(rows)} != 10")
    return rows


def build_markdown(
    data: dict[str, Any],
    provenance: dict[str, Any],
    funnel_rows: list[dict[str, Any]],
    reconciliation: dict[str, Any],
    ledger: dict[str, Any],
    routes: list[dict[str, Any]],
    route_summary: dict[str, Any],
    scenarios: list[dict[str, Any]],
    claim_flags: dict[str, bool],
    gate_snapshot: dict[str, Any],
) -> str:
    lines: list[str] = []
    add = lines.append
    add("# Stage 2.5.7 W1 Task 5 — G4 Sample-Acquisition Feasibility & Final-15 ChEMBL Reconciliation")
    add("")
    add(f"- Schema: `{SCHEMA_ID}`")
    add(f"- Stage/task: `{STAGE}` — {TASK}")
    add("- Scope: reading frozen evidence only; no network calls, no downloads, no model training/docking/inference, no contract/license changes.")
    add(f"- G4/G6/R4.1 status: `{gate_snapshot['G4_STATUS']}` / `{gate_snapshot['G6_STATUS']}` / `{gate_snapshot['R4_1_STATUS']}`; locked_v1 absent; all claim flags false.")
    add("- Official measured totals: **Ki 2/200, Kd 0/200** (shortfalls **198** Ki / **200** Kd); actual verified new eligible samples = **0**.")
    add("")
    add("## Executive decision")
    add("")
    add("- The frozen ChEMBL funnel is fully reconciled: **2,064 activities → 406 accepted direct numeric Kd → 37 strict-3D-valid records → 18 dedup groups → 15 kept / 3 conflict-dropped → 0 leakage-clean → 0 contract/license-eligible**.")
    add("- All 15 kept groups are ineligible under the current contract: all 15 are **CC BY-SA 3.0 (rejected)** and all 15 have **binding-site identity ≥0.40**; 1 also has ligand exact-SMILES/InChIKey/Tanimoto overlap; 2 have PDB exposure overlap (1LQD, 2BSM). The archived Stage 2.5.1 LIT-PCBA-unknown flag is resolved by the completed Stage 2.5.2 scan (15 ligands / 20 files / 1,565,523 ligands; 0 exact and 0 Tanimoto≥0.85 hits), and is no longer a blocker.")
    add("- **Zero unexamined existing-data rows remain** in the frozen snapshot. Current-contract routes that remain (BindingDB prospective new release, dev-only 2 rows after new primary evidence + owner decision, BindingDB conflict resolution after new primary verification) require new data/access and produce **0 counted gain**. Everything else needs an owner **license/protocol/leakage-rule amendment**, which was not performed.")
    add("- **Report honestly:** the 198/200 Ki and 200/200 Kd shortfall cannot be closed from the frozen whitelist snapshot. Even hypothetical S2 (all known conflicts + dev rows, ignoring ChEMBL license) reaches only **22/200 Ki and 4/200 Kd** (178/196 short). All S1-S4 and sensitivity figures are **NOT COUNTED**.")
    add("")
    add("## Input evidence verified by SHA-256")
    add("")
    add(f"- Verified frozen inputs: **{len(provenance)}** files; all SHA-256 and byte checks passed.")
    add("")
    add("| Input key | Relative path | Bytes | SHA-256 (prefix) |")
    add("|---|---|---:|---|")
    for key, meta in provenance.items():
        add(f"| `{key}` | `{meta['path']}` | {meta['bytes']} | `{meta['sha256'][:16]}…` |")
    add("")
    add("## 1. Funnel reconciliation (2064 → 406 → 37 → 18 → 15 → 0)")
    add("")
    add("| Step | Description | Count | Expected | Identity check |")
    add("|---|---|---:|---:|---|")
    for row in funnel_rows:
        add(
            f"| {row['step_id']} | {row['step_description']} | {row['count']} | {row['expected_count']} | {row['identity_check']} |"
        )
    add("")
    add("Reconciled identities: `2064 = 406 + 1658`; `1658 = 660 + 907 + 84 + 4 + 3`; `406 = 37 + 369`; "
        "`37 valid records → 18 groups → 15 kept + 3 conflict_dropped`; `15 → 0 leakage-clean → 0 contract-eligible`.")
    add("")
    lit = reconciliation["identities"]["chEMBL_lit_pcba_scan_resolution"]
    add(f"LIT-PCBA recheck context: archived unknown flags={lit['archived_stage251_unknown_flag_count']}, completed={lit['completed']}, "
        f"scanned ligands={lit['scanned_ligands']:,}, max Tanimoto={lit['max_tanimoto']}, exact/tanimoto≥0.85 hits=0/0.")
    add("")
    add("## 2. Final 15 kept ChEMBL groups (direct ledger reconciliation)")
    add("")
    add("| Group | Target | Ligand InChIKey | n rec | Median nM | PDBs | Current blockers / status |")
    add("|---|---|---|---:|---:|---|---|")
    for g in ledger["group_ledger"]:
        blockers = "; ".join(g["current_contract_blockers"])
        add(
            f"| `{g['group_id']}` | {g['target_chembl_id']} {g['target_pref_name']} | "
            f"`{g['ligand_inchikey']}` | {g['n_records']} | {g['median_nM']:.4g} | "
            f"{','.join(g['strict_3d_valid_pdb_ids'])} | {blockers} |"
        )
    add("")
    add("### Blocker / improvement summary")
    add("")
    exp = ledger["exposure_summary"]
    add(f"- Final 15: binding-site flagged **15/15**, ligand overlap flagged **{exp['groups_with_ligand_overlap_flag']}** "
        f"(`CHEMBL-G4GROUP:d35449e79249c609`, 2BSM), PDB exposure overlap flagged **{exp['groups_with_pdb_exposure_overlap']}** "
        "(1LQD, 2BSM), archived LIT-PCBA-unknown **15** resolved to zero hits by Stage 2.5.2.")
    add("- License blocker: **15/15** (CC BY-SA 3.0 rejected; frozen contract allows only `BindingDB_direct` CC BY 4.0 and `RCSB_PDB` CC0 1.0).")
    add(f"- Exposure details: {_json_compact(exp['pdb_exposure_group_details'])}")
    add("- Improvement conditions within current contract: **none remaining** for these 15 groups; the only resolved condition was the archived LIT-PCBA unknown (0 hits). Binding-site, ligand-overlap, PDB-exposure, and license barriers cannot be repaired by re-analysis or dedup alone.")
    add(f"- Same-target/duplication checks: {ledger['multi_group_targets']['note']} Within-final15 duplicate exact key/ligand/PDB counts = 0/0/0. "
        f"Cross-ledger overlaps: ChEMBL PDB overlap baseline-clean18={ledger['cross_ledger_checks']['chembl_pdb_overlap_baseline_clean18']}, "
        f"recovery-clean6={ledger['cross_ledger_checks']['chembl_pdb_overlap_recovery_clean6']}; "
        f"exact ligand/assay overlap baseline={ledger['cross_ledger_checks']['chembl_exact_ligand_assay_overlap_baseline_clean18']}, "
        f"recovery={ledger['cross_ledger_checks']['chembl_exact_ligand_assay_overlap_recovery_clean6']}.")
    add("")
    add("### ChEMBL-15 hypothetical condition sensitivity (not contract changes; NOT COUNTED)")
    add("")
    add("| Sensitivity | Assumption | Hypothetical unblocked groups | Hypothetical valid records | Official counted gain |")
    add("|---|---|---:|---:|---:|")
    for s in ledger["condition_sensitivity"]:
        add(
            f"| `{s['sensitivity_id']}` | {s['assumption']} | {s['hypothetical_unblocked_group_count']} | "
            f"{s['hypothetical_unblocked_valid_record_count']} | 0 |"
        )
    add("")
    add("License-only or binding-site-only changes clear 0 groups; license+binding-site changes clear 13 groups/28 records "
        "hypothetically; license+all listed leakage rules clear 15 groups/31 records hypothetically. No rule was changed; "
        "all are excluded from official counts and would still leave Kd far below 200.")
    add("")
    add("### ChEMBL 3 conflict-dropped groups (not part of final 15; closed cost ledger)")
    add("")
    add("| Group | Ligand | n | log10 std | Conflicting values (nM) | Reason |")
    add("|---|---|---:|---:|---|---|")
    for c in ledger["conflict_rows"]:
        add(
            f"| `{c['group_id']}` | `{c['ligand_inchikey']}` | {c['n_records']} | {c['log10_nM_std']:.4f} | "
            f"{', '.join(str(x) for x in c['value_nms'])} | {c['conflict_reason']} |"
        )
    cu = ledger["conflict_union_bindingdb"]
    add("")
    add(f"BindingDB conflict union supporting S2: baseline {cu['baseline_conflicts']} + recovery {cu['recovery_conflicts']} "
        f"- overlap {cu['overlap']} = {cu['union']} groups ({cu['union_by_assay']}). All resolutions require new primary "
        "verification and are excluded from official gain.")
    add("")
    add("## 3. Route decision table — current contract vs contract-change required")
    add("")
    add(f"- Total route rows: **{route_summary['total_routes']}** (13 archived public source routes from Stage 2.5.6 + 3 task-current routes + 5 contract-change task rows).")
    add("- Unexamined existing-data rows remaining under current contract: **0**.")
    add(f"- Current-contract routes requiring new data/access/owner decision (not counted): `{', '.join(route_summary['current_contract_route_ids_requiring_new_data_or_access'])}`.")
    add(f"- Contract-change-only routes: **{len(route_summary['contract_change_only_route_ids'])}** rows; no contract change applied.")
    add("")
    add("| Route | Group | Source | Current possible | Contract change | Requires new data/access | Actual counted Ki/Kd | Decision |")
    add("|---|---|---|---|---|---|---|---|")
    for r in routes:
        add(
            f"| `{r['route_id']}` | {r['route_group']} | {r['source_id']} | {_bool_str(r['possible_under_current_contract'])} | "
            f"{_bool_str(r['requires_contract_or_protocol_change'])} | {_bool_str(r['requires_new_data_collection_or_access'])} | "
            f"0 / 0 | {r['decision']} |"
        )
    add("")
    add("Route notes (key W1-only distinction):")
    add("- `BindingDB_direct`/`RCSB_PDB` are frozen-whitelist sources: snapshot audited/exhausted (BindingDB) or structure-only (RCSB); **prospective BindingDB release** (`CC-03`) or **new primary evidence** (`CC-01`, `CC-02`) requires data/access not available in the frozen snapshot, yields 0 counted increase, and needs owner decision.")
    add("- ChEMBL 15 groups (`CR-01`) and ChEMBL conflicts/1,658 excluded (`CR-02`/`CR-03`) require contract-license and/or leakage/protocol change; nothing was relaxed. Outside-whitelist sources (`CR-04`, `PUB-06`..`PUB-13`) remain registration/subscription/license-gated or unavailable.")
    add("- `CR-05`: no leakage threshold, endpoint filter, dedup rule, or dev-row promotion rule was relaxed.")
    add("")
    add("## 4. Scenario table — actual vs hypothetical and shortfall accounting")
    add("")
    add("| Scenario | Classification | Counted? | Added formal Ki/Kd (counted) | Hypothetical unblocked (groups/records) | Official Ki/200, Kd/200 | Shortfall Ki/Kd |")
    add("|---|---|---|---|---|---|---|")
    for s in scenarios:
        add(
            f"| `{s['scenario_id']}` | {s['classification']} | {s['counted_in_official_gate']} | "
            f"{s['added_formal_Ki']}/{s['added_formal_Kd']} | "
            f"{s['hypothetical_unblocked_group_count']}/{s['hypothetical_unblocked_valid_record_count']} | "
            f"{s['official_Ki_result_of_200']}/{s['official_Kd_result_of_200']} | "
            f"{s['shortfall_Ki_to_200']}/{s['shortfall_Kd_to_200']} |"
        )
    add("")
    add("- **Measured actual S0 only is counted**: 0/0 new → official 2/200 Ki, 0/200 Kd, shortfall 198/200.")
    add("- **S1** (+2 Ki max) → 4/200 Ki, 0/200 Kd (196/200 short) **if** unresolved stereo/labels were proven and owner promoted both DEV_ONLY rows; not counted.")
    add("- **S2** (+20 Ki/+4 Kd max) → 22/200 Ki, 4/200 Kd (178/196 short) even if all BindingDB/ChEMBL conflicts resolve and ChEMBL license is ignored; not counted.")
    add("- **S3** (1,658 excluded) and **S4** (new licensed sources) are unquantified/unknown and not counted; no IC50/kinetics/thermodynamics substitution or unverified estimates are allowed.")
    add("- **Sensitivity**: all condition-change rows are hypothetical and preserve official Ki 2/200, Kd 0/200; even the all-leakage+license maximum 15 groups would be only 15 Kd at most (185 short of 200) and requires contract amendment.")
    add("")
    add("## 5. Guardrails, limitations, and unresolved owner decisions")
    add("")
    add("- Zero-torch/zero-network generation: only stdlib parsing of pinned local evidence; no model inference, docking, RMSD, training, GPU, vault sealing, or new public source access in this task.")
    add("- Locked vault `~/.betelgeuze/sealed_r5_vault/locked_v1` observed absent: "
        f"{_bool_str(not gate_snapshot['locked_v1_present'])}; no sealed evaluation exposure.")
    add(f"- Claim flags: {_json_compact(claim_flags)}.")
    add("- Opening decision item: current frozen license whitelist (`BindingDB_direct` CC BY 4.0 + `RCSB_PDB` CC0 1.0) cannot close the G4 floor. Owner must decide whether to (a) keep contract and accept G4 blocked, (b) authorize a bounded prospective BindingDB acquisition/primary-data effort, or (c) amend license/protocol rules for ChEMBL/outside sources; no amendment or promotion is performed here.")
    add("- Distinction: ChEMBL screening CSV has 46 distinct assay IDs vs frozen 48 raw assays; 2,064 rows are the frozen denominator and the distinction is preserved.")
    add("- Output JSON self-hash is not embedded; all CSV/MD hashes are in `output_files_sha256` in the JSON (and MD is generated before JSON manifest finalization).")
    add("")
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"


def build_outputs(data: dict[str, Any]) -> dict[str, Any]:
    """Pure computation of all audit data/rows (no file writes)."""
    contract = _validate_contract(data)
    funnel_rows, reconciliation = reconcile_chembl_funnel(data)
    ledger = build_group_ledgers(data)
    routes, route_summary = build_route_decision_table(data)
    scenarios = build_scenarios(data, ledger)
    baseline = data["json"]["stage25_baseline_json"]
    recovery = data["json"]["stage25_2_recovery_json"]
    stage256 = data["json"]["stage25_6_strategy_json"]
    gate_snapshot = stage256["official_g4_gate_snapshot"]
    _require(gate_snapshot["G4_STATUS"] == "BLOCKED", "G4_STATUS != BLOCKED")
    _require(gate_snapshot["G6_STATUS"] == "BLOCKED", "G6_STATUS != BLOCKED")
    _require(gate_snapshot["R4_1_STATUS"] == "BLOCKED", "R4_1_STATUS != BLOCKED")
    _require(gate_snapshot["official_stage1_4_baseline_tier_a_eval_counts"] == {"Kd": 0, "Ki": 2}, "baseline counts changed")
    _require(gate_snapshot["locked_v1_present"] is False, "locked_v1 present in Stage 2.5.6 snapshot")
    _require(all(v is False for v in baseline["claim_flags"].values()), "baseline claim flag true")
    _require(all(v is False for v in recovery["claim_flags"].values()), "recovery claim flag true")
    _require(all(v is False for v in stage256["claim_flags"].values()), "stage 2.5.6 claim flag true")
    claim_flags = {k: False for k in ("claim_safe", "calibrated", "product_qualified", "scientific_validity_green", "scientifically_validated")}

    baseline_gate = baseline["g4_gate_result"]
    _require(baseline_gate["G4_STATUS"] == "BLOCKED", "baseline G4 gate not blocked")
    baseline_counts = baseline_gate["official_stage1_4_baseline_tier_a_eval_counts"]
    _require(int(baseline_counts["Kd"]) == 0, "baseline eval Kd != 0")
    _require(int(baseline_counts["Ki"]) == 2, "baseline eval Ki != 2")

    # Check context files carry false claim flags where present and no unexpected true claim.
    for context_key in ("stage25_3_p0_p1_json", "stage25_4_source_verification_json", "stage25_5_p0_p1_json"):
        ctx = data["json"][context_key]
        if isinstance(ctx.get("claim_flags"), dict):
            _require(all(v is False for v in ctx["claim_flags"].values()), f"{context_key} claim flag true")

    # Verify saved output rows invariants before serialization.
    _require(len(funnel_rows) == 16, f"funnel rows {len(funnel_rows)} != 16")
    _require(len(ledger["group_ledger"]) == 15, "group ledger != 15")
    _require(len(ledger["conflict_rows"]) == 3, "conflict rows != 3")
    _require(len(routes) == 21, "routes != 21")
    _require(len(scenarios) == 10, "scenarios != 10")
    _require(all(r["actual_verified_new_formal_Ki"] == 0 and r["actual_verified_new_formal_Kd"] == 0 for r in routes),
             "unexpected actual route gain")
    _require(sum(s["hypothetical_unblocked_group_count"] for s in ledger["condition_sensitivity"] if s["sensitivity_id"] == "SENS-00_current_contract") == 0, "current contract unblocked != 0")
    _require(all(s["actual_counted_gain_Ki"] == 0 and s["actual_counted_gain_Kd"] == 0 for s in ledger["group_ledger"]), "group actual gain != 0")

    script_sha = sha256_file(SCRIPT_PATH)
    locked_v1_path = Path.home() / ".betelgeuze" / "sealed_r5_vault" / "locked_v1"
    locked_v1_exists = locked_v1_path.exists()
    if locked_v1_exists:
        raise AuditError("locked_v1 unexpectedly exists; refusing to certify zero sealed exposure")
    generated_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    report: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "kind": AUDIT_KIND,
        "stage": STAGE,
        "task": TASK,
        "audit_status": "COMPLETE_RECONCILIATION_AND_DECISION_TABLE_NO_NEW_COLLECTION",
        "generated_at_utc": generated_at,
        "branch": "codex/step11-s25-w1-g4",
        "base_commit_before_task5": "758461a2614cbe037a77317440bfbdcaf6bf26d8",
        "previous_task4_commit": "758461a2614cbe037a77317440bfbdcaf6bf26d8",
        "script_path": "benchmarks/docking_search_v2/step11_stage2_5_7_w1_g4_acquisition_feasibility_audit.py",
        "script_sha256": script_sha,
        "scope_and_methodology": {
            "method": "Verify SHA-256/bytes of pinned frozen evidence; reconcile 2064->406->37->18->15->0 directly from CSV/JSON ledgers; build per-group blockers, overlap checks, condition matrix, sensitivity, routes and scenarios.",
            "data_collection": "NO new public source access, download, login, registration, payment, or contract/license change in this task.",
            "counting_rule": "Only S0 measured actual counts; S1-S4 and all condition sensitivity values are hypothetical_not_counted.",
            "existing_evidence_only": True,
        },
        "input_evidence_provenance": data["provenance"],
        "input_evidence_verification": {
            "all_verified": True,
            "input_count": len(data["provenance"]),
            "algorithm": "SHA-256 + exact byte length",
        },
        "contract_validation": contract,
        "non_sealing_zero_torch_zero_network": {
            "script_imports_torch": False,
            "script_uses_network": False,
            "new_public_source_access_in_task": False,
            "new_downloads": False,
            "login_registration_payment_performed": False,
            "training_executed": False,
            "docking_executed": False,
            "model_inference_executed": False,
            "gpu_used": False,
            "locked_v1_present": False,
            "locked_v1_path_label": "~/.betelgeuze/sealed_r5_vault/locked_v1",
            "claim_flags": claim_flags,
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "R4_1_STATUS": "BLOCKED",
        },
        "official_g4_gate_snapshot": gate_snapshot,
        "contract_facts": {
            "allowed_license_whitelist": ["BindingDB_direct (CC BY 4.0)", "RCSB_PDB (CC0 1.0)"],
            "chembl_license": "CC BY-SA 3.0 — rejected by frozen contract",
            "frozen_protocol_policy_unchanged": True,
            "no_dev_promotion": True,
            "no_ic50_or_endpoint_substitution": True,
        },
        "funnel_reconciliation": {
            "rows": funnel_rows,
            "summary": reconciliation["identities"],
            "identities": reconciliation["identities"],
            "strict_3d_invalid_reason_occurrences": reconciliation["strict_3d_invalid_reason_occurrences"],
            "checks_passed": reconciliation["checks_passed"],
            "source_evidence": reconciliation["source_evidence"],
        },
        "final15_chembl_group_ledger": ledger["group_ledger"],
        "condition_matrix_row_count": len(ledger["condition_rows"]),
        "condition_sensitivity": ledger["condition_sensitivity"],
        "exposure_and_leakage_summary": ledger["exposure_summary"],
        "multi_group_targets": ledger["multi_group_targets"],
        "cross_ledger_checks": ledger["cross_ledger_checks"],
        "bindingdb_conflict_union_supporting_S2": ledger["conflict_union_bindingdb"],
        "chembl_conflict_groups_dropped": ledger["conflict_rows"],
        "route_decision_summary": route_summary,
        "route_decision_table": routes,
        "scenario_table": scenarios,
        "official_verdict_and_shortfall": {
            "official_measured_Ki_of_200": 2,
            "official_measured_Kd_of_200": 0,
            "shortfall_Ki_to_200": 198,
            "shortfall_Kd_to_200": 200,
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "unexamined_existing_data_rows_remaining": 0,
            "current_contract_unexamined_new_data_routes": route_summary["current_contract_route_ids_requiring_new_data_or_access"],
            "contract_change_required_for_remaining_sources_or_ChEMBL": True,
            "owner_decision_required": True,
            "measurement_conclusion": "Frozen whitelist snapshot exhausted for G4; 0 new eligible samples; 198 Ki and 200 Kd short of 200 floor.",
        },
        "policy_decision_required": {
            "contract_whitelist_unchanged": True,
            "frozen_provenance_unchanged": True,
            "dev_rows_not_promoted": True,
            "criteria_not_relaxed": True,
            "not_decided_here": True,
            "open_question": "Owner must decide: keep frozen contract and accept G4 BLOCKED, authorize bounded new BindingDB acquisition/primary-source work, or amend license/protocol/leakage rules for ChEMBL/outside sources. No change was applied.",
        },
        "limitations": [
            "No new source access/download in task 5; all public source facts are from archived Stage 2.5.6 evidence.",
            "Hypothetical S1-S4 and all condition-sensitivity counts are not eligible samples and are not counted.",
            "ChEMBL 15 condition sensitivity values are split/dedup-external-evidence not formal eval assignment; even hypothetical all-leakage+license gives at most 15 groups.",
            "ChEMBL 1,658 excluded rows include IC50/kinetics/thermodynamics and a few non-strict/unit issues; row count is not eligible yield; no conversion was attempted.",
            "Screening CSV distinct assay count 46 vs frozen raw assays 48; 2,064 screening rows are retained as frozen denominator.",
            "Claim flags remain false; no training/docking/inference/sealing; G4/G6/R4.1 stay BLOCKED.",
        ],
        "assertion_flags": {
            "input_hashes_all_verified": True,
            "funnel_identities_all_passed": True,
            "fifteen_group_ledger_reconciled": True,
            "no_duplicate_within_final15": True,
            "no_unexamined_existing_data_rows": True,
            "no_actual_new_formal_gain": True,
            "hypothetical_not_counted": True,
            "no_contract_license_change_applied": True,
            "no_leakage_threshold_relaxed": True,
            "no_dev_row_promoted": True,
            "no_network_or_torch_in_generation_script": True,
            "locked_v1_absent": True,
        },
        "output_files_sha256": {
            "evidence_dir": "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w1",
            "evidence_json_self_hash_note": "JSON self-hash is not embedded; this map lists CSV and MD files.",
            "files": {},
        },
    }
    # Keep the script hash updated if script changes; script_sha computed at runtime.
    _require(not locked_v1_exists, "locked_v1 exists")
    return {
        "report": report,
        "funnel_rows": funnel_rows,
        "condition_rows": ledger["condition_rows"],
        "conflict_rows": ledger["conflict_rows"],
        "routes": routes,
        "scenarios": scenarios,
    }


def write_evidence(outputs: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Write CSV/MD/JSON evidence and verify output manifest. Fails if JSON >= 2 MiB."""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    report = outputs["report"]
    _write_csv(FUNNEL_CSV_PATH, FUNNEL_COLUMNS, outputs["funnel_rows"])
    _write_csv(GROUP_LEDGER_CSV_PATH, GROUP_LEDGER_COLUMNS, [_group_csv_row(g) for g in report["final15_chembl_group_ledger"]])
    _write_csv(CONDITION_MATRIX_CSV_PATH, CONDITION_COLUMNS, outputs["condition_rows"])
    _write_csv(CONFLICT_CSV_PATH, CONFLICT_COLUMNS, [_conflict_csv_row(c) for c in outputs["conflict_rows"]])
    _write_csv(ROUTE_CSV_PATH, ROUTE_COLUMNS, [_route_csv_row(r) for r in outputs["routes"]])
    _write_csv(SCENARIO_CSV_PATH, SCENARIO_COLUMNS, outputs["scenarios"])

    md = build_markdown(
        data,
        data["provenance"],
        outputs["funnel_rows"],
        report["funnel_reconciliation"],
        {
            "group_ledger": report["final15_chembl_group_ledger"],
            "condition_rows": outputs["condition_rows"],
            "conflict_rows": outputs["conflict_rows"],
            "condition_sensitivity": report["condition_sensitivity"],
            "exposure_summary": report["exposure_and_leakage_summary"],
            "cross_ledger_checks": report["cross_ledger_checks"],
            "multi_group_targets": report["multi_group_targets"],
            "conflict_union_bindingdb": report["bindingdb_conflict_union_supporting_S2"],
        },
        outputs["routes"],
        report["route_decision_summary"],
        outputs["scenarios"],
        report["non_sealing_zero_torch_zero_network"]["claim_flags"],
        report["official_g4_gate_snapshot"],
    )
    MD_PATH.write_text(md, encoding="utf-8")
    report["output_files_sha256"]["files"] = {
        FUNNEL_CSV_NAME: _file_meta(FUNNEL_CSV_PATH),
        GROUP_LEDGER_CSV_NAME: _file_meta(GROUP_LEDGER_CSV_PATH),
        CONDITION_MATRIX_CSV_NAME: _file_meta(CONDITION_MATRIX_CSV_PATH),
        CONFLICT_CSV_NAME: _file_meta(CONFLICT_CSV_PATH),
        ROUTE_CSV_NAME: _file_meta(ROUTE_CSV_PATH),
        SCENARIO_CSV_NAME: _file_meta(SCENARIO_CSV_PATH),
        MD_NAME: _file_meta(MD_PATH),
    }
    json_text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    json_bytes = json_text.encode("utf-8")
    if len(json_bytes) >= MAX_JSON_BYTES:
        raise AuditError(f"JSON evidence too large: {len(json_bytes)} >= {MAX_JSON_BYTES}")
    JSON_PATH.write_bytes(json_bytes)
    return report


def _file_meta(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    return {"bytes": len(raw), "sha256": sha256_bytes(raw)}


def _group_csv_row(g: dict[str, Any]) -> dict[str, Any]:
    return {
        "group_id": g["group_id"],
        "target_chembl_id": g["target_chembl_id"],
        "target_pref_name": g["target_pref_name"],
        "target_sequence_sha256": g["target_sequence_sha256"],
        "ligand_inchikey": g["ligand_inchikey"],
        "ligand_canonical_smiles": g["ligand_canonical_smiles"],
        "ligand_formula": g["ligand_formula"],
        "assay_type": g["assay_type"],
        "n_records": g["n_records"],
        "record_ids": "|".join(g["record_ids"]),
        "median_nM": g["median_nM"],
        "median_log10_nM": g["median_log10_nM"],
        "log10_nM_std": g["log10_nM_std"],
        "ph_values": "|".join(str(x) for x in g["ph_values"]),
        "temperature_c_values": "|".join(str(x) for x in g["temperature_c_values"]),
        "strict_3d_valid_pdb_ids": "|".join(g["strict_3d_valid_pdb_ids"]),
        "strict_3d_valid_hit_count": g["strict_3d_valid_hit_count"],
        "strict_3d_contact_positions": "|".join(str(x) for x in g["strict_3d_contact_positions"]),
        "same_target_group_count": g["same_target_group_count"],
        "same_target_other_group_ids": "|".join(g["same_target_other_group_ids"]),
        "shared_ligand_inchikey_within_final15": _bool_str(g["shared_ligand_inchikey_within_final15"]),
        "shared_pdb_within_final15": _bool_str(g["shared_pdb_within_final15"]),
        "exact_key_duplicate_within_final15": _bool_str(g["exact_key_duplicate_within_final15"]),
        "archived_leakage_flags": "|".join(g["archived_leakage_flags"]),
        "current_contract_blockers": "|".join(g["current_contract_blockers"]),
        "license_status": g["license_status"],
        "license_eligible": _bool_str(g["license_eligible"]),
        "leakage_clean_current": _bool_str(g["leakage_clean_current"]),
        "contract_tier_a_eligible": _bool_str(g["contract_tier_a_eligible"]),
        "lit_pcba_scan_resolved_by_stage2_5_2": _bool_str(g["lit_pcba_scan_resolved_by_stage2_5_2"]),
        "exposure_overlap_summary": _json_compact(g["exposure_overlap_summary"]),
        "improvement_conditions": _json_compact(g["improvement_possibilities"]),
        "required_contract_changes": _json_compact(g["required_contract_changes"]),
        "actual_counted_gain_Ki": g["actual_counted_gain_Ki"],
        "actual_counted_gain_Kd": g["actual_counted_gain_Kd"],
    }


def _conflict_csv_row(c: dict[str, Any]) -> dict[str, Any]:
    row = dict(c)
    row["record_ids"] = "|".join(c["record_ids"])
    row["value_nms"] = "|".join(str(x) for x in c["value_nms"])
    row["strict_3d_valid_pdb_ids"] = "|".join(c["strict_3d_valid_pdb_ids"])
    row["remediation_without_new_data"] = _bool_str(c["remediation_without_new_data"])
    row["requires_contract_change_even_if_resolved"] = _bool_str(c["requires_contract_change_even_if_resolved"])
    return row


def _route_csv_row(r: dict[str, Any]) -> dict[str, Any]:
    row = dict(r)
    for key in (
        "possible_under_current_contract",
        "requires_contract_or_protocol_change",
        "requires_new_data_collection_or_access",
        "existing_frozen_data_exhausted",
    ):
        row[key] = _bool_str(r[key])
    return row


def main() -> None:
    data = load_verified_inputs()
    outputs = build_outputs(data)
    report = write_evidence(outputs, data)
    print(
        json.dumps(
            {
                "status": report["audit_status"],
                "json_path": str(JSON_PATH.relative_to(REPO_ROOT)),
                "json_bytes": JSON_PATH.stat().st_size,
                "input_count": report["input_evidence_verification"]["input_count"],
                "funnel": "2064->406->37->18->15->0",
                "official_Ki": "2/200",
                "official_Kd": "0/200",
                "actual_verified_new_formal_gain": "0/0",
                "routes": report["route_decision_summary"]["total_routes"],
                "scenarios": len(report["scenario_table"]),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
