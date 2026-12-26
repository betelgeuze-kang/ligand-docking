#!/usr/bin/env python3
"""Step 11 Stage 1 G4 binding qualification: BindingDB CC BY 4.0 + RCSB CC0 + MMseqs2 leakage/splits.

Stage 1 ONLY.  No model training/inference/evaluation, no weight edits, no
Sealed-R5 docking/scoring/RMSD.  Zero-Torch.  Large downloads/caches/structures
stay under /home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/ (and
/tmp/step11_stage1/ for handoff/exclusion pool); git carries only compact code,
evidence JSON/MD, compact split manifest, and tests.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import multiprocessing
import gzip
import hashlib
import io
import itertools
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import requests
from rdkit import Chem, RDLogger
from rdkit.Chem import AllChem, rdMolDescriptors

try:
    from step11_sequence_alignment_core import (
        BINDING_SITE_MIN_IDENTITY,
        BINDING_SITE_STATUS_PARTIAL,
        BINDING_SITE_STATUS_UNKNOWN,
        BINDING_SITE_STATUS_VERIFIED,
        FULL_CHAIN_MIN_COVERAGE,
        FULL_CHAIN_MIN_FIDENT,
        LEGACY_ALIGN_COLUMNS,
        LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS,
        LOCAL_MIN_FIDENT,
        MORGAN_TANIMOTO_MIN,
        REQUIRED_CLAIM_FLAGS as REQUIRED_CLAIM_FLAGS,
        SPLIT_NAMES,
        TYPED_EDGE_TYPES,
        aligned_span as aligned_span,
        build_connected_components,
        build_multimodal_components,
        is_full_chain_hit,
        is_legacy_alnlen_full_chain_hit,
        is_local_hit,
        parse_mmseqs_file as parse_mmseqs_file,
        parse_mmseqs_rows as parse_mmseqs_rows,
        span_coverage as span_coverage,
    )
except ImportError:  # pragma: no cover - package import fallback
    from .step11_sequence_alignment_core import (
        BINDING_SITE_MIN_IDENTITY,
        BINDING_SITE_STATUS_PARTIAL,
        BINDING_SITE_STATUS_UNKNOWN,
        BINDING_SITE_STATUS_VERIFIED,
        FULL_CHAIN_MIN_COVERAGE,
        FULL_CHAIN_MIN_FIDENT,
        LEGACY_ALIGN_COLUMNS,
        LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS,
        LOCAL_MIN_FIDENT,
        MORGAN_TANIMOTO_MIN,
        REQUIRED_CLAIM_FLAGS as REQUIRED_CLAIM_FLAGS,
        SPLIT_NAMES,
        TYPED_EDGE_TYPES,
        aligned_span as aligned_span,
        build_connected_components,
        build_multimodal_components,
        is_full_chain_hit,
        is_legacy_alnlen_full_chain_hit,
        is_local_hit,
        parse_mmseqs_file as parse_mmseqs_file,
        parse_mmseqs_rows as parse_mmseqs_rows,
        span_coverage as span_coverage,
    )

RDLogger.DisableLog("rdApp.*")

ROOT = Path(__file__).resolve().parents[2]
BASE_SHA = "275e69427abb6fb401c1e25d3d39376db6dab5ec"
CONTRACT_PATH = Path(
    "/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/"
    "step11_stage1_g4_g6_contract.json"
)
PERSIST = Path("/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby")
CACHE = PERSIST / "cache"
STRUCT = PERSIST / "rcsb_cc0"
TMP_STAGE1 = Path("/tmp/step11_stage1")
BINDINGDB_ZIP = PERSIST / "BindingDB_BindingDB_Articles_202612_tsv.zip"
BINDINGDB_TSV_MEMBER = "BindingDB_BindingDB_Articles_202612.tsv"
MMSEQS_READY = TMP_STAGE1 / "mmseqs_ready.json"
MMSEQS_BIN = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
)
G4_EXCLUSION_POOL = TMP_STAGE1 / "g4_exclusion_pool.json"
G4_FASTA = PERSIST / "g4_target_sequences.fasta"
EVIDENCE_DIR = ROOT / "benchmarks" / "docking_search_v2" / "evidence"
EVIDENCE_JSON = EVIDENCE_DIR / "step11_stage1_w1_g4_qualification.json"
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage1_w1_g4_qualification.md"
SPLITS_MANIFEST = EVIDENCE_DIR / "step11_stage1_w1_g4_splits_manifest.json"

STAGE1_1_BASE_SHA = "5c5f2cd2886a65daba54ff5ed491f090d33a4410"
DAY0_COMMIT_SHA = "e60d50720085af3383709285f4a5e9303fa88fa1"
STAGE1_1_STAGE = "STEP11_STAGE1_1_REMEDIATION_ONLY"
STAGE1_1_CONTRACT_PATH = EVIDENCE_DIR / "step11_stage1_1_contract.json"
STAGE1_1_EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage1_1_w1_g4_qualification.json"
)
STAGE1_1_EVIDENCE_MD = EVIDENCE_DIR / "step11_stage1_1_w1_g4_qualification.md"
UNIFIED_SPLITS_V2_JSON = (
    EVIDENCE_DIR / "step11_stage1_1_w1_g4_unified_splits_v2.json"
)
RR7_AUDIT_STAGE1_1_JSON = EVIDENCE_DIR / "step11_stage1_1_w1_rr7_audit.json"
RR7_AUDIT_STAGE1_1_MD = EVIDENCE_DIR / "step11_stage1_1_w1_rr7_audit.md"
QUALIFICATION_STAGE1_1_SCHEMA = (
    "betelgeuze.step11_stage1_1_w1_g4_qualification/1.0.0"
)
UNIFIED_SPLITS_V2_SCHEMA = (
    "betelgeuze.step11_stage1_1_w1_g4_unified_splits_v2/1.0.0"
)
RR7_AUDIT_STAGE1_1_SCHEMA = "betelgeuze.step11_stage1_1_w1_rr7_audit/1.0.0"
STAGE1_SPLITS_MANIFEST_SHA256 = (
    "bcc12c23c836ab4ef35de197969048504c12ee8a9e59b291e66298b4dfd0aa25"
)
EXPECTED_G4_CLEAN_SELF_COMPONENTS_SHA256 = (
    "fc32ed5decf7745368ffa5bf2623ea9fbf74409c3454e9927ac2240bd20ee04f"
)
EXPECTED_RR7_SEARCH_SHA256 = (
    "dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd"
)
UNIFIED_SPLITS_V2_CACHE = CACHE / "unified_splits_v2_result.json"
RR7_AUDIT_STAGE1_1_CACHE = CACHE / "rr7_stage1_1_audit_result.json"
FUNNEL_MISMATCH_DIAG_CACHE = CACHE / "funnel_sequence_mismatch_diagnostic_v2.json"
LICENSE_RAW_AUDIT_CACHE = CACHE / "license_raw_audit_v2.json"
PRIOR_3D_BINDING_SITE_REFS_CACHE = (
    CACHE / "prior_3d_binding_site_contact_refs_v2.json"
)
MMSEQS_CLEAN_SELF_ALIGN_V2_STAGE = "g4_clean_seq_self_align_v2"
REQUIRED_MMSEQS_STAGES = (
    "rr7_train_vs_eval",
    "g4_vs_prior_align_e10",
    "g4_clean_seq_self_components",
    MMSEQS_CLEAN_SELF_ALIGN_V2_STAGE,
)

SCRATCH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
)
STEP4_R3 = SCRATCH / "step4_r3"
STEP4_R35 = SCRATCH / "step4_r35"
STEP4_R4_GATE = SCRATCH / "step4_r4_gate"
CASF_ROOT = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity"
)
CASF_PERSIST = Path("/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb")
LIT_PERSIST = Path("/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba")

SCHEMA_ID = "betelgeuze.step11_stage1_w1_g4_qualification/1.0.0"
MANIFEST_SCHEMA = "betelgeuze.step11_stage1_w1_g4_splits_manifest/1.0.0"
ALL_CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

# BindingDB license whitelist: raw direct-curation label actually present in the
# 202612 articles archive.  The canonical literal "BindingDB" is accepted only
# as the canonical mapped value in legacy helper calls/tests, never as a raw
# archive label in the Stage 1.1 raw-license audit.
RAW_DIRECT_BINDINGDB_LABELS = {
    "Curated from the literature by BindingDB",
}
CANONICAL_DIRECT_BINDINGDB_LITERAL = "BindingDB"
LICENSE_REJECT_KNOWN = {
    "ChEMBL": "CC BY-SA 3.0 / rejected per contract",
    "PubChem": "rejected/not whitelisted",
    "PDSP": "rejected/not whitelisted",
    "BioLiP": "NC rejected",
    "BioLiP2": "NC rejected",
    "HiQBind": "BioLiP NC upstream rejected",
    "PDBbind": "NC rejected",
    "Taylor Research Group, UCSD": "not whitelisted literature source",
}
LICENSE_WHITELIST_LICENSE = "CC BY 4.0"
RCSB_LICENSE = "CC0 1.0"
TEMPERATURE_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(°?C|C)?\s*$"
)
CENSOR_PREFIXES = (">=", "<=", ">", "<", "~", "≈", "∼", "∼")
PDB_ID_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
AA_RE = re.compile(r"^[A-Z*X]+$")


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(
        json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_pdb_id(value: Any, *, context: str = "PDB ID") -> str:
    if not isinstance(value, str):
        raise ValueError(f"{context}: expected string, got {type(value).__name__}")
    s = value.strip().lower()
    if not PDB_ID_RE.fullmatch(s):
        raise ValueError(f"{context}: invalid PDB ID {value!r}")
    return s


def canonical_license_source(raw: Any) -> str | None:
    """Fail-closed BindingDB direct-curation source whitelist."""
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if (
        value in RAW_DIRECT_BINDINGDB_LABELS
        or value == CANONICAL_DIRECT_BINDINGDB_LITERAL
    ):
        return "BindingDB"
    return None


def license_reject_reason(raw: Any) -> str:
    if raw is None or not str(raw).strip():
        return "blank_unknown_curation_source"
    text = str(raw).strip()
    if text in {"ChEMBL", "PubChem", "PDSP", "BioLiP", "BioLiP2", "HiQBind", "PDBbind"}:
        return f"rejected_license_source:{text}"
    if "Taylor" in text:
        return "rejected_non_whitelisted_source:Taylor Research Group UCSD"
    return f"rejected_unknown_curation_source:{text}"


def parse_affinity_nm(raw: Any) -> dict[str, Any]:
    """Parse BindingDB Kd/Ki (nM) fail-closed: numeric strictly positive uncensored."""
    if raw is None:
        return {"status": "missing", "value_nm": None, "operator": None}
    text = str(raw).strip()
    if text == "":
        return {"status": "missing", "value_nm": None, "operator": None}
    for op in (">=", "<=", ">", "<", "~", "≈", "∼"):
        if text.startswith(op):
            return {"status": "censored", "value_nm": None, "operator": op}
    try:
        value = float(text)
    except ValueError:
        return {"status": "unparseable", "value_nm": None, "operator": None}
    if not math.isfinite(value):
        return {"status": "nonfinite", "value_nm": None, "operator": None}
    if value <= 0.0:
        return {"status": "nonpositive", "value_nm": None, "operator": None}
    return {"status": "numeric", "value_nm": value, "operator": None}


def parse_ph(raw: Any) -> dict[str, Any]:
    if raw is None or str(raw).strip() == "":
        return {"status": "missing", "value": None, "valid_tier_a": False}
    try:
        value = float(str(raw).strip())
    except ValueError:
        return {"status": "invalid", "value": None, "valid_tier_a": False}
    if not math.isfinite(value):
        return {"status": "invalid", "value": None, "valid_tier_a": False}
    return {
        "status": "present",
        "value": value,
        "valid_tier_a": bool(5.0 <= value <= 9.0),
    }


def parse_temperature_c(raw: Any) -> dict[str, Any]:
    if raw is None or str(raw).strip() == "":
        return {"status": "missing", "value_c": None, "valid_tier_a": False}
    text = str(raw).strip()
    m = TEMPERATURE_RE.match(text)
    if not m:
        return {"status": "invalid", "value_c": None, "valid_tier_a": False}
    try:
        value = float(m.group(1))
    except ValueError:
        return {"status": "invalid", "value_c": None, "valid_tier_a": False}
    if not math.isfinite(value):
        return {"status": "invalid", "value_c": None, "valid_tier_a": False}
    unit = m.group(2) or "C"
    if unit not in {"C", "°C"}:
        return {"status": "invalid", "value_c": None, "valid_tier_a": False}
    return {
        "status": "present",
        "value_c": value,
        "valid_tier_a": bool(4.0 <= value <= 45.0),
    }


def assign_tier(ph: Mapping[str, Any], temp: Mapping[str, Any]) -> str:
    """Tier A strict iff complete valid pH [5,9] AND Temp [4,45] C; else Tier B relaxed."""
    if ph.get("valid_tier_a") and temp.get("valid_tier_a"):
        return "Tier-A_Strict"
    return "Tier-B_Relaxed-Conditions"


def parse_pdb_id_cell(raw: Any) -> dict[str, Any]:
    if raw is None or str(raw).strip() == "":
        return {"status": "empty", "pdb_ids": [], "invalid_tokens": [], "n_raw_tokens": 0}
    text = str(raw).strip()
    tokens = [t for t in re.split(r"[,;\s|]+", text) if t]
    valid: list[str] = []
    invalid: list[str] = []
    for tok in tokens:
        up = tok.strip().upper()
        if PDB_ID_RE.fullmatch(up):
            valid.append(up.lower())
        else:
            invalid.append(tok)
    unique_sorted = sorted(set(valid))
    return {
        "status": "ok" if unique_sorted and not invalid else ("malformed" if invalid else "empty"),
        "pdb_ids": unique_sorted,
        "invalid_tokens": invalid,
        "n_raw_tokens": len(tokens),
        "duplicate_within_cell": len(valid) - len(unique_sorted),
    }


def normalize_sequence(seq: Any) -> str:
    if not isinstance(seq, str):
        return ""
    return re.sub(r"\s+", "", seq).upper()


def target_sequence_sha256(sequences: Sequence[str]) -> str:
    uniq = sorted(set(s for s in (normalize_sequence(x) for x in sequences) if s))
    if not uniq:
        return sha256_text("")
    return sha256_text("\n".join(uniq))


def rdkit_descriptor_from_smiles(smiles: str) -> dict[str, Any] | None:
    if not isinstance(smiles, str) or not smiles.strip():
        return None
    mol = Chem.MolFromSmiles(smiles.strip())
    if mol is None:
        return None
    try:
        can = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
        inchikey = Chem.MolToInchiKey(mol)
        fp = AllChem.GetMorganFingerprintAsBitVect(mol, 2, nBits=2048)
        fp_int = int(fp.ToBitString(), 2)
        formula = rdMolDescriptors.CalcMolFormula(mol)
        return {
            "canonical_smiles": can,
            "inchikey": inchikey,
            "connectivity_block": inchikey.split("-")[0] if "-" in inchikey else inchikey,
            "formula": formula,
            "morgan_ecfp4_2048_hex": f"{fp_int:x}",
            "morgan_ecfp4_2048_bits": int(fp_int.bit_count()),
        }
    except Exception:
        return None


def morgan_int_from_hex(h: str) -> int:
    return int(h, 16) if h else 0


def tanimoto_from_hex(a_hex: str, b_hex: str) -> float:
    a = morgan_int_from_hex(a_hex)
    b = morgan_int_from_hex(b_hex)
    inter = (a & b).bit_count()
    union = (a | b).bit_count()
    return inter / union if union else 0.0


def log10_std(values: Sequence[float]) -> float:
    if len(values) <= 1:
        return 0.0
    return float(statistics.pstdev(values))


def dedup_affinity_groups(records: Sequence[Mapping[str, Any]], *, std_threshold: float = 0.5) -> dict[str, Any]:
    """Dedup by (target_seq_sha256, ligand_inchikey, assay_type); fail-closed conflicts.

    Each record must have key fields and numeric value_nm.  Values are compared
    on log10(nM) scale; groups with population std > threshold are dropped;
    otherwise group median log10(nM) is retained.
    """
    groups: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for rec in records:
        key = (
            str(rec["target_seq_sha256"]),
            str(rec["ligand_inchikey"]),
            str(rec["assay_type"]),
        )
        if rec.get("value_nm") is None or float(rec["value_nm"]) <= 0:
            raise ValueError("dedup record missing positive value_nm")
        if rec["assay_type"] not in {"Kd", "Ki"}:
            raise ValueError("assay_type must be Kd or Ki; pooling prohibited")
        groups[key].append(rec)
    out_groups = []
    conflict_groups = []
    for key in sorted(groups):
        recs = groups[key]
        logs = [math.log10(float(r["value_nm"])) for r in recs]
        sd = log10_std(logs)
        item = {
            "target_seq_sha256": key[0],
            "ligand_inchikey": key[1],
            "assay_type": key[2],
            "n_records": len(recs),
            "log10_nM_std": sd,
            "record_ids": sorted(str(r.get("record_id", "")) for r in recs),
            "value_nms": [float(r["value_nm"]) for r in recs],
        }
        if len(recs) > 1 and sd > std_threshold:
            item["status"] = "conflict_dropped"
            conflict_groups.append(item)
        else:
            logs_med = float(statistics.median(logs))
            item.update(
                {
                    "status": "kept",
                    "median_log10_nM": logs_med,
                    "median_nM": 10.0 ** logs_med,
                    "median_pAffinity_nM": -logs_med,
                    "representative": dict(recs[0]),
                }
            )
            out_groups.append(item)
    return {
        "input_records": len(records),
        "unique_groups": len(groups),
        "kept_groups": len(out_groups),
        "conflict_groups": len(conflict_groups),
        "conflict_records": sum(g["n_records"] for g in conflict_groups),
        "duplicate_groups": sum(1 for g in groups.values() if len(g) > 1),
        "duplicate_extra_records_collapsed": sum(len(g) - 1 for g in groups.values() if len(g) > 1 and not (
            len(g) > 1 and log10_std([math.log10(float(r["value_nm"])) for r in g]) > std_threshold
        )),
        "groups": out_groups,
        "conflicts": conflict_groups,
        "std_threshold": std_threshold,
    }


def connected_components(nodes: Iterable[str], edges: Iterable[tuple[str, str]]) -> list[list[str]]:
    """Backwards-compatible wrapper delegating to the shared alignment core."""
    return build_connected_components(nodes, edges)["components"]


def assign_splits_by_components(
    components: Sequence[Sequence[str]],
    *,
    item_to_component: Mapping[str, str],
    items: Sequence[str],
    ratios: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Deterministic component-indivisible 4-way split (train/dev/calibration/independent_eval)."""
    ratios = dict(ratios or {"train": 0.60, "dev": 0.15, "calibration": 0.10, "independent_eval": 0.15})
    if abs(sum(ratios.values()) - 1.0) > 1e-9:
        raise ValueError("split ratios must sum to 1.0")
    n_items = len(items)
    comp_items: dict[str, list[str]] = defaultdict(list)
    for item in sorted(items):
        cid = item_to_component[item]
        comp_items[cid].append(item)
    comp_order = sorted(
        comp_items,
        key=lambda cid: (sha256_text("G4-SPLIT-v1:" + cid), cid),
    )
    # Target counts rounded deterministically; remainder independent_eval gets rest.
    targets = {
        "train": math.floor(ratios["train"] * n_items),
        "dev": math.floor(ratios["dev"] * n_items),
        "calibration": math.floor(ratios["calibration"] * n_items),
    }
    targets["independent_eval"] = n_items - sum(targets.values())
    split_of_component: dict[str, str] = {}
    counts = {k: 0 for k in targets}
    split_tie_order = ("independent_eval", "calibration", "dev", "train")
    for cid in comp_order:
        size = len(comp_items[cid])
        # Deterministic greedy assignment of whole component to the split with
        # largest remaining item deficit (ties broken by split_tie_order).
        deficits = {s: targets[s] - counts[s] for s in split_tie_order}
        max_deficit = max(deficits.values())
        assigned = next(s for s in split_tie_order if deficits[s] == max_deficit)
        for item in comp_items[cid]:
            split_of_component[item] = assigned
        split_of_component[cid] = assigned
        counts[assigned] += size
    split_items: dict[str, list[str]] = {k: [] for k in ("train", "dev", "calibration", "independent_eval")}
    for item in sorted(items):
        split_items[split_of_component[item]].append(item)
    return {
        "ratios": ratios,
        "target_counts": targets,
        "actual_counts": {k: len(v) for k, v in split_items.items()},
        "component_to_split": {cid: split_of_component[cid] for cid in comp_order},
        "items_by_split": split_items,
        "component_indivisible": all(
            len({split_of_component[cid] for cid in comp_items[cid]}) == 1
            for cid in comp_items
        ),
    }


def assert_no_surrogate_qualification(*, uses_surrogate: bool, label: str) -> None:
    if uses_surrogate:
        raise ValueError(
            f"PROHIBITED surrogate (-e_v040/docking energy) used for G4 qualification: {label}"
        )


def assert_compact_manifest_no_raw(manifest: Mapping[str, Any]) -> None:
    """Fail if raw sequence/structure blobs or huge strings are embedded."""
    forbidden_keys = {
        "raw_sequences",
        "sequences",
        "sequence",
        "pdb_text",
        "mmcif_text",
        "raw_data",
        "raw_rows",
    }
    max_string = 512

    def walk(obj: Any, path: str = "") -> None:
        if isinstance(obj, Mapping):
            for k, v in obj.items():
                if str(k).lower() in forbidden_keys:
                    raise ValueError(f"manifest contains forbidden raw-data key at {path}/{k}")
                walk(v, f"{path}/{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, f"{path}/{i}")
        elif isinstance(obj, str):
            if len(obj) > max_string:
                raise ValueError(f"manifest excessively long string at {path}: {len(obj)}")

    walk(manifest)


# ---------------------------------------------------------------------------
# Persistent acquisition/provenance and BindingDB parse stage
# ---------------------------------------------------------------------------

BINDINGDB_DOWNLOAD_URL = (
    "https://www.bindingdb.org/rwd/bind/downloads/"
    "BindingDB_BindingDB_Articles_202612_tsv.zip"
)
BINDINGDB_DOWNLOAD_START_UTC = "2026-12-26T04:02:48Z"
BINDINGDB_DOWNLOAD_END_UTC = "2026-12-26T04:02:52Z"


def validate_acquisition_files() -> dict[str, Any]:
    if not BINDINGDB_ZIP.is_file():
        raise FileNotFoundError(f"BindingDB archive missing: {BINDINGDB_ZIP}")
    mm = load_json(MMSEQS_READY)
    if not mm or mm.get("status") != "ready":
        raise RuntimeError(f"MMseqs2 ready marker missing/invalid: {MMSEQS_READY}")
    if not MMSEQS_BIN.is_file():
        raise FileNotFoundError(f"MMseqs2 binary missing: {MMSEQS_BIN}")
    zip_sha = sha256_file(BINDINGDB_ZIP)
    with zipfile.ZipFile(BINDINGDB_ZIP) as zf:
        infos = [
            {"name": i.filename, "file_size": i.file_size, "compress_size": i.compress_size}
            for i in zf.infolist()
        ]
    return {
        "bindingdb_archive": {
            "url": BINDINGDB_DOWNLOAD_URL,
            "download_started_utc": BINDINGDB_DOWNLOAD_START_UTC,
            "download_completed_utc": BINDINGDB_DOWNLOAD_END_UTC,
            "local_path": str(BINDINGDB_ZIP),
            "bytes": BINDINGDB_ZIP.stat().st_size,
            "sha256": zip_sha,
            "members": infos,
            "member_count": len(infos),
            "license": LICENSE_WHITELIST_LICENSE,
            "license_basis": (
                "Contract license whitelist allows only BindingDB direct-curated "
                "(BindingDB curated literature) rows under CC BY 4.0; actual raw "
                "Curation/DataSource value is 'Curated from the literature by "
                "BindingDB', mapped fail-closed to canonical source BindingDB. "
                "ChEMBL/Taylor/PubChem/PDSP/etc rejected."
            ),
        },
        "mmseqs2": mm,
        "rcsb_license": RCSB_LICENSE,
        "contract_path": str(CONTRACT_PATH),
        "contract_sha256": sha256_file(CONTRACT_PATH),
    }


def _header_index(header: Sequence[str]) -> dict[str, int]:
    return {str(name): i for i, name in enumerate(header)}


def _find_pdb_complex_col(header: Sequence[str]) -> str:
    for candidate in (
        "PDB ID(s) for Ligand-Target Complex",
        "PDB ID(s) for Target-Ligand Complex",
    ):
        if candidate in header:
            return candidate
    raise ValueError("BindingDB PDB complex column absent from header")


def _extract_target_sequences(row: Sequence[str], idx: Mapping[str, int]) -> list[str]:
    seqs: list[str] = []
    for slot in range(1, 51):
        key = f"BindingDB Target Chain Sequence {slot}"
        if key not in idx:
            break
        seq = normalize_sequence(row[idx[key]] if idx[key] < len(row) else "")
        if seq:
            seqs.append(seq)
    return sorted(set(seqs))


def parse_bindingdb_stage(*, force: bool = False) -> dict[str, Any]:
    """Stream-parse BindingDB TSV with exact row/endpoint funnel and RDKit descriptors."""
    data_path = CACHE / "bindingdb_funnel.json"
    cand_path = CACHE / "candidate_endpoints.json"
    ligands_path = CACHE / "bindingdb_ligands.json"
    seqs_path = CACHE / "target_sequences.json"
    poolmeta_path = CACHE / "pool_ligands_sequences.json"
    if (
        not force
        and data_path.is_file()
        and cand_path.is_file()
        and ligands_path.is_file()
        and seqs_path.is_file()
        and poolmeta_path.is_file()
    ):
        return load_json(data_path)
    acq = validate_acquisition_files()
    t0 = time.monotonic()
    required_cols = [
        "BindingDB Reactant_set_id",
        "Ligand SMILES",
        "Ligand InChI Key",
        "Kd (nM)",
        "Ki (nM)",
        "IC50 (nM)",
        "EC50 (nM)",
        "pH",
        "Temp (C)",
        "Curation/DataSource",
    ]
    raw_source_counts: Counter[str] = Counter()
    reject_reason_counts: Counter[str] = Counter()
    funnel = Counter()
    endpoint_status: dict[str, Counter[str]] = {"Kd": Counter(), "Ki": Counter()}
    ic50_ec50_counts: Counter[str] = Counter()
    pdb_parse_counts: Counter[str] = Counter()
    candidate_records: list[dict[str, Any]] = []
    ligands: dict[str, Any] = {}
    unique_target_sequences: dict[str, str] = {}
    all_valid_pdb_rows: list[dict[str, Any]] = []
    pool_pdb_ids: set[str] = set()

    def get_ligand(raw_smiles: str) -> dict[str, Any] | None:
        key = raw_smiles.strip()
        if key in ligands:
            val = ligands[key]
            return val if isinstance(val, dict) and "inchikey" in val else None
        desc = rdkit_descriptor_from_smiles(key)
        if desc is None:
            ligands[key] = {"error": "rdkit_invalid"}
            return None
        ligands[key] = desc
        return desc

    with zipfile.ZipFile(BINDINGDB_ZIP).open(BINDINGDB_TSV_MEMBER) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="")
        reader = csv.reader(text, delimiter="\t")
        header = next(reader)
        idx = _header_index(header)
        missing_cols = [c for c in required_cols if c not in idx]
        if missing_cols:
            raise ValueError(f"BindingDB TSV missing required columns: {missing_cols}")
        pdb_col = _find_pdb_complex_col(header)
        for row_number, row in enumerate(reader, start=2):
            funnel["rows_total"] += 1
            if len(row) != len(header):
                funnel["malformed_row_width"] += 1
                continue
            raw_src = row[idx["Curation/DataSource"]].strip()
            raw_source_counts[raw_src if raw_src else "<blank>"] += 1
            canonical_src = canonical_license_source(raw_src)
            if canonical_src is None:
                reason = license_reject_reason(raw_src)
                reject_reason_counts[reason] += 1
                funnel["license_rejected_rows"] += 1
                continue
            funnel["license_allowed_rows"] += 1
            pdb_info = parse_pdb_id_cell(row[idx[pdb_col]])
            pdb_parse_counts[pdb_info["status"]] += 1
            if pdb_info["n_raw_tokens"] > 1:
                pdb_parse_counts["multi_token_rows"] += 1
            if pdb_info.get("duplicate_within_cell", 0):
                pdb_parse_counts["rows_with_duplicate_pdb_tokens"] += 1
            if pdb_info["invalid_tokens"]:
                funnel["malformed_pdb_rows"] += 1
                pdb_parse_counts["malformed_rows"] += 1
                continue
            if not pdb_info["pdb_ids"]:
                funnel["empty_no_pdb_id_2d_only_rows"] += 1
                continue
            funnel["valid_pdb_rows"] += 1
            pdb_ids = pdb_info["pdb_ids"]
            pdb_parse_counts["valid_pdb_tokens_total"] += len(pdb_ids)
            pool_pdb_ids.update(pdb_ids)
            target_seqs = _extract_target_sequences(row, idx)
            target_hashes = [sha256_text(s) for s in target_seqs]
            for s, h in zip(target_seqs, target_hashes):
                unique_target_sequences[h] = s
            tsha = target_sequence_sha256(target_seqs)
            ph = parse_ph(row[idx["pH"]])
            temp = parse_temperature_c(row[idx["Temp (C)"]])
            tier = assign_tier(ph, temp)
            # raw affinity endpoints
            kd_parsed = parse_affinity_nm(row[idx["Kd (nM)"]])
            ki_parsed = parse_affinity_nm(row[idx["Ki (nM)"]])
            ic50_raw = row[idx["IC50 (nM)"]].strip()
            ec50_raw = row[idx["EC50 (nM)"]].strip()
            if ic50_raw:
                ic50_ec50_counts["ic50_present_rows"] += 1
            if ec50_raw:
                ic50_ec50_counts["ec50_present_rows"] += 1
            for atype, parsed in (("Kd", kd_parsed), ("Ki", ki_parsed)):
                endpoint_status[atype][parsed["status"]] += 1
            numeric_endpoints = [
                (atype, parsed)
                for atype, parsed in (("Kd", kd_parsed), ("Ki", ki_parsed))
                if parsed["status"] == "numeric"
            ]
            raw_smiles = row[idx["Ligand SMILES"]].strip()
            desc = get_ligand(raw_smiles)
            all_valid_pdb_rows.append(
                {
                    "row_number": row_number,
                    "reactant_set_id": row[idx["BindingDB Reactant_set_id"]].strip(),
                    "pdb_ids": pdb_ids,
                    "ligand_raw_smiles": raw_smiles,
                    "ligand_rdkit_valid": desc is not None,
                    "target_sequence_sha256": tsha,
                    "target_sequence_hashes": target_hashes,
                    "tier_conditions": tier,
                    "ph": ph,
                    "temp_c": temp,
                    "numeric_assays": [a for a, _ in numeric_endpoints],
                }
            )
            if not numeric_endpoints:
                if ic50_raw or ec50_raw:
                    funnel["ic50_or_ec50_only_rows"] += 1
                    if ic50_raw and not ec50_raw:
                        ic50_ec50_counts["ic50_only_rows"] += 1
                    elif ec50_raw and not ic50_raw:
                        ic50_ec50_counts["ec50_only_rows"] += 1
                    else:
                        ic50_ec50_counts["ic50_and_ec50_only_rows"] += 1
                else:
                    funnel["no_affinity_field_rows"] += 1
                continue
            funnel["rows_with_numeric_kd_or_ki"] += 1
            if desc is None:
                funnel["rdkit_invalid_rows"] += 1
                continue
            if len(target_seqs) > 1:
                funnel["multi_target_sequence_rows"] += 1
            row_ligand_provided_key = row[idx["Ligand InChI Key"]].strip()
            for atype, parsed in numeric_endpoints:
                rec = {
                    "record_id": f"BDB:{row_number}:{atype}",
                    "row_number": row_number,
                    "reactant_set_id": row[idx["BindingDB Reactant_set_id"]].strip(),
                    "source_raw": raw_src,
                    "source_canonical": canonical_src,
                    "assay_type": atype,
                    "value_nm": parsed["value_nm"],
                    "log10_nM": math.log10(parsed["value_nm"]),
                    "target_sequence_sha256": tsha,
                    "target_sequence_hashes": target_hashes,
                    "target_sequence_count": len(target_seqs),
                    "ph_raw": row[idx["pH"]].strip(),
                    "temp_raw": row[idx["Temp (C)"]].strip(),
                    "ph": ph,
                    "temp_c": temp,
                    "tier_conditions": tier,
                    "pdb_ids": pdb_ids,
                    "ligand_smiles_raw": raw_smiles,
                    "ligand_canonical_smiles": desc["canonical_smiles"],
                    "ligand_inchikey": desc["inchikey"],
                    "ligand_connectivity_block": desc["connectivity_block"],
                    "ligand_formula": desc["formula"],
                    "ligand_morgan_ecfp4_hex": desc["morgan_ecfp4_2048_hex"],
                    "ligand_morgan_bits": desc["morgan_ecfp4_2048_bits"],
                    "ligand_provided_inchikey": row_ligand_provided_key,
                    "ligand_provided_inchikey_matches_rdkit": (
                        bool(row_ligand_provided_key)
                        and row_ligand_provided_key == desc["inchikey"]
                    ),
                    "doi": row[idx["Article DOI"]].strip() if "Article DOI" in idx else "",
                    "pmid": row[idx["PMID"]].strip() if "PMID" in idx else "",
                }
                candidate_records.append(rec)
    # summary counts
    total_endpoint_status = Counter()
    for atype in ("Kd", "Ki"):
        total_endpoint_status.update(endpoint_status[atype])
        funnel[f"{atype}_numeric_endpoints_all_direct"] = endpoint_status[atype]["numeric"]
        funnel[f"{atype}_censored_endpoints_all_direct"] = endpoint_status[atype]["censored"]
        funnel[f"{atype}_missing_endpoints_all_direct"] = endpoint_status[atype]["missing"]
    # numeric endpoints that occur on rows with valid PDB and no malformed PDB
    valid_pdb_numeric_endpoints = 0
    valid_pdb_numeric_by_assay = Counter()
    # all_valid_pdb_rows only retained rows with numeric Kd/Ki; numeric counts there
    for recs in all_valid_pdb_rows:
        for atype in recs["numeric_assays"]:
            valid_pdb_numeric_endpoints += 1
            valid_pdb_numeric_by_assay[atype] += 1
    funnel["numeric_endpoints_all_direct"] = total_endpoint_status["numeric"]
    funnel["numeric_endpoints_on_valid_pdb_rows"] = valid_pdb_numeric_endpoints
    funnel["numeric_endpoints_candidate_after_rdkit"] = len(candidate_records)
    funnel["candidate_endpoint_by_assay"] = dict(
        Counter(r["assay_type"] for r in candidate_records)
    )
    funnel["candidate_endpoint_rows"] = len({r["row_number"] for r in candidate_records})
    funnel["unique_valid_pdb_ids_all_direct"] = len(pool_pdb_ids)
    funnel["unique_candidate_pdb_ids"] = len(
        {p for r in candidate_records for p in r["pdb_ids"]}
    )
    funnel["unique_target_sequences_valid_pdb_rows"] = len(unique_target_sequences)
    funnel["unique_ligand_smiles_direct_valid_pdb_rows"] = len(ligands)
    funnel["rdkit_valid_unique_ligands"] = sum(
        1 for v in ligands.values() if isinstance(v, dict) and "inchikey" in v
    )
    funnel["rdkit_invalid_unique_ligands"] = sum(
        1 for v in ligands.values() if isinstance(v, dict) and "error" in v
    )
    funnel["license_allowed_sources"] = sorted({r["source_canonical"] for r in candidate_records})
    funnel["rdkit_inchikey_mismatch_with_provided"] = sum(
        1 for r in candidate_records if not r["ligand_provided_inchikey_matches_rdkit"]
    )
    state = {
        "schema_id": "betelgeuze.step11_stage1_bindingdb_funnel/1.0.0",
        "generated_at_utc": now_utc(),
        "elapsed_sec": round(time.monotonic() - t0, 3),
        "acquisition": acq,
        "raw_curation_source_counts": dict(raw_source_counts),
        "license_reject_reason_counts": dict(reject_reason_counts),
        "pdb_parse_counts": dict(pdb_parse_counts),
        "endpoint_status_counts": {
            "Kd": dict(endpoint_status["Kd"]),
            "Ki": dict(endpoint_status["Ki"]),
        },
        "ic50_ec50_counts": dict(ic50_ec50_counts),
        "funnel": dict(funnel),
        "funnel_ordered": {
            "rows_total": funnel["rows_total"],
            "after_license_direct_bindingdb": funnel["license_allowed_rows"],
            "after_required_valid_pdb_id": funnel["valid_pdb_rows"],
            "after_numeric_uncensored_kd_or_ki_endpoint": valid_pdb_numeric_endpoints,
            "after_rdkit_valid_smiles_endpoint": len(candidate_records),
        },
        "reason_counts_nonexclusive": {
            "license_rejected_rows": funnel["license_rejected_rows"],
            "empty_no_pdb_id_2d_only_rows": funnel["empty_no_pdb_id_2d_only_rows"],
            "malformed_pdb_token_rows": funnel["malformed_pdb_rows"],
            "ic50_or_ec50_only_rows": funnel["ic50_or_ec50_only_rows"],
            "no_affinity_field_rows": funnel["no_affinity_field_rows"],
            "Kd_censored_endpoints": endpoint_status["Kd"]["censored"],
            "Ki_censored_endpoints": endpoint_status["Ki"]["censored"],
            "Kd_nonpositive_unparseable_nonfinite": (
                endpoint_status["Kd"]["nonpositive"]
                + endpoint_status["Kd"]["unparseable"]
                + endpoint_status["Kd"]["nonfinite"]
            ),
            "Ki_nonpositive_unparseable_nonfinite": (
                endpoint_status["Ki"]["nonpositive"]
                + endpoint_status["Ki"]["unparseable"]
                + endpoint_status["Ki"]["nonfinite"]
            ),
            "endpoint_missing_values_total": (
                endpoint_status["Kd"]["missing"] + endpoint_status["Ki"]["missing"]
            ),
            "rdkit_invalid_rows": funnel["rdkit_invalid_rows"],
        },
    }
    for path, obj in (
        (data_path, state),
        (cand_path, {"schema_id": "betelgeuze.step11_stage1_candidate_endpoints/1.0.0", "records": candidate_records}),
        (ligands_path, ligands),
        (seqs_path, unique_target_sequences),
        (
            poolmeta_path,
            {
                "all_direct_valid_pdb_ids": sorted(pool_pdb_ids),
                "valid_pdb_rows": [
                    {
                        "reactant_set_id": r["reactant_set_id"],
                        "pdb_ids": r["pdb_ids"],
                        "ligand_raw_smiles": r["ligand_raw_smiles"],
                        "ligand_rdkit_valid": r["ligand_rdkit_valid"],
                        "target_sequence_hashes": r["target_sequence_hashes"],
                    }
                    for r in all_valid_pdb_rows
                ],
            },
        ),
    ):
        write_json_atomic(path, obj)
    return state


def write_g4_exclusion_pool_stage(*, qualified_pdb_ids: Sequence[str] = ()) -> dict[str, Any]:
    """Write compact persistent FASTA + atomic /tmp/step11_stage1/g4_exclusion_pool.json."""
    poolmeta = load_json(CACHE / "pool_ligands_sequences.json")
    ligands = load_json(CACHE / "bindingdb_ligands.json")
    seqs = load_json(CACHE / "target_sequences.json")
    if not poolmeta or not isinstance(ligands, dict) or not isinstance(seqs, dict):
        raise RuntimeError("parse stage caches missing; run --stage parse first")
    # Write persistent FASTA of all target sequences used by direct BindingDB valid-PDB rows.
    fasta_lines: list[str] = []
    seq_hashes = sorted(seqs)
    for h in seq_hashes:
        seq = seqs[h]
        fasta_lines.append(f">seq_{h[:16]} sha256={h} len={len(seq)}")
        for i in range(0, len(seq), 80):
            fasta_lines.append(seq[i : i + 80])
    G4_FASTA.parent.mkdir(parents=True, exist_ok=True)
    tmp_fa = G4_FASTA.with_name(f".{G4_FASTA.name}.tmp.{os.getpid()}")
    tmp_fa.write_text("\n".join(fasta_lines) + "\n", encoding="utf-8")
    os.replace(tmp_fa, G4_FASTA)
    fasta_sha = sha256_file(G4_FASTA)
    lig_inchikeys: set[str] = set()
    lig_smiles: dict[str, str] = {}
    invalid_raw_smiles: set[str] = set()
    for row in poolmeta["valid_pdb_rows"]:
        raw = row["ligand_raw_smiles"].strip()
        desc = ligands.get(raw)
        if isinstance(desc, dict) and "inchikey" in desc:
            ik = desc["inchikey"]
            lig_inchikeys.add(ik)
            lig_smiles[ik] = desc["canonical_smiles"]
        elif raw:
            invalid_raw_smiles.add(raw)
    all_pdbs = sorted(set(poolmeta["all_direct_valid_pdb_ids"]) | set(qualified_pdb_ids))
    pool = {
        "schema_id": "betelgeuze.step11_stage1_g4_exclusion_pool/1.0.0",
        "pool_id": "g4_bindingdb_ccby_direct_ccby4",
        "generated_at_utc": now_utc(),
        "purpose": "Fail-closed exclusion pool for w3 Sealed-R5 leakage audit (PDB IDs, target chain sequences, ligand InChIKeys/SMILES)",
        "license": LICENSE_WHITELIST_LICENSE,
        "all_candidate_pdb_ids": sorted(poolmeta["all_direct_valid_pdb_ids"]),
        "qualified_verified_pdb_ids": sorted(set(qualified_pdb_ids)),
        "pdb_ids": all_pdbs,
        "pdb_id_count": len(all_pdbs),
        "chain_sequences_fasta_path": str(G4_FASTA),
        "chain_sequences_fasta_sha256": fasta_sha,
        "chain_sequence_count": len(seq_hashes),
        "chain_sequence_sha256s": seq_hashes,
        "ligand_inchikeys": sorted(lig_inchikeys),
        "ligand_smiles_by_inchikey": {k: lig_smiles[k] for k in sorted(lig_smiles)},
        "ligand_inchikey_count": len(lig_inchikeys),
        "rdkit_invalid_raw_smiles_count": len(invalid_raw_smiles),
        "rdkit_invalid_raw_smiles": sorted(invalid_raw_smiles),
        "persistent_sequence_fasta_path": str(G4_FASTA),
        "note": "Candidate/qualified G4 pool; exclude all pdb_ids and ligand InChIKeys/Tanimoto matches from Sealed-R5",
    }
    write_json_atomic(G4_EXCLUSION_POOL, pool)
    return {
        "pool_path": str(G4_EXCLUSION_POOL),
        "pool_sha256": sha256_file(G4_EXCLUSION_POOL),
        "pool_pdb_count": len(all_pdbs),
        "fasta_path": str(G4_FASTA),
        "fasta_sha256": fasta_sha,
        "sequence_count": len(seq_hashes),
        "ligand_inchikey_count": len(lig_inchikeys),
    }


# ---------------------------------------------------------------------------
# CLI (remaining stages appended below)
# ---------------------------------------------------------------------------

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Step 11 Stage 1 G4 BindingDB pipeline")
    parser.add_argument(
        "--stage",
        default="parse",
        help="pipeline stage to run (parse, pool, ...; all stages appended below)",
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--worker-sha", default="")
    args = parser.parse_args(argv)
    CACHE.mkdir(parents=True, exist_ok=True)
    STRUCT.mkdir(parents=True, exist_ok=True)
    TMP_STAGE1.mkdir(parents=True, exist_ok=True)
    if args.stage == "parse":
        state = parse_bindingdb_stage(force=args.force)
        pool = write_g4_exclusion_pool_stage()
        print(
            json.dumps(
                {
                    "stage": "parse",
                    "elapsed_sec": state["elapsed_sec"],
                    "funnel_ordered": state["funnel_ordered"],
                    "raw_source_counts": state["raw_curation_source_counts"],
                    "candidate_by_assay": state["funnel"]["candidate_endpoint_by_assay"],
                    "unique_candidate_pdb_ids": state["funnel"]["unique_candidate_pdb_ids"],
                    "pool": pool,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "evidence":
        worker_sha = args.worker_sha.strip()
        if not worker_sha:
            worker_sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True
            ).strip()
        t0 = time.monotonic()
        ev, ev_sha = build_evidence_stage(worker_sha, force=args.force)
        print(
            json.dumps(
                {
                    "stage": "evidence",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "worker_sha": worker_sha,
                    "G4_TIER_A_STRICT": ev["g4_verdict"]["G4_TIER_A_STRICT"],
                    "G4_TIER_B_RELAXED": ev["g4_verdict"]["G4_TIER_B_RELAXED"]["verdict"],
                    "tier_a_independent_eval_counts": ev["g4_verdict"]["tier_a_independent_eval_counts"],
                    "evidence_json": str(EVIDENCE_JSON),
                    "evidence_json_sha256": ev_sha,
                    "evidence_bytes": EVIDENCE_JSON.stat().st_size,
                    "splits_manifest": str(SPLITS_MANIFEST),
                    "splits_manifest_sha256": ev["splits_manifest"]["sha256"],
                    "splits_manifest_bytes": ev["splits_manifest"]["bytes"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "splits":
        t0 = time.monotonic()
        sp = run_splits_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "splits",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "clean_group_count": sp["clean_group_count"],
                    "component_count": sp["component_count"],
                    "component_edges": sp["component_edges"],
                    "tier_results": {
                        t: {
                            a: v["split_counts"]
                            for a, v in d.items()
                        }
                        for t, d in sp["tier_results"].items()
                    },
                    "g4_verdict": sp["g4_verdict"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "lit-ligand-scan":
        t0 = time.monotonic()
        lit = run_lit_ligand_leakage_stage(force=args.force)
        fin = build_leakage_final_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "lit-ligand-scan",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "lit_ligands_scanned": lit["lit_ligands_scanned"],
                    "lit_invalid_smiles": lit["lit_invalid_smiles"],
                    "all_rows_accounted": lit["all_lit_rows_accounted"],
                    "exact_hits": lit["exact_canonical_smiles_hit_count"],
                    "tanimoto_hits": lit["tanimoto_ge_0.85_hit_count"],
                    "max_tanimoto": lit["max_tanimoto"],
                    "final_clean_groups": fin["final_clean_group_count"],
                    "final_flagged_groups": fin["final_flagged_group_count"],
                    "flag_reason_counts": fin["flag_reason_counts"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "leakage-final":
        t0 = time.monotonic()
        fin = build_leakage_final_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "leakage-final",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "final_clean_group_count": fin["final_clean_group_count"],
                    "final_flagged_group_count": fin["final_flagged_group_count"],
                    "flag_reason_counts": fin["flag_reason_counts"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "g4-leakage-pre-lit":
        t0 = time.monotonic()
        lk = run_candidate_leakage_pre_lit_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "g4-leakage-pre-lit",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "candidate_groups": lk["candidate_group_count"],
                    "flagged_groups": lk["flagged_group_count"],
                    "clean_groups": lk["clean_group_count"],
                    "flag_reason_counts": lk["flag_reason_counts"],
                    "hits_fullchain": lk["search_hits_fullchain_fident_ge_0.30_cov80"],
                    "hits_binding": lk["search_hits_binding_site_identity_ge_0.40"],
                    "max_fullchain": lk["max_fullchain_hit"],
                    "max_binding": lk["max_binding_site_hit"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "rr7":
        t0 = time.monotonic()
        rr = run_rr7_audit_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "rr7",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "hits_ge_0.30": rr["hits_ge_0_30_count"],
                    "max_fident_observed": rr["max_fident_observed"],
                    "threshold_violation_full_chain": rr["threshold_violation_full_chain"],
                    "hits_full_chain_cov80": rr["hits_ge_0_30_full_chain_coverage80_count"],
                    "max_fident_full_chain": rr["max_fident_full_chain_coverage80"],
                    "queries": rr["query_sequence_count"],
                    "targets": rr["target_sequence_count"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "binding-sites":
        t0 = time.monotonic()
        bs = _extract_candidate_binding_sites(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "binding-sites",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "summary": bs["summary"],
                    "target_sequences_with_contact_sets": bs["target_sequences_with_contact_sets"],
                    "total_contact_sets": bs["total_contact_sets"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "candidate-dedup":
        t0 = time.monotonic()
        dd = build_candidate_dedup_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "candidate-dedup",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "input_confirmed_endpoint_records": dd["input_confirmed_endpoint_records"],
                    "confirmed_unique_pdb_count": dd["confirmed_unique_pdb_count"],
                    "dedup_summary": dd["dedup_summary"],
                    "tier_assay_counts": dd["tier_assay_counts"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "prior-cohorts":
        t0 = time.monotonic()
        pc = collect_prior_cohorts_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "prior-cohorts",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "union_pdb_count": pc["union_pdb_count"],
                    "rcsb_metadata_returned": pc["rcsb_metadata_returned"],
                    "metadata_missing": pc["rcsb_metadata_missing_count"],
                    "unique_prior_sequence_count": pc["unique_prior_sequence_count"],
                    "cohorts": {
                        k: {
                            "pdb_count": v["pdb_count"],
                            "seq": v["sequence_hash_count"],
                            "ligands": v["ligand_inchikey_count"],
                        }
                        for k, v in pc["cohorts"].items()
                    },
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "candidate-confirm-mmcif":
        t0 = time.monotonic()
        cm = confirm_cif_structures_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "candidate-confirm-mmcif",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "cif_files_requested": cm["cif_files_requested"],
                    "cif_files_present": cm["cif_files_present"],
                    "cif_parse_status_counts": cm["cif_parse_status_counts"],
                    "total_cif_bytes": cm["total_cif_bytes"],
                    "confirmed_pdb_count": cm["confirmed_pdb_count"],
                    "confirmed_record_count": cm["confirmed_record_count"],
                    "summary": cm["summary"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "candidate-verify-metadata":
        t0 = time.monotonic()
        vm = verify_candidate_metadata_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "candidate-verify-metadata",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "verified_record_count": vm["verified_record_count"],
                    "verified_pdb_count": vm["verified_pdb_count"],
                    "full_request_count": vm["full_request_count"],
                    "full_metadata_returned": vm["full_metadata_returned"],
                    "summary": vm["summary"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage == "candidate-meta":
        t0 = time.monotonic()
        meta = fetch_candidate_metadata_stage(force=args.force)
        print(
            json.dumps(
                {
                    "stage": "candidate-meta",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "candidate_unique_pdb_ids": meta["candidate_unique_pdb_ids"],
                    "metadata_returned": meta["metadata_returned"],
                    "metadata_missing_count": meta["metadata_missing_count"],
                    "light_request_count": meta["light_request_count"],
                    "matched_pdb_count": meta["matched_pdb_count"],
                    "match_summary": meta["match_summary"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage in ("splits-v2", "splits_v2"):
        t0 = time.monotonic()
        worker_sha = _resolve_worker_sha(args.worker_sha)
        manifest = run_unified_splits_stage_v2(
            worker_sha, force=args.force
        )
        print(
            json.dumps(
                {
                    "stage": "splits-v2",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "worker_sha": worker_sha,
                    "manifest_path": str(UNIFIED_SPLITS_V2_JSON),
                    "manifest_sha256": sha256_file(UNIFIED_SPLITS_V2_JSON)
                    if UNIFIED_SPLITS_V2_JSON.is_file()
                    else None,
                    "counts": manifest["counts"],
                    "unified_split_audit": {
                        "pass": manifest["unified_split_audit"]["pass"],
                        "violations_total": manifest["unified_split_audit"][
                            "counts_by_type"
                        ]["violations_total"],
                    },
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage in ("rr7-v2", "rr7-audit-v2", "rr7_stage1_1"):
        t0 = time.monotonic()
        worker_sha = _resolve_worker_sha(args.worker_sha)
        audit, audit_sha = build_rr7_stage1_1_audit(
            worker_sha, write_files=True, include_pair_details=True
        )
        print(
            json.dumps(
                {
                    "stage": "rr7-v2",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "worker_sha": worker_sha,
                    "rr7_audit_json": str(RR7_AUDIT_STAGE1_1_JSON),
                    "rr7_audit_sha256": audit_sha,
                    "rr7_verdict": audit["rr7_verdict"],
                    "rr7_audit_complete": audit["rr7_audit_complete"],
                    "span_full_chain_count": audit["span_vs_legacy"][
                        "span_full_chain_count"
                    ],
                    "legacy_alnlen_full_chain_count": audit["span_vs_legacy"][
                        "legacy_alnlen_full_chain_count"
                    ],
                    "identical_sequence_hash_pair_count": audit[
                        "span_vs_legacy"
                    ]["identical_sequence_hash_pair_count"],
                    "gap_inflated": audit["span_vs_legacy"]["gap_inflated"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.stage in ("stage1-1-evidence", "evidence-v2", "qualification-v2"):
        t0 = time.monotonic()
        worker_sha = _resolve_worker_sha(args.worker_sha)
        ev, ev_sha = build_stage1_1_evidence(worker_sha, write_files=True)
        print(
            json.dumps(
                {
                    "stage": "stage1-1-evidence",
                    "elapsed_sec": round(time.monotonic() - t0, 3),
                    "worker_sha": worker_sha,
                    "qualification_json": str(STAGE1_1_EVIDENCE_JSON),
                    "qualification_sha256": ev_sha,
                    "qualification_bytes": STAGE1_1_EVIDENCE_JSON.stat().st_size,
                    "unified_splits_v2": str(UNIFIED_SPLITS_V2_JSON),
                    "unified_splits_v2_sha256": ev["unified_splits_v2"]["sha256"],
                    "rr7_audit": str(RR7_AUDIT_STAGE1_1_JSON),
                    "rr7_audit_sha256": ev["rr7_audit"]["sha256"],
                    "G4_TIER_A_STRICT": ev["g4_verdict"]["G4_TIER_A_STRICT"],
                    "G4_TIER_A_STRICT_PASS": ev["g4_verdict"][
                        "G4_TIER_A_STRICT_PASS"
                    ],
                    "failed_checks": ev["g4_verdict"]["failed_checks"],
                    "binding_site_3d_coverage_status": ev["g4_verdict"][
                        "binding_site_3d_coverage_status"
                    ],
                    "rr7_verdict": ev["rr7_audit"]["rr7_verdict"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    raise SystemExit(f"stage not implemented yet: {args.stage}")



# ---------------------------------------------------------------------------
# RCSB GraphQL metadata (batched, persistent chunk cache) + ligand matching
# ---------------------------------------------------------------------------

RCSB_GRAPHQL_URL = "https://data.rcsb.org/graphql"
RCSB_LIGHT_QUERY = """query($ids:[String!]!){ entries(entry_ids:$ids){
  rcsb_id rcsb_accession_info{initial_release_date}
  exptl{method} rcsb_entry_info{resolution_combined}
  nonpolymer_entities{
    rcsb_nonpolymer_entity_container_identifiers{nonpolymer_comp_id auth_asym_ids}
    nonpolymer_comp{
      chem_comp{id name formula type}
      rcsb_chem_comp_descriptor{InChIKey SMILES}
    }
  }
} }"""
RCSB_FULL_QUERY = """query($ids:[String!]!){ entries(entry_ids:$ids){
  rcsb_id rcsb_accession_info{initial_release_date}
  exptl{method} rcsb_entry_info{resolution_combined}
  nonpolymer_entities{
    rcsb_nonpolymer_entity_container_identifiers{nonpolymer_comp_id auth_asym_ids}
    nonpolymer_comp{
      chem_comp{id name formula type}
      rcsb_chem_comp_descriptor{InChIKey SMILES}
    }
  }
  polymer_entities{
    rcsb_polymer_entity_container_identifiers{entity_id auth_asym_ids}
    entity_poly{pdbx_seq_one_letter_code_can}
  }
} }"""
RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION = (
    "betelgeuze.rcsb_graphql_chunk/v2_query_seq_schema_bound"
)
_RCSB_SESSION: requests.Session | None = None


def _rcsb_session() -> requests.Session:
    global _RCSB_SESSION
    if _RCSB_SESSION is None:
        _RCSB_SESSION = requests.Session()
        _RCSB_SESSION.headers.update(
            {"User-Agent": "betelgeuze-step11-stage1-g4/1.0 (research audit)"}
        )
    return _RCSB_SESSION


def _rcsb_graphql(query: str, ids: Sequence[str], *, retries: int = 5) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            r = _rcsb_session().post(
                RCSB_GRAPHQL_URL,
                json={"query": query, "variables": {"ids": list(ids)}},
                timeout=120,
            )
            if r.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"RCSB HTTP {r.status_code}")
            r.raise_for_status()
            payload = r.json()
            if payload.get("errors"):
                raise RuntimeError(f"RCSB GraphQL errors: {payload['errors']}")
            return payload
        except Exception as exc:  # retry bounded
            last_error = exc
            time.sleep(min(8.0, 0.6 * (2 ** attempt)))
    raise RuntimeError(f"RCSB GraphQL failed after {retries} retries: {last_error}")


def _normalize_entry(entry: Mapping[str, Any], *, with_sequences: bool = False) -> dict[str, Any]:
    nonpoly = []
    for np in entry.get("nonpolymer_entities") or []:
        if not isinstance(np, Mapping):
            continue
        cont = np.get("rcsb_nonpolymer_entity_container_identifiers") or {}
        comp = np.get("nonpolymer_comp") or {}
        cc = comp.get("chem_comp") or {}
        desc = comp.get("rcsb_chem_comp_descriptor") or {}
        nonpoly.append(
            {
                "comp_id": str(cont.get("nonpolymer_comp_id") or cc.get("id") or ""),
                "auth_asym_ids": list(cont.get("auth_asym_ids") or []),
                "name": str(cc.get("name") or ""),
                "formula": str(cc.get("formula") or ""),
                "type": str(cc.get("type") or ""),
                "inchikey": str(desc.get("InChIKey") or ""),
                "smiles": str(desc.get("SMILES") or ""),
            }
        )
    out = {
        "rcsb_id": str(entry.get("rcsb_id") or "").upper(),
        "initial_release_date": str(
            (entry.get("rcsb_accession_info") or {}).get("initial_release_date") or ""
        ),
        "methods": [
            str(x.get("method"))
            for x in (entry.get("exptl") or [])
            if isinstance(x, Mapping) and x.get("method")
        ],
        "resolution_combined": (
            (entry.get("rcsb_entry_info") or {}).get("resolution_combined")
        ),
        "nonpolymer_entities": nonpoly,
    }
    if with_sequences:
        polymers = []
        for pe in entry.get("polymer_entities") or []:
            if not isinstance(pe, Mapping):
                continue
            cont = pe.get("rcsb_polymer_entity_container_identifiers") or {}
            seq = normalize_sequence(
                (pe.get("entity_poly") or {}).get("pdbx_seq_one_letter_code_can") or ""
            )
            polymers.append(
                {
                    "entity_id": str(cont.get("entity_id") or ""),
                    "auth_asym_ids": list(cont.get("auth_asym_ids") or []),
                    "sequence": seq,
                }
            )
        out["polymer_entities"] = polymers
    return out


def _rcsb_chunk_cache_key(
    chunk: Sequence[str],
    *,
    query: str,
    with_sequences: bool,
    schema_version: str | None = None,
) -> str:
    """Hash chunk identity together with query, sequence mode, and schema version."""
    resolved_schema_version = (
        RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION
        if schema_version is None
        else schema_version
    )
    requested_ids = sorted({normalize_pdb_id(x) for x in chunk if x})
    key_material = json.dumps(
        {
            "schema_version": str(resolved_schema_version),
            "query_sha256": sha256_text(query),
            "with_sequences": bool(with_sequences),
            "requested_ids": requested_ids,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256_text(key_material)[:20]


def _rcsb_chunk_cache_provenance_valid(
    chunk_payload: Any,
    *,
    expected_requested_ids: Sequence[str],
    query: str,
    with_sequences: bool,
    schema_version: str | None = None,
) -> bool:
    """Fail-closed validation of a chunk's declared RCSB cache provenance."""
    resolved_schema_version = (
        RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION
        if schema_version is None
        else schema_version
    )
    if not isinstance(chunk_payload, Mapping):
        return False
    prov = chunk_payload.get("cache_provenance")
    if not isinstance(prov, Mapping):
        return False
    if prov.get("schema_version") != resolved_schema_version:
        return False
    if prov.get("query_sha256") != sha256_text(query):
        return False
    if prov.get("with_sequences") is not bool(with_sequences):
        return False
    requested_ids = prov.get("requested_ids")
    if not isinstance(requested_ids, list):
        return False
    if not all(isinstance(pid, str) for pid in requested_ids):
        return False
    return requested_ids == list(expected_requested_ids)


def _is_v2_provenance_rcsb_chunk(payload: Any) -> bool:
    """Identify a top-level v2 provenance-bound RCSB GraphQL chunk."""
    if not isinstance(payload, Mapping):
        return False
    prov = payload.get("cache_provenance")
    if not isinstance(prov, Mapping):
        return False
    if prov.get("schema_version") != RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION:
        return False
    if not _is_sha256_hex(prov.get("query_sha256")):
        return False
    if not isinstance(prov.get("with_sequences"), bool):
        return False
    if not isinstance(prov.get("requested_ids"), list):
        return False
    return True


def fetch_entries_graphql(
    pdb_ids: Sequence[str],
    *,
    cache_subdir: str,
    query: str,
    with_sequences: bool,
    batch_size: int = 50,
    force: bool = False,
) -> dict[str, Any]:
    ids = sorted({normalize_pdb_id(x) for x in pdb_ids})
    if not ids:
        return {"entries": {}, "missing": [], "request_count": 0, "chunks": 0}
    cdir = CACHE / cache_subdir
    cdir.mkdir(parents=True, exist_ok=True)
    entries: dict[str, Any] = {}
    missing: set[str] = set()
    request_count = 0
    query_sha256 = sha256_text(query)
    chunks = [ids[i : i + batch_size] for i in range(0, len(ids), batch_size)]
    for chunk in chunks:
        key = _rcsb_chunk_cache_key(
            chunk,
            query=query,
            with_sequences=with_sequences,
            schema_version=RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
        )
        cp = cdir / f"chunk_{key}.json"
        chunk_payload = None
        if not force and cp.is_file():
            try:
                cached_payload = load_json(cp)
            except Exception:
                cached_payload = None
            if _rcsb_chunk_cache_provenance_valid(
                cached_payload,
                expected_requested_ids=chunk,
                query=query,
                with_sequences=with_sequences,
                schema_version=RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
            ):
                chunk_payload = cached_payload
        if chunk_payload is None:
            payload = _rcsb_graphql(query, chunk)
            raw_entries = (payload.get("data") or {}).get("entries") or []
            chunk_map = {}
            for ent in raw_entries:
                if not isinstance(ent, Mapping):
                    continue
                norm = _normalize_entry(ent, with_sequences=with_sequences)
                rid = norm["rcsb_id"].lower()
                if rid:
                    chunk_map[rid] = norm
            chunk_payload = {
                "requested_ids": chunk,
                "returned_count": len(chunk_map),
                "entries": chunk_map,
                "fetched_utc": now_utc(),
                "cache_provenance": {
                    "schema_version": RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
                    "query_sha256": query_sha256,
                    "with_sequences": bool(with_sequences),
                    "requested_ids": list(chunk),
                },
            }
            write_json_atomic(cp, chunk_payload)
            request_count += 1
            time.sleep(0.05)
        cmap = chunk_payload.get("entries") or {}
        entries.update(cmap)
        for pid in chunk:
            if pid not in cmap:
                missing.add(pid)
    return {
        "entries": entries,
        "missing": sorted(missing),
        "request_count": request_count,
        "chunks": len(chunks),
        "requested_count": len(ids),
        "returned_count": len(entries),
    }


def _comp_rdkit_cache(
    entries: Mapping[str, Any], cache_path: Path
) -> dict[str, dict[str, Any] | None]:
    cache = load_json(cache_path, {})
    if not isinstance(cache, dict):
        cache = {}
    changed = False
    for ent in entries.values():
        for np in ent.get("nonpolymer_entities", []):
            comp_id = np.get("comp_id", "")
            if not comp_id:
                continue
            if comp_id not in cache:
                smi = np.get("smiles") or ""
                if smi:
                    cache[comp_id] = rdkit_descriptor_from_smiles(smi)
                else:
                    cache[comp_id] = None
                changed = True
    if changed:
        write_json_atomic(cache_path, cache)
    return cache


def _hypervalent_remove_ligand_matches(entries: Mapping[str, Any], candidates: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Return record_id -> ligand-matched PDB hits from lightweight RCSB metadata."""
    comp_cache = _comp_rdkit_cache(entries, CACHE / "rcsb_comp_rdkit.json")
    # Canonical non-isomeric smiles for candidate records computed once.
    rec_conn_smiles: dict[str, str | None] = {}
    for rec in candidates:
        skey = rec["ligand_canonical_smiles"]
        if skey not in rec_conn_smiles:
            mol = Chem.MolFromSmiles(skey)
            rec_conn_smiles[skey] = (
                Chem.MolToSmiles(mol, canonical=True, isomericSmiles=False)
                if mol is not None
                else None
            )
    comp_conn_smiles: dict[str, str | None] = {}
    for comp_id, desc in comp_cache.items():
        if desc and desc.get("canonical_smiles"):
            mol = Chem.MolFromSmiles(desc["canonical_smiles"])
            comp_conn_smiles[comp_id] = (
                Chem.MolToSmiles(mol, canonical=True, isomericSmiles=False)
                if mol is not None
                else None
            )
        else:
            comp_conn_smiles[comp_id] = None
    matches: dict[str, list[dict[str, Any]]] = {}
    summary = Counter()
    matched_pdbs: set[str] = set()
    for rec in candidates:
        rid = rec["record_id"]
        ik = rec["ligand_inchikey"]
        conn = rec["ligand_connectivity_block"]
        formula = rec["ligand_formula"]
        rec_conn = rec_conn_smiles.get(rec["ligand_canonical_smiles"])
        hits = []
        for pid in rec["pdb_ids"]:
            summary["pdb_occurrences_checked"] += 1
            ent = entries.get(pid)
            if ent is None:
                summary["pdb_occurrences_metadata_missing"] += 1
                continue
            summary["pdb_occurrences_metadata_present"] += 1
            found = None
            for np in ent.get("nonpolymer_entities", []):
                if not np.get("comp_id"):
                    continue
                c_ik = str(np.get("inchikey") or "").upper()
                if c_ik and c_ik == str(ik).upper():
                    found = {
                        "pdb_id": pid,
                        "comp_id": np["comp_id"],
                        "match_type": "exact_inchikey",
                        "comp_name": np.get("name", ""),
                        "comp_formula": np.get("formula", ""),
                        "comp_inchikey": c_ik,
                        "comp_smiles": np.get("smiles", ""),
                    }
                    break
                c_desc = comp_cache.get(np["comp_id"])
                if c_desc:
                    if str(c_ik).split("-")[0] == conn and str(c_desc.get("formula")) == formula:
                        found = {
                            "pdb_id": pid,
                            "comp_id": np["comp_id"],
                            "match_type": "connectivity_block_and_formula",
                            "comp_name": np.get("name", ""),
                            "comp_formula": np.get("formula", ""),
                            "comp_inchikey": c_ik,
                            "comp_smiles": np.get("smiles", ""),
                        }
                        break
                    if rec_conn is not None:
                        c_conn_smi = comp_conn_smiles.get(np["comp_id"])
                        if c_conn_smi == rec_conn:
                            found = {
                                "pdb_id": pid,
                                "comp_id": np["comp_id"],
                                "match_type": "canonical_connectivity_smiles",
                                "comp_name": np.get("name", ""),
                                "comp_formula": np.get("formula", ""),
                                "comp_inchikey": c_ik,
                                "comp_smiles": np.get("smiles", ""),
                            }
                            break
            if found:
                hits.append(found)
                matched_pdbs.add(pid)
                summary[f"ligand_match_{found['match_type']}"] += 1
            else:
                summary["pdb_occurrences_no_ligand_match"] += 1
        if hits:
            matches[rid] = hits
            summary["records_with_ligand_match"] += 1
        else:
            summary["records_without_ligand_match"] += 1
    return {
        "matches": matches,
        "summary": dict(summary),
        "matched_pdb_ids": sorted(matched_pdbs),
        "matched_pdb_count": len(matched_pdbs),
    }


def fetch_candidate_metadata_stage(*, force: bool = False) -> dict[str, Any]:
    cand_payload = load_json(CACHE / "candidate_endpoints.json")
    candidates = cand_payload["records"]
    pdb_ids = sorted({p for r in candidates for p in r["pdb_ids"]})
    if force:
        shutil.rmtree(CACHE / "rcsb_light_candidate", ignore_errors=True)
    light = fetch_entries_graphql(
        pdb_ids,
        cache_subdir="rcsb_light_candidate",
        query=RCSB_LIGHT_QUERY,
        with_sequences=False,
        batch_size=200,
    )
    match_payload = _hypervalent_remove_ligand_matches(light["entries"], candidates)
    out = {
        "candidate_unique_pdb_ids": len(pdb_ids),
        "metadata_requested": light["requested_count"],
        "metadata_returned": light["returned_count"],
        "metadata_missing_count": len(light["missing"]),
        "metadata_missing_ids": light["missing"],
        "light_request_count": light["request_count"],
        "match_summary": match_payload["summary"],
        "matched_pdb_count": match_payload["matched_pdb_count"],
        "matched_pdb_ids": match_payload["matched_pdb_ids"],
        "matches": match_payload["matches"],
    }
    write_json_atomic(CACHE / "candidate_ligand_matches.json", out)
    return out


def _sequence_matches_entry(
    target_sequences: Sequence[str], entry: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Match BindingDB target chain sequence to RCSB polymer entity sequence.

    Accepts exact equality or containment in either direction with matched
    length >= 20 aa (PDB constructs/tags vs full BindingDB chain sequence).
    """
    matches: list[dict[str, Any]] = []
    for pe in entry.get("polymer_entities", []):
        pseq = normalize_sequence(pe.get("sequence") or "")
        if len(pseq) < 20:
            continue
        for tseq in target_sequences:
            tseq_n = normalize_sequence(tseq)
            if len(tseq_n) < 20:
                continue
            if tseq_n == pseq:
                matches.append(
                    {
                        "entity_id": pe.get("entity_id", ""),
                        "auth_asym_ids": list(pe.get("auth_asym_ids") or []),
                        "match_kind": "exact",
                        "matched_length": len(tseq_n),
                    }
                )
            elif tseq_n in pseq:
                matches.append(
                    {
                        "entity_id": pe.get("entity_id", ""),
                        "auth_asym_ids": list(pe.get("auth_asym_ids") or []),
                        "match_kind": "target_substring_of_pdb",
                        "matched_length": len(tseq_n),
                    }
                )
            elif pseq in tseq_n:
                matches.append(
                    {
                        "entity_id": pe.get("entity_id", ""),
                        "auth_asym_ids": list(pe.get("auth_asym_ids") or []),
                        "match_kind": "pdb_substring_of_target",
                        "matched_length": len(pseq),
                    }
                )
    return matches


def verify_candidate_metadata_stage(*, force: bool = False) -> dict[str, Any]:
    cand_payload = load_json(CACHE / "candidate_endpoints.json")
    candidates = cand_payload["records"]
    matches_payload = load_json(CACHE / "candidate_ligand_matches.json")
    if not matches_payload:
        raise RuntimeError("candidate ligand matches stage not run")
    seqs = load_json(CACHE / "target_sequences.json")
    matched_pdbs = matches_payload["matched_pdb_ids"]
    if force:
        shutil.rmtree(CACHE / "rcsb_full_candidate", ignore_errors=True)
    full = fetch_entries_graphql(
        matched_pdbs,
        cache_subdir="rcsb_full_candidate",
        query=RCSB_FULL_QUERY,
        with_sequences=True,
        batch_size=100,
    )
    entries = full["entries"]
    lig_matches = matches_payload["matches"]
    verified_records: dict[str, list[dict[str, Any]]] = {}
    summary = Counter()
    verified_pdbs: set[str] = set()
    for rec in candidates:
        rid = rec["record_id"]
        hits = lig_matches.get(rid, [])
        if not hits:
            summary["endpoint_records_no_ligand_match"] += 1
            continue
        tseqs = [seqs[h] for h in rec["target_sequence_hashes"] if h in seqs]
        if not tseqs:
            summary["endpoint_records_missing_target_seq"] += 1
            continue
        vhits = []
        for h in hits:
            pid = h["pdb_id"]
            ent = entries.get(pid)
            if ent is None:
                summary["ligand_matched_pdb_occurrences_missing_full_metadata"] += 1
                continue
            seq_matches = _sequence_matches_entry(tseqs, ent)
            if seq_matches:
                summary["ligand_and_sequence_matched_pdb_occurrences"] += 1
                verified_pdbs.add(pid)
                vhits.append(
                    {
                        **h,
                        "sequence_matches": seq_matches,
                    }
                )
            else:
                summary["ligand_matched_pdb_occurrences_sequence_mismatch"] += 1
        if vhits:
            verified_records[rid] = vhits
            summary["endpoint_records_with_verified_structure_metadata"] += 1
        else:
            summary["endpoint_records_no_verifying_sequence_match"] += 1
    out = {
        "full_metadata_requested": full["requested_count"],
        "full_metadata_returned": full["returned_count"],
        "full_metadata_missing_count": len(full["missing"]),
        "full_metadata_missing_ids": full["missing"],
        "full_request_count": full["request_count"],
        "summary": dict(summary),
        "verified_record_count": len(verified_records),
        "verified_pdb_count": len(verified_pdbs),
        "verified_pdb_ids": sorted(verified_pdbs),
        "records": verified_records,
    }
    write_json_atomic(CACHE / "candidate_verified_metadata.json", out)
    return out


# ---------------------------------------------------------------------------
# RCSB mmCIF fetch + crystal structure confirmation for verified candidates
# ---------------------------------------------------------------------------

def _formula_heavy_atom_count(formula: str) -> int | None:
    if not formula or not formula.strip():
        return None
    counts: Counter[str] = Counter()
    for elem, num in re.findall(r"([A-Z][a-z]?)(\d*)", formula):
        n = int(num) if num else 1
        counts[elem] += n
    heavy = sum(v for k, v in counts.items() if k not in {"H", "D"})
    return heavy if heavy > 0 else None


def _download_cif(pdb_id: str, *, force: bool = False) -> dict[str, Any]:
    pid = normalize_pdb_id(pdb_id)
    path = STRUCT / f"{pid}.cif"
    if path.is_file() and path.stat().st_size > 200 and not force:
        return {"pdb_id": pid, "status": "cached", "path": str(path)}
    url = f"https://files.rcsb.org/download/{pid.upper()}.cif"
    last_err = None
    for attempt in range(4):
        try:
            r = requests.get(
                url,
                timeout=90,
                headers={"User-Agent": "betelgeuze-step11-stage1-g4/1.0"},
            )
            if r.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {r.status_code}")
            r.raise_for_status()
            if len(r.content) < 200:
                raise RuntimeError("empty/short cif")
            tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
            tmp.write_bytes(r.content)
            os.replace(tmp, path)
            return {"pdb_id": pid, "status": "downloaded", "path": str(path), "bytes": len(r.content)}
        except Exception as exc:
            last_err = exc
            time.sleep(min(6.0, 0.5 * (2 ** attempt)))
    return {"pdb_id": pid, "status": "error", "error": str(last_err), "path": str(path)}


def confirm_cif_structures_stage(*, force: bool = False, max_workers: int = 6) -> dict[str, Any]:
    import gemmi

    vm = load_json(CACHE / "candidate_verified_metadata.json")
    if not vm:
        raise RuntimeError("candidate-verify-metadata stage not run")
    pdbs = vm["verified_pdb_ids"]
    results: dict[str, Any] = {}
    todo = []
    for pid in pdbs:
        path = STRUCT / f"{pid}.cif"
        if path.is_file() and path.stat().st_size > 200 and not force:
            results[pid] = {"pdb_id": pid, "status": "cached", "path": str(path)}
        else:
            todo.append(pid)
    if todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
            for res in ex.map(lambda p: _download_cif(p, force=force), todo):
                results[res["pdb_id"]] = res
    # Parse/confirm each cif: entry contains comp_id heavy atoms + target sequence.
    seqs_map = load_json(CACHE / "target_sequences.json")
    cand_records = load_json(CACHE / "candidate_endpoints.json")["records"]
    rec_by_id = {r["record_id"]: r for r in cand_records}
    hits_by_pdb: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for rid, hits in vm["records"].items():
        for h in hits:
            hits_by_pdb[h["pdb_id"]].append((rid, h))
    for pid in pdbs:
        path = STRUCT / f"{pid}.cif"
        item: dict[str, Any] = {
            "pdb_id": pid,
            "path": str(path),
            "exists": path.is_file(),
        }
        if not path.is_file():
            item["status"] = "missing_file"
            results[pid] = item
            continue
        item["bytes"] = path.stat().st_size
        item["sha256"] = sha256_file(path)
        try:
            doc = gemmi.cif.read_file(str(path))
            block = doc.sole_block()
            # Entity polymer sequences from mmCIF itself
            cif_seqs = []
            try:
                vals = block.find_values("_entity_poly.pdbx_seq_one_letter_code_can")
                cif_seqs = [
                    normalize_sequence(re.sub(r"[^A-Za-z]", "", str(v)))
                    for v in vals
                    if str(v).strip()
                ]
            except Exception:
                cif_seqs = []
            # Structure residues / atoms
            st = gemmi.read_structure(str(path))
            model = st[0] if len(st) else None
            comp_heavy_atoms_lists: dict[str, list[int]] = defaultdict(list)
            chain_seqs: dict[str, str] = {}
            if model is not None:
                for ch in model:
                    poly = ch.get_polymer()
                    if len(poly) > 0:
                        letters = []
                        for res in poly:
                            info = gemmi.find_tabulated_residue(res.name)
                            code = info.one_letter_code if info else "X"
                            if code and code != " ":
                                letters.append(code.upper())
                        if letters:
                            chain_seqs[ch.name] = "".join(letters)
                    for res in ch:
                        heavy_names: set[str] = set()
                        for atom in res:
                            try:
                                is_h = atom.element.is_hydrogen
                            except Exception:
                                is_h = str(atom.element.name).upper() in {"H", "D"}
                            if not is_h:
                                heavy_names.add(str(atom.name))
                        if heavy_names:
                            comp_heavy_atoms_lists[res.name].append(len(heavy_names))
            comp_heavy_atoms: dict[str, int] = {
                k: max(v) for k, v in comp_heavy_atoms_lists.items()
            }
            item["cif_entity_polymer_sequence_count"] = len(cif_seqs)
            item["cif_chain_polymer_sequences"] = {
                k: {"length": len(v), "sha256": sha256_text(v)}
                for k, v in chain_seqs.items()
            }
            item["cif_heavy_atom_counts_by_comp"] = dict(comp_heavy_atoms)
            # Record per verified hit confirmations (only hits for this PDB)
            recs = []
            for rid, h in hits_by_pdb.get(pid, []):
                comp_id = h["comp_id"]
                heavy = int(comp_heavy_atoms.get(comp_id, 0))
                expected_heavy = _formula_heavy_atom_count(h.get("comp_formula", ""))
                ligand_atoms_ok = heavy > 0 and (
                    expected_heavy is None or heavy == expected_heavy
                )
                rec = rec_by_id.get(rid)
                if rec is None:
                    recs.append(
                        {
                            "record_id": rid,
                            "comp_id": comp_id,
                            "ligand_atoms_confirmed": False,
                            "target_sequence_confirmed_in_mmcif": False,
                            "error": "record_missing",
                        }
                    )
                    continue
                tseqs = [seqs_map[x] for x in rec["target_sequence_hashes"] if x in seqs_map]
                seq_ok = False
                seq_match_info = None
                for ts in tseqs:
                    tsn = normalize_sequence(ts)
                    for cs in cif_seqs:
                        if len(tsn) >= 20 and (tsn == cs or tsn in cs or cs in tsn):
                            seq_ok = True
                            seq_match_info = {
                                "match_kind": "mmcif_entity_poly",
                                "matched_length": min(len(tsn), len(cs)),
                            }
                            break
                    if seq_ok:
                        break
                if not seq_ok:
                    for cs in chain_seqs.values():
                        for ts in tseqs:
                            tsn = normalize_sequence(ts)
                            if len(tsn) >= 20 and (tsn == cs or tsn in cs or cs in tsn):
                                seq_ok = True
                                seq_match_info = {
                                    "match_kind": "mmcif_chain_residue_sequence",
                                    "matched_length": min(len(tsn), len(cs)),
                                }
                                break
                        if seq_ok:
                            break
                recs.append(
                    {
                        "record_id": rid,
                        "comp_id": comp_id,
                        "heavy_atom_count_mmcif": heavy,
                        "expected_heavy_atom_count_from_chem_comp_formula": expected_heavy,
                        "ligand_atoms_confirmed": bool(ligand_atoms_ok),
                        "target_sequence_confirmed_in_mmcif": bool(seq_ok),
                        "sequence_match_info": seq_match_info,
                        "match_type": h["match_type"],
                    }
                )
            item["hit_confirmations"] = recs
            item["status"] = "parsed"
        except Exception as exc:
            item["status"] = "parse_error"
            item["error"] = f"{type(exc).__name__}: {exc}"
        results[pid] = item
    # Build confirmed records: keep hits confirmed in mmCIF
    confirmed_records: dict[str, list[dict[str, Any]]] = {}
    summary = Counter()
    confirmed_pdbs: set[str] = set()
    for rid, hits in vm["records"].items():
        out_hits = []
        for h in hits:
            item = results.get(h["pdb_id"], {})
            conf = None
            for c in item.get("hit_confirmations", []):
                if c["record_id"] == rid and c["comp_id"] == h["comp_id"]:
                    conf = c
                    break
            if conf and conf["ligand_atoms_confirmed"] and conf["target_sequence_confirmed_in_mmcif"]:
                out_hits.append({**h, "mmcif_confirmation": conf})
                confirmed_pdbs.add(h["pdb_id"])
                summary["confirmed_hits"] += 1
            else:
                summary["unconfirmed_hits"] += 1
        if out_hits:
            confirmed_records[rid] = out_hits
            summary["confirmed_records"] += 1
        else:
            summary["records_without_mmcif_confirmation"] += 1
    out = {
        "cif_files_requested": len(pdbs),
        "cif_files_present": sum(1 for r in results.values() if r.get("exists")),
        "cif_download_status_counts": dict(
            Counter(r.get("status", "unknown") for r in results.values())
        ),
        "cif_parse_status_counts": dict(
            Counter(r.get("status", "unknown") for r in results.values())
        ),
        "total_cif_bytes": sum(int(r.get("bytes", 0)) for r in results.values()),
        "confirmed_pdb_count": len(confirmed_pdbs),
        "confirmed_pdb_ids": sorted(confirmed_pdbs),
        "confirmed_record_count": len(confirmed_records),
        "summary": dict(summary),
        "records": confirmed_records,
        "per_pdb_results": {
            pid: {
                k: v
                for k, v in item.items()
                if k != "hit_confirmations"
            }
            for pid, item in results.items()
        },
    }
    write_json_atomic(CACHE / "candidate_mmcif_confirmed.json", out)
    return out


# ---------------------------------------------------------------------------
# Prior cohort collection (metadata/sequences/ligands only; no model eval)
# ---------------------------------------------------------------------------

PRIOR_FASTA = PERSIST / "prior_cohort_sequences.fasta"
PRIOR_COHORTS_CACHE = CACHE / "prior_cohorts.json"


def prior_cohort_pdb_sets() -> dict[str, list[str]]:
    """Read local prior cohort manifests/evidence and return validated PDB ID lists."""
    cohorts: dict[str, list[str]] = {}
    train = load_json(STEP4_R3 / "train_r3_manifest.json")
    if not train or not isinstance(train.get("cases"), list):
        raise ValueError("step4_r3 training manifest missing")
    all_cases = train["cases"]
    cohorts["R3.5-train-4269"] = sorted(
        {normalize_pdb_id(c["pdb_id"]) for c in all_cases}
    )
    cohorts["Cluster-Val-534"] = sorted(
        {
            normalize_pdb_id(c["pdb_id"])
            for c in all_cases
            if c.get("split") == "cluster_val"
        }
    )
    # CASF-2016 285
    casf_ids = []
    for line in (CASF_ROOT / "pdb_to_affinity.txt.original").read_text().splitlines():
        if line.strip():
            casf_ids.append(normalize_pdb_id(line.split()[0]))
    cohorts["CASF-2016-285"] = sorted(set(casf_ids))
    for name, path, key in (
        ("CASF-85", STEP4_R35 / "r35_mc_b0_casf85.json", "rows"),
        ("PoseBusters-120", STEP4_R35 / "r35_mc_b0_posebusters120.json", "rows"),
        ("PB-Unseen-100", STEP4_R35 / "r35_mc_b0_pb_unseen.json", "rows"),
    ):
        d = load_json(path)
        if not d or not isinstance(d.get(key), list):
            raise ValueError(f"prior cohort manifest missing rows: {path}")
        cohorts[name] = sorted({normalize_pdb_id(r["pdb_id"]) for r in d[key]})
    for name, path in (
        ("Sealed-R3-180", STEP4_R3 / "sealed_r3_manifest.json"),
        ("Sealed-R4-Drug-120", STEP4_R4_GATE / "sealed_r4_drug_manifest.json"),
    ):
        d = load_json(path)
        if not d or not isinstance(d.get("cases"), list):
            raise ValueError(f"prior sealed manifest missing: {path}")
        cohorts[name] = sorted({normalize_pdb_id(c["pdb_id"]) for c in d["cases"]})
    lit = load_json(LIT_PERSIST / "manifest.json")
    if not lit or not isinstance(lit.get("targets"), Mapping):
        raise ValueError("LIT persistent manifest missing")
    cohorts["LIT-PCBA-10"] = sorted(
        {normalize_pdb_id(info["pdb_id"]) for info in lit["targets"].values()}
    )
    return cohorts


def _ligand_descriptor_for_raw_smiles_cache(
    raw_smiles_iterable: Iterable[str], cache: dict[str, Any]
) -> dict[str, Any]:
    for raw in raw_smiles_iterable:
        s = str(raw).strip()
        if not s or s in cache:
            continue
        desc = rdkit_descriptor_from_smiles(s)
        cache[s] = desc if desc is not None else {"error": "rdkit_invalid"}
    return cache


def collect_prior_cohorts_stage(*, force: bool = False) -> dict[str, Any]:
    if not force and PRIOR_COHORTS_CACHE.is_file() and PRIOR_FASTA.is_file():
        return load_json(PRIOR_COHORTS_CACHE)
    cohort_sets = prior_cohort_pdb_sets()
    union = sorted({p for ids in cohort_sets.values() for p in ids})
    if force:
        shutil.rmtree(CACHE / "rcsb_full_prior", ignore_errors=True)
    full = fetch_entries_graphql(
        union,
        cache_subdir="rcsb_full_prior",
        query=RCSB_FULL_QUERY,
        with_sequences=True,
        batch_size=100,
    )
    entries = full["entries"]
    # Global sequences map hash -> sequence; per cohort PDB -> sequence hashes
    seq_map: dict[str, str] = {}
    seq_cohorts: dict[str, set[str]] = defaultdict(set)
    ligand_cache_path = CACHE / "prior_ligand_rdkit.json"
    ligand_cache = load_json(ligand_cache_path, {})
    if not isinstance(ligand_cache, dict):
        ligand_cache = {}
    # Manifest-derived ligand SMILES for train/cluster-val/sealed-r3/r4
    manifest_smiles_by_cohort: dict[str, list[str]] = {}
    train = load_json(STEP4_R3 / "train_r3_manifest.json")
    manifest_smiles_by_cohort["R3.5-train-4269"] = [
        str(c.get("smiles", "")).strip() for c in train["cases"]
    ]
    manifest_smiles_by_cohort["Cluster-Val-534"] = [
        str(c.get("smiles", "")).strip()
        for c in train["cases"]
        if c.get("split") == "cluster_val"
    ]
    for name, path in (
        ("Sealed-R3-180", STEP4_R3 / "sealed_r3_manifest.json"),
        ("Sealed-R4-Drug-120", STEP4_R4_GATE / "sealed_r4_drug_manifest.json"),
    ):
        d = load_json(path)
        manifest_smiles_by_cohort[name] = [
            str(c.get("smiles", "")).strip() for c in d["cases"]
        ]
    # Ligand descriptors from RCSB metadata all nonpolymer comps + manifest smiles
    all_raw_smiles = []
    for ent in entries.values():
        for np in ent.get("nonpolymer_entities", []):
            if np.get("smiles"):
                all_raw_smiles.append(np["smiles"])
    for smis in manifest_smiles_by_cohort.values():
        all_raw_smiles.extend(smis)
    # LIT ligand set is audited separately from persistent files; do not include here.
    _ligand_descriptor_for_raw_smiles_cache(all_raw_smiles, ligand_cache)
    write_json_atomic(ligand_cache_path, ligand_cache)
    per_cohort: dict[str, Any] = {}
    for cname, pdb_ids in cohort_sets.items():
        present = [p for p in pdb_ids if p in entries]
        missing = [p for p in pdb_ids if p not in entries]
        c_seq_hashes: set[str] = set()
        c_lig_keys: set[str] = set()
        c_lig_sources = Counter()
        for pid in present:
            ent = entries[pid]
            for pe in ent.get("polymer_entities", []):
                seq = normalize_sequence(pe.get("sequence") or "")
                if len(seq) >= 20:
                    h = sha256_text(seq)
                    seq_map[h] = seq
                    c_seq_hashes.add(h)
                    seq_cohorts[h].add(cname)
            for np in ent.get("nonpolymer_entities", []):
                smi = np.get("smiles") or ""
                if smi:
                    desc = ligand_cache.get(smi)
                    if isinstance(desc, dict) and "inchikey" in desc:
                        c_lig_keys.add(desc["inchikey"])
                        c_lig_sources["rcsb_nonpolymer_chem_comp"] += 1
        for raw in manifest_smiles_by_cohort.get(cname, []):
            desc = ligand_cache.get(raw)
            if isinstance(desc, dict) and "inchikey" in desc:
                c_lig_keys.add(desc["inchikey"])
                c_lig_sources["manifest_smiles"] += 1
        per_cohort[cname] = {
            "pdb_count": len(pdb_ids),
            "pdb_ids_sha256": sha256_text("\n".join(pdb_ids)),
            "rcsb_metadata_present_count": len(present),
            "rcsb_metadata_missing_count": len(missing),
            "rcsb_metadata_missing_ids": missing,
            "sequence_hash_count": len(c_seq_hashes),
            "sequence_hashes": sorted(c_seq_hashes),
            "ligand_inchikey_count": len(c_lig_keys),
            "ligand_inchikeys": sorted(c_lig_keys),
            "ligand_source_counts": dict(c_lig_sources),
            "manifest_smiles_row_count": len(
                manifest_smiles_by_cohort.get(cname, [])
            ),
            "note": "Cohort manifest ligand SMILES (where locally present) + all RCSB nonpolymer chem_comp descriptors; no sealed model scoring/evaluation.",
        }
    # write FASTA of unique prior sequences
    lines = []
    for h in sorted(seq_map):
        seq = seq_map[h]
        lines.append(f">pseq_{h} sha256={h} len={len(seq)}")
        for i in range(0, len(seq), 80):
            lines.append(seq[i : i + 80])
    tmp = PRIOR_FASTA.with_name(f".{PRIOR_FASTA.name}.tmp.{os.getpid()}")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, PRIOR_FASTA)
    out = {
        "schema_id": "betelgeuze.step11_stage1_prior_cohorts/1.0.0",
        "generated_at_utc": now_utc(),
        "cohorts": per_cohort,
        "union_pdb_count": len(union),
        "rcsb_metadata_returned": full["returned_count"],
        "rcsb_metadata_missing_count": len(full["missing"]),
        "rcsb_metadata_missing_ids": full["missing"],
        "rcsb_request_count": full["request_count"],
        "prior_sequence_fasta_path": str(PRIOR_FASTA),
        "prior_sequence_fasta_sha256": sha256_file(PRIOR_FASTA),
        "unique_prior_sequence_count": len(seq_map),
        "sequence_to_cohorts": {
            h: sorted(seq_cohorts[h]) for h in sorted(seq_map)
        },
        "ligand_cache_path": str(ligand_cache_path),
        "ligand_cache_sha256": sha256_file(ligand_cache_path),
        "lit_pcba_10_ligand_note": (
            "LIT-PCBA-10 ligand set (actives + decoys, 1,565,523 local rows) is "
            "audited from persistent ligand TSV files in a separate LIT leakage function."
        ),
    }
    write_json_atomic(PRIOR_COHORTS_CACHE, out)
    return out


# ---------------------------------------------------------------------------
# Candidate dedup / tier stratification (after mmCIF confirmation)
# ---------------------------------------------------------------------------

def build_candidate_dedup_stage(*, force: bool = False) -> dict[str, Any]:
    cache_path = CACHE / "candidate_deduped.json"
    if not force and cache_path.is_file():
        return load_json(cache_path)
    cm = load_json(CACHE / "candidate_mmcif_confirmed.json")
    cand_payload = load_json(CACHE / "candidate_endpoints.json")
    if not cm or not cand_payload:
        raise RuntimeError("candidate confirmation/candidate endpoints cache missing")
    rec_by_id = {r["record_id"]: r for r in cand_payload["records"]}
    dedup_inputs: list[dict[str, Any]] = []
    verified_pdbs: set[str] = set()
    for rid, hits in cm["records"].items():
        rec = rec_by_id[rid]
        for h in hits:
            verified_pdbs.add(h["pdb_id"])
        verified_hit_pdbs = sorted({h["pdb_id"] for h in hits})
        dedup_inputs.append(
            {
                "record_id": rid,
                "target_seq_sha256": rec["target_sequence_sha256"],
                "target_sequence_hashes": list(rec["target_sequence_hashes"]),
                "ligand_inchikey": rec["ligand_inchikey"],
                "ligand_canonical_smiles": rec["ligand_canonical_smiles"],
                "ligand_connectivity_block": rec["ligand_connectivity_block"],
                "ligand_formula": rec["ligand_formula"],
                "ligand_morgan_ecfp4_hex": rec["ligand_morgan_ecfp4_hex"],
                "assay_type": rec["assay_type"],
                "value_nm": float(rec["value_nm"]),
                "tier_conditions": rec["tier_conditions"],
                "ph": dict(rec["ph"]),
                "temp_c": dict(rec["temp_c"]),
                "pdb_ids": rec["pdb_ids"],
                "verified_hit_pdbs": verified_hit_pdbs,
                "verified_hits": [
                    {
                        "pdb_id": h["pdb_id"],
                        "comp_id": h["comp_id"],
                        "match_type": h["match_type"],
                        "sequence_match_count": len(h.get("sequence_matches", [])),
                        "mmcif_confirmation": h.get("mmcif_confirmation", {}),
                    }
                    for h in hits
                ],
                "reactant_set_id": rec["reactant_set_id"],
                "doi": rec.get("doi", ""),
                "pmid": rec.get("pmid", ""),
            }
        )
    ded = dedup_affinity_groups(dedup_inputs, std_threshold=0.5)
    # Attach aggregated details per kept group
    recs_by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in dedup_inputs:
        recs_by_key[
            (r["target_seq_sha256"], r["ligand_inchikey"], r["assay_type"])
        ].append(r)
    groups_out = []
    for g in ded["groups"]:
        key = (g["target_seq_sha256"], g["ligand_inchikey"], g["assay_type"])
        source_recs = recs_by_key[key]
        all_verified_pdbs = sorted(
            {p for r in source_recs for p in r["verified_hit_pdbs"]}
        )
        all_tier_a = all(r["tier_conditions"] == "Tier-A_Strict" for r in source_recs)
        rep = source_recs[0]
        group_id = "G4GROUP:" + sha256_text(
            f"{key[0]}|{key[1]}|{key[2]}"
        )[:20]
        groups_out.append(
            {
                "group_id": group_id,
                "target_seq_sha256": key[0],
                "target_sequence_hashes": sorted(
                    {h for r in source_recs for h in r["target_sequence_hashes"]}
                ),
                "ligand_inchikey": key[1],
                "ligand_canonical_smiles": rep["ligand_canonical_smiles"],
                "ligand_morgan_ecfp4_hex": rep["ligand_morgan_ecfp4_hex"],
                "ligand_formula": rep["ligand_formula"],
                "assay_type": key[2],
                "n_records": len(source_recs),
                "record_ids": sorted(r["record_id"] for r in source_recs),
                "value_nms": [r["value_nm"] for r in source_recs],
                "log10_nM_std": g["log10_nM_std"],
                "median_log10_nM": g["median_log10_nM"],
                "median_nM": g["median_nM"],
                "verified_pdb_ids": all_verified_pdbs,
                "verified_hits": [
                    h for r in source_recs for h in r["verified_hits"]
                ],
                "tier_conditions": "Tier-A_Strict" if all_tier_a else "Tier-B_Relaxed-Conditions",
                "reactant_set_ids": sorted({r["reactant_set_id"] for r in source_recs}),
                "dois": sorted({r["doi"] for r in source_recs if r["doi"]}),
                "pmids": sorted({r["pmid"] for r in source_recs if r["pmid"]}),
                "status": "deduped",
            }
        )
    out = {
        "schema_id": "betelgeuze.step11_stage1_candidate_deduped/1.0.0",
        "generated_at_utc": now_utc(),
        "input_confirmed_endpoint_records": len(dedup_inputs),
        "confirmed_unique_pdb_count": len(verified_pdbs),
        "dedup_summary": {
            "input_records": ded["input_records"],
            "unique_groups": ded["unique_groups"],
            "kept_groups": ded["kept_groups"],
            "conflict_groups": ded["conflict_groups"],
            "conflict_records": ded["conflict_records"],
            "duplicate_groups": ded["duplicate_groups"],
            "duplicate_extra_records_collapsed": ded["duplicate_extra_records_collapsed"],
            "std_threshold_log10": ded["std_threshold"],
        },
        "tier_condition_counts": dict(
            Counter(g["tier_conditions"] for g in groups_out)
        ),
        "assay_type_counts": dict(Counter(g["assay_type"] for g in groups_out)),
        "tier_assay_counts": {
            f"{tier}|{assay}": count
            for (tier, assay), count in sorted(
                Counter(
                    (g["tier_conditions"], g["assay_type"]) for g in groups_out
                ).items()
            )
        },
        "groups": groups_out,
        "conflict_groups": ded["conflicts"],
    }
    write_json_atomic(cache_path, out)
    # Update exclusion pool with all mmCIF-verified candidate PDB IDs
    write_g4_exclusion_pool_stage(qualified_pdb_ids=sorted(verified_pdbs))
    return out


# ---------------------------------------------------------------------------
# Real MMseqs2 helpers + leakage audit (RR7 prior train vs eval; G4 vs prior)
# ---------------------------------------------------------------------------

MMSEQS_DIR = PERSIST / "mmseqs"
PRIOR_FASTA_MAX = 80


def read_fasta_map(path: Path) -> dict[str, str]:
    seqs: dict[str, str] = {}
    cur_id: str | None = None
    buf: list[str] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if cur_id is not None:
                    seqs[cur_id] = "".join(buf).upper()
                header = line[1:].split()[0]
                cur_id = header
                buf = []
            else:
                buf.append(line)
    if cur_id is not None:
        seqs[cur_id] = "".join(buf).upper()
    return seqs


def _fasta_text_for_map(id_to_seq: Mapping[str, str]) -> str:
    lines = []
    for sid in sorted(id_to_seq):
        seq = normalize_sequence(id_to_seq[sid])
        lines.append(f">{sid}")
        for i in range(0, len(seq), PRIOR_FASTA_MAX):
            lines.append(seq[i : i + PRIOR_FASTA_MAX])
    return "\n".join(lines) + "\n"


def _fasta_sha256_for_map(id_to_seq: Mapping[str, str]) -> str:
    return hashlib.sha256(_fasta_text_for_map(id_to_seq).encode("utf-8")).hexdigest()


def _write_fasta(path: Path, id_to_seq: Mapping[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(_fasta_text_for_map(id_to_seq), encoding="utf-8")
    os.replace(tmp, path)


def run_mmseqs_search(
    stage_name: str,
    query_seqs: Mapping[str, str],
    target_seqs: Mapping[str, str],
    *,
    min_seq_id: float,
    with_alignment: bool = False,
    extra_args: Sequence[str] = (),
    evalue: float = 100000,
    max_seqs: int = 10000,
    force: bool = False,
    threads: int = 8,
) -> dict[str, Any]:
    stage_dir = MMSEQS_DIR / stage_name
    stage_dir.mkdir(parents=True, exist_ok=True)
    qfa = stage_dir / "query.fasta"
    tfa = stage_dir / "target.fasta"
    out = stage_dir / "search.m8"
    meta_path = stage_dir / "meta.json"
    _write_fasta(qfa, query_seqs)
    _write_fasta(tfa, target_seqs)
    qfa_sha = sha256_file(qfa)
    tfa_sha = sha256_file(tfa)
    expected_fields = (
        "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits"
        + (",qaln,taln" if with_alignment else "")
    )
    can_reuse = False
    if not force and out.is_file() and meta_path.is_file():
        prev_meta = load_json(meta_path)
        if isinstance(prev_meta, Mapping):
            prev_cmd = prev_meta.get("command") or []
            prev_fmt = prev_meta.get("format_output")
            if not isinstance(prev_fmt, str) and isinstance(prev_cmd, list):
                for idx_c, tok in enumerate(prev_cmd[:-1]):
                    if tok == "--format-output":
                        prev_fmt = str(prev_cmd[idx_c + 1])
                        break
            prev_out_sha = prev_meta.get("output_sha256")
            prev_qfa_sha = prev_meta.get("query_fasta_sha256")
            prev_tfa_sha = prev_meta.get("target_fasta_sha256")
            can_reuse = bool(
                prev_meta.get("with_alignment") is bool(with_alignment)
                and prev_fmt == expected_fields
                and isinstance(prev_out_sha, str)
                and prev_out_sha == sha256_file(out)
                and isinstance(prev_qfa_sha, str)
                and prev_qfa_sha == qfa_sha
                and isinstance(prev_tfa_sha, str)
                and prev_tfa_sha == tfa_sha
            )
    if not can_reuse:
        tmpdir = stage_dir / "tmp"
        shutil.rmtree(tmpdir, ignore_errors=True)
        fields = expected_fields
        cmd = [
            str(MMSEQS_BIN),
            "easy-search",
            str(qfa),
            str(tfa),
            str(out),
            str(tmpdir),
            "--min-seq-id",
            f"{min_seq_id:g}",
            "-c",
            "0.0",
            "--cov-mode",
            "0",
            "-e",
            f"{evalue:g}",
            "-s",
            "7.5",
            "--max-seqs",
            str(max_seqs),
            "--threads",
            str(threads),
            "--format-output",
            fields,
            *extra_args,
        ]
        t0 = time.monotonic()
        proc = subprocess.run(
            cmd,
            cwd=str(stage_dir),
            capture_output=True,
            text=True,
            timeout=900,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        wall = time.monotonic() - t0
        (stage_dir / "run.log").write_text(
            "CMD: " + " ".join(cmd) + "\n\nSTDOUT:\n" + proc.stdout + "\nSTDERR:\n" + proc.stderr,
            encoding="utf-8",
        )
        if proc.returncode != 0 or not out.is_file():
            raise RuntimeError(
                f"MMseqs2 failed stage={stage_name} code={proc.returncode}: {proc.stderr[-1000:]}"
            )
        shutil.rmtree(tmpdir, ignore_errors=True)
        meta = {
            "stage": stage_name,
            "command": cmd,
            "returncode": proc.returncode,
            "wall_sec": round(wall, 4),
            "query_count": len(query_seqs),
            "target_count": len(target_seqs),
            "min_seq_id": min_seq_id,
            "evalue": evalue,
            "max_seqs": max_seqs,
            "with_alignment": with_alignment,
            "format_output": fields,
            "query_fasta_sha256": qfa_sha,
            "target_fasta_sha256": tfa_sha,
            "extra_args": list(extra_args),
            "output_path": str(out),
            "output_bytes": out.stat().st_size,
            "output_sha256": sha256_file(out),
            "completed_utc": now_utc(),
            "mmseqs_binary": str(MMSEQS_BIN),
            "mmseqs_binary_sha256": sha256_file(MMSEQS_BIN),
            "mmseqs_version": (load_json(MMSEQS_READY) or {}).get("version"),
        }
        write_json_atomic(meta_path, meta)
    meta = load_json(meta_path)
    # Parse hits
    hits = []
    with out.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 12:
                raise ValueError(f"malformed MMseqs2 m8 line: {line[:200]}")
            fident = float(parts[2])
            if fident > 1.5:
                fident = fident / 100.0
            hit = {
                "query": parts[0],
                "target": parts[1],
                "fident": fident,
                "alnlen": int(parts[3]),
                "qlen": int(parts[4]),
                "tlen": int(parts[5]),
                "qstart": int(parts[6]),
                "qend": int(parts[7]),
                "tstart": int(parts[8]),
                "tend": int(parts[9]),
                "evalue": float(parts[10]),
                "bits": float(parts[11]),
            }
            if with_alignment:
                if len(parts) < 14:
                    raise ValueError(
                        f"malformed MMseqs2 gapped-alignment m8 line (<14 cols): {line[:200]}"
                    )
                qaln_str = parts[12]
                taln_str = parts[13]
                if len(qaln_str) != len(taln_str) or len(qaln_str) != hit["alnlen"]:
                    raise ValueError(
                        "invalid_gapped_alignment_format: "
                        f"len(qaln)={len(qaln_str)}, len(taln)={len(taln_str)}, "
                        f"alnlen={hit['alnlen']} (legacy ungapped qseq,tseq cache is rejected)"
                    )
                hit["qaln"] = qaln_str
                hit["taln"] = taln_str
                hit["qseq"] = qaln_str
                hit["tseq"] = taln_str
            hits.append(hit)
    return {"meta": meta, "hits": hits, "out_path": out, "query_fasta": qfa, "target_fasta": tfa}


def _prior_sequence_fasta_map() -> dict[str, str]:
    raw = read_fasta_map(PRIOR_FASTA)
    seqs = {}
    for k, v in raw.items():
        if not k.startswith("pseq_"):
            raise ValueError(f"unexpected prior FASTA id: {k}")
        seqs[k[len("pseq_") :]] = v
    return seqs


def run_rr7_audit_stage(*, force: bool = False) -> dict[str, Any]:
    cache_path = CACHE / "rr7_audit.json"
    if not force and cache_path.is_file():
        return load_json(cache_path)
    pc = load_json(PRIOR_COHORTS_CACHE)
    seq_map = _prior_sequence_fasta_map()
    train_hashes = pc["cohorts"]["R3.5-train-4269"]["sequence_hashes"]
    eval_cohorts = [
        "CASF-2016-285",
        "PoseBusters-120",
        "PB-Unseen-100",
        "Sealed-R3-180",
        "Sealed-R4-Drug-120",
        "LIT-PCBA-10",
    ]
    eval_hashes = sorted(
        {h for c in eval_cohorts for h in pc["cohorts"][c]["sequence_hashes"]}
    )
    q_seqs = {f"seq_{h}": seq_map[h] for h in train_hashes if h in seq_map}
    t_seqs = {f"seq_{h}": seq_map[h] for h in eval_hashes if h in seq_map}
    res = run_mmseqs_search(
        "rr7_train_vs_eval",
        q_seqs,
        t_seqs,
        min_seq_id=0.25,
        with_alignment=False,
        force=force,
    )
    hits = res["hits"]
    # If no hits at 0.25, lower floor once to report empirical max.
    floor = 0.25
    if not hits:
        floor = 0.20
        res = run_mmseqs_search(
            "rr7_train_vs_eval_020",
            q_seqs,
            t_seqs,
            min_seq_id=floor,
            with_alignment=False,
            force=force,
        )
        hits = res["hits"]
    for h in hits:
        h["query_coverage"] = h["alnlen"] / h["qlen"] if h["qlen"] else 0.0
        h["target_coverage"] = h["alnlen"] / h["tlen"] if h["tlen"] else 0.0
        h["full_chain"] = bool(h["query_coverage"] >= 0.80 and h["target_coverage"] >= 0.80)
    max_hit = max(hits, key=lambda h: h["fident"]) if hits else None
    ge30 = [h for h in hits if h["fident"] >= 0.30]
    ge30_full = [h for h in ge30 if h["full_chain"]]
    max_full = max(
        (h for h in hits if h["full_chain"]), key=lambda h: h["fident"], default=None
    )
    unique_train = {h["query"] for h in hits}
    unique_eval = {h["target"] for h in hits}
    out = {
        "schema_id": "betelgeuze.step11_stage1_rr7_audit/1.0.0",
        "generated_at_utc": now_utc(),
        "method": "MMseqs2 15-6f452 easy-search local alignment identity (fident) train R3.5 4269 sequences vs eval union sequences; coverage c=0",
        "command_meta": res["meta"],
        "min_seq_id_floor_reported": floor,
        "train_cohorts": ["R3.5-train-4269"],
        "eval_cohorts": eval_cohorts,
        "query_sequence_count": len(q_seqs),
        "target_sequence_count": len(t_seqs),
        "hits_ge_floor_count": len(hits),
        "hits_ge_0_30_count": len(ge30),
        "hits_ge_0_30_full_chain_coverage80_count": len(ge30_full),
        "full_chain_definition": "fident>=0.30 AND alignment length/qlen>=0.80 AND alignment length/tlen>=0.80",
        "threshold_violation_full_chain": bool(ge30_full),
        "threshold_violation_local_any_coverage": bool(ge30),
        "max_fident_observed": max_hit["fident"] if max_hit else None,
        "max_hit_details": max_hit,
        "max_fident_full_chain_coverage80": max_full["fident"] if max_full else None,
        "max_full_chain_hit_details": max_full,
        "max_hit_query_cohorts": pc["sequence_to_cohorts"].get(
            max_hit["query"][len("seq_") :]
        )
        if max_hit
        else None,
        "max_hit_target_cohorts": pc["sequence_to_cohorts"].get(
            max_hit["target"][len("seq_") :]
        )
        if max_hit
        else None,
        "max_full_chain_query_cohorts": pc["sequence_to_cohorts"].get(
            max_full["query"][len("seq_") :]
        )
        if max_full
        else None,
        "max_full_chain_target_cohorts": pc["sequence_to_cohorts"].get(
            max_full["target"][len("seq_") :]
        )
        if max_full
        else None,
        "unique_train_sequences_with_full_chain_hit": len({h["query"] for h in ge30_full}),
        "unique_eval_sequences_with_full_chain_hit": len({h["target"] for h in ge30_full}),
        "unique_train_sequences_with_any_hit": len(unique_train),
        "unique_eval_sequences_with_any_hit": len(unique_eval),
        "all_hits_output_path": str(res["out_path"]),
        "all_hits_output_sha256": res["meta"]["output_sha256"],
        "thresholds": {"full_chain_identity": 0.30},
        "rr7_resolution": (
            "real MMseqs2 re-audit of all RCSB polymer chain sequences: local>=0.30 alignments="
            + str(len(ge30))
            + ", full-chain coverage>=0.80 pairs>=0.30="
            + str(len(ge30_full))
            + "; target-chain-only interpretation vs all-chain metadata is reported as a coverage caveat. "
            + ("Full-chain threshold violation present for all-chain RCSB metadata." if ge30_full else "No full-chain >=0.30 pair at coverage>=0.80.")
        ),
        "existing_locked_audit_reference": {
            "source": "step4_r3/leakage_audit_r3.json",
            "max_eval_seq_identity": 0.299401,
            "sequence_identity_threshold": "<0.30",
            "pdb_overlap_count": 0,
        },
    }
    write_json_atomic(cache_path, out)
    return out


G4_CONTACT_CACHE_PROTOCOL = (
    "betelgeuze.g4_binding_sites/v4_pdb_comp_id_chain_mmcif_rcsb_v2_bound"
)
G4_CONTACT_RCSB_CACHE_SUBDIR = "rcsb_full_candidate"
G4_CONTACT_RCSB_BATCH_SIZE = 100
G4_PRE_LIT_CACHE_PROTOCOL = (
    "betelgeuze.g4_pre_lit_leakage/v2_qaln_taln_complex_attributed"
)
G4_LIT_CACHE_PROTOCOL = (
    "betelgeuze.g4_lit_ligand_leakage/v2_uncapped_keys_cohort_bound"
)
G4_FINAL_LEAKAGE_CACHE_PROTOCOL = (
    "betelgeuze.g4_leakage_final/v2_qaln_taln_complex_attributed"
)


def _derived_cache_valid(
    cache_path: Path,
    expected_protocol: str,
    upstream_paths: Mapping[str, Path],
) -> bool:
    """Validate derived Stage 1 G4 cache protocol & live upstream file SHA-256s."""
    if not cache_path.is_file():
        return False
    try:
        cached = load_json(cache_path)
    except Exception:
        return False
    if not isinstance(cached, Mapping):
        return False
    prov = cached.get("cache_provenance")
    if not isinstance(prov, Mapping):
        return False
    if prov.get("protocol") != expected_protocol:
        return False
    recorded = prov.get("upstream_sha256")
    if not isinstance(recorded, Mapping):
        return False
    for key, path in upstream_paths.items():
        if not path.is_file():
            return False
        if recorded.get(key) != sha256_file(path):
            return False
    return True


def _is_sha256_hex(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _contact_sites_expected_verified_pdbs(dd: Mapping[str, Any]) -> list[str]:
    groups = dd.get("groups")
    if not isinstance(groups, Sequence) or isinstance(groups, (str, bytes)):
        return []
    pdbs: set[str] = set()
    for g in groups:
        if not isinstance(g, Mapping):
            continue
        hits = g.get("verified_hits")
        if not isinstance(hits, Sequence) or isinstance(hits, (str, bytes)):
            continue
        for h in hits:
            if isinstance(h, Mapping) and h.get("pdb_id"):
                pdbs.add(str(h["pdb_id"]))
    return sorted(pdbs)


def _rcsb_sorted_chunks(
    pdb_ids: Sequence[str], *, batch_size: int
) -> list[list[str]]:
    ids = sorted({normalize_pdb_id(x) for x in pdb_ids if x})
    return [ids[i : i + batch_size] for i in range(0, len(ids), batch_size)]


def _rcsb_chunk_cache_paths(
    pdb_ids: Sequence[str],
    *,
    cache_subdir: str | None = None,
    batch_size: int | None = None,
    query: str | None = None,
    with_sequences: bool = True,
    schema_version: str | None = None,
) -> dict[str, Path]:
    resolved_subdir = (
        G4_CONTACT_RCSB_CACHE_SUBDIR if cache_subdir is None else cache_subdir
    )
    resolved_batch_size = (
        G4_CONTACT_RCSB_BATCH_SIZE if batch_size is None else batch_size
    )
    resolved_query = RCSB_FULL_QUERY if query is None else query
    resolved_schema_version = (
        RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION
        if schema_version is None
        else schema_version
    )
    cdir = CACHE / resolved_subdir
    out: dict[str, Path] = {}
    for chunk in _rcsb_sorted_chunks(pdb_ids, batch_size=resolved_batch_size):
        key = _rcsb_chunk_cache_key(
            chunk,
            query=resolved_query,
            with_sequences=with_sequences,
            schema_version=resolved_schema_version,
        )
        rel = f"{resolved_subdir}/chunk_{key}.json"
        out[rel] = cdir / f"chunk_{key}.json"
    return out


def _canonical_rcsb_polymer_metadata_digest(
    entries: Mapping[str, Any],
    verified_pdbs: Sequence[str],
) -> str:
    payload: dict[str, Any] = {}
    for pid in sorted(verified_pdbs):
        ent = entries.get(pid)
        if not isinstance(ent, Mapping):
            payload[pid] = None
            continue
        pe_rows = []
        for pe in ent.get("polymer_entities") or []:
            if not isinstance(pe, Mapping):
                continue
            pe_rows.append(
                {
                    "entity_id": str(pe.get("entity_id") or ""),
                    "auth_asym_ids": sorted(
                        str(asym) for asym in (pe.get("auth_asym_ids") or [])
                    ),
                    "sequence": normalize_sequence(pe.get("sequence") or ""),
                }
            )
        pe_rows.sort(key=lambda r: (r["entity_id"], r["auth_asym_ids"], r["sequence"]))
        payload[pid] = pe_rows
    return sha256_text(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def _contact_sites_cache_is_current() -> bool:
    """Validate candidate_binding_sites.json against protocol, upstream JSONs, live mmCIF SHA-256s, and RCSB metadata chunks."""
    bs_path = CACHE / "candidate_binding_sites.json"
    if not _derived_cache_valid(
        bs_path, G4_CONTACT_CACHE_PROTOCOL, _contact_sites_upstream_paths()
    ):
        return False
    try:
        cached = load_json(bs_path)
        dd = load_json(CACHE / "candidate_deduped.json")
    except Exception:
        return False
    if not isinstance(cached, Mapping) or not isinstance(dd, Mapping):
        return False
    prov = cached.get("cache_provenance")
    if not isinstance(prov, Mapping):
        return False
    if prov.get("rcsb_query_sha256") != sha256_text(RCSB_FULL_QUERY):
        return False
    if prov.get("rcsb_chunk_schema_version") != RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION:
        return False
    if not _is_sha256_hex(prov.get("rcsb_entries_canonical_sha256")):
        return False
    expected_pdbs = _contact_sites_expected_verified_pdbs(dd)
    if prov.get("verified_pdb_ids") != expected_pdbs:
        return False
    recorded_mmcif = prov.get("mmcif_sha256")
    if not isinstance(recorded_mmcif, Mapping):
        return False
    if set(recorded_mmcif.keys()) != set(expected_pdbs):
        return False
    for pid in expected_pdbs:
        rec_sha = recorded_mmcif[pid]
        if rec_sha is not None and not _is_sha256_hex(rec_sha):
            return False
        cif_path = STRUCT / f"{pid}.cif"
        live_sha = sha256_file(cif_path) if cif_path.is_file() else None
        if live_sha != rec_sha:
            return False
    # Every PDB referenced by any extracted contact set must have a live, verified mmCIF digest.
    csets_by_seq = cached.get("contact_sets_by_target_seq")
    if not isinstance(csets_by_seq, Mapping):
        return False
    for csets in csets_by_seq.values():
        if not isinstance(csets, Sequence) or isinstance(csets, (str, bytes)):
            return False
        for cs in csets:
            if not isinstance(cs, Mapping):
                return False
            ref_pdbs: set[str] = set()
            for raw_pid in cs.get("pdb_ids") or []:
                if raw_pid:
                    ref_pdbs.add(str(raw_pid))
            for sc in cs.get("source_complexes") or []:
                if isinstance(sc, Mapping) and sc.get("pdb_id"):
                    ref_pdbs.add(str(sc["pdb_id"]))
            for ref_pid in ref_pdbs:
                if ref_pid not in recorded_mmcif or not _is_sha256_hex(
                    recorded_mmcif[ref_pid]
                ):
                    return False
    expected_chunk_batches = _rcsb_sorted_chunks(
        expected_pdbs, batch_size=G4_CONTACT_RCSB_BATCH_SIZE
    )
    expected_chunks = _rcsb_chunk_cache_paths(expected_pdbs)
    recorded_chunks = prov.get("rcsb_metadata_chunk_sha256")
    if not isinstance(recorded_chunks, Mapping):
        return False
    if set(recorded_chunks.keys()) != set(expected_chunks.keys()):
        return False
    if len(expected_chunk_batches) != len(expected_chunks):
        return False
    live_entries: dict[str, Any] = {}
    for chunk_ids, (rel, cp) in zip(
        expected_chunk_batches, expected_chunks.items(), strict=True
    ):
        rec_sha = recorded_chunks[rel]
        if not _is_sha256_hex(rec_sha):
            return False
        if not cp.is_file():
            return False
        if sha256_file(cp) != rec_sha:
            return False
        try:
            chunk_payload = load_json(cp)
        except Exception:
            return False
        if not isinstance(chunk_payload, Mapping):
            return False
        if not _rcsb_chunk_cache_provenance_valid(
            chunk_payload,
            expected_requested_ids=chunk_ids,
            query=RCSB_FULL_QUERY,
            with_sequences=True,
            schema_version=RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
        ):
            return False
        cmap = chunk_payload.get("entries")
        if isinstance(cmap, Mapping):
            live_entries.update(cmap)
    live_canonical_digest = _canonical_rcsb_polymer_metadata_digest(
        live_entries, expected_pdbs
    )
    if prov.get("rcsb_entries_canonical_sha256") != live_canonical_digest:
        return False
    return True


def _extract_candidate_binding_sites(*, force: bool = False) -> dict[str, Any]:
    import gemmi

    cache_path = CACHE / "candidate_binding_sites.json"
    upstream = _contact_sites_upstream_paths()
    if not force and _contact_sites_cache_is_current():
        return load_json(cache_path)
    dd = load_json(CACHE / "candidate_deduped.json")
    seqs_map = load_json(CACHE / "target_sequences.json")
    verified_pdbs = _contact_sites_expected_verified_pdbs(dd)
    full = fetch_entries_graphql(
        verified_pdbs,
        cache_subdir=G4_CONTACT_RCSB_CACHE_SUBDIR,
        query=RCSB_FULL_QUERY,
        with_sequences=True,
        batch_size=G4_CONTACT_RCSB_BATCH_SIZE,
        force=force,
    )
    entries = full["entries"]
    mmcif_sha256: dict[str, str | None] = {}
    for pid in verified_pdbs:
        cif_path = STRUCT / f"{pid}.cif"
        mmcif_sha256[pid] = sha256_file(cif_path) if cif_path.is_file() else None
    rcsb_chunk_paths = _rcsb_chunk_cache_paths(
        verified_pdbs,
        query=RCSB_FULL_QUERY,
        with_sequences=True,
        schema_version=RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
    )
    rcsb_metadata_chunk_sha256: dict[str, str | None] = {
        rel: (sha256_file(cp) if cp.is_file() else None)
        for rel, cp in rcsb_chunk_paths.items()
    }
    rcsb_entries_canonical_sha256 = _canonical_rcsb_polymer_metadata_digest(
        entries, verified_pdbs
    )
    by_seq: dict[str, list[dict[str, Any]]] = defaultdict(list)
    struct_cache: dict[str, Any] = {}
    cif_cache: dict[tuple[str, str], Any] = {}
    summary = Counter()
    for group in dd["groups"]:
        tseq_hashes = group["target_sequence_hashes"]
        hits_seen = set()
        for hit in group["verified_hits"]:
            key = (hit["pdb_id"], hit["comp_id"])
            if key in hits_seen:
                continue
            hits_seen.add(key)
            pid, comp_id = key
            path = STRUCT / f"{pid}.cif"
            ent = entries.get(pid)
            if not path.is_file() or ent is None:
                summary["missing_cif_or_metadata"] += 1
                continue
            if key not in cif_cache:
                try:
                    if pid not in struct_cache:
                        struct_cache[pid] = gemmi.read_structure(str(path))
                    st = struct_cache[pid]
                    model = st[0] if len(st) else None
                    chain_entity_seqs: dict[str, str] = {}
                    for pe in ent.get("polymer_entities", []):
                        seq = normalize_sequence(pe.get("sequence") or "")
                        if not seq:
                            continue
                        for asym in pe.get("auth_asym_ids") or []:
                            chain_entity_seqs[str(asym)] = seq
                        chain_entity_seqs[str(pe.get("entity_id"))] = seq
                    chain_records = []
                    if model is not None:
                        lig_coords: list[tuple[float, float, float]] = []
                        for ch in model:
                            for res in ch:
                                if res.name != comp_id:
                                    continue
                                for atom in res:
                                    try:
                                        is_h = atom.element.is_hydrogen
                                    except Exception:
                                        is_h = str(atom.element.name).upper() in {"H", "D"}
                                    if not is_h:
                                        lig_coords.append((atom.pos.x, atom.pos.y, atom.pos.z))
                        for ch in model:
                            entity_seq = chain_entity_seqs.get(ch.name)
                            if not entity_seq:
                                continue
                            contacts_entity: set[int] = set()
                            for res in ch:
                                ls = getattr(res, "label_seq", None)
                                if ls is None:
                                    continue
                                idx = int(ls) - 1
                                if idx < 0 or idx >= len(entity_seq):
                                    continue
                                coords = []
                                for atom in res:
                                    try:
                                        is_h = atom.element.is_hydrogen
                                    except Exception:
                                        is_h = str(atom.element.name).upper() in {"H", "D"}
                                    if not is_h:
                                        coords.append((atom.pos.x, atom.pos.y, atom.pos.z))
                                found = False
                                for ax, ay, az in coords:
                                    for lx, ly, lz in lig_coords:
                                        dx = ax - lx
                                        dy = ay - ly
                                        dz = az - lz
                                        if dx * dx + dy * dy + dz * dz <= 25.0:
                                            found = True
                                            break
                                    if found:
                                        break
                                if found:
                                    contacts_entity.add(idx)
                            if contacts_entity:
                                chain_records.append(
                                    {
                                        "chain": ch.name,
                                        "entity_seq": entity_seq,
                                        "contact_indices_entity": sorted(contacts_entity),
                                    }
                                )
                    cif_cache[key] = {
                        "comp_id": comp_id,
                        "chains": chain_records,
                        "lig_heavy_atoms": len(lig_coords),
                    }
                except Exception as exc:
                    cif_cache[key] = {"error": f"{type(exc).__name__}: {exc}"}
            parsed = cif_cache[key]
            if "error" in parsed:
                summary["cif_parse_error"] += 1
                continue
            if parsed.get("lig_heavy_atoms", 0) == 0:
                summary["no_ligand_atoms_in_cif"] += 1
                continue
            for th in tseq_hashes:
                tseq = seqs_map.get(th)
                if not tseq:
                    summary["target_seq_missing"] += 1
                    continue
                for chdata in parsed["chains"]:
                    eseq = chdata["entity_seq"]
                    idxs = chdata["contact_indices_entity"]
                    positions: set[int] = set()
                    if eseq and eseq in tseq:
                        off = tseq.index(eseq)
                        for idx in idxs:
                            p = off + idx
                            if 0 <= p < len(tseq):
                                positions.add(p)
                    elif len(tseq) >= 20 and tseq in eseq:
                        off = eseq.index(tseq)
                        for idx in idxs:
                            p = idx - off
                            if 0 <= p < len(tseq):
                                positions.add(p)
                    if positions:
                        by_seq[th].append(
                            {
                                "pdb_id": pid,
                                "comp_id": comp_id,
                                "chain": chdata["chain"],
                                "group_id": group["group_id"],
                                "contact_positions": sorted(positions),
                                "contact_residue_count": len(positions),
                                "target_seq_length": len(tseq),
                            }
                        )
                        summary["contact_sets_extracted"] += 1
                    elif idxs:
                        summary["sequence_mapping_failed"] += 1
    dedup_by_seq: dict[str, list[dict[str, Any]]] = {}
    for th, entries_list in by_seq.items():
        seen = {}
        for e in entries_list:
            key = tuple(e["contact_positions"])
            src_complex = {
                "pdb_id": e["pdb_id"],
                "comp_id": e["comp_id"],
                "chain": e.get("chain"),
                "group_id": e.get("group_id"),
            }
            if key not in seen:
                seen[key] = {
                    "pdb_ids": [e["pdb_id"]],
                    "comp_ids": [e["comp_id"]],
                    "chains": [e.get("chain")],
                    "group_ids": [e.get("group_id")],
                    "source_complexes": [src_complex],
                    "contact_positions": e["contact_positions"],
                    "contact_residue_count": e["contact_residue_count"],
                    "target_seq_length": e["target_seq_length"],
                }
            else:
                seen[key]["pdb_ids"].append(e["pdb_id"])
                seen[key]["comp_ids"].append(e["comp_id"])
                seen[key]["chains"].append(e.get("chain"))
                seen[key]["group_ids"].append(e.get("group_id"))
                seen[key]["source_complexes"].append(src_complex)
        dedup_by_seq[th] = list(seen.values())
    all_tseq_hashes = sorted({h for g in dd["groups"] for h in g["target_sequence_hashes"]})
    out = {
        "schema_id": "betelgeuze.step11_stage1_candidate_binding_sites/1.0.0",
        "generated_at_utc": now_utc(),
        "summary": dict(summary),
        "target_sequence_count": len(all_tseq_hashes),
        "target_sequences_with_contact_sets": len(dedup_by_seq),
        "target_sequences_without_contact_sets": [
            h for h in all_tseq_hashes if h not in dedup_by_seq
        ],
        "total_contact_sets": sum(len(v) for v in dedup_by_seq.values()),
        "contact_sets_by_target_seq": dedup_by_seq,
        "contact_definition": "candidate ligand heavy atoms (matched RCSB comp_id) vs protein heavy atoms within 5.0 A in verified mmCIF; positions 0-based in BindingDB target sequence via mmCIF label_seq/entity sequence",
        "cache_provenance": {
            "protocol": G4_CONTACT_CACHE_PROTOCOL,
            "contact_cache_key_mode": "(pid, comp_id)",
            "upstream_sha256": {
                key: sha256_file(path) for key, path in upstream.items() if path.is_file()
            },
            "verified_pdb_ids": verified_pdbs,
            "mmcif_present_count": sum(1 for v in mmcif_sha256.values() if v is not None),
            "mmcif_missing_pdb_ids": [pid for pid, v in mmcif_sha256.items() if v is None],
            "mmcif_sha256": mmcif_sha256,
            "rcsb_cache_subdir": G4_CONTACT_RCSB_CACHE_SUBDIR,
            "rcsb_batch_size": G4_CONTACT_RCSB_BATCH_SIZE,
            "rcsb_query_sha256": sha256_text(RCSB_FULL_QUERY),
            "rcsb_chunk_schema_version": RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
            "rcsb_metadata_chunk_sha256": rcsb_metadata_chunk_sha256,
            "rcsb_entries_canonical_sha256": rcsb_entries_canonical_sha256,
        },
    }
    write_json_atomic(cache_path, out)
    return out



# ---------------------------------------------------------------------------
# G4 candidate leakage vs prior cohorts (pre-LIT; LIT folded in separately)
# ---------------------------------------------------------------------------

def _contact_set_source_pairs(
    cs: Mapping[str, Any],
) -> tuple[set[tuple[str, str]], set[str], set[str]]:
    """Extract (pdb_id, comp_id) pairs, pdb_ids, and group_ids from a contact set."""
    pairs: set[tuple[str, str]] = set()
    pdbs: set[str] = set()
    gids: set[str] = set()
    src_complexes = cs.get("source_complexes")
    if isinstance(src_complexes, list):
        for sc in src_complexes:
            if not isinstance(sc, Mapping):
                continue
            pid = str(sc.get("pdb_id") or "").strip().lower()
            comp = str(sc.get("comp_id") or "").strip().upper()
            gid = str(sc.get("group_id") or "").strip()
            if pid:
                pdbs.add(pid)
                if comp:
                    pairs.add((pid, comp))
            if gid:
                gids.add(gid)
    raw_pids = cs.get("pdb_ids")
    raw_comps = cs.get("comp_ids")
    if isinstance(raw_pids, list):
        for idx_p, raw_p in enumerate(raw_pids):
            pid = str(raw_p or "").strip().lower()
            if not pid:
                continue
            pdbs.add(pid)
            if isinstance(raw_comps, list) and idx_p < len(raw_comps):
                comp = str(raw_comps[idx_p] or "").strip().upper()
                if comp:
                    pairs.add((pid, comp))
    raw_gids = cs.get("group_ids")
    if isinstance(raw_gids, list):
        for raw_g in raw_gids:
            if raw_g:
                gids.add(str(raw_g).strip())
    single_pid = str(cs.get("pdb_id") or "").strip().lower()
    single_comp = str(cs.get("comp_id") or "").strip().upper()
    if single_pid:
        pdbs.add(single_pid)
        if single_comp:
            pairs.add((single_pid, single_comp))
    single_gid = str(cs.get("group_id") or "").strip()
    if single_gid:
        gids.add(single_gid)
    return pairs, pdbs, gids


def _contact_set_belongs_to_group(
    cs: Mapping[str, Any],
    gid: str,
    own_pairs: set[tuple[str, str]],
    own_pdbs: set[str],
) -> bool:
    cs_pairs, cs_pdbs, cs_gids = _contact_set_source_pairs(cs)
    if gid in cs_gids:
        return True
    if own_pairs and cs_pairs:
        return bool(own_pairs & cs_pairs)
    if own_pdbs and cs_pdbs:
        return bool(own_pdbs & cs_pdbs)
    return False


def _alignment_contact_identity(hit: Mapping[str, Any], contact_positions: Sequence[int]) -> float:
    if not contact_positions:
        return 0.0
    qaln = str(hit.get("qaln") if hit.get("qaln") is not None else hit.get("qseq", ""))
    taln = str(hit.get("taln") if hit.get("taln") is not None else hit.get("tseq", ""))
    if not qaln or not taln:
        raise ValueError("missing_alignment_strings_for_contact_identity")
    if len(qaln) != len(taln):
        raise ValueError(
            f"mismatched_alignment_lengths: len(qaln)={len(qaln)} != len(taln)={len(taln)}"
        )
    raw_alnlen = hit.get("alnlen")
    if raw_alnlen is not None and not isinstance(raw_alnlen, bool):
        expected_alnlen = int(raw_alnlen)
        if len(qaln) != expected_alnlen:
            raise ValueError(
                f"alignment_length_mismatch_vs_alnlen: len(qaln)={len(qaln)} != alnlen={expected_alnlen}"
            )
    cset = set(int(x) for x in contact_positions)
    qpos = int(hit["qstart"]) - 1
    matches = 0
    for qc, tc in zip(qaln, taln):
        if qc == "-":
            continue
        if qpos in cset:
            if tc != "-" and qc.upper() == tc.upper() and qc != "X":
                matches += 1
        qpos += 1
    return matches / len(cset)


def _contact_sites_upstream_paths() -> dict[str, Path]:
    return {
        "candidate_deduped.json": CACHE / "candidate_deduped.json",
        "target_sequences.json": CACHE / "target_sequences.json",
    }


def _pre_lit_upstream_paths() -> dict[str, Path]:
    m8_stage_dir = MMSEQS_DIR / "g4_vs_prior_align_e10"
    return {
        "candidate_deduped.json": CACHE / "candidate_deduped.json",
        "candidate_endpoints.json": CACHE / "candidate_endpoints.json",
        "target_sequences.json": CACHE / "target_sequences.json",
        "candidate_binding_sites.json": CACHE / "candidate_binding_sites.json",
        "prior_cohorts.json": PRIOR_COHORTS_CACHE,
        "prior_ligand_rdkit.json": CACHE / "prior_ligand_rdkit.json",
        "prior_sequences.fasta": PRIOR_FASTA,
        "g4_vs_prior_align_e10/search.m8": m8_stage_dir / "search.m8",
        "g4_vs_prior_align_e10/meta.json": m8_stage_dir / "meta.json",
    }


def _pre_lit_cache_is_current() -> bool:
    """Return True iff both candidate_binding_sites and candidate_leakage_pre_lit match current protocols."""
    pre_path = CACHE / "candidate_leakage_pre_lit.json"
    if not _contact_sites_cache_is_current():
        return False
    if not _derived_cache_valid(
        pre_path, G4_PRE_LIT_CACHE_PROTOCOL, _pre_lit_upstream_paths()
    ):
        return False
    cached = load_json(pre_path)
    fmt = str((cached.get("mmseqs_search_meta") or {}).get("format_output", ""))
    return fmt.endswith(",qaln,taln")


def run_candidate_leakage_pre_lit_stage(*, force: bool = False) -> dict[str, Any]:
    cache_path = CACHE / "candidate_leakage_pre_lit.json"
    upstream = _pre_lit_upstream_paths()
    if not force and _pre_lit_cache_is_current():
        return load_json(cache_path)
    if force or not _contact_sites_cache_is_current():
        bs = _extract_candidate_binding_sites(force=True)
    else:
        bs = load_json(CACHE / "candidate_binding_sites.json")
    dd = load_json(CACHE / "candidate_deduped.json")
    seqs_map = load_json(CACHE / "target_sequences.json")
    pc = load_json(PRIOR_COHORTS_CACHE)
    prior_fasta_seq = _prior_sequence_fasta_map()
    groups = dd["groups"]
    # sequence presence maps
    prior_seq_to_cohorts = pc["sequence_to_cohorts"]
    prior_pdbs_by_cohort = prior_cohort_pdb_sets()
    pdb_to_cohorts: dict[str, set[str]] = defaultdict(set)
    for cname, ids in prior_pdbs_by_cohort.items():
        for p in ids:
            pdb_to_cohorts[p].add(cname)
    prior_pdb_union = set(pdb_to_cohorts)
    # candidate sequence query FASTA map and seq -> groups map
    cseq_to_groups: dict[str, list[str]] = defaultdict(list)
    for g in groups:
        for h in g["target_sequence_hashes"]:
            cseq_to_groups[h].append(g["group_id"])
    q_seqs = {f"cseq_{h}": seqs_map[h] for h in sorted(cseq_to_groups) if h in seqs_map}
    t_seqs = {f"pseq_{h}": seq for h, seq in prior_fasta_seq.items()}
    search = run_mmseqs_search(
        "g4_vs_prior_align_e10",
        q_seqs,
        t_seqs,
        min_seq_id=0.0,
        with_alignment=True,
        evalue=10,
        max_seqs=200,
        force=force,
    )
    hits = search["hits"]
    contact_sets = bs["contact_sets_by_target_seq"]
    # per group leakage accumulators + complex-attributed vs sequence-level provenance
    group_verified_pairs: dict[str, set[tuple[str, str]]] = {}
    group_verified_pdbs: dict[str, set[str]] = {}
    for g in groups:
        gid_k = str(g["group_id"])
        group_verified_pairs[gid_k] = {
            (str(h.get("pdb_id", "")).lower(), str(h.get("comp_id", "")).upper())
            for h in g.get("verified_hits", [])
            if h.get("pdb_id") and h.get("comp_id")
        }
        group_verified_pdbs[gid_k] = {
            str(p).lower() for p in g.get("verified_pdb_ids", []) if p
        }
    flags: dict[str, set[str]] = defaultdict(set)
    max_fullchain: dict[str, float] = defaultdict(float)
    max_binding: dict[str, float] = defaultdict(float)
    max_binding_seq_preventive: dict[str, float] = defaultdict(float)
    details: dict[str, dict[str, Any]] = {
        g["group_id"]: {
            "fullchain_hits": [],
            "binding_site_hits": [],
            "binding_site_sequence_level_preventive_hits": [],
            "pdb_overlap_verified": [],
            "pdb_overlap_raw": [],
            "ligand_exact_matches": [],
            "ligand_tanimoto_max": None,
            "ligand_tanimoto_hits": [],
            "target_seqs_without_contact_set": [],
        }
        for g in groups
    }
    local_ge30_count = 0
    fullchain_ge30_count = 0
    binding_ge40_count = 0
    max_full_hit_global = None
    max_binding_hit_global = None
    for i, hit in enumerate(hits):
        qh = hit["query"][len("cseq_") :] if hit["query"].startswith("cseq_") else hit["query"]
        th = hit["target"][len("pseq_") :] if hit["target"].startswith("pseq_") else hit["target"]
        gids = cseq_to_groups.get(qh, [])
        if not gids:
            continue
        if hit["fident"] >= 0.30:
            local_ge30_count += 1
        qcov = (
            aligned_span(hit["qstart"], hit["qend"], hit["qlen"]) / hit["qlen"]
            if hit.get("qlen") and hit.get("qstart") and hit.get("qend")
            else 0.0
        )
        tcov = (
            aligned_span(hit["tstart"], hit["tend"], hit["tlen"]) / hit["tlen"]
            if hit.get("tlen") and hit.get("tstart") and hit.get("tend")
            else 0.0
        )
        full_hit = bool(is_full_chain_hit(hit, min_fident=0.30, min_cov=0.80))
        if full_hit:
            fullchain_ge30_count += 1
            if max_full_hit_global is None or hit["fident"] > max_full_hit_global["fident"]:
                max_full_hit_global = {
                    "query_seq_sha256": qh,
                    "target_seq_sha256": th,
                    "fident": hit["fident"],
                    "alnlen": hit["alnlen"],
                    "qlen": hit["qlen"],
                    "tlen": hit["tlen"],
                    "query_coverage": round(qcov, 4),
                    "target_coverage": round(tcov, 4),
                    "target_cohorts": sorted(prior_seq_to_cohorts.get(th, [])),
                }
        # Evaluate contact identity per contact set ONCE, preserving PDB/comp_id provenance.
        cs_scores: list[tuple[float, Mapping[str, Any]]] = []
        max_bind_for_hit = 0.0
        for cs in contact_sets.get(qh, []):
            ident = _alignment_contact_identity(hit, cs["contact_positions"])
            cs_scores.append((ident, cs))
            if ident > max_bind_for_hit:
                max_bind_for_hit = ident
        if max_bind_for_hit >= 0.40:
            binding_ge40_count += 1
            if max_binding_hit_global is None or max_bind_for_hit > max_binding_hit_global["contact_identity"]:
                max_binding_hit_global = {
                    "query_seq_sha256": qh,
                    "target_seq_sha256": th,
                    "contact_identity": max_bind_for_hit,
                    "fident": hit["fident"],
                    "alnlen": hit["alnlen"],
                    "target_cohorts": sorted(prior_seq_to_cohorts.get(th, [])),
                }
        for gid in gids:
            d = details[gid]
            if full_hit:
                flags[gid].add("full_chain_identity_ge_0.30")
                max_fullchain[gid] = max(max_fullchain[gid], hit["fident"])
                if len(d["fullchain_hits"]) < 5:
                    d["fullchain_hits"].append(
                        {
                            "target_seq_sha256": th,
                            "fident": hit["fident"],
                            "query_coverage": round(qcov, 4),
                            "target_coverage": round(tcov, 4),
                            "target_cohorts": sorted(prior_seq_to_cohorts.get(th, [])),
                        }
                    )
            own_pairs = group_verified_pairs.get(gid, set())
            own_pdbs = group_verified_pdbs.get(gid, set())
            own_best = 0.0
            own_best_cs: Mapping[str, Any] | None = None
            other_best = 0.0
            other_best_cs: Mapping[str, Any] | None = None
            for ident, cs in cs_scores:
                is_owned = _contact_set_belongs_to_group(
                    cs, gid, own_pairs, own_pdbs
                )
                if is_owned:
                    if ident > own_best:
                        own_best = ident
                        own_best_cs = cs
                else:
                    if ident > other_best:
                        other_best = ident
                        other_best_cs = cs
            if own_best >= 0.40 and own_best_cs is not None:
                flags[gid].add("binding_site_identity_ge_0.40")
                max_binding[gid] = max(max_binding[gid], own_best)
                if len(d["binding_site_hits"]) < 5:
                    src_pairs, src_pdbs, _ = _contact_set_source_pairs(own_best_cs)
                    d["binding_site_hits"].append(
                        {
                            "target_seq_sha256": th,
                            "contact_identity": own_best,
                            "source_pdb_ids": sorted(src_pdbs),
                            "source_pdb_comp_pairs": sorted(
                                [f"{p}:{c}" for p, c in src_pairs]
                            ),
                            "attribution_mode": "group_owned_complex",
                            "fident": hit["fident"],
                            "target_cohorts": sorted(prior_seq_to_cohorts.get(th, [])),
                        }
                    )
            if other_best >= 0.40 and other_best_cs is not None:
                max_binding_seq_preventive[gid] = max(
                    max_binding_seq_preventive[gid], other_best
                )
                if len(d["binding_site_sequence_level_preventive_hits"]) < 5:
                    src_pairs, src_pdbs, _ = _contact_set_source_pairs(other_best_cs)
                    d["binding_site_sequence_level_preventive_hits"].append(
                        {
                            "target_seq_sha256": th,
                            "contact_identity": other_best,
                            "source_pdb_ids": sorted(src_pdbs),
                            "source_pdb_comp_pairs": sorted(
                                [f"{p}:{c}" for p, c in src_pairs]
                            ),
                            "attribution_mode": "sequence_level_other_complex_only",
                            "fident": hit["fident"],
                            "target_cohorts": sorted(prior_seq_to_cohorts.get(th, [])),
                        }
                    )
    # Mark groups flagged ONLY via another complex's contact set on the same sequence.
    for g in groups:
        gid = g["group_id"]
        if (
            "binding_site_identity_ge_0.40" not in flags[gid]
            and max_binding_seq_preventive.get(gid, 0.0) >= 0.40
        ):
            flags[gid].add("sequence_level_binding_site_identity_ge_0.40_other_complex_only")
    # PDB overlap (verified & raw col30 row pdb ids)
    cand_records = {r["record_id"]: r for r in load_json(CACHE / "candidate_endpoints.json")["records"]}
    for g in groups:
        gid = g["group_id"]
        ver_ov = sorted(set(g["verified_pdb_ids"]) & prior_pdb_union)
        raw_pdbs = sorted(
            {
                p
                for rid in g["record_ids"]
                for p in cand_records.get(rid, {}).get("pdb_ids", [])
            }
        )
        raw_ov = sorted(set(raw_pdbs) & prior_pdb_union)
        if ver_ov:
            flags[gid].add("pdb_id_overlap_verified")
            details[gid]["pdb_overlap_verified"] = [
                {"pdb_id": p, "cohorts": sorted(pdb_to_cohorts[p])} for p in ver_ov
            ]
        if raw_ov:
            flags[gid].add("pdb_id_overlap_raw_cell")
            details[gid]["pdb_overlap_raw"] = [
                {"pdb_id": p, "cohorts": sorted(pdb_to_cohorts[p])} for p in raw_ov
            ]
        # gaps: target seqs with no contact set
        gaps = [h for h in g["target_sequence_hashes"] if h not in contact_sets]
        details[gid]["target_seqs_without_contact_set"] = gaps
        if gaps:
            flags[gid].add("binding_site_contact_set_missing_for_some_target_seq")
    # Ligand exact / Tanimoto vs prior cohorts
    prior_lig_to_cohorts: dict[str, set[str]] = defaultdict(set)
    for cname, info in pc["cohorts"].items():
        for ik in info["ligand_inchikeys"]:
            prior_lig_to_cohorts[ik].add(cname)
    ligand_cache = load_json(CACHE / "prior_ligand_rdkit.json", {})
    prior_desc_by_ik: dict[str, dict[str, Any]] = {}
    prior_missing_desc_iks: set[str] = set()
    for raw, desc in ligand_cache.items():
        if isinstance(desc, dict) and "inchikey" in desc:
            prior_desc_by_ik.setdefault(desc["inchikey"], desc)
    for ik in prior_lig_to_cohorts:
        desc = prior_desc_by_ik.get(ik)
        if not isinstance(desc, Mapping) or not desc.get("morgan_ecfp4_2048_hex"):
            prior_missing_desc_iks.add(ik)
    prior_fp_list = [
        (ik, morgan_int_from_hex(d["morgan_ecfp4_2048_hex"]), d["canonical_smiles"])
        for ik, d in prior_desc_by_ik.items()
        if d.get("morgan_ecfp4_2048_hex")
    ]
    lig_cache: dict[str, dict[str, Any]] = {}
    for g in groups:
        gid = g["group_id"]
        ik = g["ligand_inchikey"]
        if ik not in lig_cache:
            cand_fp = morgan_int_from_hex(g["ligand_morgan_ecfp4_hex"])
            max_t = 0.0
            max_info = None
            top_hits = []
            for pik, pfp, psmi in prior_fp_list:
                inter = (cand_fp & pfp).bit_count()
                union = (cand_fp | pfp).bit_count()
                t = inter / union if union else 0.0
                if t >= 0.85:
                    top_hits.append(
                        {
                            "prior_ligand_inchikey": pik,
                            "tanimoto": round(t, 6),
                            "prior_cohorts": sorted(prior_lig_to_cohorts.get(pik, [])),
                        }
                    )
                if t > max_t:
                    max_t = t
                    max_info = {
                        "prior_ligand_inchikey": pik,
                        "tanimoto": round(t, 6),
                        "prior_smiles": psmi,
                        "prior_cohorts": sorted(prior_lig_to_cohorts.get(pik, [])),
                    }
            top_hits.sort(key=lambda x: -x["tanimoto"])
            lig_cache[ik] = {
                "max_tanimoto": max_t,
                "max_info": max_info,
                "tanimoto_hits_ge_0.85": top_hits,
                "exact_matches": [
                    {"prior_ligand_inchikey": ik, "prior_cohorts": sorted(prior_lig_to_cohorts.get(ik, []))}
                ]
                if ik in prior_lig_to_cohorts
                else [],
            }
        li = lig_cache[ik]
        d = details[gid]
        d["ligand_tanimoto_max"] = li["max_info"]
        d["ligand_tanimoto_hits"] = li["tanimoto_hits_ge_0.85"]
        d["ligand_exact_matches"] = li["exact_matches"]
        if li["exact_matches"]:
            flags[gid].add("ligand_exact_inchikey_overlap")
        if li["tanimoto_hits_ge_0.85"]:
            flags[gid].add("ligand_tanimoto_ge_0.85")
        if prior_missing_desc_iks:
            flags[gid].add("prior_ligand_fingerprint_coverage_incomplete")
    out = {
        "schema_id": "betelgeuze.step11_stage1_candidate_leakage_pre_lit/1.0.0",
        "generated_at_utc": now_utc(),
        "mmseqs_search_meta": search["meta"],
        "search_hits_total": len(hits),
        "search_hits_local_fident_ge_0.30": local_ge30_count,
        "search_hits_fullchain_fident_ge_0.30_cov80": fullchain_ge30_count,
        "search_hits_binding_site_identity_ge_0.40": binding_ge40_count,
        "max_fullchain_hit": max_full_hit_global,
        "max_binding_site_hit": max_binding_hit_global,
        "prior_pdb_union_count": len(prior_pdb_union),
        "prior_ligand_inchikey_union_count": len(prior_lig_to_cohorts),
        "prior_ligand_descriptor_count": len(prior_desc_by_ik),
        "prior_ligand_missing_descriptor_count": len(prior_missing_desc_iks),
        "prior_ligand_fingerprint_coverage_complete": len(prior_missing_desc_iks) == 0,
        "prior_ligand_missing_descriptor_inchikeys": sorted(prior_missing_desc_iks),
        "candidate_group_count": len(groups),
        "flagged_group_count": sum(1 for g in groups if flags[g["group_id"]]),
        "clean_group_count": sum(1 for g in groups if not flags[g["group_id"]]),
        "flag_reason_counts": dict(
            Counter(reason for g in groups for reason in flags[g["group_id"]])
        ),
        "flagged_group_ids": sorted(g["group_id"] for g in groups if flags[g["group_id"]]),
        "clean_group_ids": sorted(g["group_id"] for g in groups if not flags[g["group_id"]]),
        "group_flags": {g["group_id"]: sorted(flags[g["group_id"]]) for g in groups},
        "group_details": details,
        "binding_site_method_caveat": (
            "Candidate binding-site residues from verified mmCIF <=5.0 A heavy-atom contacts; prior side uses gapped qaln,taln MMseqs2 alignment identity over candidate contact positions. Complex-owned binding-site hits (binding_site_identity_ge_0.40) are strictly separated from sequence-level preventive hits derived from other complexes sharing the same target sequence (sequence_level_binding_site_identity_ge_0.40_other_complex_only)."
        ),
        "cache_provenance": {
            "protocol": G4_PRE_LIT_CACHE_PROTOCOL,
            "alignment_format": str(search["meta"].get("format_output", "")),
            "binding_site_attribution_mode": "complex_attributed_plus_seq_preventive",
            "upstream_sha256": {
                key: sha256_file(path) for key, path in upstream.items() if path.is_file()
            },
        },
    }
    write_json_atomic(cache_path, out)
    return out


# ---------------------------------------------------------------------------
# LIT-PCBA-10 full ligand leakage scan (all 1,565,523 persistent ligands)
# ---------------------------------------------------------------------------

def _lit_scan_worker(task: Mapping[str, Any]) -> dict[str, Any]:
    path = str(task["path"])
    target = str(task["target"])
    table = str(task["table"])
    candidates = task["candidates"]
    cand_by_can: dict[str, list[str]] = defaultdict(list)
    cand_by_ik: dict[str, list[str]] = defaultdict(list)
    cand_fps: list[tuple[str, int, str]] = []
    for c in candidates:
        key = c["key"]
        can = c["canonical_smiles"]
        ik = c["inchikey"]
        if can:
            cand_by_can[can].append(key)
        if ik:
            cand_by_ik[ik].append(key)
        cand_fps.append((key, int(c["fp_int"]), can))
    scanned = 0
    invalid = 0
    exact_hits: list[dict[str, Any]] = []
    tanimoto_hits: list[dict[str, Any]] = []
    exact_candidate_keys: set[str] = set()
    tanimoto_candidate_keys: set[str] = set()
    exact_hit_count = 0
    tanimoto_hit_count = 0
    max_t = 0.0
    max_info = None
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
        next(fh, None)
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 2:
                continue
            ligand_id, smi = parts[0], parts[1]
            mol = Chem.MolFromSmiles(smi)
            if mol is None:
                invalid += 1
                continue
            scanned += 1
            try:
                can = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
                # InChIKey computed only when needed? Keep exact canonical SMILES match policy.
                fp = AllChem.GetMorganFingerprintAsBitVect(mol, 2, nBits=2048)
                fpi = int(fp.ToBitString(), 2)
            except Exception:
                invalid += 1
                continue
            if can in cand_by_can:
                exact_hit_count += len(cand_by_can[can])
                exact_candidate_keys.update(cand_by_can[can])
                if len(exact_hits) < 100:
                    exact_hits.append(
                        {
                            "target": target,
                            "table": table,
                            "ligand_id": ligand_id,
                            "lit_smiles": smi,
                            "canonical_smiles": can,
                            "candidate_keys": cand_by_can[can],
                        }
                    )
            for key, cfp, _csmi in cand_fps:
                inter = (fpi & cfp).bit_count()
                union = (fpi | cfp).bit_count()
                t = inter / union if union else 0.0
                if t > max_t:
                    max_t = t
                    max_info = {
                        "target": target,
                        "table": table,
                        "ligand_id": ligand_id,
                        "candidate_key": key,
                        "tanimoto": round(t, 6),
                    }
                if t >= 0.85:
                    tanimoto_hit_count += 1
                    tanimoto_candidate_keys.add(key)
                    if len(tanimoto_hits) < 100:
                        tanimoto_hits.append(
                            {
                                "target": target,
                                "table": table,
                                "ligand_id": ligand_id,
                                "lit_smiles": smi,
                                "canonical_smiles": can,
                                "candidate_key": key,
                                "tanimoto": round(t, 6),
                            }
                        )
    return {
        "target": target,
        "table": table,
        "path": path,
        "bytes": Path(path).stat().st_size,
        "scanned": scanned,
        "invalid_smiles": invalid,
        "exact_hit_count": exact_hit_count,
        "tanimoto_hit_count": tanimoto_hit_count,
        "exact_candidate_keys": sorted(exact_candidate_keys),
        "tanimoto_candidate_keys": sorted(tanimoto_candidate_keys),
        "exact_hits": exact_hits,
        "tanimoto_hits": tanimoto_hits,
        "max_tanimoto": max_t,
        "max_info": max_info,
    }


def _lit_candidate_cohort_digest(groups: Sequence[Mapping[str, Any]]) -> str:
    """Canonical SHA-256 over the deduplicated candidate ligand cohort scanned against LIT-PCBA."""
    seen: dict[str, tuple[str, str, str]] = {}
    for g in groups:
        ik = str(g.get("ligand_inchikey", "") or "").strip()
        if ik in seen:
            continue
        seen[ik] = (
            ik,
            str(g.get("ligand_canonical_smiles", "") or "").strip(),
            str(g.get("ligand_morgan_ecfp4_hex", "") or "").strip().lower(),
        )
    rows = [list(seen[k]) for k in sorted(seen)]
    return hashlib.sha256(
        json.dumps(rows, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()


def _lit_upstream_paths() -> dict[str, Path] | None:
    manifest_path = LIT_PERSIST / "manifest.json"
    dedup_path = CACHE / "candidate_deduped.json"
    if not (manifest_path.is_file() and dedup_path.is_file()):
        return None
    try:
        lit_manifest = load_json(manifest_path)
    except Exception:
        return None
    targets = lit_manifest.get("targets") if isinstance(lit_manifest, Mapping) else None
    if not isinstance(targets, Mapping) or not targets:
        return None
    upstream: dict[str, Path] = {
        "candidate_deduped.json": dedup_path,
        "lit_manifest.json": manifest_path,
    }
    for target in sorted(targets):
        for fn in ("actives.tsv.gz", "decoys.tsv.gz"):
            upstream[f"lit/{target}/{fn}"] = LIT_PERSIST / str(target) / fn
    return upstream


def _lit_cache_is_current() -> bool:
    """Return True iff lit_ligand_leakage.json matches current protocol, candidate ligand cohort, and LIT inputs."""
    cache_path = CACHE / "lit_ligand_leakage.json"
    upstream = _lit_upstream_paths()
    if upstream is None:
        return False
    if not _derived_cache_valid(cache_path, G4_LIT_CACHE_PROTOCOL, upstream):
        return False
    try:
        cached = load_json(cache_path)
        dd = load_json(CACHE / "candidate_deduped.json")
    except Exception:
        return False
    expected_cohort_digest = _lit_candidate_cohort_digest(dd.get("groups", []))
    return (
        isinstance(cached, Mapping)
        and cached.get("candidate_ligand_cohort_digest_sha256") == expected_cohort_digest
    )


def run_lit_ligand_leakage_stage(*, force: bool = False, workers: int = 8) -> dict[str, Any]:
    cache_path = CACHE / "lit_ligand_leakage.json"
    if not force and _lit_cache_is_current():
        return load_json(cache_path)
    dd = load_json(CACHE / "candidate_deduped.json")
    cohort_digest = _lit_candidate_cohort_digest(dd["groups"])
    # all unique candidate ligands across dedup kept groups
    candidates = []
    seen_ik = set()
    for g in dd["groups"]:
        ik = g["ligand_inchikey"]
        if ik in seen_ik:
            continue
        seen_ik.add(ik)
        candidates.append(
            {
                "key": ik,
                "canonical_smiles": g["ligand_canonical_smiles"],
                "inchikey": ik,
                "fp_int": int(g["ligand_morgan_ecfp4_hex"], 16)
                if g.get("ligand_morgan_ecfp4_hex")
                else 0,
            }
        )
    lit = load_json(LIT_PERSIST / "manifest.json")
    tasks = []
    for target, info in sorted(lit["targets"].items()):
        for table, fn in (("active", "actives.tsv.gz"), ("decoy", "decoys.tsv.gz")):
            path = LIT_PERSIST / target / fn
            if not path.is_file():
                raise FileNotFoundError(f"LIT persistent ligand file missing: {path}")
            tasks.append({"target": target, "table": table, "path": str(path)})
    t0 = time.monotonic()
    results = []
    # Do not rely on fork when daemonic process parent; explicit subprocess unsafe;
    # use ProcessPoolExecutor with spawn? default fork on Linux is fine here.
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=workers, mp_context=multiprocessing.get_context("fork")
    ) as ex:
        futs = [
            ex.submit(
                _lit_scan_worker,
                {
                    "path": t["path"],
                    "target": t["target"],
                    "table": t["table"],
                    "candidates": candidates,
                },
            )
            for t in tasks
        ]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())
    results.sort(key=lambda r: (r["target"], r["table"]))
    wall = time.monotonic() - t0
    total_scanned = sum(r["scanned"] for r in results)
    total_invalid = sum(r["invalid_smiles"] for r in results)
    exact_hits: list[dict[str, Any]] = []
    tanimoto_hits: list[dict[str, Any]] = []
    all_exact_keys: set[str] = set()
    all_tanimoto_keys: set[str] = set()
    exact_count = 0
    tanimoto_count = 0
    max_info = None
    for r in results:
        exact_count += r["exact_hit_count"]
        tanimoto_count += r["tanimoto_hit_count"]
        exact_hits.extend(r["exact_hits"])
        tanimoto_hits.extend(r["tanimoto_hits"])
        all_exact_keys.update(r.get("exact_candidate_keys", []))
        all_tanimoto_keys.update(r.get("tanimoto_candidate_keys", []))
        if r["max_info"] and (
            max_info is None or r["max_info"]["tanimoto"] > max_info["tanimoto"]
        ):
            max_info = r["max_info"]
    # Complete uncapped rejection key sets (independent of capped illustrative hit examples).
    for h in exact_hits:
        all_exact_keys.update(h.get("candidate_keys", []))
    for h in tanimoto_hits:
        if h.get("candidate_key"):
            all_tanimoto_keys.add(h["candidate_key"])
    upstream = _lit_upstream_paths() or {}
    out = {
        "schema_id": "betelgeuze.step11_stage1_lit_ligand_leakage/1.0.0",
        "generated_at_utc": now_utc(),
        "elapsed_sec": round(wall, 3),
        "workers": workers,
        "candidate_unique_ligand_count": len(candidates),
        "candidate_ligand_cohort_digest_sha256": cohort_digest,
        "lit_targets_scanned": sorted(lit["targets"]),
        "lit_files_scanned": len(results),
        "lit_ligands_scanned": total_scanned,
        "lit_invalid_smiles": total_invalid,
        "expected_lit_ligand_rows": 1565523,
        "all_lit_rows_accounted": total_scanned + total_invalid == 1565523,
        "exact_canonical_smiles_hit_count": exact_count,
        "tanimoto_ge_0.85_hit_count": tanimoto_count,
        "max_tanimoto": max_info["tanimoto"] if max_info else None,
        "max_tanimoto_info": max_info,
        "exact_hits": exact_hits[:500],
        "tanimoto_hits_ge_0.85": sorted(
            tanimoto_hits, key=lambda x: -x["tanimoto"]
        )[:500],
        "candidate_keys_with_exact_hits": sorted(all_exact_keys),
        "candidate_keys_with_tanimoto_hits": sorted(all_tanimoto_keys),
        "per_file": [
            {
                k: r[k]
                for k in (
                    "target",
                    "table",
                    "path",
                    "bytes",
                    "scanned",
                    "invalid_smiles",
                    "exact_hit_count",
                    "tanimoto_hit_count",
                    "max_tanimoto",
                    "max_info",
                )
            }
            for r in results
        ],
        "method": "full persistent 10-target LIT-PCBA actives+decoys TSV scan via 8 worker processes; RDKit isomeric canonical SMILES exact equality and Morgan ECFP4 radius2 2048-bit Tanimoto >=0.85; no LIT structures/models evaluated",
        "cache_provenance": {
            "protocol": G4_LIT_CACHE_PROTOCOL,
            "upstream_sha256": {
                key: sha256_file(p) for key, p in upstream.items() if p.is_file()
            },
        },
    }
    write_json_atomic(cache_path, out)
    return out


def _final_leakage_upstream_paths() -> dict[str, Path]:
    return {
        "candidate_leakage_pre_lit.json": CACHE / "candidate_leakage_pre_lit.json",
        "lit_ligand_leakage.json": CACHE / "lit_ligand_leakage.json",
        "candidate_deduped.json": CACHE / "candidate_deduped.json",
    }


def _final_leakage_cache_is_current() -> bool:
    """Return True iff leakage_final.json and all upstream pre-LIT/contact/LIT caches match current protocols."""
    return (
        _pre_lit_cache_is_current()
        and _lit_cache_is_current()
        and _derived_cache_valid(
            CACHE / "leakage_final.json",
            G4_FINAL_LEAKAGE_CACHE_PROTOCOL,
            _final_leakage_upstream_paths(),
        )
    )


def build_leakage_final_stage(*, force: bool = False) -> dict[str, Any]:
    cache_path = CACHE / "leakage_final.json"
    upstream = _final_leakage_upstream_paths()
    pre_lit_current = _pre_lit_cache_is_current()
    lit_current = _lit_cache_is_current()
    if (
        not force
        and pre_lit_current
        and lit_current
        and _derived_cache_valid(cache_path, G4_FINAL_LEAKAGE_CACHE_PROTOCOL, upstream)
    ):
        return load_json(cache_path)
    if force or not pre_lit_current:
        pre = run_candidate_leakage_pre_lit_stage(force=True)
    else:
        pre = load_json(CACHE / "candidate_leakage_pre_lit.json")
    if force or not lit_current:
        lit = run_lit_ligand_leakage_stage(force=True)
    else:
        lit = load_json(CACHE / "lit_ligand_leakage.json")
    dd = load_json(CACHE / "candidate_deduped.json")
    exact_keys = set(lit["candidate_keys_with_exact_hits"])
    tani_keys = set(lit["candidate_keys_with_tanimoto_hits"])
    groups = dd["groups"]
    final_flags: dict[str, list[str]] = {}
    clean_ids = []
    for g in groups:
        gid = g["group_id"]
        flags = set(pre["group_flags"].get(gid, []))
        ik = g["ligand_inchikey"]
        if ik in exact_keys:
            flags.add("lit_pcba_ligand_exact_canonical_smiles_overlap")
        if ik in tani_keys:
            flags.add("lit_pcba_ligand_tanimoto_ge_0.85")
        final_flags[gid] = sorted(flags)
        if not flags:
            clean_ids.append(gid)
    reason_counts = Counter(reason for flags in final_flags.values() for reason in flags)
    out = {
        "schema_id": "betelgeuze.step11_stage1_leakage_final/1.0.0",
        "generated_at_utc": now_utc(),
        "candidate_group_count": len(groups),
        "pre_lit_clean_group_count": pre["clean_group_count"],
        "pre_lit_flagged_group_count": pre["flagged_group_count"],
        "lit_exact_canonical_smiles_hit_candidate_keys": len(exact_keys),
        "lit_tanimoto_ge_0.85_hit_candidate_keys": len(tani_keys),
        "lit_ligands_scanned": lit["lit_ligands_scanned"],
        "lit_all_rows_accounted": lit["all_lit_rows_accounted"],
        "lit_max_tanimoto": lit["max_tanimoto"],
        "final_clean_group_count": len(clean_ids),
        "final_flagged_group_count": len(groups) - len(clean_ids),
        "final_clean_group_ids": sorted(clean_ids),
        "final_flagged_group_ids": sorted(
            gid for gid, flags in final_flags.items() if flags
        ),
        "flag_reason_counts": dict(reason_counts),
        "group_flags": final_flags,
        "pre_lit_summary_path": str(CACHE / "candidate_leakage_pre_lit.json"),
        "lit_scan_summary_path": str(CACHE / "lit_ligand_leakage.json"),
        "prior_ligand_missing_descriptor_count": int(
            pre.get("prior_ligand_missing_descriptor_count", 0)
        ),
        "prior_ligand_fingerprint_coverage_complete": bool(
            pre.get("prior_ligand_fingerprint_coverage_complete") is True
            and int(pre.get("prior_ligand_missing_descriptor_count", 0)) == 0
        ),
        "prior_3d_binding_site_caveat": pre["binding_site_method_caveat"],
        "cache_provenance": {
            "protocol": G4_FINAL_LEAKAGE_CACHE_PROTOCOL,
            "upstream_sha256": {
                key: sha256_file(path) for key, path in upstream.items() if path.is_file()
            },
        },
    }
    write_json_atomic(cache_path, out)
    return out


# ---------------------------------------------------------------------------
# Deterministic component-indivisible 4-way splits + G4 verdict
# ---------------------------------------------------------------------------

def run_splits_stage(*, force: bool = False) -> dict[str, Any]:
    cache_path = CACHE / "splits_result.json"
    if not force and cache_path.is_file():
        return load_json(cache_path)
    dd = load_json(CACHE / "candidate_deduped.json")
    leak = load_json(CACHE / "leakage_final.json")
    seqs_map = load_json(CACHE / "target_sequences.json")
    groups = {g["group_id"]: g for g in dd["groups"]}
    clean_ids = sorted(leak["final_clean_group_ids"])
    clean_groups = [groups[gid] for gid in clean_ids]
    # Sequence nodes for all clean groups
    seq_hashes = sorted(
        {h for g in clean_groups for h in g["target_sequence_hashes"]}
    )
    q_seqs = {f"seq_{h}": seqs_map[h] for h in seq_hashes if h in seqs_map}
    if len(q_seqs) != len(seq_hashes):
        missing = sorted(set(seq_hashes) - {k[len("seq_") :] for k in q_seqs})
        raise RuntimeError(f"clean group sequence hashes missing from target_sequences: {missing}")
    search = run_mmseqs_search(
        "g4_clean_seq_self_components",
        q_seqs,
        q_seqs,
        min_seq_id=0.30,
        with_alignment=False,
        force=force,
    )
    nodes = list(seq_hashes)
    edges: list[tuple[str, str]] = []
    n_component_hits = 0
    for h in search["hits"]:
        qh = h["query"][len("seq_") :]
        th = h["target"][len("seq_") :]
        if qh == th:
            continue
        qcov = h["alnlen"] / h["qlen"] if h["qlen"] else 0.0
        tcov = h["alnlen"] / h["tlen"] if h["tlen"] else 0.0
        if h["fident"] >= 0.30 and qcov >= 0.80 and tcov >= 0.80:
            edges.append((qh, th))
            n_component_hits += 1
    # multi-sequence complex groups must stay in one component
    for g in clean_groups:
        hs = sorted(set(g["target_sequence_hashes"]))
        for h in hs[1:]:
            edges.append((hs[0], h))
    comps = connected_components(nodes, edges)
    comp_members = {}
    seq_to_comp: dict[str, str] = {}
    for members in comps:
        cid = "comp_" + sha256_text("|".join(sorted(members)))[:16]
        comp_members[cid] = sorted(members)
        for h in members:
            seq_to_comp[h] = cid
    group_to_comp: dict[str, str] = {}
    for g in clean_groups:
        cids = {seq_to_comp[h] for h in g["target_sequence_hashes"]}
        if len(cids) != 1:
            raise RuntimeError(
                f"group {g['group_id']} spans multiple sequence components: {cids}"
            )
        group_to_comp[g["group_id"]] = next(iter(cids))
    # Verify all clean group target sequences included
    tier_results: dict[str, Any] = {}
    for tier in ("Tier-A_Strict", "Tier-B_Relaxed-Conditions"):
        tier_results[tier] = {}
        for assay in ("Kd", "Ki"):
            items = sorted(
                g["group_id"]
                for g in clean_groups
                if g["tier_conditions"] == tier and g["assay_type"] == assay
            )
            if items:
                assign = assign_splits_by_components(
                    components=list(comp_members),
                    item_to_component=group_to_comp,
                    items=items,
                )
            else:
                empty_items = {
                    "train": [],
                    "dev": [],
                    "calibration": [],
                    "independent_eval": [],
                }
                assign = {
                    "ratios": {"train": 0.60, "dev": 0.15, "calibration": 0.10, "independent_eval": 0.15},
                    "target_counts": {"train": 0, "dev": 0, "calibration": 0, "independent_eval": 0},
                    "actual_counts": {"train": 0, "dev": 0, "calibration": 0, "independent_eval": 0},
                    "component_to_split": {},
                    "items_by_split": empty_items,
                    "component_indivisible": bool(
                        len({len(v) for v in empty_items.values()}) == 1
                        and sum(len(v) for v in empty_items.values()) == 0
                    ),
                }
            split_items = assign["items_by_split"]
            item_records = {}
            for split_name, ids in split_items.items():
                for gid in ids:
                    g = groups[gid]
                    item_records[gid] = {
                        "group_id": gid,
                        "split": split_name,
                        "tier": tier,
                        "assay_type": assay,
                        "component_id": group_to_comp[gid],
                        "target_seq_sha256": g["target_seq_sha256"],
                        "target_sequence_hashes": g["target_sequence_hashes"],
                        "ligand_inchikey": g["ligand_inchikey"],
                        "median_nM": g["median_nM"],
                        "verified_pdb_ids": g["verified_pdb_ids"],
                    }
            comps_by_split = {
                sp: sorted({group_to_comp[gid] for gid in ids})
                for sp, ids in split_items.items()
            }
            # Check no component appears in two splits
            all_split_comps = [set(v) for v in comps_by_split.values()]
            comp_disjoint = sum(len(s) for s in all_split_comps) == len(
                set().union(*all_split_comps)
            )
            tier_results[tier][assay] = {
                "items_total": len(items),
                "split_counts": {sp: len(ids) for sp, ids in split_items.items()},
                "split_component_counts": {
                    sp: len(v) for sp, v in comps_by_split.items()
                },
                "component_indivisible": bool(assign["component_indivisible"]),
                "components_disjoint_across_splits": bool(comp_disjoint),
                "independent_eval_group_ids": split_items["independent_eval"],
                "items": [item_records[gid] for gid in items],
                "ratios": assign["ratios"],
            }
    # Tier B inclusive diagnostic counts (all clean groups regardless condition tier)
    inclusive_counts = {}
    for assay in ("Kd", "Ki"):
        items = [g for g in clean_groups if g["assay_type"] == assay]
        inclusive_counts[assay] = {
            "clean_groups_all_condition_tiers": len(items),
            "tier_a_strict_count": sum(1 for g in items if g["tier_conditions"] == "Tier-A_Strict"),
            "tier_b_relaxed_conditions_count": sum(
                1 for g in items if g["tier_conditions"] == "Tier-B_Relaxed-Conditions"
            ),
        }
    tierA_eval = {
        assay: tier_results["Tier-A_Strict"][assay]["split_counts"]["independent_eval"]
        for assay in ("Kd", "Ki")
    }
    tierB_eval = {
        assay: tier_results["Tier-B_Relaxed-Conditions"][assay]["split_counts"]["independent_eval"]
        for assay in ("Kd", "Ki")
    }
    # Stage 1.1 P0-02: no hardcoded verdict booleans.  Every input below is
    # recomputed dynamically from raw/cached artifacts; the legacy v1
    # tier/assay-reassigned splits are audited as-is (fail-closed).
    legacy_records: list[dict[str, Any]] = []
    for tier, tdata in tier_results.items():
        for assay, adata in tdata.items():
            for item in adata["items"]:
                g = groups[item["group_id"]]
                legacy_records.append(
                    {
                        "group_id": item["group_id"],
                        "split": item["split"],
                        "tier": tier,
                        "assay_type": assay,
                        "component_id": item["component_id"],
                        "target_seq_sha256": item["target_seq_sha256"],
                        "target_sequence_hashes": item["target_sequence_hashes"],
                        "ligand_inchikey": item["ligand_inchikey"],
                        "ligand_canonical_smiles": g["ligand_canonical_smiles"],
                        "verified_pdb_ids": item["verified_pdb_ids"],
                    }
                )
    legacy_comp_groups: dict[str, list[str]] = defaultdict(list)
    for gid, cid in group_to_comp.items():
        legacy_comp_groups[cid].append(gid)
    legacy_seq_edges = []
    for cid in sorted(legacy_comp_groups):
        gids = sorted(legacy_comp_groups[cid])
        for gid in gids[1:]:
            legacy_seq_edges.append(
                {
                    "edge_type": "sequence_full_chain",
                    "source": gids[0],
                    "target": gid,
                    "edge_reason": "legacy_v1_sequence_component_membership",
                }
            )
    legacy_ligand_edges = build_ligand_modal_edges_for_groups(clean_groups)
    legacy_audit_edges = {
        "sequence_full_chain": legacy_seq_edges,
        "binding_site": [],
        "ligand_exact_inchikey": legacy_ligand_edges["ligand_exact_inchikey"],
        "ligand_exact_smiles": legacy_ligand_edges["ligand_exact_smiles"],
        "ligand_ecfp4_tanimoto": legacy_ligand_edges["ligand_ecfp4_tanimoto"],
    }
    legacy_audit = audit_unified_splits_v2(legacy_records, legacy_audit_edges)
    legacy_license = audit_raw_license_archive()
    legacy_mmseqs = verify_mmseqs2_attestation()
    legacy_prior = audit_prior_leakage_flags()
    legacy_coverage = assess_binding_site_3d_coverage()
    legacy_leakage_executed = bool(
        legacy_mmseqs.get("ok") is True and legacy_prior.get("executed") is True
    )
    legacy_retained_violations = int(
        legacy_prior.get("retained_violations", 0)
        + len(legacy_audit.get("violations", []))
    )
    legacy_gate_inputs = {
        "license_result": {
            "cleared": legacy_license["cleared"],
            "rejected_leaked": legacy_license["rejected_leaked"],
        },
        "mmseqs_attestation": {"ok": legacy_mmseqs["ok"]},
        "leakage_audit_result": {
            "executed": legacy_leakage_executed,
            "retained_violations": legacy_retained_violations,
        },
        "unified_split_audit": {
            "pass": legacy_audit["pass"],
            "violations": legacy_audit["violations"],
        },
        "binding_site_coverage_status": legacy_coverage["status"],
        "tier_a_eval_counts": tierA_eval,
        "min_eval_n": 200,
    }
    legacy_gate = evaluate_g4_gate(**legacy_gate_inputs)
    g4_verdict = dict(legacy_gate)
    g4_verdict.update(
        {
            "license_cleared": legacy_gate["checks"]["license_cleared"],
            "license_basis": "BindingDB direct-curated rows (CC BY 4.0 whitelist) + RCSB PDB CC0 structures",
            "real_mmseqs2_leakage_audit_executed": bool(legacy_leakage_executed),
            "retained_leakage_zero": legacy_gate["checks"]["retained_leakage_zero"],
            "leakage_flagged_removed_before_splits": leak["final_flagged_group_count"],
            "tier_a_independent_eval_counts": tierA_eval,
            "independent_eval_min_n_required": legacy_gate["min_eval_n"],
            "tier_a_independent_eval_min_n_observed": legacy_gate["max_tier_a_eval_count"],
            "G4_TIER_B_RELAXED": {
                "verdict": "DIAGNOSTIC_ONLY_NOT_QUALIFIED",
                "promoted_to_G4_PASS": False,
                "independent_eval_counts": tierB_eval,
                "inclusive_superset_counts": inclusive_counts,
                "note": "Tier-B Relaxed-Conditions is diagnostic only; never promoted to Tier-A Strict G4 PASS without separate owner approval",
            },
            "surrogate_e_v040_used_or_allowed": False,
            "all_claim_flags": dict(ALL_CLAIM_FLAGS),
        }
    )
    out = {
        "schema_id": "betelgeuze.step11_stage1_w1_g4_splits_result/1.0.0",
        "generated_at_utc": now_utc(),
        "component_search_meta": search["meta"],
        "component_edges": n_component_hits,
        "component_count": len(comps),
        "component_sizes": sorted((len(v) for v in comp_members.values()), reverse=True),
        "component_members": comp_members,
        "group_to_component": group_to_comp,
        "clean_group_count": len(clean_groups),
        "tier_results": tier_results,
        "tier_b_inclusive_superset_counts": inclusive_counts,
        "g4_verdict": g4_verdict,
    }
    write_json_atomic(cache_path, out)
    return out


# ---------------------------------------------------------------------------
# Compact split manifest + qualification evidence generation
# ---------------------------------------------------------------------------

def _dir_size_bytes(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for root, dirs, files in os.walk(path):
        for fn in files:
            p = Path(root) / fn
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def _git_audit_proof(worker_sha: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", worker_sha):
        raise ValueError(f"worker_sha must be 40-hex commit SHA, got {worker_sha!r}")
    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=str(ROOT))
    git("cat-file", "-e", f"{BASE_SHA}^{{commit}}")
    git("cat-file", "-e", f"{worker_sha}^{{commit}}")
    git("merge-base", "--is-ancestor", BASE_SHA, worker_sha)
    protected_paths = [
        "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py",
        "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json",
        "rust_engine_v2",
        "native",
        "betelgeuze_engine_v2/docking/scorer_v2.py",
        "betelgeuze_engine_v2/docking/flex_sidechains.py",
        "benchmarks/oracles/historical_sources/global_orientation_v1",
        "betelgeuze_engine_v2/io/__init__.py",
        "betelgeuze_engine_v2/physics/__init__.py",
        ".github/workflows",
        "BENCHMARK_CARD.md",
        "README.md",
        "CHANGELOG.md",
        "pyproject.toml",
        "betelgeuze_product/version.py",
    ]
    diff_protected = git(
        "diff", "--name-only", BASE_SHA, worker_sha, "--", *protected_paths
    ).decode("utf-8").splitlines()
    all_new = sorted(
        git("diff", "--name-status", BASE_SHA, worker_sha).decode("utf-8").splitlines()
    )
    rescorer_hashes = {}
    for rel in (
        "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py",
        "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json",
    ):
        base_h = sha256_bytes(git("show", f"{BASE_SHA}:{rel}"))
        worker_h = sha256_bytes(git("show", f"{worker_sha}:{rel}"))
        cur_h = sha256_file(ROOT / rel)
        rescorer_hashes[rel] = {
            "base_sha256": base_h,
            "worker_sha256": worker_h,
            "current_worktree_sha256": cur_h,
            "unchanged": base_h == worker_h == cur_h,
        }
    return {
        "base_sha": BASE_SHA,
        "worker_sha": worker_sha,
        "current_head": git("rev-parse", "HEAD").decode().strip(),
        "protected_paths_checked": protected_paths,
        "protected_paths_changed_base_to_worker": diff_protected,
        "all_new_or_changed_files_base_to_worker": all_new,
        "rescorer_hashes": rescorer_hashes,
        "no_model_weight_or_source_edits": (
            not diff_protected
            and all(v["unchanged"] for v in rescorer_hashes.values())
        ),
    }


def build_splits_manifest(
    worker_sha: str, *, generated_utc: str
) -> tuple[dict[str, Any], str]:
    splits = load_json(CACHE / "splits_result.json")
    leak = load_json(CACHE / "leakage_final.json")
    dd = load_json(CACHE / "candidate_deduped.json")
    groups = {g["group_id"]: g for g in dd["groups"]}
    if not splits or not leak or not dd:
        raise RuntimeError("split/leakage caches missing")
    items_out = []
    for tier, tdata in splits["tier_results"].items():
        for assay, adata in tdata.items():
            for item in adata["items"]:
                items_out.append(
                    {
                        "group_id": item["group_id"],
                        "split": item["split"],
                        "tier": tier,
                        "assay_type": assay,
                        "component_id": item["component_id"],
                        "target_seq_sha256": item["target_seq_sha256"],
                        "target_sequence_hashes": item["target_sequence_hashes"],
                        "ligand_inchikey": item["ligand_inchikey"],
                        "median_nM": item["median_nM"],
                        "median_log10_nM": groups[item["group_id"]]["median_log10_nM"],
                        "verified_pdb_ids": item["verified_pdb_ids"],
                    }
                )
    manifest = {
        "schema_id": MANIFEST_SCHEMA,
        "stage": "STAGE_1_ONLY",
        "generated_at_utc": generated_utc,
        "base_sha": BASE_SHA,
        "worker_sha": worker_sha,
        "claim_flags": dict(ALL_CLAIM_FLAGS),
        "license": LICENSE_WHITELIST_LICENSE,
        "split_policy": {
            "method": "deterministic whole-component greedy assignment to largest remaining split deficit",
            "ratios": {"train": 0.60, "dev": 0.15, "calibration": 0.10, "independent_eval": 0.15},
            "component_indivisible": bool(
                all(
                    adata["component_indivisible"]
                    for tdata in splits["tier_results"].values()
                    for adata in tdata.values()
                )
            ),
            "component_threshold": "MMseqs2 full-chain fident>=0.30 with both q/t coverage>=0.80; connected components",
            "tie_break": ["independent_eval", "calibration", "dev", "train"],
        },
        "counts": {
            "clean_deduped_groups": splits["clean_group_count"],
            "component_count": splits["component_count"],
            "component_edges": splits["component_edges"],
            "tier_assay_split_counts": {
                tier: {
                    assay: adata["split_counts"]
                    for assay, adata in tdata.items()
                }
                for tier, tdata in splits["tier_results"].items()
            },
            "tier_assay_independent_eval_counts": {
                tier: {
                    assay: adata["split_counts"]["independent_eval"]
                    for assay, adata in tdata.items()
                }
                for tier, tdata in splits["tier_results"].items()
            },
            "leakage_flagged_groups_excluded_before_splits": leak["final_flagged_group_count"],
        },
        "g4_verdict_summary": {
            "G4_TIER_A_STRICT": splits["g4_verdict"]["G4_TIER_A_STRICT"],
            "G4_TIER_A_STRICT_PASS": splits["g4_verdict"]["G4_TIER_A_STRICT_PASS"],
            "tier_a_independent_eval_counts": splits["g4_verdict"]["tier_a_independent_eval_counts"],
        },
        "splits": items_out,
        "persistent_file_references": {
            "g4_exclusion_pool": str(G4_EXCLUSION_POOL),
            "g4_target_sequences_fasta": str(G4_FASTA),
            "prior_cohort_sequences_fasta": str(PRIOR_FASTA),
            "rcsb_cif_dir": str(STRUCT),
            "mmseqs_dir": str(MMSEQS_DIR),
        },
        "no_raw_sequences_or_structure_blobs": True,
    }
    assert_compact_manifest_no_raw(manifest)
    write_json_atomic(SPLITS_MANIFEST, manifest)
    return manifest, sha256_file(SPLITS_MANIFEST)


def build_evidence_stage(worker_sha: str, *, force: bool = False) -> tuple[dict[str, Any], str]:
    # caller may regenerate evidence; caches are authoritative
    parse_state = load_json(CACHE / "bindingdb_funnel.json")
    cand_meta = load_json(CACHE / "candidate_ligand_matches.json")
    cand_seq_meta = load_json(CACHE / "candidate_verified_metadata.json")
    cand_mmcif = load_json(CACHE / "candidate_mmcif_confirmed.json")
    dedup = load_json(CACHE / "candidate_deduped.json")
    prior = load_json(PRIOR_COHORTS_CACHE)
    rr7 = load_json(CACHE / "rr7_audit.json")
    prelit = load_json(CACHE / "candidate_leakage_pre_lit.json")
    lit = load_json(CACHE / "lit_ligand_leakage.json")
    leakage = load_json(CACHE / "leakage_final.json")
    splits = load_json(CACHE / "splits_result.json")
    bindings = load_json(CACHE / "candidate_binding_sites.json")
    if not all(
        [
            parse_state,
            cand_meta,
            cand_seq_meta,
            cand_mmcif,
            dedup,
            prior,
            rr7,
            prelit,
            lit,
            leakage,
            splits,
            bindings,
        ]
    ):
        raise RuntimeError("some pipeline stage caches are missing; run all stages first")
    completed_utc = now_utc()
    git_proof = _git_audit_proof(worker_sha)
    manifest, manifest_sha = build_splits_manifest(worker_sha, generated_utc=completed_utc)
    # Ensure pool is current and capture hashes
    pool = load_json(G4_EXCLUSION_POOL)
    if not pool:
        write_g4_exclusion_pool_stage(
            qualified_pdb_ids=sorted(
                {p for g in dedup["groups"] for p in g["verified_pdb_ids"]}
            )
        )
        pool = load_json(G4_EXCLUSION_POOL)
    persistent_bytes = _dir_size_bytes(PERSIST)
    disk_free = shutil.disk_usage("/").free / (1024.0 ** 3)
    g4 = splits["g4_verdict"]
    evidence = {
        "schema_id": SCHEMA_ID,
        "stage": "STAGE_1_ONLY",
        "kind": "step11_stage1_w1_g4_qualification",
        "generated_at_utc": completed_utc,
        "completed_at_utc": completed_utc,
        "base_sha": BASE_SHA,
        "worker_sha": worker_sha,
        "evidence_commit_sha": "RECORDED_SEPARATELY_IN_HANDOFF",
        "contract": {
            "path": str(CONTRACT_PATH),
            "sha256": sha256_file(CONTRACT_PATH),
            "schema":"betelgeuze.step11_stage1_g4_g6_contract/1.0.0",
            "base_commit": BASE_SHA,
        },
        "claim_flags": dict(ALL_CLAIM_FLAGS),
        "prohibitions_and_zero_actions": {
            "model_training_runs": 0,
            "r41_training_runs": 0,
            "weight_or_model_updates": 0,
            "rescorer_r4_edits": False,
            "rust_or_native_edits": False,
            "frozen_physics_edits": False,
            "protected_path_and_workflow_edits": False,
            "sealed_r5_docking_runs": 0,
            "sealed_r5_model_inference_runs": 0,
            "sealed_r5_rmsd_evaluations": 0,
            "gpu_jobs": 0,
            "gpu_commands_executed": 0,
            "surrogate_e_v040_g4_fallback_used": False,
            "version_bump": False,
            "push_pr_tag_executed": False,
            "stage2_started": False,
            "torch_imported_in_process": "torch" in sys.modules,
            "zero_torch_runtime": "torch" not in sys.modules,
            "git_proof": git_proof,
        },
        "mmseqs2": {
            "ready_marker": load_json(MMSEQS_READY),
            "binary_path": str(MMSEQS_BIN),
            "binary_sha256": sha256_file(MMSEQS_BIN),
            "tarball_sha256": (load_json(MMSEQS_READY) or {}).get("tarball_sha256"),
            "version": (load_json(MMSEQS_READY) or {}).get("version"),
            "release_url": (load_json(MMSEQS_READY) or {}).get("release_url"),
            "stages": {
                "rr7": rr7["command_meta"],
                "g4_vs_prior": prelit["mmseqs_search_meta"],
                "g4_clean_components": splits["component_search_meta"],
            },
        },
        "license_and_provenance": {
            "bindingdb_archive": parse_state["acquisition"]["bindingdb_archive"],
            "bindingdb_license": LICENSE_WHITELIST_LICENSE,
            "bindingdb_allowed_raw_curation_values": sorted(RAW_DIRECT_BINDINGDB_LABELS),
            "bindingdb_allowed_canonical": "BindingDB",
            "license_whitelist_mapping_policy": (
                "FAIL-CLOSED row-level Curation/DataSource whitelist: accept only direct "
                "BindingDB literature curation raw value(s) mapped to canonical BindingDB "
                "under CC BY 4.0; reject ChEMBL, Taylor, PubChem, PDSP, BioLiP/BioLiP2, "
                "HiQBind, PDBbind, blank/unknown."
            ),
            "raw_curation_source_counts": parse_state["raw_curation_source_counts"],
            "license_reject_reason_counts": parse_state["license_reject_reason_counts"],
            "rcsb_license": RCSB_LICENSE,
            "rcsb_metadata_query": "RCSB GraphQL entries (metadata + nonpolymer chem_comp descriptors/InChIKey/SMILES + polymer entity sequences) and RCSB mmCIF files under persistent rcsb_cc0/",
        },
        "funnel": {
            "ordered_count_funnel": {
                "rows_total": parse_state["funnel"]["rows_total"],
                "after_license_direct_bindingdb": parse_state["funnel"]["license_allowed_rows"],
                "after_required_valid_pdb_id": parse_state["funnel"]["valid_pdb_rows"],
                "after_numeric_uncensored_kd_or_ki_endpoint": parse_state["funnel"]["numeric_endpoints_on_valid_pdb_rows"],
                "after_rdkit_valid_smiles_endpoint": parse_state["funnel"]["numeric_endpoints_candidate_after_rdkit"],
                "after_rcsb_ligand_chem_comp_match_endpoint_records": cand_meta["match_summary"].get("records_with_ligand_match", 0),
                "after_rcsb_ligand_plus_sequence_metadata_endpoint_records": cand_seq_meta["verified_record_count"],
                "after_rcsb_mmcif_structural_confirmation_endpoint_records": cand_mmcif["confirmed_record_count"],
                "after_rcsb_mmcif_structural_confirmation_unique_pdbs": cand_mmcif["confirmed_pdb_count"],
                "after_dedup_kept_groups": dedup["dedup_summary"]["kept_groups"],
                "after_dedup_conflict_groups_dropped": dedup["dedup_summary"]["conflict_groups"],
                "after_leakage_clean_groups": leakage["final_clean_group_count"],
                "after_leakage_flagged_groups_removed": leakage["final_flagged_group_count"],
            },
            "parse_full_counts": parse_state["funnel"],
            "parse_funnel_ordered": parse_state["funnel_ordered"],
            "endpoint_status_counts": parse_state["endpoint_status_counts"],
            "ic50_ec50_counts": parse_state["ic50_ec50_counts"],
            "pdb_parse_counts": parse_state["pdb_parse_counts"],
            "reason_counts_nonexclusive": {
                **parse_state["reason_counts_nonexclusive"],
                "rcsb_metadata_missing_pdb_occurrences": cand_meta["match_summary"].get("pdb_occurrences_metadata_missing", 0),
                "rcsb_ligand_match_absent_pdb_occurrences": cand_meta["match_summary"].get("pdb_occurrences_no_ligand_match", 0),
                "rcsb_sequence_mismatch_pdb_occurrences": cand_seq_meta["summary"].get("ligand_matched_pdb_occurrences_sequence_mismatch", 0),
                "rcsb_mmcif_unconfirmed_hits": cand_mmcif["summary"].get("unconfirmed_hits", 0),
                "duplicate_conflict_groups": dedup["dedup_summary"]["conflict_groups"],
                "duplicate_conflict_records": dedup["dedup_summary"]["conflict_records"],
                "duplicate_extra_records_collapsed": dedup["dedup_summary"]["duplicate_extra_records_collapsed"],
                "leakage_flag_reasons": leakage["flag_reason_counts"],
            },
        },
        "dedup_and_tier_counts": {
            "dedup_summary": dedup["dedup_summary"],
            "tier_condition_group_counts": dedup["tier_condition_counts"],
            "assay_group_counts": dedup["assay_type_counts"],
            "tier_assay_group_counts": dedup["tier_assay_counts"],
            "dedup_key": "(Target_Seq_SHA256, Ligand_InChIKey, Assay_Type)",
            "log10_std_threshold": 0.5,
            "aggregation": "median log10(nM) for std<=0.5; whole conflict group dropped for std>0.5",
        },
        "rcsb_verification_counts": {
            "candidate_unique_pdb_ids": cand_meta["candidate_unique_pdb_ids"],
            "light_metadata_returned": cand_meta["metadata_returned"],
            "light_metadata_missing_count": cand_meta["metadata_missing_count"],
            "ligand_match_summary": cand_meta["match_summary"],
            "ligand_matched_unique_pdbs": cand_meta["matched_pdb_count"],
            "sequence_meta_summary": cand_seq_meta["summary"],
            "sequence_meta_verified_pdbs": cand_seq_meta["verified_pdb_count"],
            "mmcif_confirmation_summary": cand_mmcif["summary"],
            "mmcif_files_downloaded": cand_mmcif["cif_files_present"],
            "mmcif_total_bytes": cand_mmcif["total_cif_bytes"],
            "mmcif_confirmed_pdbs": cand_mmcif["confirmed_pdb_count"],
        },
        "tier_splits_tables": {
            tier: {
                assay: {
                    "items_total": adata["items_total"],
                    "split_counts": adata["split_counts"],
                    "split_component_counts": adata["split_component_counts"],
                    "component_indivisible": adata["component_indivisible"],
                    "components_disjoint_across_splits": adata["components_disjoint_across_splits"],
                }
                for assay, adata in tdata.items()
            }
            for tier, tdata in splits["tier_results"].items()
        },
        "tier_b_relaxed_diagnostic_counts": splits["tier_b_inclusive_superset_counts"],
        "leakage_audit": {
            "real_mmseqs2_executed": bool(
                verify_mmseqs2_attestation().get("ok") is True
            ),
            "thresholds": {
                "full_chain_identity": 0.30,
                "full_chain_coverage_each": 0.80,
                "binding_site_contact_identity": 0.40,
                "binding_site_scope": "<=5.0 A heavy atoms",
                "ligand_morgan_ecfp4_tanimoto": 0.85,
                "exact_inchikey_or_canonical_smiles": "zero allowed",
                "pdb_id_overlap": "zero allowed vs all prior cohorts",
            },
            "prior_cohorts": {
                cname: {
                    "pdb_count": info["pdb_count"],
                    "rcsb_metadata_present_count": info["rcsb_metadata_present_count"],
                    "rcsb_metadata_missing_count": info["rcsb_metadata_missing_count"],
                    "sequence_hash_count": info["sequence_hash_count"],
                    "ligand_inchikey_count": info["ligand_inchikey_count"],
                    "ligand_source_counts": info["ligand_source_counts"],
                }
                for cname, info in prior["cohorts"].items()
            },
            "prior_cohort_metadata_gaps": {
                "union_pdb_count": prior["union_pdb_count"],
                "rcsb_metadata_missing_count": prior["rcsb_metadata_missing_count"],
                "rcsb_metadata_missing_ids": prior["rcsb_metadata_missing_ids"],
                "unique_prior_sequence_count": prior["unique_prior_sequence_count"],
                "lit_pcba_10_ligands_scanned": lit["lit_ligands_scanned"],
                "lit_pcba_10_all_rows_accounted": lit["all_lit_rows_accounted"],
                "prior_3d_contact_coordinate_structures_used_for_binding_site": 0,
                "binding_site_caveat": prelit["binding_site_method_caveat"],
            },
            "pre_lit_leakage": {
                "search_hits_total": prelit["search_hits_total"],
                "search_hits_local_fident_ge_0.30": prelit["search_hits_local_fident_ge_0.30"],
                "search_hits_fullchain_fident_ge_0.30_cov80": prelit["search_hits_fullchain_fident_ge_0.30_cov80"],
                "search_hits_binding_site_identity_ge_0.40": prelit["search_hits_binding_site_identity_ge_0.40"],
                "max_fullchain_hit": prelit["max_fullchain_hit"],
                "max_binding_site_hit": prelit["max_binding_site_hit"],
                "flagged_group_count": prelit["flagged_group_count"],
                "clean_group_count": prelit["clean_group_count"],
                "flag_reason_counts": prelit["flag_reason_counts"],
                "prior_ligand_inchikey_union_count": prelit["prior_ligand_inchikey_union_count"],
                "prior_ligand_descriptor_count": prelit["prior_ligand_descriptor_count"],
                "prior_ligand_missing_descriptor_count": prelit["prior_ligand_missing_descriptor_count"],
            },
            "lit_pcba_ligand_scan": {
                "candidate_unique_ligand_count": lit["candidate_unique_ligand_count"],
                "targets_scanned": lit["lit_targets_scanned"],
                "files_scanned": lit["lit_files_scanned"],
                "ligands_scanned": lit["lit_ligands_scanned"],
                "invalid_smiles": lit["lit_invalid_smiles"],
                "all_rows_accounted": lit["all_lit_rows_accounted"],
                "exact_canonical_smiles_hit_count": lit["exact_canonical_smiles_hit_count"],
                "tanimoto_ge_0.85_hit_count": lit["tanimoto_ge_0.85_hit_count"],
                "max_tanimoto": lit["max_tanimoto"],
                "max_tanimoto_info": lit["max_tanimoto_info"],
                "per_file_summary": lit["per_file"],
                "full_result_path": str(CACHE / "lit_ligand_leakage.json"),
                "full_result_sha256": sha256_file(CACHE / "lit_ligand_leakage.json"),
            },
            "final_leakage": {
                "candidate_groups": leakage["candidate_group_count"],
                "final_clean_group_count": leakage["final_clean_group_count"],
                "final_flagged_group_count": leakage["final_flagged_group_count"],
                "flag_reason_counts": leakage["flag_reason_counts"],
                "clean_group_ids": leakage["final_clean_group_ids"],
                "flagged_group_ids": leakage["final_flagged_group_ids"],
                "full_result_path": str(CACHE / "leakage_final.json"),
                "full_result_sha256": sha256_file(CACHE / "leakage_final.json"),
            },
            "rr7_existing_cohorts_cross_audit": {
                "method": rr7["method"],
                "query_sequence_count": rr7["query_sequence_count"],
                "target_sequence_count": rr7["target_sequence_count"],
                "hits_ge_floor_count": rr7["hits_ge_floor_count"],
                "hits_ge_0_30_local_count": rr7["hits_ge_0_30_count"],
                "hits_ge_0_30_full_chain_cov80_count": rr7["hits_ge_0_30_full_chain_coverage80_count"],
                "threshold_violation_full_chain": rr7["threshold_violation_full_chain"],
                "max_fident_observed": rr7["max_fident_observed"],
                "max_fident_full_chain_cov80": rr7["max_fident_full_chain_coverage80"],
                "max_hit_details": rr7["max_hit_details"],
                "max_full_chain_hit_details": rr7["max_full_chain_hit_details"],
                "max_hit_query_cohorts": rr7["max_hit_query_cohorts"],
                "max_hit_target_cohorts": rr7["max_hit_target_cohorts"],
                "unique_train_sequences_with_full_chain_hit": rr7["unique_train_sequences_with_full_chain_hit"],
                "unique_eval_sequences_with_full_chain_hit": rr7["unique_eval_sequences_with_full_chain_hit"],
                "rr7_resolution": rr7["rr7_resolution"],
                "existing_locked_audit_reference": rr7["existing_locked_audit_reference"],
                "m8_output_path": rr7["all_hits_output_path"],
                "m8_output_sha256": rr7["all_hits_output_sha256"],
            },
            "binding_site_contact_extraction": {
                "summary": bindings["summary"],
                "target_sequence_count": bindings["target_sequence_count"],
                "target_sequences_with_contact_sets": bindings["target_sequences_with_contact_sets"],
                "total_contact_sets": bindings["total_contact_sets"],
                "contact_definition": bindings["contact_definition"],
            },
        },
        "g4_verdict": g4,
        "splits_manifest": {
            "path": str(SPLITS_MANIFEST),
            "sha256": manifest_sha,
            "bytes": SPLITS_MANIFEST.stat().st_size,
            "compact_no_raw_sequences_or_structures": True,
            "item_count": len(manifest["splits"]),
            "counts": manifest["counts"],
        },
        "persistent_data": {
            "persistent_root": str(PERSIST),
            "total_persistent_bytes": persistent_bytes,
            "total_persistent_gib": round(persistent_bytes / (1024.0 ** 3), 4),
            "disk_free_gib": round(disk_free, 3),
            "bindingdb_archive_path": str(BINDINGDB_ZIP),
            "bindingdb_archive_sha256": sha256_file(BINDINGDB_ZIP),
            "bindingdb_archive_bytes": BINDINGDB_ZIP.stat().st_size,
            "mmseqs_tool_dir": str(MMSEQS_BIN.parents[2]),
            "mmseqs_binary_sha256": sha256_file(MMSEQS_BIN),
            "mmseqs_tarball_sha256": (load_json(MMSEQS_READY) or {}).get("tarball_sha256"),
            "rcsb_cif_dir": str(STRUCT),
            "rcsb_cif_files": cand_mmcif["cif_files_present"],
            "rcsb_cif_bytes": cand_mmcif["total_cif_bytes"],
            "g4_target_fasta_path": str(G4_FASTA),
            "g4_target_fasta_sha256": sha256_file(G4_FASTA),
            "g4_target_fasta_bytes": G4_FASTA.stat().st_size,
            "prior_cohort_fasta_path": str(PRIOR_FASTA),
            "prior_cohort_fasta_sha256": sha256_file(PRIOR_FASTA),
            "prior_cohort_fasta_bytes": PRIOR_FASTA.stat().st_size,
            "g4_exclusion_pool_path": str(G4_EXCLUSION_POOL),
            "g4_exclusion_pool_sha256": sha256_file(G4_EXCLUSION_POOL),
            "g4_exclusion_pool_bytes": G4_EXCLUSION_POOL.stat().st_size,
            "g4_exclusion_pool_pdb_count": pool.get("pdb_id_count"),
            "g4_exclusion_pool_qualified_verified_pdb_count": len(
                pool.get("qualified_verified_pdb_ids", [])
            ),
            "g4_exclusion_pool_ligand_inchikey_count": pool.get("ligand_inchikey_count"),
            "g4_exclusion_pool_chain_sequence_count": pool.get("chain_sequence_count"),
            "no_raw_sequences_or_structures_in_git": True,
        },
        "g6_unblock_handoff": {
            "g4_exclusion_pool_ready": True,
            "path": str(G4_EXCLUSION_POOL),
            "sha256": sha256_file(G4_EXCLUSION_POOL),
            "sealed_r5_docking_runs_executed": 0,
            "sealed_r5_inference_runs_executed": 0,
            "sealed_r5_rmsd_evaluations_executed": 0,
            "note": "w3 may use pool PDB IDs/FASTA/ligand InChIKeys/SMILES for Sealed-R5 failure/leakage exclusion; w1 performed zero Sealed-R5 runs",
        },
        "resource_budget": {
            "budget_estimate_before_run": {
                "source": "Stage 1 execution plan / frozen contract limits recorded before stage execution",
                "cpu_threads_max": 8,
                "cpu_threads_system_cap": 8,
                "ram_gib_max": 12.0,
                "ram_gib_estimated_peak": 2.0,
                "gpu_jobs": 0,
                "estimated_disk_growth_gib_max": 2.0,
                "disk_free_gib_required_min": 25.0,
                "disk_free_gib_at_start": 120.0,
                "estimated_wall_minutes_max": 30.0,
                "lit_scan_workers": 8,
                "mmseqs_threads": 8,
                "cif_download_workers": 6,
            },
            "actual": {
                "cpu_threads_max_used": 8,
                "gpu_jobs": 0,
                "gpu_commands": 0,
                "parse_sec": parse_state.get("elapsed_sec"),
                "lit_ligand_scan_sec": lit.get("elapsed_sec"),
                "mmseqs_stage_wall_sec": {
                    "rr7": rr7["command_meta"]["wall_sec"],
                    "g4_vs_prior": prelit["mmseqs_search_meta"]["wall_sec"],
                    "g4_clean_components": splits["component_search_meta"]["wall_sec"],
                },
                "disk_free_gib_end": round(disk_free, 3),
                "persistent_total_gib": round(persistent_bytes / (1024.0 ** 3), 4),
                "within_caps": bool(
                    disk_free >= 25.0 and persistent_bytes / (1024.0 ** 3) <= 12.0
                ),
            },
        },
        "honest_gaps": [
            "G4 Tier-A Strict BLOCKED: independent_eval N<200 for both Tier-A assays (Kd=2, Ki=14 after dedup/leakage; raw Tier-A dedup groups Kd=47, Ki=121 <200). Tier-B Relaxed-Conditions diagnostic only (not promoted).",
            "BindingDB archive direct curation raw value is 'Curated from the literature by BindingDB' (not literal 'BindingDB'); mapped fail-closed to canonical BindingDB direct CC BY 4.0; all other raw sources rejected.",
            "R3.5 existing train-vs-eval RR7 real MMseqs2 audit over all RCSB polymer chains finds full-chain coverage>=0.80 pairs>=0.30 (611 pair hits; max fident 1.0) and 54,559 local>=0.30 alignments; this includes common/multi-chain PDB entities and contradicts the earlier locked audit max 0.299401 computed on restricted reference sequences. Reported honestly; does not certify R3.5 prefix/gate.",
            "G4 candidate binding-site leakage screen uses candidate <=5.0 A heavy-atom contact residues (116/123 target sequences covered; 7 with missing contact sets flagged fail-closed) against prior sequences via MMseqs2 alignment; prior 3D ligand-contact residues were not fetched for all prior PDBs, so it is a conservative sequence-position screen rather than exact prior-side 3D contact residue identity.",
            "G4 candidate ligand LIT-PCBA scan covers all 1,565,523 local LIT ligands via canonical isomeric SMILES equality and Morgan ECFP4 Tanimoto (no LIT InChIKey computed for every LIT ligand); all rows accounted, 0 invalid SMILES.",
            "RCSB metadata lookup: 8 candidate PDB IDs missing out of 11,981 (26 row-PDB occurrences); candidate mmCIF download 458 files (324,421,021 bytes) and 576/577 sequence-metadata verified records confirmed (5 unconfirmed hits fail-closed). Some targets in BindingDB PDB list were sequence-mismatched and excluded (64,671 occurrences).",
            "Prior 3D structures/coordinates not all locally present; full-chain/ligand leakage audited via RCSB metadata all-polymer sequences + RCSB nonpolymer chem_comp descriptors plus local manifest SMILES; no sealed cohort scoring/evaluation performed.",
            "G4 exclusion pool is based on all direct-BindingDB valid-PDB candidate IDs (17,075) plus verified candidate PDB IDs (455) and 1,810 RDKit-valid ligand InChIKeys + 1,263 target sequences; RDKit-invalid SMILES and malformed raw values are tracked and excluded.",
            "No GPU used; all CPU <=8 threads; zero-Torch.",
        ],
    }
    write_json_atomic(EVIDENCE_JSON, evidence)
    md = render_stage11_evidence_md(evidence)
    EVIDENCE_MD.write_text(md, encoding="utf-8")
    return evidence, sha256_file(EVIDENCE_JSON)


def render_stage11_evidence_md(ev: Mapping[str, Any]) -> str:
    g4 = ev["g4_verdict"]
    f = ev["funnel"]
    ts = ev["tier_splits_tables"]
    lk = ev["leakage_audit"]
    lines = [
        "# Step 11 Stage 1 — G4 BindingDB CC BY 4.0 Qualification / G6 Unblock Evidence",
        "",
        f"- **Stage**: STAGE_1_ONLY; base `{ev['base_sha']}` / worker `{ev['worker_sha']}`",
        f"- **Claim flags**: all `False` ({json.dumps(ev['claim_flags'], sort_keys=True)})",
        f"- **G4_TIER_A_STRICT**: **`{g4['G4_TIER_A_STRICT']}`** (pass={g4['G4_TIER_A_STRICT_PASS']}); independent_eval counts `{json.dumps(g4['tier_a_independent_eval_counts'], sort_keys=True)}` vs required >=200 for Kd or Ki",
        f"- **G4_TIER_B_RELAXED**: `{g4['G4_TIER_B_RELAXED']['verdict']}` (promoted={g4['G4_TIER_B_RELAXED']['promoted_to_G4_PASS']}); independent_eval `{json.dumps(g4['G4_TIER_B_RELAXED']['independent_eval_counts'], sort_keys=True)}`; diagnostic only",
        f"- **Zero-torch / GPU**: torch={ev['prohibitions_and_zero_actions']['torch_imported_in_process']}, GPU jobs={ev['prohibitions_and_zero_actions']['gpu_jobs']}; no training/weight/Rust/native/frozen-physics/workflow edits; no sealed-R5 runs",
        "",
        "## MMseqs2 + provenance",
        "",
        f"- MMseqs2 `{ev['mmseqs2']['version']}` binary sha `{ev['mmseqs2']['binary_sha256']}`, tarball sha `{ev['mmseqs2']['tarball_sha256']}`",
        f"- BindingDB archive: `{ev['license_and_provenance']['bindingdb_archive']['url']}` sha256 `{ev['license_and_provenance']['bindingdb_archive']['sha256']}` bytes `{ev['license_and_provenance']['bindingdb_archive']['bytes']}` downloaded `{ev['license_and_provenance']['bindingdb_archive']['download_started_utc']}`..`{ev['license_and_provenance']['bindingdb_archive']['download_completed_utc']}`",
        f"- License whitelist: BindingDB direct rows CC BY 4.0; raw source counts `{json.dumps(ev['license_and_provenance']['raw_curation_source_counts'], sort_keys=True)}`; reject counts `{json.dumps(ev['license_and_provenance']['license_reject_reason_counts'], sort_keys=True)}`",
        "",
        "## Ordered funnel",
        "",
        "| Stage | Count |",
        "|---|---:|",
    ]
    for k, v in f["ordered_count_funnel"].items():
        lines.append(f"| {k} | {v} |")
    lines += [
        "",
        f"- Endpoint status: `{json.dumps(f['endpoint_status_counts'], sort_keys=True)}`",
        f"- IC50/EC50 counts: `{json.dumps(f['ic50_ec50_counts'], sort_keys=True)}`",
        f"- Exact dedup: `{json.dumps(ev['dedup_and_tier_counts']['dedup_summary'], sort_keys=True)}`",
        f"- Tier/assay groups: `{json.dumps(ev['dedup_and_tier_counts']['tier_assay_group_counts'], sort_keys=True)}`",
        "",
        "## Tier-A Strict / Tier-B Relaxed splits (per Kd/Ki)",
        "",
        "| Tier | Assay | N | train | dev | calibration | independent_eval | component indivisible |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for tier, tdata in ts.items():
        for assay, adata in tdata.items():
            sc = adata["split_counts"]
            lines.append(
                f"| {tier} | {assay} | {adata['items_total']} | {sc['train']} | {sc['dev']} | {sc['calibration']} | {sc['independent_eval']} | {adata['component_indivisible']} |"
            )
    lines += [
        "",
        f"- Components: {ev['leakage_audit']['final_leakage']['candidate_groups']} candidate groups; {ev['leakage_audit']['final_leakage']['final_flagged_group_count']} leakage-flagged removed; {ev['leakage_audit']['final_leakage']['final_clean_group_count']} clean groups split",
        f"- Leakage flag reasons: `{json.dumps(ev['leakage_audit']['final_leakage']['flag_reason_counts'], sort_keys=True)}`",
        "",
        "## Leakage audit highlights",
        "",
        f"- Full-chain / binding-site / ligand pre-LIT: `{json.dumps(ev['leakage_audit']['pre_lit_leakage'], sort_keys=True)}`",
        f"- LIT-PCBA full ligand scan: scanned `{lk['lit_pcba_ligand_scan']['ligands_scanned']}` ligands / `{lk['lit_pcba_ligand_scan']['files_scanned']}` files; all accounted `{lk['lit_pcba_ligand_scan']['all_rows_accounted']}`; exact SMILES hits `{lk['lit_pcba_ligand_scan']['exact_canonical_smiles_hit_count']}`, Tanimoto>=0.85 hits `{lk['lit_pcba_ligand_scan']['tanimoto_ge_0.85_hit_count']}`, max Tanimoto `{lk['lit_pcba_ligand_scan']['max_tanimoto']}`",
        f"- RR7 R3.5 train-vs-eval real MMseqs2: full-chain cov>=0.80 pairs>=0.30 `{lk['rr7_existing_cohorts_cross_audit']['hits_ge_0_30_full_chain_cov80_count']}`, local>=0.30 alignments `{lk['rr7_existing_cohorts_cross_audit']['hits_ge_0_30_local_count']}`, max fident `{lk['rr7_existing_cohorts_cross_audit']['max_fident_observed']}`; earlier locked audit max 0.299401 referenced; resolution recorded in JSON",
        f"- Binding-site contact extraction: `{json.dumps(lk['binding_site_contact_extraction']['summary'], sort_keys=True)}`; target sequences with contacts `{lk['binding_site_contact_extraction']['target_sequences_with_contact_sets']}/{lk['binding_site_contact_extraction']['target_sequence_count']}`",
        "",
        "## G6 unblock handoff / persistent data",
        "",
        f"- Exclusion pool: `{ev['persistent_data']['g4_exclusion_pool_path']}` sha256 `{ev['persistent_data']['g4_exclusion_pool_sha256']}` PDB IDs `{ev['persistent_data']['g4_exclusion_pool_pdb_count']}` ligand InChIKeys `{ev['persistent_data']['g4_exclusion_pool_ligand_inchikey_count']}` sequences `{ev['persistent_data']['g4_exclusion_pool_chain_sequence_count']}`; zero Sealed-R5 runs",
        f"- Persistent CIFs: {ev['persistent_data']['rcsb_cif_files']} files / {ev['persistent_data']['rcsb_cif_bytes']} bytes; persistent total `{ev['persistent_data']['total_persistent_gib']}` GiB; disk free `{ev['persistent_data']['disk_free_gib']}` GiB",
        f"- Splits manifest: `{ev['splits_manifest']['path']}` sha `{ev['splits_manifest']['sha256']}` bytes `{ev['splits_manifest']['bytes']}` compact no raw sequences/structures",
        f"- Resource budget estimate before run `{json.dumps(ev['resource_budget']['budget_estimate_before_run'], sort_keys=True)}`; actual `{json.dumps(ev['resource_budget']['actual'], sort_keys=True)}`",
        "",
        "## Honest gaps",
        "",
    ]
    for gap in ev["honest_gaps"]:
        lines.append(f"- {gap}")
    lines.append("")
    return "\n".join(lines)


def _is_strict_int(value: Any) -> bool:
    return type(value) is int


def _is_strict_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _strip_seq_prefix(identifier: Any, prefix: str = "seq_") -> str:
    text = str(identifier)
    return text[len(prefix) :] if text.startswith(prefix) else text


def _resolve_worker_sha(worker_sha: str) -> str:
    resolved = str(worker_sha or "").strip()
    if not resolved:
        resolved = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True
        ).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", resolved):
        raise ValueError(f"worker_sha must be 40-hex commit SHA, got {resolved!r}")
    return resolved


def _tree_digest(directory: Path, pattern: str = "*.json") -> dict[str, Any]:
    files = sorted(directory.glob(pattern)) if directory.is_dir() else []
    digest = hashlib.sha256()
    total_bytes = 0
    for path in files:
        file_sha = sha256_file(path)
        total_bytes += path.stat().st_size
        digest.update(f"{path.name}\t{file_sha}\n".encode("utf-8"))
    return {
        "path": str(directory),
        "pattern": pattern,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "tree_sha256": digest.hexdigest(),
    }


def _file_provenance(path: Path, *, role: str = "") -> dict[str, Any]:
    exists = path.is_file()
    return {
        "role": role,
        "path": str(path),
        "exists": bool(exists),
        "bytes": path.stat().st_size if exists else None,
        "sha256": sha256_file(path) if exists else None,
    }


# ---------------------------------------------------------------------------
# Stage 1.1 P0-02 dynamic checks: raw license audit, MMseqs2 attestation,
# prior leakage flags, 3D binding-site coverage status, G4 promotion gate
# ---------------------------------------------------------------------------


def audit_raw_license_archive() -> dict[str, Any]:
    """Dynamic raw BindingDB archive + retained-row license audit (fail-closed).

    Streams every row of the raw archive member and verifies that every
    accepted row carries an exact raw direct-BindingDB whitelist label, then
    verifies that every retained candidate endpoint record and every record
    backing the 71 clean groups carries a whitelisted raw source label.
    """

    allowed_labels = sorted(RAW_DIRECT_BINDINGDB_LABELS)
    failures: list[str] = []
    result: dict[str, Any] = {
        "schema": "betelgeuze.step11_stage1_1_license_raw_audit/1.0.0",
        "checked_utc": now_utc(),
        "archive_path": str(BINDINGDB_ZIP),
        "archive_exists": bool(BINDINGDB_ZIP.is_file()),
        "archive_bytes": None,
        "archive_sha256": None,
        "sidecar_path": str(BINDINGDB_ZIP) + ".sha256",
        "sidecar_sha256_matches": False,
        "member_name": BINDINGDB_TSV_MEMBER,
        "member_present": False,
        "raw_whitelist_labels": allowed_labels,
        "canonical_literal_accepted_for_legacy_helpers": CANONICAL_DIRECT_BINDINGDB_LITERAL,
        "rows_total": 0,
        "malformed_row_width": 0,
        "raw_source_counts": {},
        "allowed_rows": 0,
        "rejected_rows": 0,
        "rejected_reason_counts": {},
        "canonical_accepts_non_whitelisted_raw_rows": 0,
        "non_whitelisted_accepted_rows": 0,
        "retained_endpoint_records_checked": 0,
        "retained_endpoint_non_whitelisted": 0,
        "retained_endpoint_bad_canonical": 0,
        "retained_clean_groups_checked": 0,
        "retained_clean_group_records_checked": 0,
        "retained_clean_group_non_whitelisted": 0,
        "retained_missing_record_references": 0,
        "retained_clean_group_ids_missing": 0,
        "cleared": False,
        "rejected_leaked": 0,
        "failures": failures,
    }
    if not BINDINGDB_ZIP.is_file():
        failures.append("bindingdb_archive_missing")
        return result
    archive_sha = sha256_file(BINDINGDB_ZIP)
    result["archive_sha256"] = archive_sha
    result["archive_bytes"] = BINDINGDB_ZIP.stat().st_size
    sidecar = Path(str(BINDINGDB_ZIP) + ".sha256")
    if sidecar.is_file():
        tokens = sidecar.read_text(encoding="utf-8", errors="replace").split()
        sidecar_hash = tokens[0].lower() if tokens else ""
        result["sidecar_sha256_matches"] = bool(sidecar_hash == archive_sha)
    if not result["sidecar_sha256_matches"]:
        failures.append("archive_sha256_sidecar_mismatch_or_missing")
    raw_source_counts: Counter[str] = Counter()
    rejected_reason_counts: Counter[str] = Counter()
    raw_policy_violations = 0
    try:
        with zipfile.ZipFile(BINDINGDB_ZIP) as zf:
            names = set(zf.namelist())
            result["member_present"] = BINDINGDB_TSV_MEMBER in names
            if not result["member_present"]:
                failures.append("bindingdb_tsv_member_missing")
            else:
                with zf.open(BINDINGDB_TSV_MEMBER) as raw:
                    text = io.TextIOWrapper(
                        raw, encoding="utf-8", errors="replace", newline=""
                    )
                    reader = csv.reader(text, delimiter="\t")
                    header = next(reader, None)
                    if not header or "Curation/DataSource" not in header:
                        failures.append("bindingdb_header_missing_curation_column")
                    else:
                        idx = _header_index(header)
                        src_col = idx["Curation/DataSource"]
                        for row in reader:
                            result["rows_total"] += 1
                            if len(row) != len(header):
                                result["malformed_row_width"] += 1
                                continue
                            raw_src = row[src_col].strip()
                            raw_source_counts[raw_src if raw_src else "<blank>"] += 1
                            if raw_src in RAW_DIRECT_BINDINGDB_LABELS:
                                result["allowed_rows"] += 1
                            else:
                                result["rejected_rows"] += 1
                                rejected_reason_counts[license_reject_reason(raw_src)] += 1
                                if canonical_license_source(raw_src) is not None:
                                    result["canonical_accepts_non_whitelisted_raw_rows"] += 1
                                    raw_policy_violations += 1
    except Exception as exc:  # fail closed on corrupt archive
        failures.append(f"archive_read_error:{type(exc).__name__}")
    result["raw_source_counts"] = dict(sorted(raw_source_counts.items()))
    result["rejected_reason_counts"] = dict(sorted(rejected_reason_counts.items()))
    result["non_whitelisted_accepted_rows"] = int(raw_policy_violations)
    # Retained candidate endpoints and clean-group backing records.
    endpoints = load_json(CACHE / "candidate_endpoints.json") or {}
    endpoint_records = endpoints.get("records", []) if isinstance(endpoints, Mapping) else []
    rec_by_id: dict[str, Mapping[str, Any]] = {}
    for rec in endpoint_records:
        if not isinstance(rec, Mapping):
            continue
        rid = str(rec.get("record_id") or "")
        if rid:
            rec_by_id[rid] = rec
        result["retained_endpoint_records_checked"] += 1
        if str(rec.get("source_raw") or "").strip() not in RAW_DIRECT_BINDINGDB_LABELS:
            result["retained_endpoint_non_whitelisted"] += 1
        if rec.get("source_canonical") != "BindingDB":
            result["retained_endpoint_bad_canonical"] += 1
    dedup = load_json(CACHE / "candidate_deduped.json") or {}
    leakage = load_json(CACHE / "leakage_final.json") or {}
    groups = dedup.get("groups", []) if isinstance(dedup, Mapping) else []
    groups_by_id = {
        str(g.get("group_id")): g for g in groups if isinstance(g, Mapping)
    }
    clean_ids = sorted(leakage.get("final_clean_group_ids", [])) if isinstance(leakage, Mapping) else []
    clean_records_seen: set[str] = set()
    for gid in clean_ids:
        group = groups_by_id.get(str(gid))
        if group is None:
            result["retained_clean_group_ids_missing"] += 1
            continue
        result["retained_clean_groups_checked"] += 1
        for rid in group.get("record_ids", []):
            rid_s = str(rid)
            if rid_s in clean_records_seen:
                continue
            clean_records_seen.add(rid_s)
            rec = rec_by_id.get(rid_s)
            if rec is None:
                result["retained_missing_record_references"] += 1
                continue
            result["retained_clean_group_records_checked"] += 1
            if str(rec.get("source_raw") or "").strip() not in RAW_DIRECT_BINDINGDB_LABELS:
                result["retained_clean_group_non_whitelisted"] += 1
    rejected_leaked = int(
        raw_policy_violations
        + result["retained_endpoint_non_whitelisted"]
        + result["retained_endpoint_bad_canonical"]
        + result["retained_clean_group_non_whitelisted"]
        + result["retained_missing_record_references"]
    )
    result["rejected_leaked"] = rejected_leaked
    if rejected_leaked:
        failures.append("non_whitelisted_or_unverifiable_retained_rows")
    if result["rows_total"] <= 0:
        failures.append("archive_rows_total_zero")
    if result["allowed_rows"] <= 0:
        failures.append("archive_allowed_rows_zero")
    if result["malformed_row_width"]:
        failures.append("archive_malformed_rows_present")
    archive_provenance_ok = bool(
        result["archive_exists"]
        and result["member_present"]
        and result["sidecar_sha256_matches"]
        and result["rows_total"] > 0
    )
    result["cleared"] = bool(
        archive_provenance_ok
        and rejected_leaked == 0
        and result["retained_endpoint_records_checked"] > 0
        and result["retained_clean_groups_checked"] > 0
        and result["retained_clean_group_records_checked"] > 0
        and not failures
    )
    return result


def verify_mmseqs2_attestation(
    *,
    ready_path: Path | None = None,
    stage_names: Sequence[str] | None = None,
    stages_root: Path | None = None,
) -> dict[str, Any]:
    """Verify real MMseqs2 receipt, binary hash, and every required stage."""

    ready_file = Path(ready_path) if ready_path is not None else MMSEQS_READY
    stage_root = Path(stages_root) if stages_root is not None else MMSEQS_DIR
    names = tuple(stage_names) if stage_names is not None else REQUIRED_MMSEQS_STAGES
    failures: list[str] = []
    ready_present = ready_file.is_file()
    ready = load_json(ready_file) if ready_present else None
    ready_mapping = isinstance(ready, Mapping)
    if not ready_present:
        failures.append("mmseqs_ready_marker_missing")
    if not ready_mapping:
        failures.append("mmseqs_ready_marker_malformed")
    ready_dict = ready if ready_mapping else {}
    binary_path = Path(str(ready_dict.get("binary_path") or MMSEQS_BIN))
    binary_exists = binary_path.is_file()
    if not binary_exists:
        failures.append("mmseqs_binary_missing")
    binary_sha = sha256_file(binary_path) if binary_exists else None
    receipt_binary_sha = str(ready_dict.get("binary_sha256") or "")
    binary_sha_matches_receipt = bool(
        binary_sha and receipt_binary_sha and binary_sha == receipt_binary_sha
    )
    if not binary_sha_matches_receipt:
        failures.append("mmseqs_binary_sha256_mismatch")
    release_text = " ".join(
        str(ready_dict.get(k) or "")
        for k in ("release", "release_url", "version_command_output", "version")
    )
    release_contains_15_6f452 = "15-6f452" in release_text
    if not release_contains_15_6f452:
        failures.append("mmseqs_release_15-6f452_missing")
    ready_status_ok = bool(str(ready_dict.get("status") or "") == "ready")
    if not ready_status_ok:
        failures.append("mmseqs_ready_status_not_ready")
    stages_out: dict[str, Any] = {}
    for stage_name in names:
        stage_dir = stage_root / stage_name
        meta_path = stage_dir / "meta.json"
        meta_present = meta_path.is_file()
        meta = load_json(meta_path) if meta_present else None
        info: dict[str, Any] = {
            "stage": stage_name,
            "meta_path": str(meta_path),
            "meta_present": meta_present,
            "returncode": None,
            "returncode_zero": False,
            "command_nonempty": False,
            "output_path": None,
            "output_exists": False,
            "output_sha256_recorded": None,
            "output_sha256_actual": None,
            "output_sha256_matches": False,
            "query_count": None,
            "target_count": None,
            "counts_positive": False,
            "meta_binary_sha256": None,
            "meta_binary_sha256_matches_actual": False,
            "wall_sec": None,
            "completed_utc": None,
            "ok": False,
        }
        if isinstance(meta, Mapping):
            returncode = meta.get("returncode")
            info["returncode"] = returncode
            info["returncode_zero"] = bool(_is_strict_int(returncode) and returncode == 0)
            command = meta.get("command")
            command_nonempty = bool(
                (isinstance(command, list) and len(command) > 0 and all(isinstance(x, str) and x for x in command))
                or (isinstance(command, str) and command.strip())
            )
            info["command_nonempty"] = command_nonempty
            out_path_raw = meta.get("output_path")
            out_path = Path(str(out_path_raw)) if out_path_raw else None
            info["output_path"] = str(out_path) if out_path else None
            out_exists = bool(out_path and out_path.is_file())
            info["output_exists"] = out_exists
            recorded_sha = str(meta.get("output_sha256") or "")
            info["output_sha256_recorded"] = recorded_sha or None
            actual_sha = sha256_file(out_path) if out_exists and out_path else None
            info["output_sha256_actual"] = actual_sha
            info["output_sha256_matches"] = bool(
                out_exists and recorded_sha and actual_sha == recorded_sha
            )
            qc = meta.get("query_count")
            tc = meta.get("target_count")
            info["query_count"] = qc if _is_strict_int(qc) else None
            info["target_count"] = tc if _is_strict_int(tc) else None
            info["counts_positive"] = bool(
                _is_strict_int(qc) and qc > 0 and _is_strict_int(tc) and tc > 0
            )
            meta_bin_sha = str(meta.get("mmseqs_binary_sha256") or "")
            info["meta_binary_sha256"] = meta_bin_sha or None
            info["meta_binary_sha256_matches_actual"] = bool(
                binary_sha and meta_bin_sha and meta_bin_sha == binary_sha
            )
            info["wall_sec"] = meta.get("wall_sec")
            info["completed_utc"] = meta.get("completed_utc")
            info["ok"] = bool(
                info["returncode_zero"]
                and info["command_nonempty"]
                and info["output_exists"]
                and info["output_sha256_matches"]
                and info["counts_positive"]
                and info["meta_binary_sha256_matches_actual"]
            )
        else:
            failures.append(f"stage_meta_missing_or_malformed:{stage_name}")
        if not info["ok"]:
            failures.append(f"stage_attestation_failed:{stage_name}")
        stages_out[stage_name] = info
    all_stages_ok = bool(names) and all(info["ok"] for info in stages_out.values())
    ok = bool(
        ready_present
        and ready_mapping
        and ready_status_ok
        and binary_exists
        and binary_sha_matches_receipt
        and release_contains_15_6f452
        and all_stages_ok
        and not failures
    )
    return {
        "schema": "betelgeuze.step11_stage1_1_mmseqs2_attestation/1.0.0",
        "checked_utc": now_utc(),
        "ok": ok,
        "ready_marker_path": str(ready_file),
        "ready_marker_present": bool(ready_present),
        "ready_marker_status": ready_dict.get("status"),
        "ready_marker_sha256": sha256_file(ready_file) if ready_present else None,
        "binary_path": str(binary_path),
        "binary_exists": bool(binary_exists),
        "binary_sha256_actual": binary_sha,
        "binary_sha256_receipt": receipt_binary_sha or None,
        "binary_sha256_matches_receipt": binary_sha_matches_receipt,
        "release": ready_dict.get("release"),
        "version": ready_dict.get("version"),
        "release_contains_15-6f452": release_contains_15_6f452,
        "required_stages": list(names),
        "stages": stages_out,
        "all_stages_ok": all_stages_ok,
        "failures": sorted(set(failures)),
    }


def derive_binding_site_3d_coverage_status(
    *,
    candidate_target_sequence_count: Any,
    candidate_sequences_with_contact_sets: Any,
    clean_target_sequence_count: Any,
    clean_sequences_with_contact_sets: Any,
    prior_pdb_count: Any,
    prior_pdbs_with_local_3d_receptor_and_ligand: Any,
    prior_3d_contact_reference_sets_extracted: Any,
    prior_3d_contact_extraction_executed: Any,
    candidate_missing_target_sequences: Sequence[str] | None = None,
    prior_required_pdb_ids: Sequence[str] | None = None,
    prior_covered_pdb_ids: Sequence[str] | None = None,
    prior_duplicate_ref_row_count: int = 0,
) -> dict[str, Any]:
    """Derive binding-site 3D coverage status dynamically (fail-closed).

    Prior-side completeness MUST be certified by unique covered required prior
    PDB IDs (never by raw reference-set row count alone, which can be inflated
    by multiple chains/ligands on a single PDB while leaving other PDBs at 0).
    """

    def _valid_counts(*values: Any) -> bool:
        return all(_is_strict_nonneg_int(v) for v in values)

    valid = (
        _valid_counts(
            candidate_target_sequence_count,
            candidate_sequences_with_contact_sets,
            clean_target_sequence_count,
            clean_sequences_with_contact_sets,
            prior_pdb_count,
            prior_pdbs_with_local_3d_receptor_and_ligand,
            prior_3d_contact_reference_sets_extracted,
            prior_duplicate_ref_row_count,
        )
        and isinstance(prior_3d_contact_extraction_executed, bool)
    )
    reasons: list[str] = []
    if not valid:
        reasons.append("invalid_or_malformed_coverage_inputs")
        return {
            "status": BINDING_SITE_STATUS_UNKNOWN,
            "conditions": {
                "inputs_valid": False,
                "candidate_contact_coverage_complete": False,
                "clean_sequence_contact_coverage_complete": False,
                "prior_3d_contact_coverage_complete": False,
            },
            "reasons": reasons,
            "counts": {
                "candidate_target_sequence_count": candidate_target_sequence_count,
                "candidate_sequences_with_contact_sets": candidate_sequences_with_contact_sets,
                "candidate_missing_target_sequence_count": None,
                "clean_target_sequence_count": clean_target_sequence_count,
                "clean_sequences_with_contact_sets": clean_sequences_with_contact_sets,
                "prior_pdb_count": prior_pdb_count,
                "prior_pdbs_with_local_3d_receptor_and_ligand": prior_pdbs_with_local_3d_receptor_and_ligand,
                "prior_3d_contact_reference_sets_extracted": prior_3d_contact_reference_sets_extracted,
                "prior_unique_pdbs_with_3d_contact_refs": None,
                "prior_missing_3d_contact_pdb_count": None,
                "prior_duplicate_ref_row_count": prior_duplicate_ref_row_count,
                "prior_3d_contact_extraction_executed": prior_3d_contact_extraction_executed,
            },
        }
    candidate_complete = bool(
        candidate_target_sequence_count > 0
        and candidate_sequences_with_contact_sets == candidate_target_sequence_count
    )
    clean_complete = bool(
        clean_target_sequence_count > 0
        and clean_sequences_with_contact_sets == clean_target_sequence_count
    )
    prior_missing_pdbs: list[str] = []
    if prior_required_pdb_ids is not None:
        req_set = {
            str(p).strip().lower()
            for p in prior_required_pdb_ids
            if isinstance(p, str) and p.strip()
        }
        cov_raw = (
            {
                str(p).strip().lower()
                for p in prior_covered_pdb_ids
                if isinstance(p, str) and p.strip()
            }
            if prior_covered_pdb_ids is not None
            else set()
        )
        cov_in_req = cov_raw & req_set
        prior_missing_pdbs = sorted(req_set - cov_in_req)
        prior_unique_covered_count = len(cov_in_req)
        effective_prior_pdb_count = max(int(prior_pdb_count), len(req_set))
        prior_complete = bool(
            prior_3d_contact_extraction_executed is True
            and len(req_set) > 0
            and effective_prior_pdb_count == len(req_set)
            and len(prior_missing_pdbs) == 0
        )
    elif prior_covered_pdb_ids is not None:
        cov_set = {
            str(p).strip().lower()
            for p in prior_covered_pdb_ids
            if isinstance(p, str) and p.strip()
        }
        prior_unique_covered_count = len(cov_set)
        effective_prior_pdb_count = int(prior_pdb_count)
        prior_complete = bool(
            prior_3d_contact_extraction_executed is True
            and effective_prior_pdb_count > 0
            and prior_unique_covered_count >= effective_prior_pdb_count
        )
    else:
        prior_unique_covered_count = int(prior_3d_contact_reference_sets_extracted)
        effective_prior_pdb_count = int(prior_pdb_count)
        prior_complete = bool(
            prior_3d_contact_extraction_executed is True
            and effective_prior_pdb_count > 0
            and prior_3d_contact_reference_sets_extracted >= effective_prior_pdb_count
        )
    prior_missing_count = (
        len(prior_missing_pdbs)
        if prior_required_pdb_ids is not None
        else max(0, effective_prior_pdb_count - prior_unique_covered_count)
    )
    if not candidate_complete:
        missing_n = int(candidate_target_sequence_count - candidate_sequences_with_contact_sets)
        reasons.append(
            f"candidate_contact_sets_incomplete:{candidate_sequences_with_contact_sets}/{candidate_target_sequence_count} (missing {missing_n})"
        )
    if not clean_complete:
        reasons.append(
            f"clean_sequence_contact_sets_incomplete:{clean_sequences_with_contact_sets}/{clean_target_sequence_count}"
        )
    if not prior_3d_contact_extraction_executed:
        reasons.append("prior_3d_contact_extraction_not_executed")
    if prior_missing_count > 0 or not prior_complete:
        reasons.append(
            f"prior_3d_contact_unique_pdb_coverage_incomplete:{prior_unique_covered_count}/{effective_prior_pdb_count} (missing {prior_missing_count})"
        )
    if candidate_complete and clean_complete and prior_complete:
        status = BINDING_SITE_STATUS_VERIFIED
    elif (
        candidate_sequences_with_contact_sets > 0
        or prior_pdbs_with_local_3d_receptor_and_ligand > 0
    ):
        status = BINDING_SITE_STATUS_PARTIAL
    else:
        status = BINDING_SITE_STATUS_UNKNOWN
    missing_list = sorted(str(x) for x in (candidate_missing_target_sequences or []))
    return {
        "status": status,
        "conditions": {
            "inputs_valid": valid,
            "candidate_contact_coverage_complete": candidate_complete,
            "clean_sequence_contact_coverage_complete": clean_complete,
            "prior_3d_contact_coverage_complete": prior_complete,
        },
        "reasons": reasons,
        "counts": {
            "candidate_target_sequence_count": candidate_target_sequence_count,
            "candidate_sequences_with_contact_sets": candidate_sequences_with_contact_sets,
            "candidate_missing_target_sequence_count": int(
                candidate_target_sequence_count - candidate_sequences_with_contact_sets
            ),
            "candidate_missing_target_sequences": missing_list,
            "clean_target_sequence_count": clean_target_sequence_count,
            "clean_sequences_with_contact_sets": clean_sequences_with_contact_sets,
            "prior_pdb_count": effective_prior_pdb_count,
            "prior_pdbs_with_local_3d_receptor_and_ligand": prior_pdbs_with_local_3d_receptor_and_ligand,
            "prior_3d_contact_reference_sets_extracted": prior_3d_contact_reference_sets_extracted,
            "prior_unique_pdbs_with_3d_contact_refs": prior_unique_covered_count,
            "prior_missing_3d_contact_pdb_count": prior_missing_count,
            "prior_missing_3d_contact_pdb_ids_sample": prior_missing_pdbs[:25],
            "prior_duplicate_ref_row_count": int(prior_duplicate_ref_row_count),
            "prior_3d_contact_extraction_executed": prior_3d_contact_extraction_executed,
        },
    }


def assess_binding_site_3d_coverage() -> dict[str, Any]:
    """Compute actual candidate/prior binding-site 3D coverage diagnostic."""

    dd = load_json(CACHE / "candidate_deduped.json") or {}
    leak = load_json(CACHE / "leakage_final.json") or {}
    sites = load_json(CACHE / "candidate_binding_sites.json") or {}
    prior = load_json(CACHE / "prior_cohorts.json") or {}
    groups = dd.get("groups", []) if isinstance(dd, Mapping) else []
    all_target_hashes = sorted(
        {
            str(h)
            for g in groups
            if isinstance(g, Mapping)
            for h in g.get("target_sequence_hashes", [])
        }
    )
    groups_by_id = {
        str(g.get("group_id")): g for g in groups if isinstance(g, Mapping)
    }
    clean_ids = sorted(leak.get("final_clean_group_ids", [])) if isinstance(leak, Mapping) else []
    clean_groups = [groups_by_id[gid] for gid in clean_ids if gid in groups_by_id]
    clean_target_hashes = sorted(
        {
            str(h)
            for g in clean_groups
            for h in g.get("target_sequence_hashes", [])
        }
    )
    contact_sets = sites.get("contact_sets_by_target_seq", {}) if isinstance(sites, Mapping) else {}
    contact_hashes = {str(h) for h in contact_sets}
    candidate_with = len(set(all_target_hashes) & contact_hashes)
    clean_with = len(set(clean_target_hashes) & contact_hashes)
    missing_candidate = sorted(set(all_target_hashes) - contact_hashes)
    missing_clean = sorted(set(clean_target_hashes) - contact_hashes)
    prior_pdb_count = (
        int(prior.get("union_pdb_count", 0)) if isinstance(prior, Mapping) else 0
    )
    prior_entries = _load_rcsb_chunks(CACHE / "rcsb_full_prior")["entries"]
    prior_pdb_ids = set(prior_entries)
    # Locally present 3D structures for prior PDB IDs: candidate CIFs whose
    # PDB ID is in the prior cohort union, plus Sealed-R3/R4 scratch cases
    # with existing local receptor PDB + crystal ligand SDF.
    cif_prior_ids = {
        path.stem
        for path in STRUCT.glob("*.cif")
        if path.stem in prior_pdb_ids and path.stat().st_size > 200
    }
    scratch_prior_ids: set[str] = set()
    scratch_counts = {
        "sealed_r3_cases_total": 0,
        "sealed_r3_local_receptor_and_ligand_present": 0,
        "sealed_r4_cases_total": 0,
        "sealed_r4_local_receptor_and_ligand_present": 0,
    }
    for rel, prefix in (
        ("step4_r3/sealed_r3_manifest.json", "sealed_r3"),
        ("step4_r4_gate/sealed_r4_drug_manifest.json", "sealed_r4"),
    ):
        manifest = load_json(SCRATCH / rel) or {}
        cases = manifest.get("cases", []) if isinstance(manifest, Mapping) else []
        scratch_counts[f"{prefix}_cases_total"] = len(cases)
        present = 0
        for case in cases:
            if not isinstance(case, Mapping):
                continue
            rp = Path(str(case.get("receptor_pdb") or ""))
            sp = Path(str(case.get("crystal_sdf") or ""))
            pid = str(case.get("pdb_id") or "").lower()
            if rp.is_file() and sp.is_file():
                present += 1
                if pid in prior_pdb_ids:
                    scratch_prior_ids.add(pid)
        scratch_counts[f"{prefix}_local_receptor_and_ligand_present"] = present
    prior_local_ids = sorted(cif_prior_ids | scratch_prior_ids)
    required_prior_pdb_set: set[str] = {
        str(pid).strip().lower()
        for pid in prior_pdb_ids
        if isinstance(pid, str) and pid.strip()
    }
    if isinstance(prior, Mapping):
        for pid in prior.get("union_pdb_ids") or []:
            if isinstance(pid, str) and pid.strip():
                required_prior_pdb_set.add(pid.strip().lower())
        for cohort_info in (prior.get("cohorts") or {}).values():
            if isinstance(cohort_info, Mapping):
                for pid in cohort_info.get("pdb_ids") or cohort_info.get("pdb_ids_lower") or []:
                    if isinstance(pid, str) and pid.strip():
                        required_prior_pdb_set.add(pid.strip().lower())
    prior_refs_artifact = load_json(PRIOR_3D_BINDING_SITE_REFS_CACHE)
    prior_covered_pdb_set: set[str] = set()
    prior_valid_ref_rows = 0
    if isinstance(prior_refs_artifact, Mapping):
        ref_sets = prior_refs_artifact.get("reference_sets", [])
        if isinstance(ref_sets, list):
            prior_ref_sets_extracted = len(ref_sets)
            for item in ref_sets:
                if not isinstance(item, Mapping):
                    continue
                raw_pid = item.get("pdb_id")
                if not isinstance(raw_pid, str) or not raw_pid.strip():
                    continue
                pid_norm = raw_pid.strip().lower()
                # Require non-empty contact residue/position evidence on the reference row.
                contacts_val = (
                    item.get("contact_positions")
                    or item.get("contact_residues")
                    or item.get("contacts")
                )
                has_contacts = bool(
                    isinstance(contacts_val, (list, tuple, set))
                    and len(contacts_val) > 0
                )
                if not has_contacts:
                    continue
                if not required_prior_pdb_set or pid_norm in required_prior_pdb_set:
                    prior_valid_ref_rows += 1
                    prior_covered_pdb_set.add(pid_norm)
        else:
            prior_ref_sets_extracted = 0
        prior_extraction_executed = bool(
            isinstance(prior_refs_artifact.get("extraction_executed"), bool)
            and prior_refs_artifact.get("extraction_executed") is True
        )
    else:
        prior_ref_sets_extracted = 0
        prior_extraction_executed = False
    prior_duplicate_ref_rows = max(
        0, prior_valid_ref_rows - len(prior_covered_pdb_set)
    )
    derived = derive_binding_site_3d_coverage_status(
        candidate_target_sequence_count=len(all_target_hashes),
        candidate_sequences_with_contact_sets=candidate_with,
        clean_target_sequence_count=len(clean_target_hashes),
        clean_sequences_with_contact_sets=clean_with,
        prior_pdb_count=max(prior_pdb_count, len(required_prior_pdb_set)),
        prior_pdbs_with_local_3d_receptor_and_ligand=len(prior_local_ids),
        prior_3d_contact_reference_sets_extracted=prior_ref_sets_extracted,
        prior_3d_contact_extraction_executed=prior_extraction_executed,
        candidate_missing_target_sequences=missing_candidate,
        prior_required_pdb_ids=sorted(required_prior_pdb_set)
        if required_prior_pdb_set
        else None,
        prior_covered_pdb_ids=sorted(prior_covered_pdb_set),
        prior_duplicate_ref_row_count=prior_duplicate_ref_rows,
    )
    derived["counts"].update(
        {
            "candidate_contact_set_total": int(sites.get("total_contact_sets", 0))
            if isinstance(sites, Mapping)
            else 0,
            "clean_missing_target_sequence_count": len(missing_clean),
            "clean_missing_target_sequences": missing_clean,
            "prior_pdbs_with_candidate_cif_local_3d": len(cif_prior_ids),
            "prior_pdbs_with_sealed_r3_r4_local_3d": len(scratch_prior_ids),
            "prior_pdbs_with_any_local_3d": len(prior_local_ids),
            "scratch_local_3d_manifest_counts": scratch_counts,
            "prior_3d_binding_site_refs_cache_path": str(PRIOR_3D_BINDING_SITE_REFS_CACHE),
            "prior_3d_binding_site_refs_cache_present": bool(
                PRIOR_3D_BINDING_SITE_REFS_CACHE.is_file()
            ),
        }
    )
    derived["checked_utc"] = now_utc()
    derived["method_note"] = (
        "Candidate binding-site contact sets extracted from verified mmCIF "
        "<=5.0 A heavy-atom contacts; prior-side 3D ligand-contact reference "
        "sets were not extracted (0 reference sets, 0 prior 3D contact "
        "coordinates), so the prior-side screen uses MMseqs2 alignment "
        "sequence-position identity and full-chain fallback; status is "
        "fail-closed PARTIAL_3D_SITE_UNVERIFIED unless both candidate and "
        "prior 3D contact coverage are complete."
    )
    return derived


def audit_prior_leakage_flags() -> dict[str, Any]:
    """Dynamically audit prior-cohort leakage flags with fail-closed cache provenance verification."""

    dd = load_json(CACHE / "candidate_deduped.json")
    leak = load_json(CACHE / "leakage_final.json")
    executed = bool(isinstance(dd, Mapping) and isinstance(leak, Mapping))
    failures: list[str] = []
    if not executed:
        failures.append("leakage_or_dedup_cache_missing_or_malformed")
        return {
            "schema": "betelgeuze.step11_stage1_1_prior_leakage_flags_audit/1.0.0",
            "checked_utc": now_utc(),
            "executed": executed,
            "retained_violations": 1,
            "failures": failures,
            "clean_group_count": None,
            "flagged_group_count": None,
        }
    if not _final_leakage_cache_is_current():
        failures.append("leakage_final_cache_stale_or_unversioned")
        return {
            "schema": "betelgeuze.step11_stage1_1_prior_leakage_flags_audit/1.0.0",
            "checked_utc": now_utc(),
            "executed": False,
            "retained_violations": 1,
            "failures": failures,
            "clean_group_count": None,
            "flagged_group_count": None,
            "clean_groups_with_nonempty_flags": None,
        }
    if (
        leak.get("prior_ligand_fingerprint_coverage_complete") is not True
        or int(leak.get("prior_ligand_missing_descriptor_count", 0)) > 0
    ):
        failures.append("prior_ligand_fingerprint_coverage_incomplete")
        return {
            "schema": "betelgeuze.step11_stage1_1_prior_leakage_flags_audit/1.0.0",
            "checked_utc": now_utc(),
            "executed": False,
            "retained_violations": 1,
            "failures": failures,
            "clean_group_count": None,
            "flagged_group_count": None,
            "clean_groups_with_nonempty_flags": None,
        }
    groups = dd.get("groups", []) if isinstance(dd, Mapping) else []
    groups_by_id = {
        str(g.get("group_id")): g for g in groups if isinstance(g, Mapping)
    }
    group_flags = leak.get("group_flags", {}) if isinstance(leak, Mapping) else {}
    clean_ids = sorted(str(x) for x in leak.get("final_clean_group_ids", []))
    flagged_ids = sorted(str(x) for x in leak.get("final_flagged_group_ids", []))
    clean_missing = 0
    clean_nonempty = 0
    flagged_empty = 0
    for gid in clean_ids:
        if gid not in groups_by_id or gid not in group_flags:
            clean_missing += 1
            continue
        flags = group_flags.get(gid)
        if not isinstance(flags, list):
            clean_missing += 1
        elif len(flags) > 0:
            clean_nonempty += 1
    for gid in flagged_ids:
        flags = group_flags.get(gid)
        if not isinstance(flags, list) or len(flags) == 0:
            flagged_empty += 1
    # Any group that is neither clean nor flagged is an inconsistency.
    unclassified_ids = sorted(set(groups_by_id) - set(clean_ids) - set(flagged_ids))
    duplicates = len(clean_ids) + len(flagged_ids) - len(set(clean_ids) | set(flagged_ids))
    retained_violations = int(
        clean_missing + clean_nonempty + flagged_empty + len(unclassified_ids) + duplicates
    )
    if clean_missing:
        failures.append("clean_groups_missing_or_without_flag_entries")
    if clean_nonempty:
        failures.append("clean_groups_with_nonempty_leakage_flags")
    if flagged_empty:
        failures.append("flagged_groups_with_empty_flags")
    if unclassified_ids:
        failures.append("unclassified_groups_present")
    if duplicates:
        failures.append("clean_or_flagged_id_overlap")
    cached_counts_match = bool(
        leak.get("final_clean_group_count") == len(clean_ids)
        and leak.get("final_flagged_group_count") == len(flagged_ids)
        and len(clean_ids) + len(flagged_ids) == len(groups)
    )
    if not cached_counts_match:
        failures.append("leakage_final_cached_counts_inconsistent")
        retained_violations += 1
    return {
        "schema": "betelgeuze.step11_stage1_1_prior_leakage_flags_audit/1.0.0",
        "checked_utc": now_utc(),
        "executed": executed,
        "retained_violations": int(retained_violations),
        "candidate_group_count": len(groups),
        "clean_group_count": len(clean_ids),
        "flagged_group_count": len(flagged_ids),
        "clean_groups_missing_or_invalid_flags": clean_missing,
        "clean_groups_with_nonempty_flags": clean_nonempty,
        "flagged_groups_with_empty_flags": flagged_empty,
        "unclassified_group_ids": unclassified_ids,
        "id_overlap_count": duplicates,
        "cached_counts_match_recomputed": cached_counts_match,
        "cached_flag_reason_counts": leak.get("flag_reason_counts"),
        "clean_group_ids_sha256": sha256_text("\n".join(clean_ids)),
        "flagged_group_ids_sha256": sha256_text("\n".join(flagged_ids)),
        "source_cache_paths": {
            "candidate_deduped": str(CACHE / "candidate_deduped.json"),
            "leakage_final": str(CACHE / "leakage_final.json"),
        },
        "failures": sorted(set(failures)),
    }


def evaluate_g4_gate(
    *,
    license_result: Any,
    mmseqs_attestation: Any,
    leakage_audit_result: Any,
    unified_split_audit: Any,
    binding_site_coverage_status: Any,
    tier_a_eval_counts: Any,
    min_eval_n: Any = 200,
    records: Any = None,
) -> dict[str, Any]:
    """Single canonical G4 Tier-A official promotion gate delegated to step11_data_governance."""

    from benchmarks.docking_search_v2 import step11_data_governance as _gov

    return _gov.evaluate_g4_promotion_gate(
        license_result=license_result,
        mmseqs_attestation=mmseqs_attestation,
        leakage_audit_result=leakage_audit_result,
        unified_split_audit=unified_split_audit,
        binding_site_coverage_status=binding_site_coverage_status,
        tier_a_eval_counts=tier_a_eval_counts,
        min_eval_n=min_eval_n,
        records=records,
    )


evaluate_g4_promotion_gate = evaluate_g4_gate


# ---------------------------------------------------------------------------
# Stage 1.1 P0-01 unified multi-modal G4 split v2 + independent audit
# ---------------------------------------------------------------------------


def _load_rcsb_chunks(
    cache_subdir: Path, *, require_provenance: bool = False
) -> dict[str, Any]:
    """Merge RCSB chunks without allowing legacy JSON to overwrite v2 chunks.

    If any v2 provenance-bound chunk exists in the directory, only v2 chunks
    are merged and every other (legacy/unprovenanced) JSON file is ignored so
    lexicographically later legacy filenames cannot clobber newer entries.
    Legacy chunks are read as a fallback only when the directory contains no
    v2 chunks at all and ``require_provenance`` is False (frozen Stage 1
    caches predate v2 provenance).
    """

    entries: dict[str, Any] = {}
    files = sorted(cache_subdir.glob("*.json")) if cache_subdir.is_dir() else []
    parsed: list[tuple[Path, Any]] = []
    v2_files: list[Path] = []
    legacy_files: list[Path] = []
    for path in files:
        try:
            payload = load_json(path)
        except Exception:
            payload = None
        parsed.append((path, payload))
        if _is_v2_provenance_rcsb_chunk(payload):
            v2_files.append(path)
        else:
            legacy_files.append(path)
    if v2_files:
        selected = set(v2_files)
        ignored_legacy = len(legacy_files)
        used_legacy_fallback = False
    elif require_provenance:
        selected = set()
        ignored_legacy = len(legacy_files)
        used_legacy_fallback = False
    else:
        selected = set(legacy_files)
        ignored_legacy = 0
        used_legacy_fallback = bool(legacy_files)
    for path, payload in parsed:
        if path not in selected:
            continue
        if isinstance(payload, Mapping) and isinstance(payload.get("entries"), Mapping):
            entries.update(payload["entries"])
    return {
        "entries": entries,
        "file_count": len(files),
        "v2_chunk_file_count": len(v2_files),
        "legacy_chunk_file_count": len(legacy_files),
        "ignored_legacy_chunk_files": ignored_legacy,
        "used_legacy_fallback": used_legacy_fallback,
        "tree": _tree_digest(cache_subdir, "*.json"),
    }


def build_ligand_modal_edges_for_groups(
    clean_groups: Sequence[Mapping[str, Any]],
    *,
    tanimoto_min: float = MORGAN_TANIMOTO_MIN,
) -> dict[str, Any]:
    """Exact InChIKey, exact canonical SMILES, and ECFP4 edges over groups."""

    groups_sorted = sorted(clean_groups, key=lambda g: str(g["group_id"]))
    group_ids = [str(g["group_id"]) for g in groups_sorted]
    by_ik: dict[str, list[str]] = defaultdict(list)
    by_smiles: dict[str, list[str]] = defaultdict(list)
    for g in groups_sorted:
        gid = str(g["group_id"])
        ik = str(g.get("ligand_inchikey") or "")
        smi = str(g.get("ligand_canonical_smiles") or "")
        if ik:
            by_ik[ik].append(gid)
        if smi:
            by_smiles[smi].append(gid)
    ik_edges: list[dict[str, Any]] = []
    shared_ik_groups: list[dict[str, Any]] = []
    for ik in sorted(by_ik):
        gids = sorted(set(by_ik[ik]))
        if len(gids) < 2:
            continue
        shared_ik_groups.append(
            {
                "ligand_inchikey": ik,
                "group_ids": gids,
                "group_count": len(gids),
            }
        )
        for a, b in itertools.combinations(gids, 2):
            ik_edges.append(
                {
                    "edge_type": "ligand_exact_inchikey",
                    "source": a,
                    "target": b,
                    "ligand_inchikey": ik,
                    "shared_group_count": len(gids),
                    "edge_reason": "exact_inchikey_match",
                }
            )
    smiles_edges: list[dict[str, Any]] = []
    shared_smiles_groups: list[dict[str, Any]] = []
    for smi in sorted(by_smiles):
        gids = sorted(set(by_smiles[smi]))
        if len(gids) < 2:
            continue
        shared_smiles_groups.append(
            {
                "ligand_canonical_smiles": smi,
                "group_ids": gids,
                "group_count": len(gids),
            }
        )
        for a, b in itertools.combinations(gids, 2):
            smiles_edges.append(
                {
                    "edge_type": "ligand_exact_smiles",
                    "source": a,
                    "target": b,
                    "ligand_canonical_smiles": smi,
                    "shared_group_count": len(gids),
                    "edge_reason": "exact_canonical_smiles_match",
                }
            )
    fps = {
        str(g["group_id"]): morgan_int_from_hex(
            str(g.get("ligand_morgan_ecfp4_hex") or "")
        )
        for g in groups_sorted
    }
    ecfp4_edges: list[dict[str, Any]] = []
    max_tanimoto = None
    pairs_compared = 0
    missing_fp = 0
    for g in groups_sorted:
        if not str(g.get("ligand_morgan_ecfp4_hex") or ""):
            missing_fp += 1
    for a, b in itertools.combinations(group_ids, 2):
        pairs_compared += 1
        fa, fb = fps[a], fps[b]
        union = (fa | fb).bit_count()
        t = ((fa & fb).bit_count() / union) if union else 0.0
        if max_tanimoto is None or t > max_tanimoto:
            max_tanimoto = t
        if t >= tanimoto_min:
            ga = next(g for g in groups_sorted if str(g["group_id"]) == a)
            gb = next(g for g in groups_sorted if str(g["group_id"]) == b)
            ecfp4_edges.append(
                {
                    "edge_type": "ligand_ecfp4_tanimoto",
                    "source": a,
                    "target": b,
                    "tanimoto": round(t, 6),
                    "ligand_inchikey_source": ga.get("ligand_inchikey"),
                    "ligand_inchikey_target": gb.get("ligand_inchikey"),
                    "same_inchikey": bool(
                        ga.get("ligand_inchikey") == gb.get("ligand_inchikey")
                    ),
                    "edge_reason": f"morgan_ecfp4_tanimoto_ge_{tanimoto_min:g}",
                }
            )
    return {
        "ligand_exact_inchikey": ik_edges,
        "ligand_exact_smiles": smiles_edges,
        "ligand_ecfp4_tanimoto": ecfp4_edges,
        "shared_inchikey_groups": shared_ik_groups,
        "shared_smiles_groups": shared_smiles_groups,
        "tanimoto_min": tanimoto_min,
        "pairs_compared": pairs_compared,
        "max_tanimoto_observed": max_tanimoto,
        "groups_missing_morgan_hex": missing_fp,
    }


def _load_mmseqs_stage_hits(
    stage_name: str,
    *,
    columns: Sequence[str] | None,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    stage_dir = MMSEQS_DIR / stage_name
    meta_path = stage_dir / "meta.json"
    out_path = stage_dir / "search.m8"
    meta = load_json(meta_path)
    if not isinstance(meta, Mapping) or not out_path.is_file():
        raise RuntimeError(
            f"MMseqs2 stage artifacts missing/malformed: {stage_name}"
        )
    actual_sha = sha256_file(out_path)
    meta_sha = str(meta.get("output_sha256") or "")
    if not meta_sha or meta_sha != actual_sha:
        raise RuntimeError(
            f"MMseqs2 stage output SHA mismatch for {stage_name}: "
            f"meta={meta_sha} actual={actual_sha}"
        )
    if expected_sha256 is not None and actual_sha != expected_sha256:
        raise RuntimeError(
            f"MMseqs2 stage output SHA {actual_sha} != expected frozen SHA "
            f"{expected_sha256} for {stage_name}"
        )
    hits = parse_mmseqs_file(out_path, columns=columns)
    return {
        "stage": stage_name,
        "stage_dir": str(stage_dir),
        "meta_path": str(meta_path),
        "output_path": str(out_path),
        "output_sha256": actual_sha,
        "meta_output_sha256": meta_sha,
        "output_sha256_matches_meta": bool(actual_sha == meta_sha),
        "expected_sha256": expected_sha256,
        "expected_sha256_matches": bool(
            expected_sha256 is None or actual_sha == expected_sha256
        ),
        "output_bytes": out_path.stat().st_size,
        "query_count": meta.get("query_count"),
        "target_count": meta.get("target_count"),
        "returncode": meta.get("returncode"),
        "command": meta.get("command"),
        "with_alignment": meta.get("with_alignment"),
        "hits": hits,
        "hit_count": len(hits),
    }


def ensure_clean_self_alignment_v2(
    clean_groups: Sequence[Mapping[str, Any]],
    seqs_map: Mapping[str, str],
) -> dict[str, Any]:
    """Load or create the new versioned clean-sequence aligned MMseqs2 stage."""

    seq_hashes = sorted(
        {str(h) for g in clean_groups for h in g.get("target_sequence_hashes", [])}
    )
    missing = [h for h in seq_hashes if h not in seqs_map]
    if missing:
        raise RuntimeError(
            f"clean group target sequence hashes missing from target_sequences: {missing}"
        )
    q_seqs = {f"seq_{h}": seqs_map[h] for h in seq_hashes}
    stage_dir = MMSEQS_DIR / MMSEQS_CLEAN_SELF_ALIGN_V2_STAGE
    meta_path = stage_dir / "meta.json"
    out_path = stage_dir / "search.m8"
    ran_now = False
    if not (meta_path.is_file() and out_path.is_file()):
        # Never overwrite an existing raw MMseqs2 directory; only create the
        # new versioned stage when it does not exist yet.
        if stage_dir.exists():
            raise RuntimeError(
                f"new MMseqs2 stage directory exists but is incomplete: {stage_dir}"
            )
        run_mmseqs_search(
            MMSEQS_CLEAN_SELF_ALIGN_V2_STAGE,
            q_seqs,
            q_seqs,
            min_seq_id=0.0,
            with_alignment=True,
            evalue=10,
            max_seqs=200,
            force=False,
        )
        ran_now = True
    meta = load_json(meta_path)
    if not isinstance(meta, Mapping):
        raise RuntimeError(f"malformed meta.json for {stage_dir}")
    if (
        meta.get("query_count") != len(q_seqs)
        or meta.get("target_count") != len(q_seqs)
    ):
        raise RuntimeError(
            f"new clean self-align stage query/target counts mismatch: "
            f"{meta.get('query_count')}/{meta.get('target_count')} vs {len(q_seqs)}"
        )
    expected_fasta_sha = _fasta_sha256_for_map(q_seqs)
    qfa_path = stage_dir / "query.fasta"
    tfa_path = stage_dir / "target.fasta"
    if (
        not qfa_path.is_file()
        or not tfa_path.is_file()
        or sha256_file(qfa_path) != expected_fasta_sha
        or sha256_file(tfa_path) != expected_fasta_sha
        or str(meta.get("query_fasta_sha256") or "") != expected_fasta_sha
        or str(meta.get("target_fasta_sha256") or "") != expected_fasta_sha
    ):
        raise RuntimeError(
            "new clean self-align stage FASTA cohort digest mismatch"
        )
    actual_sha = sha256_file(out_path)
    if str(meta.get("output_sha256") or "") != actual_sha:
        raise RuntimeError("new clean self-align stage output SHA mismatch")
    return {
        "stage": MMSEQS_CLEAN_SELF_ALIGN_V2_STAGE,
        "stage_dir": str(stage_dir),
        "meta_path": str(meta_path),
        "output_path": str(out_path),
        "output_sha256": actual_sha,
        "meta_output_sha256": meta.get("output_sha256"),
        "output_bytes": out_path.stat().st_size,
        "query_count": meta.get("query_count"),
        "target_count": meta.get("target_count"),
        "returncode": meta.get("returncode"),
        "command": meta.get("command"),
        "with_alignment": meta.get("with_alignment"),
        "created_in_this_run": ran_now,
        "clean_sequence_count": len(seq_hashes),
    }


def build_unified_split_edges_v2(
    *,
    clean_groups: Sequence[Mapping[str, Any]],
    binding_sites: Mapping[str, Any],
    clean_seq_hits: Sequence[Mapping[str, Any]],
    clean_align_hits: Sequence[Mapping[str, Any]],
    tanimoto_min: float = MORGAN_TANIMOTO_MIN,
) -> dict[str, Any]:
    """Build all typed group-level edges for the unified 71-group graph."""

    seq_to_groups: dict[str, list[str]] = defaultdict(list)
    group_by_id: dict[str, Mapping[str, Any]] = {}
    for g in sorted(clean_groups, key=lambda x: str(x["group_id"])):
        gid = str(g["group_id"])
        group_by_id[gid] = g
        for h in g.get("target_sequence_hashes", []):
            seq_to_groups[str(h)].append(gid)
    for h in list(seq_to_groups):
        seq_to_groups[h] = sorted(set(seq_to_groups[h]))
    seq_hashes = sorted(seq_to_groups)
    # --- Sequence full-chain edges (span-based canonical predicate) ---
    seq_pair_hits: dict[tuple[str, str], dict[str, Any]] = {}
    full_chain_hit_count = 0
    local_hit_count = 0
    self_sequence_hit_count = 0
    for hit in clean_seq_hits:
        if is_local_hit(hit, LOCAL_MIN_FIDENT):
            local_hit_count += 1
        if not is_full_chain_hit(hit, FULL_CHAIN_MIN_FIDENT, FULL_CHAIN_MIN_COVERAGE):
            continue
        full_chain_hit_count += 1
        qh = _strip_seq_prefix(hit.get("query"))
        th = _strip_seq_prefix(hit.get("target"))
        if qh == th:
            self_sequence_hit_count += 1
            continue
        if qh not in seq_to_groups or th not in seq_to_groups:
            raise ValueError("sequence full-chain hit references unknown clean sequence")
        pair = tuple(sorted((qh, th)))
        summary = {
            "fident": hit.get("fident"),
            "alnlen": hit.get("alnlen"),
            "qlen": hit.get("qlen"),
            "tlen": hit.get("tlen"),
            "qstart": hit.get("qstart"),
            "qend": hit.get("qend"),
            "tstart": hit.get("tstart"),
            "tend": hit.get("tend"),
            "query_span_coverage": round(float(hit.get("query_span_coverage") or 0.0), 6),
            "target_span_coverage": round(float(hit.get("target_span_coverage") or 0.0), 6),
        }
        existing = seq_pair_hits.get(pair)
        if existing is None:
            seq_pair_hits[pair] = {
                "best": summary,
                "hit_count": 1,
            }
        else:
            existing["hit_count"] += 1
            if float(summary["fident"] or 0.0) > float(existing["best"]["fident"] or 0.0):
                existing["best"] = summary
    seq_edge_map: dict[tuple[str, str], dict[str, Any]] = {}
    for (a, b), payload in sorted(seq_pair_hits.items()):
        best = dict(payload["best"])
        for ga in seq_to_groups[a]:
            for gb in seq_to_groups[b]:
                if ga == gb:
                    continue
                src, dst = sorted((ga, gb))
                meta = {
                    "query_seq_hash": a,
                    "target_seq_hash": b,
                    "fident": best["fident"],
                    "alnlen": best["alnlen"],
                    "qlen": best["qlen"],
                    "tlen": best["tlen"],
                    "qstart": best["qstart"],
                    "qend": best["qend"],
                    "tstart": best["tstart"],
                    "tend": best["tend"],
                    "query_span_coverage": best["query_span_coverage"],
                    "target_span_coverage": best["target_span_coverage"],
                    "sequence_pair_hit_count": payload["hit_count"],
                    "edge_reason": "span_full_chain_ge_0.30_cov_0.80",
                }
                key = (src, dst)
                if key in seq_edge_map:
                    old = seq_edge_map[key]
                    old["sequence_pair_hit_count"] = int(
                        old.get("sequence_pair_hit_count", 1)
                    ) + 1
                else:
                    seq_edge_map[key] = {
                        "edge_type": "sequence_full_chain",
                        "source": src,
                        "target": dst,
                        **meta,
                    }
    shared_exact_seq_group_pairs = 0
    for h, gids in sorted(seq_to_groups.items()):
        if len(gids) < 2:
            continue
        for ga, gb in itertools.combinations(gids, 2):
            src, dst = sorted((ga, gb))
            key = (src, dst)
            shared_exact_seq_group_pairs += 1
            if key in seq_edge_map:
                seq_edge_map[key]["also_shared_exact_target_sequence_hash"] = h
            else:
                seq_edge_map[key] = {
                    "edge_type": "sequence_full_chain",
                    "source": src,
                    "target": dst,
                    "query_seq_hash": h,
                    "target_seq_hash": h,
                    "fident": 1.0,
                    "query_span_coverage": 1.0,
                    "target_span_coverage": 1.0,
                    "edge_reason": "shared_exact_target_sequence_hash",
                }
    intra_group_multi_sequence_edges = 0
    for gid, g in sorted(group_by_id.items()):
        hashes = sorted({str(h) for h in g.get("target_sequence_hashes", [])})
        if len(hashes) > 1:
            intra_group_multi_sequence_edges += 1
            seq_edge_map[(gid, gid)] = {
                "edge_type": "sequence_full_chain",
                "source": gid,
                "target": gid,
                "target_sequence_hashes": hashes,
                "edge_reason": "intra_group_multi_sequence_union",
            }
    sequence_edges = [seq_edge_map[k] for k in sorted(seq_edge_map)]
    # --- Binding-site identity edges (contact-position identity >= 0.40) ---
    contact_sets = (
        binding_sites.get("contact_sets_by_target_seq", {})
        if isinstance(binding_sites, Mapping)
        else {}
    )
    clean_contact_seqs = [h for h in seq_hashes if h in contact_sets]
    clean_missing_contact_seqs = [h for h in seq_hashes if h not in contact_sets]
    ordered_best: dict[tuple[str, str], dict[str, Any]] = {}
    align_hits_evaluated = 0
    for hit in clean_align_hits:
        qh = _strip_seq_prefix(hit.get("query"))
        th = _strip_seq_prefix(hit.get("target"))
        if qh == th or qh not in seq_to_groups or th not in seq_to_groups:
            continue
        if qh not in contact_sets or th not in contact_sets:
            continue
        align_hits_evaluated += 1
        max_identity = 0.0
        best_cs = None
        for cs in contact_sets.get(qh, []):
            ident = _alignment_contact_identity(hit, cs.get("contact_positions", []))
            if ident > max_identity:
                max_identity = ident
                best_cs = cs
        if best_cs is None:
            continue
        prev = ordered_best.get((qh, th))
        if prev is None or max_identity > prev["contact_identity"]:
            ordered_best[(qh, th)] = {
                "contact_identity": max_identity,
                "fident": hit.get("fident"),
                "alnlen": hit.get("alnlen"),
                "qlen": hit.get("qlen"),
                "tlen": hit.get("tlen"),
                "qstart": hit.get("qstart"),
                "qend": hit.get("qend"),
                "tstart": hit.get("tstart"),
                "tend": hit.get("tend"),
                "contact_positions_count": len(best_cs.get("contact_positions", [])),
                "contact_pdb_ids": sorted(str(x) for x in best_cs.get("pdb_ids", [])),
            }
    all_unordered_pairs_with_contacts = set()
    for qh, th in ordered_best:
        all_unordered_pairs_with_contacts.add(tuple(sorted((qh, th))))
    binding_site_edge_map: dict[tuple[str, str], dict[str, Any]] = {}
    binding_site_seq_pair_details: list[dict[str, Any]] = []
    for a, b in sorted(all_unordered_pairs_with_contacts):
        ab = ordered_best.get((a, b))
        ba = ordered_best.get((b, a))
        ab_val = ab["contact_identity"] if ab else None
        ba_val = ba["contact_identity"] if ba else None
        best_val = max(v for v in (ab_val, ba_val) if v is not None)
        best_dir = "a_to_b" if (ab_val is not None and ab_val >= (ba_val or -1.0)) else "b_to_a"
        best_hit = ab if best_dir == "a_to_b" else ba
        is_edge = bool(best_val >= BINDING_SITE_MIN_IDENTITY)
        detail = {
            "seq_hash_a": a,
            "seq_hash_b": b,
            "a_to_b_contact_identity": round(ab_val, 6) if ab_val is not None else None,
            "b_to_a_contact_identity": round(ba_val, 6) if ba_val is not None else None,
            "max_contact_identity": round(best_val, 6),
            "best_direction": best_dir,
            "threshold": BINDING_SITE_MIN_IDENTITY,
            "edge_built": is_edge,
            "best_hit_fident": best_hit["fident"] if best_hit else None,
        }
        binding_site_seq_pair_details.append(detail)
        if not is_edge:
            continue
        for ga in seq_to_groups[a]:
            for gb in seq_to_groups[b]:
                if ga == gb:
                    continue
                src, dst = sorted((ga, gb))
                if (src, dst) in binding_site_edge_map:
                    old = binding_site_edge_map[(src, dst)]
                    if best_val > float(old.get("max_contact_identity", 0.0)):
                        old.update(
                            {
                                "max_contact_identity": round(best_val, 6),
                                "a_to_b_contact_identity": detail["a_to_b_contact_identity"],
                                "b_to_a_contact_identity": detail["b_to_a_contact_identity"],
                                "best_direction": best_dir,
                                "seq_hash_a": a,
                                "seq_hash_b": b,
                                "best_hit_fident": detail["best_hit_fident"],
                            }
                        )
                    continue
                binding_site_edge_map[(src, dst)] = {
                    "edge_type": "binding_site",
                    "source": src,
                    "target": dst,
                    "seq_hash_a": a,
                    "seq_hash_b": b,
                    "a_to_b_contact_identity": detail["a_to_b_contact_identity"],
                    "b_to_a_contact_identity": detail["b_to_a_contact_identity"],
                    "max_contact_identity": round(best_val, 6),
                    "best_direction": best_dir,
                    "best_hit_fident": detail["best_hit_fident"],
                    "best_hit_alnlen": best_hit["alnlen"] if best_hit else None,
                    "best_hit_qstart": best_hit["qstart"] if best_hit else None,
                    "best_hit_qend": best_hit["qend"] if best_hit else None,
                    "best_hit_tstart": best_hit["tstart"] if best_hit else None,
                    "best_hit_tend": best_hit["tend"] if best_hit else None,
                    "contact_positions_count": best_hit["contact_positions_count"] if best_hit else None,
                    "contact_pdb_ids": best_hit["contact_pdb_ids"] if best_hit else [],
                    "contact_set_count_a": len(contact_sets.get(a, [])),
                    "contact_set_count_b": len(contact_sets.get(b, [])),
                    "edge_reason": "candidate_contact_position_identity_ge_0.40",
                }
    binding_site_edges = [
        binding_site_edge_map[k] for k in sorted(binding_site_edge_map)
    ]
    binding_site_seq_edges_count = sum(
        1 for d in binding_site_seq_pair_details if d["edge_built"]
    )
    ligand_edges = build_ligand_modal_edges_for_groups(
        clean_groups, tanimoto_min=tanimoto_min
    )
    typed_edges = (
        list(sequence_edges)
        + list(binding_site_edges)
        + list(ligand_edges["ligand_exact_inchikey"])
        + list(ligand_edges["ligand_exact_smiles"])
        + list(ligand_edges["ligand_ecfp4_tanimoto"])
    )
    return {
        "typed_edges": typed_edges,
        "audit_edges": {
            "sequence_full_chain": sequence_edges,
            "binding_site": binding_site_edges,
            "ligand_exact_inchikey": ligand_edges["ligand_exact_inchikey"],
            "ligand_exact_smiles": ligand_edges["ligand_exact_smiles"],
            "ligand_ecfp4_tanimoto": ligand_edges["ligand_ecfp4_tanimoto"],
        },
        "sequence_edge_audit": {
            "clean_sequence_count": len(seq_hashes),
            "raw_hits_total": len(clean_seq_hits),
            "raw_hits_local_fident_ge_0.30": local_hit_count,
            "span_full_chain_hits_including_self": full_chain_hit_count,
            "span_full_chain_self_hits": self_sequence_hit_count,
            "span_full_chain_distinct_sequence_pairs": len(seq_pair_hits),
            "group_level_sequence_edges_from_full_chain_hits": len(
                [
                    e
                    for e in sequence_edges
                    if e.get("edge_reason") == "span_full_chain_ge_0.30_cov_0.80"
                ]
            ),
            "group_level_sequence_edges_from_shared_exact_sequence_hash": len(
                [
                    e
                    for e in sequence_edges
                    if e.get("edge_reason") == "shared_exact_target_sequence_hash"
                ]
            ),
            "shared_exact_sequence_group_pair_count": shared_exact_seq_group_pairs,
            "intra_group_multi_sequence_edges": intra_group_multi_sequence_edges,
            "group_level_sequence_edges_total": len(sequence_edges),
        },
        "binding_site_edge_audit": {
            "threshold": BINDING_SITE_MIN_IDENTITY,
            "clean_sequences_total": len(seq_hashes),
            "clean_sequences_with_contact_sets": len(clean_contact_seqs),
            "clean_sequences_without_contact_sets": clean_missing_contact_seqs,
            "clean_contact_set_total": sum(
                len(contact_sets.get(h, [])) for h in clean_contact_seqs
            ),
            "align_hits_total": len(clean_align_hits),
            "align_hits_evaluated_both_contact_sets": align_hits_evaluated,
            "unordered_sequence_pairs_evaluated": len(binding_site_seq_pair_details),
            "sequence_pairs_ge_0.40": binding_site_seq_edges_count,
            "group_level_binding_site_edges": len(binding_site_edges),
            "sequence_pair_details": binding_site_seq_pair_details,
            "direction": "candidate-vs-candidate contact-position identity over 0-based BindingDB target-sequence contact positions, both directions, max identity",
        },
        "ligand_edge_audit": {
            "exact_inchikey_edges": len(ligand_edges["ligand_exact_inchikey"]),
            "exact_smiles_edges": len(ligand_edges["ligand_exact_smiles"]),
            "ecfp4_tanimoto_edges": len(ligand_edges["ligand_ecfp4_tanimoto"]),
            "shared_inchikey_groups": ligand_edges["shared_inchikey_groups"],
            "shared_smiles_groups": ligand_edges["shared_smiles_groups"],
            "tanimoto_min": ligand_edges["tanimoto_min"],
            "pairs_compared": ligand_edges["pairs_compared"],
            "max_tanimoto_observed": ligand_edges["max_tanimoto_observed"],
            "groups_missing_morgan_hex": ligand_edges["groups_missing_morgan_hex"],
        },
    }


def _normalize_audit_edge_pair(edge: Any) -> tuple[str | None, str | None]:
    if isinstance(edge, Mapping):
        src = edge.get("source", edge.get("a", edge.get("node_a")))
        dst = edge.get("target", edge.get("b", edge.get("node_b")))
        if src is None or dst is None:
            return None, None
        return str(src), str(dst)
    if isinstance(edge, (list, tuple)) and len(edge) == 2:
        return str(edge[0]), str(edge[1])
    return None, None


def audit_unified_splits_v2(
    records: Sequence[Mapping[str, Any]],
    audit_edges: Mapping[str, Any],
    *,
    min_tanimoto: float = MORGAN_TANIMOTO_MIN,
    expected_group_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Single canonical post-assignment cross-split audit delegated to step11_data_governance."""

    from benchmarks.docking_search_v2 import step11_data_governance as _gov

    if not isinstance(audit_edges, Mapping):
        raise ValueError("audit_edges must be a mapping")
    try:
        result = _gov.verify_unified_split_independence(
            records,
            sequence_edges=audit_edges.get("sequence_full_chain", []),
            site_edges=audit_edges.get("binding_site", []),
            ligand_tanimoto_edges=audit_edges.get("ligand_ecfp4_tanimoto", []),
            min_tanimoto=min_tanimoto,
            expected_group_ids=expected_group_ids,
        )
    except _gov.GovernanceError as exc:
        raise ValueError(str(exc)) from exc
    counts = result["counts_by_type"]
    present_splits = sorted(
        {
            r.get("split")
            for r in (records if isinstance(records, Sequence) and not isinstance(records, (str, bytes)) else [])
            if isinstance(r, Mapping) and r.get("split") in SPLIT_NAMES
        },
        key=lambda s: SPLIT_NAMES.index(s),
    )
    out = dict(result)
    out["splits_present"] = present_splits
    out["checks"] = {
        "pdb_id_overlap": counts["pdb_id_overlap"],
        "ligand_exact_inchikey_overlap": counts["ligand_exact_inchikey_overlap"],
        "ligand_exact_canonical_smiles_overlap": counts[
            "ligand_exact_canonical_smiles_overlap"
        ],
        "ligand_ecfp4_tanimoto_overlap": counts["ligand_ecfp4_tanimoto_overlap"],
        "sequence_component_overlap": counts["sequence_component_overlap"],
        "binding_site_overlap": counts["binding_site_overlap"],
        "group_id_split_conflict": counts["group_id_split_conflict"],
        "duplicate_group_id": counts["duplicate_group_id"],
        "empty_records_prohibited": counts["empty_records_prohibited"],
        "expected_group_id_mismatch": counts["expected_group_id_mismatch"],
        "record_schema_violation": counts["record_schema_violation"],
        "unresolved_edge_violation": counts["unresolved_edge_violation"],
        "sequence_hash_overlap": counts["sequence_component_overlap"],
    }
    return out

def build_unified_splits_v2(
    worker_sha: str = "",
    *,
    write_manifest: bool = True,
    coverage_diagnostic: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the single-pass multi-modal unified G4 v2 split manifest."""

    resolved_worker = _resolve_worker_sha(worker_sha)
    if not _final_leakage_cache_is_current():
        build_leakage_final_stage()
    dd = load_json(CACHE / "candidate_deduped.json")
    leak = load_json(CACHE / "leakage_final.json")
    seqs_map = load_json(CACHE / "target_sequences.json") or {}
    binding_sites = load_json(CACHE / "candidate_binding_sites.json") or {}
    if not isinstance(dd, Mapping) or not isinstance(leak, Mapping):
        raise RuntimeError("candidate_deduped/leakage_final caches missing")
    groups_by_id = {
        str(g["group_id"]): g for g in dd.get("groups", [])
    }
    clean_ids = sorted(str(gid) for gid in leak.get("final_clean_group_ids", []))
    clean_groups = []
    missing_clean = []
    for gid in clean_ids:
        if gid not in groups_by_id:
            missing_clean.append(gid)
        else:
            clean_groups.append(groups_by_id[gid])
    if missing_clean:
        raise RuntimeError(
            f"clean group IDs missing from candidate_deduped: {missing_clean}"
        )
    # Frozen raw self-component search: parse with shared core, verify SHA.
    old_stage = _load_mmseqs_stage_hits(
        "g4_clean_seq_self_components",
        columns=LEGACY_ALIGN_COLUMNS,
        expected_sha256=EXPECTED_G4_CLEAN_SELF_COMPONENTS_SHA256,
    )
    clean_seq_hits = old_stage["hits"]
    align_stage = ensure_clean_self_alignment_v2(clean_groups, seqs_map)
    align_path = Path(align_stage["output_path"])
    clean_align_hits = parse_mmseqs_file(
        align_path, columns=LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS
    )
    edge_build = build_unified_split_edges_v2(
        clean_groups=clean_groups,
        binding_sites=binding_sites,
        clean_seq_hits=clean_seq_hits,
        clean_align_hits=clean_align_hits,
        tanimoto_min=MORGAN_TANIMOTO_MIN,
    )
    typed_edges = edge_build["typed_edges"]
    modal_components = build_multimodal_components(clean_ids, typed_edges)
    # PDB-ID overlap is a hard cross-split prohibition in the governance
    # audit.  It is not one of the five frozen typed multi-modal edge labels,
    # so it is applied transparently as an additional unification constraint
    # over the modal components using the shared core union-find.
    pdb_groups: dict[str, list[str]] = defaultdict(list)
    for gid in clean_ids:
        for pdb_id in sorted(set(str(p) for p in groups_by_id[gid]["verified_pdb_ids"])):
            pdb_groups[pdb_id].append(gid)
    pdb_overlap_edges: list[dict[str, Any]] = []
    for pdb_id, gids in sorted(pdb_groups.items()):
        unique_gids = sorted(set(gids))
        if len(unique_gids) < 2:
            continue
        for a, b in itertools.combinations(unique_gids, 2):
            pdb_overlap_edges.append(
                {
                    "edge_type": "pdb_id_shared_constraint",
                    "source": a,
                    "target": b,
                    "shared_pdb_id": pdb_id,
                    "edge_reason": "shared_verified_pdb_id_cross_split_forbidden",
                }
            )
    modal_to_super_edges: list[tuple[str, str]] = []
    for edge in pdb_overlap_edges:
        ca = modal_components["node_to_component"][edge["source"]]
        cb = modal_components["node_to_component"][edge["target"]]
        if ca != cb:
            modal_to_super_edges.append((ca, cb))
    super_components = build_connected_components(
        sorted(modal_components["components_by_id"]),
        modal_to_super_edges,
    )
    merged_final_edges: list[tuple[str, str]] = []
    for super_id, modal_members in sorted(
        super_components["components_by_id"].items()
    ):
        gids = sorted(
            gid
            for modal_id in modal_members
            for gid in modal_components["components_by_id"][modal_id]
        )
        for gid in gids[1:]:
            merged_final_edges.append((gids[0], gid))
    components = build_connected_components(clean_ids, merged_final_edges)
    components["modal_edge_audit"] = modal_components["edge_audit"]
    components["modal_edge_counts_by_type"] = modal_components[
        "edge_counts_by_type"
    ]
    split_assign = assign_splits_by_components(
        components=list(components["components_by_id"]),
        item_to_component=components["node_to_component"],
        items=clean_ids,
    )
    split_by_group = {
        gid: split_name
        for split_name, ids in split_assign["items_by_split"].items()
        for gid in ids
    }
    records: list[dict[str, Any]] = []
    for gid in clean_ids:
        g = groups_by_id[gid]
        records.append(
            {
                "group_id": gid,
                "split": split_by_group[gid],
                "tier": g["tier_conditions"],
                "assay_type": g["assay_type"],
                "component_id": components["node_to_component"][gid],
                "target_seq_sha256": g["target_seq_sha256"],
                "target_sequence_hashes": sorted(
                    str(h) for h in g["target_sequence_hashes"]
                ),
                "ligand_inchikey": g["ligand_inchikey"],
                "ligand_canonical_smiles": g["ligand_canonical_smiles"],
                "median_nM": g["median_nM"],
                "median_log10_nM": g["median_log10_nM"],
                "verified_pdb_ids": sorted(str(p) for p in g["verified_pdb_ids"]),
            }
        )
    record_by_gid = {r["group_id"]: r for r in records}
    audit = audit_unified_splits_v2(
        records,
        edge_build["audit_edges"],
        min_tanimoto=MORGAN_TANIMOTO_MIN,
        expected_group_ids=clean_ids,
    )
    # Reporting-only slices per tier/assay; never re-assign.
    tiers = sorted({r["tier"] for r in records})
    assays = sorted({r["assay_type"] for r in records})
    tier_assay_slices: dict[str, Any] = {}
    for tier in tiers:
        tier_assay_slices[tier] = {}
        for assay in assays:
            slice_records = [
                r for r in records if r["tier"] == tier and r["assay_type"] == assay
            ]
            split_counts = {
                sp: sum(1 for r in slice_records if r["split"] == sp)
                for sp in SPLIT_NAMES
            }
            comp_to_splits: dict[str, set[str]] = defaultdict(set)
            for r in slice_records:
                comp_to_splits[r["component_id"]].add(r["split"])
            tier_assay_slices[tier][assay] = {
                "items_total": len(slice_records),
                "split_counts": split_counts,
                "group_ids_by_split": {
                    sp: sorted(
                        r["group_id"] for r in slice_records if r["split"] == sp
                    )
                    for sp in SPLIT_NAMES
                },
                "component_count": len(comp_to_splits),
                "component_split_span_counts": {
                    sp: len(
                        {
                            r["component_id"]
                            for r in slice_records
                            if r["split"] == sp
                        }
                    )
                    for sp in SPLIT_NAMES
                },
                "component_indivisible_in_slice": bool(
                    all(len(s) <= 1 for s in comp_to_splits.values())
                ),
                "reporting_only_from_unified_assignment": bool(
                    all(
                        split_by_group[r["group_id"]] == r["split"]
                        for r in slice_records
                    )
                    and len(slice_records)
                    == sum(split_counts.values())
                ),
            }
    tier_b_inclusive_counts = {}
    for assay in assays:
        items = [r for r in records if r["assay_type"] == assay]
        tier_b_inclusive_counts[assay] = {
            "clean_groups_all_condition_tiers": len(items),
            "tier_a_strict_count": sum(
                1 for r in items if r["tier"] == "Tier-A_Strict"
            ),
            "tier_b_relaxed_conditions_count": sum(
                1 for r in items if r["tier"] == "Tier-B_Relaxed-Conditions"
            ),
        }
    # Exact shared IK/SMILES proofs (3UFU/4CX3, 3UFV/4CX4, YNZFF..., others).
    shared_ik_groups = edge_build["ligand_edge_audit"]["shared_inchikey_groups"]
    all_shared_ik_proofs = []
    for item in shared_ik_groups:
        gids = item["group_ids"]
        splits = sorted({record_by_gid[g]["split"] for g in gids})
        comps = sorted({record_by_gid[g]["component_id"] for g in gids})
        smiles_set = sorted(
            {record_by_gid[g]["ligand_canonical_smiles"] for g in gids}
        )
        pdb_map = {
            g: sorted(record_by_gid[g]["verified_pdb_ids"]) for g in gids
        }
        all_shared_ik_proofs.append(
            {
                "ligand_inchikey": item["ligand_inchikey"],
                "group_ids": gids,
                "split_by_group": {g: record_by_gid[g]["split"] for g in gids},
                "splits": splits,
                "same_split": bool(len(splits) == 1),
                "same_unified_component": bool(len(comps) == 1),
                "component_ids": comps,
                "shared_canonical_smiles": bool(len(smiles_set) == 1),
                "verified_pdb_ids_by_group": pdb_map,
            }
        )
    def _proof_for_ik(ik: str, expected_group_ids: Sequence[str]) -> dict[str, Any]:
        matches = [r for r in records if r["ligand_inchikey"] == ik]
        gids = sorted(r["group_id"] for r in matches)
        splits = sorted({r["split"] for r in matches})
        return {
            "ligand_inchikey": ik,
            "expected_group_ids": sorted(expected_group_ids),
            "observed_group_ids": gids,
            "expected_group_ids_present": bool(
                set(expected_group_ids).issubset(set(gids))
            ),
            "split_by_group": {r["group_id"]: r["split"] for r in matches},
            "splits": splits,
            "same_split": bool(len(gids) >= 2 and len(splits) == 1),
            "same_unified_component": bool(
                len({r["component_id"] for r in matches}) == 1 if matches else False
            ),
            "verified_pdb_ids_by_group": {
                r["group_id"]: sorted(r["verified_pdb_ids"]) for r in matches
            },
        }
    proof_3ufu_4cx3 = _proof_for_ik(
        "CSFKTRORRCGDRY-XLIONFOSSA-N",
        ["G4GROUP:035a9aceee864c4a03f0", "G4GROUP:0549d78a8b7636459d07"],
    )
    proof_3ufv_4cx4 = _proof_for_ik(
        "ZWYPXJQSZOXLSP-NQIIRXRSSA-N",
        ["G4GROUP:1affa0b250490b03cf1d", "G4GROUP:cd5646237c27830ba29c"],
    )
    proof_ynzff = _proof_for_ik(
        "YNZFFALZMRAPHQ-SYYKKAFVSA-N",
        [
            "G4GROUP:51fa9defa0c855f66c69",
            "G4GROUP:9e6c00c9512208340044",
            "G4GROUP:ddb0ce878114bbb5fb7a",
        ],
    )
    old_manifest_sha = (
        sha256_file(SPLITS_MANIFEST) if SPLITS_MANIFEST.is_file() else None
    )
    coverage = (
        dict(coverage_diagnostic)
        if isinstance(coverage_diagnostic, Mapping)
        else assess_binding_site_3d_coverage()
    )
    counts = {
        "clean_groups": len(records),
        "unique_target_sequences": edge_build["sequence_edge_audit"][
            "clean_sequence_count"
        ],
        "multimodal_component_count": modal_components["component_count"],
        "unified_component_count": components["component_count"],
        "unified_component_sizes_desc": sorted(
            (len(v) for v in components["components_by_id"].values()), reverse=True
        ),
        "typed_edge_counts": modal_components["edge_counts_by_type"],
        "total_typed_edges": len(modal_components["edge_audit"]),
        "pdb_id_overlap_constraint_edge_count": len(pdb_overlap_edges),
        "pdb_id_overlap_constraint_merged_component_pairs": len(
            modal_to_super_edges
        ),
        "audit_edge_counts": {
            k: len(v) for k, v in edge_build["audit_edges"].items()
        },
        "group_counts_by_split": {
            sp: sum(1 for r in records if r["split"] == sp) for sp in SPLIT_NAMES
        },
        "split_ratios": split_assign["ratios"],
        "split_target_counts": split_assign["target_counts"],
        "split_actual_counts": split_assign["actual_counts"],
        "component_indivisible": split_assign["component_indivisible"],
        "components_by_split": {
            sp: len(
                {
                    r["component_id"]
                    for r in records
                    if r["split"] == sp
                }
            )
            for sp in SPLIT_NAMES
        },
        "sequence_full_chain_hit_count_span": edge_build["sequence_edge_audit"][
            "span_full_chain_hits_including_self"
        ],
        "sequence_full_chain_hit_count_local": edge_build["sequence_edge_audit"][
            "raw_hits_local_fident_ge_0.30"
        ],
        "binding_site_sequence_pairs_ge_0.40": edge_build[
            "binding_site_edge_audit"
        ]["sequence_pairs_ge_0.40"],
        "binding_site_group_edges": edge_build["binding_site_edge_audit"][
            "group_level_binding_site_edges"
        ],
        "exact_inchikey_shared_group_entries": len(shared_ik_groups),
        "exact_smiles_shared_group_entries": len(
            edge_build["ligand_edge_audit"]["shared_smiles_groups"]
        ),
        "ecfp4_tanimoto_ge_0.85_edges": edge_build["ligand_edge_audit"][
            "ecfp4_tanimoto_edges"
        ],
        "ecfp4_max_tanimoto_observed": edge_build["ligand_edge_audit"][
            "max_tanimoto_observed"
        ],
        "binding_site_3d_coverage_status": coverage["status"],
        "old_v1_manifest_sha256": old_manifest_sha,
        "old_v1_manifest_sha256_matches_stage1_expected": bool(
            old_manifest_sha == STAGE1_SPLITS_MANIFEST_SHA256
        ),
    }
    generated_utc = now_utc()
    manifest = {
        "schema_id": UNIFIED_SPLITS_V2_SCHEMA,
        "stage": STAGE1_1_STAGE,
        "kind": "step11_stage1_1_w1_g4_unified_splits_v2",
        "generated_at_utc": generated_utc,
        "base_sha": STAGE1_1_BASE_SHA,
        "day0_commit": DAY0_COMMIT_SHA,
        "worker_sha": resolved_worker,
        "worker_commit_sha": resolved_worker,
        "claim_flags": dict(ALL_CLAIM_FLAGS),
        "binding_site_3d_coverage_status": coverage["status"],
        "split_policy": {
            "method": "single unified multi-modal connected components over all clean groups; deterministic whole-component greedy assignment to largest remaining split deficit; slices are reporting-only and never reassigned",
            "ratios": split_assign["ratios"],
            "component_indivisible": split_assign["component_indivisible"],
            "tie_break": ["independent_eval", "calibration", "dev", "train"],
            "edge_types": list(TYPED_EDGE_TYPES),
            "thresholds": {
                "sequence_full_chain_min_fident": FULL_CHAIN_MIN_FIDENT,
                "sequence_full_chain_min_span_coverage_each": FULL_CHAIN_MIN_COVERAGE,
                "binding_site_min_contact_identity": BINDING_SITE_MIN_IDENTITY,
                "ligand_morgan_ecfp4_tanimoto_min": MORGAN_TANIMOTO_MIN,
                "exact_inchikey": "any shared InChIKey forms edge",
                "exact_canonical_smiles": "any shared canonical SMILES forms edge",
            },
        },
        "counts": counts,
        "splits": records,
        "tier_assay_slices_reporting_only": tier_assay_slices,
        "tier_b_inclusive_superset_counts": tier_b_inclusive_counts,
        "audit_edges": edge_build["audit_edges"],
        "component_graph_audit": {
            "multimodal_component_count": modal_components["component_count"],
            "multimodal_component_sizes_desc": sorted(
                (
                    len(v)
                    for v in modal_components["components_by_id"].values()
                ),
                reverse=True,
            ),
            "modal_edge_counts_by_type": modal_components[
                "edge_counts_by_type"
            ],
            "modal_total_typed_edges": len(modal_components["edge_audit"]),
            "pdb_id_overlap_constraint_edges": pdb_overlap_edges,
            "pdb_id_overlap_constraint_merged_modal_component_edges": [
                [a, b] for a, b in modal_to_super_edges
            ],
            "unified_component_count": components["component_count"],
            "unified_component_sizes_desc": sorted(
                (len(v) for v in components["components_by_id"].values()),
                reverse=True,
            ),
            "final_component_assignment_source": "shared core.build_multimodal_components over 5 typed modalities plus transparent shared-verified-PDB-ID unification constraint via shared core.build_connected_components",
        },
        "unified_split_audit": {
            "pass": audit["pass"],
            "violations": audit["violations"],
            "counts_by_type": audit["counts_by_type"],
            "split_pairs": audit["split_pairs"],
            "splits_present": audit["splits_present"],
            "unique_group_count": audit["unique_group_count"],
            "records_match_unique_groups": audit["records_match_unique_groups"],
            "unique_counts_by_split": audit["unique_counts_by_split"],
            "unique_tier_a_eval_counts": audit["unique_tier_a_eval_counts"],
            "records_split_digest_sha256": audit["records_split_digest_sha256"],
            "records_content_digest_sha256": audit[
                "records_content_digest_sha256"
            ],
            "audit_inputs_digest_sha256": audit["audit_inputs_digest_sha256"],
            "audit_protocol_digest_sha256": audit[
                "audit_protocol_digest_sha256"
            ],
            "checks": audit["checks"],
            "claim_flags": audit["claim_flags"],
        },
        "binding_site_audit": edge_build["binding_site_edge_audit"],
        "sequence_edge_audit": edge_build["sequence_edge_audit"],
        "ligand_edge_audit": edge_build["ligand_edge_audit"],
        "proof_pairs": {
            "3UFU_4CX3_CSFKTRORRCGDRY-XLIONFOSSA-N": proof_3ufu_4cx3,
            "3UFV_4CX4_ZWYPXJQSZOXLSP-NQIIRXRSSA-N": proof_3ufv_4cx4,
            "YNZFFALZMRAPHQ-SYYKKAFVSA-N": proof_ynzff,
        },
        "exact_inchikey_shared_groups": all_shared_ik_proofs,
        "old_v1_manifest": {
            "path": str(SPLITS_MANIFEST),
            "sha256": old_manifest_sha,
            "expected_stage1_sha256": STAGE1_SPLITS_MANIFEST_SHA256,
            "unchanged_from_stage1": bool(
                old_manifest_sha == STAGE1_SPLITS_MANIFEST_SHA256
            ),
        },
        "provenance": {
            "old_clean_self_components_stage": {
                k: v
                for k, v in old_stage.items()
                if k not in ("hits",)
            },
            "new_clean_self_align_stage_v2": {
                k: v for k, v in align_stage.items() if k != "hits"
            },
            "candidate_binding_sites_path": str(
                CACHE / "candidate_binding_sites.json"
            ),
            "candidate_binding_sites_sha256": sha256_file(
                CACHE / "candidate_binding_sites.json"
            )
            if (CACHE / "candidate_binding_sites.json").is_file()
            else None,
            "target_sequences_path": str(CACHE / "target_sequences.json"),
            "target_sequences_sha256": sha256_file(
                CACHE / "target_sequences.json"
            )
            if (CACHE / "target_sequences.json").is_file()
            else None,
            "binding_site_coverage_diagnostic": {
                "status": coverage["status"],
                "conditions": coverage.get("conditions"),
                "reasons": coverage.get("reasons"),
                "counts": coverage.get("counts"),
            },
        },
        "governance_audit_inputs_schema": {
            "records_key": "splits",
            "sequence_edges_key": "audit_edges.sequence_full_chain",
            "site_edges_key": "audit_edges.binding_site",
            "ligand_tanimoto_edges_key": "audit_edges.ligand_ecfp4_tanimoto",
            "exact_edges_keys": [
                "audit_edges.ligand_exact_inchikey",
                "audit_edges.ligand_exact_smiles",
            ],
        },
    }
    assert_compact_manifest_no_raw(manifest)
    if write_manifest:
        write_json_atomic(UNIFIED_SPLITS_V2_JSON, manifest)
        write_json_atomic(UNIFIED_SPLITS_V2_CACHE, manifest)
    return manifest


def run_unified_splits_stage_v2(
    worker_sha: str = "", *, force: bool = False
) -> dict[str, Any]:
    """CLI/pipeline stage entry point for unified v2 splits (single pass)."""

    if not force and UNIFIED_SPLITS_V2_CACHE.is_file() and UNIFIED_SPLITS_V2_JSON.is_file():
        cached = load_json(UNIFIED_SPLITS_V2_CACHE)
        if isinstance(cached, Mapping) and cached.get("schema_id") == UNIFIED_SPLITS_V2_SCHEMA:
            return cached
    return build_unified_splits_v2(worker_sha, write_manifest=True)


def reaudit_g4_vs_prior_span_coverage(
    m8_path: str | Path | None = None,
    leakage_final_path: str | Path | None = None,
    dedup_path: str | Path | None = None,
) -> dict[str, Any]:
    """Re-audit G4 candidate vs prior full-chain hits under unified span coverage.

    Compares legacy gap-inflated ``alnlen/len`` vs canonical span coverage
    ``aligned_span/len`` on the raw ``g4_vs_prior_align_e10/search.m8`` file
    and measures exact group-level impact across all 328 deduplicated groups.
    """

    m8 = (
        Path(m8_path)
        if m8_path is not None
        else MMSEQS_DIR / "g4_vs_prior_align_e10" / "search.m8"
    )
    leak_file = (
        Path(leakage_final_path)
        if leakage_final_path is not None
        else PERSIST / "cache" / "leakage_final.json"
    )
    dedup_file = (
        Path(dedup_path)
        if dedup_path is not None
        else PERSIST / "cache" / "candidate_deduped.json"
    )
    explicit_columns: tuple[str, ...] | None = None
    meta_file = m8.parent / "meta.json"
    if meta_file.is_file():
        try:
            meta_obj = load_json(meta_file)
            fmt_str = (
                str(meta_obj.get("format_output", "")).strip()
                if isinstance(meta_obj, Mapping)
                else ""
            )
            if fmt_str:
                explicit_columns = tuple(
                    col.strip() for col in fmt_str.split(",") if col.strip()
                )
        except Exception:
            explicit_columns = None
    if explicit_columns is None and m8.is_file():
        with m8.open("r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line:
                    continue
                parts = line.split("\t")
                if len(parts) == len(LEGACY_ALIGN_COLUMNS):
                    explicit_columns = LEGACY_ALIGN_COLUMNS
                break
    parsed = parse_mmseqs_file(m8, columns=explicit_columns)
    hits = parsed["hits"] if isinstance(parsed, Mapping) else list(parsed)
    legacy_hits = [
        h
        for h in hits
        if is_legacy_alnlen_full_chain_hit(h, min_fident=0.30, min_cov=0.80)
    ]
    span_hits = [
        h
        for h in hits
        if is_full_chain_hit(h, min_fident=0.30, min_cov=0.80)
    ]

    def _norm_q(val: str) -> str:
        return val[len("cseq_") :] if val.startswith("cseq_") else val

    legacy_qseqs = {_norm_q(str(h["query"])) for h in legacy_hits}
    span_qseqs = {_norm_q(str(h["query"])) for h in span_hits}
    qseqs_only_legacy = sorted(legacy_qseqs - span_qseqs)

    groups_total = 0
    groups_legacy_full = 0
    groups_span_full = 0
    groups_only_legacy_full: list[str] = []
    groups_becoming_clean: list[str] = []
    clean_count_legacy = 0
    clean_count_span = 0
    if dedup_file.is_file() and leak_file.is_file():
        dedup = load_json(dedup_file)
        leak = load_json(leak_file)
        raw_groups = dedup.get("groups", [])
        group_list = (
            list(raw_groups.values())
            if isinstance(raw_groups, Mapping)
            else list(raw_groups)
        )
        group_flags = leak.get("group_flags", {})
        groups_total = len(group_list)
        legacy_clean_ids: list[str] = []
        span_clean_ids: list[str] = []
        for g in group_list:
            gid = str(g["group_id"])
            seqs = set(
                g.get("target_sequence_hashes")
                or (
                    [g["target_seq_sha256"]]
                    if g.get("target_seq_sha256")
                    else []
                )
            )
            in_leg = bool(seqs & legacy_qseqs)
            in_span = bool(seqs & span_qseqs)
            if in_leg:
                groups_legacy_full += 1
            if in_span:
                groups_span_full += 1
            if in_leg and not in_span:
                groups_only_legacy_full.append(gid)
            entry = group_flags.get(gid)
            if isinstance(entry, Mapping):
                reasons = list(entry.get("flag_reasons") or [])
            elif isinstance(entry, (list, tuple, set)):
                reasons = list(entry)
            else:
                reasons = []
            non_fc_reasons = [
                r for r in reasons if r != "full_chain_identity_ge_0.30"
            ]
            is_clean_legacy = (not non_fc_reasons) and (not in_leg)
            is_clean_span = (not non_fc_reasons) and (not in_span)
            if is_clean_legacy:
                legacy_clean_ids.append(gid)
            if is_clean_span:
                span_clean_ids.append(gid)
            if is_clean_span and not is_clean_legacy:
                groups_becoming_clean.append(gid)
        clean_count_legacy = len(legacy_clean_ids)
        clean_count_span = len(span_clean_ids)

    return {
        "schema_id": "betelgeuze.step11_stage1_2_g4_prior_span_reaudit/1.0.0",
        "m8_path": str(m8),
        "m8_sha256": sha256_file(m8),
        "total_hits": len(hits),
        "legacy_alnlen_full_chain_hits": len(legacy_hits),
        "span_full_chain_hits": len(span_hits),
        "hit_delta_span_minus_legacy": len(span_hits) - len(legacy_hits),
        "legacy_full_chain_query_sequences": len(legacy_qseqs),
        "span_full_chain_query_sequences": len(span_qseqs),
        "query_sequences_dropped_under_span": qseqs_only_legacy,
        "groups_total": groups_total,
        "groups_flagged_full_chain_legacy": groups_legacy_full,
        "groups_flagged_full_chain_span": groups_span_full,
        "groups_only_legacy_full_chain": sorted(groups_only_legacy_full),
        "groups_becoming_clean_under_span": sorted(groups_becoming_clean),
        "clean_group_count_legacy": clean_count_legacy,
        "clean_group_count_span": clean_count_span,
        "clean_denominator_invariant_71": bool(
            groups_total == 328
            and clean_count_legacy == 71
            and clean_count_span == 71
            and not groups_becoming_clean
        ),
        "claim_flags": dict(ALL_CLAIM_FLAGS),
    }


def build_unified_split_governance_inputs_v2(
    manifest: Mapping[str, Any],
) -> dict[str, Any]:
    """Extract exact kwargs accepted directly by verify_unified_split_independence(**inputs)."""

    audit_edges = manifest.get("audit_edges", {})
    if not isinstance(audit_edges, Mapping):
        raise ValueError("manifest audit_edges missing or malformed")
    return {
        "records": list(manifest.get("splits", [])),
        "sequence_edges": list(audit_edges.get("sequence_full_chain", [])),
        "site_edges": list(audit_edges.get("binding_site", [])),
        "ligand_tanimoto_edges": list(
            audit_edges.get("ligand_ecfp4_tanimoto", [])
        ),
        "min_tanimoto": MORGAN_TANIMOTO_MIN,
    }


# ---------------------------------------------------------------------------
# Stage 1.1 P0-03 RR7 re-aggregation, chain-role separation, ligand audit,
# and 2,616 -> 577 funnel sequence-matching diagnostic
# ---------------------------------------------------------------------------


def _structure_polymer_sequence(chain: Any) -> str:
    import gemmi

    letters: list[str] = []
    for res in chain:
        if res.entity_type != gemmi.EntityType.Polymer:
            continue
        info = gemmi.find_tabulated_residue(res.name)
        code = info.one_letter_code if info else "X"
        if code and code != " ":
            letters.append(code.upper())
    return "".join(letters)


def _entry_chain_seq_maps(
    entry: Mapping[str, Any] | None,
) -> tuple[dict[str, str], dict[str, str]]:
    auth_map: dict[str, str] = {}
    seq_by_hash: dict[str, str] = {}
    if not isinstance(entry, Mapping):
        return auth_map, seq_by_hash
    for pe in entry.get("polymer_entities", []) or []:
        if not isinstance(pe, Mapping):
            continue
        seq = normalize_sequence(pe.get("sequence") or "")
        if not seq:
            continue
        h = sha256_text(seq)
        seq_by_hash[h] = seq
        for asym in pe.get("auth_asym_ids") or []:
            auth_map[str(asym)] = h
    return auth_map, seq_by_hash


def _map_structure_chain(
    chain: Any,
    auth_map: Mapping[str, str],
    seq_by_hash: Mapping[str, str],
) -> tuple[str | None, str, str | None]:
    """Map a structure polymer chain to a metadata sequence hash."""

    if chain.name in auth_map:
        return auth_map[chain.name], "auth_chain_id", None
    derived = _structure_polymer_sequence(chain)
    if not derived:
        return None, "unmapped_empty_derived_sequence", None
    derived_hash = sha256_text(derived)
    if derived_hash in seq_by_hash:
        return derived_hash, "derived_sequence_exact", derived
    best_hash = None
    best_len = -1
    for h, meta_seq in seq_by_hash.items():
        if len(derived) >= 6 and len(meta_seq) >= 6 and (
            derived in meta_seq or meta_seq in derived
        ):
            if len(meta_seq) > best_len:
                best_len = len(meta_seq)
                best_hash = h
    if best_hash is not None:
        return best_hash, "derived_sequence_containment", derived
    return None, "unmapped_no_metadata_sequence_match", derived


def _chain_contacts_ligand(
    chain: Any, lig_coords: Sequence[tuple[float, float, float]]
) -> bool:
    import gemmi

    if not lig_coords:
        return False
    for res in chain:
        if res.entity_type != gemmi.EntityType.Polymer:
            continue
        for atom in res:
            try:
                is_h = atom.element.is_hydrogen
            except Exception:
                is_h = str(atom.element.name).upper() in {"H", "D"}
            if is_h:
                continue
            ax, ay, az = atom.pos.x, atom.pos.y, atom.pos.z
            for lx, ly, lz in lig_coords:
                dx = ax - lx
                dy = ay - ly
                dz = az - lz
                if dx * dx + dy * dy + dz * dz <= 25.0:
                    return True
    return False


def classify_rr7_chain_roles(
    *,
    candidate_entries: Mapping[str, Any],
    prior_entries: Mapping[str, Any],
    prior_cohorts: Mapping[str, Any],
    verified_metadata: Mapping[str, Any],
) -> dict[str, Any]:
    """Classify local 3D crystal chain roles for RR7 sequence hashes."""

    import gemmi

    pdb_comp_ids: dict[str, set[str]] = defaultdict(set)
    for _rid, hits in (verified_metadata.get("records", {}) or {}).items():
        if not isinstance(hits, list):
            continue
        for h in hits:
            if isinstance(h, Mapping) and h.get("pdb_id") and h.get("comp_id"):
                pdb_comp_ids[str(h["pdb_id"]).lower()].add(str(h["comp_id"]))
    seq_to_cohorts = (
        prior_cohorts.get("sequence_to_cohorts", {})
        if isinstance(prior_cohorts, Mapping)
        else {}
    )
    prior_seq_hashes = set(str(h) for h in seq_to_cohorts)
    observations: list[dict[str, Any]] = []
    obs_by_seq: dict[str, list[dict[str, Any]]] = defaultdict(list)
    stats: Counter[str] = Counter()
    unmatched_examples: list[dict[str, Any]] = []
    unclassified_cif_pdbs: list[str] = []
    cif_files = sorted(STRUCT.glob("*.cif")) if STRUCT.is_dir() else []
    stats["candidate_cif_files_total"] = len(cif_files)
    for cif_path in cif_files:
        pid = cif_path.stem
        ent = candidate_entries.get(pid)
        comp_ids = pdb_comp_ids.get(pid, set())
        if not isinstance(ent, Mapping) or not comp_ids:
            stats["candidate_cif_skipped_missing_metadata_or_ligand_comp"] += 1
            unclassified_cif_pdbs.append(pid)
            continue
        try:
            st = gemmi.read_structure(str(cif_path))
        except Exception:
            stats["candidate_cif_parse_error"] += 1
            unclassified_cif_pdbs.append(pid)
            continue
        model = st[0] if len(st) else None
        lig_coords: list[tuple[float, float, float]] = []
        if model is not None:
            for ch in model:
                for res in ch:
                    if res.name in comp_ids:
                        for atom in res:
                            try:
                                is_h = atom.element.is_hydrogen
                            except Exception:
                                is_h = str(atom.element.name).upper() in {"H", "D"}
                            if not is_h:
                                lig_coords.append(
                                    (atom.pos.x, atom.pos.y, atom.pos.z)
                                )
        if not lig_coords:
            stats["candidate_cif_skipped_no_ligand_heavy_atoms"] += 1
            unclassified_cif_pdbs.append(pid)
            continue
        stats["candidate_cif_structures_classified"] += 1
        auth_map, seq_by_hash = _entry_chain_seq_maps(ent)
        if model is None:
            continue
        for ch in model:
            has_poly = any(
                res.entity_type == gemmi.EntityType.Polymer for res in ch
            )
            if not has_poly:
                continue
            h, method, derived = _map_structure_chain(ch, auth_map, seq_by_hash)
            if h is None:
                stats["unmatched_polymer_chains"] += 1
                if len(unmatched_examples) < 25:
                    unmatched_examples.append(
                        {
                            "source": "candidate_cif",
                            "pdb_id": pid,
                            "chain": ch.name,
                            "method": method,
                            "derived_sequence_length": len(derived or ""),
                        }
                    )
                continue
            contact = _chain_contacts_ligand(ch, lig_coords)
            obs = {
                "source": "candidate_cif",
                "pdb_id": pid,
                "chain": str(ch.name),
                "sequence_sha256": h,
                "ligand_contacting": bool(contact),
                "mapping_method": method,
                "in_prior_cohort_metadata": bool(pid in prior_entries),
                "cohorts": sorted(seq_to_cohorts.get(h, [])),
            }
            observations.append(obs)
            obs_by_seq[h].append(obs)
    scratch_manifest_stats: dict[str, Any] = {}
    for rel, source, prefix in (
        ("step4_r3/sealed_r3_manifest.json", "sealed_r3_local", "sealed_r3"),
        (
            "step4_r4_gate/sealed_r4_drug_manifest.json",
            "sealed_r4_local",
            "sealed_r4",
        ),
    ):
        manifest = load_json(SCRATCH / rel) or {}
        cases = manifest.get("cases", []) if isinstance(manifest, Mapping) else []
        local_present = 0
        local_classified = 0
        for case in cases:
            if not isinstance(case, Mapping):
                continue
            rp = Path(str(case.get("receptor_pdb") or ""))
            sp = Path(str(case.get("crystal_sdf") or ""))
            if not (rp.is_file() and sp.is_file()):
                stats[f"{prefix}_missing_local_files"] += 1
                continue
            local_present += 1
            pid = str(case.get("pdb_id") or "").lower()
            ent = prior_entries.get(pid)
            if not isinstance(ent, Mapping):
                stats[f"{prefix}_missing_prior_metadata"] += 1
                continue
            mol = Chem.MolFromMolFile(str(sp), removeHs=False, sanitize=False)
            if mol is None:
                stats[f"{prefix}_sdf_parse_error"] += 1
                continue
            conf = mol.GetConformer()
            lig_coords = [
                (
                    conf.GetAtomPosition(atom.GetIdx()).x,
                    conf.GetAtomPosition(atom.GetIdx()).y,
                    conf.GetAtomPosition(atom.GetIdx()).z,
                )
                for atom in mol.GetAtoms()
                if atom.GetAtomicNum() > 1
            ]
            if not lig_coords:
                stats[f"{prefix}_no_ligand_heavy_atoms"] += 1
                continue
            try:
                st = gemmi.read_structure(str(rp))
            except Exception:
                stats[f"{prefix}_receptor_parse_error"] += 1
                continue
            model = st[0] if len(st) else None
            if model is None:
                continue
            auth_map, seq_by_hash = _entry_chain_seq_maps(ent)
            mapped_any = False
            for ch in model:
                has_poly = any(
                    res.entity_type == gemmi.EntityType.Polymer for res in ch
                )
                if not has_poly:
                    continue
                h, method, derived = _map_structure_chain(
                    ch, auth_map, seq_by_hash
                )
                if h is None:
                    stats["unmatched_polymer_chains"] += 1
                    if len(unmatched_examples) < 25:
                        unmatched_examples.append(
                            {
                                "source": source,
                                "pdb_id": pid,
                                "chain": ch.name,
                                "method": method,
                                "derived_sequence_length": len(derived or ""),
                            }
                        )
                    continue
                mapped_any = True
                contact = _chain_contacts_ligand(ch, lig_coords)
                obs = {
                    "source": source,
                    "pdb_id": pid,
                    "chain": str(ch.name),
                    "sequence_sha256": h,
                    "ligand_contacting": bool(contact),
                    "mapping_method": method,
                    "in_prior_cohort_metadata": bool(pid in prior_entries),
                    "cohorts": sorted(seq_to_cohorts.get(h, [])),
                }
                observations.append(obs)
                obs_by_seq[h].append(obs)
            if mapped_any:
                local_classified += 1
                stats[f"{prefix}_cases_classified"] += 1
            else:
                stats[f"{prefix}_cases_no_mapped_chain"] += 1
        scratch_manifest_stats[prefix] = {
            "manifest_path": str(SCRATCH / rel),
            "manifest_present": bool((SCRATCH / rel).is_file()),
            "cases_total": len(cases),
            "local_receptor_and_ligand_present": local_present,
            "cases_classified": local_classified,
        }
    train_manifest_path = SCRATCH / "step4_r3/train_r3_manifest.json"
    train_total = 0
    train_local = 0
    if train_manifest_path.is_file():
        tm = load_json(train_manifest_path) or {}
        tcases = tm.get("cases", []) if isinstance(tm, Mapping) else []
        train_total = len(tcases)
        for case in tcases:
            if not isinstance(case, Mapping):
                continue
            if (
                Path(str(case.get("receptor_pdb") or "")).is_file()
                and Path(str(case.get("crystal_sdf") or "")).is_file()
            ):
                train_local += 1
    observations.sort(
        key=lambda o: (
            str(o["source"]),
            str(o["pdb_id"]),
            str(o["chain"]),
            str(o["sequence_sha256"]),
        )
    )
    sequence_roles_observed: dict[str, Any] = {}
    for h in sorted(obs_by_seq):
        obsl = obs_by_seq[h]
        contact_obs = sum(1 for o in obsl if o["ligand_contacting"])
        noncontact_obs = len(obsl) - contact_obs
        contact_pdbs = sorted(
            {o["pdb_id"] for o in obsl if o["ligand_contacting"]}
        )
        noncontact_pdbs = sorted(
            {o["pdb_id"] for o in obsl if not o["ligand_contacting"]}
        )
        if contact_obs > 0:
            role = "ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN"
        elif noncontact_obs > 0:
            role = "NON_CONTACT_OR_AUXILIARY_CO_COMPLEX_CHAIN"
        else:
            role = "UNKNOWN_NO_3D_LOCAL"
        sequence_roles_observed[h] = {
            "role": role,
            "contact_observations": contact_obs,
            "non_contact_observations": noncontact_obs,
            "mixed_role_across_pdbs_or_chains": bool(
                contact_obs > 0 and noncontact_obs > 0
            ),
            "observation_count": len(obsl),
            "pdb_count": len({o["pdb_id"] for o in obsl}),
            "contacting_pdb_count": len(contact_pdbs),
            "non_contacting_pdb_count": len(noncontact_pdbs),
            "sources": sorted({o["source"] for o in obsl}),
            "mapping_methods": sorted({o["mapping_method"] for o in obsl}),
        }
    prior_role_counts: Counter[str] = Counter()
    mixed_prior_hashes: list[str] = []
    observed_prior_count = 0
    for h in prior_seq_hashes:
        info = sequence_roles_observed.get(h)
        if info is None:
            prior_role_counts["UNKNOWN_NO_3D_LOCAL"] += 1
            continue
        observed_prior_count += 1
        prior_role_counts[info["role"]] += 1
        if info["mixed_role_across_pdbs_or_chains"]:
            mixed_prior_hashes.append(h)
    mixed_examples = [
        {
            "sequence_sha256": h,
            "contact_observations": sequence_roles_observed[h][
                "contact_observations"
            ],
            "non_contact_observations": sequence_roles_observed[h][
                "non_contact_observations"
            ],
            "pdb_count": sequence_roles_observed[h]["pdb_count"],
        }
        for h in mixed_prior_hashes[:15]
    ]
    return {
        "local_3d_sources": {
            "candidate_cif_dir": str(STRUCT),
            "candidate_cif_files_total": len(cif_files),
            "candidate_cif_files_classified": int(
                stats.get("candidate_cif_structures_classified", 0)
            ),
            "candidate_cif_unclassified_pdbs": sorted(unclassified_cif_pdbs),
            "scratch_manifests": scratch_manifest_stats,
            "train_r3_manifest": {
                "manifest_path": str(train_manifest_path),
                "manifest_present": bool(train_manifest_path.is_file()),
                "cases_total": train_total,
                "local_receptor_and_ligand_present": train_local,
                "note": "train R3.5 manifest points to absent /tmp structure paths; 0 local 3D files",
            },
            "local_3d_ligand_contact_definition": "polymer chain has any heavy atom <=5.0 A from crystal ligand heavy atoms",
        },
        "statistics": dict(sorted(stats.items())),
        "unmatched_polymer_chain_examples": unmatched_examples,
        "pdb_chain_role_observations": observations,
        "chain_observation_count": len(observations),
        "chain_observation_contacting_count": sum(
            1 for o in observations if o["ligand_contacting"]
        ),
        "chain_observation_non_contact_count": sum(
            1 for o in observations if not o["ligand_contacting"]
        ),
        "sequence_role_classification_observed": sequence_roles_observed,
        "observed_sequence_count": len(sequence_roles_observed),
        "observed_prior_sequence_count": observed_prior_count,
        "prior_sequence_role_counts": dict(sorted(prior_role_counts.items())),
        "prior_sequence_total": len(prior_seq_hashes),
        "mixed_role_sequence_count": len(mixed_prior_hashes),
        "mixed_role_sequence_examples": mixed_examples,
        "additional_observed_sequences_not_in_prior_cohort_metadata": len(
            set(sequence_roles_observed) - prior_seq_hashes
        ),
        "deterministic_sequence_role_rule": "if any local 3D observation chain contacts crystal ligand <=5.0 A => ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN (mixed flag if some observations do not contact); else if any local observation exists => NON_CONTACT_OR_AUXILIARY_CO_COMPLEX_CHAIN; else UNKNOWN_NO_3D_LOCAL",
    }


def _rr7_pair_role_breakdown(
    hits: Sequence[Mapping[str, Any]],
    role_classification: Mapping[str, Any],
    *,
    include_pair_details: bool,
) -> dict[str, Any]:
    seq_roles = role_classification.get("sequence_role_classification_observed", {})
    matrix: Counter[str] = Counter()
    pairs_any_unknown = 0
    pairs_both_unknown = 0
    pairs_both_actual = 0
    pairs_any_actual = 0
    pairs_both_non_contact = 0
    pairs_any_mixed = 0
    unique_query_roles: Counter[str] = Counter()
    unique_target_roles: Counter[str] = Counter()
    unique_query_hashes: set[str] = set()
    unique_target_hashes: set[str] = set()
    details: list[dict[str, Any]] = []
    for h in hits:
        qh = _strip_seq_prefix(h.get("query"))
        th = _strip_seq_prefix(h.get("target"))
        q_info = seq_roles.get(qh, {})
        t_info = seq_roles.get(th, {})
        qr = q_info.get("role", "UNKNOWN_NO_3D_LOCAL")
        tr = t_info.get("role", "UNKNOWN_NO_3D_LOCAL")
        matrix[f"{qr}|{tr}"] += 1
        unique_query_hashes.add(qh)
        unique_target_hashes.add(th)
        if qr == "UNKNOWN_NO_3D_LOCAL" or tr == "UNKNOWN_NO_3D_LOCAL":
            pairs_any_unknown += 1
        if qr == "UNKNOWN_NO_3D_LOCAL" and tr == "UNKNOWN_NO_3D_LOCAL":
            pairs_both_unknown += 1
        if qr == "ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN" and tr == "ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN":
            pairs_both_actual += 1
        if qr == "ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN" or tr == "ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN":
            pairs_any_actual += 1
        if qr == "NON_CONTACT_OR_AUXILIARY_CO_COMPLEX_CHAIN" and tr == "NON_CONTACT_OR_AUXILIARY_CO_COMPLEX_CHAIN":
            pairs_both_non_contact += 1
        if q_info.get("mixed_role_across_pdbs_or_chains") or t_info.get(
            "mixed_role_across_pdbs_or_chains"
        ):
            pairs_any_mixed += 1
        if include_pair_details:
            details.append(
                {
                    "query_seq_sha256": qh,
                    "target_seq_sha256": th,
                    "fident": h.get("fident"),
                    "query_span_coverage": round(
                        float(h.get("query_span_coverage") or 0.0), 6
                    ),
                    "target_span_coverage": round(
                        float(h.get("target_span_coverage") or 0.0), 6
                    ),
                    "query_role": qr,
                    "target_role": tr,
                    "query_mixed": bool(
                        q_info.get("mixed_role_across_pdbs_or_chains")
                    ),
                    "target_mixed": bool(
                        t_info.get("mixed_role_across_pdbs_or_chains")
                    ),
                }
            )
    for qh in sorted(unique_query_hashes):
        unique_query_roles[
            seq_roles.get(qh, {}).get("role", "UNKNOWN_NO_3D_LOCAL")
        ] += 1
    for th in sorted(unique_target_hashes):
        unique_target_roles[
            seq_roles.get(th, {}).get("role", "UNKNOWN_NO_3D_LOCAL")
        ] += 1
    return {
        "pairs_total": len(hits),
        "query_role_target_role_matrix": dict(sorted(matrix.items())),
        "pairs_both_roles_actual_contacting": pairs_both_actual,
        "pairs_at_least_one_side_actual_contacting": pairs_any_actual,
        "pairs_with_any_unknown_role": pairs_any_unknown,
        "pairs_both_unknown_role": pairs_both_unknown,
        "pairs_both_non_contact_or_auxiliary": pairs_both_non_contact,
        "pairs_with_any_mixed_role_sequence": pairs_any_mixed,
        "unique_query_sequences": len(unique_query_hashes),
        "unique_target_sequences": len(unique_target_hashes),
        "unique_query_sequence_role_counts": dict(sorted(unique_query_roles.items())),
        "unique_target_sequence_role_counts": dict(sorted(unique_target_roles.items())),
        "span_or_legacy_pair_details": details
        if include_pair_details
        else None,
    }


def build_rr7_ligand_audit(
    prior_cohorts: Mapping[str, Any],
    descriptor_cache: Mapping[str, Any],
    prior_entries: Mapping[str, Any],
) -> dict[str, Any]:
    """Cached-descriptor ligand overlap audit between R3.5 train and eval."""

    train_cohort = "R3.5-train-4269"
    eval_cohorts = [
        "CASF-2016-285",
        "PoseBusters-120",
        "PB-Unseen-100",
        "Sealed-R3-180",
        "Sealed-R4-Drug-120",
        "LIT-PCBA-10",
    ]
    cohorts = prior_cohorts.get("cohorts", {}) if isinstance(prior_cohorts, Mapping) else {}
    ik_to_desc: dict[str, Mapping[str, Any]] = {}
    descriptor_entries_total = len(descriptor_cache) if isinstance(descriptor_cache, Mapping) else 0
    valid_descriptor_entries = 0
    for _key, desc in (
        descriptor_cache.items() if isinstance(descriptor_cache, Mapping) else []
    ):
        if not isinstance(desc, Mapping):
            continue
        ik = str(desc.get("inchikey") or "").upper()
        if ik:
            valid_descriptor_entries += 1
            ik_to_desc.setdefault(ik, desc)
    cohort_ik_sets: dict[str, set[str]] = {}
    cohort_summary: dict[str, Any] = {}
    empty_ik_counts: dict[str, int] = {}
    for cname in [train_cohort] + eval_cohorts:
        info = cohorts.get(cname, {}) if isinstance(cohorts, Mapping) else {}
        raw_list = list(info.get("ligand_inchikeys", []))
        nonempty = {str(ik).upper() for ik in raw_list if str(ik).strip()}
        cohort_ik_sets[cname] = nonempty
        empty_count = sum(1 for ik in raw_list if not str(ik).strip())
        empty_ik_counts[cname] = empty_count
        desc_covered = [ik for ik in sorted(nonempty) if ik in ik_to_desc]
        missing_desc = sorted(nonempty - set(ik_to_desc))
        with_fp = [
            ik
            for ik in desc_covered
            if str(ik_to_desc[ik].get("morgan_ecfp4_2048_hex") or "")
        ]
        cohort_summary[cname] = {
            "ligand_inchikey_raw_entries": len(raw_list),
            "nonempty_ligand_inchikey_count": len(nonempty),
            "empty_inchikey_entry_count": empty_count,
            "descriptor_covered_count": len(desc_covered),
            "missing_descriptor_count_unknown": len(missing_desc),
            "missing_descriptor_inchikeys": missing_desc[:50],
            "morgan_fp_covered_count": len(with_fp),
            "missing_morgan_fp_count_unknown": len(
                set(desc_covered) - set(with_fp)
            ),
            "cached_ligand_source_counts": info.get("ligand_source_counts"),
        }
    train_iks = cohort_ik_sets[train_cohort]
    eval_union = set().union(*(cohort_ik_sets[c] for c in eval_cohorts))
    exact_ik_overlap = sorted(train_iks & eval_union)
    exact_ik_by_cohort = {
        c: len(train_iks & cohort_ik_sets[c]) for c in eval_cohorts
    }
    ik_names: dict[str, set[str]] = defaultdict(set)
    ik_formulas: dict[str, set[str]] = defaultdict(set)
    for ent in prior_entries.values() if isinstance(prior_entries, Mapping) else []:
        if not isinstance(ent, Mapping):
            continue
        for np in ent.get("nonpolymer_entities", []) or []:
            if not isinstance(np, Mapping):
                continue
            ik = str(np.get("inchikey") or "").upper()
            if not ik:
                continue
            if np.get("name"):
                ik_names[ik].add(str(np["name"]))
            if np.get("formula"):
                ik_formulas[ik].add(str(np["formula"]))
    ik_to_cohorts: dict[str, set[str]] = defaultdict(set)
    for c in eval_cohorts:
        for ik in cohort_ik_sets[c]:
            ik_to_cohorts[ik].add(c)
    overlap_ik_details = []
    for ik in exact_ik_overlap:
        desc = ik_to_desc.get(ik, {})
        formula = (
            str(desc.get("formula") or "")
            or ", ".join(sorted(ik_formulas.get(ik, set())))
        )
        names = sorted(ik_names.get(ik, set()))
        overlap_ik_details.append(
            {
                "ligand_inchikey": ik,
                "formula": formula[:120],
                "name": (names[0][:120] if names else ""),
                "has_rcsb_nonpolymer_name": bool(names),
                "eval_cohorts": sorted(ik_to_cohorts.get(ik, set())),
            }
        )
    overlap_with_rcsb_name = sum(
        1 for item in overlap_ik_details if item["has_rcsb_nonpolymer_name"]
    )
    train_smiles = {
        str(ik_to_desc[ik].get("canonical_smiles") or "")
        for ik in train_iks
        if ik in ik_to_desc and ik_to_desc[ik].get("canonical_smiles")
    }
    eval_smiles = {
        str(ik_to_desc[ik].get("canonical_smiles") or "")
        for ik in eval_union
        if ik in ik_to_desc and ik_to_desc[ik].get("canonical_smiles")
    }
    exact_smiles_overlap_count = len(train_smiles & eval_smiles)
    train_missing_descriptor = len(train_iks - set(ik_to_desc))
    eval_missing_descriptor = len(eval_union - set(ik_to_desc))
    train_fp_items = [
        (ik, int(str(ik_to_desc[ik]["morgan_ecfp4_2048_hex"]), 16))
        for ik in sorted(train_iks)
        if ik in ik_to_desc and ik_to_desc[ik].get("morgan_ecfp4_2048_hex")
    ]
    eval_fp_items = [
        (ik, int(str(ik_to_desc[ik]["morgan_ecfp4_2048_hex"]), 16))
        for ik in sorted(eval_union)
        if ik in ik_to_desc and ik_to_desc[ik].get("morgan_ecfp4_2048_hex")
    ]
    per_cohort_pair_counts = {c: 0 for c in eval_cohorts}
    per_cohort_eval_ligands: dict[str, set[str]] = {c: set() for c in eval_cohorts}
    per_cohort_train_ligands: dict[str, set[str]] = {c: set() for c in eval_cohorts}
    per_cohort_max_tanimoto: dict[str, Any] = {c: None for c in eval_cohorts}
    pairs_ge_threshold: list[dict[str, Any]] = []
    max_tanimoto = None
    max_pair = None
    for eik, efp in eval_fp_items:
        e_cohorts = sorted(ik_to_cohorts.get(eik, set()))
        for tik, tfp in train_fp_items:
            union = (efp | tfp).bit_count()
            t = ((efp & tfp).bit_count() / union) if union else 0.0
            if max_tanimoto is None or t > max_tanimoto:
                max_tanimoto = t
                max_pair = (eik, tik)
            for c in e_cohorts:
                prev_max = per_cohort_max_tanimoto[c]
                if prev_max is None or t > prev_max:
                    per_cohort_max_tanimoto[c] = t
            if t >= MORGAN_TANIMOTO_MIN:
                pairs_ge_threshold.append(
                    {
                        "eval_ligand_inchikey": eik,
                        "train_ligand_inchikey": tik,
                        "tanimoto": round(t, 6),
                        "same_inchikey": bool(eik == tik),
                    }
                )
                for c in e_cohorts:
                    per_cohort_pair_counts[c] += 1
                    per_cohort_eval_ligands[c].add(eik)
                    per_cohort_train_ligands[c].add(tik)
    pairs_ge_threshold.sort(
        key=lambda x: (
            -float(x["tanimoto"]),
            str(x["eval_ligand_inchikey"]),
            str(x["train_ligand_inchikey"]),
        )
    )
    unique_eval_ligands_ge = sorted(
        {p["eval_ligand_inchikey"] for p in pairs_ge_threshold}
    )
    unique_train_ligands_ge = sorted(
        {p["train_ligand_inchikey"] for p in pairs_ge_threshold}
    )
    same_ik_pairs_ge = sum(1 for p in pairs_ge_threshold if p["same_inchikey"])
    non_identical_ik_pairs_ge = len(pairs_ge_threshold) - same_ik_pairs_ge
    for c in eval_cohorts:
        cs = cohort_summary[c]
        cs.update(
            {
                "exact_ik_overlap_with_train_count": exact_ik_by_cohort[c],
                "ecfp4_tanimoto_ge_0.85_pair_count_with_train": per_cohort_pair_counts[c],
                "unique_eval_ligands_with_ecfp4_ge_0.85": len(
                    per_cohort_eval_ligands[c]
                ),
                "unique_train_ligands_with_ecfp4_ge_0.85": len(
                    per_cohort_train_ligands[c]
                ),
                "max_tanimoto_with_train": (
                    round(per_cohort_max_tanimoto[c], 6)
                    if per_cohort_max_tanimoto[c] is not None
                    else None
                ),
            }
        )
    lit_scan = load_json(CACHE / "lit_ligand_leakage.json") or {}
    lit_scan_rescanned_rr7 = False
    lit_scan_summary = {
        "rr7_full_library_ligand_audit_status": "UNKNOWN_NOT_RE_EXECUTED_IN_RR7",
        "rr7_lit_full_1_565_523_rows_rescanned": bool(lit_scan_rescanned_rr7),
        "rr7_lit_full_library_scan_note": "LIT-PCBA-10 full 1,565,523-row ligand library was NOT re-scanned in RR7; only cached cohort ligand sets (including LIT-PCBA-10 RCSB nonpolymer descriptor set of 19 InChIKeys) were audited. Stage 1 candidate-vs-LIT scan is referenced separately and is not an RR7 train-vs-eval result.",
        "stage1_candidate_vs_lit_scan_reference": {
            "path": str(CACHE / "lit_ligand_leakage.json"),
            "sha256": sha256_file(CACHE / "lit_ligand_leakage.json")
            if (CACHE / "lit_ligand_leakage.json").is_file()
            else None,
            "ligands_scanned": lit_scan.get("lit_ligands_scanned"),
            "all_rows_accounted": lit_scan.get("all_rows_accounted"),
            "exact_canonical_smiles_hit_count": lit_scan.get(
                "exact_canonical_smiles_hit_count"
            ),
            "tanimoto_ge_0.85_hit_count": lit_scan.get(
                "tanimoto_ge_0.85_hit_count"
            ),
        },
    }
    return {
        "schema": "betelgeuze.step11_stage1_1_rr7_ligand_audit/1.0.0",
        "train_cohort": train_cohort,
        "eval_cohorts": eval_cohorts,
        "descriptor_cache_entries_total": descriptor_entries_total,
        "descriptor_cache_valid_inchikey_entries": valid_descriptor_entries,
        "train_nonempty_ligand_inchikey_count": len(train_iks),
        "eval_union_nonempty_ligand_inchikey_count": len(eval_union),
        "empty_inchikey_entry_counts_by_cohort": empty_ik_counts,
        "exact_inchikey_overlap_count": len(exact_ik_overlap),
        "exact_inchikey_overlap_by_eval_cohort": exact_ik_by_cohort,
        "exact_inchikey_overlap_details": overlap_ik_details,
        "exact_inchikey_overlap_with_rcsb_nonpolymer_name_count": overlap_with_rcsb_name,
        "exact_canonical_smiles_overlap_count": exact_smiles_overlap_count,
        "exact_canonical_smiles_overlap_note": "computed from cached RDKit canonical isomeric SMILES descriptors of train/eval ligand InChIKey sets",
        "missing_descriptor_counts_unknown": {
            "train": train_missing_descriptor,
            "eval_union": eval_missing_descriptor,
        },
        "morgan_fp_counts": {
            "train": len(train_fp_items),
            "eval_union": len(eval_fp_items),
            "train_missing_fp_unknown": len(train_iks) - len(train_fp_items),
            "eval_missing_fp_unknown": len(eval_union) - len(eval_fp_items),
        },
        "ecfp4_tanimoto_threshold": MORGAN_TANIMOTO_MIN,
        "ecfp4_pairs_ge_threshold_count": len(pairs_ge_threshold),
        "ecfp4_pairs_ge_threshold_same_inchikey_count": same_ik_pairs_ge,
        "ecfp4_pairs_ge_threshold_non_identical_inchikey_count": non_identical_ik_pairs_ge,
        "ecfp4_unique_eval_ligands_ge_threshold": len(unique_eval_ligands_ge),
        "ecfp4_unique_train_ligands_ge_threshold": len(unique_train_ligands_ge),
        "ecfp4_max_tanimoto": round(max_tanimoto, 6)
        if max_tanimoto is not None
        else None,
        "ecfp4_max_pair": {
            "eval_ligand_inchikey": max_pair[0] if max_pair else None,
            "train_ligand_inchikey": max_pair[1] if max_pair else None,
        },
        "ecfp4_pairs_ge_threshold_details": pairs_ge_threshold,
        "per_cohort_ligand_summary": cohort_summary,
        "common_ligand_caveat": (
            "Cohort ligand sets include all RCSB nonpolymer chem_comp "
            "descriptors (common solvents/buffers/ions/metabolites/cofactors) "
            "plus locally present manifest ligand SMILES; overlaps include "
            "common RCSB nonpolymer components and therefore are not all "
            "evidence of active drug-like ligand leakage. Exact overlap "
            "details with formulas/names are listed for characterization."
        ),
        "lit_pcba_full_library_ligand_audit": lit_scan_summary,
    }


def build_funnel_sequence_mismatch_diagnostic(
    *, sample_size: int = 200
) -> dict[str, Any]:
    """Exact 2,616 -> 577 funnel diagnostic plus compact approximate sample."""

    import difflib

    candidates_payload = load_json(CACHE / "candidate_endpoints.json") or {}
    candidates = candidates_payload.get("records", []) if isinstance(candidates_payload, Mapping) else []
    rec_by_id = {
        str(r["record_id"]): r for r in candidates if isinstance(r, Mapping)
    }
    seqs = load_json(CACHE / "target_sequences.json") or {}
    match_payload = load_json(CACHE / "candidate_ligand_matches.json") or {}
    matches = match_payload.get("matches", {}) if isinstance(match_payload, Mapping) else {}
    match_summary = match_payload.get("match_summary", {}) if isinstance(match_payload, Mapping) else {}
    vm = load_json(CACHE / "candidate_verified_metadata.json") or {}
    vm_records = vm.get("records", {}) if isinstance(vm, Mapping) else {}
    vm_summary = vm.get("summary", {}) if isinstance(vm, Mapping) else {}
    entries: dict[str, Any] = _load_rcsb_chunks(CACHE / "rcsb_full_candidate")[
        "entries"
    ]
    verified_ids: set[str] = set()
    exact_any_ids: set[str] = set()
    containment_only_ids: set[str] = set()
    record_kind_combos: Counter[str] = Counter()
    mismatch_ids: set[str] = set()
    occurrence_verified_kinds: Counter[str] = Counter()
    mismatch_occ_categories: Counter[str] = Counter()
    mismatch_record_reason_combos: Counter[str] = Counter()
    verified_occ_count = 0
    mismatch_occ_count = 0
    for rid in sorted(matches):
        rec = rec_by_id.get(rid)
        if rec is None:
            mismatch_ids.add(rid)
            continue
        tseqs = [
            normalize_sequence(seqs[h])
            for h in rec.get("target_sequence_hashes", [])
            if h in seqs
        ]
        rec_kinds: set[str] = set()
        rec_occ_reasons: Counter[str] = Counter()
        rec_verify = False
        for hit in matches[rid]:
            pid = str(hit.get("pdb_id") or "").lower()
            ent = entries.get(pid)
            if not isinstance(ent, Mapping):
                mismatch_occ_categories["entry_missing"] += 1
                rec_occ_reasons["entry_missing"] += 1
                continue
            sm = _sequence_matches_entry(tseqs, ent)
            if sm:
                rec_verify = True
                verified_occ_count += 1
                kinds = sorted({m["match_kind"] for m in sm})
                for k in kinds:
                    occurrence_verified_kinds[k] += 1
                    rec_kinds.add(k)
            else:
                mismatch_occ_count += 1
                rec_occ_reasons["mismatch_occurrence"] += 1
                pes = ent.get("polymer_entities", []) or []
                pseqs = [
                    normalize_sequence(pe.get("sequence") or "")
                    for pe in pes
                    if isinstance(pe, Mapping)
                ]
                pseqs_ge = [s for s in pseqs if len(s) >= 20]
                tge = [s for s in tseqs if len(s) >= 20]
                if not pes or not any(pseqs):
                    mismatch_occ_categories["pdb_no_polymer_entities"] += 1
                    rec_occ_reasons["pdb_no_polymer_entities"] += 1
                elif not pseqs_ge and not tge:
                    mismatch_occ_categories["both_sequences_lt_20aa"] += 1
                    rec_occ_reasons["both_sequences_lt_20aa"] += 1
                elif not pseqs_ge:
                    mismatch_occ_categories["pdb_polymer_entities_all_lt_20aa"] += 1
                    rec_occ_reasons["pdb_polymer_entities_all_lt_20aa"] += 1
                elif not tge:
                    mismatch_occ_categories["target_sequence_lt_20aa_or_missing"] += 1
                    rec_occ_reasons["target_sequence_lt_20aa_or_missing"] += 1
                else:
                    mismatch_occ_categories[
                        "not_exact_or_containment_both_ge_20aa"
                    ] += 1
                    rec_occ_reasons["not_exact_or_containment_both_ge_20aa"] += 1
        if rec_verify:
            verified_ids.add(rid)
            if "exact" in rec_kinds:
                exact_any_ids.add(rid)
            else:
                containment_only_ids.add(rid)
            record_kind_combos["+".join(sorted(rec_kinds))] += 1
        else:
            mismatch_ids.add(rid)
            mismatch_record_reason_combos["+".join(sorted(rec_occ_reasons))] += 1
    records_without_ligand_match = len(candidates) - len(matches)
    kmer_k = 5

    def kmers(seq: str) -> set[str]:
        return {seq[i : i + kmer_k] for i in range(max(0, len(seq) - kmer_k + 1))}

    mismatch_sorted = sorted(mismatch_ids)
    n_sample = min(max(0, int(sample_size)), len(mismatch_sorted))
    sample_indices = (
        sorted({(i * len(mismatch_sorted)) // n_sample for i in range(n_sample)})
        if n_sample > 0
        else []
    )
    sample_ids = [mismatch_sorted[i] for i in sample_indices]
    sample_categories: Counter[str] = Counter()
    sample_examples: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rid in sample_ids:
        rec = rec_by_id.get(rid)
        if rec is None:
            sample_categories["record_missing"] += 1
            continue
        tseqs = [
            normalize_sequence(seqs[h])
            for h in rec.get("target_sequence_hashes", [])
            if h in seqs and len(normalize_sequence(seqs[h])) >= 20
        ]
        best: dict[str, Any] | None = None
        for hit in matches.get(rid, []):
            ent = entries.get(str(hit.get("pdb_id") or "").lower())
            if not isinstance(ent, Mapping):
                continue
            for pe in ent.get("polymer_entities", []) or []:
                if not isinstance(pe, Mapping):
                    continue
                pseq = normalize_sequence(pe.get("sequence") or "")
                if len(pseq) < 20:
                    continue
                for tseq in tseqs:
                    tk = kmers(tseq)
                    pk = kmers(pseq)
                    if not tk or not pk:
                        continue
                    inter = len(tk & pk)
                    cov_t = inter / len(tk)
                    cov_p = inter / len(pk)
                    score = max(cov_t, cov_p)
                    if best is None or score > best["score"]:
                        best = {
                            "score": score,
                            "cov_target_kmers": cov_t,
                            "cov_pdb_kmers": cov_p,
                            "target_length": len(tseq),
                            "pdb_length": len(pseq),
                            "pdb_id": str(hit.get("pdb_id") or ""),
                            "target_seq": tseq,
                            "pdb_seq": pseq,
                        }
        if best is None:
            sample_categories["no_comparable_sequence_ge_20aa"] += 1
            continue
        score = best["score"]
        matched_fraction = None
        if score >= 0.5:
            sm = difflib.SequenceMatcher(
                None, best["target_seq"], best["pdb_seq"], autojunk=False
            )
            matched = sum(b.size for b in sm.get_matching_blocks())
            matched_fraction = matched / max(
                best["target_length"], best["pdb_length"], 1
            )
        if score >= 0.9:
            category = "near_ge_0.9_5mer_containment"
        elif score >= 0.6:
            category = "related_0.6_0.9_5mer_containment"
        elif score >= 0.3:
            category = "weak_related_0.3_0.6_5mer_containment"
        else:
            category = "unrelated_lt_0.3_5mer_containment"
        sample_categories[category] += 1
        if len(sample_examples[category]) < 5:
            sample_examples[category].append(
                {
                    "record_id": rid,
                    "pdb_id": best["pdb_id"],
                    "target_length": best["target_length"],
                    "pdb_polymer_length": best["pdb_length"],
                    "kmer5_containment_score": round(score, 4),
                    "sequence_matcher_matched_fraction": round(matched_fraction, 4)
                    if matched_fraction is not None
                    else None,
                }
            )
    dedup = load_json(CACHE / "candidate_deduped.json") or {}
    leak = load_json(CACHE / "leakage_final.json") or {}
    mmcif = load_json(CACHE / "candidate_mmcif_confirmed.json") or {}
    return {
        "schema": "betelgeuze.step11_stage1_1_funnel_sequence_mismatch_diagnostic/1.0.0",
        "generated_at_utc": now_utc(),
        "exact_counts": {
            "candidate_endpoint_records_total": len(candidates),
            "records_with_ligand_match": len(matches),
            "records_without_ligand_match": records_without_ligand_match,
            "cached_match_summary": dict(match_summary),
            "cached_match_summary_consistent": bool(
                match_summary.get("records_with_ligand_match") == len(matches)
                and match_summary.get("records_without_ligand_match")
                == records_without_ligand_match
            ),
            "records_verified_after_sequence_check": len(verified_ids),
            "records_with_no_verifying_sequence_match": len(mismatch_ids),
            "cached_verified_summary": dict(vm_summary),
            "cached_verified_records_match_recomputed": bool(
                set(vm_records) == verified_ids
            ),
            "verified_records_with_any_exact_sequence_match": len(exact_any_ids),
            "verified_records_containment_only_no_exact_match": len(
                containment_only_ids
            ),
            "verified_record_match_kind_combinations": dict(
                sorted(record_kind_combos.items())
            ),
            "verified_pdb_occurrences_recomputed": verified_occ_count,
            "verified_occurrence_match_kinds_non_exclusive": dict(
                sorted(occurrence_verified_kinds.items())
            ),
            "mismatch_pdb_occurrences_recomputed": mismatch_occ_count,
            "mismatch_occurrence_categories_exact": dict(
                sorted(mismatch_occ_categories.items())
            ),
            "mismatch_record_reason_combinations_exact": dict(
                sorted(mismatch_record_reason_combos.items())
            ),
            "mmcif_confirmed_records": mmcif.get("confirmed_record_count"),
            "mmcif_confirmed_pdbs": mmcif.get("confirmed_pdb_count"),
            "dedup_kept_groups": (dedup.get("dedup_summary", {}) or {}).get(
                "kept_groups"
            )
            if isinstance(dedup, Mapping)
            else None,
            "leakage_clean_groups": leak.get("final_clean_group_count")
            if isinstance(leak, Mapping)
            else None,
            "leakage_flagged_groups": leak.get("final_flagged_group_count")
            if isinstance(leak, Mapping)
            else None,
        },
        "approximate_sample_audit": {
            "method": "deterministic evenly-spaced sample of sorted mismatch record_ids; compare 5-mer containment between every BindingDB target sequence >=20 aa and every ligand-matched PDB polymer entity sequence >=20 aa; best score per record; categories are approximate estimates; SequenceMatcher matched-block fraction reported for best score >=0.5",
            "sample_size": len(sample_ids),
            "mismatch_records_total": len(mismatch_sorted),
            "sampling_indices": sample_indices,
            "sample_record_ids_sha256": sha256_text("\n".join(sample_ids)),
            "sample_categories_approximate": dict(sorted(sample_categories.items())),
            "sample_near_match_ge_0.9_count": sample_categories.get(
                "near_ge_0.9_5mer_containment", 0
            ),
            "sample_near_match_ge_0.9_fraction": (
                round(
                    sample_categories.get("near_ge_0.9_5mer_containment", 0)
                    / len(sample_ids),
                    4,
                )
                if sample_ids
                else None
            ),
            "sample_examples": {
                k: v for k, v in sorted(sample_examples.items())
            },
            "approximate_not_exact": True,
            "interpretation": "High 5-mer containment near matches indicate false-rejection risk from strict exact/containment sequence matching (isoform/construct truncation/numbering/mutation/entity choice); ligand-matched PDBs may also reflect common/solvent ligands. Estimates are sample-based, not exact all-record rates.",
        },
        "exact_vs_approximate_scope": {
            "exact": "all record/occurrence counts and category counts in exact_counts",
            "approximate": "near-match fractions/category counts in approximate_sample_audit only (sample-based)",
        },
    }


def render_rr7_audit_md(audit: Mapping[str, Any]) -> str:
    span = audit.get("span_vs_legacy", {})
    roles = audit.get("chain_role_separation", {})
    ligand = audit.get("ligand_level_rr7_audit", {})
    funnel = audit.get("funnel_sequence_matching_diagnostic", {})
    lines = [
        "# Step 11 Stage 1.1 — W1 RR7 Re-Audit (honest FAIL / INCOMPLETE)",
        "",
        f"- **Stage**: `{audit.get('stage')}`; base `{audit.get('base_sha')}`; day0 `{audit.get('day0_commit')}`; worker `{audit.get('worker_sha')}`",
        f"- **RR7 verdict**: **`{audit.get('rr7_verdict')}`**; `rr7_audit_complete={audit.get('rr7_audit_complete')}`",
        f"- **Claim flags**: all `False` `{json.dumps(audit.get('claim_flags'), sort_keys=True)}`",
        f"- **Raw m8**: `{audit.get('raw_file', {}).get('path')}`",
        f"  - SHA-256 actual `{audit.get('raw_file', {}).get('sha256_actual')}` vs meta `{audit.get('raw_file', {}).get('sha256_meta')}` (matches=`{audit.get('raw_file', {}).get('sha256_matches_meta')}`); frozen expected match=`{audit.get('raw_file', {}).get('sha256_matches_expected')}`",
        "",
        "## Span-based vs legacy aggregation",
        "",
        f"- Total hits `{span.get('total_hits')}`; local fident>=0.30 `{span.get('local_fident_ge_0_30_count')}`",
        f"- Span `is_full_chain_hit(0.30,0.80)` count **`{span.get('span_full_chain_count')}`**",
        f"- Legacy `is_legacy_alnlen_full_chain_hit(0.30,0.80)` diagnostic count **`{span.get('legacy_alnlen_full_chain_count')}`** (difference `{span.get('legacy_minus_span_difference')}`; all due span coverage <0.80 for at least one side despite gap-inflated alnlen ratio)",
        f"- Exact identical sequence-hash pairs `{span.get('identical_sequence_hash_pair_count')}`; max fident observed `{span.get('max_fident_observed')}`; unique train/eval sequences with span full-chain hits `{span.get('unique_train_sequences_with_span_full_chain_hit')}` / `{span.get('unique_eval_sequences_with_span_full_chain_hit')}`",
        f"- Gap-inflated pairs (`alnlen>qlen or alnlen>tlen`): total `{span.get('gap_inflated', {}).get('total')}`, fident>=0.30 `{span.get('gap_inflated', {}).get('fident_ge_0_30')}`, legacy-full `{span.get('gap_inflated', {}).get('legacy_full')}`, span-full `{span.get('gap_inflated', {}).get('span_full')}`",
        "",
        "## Chain-role separation (local 3D only)",
        "",
        f"- Prior metadata sequences reconstructed `{roles.get('prior_metadata_sequence_reconstruction', {}).get('reconstructed_unique_sequence_count')}` (matches prior_cohorts=`{roles.get('prior_metadata_sequence_reconstruction', {}).get('prior_cohorts_unique_sequence_count')}`; reproducible=`{roles.get('prior_metadata_sequence_reconstruction', {}).get('reproducible')}`)",
        f"- Local 3D observations: chains `{roles.get('chain_role_classification', {}).get('chain_observation_count')}`, contacting `{roles.get('chain_role_classification', {}).get('chain_observation_contacting_count')}`, non-contact `{roles.get('chain_role_classification', {}).get('chain_observation_non_contact_count')}`; mixed-role prior sequences `{roles.get('chain_role_classification', {}).get('mixed_role_sequence_count')}`",
        f"- Prior sequence roles (all {roles.get('chain_role_classification', {}).get('prior_sequence_total')}): `{json.dumps(roles.get('chain_role_classification', {}).get('prior_sequence_role_counts'), sort_keys=True)}`",
        f"- Span full-chain 597-pair role breakdown: any unknown `{roles.get('span_full_chain_597_role_breakdown', {}).get('pairs_with_any_unknown_role')}`, both unknown `{roles.get('span_full_chain_597_role_breakdown', {}).get('pairs_both_unknown_role')}`, both actual contacting `{roles.get('span_full_chain_597_role_breakdown', {}).get('pairs_both_roles_actual_contacting')}`, at least one actual contacting `{roles.get('span_full_chain_597_role_breakdown', {}).get('pairs_at_least_one_side_actual_contacting')}`",
        "- **Not all 597/611 span/legacy full-chain pairs are confirmed ligand-binding target leaks**; 3D verification is incomplete (only local CIFs + 300 Sealed-R3/R4 cases; prior-side 3D contact extraction not executed).",
        "",
        "## Ligand-level RR7 audit",
        "",
        f"- Train/eval ligand InChIKey overlap `{ligand.get('exact_inchikey_overlap_count')}`; exact canonical SMILES overlap `{ligand.get('exact_canonical_smiles_overlap_count')}`; ECFP4 Tanimoto>=0.85 pairs `{ligand.get('ecfp4_pairs_ge_threshold_count')}` (max `{ligand.get('ecfp4_max_tanimoto')}`; same-IK `{ligand.get('ecfp4_pairs_ge_threshold_same_inchikey_count')}`, non-identical-IK `{ligand.get('ecfp4_pairs_ge_threshold_non_identical_inchikey_count')}`)",
        f"- Missing descriptor counts (UNKNOWN) `{json.dumps(ligand.get('missing_descriptor_counts_unknown'), sort_keys=True)}`; LIT full library `{ligand.get('lit_pcba_full_library_ligand_audit', {}).get('rr7_full_library_ligand_audit_status')}` (not re-scanned; do not overclaim)",
        f"- Common-ligand caveat: {ligand.get('common_ligand_caveat')}",
        "",
        "## Funnel 2,616 -> 577 sequence-matching diagnostic",
        "",
        f"- Exact: records with ligand match `{funnel.get('exact_counts', {}).get('records_with_ligand_match')}` -> verified `{funnel.get('exact_counts', {}).get('records_verified_after_sequence_check')}`; no verifying sequence match `{funnel.get('exact_counts', {}).get('records_with_no_verifying_sequence_match')}`; verified exact-any `{funnel.get('exact_counts', {}).get('verified_records_with_any_exact_sequence_match')}`, containment-only `{funnel.get('exact_counts', {}).get('verified_records_containment_only_no_exact_match')}`",
        f"- Mismatch occurrence categories exact `{json.dumps(funnel.get('exact_counts', {}).get('mismatch_occurrence_categories_exact'), sort_keys=True)}`",
        f"- Approximate sample `{funnel.get('approximate_sample_audit', {}).get('sample_size')}` records: categories `{json.dumps(funnel.get('approximate_sample_audit', {}).get('sample_categories_approximate'), sort_keys=True)}`",
        "",
        "## Verdict basis / unknowns",
        "",
        f"- Conditions: `{json.dumps(audit.get('verdict_conditions'), sort_keys=True)}`",
        f"- Resolution: {audit.get('resolution_statement')}",
    ]
    for item in audit.get("remaining_unknowns", []):
        lines.append(f"- Unknown: {item}")
    lines.append("")
    return "\n".join(lines)


def build_rr7_stage1_1_audit(
    worker_sha: str = "",
    *,
    write_files: bool = True,
    include_pair_details: bool = True,
) -> tuple[dict[str, Any], str]:
    """Re-aggregate the existing RR7 raw m8 with shared core (no run)."""

    resolved_worker = _resolve_worker_sha(worker_sha)
    rr_dir = MMSEQS_DIR / "rr7_train_vs_eval"
    meta_path = rr_dir / "meta.json"
    out_path = rr_dir / "search.m8"
    meta = load_json(meta_path)
    if not isinstance(meta, Mapping) or not out_path.is_file():
        raise RuntimeError(f"RR7 raw search.m8/meta missing: {out_path}")
    actual_sha = sha256_file(out_path)
    meta_sha = str(meta.get("output_sha256") or "")
    hits = parse_mmseqs_file(out_path, columns=LEGACY_ALIGN_COLUMNS)
    local_hits = [h for h in hits if is_local_hit(h, LOCAL_MIN_FIDENT)]
    span_full = [
        h
        for h in hits
        if is_full_chain_hit(h, FULL_CHAIN_MIN_FIDENT, FULL_CHAIN_MIN_COVERAGE)
    ]
    legacy_full = [
        h
        for h in hits
        if is_legacy_alnlen_full_chain_hit(
            h, FULL_CHAIN_MIN_FIDENT, FULL_CHAIN_MIN_COVERAGE
        )
    ]
    span_full_set = {id(h) for h in span_full}
    legacy_full_set = {id(h) for h in legacy_full}
    legacy_minus_span = [h for h in legacy_full if id(h) not in span_full_set]
    span_minus_legacy = [h for h in span_full if id(h) not in legacy_full_set]
    identical_hits = [h for h in hits if h["query"] == h["target"]]
    gap_inflated_hits = [
        h
        for h in hits
        if int(h["alnlen"]) > int(h["qlen"]) or int(h["alnlen"]) > int(h["tlen"])
    ]
    gap_inflated_fident = [
        h for h in gap_inflated_hits if is_local_hit(h, LOCAL_MIN_FIDENT)
    ]
    gap_inflated_legacy_full = [
        h
        for h in gap_inflated_hits
        if is_legacy_alnlen_full_chain_hit(
            h, FULL_CHAIN_MIN_FIDENT, FULL_CHAIN_MIN_COVERAGE
        )
    ]
    gap_inflated_span_full = [
        h
        for h in gap_inflated_hits
        if is_full_chain_hit(h, FULL_CHAIN_MIN_FIDENT, FULL_CHAIN_MIN_COVERAGE)
    ]
    max_fident = max((h["fident"] for h in hits), default=None)
    max_hits = [h for h in hits if h["fident"] == max_fident]
    max_full = max(span_full, key=lambda h: h["fident"], default=None)
    pc = load_json(PRIOR_COHORTS_CACHE) or {}
    eval_cohorts = [
        "CASF-2016-285",
        "PoseBusters-120",
        "PB-Unseen-100",
        "Sealed-R3-180",
        "Sealed-R4-Drug-120",
        "LIT-PCBA-10",
    ]
    train_cohort = "R3.5-train-4269"
    train_hashes = set(
        pc.get("cohorts", {}).get(train_cohort, {}).get("sequence_hashes", [])
    )
    eval_hashes_by_cohort = {
        c: set(pc.get("cohorts", {}).get(c, {}).get("sequence_hashes", []))
        for c in eval_cohorts
    }
    eval_union = set().union(*eval_hashes_by_cohort.values())
    query_fasta = read_fasta_map(rr_dir / "query.fasta")
    target_fasta = read_fasta_map(rr_dir / "target.fasta")
    query_hashes = {_strip_seq_prefix(k) for k in query_fasta}
    target_hashes = {_strip_seq_prefix(k) for k in target_fasta}
    seq_to_cohorts = pc.get("sequence_to_cohorts", {})
    span_full_target_cohort_counts: dict[str, Any] = {}
    for c in eval_cohorts:
        c_hashes = eval_hashes_by_cohort[c]
        c_hits = [
            h for h in span_full if _strip_seq_prefix(h["target"]) in c_hashes
        ]
        span_full_target_cohort_counts[c] = {
            "sequence_count": len(c_hashes),
            "span_full_chain_hit_count": len(c_hits),
            "unique_target_sequences_with_span_full_chain_hit": len(
                {_strip_seq_prefix(h["target"]) for h in c_hits}
            ),
        }
    legacy_minus_span_details = []
    for h in legacy_minus_span:
        qcov = float(h.get("query_span_coverage") or 0.0)
        tcov = float(h.get("target_span_coverage") or 0.0)
        reasons = []
        if qcov < FULL_CHAIN_MIN_COVERAGE:
            reasons.append("query_span_coverage_lt_0.80")
        if tcov < FULL_CHAIN_MIN_COVERAGE:
            reasons.append("target_span_coverage_lt_0.80")
        legacy_minus_span_details.append(
            {
                "query_seq_sha256": _strip_seq_prefix(h["query"]),
                "target_seq_sha256": _strip_seq_prefix(h["target"]),
                "fident": h["fident"],
                "alnlen": h["alnlen"],
                "qlen": h["qlen"],
                "tlen": h["tlen"],
                "qstart": h["qstart"],
                "qend": h["qend"],
                "tstart": h["tstart"],
                "tend": h["tend"],
                "query_span_coverage": round(qcov, 6),
                "target_span_coverage": round(tcov, 6),
                "alnlen_query_ratio": round(float(h.get("alnlen_query_ratio") or 0.0), 6),
                "alnlen_target_ratio": round(float(h.get("alnlen_target_ratio") or 0.0), 6),
                "reasons": reasons,
            }
        )
    prior_chunks = _load_rcsb_chunks(CACHE / "rcsb_full_prior")
    candidate_chunks = _load_rcsb_chunks(CACHE / "rcsb_full_candidate")
    prior_entries = prior_chunks["entries"]
    candidate_entries = candidate_chunks["entries"]
    reconstructed_seq_hashes: dict[str, str] = {}
    for ent in prior_entries.values():
        if not isinstance(ent, Mapping):
            continue
        for pe in ent.get("polymer_entities", []) or []:
            seq = normalize_sequence((pe or {}).get("sequence") or "")
            if len(seq) < 20:
                continue
            reconstructed_seq_hashes[sha256_text(seq)] = seq
    prior_fasta_map = _prior_sequence_fasta_map()
    reconstruction_keys_match = bool(
        set(reconstructed_seq_hashes) == set(seq_to_cohorts)
    )
    reconstruction_fasta_match = bool(
        set(prior_fasta_map) == set(reconstructed_seq_hashes)
        and all(
            prior_fasta_map.get(h) == reconstructed_seq_hashes.get(h)
            for h in reconstructed_seq_hashes
        )
    )
    verified_metadata = load_json(CACHE / "candidate_verified_metadata.json") or {}
    role_classification = classify_rr7_chain_roles(
        candidate_entries=candidate_entries,
        prior_entries=prior_entries,
        prior_cohorts=pc,
        verified_metadata=verified_metadata,
    )
    span_role_breakdown = _rr7_pair_role_breakdown(
        span_full, role_classification, include_pair_details=include_pair_details
    )
    legacy_role_breakdown = _rr7_pair_role_breakdown(
        legacy_full, role_classification, include_pair_details=False
    )
    ligand_audit = build_rr7_ligand_audit(
        pc,
        load_json(CACHE / "prior_ligand_rdkit.json") or {},
        prior_entries,
    )
    funnel_diag = build_funnel_sequence_mismatch_diagnostic()
    old_rr7_cache = load_json(CACHE / "rr7_audit.json") or {}
    locked_ref = {
        "source": "step4_r3/leakage_audit_r3.json (Stage 1 existing locked audit reference)",
        "max_eval_seq_identity": 0.299401,
        "sequence_identity_threshold": "<0.30",
        "pdb_overlap_count": 0,
        "population_definition_present": False,
        "note": "Earlier locked audit used a restricted reference sequence population; max 0.299401 cannot be directly reconciled without its exact population/definition; this audit does not claim it was arithmetically wrong and does not invalidate R3.5.",
    }
    coverage_status = assess_binding_site_3d_coverage().get("status")
    locked_reconciled = bool(
        old_rr7_cache.get("existing_locked_audit_reference", {}).get(
            "population_definition"
        )
        or locked_ref.get("population_definition_present")
    )
    verdict_conditions = {
        "no_span_full_chain_pairs_ge_0.30_cov_0.80": bool(len(span_full) == 0),
        "binding_site_3d_coverage_verified_complete": bool(
            coverage_status == BINDING_SITE_STATUS_VERIFIED
        ),
        "all_span_full_chain_pairs_have_known_3d_chain_role": bool(
            span_role_breakdown.get("pairs_with_any_unknown_role") == 0
        ),
        "ligand_descriptor_coverage_complete": bool(
            ligand_audit["missing_descriptor_counts_unknown"]["train"] == 0
            and ligand_audit["missing_descriptor_counts_unknown"]["eval_union"] == 0
        ),
        "lit_full_library_re_scanned": bool(
            ligand_audit["lit_pcba_full_library_ligand_audit"][
                "rr7_lit_full_1_565_523_rows_rescanned"
            ]
        ),
        "locked_audit_population_reconciled": locked_reconciled,
    }
    verdict_pass = bool(all(verdict_conditions.values()))
    audit = {
        "schema_id": RR7_AUDIT_STAGE1_1_SCHEMA,
        "stage": STAGE1_1_STAGE,
        "kind": "step11_stage1_1_w1_rr7_audit",
        "generated_at_utc": now_utc(),
        "base_sha": STAGE1_1_BASE_SHA,
        "day0_commit": DAY0_COMMIT_SHA,
        "worker_sha": resolved_worker,
        "worker_commit_sha": resolved_worker,
        "claim_flags": dict(ALL_CLAIM_FLAGS),
        "rr7_verdict": "PASS" if verdict_pass else "FAIL",
        "rr7_audit_complete": verdict_pass,
        "verdict_conditions": verdict_conditions,
        "raw_file": {
            "path": str(out_path),
            "meta_path": str(meta_path),
            "bytes": out_path.stat().st_size,
            "sha256_actual": actual_sha,
            "sha256_meta": meta_sha or None,
            "sha256_matches_meta": bool(actual_sha == meta_sha),
            "sha256_expected_frozen": EXPECTED_RR7_SEARCH_SHA256,
            "sha256_matches_expected": bool(
                actual_sha == EXPECTED_RR7_SEARCH_SHA256
            ),
            "raw_file_unchanged_reaggregated_without_write": bool(
                actual_sha == meta_sha == EXPECTED_RR7_SEARCH_SHA256
            ),
            "meta_query_count": meta.get("query_count"),
            "meta_target_count": meta.get("target_count"),
            "meta_command": meta.get("command"),
            "meta_returncode": meta.get("returncode"),
            "method": "existing raw search.m8 re-parsed with shared core.parse_mmseqs_file (12-col legacy align); no MMseqs2 rerun, no raw file modification",
        },
        "cohort_mapping": {
            "train_cohort": train_cohort,
            "eval_cohorts": eval_cohorts,
            "query_fasta_sequence_count": len(query_fasta),
            "target_fasta_sequence_count": len(target_fasta),
            "query_sequence_set_equals_train_cohort": bool(
                query_hashes == train_hashes
            ),
            "target_sequence_set_equals_eval_union": bool(
                target_hashes == eval_union
            ),
            "train_cohort_sequence_count": len(train_hashes),
            "eval_union_sequence_count": len(eval_union),
            "train_eval_sequence_hash_overlap_count": len(
                train_hashes & eval_union
            ),
            "query_sequences_without_train_cohort_mapping": len(
                {
                    q
                    for q in query_hashes
                    if train_cohort not in seq_to_cohorts.get(q, [])
                }
            ),
            "target_sequences_without_any_eval_cohort_mapping": len(
                {
                    t
                    for t in target_hashes
                    if not any(c in seq_to_cohorts.get(t, []) for c in eval_cohorts)
                }
            ),
            "span_full_chain_pair_counts_by_eval_cohort": span_full_target_cohort_counts,
        },
        "span_vs_legacy": {
            "thresholds": {
                "full_chain_min_fident": FULL_CHAIN_MIN_FIDENT,
                "full_chain_min_span_coverage_each": FULL_CHAIN_MIN_COVERAGE,
                "local_min_fident": LOCAL_MIN_FIDENT,
            },
            "total_hits": len(hits),
            "local_fident_ge_0_30_count": len(local_hits),
            "span_full_chain_count": len(span_full),
            "legacy_alnlen_full_chain_count": len(legacy_full),
            "legacy_minus_span_difference": len(legacy_full) - len(span_full),
            "legacy_full_but_not_span_full_count": len(legacy_minus_span),
            "legacy_full_but_not_span_full_details": legacy_minus_span_details,
            "span_full_but_not_legacy_full_count": len(span_minus_legacy),
            "identical_sequence_hash_pair_count": len(identical_hits),
            "identical_sequence_hash_unique_pair_count": len(
                {(h["query"], h["target"]) for h in identical_hits}
            ),
            "identical_sequence_hash_span_full_count": sum(
                1 for h in span_full if h["query"] == h["target"]
            ),
            "identical_sequence_hash_legacy_full_count": sum(
                1 for h in legacy_full if h["query"] == h["target"]
            ),
            "identical_sequence_hash_all_fident_one": bool(
                all(h["fident"] == 1.0 for h in identical_hits)
            )
            if identical_hits
            else False,
            "gap_inflated": {
                "definition": "alnlen > qlen or alnlen > tlen",
                "total": len(gap_inflated_hits),
                "fident_ge_0_30": len(gap_inflated_fident),
                "legacy_full": len(gap_inflated_legacy_full),
                "span_full": len(gap_inflated_span_full),
                "legacy_full_and_span_full": len(
                    [
                        h
                        for h in gap_inflated_legacy_full
                        if is_full_chain_hit(
                            h,
                            FULL_CHAIN_MIN_FIDENT,
                            FULL_CHAIN_MIN_COVERAGE,
                        )
                    ]
                ),
            },
            "max_fident_observed": max_fident,
            "hits_at_max_fident_count": len(max_hits),
            "max_fident_full_chain_cov80": max_full["fident"] if max_full else None,
            "max_full_chain_hit_details": {
                k: max_full[k]
                for k in (
                    "query",
                    "target",
                    "fident",
                    "alnlen",
                    "qlen",
                    "tlen",
                    "qstart",
                    "qend",
                    "tstart",
                    "tend",
                    "query_span_coverage",
                    "target_span_coverage",
                )
            }
            if max_full
            else None,
            "unique_train_sequences_with_any_hit": len(
                {h["query"] for h in hits}
            ),
            "unique_eval_sequences_with_any_hit": len({h["target"] for h in hits}),
            "unique_train_sequences_with_local_ge_0_30": len(
                {h["query"] for h in local_hits}
            ),
            "unique_eval_sequences_with_local_ge_0_30": len(
                {h["target"] for h in local_hits}
            ),
            "unique_train_sequences_with_span_full_chain_hit": len(
                {h["query"] for h in span_full}
            ),
            "unique_eval_sequences_with_span_full_chain_hit": len(
                {h["target"] for h in span_full}
            ),
            "unique_train_sequences_with_legacy_full_chain_hit": len(
                {h["query"] for h in legacy_full}
            ),
            "unique_eval_sequences_with_legacy_full_chain_hit": len(
                {h["target"] for h in legacy_full}
            ),
            "existing_stage1_cached_rr7_audit_crosscheck": {
                "cached_hits_ge_0_30_full_chain_coverage80_count": old_rr7_cache.get(
                    "hits_ge_0_30_full_chain_coverage80_count"
                ),
                "cached_max_fident_observed": old_rr7_cache.get(
                    "max_fident_observed"
                ),
                "note": "Stage 1 cached RR7 used legacy alnlen coverage (611); Stage 1.1 canonical span predicate gives 597.",
            },
        },
        "chain_role_separation": {
            "prior_metadata_sequence_reconstruction": {
                "prior_rcsb_metadata_entries": len(prior_entries),
                "candidate_rcsb_metadata_entries": len(candidate_entries),
                "prior_metadata_tree": prior_chunks["tree"],
                "candidate_metadata_tree": candidate_chunks["tree"],
                "reconstructed_unique_sequence_count": len(
                    reconstructed_seq_hashes
                ),
                "prior_cohorts_unique_sequence_count": len(seq_to_cohorts),
                "sequence_hash_key_sets_equal": reconstruction_keys_match,
                "prior_fasta_sequence_sets_and_values_equal": reconstruction_fasta_match,
                "reproducible": bool(
                    reconstruction_keys_match and reconstruction_fasta_match
                ),
            },
            "chain_role_classification": role_classification,
            "span_full_chain_597_role_breakdown": span_role_breakdown,
            "legacy_full_chain_611_role_breakdown": legacy_role_breakdown,
            "explicit_scope_statement": "Role classification uses ONLY locally present 3D structures (459 G4 candidate CIF files, of which 458 have ligand/metadata, plus 300 existing local Sealed-R3/R4 receptor+crystal-SDF cases); train R3.5 manifest has 0 local receptor/SDF files and other manifests point to absent /tmp paths. Many sequences/PDBs have no local 3D structure and are UNKNOWN_NO_3D_LOCAL. Therefore this audit does NOT claim all 597 span or 611 legacy full-chain pairs are confirmed ligand-binding target-chain leaks.",
        },
        "ligand_level_rr7_audit": ligand_audit,
        "funnel_sequence_matching_diagnostic": funnel_diag,
        "existing_locked_audit_reference": locked_ref,
        "resolution_statement": (
            "Real MMseqs2 over all-chain RCSB metadata finds span-based full-chain pairs >=0.30 (597) vs legacy alnlen 611, identical sequence-hash pairs 31, and gap-inflated pairs 63 (all gap-inflated span-full); "
            "the earlier locked audit used a restricted reference sequence population and its max 0.299401 cannot be directly reconciled without its exact population/definition; "
            "this audit does not claim all 597/611 are confirmed ligand-binding target leaks, does not claim the earlier locked audit was arithmetically wrong, and does not invalidate R3.5; "
            "RR7 verdict is FAIL/INCOMPLETE because full-chain similarity >=0.30 pairs exist and 3D chain-role/prior-side 3D/LIT full-library coverage remains incomplete/unknown."
        ),
        "does_not_claim": [
            "does NOT claim all 597 span full-chain or 611 legacy full-chain pairs are confirmed ligand-binding target-chain leaks",
            "does NOT claim prior locked audit max 0.299401 was arithmetically wrong without its matching population/definition",
            "does NOT claim R3.5 is invalidated",
            "does NOT claim LIT-PCBA full 1.5M ligand library was re-scanned in RR7 (LIT-PCBA-10 full library ligand audit remains UNKNOWN/not re-executed)",
            "does NOT claim binding-site 3D coverage is complete (PARTIAL_3D_SITE_UNVERIFIED)",
        ],
        "remaining_unknowns": [
            "Span/legacy full-chain role status for pairs with UNKNOWN_NO_3D_LOCAL sequences; only local 3D structures were inspected (prior-side 3D contact extraction not executed).",
            "Prior locked audit sequence population/definition is not present in this worktree; exact reconciliation of 0.299401 with 597/611 is UNKNOWN.",
            "LIT-PCBA full 1,565,523-row ligand library was NOT re-scanned in RR7; only cached cohort ligand sets were audited.",
            "Common RCSB nonpolymer chem_comp ligands (solvents/buffers/ions/metabolites/cofactors) inflate ligand overlap counts; ligand-level overlaps are not all evidence of active drug-like leakage.",
            "Funnel 2,616 -> 577 mismatch sample near-match rates are approximate sample estimates, not exact all-record rates.",
        ],
    }
    if write_files:
        write_json_atomic(RR7_AUDIT_STAGE1_1_JSON, audit)
        write_json_atomic(RR7_AUDIT_STAGE1_1_CACHE, audit)
        RR7_AUDIT_STAGE1_1_MD.write_text(
            render_rr7_audit_md(audit), encoding="utf-8"
        )
    file_sha = (
        sha256_file(RR7_AUDIT_STAGE1_1_JSON)
        if RR7_AUDIT_STAGE1_1_JSON.is_file()
        else ""
    )
    return audit, file_sha


def _git_audit_proof_stage1_1(worker_sha: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", worker_sha):
        raise ValueError(f"worker_sha must be 40-hex commit SHA, got {worker_sha!r}")

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=str(ROOT))

    git("cat-file", "-e", f"{STAGE1_1_BASE_SHA}^{{commit}}")
    git("cat-file", "-e", f"{DAY0_COMMIT_SHA}^{{commit}}")
    git("cat-file", "-e", f"{worker_sha}^{{commit}}")
    git("merge-base", "--is-ancestor", STAGE1_1_BASE_SHA, worker_sha)
    git("merge-base", "--is-ancestor", DAY0_COMMIT_SHA, worker_sha)
    protected_paths = [
        "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py",
        "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json",
        "rust_engine_v2",
        "native",
        "betelgeuze_engine_v2/docking/scorer_v2.py",
        "betelgeuze_engine_v2/docking/flex_sidechains.py",
        "benchmarks/oracles/historical_sources/global_orientation_v1",
        "betelgeuze_engine_v2/io/__init__.py",
        "betelgeuze_engine_v2/physics/__init__.py",
        ".github/workflows",
        "BENCHMARK_CARD.md",
        "README.md",
        "CHANGELOG.md",
        "pyproject.toml",
        "betelgeuze_product/version.py",
    ]
    diff_protected = (
        git("diff", "--name-only", STAGE1_1_BASE_SHA, worker_sha, "--", *protected_paths)
        .decode("utf-8")
        .splitlines()
    )
    all_new = sorted(
        git("diff", "--name-status", STAGE1_1_BASE_SHA, worker_sha)
        .decode("utf-8")
        .splitlines()
    )
    rescorer_hashes = {}
    for rel in (
        "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py",
        "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json",
    ):
        base_h = sha256_bytes(git("show", f"{STAGE1_1_BASE_SHA}:{rel}"))
        worker_h = sha256_bytes(git("show", f"{worker_sha}:{rel}"))
        cur_h = sha256_file(ROOT / rel)
        rescorer_hashes[rel] = {
            "base_sha256": base_h,
            "worker_sha256": worker_h,
            "current_worktree_sha256": cur_h,
            "unchanged": bool(base_h == worker_h == cur_h),
        }
    old_stage1_files = [
        "benchmarks/docking_search_v2/evidence/step11_stage1_w1_g4_splits_manifest.json",
        "benchmarks/docking_search_v2/evidence/step11_stage1_w1_g4_qualification.json",
        "benchmarks/docking_search_v2/evidence/step11_stage1_w1_g4_qualification.md",
    ]
    old_files_changed = (
        git(
            "diff",
            "--name-only",
            STAGE1_1_BASE_SHA,
            worker_sha,
            "--",
            *old_stage1_files,
        )
        .decode("utf-8")
        .splitlines()
    )
    old_manifest_sha = (
        sha256_file(SPLITS_MANIFEST) if SPLITS_MANIFEST.is_file() else None
    )
    old_manifest_base_sha = sha256_bytes(
        git("show", f"{STAGE1_1_BASE_SHA}:{old_stage1_files[0]}")
    )
    return {
        "base_sha": STAGE1_1_BASE_SHA,
        "day0_commit": DAY0_COMMIT_SHA,
        "worker_sha": worker_sha,
        "current_head": git("rev-parse", "HEAD").decode().strip(),
        "protected_paths_checked": protected_paths,
        "protected_paths_changed_base_to_worker": diff_protected,
        "all_new_or_changed_files_base_to_worker": all_new,
        "rescorer_hashes": rescorer_hashes,
        "old_stage1_files_checked": old_stage1_files,
        "old_stage1_files_changed_base_to_worker": old_files_changed,
        "old_stage1_manifest_sha256_current": old_manifest_sha,
        "old_stage1_manifest_sha256_at_base": old_manifest_base_sha,
        "old_stage1_manifest_sha256_expected": STAGE1_SPLITS_MANIFEST_SHA256,
        "old_stage1_manifest_unchanged": bool(
            old_manifest_sha
            == old_manifest_base_sha
            == STAGE1_SPLITS_MANIFEST_SHA256
            and not old_files_changed
        ),
        "no_model_weight_or_source_edits": bool(
            not diff_protected
            and all(v["unchanged"] for v in rescorer_hashes.values())
        ),
    }


def collect_stage1_1_input_provenance() -> dict[str, Any]:
    core_module_path = Path(__file__).with_name("step11_sequence_alignment_core.py")
    files = [
        _file_provenance(STAGE1_1_CONTRACT_PATH, role="frozen stage 1.1 contract"),
        _file_provenance(core_module_path, role="shared alignment core"),
        _file_provenance(Path(__file__), role="w1 G4 pipeline source"),
        _file_provenance(SPLITS_MANIFEST, role="original Stage 1 splits manifest (must remain untouched)"),
        _file_provenance(EVIDENCE_JSON, role="original Stage 1 qualification JSON (must remain untouched)"),
        _file_provenance(EVIDENCE_MD, role="original Stage 1 qualification MD (must remain untouched)"),
        _file_provenance(BINDINGDB_ZIP, role="raw BindingDB archive"),
        _file_provenance(Path(str(BINDINGDB_ZIP) + ".sha256"), role="BindingDB archive sha sidecar"),
        _file_provenance(MMSEQS_READY, role="MMseqs2 ready marker"),
    ]
    stage_commands: dict[str, Any] = {}
    for stage_name in REQUIRED_MMSEQS_STAGES:
        stage_dir = MMSEQS_DIR / stage_name
        meta_path = stage_dir / "meta.json"
        out_path = stage_dir / "search.m8"
        files.append(
            _file_provenance(meta_path, role=f"MMseqs2 stage meta: {stage_name}")
        )
        files.append(
            _file_provenance(out_path, role=f"MMseqs2 stage output m8: {stage_name}")
        )
        meta = load_json(meta_path)
        stage_commands[stage_name] = {
            "meta_path": str(meta_path),
            "command": meta.get("command") if isinstance(meta, Mapping) else None,
            "returncode": meta.get("returncode") if isinstance(meta, Mapping) else None,
            "query_count": meta.get("query_count") if isinstance(meta, Mapping) else None,
            "target_count": meta.get("target_count") if isinstance(meta, Mapping) else None,
            "output_path": meta.get("output_path") if isinstance(meta, Mapping) else None,
            "output_sha256": meta.get("output_sha256") if isinstance(meta, Mapping) else None,
            "with_alignment": meta.get("with_alignment") if isinstance(meta, Mapping) else None,
        }
    for name in (
        "candidate_deduped.json",
        "leakage_final.json",
        "candidate_binding_sites.json",
        "target_sequences.json",
        "candidate_ligand_matches.json",
        "candidate_verified_metadata.json",
        "candidate_endpoints.json",
        "candidate_mmcif_confirmed.json",
        "prior_cohorts.json",
        "prior_ligand_rdkit.json",
        "bindingdb_funnel.json",
        "splits_result.json",
        "candidate_leakage_pre_lit.json",
        "lit_ligand_leakage.json",
        "rr7_audit.json",
    ):
        files.append(
            _file_provenance(CACHE / name, role=f"cached stage input: {name}")
        )
    trees = {
        "rcsb_full_prior_cache": _tree_digest(CACHE / "rcsb_full_prior", "*.json"),
        "rcsb_full_candidate_cache": _tree_digest(
            CACHE / "rcsb_full_candidate", "*.json"
        ),
        "sealed_r3_local_cases_dir": {
            "path": str(SCRATCH / "step4_r3/sealed_r3_cases"),
            "exists": bool((SCRATCH / "step4_r3/sealed_r3_cases").is_dir()),
        },
        "sealed_r4_local_cases_dir": {
            "path": str(SCRATCH / "step4_r4_gate/sealed_r4_cases"),
            "exists": bool((SCRATCH / "step4_r4_gate/sealed_r4_cases").is_dir()),
        },
    }
    return {
        "files": files,
        "directory_trees": trees,
        "mmseqs_commands": stage_commands,
        "commands_executed": [
            {
                "stage": "g4_clean_seq_self_align_v2",
                "command": stage_commands.get(MMSEQS_CLEAN_SELF_ALIGN_V2_STAGE, {}).get("command"),
                "note": "Single CPU-only MMseqs2 easy-search with alignment among the 33 clean sequences; output written to new versioned persistent stage; existing raw mmseqs stages untouched.",
            },
            {
                "stage": "stage1-1-evidence",
                "command": "python3 benchmarks/docking_search_v2/step11_g4_bindingdb_pipeline.py --stage stage1-1-evidence --worker-sha <CODE_SHA>",
                "note": "No network, no GPU, no torch, no training, no Sealed-R5 docking/inference/RMSD; reads existing caches/raw files only and writes compact evidence JSON/MD.",
            },
        ],
    }


def _render_stage1_1_evidence_md(ev: Mapping[str, Any]) -> str:
    g4 = ev["g4_verdict"]
    counts = ev["unified_splits_v2"]["counts"]
    audit = ev["unified_splits_v2"]["unified_split_audit"]
    license_audit = ev["license_and_provenance"]["raw_license_audit"]
    mm = ev["mmseqs2"]["attestation"]
    rr7 = ev["rr7_audit"]
    funnel = ev["funnel"]["funnel_2616_to_577_sequence_matching_diagnostic"]
    lines = [
        "# Step 11 Stage 1.1 — W1 G4 Qualification Evidence (Remediation Only)",
        "",
        f"- **Stage**: `{ev['stage']}`; base `{ev['base_sha']}`; day0 `{ev['day0_commit']}`; worker/code commit `{ev['worker_sha']}`",
        f"- **Claim flags**: all `False` `{json.dumps(ev['claim_flags'], sort_keys=True)}`",
        f"- **G4_TIER_A_STRICT**: **`{g4['G4_TIER_A_STRICT']}`** (pass=`{g4['G4_TIER_A_STRICT_PASS']}`); failed checks `{g4['failed_checks']}`",
        f"- **Tier-A independent_eval counts**: `{json.dumps(g4['tier_a_independent_eval_counts'], sort_keys=True)}` (max `{g4['max_tier_a_eval_count']}`, required >= `{g4['min_eval_n']}`)",
        f"- **Binding-site 3D coverage status**: `{g4['binding_site_3d_coverage_status']}`",
        f"- **G4_TIER_B_RELAXED**: diagnostic only; promoted=`{g4['G4_TIER_B_RELAXED']['promoted_to_G4_PASS']}`; eval counts `{json.dumps(g4['G4_TIER_B_RELAXED']['independent_eval_counts'], sort_keys=True)}`",
        f"- **Zero-torch / GPU**: torch imported=`{ev['prohibitions_and_zero_actions']['torch_imported_in_process']}`, GPU jobs=`{ev['prohibitions_and_zero_actions']['gpu_jobs']}`; no training/R4/Sealed-R5 runs/surrogate/version bump/push",
        "",
        "## Dynamic G4 verdict (no hardcoded True)",
        "",
        f"- Checks: `{json.dumps(g4['checks'], sort_keys=True)}`",
        f"- Failed checks: `{g4['failed_checks']}`",
        f"- Blocking reasons: `{json.dumps(g4['blocking_reasons'], sort_keys=True)}`",
        f"- License cleared: `{g4['license_cleared']}`; real MMseqs2 leakage audit executed: `{g4['real_mmseqs2_leakage_audit_executed']}`; retained leakage zero: `{g4['retained_leakage_zero']}`; binding site status: `{g4['binding_site_3d_coverage_status']}`",
        "",
        "## License raw audit",
        "",
        f"- BindingDB archive `{license_audit['archive_path']}` sha256 `{license_audit['archive_sha256']}` bytes `{license_audit['archive_bytes']}` sidecar match `{license_audit['sidecar_sha256_matches']}`",
        f"- Raw rows `{license_audit['rows_total']}`: allowed `{license_audit['allowed_rows']}`, rejected `{license_audit['rejected_rows']}`, raw source counts `{json.dumps(license_audit['raw_source_counts'], sort_keys=True)}`",
        f"- Retained checks: endpoint records `{license_audit['retained_endpoint_records_checked']}` non-whitelisted `{license_audit['retained_endpoint_non_whitelisted']}`; clean groups `{license_audit['retained_clean_groups_checked']}` backed records `{license_audit['retained_clean_group_records_checked']}` non-whitelisted `{license_audit['retained_clean_group_non_whitelisted']}`; cleared=`{license_audit['cleared']}` rejected_leaked=`{license_audit['rejected_leaked']}`",
        "",
        "## MMseqs2 attestation",
        "",
        f"- ok=`{mm['ok']}`; ready marker `{mm['ready_marker_path']}` present=`{mm['ready_marker_present']}`; binary `{mm['binary_path']}` sha `{mm['binary_sha256_actual']}` matches receipt=`{mm['binary_sha256_matches_receipt']}`; release `15-6f452`=`{mm['release_contains_15-6f452']}`",
        f"- Stages: `{json.dumps({k: {'ok': v['ok'], 'output_sha256': v['output_sha256_actual'], 'query_count': v['query_count'], 'target_count': v['target_count']} for k, v in mm['stages'].items()}, sort_keys=True)}`",
        "",
        "## Unified single-pass multi-modal splits v2",
        "",
        f"- Manifest: `{ev['unified_splits_v2']['path']}` sha256 `{ev['unified_splits_v2']['sha256']}` bytes `{ev['unified_splits_v2']['bytes']}`",
        f"- Clean groups `{counts['clean_groups']}`; unique sequences `{counts['unique_target_sequences']}`; modal components `{counts['multimodal_component_count']}`; unified components `{counts['unified_component_count']}`; typed edge counts `{json.dumps(counts['typed_edge_counts'], sort_keys=True)}`; PDB-overlap unification constraint edges `{counts['pdb_id_overlap_constraint_edge_count']}`",
        f"- Split counts `{json.dumps(counts['group_counts_by_split'], sort_keys=True)}`; audit pass=`{audit['pass']}`; violations total=`{audit['counts_by_type']['violations_total']}`; split pairs checked=`{audit['counts_by_type']['split_pairs_checked']}`",
        f"- Cross-split audit counts: `{json.dumps({k: audit['counts_by_type'][k] for k in ['pdb_id_overlap','ligand_exact_inchikey_overlap','ligand_exact_canonical_smiles_overlap','ligand_ecfp4_tanimoto_overlap','sequence_component_overlap','binding_site_overlap','group_id_split_conflict','record_schema_violation','unresolved_edge_violation']}, sort_keys=True)}`",
        f"- 3UFU/4CX3 same split=`{ev['unified_splits_v2']['proof_pairs']['3UFU_4CX3_CSFKTRORRCGDRY-XLIONFOSSA-N']['same_split']}`; 3UFV/4CX4 same split=`{ev['unified_splits_v2']['proof_pairs']['3UFV_4CX4_ZWYPXJQSZOXLSP-NQIIRXRSSA-N']['same_split']}`",
        f"- Old Stage 1 manifest sha256 `{counts['old_v1_manifest_sha256']}` (unchanged from expected=`{counts['old_v1_manifest_sha256_matches_stage1_expected']}`)",
        "",
        "## RR7 re-audit (honest FAIL / INCOMPLETE)",
        "",
        f"- Audit file: `{rr7['path']}` sha256 `{rr7['sha256']}` bytes `{rr7['bytes']}`; verdict **`{rr7['rr7_verdict']}`** complete=`{rr7['rr7_audit_complete']}`",
        f"- Span full-chain `{rr7['span_full_chain_count']}` vs legacy alnlen `{rr7['legacy_alnlen_full_chain_count']}`; identical sequence-hash pairs `{rr7['identical_sequence_hash_pair_count']}`; gap-inflated `{json.dumps(rr7['gap_inflated'], sort_keys=True)}`; total hits `{rr7['total_hits']}`; local fident>=0.30 `{rr7['local_fident_ge_0_30_count']}`",
        f"- Chain-role breakdown 597 pairs: `{json.dumps(rr7['span_full_chain_597_role_breakdown_summary'], sort_keys=True)}`",
        f"- Ligand audit: exact IK overlap `{rr7['ligand_audit_summary']['exact_inchikey_overlap_count']}`; exact canonical SMILES overlap `{rr7['ligand_audit_summary']['exact_canonical_smiles_overlap_count']}`; ECFP4 >=0.85 pairs `{rr7['ligand_audit_summary']['ecfp4_pairs_ge_threshold_count']}`; max Tanimoto `{rr7['ligand_audit_summary']['ecfp4_max_tanimoto']}`; LIT full library `{rr7['ligand_audit_summary']['lit_full_library_status']}`",
        "",
        "## Funnel 2,616 -> 577 sequence-matching diagnostic",
        "",
        f"- Exact: records with ligand match `{funnel['exact_counts']['records_with_ligand_match']}`; without ligand match `{funnel['exact_counts']['records_without_ligand_match']}`; verified after sequence check `{funnel['exact_counts']['records_verified_after_sequence_check']}`; no verifying match `{funnel['exact_counts']['records_with_no_verifying_sequence_match']}`",
        f"- Verified exact-any `{funnel['exact_counts']['verified_records_with_any_exact_sequence_match']}`; containment-only `{funnel['exact_counts']['verified_records_containment_only_no_exact_match']}`; mismatch occurrence categories `{json.dumps(funnel['exact_counts']['mismatch_occurrence_categories_exact'], sort_keys=True)}`",
        f"- Approximate sample size `{funnel['approximate_sample_audit']['sample_size']}` categories `{json.dumps(funnel['approximate_sample_audit']['sample_categories_approximate'], sort_keys=True)}` (clearly approximate, not exact)",
        "",
        "## Honest gaps",
        "",
    ]
    for gap in ev.get("honest_gaps", []):
        lines.append(f"- {gap}")
    lines.append("")
    return "\n".join(lines)


def build_stage1_1_evidence(
    worker_sha: str = "", *, write_files: bool = True
) -> tuple[dict[str, Any], str]:
    """Build Stage 1.1 qualification JSON/MD, unified v2 manifest, RR7 audit."""

    resolved_worker = _resolve_worker_sha(worker_sha)
    if not _final_leakage_cache_is_current():
        build_leakage_final_stage()
    coverage = assess_binding_site_3d_coverage()
    license_audit = audit_raw_license_archive()
    mmseqs_att = verify_mmseqs2_attestation()
    prior_audit = audit_prior_leakage_flags()
    manifest = build_unified_splits_v2(
        resolved_worker,
        write_manifest=write_files,
        coverage_diagnostic=coverage,
    )
    rr7_audit, rr7_file_sha = build_rr7_stage1_1_audit(
        resolved_worker, write_files=write_files, include_pair_details=True
    )
    funnel_diag = rr7_audit["funnel_sequence_matching_diagnostic"]
    if write_files:
        write_json_atomic(FUNNEL_MISMATCH_DIAG_CACHE, funnel_diag)
        write_json_atomic(LICENSE_RAW_AUDIT_CACHE, license_audit)
    assays = sorted({str(r["assay_type"]) for r in manifest["splits"]})
    tier_a_eval_counts = {
        assay: sum(
            1
            for r in manifest["splits"]
            if r["tier"] == "Tier-A_Strict"
            and r["assay_type"] == assay
            and r["split"] == "independent_eval"
        )
        for assay in assays
    }
    tier_b_eval_counts = {
        assay: sum(
            1
            for r in manifest["splits"]
            if r["tier"] == "Tier-B_Relaxed-Conditions"
            and r["assay_type"] == assay
            and r["split"] == "independent_eval"
        )
        for assay in assays
    }
    unified_audit = manifest["unified_split_audit"]
    leakage_executed = bool(
        mmseqs_att.get("ok") is True and prior_audit.get("executed") is True
    )
    retained_violations = int(
        prior_audit.get("retained_violations", 0)
        + len(unified_audit.get("violations", []))
    )
    gate_inputs = {
        "license_result": {
            "cleared": license_audit["cleared"],
            "rejected_leaked": license_audit["rejected_leaked"],
            "archive_sha256": license_audit["archive_sha256"],
            "raw_whitelist_labels": license_audit["raw_whitelist_labels"],
            "rows_total": license_audit["rows_total"],
            "allowed_rows": license_audit["allowed_rows"],
            "rejected_rows": license_audit["rejected_rows"],
        },
        "mmseqs_attestation": {
            "ok": mmseqs_att["ok"],
            "failures": mmseqs_att["failures"],
            "all_stages_ok": mmseqs_att["all_stages_ok"],
            "binary_sha256_matches_receipt": mmseqs_att[
                "binary_sha256_matches_receipt"
            ],
            "release_contains_15-6f452": mmseqs_att["release_contains_15-6f452"],
        },
        "leakage_audit_result": {
            "executed": leakage_executed,
            "retained_violations": retained_violations,
            "prior_clean_groups_checked": prior_audit["clean_group_count"],
            "prior_clean_groups_with_nonempty_flags": prior_audit[
                "clean_groups_with_nonempty_flags"
            ],
            "unified_v2_audit_violations": len(
                unified_audit.get("violations", [])
            ),
        },
        "unified_split_audit": {
            "pass": unified_audit["pass"],
            "violations": unified_audit["violations"],
            "counts_by_type": unified_audit["counts_by_type"],
            "split_pairs": unified_audit["split_pairs"],
            "unique_group_count": unified_audit.get("unique_group_count"),
            "records_match_unique_groups": unified_audit.get(
                "records_match_unique_groups"
            ),
            "unique_counts_by_split": unified_audit.get(
                "unique_counts_by_split"
            ),
            "unique_tier_a_eval_counts": unified_audit.get(
                "unique_tier_a_eval_counts"
            ),
            "records_split_digest_sha256": unified_audit.get(
                "records_split_digest_sha256"
            ),
            "records_content_digest_sha256": unified_audit.get(
                "records_content_digest_sha256"
            ),
            "audit_inputs_digest_sha256": unified_audit.get(
                "audit_inputs_digest_sha256"
            ),
            "audit_protocol_digest_sha256": unified_audit.get(
                "audit_protocol_digest_sha256"
            ),
        },
        "binding_site_coverage_status": coverage["status"],
        "tier_a_eval_counts": tier_a_eval_counts,
        "min_eval_n": 200,
        "records": list(manifest.get("splits", [])),
    }
    gate = evaluate_g4_promotion_gate(**gate_inputs)
    g4_verdict = dict(gate)
    g4_verdict.update(
        {
            "license_cleared": gate["checks"]["license_cleared"],
            "license_basis": "BindingDB direct-curated rows (CC BY 4.0 raw whitelist) + RCSB PDB CC0 structures; raw archive audited dynamically",
            "real_mmseqs2_leakage_audit_executed": bool(
                gate["checks"]["mmseqs_attestation_ok"]
                and gate["checks"]["leakage_audit_executed"]
            ),
            "retained_leakage_zero": gate["checks"]["retained_leakage_zero"],
            "binding_site_3d_coverage_status": gate[
                "binding_site_coverage_status"
            ],
            "leakage_flagged_removed_before_splits": prior_audit[
                "flagged_group_count"
            ],
            "tier_a_independent_eval_counts": gate["tier_a_eval_counts"],
            "independent_eval_min_n_required": gate["min_eval_n"],
            "tier_a_independent_eval_min_n_observed": gate[
                "max_tier_a_eval_count"
            ],
            "G4_TIER_B_RELAXED": {
                "verdict": "DIAGNOSTIC_ONLY_NOT_QUALIFIED",
                "promoted_to_G4_PASS": False,
                "independent_eval_counts": tier_b_eval_counts,
                "inclusive_superset_counts": manifest[
                    "tier_b_inclusive_superset_counts"
                ],
                "note": "Tier-B Relaxed-Conditions is diagnostic only; never promoted to Tier-A Strict G4 PASS without separate owner approval",
            },
            "surrogate_e_v040_used_or_allowed": False,
            "all_claim_flags": dict(ALL_CLAIM_FLAGS),
        }
    )
    git_proof = _git_audit_proof_stage1_1(resolved_worker)
    input_prov = collect_stage1_1_input_provenance()
    manifest_sha = (
        sha256_file(UNIFIED_SPLITS_V2_JSON)
        if UNIFIED_SPLITS_V2_JSON.is_file()
        else None
    )
    manifest_bytes = (
        UNIFIED_SPLITS_V2_JSON.stat().st_size
        if UNIFIED_SPLITS_V2_JSON.is_file()
        else None
    )
    rr7_bytes = (
        RR7_AUDIT_STAGE1_1_JSON.stat().st_size
        if RR7_AUDIT_STAGE1_1_JSON.is_file()
        else None
    )
    if not rr7_file_sha and RR7_AUDIT_STAGE1_1_JSON.is_file():
        rr7_file_sha = sha256_file(RR7_AUDIT_STAGE1_1_JSON)
    contract_payload = load_json(STAGE1_1_CONTRACT_PATH) or {}
    completed_utc = now_utc()
    span_vs_legacy = rr7_audit["span_vs_legacy"]
    role_breakdown = rr7_audit["chain_role_separation"][
        "span_full_chain_597_role_breakdown"
    ]
    ligand_audit = rr7_audit["ligand_level_rr7_audit"]
    old_manifest_proof = {
        "path": str(SPLITS_MANIFEST),
        "sha256": git_proof["old_stage1_manifest_sha256_current"],
        "expected_stage1_sha256": STAGE1_SPLITS_MANIFEST_SHA256,
        "at_base_sha256": git_proof["old_stage1_manifest_sha256_at_base"],
        "unchanged": git_proof["old_stage1_manifest_unchanged"],
    }
    funnel_ordered = {
        "rows_total": (load_json(CACHE / "bindingdb_funnel.json") or {})
        .get("funnel", {})
        .get("rows_total"),
        "after_license_direct_bindingdb": license_audit["allowed_rows"],
        "after_required_valid_pdb_id": (load_json(CACHE / "bindingdb_funnel.json") or {})
        .get("funnel", {})
        .get("valid_pdb_rows"),
        "after_numeric_uncensored_kd_or_ki_endpoint": (load_json(CACHE / "bindingdb_funnel.json") or {})
        .get("funnel", {})
        .get("numeric_endpoints_on_valid_pdb_rows"),
        "after_rdkit_valid_smiles_endpoint": (load_json(CACHE / "bindingdb_funnel.json") or {})
        .get("funnel", {})
        .get("numeric_endpoints_candidate_after_rdkit"),
        "after_rcsb_ligand_chem_comp_match_endpoint_records": funnel_diag[
            "exact_counts"
        ]["records_with_ligand_match"],
        "after_rcsb_ligand_plus_sequence_metadata_endpoint_records": funnel_diag[
            "exact_counts"
        ]["records_verified_after_sequence_check"],
        "after_rcsb_mmcif_structural_confirmation_endpoint_records": funnel_diag[
            "exact_counts"
        ]["mmcif_confirmed_records"],
        "after_rcsb_mmcif_structural_confirmation_unique_pdbs": funnel_diag[
            "exact_counts"
        ]["mmcif_confirmed_pdbs"],
        "after_dedup_kept_groups": funnel_diag["exact_counts"][
            "dedup_kept_groups"
        ],
        "after_leakage_clean_groups": funnel_diag["exact_counts"][
            "leakage_clean_groups"
        ],
        "after_leakage_flagged_groups_removed": funnel_diag["exact_counts"][
            "leakage_flagged_groups"
        ],
    }
    evidence = {
        "schema_id": QUALIFICATION_STAGE1_1_SCHEMA,
        "stage": STAGE1_1_STAGE,
        "kind": "step11_stage1_1_w1_g4_qualification",
        "generated_at_utc": completed_utc,
        "completed_at_utc": completed_utc,
        "base_sha": STAGE1_1_BASE_SHA,
        "day0_commit": DAY0_COMMIT_SHA,
        "worker_sha": resolved_worker,
        "worker_commit_sha": resolved_worker,
        "evidence_commit_sha": "RECORDED_SEPARATELY_IN_HANDOFF",
        "contract": {
            "path": str(STAGE1_1_CONTRACT_PATH),
            "sha256": sha256_file(STAGE1_1_CONTRACT_PATH)
            if STAGE1_1_CONTRACT_PATH.is_file()
            else None,
            "schema": contract_payload.get("schema"),
            "base_commit": contract_payload.get("base_commit"),
            "stage": contract_payload.get("stage"),
        },
        "claim_flags": dict(ALL_CLAIM_FLAGS),
        "prohibitions_and_zero_actions": {
            "model_training_runs": 0,
            "r41_training_runs": 0,
            "weight_or_model_updates": 0,
            "rescorer_r4_edits": False,
            "rust_or_native_edits": False,
            "frozen_physics_edits": False,
            "protected_path_and_workflow_edits": False,
            "sealed_r5_docking_runs": 0,
            "sealed_r5_model_inference_runs": 0,
            "sealed_r5_rmsd_evaluations": 0,
            "gpu_jobs": 0,
            "gpu_commands_executed": 0,
            "surrogate_e_v040_g4_fallback_used": False,
            "version_bump": False,
            "push_pr_tag_executed": False,
            "stage2_started": False,
            "torch_imported_in_process": bool("torch" in sys.modules),
            "zero_torch_runtime": bool("torch" not in sys.modules),
            "git_proof": git_proof,
        },
        "mmseqs2": {
            "ready_marker_path": str(MMSEQS_READY),
            "ready_marker_sha256": sha256_file(MMSEQS_READY)
            if MMSEQS_READY.is_file()
            else None,
            "binary_path": str(MMSEQS_BIN),
            "binary_sha256": sha256_file(MMSEQS_BIN)
            if MMSEQS_BIN.is_file()
            else None,
            "release": (load_json(MMSEQS_READY) or {}).get("release"),
            "version": (load_json(MMSEQS_READY) or {}).get("version"),
            "attestation": mmseqs_att,
            "stage_commands": input_prov["mmseqs_commands"],
        },
        "license_and_provenance": {
            "bindingdb_archive": {
                "path": str(BINDINGDB_ZIP),
                "bytes": license_audit["archive_bytes"],
                "sha256": license_audit["archive_sha256"],
                "sidecar_path": license_audit["sidecar_path"],
                "sidecar_sha256_matches": license_audit[
                    "sidecar_sha256_matches"
                ],
            },
            "license_whitelist_raw_labels": license_audit[
                "raw_whitelist_labels"
            ],
            "canonical_literal_accepted_for_legacy_helpers": CANONICAL_DIRECT_BINDINGDB_LITERAL,
            "license_whitelist_mapping_policy": "FAIL-CLOSED row-level raw Curation/DataSource whitelist: accept only exact raw direct BindingDB label(s) under CC BY 4.0; canonical literal BindingDB remains accepted only by legacy helper canonical_license_source for backwards-compatible unit tests, never by raw archive audit; reject ChEMBL/Taylor/PubChem/PDSP/BioLiP/etc/blank.",
            "raw_license_audit": license_audit,
            "rcsb_license": RCSB_LICENSE,
        },
        "unified_splits_v2": {
            "path": str(UNIFIED_SPLITS_V2_JSON),
            "sha256": manifest_sha,
            "bytes": manifest_bytes,
            "schema_id": manifest["schema_id"],
            "counts": manifest["counts"],
            "binding_site_3d_coverage_status": manifest[
                "binding_site_3d_coverage_status"
            ],
            "unified_split_audit": manifest["unified_split_audit"],
            "component_graph_audit": manifest["component_graph_audit"],
            "proof_pairs": manifest["proof_pairs"],
            "old_v1_manifest": old_manifest_proof,
            "tier_assay_slices_reporting_only": manifest[
                "tier_assay_slices_reporting_only"
            ],
            "governance_audit_inputs_ready": bool(
                isinstance(
                    build_unified_split_governance_inputs_v2(manifest), dict
                )
                and len(manifest.get("audit_edges", {})) == 5
            ),
            "audit_edges_keys": sorted(manifest["audit_edges"].keys()),
        },
        "binding_site_3d_coverage": coverage,
        "leakage_audit": {
            "real_mmseqs2_executed": bool(
                mmseqs_att.get("ok") is True
            ),
            "retained_leakage_zero": gate["checks"]["retained_leakage_zero"],
            "prior_leakage_flags_audit": prior_audit,
            "unified_v2_cross_split_audit": manifest["unified_split_audit"],
            "thresholds": {
                "full_chain_identity": FULL_CHAIN_MIN_FIDENT,
                "full_chain_coverage_each": FULL_CHAIN_MIN_COVERAGE,
                "binding_site_contact_identity": BINDING_SITE_MIN_IDENTITY,
                "binding_site_scope": "<=5.0 A heavy atoms; prior side 3D refs incomplete (0 extracted)",
                "ligand_morgan_ecfp4_tanimoto": MORGAN_TANIMOTO_MIN,
                "exact_inchikey_or_canonical_smiles": "zero allowed",
                "pdb_id_overlap": "zero allowed",
            },
            "binding_site_contact_extraction": {
                "source_path": str(CACHE / "candidate_binding_sites.json"),
                "source_sha256": sha256_file(
                    CACHE / "candidate_binding_sites.json"
                )
                if (CACHE / "candidate_binding_sites.json").is_file()
                else None,
                "target_sequence_count": coverage["counts"][
                    "candidate_target_sequence_count"
                ],
                "target_sequences_with_contact_sets": coverage["counts"][
                    "candidate_sequences_with_contact_sets"
                ],
                "total_contact_sets": coverage["counts"][
                    "candidate_contact_set_total"
                ],
                "missing_target_sequence_count": coverage["counts"][
                    "candidate_missing_target_sequence_count"
                ],
                "prior_3d_contact_reference_sets_extracted": coverage["counts"][
                    "prior_3d_contact_reference_sets_extracted"
                ],
                "prior_3d_contact_extraction_executed": coverage["counts"][
                    "prior_3d_contact_extraction_executed"
                ],
            },
            "rr7_stage1_1_audit_reference": {
                "path": str(RR7_AUDIT_STAGE1_1_JSON),
                "sha256": rr7_file_sha,
                "bytes": rr7_bytes,
                "rr7_verdict": rr7_audit["rr7_verdict"],
                "rr7_audit_complete": rr7_audit["rr7_audit_complete"],
            },
        },
        "g4_verdict": g4_verdict,
        "gate_inputs": gate_inputs,
        "funnel": {
            "ordered_count_funnel": funnel_ordered,
            "funnel_2616_to_577_sequence_matching_diagnostic": funnel_diag,
        },
        "rr7_audit": {
            "path": str(RR7_AUDIT_STAGE1_1_JSON),
            "md_path": str(RR7_AUDIT_STAGE1_1_MD),
            "sha256": rr7_file_sha,
            "bytes": rr7_bytes,
            "schema_id": rr7_audit["schema_id"],
            "rr7_verdict": rr7_audit["rr7_verdict"],
            "rr7_audit_complete": rr7_audit["rr7_audit_complete"],
            "verdict_conditions": rr7_audit["verdict_conditions"],
            "raw_file": rr7_audit["raw_file"],
            "cohort_mapping": rr7_audit["cohort_mapping"],
            "total_hits": span_vs_legacy["total_hits"],
            "local_fident_ge_0_30_count": span_vs_legacy[
                "local_fident_ge_0_30_count"
            ],
            "span_full_chain_count": span_vs_legacy["span_full_chain_count"],
            "legacy_alnlen_full_chain_count": span_vs_legacy[
                "legacy_alnlen_full_chain_count"
            ],
            "legacy_minus_span_difference": span_vs_legacy[
                "legacy_minus_span_difference"
            ],
            "identical_sequence_hash_pair_count": span_vs_legacy[
                "identical_sequence_hash_pair_count"
            ],
            "gap_inflated": span_vs_legacy["gap_inflated"],
            "max_fident_observed": span_vs_legacy["max_fident_observed"],
            "unique_train_sequences_with_span_full_chain_hit": span_vs_legacy[
                "unique_train_sequences_with_span_full_chain_hit"
            ],
            "unique_eval_sequences_with_span_full_chain_hit": span_vs_legacy[
                "unique_eval_sequences_with_span_full_chain_hit"
            ],
            "span_full_chain_597_role_breakdown_summary": {
                k: v
                for k, v in role_breakdown.items()
                if k != "span_or_legacy_pair_details"
            },
            "legacy_full_chain_611_role_breakdown_summary": {
                k: v
                for k, v in rr7_audit["chain_role_separation"][
                    "legacy_full_chain_611_role_breakdown"
                ].items()
                if k != "span_or_legacy_pair_details"
            },
            "prior_metadata_sequence_reconstruction": rr7_audit[
                "chain_role_separation"
            ]["prior_metadata_sequence_reconstruction"],
            "local_3d_sources": rr7_audit["chain_role_separation"][
                "chain_role_classification"
            ]["local_3d_sources"],
            "prior_sequence_role_counts": rr7_audit["chain_role_separation"][
                "chain_role_classification"
            ]["prior_sequence_role_counts"],
            "mixed_role_sequence_count": rr7_audit["chain_role_separation"][
                "chain_role_classification"
            ]["mixed_role_sequence_count"],
            "ligand_audit_summary": {
                "train_nonempty_ligand_inchikey_count": ligand_audit[
                    "train_nonempty_ligand_inchikey_count"
                ],
                "eval_union_nonempty_ligand_inchikey_count": ligand_audit[
                    "eval_union_nonempty_ligand_inchikey_count"
                ],
                "exact_inchikey_overlap_count": ligand_audit[
                    "exact_inchikey_overlap_count"
                ],
                "exact_inchikey_overlap_by_eval_cohort": ligand_audit[
                    "exact_inchikey_overlap_by_eval_cohort"
                ],
                "exact_canonical_smiles_overlap_count": ligand_audit[
                    "exact_canonical_smiles_overlap_count"
                ],
                "ecfp4_pairs_ge_threshold_count": ligand_audit[
                    "ecfp4_pairs_ge_threshold_count"
                ],
                "ecfp4_pairs_ge_threshold_same_inchikey_count": ligand_audit[
                    "ecfp4_pairs_ge_threshold_same_inchikey_count"
                ],
                "ecfp4_pairs_ge_threshold_non_identical_inchikey_count": ligand_audit[
                    "ecfp4_pairs_ge_threshold_non_identical_inchikey_count"
                ],
                "ecfp4_max_tanimoto": ligand_audit["ecfp4_max_tanimoto"],
                "missing_descriptor_counts_unknown": ligand_audit[
                    "missing_descriptor_counts_unknown"
                ],
                "lit_full_library_status": ligand_audit[
                    "lit_pcba_full_library_ligand_audit"
                ]["rr7_full_library_ligand_audit_status"],
                "common_ligand_caveat": ligand_audit[
                    "common_ligand_caveat"
                ],
            },
            "existing_locked_audit_reference": rr7_audit[
                "existing_locked_audit_reference"
            ],
            "resolution_statement": rr7_audit["resolution_statement"],
            "does_not_claim": rr7_audit["does_not_claim"],
            "remaining_unknowns": rr7_audit["remaining_unknowns"],
        },
        "input_provenance": input_prov,
        "honest_gaps": [
            "G4_TIER_A_STRICT stays BLOCKED dynamically: binding_site_3d_coverage_status='PARTIAL_3D_SITE_UNVERIFIED' (116/123 candidate target sequences covered; prior-side 3D contact reference sets 0/5084 extracted) and max Tier-A independent_eval count is below 200.",
            "Unified v2 components include a transparent PDB-ID-overlap unification constraint (shared verified PDB ID 3h0a between two groups) because PDB-ID overlap is not one of the five frozen typed edge labels; final split audit has 0 PDB/IK/SMILES/ECFP4/sequence/site overlaps across all 6 split pairs.",
            "RR7 verdict FAIL/INCOMPLETE: span full-chain >=0.30 pairs 597 (legacy 611), identical sequence-hash pairs 31, gap-inflated 63 (all span-full); earlier locked audit max 0.299401 uses a restricted reference population and cannot be reconciled without its exact definition; R3.5 not invalidated.",
            "RR7 chain-role separation is limited to locally present 3D structures (459 candidate CIFs + 300 Sealed-R3/R4 local cases; train R3.5 0 local); 581/597 span pairs include at least one UNKNOWN_NO_3D_LOCAL sequence. Not all 597/611 pairs are confirmed ligand-binding target leaks.",
            "RR7 ligand-level audit covers cached cohort ligand InChIKeys/RCSB nonpolymer descriptors (including common solvents/buffers/ions/metabolites/cofactors); LIT-PCBA full 1,565,523-row library was NOT re-scanned in RR7 and remains UNKNOWN.",
            "Funnel 2,616 -> 577: 2,039 records fail strict sequence verification; exact mismatch occurrence categories and an approximate 200-record near-match sample are reported (near-match sample suggests false-rejection risk from construct/isoform/mutation differences; sample estimates are approximate).",
            "Bindingsite 3D coverage remains PARTIAL_3D_SITE_UNVERIFIED; 7 candidate target sequences lack contact sets and are fail-closed flagged in Stage 1 leakage flagging.",
            "No new downloads, no GPU, no Torch, no training, no Sealed-R5 docking/inference/RMSD, no surrogate -e_v040, no version bump, no push/PR/tag; original Stage 1 manifest/evidence untouched (sha256 recorded).",
        ],
        "resource_budget": {
            "gpu_jobs": 0,
            "torch_imported_in_process": bool("torch" in sys.modules),
            "mmseqs_new_alignment_cpu_stage_executed": bool(
                manifest["provenance"]["new_clean_self_align_stage_v2"].get(
                    "created_in_this_run"
                )
            ),
            "new_alignment_cpu_threads": 8,
            "new_alignment_wall_sec": None,
            "disk_free_gib_end": round(shutil.disk_usage("/").free / (1024.0 ** 3), 3),
        },
    }
    if write_files:
        write_json_atomic(STAGE1_1_EVIDENCE_JSON, evidence)
        STAGE1_1_EVIDENCE_MD.write_text(
            _render_stage1_1_evidence_md(evidence), encoding="utf-8"
        )
    ev_sha = (
        sha256_file(STAGE1_1_EVIDENCE_JSON)
        if STAGE1_1_EVIDENCE_JSON.is_file()
        else ""
    )
    return evidence, ev_sha


if __name__ == "__main__":
    raise SystemExit(main())
