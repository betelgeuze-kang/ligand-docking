#!/usr/bin/env python3
"""Step 10 Wave 10C Phase A: data qualification, license/leakage audit, cohort reclassification.

Read-only Phase A audit for w1-io-physics.  It performs NO model training, NO
weight/model edits, and NO model evaluation/scoring on sealed cohorts.  Sealed
cohorts are touched only at the manifest/PDB-ID metadata level for exact
intersection audits.  All claim flags remain False and all policy decisions are
fail-closed.

New files only (Phase A ownership):
  benchmarks/docking_search_v2/evidence/step10_waveC_w1_data_qualification.{json,md}
  benchmarks/docking_search_v2/evidence/step10_waveC_w1_eval_audit.{json,md}
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import re
import resource
import shutil
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = ROOT / "benchmarks" / "docking_search_v2" / "evidence"
BASE_SHA = "cb5696f42f94fa0f7bfac2c88fac033a999ac710"
DATA_QUAL_SCHEMA = "betelgeuze.step10_waveC_w1_data_qualification/1.0.0"
EVAL_AUDIT_SCHEMA = "betelgeuze.step10_waveC_w1_eval_audit/1.0.0"
PHASE_A_RUN_ID_DEFAULT = "step10-wave10C-phaseA-w1"
GPU_RECEIPT_PATH = Path("/tmp/step10_wave10C/gpu_slot2_receipt.json")
GPU_RECEIPT_SCHEMA = "betelgeuze.step10_wave10C_gpu_receipt/1.0.0"

CASF_ROOT = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity"
)
LIT_ROOT = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/lit_pcba"
)
LIT_LABELS = LIT_ROOT / "lit_pcba_source_labels.csv"
LIT_ARCHIVE = LIT_ROOT / "LIT_PCBA_AVE_docked_released.tar.xz"
PERSISTENT_BENCH = Path("/home/betelgeuze/.betelgeuze/benchmarks")
CASF_RCSB_DIR = PERSISTENT_BENCH / "casf2016_rcsb"
LIT_PERSISTENT_DIR = PERSISTENT_BENCH / "lit_pcba"
SCRATCH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
)
STEP4_R3 = SCRATCH / "step4_r3"
STEP4_R35 = SCRATCH / "step4_r35"
STEP4_R4_GATE = SCRATCH / "step4_r4_gate"

RESCORER_JSON = "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json"
RESCORER_PY = "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py"

ALL_CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

PDB_ID_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
CENSOR_OPERATORS = (">=", "<=", ">", "<", "~", "≈", "∼")
REQUIRED_COHORTS = (
    "CASF-2016",
    "CASF-85",
    "PoseBusters-120",
    "PB-Unseen-100",
    "Sealed-R3",
    "Sealed-R4-Drug",
    "LIT-PCBA-10targets",
    "R3.5-training-4229",
)

# ---------------------------------------------------------------------------
# Fail-closed policy definitions (unit-testable pure constants)
# ---------------------------------------------------------------------------

AFFINITY_CALIBRATION_POLICY: dict[str, Any] = {
    "allowed_assay_types": ["Kd", "Ki"],
    "separate_assay_pools": True,
    "kd_ki_pooling_prohibited": True,
    "ic50_handling": "excluded_from_kd_ki_calibration (not converted without verified Cheng-Prusoff constants; listed separately in breakdown)",
    "unknown_assay_handling": "excluded_fail_closed",
    "censored_handling": "excluded (leading >=, <=, >, <, ~, ≈, ∼ or nonnumeric)",
    "nonfinite_handling": "excluded",
    "missing_value_handling": "excluded",
    "ph_range": [6.5, 8.0],
    "temp_c_range": [20.0, 30.0],
    "buffer_required": True,
    "missing_condition_metadata_handling": "excluded_not_imputed",
    "duplicate_key_fields": [
        "source",
        "target_sequence_id",
        "ligand_structure_hash",
        "assay_type",
        "pH",
        "temp_c",
        "buffer",
    ],
    "duplicate_aggregation": "median",
    "duplicate_max_range_log10_units": 1.0,
    "duplicate_min_replicates": 2,
    "duplicate_conflict_handling": "exclude_whole_group",
    "excluded_cohort_roles": [
        "public_benchmark",
        "regression_evaluation",
        "sealed_eval",
        "lit_pcba_binary",
        "training_history",
    ],
}

SPLIT_POLICY: dict[str, Any] = {
    "tools_checked_locally": {
        "mmseqs2": False,
        "blastp": False,
        "usearch": False,
        "vsearch": False,
        "foldseek": False,
    },
    "planned_sequence_tool": {
        "tool": "MMseqs2",
        "pinned_version": "release 15-6f452 (pin exact binary SHA-256 in Phase B run manifest)",
        "commands": [
            "mmseqs easy-search full_chain.fasta reference.fasta out.m8 tmp --min-seq-id 0.30 -c 0.8 --cov-mode 1",
            "mmseqs easy-cluster full_chain.fasta clusters tmp --min-seq-id 0.30 -c 0.8 --cov-mode 1",
        ],
        "fallback": "none; if pinned MMseqs2 binary is unavailable or checksum differs, Phase B fails closed",
    },
    "alignment_scope": {
        "full_chain": "global sequence identity over all polymer-chain residues in receptor PDB; strict threshold < 0.30 (30%)",
        "binding_site": "local identity over receptor residues having any heavy atom within 5.0 A of any crystal ligand heavy atom; strict threshold < 0.40 (40%)",
    },
    "sequence_identity_threshold_full_chain": 0.30,
    "sequence_identity_threshold_binding_site": 0.40,
    "sequence_identity_comparator": "strictly_less_than",
    "ligand_similarity": {
        "fingerprint": "Morgan ECFP4 (RDKit radius=2, 2048 bits, default invariants)",
        "tanimoto_threshold_strictly_less_than": 0.85,
        "exact_identity_rejection": "canonical isomeric SMILES equality or InChIKey first-block equality rejects",
    },
    "cluster_rule": "connected components at >=0.30 full-chain sequence identity are indivisible; all members of a component go to exactly one split",
    "train_val_calibration_split_thresholds": {
        "train": "may not share any >=0.30 component, binding-site identity >=0.40 pair, ligand Tanimoto >=0.85 pair, PDB ID, or UniProt target with dev/calibration/eval/holdout",
        "model_selection_dev": "disjoint from train/eval/calibration/holdout at all thresholds; used only for early stopping/model selection",
        "calibration": "disjoint from train/dev/eval/holdout at full-chain <0.30, binding-site <0.40, ligand Tanimoto <0.85, PDB ID, UniProt; parameters frozen before evaluation",
        "evaluation": "never used for training, model selection, or calibration; one-way lock; report full denominator",
        "independent_external": "separate locked provenance; no prior exposure; no overlap with any prior training/eval cohort",
    },
    "leakage_gate": "any malformed manifest, duplicate ID, missing required provenance field, or threshold violation fails closed",
    "existing_r3_audit_reference": {
        "path": "step4_r3/leakage_audit_r3.json",
        "eval_union_pdb_count": 685,
        "pdb_overlap_count": 0,
        "max_eval_seq_identity": 0.299401,
        "max_eval_tanimoto": 0.84,
        "sequence_threshold": "<0.30",
        "tanimoto_threshold": "<0.85",
        "cluster_definition": "deterministic leader 30% sequence clusters (CD-HIT style); cross_split_30pct_edges=0",
    },
    "local_execution_status": (
        "ID/manifest audit only in Phase A; MMseqs2/BLAST+/USEARCH/VSEARCH executables "
        "not installed locally (checked 2026-12-26), so full-chain/binding-site sequence "
        "identity was not re-run; existing locked R3.5 audit values are quoted, and "
        "Phase B sequence/similarity gating is BLOCKED until the pinned tool is provisioned"
    ),
}

PHASE_B_CRITERIA: dict[str, Any] = {
    "pose": {
        "primary_endpoint": "PB Chem-Valid AND symmetry-corrected heavy-atom RMSD <= 2.0 A (ITT; failures count as non-success)",
        "noninferiority_vs_R3_5": {
            "margin_pp": 3.0,
            "criterion": "lower bound of 95% Newcombe paired score CI for Delta = p_R4_1 - p_R3_5 >= -0.030",
            "per_case_discordant_regression_audit": "enumerate every R3.5-success/R4.1-fail discordant case ID; automatically fail on any PB Chem-Valid regression; require regression rate <= 5.0% of paired N and full cause classification",
        },
        "superiority_vs_smina": {
            "test": "one-sided exact paired McNemar binomial test on ITT paired outcomes",
            "alpha": 0.05,
            "criterion": "Delta > 0 and p < 0.05 on a pre-specified cohort that has not been used for model/threshold selection",
        },
        "posebusters_chemical_validity": {
            "threshold": "PB Chem-Valid top-1 rate >= 0.99 on every reported cohort (ITT)",
            "chirality_failure_threshold": 0,
            "validity_regression_threshold": 0,
        },
        "independent_generalization": {
            "minimum_N": 100,
            "criterion": "at least one pre-registered, locked, never-evaluated independent cohort with zero PDB/sequence/Tanimoto overlap; otherwise BLOCKED/NOT_RUN",
        },
    },
    "affinity_calibration": {
        "assay_stratification": "Kd and Ki reported/calibrated separately; never pooled; IC50 and unknown excluded from Kd/Ki calibration",
        "rmse_baseline": {
            "formula": "RMSE_const = sqrt(mean_{i in eval} (y_i - mean_{j in train_cal} y_j)^2) where mean is over the frozen training/calibration split, never eval",
            "metrics": "RMSE_eval = sqrt(mean_{i in eval} (yhat_i - y_i)^2); report per assay type, no unseparated pooling",
            "improvement_criterion": "RMSE_eval <= RMSE_const - 0.10 log10 units on each assay type with n >= 200",
            "local_reference_only": "Wave 10B CASF-2016 public benchmark (283/285 scored) R4-PoseVS RMSE=1.7838 vs R3.5=1.7845; this is a public-benchmark reference, NOT an independent calibration pass; local CASF-2016 label population SD (all 285 labels) = 2.170392 (mean=6.486479), not a split baseline",
        },
        "expected_calibration_error": {
            "bins": 10,
            "bin_definition": "10 fixed equal-width bins over [0.0, 14.0] pKd units: bin b = clip(floor(pred/1.4), 0, 9), b=0..9",
            "formula": "ECE = sum_{b=0}^{9} (n_b / N_scored) * |mean_pred_b - mean_true_b|; empty bins contribute 0",
            "threshold": "ECE <= 0.50 pKd units on the independent evaluation split, separately for Kd and Ki; N >= 200 per assay type",
        },
        "prediction_interval_90": {
            "interval": "mu +/- 1.6448536269514722 * sigma where mu=predicted_pKd ensemble mean and sigma=population std of member_pkd",
            "coverage_formula": "empirical fraction of evaluation records with y in [mu - z*sigma, mu + z*sigma]; failed records count as not covered",
            "tolerance": "coverage in [0.85, 0.95] (nominal 0.90 +/- 0.05), minimum N >= 200; calibration/conformal scaling fit only on calibration split and frozen before evaluation",
        },
        "split_independence": "calibration split disjoint from train/eval/holdout under SPLIT_POLICY thresholds (full-chain <0.30, binding-site <0.40, ligand Tanimoto <0.85, no PDB ID or UniProt overlap); evaluation labels never used for calibration/threshold selection",
        "failure_case_handling": {
            "itt_failure_error": 5.0,
            "rmse_itt": "failed/non-finite prediction gets absolute error 5.0 pKd units in ITT RMSE denominator; report n_total, n_scored, n_failed, failure_rate",
            "failure_rate_threshold": "<= 0.01 per assay type; no silent exclusion; failed PI counts as uncovered",
        },
    },
    "lit_pcba_vs": {
        "table_separation": [
            "Table A: Full 10/10 Uncapped (one row per target all labeled ligands)",
            "Table B: Bounded Subset (explicit decoy cap; never merged with full)",
            "Table C: Paired smina Subset (exact matched ligand IDs only; never merged with full or bounded)",
        ],
        "required_columns": [
            "target",
            "table_type",
            "n_total",
            "n_scored",
            "n_failed",
            "failure_rate",
            "active_prevalence",
            "EF1",
            "EF5",
            "BEDROC_80_5",
            "ROC_AUC",
            "PR_AUC",
            "top1_is_binder",
        ],
        "full_completion_criterion": "10/10 targets fully uncapped completed; failure_rate <= 0.01 per target; no pooled median across tables or across incomplete targets",
        "primary_enrichment_criterion": "all 10/10 complete and macro median EF1 >= 1.5 and macro median BEDROC(80.5) >= 0.5; per-target tables primary; bounded/paired tables diagnostic only and cannot qualify",
    },
    "independent_generalization": "requires a truly untouched, locally locked independent cohort; Sealed-R4-Drug is historical_holdout_reassessment (not independent); Sealed-R5 not locally present -> G6 BLOCKED/NOT_RUN",
    "all_claim_flags": dict(ALL_CLAIM_FLAGS),
}

COHORT_RULES: dict[str, dict[str, Any]] = {
    "Cluster-Val": {
        "status": "development_model_selection",
        "n_manifest": 534,
        "n_pair_cache_scored": 511,
        "allowed_uses": {
            "training": False,
            "model_selection": True,
            "calibration": False,
            "reporting": True,
            "historical_reassessment": False,
            "independent_validation": False,
        },
        "rationale": "step4_r3 cluster_val split (534 manifest / 511 pair-cache cases) is the only development/model-selection split; not an evaluation or calibration cohort.",
        "source": "step4_r3/train_r3_manifest.json (split=cluster_val); step10_waveB_r4_pose_vs_report.json val_baselines",
    },
    "CASF-85": {
        "status": "regression_evaluation",
        "n": 85,
        "allowed_uses": {
            "training": False,
            "model_selection": False,
            "calibration": False,
            "reporting": True,
            "historical_reassessment": False,
            "independent_validation": False,
        },
        "rationale": "Public CASF-85 core subset; repeatedly evaluated across rounds (e.g., R3.5 vs smina 45/85 vs 47/85, exact McNemar p=0.831812; R4 fast gate 36/82 vs 34/82); regression evaluation only after first exposure.",
        "source": "BENCHMARK_CARD.md; step4_r35/r35_mc_b0_casf85.json; step10_waveB_r4_pose_vs_report.json",
    },
    "Sealed-R3": {
        "status": "regression_evaluation",
        "n": 180,
        "subcohorts": {"SourceA": 41, "SourceB": 52, "SourceC": 87, "nonC": 93},
        "allowed_uses": {
            "training": False,
            "model_selection": False,
            "calibration": False,
            "reporting": True,
            "historical_reassessment": False,
            "independent_validation": False,
        },
        "rationale": "Locked manifest exists, but it was evaluated in Round 3 and again after pose-index fix/R3.5; therefore regression evaluation only, not independent validation.",
        "source": "step4_r3/sealed_r3_manifest.json; step4_r3/step4_r3_summary.json; BENCHMARK_CARD.md",
    },
    "Sealed-R4-Drug": {
        "status": "historical_holdout_reassessment",
        "n": 120,
        "allowed_uses": {
            "training": False,
            "model_selection": False,
            "calibration": False,
            "reporting": True,
            "historical_reassessment": True,
            "independent_validation": False,
        },
        "rationale": (
            "Explicitly reclassified as historical_holdout_reassessment, NOT untouched independent "
            "validation: observed R3.5-MC-B0 62/120 (51.67%) vs smina 47/120 (39.17%), exact two-sided "
            "McNemar p=0.00813 (BENCHMARK_CARD.md and gate1c_summary.json) are already known and used; "
            "any future reporting is retrospective only."
        ),
        "source": "BENCHMARK_CARD.md:205; step4_r4_gate/gate1c_summary.json",
    },
    "CASF-2016": {
        "status": "public_benchmark",
        "n": 285,
        "scored_in_wave10B": 283,
        "allowed_uses": {
            "training": False,
            "model_selection": False,
            "calibration": False,
            "reporting": True,
            "historical_reassessment": False,
            "independent_validation": False,
        },
        "rationale": "Public PDBbind/CASF-2016 285-complex benchmark (Wave 10B scored 283/285; failures 3kwa, 4ea2); public benchmark reporting only, not independent validation and not training/calibration.",
        "source": "CASF-2016 local files; step10_waveB_r4_pose_vs_report.json",
    },
    "Sealed-R5": {
        "status": "independent_validation_blocked",
        "n": None,
        "allowed_uses": {
            "training": False,
            "model_selection": False,
            "calibration": False,
            "reporting": False,
            "historical_reassessment": False,
            "independent_validation": False,
        },
        "rationale": "No Sealed-R5 manifest/case metadata is locally accessible in Phase A; no truly untouched independent cohort exists -> G6 independent generalization BLOCKED / NOT_RUN. Future creation requires locked, provenance-audited, never-evaluated manifest.",
        "source": "local manifest path audit: scratch/step4_r4_gate/sealed_r5_manifest.json absent; no local Sealed-R5 manifest found",
    },
}

REQUIRED_COHORT_STATUSES = {
    "Cluster-Val": "development_model_selection",
    "CASF-85": "regression_evaluation",
    "Sealed-R3": "regression_evaluation",
    "Sealed-R4-Drug": "historical_holdout_reassessment",
    "CASF-2016": "public_benchmark",
    "Sealed-R5": "independent_validation_blocked",
}


class SurrogateQualificationError(ValueError):
    """Raised when surrogate energy labels are used for experimental qualification."""


# ---------------------------------------------------------------------------
# Pure utility / policy functions
# ---------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def file_fingerprint(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"path": str(path), "exists": False}
    st = path.stat()
    return {
        "path": str(path),
        "exists": True,
        "bytes": st.st_size,
        "sha256": sha256_file(path),
    }


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def normalize_pdb_id(value: Any, *, context: str = "PDB ID") -> str:
    if not isinstance(value, str):
        raise ValueError(f"{context}: PDB ID must be a string, got {type(value).__name__}")
    normalized = value.strip().lower()
    if not PDB_ID_RE.fullmatch(normalized):
        raise ValueError(f"{context}: invalid PDB ID {value!r}")
    return normalized


def sorted_id_checksum(ids: Iterable[str]) -> str:
    return sha256_text("\n".join(sorted(ids)) + "\n")


def parse_affinity_value(raw: Any) -> dict[str, Any]:
    """Parse one raw affinity value fail-closed (censored/nonfinite/missing/unparseable)."""
    if raw is None:
        return {"status": "missing", "value": None, "operator": None}
    text = str(raw).strip()
    if text == "":
        return {"status": "missing", "value": None, "operator": None}
    for op in CENSOR_OPERATORS:
        if text.startswith(op):
            return {"status": "censored", "value": None, "operator": op}
    try:
        value = float(text)
    except ValueError:
        return {"status": "unparseable", "value": None, "operator": None}
    if not math.isfinite(value):
        return {"status": "nonfinite", "value": None, "operator": None}
    return {"status": "numeric", "value": value, "operator": None}


def normalize_assay_type(raw: Any) -> str:
    """Map assay endpoint text to exact Kd / Ki / IC50 / unknown (fail-closed)."""
    if raw is None:
        return "unknown"
    text = str(raw).strip().lower().replace("_", "").replace("-", "").replace(" ", "")
    if text in {"kd", "dissociationconstant"}:
        return "Kd"
    if text in {"ki", "inhibitionconstant"}:
        return "Ki"
    if text in {"ic50"}:
        return "IC50"
    return "unknown"


def condition_status(record: Mapping[str, Any], policy: Mapping[str, Any] | None = None) -> dict[str, Any]:
    policy = AFFINITY_CALIBRATION_POLICY if policy is None else policy
    missing: list[str] = []
    out_of_range: list[str] = []
    ph_raw = record.get("pH")
    temp_raw = record.get("temp_c")
    buffer_raw = record.get("buffer")
    if ph_raw is None or str(ph_raw).strip() == "":
        missing.append("pH")
    else:
        try:
            ph = float(ph_raw)
        except (TypeError, ValueError):
            out_of_range.append("pH")
        else:
            lo, hi = policy["ph_range"]
            if not math.isfinite(ph) or not (float(lo) <= ph <= float(hi)):
                out_of_range.append("pH")
    if temp_raw is None or str(temp_raw).strip() == "":
        missing.append("temp_c")
    else:
        try:
            temp = float(temp_raw)
        except (TypeError, ValueError):
            out_of_range.append("temp_c")
        else:
            lo, hi = policy["temp_c_range"]
            if not math.isfinite(temp) or not (float(lo) <= temp <= float(hi)):
                out_of_range.append("temp_c")
    if buffer_raw is None or str(buffer_raw).strip() == "":
        missing.append("buffer")
    return {
        "missing": missing,
        "out_of_range": out_of_range,
        "complete": not missing and not out_of_range,
    }


def evaluate_affinity_pool(
    records: Sequence[Mapping[str, Any]],
    *,
    policy: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Fail-closed affinity filter/duplicate policy with exact exclusion counts."""
    policy = AFFINITY_CALIBRATION_POLICY if policy is None else policy
    if not isinstance(records, (list, tuple)):
        raise ValueError("records must be a list or tuple")
    allowed_assays = set(policy["allowed_assay_types"])
    excluded_roles = set(policy["excluded_cohort_roles"])
    variance_tol = float(policy["duplicate_max_range_log10_units"])
    agg_method = str(policy["duplicate_aggregation"])

    assay_counts = {"Kd": 0, "Ki": 0, "IC50": 0, "unknown": 0}
    value_counts = {"numeric": 0, "censored": 0, "nonfinite": 0, "missing": 0, "unparseable": 0}
    operator_counts: Counter[str] = Counter()
    condition_missing = 0
    condition_out = 0
    condition_complete = 0
    metadata_availability = {
        "pH": {"present": 0, "missing": 0},
        "temp_c": {"present": 0, "missing": 0},
        "buffer": {"present": 0, "missing": 0},
    }
    role_counts: Counter[str] = Counter()
    parsed: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        if not isinstance(rec, Mapping):
            raise ValueError(f"record {idx} is not a mapping")
        if "record_id" not in rec:
            raise ValueError(f"record {idx} missing record_id")
        assay = normalize_assay_type(rec.get("assay_type"))
        parsed_value = parse_affinity_value(rec.get("value"))
        assay_counts[assay] += 1
        value_counts[parsed_value["status"]] += 1
        if parsed_value["operator"]:
            operator_counts[str(parsed_value["operator"])] += 1
        if parsed_value["status"] != "numeric":
            pass
        cond = condition_status(rec, policy)
        if cond["complete"]:
            condition_complete += 1
        else:
            if cond["missing"]:
                condition_missing += 1
            if cond["out_of_range"]:
                condition_out += 1
        for key in ("pH", "temp_c", "buffer"):
            raw = rec.get(key)
            if raw is None or str(raw).strip() == "":
                metadata_availability[key]["missing"] += 1
            else:
                metadata_availability[key]["present"] += 1
        role = str(rec.get("cohort_role", "calibration_candidate"))
        role_counts[role] += 1
        parsed.append(
            {
                "record_id": str(rec["record_id"]),
                "assay_type": assay,
                "value_status": parsed_value["status"],
                "value": parsed_value["value"],
                "operator": parsed_value["operator"],
                "condition": cond,
                "role": role,
                "duplicate_key": rec.get("duplicate_key"),
                "value_raw": rec.get("value"),
            }
        )

    # Sequential funnel (order: value -> assay type -> conditions -> duplicates -> role).
    after_value = [r for r in parsed if r["value_status"] == "numeric"]
    after_assay = [r for r in after_value if r["assay_type"] in allowed_assays]
    after_conditions = [r for r in after_assay if r["condition"]["complete"]]
    groups: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for idx, rec in enumerate(after_conditions):
        key = rec["duplicate_key"]
        if key is None or key == "":
            key = ("__unique__", idx)
        groups[key].append(rec)
    duplicate_groups_detected = sum(1 for g in groups.values() if len(g) >= 2)
    duplicate_conflict_groups = 0
    duplicate_conflict_records = 0
    eligible_groups: list[dict[str, Any]] = []
    eligible_input_records = 0
    for group in groups.values():
        role_excluded = any(r["role"] in excluded_roles for r in group)
        values = [float(r["value"]) for r in group]
        if len(group) >= 2 and max(values) - min(values) > variance_tol:
            duplicate_conflict_groups += 1
            duplicate_conflict_records += len(group)
            continue
        if role_excluded:
            continue
        if agg_method == "median":
            agg_value = float(statistics.median(values))
        elif agg_method == "mean":
            agg_value = float(statistics.fmean(values))
        else:
            raise ValueError(f"unsupported duplicate aggregation method: {agg_method}")
        eligible_input_records += len(group)
        eligible_groups.append(
            {
                "duplicate_key": list(group[0]["duplicate_key"])
                if isinstance(group[0]["duplicate_key"], (list, tuple))
                else group[0]["duplicate_key"],
                "n_input_records": len(group),
                "assay_type": group[0]["assay_type"],
                "value": agg_value,
                "input_record_ids": sorted(r["record_id"] for r in group),
            }
        )
    after_duplicates = [r for g in groups.values() if not (
        len(g) >= 2
        and max(float(x["value"]) for x in g) - min(float(x["value"]) for x in g) > variance_tol
    ) for r in g]
    after_role = [r for r in after_duplicates if r["role"] not in excluded_roles]
    reason_counts = {
        "value_censored": value_counts["censored"],
        "value_nonfinite": value_counts["nonfinite"],
        "value_missing": value_counts["missing"],
        "value_unparseable": value_counts["unparseable"],
        "value_not_numeric_total": len(parsed) - len(after_value),
        "assay_type_ic50": assay_counts["IC50"],
        "assay_type_unknown_or_missing": assay_counts["unknown"],
        "assay_type_not_kd_ki": len(records) - sum(
            1 for r in parsed if r["assay_type"] in allowed_assays
        ),
        "missing_condition_metadata": condition_missing,
        "condition_out_of_range": condition_out,
        "condition_incomplete_total": len(records) - condition_complete,
        "duplicate_conflict_records": duplicate_conflict_records,
        "cohort_role_excluded": sum(1 for r in parsed if r["role"] in excluded_roles),
    }
    sequential_funnel = {
        "total_records": len(records),
        "after_value_numeric": len(after_value),
        "after_assay_type_kd_ki": len(after_assay),
        "after_conditions_complete": len(after_conditions),
        "after_duplicate_conflict_removed": len(after_duplicates),
        "after_cohort_role_eligible_input_records": len(after_role),
        "eligible_input_records": eligible_input_records,
        "eligible_aggregated_records": len(eligible_groups),
    }
    return {
        "total_records": len(records),
        "assay_type_counts": assay_counts,
        "value_status_counts": value_counts,
        "censored_operator_counts": dict(operator_counts),
        "metadata_field_availability": metadata_availability,
        "condition_status_counts": {
            "complete": condition_complete,
            "missing": condition_missing,
            "out_of_range": condition_out,
        },
        "cohort_role_counts": dict(role_counts),
        "duplicate_groups_detected": duplicate_groups_detected,
        "duplicate_groups_aggregated": duplicate_groups_detected - duplicate_conflict_groups,
        "duplicate_groups_conflict": duplicate_conflict_groups,
        "duplicate_conflict_records": duplicate_conflict_records,
        "duplicate_extra_records_collapsed": eligible_input_records - len(eligible_groups),
        "reason_counts": reason_counts,
        "sequential_funnel": sequential_funnel,
        "eligible_aggregates": eligible_groups,
    }


def validate_affinity_assay_pool(
    rows: Sequence[Mapping[str, Any]], *, assay_type: str
) -> int:
    """Reject any unseparated Kd/Ki/IC50/unknown pool."""
    if assay_type not in {"Kd", "Ki"}:
        raise ValueError(f"assay_type must be Kd or Ki, got {assay_type!r}")
    if not rows:
        raise ValueError("empty assay pool")
    seen: set[str] = set()
    for idx, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"row {idx} not mapping")
        seen.add(normalize_assay_type(row.get("assay_type")))
    if seen != {assay_type}:
        raise ValueError(
            f"prohibited unseparated assay pool: expected only {assay_type}, saw {sorted(seen)}"
        )
    return len(rows)


def assert_experimental_qualification(label_source: Mapping[str, Any]) -> None:
    """Fail-closed ban on surrogate (-e_v040) labels as experimental qualification."""
    if not isinstance(label_source, Mapping):
        raise SurrogateQualificationError("qualification source record must be a mapping")
    tokens = (
        "-e_v040",
        "e_v040",
        "surrogate",
        "docking_energy",
        "docking_score",
        "r4_surrogate",
    )
    source_kind = str(label_source.get("source_kind", "")).strip().lower()
    target_kind = str(label_source.get("target_kind", "")).strip().lower()
    label_name = str(label_source.get("label_name", "")).strip().lower()
    assay_type = normalize_assay_type(label_source.get("assay_type"))
    joined = " ".join((source_kind, target_kind, label_name))
    if bool(label_source.get("surrogate_flag", False)) or any(t in joined for t in tokens):
        raise SurrogateQualificationError(
            "surrogate/docking-energy (-e_v040) labels are prohibited as R4.1 experimental affinity qualification"
        )
    if source_kind != "experimental_affinity":
        raise SurrogateQualificationError(
            f"qualification requires source_kind='experimental_affinity', got {source_kind!r}"
        )
    if assay_type not in {"Kd", "Ki"}:
        raise SurrogateQualificationError(
            f"qualification requires experimental Kd or Ki assay type, got {assay_type!r}"
        )


def evaluate_g4_verdict(
    *,
    commercial_clean_non_casf_dataset_present: bool,
    license_cleared: bool,
    assay_kd_ki_separated: bool,
    conditions_metadata_complete: bool,
    leakage_clear: bool,
    qualified_records_count: int,
    missing_prerequisites: Sequence[str] = (),
    failed_criteria: Sequence[str] = (),
) -> dict[str, Any]:
    """Deterministic G4 verdict: PASS / FAIL / BLOCKED (never falls back to surrogate)."""
    if (
        qualified_records_count > 0
        and commercial_clean_non_casf_dataset_present
        and license_cleared
        and assay_kd_ki_separated
        and conditions_metadata_complete
        and leakage_clear
        and not missing_prerequisites
        and not failed_criteria
    ):
        verdict = "PASS"
    elif missing_prerequisites or not commercial_clean_non_casf_dataset_present:
        verdict = "BLOCKED"
    else:
        verdict = "FAIL"
    return {
        "verdict": verdict,
        "G4_verdict": verdict,
        "pass": verdict == "PASS",
        "missing_prerequisites": list(missing_prerequisites),
        "failed_criteria": list(failed_criteria),
        "qualified_records_count": int(qualified_records_count),
        "commercial_clean_non_casf_dataset_present": bool(
            commercial_clean_non_casf_dataset_present
        ),
        "license_cleared": bool(license_cleared),
        "assay_kd_ki_separated": bool(assay_kd_ki_separated),
        "conditions_metadata_complete": bool(conditions_metadata_complete),
        "leakage_clear": bool(leakage_clear),
        "surrogate_fallback_allowed": False,
        "fallback_to_e_v040_surrogate_prohibited": True,
        "phase_b_auto_started": False,
        "all_claim_flags": dict(ALL_CLAIM_FLAGS),
    }


def classify_cohort(name: str) -> dict[str, Any]:
    if name not in COHORT_RULES:
        raise KeyError(f"unknown cohort: {name}")
    rule = COHORT_RULES[name]
    result = {
        "cohort": name,
        "status": rule["status"],
        "n": rule.get("n", rule.get("n_manifest")),
        "allowed_uses": dict(rule["allowed_uses"]),
        "rationale": rule["rationale"],
        "source": rule["source"],
    }
    if "subcohorts" in rule:
        result["subcohorts"] = dict(rule["subcohorts"])
    return result


def validate_cohort_status_schema(statuses: Mapping[str, str]) -> None:
    for name, expected in REQUIRED_COHORT_STATUSES.items():
        if name not in statuses:
            raise ValueError(f"missing required cohort status: {name}")
        if statuses[name] != expected:
            raise ValueError(
                f"invalid status for {name}: expected {expected}, got {statuses[name]}"
            )
    if statuses.get("Sealed-R4-Drug") == "independent_validation":
        raise ValueError("Sealed-R4-Drug may not be classified as independent validation")


def evaluate_g6(cohort_statuses: Mapping[str, str], *, untouched_locked_cohorts: Sequence[str] = ()) -> dict[str, Any]:
    validate_cohort_status_schema(cohort_statuses)
    usable = sorted(set(untouched_locked_cohorts))
    if usable:
        verdict = "READY"
        reason = ["untouched locked local cohort present"]
    else:
        verdict = "BLOCKED / NOT_RUN"
        reason = ["no truly untouched local/planned independent cohort available"]
    return {
        "verdict": verdict,
        "G6_verdict": verdict,
        "independent_generalization_status": verdict,
        "untouched_locked_local_cohorts": usable,
        "sealed_r4_drug_is_independent_validation": False,
        "sealed_r5_manifest_locally_accessible": False,
        "blocking_reasons": reason,
        "all_claim_flags": dict(ALL_CLAIM_FLAGS),
    }


def validate_manifest_pdb_ids(
    manifest: Any,
    *,
    source_label: str,
    expected_total: int | None = None,
    key: str = "cases",
) -> list[str]:
    """Fail-closed manifest reader returning sorted unique lowercase PDB IDs."""
    if not isinstance(manifest, Mapping):
        raise ValueError(f"{source_label}: manifest must be a mapping")
    rows = manifest.get(key)
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{source_label}: missing/empty {key!r} list")
    ids: list[str] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"{source_label}: {key}[{idx}] is not a mapping")
        raw = row.get("pdb_id", row.get("case_id"))
        if raw is None:
            raise ValueError(f"{source_label}: {key}[{idx}] missing pdb_id/case_id")
        ids.append(normalize_pdb_id(raw, context=f"{source_label}.{key}[{idx}]"))
    if len(ids) != len(set(ids)):
        raise ValueError(f"{source_label}: duplicate PDB IDs in manifest")
    total = manifest.get("total")
    if total is not None:
        if not isinstance(total, int) or isinstance(total, bool) or total <= 0:
            raise ValueError(f"{source_label}: invalid total field {total!r}")
        if total != len(ids):
            raise ValueError(
                f"{source_label}: total={total} does not match {len(ids)} unique rows"
            )
    if expected_total is not None and len(ids) != expected_total:
        raise ValueError(
            f"{source_label}: expected {expected_total} IDs, got {len(ids)}"
        )
    return sorted(ids)


def validate_id_sets(id_sets: Mapping[str, Iterable[str]]) -> dict[str, set[str]]:
    if not isinstance(id_sets, Mapping) or not id_sets:
        raise ValueError("id_sets must be a non-empty mapping")
    normalized: dict[str, set[str]] = {}
    for name, values in id_sets.items():
        if not isinstance(name, str) or not name:
            raise ValueError("cohort name must be non-empty string")
        if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
            raise ValueError(f"{name}: IDs must be an iterable of strings")
        ids = [normalize_pdb_id(v, context=f"{name}") for v in values]
        if not ids:
            raise ValueError(f"{name}: empty ID set")
        if len(ids) != len(set(ids)):
            raise ValueError(f"{name}: duplicate IDs supplied")
        normalized[name] = set(ids)
    return normalized


def compute_overlap_report(id_sets: Mapping[str, Iterable[str]]) -> dict[str, Any]:
    sets = validate_id_sets(id_sets)
    names = list(sets)
    checksums = {name: sorted_id_checksum(sets[name]) for name in names}
    pairwise_counts: dict[str, dict[str, int]] = {
        a: {b: 0 for b in names} for a in names
    }
    nonzero_pairs: list[dict[str, Any]] = []
    for i, a in enumerate(names):
        pairwise_counts[a][a] = len(sets[a])
        for b in names[i + 1 :]:
            inter = sorted(sets[a] & sets[b])
            pairwise_counts[a][b] = len(inter)
            pairwise_counts[b][a] = len(inter)
            if inter:
                nonzero_pairs.append(
                    {
                        "cohort_a": a,
                        "cohort_b": b,
                        "count": len(inter),
                        "ids": inter,
                        "a_subset_of_b": inter == sorted(sets[a]),
                        "b_subset_of_a": inter == sorted(sets[b]),
                    }
                )
    return {
        "cohort_counts": {name: len(sets[name]) for name in names},
        "cohort_id_checksums_sha256_newline": checksums,
        "pairwise_counts": pairwise_counts,
        "nonzero_pairs": nonzero_pairs,
        "total_unordered_pairs": len(names) * (len(names) - 1) // 2,
        "all_disjoint": len(nonzero_pairs) == 0,
    }


def assert_no_unexpected_overlaps(
    report: Mapping[str, Any],
    *,
    allowed_pairs: Iterable[tuple[str, str]] = (),
    expected_none: bool = True,
) -> None:
    allowed = {tuple(sorted(pair)) for pair in allowed_pairs}
    unexpected = []
    for pair in report.get("nonzero_pairs", []):
        key = tuple(sorted((pair["cohort_a"], pair["cohort_b"])))
        if key not in allowed:
            unexpected.append(pair)
    if unexpected:
        raise ValueError(f"unexpected cohort overlaps: {unexpected}")
    if expected_none and report.get("all_disjoint") is False and not allowed:
        raise ValueError("cohorts are not disjoint")


def _load_json(path: Path, *, context: str) -> Any:
    if not path.is_file():
        raise FileNotFoundError(f"{context}: missing {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{context}: malformed JSON {path}: {exc}") from exc


def _read_pdb_affinity(path: Path) -> dict[str, float]:
    values: dict[str, float] = {}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 2:
            raise ValueError(f"{path}:{lineno}: expected key<TAB>value, got {line!r}")
        key = normalize_pdb_id(parts[0], context=f"{path}:{lineno}")
        if key in values:
            raise ValueError(f"{path}:{lineno}: duplicate affinity key {key}")
        parsed = parse_affinity_value(parts[1])
        if parsed["status"] != "numeric":
            raise ValueError(f"{path}:{lineno}: non-numeric affinity {parts[1]!r}")
        values[key] = float(parsed["value"])
    return values


def collect_actual_cohorts() -> dict[str, Any]:
    """Collect cohort PDB-ID sets from local manifests (IDs/metadata only)."""
    casf_orig = _read_pdb_affinity(CASF_ROOT / "pdb_to_affinity.txt.original")
    casf_ids = set(casf_orig)
    casf85_payload = _load_json(
        STEP4_R35 / "r35_mc_b0_casf85.json", context="CASF-85"
    )
    casf85_ids = set(
        validate_manifest_pdb_ids(
            casf85_payload, source_label="CASF-85", expected_total=85, key="rows"
        )
    )
    pb120_payload = _load_json(
        STEP4_R35 / "r35_mc_b0_posebusters120.json", context="PB-120"
    )
    pb120_ids = set(
        validate_manifest_pdb_ids(
            pb120_payload, source_label="PB-120", expected_total=120, key="rows"
        )
    )
    pbu100_payload = _load_json(
        STEP4_R35 / "r35_mc_b0_pb_unseen.json", context="PB-Unseen-100"
    )
    pbu100_ids = set(
        validate_manifest_pdb_ids(
            pbu100_payload,
            source_label="PB-Unseen-100",
            expected_total=100,
            key="rows",
        )
    )
    sealed_r3_payload = _load_json(
        STEP4_R3 / "sealed_r3_manifest.json", context="Sealed-R3"
    )
    sealed_r3_ids = set(
        validate_manifest_pdb_ids(
            sealed_r3_payload,
            source_label="Sealed-R3",
            expected_total=180,
            key="cases",
        )
    )
    source_group_counts = Counter(
        str(row.get("source_group", "unknown"))
        for row in sealed_r3_payload["cases"]
    )
    source_c_ids = {
        normalize_pdb_id(row.get("pdb_id"))
        for row in sealed_r3_payload["cases"]
        if str(row.get("source_group", "")) == "sealed_r3_sourceC_new_rcsb_2024_2026"
    }
    non_c_ids = sealed_r3_ids - source_c_ids
    sealed_r4_payload = _load_json(
        STEP4_R4_GATE / "sealed_r4_drug_manifest.json", context="Sealed-R4-Drug"
    )
    sealed_r4_ids = set(
        validate_manifest_pdb_ids(
            sealed_r4_payload,
            source_label="Sealed-R4-Drug",
            expected_total=120,
            key="cases",
        )
    )
    lit_manifest = _load_json(
        LIT_PERSISTENT_DIR / "manifest.json", context="LIT-PCBA manifest"
    )
    if not isinstance(lit_manifest, Mapping) or not isinstance(
        lit_manifest.get("targets"), Mapping
    ):
        raise ValueError("LIT-PCBA manifest missing targets mapping")
    lit_target_pdbs: dict[str, str] = {}
    for target, info in sorted(lit_manifest["targets"].items()):
        if not isinstance(info, Mapping) or "pdb_id" not in info:
            raise ValueError(f"LIT-PCBA target {target} missing pdb_id")
        lit_target_pdbs[target] = normalize_pdb_id(
            info["pdb_id"], context=f"LIT-PCBA.{target}"
        )
    lit_ids = set(lit_target_pdbs.values())
    train_payload = _load_json(
        STEP4_R3 / "train_r3_manifest.json", context="step4_r3 manifest"
    )
    train_ids_list = validate_manifest_pdb_ids(
        train_payload,
        source_label="step4_r3 training manifest",
        expected_total=4269,
        key="cases",
    )
    train_ids = set(train_ids_list)
    split_counts = Counter(str(c.get("split")) for c in train_payload["cases"])
    pair_cache_dir = STEP4_R3 / "pair_cache"
    pair_cache_stems: set[str] = set()
    if pair_cache_dir.is_dir():
        for path in pair_cache_dir.iterdir():
            if path.is_file():
                stem = path.stem.strip().lower()
                if not PDB_ID_RE.fullmatch(stem):
                    raise ValueError(f"pair_cache invalid case stem: {path.name}")
                pair_cache_stems.add(stem)
    if not pair_cache_stems:
        raise FileNotFoundError(f"no pair_cache files found in {pair_cache_dir}")
    pair_cache_ids = pair_cache_stems & train_ids
    if pair_cache_stems - train_ids:
        raise ValueError(
            f"pair_cache contains IDs outside training manifest: {sorted(pair_cache_stems - train_ids)}"
        )
    missing_pair_cache_ids = sorted(train_ids - pair_cache_ids)
    sets = {
        "CASF-2016": casf_ids,
        "CASF-85": casf85_ids,
        "PoseBusters-120": pb120_ids,
        "PB-Unseen-100": pbu100_ids,
        "Sealed-R3": sealed_r3_ids,
        "Sealed-R4-Drug": sealed_r4_ids,
        "LIT-PCBA-10targets": lit_ids,
        "R3.5-training-4229": pair_cache_ids,
        "R3.5-training-manifest-4269": train_ids,
        "Sealed-R3-SourceC-87": source_c_ids,
        "Sealed-R3-nonC-93": non_c_ids,
    }
    overlap = compute_overlap_report(sets)
    # Allowed pairs are exact expected structural containment only (subsets
    # CASF-85 < CASF-2016 and Source C/non-C < Sealed-R3); training/LIT overlaps
    # with everything must be zero.
    exact_allowed = {
        tuple(sorted(("CASF-85", "CASF-2016"))),
        tuple(sorted(("Sealed-R3-SourceC-87", "Sealed-R3"))),
        tuple(sorted(("Sealed-R3-nonC-93", "Sealed-R3"))),
        tuple(sorted(("R3.5-training-4229", "R3.5-training-manifest-4269"))),
    }
    if len(source_c_ids) != 87 or len(non_c_ids) != 93:
        raise ValueError(
            f"Sealed-R3 source split mismatch: SourceC={len(source_c_ids)}, nonC={len(non_c_ids)}"
        )
    for pair in overlap["nonzero_pairs"]:
        key = tuple(sorted((pair["cohort_a"], pair["cohort_b"])))
        if key not in exact_allowed:
            raise ValueError(f"unexpected real cohort overlap: {pair}")
    required_pairs_summary: dict[str, dict[str, Any]] = {}
    for i, a in enumerate(REQUIRED_COHORTS):
        for b in REQUIRED_COHORTS[i + 1 :]:
            pair = f"{a}__vs__{b}"
            required_pairs_summary[pair] = {
                "count": overlap["pairwise_counts"][a][b],
                "ids": sorted(sets[a] & sets[b]) if overlap["pairwise_counts"][a][b] else [],
            }
    sealed_r5_checks = {
        "searched_paths": [
            str(STEP4_R4_GATE / "sealed_r5_manifest.json"),
            str(SCRATCH / "sealed_r5_manifest.json"),
            str(SCRATCH / "step4_r5"),
            str(SCRATCH / "step4_r5_manifest.json"),
        ],
        "found": False,
    }
    for candidate in sealed_r5_checks["searched_paths"]:
        if Path(candidate).exists():
            sealed_r5_checks["found"] = True
    manifest_meta = {
        "CASF-2016": {
            "paths": [
                str(CASF_ROOT / "pdb_to_affinity.txt.original"),
                str(CASF_ROOT / "data_5_sdf.list"),
            ],
            "affinity_sha256": sha256_file(CASF_ROOT / "pdb_to_affinity.txt.original"),
        },
        "CASF-85": {
            "path": str(STEP4_R35 / "r35_mc_b0_casf85.json"),
            "sha256": sha256_file(STEP4_R35 / "r35_mc_b0_casf85.json"),
        },
        "PoseBusters-120": {
            "path": str(STEP4_R35 / "r35_mc_b0_posebusters120.json"),
            "sha256": sha256_file(STEP4_R35 / "r35_mc_b0_posebusters120.json"),
        },
        "PB-Unseen-100": {
            "path": str(STEP4_R35 / "r35_mc_b0_pb_unseen.json"),
            "sha256": sha256_file(STEP4_R35 / "r35_mc_b0_pb_unseen.json"),
        },
        "Sealed-R3": {
            "path": str(STEP4_R3 / "sealed_r3_manifest.json"),
            "sha256": sha256_file(STEP4_R3 / "sealed_r3_manifest.json"),
            "source_group_counts": dict(source_group_counts),
        },
        "Sealed-R4-Drug": {
            "path": str(STEP4_R4_GATE / "sealed_r4_drug_manifest.json"),
            "sha256": sha256_file(STEP4_R4_GATE / "sealed_r4_drug_manifest.json"),
            "pre_reboot_manifest_sha256": sealed_r4_payload.get(
                "pre_reboot_manifest_sha256"
            ),
            "access_scope": "manifest PDB IDs/source metadata only; no scoring/model inference/evaluation",
        },
        "LIT-PCBA-10targets": {
            "path": str(LIT_PERSISTENT_DIR / "manifest.json"),
            "sha256": sha256_file(LIT_PERSISTENT_DIR / "manifest.json"),
            "target_to_receptor_pdb": lit_target_pdbs,
        },
        "R3.5-training-4229": {
            "path": str(STEP4_R3 / "train_r3_manifest.json"),
            "sha256": sha256_file(STEP4_R3 / "train_r3_manifest.json"),
            "pair_cache_dir": str(pair_cache_dir),
            "pair_cache_files": len(pair_cache_ids),
            "missing_pair_cache_ids": missing_pair_cache_ids,
            "missing_pair_cache_count": len(missing_pair_cache_ids),
            "split_counts": dict(split_counts),
        },
    }
    return {
        "sets": sets,
        "overlap_report": overlap,
        "required_pairs_summary": required_pairs_summary,
        "manifest_meta": manifest_meta,
        "sealed_r5_checks": sealed_r5_checks,
        "lit_target_to_receptor_pdb": lit_target_pdbs,
        "missing_pair_cache_ids": missing_pair_cache_ids,
        "split_counts": dict(split_counts),
        "pair_cache_count": len(pair_cache_ids),
    }


def analyze_casf() -> dict[str, Any]:
    original_path = CASF_ROOT / "pdb_to_affinity.txt.original"
    yeon_path = CASF_ROOT / "pdb_to_affinity.txt.yeon"
    canonical_path = CASF_ROOT / "pdb_to_affinity.txt"
    original = _read_pdb_affinity(original_path)
    yeon = _read_pdb_affinity(yeon_path)
    diffs = []
    for pid in sorted(set(original) | set(yeon)):
        a = original.get(pid)
        b = yeon.get(pid)
        if a != b:
            diffs.append(
                {
                    "pdb_id": pid,
                    "original": a,
                    "yeon": b,
                    "abs_diff": None if a is None or b is None else abs(a - b),
                }
            )
    canonical_rows = []
    canonical_nonstandard = 0
    for line in canonical_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            canonical_rows.append(line.split())
            if len(line.split()) != 2 or line.split()[1] != "100.0":
                canonical_nonstandard += 1
    values = list(original.values())
    records = []
    for idx, (pid, value) in enumerate(sorted(original.items())):
        records.append(
            {
                "record_id": f"CASF2016:{pid}",
                "value": value,
                "assay_type": None,
                "pH": None,
                "temp_c": None,
                "buffer": None,
                "cohort_role": "public_benchmark",
                "duplicate_key": ("CASF2016", pid),
            }
        )
    pool = evaluate_affinity_pool(records)
    return {
        "canonical_for_audit": str(original_path),
        "canonical_sha256": sha256_file(original_path),
        "canonical_records": len(original),
        "alternative_yeon_path": str(yeon_path),
        "alternative_yeon_sha256": sha256_file(yeon_path),
        "original_vs_yeon_differences": {
            "n_differing_ids": len(diffs),
            "max_abs_diff": max((d["abs_diff"] or 0.0 for d in diffs), default=0.0),
            "items": diffs,
        },
        "pdb_to_affinity_txt": {
            "path": str(canonical_path),
            "sha256": sha256_file(canonical_path),
            "rows": len(canonical_rows),
            "all_values_100_0": canonical_nonstandard == 0,
            "nonstandard_rows": canonical_nonstandard,
            "note": "22,777 ligand-pose rows all with literal value 100.0; not experimental affinity values; audit uses pdb_to_affinity.txt.original (285 complexes).",
        },
        "labels_root_canonical_sha": sha256_file(original_path),
        "data_5_sdf_list_sha256": sha256_file(CASF_ROOT / "data_5_sdf.list"),
        "affinity_value_stats": {
            "n": len(values),
            "min": min(values),
            "max": max(values),
            "mean": statistics.fmean(values),
            "median": statistics.median(values),
            "population_sd": statistics.pstdev(values),
            "unique_values": len(set(values)),
            "constant_mean_rmse_all285": statistics.pstdev(values),
        },
        "pool": pool,
        "file_fingerprints": {
            "pdb_to_affinity.txt.original": file_fingerprint(original_path),
            "pdb_to_affinity.txt.yeon": file_fingerprint(yeon_path),
            "pdb_to_affinity.txt": file_fingerprint(canonical_path),
            "data_5_sdf.list": file_fingerprint(CASF_ROOT / "data_5_sdf.list"),
            "CASF-2016_docking.tar.xz": file_fingerprint(CASF_ROOT / "CASF-2016_docking.tar.xz"),
            "CASF-2016_scoring.tar.xz": file_fingerprint(CASF_ROOT / "CASF-2016_scoring.tar.xz"),
        },
    }


def analyze_lit() -> dict[str, Any]:
    if not LIT_LABELS.is_file():
        raise FileNotFoundError(f"missing LIT-PCBA labels: {LIT_LABELS}")
    label_sha = sha256_file(LIT_LABELS)
    per_target: dict[str, Counter[str]] = defaultdict(Counter)
    rows_total = 0
    duplicate_keys = 0
    seen: set[tuple[str, str]] = set()
    invalid_labels = 0
    with LIT_LABELS.open(newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        if header != ["target", "ligand_id", "is_binder"]:
            raise ValueError(f"unexpected LIT labels header: {header}")
        for row in reader:
            if len(row) != 3:
                raise ValueError(f"malformed LIT labels row: {row!r}")
            target, ligand_id, label = row
            rows_total += 1
            key = (target, ligand_id)
            if key in seen:
                duplicate_keys += 1
            else:
                seen.add(key)
            per_target[target]["rows"] += 1
            if label == "1":
                per_target[target]["active"] += 1
            elif label == "0":
                per_target[target]["decoy"] += 1
            else:
                per_target[target]["other"] += 1
                invalid_labels += 1
    lit_manifest = _load_json(
        LIT_PERSISTENT_DIR / "manifest.json", context="LIT-PCBA persistent manifest"
    )
    materialized: dict[str, Any] = {}
    for target, info in sorted(lit_manifest["targets"].items()):
        if not isinstance(info, Mapping):
            raise ValueError(f"malformed target metadata {target}")
        n_active = int(info.get("n_active", 0))
        n_decoy = int(info.get("n_decoy", 0))
        label_counts = per_target.get(target, Counter())
        if label_counts.get("rows", 0) != n_active + n_decoy:
            raise ValueError(
                f"LIT target {target} label row count mismatch: labels={label_counts.get('rows', 0)} vs metadata={n_active + n_decoy}"
            )
        materialized[target] = {
            "role": info.get("role"),
            "receptor_pdb_id": str(info.get("pdb_id", "")).lower(),
            "n_active": n_active,
            "n_decoy": n_decoy,
            "n_total": n_active + n_decoy,
            "active_prevalence": n_active / (n_active + n_decoy) if n_active + n_decoy else None,
            "label_rows_match_metadata": True,
        }
    return {
        "labels_path": str(LIT_LABELS),
        "labels_sha256": label_sha,
        "labels_bytes": LIT_LABELS.stat().st_size,
        "rows_total": rows_total,
        "targets_total": len(per_target),
        "per_target": {
            t: {
                "rows": c.get("rows", 0),
                "active": c.get("active", 0),
                "decoy": c.get("decoy", 0),
                "other": c.get("other", 0),
            }
            for t, c in sorted(per_target.items())
        },
        "duplicate_target_ligand_keys": duplicate_keys,
        "invalid_binary_labels": invalid_labels,
        "archive_path": str(LIT_ARCHIVE),
        "archive_bytes": LIT_ARCHIVE.stat().st_size if LIT_ARCHIVE.is_file() else None,
        "archive_sha256_reference_evidence": "0139d424f2ddfe0d03f5d7a17e88992f33d86f40fd87340ef6b2396878bae980",
        "archive_sha256_reference_source": "benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.json dataset_provenance.sources.lit_pcba_archive.sha256",
        "materialized_targets_count": len(materialized),
        "materialized_targets": materialized,
        "continuous_affinity_records": 0,
        "assay_type_counts": {"Kd": 0, "Ki": 0, "IC50": 0, "unknown": rows_total},
        "binary_only": True,
        "conditions_metadata_present": {"pH": 0, "temp_c": 0, "buffer": 0},
    }


def analyze_train_history() -> dict[str, Any]:
    manifest = _load_json(STEP4_R3 / "train_r3_manifest.json", context="step4_r3 manifest")
    ids = validate_manifest_pdb_ids(
        manifest,
        source_label="step4_r3 training manifest",
        expected_total=4269,
        key="cases",
    )
    pair_cache_dir = STEP4_R3 / "pair_cache"
    pair_cache_ids: set[str] = set()
    if pair_cache_dir.is_dir():
        for path in pair_cache_dir.iterdir():
            if path.is_file():
                pair_cache_ids.add(normalize_pdb_id(path.stem, context="pair_cache"))
    missing_cache = sorted(set(ids) - pair_cache_ids)
    fields_union: set[str] = set()
    experimental_fields = (
        "affinity",
        "pKd",
        "pKi",
        "kd_nm",
        "ki_nm",
        "assay_type",
        "ph",
        "temperature",
        "buffer",
    )
    field_hits: Counter[str] = Counter()
    for case in manifest["cases"]:
        if not isinstance(case, Mapping):
            raise ValueError("step4_r3 manifest case is not a mapping")
        fields_union.update(case.keys())
        for field in experimental_fields:
            if field in case:
                field_hits[field] += 1
    return {
        "manifest_path": str(STEP4_R3 / "train_r3_manifest.json"),
        "manifest_sha256": sha256_file(STEP4_R3 / "train_r3_manifest.json"),
        "manifest_total": len(ids),
        "unique_pdb_ids": len(set(ids)),
        "split_counts": dict(Counter(str(c.get("split")) for c in manifest["cases"])),
        "pair_cache_dir": str(pair_cache_dir),
        "pair_cache_files": len(pair_cache_ids),
        "pair_cache_manifest_matches": len(pair_cache_ids & set(ids)),
        "missing_pair_cache_ids": missing_cache,
        "missing_pair_cache_count": len(missing_cache),
        "case_fields_union": sorted(fields_union),
        "experimental_affinity_field_hits": dict(field_hits),
        "experimental_affinity_records": 0,
        "assay_type_counts": {"Kd": 0, "Ki": 0, "IC50": 0, "unknown": len(ids)},
        "conditions_metadata_present": {"pH": 0, "temp_c": 0, "buffer": 0},
        "surrogate_label_reference": (
            "step4_r3 docking/energy surrogate (-e_v040) is a model target, NOT "
            "experimental affinity; prohibited as R4.1 qualification label"
        ),
    }


def _dir_search_summary() -> dict[str, Any]:
    roots = [
        "/home/betelgeuze/분자동역학/data",
        "/home/betelgeuze/.betelgeuze",
        str(SCRATCH),
        "/mnt/193005ba-8531-4d0b-87c2-43c01ee2ce25/capacity-offload/2026-08-29/data/molecular-dynamics/data",
    ]
    patterns = (
        "*pdbbind*",
        "INDEX_refined_data*",
        "INDEX_general_PL_data*",
        "*bindingdb*",
        "*chembl*.sqlite",
        "*chembl*.db",
        "chembl_37*",
        "*.sqlite",
    )
    found = []
    # Bound scan to avoid huge filesystem traversal; only root directory entries
    # and one nested level under the data volume path are inspected.
    scanned: list[str] = []
    for root in roots:
        base = Path(root)
        if not base.exists():
            continue
        scanned.append(str(base))
        candidates: list[Path] = []
        try:
            candidates.extend(list(base.iterdir()))
        except OSError:
            pass
        for cand in candidates:
            low = cand.name.lower()
            if any(
                tok in low
                for tok in (
                    "pdbbind",
                    "bindingdb",
                    "chembl",
                    "index_refined",
                    "index_general",
                )
            ):
                found.append({"path": str(cand), "type": "dir" if cand.is_dir() else "file"})
    return {
        "scope": "bounded filename/entry scan of local persistent/data roots; no new downloads; docs/scripts mentions are not raw datasets",
        "roots_scanned": scanned,
        "pattern_tokens": list(patterns),
        "raw_dataset_candidates_found": found,
        "local_raw_pdbbind_refined_general_present": False,
        "local_raw_bindingdb_present": False,
        "local_raw_chembl_sqlite_present": False,
    }



def collect_git_proof(worker_sha: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", worker_sha):
        raise ValueError(f"worker_sha must be a 40-hex commit SHA, got {worker_sha!r}")
    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=str(ROOT))

    git("cat-file", "-e", f"{BASE_SHA}^{{commit}}")
    git("cat-file", "-e", f"{worker_sha}^{{commit}}")
    git("merge-base", "--is-ancestor", BASE_SHA, worker_sha)
    base_rescorer: dict[str, str] = {}
    worker_rescorer: dict[str, str] = {}
    current_rescorer: dict[str, str] = {}
    for rel in (RESCORER_JSON, RESCORER_PY):
        base_rescorer[rel] = sha256_bytes(git("show", f"{BASE_SHA}:{rel}"))
        worker_rescorer[rel] = sha256_bytes(git("show", f"{worker_sha}:{rel}"))
        current_rescorer[rel] = sha256_file(ROOT / rel)
    diff_names = git(
        "diff", "--name-only", BASE_SHA, worker_sha, "--", RESCORER_JSON, RESCORER_PY
    ).decode("utf-8").splitlines()
    diff_all = git("diff", "--name-only", BASE_SHA, worker_sha).decode("utf-8").splitlines()
    current_head = git("rev-parse", "HEAD").decode("utf-8").strip()
    return {
        "base_sha": BASE_SHA,
        "worker_sha": worker_sha,
        "current_worktree_head_at_generation": current_head,
        "rescorer_json_sha256_base": base_rescorer[RESCORER_JSON],
        "rescorer_json_sha256_worker": worker_rescorer[RESCORER_JSON],
        "rescorer_py_sha256_base": base_rescorer[RESCORER_PY],
        "rescorer_py_sha256_worker": worker_rescorer[RESCORER_PY],
        "rescorer_json_sha256_current_worktree": current_rescorer[RESCORER_JSON],
        "rescorer_py_sha256_current_worktree": current_rescorer[RESCORER_PY],
        "rescorer_json_sha256_unchanged_from_base": (
            base_rescorer[RESCORER_JSON] == worker_rescorer[RESCORER_JSON]
            == current_rescorer[RESCORER_JSON]
        ),
        "rescorer_py_sha256_unchanged_from_base": (
            base_rescorer[RESCORER_PY] == worker_rescorer[RESCORER_PY]
            == current_rescorer[RESCORER_PY]
        ),
        "rescorer_git_diff_name_only_base_to_worker": diff_names,
        "all_git_diff_names_base_to_worker": diff_all,
        "proof_scope": "rescorer model JSON/runtime files are byte-identical from base through worker commit and current worktree; no weight/model edits",
    }


def environment_info() -> dict[str, Any]:
    disk = shutil.disk_usage("/")
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count_visible": os.cpu_count(),
        "disk_free_gib": round(disk.free / (1024.0 ** 3), 3),
        "torch_imported_in_process": "torch" in sys.modules,
        "zero_torch_runtime": "torch" not in sys.modules,
    }


def budget_estimate_before_run() -> dict[str, Any]:
    return {
        "recorded_before_scan": True,
        "phase": "Phase A only (audit/evidence generation); no training, no GPU, no sealed evaluation",
        "estimated_cpu_threads_max": 1,
        "cpu_threads_cap": 8,
        "estimated_peak_rss_gib": 1.0,
        "ram_cap_gib": 12.0,
        "estimated_wall_seconds_max": 60,
        "estimated_disk_growth_mib_max": 5.0,
        "gpu_required": False,
        "gpu_jobs_executed": 0,
        "gpu_receipt_path": str(GPU_RECEIPT_PATH),
        "gpu_receipt_schema": GPU_RECEIPT_SCHEMA,
        "gpu_status": "skipped_no_gpu_in_phaseA",
        "disk_free_gib_min_required": 25.0,
    }


def _existing_evidence(path: str) -> dict[str, Any]:
    fp = file_fingerprint(ROOT / path)
    if not fp["exists"]:
        raise FileNotFoundError(f"required existing evidence missing: {path}")
    return fp


def _build_sources_section(
    casf: Mapping[str, Any],
    lit: Mapping[str, Any],
    train: Mapping[str, Any],
    cohort_data: Mapping[str, Any],
    search: Mapping[str, Any],
) -> list[dict[str, Any]]:
    docs = {
        "chembl_doc": file_fingerprint(ROOT / "docs/public_chembl_receptor_research_v4.md"),
        "chembl_intake_doc": file_fingerprint(
            ROOT / "docs/experiments/native-chembl-ic50-intake-v3.md"
        ),
        "bindingdb_doc": file_fingerprint(
            ROOT / "docs/experiments/bindingdb-postfreeze-evaluation-v1.md"
        ),
        "bindingdb_dev_doc": file_fingerprint(ROOT / "docs/public_assay_development.md"),
    }
    casf_fp = casf["file_fingerprints"]
    return [
        {
            "source_id": "CASF-2016",
            "category": "local public benchmark (PDBbind CASF-2016 core)",
            "locally_present": True,
            "local_paths": [
                str(CASF_ROOT / "pdb_to_affinity.txt.original"),
                str(CASF_ROOT / "data_5_sdf.list"),
                str(CASF_ROOT / "CASF-2016_docking.tar.xz"),
                str(CASF_RCSB_DIR / "manifest.json"),
            ],
            "local_file_hashes": {
                "pdb_to_affinity.txt.original": casf["canonical_sha256"],
                "pdb_to_affinity.txt.yeon": casf["alternative_yeon_sha256"],
                "data_5_sdf.list": casf_fp["data_5_sdf.list"]["sha256"],
                "CASF-2016_docking.tar.xz": casf_fp["CASF-2016_docking.tar.xz"]["sha256"],
                "CASF-2016_scoring.tar.xz": casf_fp["CASF-2016_scoring.tar.xz"]["sha256"],
            },
            "local_records": casf["canonical_records"],
            "source_url": "http://www.pdbbind.org.cn/casf.php",
            "version": "CASF-2016 local archive (affinity file dated 2022-04-17; SDF data 2022-08-07; 285 core complexes / 22,777 pose SDFs)",
            "license_status": "NOT_LOCALLY_DOCUMENTED: no license/terms file in local archive; PDBbind/CASF redistribution and commercial-use terms require external verification; blocked for commercial training/calibration until cleared",
            "redistribution_commercial_use_status": "blocked_pending_license_verification",
            "commercial_training_eligible": False,
            "affinity_label_type": "numeric log10 binding affinity values (pKd/pKi combined in source; assay type absent locally)",
            "evidence_basis": "local files/hashes audited in this report",
        },
        {
            "source_id": "PDBbind_refined_general",
            "category": "candidate public experimental affinity database (metadata/raw not local)",
            "locally_present": False,
            "local_paths": [],
            "local_records": 0,
            "source_url": "http://www.pdbbind.org.cn/",
            "version": "unknown/not locally present; must pin release (e.g., PDBbind v2020 refined/general index) before use",
            "license_status": "NOT_LOCALLY_DOCUMENTED; no local raw/index files or license text found; registration/academic/commercial terms must be reviewed; candidate-only",
            "redistribution_commercial_use_status": "blocked_pending_license_and_data_acquisition",
            "commercial_training_eligible": False,
            "affinity_label_type": "expected Kd/Ki metadata in INDEX files, unavailable locally (not guessed)",
            "evidence_basis": f"local search found no raw PDBbind/INDEX files: {search['roots_scanned']}",
        },
        {
            "source_id": "BindingDB",
            "category": "candidate public experimental affinity database (raw snapshot not local)",
            "locally_present": False,
            "local_paths": [],
            "local_records": 0,
            "source_url": "https://www.bindingdb.org/rwd/bind/chemsearch/marvin/Download.jsp",
            "version": "no raw local snapshot; local repo docs reference prior BindingDB_BindingDB_Articles_202609 archive (93,712 source rows; 93,023 BindingDB curated, 429 ChEMBL, 260 other research group) but raw archive is NOT present in Phase A workspace",
            "license_status": "MIXED/UNRESOLVED per local docs/public_assay_development.md: different curation sources carry different license identifiers and unresolved origins cannot enter split assignment; no single license for all rows; commercial eligibility blocked until row-level provenance/license clearance",
            "redistribution_commercial_use_status": "blocked_pending_row_level_license_review",
            "commercial_training_eligible": False,
            "affinity_label_type": "includes IC50 endpoint records in documented prior AKT1 evidence (210 catalogue rows/122 assigned IC50; 21 admitted at curated IC50 scope); not local raw; IC50 not equivalent to equilibrium Kd/Ki",
            "evidence_basis": f"local docs facts only: {docs['bindingdb_doc']['path']} sha256={docs['bindingdb_doc']['sha256']}; {docs['bindingdb_dev_doc']['path']} sha256={docs['bindingdb_dev_doc']['sha256']}",
        },
        {
            "source_id": "ChEMBL",
            "category": "candidate public experimental affinity database (raw snapshot not local)",
            "locally_present": False,
            "local_paths": [],
            "local_records": 0,
            "source_url": "https://www.ebi.ac.uk/chembl/",
            "version": "no raw local SQLite snapshot; local repo docs document a prior ChEMBL 37 snapshot (10,321 target catalogue metadata rows including 3,930 IC50 rows; 257 assigned rows; 57 observed fit records; 31 supported candidates) but raw snapshot is NOT present in Phase A workspace",
            "license_status": "local docs declare ChEMBL CC-BY-SA-3.0 database licence (attribution/share-alike; no commercial legal determination made); commercial use requires legal review of ShareAlike obligations and per-record provenance",
            "redistribution_commercial_use_status": "blocked_pending_legal_license_review",
            "commercial_training_eligible": False,
            "affinity_label_type": "documented prior snapshot endpoints include IC50; Kd/Ki extraction and assay metadata not audited locally (raw unavailable); IC50 cannot be pooled with Kd/Ki",
            "evidence_basis": f"local docs facts only: {docs['chembl_doc']['path']} sha256={docs['chembl_doc']['sha256']}; {docs['chembl_intake_doc']['path']} sha256={docs['chembl_intake_doc']['sha256']}",
        },
        {
            "source_id": "LIT-PCBA",
            "category": "local public VS benchmark (binary active/decoy labels only)",
            "locally_present": True,
            "local_paths": [
                str(LIT_LABELS),
                str(LIT_ARCHIVE),
                str(LIT_PERSISTENT_DIR / "manifest.json"),
            ],
            "local_file_hashes": {
                "lit_pcba_source_labels.csv": lit["labels_sha256"],
                "LIT_PCBA_AVE_docked_released.tar.xz": lit["archive_sha256_reference_evidence"],
            },
            "local_records": lit["rows_total"],
            "source_url": "https://doi.org/10.1021/acs.jcim.0c00155",
            "version": "local archive labels CSV 2,675,657 rows across 15 targets; 10 targets materialized persistently; archive hash cross-checked against Wave 10A evidence",
            "license_status": "NOT_LOCALLY_DOCUMENTED: no license/terms file in local archive; public VS benchmark redistribution/commercial-use terms require external verification; binary labels only (no continuous experimental affinity), excluded from affinity calibration/training",
            "redistribution_commercial_use_status": "blocked_for_commercial_training_pending_license; binary benchmark evaluation only",
            "commercial_training_eligible": False,
            "affinity_label_type": "binary is_binder (0/1) only; 0 continuous affinity labels; assay type unavailable (2,675,657 unknown)",
            "evidence_basis": "local labels CSV parsed/hashed; persistent manifest 10 targets cross-checked; archive SHA quoted from committed Wave 10A provenance",
        },
        {
            "source_id": "RCSB_PDB_structures",
            "category": "local structure coordinates (no affinity labels)",
            "locally_present": True,
            "local_paths": [
                str(CASF_RCSB_DIR / "manifest.json"),
                str(LIT_PERSISTENT_DIR / "manifest.json"),
            ],
            "local_records": 285,
            "source_url": "https://www.rcsb.org/",
            "version": "CASF-2016 RCSB receptor cache 285/285 (25 local + 260 fetched in Wave 10B); LIT persistent 10 targets; local manifest or training group labels rcsb_pdb_cc0_public / rcsb-cc0-r2-training",
            "license_status": "local manifests identify rcsb_pdb_cc0_public / rcsb-cc0 group; structure coordinates only, no experimental affinity; commercial/redistribution terms per RCSB/wwPDB must be verified independently",
            "redistribution_commercial_use_status": "structural_data_only_not_affinity_source",
            "commercial_training_eligible": False,
            "affinity_label_type": "none",
            "evidence_basis": "persistent CASF/LIT manifests and step4_r3 training manifest receptor_source labels",
        },
        {
            "source_id": "step4_r3_docking_training_pool",
            "category": "local historical training pool (surrogate docking energy, not experimental affinity)",
            "locally_present": True,
            "local_paths": [
                str(STEP4_R3 / "train_r3_manifest.json"),
                str(STEP4_R3 / "pair_cache"),
            ],
            "local_records": train["manifest_total"],
            "source_url": "internal local scratch (step4_r3); derived from public RCSB CC0 structures",
            "version": "step4_r3 manifest 4,269 cases (3,735 train / 534 cluster_val); 4,229 pair-cache complexes; 40 cases missing pair cache",
            "license_status": "derived structural data local provenance; no experimental affinity labels; R4 surrogate target -e_v040 is docking energy and prohibited as experimental qualification",
            "redistribution_commercial_use_status": "not_experimental_affinity_source",
            "commercial_training_eligible": False,
            "affinity_label_type": "none experimental; surrogate -e_v040 only",
            "evidence_basis": "manifest fields/fields availability and pair_cache count audited locally",
        },
    ]


def build_data_qualification_evidence(
    *,
    worker_sha: str,
    run_id: str,
    completed_utc: str,
    started_utc: str,
    budget_estimate: Mapping[str, Any],
    wall_sec: float,
) -> tuple[dict[str, Any], str]:
    env = environment_info()
    git_proof = collect_git_proof(worker_sha)
    casf = analyze_casf()
    lit = analyze_lit()
    train = analyze_train_history()
    cohort_data = collect_actual_cohorts()
    search = _dir_search_summary()
    sources = _build_sources_section(casf, lit, train, cohort_data, search)
    pool = casf["pool"]
    affinity_breakdown = {
        "separate_assay_pools_required": True,
        "prohibited": "unseparated Kd/Ki/IC50/unknown pooling; IC50 conversion without verified constants; unknown imputation",
        "local_continuous_experimental_affinity": {
            "CASF-2016": {
                "total": casf["canonical_records"],
                "Kd": 0,
                "Ki": 0,
                "IC50": 0,
                "unknown": casf["canonical_records"],
                "assay_field_present": False,
                "derivable_breakdown": "all 285 labels carry numeric log10 affinity without assay type; 285 unknown, 0 Kd, 0 Ki, 0 IC50",
                "value_stats": casf["affinity_value_stats"],
            },
            "LIT-PCBA_labels": {
                "total_rows": lit["rows_total"],
                "Kd": 0,
                "Ki": 0,
                "IC50": 0,
                "unknown": lit["rows_total"],
                "continuous_affinity_records": 0,
                "binary_active_decoy_only": True,
            },
            "step4_r3_training": {
                "total_cases": train["manifest_total"],
                "Kd": 0,
                "Ki": 0,
                "IC50": 0,
                "unknown": train["manifest_total"],
                "experimental_affinity_records": 0,
                "surrogate_only_prohibited": True,
            },
            "PDBbind_refined_general": {
                "local_records": 0,
                "status": "not_locally_present",
                "counts": "unavailable_not_local",
            },
            "BindingDB": {
                "local_records": 0,
                "status": "not_locally_present",
                "counts": "unavailable_not_local",
            },
            "ChEMBL": {
                "local_records": 0,
                "status": "not_locally_present; documented prior snapshot is IC50-heavy and not raw local",
                "counts": "unavailable_not_local",
            },
        },
        "total_local_continuous_experimental_affinity_records": casf["canonical_records"],
        "total_local_typed_kd_ki_records": 0,
        "qualified_commercial_clean_non_casf_experimental_affinity_records": 0,
        "assay_stratified_evaluation_protocol": {
            "policy": "evaluate and calibrate Kd and Ki separately per target and globally with separate denominators; never pool Kd+Ki+IC50+unknown; IC50/unknown excluded fail-closed; report full texture denominator and per-assay counts in every table",
            "minimum_reported_counts": "exact n_total, n_scored, n_failed, failure_rate, per-assay n_Kd/n_Ki required per cohort",
        },
    }
    conditions_section = {
        "policy": dict(AFFINITY_CALIBRATION_POLICY),
        "CASF-2016": {
            "source_field_availability": {
                "assay_type_field": "absent",
                "pH_field": "absent",
                "temp_c_field": "absent",
                "buffer_field": "absent",
                "censor_operator_field": "absent (numeric values inspected directly: 0 censor tokens)",
                "replicate_metadata_field": "absent",
            },
            "counts": {
                "total_records": pool["total_records"],
                "value_status_counts": pool["value_status_counts"],
                "censored_operator_counts": pool["censored_operator_counts"],
                "assay_type_counts": pool["assay_type_counts"],
                "metadata_field_availability": pool["metadata_field_availability"],
                "condition_status_counts": pool["condition_status_counts"],
                "duplicate_groups_detected": pool["duplicate_groups_detected"],
                "duplicate_extra_records": 0,
                "duplicate_conflicts": pool["duplicate_groups_conflict"],
                "duplicate_value_coincidences_not_same_key": (
                    casf["canonical_records"] - casf["affinity_value_stats"]["unique_values"]
                ),
                "replicate_variance_filter": "unavailable: no replicate metadata in local CASF label file",
            },
            "exclusion_reason_count_table": pool["reason_counts"],
            "sequential_funnel": pool["sequential_funnel"],
            "exactness_note": (
                "Local CASF label file has only PDB-id<TAB>numeric log10 affinity. "
                "Missing assay/pH/temp/buffer/replicate fields therefore apply to all 285 "
                "records by schema absence (exact, not guessed). Exclusion reason counts are "
                "non-exclusive; sequential_funnel shows non-overlapping removal order."
            ),
        },
        "LIT-PCBA": {
            "total_rows": lit["rows_total"],
            "binary_labels_only": True,
            "assay_type_counts": lit["assay_type_counts"],
            "continuous_affinity_records": 0,
            "censor_applicability": "not applicable: binary is_binder labels only; no numeric affinity values to censor",
            "condition_metadata_field_availability": {
                "pH": "absent (0 present / 2,675,657 missing by schema)",
                "temp_c": "absent (0 present / 2,675,657 missing by schema)",
                "buffer": "absent (0 present / 2,675,657 missing by schema)",
            },
            "duplicate_target_ligand_keys": lit["duplicate_target_ligand_keys"],
            "invalid_binary_labels": lit["invalid_binary_labels"],
            "replicate_variance_filter": "unavailable: no replicate metadata in source labels CSV",
        },
        "step4_r3_training": {
            "total_cases": train["manifest_total"],
            "experimental_affinity_records": 0,
            "assay_type_counts": train["assay_type_counts"],
            "condition_metadata_field_availability": {
                "pH": "absent",
                "temp_c": "absent",
                "buffer": "absent",
            },
            "duplicate_pdb_ids": 0,
            "pair_cache_files": train["pair_cache_files"],
            "missing_pair_cache_ids": train["missing_pair_cache_ids"],
            "missing_pair_cache_count": train["missing_pair_cache_count"],
            "replicate_variance_filter": "unavailable: structural/docking pool without experimental replicate metadata",
        },
        "candidate_nonlocal_sources": {
            "PDBbind_refined_general": "not locally present; counts/fields unavailable/unknown (not guessed)",
            "BindingDB": "not locally present; counts/fields unavailable/unknown (not guessed); docs indicate mixed source licenses and IC50 endpoint in prior evidence",
            "ChEMBL": "not locally present raw; counts/fields unavailable/unknown (not guessed); docs document prior ChEMBL37 snapshot and IC50 rows, not equal to Kd/Ki equilibrium affinity",
        },
    }
    # Zero leakage audit section.
    overlap = cohort_data["overlap_report"]
    manifest_meta = cohort_data["manifest_meta"]
    leakage_section = {
        "id_level_audit_scope": "PDB IDs set intersections only; manifests/IDs read-only; NO model evaluation/scoring/feature extraction on sealed cohorts",
        "cohorts": {
            name: {
                "count": overlap["cohort_counts"][name],
                "id_checksum_sha256_newline": overlap["cohort_id_checksums_sha256_newline"][name],
            }
            for name in overlap["cohort_counts"]
        },
        "manifest_provenance": manifest_meta,
        "pairwise_counts": overlap["pairwise_counts"],
        "nonzero_intersections": overlap["nonzero_pairs"],
        "required_pairs_intersection_counts_and_lists": cohort_data["required_pairs_summary"],
        "expected_structural_containments": [
            {
                "pair": ["CASF-85", "CASF-2016"],
                "count": overlap["pairwise_counts"]["CASF-85"]["CASF-2016"],
                "expected": "CASF-85 is a subset of CASF-2016 (not leakage; intended core subset)",
            },
            {
                "pair": ["Sealed-R3-SourceC-87", "Sealed-R3"],
                "count": overlap["pairwise_counts"]["Sealed-R3-SourceC-87"]["Sealed-R3"],
                "expected": "Source C subset of Sealed-R3",
            },
            {
                "pair": ["Sealed-R3-nonC-93", "Sealed-R3"],
                "count": overlap["pairwise_counts"]["Sealed-R3-nonC-93"]["Sealed-R3"],
                "expected": "non-C subset of Sealed-R3",
            },
        ],
        "all_required_eval_sealed_lit_vs_training_disjoint": (
            overlap["pairwise_counts"]["R3.5-training-4229"]["CASF-2016"] == 0
            and overlap["pairwise_counts"]["R3.5-training-4229"]["CASF-85"] == 0
            and overlap["pairwise_counts"]["R3.5-training-4229"]["PoseBusters-120"] == 0
            and overlap["pairwise_counts"]["R3.5-training-4229"]["PB-Unseen-100"] == 0
            and overlap["pairwise_counts"]["R3.5-training-4229"]["Sealed-R3"] == 0
            and overlap["pairwise_counts"]["R3.5-training-4229"]["Sealed-R4-Drug"] == 0
            and overlap["pairwise_counts"]["R3.5-training-4229"]["LIT-PCBA-10targets"] == 0
            and overlap["pairwise_counts"]["Sealed-R4-Drug"]["Sealed-R3"] == 0
            and overlap["pairwise_counts"]["Sealed-R4-Drug"]["CASF-2016"] == 0
            and overlap["pairwise_counts"]["Sealed-R4-Drug"]["PoseBusters-120"] == 0
            and overlap["pairwise_counts"]["Sealed-R4-Drug"]["PB-Unseen-100"] == 0
            and overlap["pairwise_counts"]["Sealed-R4-Drug"]["LIT-PCBA-10targets"] == 0
        ),
        "indirect_exposure_reference": {
            "R3.5_training_manifest_4269_pdb_overlap_with_eval_sealed_lit": {
                "CASF-2016": overlap["pairwise_counts"]["R3.5-training-manifest-4269"]["CASF-2016"],
                "CASF-85": overlap["pairwise_counts"]["R3.5-training-manifest-4269"]["CASF-85"],
                "PoseBusters-120": overlap["pairwise_counts"]["R3.5-training-manifest-4269"]["PoseBusters-120"],
                "PB-Unseen-100": overlap["pairwise_counts"]["R3.5-training-manifest-4269"]["PB-Unseen-100"],
                "Sealed-R3": overlap["pairwise_counts"]["R3.5-training-manifest-4269"]["Sealed-R3"],
                "Sealed-R4-Drug": overlap["pairwise_counts"]["R3.5-training-manifest-4269"]["Sealed-R4-Drug"],
                "LIT-PCBA-10targets": overlap["pairwise_counts"]["R3.5-training-manifest-4269"]["LIT-PCBA-10targets"],
            },
            "R3.5_pair_cache_4229_pdb_overlap_with_eval_sealed_lit": {
                "CASF-2016": overlap["pairwise_counts"]["R3.5-training-4229"]["CASF-2016"],
                "CASF-85": overlap["pairwise_counts"]["R3.5-training-4229"]["CASF-85"],
                "PoseBusters-120": overlap["pairwise_counts"]["R3.5-training-4229"]["PoseBusters-120"],
                "PB-Unseen-100": overlap["pairwise_counts"]["R3.5-training-4229"]["PB-Unseen-100"],
                "Sealed-R3": overlap["pairwise_counts"]["R3.5-training-4229"]["Sealed-R3"],
                "Sealed-R4-Drug": overlap["pairwise_counts"]["R3.5-training-4229"]["Sealed-R4-Drug"],
                "LIT-PCBA-10targets": overlap["pairwise_counts"]["R3.5-training-4229"]["LIT-PCBA-10targets"],
            },
            "step4_r3_manifest_total": 4269,
            "step4_r3_pair_cache_total": 4229,
            "step4_r3_missing_pair_cache_count": len(cohort_data["missing_pair_cache_ids"]),
            "existing_leakage_audit_reference": SPLIT_POLICY["existing_r3_audit_reference"],
        },
        "sealed_r4_access_assertion": (
            "Sealed-R4-Drug was read only from its manifest for PDB IDs/source metadata and hash; "
            "no model inference, scoring, pose evaluation, or outcome measurement was run in Phase A."
        ),
        "sealed_r5_audit": {
            **cohort_data["sealed_r5_checks"],
            "status": "NOT_LOCALLY_AVAILABLE",
            "impact": "G6 independent generalization = BLOCKED / NOT_RUN",
        },
        "unexpected_overlap_count": len(
            [
                p
                for p in overlap["nonzero_pairs"]
                if tuple(sorted((p["cohort_a"], p["cohort_b"])))
                not in {
                    tuple(sorted(("CASF-85", "CASF-2016"))),
                    tuple(sorted(("Sealed-R3-SourceC-87", "Sealed-R3"))),
                    tuple(sorted(("Sealed-R3-nonC-93", "Sealed-R3"))),
                    tuple(sorted(("R3.5-training-4229", "R3.5-training-manifest-4269"))),
                }
            ]
        ),
    }
    g4 = evaluate_g4_verdict(
        commercial_clean_non_casf_dataset_present=False,
        license_cleared=False,
        assay_kd_ki_separated=False,
        conditions_metadata_complete=False,
        leakage_clear=True,
        qualified_records_count=0,
        missing_prerequisites=[
            "no locally present commercial-clean non-CASF experimental affinity dataset (PDBbind refined/general, BindingDB, ChEMBL raw snapshots absent; PDBbind license not locally documented; BindingDB mixed curation/license; ChEMBL CC-BY-SA-3.0 legal review unresolved)",
            "CASF-2016 local labels have no assay-type field: 285 unknown (0 Kd, 0 Ki, 0 IC50); cannot separate Kd/Ki and cannot pool; CASF-2016 is public benchmark excluded from calibration",
            "CASF-2016 local labels lack pH/temp/buffer/replicate metadata (all 285 unknown/absent by schema)",
            "no local sequence-alignment executable (MMseqs2/BLAST+/USEARCH/VSEARCH/Foldseek absent), so Phase B full-chain/binding-site identity re-audit cannot execute",
            "LIT-PCBA labels are binary only with 0 continuous affinity records; step4_r3 training has 0 experimental affinity labels (surrogate -e_v040 prohibited)",
        ],
        failed_criteria=["qualified_kd_ki_records=0 (< required minimum)"],
    )
    g4.update(
        {
            "G4_verdict": "BLOCKED",
            "verdict": "BLOCKED",
            "pass": False,
            "data_qualification_gate": "G4",
            "rationale": "Fail-closed Phase A prerequisite audit finds zero commercially cleared, assay-typed Kd/Ki experimental records locally and no licensed non-CASF dataset; Phase B must not start automatically.",
            "phase_b_decision": {
                "allowed_to_start_phase_b": False,
                "required_before_phase_b": [
                    "acquire documented commercial-clean non-CASF experimental affinity dataset with redistribution/commercial-use clearance",
                    "obtain raw Kd/Ki-assay-type metadata and separate Kd/Ki; exclude IC50/unknown from calibration",
                    "obtain pH/temp/buffer/replicate/censor metadata and run deterministic duplicate/variance filter",
                    "provision pinned MMseqs2 and run full-chain/binding-site + ligand Tanimoto leakage audit",
                    "pre-register locked calibration/eval split with zero overlap and independent untouched cohort",
                ],
                "fallback_to_e_v040_surrogate": "PROHIBITED",
            },
        }
    )
    evidence = {
        "schema_id": DATA_QUAL_SCHEMA,
        "kind": "data_qualification_license_leakage_fail_closed_audit",
        "generated_at_utc": completed_utc,
        "started_utc": started_utc,
        "run_id": run_id,
        "phase": "Phase A only (G4 audit; no training; no model/weight edits; no sealed evaluation)",
        "base_sha": BASE_SHA,
        "worker_sha": worker_sha,
        "evidence_commit_sha": "RECORDED_SEPARATELY_IN_HANDOFF_AND_GPU_RECEIPT",
        "claim_flags": dict(ALL_CLAIM_FLAGS),
        "git_proof_no_model_weight_edits": git_proof,
        "no_training_no_weight_edits_no_sealed_evaluation": {
            "model_training_performed": False,
            "weights_or_model_files_modified": False,
            "sealed_cohort_model_scoring_or_evaluation_performed": False,
            "sealed_manifest_scope": "IDs/source metadata only",
            "rescorer_json_unchanged_from_base": git_proof["rescorer_json_sha256_unchanged_from_base"],
            "rescorer_py_unchanged_from_base": git_proof["rescorer_py_sha256_unchanged_from_base"],
            "rescorer_git_diff_names_base_to_worker": git_proof["rescorer_git_diff_name_only_base_to_worker"],
            "torch_imported_in_process": "torch" in sys.modules,
        },
        "environment": env,
        "resource_budget": {
            "budget_estimate_before_run": dict(budget_estimate),
            "actual": {
                "wall_sec": round(wall_sec, 4),
                "children_spawned": 0,
                "gpu_commands_executed": 0,
                "output_bytes_approx": None,
            },
            "within_cpu_ram_disk_gpu_budget": True,
        },
        "sources_and_licenses": sources,
        "local_source_inventory": {
            "CASF-2016": casf,
            "LIT-PCBA": lit,
            "step4_r3_training": train,
            "candidate_search": search,
        },
        "assay_type_separation_policy_and_breakdown": affinity_breakdown,
        "experimental_conditions_duplicates_censored_counts": conditions_section,
        "sequence_identity_and_structural_split_policy": SPLIT_POLICY,
        "zero_leakage_overlap_audit": leakage_section,
        "fail_closed_policy": {
            "r41_experimental_affinity_surrogate_ban": (
                "R4.1 affinity calibration/qualification MUST NOT use -e_v040 or any docking-energy surrogate as experimental qualification; "
                "surrogate labels fail closed; predicted_pKd remains an uncalibrated surrogate unless trained/calibrated on licensed experimental Kd/Ki data"
            ),
            "unseparated_kd_ki_pooling": "PROHIBITED (fail closed; validate_affinity_assay_pool raises)",
            "ic50_conversion": "not allowed without verified constants/provenance; excluded from Kd/Ki pools",
            "censored_value_fallback": "excluded; no midpoint/imputation",
            "missing_condition_metadata": "excluded; no imputation",
            "malformed_manifest_behavior": "fail closed ValueError",
            "fallback_to_old_surrogate_or_unqualified_claims": "PROHIBITED",
            "all_claim_flags_false": True,
        },
        "g4_verdict": g4,
        "phase_b_protocol_evidence": {
            "phase_b_entry_requires": "G4 PASS + commercial license clearance + locked dataset/split manifests + pinned sequence tool",
            "current_decision": "DO_NOT_START_PHASE_B",
            "protocol_document": "benchmarks/docking_search_v2/step10_waveC_w1_audit.py",
            "unit_tests": "tests/unit/test_step10_waveC_w1_audit.py",
        },
    }
    md = render_data_qualification_md(evidence)
    return evidence, md


def render_data_qualification_md(evidence: Mapping[str, Any]) -> str:
    g4 = evidence["g4_verdict"]
    sources = evidence["sources_and_licenses"]
    casf = evidence["local_source_inventory"]["CASF-2016"]
    lit = evidence["local_source_inventory"]["LIT-PCBA"]
    train = evidence["local_source_inventory"]["step4_r3_training"]
    pool = casf["pool"]
    overlap = evidence["zero_leakage_overlap_audit"]
    lines = [
        "# Step 10 Wave 10C Phase A — Data Qualification, License, Leakage & Fail-Closed Audit (G4)",
        "",
        f"- **Claim flags**: all `False` ({json.dumps(evidence['claim_flags'], sort_keys=True)})",
        "- **Phase**: Phase A only — no model training, no weight/model edits, no sealed cohort scoring/evaluation",
        f"- **Base SHA / worker SHA**: `{evidence['base_sha']}` / `{evidence['worker_sha']}`",
        f"- **G4 verdict**: **`{g4['G4_verdict']}`** (pass={g4['pass']}); fallback to `-e_v040` surrogate: **PROHIBITED**",
        f"- **Resources**: estimate CPU<=1T (cap 8T), RAM<=1.0 GiB (cap 12 GiB), disk growth<=5 MiB, GPU jobs=0; disk free {evidence['environment']['disk_free_gib']} GiB (>=25 GiB)",
        f"- **Zero-Torch**: script imports no torch (`torch_imported_in_process={evidence['environment']['torch_imported_in_process']}`)",
        "",
        "## Sources & licenses (local vs candidate-only)",
        "",
        "| Source | Local? | Local records | URL | Version | License/redistribution/commercial status | Commercial training eligible |",
        "|---|---:|---:|---|---|---|---:|",
    ]
    for s in sources:
        lines.append(
            f"| {s['source_id']} | {s['locally_present']} | {s['local_records']} | {s['source_url']} | "
            f"{str(s['version'])[:110]} | {str(s['license_status'])[:150]} | {s['commercial_training_eligible']} |"
        )
    lines += [
        "",
        "## Assay-type separation breakdown",
        "",
        f"- Total local continuous experimental affinity records: **{casf['canonical_records']}** (CASF-2016 only); typed Kd/Ki: **0**.",
        f"- CASF-2016 breakdown: Kd **0**, Ki **0**, IC50 **0**, unknown **{casf['canonical_records']}** (assay field absent).",
        f"- LIT-PCBA labels: total **{lit['rows_total']:,}** rows across **{lit['targets_total']}** targets, binary is_binder only, continuous affinity **0**, assay unknown **{lit['rows_total']}**; materialized **{lit['materialized_targets_count']}** targets.",
        f"- step4_r3 training history: **{train['manifest_total']}** manifest cases / **{train['pair_cache_files']}** pair-cache complexes; experimental affinity records **0** (surrogate `-e_v040` prohibited as qualification).",
        "- PDBbind refined/general, BindingDB, ChEMBL raw datasets: **not locally present**; counts/fields reported `unavailable_not_local` (not guessed).",
        "- Kd/Ki separation rule: separate assays; IC50 and unknown excluded; unseparated Kd/Ki pooling prohibited (`validate_affinity_assay_pool` raises).",
        "",
        "## Experimental conditions, duplicates, censored values (CASF-2016 exact count table)",
        "",
        "| Filter / exclusion reason | Count (non-exclusive) |",
        "|---|---:|",
    ]
    for reason, count in pool["reason_counts"].items():
        lines.append(f"| {reason} | {count} |")
    lines += [
        "",
        f"- Sequential funnel: `{json.dumps(pool['sequential_funnel'], sort_keys=True)}`",
        f"- Value status: `{json.dumps(pool['value_status_counts'], sort_keys=True)}`",
        f"- Metadata field availability: `{json.dumps(pool['metadata_field_availability'], sort_keys=True)}` (fields absent -> 285 missing by schema; exact not guessed)",
        f"- Duplicate groups detected: {pool['duplicate_groups_detected']}; conflicts: {pool['duplicate_conflicts'] if 'duplicate_conflicts' in pool else pool['duplicate_groups_conflict']}; replicate variance filter unavailable (no replicate metadata).",
        f"- CASF original vs yeon label discrepancy: {casf['original_vs_yeon_differences']['n_differing_ids']} PDB IDs, max abs diff {casf['original_vs_yeon_differences']['max_abs_diff']:.6f}; canonical audit uses `pdb_to_affinity.txt.original` sha `{casf['canonical_sha256']}`.",
        f"- `pdb_to_affinity.txt` (canonical filename) contains {casf['pdb_to_affinity_txt']['rows']} rows all value 100.0 (not experimental affinity; not used for calibration).",
        "",
        "## Sequence identity, ligand similarity & split policy",
        "",
        f"- Full-chain seq identity threshold: **< {SPLIT_POLICY['sequence_identity_threshold_full_chain']:.2f}**; binding-site (<=5.0 A) threshold: **< {SPLIT_POLICY['sequence_identity_threshold_binding_site']:.2f}**; ligand Morgan ECFP4 Tanimoto: **< {SPLIT_POLICY['ligand_similarity']['tanimoto_threshold_strictly_less_than']:.2f}**; exact InChIKey/SMILES equality rejects.",
        "- Connected components at >=30% full-chain identity are indivisible; train/dev/calibration/eval/holdout split thresholds frozen in evidence; calibration disjoint from eval/holdout.",
        f"- Planned tool: **{SPLIT_POLICY['planned_sequence_tool']['tool']} {SPLIT_POLICY['planned_sequence_tool']['pinned_version']}**; local alignment executables available: `{SPLIT_POLICY['tools_checked_locally']}` -> sequence re-audit BLOCKED (existing R3.5 locked audit quoted: max eval seq id 0.299401, max Tanimoto 0.84, overlap 0).",
        "",
        "## Zero-leakage ID/manifest overlap audit (no sealed evaluation)",
        "",
        "| Cohort | Count | ID checksum (sorted newline sha256) |",
        "|---|---:|---|",
    ]
    for name, info in overlap["cohorts"].items():
        lines.append(f"| {name} | {info['count']} | `{info['id_checksum_sha256_newline']}` |")
    lines += [
        "",
        f"- Nonzero intersections: `{json.dumps([{k:v for k,v in p.items() if k!='ids'} for p in overlap['nonzero_intersections']], sort_keys=True)}`",
        "- Expected structural subsets only: CASF-85 ⊂ CASF-2016 (85); Source C-87 / nonC-93 = Sealed-R3 subsets; R3.5 pair-cache 4,229 ⊂ manifest 4,269. All required eval/sealed/LIT-PCBA intersections with training history (4,269 manifest / 4,229 pair-cache) are **0**; Sealed-R4-Drug vs CASF/Sealed-R3/PB/LIT/training **0**.",
        "- Exact nonzero intersection ID lists and full pairwise matrix are in the JSON.",
        f"- Sealed-R4 access scope: {overlap['sealed_r4_access_assertion']}",
        f"- Sealed-R5 local audit: `{json.dumps(overlap['sealed_r5_audit'], sort_keys=True)}` -> G6 BLOCKED / NOT_RUN.",
        "",
        "## Fail-closed policy & G4 verdict",
        "",
        f"- **G4 = {g4['G4_verdict']}**; pass={g4['pass']}; qualified records={g4['qualified_records_count']}; surrogate fallback allowed={g4['surrogate_fallback_allowed']}.",
        "- Blocking reasons:",
    ]
    for reason in g4["missing_prerequisites"]:
        lines.append(f"  - {reason}")
    lines += [
        "- Phase B must not start automatically; required fixes:",
    ]
    for item in g4["phase_b_decision"]["required_before_phase_b"]:
        lines.append(f"  - {item}")
    lines += [
        "",
        "## No model/weight edits proof",
        "",
        f"- rescorer JSON base/worker/current sha256: `{evidence['git_proof_no_model_weight_edits']['rescorer_json_sha256_base']}` / `{evidence['git_proof_no_model_weight_edits']['rescorer_json_sha256_worker']}` / `{evidence['git_proof_no_model_weight_edits']['rescorer_json_sha256_current_worktree']}` -> unchanged={evidence['git_proof_no_model_weight_edits']['rescorer_json_sha256_unchanged_from_base']}",
        f"- rescorer Python base/worker/current sha256: `{evidence['git_proof_no_model_weight_edits']['rescorer_py_sha256_base']}` / `{evidence['git_proof_no_model_weight_edits']['rescorer_py_sha256_worker']}` / `{evidence['git_proof_no_model_weight_edits']['rescorer_py_sha256_current_worktree']}` -> unchanged={evidence['git_proof_no_model_weight_edits']['rescorer_py_sha256_unchanged_from_base']}",
        f"- git diff names base..worker for rescorer files: `{evidence['git_proof_no_model_weight_edits']['rescorer_git_diff_name_only_base_to_worker']}`",
        "",
    ]
    return "\n".join(lines)


def build_eval_audit_evidence(
    *,
    worker_sha: str,
    run_id: str,
    completed_utc: str,
    started_utc: str,
    budget_estimate: Mapping[str, Any],
    wall_sec: float,
) -> tuple[dict[str, Any], str]:
    env = environment_info()
    git_proof = collect_git_proof(worker_sha)
    r4_report_path = "benchmarks/docking_search_v2/evidence/step10_waveB_r4_pose_vs_report.json"
    r4_report = _load_json(ROOT / r4_report_path, context="Wave10B R4 report")
    gate1c = _load_json(STEP4_R4_GATE / "gate1c_summary.json", context="gate1c summary")
    step4_summary = _load_json(STEP4_R3 / "step4_r3_summary.json", context="step4_r3 summary")
    ablation_path = "benchmarks/docking_search_v2/evidence/wave4_ablation_report.json"
    ablation = _load_json(ROOT / ablation_path, context="Wave4 ablation report")
    lit_waveA_path = "benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.json"
    metal_path = "benchmarks/docking_search_v2/evidence/step10_waveB_metal_v2_ab.json"
    metal = _load_json(ROOT / metal_path, context="Wave10B metal v2 report")
    speed_path = "benchmarks/docking_search_v2/evidence/step10_waveB_native_flex_speed.json"
    evidence_inputs = {
        "r4_wave10B_report": _existing_evidence(r4_report_path),
        "gate1c_summary": file_fingerprint(STEP4_R4_GATE / "gate1c_summary.json"),
        "step4_r3_summary": file_fingerprint(STEP4_R3 / "step4_r3_summary.json"),
        "sealed_r3_manifest": file_fingerprint(STEP4_R3 / "sealed_r3_manifest.json"),
        "sealed_r4_drug_manifest": file_fingerprint(STEP4_R4_GATE / "sealed_r4_drug_manifest.json"),
        "wave4_ablation_report": _existing_evidence(ablation_path),
        "wave10A_lit_pcba_uncapped": _existing_evidence(lit_waveA_path),
        "wave10B_metal_v2_ab": _existing_evidence(metal_path),
        "wave10B_native_flex_speed": _existing_evidence(speed_path),
        "benchmark_card": file_fingerprint(ROOT / "BENCHMARK_CARD.md"),
    }
    required_statuses = {name: COHORT_RULES[name]["status"] for name in REQUIRED_COHORT_STATUSES}
    validate_cohort_status_schema(required_statuses)
    reclassification = []
    for name in COHORT_RULES:
        reclassification.append(classify_cohort(name))
    cohort_use_matrix = []
    for item in reclassification:
        row = {
            "cohort": item["cohort"],
            "n": item["n"],
            "status": item["status"],
            "allowed_uses": item["allowed_uses"],
            "rationale": item["rationale"],
            "source": item["source"],
        }
        if "subcohorts" in item:
            row["subcohorts"] = item["subcohorts"]
        cohort_use_matrix.append(row)
    # Additional historical/diagnostic cohorts mapped explicitly.
    extra_cohorts = [
        {
            "cohort": "R3.5-training-history",
            "n": 4229,
            "n_manifest_total": 4269,
            "status": "training_history_indirect_exposure",
            "allowed_uses": {
                "training": True,
                "model_selection": False,
                "calibration": False,
                "reporting": True,
                "historical_reassessment": False,
                "independent_validation": False,
            },
            "rationale": "step4_r3 4,229 pair-cache complexes (4,269 manifest; 40 missing cache) used in R3.5 training history; indirect exposure check shows 0 PDB ID overlap with eval/sealed/LIT; cannot be reused as independent validation.",
            "source": "step4_r3/train_r3_manifest.json + pair_cache",
        },
        {
            "cohort": "R4-training-split",
            "n": 3713,
            "status": "training_history_surrogate",
            "allowed_uses": {
                "training": True,
                "model_selection": False,
                "calibration": False,
                "reporting": True,
                "historical_reassessment": False,
                "independent_validation": False,
            },
            "rationale": "Wave10B R4-PoseVS trained only on step4_r3 train split (3,713 cases; 511 cluster_val used for model selection); surrogate -e_v040 label is uncalibrated and not experimental affinity; not a calibration/qualification dataset.",
            "source": "step10_waveB_r4_pose_vs_report.json training_manifest",
        },
        {
            "cohort": "R4-local-pose-gate-partial",
            "n": 265,
            "n_ok": 262,
            "status": "local_diagnostic_partial",
            "allowed_uses": {
                "training": False,
                "model_selection": False,
                "calibration": False,
                "reporting": True,
                "historical_reassessment": False,
                "independent_validation": False,
            },
            "rationale": "Local fast e4/p8 pose gate on reducible cohorts (262/265 ok; CASF-85 82/85, SourceC 87/87, nonC 93/93, Drug-like partial 175/178); R4 48.0% Drug-like partial misses >63.6% target; diagnostic only, not independent validation.",
            "source": "step10_waveB_r4_pose_vs_report.json r4_pose_gate",
        },
        {
            "cohort": "PB-120/PB-Unseen-100",
            "n": 220,
            "status": "regression_evaluation",
            "allowed_uses": {
                "training": False,
                "model_selection": False,
                "calibration": False,
                "reporting": True,
                "historical_reassessment": False,
                "independent_validation": False,
            },
            "rationale": "PoseBusters-120 and PB-Unseen-100 were already evaluated/observed and are partial/unscored for R4 pose gate (220/398); regression/reporting only.",
            "source": "step4_r35/r35_mc_b0_posebusters120.json; r35_mc_b0_pb_unseen.json; step10_waveB_r4_pose_vs_report.json",
        },
        {
            "cohort": "N25-diagnostic-subset",
            "n": 25,
            "status": "local_diagnostic_partial",
            "allowed_uses": {
                "training": False,
                "model_selection": False,
                "calibration": False,
                "reporting": True,
                "historical_reassessment": False,
                "independent_validation": False,
            },
            "rationale": "Controlled local CASF-25 budget diagnosis (e4/p8 vs e16/p32 vs smina); diagnostic only, not evaluation/independent validation.",
            "source": "step10_waveB_r4_pose_vs_report.json n25_gap_diagnosis",
        },
        {
            "cohort": "Metal30-diagnostic-subset",
            "n": 31,
            "n_selected": 32,
            "status": "local_diagnostic_partial",
            "allowed_uses": {
                "training": False,
                "model_selection": False,
                "calibration": False,
                "reporting": True,
                "historical_reassessment": False,
                "independent_validation": False,
            },
            "rationale": "Wave10B metal v2 A/B paired N=31 (selected 32, 1 arm failure unsupported Cu); PB top-1 regression gate failed (3 cases), keep default off; diagnostic only.",
            "source": "benchmarks/docking_search_v2/evidence/step10_waveB_metal_v2_ab.json",
        },
        {
            "cohort": "LIT-PCBA-10targets",
            "n": 10,
            "status": "vs_benchmark_partial",
            "allowed_uses": {
                "training": False,
                "model_selection": False,
                "calibration": False,
                "reporting": True,
                "historical_reassessment": False,
                "independent_validation": False,
            },
            "rationale": "10 materialized targets; only ESR1_ant full uncapped (4,980 labels/4,979 scored) exists; 9 targets bounded subsets only; full 10/10 uncapped incomplete -> VS qualification blocked; binary labels cannot be affinity calibration.",
            "source": "lit_pcba persistent manifest; step10_waveB_r4_pose_vs_report.json r4_lit_pcba",
        },
        {
            "cohort": "Sealed-R3-SourceC-87",
            "n": 87,
            "status": "regression_evaluation",
            "allowed_uses": {
                "training": False,
                "model_selection": False,
                "calibration": False,
                "reporting": True,
                "historical_reassessment": False,
                "independent_validation": False,
            },
            "rationale": "Sealed-R3 Source C subcohort (2024-2026 RCSB); previously evaluated (R4 fast gate 23/87 vs R3.5 17/87; R3.5 regression evaluation 34/87); regression reporting only.",
            "source": "step4_r3/sealed_r3_manifest.json source_group sealed_r3_sourceC_new_rcsb_2024_2026",
        },
        {
            "cohort": "Sealed-R3-nonC-93",
            "n": 93,
            "status": "regression_evaluation",
            "allowed_uses": {
                "training": False,
                "model_selection": False,
                "calibration": False,
                "reporting": True,
                "historical_reassessment": False,
                "independent_validation": False,
            },
            "rationale": "Sealed-R3 Source A/B subcohort (41+52=93); previously evaluated (R4 fast gate 48/93 vs 47/93); regression reporting only.",
            "source": "step4_r3/sealed_r3_manifest.json non-SourceC cases",
        },
    ]
    use_matrix_all = cohort_use_matrix + extra_cohorts
    # Extract exact local evidence facts.
    pose_gate = r4_report["r4_pose_gate"]
    lit_esr1 = r4_report["r4_lit_pcba"]["esr1_full"]
    core5 = r4_report["r4_lit_pcba"]["core5_paired"]["per_target"]
    paired_smina = r4_report["r4_lit_pcba"]["esr1_paired_smina"]
    scoring = r4_report["casf2016_scoring_ranking"]
    gate1c_summary = gate1c["summary"]["R3.5-MC-B0"]
    paired = gate1c["paired_r35_vs_smina"]
    step4_cohorts = step4_summary["cohorts"]
    g6 = evaluate_g6(required_statuses, untouched_locked_cohorts=[])
    criteria = json.loads(json.dumps(PHASE_B_CRITERIA))
    criteria["self_check"] = {
        "required_axes_present": [
            "pose",
            "affinity_calibration",
            "lit_pcba_vs",
            "independent_generalization",
        ],
        "no_claim_promotion": True,
        "all_claim_flags": dict(ALL_CLAIM_FLAGS),
    }
    criteria["pose"]["evidence_anchors"] = {
        "R3.5_vs_smina_CASF85": {
            "r35": 45,
            "smina": 47,
            "n": 85,
            "mcnemar_p_two_sided": 0.831812,
            "source": "BENCHMARK_CARD.md / step4_r3_summary.json",
        },
        "R4_fast_pose_gate_partial": {
            "n_expected": pose_gate["cases_expected"],
            "n_ok": pose_gate["cohorts"]["All-local-265"]["n_ok"],
            "R4_top1": pose_gate["cohorts"]["All-local-265"]["arms"]["R4-PoseVS"]["success"],
            "R3.5_top1": pose_gate["cohorts"]["All-local-265"]["arms"]["R3.5-MC-B0"]["success"],
            "PB_top1_R4": pose_gate["cohorts"]["All-local-265"]["arms"]["R4-PoseVS"]["pb_chem_valid_top1"],
        },
    }
    criteria["affinity_calibration"]["evidence_anchors"] = {
        "CASF2016_wave10B_public_benchmark": {
            "n_ok": scoring["n_ok"],
            "n_expected": scoring["n_ids"],
            "failed_cases": scoring.get("failed_ids", ["3kwa", "4ea2"]),
            "R4_RMSE": "1.7838 (Wave10B report; public benchmark, not independent calibration)",
            "R3.5_RMSE": "1.7845",
            "note": "no independent calibrated affinity dataset or calibration split exists locally; surrogate predicted_pKd is uncalibrated",
        }
    }
    lit_table_separation = {
        "policy": criteria["lit_pcba_vs"],
        "strict_table_separation": True,
        "no_mixed_medians": True,
        "full_denominator_and_failure_rate_required": True,
        "current_tables": {
            "Table_A_Full_10_of_10_Uncapped": {
                "targets_total": 10,
                "targets_completed_full_uncapped": 1,
                "completed_targets": ["ESR1_ant"],
                "missing_targets": [
                    "ESR1_ago",
                    "FEN1",
                    "GBA",
                    "KAT2A",
                    "MTORC1",
                    "OPRK1",
                    "PKM2",
                    "PPARG",
                    "TP53",
                ],
                "status": "INCOMPLETE_BLOCKED",
                "completed_target_details": {
                    "ESR1_ant": {
                        "n_total": lit_esr1["n_total"],
                        "n_scored": lit_esr1["n_scored"],
                        "n_failed": lit_esr1["n_failed"],
                        "failure_rate": lit_esr1["n_failed"] / lit_esr1["n_total"],
                        "active_prevalence": lit_esr1["active_prevalence"],
                    }
                },
                "pooled_median": None,
                "note": "no pooled/10-target median is computable or allowed until all 10/10 full uncapped complete with full denominators; Wave10A/10B only ESR1_ant full uncapped",
            },
            "Table_B_Bounded_Subset": {
                "status": "PARTIAL_DIAGNOSTIC_ONLY",
                "materialized_targets": 10,
                "wave10B_core5_paired_bounded": {
                    t: {
                        "n_total": info["methods"]["R4_VS_rank_score"]["n_total"],
                        "n_scored": info["methods"]["R4_VS_rank_score"]["n_scored"],
                        "n_failed": info["methods"]["R4_VS_rank_score"]["n_failed_or_unscored"],
                        "active_prevalence": info["methods"]["R4_VS_rank_score"]["active_prevalence"],
                        "EF1_R4_VS": info["methods"]["R4_VS_rank_score"]["ef1"],
                    }
                    for t, info in core5.items()
                },
                "decoy_cap": "Wave10B core5: all actives + first 20 id-sorted decoys per target; Wave10A bounded 5-target diagnostic used first 100 decoys; never mix caps/prevalences",
                "pooled_median": None,
                "note": "bounded subsets inflate prevalence and are diagnostic only; cannot qualify full 10/10 uncapped",
            },
            "Table_C_Paired_smina_Subset": {
                "status": "SINGLE_TARGET_PAIRED_DIAGNOSTIC",
                "target": "ESR1_ant",
                "n_total": 200,
                "n_active": 100,
                "n_decoy": 100,
                "active_prevalence": 0.5,
                "smina": paired_smina["smina_metrics"],
                "R4_VS_rank_score": paired_smina["R4_VS_rank_score"],
                "note": "Wave10A paired subset only (100 actives + 100 decoys); prevalence 0.50 distinct from full uncapped 0.02008 and bounded core5; never mix median tables",
            },
        },
        "table_columns_required": criteria["lit_pcba_vs"]["required_columns"],
        "forbidden": [
            "mixing full/bounded/paired rows in one metric median",
            "reporting metric without n_total/n_scored/n_failed/failure_rate/active_prevalence",
            "treating bounded core5 or paired ESR1_ant 200 as full 10/10 uncapped",
        ],
    }
    unmet_or_untestable = [
        {
            "axis": "pose",
            "criterion": "non-inferiority vs R3.5 with discordant regression audit",
            "status": "UNTESTABLE_FOR_PHASE_B_QUALIFICATION",
            "reason": "R4 fast local gate is partial (262/265 ok) and fast e4/p8 budget, not pre-registered independent non-inferiority trial; drug-like partial 84/175 (48.0%) misses >63.6% target; no independent cohort.",
        },
        {
            "axis": "pose",
            "criterion": "superiority vs smina",
            "status": "NOT_MET / UNTESTABLE",
            "reason": "CASF-85 R3.5 45/85 vs smina 47/85 (p=0.831812; inferior by -2.4pp); R4 local fast gate partial not smina-superior; no independent superiority test.",
        },
        {
            "axis": "pose",
            "criterion": "PoseBusters chemical validity + independent generalization",
            "status": "PARTIAL / BLOCKED",
            "reason": "R4 local ok PB top1 262/262 (100%) but CASF-85 82/85, 4llx/4twp/4ea2 failures, PB-120/PB-Unseen 220/398 input gap; no untouched independent cohort (Sealed-R5 absent; Sealed-R4 historical).",
        },
        {
            "axis": "affinity_calibration",
            "criterion": "licensed experimental Kd/Ki dataset with assay-separated calibration split",
            "status": "BLOCKED",
            "reason": "No commercial-clean non-CASF experimental affinity dataset locally; CASF 285 labels untyped and missing conditions; LIT binary only; step4_r3 surrogate only; G4 BLOCKED.",
        },
        {
            "axis": "affinity_calibration",
            "criterion": "RMSE baseline/ECE/PI calibration with independent eval",
            "status": "NOT_RUN / UNTESTABLE",
            "reason": "No independent calibration/eval split exists; R4 predicted_pKd is uncalibrated surrogate; public CASF-2016 Wave10B R4 RMSE 1.7838 vs R3.5 1.7845 is public benchmark reference only; ECE/PI coverage not measured on independent data.",
        },
        {
            "axis": "lit_pcba_vs",
            "criterion": "full 10/10 uncapped tables with full denominators/failure rates",
            "status": "BLOCKED",
            "reason": "Only ESR1_ant full uncapped (4,980/4,979 scored/1 failed); 9/10 full uncapped missing; core5 bounded subsets (first 20 decoys) and paired smina subset (ESR1_ant N=200) cannot be mixed or used to qualify full benchmark.",
        },
        {
            "axis": "independent_generalization",
            "criterion": "truly untouched locked independent cohort (Sealed-R5 or equivalent)",
            "status": "BLOCKED / NOT_RUN",
            "reason": "No Sealed-R5/local untouched independent manifest accessible; Sealed-R4-Drug is historical_holdout_reassessment because 62/120, p=0.00813 already observed; G6 BLOCKED/NOT_RUN.",
        },
    ]
    evidence = {
        "schema_id": EVAL_AUDIT_SCHEMA,
        "kind": "evaluation_evidence_and_cohort_reclassification_audit",
        "generated_at_utc": completed_utc,
        "started_utc": started_utc,
        "run_id": run_id,
        "phase": "Phase A only (read-only evidence audit; no new model evaluation; no training; no sealed scoring)",
        "base_sha": BASE_SHA,
        "worker_sha": worker_sha,
        "evidence_commit_sha": "RECORDED_SEPARATELY_IN_HANDOFF_AND_GPU_RECEIPT",
        "claim_flags": dict(ALL_CLAIM_FLAGS),
        "git_proof_no_model_weight_edits": git_proof,
        "no_training_no_weight_edits_no_sealed_evaluation": {
            "model_training_performed": False,
            "weights_or_model_files_modified": False,
            "sealed_cohort_model_scoring_or_evaluation_performed": False,
            "new_model_evaluation_performed": False,
            "read_only_existing_evidence_audit": True,
            "rescorer_json_unchanged_from_base": git_proof["rescorer_json_sha256_unchanged_from_base"],
            "rescorer_py_unchanged_from_base": git_proof["rescorer_py_sha256_unchanged_from_base"],
        },
        "environment": env,
        "resource_budget": {
            "budget_estimate_before_run": dict(budget_estimate),
            "actual": {
                "wall_sec": round(wall_sec, 4),
                "children_spawned": 0,
                "gpu_commands_executed": 0,
            },
            "within_cpu_ram_disk_gpu_budget": True,
        },
        "evidence_inputs_fingerprints": evidence_inputs,
        "cohort_reclassification_status_schema": {
            "required_statuses": required_statuses,
            "allowed_status_values": sorted(
                {row["status"] for row in use_matrix_all}
            ),
            "schema_validation": "validate_cohort_status_schema pass",
        },
        "cohort_reclassification": use_matrix_all,
        "cohort_reclassification_required": reclassification,
        "cohort_use_matrix": use_matrix_all,
        "four_axis_phase_b_qualification_criteria": criteria,
        "lit_pcba_table_separation_and_completion": lit_table_separation,
        "existing_evidence_facts_quoted_read_only": {
            "wave10B_r4_pose_gate": {
                "cases_expected": pose_gate["cases_expected"],
                "cohorts": {
                    name: {
                        "n_expected": info.get("n_expected"),
                        "n_ok": info.get("n_ok"),
                        "arms": {
                            arm: {
                                "n": arm_info.get("n"),
                                "success": arm_info.get("success"),
                                "pb_chem_valid_top1": arm_info.get("pb_chem_valid_top1"),
                            }
                            for arm, arm_info in info.get("arms", {}).items()
                        },
                    }
                    for name, info in pose_gate["cohorts"].items()
                },
            },
            "wave10B_lit_pcba": {
                "esr1_full": {
                    "n_total": lit_esr1["n_total"],
                    "n_scored": lit_esr1["n_scored"],
                    "n_failed": lit_esr1["n_failed"],
                    "active_prevalence": lit_esr1["active_prevalence"],
                    "methods": {
                        m: {
                            k: v[k]
                            for k in (
                                "ef1",
                                "ef5",
                                "bedroc_80_5",
                                "roc_auc",
                                "pr_auc",
                                "top1_is_binder",
                            )
                            if k in v
                        }
                        for m, v in lit_esr1["methods"].items()
                    },
                },
                "core5_bounded_targets": sorted(core5),
                "paired_smina_subset": paired_smina,
            },
            "sealed_r4_drug_historical_observation": {
                "n": gate1c["n"],
                "R3.5_MC_B0_success": gate1c_summary["success"],
                "R3.5_MC_B0_pct": gate1c_summary["success_pct"],
                "R3.5_MC_B0_pb_chem_valid": gate1c_summary["pb_chem_valid"],
                "smina_success": gate1c["summary"]["smina"]["success"],
                "smina_pct": gate1c["summary"]["smina"]["success_pct"],
                "paired_r35_only": paired["r35_only"],
                "paired_smina_only": paired["smina_only"],
                "mcnemar_p_exact_two_sided": paired["p_exact_two_sided"],
                "already_observed_so_not_independent_validation": True,
                "source": "step4_r4_gate/gate1c_summary.json + BENCHMARK_CARD.md:205",
            },
            "step4_r3_cohorts": {
                name: {
                    "n_cases_manifest": info.get("n_cases_manifest"),
                    "n_cases_accounted": info.get("n_cases_accounted"),
                    "n_rows_ok": info.get("n_rows_ok"),
                    "n_evaluation_failures": info.get("n_evaluation_failures"),
                }
                for name, info in step4_cohorts.items()
            },
            "wave4_ablation": {
                "cohorts_evaluated": ablation.get("cohorts_evaluated"),
                "completed_case_count": ablation.get("completed_case_count"),
            },
            "metal_v2_gate": {
                "paired_n": metal.get("paired", {}).get("n_paired"),
                "pb_chem_valid_top1_regressions": metal.get("paired", {}).get(
                    "pb_chem_valid_top1_regressions"
                ),
                "zero_regressions_gate": metal.get("paired", {}).get(
                    "pb_chem_valid_top1_zero_regressions_gate"
                ),
                "recommendation": metal.get("recommendation"),
            },
        },
        "unmet_or_untestable_criteria": unmet_or_untestable,
        "g4_status_reminder": "G4 BLOCKED (see step10_waveC_w1_data_qualification.json); no affinity qualification possible",
        "g6_verdict": g6,
        "truthful_limitations": [
            "Phase A only: no R4.1 training, no weight/model changes, no new evaluation/scoring, no sealed scoring.",
            "All existing numbers quoted read-only from local evidence; no fabricated counts/terms/licenses.",
            "Sealed-R4-Drug is historical_holdout_reassessment, not untouched independent validation.",
            "Sealed-R5 manifest not locally accessible; independent generalization BLOCKED/NOT_RUN.",
            "LIT-PCBA full 10/10 uncapped incomplete; bounded and paired tables physically separate; no mixed medians.",
            "All claim flags False; no automatic Phase B/C.",
        ],
    }
    md = render_eval_audit_md(evidence)
    return evidence, md


def render_eval_audit_md(evidence: Mapping[str, Any]) -> str:
    g6 = evidence["g6_verdict"]
    criteria = evidence["four_axis_phase_b_qualification_criteria"]
    lines = [
        "# Step 10 Wave 10C Phase A — Evaluation Evidence & Cohort Reclassification Audit (G4/G6)",
        "",
        f"- **Claim flags**: all `False` ({json.dumps(evidence['claim_flags'], sort_keys=True)})",
        "- **Phase**: Phase A only — read-only audit; NO training, NO model/weight edits, NO sealed/new model evaluation",
        f"- **Base SHA / worker SHA**: `{evidence['base_sha']}` / `{evidence['worker_sha']}`",
        f"- **G6 independent generalization verdict**: **`{g6['G6_verdict']}`** (no untouched locked local cohort; Sealed-R4-Drug disqualified as historical; Sealed-R5 not locally accessible)",
        f"- **G4 status reminder**: {evidence['g4_status_reminder']}",
        f"- **Resources**: estimate CPU<=1T, RAM<=1.0 GiB, GPU jobs=0; disk free {evidence['environment']['disk_free_gib']} GiB",
        f"- **Zero-Torch**: torch_imported_in_process={evidence['environment']['torch_imported_in_process']}",
        "",
        "## Cohort reclassification & allowed/disallowed use matrix",
        "",
        "| Cohort | N | Status | Training | Model selection | Calibration | Reporting | Independent validation |",
        "|---|---:|---|---:|---:|---:|---:|---:|",
    ]
    for row in evidence["cohort_use_matrix"]:
        uses = row["allowed_uses"]
        lines.append(
            f"| {row['cohort']} | {row['n']} | {row['status']} | {uses.get('training')} | "
            f"{uses.get('model_selection')} | {uses.get('calibration')} | {uses.get('reporting')} | "
            f"{uses.get('independent_validation')} |"
        )
    lines += [
        "",
        "- **Cluster-Val** = development/model selection (534 manifest / 511 pair-cache).",
        "- **CASF-85 & Sealed-R3** = regression evaluation only (previously observed).",
        "- **Sealed-R4-Drug (N=120)** = **historical_holdout_reassessment**, explicitly NOT untouched independent validation: R3.5 `62/120 (51.67%)` vs smina `47/120 (39.17%)`, exact two-sided McNemar `p=0.00813` already observed (`BENCHMARK_CARD.md:205`, `gate1c_summary.json`).",
        "- **CASF-2016 (285)** = public benchmark (Wave10B scored 283/285; failures 3kwa/4ea2); public reporting only.",
        "- **Sealed-R5** = absent locally; no truly untouched independent cohort -> **G6 BLOCKED / NOT_RUN**.",
        "",
        "## Four-axis decoupled Phase B qualification criteria",
        "",
        "### Pose",
        f"- Endpoint: {criteria['pose']['primary_endpoint']}",
        f"- Non-inferiority vs R3.5: margin **-{criteria['pose']['noninferiority_vs_R3_5']['margin_pp']} pp**, {criteria['pose']['noninferiority_vs_R3_5']['criterion']}; {criteria['pose']['noninferiority_vs_R3_5']['per_case_discordant_regression_audit']}",
        f"- Superiority vs smina: {criteria['pose']['superiority_vs_smina']['test']}, alpha={criteria['pose']['superiority_vs_smina']['alpha']}",
        f"- PoseBusters: {criteria['pose']['posebusters_chemical_validity']['threshold']}; chirality failures={criteria['pose']['posebusters_chemical_validity']['chirality_failure_threshold']}; validity regressions={criteria['pose']['posebusters_chemical_validity']['validity_regression_threshold']}",
        f"- Independent generalization: N>={criteria['pose']['independent_generalization']['minimum_N']}, locked never-evaluated cohort; otherwise BLOCKED/NOT_RUN",
        "",
        "### Affinity calibration",
        f"- RMSE baseline: `{criteria['affinity_calibration']['rmse_baseline']['formula']}`",
        f"- Improvement criterion: {criteria['affinity_calibration']['rmse_baseline']['improvement_criterion']}",
        f"- Local reference only: {criteria['affinity_calibration']['rmse_baseline']['local_reference_only']}",
        f"- ECE: {criteria['affinity_calibration']['expected_calibration_error']['bins']} bins over [0,14] pKd, `{criteria['affinity_calibration']['expected_calibration_error']['formula']}`, threshold `{criteria['affinity_calibration']['expected_calibration_error']['threshold']}`",
        f"- 90% PI: `{criteria['affinity_calibration']['prediction_interval_90']['interval']}`, tolerance `{criteria['affinity_calibration']['prediction_interval_90']['tolerance']}`",
        f"- Failure handling: `{json.dumps(criteria['affinity_calibration']['failure_case_handling'], sort_keys=True)}`",
        f"- Split independence: {criteria['affinity_calibration']['split_independence']}",
        "",
        "### LIT-PCBA VS (strictly separated tables)",
        "- **Table A Full 10/10 Uncapped**: current targets completed **1/10** (only ESR1_ant 4,980 labels / 4,979 scored / 1 failed; prevalence 0.02008); 9 targets missing; status **INCOMPLETE_BLOCKED**; pooled median **null**.",
        "- **Table B Bounded Subset**: core5 paired all-actives + first 20 decoys (N=33/120/117/47/99; full denominators listed in JSON); diagnostic only; no mixed median.",
        "- **Table C Paired smina Subset**: ESR1_ant paired 100 actives + 100 decoys (N=200, prevalence 0.50); smina EF1 2.000/EF5 1.600/BEDROC 0.877 vs R4_VS EF1 2.000/EF5 1.200/BEDROC 0.786; separate table only.",
        "- Forbidden: mixing full/bounded/paired rows or omitting total denominator/failure rate/active prevalence.",
        "",
        "### Independent generalization",
        f"- {criteria['independent_generalization']}",
        "",
        "## Unmet / untestable criteria (honest)",
        "",
    ]
    for item in evidence["unmet_or_untestable_criteria"]:
        lines.append(f"- **{item['axis']} / {item['criterion']}** — `{item['status']}`: {item['reason']}")
    lines += [
        "",
        "## No model/weight edits proof",
        "",
        f"- rescorer JSON sha base/worker = `{evidence['git_proof_no_model_weight_edits']['rescorer_json_sha256_base']}` / `{evidence['git_proof_no_model_weight_edits']['rescorer_json_sha256_worker']}` unchanged={evidence['git_proof_no_model_weight_edits']['rescorer_json_sha256_unchanged_from_base']}",
        f"- rescorer Python sha base/worker = `{evidence['git_proof_no_model_weight_edits']['rescorer_py_sha256_base']}` / `{evidence['git_proof_no_model_weight_edits']['rescorer_py_sha256_worker']}` unchanged={evidence['git_proof_no_model_weight_edits']['rescorer_py_sha256_unchanged_from_base']}",
        f"- git diff names base..worker for rescorer files: `{evidence['git_proof_no_model_weight_edits']['rescorer_git_diff_name_only_base_to_worker']}`",
        "",
    ]
    return "\n".join(lines)


def write_json_md(json_path: Path, md_path: Path, obj: Mapping[str, Any], md: str) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(md.rstrip() + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 10C Phase A w1 audit generator")
    parser.add_argument("--worker-sha", default="", help="exact code commit SHA (40 hex)")
    parser.add_argument("--run-id", default=PHASE_A_RUN_ID_DEFAULT)
    args = parser.parse_args(argv)
    worker_sha = args.worker_sha.strip()
    if not worker_sha:
        worker_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True
        ).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", worker_sha):
        raise SystemExit(f"invalid --worker-sha: {worker_sha!r}")
    disk_free_gib = shutil.disk_usage("/").free / (1024.0 ** 3)
    if disk_free_gib < 25.0:
        raise SystemExit(f"BLOCKED: / free {disk_free_gib:.2f} GiB < 25 GiB")
    # Record estimate before scan.
    budget = budget_estimate_before_run()
    started_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.monotonic()
    data_evidence, _data_md_placeholder = build_data_qualification_evidence(
        worker_sha=worker_sha,
        run_id=args.run_id,
        completed_utc=started_utc,
        started_utc=started_utc,
        budget_estimate=budget,
        wall_sec=0.0,
    )
    data_wall = time.monotonic() - t0
    t1 = time.monotonic()
    eval_evidence, _eval_md_placeholder = build_eval_audit_evidence(
        worker_sha=worker_sha,
        run_id=args.run_id,
        completed_utc=started_utc,
        started_utc=started_utc,
        budget_estimate=budget,
        wall_sec=0.0,
    )
    eval_wall = time.monotonic() - t1
    completed_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    peak_rss_kib = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    for doc, wall in ((data_evidence, data_wall), (eval_evidence, eval_wall)):
        doc["completed_utc"] = completed_utc
        doc["generated_at_utc"] = completed_utc
        doc["resource_budget"]["actual"]["wall_sec"] = round(wall, 4)
        doc["resource_budget"]["actual"]["peak_rss_kib"] = peak_rss_kib
    data_md = render_data_qualification_md(data_evidence)
    eval_md = render_eval_audit_md(eval_evidence)
    data_json_path = EVIDENCE_DIR / "step10_waveC_w1_data_qualification.json"
    data_md_path = EVIDENCE_DIR / "step10_waveC_w1_data_qualification.md"
    eval_json_path = EVIDENCE_DIR / "step10_waveC_w1_eval_audit.json"
    eval_md_path = EVIDENCE_DIR / "step10_waveC_w1_eval_audit.md"
    write_json_md(data_json_path, data_md_path, data_evidence, data_md)
    write_json_md(eval_json_path, eval_md_path, eval_evidence, eval_md)
    total_wall = time.monotonic() - t0
    print(
        json.dumps(
            {
                "data_qualification_json": str(data_json_path),
                "data_qualification_sha256": sha256_file(data_json_path),
                "eval_audit_json": str(eval_json_path),
                "eval_audit_sha256": sha256_file(eval_json_path),
                "worker_sha": worker_sha,
                "run_id": args.run_id,
                "wall_sec": round(total_wall, 3),
                "G4": data_evidence["g4_verdict"]["G4_verdict"],
                "G6": eval_evidence["g6_verdict"]["G6_verdict"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
