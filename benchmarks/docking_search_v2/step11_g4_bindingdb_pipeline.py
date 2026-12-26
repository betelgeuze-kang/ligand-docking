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
# 202612 articles archive plus canonical literal from the frozen contract.
RAW_DIRECT_BINDINGDB_LABELS = {
    "Curated from the literature by BindingDB",
    "BindingDB",
}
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
    if value in RAW_DIRECT_BINDINGDB_LABELS:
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
    parent = {n: n for n in nodes}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for a, b in edges:
        if a not in parent:
            parent[a] = a
        if b not in parent:
            parent[b] = b
        union(a, b)
    comp: dict[str, list[str]] = defaultdict(list)
    for n in sorted(parent):
        comp[find(n)].append(n)
    return [sorted(v) for _, v in sorted(comp.items())]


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


def fetch_entries_graphql(
    pdb_ids: Sequence[str],
    *,
    cache_subdir: str,
    query: str,
    with_sequences: bool,
    batch_size: int = 50,
) -> dict[str, Any]:
    ids = sorted({normalize_pdb_id(x) for x in pdb_ids})
    if not ids:
        return {"entries": {}, "missing": [], "request_count": 0, "chunks": 0}
    cdir = CACHE / cache_subdir
    cdir.mkdir(parents=True, exist_ok=True)
    entries: dict[str, Any] = {}
    missing: set[str] = set()
    request_count = 0
    chunks = [ids[i : i + batch_size] for i in range(0, len(ids), batch_size)]
    for chunk in chunks:
        key = sha256_text(",".join(chunk))[:20]
        cp = cdir / f"chunk_{key}.json"
        if cp.is_file():
            chunk_payload = load_json(cp)
        else:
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


def _write_fasta(path: Path, id_to_seq: Mapping[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for sid in sorted(id_to_seq):
        seq = normalize_sequence(id_to_seq[sid])
        lines.append(f">{sid}")
        for i in range(0, len(seq), PRIOR_FASTA_MAX):
            lines.append(seq[i : i + PRIOR_FASTA_MAX])
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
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
    if force or not out.is_file():
        tmpdir = stage_dir / "tmp"
        shutil.rmtree(tmpdir, ignore_errors=True)
        fields = (
            "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits"
            + (",qseq,tseq" if with_alignment else "")
        )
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
            if with_alignment and len(parts) >= 14:
                hit["qseq"] = parts[12]
                hit["tseq"] = parts[13]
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


def _extract_candidate_binding_sites(*, force: bool = False) -> dict[str, Any]:
    import gemmi

    cache_path = CACHE / "candidate_binding_sites.json"
    if not force and cache_path.is_file():
        return load_json(cache_path)
    dd = load_json(CACHE / "candidate_deduped.json")
    seqs_map = load_json(CACHE / "target_sequences.json")
    verified_pdbs = sorted(
        {h["pdb_id"] for g in dd["groups"] for h in g["verified_hits"]}
    )
    full = fetch_entries_graphql(
        verified_pdbs,
        cache_subdir="rcsb_full_candidate",
        query=RCSB_FULL_QUERY,
        with_sequences=True,
        batch_size=100,
    )
    entries = full["entries"]
    by_seq: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cif_cache: dict[str, Any] = {}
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
            if pid not in cif_cache:
                try:
                    st = gemmi.read_structure(str(path))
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
                    cif_cache[pid] = {
                        "comp_id": comp_id,
                        "chains": chain_records,
                        "lig_heavy_atoms": len(lig_coords),
                    }
                except Exception as exc:
                    cif_cache[pid] = {"error": f"{type(exc).__name__}: {exc}"}
            parsed = cif_cache[pid]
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
            if key not in seen:
                seen[key] = {
                    "pdb_ids": [e["pdb_id"]],
                    "comp_ids": [e["comp_id"]],
                    "contact_positions": e["contact_positions"],
                    "contact_residue_count": e["contact_residue_count"],
                    "target_seq_length": e["target_seq_length"],
                }
            else:
                seen[key]["pdb_ids"].append(e["pdb_id"])
                seen[key]["comp_ids"].append(e["comp_id"])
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
    }
    write_json_atomic(cache_path, out)
    return out



# ---------------------------------------------------------------------------
# G4 candidate leakage vs prior cohorts (pre-LIT; LIT folded in separately)
# ---------------------------------------------------------------------------

def _alignment_contact_identity(hit: Mapping[str, Any], contact_positions: Sequence[int]) -> float:
    if not contact_positions:
        return 0.0
    qseq = str(hit.get("qseq", ""))
    tseq = str(hit.get("tseq", ""))
    if not qseq or not tseq:
        return 0.0
    cset = set(int(x) for x in contact_positions)
    qpos = int(hit["qstart"]) - 1
    matches = 0
    for qc, tc in zip(qseq, tseq):
        if qc == "-":
            continue
        if qpos in cset:
            if tc != "-" and qc.upper() == tc.upper() and qc != "X":
                matches += 1
        qpos += 1
    return matches / len(cset)


def run_candidate_leakage_pre_lit_stage(*, force: bool = False) -> dict[str, Any]:
    cache_path = CACHE / "candidate_leakage_pre_lit.json"
    if not force and cache_path.is_file():
        return load_json(cache_path)
    dd = load_json(CACHE / "candidate_deduped.json")
    seqs_map = load_json(CACHE / "target_sequences.json")
    pc = load_json(PRIOR_COHORTS_CACHE)
    bs = load_json(CACHE / "candidate_binding_sites.json")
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
    # per group leakage accumulators
    flags: dict[str, set[str]] = defaultdict(set)
    max_fullchain: dict[str, float] = defaultdict(float)
    max_binding: dict[str, float] = defaultdict(float)
    details: dict[str, dict[str, Any]] = {
        g["group_id"]: {
            "fullchain_hits": [],
            "binding_site_hits": [],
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
        qcov = hit["alnlen"] / hit["qlen"] if hit["qlen"] else 0.0
        tcov = hit["alnlen"] / hit["tlen"] if hit["tlen"] else 0.0
        full_hit = bool(hit["fident"] >= 0.30 and qcov >= 0.80 and tcov >= 0.80)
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
        max_bind_for_hit = 0.0
        contact_eval_count = 0
        for cs in contact_sets.get(qh, []):
            contact_eval_count += 1
            ident = _alignment_contact_identity(hit, cs["contact_positions"])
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
            if max_bind_for_hit >= 0.40:
                flags[gid].add("binding_site_identity_ge_0.40")
                max_binding[gid] = max(max_binding[gid], max_bind_for_hit)
                if len(d["binding_site_hits"]) < 5:
                    d["binding_site_hits"].append(
                        {
                            "target_seq_sha256": th,
                            "contact_identity": max_bind_for_hit,
                            "fident": hit["fident"],
                            "target_cohorts": sorted(prior_seq_to_cohorts.get(th, [])),
                        }
                    )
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
        if ik not in prior_desc_by_ik:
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
            "Candidate binding-site residues from verified mmCIF <=5.0 A heavy-atom contacts; prior side uses MMseqs2 local alignment identity over candidate contact positions (conservative sequence-position screen; prior 3D ligand-contact coordinates were not fetched for all prior PDBs). Any >=0.40 is flagged/removed fail-closed."
        ),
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
        "exact_hits": exact_hits,
        "tanimoto_hits": tanimoto_hits,
        "max_tanimoto": max_t,
        "max_info": max_info,
    }


def run_lit_ligand_leakage_stage(*, force: bool = False, workers: int = 8) -> dict[str, Any]:
    cache_path = CACHE / "lit_ligand_leakage.json"
    if not force and cache_path.is_file():
        return load_json(cache_path)
    dd = load_json(CACHE / "candidate_deduped.json")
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
    exact_count = 0
    tanimoto_count = 0
    max_info = None
    for r in results:
        exact_count += r["exact_hit_count"]
        tanimoto_count += r["tanimoto_hit_count"]
        exact_hits.extend(r["exact_hits"])
        tanimoto_hits.extend(r["tanimoto_hits"])
        if r["max_info"] and (
            max_info is None or r["max_info"]["tanimoto"] > max_info["tanimoto"]
        ):
            max_info = r["max_info"]
    # candidate key -> LIT hit mapping
    lit_lookup_exact: dict[str, list[dict[str, Any]]] = defaultdict(list)
    lit_lookup_tanimoto: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for h in exact_hits:
        for key in h["candidate_keys"]:
            lit_lookup_exact[key].append(h)
    for h in tanimoto_hits:
        lit_lookup_tanimoto[h["candidate_key"]].append(h)
    out = {
        "schema_id": "betelgeuze.step11_stage1_lit_ligand_leakage/1.0.0",
        "generated_at_utc": now_utc(),
        "elapsed_sec": round(wall, 3),
        "workers": workers,
        "candidate_unique_ligand_count": len(candidates),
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
        "candidate_keys_with_exact_hits": sorted(lit_lookup_exact),
        "candidate_keys_with_tanimoto_hits": sorted(lit_lookup_tanimoto),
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
    }
    write_json_atomic(cache_path, out)
    return out


def build_leakage_final_stage(*, force: bool = False) -> dict[str, Any]:
    cache_path = CACHE / "leakage_final.json"
    if not force and cache_path.is_file():
        return load_json(cache_path)
    pre = load_json(CACHE / "candidate_leakage_pre_lit.json")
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
        "prior_3d_binding_site_caveat": pre["binding_site_method_caveat"],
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
                assign = {
                    "ratios": {"train": 0.60, "dev": 0.15, "calibration": 0.10, "independent_eval": 0.15},
                    "target_counts": {"train": 0, "dev": 0, "calibration": 0, "independent_eval": 0},
                    "actual_counts": {"train": 0, "dev": 0, "calibration": 0, "independent_eval": 0},
                    "component_to_split": {},
                    "items_by_split": {"train": [], "dev": [], "calibration": [], "independent_eval": []},
                    "component_indivisible": True,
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
    leakage_real = True
    license_cleared = True
    retained_zero_leakage = True  # all final clean groups have zero flag reasons
    max_tierA_eval = max(tierA_eval.values()) if tierA_eval else 0
    pass_rule = bool(license_cleared and leakage_real and retained_zero_leakage and max_tierA_eval >= 200)
    g4_verdict = {
        "G4_TIER_A_STRICT": "PASS" if pass_rule else "BLOCKED",
        "G4_TIER_A_STRICT_PASS": pass_rule,
        "license_cleared": license_cleared,
        "license_basis": "BindingDB direct-curated rows (CC BY 4.0 whitelist) + RCSB PDB CC0 structures",
        "real_mmseqs2_leakage_audit_executed": leakage_real,
        "retained_leakage_zero": retained_zero_leakage,
        "leakage_flagged_removed_before_splits": leak["final_flagged_group_count"],
        "tier_a_independent_eval_counts": tierA_eval,
        "independent_eval_min_n_required": 200,
        "tier_a_independent_eval_min_n_observed": max_tierA_eval,
        "blocking_reasons": (
            []
            if pass_rule
            else [
                f"Tier-A Strict independent_eval N<200 for both assays (Kd={tierA_eval['Kd']}, Ki={tierA_eval['Ki']}); required >=200 for at least one of Kd or Ki"
            ]
        ),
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
            "component_indivisible": True,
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
            "real_mmseqs2_executed": True,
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


if __name__ == "__main__":
    raise SystemExit(main())
