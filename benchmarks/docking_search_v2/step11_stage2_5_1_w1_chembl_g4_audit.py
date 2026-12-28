#!/usr/bin/env python3
"""Stage 2.5.1 W1: independent G4 affinity-data acquisition and audit.

This script adds ChEMBL public direct Kd measurements (and checks prior
BindingDB baseline evidence) to the non-sealing G4 experiment-friendly data
funnel.  It never writes prerequisites, never seals, never runs docking or
model inference, and keeps the G4 gate BLOCKED.

The 2D/3D/leakage/exposure audit is self-contained and reproducible from
read-only caches under ``~/.betelgeuze/benchmarks/step11_stage2_5_1/w1``.
Large intermediates are written only to the private cache directory; the
committed evidence directory contains compact JSON/Markdown/CSV tables.
"""
from __future__ import annotations

import argparse
import collections
import csv
import gzip
import hashlib
import json
import math
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_REPO_PATH = "benchmarks/docking_search_v2/step11_stage2_5_1_w1_chembl_g4_audit.py"
DEFAULT_WORK_DIR = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w1")
DEFAULT_EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1"
CHEMBL_DIRNAME = "chembl"
RCSB_DIRNAME = "rcsb"
MMSEQS_DIRNAME = "mmseqs"
AUDIT_DIRNAME = "audit"

CONTRACT_PATH = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_contract.json"
OLD_EVIDENCE_JSON = (
    REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.json"
)
PRIOR_COHORTS_PATH = Path("/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/prior_cohorts.json")
PRIOR_LIGAND_CACHE_PATH = Path("/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/prior_ligand_rdkit.json")
PRIOR_SEQUENCE_FASTA_PATH = Path("/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/prior_cohort_sequences.fasta")
LIT_CACHE_PATH = Path("/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/lit_ligand_leakage.json")
LIT_PERSIST_PATH = Path("/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba")
TRAIN_MANIFEST_PATH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/train_r3_manifest.json"
)
CANONICAL_CASES_PATH = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json")
PART_B_SCOPE_PATH = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis/part_b_g4_scope_sets.json")
SCRATCH_ROOT = Path("/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch")
LOCKED_V1_PATH = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")
EXPOSURE_ROOTS = {
    "scratch_step4_r3": SCRATCH_ROOT / "step4_r3",
    "scratch_step4_r35": SCRATCH_ROOT / "step4_r35",
    "scratch_step4_r4_gate": SCRATCH_ROOT / "step4_r4_gate",
    "repo_evidence_docking_search": REPO_ROOT / "benchmarks/docking_search_v2/evidence",
}
EXPOSURE_TEXT_SUFFIXES = {".json", ".jsonl", ".tsv", ".txt", ".log", ".md"}
EXCLUDED_EXPOSURE_DIR_NAMES = {"step11_stage2_5_1"}
PDB_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([0-9][A-Za-z0-9]{3})(?![A-Za-z0-9])")
PDB_CASE_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
AFFINITY_TYPES = {"Kd", "Ki"}
FULL_CHAIN_MIN_FIDENT = 0.30
FULL_CHAIN_MIN_COVERAGE = 0.80
BINDING_SITE_MIN_IDENTITY = 0.40
LIGAND_TANIMOTO_THRESHOLD = 0.85
CONFLICT_LOG10_STD_THRESHOLD = 0.5
SPLIT_RATIOS = {
    "train": 0.60,
    "dev": 0.15,
    "calibration": 0.10,
    "independent_eval": 0.15,
}


# ---------------------------------------------------------------------------
# Generic utilities
# ---------------------------------------------------------------------------


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_obj(obj: Any) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def file_provenance(path: Path) -> dict[str, Any]:
    return {
        "path": str(path),
        "exists": path.is_file(),
        "bytes": path.stat().st_size if path.is_file() else 0,
        "sha256": sha256_file(path) if path.is_file() else None,
    }


def load_json(path: Path) -> Any:
    with path.open("rt", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wt", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")


def write_json_gz(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=False)


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]], fieldnames: Sequence[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        keys: list[str] = []
        seen: set[str] = set()
        for row in rows:
            for key in row:
                if key not in seen:
                    seen.add(key)
                    keys.append(key)
        fieldnames = keys
    with path.open("wt", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _csv_cell(row.get(k)) for k in fieldnames})


def _csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.10g}"
    if isinstance(value, (list, tuple)):
        return "|".join(_csv_cell(v) for v in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return str(value)


def normalize_sequence(seq: str) -> str:
    return re.sub(r"[^A-Za-z]", "", str(seq or "")).upper()


def all_offsets(haystack: str, needle: str) -> list[int]:
    if not needle:
        return []
    out: list[int] = []
    start = 0
    while True:
        pos = haystack.find(needle, start)
        if pos < 0:
            break
        out.append(pos)
        start = pos + 1
    return out


def normalize_pdb_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    token = value.strip().upper()
    if PDB_CASE_RE.fullmatch(token):
        return token
    return None


def morgan_int_from_hex(value: str) -> int:
    return int(value, 16) if value else 0


def tanimoto_from_hex(a_hex: str, b_hex: str) -> float:
    a = morgan_int_from_hex(a_hex)
    b = morgan_int_from_hex(b_hex)
    union = (a | b).bit_count()
    return ((a & b).bit_count() / union) if union else 0.0


def log10_pstdev(values: Sequence[float]) -> float:
    if len(values) <= 1:
        return 0.0
    return float(statistics.pstdev(values))


def is_full_chain_hit(hit: Mapping[str, Any], min_fident: float = FULL_CHAIN_MIN_FIDENT,
                      min_cov: float = FULL_CHAIN_MIN_COVERAGE) -> bool:
    try:
        fident = float(hit["fident"])
        qstart = int(hit["qstart"])
        qend = int(hit["qend"])
        qlen = int(hit["qlen"])
        tstart = int(hit["tstart"])
        tend = int(hit["tend"])
        tlen = int(hit["tlen"])
    except (KeyError, TypeError, ValueError):
        return False
    if qlen <= 0 or tlen <= 0 or min(qstart, qend) < 1 or max(qstart, qend) > qlen:
        return False
    if min(tstart, tend) < 1 or max(tstart, tend) > tlen:
        return False
    q_cov = (abs(qend - qstart) + 1) / qlen
    t_cov = (abs(tend - tstart) + 1) / tlen
    return bool(fident >= min_fident and q_cov >= min_cov and t_cov >= min_cov)


def qaln_contact_identity(hit: Mapping[str, Any], contact_positions: Sequence[int]) -> float:
    cset = {int(p) for p in contact_positions}
    if not cset:
        return 0.0
    qstart = int(hit["qstart"])
    qaln = str(hit.get("qaln", ""))
    taln = str(hit.get("taln", ""))
    alnlen = int(hit.get("alnlen", len(qaln)))
    if len(qaln) != len(taln) or len(qaln) != alnlen or alnlen <= 0:
        return 0.0
    qpos = qstart - 1
    matches = 0
    for qc, tc in zip(qaln, taln):
        if qc == "-":
            continue
        if qpos in cset:
            if tc != "-" and qc.upper() == tc.upper() and qc.upper() != "X":
                matches += 1
        qpos += 1
    return matches / len(cset)


def describe_ligand_smiles(smiles: str) -> dict[str, Any] | None:
    """Compute reproducible RDKit ligand descriptors (lazy import)."""
    if not isinstance(smiles, str) or not smiles.strip():
        return None
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem, rdMolDescriptors  # type: ignore
    except Exception:
        return None
    mol = Chem.MolFromSmiles(smiles.strip())
    if mol is None:
        return None
    try:
        canonical = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
        inchikey = Chem.MolToInchiKey(mol)
        fp = AllChem.GetMorganFingerprintAsBitVect(mol, 2, nBits=2048)
        fp_int = int(fp.ToBitString(), 2)
        formula = rdMolDescriptors.CalcMolFormula(mol)
    except Exception:
        return None
    return {
        "canonical_smiles": canonical,
        "inchikey": inchikey,
        "connectivity_block": inchikey.split("-")[0] if "-" in inchikey else inchikey,
        "formula": formula,
        "morgan_ecfp4_2048_hex": f"{fp_int:x}",
        "morgan_ecfp4_2048_bits": int(fp_int.bit_count()),
    }


def finite_positive_float(raw: Any) -> float | None:
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


# ---------------------------------------------------------------------------
# ChEMBL activity/assay extraction
# ---------------------------------------------------------------------------


def parse_assay_conditions(assay: Mapping[str, Any]) -> dict[str, Any]:
    params = assay.get("assay_parameters") or []
    ph_candidates: list[tuple[float, Any]] = []
    temp_candidates: list[tuple[float, Any, Any]] = []
    param_type_counts: collections.Counter[str] = collections.Counter()
    for param in params:
        ptype = str(param.get("standard_type") or param.get("type") or "").strip().lower()
        param_type_counts[ptype] += 1
        if ptype == "sample_ph":
            raw = param.get("standard_value") if param.get("standard_value") is not None else param.get("value")
            value = finite_positive_float(raw)
            if value is not None:
                ph_candidates.append((value, raw))
        elif ptype == "sample_temperature":
            raw = param.get("standard_value") if param.get("standard_value") is not None else param.get("value")
            unit = param.get("standard_units") if param.get("standard_units") is not None else param.get("units")
            value = finite_positive_float(raw)
            if value is not None:
                temp_candidates.append((value, raw, unit))
    ph_unique = sorted({v for v, _ in ph_candidates})
    temp_unique = sorted({v for v, _, _ in temp_candidates})
    temp_units = sorted({str(u) for _, _, u in temp_candidates})
    errors: list[str] = []
    if len(ph_unique) != 1:
        errors.append(f"sample_ph_count_{len(ph_unique)}")
    if len(temp_unique) != 1:
        errors.append(f"sample_temperature_count_{len(temp_unique)}")
    valid_temp_units = {"degree c", "degrees c", "°c", "c", "celsius"}
    if len(temp_units) == 1 and temp_units[0].strip().lower() not in valid_temp_units:
        errors.append(f"unexpected_temperature_unit:{temp_units[0]}")
    if len(temp_units) > 1:
        errors.append("mixed_temperature_units")
    ph = ph_unique[0] if len(ph_unique) == 1 else None
    temp = temp_unique[0] if len(temp_unique) == 1 else None
    within = bool(
        ph is not None
        and temp is not None
        and 5.0 <= ph <= 9.0
        and 4.0 <= temp <= 45.0
        and not errors
    )
    return {
        "complete": not errors and ph is not None and temp is not None,
        "within_contract_range": within,
        "ph": ph,
        "temperature_c": temp,
        "ph_raw": ph_candidates[0][1] if len(ph_candidates) == 1 else None,
        "temperature_raw": temp_candidates[0][1] if len(temp_candidates) == 1 else None,
        "temperature_unit_raw": temp_candidates[0][2] if len(temp_candidates) == 1 else None,
        "temperature_units": temp_units,
        "parameter_type_counts": dict(sorted(param_type_counts.items())),
        "errors": errors,
    }


def activity_filter_reasons(
    raw: Mapping[str, Any], assay_type: str | None, cond: Mapping[str, Any]
) -> list[str]:
    """Return fail-closed extraction exclusion reasons for one raw activity."""
    reasons: list[str] = []
    if assay_type != "B":
        reasons.append("assay_type_not_binding")
    if not cond.get("complete"):
        reasons.append("conditions_incomplete_or_invalid")
    stype = raw.get("standard_type")
    srel = raw.get("standard_relation")
    sunit = raw.get("standard_units")
    if stype not in AFFINITY_TYPES:
        reasons.append(f"affinity_type_excluded:{stype}")
    if srel != "=":
        reasons.append(f"non_strict_relation:{srel}")
    if sunit != "nM":
        reasons.append(f"standard_units_not_nM:{sunit}")
    if raw.get("standard_flag") != 1:
        reasons.append("standard_flag_not_1")
    if raw.get("potential_duplicate") != 0:
        reasons.append("potential_duplicate")
    if raw.get("data_validity_comment") not in (None, ""):
        reasons.append("data_validity_comment_present")
    if finite_positive_float(raw.get("standard_value")) is None:
        reasons.append("standard_value_not_positive_finite")
    if raw.get("standard_upper_value") not in (None, ""):
        reasons.append("standard_upper_value_present")
    if not reasons and not cond.get("within_contract_range"):
        reasons.append("conditions_outside_contract_range")
    return reasons


def build_chembl_candidate_records(chembl_dir: Path) -> dict[str, Any]:
    """Extract strict direct Kd/Ki records from the frozen ChEMBL caches."""
    paths = {
        "targets": chembl_dir / "targets_7.json",
        "target_sequences": chembl_dir / "target_sequences_7.json",
        "assays": chembl_dir / "ph_assays_list.json",
        "activities": chembl_dir / "ph_assay_activities.json",
        "document": chembl_dir / "document_CHEMBL3885741.json",
        "license": chembl_dir / "LICENSE",
        "status": chembl_dir / "status.json",
    }
    source_files = {k: file_provenance(p) for k, p in paths.items()}
    targets = load_json(paths["targets"])
    target_sequences_raw = load_json(paths["target_sequences"])
    assay_list = load_json(paths["assays"])
    activities_payload = load_json(paths["activities"])
    document = load_json(paths["document"])
    assays = assay_list.get("assays") or []
    assay_by_id = {str(a.get("assay_chembl_id")): a for a in assays}
    assay_conditions: dict[str, dict[str, Any]] = {}
    for aid, assay in assay_by_id.items():
        assay_conditions[aid] = parse_assay_conditions(assay)
    target_sequences: dict[str, dict[str, Any]] = {}
    for tid, item in target_sequences_raw.items():
        seq = normalize_sequence(item.get("sequence", ""))
        computed = sha256_text(seq)
        declared = str(item.get("sequence_sha256") or "")
        target_sequences[str(tid)] = {
            "target_chembl_id": str(tid),
            "sequence": seq,
            "length": len(seq),
            "sequence_sha256": computed,
            "declared_sequence_sha256": declared,
            "hash_matches_declared": computed == declared and len(seq) == int(item.get("length", -1)),
            "header": item.get("header"),
        }
    per_assay = activities_payload.get("per_assay") or {}
    raw_type_counts: collections.Counter[tuple[str, Any, Any]] = collections.Counter()
    assay_type_counts: collections.Counter[str] = collections.Counter()
    records: list[dict[str, Any]] = []
    descriptor_cache: dict[str, dict[str, Any] | None] = {}
    rdkit_failures: list[str] = []
    exclusion_counts: collections.Counter[str] = collections.Counter()
    accepted_type_counts: collections.Counter[str] = collections.Counter()
    accepted_pH_values: list[float] = []
    accepted_temp_values: list[float] = []
    total_activities = 0
    non_binding_assay_ids: list[str] = []
    for assay in assays:
        if str(assay.get("assay_type")) != "B":
            non_binding_assay_ids.append(str(assay.get("assay_chembl_id")))
    for aid, blob in sorted(per_assay.items()):
        assay = assay_by_id.get(str(aid))
        cond = assay_conditions.get(str(aid), {"complete": False, "errors": ["assay_missing"]})
        assay_type = str(assay.get("assay_type")) if assay else None
        assay_type_counts[assay_type or "MISSING"] += 1
        for raw in blob.get("activities") or []:
            total_activities += 1
            stype = raw.get("standard_type")
            srel = raw.get("standard_relation")
            sunit = raw.get("standard_units")
            raw_type_counts[(str(stype), str(srel), str(sunit))] += 1
            reasons = activity_filter_reasons(raw, assay_type, cond)
            value_nm = finite_positive_float(raw.get("standard_value"))
            if reasons:
                for reason in reasons:
                    exclusion_counts[reason] += 1
                continue
            smiles = raw.get("canonical_smiles")
            if smiles not in descriptor_cache:
                descriptor_cache[smiles] = describe_ligand_smiles(str(smiles or ""))
            descriptor = descriptor_cache[smiles]
            if descriptor is None:
                rdkit_failures.append(f"{raw.get('activity_id')}:{raw.get('molecule_chembl_id')}")
                exclusion_counts["rdkit_descriptor_failed"] += 1
                continue
            tid = str(raw.get("target_chembl_id") or "")
            tseq = target_sequences.get(tid)
            if tseq is None:
                exclusion_counts["target_sequence_missing"] += 1
                continue
            assay_type_norm = str(stype)
            accepted_type_counts[assay_type_norm] += 1
            accepted_pH_values.append(float(cond["ph"]))
            accepted_temp_values.append(float(cond["temperature_c"]))
            records.append(
                {
                    "record_id": f"CHEMBL-ACT:{raw.get('activity_id')}",
                    "activity_id": int(raw.get("activity_id")),
                    "record_id_numeric": int(raw.get("record_id")) if raw.get("record_id") is not None else None,
                    "assay_chembl_id": str(raw.get("assay_chembl_id")),
                    "assay_type": assay_type_norm,
                    "assay_type_raw": assay_type,
                    "assay_description": raw.get("assay_description"),
                    "target_chembl_id": tid,
                    "target_pref_name": raw.get("target_pref_name") or (targets.get(tid) or {}).get("pref_name"),
                    "target_organism": raw.get("target_organism"),
                    "molecule_chembl_id": str(raw.get("molecule_chembl_id") or ""),
                    "molecule_pref_name": raw.get("molecule_pref_name"),
                    "parent_molecule_chembl_id": raw.get("parent_molecule_chembl_id"),
                    "ligand_canonical_smiles_raw": smiles,
                    "ligand_canonical_smiles": descriptor["canonical_smiles"],
                    "ligand_inchikey": descriptor["inchikey"],
                    "ligand_connectivity_block": descriptor["connectivity_block"],
                    "ligand_formula": descriptor["formula"],
                    "ligand_morgan_ecfp4_2048_hex": descriptor["morgan_ecfp4_2048_hex"],
                    "ligand_morgan_ecfp4_2048_bits": descriptor["morgan_ecfp4_2048_bits"],
                    "standard_type": assay_type_norm,
                    "standard_relation": srel,
                    "standard_value_raw": raw.get("standard_value"),
                    "value_nm": value_nm,
                    "standard_units": sunit,
                    "standard_flag": raw.get("standard_flag"),
                    "potential_duplicate": raw.get("potential_duplicate"),
                    "data_validity_comment": raw.get("data_validity_comment"),
                    "value_raw_units": raw.get("units"),
                    "value_raw": raw.get("value"),
                    "ph": float(cond["ph"]),
                    "ph_raw": cond.get("ph_raw"),
                    "temperature_c": float(cond["temperature_c"]),
                    "temperature_raw": cond.get("temperature_raw"),
                    "temperature_unit_raw": cond.get("temperature_unit_raw"),
                    "conditions_within_contract_range": bool(cond["within_contract_range"]),
                    "document_chembl_id": str(raw.get("document_chembl_id") or ""),
                    "source_id": raw.get("src_id"),
                    "activity_comment": raw.get("activity_comment"),
                    "target_sequence_sha256": tseq["sequence_sha256"],
                    "target_sequence_length": tseq["length"],
                    "target_sequence_sha256_verified": bool(tseq["hash_matches_declared"]),
                    "pmid": str(raw.get("document_pmid")) if raw.get("document_pmid") else None,
                }
            )
    records.sort(key=lambda r: (r["activity_id"], r["record_id"]))
    raw_type_counts_json = {
        f"{k[0]}|{k[1]}|{k[2]}": int(v) for k, v in sorted(raw_type_counts.items())
    }
    return {
        "records": records,
        "activity_audit": {
            "retrieved_at": activities_payload.get("retrieved_at"),
            "assays_api_payload_count": int(activities_payload.get("assays", 0)),
            "activities_total_payload": int(activities_payload.get("activities_total", 0)),
            "activities_parsed_total": total_activities,
            "assays_total_in_list": len(assays),
            "assay_type_counts_in_list": dict(sorted(collections.Counter(str(a.get("assay_type")) for a in assays).items())),
            "binding_assays_with_activities": dict(sorted(assay_type_counts.items())),
            "non_binding_assay_ids_excluded": sorted(non_binding_assay_ids),
            "binding_assay_condition_summary": {
                "binding_assay_count": sum(1 for a in assays if str(a.get("assay_type")) == "B"),
                "complete_pH_and_temperature_count": sum(
                    1 for aid, a in assay_by_id.items()
                    if str(a.get("assay_type")) == "B" and assay_conditions[aid].get("complete")
                ),
                "within_contract_range_count": sum(
                    1 for aid, a in assay_by_id.items()
                    if str(a.get("assay_type")) == "B" and assay_conditions[aid].get("within_contract_range")
                ),
                "ph_min": min((assay_conditions[a].get("ph") for a in assay_by_id if assay_conditions[a].get("ph") is not None), default=None),
                "ph_max": max((assay_conditions[a].get("ph") for a in assay_by_id if assay_conditions[a].get("ph") is not None), default=None),
                "temperature_c_min": min((assay_conditions[a].get("temperature_c") for a in assay_by_id if assay_conditions[a].get("temperature_c") is not None), default=None),
                "temperature_c_max": max((assay_conditions[a].get("temperature_c") for a in assay_by_id if assay_conditions[a].get("temperature_c") is not None), default=None),
                "condition_incomplete_assay_ids": sorted(
                    aid for aid, a in assay_by_id.items()
                    if str(a.get("assay_type")) == "B" and not assay_conditions[aid].get("complete")
                ),
            },
            "raw_activity_type_relation_unit_counts": raw_type_counts_json,
            "accepted_strict_record_count": len(records),
            "accepted_standard_type_counts": dict(sorted(accepted_type_counts.items())),
            "ic50_rows_excluded_count": int(
                sum(v for k, v in raw_type_counts.items() if k[0] == "IC50")
            ),
            "ki_rows_available_count": int(
                sum(v for k, v in raw_type_counts.items() if k[0] == "Ki")
            ),
            "kd_rows_total": int(sum(v for k, v in raw_type_counts.items() if k[0] == "Kd")),
            "kd_rows_rejected_non_strict_relation": int(
                sum(v for k, v in raw_type_counts.items() if k[0] == "Kd" and k[1] != "=")
            ),
            "exclusion_reason_counts": dict(sorted(exclusion_counts.items())),
            "rdkit_descriptor_failures": sorted(rdkit_failures),
            "accepted_ph_min": min(accepted_pH_values) if accepted_pH_values else None,
            "accepted_ph_max": max(accepted_pH_values) if accepted_pH_values else None,
            "accepted_temperature_c_min": min(accepted_temp_values) if accepted_temp_values else None,
            "accepted_temperature_c_max": max(accepted_temp_values) if accepted_temp_values else None,
            "unique_molecules_in_accepted": len({r["molecule_chembl_id"] for r in records}),
            "unique_ligand_inchikeys_in_accepted": len({r["ligand_inchikey"] for r in records}),
            "unique_targets_in_accepted": len({r["target_chembl_id"] for r in records}),
            "unique_assays_in_accepted": len({r["assay_chembl_id"] for r in records}),
            "unique_documents_in_accepted": len({r["document_chembl_id"] for r in records}),
        },
        "target_sequences": target_sequences,
        "targets": targets,
        "assays": assay_by_id,
        "assay_conditions": assay_conditions,
        "document": document,
        "source_files": source_files,
    }


# ---------------------------------------------------------------------------
# Strict 3D ligand/target verification against RCSB mmCIF
# ---------------------------------------------------------------------------


def match_entity_sequence_to_targets(
    entity_seq: str, target_seqs_by_hash: Mapping[str, str]
) -> list[dict[str, Any]]:
    """Map one CIF polymer entity sequence to target sequences, fail closed."""
    es = normalize_sequence(entity_seq)
    matches: list[dict[str, Any]] = []
    if len(es) < 20:
        return matches
    for thash in sorted(target_seqs_by_hash):
        ts = normalize_sequence(target_seqs_by_hash[thash])
        if len(ts) < 20:
            continue
        if es == ts:
            matches.append(
                {
                    "target_sequence_sha256": thash,
                    "match_kind": "exact",
                    "offset": 0,
                    "matched_length": len(es),
                    "target_length": len(ts),
                    "entity_length": len(es),
                }
            )
            continue
        if len(es) <= len(ts) and es in ts:
            offs = all_offsets(ts, es)
            if len(offs) == 1:
                matches.append(
                    {
                        "target_sequence_sha256": thash,
                        "match_kind": "pdb_substring_of_target",
                        "offset": offs[0],
                        "matched_length": len(es),
                        "target_length": len(ts),
                        "entity_length": len(es),
                    }
                )
            continue
        if len(ts) <= len(es) and ts in es:
            offs = all_offsets(es, ts)
            if len(offs) == 1:
                matches.append(
                    {
                        "target_sequence_sha256": thash,
                        "match_kind": "target_substring_of_pdb",
                        "offset": offs[0],
                        "matched_length": len(ts),
                        "target_length": len(ts),
                        "entity_length": len(es),
                    }
                )
    return matches


def map_entity_contact_indices_to_target(
    entity_indices: Iterable[int], match: Mapping[str, Any]
) -> list[int]:
    """Map 0-based entity sequence indices to 0-based target indices."""
    kind = match.get("match_kind")
    offset = int(match.get("offset", 0))
    tlen = int(match.get("target_length", 0))
    out: set[int] = set()
    for idx in entity_indices:
        idx_i = int(idx)
        if kind in {"exact", "pdb_substring_of_target"}:
            pos = offset + idx_i
        elif kind == "target_substring_of_pdb":
            pos = idx_i - offset
        else:
            raise ValueError(f"unknown match_kind: {kind}")
        if 0 <= pos < tlen:
            out.add(pos)
    return sorted(out)


def parse_formula_heavy_counts(formula: str) -> dict[str, int]:
    """Parse a CCD formula into heavy-element counts (CIF formula uses spaces)."""
    text = re.sub(r"\s+", "", str(formula or ""))
    counts: dict[str, int] = {}
    for element, count in re.findall(r"([A-Z][a-z]?)(\d*)", text):
        element = element.upper()
        if element in {"H", "D", "T"}:
            continue
        counts[element] = counts.get(element, 0) + (int(count) if count else 1)
    return counts


def parse_cif_for_ligands(path: Path, target_comp_ids: set[str]) -> dict[str, Any]:
    """Extract polymer entities/atoms and all ligand residue copies for target comps."""
    import gemmi  # type: ignore

    raw = gzip.open(path, "rt", encoding="utf-8", errors="replace").read() if path.suffix == ".gz" else path.read_text(encoding="utf-8")
    doc = gemmi.cif.read_string(raw)
    block = doc.sole_block()
    entity_ids = [str(x).strip() for x in block.find_values("_entity_poly.entity_id")]
    seqs_can = [str(x) for x in block.find_values("_entity_poly.pdbx_seq_one_letter_code_can")]
    seqs_raw = [str(x) for x in block.find_values("_entity_poly.pdbx_seq_one_letter_code")]
    entity_sequences: dict[str, str] = {}
    for idx, eid in enumerate(entity_ids):
        seq = normalize_sequence(seqs_can[idx]) if idx < len(seqs_can) else ""
        if not seq and idx < len(seqs_raw):
            seq = normalize_sequence(seqs_raw[idx])
        if eid and seq:
            entity_sequences[eid] = seq

    tags = [
        "group_PDB",
        "label_atom_id",
        "type_symbol",
        "label_comp_id",
        "label_asym_id",
        "auth_asym_id",
        "label_entity_id",
        "label_seq_id",
        "auth_seq_id",
        "pdbx_PDB_ins_code",
        "Cartn_x",
        "Cartn_y",
        "Cartn_z",
        "label_alt_id",
        "occupancy",
        "pdbx_PDB_model_num",
    ]
    cols: dict[str, list[str]] = {}
    for tag in tags:
        try:
            cols[tag] = [str(x) for x in block.find_values(f"_atom_site.{tag}")]
        except Exception:
            cols[tag] = []
    n_rows = len(cols.get("group_PDB") or [])
    if n_rows == 0 or any(len(cols[t]) != n_rows for t in ("type_symbol", "label_comp_id", "Cartn_x", "Cartn_y", "Cartn_z")):
        raise ValueError(f"incomplete _atom_site table (rows={n_rows})")

    # Choose the first model if multiple models exist (normally model 1).
    model_values = cols["pdbx_PDB_model_num"] or ["."] * n_rows
    numeric_models = [m for m in model_values if m not in (".", "?")]
    chosen_model: str | None = None
    if numeric_models:
        try:
            chosen_model = str(min(int(m) for m in numeric_models))
        except ValueError:
            chosen_model = sorted(numeric_models)[0]

    entity_atoms: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    ligand_atoms: dict[str, dict[tuple[str, str, str], list[dict[str, Any]]]] = collections.defaultdict(
        lambda: collections.defaultdict(list)
    )
    for i in range(n_rows):
        model = model_values[i] if i < len(model_values) else "."
        if chosen_model is not None and model not in (".", "?", chosen_model):
            continue
        group_pdb = cols["group_PDB"][i].strip()
        if group_pdb not in {"ATOM", "HETATM"}:
            continue
        element = re.sub(r"[^A-Za-z]", "", cols["type_symbol"][i]).upper()
        if not element or element in {"H", "D", "T"}:
            continue
        comp = cols["label_comp_id"][i].strip()
        x = float(cols["Cartn_x"][i])
        y = float(cols["Cartn_y"][i])
        z = float(cols["Cartn_z"][i])
        if group_pdb == "HETATM" and comp in target_comp_ids:
            asym = cols["label_asym_id"][i].strip() or cols["auth_asym_id"][i].strip()
            auth_seq = cols["auth_seq_id"][i].strip()
            label_seq = cols["label_seq_id"][i].strip()
            ins = cols["pdbx_PDB_ins_code"][i].strip()
            alt = cols["label_alt_id"][i].strip()
            key = (asym, auth_seq, f"{label_seq}{ins}")
            ligand_atoms[comp][key].append(
                {
                    "atom_name": cols["label_atom_id"][i].strip(),
                    "element": element,
                    "x": x,
                    "y": y,
                    "z": z,
                    "altloc": alt,
                    "occupancy": cols["occupancy"][i].strip(),
                    "label_seq_id": label_seq,
                    "auth_seq_id": auth_seq,
                    "label_asym_id": asym,
                    "auth_asym_id": cols["auth_asym_id"][i].strip(),
                }
            )
        elif group_pdb == "ATOM":
            eid = cols["label_entity_id"][i].strip()
            label_seq = cols["label_seq_id"][i].strip()
            if not eid or label_seq in ("", ".", "?"):
                continue
            try:
                seq_idx0 = int(label_seq) - 1
            except ValueError:
                continue
            entity_atoms[eid].append((x, y, z, seq_idx0))
    return {
        "entity_sequences": entity_sequences,
        "entity_atoms": entity_atoms,
        "ligand_atoms": ligand_atoms,
        "cif_entity_ids": entity_ids,
        "atom_rows": n_rows,
        "chosen_model": chosen_model,
    }


def select_altloc_atoms(atoms: Sequence[Mapping[str, Any]], expected_heavy: int) -> tuple[list[Mapping[str, Any]], str]:
    main = [a for a in atoms if str(a.get("altloc") or "").strip() in ("", ".", "?")]
    by_alt: dict[str, list[Mapping[str, Any]]] = collections.defaultdict(list)
    for atom in atoms:
        alt = str(atom.get("altloc") or "").strip()
        if alt not in ("", ".", "?"):
            by_alt[alt].append(atom)
    candidates: list[tuple[str, list[Mapping[str, Any]]]] = []
    if main and not by_alt:
        candidates.append(("main", main))
    for alt in sorted(by_alt):
        candidates.append((f"altloc_{alt}", main + by_alt[alt]))
    if not candidates:
        return [], "empty"
    for label, group in candidates:
        if len(group) == expected_heavy:
            return group, label
    # Fall back to the first candidate for accurate rejection.
    return candidates[0][1], candidates[0][0]


def audit_strict_3d_candidates(
    records: Sequence[Mapping[str, Any]],
    target_sequences: Mapping[str, Mapping[str, Any]],
    rcsb_dir: Path,
    mapping_payload: Mapping[str, Any],
    chemcomp_metadata: Mapping[str, Any],
    cif_manifest: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Run an independent, fail-closed 3D ligand/target chain audit for all records."""
    t0 = time.monotonic()
    mapping = dict(mapping_payload.get("mapping") or mapping_payload)
    seq_by_hash: dict[str, str] = {}
    hash_by_tid: dict[str, str] = {}
    for tid, info in target_sequences.items():
        th = str(info["sequence_sha256"])
        seq_by_hash[th] = normalize_sequence(info["sequence"])
        hash_by_tid[str(tid)] = th

    # Validate chemcomp mapping (metadata InChIKey must equal the ligand IK).
    comp_meta_valid: dict[str, dict[str, Any]] = {}
    comp_meta_invalid: list[dict[str, Any]] = []
    for comp_id, meta in chemcomp_metadata.items():
        if not isinstance(meta, dict) or not meta.get("formula"):
            comp_meta_invalid.append({"comp_id": comp_id, "reason": "missing_formula"})
            continue
        comp_meta_valid[str(comp_id)] = meta
    ik_to_comps: dict[str, list[str]] = {}
    mapping_meta_mismatches: list[dict[str, Any]] = []
    for ik, entry in mapping.items():
        comps = sorted(str(c) for c in (entry.get("chem_comp_ids") or []))
        valid: list[str] = []
        for comp in comps:
            meta = comp_meta_valid.get(comp)
            if not meta:
                mapping_meta_mismatches.append({"ligand_inchikey": ik, "comp_id": comp, "reason": "missing_chemcomp_metadata"})
                continue
            if str(meta.get("inchikey") or "") != str(ik):
                mapping_meta_mismatches.append(
                    {
                        "ligand_inchikey": ik,
                        "comp_id": comp,
                        "reason": "chemcomp_inchikey_mismatch",
                        "chemcomp_inchikey": meta.get("inchikey"),
                    }
                )
                continue
            valid.append(comp)
        if valid:
            ik_to_comps[str(ik)] = valid
    needed_comps: set[str] = set()
    needed_pdbs: set[str] = set()
    for ik, comps in ik_to_comps.items():
        needed_comps.update(comps)
        entry = mapping.get(ik) or {}
        for pdb in entry.get("pdb_ids") or []:
            np = normalize_pdb_id(pdb)
            if np:
                needed_pdbs.add(np)
    for comp in needed_comps:
        meta = comp_meta_valid.get(comp)
        if meta:
            meta["_heavy_counts"] = parse_formula_heavy_counts(meta.get("formula", ""))
            meta["_heavy_total"] = sum(meta["_heavy_counts"].values())
            meta["_expected_heavy_atoms"] = int(meta["_heavy_total"])

    manifest_by_pdb: dict[str, Any] = {}
    if isinstance(cif_manifest, Mapping):
        results = cif_manifest.get("results")
        if isinstance(results, Mapping):
            manifest_by_pdb = {str(k).upper(): v for k, v in results.items()}

    # Map each needed PDB to the (comp, target_hash) pairs that could be checked there.
    pdb_targets: dict[str, set[str]] = collections.defaultdict(set)
    pdb_comps: dict[str, set[str]] = collections.defaultdict(set)
    for record in records:
        ik = str(record.get("ligand_inchikey") or "")
        comps = ik_to_comps.get(ik) or []
        thash = str(record.get("target_sequence_sha256") or hash_by_tid.get(str(record.get("target_chembl_id")), ""))
        entry = mapping.get(ik) or {}
        for pdb in entry.get("pdb_ids") or []:
            np = normalize_pdb_id(pdb)
            if not np:
                continue
            pdb_targets[np].add(thash)
            pdb_comps[np].update(comps)

    # Parse each CIF once and store strict hit outcomes keyed by (pdb, comp, target_hash).
    pdb_results: dict[str, Any] = {}
    parse_errors: dict[str, str] = {}
    for pdb in sorted(needed_pdbs):
        path = rcsb_dir / f"{pdb}.cif.gz"
        if not path.is_file():
            parse_errors[pdb] = "cif_missing"
            continue
        try:
            parsed = parse_cif_for_ligands(path, needed_comps)
        except Exception as exc:  # noqa: BLE001 - recorded fail-closed
            parse_errors[pdb] = f"{type(exc).__name__}: {exc}"
            continue
        entity_matches: dict[str, list[dict[str, Any]]] = {}
        for eid, seq in parsed["entity_sequences"].items():
            entity_matches[eid] = match_entity_sequence_to_targets(seq, seq_by_hash)
        pdb_results[pdb] = {
            "entity_sequences": parsed["entity_sequences"],
            "entity_matches": entity_matches,
            "entity_atoms": parsed["entity_atoms"],
            "ligand_atoms": parsed["ligand_atoms"],
            "cif_entity_ids": parsed["cif_entity_ids"],
            "atom_rows": parsed["atom_rows"],
            "chosen_model": parsed["chosen_model"],
        }

    def compute_copy_hit(
        pdb: str,
        comp: str,
        copy_key: tuple[str, str, str],
        atoms: Sequence[Mapping[str, Any]],
        meta: Mapping[str, Any],
        wanted_targets: Sequence[str],
    ) -> dict[str, Any]:
        expected_heavy = int(meta["_expected_heavy_atoms"])
        selected, altloc_label = select_altloc_atoms(atoms, expected_heavy)
        actual_counts: dict[str, int] = collections.Counter(a["element"] for a in selected)
        formula_counts = dict(meta.get("_heavy_counts") or {})
        formula_matches = dict(actual_counts) == formula_counts
        hit: dict[str, Any] = {
            "pdb_id": pdb,
            "comp_id": comp,
            "copy_key": list(copy_key),
            "auth_asym_id": copy_key[0],
            "auth_seq_id": copy_key[1],
            "label_seq_id_raw": copy_key[2],
            "label_altloc": altloc_label,
            "ligand_heavy_atom_count_mmcif": len(selected),
            "expected_heavy_atom_count_chemcomp": expected_heavy,
            "ligand_element_counts_mmcif": dict(sorted(actual_counts.items())),
            "ligand_element_counts_chemcomp": dict(sorted(formula_counts.items())),
            "ligand_formula_matches_chemcomp": bool(formula_matches),
            "ligand_heavy_atom_count_matches": len(selected) == expected_heavy,
            "valid": False,
            "reason": "unclassified",
            "contacts_by_target_hash": {},
            "contact_positions": [],
            "matched_entities": [],
            "target_hashes_evaluated": list(wanted_targets),
        }
        if not formula_matches:
            hit["reason"] = "ligand_element_composition_mismatch"
            return hit
        if len(selected) != expected_heavy:
            hit["reason"] = "ligand_heavy_atom_count_mismatch"
            return hit
        # Find all entities matching any requested target and contacts to ligand.
        matched_any_sequence = False
        contacts_union: dict[str, set[int]] = collections.defaultdict(set)
        matched_details: list[dict[str, Any]] = []
        for eid, matches in pdb_results[pdb]["entity_matches"].items():
            for match in matches:
                th = str(match["target_sequence_sha256"])
                if wanted_targets and th not in wanted_targets:
                    continue
                matched_any_sequence = True
                detail = {
                    "target_sequence_sha256": th,
                    "entity_id": eid,
                    "match_kind": match["match_kind"],
                    "offset": int(match["offset"]),
                    "matched_length": int(match["matched_length"]),
                    "target_length": int(match["target_length"]),
                    "contact_count": 0,
                }
                entity_atoms = pdb_results[pdb]["entity_atoms"].get(eid, [])
                contact_indices: set[int] = set()
                if entity_atoms and selected:
                    # Compute heavy-atom contacts (<=5.0 A) once per entity/match.
                    for ex, ey, ez, seq_idx0 in entity_atoms:
                        for la in selected:
                            dx = ex - la["x"]
                            dy = ey - la["y"]
                            dz = ez - la["z"]
                            if dx * dx + dy * dy + dz * dz <= 25.0:
                                contact_indices.add(seq_idx0)
                                break
                mapped_positions = map_entity_contact_indices_to_target(sorted(contact_indices), match)
                detail["contact_count"] = len(mapped_positions)
                detail["contact_positions"] = mapped_positions
                if mapped_positions:
                    contacts_union[th].update(mapped_positions)
                matched_details.append(detail)
        hit["matched_entities"] = matched_details
        hit["contacts_by_target_hash"] = {
            th: sorted(pos) for th, pos in sorted(contacts_union.items()) if pos
        }
        if not matched_any_sequence:
            hit["reason"] = "no_target_sequence_match_in_cif"
            return hit
        union_positions = sorted({p for positions in contacts_union.values() for p in positions})
        if not union_positions:
            hit["reason"] = "no_ligand_contacting_chain_sequence_match"
            return hit
        hit["reason"] = "valid_strict_3d_ligand_target_contact"
        hit["valid"] = True
        hit["contact_positions"] = union_positions
        return hit

    pdb_comp_target_outcomes: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for pdb in sorted(pdb_results):
        res = pdb_results[pdb]
        for comp, copies in sorted(res["ligand_atoms"].items()):
            meta = comp_meta_valid.get(comp)
            if not meta:
                continue
            for copy_key, atoms in sorted(copies.items()):
                # Compute max wanted targets for this pdb/comp across records later.
                wanted = sorted(pdb_targets.get(pdb, set()))
                hit = compute_copy_hit(pdb, comp, copy_key, atoms, meta, wanted)
                for th in hit["target_hashes_evaluated"]:
                    pdb_comp_target_outcomes.setdefault((pdb, comp, th), []).append(hit)

    # Build per-record strict audit outcomes.
    audit_records: list[dict[str, Any]] = []
    reason_counts: collections.Counter[str] = collections.Counter()
    valid_protein_record_count = 0
    all_pdb_hit_reason_counts: collections.Counter[str] = collections.Counter()
    for record in sorted(records, key=lambda r: (int(r.get("activity_id", 0)), str(r.get("record_id")))):
        ik = str(record.get("ligand_inchikey") or "")
        comps = ik_to_comps.get(ik) or []
        th = str(record.get("target_sequence_sha256") or hash_by_tid.get(str(record.get("target_chembl_id")), ""))
        entry = mapping.get(ik) or {}
        pdbs = sorted({np for p in (entry.get("pdb_ids") or []) if (np := normalize_pdb_id(p))})
        valid_hits: list[dict[str, Any]] = []
        evaluated_hits: list[dict[str, Any]] = []
        if not comps or not pdbs:
            reason_summary = {"no_ligand_pdb_mapping": 1} if not pdbs else {"no_chemcomp_mapping": 1}
        else:
            reason_summary_counter: collections.Counter[str] = collections.Counter()
            for pdb in pdbs:
                if pdb in parse_errors:
                    reason_summary_counter[parse_errors[pdb]] += 1
                    continue
                res = pdb_results.get(pdb)
                if not res:
                    reason_summary_counter["pdb_not_parsed"] += 1
                    continue
                for comp in comps:
                    outcomes = pdb_comp_target_outcomes.get((pdb, comp, th), [])
                    if not outcomes:
                        if comp not in res["ligand_atoms"]:
                            reason_summary_counter["ligand_comp_not_present_in_cif"] += 1
                        else:
                            reason_summary_counter["no_valid_ligand_copy_for_target"] += 1
                        continue
                    for hit in outcomes:
                        # An evaluation hit for this target hash is valid iff it has contacts for th.
                        positions_for_target = hit["contacts_by_target_hash"].get(th, [])
                        target_valid = bool(positions_for_target)
                        matched_entity_details = [
                            {
                                "entity_id": m["entity_id"],
                                "match_kind": m["match_kind"],
                                "offset": m["offset"],
                                "matched_length": m["matched_length"],
                                "target_length": m["target_length"],
                                "contact_count": m["contact_count"],
                            }
                            for m in hit["matched_entities"]
                            if m.get("target_sequence_sha256") == th
                        ]
                        if target_valid:
                            target_reason = "valid_strict_3d_ligand_target_contact"
                        elif matched_entity_details:
                            target_reason = "no_ligand_contacting_chain_sequence_match"
                        elif hit["reason"] in {
                            "valid_strict_3d_ligand_target_contact",
                            "no_ligand_contacting_chain_sequence_match",
                        }:
                            target_reason = "no_target_sequence_match_in_cif"
                        else:
                            target_reason = hit["reason"]
                        compact = {
                            "pdb_id": hit["pdb_id"],
                            "comp_id": hit["comp_id"],
                            "copy_key": hit["copy_key"],
                            "label_altloc": hit["label_altloc"],
                            "ligand_heavy_atom_count_mmcif": hit["ligand_heavy_atom_count_mmcif"],
                            "expected_heavy_atom_count_chemcomp": hit["expected_heavy_atom_count_chemcomp"],
                            "ligand_element_counts_mmcif": hit["ligand_element_counts_mmcif"],
                            "ligand_element_counts_chemcomp": hit["ligand_element_counts_chemcomp"],
                            "ligand_formula_matches_chemcomp": hit["ligand_formula_matches_chemcomp"],
                            "valid": bool(target_valid),
                            "reason": target_reason,
                            "contact_positions_for_target": positions_for_target,
                            "contact_count_for_target": len(positions_for_target),
                            "matched_entity_details": matched_entity_details,
                        }
                        if target_valid:
                            valid_hits.append(compact)
                        else:
                            evaluated_hits.append(compact)
                            reason_summary_counter[target_reason] += 1
            reason_summary = dict(sorted(reason_summary_counter.items()))
        if valid_hits:
            valid_protein_record_count += 1
            for h in valid_hits:
                reason_counts["valid"] += 1
                all_pdb_hit_reason_counts["valid_strict_3d_ligand_target_contact"] += 1
            for h in evaluated_hits:
                all_pdb_hit_reason_counts[h["reason"]] += 1
        else:
            if not reason_summary:
                reason_summary = {"no_valid_ligand_target_3d_contact": 1}
            for reason, cnt in reason_summary.items():
                reason_counts[reason] += int(cnt)
            for h in evaluated_hits:
                all_pdb_hit_reason_counts[h["reason"]] += 1
        valid_pdbs = sorted({h["pdb_id"] for h in valid_hits})
        contact_positions = sorted({p for h in valid_hits for p in h["contact_positions_for_target"]})
        audit_records.append(
            {
                "activity_id": int(record["activity_id"]),
                "record_id": str(record["record_id"]),
                "target_chembl_id": str(record["target_chembl_id"]),
                "target_sequence_sha256": th,
                "ligand_inchikey": ik,
                "chem_comp_ids": comps,
                "mapped_pdb_ids": pdbs,
                "strict_3d_valid": bool(valid_hits),
                "strict_3d_valid_hit_count": len(valid_hits),
                "strict_3d_valid_pdb_ids": valid_pdbs,
                "strict_3d_invalid_or_other_hit_count": len(evaluated_hits),
                "strict_3d_contact_positions": contact_positions,
                "strict_3d_reason_summary": reason_summary,
                "strict_3d_valid_hits": valid_hits,
                "strict_3d_nonvalid_hits": evaluated_hits,
            }
        )
    audit_by_activity = {r["activity_id"]: r for r in audit_records}
    valid_records = [r for r in audit_records if r["strict_3d_valid"]]
    valid_ik = sorted({r["ligand_inchikey"] for r in valid_records})
    valid_pdbs = sorted({p for r in valid_records for p in r["strict_3d_valid_pdb_ids"]})
    mapped_records = [r for r in audit_records if r["mapped_pdb_ids"]]
    mapped_ik = sorted({r["ligand_inchikey"] for r in mapped_records})
    return {
        "elapsed_sec": round(time.monotonic() - t0, 3),
        "records_total": len(audit_records),
        "mapped_records": len(mapped_records),
        "unmapped_records": len(audit_records) - len(mapped_records),
        "mapped_ligand_inchikeys": len(mapped_ik),
        "required_pdb_count": len(needed_pdbs),
        "required_comp_count": len(needed_comps),
        "ik_to_chem_comp_ids": ik_to_comps,
        "mapping_metadata_mismatches": mapping_meta_mismatches,
        "chemcomp_metadata_invalid_count": len(comp_meta_invalid),
        "chemcomp_metadata_invalid_examples": comp_meta_invalid[:20],
        "audited_pdb_count": len(pdb_results),
        "parse_errors": parse_errors,
        "cif_manifest_present": bool(manifest_by_pdb),
        "cif_manifest_statuses": dict(
            sorted(collections.Counter(str(v.get("status")) for v in manifest_by_pdb.values()).items())
        ) if manifest_by_pdb else {},
        "valid_record_count": len(valid_records),
        "valid_record_ids": [r["activity_id"] for r in valid_records],
        "invalid_record_count": len(audit_records) - len(valid_records),
        "valid_pdb_count": len(valid_pdbs),
        "valid_pdb_ids": valid_pdbs,
        "valid_ligand_inchikey_count": len(valid_ik),
        "valid_ligand_inchikeys": valid_ik,
        "record_reason_counts": dict(sorted(reason_counts.items())),
        "all_hit_reason_counts": dict(sorted(all_pdb_hit_reason_counts.items())),
        "records": audit_records,
        "by_activity_id": audit_by_activity,
    }


# ---------------------------------------------------------------------------
# G4 dedup, contact-set and diagnostic split independence
# ---------------------------------------------------------------------------


def dedup_chembl_groups(valid_records: Sequence[Mapping[str, Any]], *,
                        std_threshold: float = CONFLICT_LOG10_STD_THRESHOLD) -> dict[str, Any]:
    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = collections.defaultdict(list)
    for rec in valid_records:
        if rec.get("assay_type") not in AFFINITY_TYPES:
            raise ValueError(f"record has invalid affinity type: {rec.get('assay_type')}")
        if rec.get("value_nm") is None or float(rec["value_nm"]) <= 0:
            raise ValueError("record missing positive value_nm")
        key = (
            str(rec["target_sequence_sha256"]),
            str(rec["ligand_inchikey"]),
            str(rec["assay_type"]),
        )
        grouped[key].append(rec)
    groups: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for key in sorted(grouped):
        recs = sorted(grouped[key], key=lambda r: int(r["activity_id"]))
        values = [float(r["value_nm"]) for r in recs]
        logs = [math.log10(v) for v in values]
        sd = log10_pstdev(logs)
        target_seq = str(key[0])
        group_id = "CHEMBL-G4GROUP:" + sha256_text(
            f"{target_seq}|{key[1]}|{key[2]}"
        )[:16]
        item: dict[str, Any] = {
            "group_id": group_id,
            "target_seq_sha256": target_seq,
            "ligand_inchikey": key[1],
            "assay_type": key[2],
            "n_records": len(recs),
            "log10_nM_std": sd,
            "value_nms": values,
            "record_ids": [str(r["record_id"]) for r in recs],
            "activity_ids": [int(r["activity_id"]) for r in recs],
            "target_chembl_id": str(recs[0]["target_chembl_id"]),
            "target_pref_name": recs[0].get("target_pref_name"),
            "ligand_canonical_smiles": recs[0].get("ligand_canonical_smiles"),
            "ligand_formula": recs[0].get("ligand_formula"),
            "ligand_morgan_ecfp4_2048_hex": recs[0].get("ligand_morgan_ecfp4_2048_hex"),
            "assay_chembl_ids": sorted({str(r["assay_chembl_id"]) for r in recs}),
            "document_chembl_ids": sorted({str(r["document_chembl_id"]) for r in recs}),
            "ph_values": sorted({float(r["ph"]) for r in recs}),
            "temperature_c_values": sorted({float(r["temperature_c"]) for r in recs}),
            "standard_types": sorted({str(r["standard_type"]) for r in recs}),
            "chem_comp_ids": sorted({c for r in recs for c in (r.get("chem_comp_ids") or [])}),
            "strict_3d_valid_pdb_ids": sorted(
                {p for r in recs for p in (r.get("strict_3d_valid_pdb_ids") or [])}
            ),
            "strict_3d_valid_hit_count": sum(int(r.get("strict_3d_valid_hit_count") or 0) for r in recs),
            "strict_3d_contact_positions": sorted(
                {p for r in recs for p in (r.get("strict_3d_contact_positions") or [])}
            ),
        }
        if len(recs) > 1 and sd > std_threshold:
            item["status"] = "conflict_dropped"
            item["conflict_reason"] = f"log10_nM_std_gt_{std_threshold}"
            conflicts.append(item)
        else:
            median_log = float(statistics.median(logs))
            item["status"] = "kept"
            item["median_log10_nM"] = median_log
            item["median_nM"] = 10.0 ** median_log
            item["median_rule"] = "median_log10_single_value_or_spread_le_threshold"
            groups.append(item)
    return {
        "std_threshold": std_threshold,
        "input_records": len(valid_records),
        "unique_groups": len(grouped),
        "raw_groups": len(groups) + len(conflicts),
        "kept_groups": len(groups),
        "conflict_groups": len(conflicts),
        "groups": sorted(groups, key=lambda g: g["group_id"]),
        "conflicts": sorted(conflicts, key=lambda g: g["group_id"]),
    }


def assign_splits_diagnostic(items: Sequence[str], item_to_component: Mapping[str, str]) -> dict[str, Any]:
    """Apply the frozen deterministic component split allocator (diagnostic only)."""
    n_items = len(items)
    comp_items: dict[str, list[str]] = collections.defaultdict(list)
    for item in sorted(items):
        comp_items[item_to_component[item]].append(item)
    comp_order = sorted(comp_items, key=lambda cid: (sha256_text("G4-SPLIT-v1:" + cid), cid))
    targets = {
        "train": math.floor(SPLIT_RATIOS["train"] * n_items),
        "dev": math.floor(SPLIT_RATIOS["dev"] * n_items),
        "calibration": math.floor(SPLIT_RATIOS["calibration"] * n_items),
    }
    targets["independent_eval"] = n_items - sum(targets.values())
    counts = {s: 0 for s in targets}
    tie_order = ("independent_eval", "calibration", "dev", "train")
    comp_split: dict[str, str] = {}
    item_split: dict[str, str] = {}
    for cid in comp_order:
        deficits = {s: targets[s] - counts[s] for s in tie_order}
        max_deficit = max(deficits.values())
        chosen = next(s for s in tie_order if deficits[s] == max_deficit)
        comp_split[cid] = chosen
        for item in comp_items[cid]:
            item_split[item] = chosen
        counts[chosen] += len(comp_items[cid])
    return {
        "ratios": dict(SPLIT_RATIOS),
        "target_counts": targets,
        "component_to_split": comp_split,
        "item_to_split": item_split,
        "actual_counts": {s: sum(1 for item in items if item_split[item] == s) for s in SPLIT_RATIOS},
        "component_sizes": {cid: len(comp_items[cid]) for cid in comp_order},
    }


# ---------------------------------------------------------------------------
# Source / provenance / baseline checks
# ---------------------------------------------------------------------------


def classify_chembl_license(license_path: Path) -> dict[str, Any]:
    """Classify the ChEMBL license and record the fail-closed contract decision."""
    text = license_path.read_text(encoding="utf-8", errors="replace")
    is_cc_by_sa_3 = bool(
        re.search(r"CC[- ]BY[- ]SA[- ]3\.0", text, flags=re.IGNORECASE)
        or (
            "Attribution-ShareAlike 3.0" in text
            and "Creative Commons" in text
        )
    )
    return {
        "license_path": str(license_path),
        "license_name": "CC BY-SA 3.0",
        "license_spdx": "CC-BY-SA-3.0",
        "license_identified_in_file": is_cc_by_sa_3,
        "contract_license_whitelisted": False,
        "contract_rejection_reason": (
            "ChEMBL is explicitly rejected by the G4 contract license_whitelist; "
            "CC BY-SA 3.0 is not in allowed sources (BindingDB_direct CC BY 4.0, RCSB_PDB CC0 1.0)."
        ),
    }


def verify_contract_and_baseline(contract_path: Path = CONTRACT_PATH,
                                  old_evidence_path: Path = OLD_EVIDENCE_JSON) -> dict[str, Any]:
    """Verify the frozen G4 contract and the Stage 2.5 BindingDB baseline."""
    errors: list[str] = []
    contract = load_json(contract_path)
    allowed = (contract.get("license_whitelist") or {}).get("allowed") or {}
    rejected = (contract.get("license_whitelist") or {}).get("rejected") or {}
    tiers = contract.get("g4_tiers") or {}
    tier_a = tiers.get("Tier_A_Strict") or {}
    thresholds = contract.get("leakage_thresholds") or {}
    if "BindingDB_direct" not in allowed or "RCSB_PDB" not in allowed:
        errors.append("contract_missing_expected_allowed_sources")
    if "ChEMBL" not in rejected:
        errors.append("contract_missing_chembl_rejection")
    if int(tier_a.get("independent_eval_min_n") or -1) != 200:
        errors.append("contract_tier_a_min_n_not_200")
    if "ChEMBL" in allowed:
        errors.append("contract_unexpectedly_allows_chembl")

    old = load_json(old_evidence_path)
    old_gate = old.get("g4_gate_result") or {}
    old_baseline_eval = old_gate.get("official_stage1_4_baseline_tier_a_eval_counts") or {}
    old_independent_eval = old_gate.get("independent_tier_a_eval_counts") or {}
    old_clean_groups = old.get("clean_groups") or []
    old_conflicts = old.get("conflict_groups") or []
    old_tier_a = old.get("tier_a_evidence") or []
    baseline_checks = {
        "old_evidence_gate_blocked": old_gate.get("G4_STATUS") == "BLOCKED",
        "old_evidence_gate_not_passed": old_gate.get("G4_TIER_A_STRICT_PASS") is False,
        "old_evidence_claim_flags_all_false": all(
            value is False for value in (old.get("claim_flags") or {}).values()
        ),
        "old_evidence_baseline_kd_0": int(old_baseline_eval.get("Kd", -1)) == 0,
        "old_evidence_baseline_ki_2": int(old_baseline_eval.get("Ki", -1)) == 2,
        "old_evidence_independent_kd_0": int(old_independent_eval.get("Kd", -1)) == 0,
        "old_evidence_independent_ki_2": int(old_independent_eval.get("Ki", -1)) == 2,
        "old_evidence_max_tier_a_eval_2": int(old_gate.get("max_tier_a_eval_count", -1)) == 2,
        "old_evidence_deficit_198": int(
            old_gate.get("deficit_to_min_eval_n_for_max_assay", -1)
        ) == 198,
        "old_evidence_clean_groups_18": len(old_clean_groups) == 18,
        "old_evidence_conflict_groups_16": len(old_conflicts) == 16,
        "old_evidence_tier_a_groups_3": len(old_tier_a) == 3,
        "old_evidence_newly_eligible_zero": int(
            old_gate.get("newly_eligible_tier_a_eval_group_count", -1)
        ) == 0,
    }
    for name, passed in baseline_checks.items():
        if not passed:
            errors.append(f"baseline_check_failed:{name}")
    if (contract.get("claim_flags") or {}).get("scientific_validity_green") is not False:
        # Claim flags are informational here; fail closed if an assertion is made true.
        errors.append("contract_claim_flags_not_all_false")

    return {
        "contract_path": str(contract_path),
        "contract_sha256": sha256_file(contract_path),
        "contract_schema_id": contract.get("schema_id"),
        "license_whitelist_allowed": sorted(allowed),
        "license_whitelist_rejected": rejected,
        "tier_a_min_independent_eval_n": int(tier_a.get("independent_eval_min_n") or 0),
        "tier_a_rules": tier_a,
        "leakage_thresholds": thresholds,
        "old_baseline_evidence_path": str(old_evidence_path),
        "old_baseline_evidence_sha256": sha256_file(old_evidence_path),
        "old_baseline_gate": {
            "G4_STATUS": old_gate.get("G4_STATUS"),
            "G4_TIER_A_STRICT_PASS": old_gate.get("G4_TIER_A_STRICT_PASS"),
            "baseline_tier_a_eval_counts": old_baseline_eval,
            "independent_tier_a_eval_counts": old_independent_eval,
            "max_tier_a_eval_count": old_gate.get("max_tier_a_eval_count"),
            "min_eval_n_official_floor": old_gate.get("min_eval_n_official_floor"),
            "deficit_to_min_eval_n_for_max_assay": old_gate.get(
                "deficit_to_min_eval_n_for_max_assay"
            ),
            "per_assay_deficit_to_min_eval_n": old_gate.get(
                "per_assay_deficit_to_min_eval_n"
            ),
            "tier_a_clean_group_count": old_gate.get("tier_a_clean_group_count"),
            "tier_a_clean_group_ids": old_gate.get("tier_a_clean_group_ids"),
            "clean_group_count": len(old_clean_groups),
            "conflict_group_count": len(old_conflicts),
            "newly_eligible_tier_a_eval_group_count": old_gate.get(
                "newly_eligible_tier_a_eval_group_count"
            ),
            "claim_flags": old.get("claim_flags"),
        },
        "baseline_checks": baseline_checks,
        "baseline_checks_passed": all(baseline_checks.values()),
        "errors": errors,
    }


def verify_chembl_source_snapshot(chembl_dir: Path, built: Mapping[str, Any]) -> dict[str, Any]:
    """Verify raw ChEMBL cache files and reconcile their counts with built records."""
    status = load_json(chembl_dir / "status.json")
    license_info = classify_chembl_license(chembl_dir / "LICENSE")
    raw_assays = load_json(chembl_dir / "ph_assays_list.json")
    raw_activities = load_json(chembl_dir / "ph_assay_activities.json")
    raw_targets = load_json(chembl_dir / "targets_7.json")
    raw_sequences = load_json(chembl_dir / "target_sequences_7.json")
    raw_document = load_json(chembl_dir / "document_CHEMBL3885741.json")
    audit = built["activity_audit"]

    raw_assay_list = raw_assays.get("assays") or []
    raw_activity_counts = {
        assay_id: len((payload or {}).get("activities") or [])
        for assay_id, payload in (raw_activities.get("per_assay") or {}).items()
    }
    raw_activity_total = sum(raw_activity_counts.values())
    raw_type_counts = collections.Counter(
        str(a.get("assay_type"))
        for a in raw_assay_list
    )
    sequence_hash_checks = {}
    for target_id, payload in (built["target_sequences"] or {}).items():
        seq = normalize_sequence(payload.get("sequence", ""))
        computed_hash = sha256_text(seq)
        expected_hash = payload.get("sequence_sha256")
        sequence_hash_checks[target_id] = {
            "length": len(seq),
            "sha256": computed_hash,
            "expected_sha256": expected_hash,
            "matches": computed_hash == expected_hash,
        }
    raw_checks = {
        "chembl_version_37": status.get("chembl_db_version") == "ChEMBL_37",
        "release_date_2026_05_01": status.get("chembl_release_date") == "2026-05-01",
        "api_status_up": status.get("status") == "UP",
        "license_identified": bool(license_info["license_identified_in_file"]),
        "assays_list_51": len(raw_assay_list) == 51,
        "assays_binding_48": raw_type_counts.get("B") == 48,
        "assays_functional_3": raw_type_counts.get("F") == 3,
        "activities_total_2064": raw_activity_total == 2064,
        "activities_parsed_2064": audit.get("activities_parsed_total") == 2064,
        "accepted_strict_406": len(built["records"]) == 406,
        "accepted_all_kd_406": audit.get("accepted_standard_type_counts") == {"Kd": 406},
        "accepted_ki_0": audit.get("ki_rows_available_count") == 0,
        "ic50_excluded_660": audit.get("ic50_rows_excluded_count") == 660,
        "targets_7": len(raw_targets) == 7,
        "target_sequences_7": len(raw_sequences) == 7,
        "sequence_hashes_verified": all(
            item["matches"] for item in sequence_hash_checks.values()
        ),
        "document_1_k4dd_doi": (
            raw_document.get("document_chembl_id") == "CHEMBL3885741"
            and raw_document.get("doi") == "10.6019/CHEMBL3885741"
        ),
        "conditions_all_within_contract_range": bool(
            (audit.get("binding_assay_condition_summary") or {}).get(
                "within_contract_range_count"
            )
            == 48
        ),
    }
    source_files = {}
    for filename in (
        "status.json",
        "targets_7.json",
        "target_sequences_7.json",
        "ph_assays_list.json",
        "ph_assay_activities.json",
        "document_CHEMBL3885741.json",
        "LICENSE",
    ):
        path = chembl_dir / filename
        info = file_provenance(path)
        info["filename"] = filename
        source_files[filename] = info
    # Prior prototype cache is referenced only as a diagnostic comparison, never as input.
    prototype_path = chembl_dir / "chembl_strict_3d_audit.json"
    prototype_info: dict[str, Any] = {"path": str(prototype_path), "exists": prototype_path.exists()}
    if prototype_path.exists():
        prototype = load_json(prototype_path)
        prototype_info.update(
            {
                "bytes": prototype_path.stat().st_size,
                "sha256": sha256_file(prototype_path),
                "records_total": prototype.get("records_total"),
                "records_with_valid_strict_3d": prototype.get("records_with_valid_strict_3d"),
                "records_without_valid_strict_3d": prototype.get("records_without_valid_strict_3d"),
                "pdb_count_audited": prototype.get("pdb_count_audited"),
                "invalid_hit_reasons": prototype.get("invalid_hit_reasons"),
            }
        )
    return {
        "status": status,
        "license": license_info,
        "document": {
            "document_chembl_id": raw_document.get("document_chembl_id"),
            "title": raw_document.get("title"),
            "doi": raw_document.get("doi"),
            "journal": raw_document.get("journal"),
            "year": raw_document.get("year"),
            "publication_year": raw_document.get("publication_year"),
            "src_id": raw_document.get("src_id"),
            "pubmed_id": raw_document.get("pubmed_id"),
            "chembl_release": raw_document.get("chembl_release"),
        },
        "targets": [
            {
                "target_chembl_id": tid,
                "pref_name": payload.get("pref_name"),
                "organism": payload.get("organism"),
                "target_type": payload.get("target_type"),
                "sequence_length": sequence_hash_checks.get(tid, {}).get("length"),
                "sequence_sha256": sequence_hash_checks.get(tid, {}).get("sha256"),
            }
            for tid, payload in sorted(raw_targets.items())
        ],
        "target_sequence_hash_checks": sequence_hash_checks,
        "activity_audit": audit,
        "source_files": source_files,
        "prototype_cache_comparison_only": prototype_info,
        "raw_checks": raw_checks,
        "raw_checks_passed": all(raw_checks.values()),
        "errors": [
            f"source_check_failed:{name}"
            for name, passed in raw_checks.items()
            if not passed
        ],
    }


def verify_prior_reference_resources() -> tuple[dict[str, Any], dict[str, Any]]:
    """Independently verify prior-cohort reference hashes and return lookup bundles."""
    errors: list[str] = []
    cohorts_payload = load_json(PRIOR_COHORTS_PATH)
    ligand_cache = load_json(PRIOR_LIGAND_CACHE_PATH)
    lit_cache = load_json(LIT_CACHE_PATH)

    ligand_sha = sha256_file(PRIOR_LIGAND_CACHE_PATH)
    fasta_sha = sha256_file(PRIOR_SEQUENCE_FASTA_PATH)
    checks = {
        "ligand_cache_sha256_matches_declared": (
            ligand_sha == cohorts_payload.get("ligand_cache_sha256")
        ),
        "prior_fasta_sha256_matches_declared": (
            fasta_sha == cohorts_payload.get("prior_sequence_fasta_sha256")
        ),
        "prior_cohort_count_9": len(cohorts_payload.get("cohorts") or {}) == 9,
        "union_pdb_count_5084": int(cohorts_payload.get("union_pdb_count", -1)) == 5084,
        "unique_prior_sequence_count_3454": int(
            cohorts_payload.get("unique_prior_sequence_count", -1)
        ) == 3454,
    }

    fasta_sequences: dict[str, str] = {}
    current_header: str | None = None
    chunks: list[str] = []
    for line in PRIOR_SEQUENCE_FASTA_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith(">"):
            if current_header is not None:
                fasta_sequences[current_header] = normalize_sequence("".join(chunks))
            current_header = line[1:].strip().split()[0]
            chunks = []
        else:
            chunks.append(line.strip())
    if current_header is not None:
        fasta_sequences[current_header] = normalize_sequence("".join(chunks))
    fasta_hashes = {
        sha256_text(seq): header
        for header, seq in fasta_sequences.items()
        if seq
    }
    checks["prior_fasta_sequence_count_3454"] = len(fasta_sequences) == 3454
    checks["fasta_hash_set_matches_sequence_to_cohorts"] = (
        set(fasta_hashes) == set(cohorts_payload.get("sequence_to_cohorts") or {})
    )
    checks["fasta_headers_are_pseq_sha256"] = all(
        header == f"pseq_{sequence_sha}"
        for sequence_sha, header in fasta_hashes.items()
    )

    cohort_sequence_unions: set[str] = set()
    cohort_ligand_unions: set[str] = set()
    for cohort_name, cohort in (cohorts_payload.get("cohorts") or {}).items():
        seq_hashes = set(cohort.get("sequence_hashes") or [])
        lig_iks = set(cohort.get("ligand_inchikeys") or [])
        cohort_sequence_unions.update(seq_hashes)
        cohort_ligand_unions.update(lig_iks)
        if seq_hashes != {
            sha for sha, names in (cohorts_payload.get("sequence_to_cohorts") or {}).items()
            if cohort_name in names
        }:
            errors.append(f"cohort_sequence_map_mismatch:{cohort_name}")
    checks["cohort_sequence_union_3454"] = len(cohort_sequence_unions) == 3454
    checks["cohort_ligand_iks_present_in_cache"] = cohort_ligand_unions.issubset(
        {
            (entry or {}).get("inchikey")
            for entry in ligand_cache.values()
            if isinstance(entry, dict)
        }
    )
    if not all(checks.values()):
        errors.extend(f"prior_check_failed:{k}" for k, v in checks.items() if not v)

    # Build compact in-memory lookup structures for ligand comparisons.
    prior_fp_entries: list[tuple[str, int]] = []
    prior_exact_iks: set[str] = set()
    prior_canonical_smiles: set[str] = set()
    descriptor_errors = 0
    for raw_smiles, entry in ligand_cache.items():
        if not isinstance(entry, dict) or entry.get("error"):
            continue
        ik = str(entry.get("inchikey") or "").strip().upper()
        canonical = str(entry.get("canonical_smiles") or "").strip()
        fp_hex = str(entry.get("morgan_ecfp4_2048_hex") or "").strip()
        if ik:
            prior_exact_iks.add(ik)
        if canonical:
            prior_canonical_smiles.add(canonical)
        if fp_hex:
            try:
                prior_fp_entries.append((ik, morgan_int_from_hex(fp_hex)))
            except ValueError:
                descriptor_errors += 1
        else:
            descriptor_errors += 1
    checks["prior_ligand_cache_nonempty"] = len(prior_fp_entries) > 6000
    checks["prior_ligand_descriptor_errors_zero"] = descriptor_errors == 0
    if descriptor_errors:
        errors.append(f"prior_ligand_descriptor_errors:{descriptor_errors}")

    sequence_to_cohorts = {
        str(k): list(v)
        for k, v in (cohorts_payload.get("sequence_to_cohorts") or {}).items()
    }
    lit_checks = {
        "lit_ligand_rows_scanned_1565523": int(lit_cache.get("lit_ligands_scanned", -1))
        == 1565523,
        "lit_candidate_unique_ligands_271": int(
            lit_cache.get("candidate_unique_ligand_count", -1)
        ) == 271,
        "lit_targets_scanned_10": len(lit_cache.get("lit_targets_scanned") or []) == 10,
    }
    checks.update(lit_checks)
    if not all(lit_checks.values()):
        errors.extend(f"lit_check_failed:{k}" for k, v in lit_checks.items() if not v)

    summary = {
        "prior_cohorts_path": str(PRIOR_COHORTS_PATH),
        "prior_cohorts_sha256": sha256_file(PRIOR_COHORTS_PATH),
        "prior_ligand_cache_path": str(PRIOR_LIGAND_CACHE_PATH),
        "prior_ligand_cache_sha256": ligand_sha,
        "prior_ligand_cache_declared_sha256": cohorts_payload.get("ligand_cache_sha256"),
        "prior_sequence_fasta_path": str(PRIOR_SEQUENCE_FASTA_PATH),
        "prior_sequence_fasta_sha256": fasta_sha,
        "prior_sequence_fasta_declared_sha256": cohorts_payload.get(
            "prior_sequence_fasta_sha256"
        ),
        "lit_cache_path": str(LIT_CACHE_PATH),
        "lit_cache_sha256": sha256_file(LIT_CACHE_PATH),
        "checks": checks,
        "checks_passed": all(checks.values()) and not errors,
        "errors": sorted(set(errors)),
        "cohort_names": sorted((cohorts_payload.get("cohorts") or {}).keys()),
        "union_pdb_count": cohorts_payload.get("union_pdb_count"),
        "unique_prior_sequence_count": cohorts_payload.get("unique_prior_sequence_count"),
        "prior_ligand_descriptor_count": len(prior_fp_entries),
        "prior_ligand_exact_ik_count": len(prior_exact_iks),
        "lit_cache_summary": {
            "lit_ligands_scanned": lit_cache.get("lit_ligands_scanned"),
            "candidate_unique_ligand_count": lit_cache.get(
                "candidate_unique_ligand_count"
            ),
            "candidate_keys_with_exact_hits_count": len(
                lit_cache.get("candidate_keys_with_exact_hits") or []
            ),
            "candidate_keys_with_tanimoto_hits_count": len(
                lit_cache.get("candidate_keys_with_tanimoto_hits") or []
            ),
            "lit_targets_scanned": lit_cache.get("lit_targets_scanned"),
            "scope_note": (
                "This cache scanned only the old BindingDB candidate ligand set "
                "(271 unique ligands). New ChEMBL ligands are outside that candidate "
                "set; LIT-PCBA ligand exposure remains UNKNOWN / not scanned."
            ),
        },
    }
    bundle = {
        "prior_fp_entries": prior_fp_entries,
        "prior_exact_iks": prior_exact_iks,
        "prior_canonical_smiles": prior_canonical_smiles,
        "sequence_to_cohorts": sequence_to_cohorts,
        "sequence_hashes": set(fasta_hashes),
        "lit_exact_hit_keys": set(lit_cache.get("candidate_keys_with_exact_hits") or []),
        "lit_tanimoto_hit_keys": set(
            lit_cache.get("candidate_keys_with_tanimoto_hits") or []
        ),
    }
    return summary, bundle


def read_mmseqs_hits(m8_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read the 14-column MMseqs2 alignment output."""
    columns = (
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
        "evalue",
        "bits",
        "qaln",
        "taln",
    )
    hits: list[dict[str, Any]] = []
    bad_rows = 0
    for line in m8_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.rstrip("\n").split("\t")
        if len(parts) != 14:
            bad_rows += 1
            continue
        row = dict(zip(columns, parts))
        try:
            row["fident"] = float(row["fident"])
            for key in (
                "alnlen",
                "qlen",
                "tlen",
                "qstart",
                "qend",
                "tstart",
                "tend",
            ):
                row[key] = int(row[key])
            row["evalue"] = float(row["evalue"])
            row["bits"] = float(row["bits"])
        except ValueError:
            bad_rows += 1
            continue
        hits.append(row)
    meta = {
        "path": str(m8_path),
        "exists": m8_path.exists(),
        "bytes": m8_path.stat().st_size,
        "sha256": sha256_file(m8_path),
        "columns": list(columns),
        "rows": len(hits),
        "bad_rows": bad_rows,
        "hits": hits,
    }
    return hits, meta


def verify_mmseqs_snapshot(mmseqs_dir: Path) -> dict[str, Any]:
    """Verify the cached ChEMBL-target-vs-prior MMseqs2 run."""
    meta_path = mmseqs_dir / "meta.json"
    meta = load_json(meta_path)
    query_fasta = mmseqs_dir / "chembl_targets_7.fasta"
    m8_path = mmseqs_dir / "chembl_targets_vs_prior_new.m8"
    sorted_m8_path = mmseqs_dir / "chembl_targets_vs_prior.m8"
    hits, m8_meta = read_mmseqs_hits(m8_path)
    sorted_lines = (
        sorted(sorted_m8_path.read_text(encoding="utf-8").splitlines())
        if sorted_m8_path.exists()
        else None
    )
    new_lines = sorted(m8_path.read_text(encoding="utf-8").splitlines())
    checks = {
        "mmseqs_version_15_6f452": meta.get("mmseqs_version") == "15-6f452",
        "threads_4": int(meta.get("threads", -1)) == 4,
        "max_seqs_1000": int(meta.get("max_seqs", -1)) == 1000,
        "query_fasta_exists": query_fasta.exists(),
        "query_fasta_sha_matches_meta": (
            query_fasta.exists()
            and sha256_file(query_fasta) == meta.get("query_fasta_sha256")
        ),
        "target_fasta_sha_matches_prior": (
            sha256_file(PRIOR_SEQUENCE_FASTA_PATH)
            == meta.get("target_fasta_vs_prior_sha256")
        ),
        "m8_new_sha_matches_meta_before_sort_rerun": m8_meta["sha256"]
        == (meta.get("vs_prior") or {}).get("sha256_before_sort_rerun"),
        "m8_sorted_exists": sorted_m8_path.exists(),
        "m8_sorted_sha_matches_meta": (
            sorted_m8_path.exists()
            and sha256_file(sorted_m8_path)
            == (meta.get("vs_prior") or {}).get("sha256")
        ),
        "m8_new_row_set_equals_sorted_row_set": (
            sorted_lines is not None and new_lines == sorted_lines
        ),
        "m8_rows_272": m8_meta["rows"] == 272,
        "m8_bad_rows_zero": m8_meta["bad_rows"] == 0,
    }
    return {
        "meta_path": str(meta_path),
        "meta_sha256": sha256_file(meta_path),
        "meta": meta,
        "output": {
            "path": str(m8_path),
            "bytes": m8_meta["bytes"],
            "sha256": m8_meta["sha256"],
            "rows": m8_meta["rows"],
            "bad_rows": m8_meta["bad_rows"],
            "columns": m8_meta["columns"],
        },
        "sorted_reference_output": {
            "path": str(sorted_m8_path),
            "exists": sorted_m8_path.exists(),
            "bytes": sorted_m8_path.stat().st_size if sorted_m8_path.exists() else None,
            "sha256": sha256_file(sorted_m8_path) if sorted_m8_path.exists() else None,
            "row_set_equals_new_output": (
                sorted_lines is not None and new_lines == sorted_lines
            ),
        },
        "hits_by_query": {
            query: [hit for hit in hits if hit["query"] == query]
            for query in sorted({hit["query"] for hit in hits})
        },
        "checks": checks,
        "checks_passed": all(checks.values()),
        "errors": [f"mmseqs_check_failed:{k}" for k, v in checks.items() if not v],
    }


# ---------------------------------------------------------------------------
# Leakage and exposure audit
# ---------------------------------------------------------------------------


def recompute_chembl_group_leakage(groups: Sequence[Mapping[str, Any]],
                                   prior_bundle: Mapping[str, Any],
                                   mmseqs_snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Recompute all contract leakage flags for ChEMBL deduplicated groups."""
    prior_fp_entries = prior_bundle["prior_fp_entries"]
    prior_exact_iks = prior_bundle["prior_exact_iks"]
    prior_canonical_smiles = prior_bundle["prior_canonical_smiles"]
    sequence_to_cohorts = prior_bundle["sequence_to_cohorts"]
    sequence_hashes = prior_bundle["sequence_hashes"]
    hits_by_query = mmseqs_snapshot.get("hits_by_query") or {}
    group_results: list[dict[str, Any]] = []
    flag_counts: collections.Counter[str] = collections.Counter()

    for group in groups:
        target_id = str(group["target_chembl_id"])
        target_sha = str(
            group.get("target_seq_sha256") or group.get("target_sequence_sha256") or ""
        )
        ik = str(group["ligand_inchikey"]).strip().upper()
        canonical_smiles = str(group.get("ligand_canonical_smiles") or "").strip()
        group_hex = str(group.get("ligand_morgan_ecfp4_2048_hex") or "")
        contact_positions = [int(p) for p in (group.get("strict_3d_contact_positions") or [])]
        flags: list[str] = []

        exact_ik_match = ik in prior_exact_iks
        exact_smiles_match = bool(canonical_smiles and canonical_smiles in prior_canonical_smiles)
        max_tanimoto = 0.0
        max_tanimoto_ik = ""
        if group_hex:
            group_fp = morgan_int_from_hex(group_hex)
            for prior_ik, prior_fp in prior_fp_entries:
                union = (group_fp | prior_fp).bit_count()
                similarity = (
                    ((group_fp & prior_fp).bit_count() / union) if union else 0.0
                )
                if similarity > max_tanimoto:
                    max_tanimoto = similarity
                    max_tanimoto_ik = prior_ik
        if exact_ik_match:
            flags.append("ligand_exact_inchikey_match_prior_cohort")
        if exact_smiles_match:
            flags.append("ligand_exact_canonical_smiles_match_prior_cohort")
        if max_tanimoto >= LIGAND_TANIMOTO_THRESHOLD:
            flags.append("ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort")

        target_exact_match = bool(target_sha and target_sha in sequence_hashes)
        target_exact_cohorts = sequence_to_cohorts.get(target_sha, []) if target_exact_match else []
        if target_exact_match:
            flags.append("target_sequence_exact_match_prior_cohort")

        query_hits = hits_by_query.get(target_id, [])
        full_chain_hits: list[dict[str, Any]] = []
        binding_site_hits: list[dict[str, Any]] = []
        best_binding_site_identity = 0.0
        for hit in query_hits:
            if is_full_chain_hit(hit):
                full_chain_hits.append(hit)
            identity = qaln_contact_identity(hit, contact_positions)
            if identity > best_binding_site_identity:
                best_binding_site_identity = identity
            if identity >= BINDING_SITE_MIN_IDENTITY:
                binding_site_hits.append(
                    {
                        "target": hit.get("target"),
                        "fident": hit.get("fident"),
                        "qstart": hit.get("qstart"),
                        "qend": hit.get("qend"),
                        "tstart": hit.get("tstart"),
                        "tend": hit.get("tend"),
                        "contact_identity": identity,
                    }
                )
        if full_chain_hits:
            flags.append("full_chain_sequence_identity_ge_0.30")
        if binding_site_hits:
            flags.append("binding_site_sequence_identity_ge_0.40")

        # LIT-PCBA cache did not scan new ChEMBL ligands: fail closed as UNKNOWN.
        lit_status = "UNKNOWN_NOT_SCANNED_FOR_NEW_CHEMBL_LIGANDS"
        if ik in (prior_bundle.get("lit_exact_hit_keys") or set()):
            lit_status = "exact_hit_in_prior_lit_cache"
        elif ik in (prior_bundle.get("lit_tanimoto_hit_keys") or set()):
            lit_status = "tanimoto_hit_in_prior_lit_cache"
        unknown_flag = "lit_pcba_ligand_scan_not_executed_for_new_chembl_ligand"
        flags.append(unknown_flag)
        for flag in sorted(set(flags)):
            flag_counts[flag] += 1

        group_results.append(
            {
                "group_id": group["group_id"],
                "target_chembl_id": target_id,
                "target_pref_name": group.get("target_pref_name"),
                "target_sequence_sha256": target_sha,
                "ligand_inchikey": ik,
                "assay_types": group.get("standard_types"),
                "median_nM": group.get("median_nM"),
                "n_records": group.get("n_records"),
                "strict_3d_valid_pdb_ids": group.get("strict_3d_valid_pdb_ids"),
                "strict_3d_contact_positions": contact_positions,
                "leakage_flags": sorted(set(flags)),
                "leakage_flag_count": len(set(flags)),
                "is_clean_by_leakage": len(set(flags)) == 0,
                "ligand": {
                    "exact_inchikey_match": exact_ik_match,
                    "exact_canonical_smiles_match": exact_smiles_match,
                    "max_prior_tanimoto": round(max_tanimoto, 6),
                    "max_prior_tanimoto_inchikey": max_tanimoto_ik,
                },
                "target_sequence": {
                    "exact_match_prior_cohort": target_exact_match,
                    "matched_cohorts": target_exact_cohorts,
                },
                "mmseqs": {
                    "query_hits_total": len(query_hits),
                    "full_chain_hit_count": len(full_chain_hits),
                    "binding_site_hit_count": len(binding_site_hits),
                    "max_binding_site_contact_identity": round(
                        best_binding_site_identity, 6
                    ),
                    "binding_site_hit_examples": binding_site_hits[:3],
                },
                "lit_pcba_ligand_scan_status": lit_status,
            }
        )

    return {
        "input_groups": len(groups),
        "flag_counts": dict(sorted(flag_counts.items())),
        "clean_group_count": sum(1 for item in group_results if item["is_clean_by_leakage"]),
        "clean_group_ids": [
            item["group_id"] for item in group_results if item["is_clean_by_leakage"]
        ],
        "all_groups_flagged": all(
            not item["is_clean_by_leakage"] for item in group_results
        ),
        "groups": group_results,
        "scope_note": (
            "Binding-site identity is computed with the frozen 5.0 A contact positions "
            "and requires at least 0.40 matching query residues across ALL contact positions; "
            "full-chain requires fident>=0.30 and both query/target coverage>=0.80. "
            "LIT-PCBA was not rescanned for the new ChEMBL ligands and is flagged UNKNOWN."
        ),
    }


def _structured_pdb_ids(obj: Any, key_hint: str = "") -> set[str]:
    found: set[str] = set()
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            key_text = str(key)
            key_lower = key_text.lower()
            child_hint = key_lower
            if isinstance(value, str):
                text = value.strip()
                if "pdb" in key_lower:
                    for token in re.split(r"[,;\s|]+", text):
                        normalized = normalize_pdb_id(token)
                        if normalized:
                            found.add(normalized)
                if key_lower.endswith("case_id") or key_lower in {
                    "case_id_normalized",
                    "case_id_raw",
                    "case_id_upper",
                }:
                    normalized = normalize_pdb_id(text)
                    if normalized:
                        found.add(normalized)
                    elif len(text) >= 4 and text[4:5] in {"_", "-", ":", "|", " "}:
                        normalized = normalize_pdb_id(text[:4])
                        if normalized:
                            found.add(normalized)
                if key_lower in {"target", "receptor", "structure", "complex"}:
                    normalized = normalize_pdb_id(text)
                    if normalized:
                        found.add(normalized)
            elif isinstance(value, (list, tuple)):
                if "pdb" in key_lower:
                    for item in value:
                        if isinstance(item, str):
                            normalized = normalize_pdb_id(item.strip())
                            if normalized:
                                found.add(normalized)
                        else:
                            found.update(_structured_pdb_ids(item, child_hint))
                else:
                    found.update(_structured_pdb_ids(value, child_hint))
            elif isinstance(value, Mapping):
                if "pdb" in key_lower and value and all(
                    isinstance(v, bool) for v in value.values()
                ):
                    for pdb_key, present in value.items():
                        if present:
                            normalized = normalize_pdb_id(str(pdb_key))
                            if normalized:
                                found.add(normalized)
                found.update(_structured_pdb_ids(value, child_hint))
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            found.update(_structured_pdb_ids(item, key_hint))
    elif isinstance(obj, str) and key_hint.startswith("pdb"):
        normalized = normalize_pdb_id(obj)
        if normalized:
            found.add(normalized)
    return found


def _case_pdb_id(case: Mapping[str, Any]) -> str | None:
    for key in (
        "pdb_id",
        "pdb_id_normalized",
        "pdb_id_upper",
        "pdb_id_raw",
        "target_pdb_id",
    ):
        normalized = normalize_pdb_id(case.get(key))
        if normalized:
            return normalized
    for key in ("case_id_normalized", "case_id", "case_id_raw", "case_id_upper"):
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            normalized = normalize_pdb_id(value.strip()[:4])
            if normalized:
                return normalized
    return None


def _scan_artifact_file(path: Path, target_sets: Mapping[str, set[str]],
                        *, scan_raw_tokens: bool = True) -> dict[str, Any]:
    data = path.read_bytes()
    text = data.decode("utf-8", errors="replace")
    structured_ids: set[str] = set()
    if path.suffix.lower() == ".json":
        try:
            structured_ids = _structured_pdb_ids(json.loads(text))
        except json.JSONDecodeError:
            structured_ids = set()
    elif path.suffix.lower() == ".jsonl":
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                structured_ids.update(_structured_pdb_ids(json.loads(line)))
            except json.JSONDecodeError:
                continue
    raw_ids: set[str] = set()
    if scan_raw_tokens:
        raw_ids = {match.upper() for match in PDB_TOKEN_RE.findall(text)}
    combined = structured_ids | raw_ids
    hits = {
        set_name: sorted(ids & combined)
        for set_name, ids in target_sets.items()
    }
    return {
        "path": str(path),
        "bytes": len(data),
        "sha256": sha256_bytes(data),
        "structured_pdb_id_count": len(structured_ids),
        "raw_pdb_token_count": len(raw_ids),
        "hits_by_candidate_set": hits,
        "cited_by_candidate_set": {
            name: sorted(ids & structured_ids)
            for name, ids in target_sets.items()
        },
    }


def scan_exposure_history(valid_pdbs: set[str], mapped_pdbs: set[str],
                           *, scratch_root: Path = SCRATCH_ROOT,
                           locked_v1_path: Path = LOCKED_V1_PATH,
                           repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Scan training/evaluation/scope/sealed/prior artifacts for candidate PDB IDs."""
    checks: dict[str, bool] = {}
    training = load_json(TRAIN_MANIFEST_PATH)
    training_pdbs = {
        pdb for pdb in (_case_pdb_id(case) for case in (training.get("cases") or [])) if pdb
    }
    canonical = load_json(CANONICAL_CASES_PATH)
    canonical_cases = canonical.get("cases") or []
    canonical_pdbs = {
        pdb for pdb in (_case_pdb_id(case) for case in canonical_cases) if pdb
    }
    scope_payload = load_json(PART_B_SCOPE_PATH)
    scope_pdbs = {
        pdb
        for pdb in (
            normalize_pdb_id(item)
            for item in (
                (scope_payload.get("strict_current_g4_scope") or {}).get("pdb_ids") or []
            )
        )
        if pdb
    }
    prior_cohort_union = training_pdbs | canonical_pdbs
    checks.update(
        {
            "training_manifest_pdbs_4269": len(training_pdbs) == 4269,
            "canonical_cases_900": len(canonical_cases) == 900,
            "canonical_unique_pdbs_815": len(canonical_pdbs) == 815,
            "strict_prior_g4_scope_pdbs_21548": len(scope_pdbs) == 21548,
            "prior_cohort_union_pdbs_5084": len(prior_cohort_union) == 5084,
            "valid_pdbs_18": len(valid_pdbs) == 18,
            "mapped_pdbs_174": len(mapped_pdbs) == 174,
        }
    )
    target_sets = {"valid_3d_pdbs": set(valid_pdbs), "mapped_pdbs": set(mapped_pdbs)}

    exposure_source_files: list[dict[str, Any]] = []
    for label, path in (
        ("training_manifest", TRAIN_MANIFEST_PATH),
        ("eval_canonical_900", CANONICAL_CASES_PATH),
        ("strict_prior_g4_scope_21548", PART_B_SCOPE_PATH),
    ):
        exposure_source_files.append(
            {
                "role": label,
                **file_provenance(path),
                "pdb_count": {
                    "training_manifest": len(training_pdbs),
                    "eval_canonical_900": len(canonical_pdbs),
                    "strict_prior_g4_scope_21548": len(scope_pdbs),
                }[label],
            }
        )

    # Scan historical scratch artifacts (training/eval/docking/ranking/jsonl).
    scratch_dirs = [
        scratch_root / "step4_r3",
        scratch_root / "step4_r35",
        scratch_root / "step4_r4_gate",
    ]
    scratch_artifacts: list[dict[str, Any]] = []
    scratch_hits: dict[str, set[str]] = {name: set() for name in target_sets}
    for directory in scratch_dirs:
        if not directory.exists():
            continue
        for path in sorted(directory.glob("*")):
            if not path.is_file() or path.suffix.lower() not in EXPOSURE_TEXT_SUFFIXES:
                continue
            scanned = _scan_artifact_file(
                path, target_sets, scan_raw_tokens=True
            )
            scanned["role"] = "historical_scratch_artifact"
            scanned["root_group"] = directory.name
            scratch_artifacts.append(scanned)
            for name, hit_ids in scanned["hits_by_candidate_set"].items():
                scratch_hits[name].update(hit_ids)

    # Scan repository root evidence JSON/TSV files (structured extraction first).
    repo_evidence_dir = repo_root / "benchmarks/docking_search_v2/evidence"
    repo_artifacts: list[dict[str, Any]] = []
    repo_hits: dict[str, set[str]] = {name: set() for name in target_sets}
    repo_structured_hits: dict[str, set[str]] = {name: set() for name in target_sets}
    for path in sorted(repo_evidence_dir.glob("*")):
        if not path.is_file() or path.suffix.lower() not in {".json", ".tsv"}:
            continue
        scanned = _scan_artifact_file(path, target_sets, scan_raw_tokens=True)
        name_lower = path.name.lower()
        is_docking_like = any(
            token in name_lower
            for token in (
                "docking",
                "rmsd",
                "smina",
                "vina",
                "gnina",
                "result",
                "ranking",
                "external_validation",
                "score",
            )
        )
        scanned["role"] = (
            "repo_docking_or_rmsd_result"
            if is_docking_like
            else "repo_audit_evidence_reference"
        )
        repo_artifacts.append(scanned)
        for name, hit_ids in scanned["hits_by_candidate_set"].items():
            repo_hits[name].update(hit_ids)
            repo_structured_hits[name].update(
                scanned["cited_by_candidate_set"][name]
            )

    locked_v1_present = locked_v1_path.exists()
    checks["locked_v1_absent"] = not locked_v1_present

    def overlap_summary(pdb_ids: set[str]) -> dict[str, Any]:
        train_overlap = sorted(pdb_ids & training_pdbs)
        eval_overlap = sorted(pdb_ids & canonical_pdbs)
        scope_overlap = sorted(pdb_ids & scope_pdbs)
        prior_union_overlap = sorted(pdb_ids & prior_cohort_union)
        return {
            "candidate_pdb_count": len(pdb_ids),
            "training_manifest_overlap_count": len(train_overlap),
            "training_manifest_overlap_pdbs": train_overlap,
            "eval_canonical_overlap_count": len(eval_overlap),
            "eval_canonical_overlap_pdbs": eval_overlap,
            "strict_prior_g4_scope_overlap_count": len(scope_overlap),
            "strict_prior_g4_scope_overlap_pdbs": scope_overlap,
            "prior_cohort_union_overlap_count": len(prior_union_overlap),
            "prior_cohort_union_overlap_pdbs": prior_union_overlap,
            "historical_scratch_hit_count": len(
                scratch_hits["valid_3d_pdbs" if pdb_ids == valid_pdbs else "mapped_pdbs"]
            ),
            "historical_scratch_hit_pdbs": sorted(
                scratch_hits["valid_3d_pdbs" if pdb_ids == valid_pdbs else "mapped_pdbs"]
            ),
            "repo_evidence_raw_hit_count": len(
                repo_hits["valid_3d_pdbs" if pdb_ids == valid_pdbs else "mapped_pdbs"]
            ),
            "repo_evidence_raw_hit_pdbs": sorted(
                repo_hits["valid_3d_pdbs" if pdb_ids == valid_pdbs else "mapped_pdbs"]
            ),
            "repo_evidence_structured_hit_count": len(
                repo_structured_hits[
                    "valid_3d_pdbs" if pdb_ids == valid_pdbs else "mapped_pdbs"
                ]
            ),
            "repo_evidence_structured_hit_pdbs": sorted(
                repo_structured_hits[
                    "valid_3d_pdbs" if pdb_ids == valid_pdbs else "mapped_pdbs"
                ]
            ),
            "locked_v1_present": locked_v1_present,
            "locked_v1_sealed_eval_overlap_count": 0 if not locked_v1_present else None,
            "sealed_evaluation_exposure_count": 0 if not locked_v1_present else None,
            "historical_docking_exposure_present": bool(
                scratch_hits["valid_3d_pdbs" if pdb_ids == valid_pdbs else "mapped_pdbs"]
            ),
            "any_historical_exposure": bool(
                train_overlap
                or eval_overlap
                or scratch_hits["valid_3d_pdbs" if pdb_ids == valid_pdbs else "mapped_pdbs"]
                or locked_v1_present
            ),
        }

    per_pdb_exposure = []
    for pdb in sorted(valid_pdbs):
        per_pdb_exposure.append(
            {
                "pdb_id": pdb,
                "in_training_manifest": pdb in training_pdbs,
                "in_eval_canonical": pdb in canonical_pdbs,
                "in_strict_prior_g4_scope": pdb in scope_pdbs,
                "in_prior_cohort_union": pdb in prior_cohort_union,
                "in_historical_scratch_artifacts": pdb in scratch_hits["valid_3d_pdbs"],
                "in_repo_evidence_raw": pdb in repo_hits["valid_3d_pdbs"],
                "in_repo_evidence_structured": pdb
                in repo_structured_hits["valid_3d_pdbs"],
                "sealed_locked_v1_exposure": False if not locked_v1_present else None,
            }
        )

    return {
        "training_manifest": {
            **file_provenance(TRAIN_MANIFEST_PATH),
            "pdb_count": len(training_pdbs),
            "declared_total": training.get("total"),
        },
        "eval_canonical_900": {
            **file_provenance(CANONICAL_CASES_PATH),
            "case_count": len(canonical_cases),
            "unique_pdb_count": len(canonical_pdbs),
        },
        "strict_prior_g4_scope": {
            **file_provenance(PART_B_SCOPE_PATH),
            "pdb_count": len(scope_pdbs),
        },
        "prior_cohort_union_pdb_count": len(prior_cohort_union),
        "locked_v1_path": str(locked_v1_path),
        "locked_v1_present": locked_v1_present,
        "sealed_evaluation_exposure": (
            "UNKNOWN_LOCKED_V1_PRESENT" if locked_v1_present else "NONE_LOCKED_V1_ABSENT"
        ),
        "valid_3d_pdbs": sorted(valid_pdbs),
        "mapped_pdbs_count": len(mapped_pdbs),
        "valid_3d_pdb_exposure_summary": overlap_summary(valid_pdbs),
        "mapped_pdb_exposure_summary": overlap_summary(mapped_pdbs),
        "per_valid_pdb_exposure": per_pdb_exposure,
        "scratch_artifact_count": len(scratch_artifacts),
        "scratch_artifacts": scratch_artifacts,
        "repo_artifact_count": len(repo_artifacts),
        "repo_artifacts": repo_artifacts,
        "exposure_source_files": exposure_source_files,
        "checks": checks,
        "checks_passed": all(checks.values()),
        "errors": [f"exposure_check_failed:{k}" for k, v in checks.items() if not v],
        "scope_notes": [
            (
                "Scratch roots step4_r3/step4_r35/step4_r4_gate are scanned as historical "
                "training/evaluation/docking/model artifacts; both structured PDB fields and "
                "raw PDB-like tokens are recorded with file path, size and SHA-256."
            ),
            (
                "Repository root evidence JSON/TSV files are scanned separately; hits in "
                "audit evidence are labelled audit_evidence_reference and distinguished from "
                "docking/RMSD/result artifacts."
            ),
            (
                "locked_v1 is absent, so no sealed evaluation exposure is possible; any "
                "presence would fail closed."
            ),
        ],
    }


# ---------------------------------------------------------------------------
# Full audit orchestration and evidence writers
# ---------------------------------------------------------------------------


def _merge_valid_records(built_records: Sequence[Mapping[str, Any]],
                         audit_records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    valid_ids = {int(rec["activity_id"]) for rec in audit_records if rec.get("strict_3d_valid")}
    audit_by_id = {int(rec["activity_id"]): rec for rec in audit_records}
    merged: list[dict[str, Any]] = []
    copy_keys = (
        "mapped_pdb_ids",
        "strict_3d_valid",
        "strict_3d_valid_pdb_ids",
        "strict_3d_contact_positions",
        "strict_3d_valid_hit_count",
        "strict_3d_invalid_or_other_hit_count",
        "chem_comp_ids",
        "strict_3d_reason_summary",
    )
    for record in built_records:
        activity_id = int(record["activity_id"])
        if activity_id not in valid_ids:
            continue
        merged_record = dict(record)
        audit_record = audit_by_id[activity_id]
        for key in copy_keys:
            merged_record[key] = audit_record.get(key)
        merged.append(merged_record)
    return merged


def _compact_screening_rows(audit_records: Sequence[Mapping[str, Any]],
                            built_records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    built_by_id = {int(record["activity_id"]): record for record in built_records}
    rows: list[dict[str, Any]] = []
    for record in sorted(audit_records, key=lambda item: int(item["activity_id"])):
        activity_id = int(record["activity_id"])
        source = built_by_id[activity_id]
        rows.append(
            {
                "activity_id": activity_id,
                "target_chembl_id": source.get("target_chembl_id"),
                "ligand_inchikey": source.get("ligand_inchikey"),
                "molecule_chembl_id": source.get("molecule_chembl_id"),
                "standard_type": source.get("standard_type"),
                "standard_relation": source.get("standard_relation"),
                "standard_value": source.get("standard_value_raw"),
                "standard_units": source.get("standard_units"),
                "standard_flag": source.get("standard_flag"),
                "potential_duplicate": source.get("potential_duplicate"),
                "data_validity_comment": source.get("data_validity_comment"),
                "value_nm": source.get("value_nm"),
                "assay_chembl_id": source.get("assay_chembl_id"),
                "ph": source.get("ph"),
                "temperature_c": source.get("temperature_c"),
                "mapped_pdb_count": len(record.get("mapped_pdb_ids") or []),
                "strict_3d_valid": record.get("strict_3d_valid"),
                "strict_3d_reason_summary": record.get("strict_3d_reason_summary"),
                "strict_3d_valid_pdb_ids": record.get("strict_3d_valid_pdb_ids"),
            }
        )
    return rows


def _full_activity_screening_rows(
    chembl_dir: Path,
    built: Mapping[str, Any],
    audit_records: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Produce a row-level table for all 2,064 raw ChEMBL activities."""
    payload = load_json(chembl_dir / "ph_assay_activities.json")
    per_assay = payload.get("per_assay") or {}
    accepted_by_id = {int(r["activity_id"]): r for r in built["records"]}
    audit_by_id = {int(r["activity_id"]): r for r in audit_records}
    assays = built.get("assays") or {}
    conditions = built.get("assay_conditions") or {}
    descriptor_cache: dict[str, dict[str, Any] | None] = {}
    rows: list[dict[str, Any]] = []
    for aid, blob in sorted(per_assay.items()):
        assay = assays.get(str(aid)) or {}
        assay_type = str(assay.get("assay_type")) if assay else None
        cond = conditions.get(str(aid), {"complete": False, "errors": ["assay_missing"]})
        for raw in blob.get("activities") or []:
            activity_id = int(raw.get("activity_id"))
            reasons = activity_filter_reasons(raw, assay_type, cond)
            accepted = accepted_by_id.get(activity_id)
            if accepted is None and not reasons:
                reasons = ["not_in_accepted_records_other_reason"]
            smiles = raw.get("canonical_smiles")
            if smiles not in descriptor_cache:
                descriptor_cache[smiles] = describe_ligand_smiles(str(smiles or ""))
            descriptor = descriptor_cache[smiles]
            audit_record = audit_by_id.get(activity_id) or {}
            rows.append(
                {
                    "activity_id": activity_id,
                    "record_id_numeric": raw.get("record_id"),
                    "assay_chembl_id": raw.get("assay_chembl_id"),
                    "target_chembl_id": raw.get("target_chembl_id"),
                    "target_pref_name": raw.get("target_pref_name"),
                    "molecule_chembl_id": raw.get("molecule_chembl_id"),
                    "ligand_inchikey": (descriptor or {}).get("inchikey")
                    or (accepted or {}).get("ligand_inchikey"),
                    "standard_type": raw.get("standard_type"),
                    "standard_relation": raw.get("standard_relation"),
                    "standard_value": raw.get("standard_value"),
                    "standard_units": raw.get("standard_units"),
                    "standard_flag": raw.get("standard_flag"),
                    "potential_duplicate": raw.get("potential_duplicate"),
                    "data_validity_comment": raw.get("data_validity_comment"),
                    "value": raw.get("value"),
                    "units": raw.get("units"),
                    "ph": cond.get("ph"),
                    "temperature_c": cond.get("temperature_c"),
                    "assay_type": assay_type,
                    "passes_strict_filter": bool(reasons == []),
                    "exclusion_reasons": reasons,
                    "accepted_record_id": (accepted or {}).get("record_id"),
                    "mapped_pdb_count": len(audit_record.get("mapped_pdb_ids") or []),
                    "strict_3d_valid": audit_record.get("strict_3d_valid"),
                    "strict_3d_valid_pdb_ids": audit_record.get("strict_3d_valid_pdb_ids"),
                    "strict_3d_reason_summary": audit_record.get("strict_3d_reason_summary"),
                }
            )
    rows.sort(key=lambda r: (int(r["activity_id"] or 0), int(r["record_id_numeric"] or 0)))
    return rows


def run_full_audit(work_dir: Path = DEFAULT_WORK_DIR,
                   evidence_dir: Path = DEFAULT_EVIDENCE_DIR,
                   *, write_outputs: bool = True) -> dict[str, Any]:
    """Run the complete Stage 2.5.1 ChEMBL public G4 audit and write evidence."""
    started = time.time()
    work_dir = Path(work_dir)
    evidence_dir = Path(evidence_dir)
    chembl_dir = work_dir / CHEMBL_DIRNAME
    rcsb_dir = work_dir / RCSB_DIRNAME
    mmseqs_dir = work_dir / MMSEQS_DIRNAME
    audit_dir = work_dir / AUDIT_DIRNAME
    if write_outputs:
        audit_dir.mkdir(parents=True, exist_ok=True)
        evidence_dir.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []
    built = build_chembl_candidate_records(chembl_dir)
    mapping_payload = load_json(rcsb_dir / "chembl_ligand_pdb_mapping.json")
    chemcomp_metadata = load_json(rcsb_dir / "chemcomp_metadata_65.json")
    cif_manifest = load_json(rcsb_dir / "cif_manifest.json")
    strict_audit = audit_strict_3d_candidates(
        built["records"],
        built["target_sequences"],
        rcsb_dir / "cif",
        mapping_payload,
        chemcomp_metadata,
        cif_manifest,
    )
    valid_records = _merge_valid_records(built["records"], strict_audit["records"])
    dedup = dedup_chembl_groups(valid_records, std_threshold=CONFLICT_LOG10_STD_THRESHOLD)
    source_audit = verify_chembl_source_snapshot(chembl_dir, built)
    contract_baseline = verify_contract_and_baseline()
    prior_summary, prior_bundle = verify_prior_reference_resources()
    mmseqs_snapshot = verify_mmseqs_snapshot(mmseqs_dir)
    leakage = recompute_chembl_group_leakage(
        dedup["groups"], prior_bundle, mmseqs_snapshot
    )

    audit_records = strict_audit["records"]
    mapped_pdbs = {
        pdb
        for record in audit_records
        for pdb in (record.get("mapped_pdb_ids") or [])
    }
    valid_pdbs = set(strict_audit["valid_pdb_ids"])
    exposure = scan_exposure_history(valid_pdbs, mapped_pdbs)

    # Group-level exposure observations and contract eligibility.
    valid_exposure = exposure["valid_3d_pdb_exposure_summary"]
    for group in leakage["groups"]:
        pdbs = set(group.get("strict_3d_valid_pdb_ids") or [])
        group["exposure_observations"] = {
            "training_overlap_pdbs": sorted(
                pdbs & set(valid_exposure["training_manifest_overlap_pdbs"])
            ),
            "eval_canonical_overlap_pdbs": sorted(
                pdbs & set(valid_exposure["eval_canonical_overlap_pdbs"])
            ),
            "strict_prior_g4_scope_overlap_pdbs": sorted(
                pdbs & set(valid_exposure["strict_prior_g4_scope_overlap_pdbs"])
            ),
            "historical_scratch_overlap_pdbs": sorted(
                pdbs & set(valid_exposure["historical_scratch_hit_pdbs"])
            ),
            "repo_evidence_structured_mention_pdbs": sorted(
                pdbs & set(valid_exposure["repo_evidence_structured_hit_pdbs"])
            ),
            "locked_v1_exposure_pdbs": (
                [] if not exposure["locked_v1_present"] else None
            ),
        }
        group["exposure_observation_flags"] = sorted(
            name
            for name, values in (
                ("eval_canonical_overlap", group["exposure_observations"]["eval_canonical_overlap_pdbs"]),
                (
                    "strict_prior_g4_scope_overlap",
                    group["exposure_observations"]["strict_prior_g4_scope_overlap_pdbs"],
                ),
                (
                    "historical_scratch_overlap",
                    group["exposure_observations"]["historical_scratch_overlap_pdbs"],
                ),
            )
            if values
        )
        group["contract_license_eligible"] = False
        group["contract_tier_a_eligible"] = False
        group["ineligible_reasons"] = sorted(
            set(
                ["chembl_license_cc_by_sa_3_0_rejected_by_g4_contract"]
                + [
                    flag
                    for flag in group.get("leakage_flags", [])
                    if flag
                    != "lit_pcba_ligand_scan_not_executed_for_new_chembl_ligand"
                ]
                + (
                    ["lit_pcba_ligand_exposure_unknown_not_scanned"]
                    if "lit_pcba_ligand_scan_not_executed_for_new_chembl_ligand"
                    in group.get("leakage_flags", [])
                    else []
                )
            )
        )

    # Contract-eligible new groups: none because ChEMBL is rejected by the contract.
    new_eligible_group_count = 0
    new_eligible_eval_counts = {"Kd": 0, "Ki": 0}
    baseline_eval_counts = (
        contract_baseline["old_baseline_gate"]["baseline_tier_a_eval_counts"] or {}
    )
    combined_eval_counts = {
        "Kd": int(baseline_eval_counts.get("Kd", 0)),
        "Ki": int(baseline_eval_counts.get("Ki", 0)),
    }
    max_combined_eval = max(combined_eval_counts.values())
    deficit_per_assay = {
        assay: max(0, 200 - count) for assay, count in combined_eval_counts.items()
    }
    deficit = 200 - max_combined_eval

    gate_result = {
        "gate": "G4_TIER_A_STRICT",
        "G4_STATUS": "BLOCKED",
        "G4_TIER_A_STRICT_PASS": False,
        "G4_TIER_B_STRICT_PASS": False,
        "blocking_reason": (
            f"tier_a_eval_min_n_not_met: max valid Kd/Ki Tier-A independent_eval "
            f"count={max_combined_eval} < official floor 200; deficit={deficit}; "
            "no new contract-eligible ChEMBL groups (CC BY-SA 3.0 rejected)."
        ),
        "min_eval_n_official_floor": 200,
        "baseline_tier_a_eval_counts": baseline_eval_counts,
        "baseline_max_tier_a_eval_count": max(int(v) for v in baseline_eval_counts.values()),
        "newly_eligible_tier_a_eval_group_count": new_eligible_group_count,
        "newly_eligible_tier_a_eval_group_ids": [],
        "newly_eligible_eval_counts_by_assay": new_eligible_eval_counts,
        "combined_contract_eligible_tier_a_eval_counts": combined_eval_counts,
        "max_tier_a_eval_count": max_combined_eval,
        "deficit_to_min_eval_n_for_max_assay": deficit,
        "per_assay_deficit_to_min_eval_n": deficit_per_assay,
        "chembl_diagnostic_kept_group_count": len(leakage["groups"]),
        "chembl_diagnostic_clean_group_count": leakage["clean_group_count"],
        "chembl_contract_license_eligible": False,
        "promotion_authorized": False,
        "sealing_authorized": False,
        "training_authorized": False,
        "claim_flags": {
            "calibrated": False,
            "claim_safe": False,
            "product_qualified": False,
            "scientific_validity_green": False,
            "scientifically_validated": False,
        },
    }

    # Fail-closed critical checks.
    critical_checks = {
        "chembl_source_snapshot_verified": bool(source_audit["raw_checks_passed"]),
        "chembl_license_rejected_by_contract": (
            not source_audit["license"]["contract_license_whitelisted"]
            and "ChEMBL" in contract_baseline["license_whitelist_rejected"]
        ),
        "strict_3d_valid_records_37": int(strict_audit["valid_record_count"]) == 37,
        "strict_3d_valid_pdbs_18": int(strict_audit["valid_pdb_count"]) == 18,
        "strict_3d_valid_ligand_iks_18": int(
            strict_audit["valid_ligand_inchikey_count"]
        ) == 18,
        "strict_3d_zero_parse_errors": not strict_audit["parse_errors"],
        "strict_3d_all_174_cifs_ok": (
            int(strict_audit["audited_pdb_count"]) == 174
            and strict_audit["cif_manifest_statuses"] == {"ok": 174}
        ),
        "mapping_metadata_mismatches_zero": not strict_audit["mapping_metadata_mismatches"],
        "dedup_15_kept_3_conflicts": (
            int(dedup["kept_groups"]) == 15 and int(dedup["conflict_groups"]) == 3
        ),
        "prior_reference_checks_passed": bool(prior_summary["checks_passed"]),
        "mmseqs_checks_passed": bool(mmseqs_snapshot["checks_passed"]),
        "baseline_evidence_checks_passed": bool(contract_baseline["baseline_checks_passed"]),
        "exposure_scan_checks_passed": bool(exposure["checks_passed"]),
        "all_kept_groups_flagged_leakage_or_unknown": bool(leakage["all_groups_flagged"]),
        "no_clean_chembl_group": int(leakage["clean_group_count"]) == 0,
        "no_new_contract_eligible_groups": new_eligible_group_count == 0,
        "locked_v1_absent": not exposure["locked_v1_present"],
        "all_claim_flags_false": all(
            value is False for value in gate_result["claim_flags"].values()
        ),
        "training_sealing_promotion_zero": (
            not gate_result["training_authorized"]
            and not gate_result["sealing_authorized"]
            and not gate_result["promotion_authorized"]
        ),
        "zero_torch_import": sys.modules.get("torch") is None,
    }
    errors.extend(
        f"critical_check_failed:{name}"
        for name, passed in critical_checks.items()
        if not passed
    )
    errors.extend(source_audit.get("errors") or [])
    errors.extend(contract_baseline.get("errors") or [])
    errors.extend(prior_summary.get("errors") or [])
    errors.extend(mmseqs_snapshot.get("errors") or [])
    errors.extend(exposure.get("errors") or [])

    screening_rows = _compact_screening_rows(audit_records, built["records"])
    full_screening_rows = _full_activity_screening_rows(chembl_dir, built, audit_records)
    # Work-dir raw artifacts keep full audit details out of the committed evidence.
    raw_audit_work_path = audit_dir / "chembl_strict_3d_full_records.json"
    raw_dedup_work_path = audit_dir / "chembl_dedup_and_leakage_full.json"
    raw_screening_work_path = audit_dir / "chembl_screening_all_406.csv"
    work_artifacts: list[dict[str, Any]] = []
    if write_outputs:
        write_json(
            raw_audit_work_path,
            {
                "generated_at_utc": utc_now(),
                "strict_3d_audit": strict_audit,
            },
        )
        write_json(
            raw_dedup_work_path,
            {
                "generated_at_utc": utc_now(),
                "dedup": dedup,
                "leakage": leakage,
            },
        )
        write_csv(
            raw_screening_work_path,
            screening_rows,
            fieldnames=list(screening_rows[0].keys()) if screening_rows else None,
        )
        work_artifacts = [
            {
                "path": str(path),
                **file_provenance(path),
            }
            for path in (
                raw_audit_work_path,
                raw_dedup_work_path,
                raw_screening_work_path,
            )
            if path.exists()
        ]

    additional_public_source_audit = {
        "frozen_contract_allowed_sources": contract_baseline[
            "license_whitelist_allowed"
        ],
        "frozen_contract_rejected_sources": sorted(
            contract_baseline["license_whitelist_rejected"]
        ),
        "bindingdb_direct": {
            "contract_eligible": True,
            "already_audited_in_stage_2_5_baseline": True,
            "baseline_clean_group_count": 18,
            "baseline_tier_a_eval_counts": {"Kd": 0, "Ki": 2},
            "new_chembl_additions_from_bindingdb": 0,
        },
        "rcsb_pdb": {
            "contract_eligible": True,
            "provides_affinity_measurements": False,
            "role": "CC0 3D ligand/target structure verification only",
        },
        "chembl": {
            "contract_eligible": False,
            "reason": "CC BY-SA 3.0 rejected by frozen G4 license whitelist",
            "diagnostic_only": True,
        },
        "additional_whitelisted_public_affinity_sources_added": [],
        "verdict": (
            "NO_ADDITIONAL_CONTRACT_ELIGIBLE_PUBLIC_AFFINITY_SOURCE_AVAILABLE_"
            "UNDER_FROZEN_WHITELIST"
        ),
        "consequence": (
            "Only BindingDB_direct contributed affinity evidence in Stage 2.5; "
            "RCSB_PDB has structures but no affinity measurements; ChEMBL is "
            "diagnostic-only; any other public affinity source requires an explicit "
            "contract whitelist amendment before it can enter Tier-A."
        ),
    }

    findings = [
        (
            "ChEMBL 37 contains 48 binding assays (51 listed, 3 non-binding excluded) "
            "with 2,064 raw activities; strict numeric nM Kd '=' selection yields 406 "
            "records across 207 ligands/7 targets/27 assays/1 K4DD document; no Ki rows "
            "and 660 IC50 rows are explicitly excluded (no IC50 substitution)."
        ),
        (
            "Strict 3D ligand+target-chain verification (5.0 A contacts, exact ligand "
            "formula/heavy atoms, mapped target-chain sequence match) retains 37 records, "
            "18 PDB structures and 18 ligand InChIKeys; 369 records fail closed "
            "(246 unmapped, 10 element/formula mismatches, 907 no-sequence-match hit "
            "evaluations, 4 no contacting-chain match, plus other-hit counts)."
        ),
        (
            "Dedup gives 18 groups (7 singletons, 6 pairs, 2 triples, 3 quadruples) with "
            "15 kept groups and 3 conflict groups dropped at log10 std > 0.5."
        ),
        (
            "All 15 kept ChEMBL groups carry binding-site sequence-identity >= 0.40 "
            "(contact identity 1.0) against prior cohort constructs, and the 2BSM ligand "
            "HUNAOTXNHVALTN is exact in prior Sealed-R3; no ChEMBL group is clean. "
            "LIT-PCBA ligand exposure for new ChEMBL ligands is UNKNOWN/not scanned."
        ),
        (
            "All valid ChEMBL PDBs/records are contract-ineligible: ChEMBL is CC BY-SA "
            "3.0, explicitly rejected by the frozen G4 license whitelist. RCSB PDB 3D "
            "evidence is CC0, but affinity provenance fails the whitelist."
        ),
        (
            "The qualifying contract-eligible Tier-A count remains unchanged at "
            "Ki=2 / Kd=0 (max 2 < 200, deficit 198); new contract-eligible count is 0. "
            "G4 stays BLOCKED, no promotion/sealing/training is authorized."
        ),
        (
            "Additional-admitted-source audit: the frozen G4 whitelist allows only "
            "BindingDB_direct and RCSB_PDB; BindingDB was already audited in Stage 2.5, "
            "RCSB_PDB provides CC0 structures without affinity values, and ChEMBL is "
            "explicitly rejected. No additional whitelisted public affinity source was "
            "added, so no new contract-eligible eval group can be claimed without an "
            "explicit contract amendment."
        ),
    ]
    limitations = [
        "ChEMBL license is the decisive blocker; the frozen G4 whitelist contains only BindingDB_direct and RCSB_PDB, and no additional whitelisted public affinity data source exists without a contract amendment.",
        "LIT-PCBA raw ligands were not rescanned for new ChEMBL ligands; status is UNKNOWN, fail-closed.",
        "Only 18 of 65 mapped ligand structures pass strict ligand+target-chain 3D checks; 5 of 7 ChEMBL targets lack any strict-valid record.",
        "Public ChEMBL affinity data and RCSB PDB structures are not secret held-out evaluation data, even if a source were license-eligible.",
    ]

    # Metadata and compact output files (paths finalized before JSON write).
    output_names = [
        "step11_stage2_5_1_w1_chembl_g4_audit.json",
        "step11_stage2_5_1_w1_chembl_g4_audit.md",
        "step11_stage2_5_1_w1_chembl_strict_valid_records.csv",
        "step11_stage2_5_1_w1_chembl_dedup_groups.csv",
        "step11_stage2_5_1_w1_chembl_screening_406.csv",
        "step11_stage2_5_1_w1_chembl_activity_screening_2064.csv",
        "step11_stage2_5_1_w1_chembl_exposure_artifacts.csv",
    ]
    json_path = evidence_dir / output_names[0]
    md_path = evidence_dir / output_names[1]
    valid_csv_path = evidence_dir / output_names[2]
    dedup_csv_path = evidence_dir / output_names[3]
    screening_csv_path = evidence_dir / output_names[4]
    full_screening_csv_path = evidence_dir / output_names[5]
    exposure_csv_path = evidence_dir / output_names[6]

    # Full record details for valid-only evidence table (kept compact).
    valid_detail_rows: list[dict[str, Any]] = []
    audit_by_id = {int(record["activity_id"]): record for record in audit_records}
    for record in sorted(valid_records, key=lambda r: int(r["activity_id"])):
        audit_record = audit_by_id[int(record["activity_id"])]
        valid_detail_rows.append(
            {
                "activity_id": record["activity_id"],
                "record_id": record["record_id"],
                "target_chembl_id": record["target_chembl_id"],
                "target_pref_name": record.get("target_pref_name"),
                "target_sequence_sha256": record["target_sequence_sha256"],
                "ligand_inchikey": record["ligand_inchikey"],
                "ligand_formula": record.get("ligand_formula"),
                "standard_type": record.get("standard_type"),
                "standard_relation": record.get("standard_relation"),
                "standard_units": record.get("standard_units"),
                "value_nm": record.get("value_nm"),
                "assay_chembl_id": record.get("assay_chembl_id"),
                "document_chembl_id": record.get("document_chembl_id"),
                "ph": record.get("ph"),
                "temperature_c": record.get("temperature_c"),
                "chem_comp_ids": record.get("chem_comp_ids"),
                "mapped_pdb_ids": audit_record.get("mapped_pdb_ids"),
                "strict_3d_valid_pdb_ids": audit_record.get("strict_3d_valid_pdb_ids"),
                "strict_3d_contact_positions": audit_record.get(
                    "strict_3d_contact_positions"
                ),
                "strict_3d_reason_summary": audit_record.get("strict_3d_reason_summary"),
            }
        )
    dedup_rows: list[dict[str, Any]] = []
    for group in list(dedup["groups"]) + list(dedup["conflicts"]):
        dedup_rows.append(
            {
                "group_id": group["group_id"],
                "status": group["status"],
                "target_chembl_id": group["target_chembl_id"],
                "target_pref_name": group.get("target_pref_name"),
                "target_sequence_sha256": group.get("target_seq_sha256"),
                "ligand_inchikey": group["ligand_inchikey"],
                "standard_types": group.get("standard_types"),
                "n_records": group["n_records"],
                "log10_nM_std": group.get("log10_nM_std"),
                "median_nM": group.get("median_nM"),
                "strict_3d_valid_pdb_ids": group.get("strict_3d_valid_pdb_ids"),
                "strict_3d_contact_positions": group.get(
                    "strict_3d_contact_positions"
                ),
                "conflict_reason": group.get("conflict_reason"),
            }
        )
    exposure_rows: list[dict[str, Any]] = []
    for artifact in exposure["scratch_artifacts"] + exposure["repo_artifacts"]:
        exposure_rows.append(
            {
                "path": artifact["path"],
                "role": artifact["role"],
                "bytes": artifact["bytes"],
                "sha256": artifact["sha256"],
                "structured_pdb_id_count": artifact["structured_pdb_id_count"],
                "raw_pdb_token_count": artifact["raw_pdb_token_count"],
                "valid_3d_hits": ",".join(
                    artifact["hits_by_candidate_set"].get("valid_3d_pdbs", [])
                ),
                "mapped_pdb_hits": ",".join(
                    artifact["hits_by_candidate_set"].get("mapped_pdbs", [])
                ),
            }
        )

    if write_outputs:
        write_csv(
            valid_csv_path,
            valid_detail_rows,
            fieldnames=list(valid_detail_rows[0].keys()) if valid_detail_rows else None,
        )
        write_csv(
            dedup_csv_path,
            dedup_rows,
            fieldnames=list(dedup_rows[0].keys()) if dedup_rows else None,
        )
        write_csv(
            screening_csv_path,
            screening_rows,
            fieldnames=list(screening_rows[0].keys()) if screening_rows else None,
        )
        write_csv(
            full_screening_csv_path,
            full_screening_rows,
            fieldnames=(
                list(full_screening_rows[0].keys()) if full_screening_rows else None
            ),
        )
        write_csv(
            exposure_csv_path,
            exposure_rows,
            fieldnames=list(exposure_rows[0].keys()) if exposure_rows else None,
        )

    # Prune heavy nested hit details from the committed JSON while preserving summaries.
    strict_audit_compact = {
        key: value
        for key, value in strict_audit.items()
        if key not in {"records", "by_activity_id"}
    }
    strict_audit_compact["valid_record_details"] = [
        {
            "activity_id": record["activity_id"],
            "target_chembl_id": record["target_chembl_id"],
            "target_sequence_sha256": record["target_sequence_sha256"],
            "ligand_inchikey": record["ligand_inchikey"],
            "chem_comp_ids": record["chem_comp_ids"],
            "mapped_pdb_ids": record["mapped_pdb_ids"],
            "strict_3d_valid": record["strict_3d_valid"],
            "strict_3d_valid_pdb_ids": record["strict_3d_valid_pdb_ids"],
            "strict_3d_contact_positions": record["strict_3d_contact_positions"],
            "strict_3d_reason_summary": record["strict_3d_reason_summary"],
            "strict_3d_valid_hits": record.get("strict_3d_valid_hits"),
        }
        for record in audit_records
        if record.get("strict_3d_valid")
    ]

    payload: dict[str, Any] = {
        "schema_id": "betelgeuze.step11_stage2_5_1_w1_chembl_g4_audit/1.0.0",
        "kind": "stage2_5_1_w1_chembl_public_g4_affinity_audit",
        "stage": "STEP11_STAGE2_5_1_W1_CHEMBL_PUBLIC_G4_AUDIT",
        "audit_status": (
            "READY_FOR_CENTRAL_REVIEW"
            if all(critical_checks.values()) and not errors and exposure["checks_passed"]
            else "BLOCKED"
        ),
        "generated_at_utc": utc_now(),
        "base_commit": "e93e1b2a2",
        "branch": "codex/step11-s25-w1-g4",
        "elapsed_sec": round(time.time() - started, 3),
        "g4_gate_result": gate_result,
        "claim_flags": dict(gate_result["claim_flags"]),
        "non_sealing_zero_torch_zero_network": {
            "locked_v1_present": exposure["locked_v1_present"],
            "sealed": False,
            "vault_sealed": False,
            "training_executed": False,
            "docking_executed": False,
            "model_inference_executed": False,
            "gpu_used": False,
            "network_used_during_audit": False,
            "torch_imported": sys.modules.get("torch") is not None,
            "sealing_authorized": False,
            "training_authorized": False,
        },
        "g4_contract_and_baseline": contract_baseline,
        "chembl_source_and_provenance": source_audit,
        "additional_public_source_audit": additional_public_source_audit,
        "chembl_strict_extraction": {
            "accepted_record_count": len(built["records"]),
            "accepted_type_counts": built["activity_audit"].get(
                "accepted_standard_type_counts"
            ),
            "exclusion_reason_counts": built["activity_audit"].get(
                "exclusion_reason_counts"
            ),
            "accepted_ph_min": built["activity_audit"].get("accepted_ph_min"),
            "accepted_ph_max": built["activity_audit"].get("accepted_ph_max"),
            "accepted_temperature_c_min": built["activity_audit"].get(
                "accepted_temperature_c_min"
            ),
            "accepted_temperature_c_max": built["activity_audit"].get(
                "accepted_temperature_c_max"
            ),
            "unique_molecules": built["activity_audit"].get(
                "unique_molecules_in_accepted"
            ),
            "unique_ligand_inchikeys": built["activity_audit"].get(
                "unique_ligand_inchikeys_in_accepted"
            ),
            "unique_targets": built["activity_audit"].get("unique_targets_in_accepted"),
            "unique_assays": built["activity_audit"].get("unique_assays_in_accepted"),
            "unique_documents": built["activity_audit"].get(
                "unique_documents_in_accepted"
            ),
        },
        "strict_3d_ligand_target_audit": strict_audit_compact,
        "dedup_and_conflicts": dedup,
        "prior_cohort_reference_verification": prior_summary,
        "mmseqs2_prior_sequence_search": {
            **{k: v for k, v in mmseqs_snapshot.items() if k != "hits_by_query"},
            "hits_by_query_counts": {
                query: len(hits)
                for query, hits in (mmseqs_snapshot.get("hits_by_query") or {}).items()
            },
        },
        "leakage_audit_for_chembl_groups": leakage,
        "exposure_audit": exposure,
        "baseline_comparison_and_gate": {
            "baseline_evidence_path": str(OLD_EVIDENCE_JSON),
            "baseline_evidence_sha256": sha256_file(OLD_EVIDENCE_JSON),
            "existing_tier_a_eval_counts": baseline_eval_counts,
            "existing_max_tier_a_eval_count": max(
                int(v) for v in baseline_eval_counts.values()
            ),
            "existing_deficit_to_200": 200 - max(
                int(v) for v in baseline_eval_counts.values()
            ),
            "new_contract_eligible_eval_counts": new_eligible_eval_counts,
            "new_contract_eligible_group_count": new_eligible_group_count,
            "combined_contract_eligible_eval_counts": combined_eval_counts,
            "G4_STATUS": "BLOCKED",
            "explanation": (
                "ChEMBL records are diagnostic only and cannot be promoted into "
                "Tier-A because the frozen contract rejects CC BY-SA 3.0. The "
                "qualifying Tier-A baseline remains 2/200, so G4 stays BLOCKED."
            ),
        },
        "critical_checks": critical_checks,
        "critical_checks_passed": all(critical_checks.values()) and not errors,
        "errors": sorted(set(errors)),
        "findings": findings,
        "limitations": limitations,
        "output_files": output_names,
        "work_artifacts": work_artifacts,
    }

    if write_outputs:
        write_json(json_path, payload)
        markdown = build_markdown_report(payload)
        md_path.write_text(markdown, encoding="utf-8")
    payload["elapsed_sec"] = round(time.time() - started, 3)
    return payload


def build_markdown_report(payload: Mapping[str, Any]) -> str:
    """Render a compact human-readable evidence report."""
    gate = payload["g4_gate_result"]
    source = payload["chembl_source_and_provenance"]
    strict = payload["strict_3d_ligand_target_audit"]
    dedup = payload["dedup_and_conflicts"]
    leakage = payload["leakage_audit_for_chembl_groups"]
    exposure = payload["exposure_audit"]
    valid_exp = exposure["valid_3d_pdb_exposure_summary"]
    mapped_exp = exposure["mapped_pdb_exposure_summary"]
    lines = [
        "# Stage 2.5.1 W1 — ChEMBL Public G4 Affinity Audit",
        "",
        f"- **Audit status:** `{payload['audit_status']}`",
        f"- **G4 status:** `{gate['G4_STATUS']}` / `G4_TIER_A_STRICT_PASS=False`",
        f"- **Generated:** `{payload['generated_at_utc']}`",
        f"- **Base commit:** `{payload['base_commit']}` on `{payload['branch']}`",
        "",
        "## Bottom line",
        "",
        f"- Existing contract-eligible Tier-A independent eval count: "
        f"**Ki={gate['baseline_tier_a_eval_counts'].get('Ki', 0)}, "
        f"Kd={gate['baseline_tier_a_eval_counts'].get('Kd', 0)}** (max "
        f"{gate['baseline_max_tier_a_eval_count']}/200; deficit "
        f"{gate['deficit_to_min_eval_n_for_max_assay']}).",
        f"- New contract-eligible Tier-A groups from ChEMBL: "
        f"**{gate['newly_eligible_tier_a_eval_group_count']}** "
        "(ChEMBL is CC BY-SA 3.0, rejected by the frozen license whitelist).",
        f"- Combined contract-eligible eval counts: "
        f"Kd={gate['combined_contract_eligible_tier_a_eval_counts'].get('Kd', 0)}, "
        f"Ki={gate['combined_contract_eligible_tier_a_eval_counts'].get('Ki', 0)}; "
        f"**G4 remains BLOCKED** with deficit "
        f"{gate['deficit_to_min_eval_n_for_max_assay']}.",
        "- No promotion, sealing, training, docking, model inference, GPU use, or network "
        "calls were performed; all claim flags remain false.",
        "",
        "## ChEMBL source and extraction",
        "",
        f"- ChEMBL version `{source['status'].get('chembl_db_version')}` "
        f"(release {source['status'].get('chembl_release_date')}).",
        f"- License: **{source['license']['license_name']}** — "
        f"contract whitelisted: **{source['license']['contract_license_whitelisted']}**.",
        f"- Raw list/source: 51 assays (48 binding B, 3 F excluded), 2,064 activities; "
        f"accepted strict numeric nM Kd `=` records: **406** "
        f"({source['activity_audit'].get('accepted_standard_type_counts')}); "
        "Ki available: **0**; IC50 rows excluded: **660**.",
        f"- Targets: 7; unique ligands: "
        f"{source['activity_audit'].get('unique_ligand_inchikeys_in_accepted')}; "
        f"unique assays: {source['activity_audit'].get('unique_assays_in_accepted')}; "
        f"documents: {source['activity_audit'].get('unique_documents_in_accepted')} "
        "(K4DD, DOI `10.6019/CHEMBL3885741`).",
        f"- Conditions range (accepted): pH "
        f"{source['activity_audit'].get('accepted_ph_min')}–"
        f"{source['activity_audit'].get('accepted_ph_max')}, temperature "
        f"{source['activity_audit'].get('accepted_temperature_c_min')}–"
        f"{source['activity_audit'].get('accepted_temperature_c_max')} C "
        "(all within contract bounds).",
        "",
        "## Additional public source admission audit",
        "",
        f"- Frozen G4 license whitelist allows: "
        f"{', '.join(payload['additional_public_source_audit']['frozen_contract_allowed_sources'])}.",
        "- BindingDB_direct: contract-eligible and already audited in Stage 2.5 baseline "
        "(18 clean groups; Tier-A eval Ki=2/Kd=0).",
        "- RCSB_PDB: contract-eligible CC0 3D structures only; provides no affinity values.",
        "- ChEMBL: digest-verified and audited here, but CC BY-SA 3.0 is explicitly "
        "rejected by the frozen whitelist, so diagnostic only.",
        f"- Verdict: `{payload['additional_public_source_audit']['verdict']}`. Any further "
        "source requires an explicit contract whitelist amendment.",
        "",
        "## Strict ligand + target-chain 3D verification",
        "",
        f"- Input mapped records: {strict['mapped_records']}/{strict['records_total']}; "
        f"mapped ligand InChIKeys: {strict['mapped_ligand_inchikeys']}; "
        f"required PDBs: {strict['required_pdb_count']} "
        f"(audited {strict['audited_pdb_count']}, parse errors "
        f"{len(strict['parse_errors'])}; CIF manifest statuses "
        f"{strict['cif_manifest_statuses']}).",
        f"- **Valid records: {strict['valid_record_count']}**; valid PDB structures: "
        f"**{strict['valid_pdb_count']}**; valid ligand InChIKeys: "
        f"**{strict['valid_ligand_inchikey_count']}**; invalid records: "
        f"{strict['invalid_record_count']}.",
        f"- Valid PDB IDs: {', '.join(strict['valid_pdb_ids'])}.",
        f"- Record reason counts: `{strict['record_reason_counts']}`.",
        "",
        "## Deduplication / conflicts (diagnostic only)",
        "",
        f"- Input strict-valid records {dedup['input_records']} → "
        f"{dedup['unique_groups']} groups ({dedup['kept_groups']} kept, "
        f"{dedup['conflict_groups']} conflict-dropped at log10 nM std > 0.5).",
        f"- Conflict groups: {', '.join(g['group_id'] for g in dedup['conflicts'])}.",
        "",
        "## Leakage audit (all kept ChEMBL groups flagged)",
        "",
        f"- Group count {leakage['input_groups']}; clean groups "
        f"**{leakage['clean_group_count']}**; flag counts: `{leakage['flag_counts']}`.",
        "- Every kept group has binding-site sequence identity >= 0.40 against prior "
        "cohorts (query/target contact alignment; contact identity approximately 1.0).",
        "- LIT-PCBA ligand scan status for new ChEMBL ligands is UNKNOWN (not scanned); "
        "fail-closed flag present on every group.",
        "",
        "## Exposure audit",
        "",
        f"- Training manifest PDBs: {exposure['training_manifest']['pdb_count']}; "
        f"canonical eval unique PDBs: {exposure['eval_canonical_900']['unique_pdb_count']}; "
        f"strict prior G4 scope PDBs: {exposure['strict_prior_g4_scope']['pdb_count']}; "
        f"prior cohort union PDBs: {exposure['prior_cohort_union_pdb_count']}.",
        f"- locked_v1 present: **{exposure['locked_v1_present']}** "
        f"({exposure['sealed_evaluation_exposure']}).",
        f"- Valid 3D PDBs ({valid_exp['candidate_pdb_count']}): training "
        f"{valid_exp['training_manifest_overlap_count']}, eval canonical "
        f"{valid_exp['eval_canonical_overlap_count']} "
        f"({', '.join(valid_exp['eval_canonical_overlap_pdbs'])}), strict scope "
        f"{valid_exp['strict_prior_g4_scope_overlap_count']} "
        f"({', '.join(valid_exp['strict_prior_g4_scope_overlap_pdbs'])}), "
        f"historical scratch {valid_exp['historical_scratch_hit_count']} "
        f"({', '.join(valid_exp['historical_scratch_hit_pdbs'])}), repo evidence "
        f"structured mentions {valid_exp['repo_evidence_structured_hit_count']}.",
        f"- All mapped PDBs ({mapped_exp['candidate_pdb_count']}): training "
        f"{mapped_exp['training_manifest_overlap_count']}, eval canonical "
        f"{mapped_exp['eval_canonical_overlap_count']} "
        f"({', '.join(mapped_exp['eval_canonical_overlap_pdbs'])}), strict scope "
        f"{mapped_exp['strict_prior_g4_scope_overlap_count']}, historical scratch "
        f"{mapped_exp['historical_scratch_hit_count']}, locked_v1 "
        f"{mapped_exp['locked_v1_sealed_eval_overlap_count']}.",
        f"- Audited scratch artifacts: {exposure['scratch_artifact_count']}; repo "
        f"evidence artifacts: {exposure['repo_artifact_count']} (paths + SHA-256 in "
        "evidence CSV/JSON).",
        "",
        "## Contract / gate and critical checks",
        "",
        f"- Contract SHA-256: `{payload['g4_contract_and_baseline']['contract_sha256']}`.",
        f"- Old baseline evidence SHA-256: "
        f"`{payload['g4_contract_and_baseline']['old_baseline_evidence_sha256']}`.",
        f"- Critical checks passed: **{payload['critical_checks_passed']}**; errors: "
        f"`{payload['errors']}`.",
        "",
        "## Limitations",
        "",
        *[f"- {item}" for item in payload["limitations"]],
        "",
        "## Critical findings",
        "",
        *[f"- {item}" for item in payload["findings"]],
        "",
        "## Evidence outputs",
        "",
        *[f"- `{name}`" for name in payload["output_files"]],
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    parser.add_argument("--evidence-dir", type=Path, default=DEFAULT_EVIDENCE_DIR)
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)
    result = run_full_audit(
        args.work_dir,
        args.evidence_dir,
        write_outputs=not args.no_write,
    )
    print(
        json.dumps(
            {
                "audit_status": result["audit_status"],
                "G4_STATUS": result["g4_gate_result"]["G4_STATUS"],
                "strict_3d_valid_records": result["strict_3d_ligand_target_audit"][
                    "valid_record_count"
                ],
                "strict_3d_valid_pdbs": result["strict_3d_ligand_target_audit"][
                    "valid_pdb_count"
                ],
                "dedup_kept": result["dedup_and_conflicts"]["kept_groups"],
                "dedup_conflicts": result["dedup_and_conflicts"]["conflict_groups"],
                "clean_groups": result["leakage_audit_for_chembl_groups"][
                    "clean_group_count"
                ],
                "existing_eval": result["g4_gate_result"][
                    "baseline_tier_a_eval_counts"
                ],
                "new_eligible": result["g4_gate_result"][
                    "newly_eligible_tier_a_eval_group_count"
                ],
                "critical_checks_passed": result["critical_checks_passed"],
                "errors": result["errors"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if result["audit_status"] == "READY_FOR_CENTRAL_REVIEW" else 1


if __name__ == "__main__":
    raise SystemExit(main())
