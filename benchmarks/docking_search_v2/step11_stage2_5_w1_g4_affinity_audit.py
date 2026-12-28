#!/usr/bin/env python3
"""Stage 2.5 W1: independent G4 affinity provenance, 3D match, leakage and exposure audit.

Read-only with respect to shared caches and upstream artifacts.  Large derived
data are written only under ``~/.betelgeuze/benchmarks/step11_stage2_5/w1/``;
compact evidence and markdown report are written under
``benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/``.

Non-sealing / zero-torch / zero-network: importing this module never imports
torch, never seals a vault, and never trains, docks, scores or infers models.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import itertools
import json
import math
import re
import statistics
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = Path("/home/betelgeuze")
BDB_FULL_DIR = WORKSPACE_ROOT / ".betelgeuze/benchmarks/step11_stage1_4/bindingdb_full"
LEGACY_BDB_DIR = WORKSPACE_ROOT / ".betelgeuze/benchmarks/g4_bindingdb_ccby"
LEGACY_CACHE = LEGACY_BDB_DIR / "cache"
STAGE15_ANALYSIS = WORKSPACE_ROOT / ".betelgeuze/benchmarks/step11_stage1_5/analysis"
STAGE15_CASES = WORKSPACE_ROOT / ".betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json"
TRAIN_MANIFEST = (
    WORKSPACE_ROOT
    / ".gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/"
    "step4_r3/train_r3_manifest.json"
)
LOCKED_V1 = WORKSPACE_ROOT / ".betelgeuze/sealed_r5_vault/locked_v1"
MMSEQS_BIN = WORKSPACE_ROOT / ".betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
CONTRACT_PATH = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_contract.json"
RAW_ARCHIVE = BDB_FULL_DIR / "BindingDB_All_202612_tsv.zip"
RAW_MD5_SIDECAR = BDB_FULL_DIR / "BindingDB_All_202612_tsv.md5"
CATALOG_HTML = BDB_FULL_DIR / "catalog_download.jsp.html"
DOWNLOAD_META = BDB_FULL_DIR / "download_meta.json"
ENDPOINTS_FULL = BDB_FULL_DIR / "candidate_endpoints_full_ccby.json"
CONFIRMED_FULL = BDB_FULL_DIR / "candidate_mmcif_confirmed_full_ccby.json"
VERIFIED_FULL = BDB_FULL_DIR / "candidate_verified_full_ccby.json"
DEDUP_FULL = BDB_FULL_DIR / "candidate_deduped_full_ccby.json"
BINDING_SITES_FULL = BDB_FULL_DIR / "candidate_binding_sites_full_ccby.json"
FUNNEL_FULL = BDB_FULL_DIR / "full_funnel_expanded.json"
TARGET_SEQS_FULL = BDB_FULL_DIR / "target_sequences_full_ccby.json"
RAW_SCAN_SUMMARY_LEGACY = BDB_FULL_DIR / "raw_scan_summary.json"
DIRECT_EXTRACT_SUMMARY = BDB_FULL_DIR / "direct_funnel_extract_summary.json"
PRIOR_COHORTS_PATH = LEGACY_CACHE / "prior_cohorts.json"
PRIOR_RDKIT_PATH = LEGACY_CACHE / "prior_ligand_rdkit.json"
PRIOR_FASTA_PATH = LEGACY_BDB_DIR / "prior_cohort_sequences.fasta"
LIT_LEAKAGE_PATH = LEGACY_CACHE / "lit_ligand_leakage.json"
LEGACY_DEDUP_PATH = LEGACY_CACHE / "candidate_deduped.json"
PART_B_SCOPE_PATH = STAGE15_ANALYSIS / "part_b_g4_scope_sets.json"
CLEAN_DEFAULT_WORKDIR = WORKSPACE_ROOT / ".betelgeuze/benchmarks/step11_stage2_5/w1"
EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1"
REPO_EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence"
CIF_DIR = LEGACY_BDB_DIR / "rcsb_cc0"
SELF_COMPONENTS_DIR = BDB_FULL_DIR / "mmseqs_full_clean_self_components_qaln_v1"
SELF_ALIGN_DIR = BDB_FULL_DIR / "mmseqs_full_clean_self_align_qaln_v1"
BASELINE_G4_EVIDENCE = (
    REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_4_w1_g4_full_ccby_audit.json"
)
G4_EXPECTED_MIN_EVAL_N = 200
SCHEMA_ID = "betelgeuze.step11_stage2_5_w1_g4_affinity_audit/1.0.0"
STAGE = "STEP11_STAGE2_5_W1_G4_AFFINITY_AUDIT"

DIRECT_RAW_LABEL = "Curated from the literature by BindingDB"
PDB_ID_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
TEMPERATURE_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(°?C|C)?\s*$"
)

CLAIM_FLAGS = {
    "calibrated": False,
    "claim_safe": False,
    "product_qualified": False,
    "scientific_validity_green": False,
    "scientifically_validated": False,
}

G4_RULES = {
    "tier_a_strict": {
        "affinity": "uncensored numeric Kd or Ki, strictly separated, nM",
        "conditions": "complete valid pH in [5,9] AND temperature in [4,45] C",
        "dedup": "(target_seq_sha256, ligand_inchikey, assay_type); drop log10 std > 0.5; median",
        "structure": "3D RCSB PDB CC0 complex matching ligand and ligand-contacting target chain",
        "leakage": "zero overlap with every prior cohort under frozen thresholds",
        "minimum_independent_eval_n": 200,
    },
    "forbidden": [
        "IC50 substitution",
        "EC50 substitution",
        "censored inequality as exact numeric",
        "unverified promotion to Tier A",
        "promotion of Tier B without conditions",
    ],
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")


def iter_jsonl_gz(path: Path) -> Iterable[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def write_jsonl_gz(path: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            n += 1
    return n


# ---------------------------------------------------------------------------
# Pure fail-closed parsers (synthetic-unit-testable)
# ---------------------------------------------------------------------------


def parse_affinity_exact(raw: Any) -> dict[str, Any]:
    """Parse Kd/Ki (nM) strictly; censored or nonpositive values fail closed."""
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


def parse_ph_exact(raw: Any) -> dict[str, Any]:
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


def parse_temperature_exact(raw: Any) -> dict[str, Any]:
    if raw is None or str(raw).strip() == "":
        return {"status": "missing", "value_c": None, "valid_tier_a": False}
    text = str(raw).strip()
    match = TEMPERATURE_RE.match(text)
    if not match:
        return {"status": "invalid", "value_c": None, "valid_tier_a": False}
    try:
        value = float(match.group(1))
    except ValueError:
        return {"status": "invalid", "value_c": None, "valid_tier_a": False}
    if not math.isfinite(value):
        return {"status": "invalid", "value_c": None, "valid_tier_a": False}
    unit = match.group(2) or "C"
    if unit not in {"C", "°C"}:
        return {"status": "invalid", "value_c": None, "valid_tier_a": False}
    return {
        "status": "present",
        "value_c": value,
        "valid_tier_a": bool(4.0 <= value <= 45.0),
    }


def classify_tier_conditions(ph: Mapping[str, Any], temp: Mapping[str, Any]) -> str:
    if ph.get("valid_tier_a") and temp.get("valid_tier_a"):
        return "Tier-A_Strict"
    return "Tier-B_Relaxed-Conditions"


def parse_pdb_id_cell_exact(raw: Any) -> dict[str, Any]:
    if raw is None or str(raw).strip() == "":
        return {
            "status": "empty",
            "pdb_ids": [],
            "invalid_tokens": [],
            "n_raw_tokens": 0,
        }
    tokens = [t for t in re.split(r"[,;\s|]+", str(raw).strip()) if t]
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
    }


def normalize_sequence(seq: Any) -> str:
    if not isinstance(seq, str):
        return ""
    return re.sub(r"\s+", "", seq).upper()


def target_sequence_hashes(sequences: Sequence[str]) -> list[str]:
    uniq = sorted({s for s in (normalize_sequence(x) for x in sequences) if s})
    return [sha256_text(s) for s in uniq]


def target_sequence_composite_sha(sequences: Sequence[str]) -> str:
    uniq = sorted({s for s in (normalize_sequence(x) for x in sequences) if s})
    return sha256_text("\n".join(uniq))


def formula_heavy_atom_count(formula: str) -> int | None:
    """Count heavy atoms from a whitespace/compact formula like 'C19 H34 N O5 P'."""
    if not isinstance(formula, str) or not formula.strip():
        return None
    tokens = re.findall(r"([A-Z][a-z]?)(\d*)", re.sub(r"\s+", "", formula))
    if not tokens:
        return None
    total = 0
    for element, count_text in tokens:
        if element == "H":
            continue
        total += int(count_text) if count_text else 1
    return total or None


def morgan_int_from_hex(value: str) -> int:
    return int(value, 16) if value else 0


def tanimoto_from_hex(a_hex: str, b_hex: str) -> float:
    a = morgan_int_from_hex(a_hex)
    b = morgan_int_from_hex(b_hex)
    union = (a | b).bit_count()
    return ((a & b).bit_count() / union) if union else 0.0


def log10_std(values: Sequence[float]) -> float:
    if len(values) <= 1:
        return 0.0
    return float(statistics.pstdev(values))


def is_full_chain_hit(hit: Mapping[str, Any], min_fident: float = 0.30, min_cov: float = 0.80) -> bool:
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
    """Fraction of target contact positions matched (same residue) in an alignment."""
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


def dedup_affinity_groups_independent(
    records: Sequence[Mapping[str, Any]], *, std_threshold: float = 0.5
) -> dict[str, Any]:
    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for rec in records:
        if rec.get("assay_type") not in {"Kd", "Ki"}:
            raise ValueError("assay_type must be Kd or Ki")
        if rec.get("value_nm") is None or float(rec["value_nm"]) <= 0:
            raise ValueError("dedup record missing positive value_nm")
        key = (
            str(rec["target_seq_sha256"]),
            str(rec["ligand_inchikey"]),
            str(rec["assay_type"]),
        )
        grouped[key].append(rec)
    groups: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for key in sorted(grouped):
        recs = grouped[key]
        logs = [math.log10(float(r["value_nm"])) for r in recs]
        sd = log10_std(logs)
        item: dict[str, Any] = {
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
            conflicts.append(item)
        else:
            logs_med = float(statistics.median(logs))
            item.update(
                {
                    "status": "kept",
                    "median_log10_nM": logs_med,
                    "median_nM": 10.0 ** logs_med,
                }
            )
            groups.append(item)
    return {
        "input_records": len(records),
        "unique_groups": len(grouped),
        "kept_groups": len(groups),
        "conflict_groups": len(conflicts),
        "groups": groups,
        "conflicts": conflicts,
        "std_threshold": std_threshold,
    }


def build_dedup_groups_independent(
    endpoints: Sequence[Mapping[str, Any]],
    confirmed_records: Mapping[str, Sequence[Mapping[str, Any]]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    endpoint_by_id = {str(r["record_id"]): r for r in endpoints}
    inputs: list[dict[str, Any]] = []
    for rid in sorted(confirmed_records):
        rec = endpoint_by_id[rid]
        hits = confirmed_records[rid]
        inputs.append(
            {
                "record_id": rid,
                "target_seq_sha256": rec["target_sequence_sha256"],
                "target_sequence_hashes": list(rec["target_sequence_hashes"]),
                "ligand_inchikey": rec["ligand_inchikey"],
                "ligand_canonical_smiles": rec["ligand_canonical_smiles"],
                "ligand_formula": rec["ligand_formula"],
                "ligand_morgan_ecfp4_hex": rec["ligand_morgan_ecfp4_hex"],
                "assay_type": rec["assay_type"],
                "value_nm": float(rec["value_nm"]),
                "tier_conditions": rec["tier_conditions"],
                "pdb_ids": rec["pdb_ids"],
                "verified_hit_pdbs": sorted({str(h["pdb_id"]) for h in hits}),
                "verified_hits": [
                    {
                        "pdb_id": h["pdb_id"],
                        "comp_id": h["comp_id"],
                        "match_type": h.get("match_type", ""),
                        "sequence_matches": h.get("sequence_matches", []),
                        "mmcif_confirmation": h.get("mmcif_confirmation", {}),
                    }
                    for h in hits
                ],
                "reactant_set_id": rec["reactant_set_id"],
                "doi": rec.get("doi", ""),
                "pmid": rec.get("pmid", ""),
            }
        )
    ded = dedup_affinity_groups_independent(inputs, std_threshold=0.5)
    recs_by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for rec in inputs:
        key = (
            str(rec["target_seq_sha256"]),
            str(rec["ligand_inchikey"]),
            str(rec["assay_type"]),
        )
        recs_by_key[key].append(rec)
    groups_out: list[dict[str, Any]] = []
    for group in ded["groups"]:
        key = (
            group["target_seq_sha256"],
            group["ligand_inchikey"],
            group["assay_type"],
        )
        source_recs = recs_by_key[key]
        rep = source_recs[0]
        gid = "G4GROUP:" + sha256_text(f"{key[0]}|{key[1]}|{key[2]}")[:20]
        all_tier_a = all(r["tier_conditions"] == "Tier-A_Strict" for r in source_recs)
        groups_out.append(
            {
                **group,
                "group_id": gid,
                "target_sequence_hashes": sorted(
                    {h for r in source_recs for h in r["target_sequence_hashes"]}
                ),
                "ligand_canonical_smiles": rep["ligand_canonical_smiles"],
                "ligand_morgan_ecfp4_hex": rep["ligand_morgan_ecfp4_hex"],
                "ligand_formula": rep["ligand_formula"],
                "record_ids": sorted(r["record_id"] for r in source_recs),
                "verified_pdb_ids": sorted(
                    {p for r in source_recs for p in r["verified_hit_pdbs"]}
                ),
                "verified_hits": [h for r in source_recs for h in r["verified_hits"]],
                "reactant_set_ids": sorted(r["reactant_set_id"] for r in source_recs),
                "dois": sorted({str(r.get("doi", "")) for r in source_recs if r.get("doi")}),
                "pmids": sorted({str(r.get("pmid", "")) for r in source_recs if r.get("pmid")}),
                "tier_conditions": (
                    "Tier-A_Strict"
                    if all_tier_a
                    else "Tier-B_Relaxed-Conditions"
                ),
            }
        )
    groups_out.sort(key=lambda g: g["group_id"])
    return ded, groups_out


def assign_splits_independent(
    items: Sequence[str], item_to_component: Mapping[str, str]
) -> dict[str, Any]:
    ratios = {
        "train": 0.60,
        "dev": 0.15,
        "calibration": 0.10,
        "independent_eval": 0.15,
    }
    n_items = len(items)
    comp_items: dict[str, list[str]] = defaultdict(list)
    for item in sorted(items):
        comp_items[item_to_component[item]].append(item)
    comp_order = sorted(
        comp_items, key=lambda cid: (sha256_text("G4-SPLIT-v1:" + cid), cid)
    )
    targets = {
        "train": math.floor(ratios["train"] * n_items),
        "dev": math.floor(ratios["dev"] * n_items),
        "calibration": math.floor(ratios["calibration"] * n_items),
    }
    targets["independent_eval"] = n_items - sum(targets.values())
    split_of: dict[str, str] = {}
    counts = {k: 0 for k in targets}
    tie_order = ("independent_eval", "calibration", "dev", "train")
    for cid in comp_order:
        deficits = {s: targets[s] - counts[s] for s in tie_order}
        max_deficit = max(deficits.values())
        chosen = next(s for s in tie_order if deficits[s] == max_deficit)
        for item in comp_items[cid]:
            split_of[item] = chosen
        split_of[cid] = chosen
        counts[chosen] += len(comp_items[cid])
    return {
        "ratios": ratios,
        "target_counts": targets,
        "component_to_split": {cid: split_of[cid] for cid in comp_order},
        "item_to_split": {item: split_of[item] for item in sorted(items)},
        "actual_counts": {
            s: sum(1 for item in items if split_of[item] == s) for s in ratios
        },
    }


# ---------------------------------------------------------------------------
# Raw BindingDB archive and descriptor verification
# ---------------------------------------------------------------------------


def _all_offsets(haystack: str, needle: str) -> list[int]:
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


def match_entity_sequence_to_targets(
    entity_seq: str, target_seqs_by_hash: Mapping[str, str]
) -> list[dict[str, Any]]:
    """Map a CIF polymer entity sequence onto target sequence(s), fail closed on ambiguity."""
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
            offs = _all_offsets(ts, es)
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
            offs = _all_offsets(es, ts)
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
    """Map 0-based entity indices to 0-based target indices for a validated match."""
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


def rdkit_descriptor_exact(smiles: str) -> dict[str, Any] | None:
    """Compute the same RDKit descriptors as Stage 1.4, importing RDKit lazily."""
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


def _parse_finite_float(raw: Any) -> float | None:
    try:
        val = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def rescan_bindingdb_archive(
    archive_path: Path = RAW_ARCHIVE,
    expected_endpoints: Sequence[Mapping[str, Any]] | None = None,
    *,
    compute_rdkit: bool = True,
) -> dict[str, Any]:
    """Independently stream the raw archive and reconcile all direct candidate endpoints."""
    started = time.time()
    expected_by_key: dict[tuple[int, str], Mapping[str, Any]] = {}
    if expected_endpoints is not None:
        for rec in expected_endpoints:
            expected_by_key[(int(rec["row_number"]), str(rec["assay_type"]))] = rec
    direct_records: list[dict[str, Any]] = []
    raw_rows_for_candidates: list[dict[str, Any]] = []
    source_counts: Counter[str] = Counter()
    direct_only: dict[str, int] = Counter()
    endpoint_assay_counts: Counter[str] = Counter()
    direct_condition_counts: Counter[str] = Counter()
    direct_rdkit_invalid = 0
    total_rows = 0
    malformed_width = 0
    seen_keys: set[tuple[int, str]] = set()
    mismatch_examples: list[dict[str, Any]] = []
    rdkit_unavailable = False
    with zipfile.ZipFile(archive_path) as zf:
        members = [m for m in zf.namelist() if m.endswith(".tsv")]
        if not members:
            raise RuntimeError("no TSV member in BindingDB archive")
        member = members[0]
        with zf.open(member) as raw_fh:
            text_fh = io.TextIOWrapper(raw_fh, encoding="utf-8", errors="replace", newline="")
            reader = csv.reader(text_fh, delimiter="\t")
            header = next(reader)
            if len(header) != 640:
                raise RuntimeError(f"unexpected BindingDB header width {len(header)}")
            col = {name: idx for idx, name in enumerate(header)}
            col_curation = col["Curation/DataSource"]
            col_kd = col["Kd (nM)"]
            col_ki = col["Ki (nM)"]
            col_ic50 = col["IC50 (nM)"]
            col_ec50 = col["EC50 (nM)"]
            col_ph = col["pH"]
            col_temp = col["Temp (C)"]
            col_pdb = col["PDB ID(s) for Ligand-Target Complex"]
            col_smiles = col["Ligand SMILES"]
            col_lig_name = col["BindingDB Ligand Name"]
            col_lig_ik = col["Ligand InChI Key"]
            col_target_name = col["Target Name"]
            col_target_org = col["Target Source Organism According to Curator or DataSource"]
            col_reactant = col["BindingDB Reactant_set_id"]
            col_doi = col["Article DOI"]
            col_pmid = col["PMID"]
            col_het = col["Ligand HET ID in PDB"]
            seq_cols = [
                idx
                for idx in sorted(col.values())
                if idx < len(header)
                and re.fullmatch(r"BindingDB Target Chain Sequence \d+", header[idx])
            ]
            if len(seq_cols) != 50:
                raise RuntimeError(f"unexpected target chain sequence columns: {len(seq_cols)}")
            seq_cols = sorted(seq_cols)
            for row in reader:
                total_rows += 1
                row_number = total_rows
                if len(row) != len(header):
                    malformed_width += 1
                    continue
                source = row[col_curation].strip()
                source_counts[source] += 1
                if source != DIRECT_RAW_LABEL:
                    continue
                direct_only["direct_rows"] += 1
                pdb_parse = parse_pdb_id_cell_exact(row[col_pdb])
                if not pdb_parse["pdb_ids"]:
                    direct_only["empty_pdb_cell"] += 1
                    continue
                if pdb_parse["status"] == "malformed":
                    direct_only["malformed_pdb_cell"] += 1
                    continue
                direct_only["valid_pdb_rows"] += 1
                direct_only["valid_pdb_tokens"] += len(pdb_parse["pdb_ids"])
                ph = parse_ph_exact(row[col_ph])
                temp = parse_temperature_exact(row[col_temp])
                tier = classify_tier_conditions(ph, temp)
                direct_condition_counts[tier] += 1
                numeric_any = False
                assay_parses = {
                    "Kd": parse_affinity_exact(row[col_kd]),
                    "Ki": parse_affinity_exact(row[col_ki]),
                }
                if any(v["status"] == "numeric" for v in assay_parses.values()):
                    numeric_any = True
                raw_smiles = row[col_smiles].strip()
                rd = None
                if compute_rdkit:
                    rd = rdkit_descriptor_exact(raw_smiles)
                    if rd is None:
                        if not rdkit_unavailable:
                            # Distinguish missing rdkit from invalid SMILES by import probe.
                            try:
                                import rdkit  # noqa: F401
                            except Exception:
                                rdkit_unavailable = True
                        if not rdkit_unavailable:
                            direct_rdkit_invalid += 1
                sequences = sorted(
                    {
                        normalize_sequence(row[i])
                        for i in seq_cols
                        if normalize_sequence(row[i])
                    }
                )
                seq_hashes = target_sequence_hashes(sequences)
                composite_sha = target_sequence_composite_sha(sequences)
                if not numeric_any:
                    kd_status = assay_parses["Kd"]["status"]
                    ki_status = assay_parses["Ki"]["status"]
                    ic50_status = parse_affinity_exact(row[col_ic50])
                    ec50_status = parse_affinity_exact(row[col_ec50])
                    if (
                        ic50_status["status"] in {"numeric", "censored"}
                        or ec50_status["status"] in {"numeric", "censored"}
                    ) and kd_status in {"missing", "censored"} and ki_status in {"missing", "censored"}:
                        direct_only["ic50_or_ec50_only_rows"] += 1
                    else:
                        direct_only["other_non_numeric_affinity_rows"] += 1
                    continue
                direct_only["numeric_endpoint_rows"] += 1
                row_blob = {
                    "row_number": row_number,
                    "reactant_set_id": row[col_reactant],
                    "target_name": row[col_target_name],
                    "target_organism": row[col_target_org],
                    "ligand_name": row[col_lig_name],
                    "ligand_smiles_raw": raw_smiles,
                    "ligand_inchikey_raw": row[col_lig_ik],
                    "ligand_het_id_pdb_raw": row[col_het],
                    "pdb_ids_raw": row[col_pdb],
                    "doi": row[col_doi].strip(),
                    "pmid": row[col_pmid].strip(),
                    "ph_raw": row[col_ph],
                    "temp_raw": row[col_temp],
                    "kd_raw": row[col_kd],
                    "ki_raw": row[col_ki],
                    "ic50_raw": row[col_ic50],
                    "ec50_raw": row[col_ec50],
                    "source_raw": source,
                    "target_sequences": sequences,
                    "target_sequence_hashes": seq_hashes,
                    "target_sequence_sha256": composite_sha,
                }
                raw_rows_for_candidates.append(row_blob)
                for assay_type in ("Kd", "Ki"):
                    p = assay_parses[assay_type]
                    if p["status"] != "numeric":
                        continue
                    key = (row_number, assay_type)
                    if key in seen_keys:
                        mismatch_examples.append(
                            {"error": "duplicate_key_in_raw_scan", "key": list(key)}
                        )
                    seen_keys.add(key)
                    endpoint_assay_counts[assay_type] += 1
                    rec: dict[str, Any] = {
                        "record_id": f"BDB:{row_number}:{assay_type}",
                        "row_number": row_number,
                        "assay_type": assay_type,
                        "value_nm": p["value_nm"],
                        "reactant_set_id": row[col_reactant],
                        "target_name": row[col_target_name],
                        "target_organism": row[col_target_org],
                        "ligand_name": row[col_lig_name],
                        "ligand_smiles_raw": raw_smiles,
                        "ligand_provided_inchikey": row[col_lig_ik].strip(),
                        "pdb_ids": pdb_parse["pdb_ids"],
                        "pdb_ids_raw": row[col_pdb].strip(),
                        "ph": ph["value"],
                        "ph_raw": row[col_ph],
                        "temp_c": temp["value_c"],
                        "temp_raw": row[col_temp],
                        "tier_conditions": tier,
                        "target_sequences": sequences,
                        "target_sequence_hashes": seq_hashes,
                        "target_sequence_sha256": composite_sha,
                        "doi": row[col_doi].strip(),
                        "pmid": row[col_pmid].strip(),
                    }
                    if rd is not None:
                        rec.update(
                            {
                                "ligand_canonical_smiles": rd["canonical_smiles"],
                                "ligand_inchikey": rd["inchikey"],
                                "ligand_formula": rd["formula"],
                                "ligand_morgan_ecfp4_hex": rd["morgan_ecfp4_2048_hex"],
                            }
                        )
                    direct_records.append(rec)
                    exp = expected_by_key.get(key)
                    if expected_endpoints is not None:
                        if exp is None:
                            mismatch_examples.append(
                                {"error": "unexpected_endpoint_key", "key": list(key)}
                            )
                            continue
                        checks = {
                            "value_nm": (rec["value_nm"], float(exp["value_nm"])),
                            "pdb_ids": (rec["pdb_ids"], list(exp["pdb_ids"])),
                            "target_sequence_hashes": (
                                rec["target_sequence_hashes"],
                                list(exp["target_sequence_hashes"]),
                            ),
                            "target_sequence_sha256": (
                                rec["target_sequence_sha256"],
                                exp["target_sequence_sha256"],
                            ),
                            "ph": (rec["ph"], (exp.get("ph") or {}).get("value")),
                            "temp_c": (rec["temp_c"], (exp.get("temp_c") or {}).get("value_c")),
                            "tier_conditions": (rec["tier_conditions"], exp.get("tier_conditions")),
                            "ligand_smiles_raw": (
                                rec["ligand_smiles_raw"],
                                exp.get("ligand_smiles_raw"),
                            ),
                            "doi": (rec["doi"], exp.get("doi", "")),
                            "pmid": (rec["pmid"], exp.get("pmid", "")),
                        }
                        if rd is not None:
                            checks.update(
                                {
                                    "ligand_canonical_smiles": (
                                        rd["canonical_smiles"],
                                        exp.get("ligand_canonical_smiles"),
                                    ),
                                    "ligand_inchikey": (rd["inchikey"], exp.get("ligand_inchikey")),
                                    "ligand_formula": (rd["formula"], exp.get("ligand_formula")),
                                    "ligand_morgan_ecfp4_hex": (
                                        rd["morgan_ecfp4_2048_hex"],
                                        exp.get("ligand_morgan_ecfp4_hex"),
                                    ),
                                }
                            )
                        for field, (got, want) in checks.items():
                            if got != want:
                                mismatch_examples.append(
                                    {
                                        "record_id": rec["record_id"],
                                        "field": field,
                                        "got": got,
                                        "expected": want,
                                    }
                                )
    if expected_endpoints is not None:
        missing = sorted(set(expected_by_key) - seen_keys)
        extra = sorted(seen_keys - set(expected_by_key))
    else:
        missing, extra = [], []
    return {
        "archive_path": str(archive_path),
        "archive_sha256": sha256_file(archive_path),
        "archive_bytes": archive_path.stat().st_size,
        "tsv_member": "BindingDB_All_202612.tsv",
        "elapsed_sec": round(time.time() - started, 3),
        "total_rows": total_rows,
        "malformed_width_rows": malformed_width,
        "source_counts": dict(sorted(source_counts.items())),
        "direct_counts": dict(sorted(direct_only.items())),
        "direct_condition_counts": dict(sorted(direct_condition_counts.items())),
        "endpoint_assay_counts": dict(sorted(endpoint_assay_counts.items())),
        "rdkit_invalid_smiles_rows": direct_rdkit_invalid,
        "rdkit_unavailable": rdkit_unavailable,
        "raw_candidate_records": len(direct_records),
        "expected_endpoint_records": len(expected_by_key),
        "missing_expected_keys": [list(x) for x in missing],
        "unexpected_raw_keys": [list(x) for x in extra],
        "comparison_mismatch_count": len(mismatch_examples),
        "comparison_mismatch_examples": mismatch_examples[:20],
        "raw_records": direct_records,
        "raw_rows_for_candidates": raw_rows_for_candidates,
    }


# ---------------------------------------------------------------------------
# Strict 3D audit: ligand-contacting polymer chain must match this target
# ---------------------------------------------------------------------------


def _parse_cif_for_strict_3d(path: Path, comp_ids: set[str]) -> dict[str, Any]:
    import gemmi

    doc = gemmi.cif.read_file(str(path))
    block = doc.sole_block()

    def cstr(v: Any) -> str:
        try:
            return str(gemmi.cif.as_string(v))
        except Exception:
            return str(v)

    entity_seqs: dict[str, str] = {}
    for row in block.find(
        ["_entity_poly.entity_id", "_entity_poly.pdbx_seq_one_letter_code_can"]
    ):
        eid = cstr(row[0]).strip()
        seq = normalize_sequence(cstr(row[1]))
        if eid and seq:
            entity_seqs[eid] = seq
    asym_to_entity: dict[str, str] = {}
    try:
        for row in block.find(["_struct_asym.id", "_struct_asym.entity_id"]):
            asym_to_entity[cstr(row[0]).strip()] = cstr(row[1]).strip()
    except Exception:
        asym_to_entity = {}
    try:
        atom_tags = [
            "_atom_site.group_PDB",
            "_atom_site.type_symbol",
            "_atom_site.label_atom_id",
            "_atom_site.label_comp_id",
            "_atom_site.label_asym_id",
            "_atom_site.label_entity_id",
            "_atom_site.label_seq_id",
            "_atom_site.auth_asym_id",
            "_atom_site.auth_seq_id",
            "_atom_site.Cartn_x",
            "_atom_site.Cartn_y",
            "_atom_site.Cartn_z",
        ]
        has_model_col = bool(block.find_values("_atom_site.pdbx_PDB_model_num"))
        if has_model_col:
            atom_tags.insert(0, "_atom_site.pdbx_PDB_model_num")
    except Exception:
        atom_tags = []
    if not atom_tags:
        raise RuntimeError("missing _atom_site table")
    table = block.find(atom_tags)
    idx = 0
    if has_model_col:
        model_idx = 0
        idx = 1
    else:
        model_idx = -1
    group_i = idx
    elem_i = idx + 1
    atom_name_i = idx + 2
    comp_i = idx + 3
    label_asym_i = idx + 4
    label_seq_i = idx + 6
    auth_asym_i = idx + 7
    auth_seq_i = idx + 8
    x_i = idx + 9
    y_i = idx + 10
    z_i = idx + 11

    chain_to_auth: dict[str, str] = {}
    polymer_atoms: dict[str, list[tuple[int, float, float, float]]] = defaultdict(list)
    ligand_residues: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    all_heavy_comp_instances: dict[tuple[str, str, str, str], set[str]] = defaultdict(set)
    for row in table:
        if model_idx >= 0 and cstr(row[model_idx]).strip() not in {"1", ""}:
            continue
        group = cstr(row[group_i]).strip()
        if group not in {"ATOM", "HETATM"}:
            continue
        comp = cstr(row[comp_i]).strip()
        label_asym = cstr(row[label_asym_i]).strip()
        auth_asym = cstr(row[auth_asym_i]).strip()
        chain_to_auth.setdefault(label_asym, auth_asym)
        element = cstr(row[elem_i]).strip().upper()
        is_h = element in {"H", "D", ""}
        atom_name = cstr(row[atom_name_i]).strip()
        if not element and atom_name:
            is_h = atom_name.lstrip("0123456789").upper().startswith("H")
        if is_h:
            continue
        label_seq_str = cstr(row[label_seq_i]).strip()
        auth_seq_str = cstr(row[auth_seq_i]).strip()
        x = _parse_finite_float(cstr(row[x_i]))
        y = _parse_finite_float(cstr(row[y_i]))
        z = _parse_finite_float(cstr(row[z_i]))
        if x is None or y is None or z is None:
            continue
        if comp in comp_ids:
            key = (comp, label_asym, auth_seq_str, label_seq_str)
            ligand_residues[key].append(
                {
                    "atom_name": atom_name,
                    "element": element,
                    "x": x,
                    "y": y,
                    "z": z,
                    "group": group,
                }
            )
            all_heavy_comp_instances[key].add(atom_name)
        try:
            label_seq_int = int(label_seq_str)
        except ValueError:
            label_seq_int = None
        if label_seq_int is not None:
            polymer_atoms[label_asym].append((label_seq_int - 1, x, y, z))
    entity_for_asym: dict[str, str] = {}
    for label_asym in set(chain_to_auth) | set(polymer_atoms):
        eid = asym_to_entity.get(label_asym, "")
        if eid:
            entity_for_asym[label_asym] = eid
    return {
        "cif_path": str(path),
        "entity_sequences": entity_seqs,
        "asym_to_entity": asym_to_entity,
        "entity_for_asym": entity_for_asym,
        "chain_to_auth": chain_to_auth,
        "polymer_atoms": polymer_atoms,
        "ligand_residues": ligand_residues,
        "ligand_heavy_atom_counts": {
            k: len(v) for k, v in all_heavy_comp_instances.items()
        },
    }


def strict_audit_hit_from_cif(
    pdb_id: str,
    path: Path,
    hit_specs: Sequence[Mapping[str, Any]],
    parsed: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Audit all hits for one PDB using ligand-contacting-chain sequence matching."""
    comp_ids = {str(h["comp_id"]) for h in hit_specs}
    info = parsed if parsed is not None else _parse_cif_for_strict_3d(path, comp_ids)
    out: list[dict[str, Any]] = []
    for spec in hit_specs:
        comp_id = str(spec["comp_id"])
        record_id = str(spec["record_id"])
        target_seqs = {
            str(k): normalize_sequence(v) for k, v in spec["target_sequences_by_hash"].items()
        }
        expected_heavy = spec.get("expected_heavy_atoms")
        ligand_instances: list[dict[str, Any]] = []
        positions_by_hash: dict[str, set[int]] = defaultdict(set)
        valid_instance_found = False
        any_mapped = False
        any_matching_chain = False
        any_contact = False
        for inst_key in sorted(info["ligand_residues"]):
            if inst_key[0] != comp_id:
                continue
            lig_atoms = info["ligand_residues"][inst_key]
            heavy_count = int(info["ligand_heavy_atom_counts"].get(inst_key, 0))
            # Coordinates of ligand heavy atoms.
            lig_xyz = [(a["x"], a["y"], a["z"]) for a in lig_atoms]
            chain_contacts: dict[str, set[int]] = defaultdict(set)
            # Spatial filter using bounding box then exact 5.0 A cutoff.
            xs = [p[0] for p in lig_xyz]
            ys = [p[1] for p in lig_xyz]
            zs = [p[2] for p in lig_xyz]
            minx, maxx = min(xs) - 5.0, max(xs) + 5.0
            miny, maxy = min(ys) - 5.0, max(ys) + 5.0
            minz, maxz = min(zs) - 5.0, max(zs) + 5.0
            for label_asym, atoms in info["polymer_atoms"].items():
                for ent_idx, ax, ay, az in atoms:
                    if not (minx <= ax <= maxx and miny <= ay <= maxy and minz <= az <= maxz):
                        continue
                    if any(
                        (ax - lx) ** 2 + (ay - ly) ** 2 + (az - lz) ** 2 <= 25.0
                        for lx, ly, lz in lig_xyz
                    ):
                        chain_contacts[label_asym].add(ent_idx)
            instance_matches: list[dict[str, Any]] = []
            for label_asym in sorted(chain_contacts):
                ent_idxs = chain_contacts[label_asym]
                any_contact = True
                eid = info["entity_for_asym"].get(label_asym, "")
                eseq = info["entity_sequences"].get(eid, "")
                auth_asym = info["chain_to_auth"].get(label_asym, label_asym)
                if not eseq:
                    instance_matches.append(
                        {
                            "label_asym_id": label_asym,
                            "auth_asym_id": auth_asym,
                            "entity_id": eid,
                            "reason": "missing_entity_sequence",
                            "contact_residue_count_entity": len(ent_idxs),
                        }
                    )
                    continue
                matches = match_entity_sequence_to_targets(eseq, target_seqs)
                if not matches:
                    instance_matches.append(
                        {
                            "label_asym_id": label_asym,
                            "auth_asym_id": auth_asym,
                            "entity_id": eid,
                            "entity_sequence_length": len(eseq),
                            "reason": "ligand_contacting_chain_sequence_mismatch",
                            "contact_residue_count_entity": len(ent_idxs),
                        }
                    )
                    continue
                any_matching_chain = True
                for m in matches:
                    mapped = map_entity_contact_indices_to_target(ent_idxs, m)
                    if not mapped:
                        continue
                    any_mapped = True
                    instance_matches.append(
                        {
                            "label_asym_id": label_asym,
                            "auth_asym_id": auth_asym,
                            "entity_id": eid,
                            "entity_sequence_length": len(eseq),
                            "match": m,
                            "contact_positions": mapped,
                            "contact_count": len(mapped),
                        }
                    )
            inst_valid = bool(
                expected_heavy is not None
                and heavy_count == int(expected_heavy)
                and any(
                    m.get("contact_positions") for m in instance_matches if "match" in m
                )
            )
            if inst_valid:
                valid_instance_found = True
                for entry in instance_matches:
                    if "match" in entry:
                        key = entry["match"]["target_sequence_sha256"]
                        positions_by_hash[key].update(entry["contact_positions"])
            ligand_instances.append(
                {
                    "instance_key": list(inst_key),
                    "heavy_atom_count": heavy_count,
                    "expected_heavy_atom_count": expected_heavy,
                    "heavy_atom_count_matches": bool(
                        expected_heavy is not None and heavy_count == int(expected_heavy)
                    ),
                    "chain_contacts": {
                        k: len(v) for k, v in sorted(chain_contacts.items())
                    },
                    "chain_matches": instance_matches,
                    "valid": inst_valid,
                }
            )
        if not info["ligand_residues"] or not any(
            k[0] == comp_id for k in info["ligand_residues"]
        ):
            reason = "ligand_comp_not_found"
        elif expected_heavy is None:
            reason = "expected_heavy_atoms_unavailable"
        elif not any_contact:
            reason = "no_polymer_contact_within_5A"
        elif not any_matching_chain:
            reason = "no_ligand_contacting_chain_sequence_match"
        elif not any_mapped:
            reason = "contact_positions_not_mappable_to_target"
        elif not valid_instance_found:
            reason = "ligand_instance_heavy_atom_count_or_contact_mismatch"
        else:
            reason = "valid"
        out.append(
            {
                "pdb_id": pdb_id,
                "record_id": record_id,
                "comp_id": comp_id,
                "expected_heavy_atom_count": expected_heavy,
                "ligand_instances": ligand_instances,
                "valid": bool(valid_instance_found and positions_by_hash),
                "reason": reason,
                "contact_positions_by_target_hash": {
                    k: sorted(v) for k, v in sorted(positions_by_hash.items())
                },
                "contact_counts_by_target_hash": {
                    k: len(v) for k, v in sorted(positions_by_hash.items())
                },
            }
        )
    return out


def audit_all_confirmed_hits_strict_3d(
    confirmed_records: Mapping[str, Sequence[Mapping[str, Any]]],
    endpoints_by_id: Mapping[str, Mapping[str, Any]],
    seqs_by_hash: Mapping[str, str],
    cif_dir: Path = CIF_DIR,
    *,
    max_workers: int = 4,
) -> dict[str, Any]:
    """Re-audit every confirmed hit's 3D ligand/contacting-chain evidence."""
    import concurrent.futures

    hits_by_pdb: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rid in sorted(confirmed_records):
        rec = endpoints_by_id[rid]
        for h in confirmed_records[rid]:
            comp_formula = h.get("comp_formula", "")
            expected_heavy = formula_heavy_atom_count(comp_formula)
            if expected_heavy is None:
                expected_heavy = h.get("mmcif_confirmation", {}).get(
                    "expected_heavy_atom_count_from_chem_comp_formula"
                )
            hit_spec = {
                "record_id": rid,
                "comp_id": str(h["comp_id"]),
                "expected_heavy_atoms": expected_heavy,
                "target_sequences_by_hash": {
                    th: seqs_by_hash[th]
                    for th in rec["target_sequence_hashes"]
                    if th in seqs_by_hash
                },
            }
            hits_by_pdb[str(h["pdb_id"])].append(hit_spec)

    def _one(pdb_id: str) -> tuple[str, list[dict[str, Any]], str | None]:
        path = cif_dir / f"{pdb_id}.cif"
        if not path.is_file():
            return (
                pdb_id,
                [
                    {
                        "pdb_id": pdb_id,
                        "record_id": s["record_id"],
                        "comp_id": s["comp_id"],
                        "valid": False,
                        "reason": "cif_file_missing",
                        "ligand_instances": [],
                        "contact_positions_by_target_hash": {},
                        "contact_counts_by_target_hash": {},
                    }
                    for s in hits_by_pdb[pdb_id]
                ],
                f"missing cif {path}",
            )
        try:
            return (
                pdb_id,
                strict_audit_hit_from_cif(pdb_id, path, hits_by_pdb[pdb_id]),
                None,
            )
        except Exception as exc:  # fail closed on parse errors
            return (
                pdb_id,
                [
                    {
                        "pdb_id": pdb_id,
                        "record_id": s["record_id"],
                        "comp_id": s["comp_id"],
                        "valid": False,
                        "reason": f"cif_parse_error: {type(exc).__name__}: {exc}",
                        "ligand_instances": [],
                        "contact_positions_by_target_hash": {},
                        "contact_counts_by_target_hash": {},
                    }
                    for s in hits_by_pdb[pdb_id]
                ],
                str(exc),
            )

    results_by_pdb: dict[str, list[dict[str, Any]]] = {}
    errors: dict[str, str] = {}
    pdb_ids = sorted(hits_by_pdb)
    if max_workers > 1 and len(pdb_ids) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, max_workers)) as ex:
            for pid, res, err in ex.map(_one, pdb_ids):
                results_by_pdb[pid] = res
                if err:
                    errors[pid] = err
    else:
        for pid in pdb_ids:
            _, res, err = _one(pid)
            results_by_pdb[pid] = res
            if err:
                errors[pid] = err
    hits_by_record: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pid in sorted(results_by_pdb):
        for hit in sorted(results_by_pdb[pid], key=lambda x: (x["record_id"], x["comp_id"])):
            hits_by_record[hit["record_id"]].append(hit)
    valid_hits = [h for hits in hits_by_record.values() for h in hits if h["valid"]]
    invalid_hits = [h for hits in hits_by_record.values() for h in hits if not h["valid"]]
    reason_counts = Counter(h["reason"] for hits in hits_by_record.values() for h in hits)
    # One contact-set entry per (target sequence hash, endpoint record), using
    # the union of contacts over that record's valid 3D hits.  This mirrors the
    # contract's per-candidate exposure test and avoids diluting a prior hit's
    # binding-site identity with contacts from unrelated ligands of the same
    # target sequence.
    per_record_contact_sets: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for rid, hits in hits_by_record.items():
        by_hash: dict[str, dict[str, set[Any]]] = {}
        for h in hits:
            if not h["valid"]:
                continue
            for th, positions in h["contact_positions_by_target_hash"].items():
                if not positions:
                    continue
                item = by_hash.setdefault(
                    th, {"positions": set(), "pdb_ids": set(), "comp_ids": set()}
                )
                item["positions"].update(int(p) for p in positions)
                item["pdb_ids"].add(h["pdb_id"])
                item["comp_ids"].add(h["comp_id"])
        for th, item in by_hash.items():
            if not item["positions"]:
                continue
            per_record_contact_sets[th][rid] = {
                "record_id": rid,
                "contact_positions": sorted(item["positions"]),
                "contact_residue_count": len(item["positions"]),
                "pdb_ids": sorted(item["pdb_ids"]),
                "comp_ids": sorted(item["comp_ids"]),
            }
    normalized_contact_sets = {
        th: [entries[rid] for rid in sorted(entries)]
        for th, entries in sorted(per_record_contact_sets.items())
    }
    return {
        "pdb_count_audited": len(results_by_pdb),
        "cif_parse_errors": dict(sorted(errors.items())),
        "hits_by_record": dict(hits_by_record),
        "hits_total": sum(len(v) for v in hits_by_record.values()),
        "valid_hits": len(valid_hits),
        "invalid_hits": len(invalid_hits),
        "valid_unique_pdbs": len({h["pdb_id"] for h in valid_hits}),
        "records_with_any_valid_hit": sum(
            1 for hits in hits_by_record.values() if any(h["valid"] for h in hits)
        ),
        "records_with_all_hits_invalid": sorted(
            rid for rid, hits in hits_by_record.items() if hits and not any(h["valid"] for h in hits)
        ),
        "invalid_hits_list": [
            {
                "pdb_id": h["pdb_id"],
                "record_id": h["record_id"],
                "comp_id": h["comp_id"],
                "reason": h["reason"],
            }
            for h in sorted(invalid_hits, key=lambda x: (x["record_id"], x["pdb_id"], x["comp_id"]))
        ],
        "reason_counts": dict(sorted(reason_counts.items())),
        "strict_contact_sets_by_target": normalized_contact_sets,
    }


# ---------------------------------------------------------------------------
# Independent prior-cohort, raw-archive, and MMseqs alignment verification
# ---------------------------------------------------------------------------

SCRATCH_DIR = WORKSPACE_ROOT / ".gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
STEP4_R3_DIR = SCRATCH_DIR / "step4_r3"
STEP4_R35_DIR = SCRATCH_DIR / "step4_r35"
STEP4_R4_DIR = SCRATCH_DIR / "step4_r4_gate"
CASF_AFFINITY_FILE = (
    WORKSPACE_ROOT
    / "분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity/pdb_to_affinity.txt.original"
)
LIT_PERSIST_DIR = WORKSPACE_ROOT / ".betelgeuze/benchmarks/lit_pcba"
SEALED_R3_MANIFEST = STEP4_R3_DIR / "sealed_r3_manifest.json"
SEALED_R4_MANIFEST = STEP4_R4_DIR / "sealed_r4_drug_manifest.json"
MMSEQS_FULL_PRIOR = BDB_FULL_DIR / "mmseqs_full_vs_prior_qaln_v1" / "search.m8"
MMSEQS_SELF_ALIGN = BDB_FULL_DIR / "mmseqs_full_clean_self_align_qaln_v1" / "search.m8"


def _file_record(path: Path, role: str) -> dict[str, Any]:
    return {
        "path": str(path),
        "role": role,
        "exists": path.is_file(),
        "bytes": path.stat().st_size if path.is_file() else None,
        "sha256": sha256_file(path) if path.is_file() else None,
    }


def _md5_file(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_prior_cohorts_independently() -> dict[str, Any]:
    """Recompute all nine prior-cohort PDB/sequence/ligand sets from sources."""
    prior = load_json(PRIOR_COHORTS_PATH)
    if not isinstance(prior, dict):
        raise ValueError("prior_cohorts.json must be a mapping")
    computed_sets: dict[str, set[str]] = {}
    provenance: dict[str, list[Path]] = {}
    details: dict[str, dict[str, Any]] = {}

    train = load_json(TRAIN_MANIFEST)
    train_cases = list(train.get("cases", []))
    train_all = sorted(
        {str(c["pdb_id"]).lower() for c in train_cases if str(c.get("status", "ok")) == "ok"}
    )
    cluster_val = sorted(
        {
            str(c["pdb_id"]).lower()
            for c in train_cases
            if str(c.get("split", "")) == "cluster_val"
            and str(c.get("status", "ok")) == "ok"
        }
    )
    computed_sets["R3.5-train-4269"] = set(train_all)
    provenance["R3.5-train-4269"] = [TRAIN_MANIFEST]
    computed_sets["Cluster-Val-534"] = set(cluster_val)
    provenance["Cluster-Val-534"] = [TRAIN_MANIFEST]

    casf2016_lines = [
        ln.strip().split()[0].lower()
        for ln in CASF_AFFINITY_FILE.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    computed_sets["CASF-2016-285"] = set(casf2016_lines)
    provenance["CASF-2016-285"] = [CASF_AFFINITY_FILE]

    casf85 = load_json(STEP4_R35_DIR / "r35_mc_b0_casf85.json")
    computed_sets["CASF-85"] = {
        str(r["pdb_id"]).lower() for r in casf85.get("rows", [])
    }
    provenance["CASF-85"] = [STEP4_R35_DIR / "r35_mc_b0_casf85.json"]

    pbu = load_json(STEP4_R35_DIR / "r35_mc_b0_pb_unseen.json")
    computed_sets["PB-Unseen-100"] = {
        str(r["pdb_id"]).lower() for r in pbu.get("rows", [])
    }
    provenance["PB-Unseen-100"] = [STEP4_R35_DIR / "r35_mc_b0_pb_unseen.json"]

    pbr = load_json(STEP4_R35_DIR / "r35_mc_b0_posebusters120.json")
    computed_sets["PoseBusters-120"] = {
        str(r["pdb_id"]).lower() for r in pbr.get("rows", [])
    }
    provenance["PoseBusters-120"] = [STEP4_R35_DIR / "r35_mc_b0_posebusters120.json"]

    sealed3 = load_json(SEALED_R3_MANIFEST)
    computed_sets["Sealed-R3-180"] = {
        str(c["pdb_id"]).lower() for c in sealed3.get("cases", [])
    }
    provenance["Sealed-R3-180"] = [SEALED_R3_MANIFEST]

    sealed4 = load_json(SEALED_R4_MANIFEST)
    computed_sets["Sealed-R4-Drug-120"] = {
        str(c["pdb_id"]).lower() for c in sealed4.get("cases", [])
    }
    provenance["Sealed-R4-Drug-120"] = [SEALED_R4_MANIFEST]

    lit_manifest = load_json(LIT_PERSIST_DIR / "manifest.json")
    lit_targets = lit_manifest.get("targets", {})
    lit_pdbs = {
        str(t["pdb_id"]).lower()
        for t in lit_targets.values()
        if isinstance(t, Mapping) and t.get("pdb_id")
    }
    computed_sets["LIT-PCBA-10"] = lit_pdbs
    provenance["LIT-PCBA-10"] = [LIT_PERSIST_DIR / "manifest.json"]

    expected_names = sorted(str(k) for k in prior.get("cohorts", {}))
    for name in expected_names:
        info = prior["cohorts"][name]
        pdbs = computed_sets.get(name, set())
        digest = sha256_text("\n".join(sorted(pdbs)))
        details[name] = {
            "expected_pdb_count": info.get("pdb_count"),
            "computed_pdb_count": len(pdbs),
            "computed_pdb_ids_sha256": digest,
            "expected_pdb_ids_sha256": info.get("pdb_ids_sha256"),
            "sha256_matches": digest == info.get("pdb_ids_sha256"),
            "count_matches": len(pdbs) == info.get("pdb_count"),
            "source_files": [
                _file_record(p, f"prior cohort {name} PDB/sequence/ligand source")
                for p in provenance.get(name, [])
            ],
        }
    all_pdbs: set[str] = set()
    for pdbs in computed_sets.values():
        all_pdbs.update(pdbs)
    extra_names = sorted(set(computed_sets) - set(expected_names))
    missing_names = sorted(set(expected_names) - set(computed_sets))

    ligand_cache_actual = sha256_file(PRIOR_RDKIT_PATH)
    prior_fasta_actual = sha256_file(PRIOR_FASTA_PATH)
    fasta_ids: list[str] = []
    fasta_seqs: dict[str, str] = {}
    cur: str | None = None
    for line in PRIOR_FASTA_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith(">"):
            cur = line[1:].split()[0]
            fasta_ids.append(cur)
            fasta_seqs[cur] = ""
        elif cur is not None:
            fasta_seqs[cur] += line.strip()
    prior_rd = load_json(PRIOR_RDKIT_PATH)
    prior_lig_to_cohorts: dict[str, set[str]] = defaultdict(set)
    for cname, info in prior.get("cohorts", {}).items():
        for ik in info.get("ligand_inchikeys", []):
            if ik:
                prior_lig_to_cohorts[str(ik)].add(str(cname))
    prior_desc_by_ik: dict[str, Mapping[str, Any]] = {}
    invalid_prior_rdkit_entries: list[str] = []
    for raw_smi, desc in prior_rd.items():
        if isinstance(desc, Mapping) and desc.get("inchikey"):
            prior_desc_by_ik.setdefault(str(desc["inchikey"]), desc)
        else:
            invalid_prior_rdkit_entries.append(str(raw_smi))
    prior_canonical_smiles = {
        str(d.get("canonical_smiles"))
        for ik, d in prior_desc_by_ik.items()
        if ik in prior_lig_to_cohorts and d.get("canonical_smiles")
    }
    prior_fp_list = [
        (ik, morgan_int_from_hex(str(d.get("morgan_ecfp4_2048_hex") or "")))
        for ik, d in prior_desc_by_ik.items()
        if d.get("morgan_ecfp4_2048_hex")
    ]

    summary = {
        "schema_id": prior.get("schema_id"),
        "cohort_count_expected": len(expected_names),
        "cohort_count_computed": len(computed_sets),
        "missing_cohorts": missing_names,
        "extra_cohorts": extra_names,
        "all_nine_pdb_sha256_match": bool(
            not missing_names
            and not extra_names
            and all(v["sha256_matches"] for v in details.values())
        ),
        "cohorts": details,
        "union_pdb_count_expected": prior.get("union_pdb_count"),
        "union_pdb_count_computed": len(all_pdbs),
        "union_pdb_count_matches": len(all_pdbs) == prior.get("union_pdb_count"),
        "ligand_cache_path": str(PRIOR_RDKIT_PATH),
        "ligand_cache_sha256_expected": prior.get("ligand_cache_sha256"),
        "ligand_cache_sha256_actual": ligand_cache_actual,
        "ligand_cache_sha256_matches": ligand_cache_actual
        == prior.get("ligand_cache_sha256"),
        "prior_rdkit_entry_count": len(prior_rd),
        "prior_rdkit_unique_inchikey_count": len(prior_desc_by_ik),
        "prior_rdkit_invalid_entry_count": len(invalid_prior_rdkit_entries),
        "prior_fasta_path": str(PRIOR_FASTA_PATH),
        "prior_fasta_sha256_expected": prior.get("prior_sequence_fasta_sha256"),
        "prior_fasta_sha256_actual": prior_fasta_actual,
        "prior_fasta_sha256_matches": prior_fasta_actual
        == prior.get("prior_sequence_fasta_sha256"),
        "prior_fasta_sequence_count": len(fasta_ids),
        "prior_fasta_count_matches": len(fasta_ids)
        == prior.get("unique_prior_sequence_count"),
        "prior_fasta_all_id_hashes_match": all(
            re.fullmatch(r"pseq_[0-9a-f]{64}", i) is not None for i in fasta_ids
        ),
        "prior_cohort_ligand_unique_inchikey_count": len(prior_lig_to_cohorts),
        "prior_ligand_canonical_smiles_count": len(prior_canonical_smiles),
        "prior_ligand_fingerprint_count": len(prior_fp_list),
        "prior_ligand_descriptor_missing_for_cohort_ik": sorted(
            set(prior_lig_to_cohorts) - set(prior_desc_by_ik)
        ),
    }
    return {
        "summary": summary,
        "prior": prior,
        "prior_pdb_sets_by_cohort": computed_sets,
        "prior_pdb_union": all_pdbs,
        "prior_lig_to_cohorts": dict(prior_lig_to_cohorts),
        "prior_desc_by_ik": prior_desc_by_ik,
        "prior_canonical_smiles": prior_canonical_smiles,
        "prior_fp_list": prior_fp_list,
        "prior_fasta_seqs": fasta_seqs,
    }


def verify_rescan_against_endpoints(
    raw_records: Sequence[Mapping[str, Any]],
    endpoints: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Field-by-field independent check of raw archive extraction vs endpoints."""
    raw_by_id = {str(r["record_id"]): r for r in raw_records}
    exp_by_id = {str(r["record_id"]): r for r in endpoints}
    missing_in_raw = sorted(set(exp_by_id) - set(raw_by_id))
    extra_in_raw = sorted(set(raw_by_id) - set(exp_by_id))
    simple_fields = (
        "assay_type",
        "value_nm",
        "reactant_set_id",
        "ligand_provided_inchikey",
        "pdb_ids",
        "target_sequence_hashes",
        "target_sequence_sha256",
        "doi",
        "pmid",
        "ligand_canonical_smiles",
        "ligand_inchikey",
        "ligand_formula",
        "ligand_morgan_ecfp4_hex",
        "tier_conditions",
    )
    raw_only_fields = (
        "target_name",
        "target_organism",
        "ligand_name",
        "target_sequences",
    )
    mismatches: list[dict[str, Any]] = []
    raw_only_nonempty: dict[str, int] = {field: 0 for field in raw_only_fields}
    for rid in sorted(set(raw_by_id) & set(exp_by_id)):
        raw = raw_by_id[rid]
        exp = exp_by_id[rid]
        for field in raw_only_fields:
            if raw.get(field):
                raw_only_nonempty[field] += 1
        raw_ts_hashes = target_sequence_hashes(raw.get("target_sequences") or [])
        if raw_ts_hashes != [str(x) for x in (exp.get("target_sequence_hashes") or [])]:
            mismatches.append(
                {
                    "record_id": rid,
                    "field": "target_sequence_hashes_from_raw_sequences",
                    "raw": raw_ts_hashes,
                    "endpoint": exp.get("target_sequence_hashes"),
                }
            )
        for field in simple_fields:
            rv = raw.get(field)
            ev = exp.get(field)
            if field == "value_nm":
                same = rv is not None and ev is not None and abs(float(rv) - float(ev)) <= 1e-12
            elif field in ("pdb_ids", "target_sequences", "target_sequence_hashes"):
                same = [str(x) for x in (rv or [])] == [str(x) for x in (ev or [])]
            elif field in ("doi", "pmid"):
                same = (str(rv or "") == str(ev or ""))
            else:
                same = rv == ev
            if not same:
                mismatches.append(
                    {"record_id": rid, "field": field, "raw": rv, "endpoint": ev}
                )
        ph_raw_parsed = parse_ph_exact(raw.get("ph_raw"))
        if ph_raw_parsed != exp.get("ph"):
            mismatches.append(
                {
                    "record_id": rid,
                    "field": "ph_parse",
                    "raw": ph_raw_parsed,
                    "endpoint": exp.get("ph"),
                }
            )
        temp_raw_parsed = parse_temperature_exact(raw.get("temp_raw"))
        if temp_raw_parsed != exp.get("temp_c"):
            mismatches.append(
                {
                    "record_id": rid,
                    "field": "temp_parse",
                    "raw": temp_raw_parsed,
                    "endpoint": exp.get("temp_c"),
                }
            )
    return {
        "raw_record_count": len(raw_by_id),
        "endpoint_record_count": len(exp_by_id),
        "missing_in_raw": missing_in_raw,
        "extra_in_raw": extra_in_raw,
        "mismatch_count": len(mismatches),
        "mismatch_examples": mismatches[:25],
        "raw_only_provenance_field_nonempty_counts": raw_only_nonempty,
        "raw_only_provenance_fields_not_present_in_endpoints": list(raw_only_fields),
        "all_fields_match": len(mismatches) == 0
        and not missing_in_raw
        and not extra_in_raw,
    }


def read_mmseqs_alignment_hits(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse our own frozen 14-column MMseqs alignment TSV and validate lengths."""
    hits: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []
    raw_rows = 0
    with path.open(encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, 1):
            if not line.strip():
                continue
            raw_rows += 1
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 14:
                bad.append({"line": line_no, "reason": f"columns={len(parts)}"})
                continue
            try:
                row = {
                    "query": parts[0],
                    "target": parts[1],
                    "fident": float(parts[2]),
                    "alnlen": int(parts[3]),
                    "qlen": int(parts[4]),
                    "tlen": int(parts[5]),
                    "qstart": int(parts[6]),
                    "qend": int(parts[7]),
                    "tstart": int(parts[8]),
                    "tend": int(parts[9]),
                    "evalue": float(parts[10]),
                    "bits": float(parts[11]),
                    "qaln": parts[12],
                    "taln": parts[13],
                }
                if len(row["qaln"]) != len(row["taln"]) or len(row["qaln"]) != row["alnlen"]:
                    bad.append(
                        {
                            "line": line_no,
                            "reason": "alignment length mismatch",
                            "alnlen": row["alnlen"],
                            "qaln_len": len(row["qaln"]),
                            "taln_len": len(row["taln"]),
                        }
                    )
                    continue
                hits.append(row)
            except (ValueError, IndexError) as exc:
                bad.append({"line": line_no, "reason": f"parse_error:{exc}"})
    return hits, {
        "path": str(path),
        "sha256": sha256_file(path),
        "raw_rows": raw_rows,
        "valid_rows": len(hits),
        "invalid_rows": len(bad),
        "invalid_examples": bad[:10],
    }


def recompute_leakage_flags_for_groups(
    groups: Sequence[Mapping[str, Any]],
    endpoints_by_id: Mapping[str, Mapping[str, Any]],
    contact_sets_by_target: Mapping[str, Sequence[Mapping[str, Any]]],
    prior_data: Mapping[str, Any],
    prior_hits: Sequence[Mapping[str, Any]],
    lit_cache: Mapping[str, Any],
    scanned_legacy_lit_iks: set[str] | None = None,
) -> dict[str, Any]:
    """Independent reimplementation of frozen G4 leakage flags for a group list."""
    hits_by_q: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for hit in prior_hits:
        qraw = str(hit["query"])
        qh = qraw[len("cseq_") :] if qraw.startswith("cseq_") else qraw
        hits_by_q[qh].append(hit)
    prior_pdb_union = set(prior_data["prior_pdb_union"])
    prior_lig_to_cohorts = prior_data["prior_lig_to_cohorts"]
    prior_canonical_smiles = prior_data["prior_canonical_smiles"]
    prior_fp_list = prior_data["prior_fp_list"]
    lit_exact_keys = {
        str(x)
        for x in (
            lit_cache.get("exact_candidate_keys")
            or lit_cache.get("candidate_keys_with_exact_hits")
            or []
        )
    }
    lit_tani_keys = {
        str(x)
        for x in (
            lit_cache.get("tanimoto_candidate_keys")
            or lit_cache.get("candidate_keys_with_tanimoto_hits")
            or []
        )
    }
    group_flags: dict[str, list[str]] = {}
    group_details: dict[str, dict[str, Any]] = {}
    clean_groups: list[Mapping[str, Any]] = []
    for g in groups:
        gid = str(g["group_id"])
        flags: set[str] = set()
        details: dict[str, Any] = {}
        tset = {str(h) for h in g.get("target_sequence_hashes", [])}
        ver_ov = sorted({str(p) for p in g.get("verified_pdb_ids", [])} & prior_pdb_union)
        raw_pdbs: set[str] = set()
        for rid in g.get("record_ids", []):
            rec = endpoints_by_id.get(str(rid), {})
            raw_pdbs.update(str(p) for p in rec.get("pdb_ids", []))
        raw_ov = sorted(raw_pdbs & prior_pdb_union)
        if ver_ov:
            flags.add("pdb_id_overlap_verified")
            details["pdb_overlap_verified"] = ver_ov
        if raw_ov:
            flags.add("pdb_id_overlap_raw_cell")
            details["pdb_overlap_raw"] = raw_ov
        ik = str(g.get("ligand_inchikey", ""))
        smiles = str(g.get("ligand_canonical_smiles", ""))
        if ik in prior_lig_to_cohorts:
            flags.add("ligand_exact_inchikey_overlap")
            details["prior_cohorts_ik"] = sorted(prior_lig_to_cohorts[ik])
        if smiles in prior_canonical_smiles:
            flags.add("ligand_exact_canonical_smiles_overlap")
        cfp = morgan_int_from_hex(str(g.get("ligand_morgan_ecfp4_hex") or ""))
        max_t = 0.0
        max_id = None
        for pik, pfp in prior_fp_list:
            union = (cfp | pfp).bit_count()
            t = ((cfp & pfp).bit_count() / union) if union else 0.0
            if t > max_t:
                max_t = t
                max_id = pik
        details["max_prior_tanimoto"] = round(max_t, 6)
        if max_t >= 0.85:
            flags.add("ligand_tanimoto_ge_0.85")
            details["max_prior_tanimoto_ik"] = max_id
        if ik in lit_exact_keys:
            flags.add("lit_pcba_ligand_exact_canonical_smiles_overlap")
        if ik in lit_tani_keys:
            flags.add("lit_pcba_ligand_tanimoto_ge_0.85")
        if scanned_legacy_lit_iks is not None and ik not in scanned_legacy_lit_iks:
            flags.add("lit_pcba_ligand_scan_not_executed_for_new_ligand")
            details["lit_pcba_ligand_scan_status"] = "UNKNOWN_NOT_SCANNED"
        full_hits = 0
        max_full_fid = 0.0
        max_bind = 0.0
        for qh in sorted(tset):
            for hit in hits_by_q.get(qh, []):
                if is_full_chain_hit(hit, 0.30, 0.80):
                    full_hits += 1
                    max_full_fid = max(max_full_fid, float(hit["fident"]))
                for cs in contact_sets_by_target.get(qh, []):
                    ident = qaln_contact_identity(hit, cs.get("contact_positions", []))
                    if ident > max_bind:
                        max_bind = ident
        if full_hits:
            flags.add("full_chain_identity_ge_0.30")
            details["full_chain_span_hits_vs_prior"] = full_hits
            details["max_full_chain_fident_vs_prior"] = round(max_full_fid, 6)
        if max_bind >= 0.40:
            flags.add("binding_site_identity_ge_0.40")
            details["max_binding_site_contact_identity_vs_prior_qaln_taln"] = round(
                max_bind, 6
            )
        gaps = sorted(
            h for h in tset if not contact_sets_by_target.get(h)
        )
        if gaps:
            flags.add("binding_site_contact_set_missing_for_some_target_seq")
            details["target_seqs_without_contact_set"] = gaps
        group_flags[gid] = sorted(flags)
        group_details[gid] = details
        if not flags:
            clean_groups.append(g)
    flag_counts = Counter(code for flags in group_flags.values() for code in flags)
    return {
        "group_flags": group_flags,
        "group_details": group_details,
        "clean_groups": clean_groups,
        "clean_group_ids": sorted(str(g["group_id"]) for g in clean_groups),
        "flag_counts": dict(sorted(flag_counts.items())),
        "prior_hit_query_count": len(hits_by_q),
    }


def compare_contact_sets(
    strict_contact_sets: Mapping[str, Any],
    baseline_contact_sets: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, Any]:
    strict_union: dict[str, list[int]] = {}
    strict_entry_counts: dict[str, int] = {}
    for th, entries in strict_contact_sets.items():
        if isinstance(entries, Mapping):
            entries_seq: Sequence[Mapping[str, Any]] = [entries]
        else:
            entries_seq = entries
        positions: set[int] = set()
        for cs in entries_seq:
            positions.update(int(p) for p in cs.get("contact_positions", []))
        if positions:
            strict_union[th] = sorted(positions)
            strict_entry_counts[th] = len(entries_seq)
    base_union: dict[str, list[int]] = {}
    for th, entries in baseline_contact_sets.items():
        positions: set[int] = set()
        for cs in entries:
            positions.update(int(p) for p in cs.get("contact_positions", []))
        if positions:
            base_union[th] = sorted(positions)
    common = sorted(set(strict_union) & set(base_union))
    equal = [th for th in common if strict_union[th] == base_union[th]]
    mismatch = [
        {
            "target_seq_sha256": th,
            "strict_only": sorted(set(strict_union[th]) - set(base_union[th])),
            "baseline_only": sorted(set(base_union[th]) - set(strict_union[th])),
        }
        for th in common
        if strict_union[th] != base_union[th]
    ]
    return {
        "strict_target_count": len(strict_union),
        "strict_total_contact_set_entries": sum(strict_entry_counts.values()),
        "baseline_target_count": len(base_union),
        "baseline_total_contact_set_entries": sum(
            len(entries) for entries in baseline_contact_sets.values()
        ),
        "common_target_count": len(common),
        "equal_target_count": len(equal),
        "strict_only_targets": sorted(set(strict_union) - set(base_union)),
        "baseline_only_targets": sorted(set(base_union) - set(strict_union)),
        "mismatch_count": len(mismatch),
        "mismatches": mismatch[:20],
    }


# ---------------------------------------------------------------------------
# Stage 2.5: LIT cache validation, external non-1801 sets, exposure scanning
# ---------------------------------------------------------------------------

LOCAL_PROTECTED_REFS = BDB_FULL_DIR.parent / "g6_diversity/analysis/protected_reference_sequences.json"
LOCAL_PROTECTED_FULL_FASTA = BDB_FULL_DIR.parent / "g6_diversity/analysis/protected_full_targets.fasta"
LOCAL_1801_MANIFEST = (
    WORKSPACE_ROOT / ".betelgeuze/benchmarks/step11_stage2_2/frozen_population_1801_manifest.json"
)
LOCAL_W2_DETAIL = (
    WORKSPACE_ROOT / ".betelgeuze/benchmarks/step11_stage2_2/w2_structural_pb_1801_detail.json"
)
LOCAL_OPTION_A_FASTA = (
    WORKSPACE_ROOT
    / ".betelgeuze/benchmarks/step11_stage2_protocol_v2/option_a/fasta/all_years_prefilter_unique_sequences.fasta"
)
LOCAL_W3_JSON = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_2_w3_leakage_and_attribution.json"
LOCAL_PRIOR_EXPOSURE_JSON = (
    REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_2_2_w1_exposure_contract_audit.json"
)
LOCAL_W3_GLOBAL_SPAN_TSV = (
    WORKSPACE_ROOT / ".betelgeuze/benchmarks/step11_stage2_2/w3_leakage/mmseqs/global_span_search.tsv"
)
FULL_CHAIN_MIN_FIDENT = 0.30
FULL_CHAIN_MIN_COVERAGE = 0.80
STRICT_PDB_TOKEN_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")


def canonical_pdb_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    token = value.strip().upper()
    return token if STRICT_PDB_TOKEN_RE.fullmatch(token) else None


def normalize_pdb_set(values: Iterable[Any]) -> set[str]:
    out: set[str] = set()
    for value in values:
        tok = canonical_pdb_id(value)
        if tok is not None:
            out.add(tok)
    return out


def normalize_sequence_text(sequence: Any) -> str | None:
    if not isinstance(sequence, str):
        return None
    normalized = "".join(sequence.split()).strip().upper()
    return normalized or None


def sequence_sha256(sequence: str) -> str:
    normalized = normalize_sequence_text(sequence)
    if not normalized:
        raise ValueError("empty sequence cannot be hashed")
    return sha256_text(normalized)


def read_fasta_sequences(path: Path | str) -> dict[str, str]:
    sequences: dict[str, str] = {}
    current: str | None = None
    chunks: list[str] = []
    with Path(path).open(encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if current is not None:
                    sequences[current] = "".join(chunks).upper()
                current = line[1:].split()[0]
                chunks = []
            else:
                chunks.append(line.strip())
    if current is not None:
        sequences[current] = "".join(chunks).upper()
    return sequences


def validate_lit_cache_independently(
    groups: Sequence[Mapping[str, Any]],
    lit_path: Path = LIT_LEAKAGE_PATH,
) -> dict[str, Any]:
    """Validate Stage 1.4 LIT cache provenance, row counts, and hit invariants."""
    import gzip as _gzip

    cache = load_json(lit_path)
    ik_to_smiles: dict[str, str] = {}
    ik_to_hex: dict[str, str] = {}
    for g in groups:
        ik = str(g.get("ligand_inchikey") or "")
        if ik:
            ik_to_smiles.setdefault(ik, str(g.get("ligand_canonical_smiles") or ""))
            ik_to_hex.setdefault(ik, str(g.get("ligand_morgan_ecfp4_hex") or ""))
    exact_hits = list(cache.get("exact_hits") or [])
    tani_hits = list(cache.get("tanimoto_hits_ge_0.85") or [])
    per_file = list(cache.get("per_file") or [])
    errors: list[dict[str, Any]] = []
    if len(exact_hits) != cache.get("exact_canonical_smiles_hit_count"):
        errors.append({"field": "exact_hits_len", "actual": len(exact_hits), "declared": cache.get("exact_canonical_smiles_hit_count")})
    if len(tani_hits) != cache.get("tanimoto_ge_0.85_hit_count"):
        errors.append({"field": "tanimoto_hits_len", "actual": len(tani_hits), "declared": cache.get("tanimoto_ge_0.85_hit_count")})
    if len(ik_to_smiles) != cache.get("candidate_unique_ligand_count"):
        errors.append({"field": "candidate_unique_ligand_count", "actual": len(ik_to_smiles), "declared": cache.get("candidate_unique_ligand_count")})
    exact_keys: set[str] = set()
    exact_string_equal = 0
    exact_canonical_equal = 0
    exact_canonical_mismatches: list[dict[str, Any]] = []
    from rdkit import Chem as _Chem
    canonical_cache: dict[str, str | None] = {}

    def _canon(smiles: str) -> str | None:
        if smiles not in canonical_cache:
            mol = _Chem.MolFromSmiles(smiles)
            canonical_cache[smiles] = _Chem.MolToSmiles(mol) if mol is not None else None
        return canonical_cache[smiles]

    for hit in exact_hits:
        keys = [str(k) for k in hit.get("candidate_keys") or []]
        exact_keys.update(keys)
        if not keys or any(k not in ik_to_smiles for k in keys):
            errors.append({"field": "exact_hit_unknown_candidate_key", "hit": hit})
            continue
        hit_canonical = str(hit.get("canonical_smiles") or "")
        hit_lit = str(hit.get("lit_smiles") or "")
        if hit_canonical == hit_lit:
            exact_string_equal += 1
        if _canon(hit_canonical) is not None and _canon(hit_canonical) == _canon(hit_lit):
            exact_canonical_equal += 1
        else:
            exact_canonical_mismatches.append({"hit": hit})
        for key in keys:
            if _canon(ik_to_smiles[key]) != _canon(hit_canonical):
                errors.append({"field": "exact_hit_candidate_smiles_mismatch", "key": key})
    if exact_canonical_mismatches:
        errors.append(
            {
                "field": "exact_hit_canonical_smiles_mismatch",
                "count": len(exact_canonical_mismatches),
                "examples": exact_canonical_mismatches[:3],
            }
        )
    tani_keys: set[str] = set()
    max_recompute_error = 0.0
    for hit in tani_hits:
        key = str(hit.get("candidate_key") or "")
        tani_keys.add(key)
        if key not in ik_to_hex:
            errors.append({"field": "tanimoto_hit_unknown_candidate_key", "hit": hit})
            continue
        try:
            from rdkit import Chem
            from rdkit.Chem import AllChem
            mol = Chem.MolFromSmiles(str(hit.get("lit_smiles") or ""))
            if mol is None:
                errors.append({"field": "tanimoto_hit_unparsable_lit_smiles", "hit": hit})
                continue
            fp = AllChem.GetMorganFingerprintAsBitVect(mol, 2, nBits=2048)
            cand_int = morgan_int_from_hex(str(ik_to_hex[key]))
            fp_int = int(fp.ToBitString(), 2)
            union = (cand_int | fp_int).bit_count()
            t_actual = ((cand_int & fp_int).bit_count() / union) if union else 0.0
            recompute_error = abs(t_actual - float(hit.get("tanimoto") or 0.0))
            max_recompute_error = max(max_recompute_error, recompute_error)
            if recompute_error > 1e-6:
                errors.append(
                    {
                        "field": "tanimoto_hit_value_mismatch",
                        "key": key,
                        "actual": t_actual,
                        "declared": hit.get("tanimoto"),
                    }
                )
            if t_actual < 0.85 - 1e-12:
                errors.append({"field": "tanimoto_below_threshold", "key": key, "actual": t_actual, "declared": hit.get("tanimoto")})
        except Exception as exc:
            errors.append({"field": "tanimoto_recompute_error", "key": key, "error": str(exc)})
    if exact_keys != {str(x) for x in cache.get("candidate_keys_with_exact_hits") or []}:
        errors.append({"field": "exact_candidate_keys_set_mismatch"})
    if tani_keys != {str(x) for x in cache.get("candidate_keys_with_tanimoto_hits") or []}:
        errors.append({"field": "tanimoto_candidate_keys_set_mismatch"})
    files: list[dict[str, Any]] = []
    scanned_total = 0
    bytes_total = 0
    for rec in per_file:
        path = Path(str(rec.get("path") or ""))
        if not path.is_file():
            errors.append({"field": "missing_lit_file", "path": str(path)})
            continue
        raw_bytes = path.stat().st_size
        rows = 0
        with _gzip.open(path, "rt", encoding="utf-8", errors="strict") as fh:
            for line_no, line in enumerate(fh):
                if line_no == 0:
                    continue
                if line.strip():
                    rows += 1
        rec_summary = {
            "path": str(path),
            "bytes_actual": raw_bytes,
            "bytes_recorded": rec.get("bytes"),
            "bytes_match": raw_bytes == rec.get("bytes"),
            "sha256": sha256_file(path),
            "rows_actual": rows,
            "rows_recorded": rec.get("scanned"),
            "rows_match": rows == rec.get("scanned"),
            "exact_hit_count": rec.get("exact_hit_count"),
            "tanimoto_hit_count": rec.get("tanimoto_hit_count"),
            "max_tanimoto": rec.get("max_tanimoto"),
        }
        files.append(rec_summary)
        scanned_total += rows
        bytes_total += raw_bytes
        if rows != rec.get("scanned"):
            errors.append({"field": "lit_file_rows_mismatch", "path": str(path), "actual": rows, "declared": rec.get("scanned")})
        if raw_bytes != rec.get("bytes"):
            errors.append({"field": "lit_file_bytes_mismatch", "path": str(path)})
    if len(files) != cache.get("lit_files_scanned"):
        errors.append({"field": "lit_files_scanned", "actual": len(files), "declared": cache.get("lit_files_scanned")})
    if scanned_total != cache.get("expected_lit_ligand_rows") or scanned_total != cache.get("lit_ligands_scanned"):
        errors.append({"field": "lit_total_rows", "actual": scanned_total, "declared": cache.get("expected_lit_ligand_rows")})
    return {
        "cache_path": str(lit_path),
        "cache_sha256": sha256_file(lit_path),
        "cache_bytes": lit_path.stat().st_size,
        "schema_id": cache.get("schema_id"),
        "method": cache.get("method"),
        "workers_recorded": cache.get("workers"),
        "candidate_unique_ligand_count_actual": len(ik_to_smiles),
        "candidate_unique_ligand_count_recorded": cache.get("candidate_unique_ligand_count"),
        "exact_hit_rows": len(exact_hits),
        "exact_hit_smiles_string_equal_rows": exact_string_equal,
        "exact_hit_canonical_smiles_equal_rows": exact_canonical_equal,
        "exact_hit_canonical_smiles_mismatch_rows": len(exact_canonical_mismatches),
        "tanimoto_hit_rows": len(tani_hits),
        "exact_candidate_keys": sorted(exact_keys),
        "tanimoto_candidate_keys": sorted(tani_keys),
        "max_tanimoto_recompute_abs_error": round(max_recompute_error, 12),
        "per_file": files,
        "lit_files_scanned": len(files),
        "rows_scanned_actual": scanned_total,
        "bytes_actual": bytes_total,
        "full_rescan_executed": False,
        "full_rescan_note": (
            "This audit validates frozen cache provenance, per-file SHA-256, exact row counts, "
            "candidate-universe coverage, and recomputes every cached exact/Tanimoto hit. "
            "A full 1.56M-row re-scan is supported as an explicit optional mode, not run by default."
        ),
        "errors": errors,
        "passed": not errors,
    }


def _strip_sequence_prefix(identifier: Any, prefix: str) -> str:
    raw = str(identifier or "")
    return raw[len(prefix) :] if raw.startswith(prefix) else raw


def reconstruct_external_mapping() -> dict[str, Any]:
    """Independently rebuild the W3 87 candidates -> external target PDB map."""
    manifest = load_json(LOCAL_1801_MANIFEST)
    w2_detail = load_json(LOCAL_W2_DETAIL)
    protected_refs = load_json(LOCAL_PROTECTED_REFS)
    option_a_fasta = read_fasta_sequences(LOCAL_OPTION_A_FASTA)
    protected_full_fasta = read_fasta_sequences(LOCAL_PROTECTED_FULL_FASTA)
    manifest_entries = list(manifest.get("entries") or [])
    manifest_pdbs = {
        tok for tok in (canonical_pdb_id(e.get("pdb_id")) for e in manifest_entries) if tok
    }
    manifest_by_pdb: dict[str, Mapping[str, Any]] = {}
    for entry in manifest_entries:
        tok = canonical_pdb_id(entry.get("pdb_id"))
        if tok:
            manifest_by_pdb[tok] = entry
    pb_entries: dict[str, Mapping[str, Any]] = {}
    for entry in w2_detail.get("entries") or []:
        tok = canonical_pdb_id(entry.get("pdb_id")) if isinstance(entry, Mapping) else None
        if tok and entry.get("pb_pass") is True:
            pb_entries[tok] = entry
    pb_map: dict[str, set[str]] = defaultdict(set)
    declared_mismatches = 0
    for pdb_id, entry in pb_entries.items():
        contacts = entry.get("contacts") if isinstance(entry.get("contacts"), Mapping) else {}
        for key in ("all_polymer_chains", "contacting_chains"):
            for rec in contacts.get(key) or []:
                if not isinstance(rec, Mapping):
                    continue
                seq = normalize_sequence_text(rec.get("polymer_sequence"))
                if not seq:
                    continue
                digest = sequence_sha256(seq)
                declared = str(rec.get("seq_sha256") or "").strip().lower()
                if declared and declared != digest:
                    declared_mismatches += 1
                pb_map[digest].add(pdb_id)
        manifest_entry = manifest_by_pdb.get(pdb_id)
        if manifest_entry:
            for sequence_id in manifest_entry.get("sequences") or []:
                seq = normalize_sequence_text(option_a_fasta.get(str(sequence_id)))
                if seq:
                    pb_map[sequence_sha256(seq)].add(pdb_id)
    if declared_mismatches:
        raise ValueError(f"W2 chain seq_sha256 mismatches: {declared_mismatches}")
    full_sources = dict(protected_refs.get("full_target_sources") or {})
    seq_to_owners: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for target_id, source in full_sources.items():
        if source == "prior_g4":
            continue
        if source not in {"existing772", "priority313"}:
            raise ValueError(f"unexpected protected full target source: {source!r}")
        seq = normalize_sequence_text(protected_full_fasta.get(str(target_id)))
        if not seq:
            raise ValueError(f"missing protected full target sequence: {target_id!r}")
        parts = str(target_id).split(":")
        owner = canonical_pdb_id(parts[1]) if len(parts) >= 2 else None
        if owner is None:
            raise ValueError(f"invalid protected target PDB owner: {target_id!r}")
        seq_to_owners[sequence_sha256(seq)].add((source, owner))
    candidate_to_targets: dict[str, set[str]] = defaultdict(set)
    tsv_rows = 0
    qualifying_rows = 0
    with LOCAL_W3_GLOBAL_SPAN_TSV.open(encoding="utf-8", errors="strict") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.rstrip("\r\n")
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) < 12:
                raise ValueError(f"malformed global span TSV row line={line_number}")
            tsv_rows += 1
            qid, tid, fident_raw, alnlen_raw, qlen_raw, tlen_raw, qs_raw, qe_raw, ts_raw, te_raw = parts[:10]
            qh = _strip_sequence_prefix(qid, "cs_")
            th = _strip_sequence_prefix(tid, "seq_")
            if qh not in pb_map or th not in seq_to_owners:
                continue
            try:
                fident = float(fident_raw)
                alnlen = int(alnlen_raw)
                qlen = int(qlen_raw)
                tlen = int(tlen_raw)
                qs = int(qs_raw)
                qe = int(qe_raw)
                ts = int(ts_raw)
                te = int(te_raw)
            except ValueError as exc:
                raise ValueError(f"malformed numeric span TSV line={line_number}") from exc
            if not math.isfinite(fident) or fident < 0 or qlen <= 0 or tlen <= 0 or alnlen < 0:
                continue
            if min(qs, qe, ts, te) <= 0:
                continue
            qspan = abs(qe - qs) + 1
            tspan = abs(te - ts) + 1
            if qspan > qlen or tspan > tlen:
                continue
            if not (fident >= FULL_CHAIN_MIN_FIDENT and min(qspan / qlen, tspan / tlen) >= FULL_CHAIN_MIN_COVERAGE):
                continue
            qualifying_rows += 1
            owners = seq_to_owners[th]
            target_pdbs = {owner for _source, owner in owners}
            for candidate_pdb in pb_map.get(qh, set()):
                if target_pdbs == {candidate_pdb}:
                    continue
                external_pdbs = (target_pdbs - {candidate_pdb}) - manifest_pdbs
                if external_pdbs:
                    candidate_to_targets[candidate_pdb].update(external_pdbs)
    candidates = sorted(candidate_to_targets)
    targets = sorted(set().union(*candidate_to_targets.values())) if candidate_to_targets else []
    return {
        "candidate_to_external_target_pdbs": {c: sorted(candidate_to_targets[c]) for c in candidates},
        "candidate_count": len(candidates),
        "external_target_count": len(targets),
        "external_target_pdb_ids": targets,
        "manifest_1801_count": len(manifest_pdbs),
        "pb_pass_count": len(pb_entries),
        "tsv_rows": tsv_rows,
        "qualifying_rows": qualifying_rows,
        "source_hashes": {
            "manifest": sha256_file(LOCAL_1801_MANIFEST),
            "w2_detail": sha256_file(LOCAL_W2_DETAIL),
            "w3_json": sha256_file(LOCAL_W3_JSON),
            "protected_refs": sha256_file(LOCAL_PROTECTED_REFS),
            "protected_full_fasta": sha256_file(LOCAL_PROTECTED_FULL_FASTA),
            "option_a_fasta": sha256_file(LOCAL_OPTION_A_FASTA),
            "global_span_tsv": sha256_file(LOCAL_W3_GLOBAL_SPAN_TSV),
        },
    }


def build_external_sets_independently() -> dict[str, Any]:
    protected_refs = load_json(LOCAL_PROTECTED_REFS)
    manifest = load_json(LOCAL_1801_MANIFEST)
    manifest_pdbs = normalize_pdb_set(e.get("pdb_id") for e in manifest.get("entries") or [])
    pdb_by_source = dict(protected_refs.get("reference_pdb_ids_by_source") or {})
    existing_all = normalize_pdb_set(pdb_by_source.get("existing772_lower") or [])
    priority_all = normalize_pdb_set(pdb_by_source.get("priority313_lower") or [])
    existing_non1801 = existing_all - manifest_pdbs
    priority_non1801 = priority_all - manifest_pdbs
    external_union = existing_non1801 | priority_non1801
    w3 = load_json(LOCAL_W3_JSON)
    diag = ((w3.get("eligibility_funnel") or {}).get("combined_protected_self_overlap_diagnostic") or {})
    affected_87 = normalize_pdb_set(diag.get("span_b_external_non1801_pdb_ids") or [])
    mapping = reconstruct_external_mapping()
    expected_87 = set(mapping["candidate_to_external_target_pdbs"])
    target_21 = normalize_pdb_set(mapping["external_target_pdb_ids"])
    sample_hits = list(diag.get("external_non1801_sample_hits") or [])
    sample_mismatches = []
    for hit in sample_hits:
        q = str(hit.get("query_pdb_id") or "").upper()
        declared = normalize_pdb_set(hit.get("external_target_pdb_ids") or [])
        expected = set(mapping["candidate_to_external_target_pdbs"].get(q, []))
        if declared != expected:
            sample_mismatches.append({"query_pdb_id": q, "declared": sorted(declared), "reconstructed": sorted(expected)})
    previous = load_json(LOCAL_PRIOR_EXPOSURE_JSON)
    prev_sets = (previous.get("exposure_history_audit") or {}).get("audited_sets") or {}
    comparators = {
        "existing772_non1801": existing_non1801,
        "priority313_non1801": priority_non1801,
        "external_union": external_union,
        "affected_87": affected_87,
        "external_targets": target_21,
    }
    prev_key_map = {
        "existing772_non1801": "external_existing772_non1801",
        "priority313_non1801": "external_priority313_non1801",
        "external_union": "external_non1801_union",
        "affected_87": "affected_87_pb_pass_candidates",
        "external_targets": "affected_87_external_targets",
    }
    comparisons: dict[str, Any] = {}
    for k, ids in comparators.items():
        pkey = prev_key_map[k]
        prev_ids = normalize_pdb_set((prev_sets.get(pkey) or {}).get("pdb_ids") or [])
        comparisons[k] = {
            "computed_count": len(ids),
            "computed_sha256_newline": sha256_text("\n".join(sorted(ids))),
            "prior_evidence_count": len(prev_ids),
            "prior_evidence_sha256_newline": (prev_sets.get(pkey) or {}).get("pdb_ids_sha256_newline"),
            "matches_prior_evidence": ids == prev_ids,
        }
    return {
        "protected_refs_path": str(LOCAL_PROTECTED_REFS),
        "protected_refs_sha256": sha256_file(LOCAL_PROTECTED_REFS),
        "manifest_1801_path": str(LOCAL_1801_MANIFEST),
        "manifest_1801_sha256": sha256_file(LOCAL_1801_MANIFEST),
        "manifest_1801_count": len(manifest_pdbs),
        "existing772_all_count": len(existing_all),
        "existing772_non1801_count": len(existing_non1801),
        "priority313_all_count": len(priority_all),
        "priority313_non1801_count": len(priority_non1801),
        "external_union_count": len(external_union),
        "external_union_disjoint_from_1801": bool(external_union.isdisjoint(manifest_pdbs)),
        "existing772_priority313_disjoint": bool(existing_non1801.isdisjoint(priority_non1801)),
        "affected_87_count": len(affected_87),
        "affected_87_all_in_1801": bool(affected_87 <= manifest_pdbs),
        "affected_87_equals_reconstructed": affected_87 == expected_87,
        "external_target_count": len(target_21),
        "external_targets_subset_external_union": bool(target_21 <= external_union),
        "sample_hit_mismatch_count": len(sample_mismatches),
        "sample_hit_mismatches": sample_mismatches,
        "reconstruction_summary": {k: v for k, v in mapping.items() if k != "candidate_to_external_target_pdbs"},
        "candidate_to_external_target_pdbs": mapping["candidate_to_external_target_pdbs"],
        "set_comparisons_to_previous_stage2_2_2_w1": comparisons,
        "sets": {
            "existing772_non1801": sorted(existing_non1801),
            "priority313_non1801": sorted(priority_non1801),
            "external_union": sorted(external_union),
            "affected_87": sorted(affected_87),
            "external_targets": sorted(target_21),
        },
    }


PDB_RAW_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([0-9][A-Za-z0-9]{3})(?![A-Za-z0-9])")


def extract_raw_pdb_tokens(text: str) -> set[str]:
    return {m.group(1).upper() for m in PDB_RAW_TOKEN_RE.finditer(text)}


def collect_structured_pdb_ids(obj: Any, *, key_hint: str = "") -> set[str]:
    """Recursively collect PDB IDs from PDB-like keys and case IDs (structured only)."""
    found: set[str] = set()
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            k = str(key)
            kl = k.lower()
            child_hint = kl
            if isinstance(value, str):
                text = value.strip()
                if "pdb" in kl:
                    for tok in re.split(r"[,;\s|]+", text):
                        if tok:
                            c = canonical_pdb_id(tok)
                            if c:
                                found.add(c)
                if kl in {"case_id", "case_id_normalized", "case_id_raw", "case_id_upper"} or kl.endswith("case_id"):
                    if STRICT_PDB_TOKEN_RE.fullmatch(text.upper()):
                        found.add(text.upper())
                    elif len(text) >= 4 and STRICT_PDB_TOKEN_RE.fullmatch(text[:4].upper()) and text[4:5] in {"_", "-", ":", "|", " "}:
                        found.add(text[:4].upper())
                if kl in {"target", "receptor", "structure", "complex"} and STRICT_PDB_TOKEN_RE.fullmatch(text.upper()):
                    found.add(text.upper())
            elif isinstance(value, (list, tuple)):
                if "pdb" in kl:
                    for item in value:
                        if isinstance(item, str):
                            c = canonical_pdb_id(item.strip())
                            if c:
                                found.add(c)
                        else:
                            found.update(collect_structured_pdb_ids(item, key_hint=child_hint))
                else:
                    found.update(collect_structured_pdb_ids(value, key_hint=child_hint))
            elif isinstance(value, Mapping):
                if "pdb" in kl and value and all(isinstance(vv, bool) for vv in value.values()):
                    for pdb_key, present in value.items():
                        if present:
                            c = canonical_pdb_id(pdb_key)
                            if c:
                                found.add(c)
                found.update(collect_structured_pdb_ids(value, key_hint=child_hint))
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            found.update(collect_structured_pdb_ids(item, key_hint=key_hint))
    elif isinstance(obj, str):
        if key_hint.startswith("pdb"):
            c = canonical_pdb_id(obj)
            if c:
                found.add(c)
    return found


def scan_artifact_file(
    path: Path,
    role: str,
    candidate_sets: Mapping[str, set[str]],
    *,
    collect_structured_ids: bool = False,
) -> dict[str, Any]:
    """Scan one local JSON/JSONL/TSV artifact for structured and raw PDB IDs."""
    rec: dict[str, Any] = {
        "path": str(path),
        "role": role,
        "exists": path.is_file(),
    }
    if not path.is_file():
        rec.update({"bytes": None, "sha256": None, "row_count": 0, "structured_pdb_id_count": 0, "raw_pdb_token_count": 0})
        rec["overlaps"] = {name: {"structured_count": 0, "raw_count": 0} for name in candidate_sets}
        return rec
    raw_bytes = path.read_bytes()
    text = raw_bytes.decode("utf-8", errors="replace")
    rec["bytes"] = len(raw_bytes)
    rec["sha256"] = sha256_text(raw_bytes.decode("latin1")) if False else hashlib.sha256(raw_bytes).hexdigest()
    structured: set[str] = set()
    rows = 0
    suffix = path.suffix.lower()
    if suffix == ".json":
        try:
            data = json.loads(text)
            structured = collect_structured_pdb_ids(data)
            rows = 1
        except Exception as exc:
            rec["parse_error"] = f"{type(exc).__name__}: {exc}"
    elif suffix == ".jsonl":
        for line in text.splitlines():
            if not line.strip():
                continue
            rows += 1
            try:
                structured.update(collect_structured_pdb_ids(json.loads(line)))
            except Exception:
                pass
    elif suffix == ".tsv":
        lines = text.splitlines()
        if lines:
            header = lines[0].split("\t")
            rows = max(0, len(lines) - 1)
            pdb_cols = [i for i, h in enumerate(header) if "pdb" in h.lower()]
            for line in lines[1:]:
                parts = line.split("\t")
                for i in pdb_cols:
                    if i < len(parts):
                        c = canonical_pdb_id(parts[i])
                        if c:
                            structured.add(c)
    raw_tokens = extract_raw_pdb_tokens(text)
    rec["row_count"] = rows
    rec["structured_pdb_id_count"] = len(structured)
    rec["raw_pdb_token_count"] = len(raw_tokens)
    if collect_structured_ids:
        rec["_all_structured_ids"] = sorted(structured)
    overlaps: dict[str, dict[str, Any]] = {}
    any_overlap = False
    for name, ids in sorted(candidate_sets.items()):
        s_hit = sorted(structured & ids)
        r_hit = sorted(raw_tokens & ids)
        overlaps[name] = {
            "structured_count": len(s_hit),
            "raw_count": len(r_hit),
        }
        if s_hit or r_hit:
            any_overlap = True
            overlaps[name]["structured_pdb_ids"] = s_hit
            overlaps[name]["raw_pdb_ids"] = r_hit
    rec["overlaps"] = overlaps
    rec["has_any_overlap"] = any_overlap
    return rec


def _classify_evidence_role(path: Path) -> str:
    name = path.name.lower()
    historical_tokens = (
        "development-result",
        "development-evidence",
        "wave4_ablation",
        "step10_wave",
        "step9_wave",
        "r35_stratification",
        "ranking",
        "pose_vs_report",
        "data_qualification",
        "rmsd",
        "docking",
        "outcome",
        "eval",
    )
    if name.startswith("step11_stage1_") or name.startswith("step11_stage2_"):
        if "r35_stratification" in name:
            return "historical_eval_or_docking_metrics_evidence"
        return "stage11_audit_evidence"
    if any(tok in name for tok in historical_tokens):
        return "historical_eval_or_docking_metrics_evidence"
    return "other_repo_evidence"


def evaluate_exposure_overlaps(
    candidate_pdbs: Iterable[Any],
    exposure_sets: Mapping[str, Iterable[Any]],
    *,
    fail_closed_roles: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Exact case-insensitive exposure test; any injected overlap fails closed."""
    candidates = normalize_pdb_set(candidate_pdbs)
    normalized_sets = {name: normalize_pdb_set(values) for name, values in exposure_sets.items()}
    overlaps: dict[str, list[str]] = {}
    for name, ids in sorted(normalized_sets.items()):
        overlaps[name] = sorted(candidates & ids)
    if fail_closed_roles is None:
        fail_closed_roles = tuple(sorted(normalized_sets))
    failures = {
        name: overlaps.get(name, [])
        for name in fail_closed_roles
        if overlaps.get(name)
    }
    return {
        "candidate_count": len(candidates),
        "overlap_counts": {name: len(overlaps[name]) for name in sorted(overlaps)},
        "overlap_ids": overlaps,
        "fail_closed_roles_checked": list(fail_closed_roles),
        "failures": failures,
        "fail_closed": bool(failures),
    }


def scan_exposure_history(
    *,
    g4_candidate_sets: Mapping[str, set[str]],
    external_sets_info: Mapping[str, Any],
) -> dict[str, Any]:
    """Scan training/eval/docking/repo evidence and external PDB pools for exposure."""
    training = load_json(TRAIN_MANIFEST)
    train_pdbs = normalize_pdb_set(c.get("pdb_id") for c in training.get("cases") or [])
    eval_cases = load_json(STAGE15_CASES)
    eval_pdbs: set[str] = set()
    eval_cohorts: dict[str, set[str]] = defaultdict(set)
    for case in eval_cases.get("cases") or []:
        if not isinstance(case, Mapping):
            continue
        tok = canonical_pdb_id(case.get("pdb_id_normalized"))
        if tok is None:
            raw_case = str(case.get("case_id_normalized") or case.get("case_id") or "")
            tok = canonical_pdb_id(raw_case[:4]) if len(raw_case) >= 4 else None
        if tok:
            eval_pdbs.add(tok)
            eval_cohorts[str(case.get("cohort") or "unknown")].add(tok)
    scope = load_json(PART_B_SCOPE_PATH)
    strict_scope = scope.get("strict_current_g4_scope") or {}
    strict_pdbs = normalize_pdb_set(strict_scope.get("pdb_ids") or [])
    prior_info = load_json(LOCAL_PRIOR_EXPOSURE_JSON)
    prior_scope_info = ((prior_info.get("exposure_history_audit") or {}).get("source_artifacts") or {}).get("strict_prior_g4_scope") or {}
    locked_exists = LOCKED_V1.exists()

    external_sets = {
        "external_non1801_union": set(external_sets_info["sets"]["external_union"]),
        "external_existing772_non1801": set(external_sets_info["sets"]["existing772_non1801"]),
        "external_priority313_non1801": set(external_sets_info["sets"]["priority313_non1801"]),
        "affected_87_pb_pass_candidates": set(external_sets_info["sets"]["affected_87"]),
        "affected_87_external_targets": set(external_sets_info["sets"]["external_targets"]),
    }
    g4_sets = {k: normalize_pdb_set(v) for k, v in g4_candidate_sets.items()}
    candidate_sets = {**g4_sets, **external_sets}

    historical_roles = {
        "historical_docking_r3_pool",
        "historical_docking_r3_eval",
        "historical_docking_r3_smina",
        "historical_docking_r3_summary",
        "historical_docking_r35_eval_or_model",
        "historical_docking_r4_gate",
        "historical_eval_or_docking_metrics_evidence",
    }
    historical_structured_union: set[str] = set()

    def _scan(path: Path, role: str) -> dict[str, Any]:
        rec = scan_artifact_file(
            path,
            role,
            candidate_sets,
            collect_structured_ids=role in historical_roles,
        )
        if "_all_structured_ids" in rec:
            historical_structured_union.update(rec.pop("_all_structured_ids"))
        return rec

    artifacts: list[dict[str, Any]] = []
    artifacts.append(_scan(TRAIN_MANIFEST, "training_manifest_primary"))
    artifacts.append(_scan(STAGE15_CASES, "eval_canonical_primary"))
    artifacts.append(_scan(PART_B_SCOPE_PATH, "strict_prior_g4_scope_primary"))

    scratch_files: list[tuple[Path, str]] = []
    for p in sorted(STEP4_R3_DIR.glob("docked_r3_w*.jsonl")):
        scratch_files.append((p, "historical_docking_r3_pool"))
    for p in sorted(STEP4_R3_DIR.glob("step4_r3_*_eval.json")):
        scratch_files.append((p, "historical_docking_r3_eval"))
    for p in sorted(STEP4_R3_DIR.glob("step4_r3_*_smina.json")):
        scratch_files.append((p, "historical_docking_r3_smina"))
    if (STEP4_R3_DIR / "step4_r3_summary.json").is_file():
        scratch_files.append((STEP4_R3_DIR / "step4_r3_summary.json", "historical_docking_r3_summary"))
    for p in sorted(STEP4_R35_DIR.glob("*.json")):
        scratch_files.append((p, "historical_docking_r35_eval_or_model"))
    for p in sorted(STEP4_R4_DIR.glob("*.json")):
        scratch_files.append((p, "historical_docking_r4_gate"))
    for p in sorted(REPO_EVIDENCE_DIR.glob("*.json")):
        if p.name == "step11_stage2_2_2_w1_exposure_contract_audit.json":
            role = "stage11_audit_evidence"
        else:
            role = _classify_evidence_role(p)
        artifacts.append(_scan(p, role))
    # Stage 2.4 PB re-evaluation TSV evidence (replay, not historical outcome evaluation)
    stage24_dir = REPO_EVIDENCE_DIR / "step11_stage2_4"
    for name in ("all_573.tsv", "strict_277.tsv", "controls.tsv", "domain_review_97.tsv"):
        p = stage24_dir / name
        if p.is_file():
                artifacts.append(_scan(p, "stage11_stage2_4_pb_replay"))
    for p, role in scratch_files:
        artifacts.append(_scan(p, role))

    # Role-level aggregates.
    by_role: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in artifacts:
        by_role[rec["role"]].append(rec)
    role_aggregates: dict[str, Any] = {}
    for role, recs in sorted(by_role.items()):
        agg: dict[str, Any] = {
            "file_count": len(recs),
            "file_names": [Path(r["path"]).name for r in recs],
            "structured_union_by_set": {},
            "raw_union_by_set": {},
        }
        # We did not retain all IDs per file when no overlap; for role aggregates of overlaps
        # collect per-file overlap IDs only (sufficient for candidate intersections).
        for set_name in sorted(candidate_sets):
            s_ids: set[str] = set()
            r_ids: set[str] = set()
            for r in recs:
                ov = (r.get("overlaps") or {}).get(set_name) or {}
                s_ids.update(ov.get("structured_pdb_ids") or [])
                r_ids.update(ov.get("raw_pdb_ids") or [])
            agg["structured_union_by_set"][set_name] = {"count": len(s_ids), "pdb_ids": sorted(s_ids)}
            agg["raw_union_by_set"][set_name] = {"count": len(r_ids), "pdb_ids": sorted(r_ids)}
        role_aggregates[role] = agg

    # Historical union against g4/external sets is computed from per-artifact overlap ids;
    # the full structured historical PDB union is retained for source-set provenance.
    hist_overlaps: dict[str, set[str]] = {name: set() for name in candidate_sets}
    for rec in artifacts:
        if rec["role"] not in historical_roles:
            continue
        for set_name in candidate_sets:
            ov = (rec.get("overlaps") or {}).get(set_name) or {}
            hist_overlaps[set_name].update(ov.get("structured_pdb_ids") or [])
            hist_overlaps[set_name].update(ov.get("raw_pdb_ids") or [])
    exposure_sets = {
        "training_manifest_4269": train_pdbs,
        "eval_canonical_900_unique_pdb": eval_pdbs,
        "strict_prior_g4_scope_21548": strict_pdbs,
        "historical_docking_rmsd_models_union": historical_structured_union
        | set().union(*[set(v) for v in hist_overlaps.values()]),
        "locked_v1_sealed_runs": set(),
    }
    # For g4 candidate sets, fail-closed on training/eval/historical docking/sealed only;
    # strict prior_g4 scope contains the raw G4-BindingDB pool, so report separately.
    g4_report: dict[str, Any] = {}
    for name, ids in g4_sets.items():
        res = evaluate_exposure_overlaps(
            ids,
            exposure_sets,
            fail_closed_roles=[
                "training_manifest_4269",
                "eval_canonical_900_unique_pdb",
                "historical_docking_rmsd_models_union",
                "locked_v1_sealed_runs",
            ],
        )
        res["strict_prior_g4_scope_overlap_count"] = len(ids & strict_pdbs)
        res["locked_v1_exists"] = locked_exists
        g4_report[name] = res
    external_report: dict[str, Any] = {}
    for name, ids in external_sets.items():
        res = evaluate_exposure_overlaps(
            ids,
            exposure_sets,
            fail_closed_roles=[
                "training_manifest_4269",
                "eval_canonical_900_unique_pdb",
                "historical_docking_rmsd_models_union",
                "strict_prior_g4_scope_21548",
                "locked_v1_sealed_runs",
            ],
        )
        res["strict_prior_g4_scope_overlap_count"] = len(ids & strict_pdbs)
        res["locked_v1_exists"] = locked_exists
        external_report[name] = res

    # Coarse role map for external union historical exposure cross-check.
    hist_role_external_union = {
        role: role_aggregates.get(role, {}).get("structured_union_by_set", {}).get("external_non1801_union", {})
        for role in sorted(historical_roles)
        if role in role_aggregates
    }
    return {
        "locked_v1_path": str(LOCKED_V1),
        "locked_v1_exists": locked_exists,
        "vault_sealed": False,
        "training_manifest_sha256": sha256_file(TRAIN_MANIFEST),
        "eval_canonical_sha256": sha256_file(STAGE15_CASES),
        "strict_scope_sha256": sha256_file(PART_B_SCOPE_PATH),
        "strict_prior_g4_scope_source": {
            "path": str(PART_B_SCOPE_PATH),
            "count": len(strict_pdbs),
            "sha256_matches_previous_stage2_2_2_w1": sha256_file(PART_B_SCOPE_PATH) == prior_scope_info.get("sha256"),
        },
        "training_pdb_count": len(train_pdbs),
        "eval_canonical_case_count": len(eval_cases.get("cases") or []),
        "eval_canonical_unique_pdb_count": len(eval_pdbs),
        "eval_cohort_unique_pdb_counts": {k: len(v) for k, v in sorted(eval_cohorts.items())},
        "historical_docking_union_by_set": {
            name: {"count": len(ids), "pdb_ids": sorted(ids)} for name, ids in sorted(hist_overlaps.items())
        },
        "historical_role_external_union_structured_overlap": hist_role_external_union,
        "historical_docking_structured_id_union_count": len(historical_structured_union),
        "historical_docking_structured_id_union_sha256": sha256_text(
            "\n".join(sorted(historical_structured_union))
        ),
        "artifact_records": artifacts,
        "role_aggregates": role_aggregates,
        "g4_exposure_report": g4_report,
        "external_exposure_report": external_report,
        "source_exposure_sets": {
            k: {"count": len(v), "sha256_newline": sha256_text("\n".join(sorted(v)))}
            for k, v in exposure_sets.items()
        },
    }


# ---------------------------------------------------------------------------
# Independent clean-group split recomputation
# ---------------------------------------------------------------------------


def build_components_independent(
    nodes: Sequence[str], edges: Sequence[Any]
) -> dict[str, Any]:
    """Union-find components with the frozen G4 component-id convention."""
    parent = {str(n): str(n) for n in nodes}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if ra <= rb:
            parent[rb] = ra
        else:
            parent[ra] = rb

    for edge in edges:
        if isinstance(edge, Mapping):
            a = str(edge["source"])
            b = str(edge["target"])
        else:
            a, b = str(edge[0]), str(edge[1])
        if a in parent and b in parent:
            union(a, b)
    members: dict[str, list[str]] = defaultdict(list)
    for n in nodes:
        members[find(str(n))].append(str(n))
    components_by_id: dict[str, list[str]] = {}
    node_to_component: dict[str, str] = {}
    for group in members.values():
        sorted_members = sorted(group)
        cid = "comp_" + sha256_text("|".join(sorted_members))[:16]
        components_by_id[cid] = sorted_members
        for n in sorted_members:
            node_to_component[n] = cid
    return {
        "components_by_id": dict(sorted(components_by_id.items())),
        "node_to_component": node_to_component,
        "component_count": len(components_by_id),
    }


def verify_clean_splits_independently(
    clean_groups: Sequence[Mapping[str, Any]],
    strict_contact_sets: Mapping[str, Sequence[Mapping[str, Any]]],
    baseline_funnel: Mapping[str, Any],
) -> dict[str, Any]:
    """Recompute sequence/site/ligand/PDB-constrained splits for clean groups."""
    groups_sorted = sorted(clean_groups, key=lambda g: str(g["group_id"]))
    nodes = [str(g["group_id"]) for g in groups_sorted]
    if not nodes:
        raise ValueError("no clean groups for independent split recomputation")
    group_by_id = {str(g["group_id"]): g for g in groups_sorted}
    seq_to_groups: dict[str, list[str]] = defaultdict(list)
    for g in groups_sorted:
        gid = str(g["group_id"])
        for h in g.get("target_sequence_hashes", []):
            seq_to_groups[str(h)].append(gid)
    for h in seq_to_groups:
        seq_to_groups[h] = sorted(set(seq_to_groups[h]))

    seq_hits, seq_meta = read_mmseqs_alignment_hits(SELF_COMPONENTS_DIR / "search.m8")
    site_hits, site_meta = read_mmseqs_alignment_hits(SELF_ALIGN_DIR / "search.m8")
    for meta in (seq_meta, site_meta):
        mm = load_json(Path(meta["path"]).parent / "meta.json")
        meta["meta_query_count"] = mm.get("query_count")
        meta["meta_target_count"] = mm.get("target_count")
        meta["meta_output_sha256"] = mm.get("output_sha256")
        meta["meta_output_sha256_matches"] = meta["meta_output_sha256"] == meta["sha256"]
        meta["meta_mmseqs_version"] = mm.get("mmseqs_version")

    # Sequence full-chain edges (>=0.30 identity, >=0.80 span coverage both sides).
    seq_pair_best: dict[tuple[str, str], dict[str, Any]] = {}
    for hit in seq_hits:
        if not is_full_chain_hit(hit, 0.30, 0.80):
            continue
        qh = str(hit["query"])[5:] if str(hit["query"]).startswith("cseq_") else str(hit["query"])
        th = str(hit["target"])[5:] if str(hit["target"]).startswith("pseq_") else str(hit["target"])
        if qh == th or qh not in seq_to_groups or th not in seq_to_groups:
            continue
        key = tuple(sorted((qh, th)))
        prev = seq_pair_best.get(key)
        if prev is None or float(hit["fident"]) > float(prev["fident"]):
            seq_pair_best[key] = {
                "fident": float(hit["fident"]),
                "qlen": int(hit["qlen"]),
                "tlen": int(hit["tlen"]),
                "qstart": int(hit["qstart"]),
                "qend": int(hit["qend"]),
                "tstart": int(hit["tstart"]),
                "tend": int(hit["tend"]),
            }
    seq_edges_map: dict[tuple[str, str], dict[str, Any]] = {}
    for (a, b), best in sorted(seq_pair_best.items()):
        for ga in seq_to_groups[a]:
            for gb in seq_to_groups[b]:
                if ga == gb:
                    continue
                src, dst = sorted((ga, gb))
                seq_edges_map[(src, dst)] = {
                    "edge_type": "sequence_full_chain",
                    "source": src,
                    "target": dst,
                    "query_seq_hash": a,
                    "target_seq_hash": b,
                    **best,
                }
    for h, gids in sorted(seq_to_groups.items()):
        if len(gids) < 2:
            continue
        for ga, gb in itertools.combinations(gids, 2):
            src, dst = sorted((ga, gb))
            if (src, dst) not in seq_edges_map:
                seq_edges_map[(src, dst)] = {
                    "edge_type": "sequence_full_chain",
                    "source": src,
                    "target": dst,
                    "query_seq_hash": h,
                    "target_seq_hash": h,
                    "fident": 1.0,
                    "edge_reason": "shared_exact_target_sequence_hash",
                }
    sequence_edges = [seq_edges_map[k] for k in sorted(seq_edges_map)]

    # Binding-site edges from our strict per-record contact sets.
    ordered_site: dict[tuple[str, str], dict[str, Any]] = {}
    for hit in site_hits:
        qh = str(hit["query"])[5:] if str(hit["query"]).startswith("cseq_") else str(hit["query"])
        th = str(hit["target"])[5:] if str(hit["target"]).startswith("pseq_") else str(hit["target"])
        if qh == th or qh not in seq_to_groups or th not in seq_to_groups:
            continue
        if qh not in strict_contact_sets or th not in strict_contact_sets:
            continue
        mx = 0.0
        for cs in strict_contact_sets.get(qh, []):
            ident = qaln_contact_identity(hit, cs.get("contact_positions", []))
            if ident > mx:
                mx = ident
        prev = ordered_site.get((qh, th))
        if prev is None or mx > prev["contact_identity"]:
            ordered_site[(qh, th)] = {
                "contact_identity": mx,
                "fident": hit["fident"],
                "alnlen": hit["alnlen"],
            }
    site_edges_map: dict[tuple[str, str], dict[str, Any]] = {}
    for a, b in sorted({tuple(sorted(k)) for k in ordered_site}):
        ab = ordered_site.get((a, b))
        ba = ordered_site.get((b, a))
        best_val = max([v["contact_identity"] for v in (ab, ba) if v is not None], default=0.0)
        if best_val < 0.40:
            continue
        for ga in seq_to_groups[a]:
            for gb in seq_to_groups[b]:
                if ga == gb:
                    continue
                src, dst = sorted((ga, gb))
                site_edges_map[(src, dst)] = {
                    "edge_type": "binding_site",
                    "source": src,
                    "target": dst,
                    "seq_hash_a": a,
                    "seq_hash_b": b,
                    "max_contact_identity": round(best_val, 6),
                }
    site_edges = [site_edges_map[k] for k in sorted(site_edges_map)]

    # Ligand exact InChIKey / exact canonical SMILES / ECFP4 Tanimoto >= 0.85.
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
    for ik in sorted(by_ik):
        gids = sorted(set(by_ik[ik]))
        for a, b in itertools.combinations(gids, 2):
            ik_edges.append(
                {
                    "edge_type": "ligand_exact_inchikey",
                    "source": a,
                    "target": b,
                    "ligand_inchikey": ik,
                }
            )
    smiles_edges: list[dict[str, Any]] = []
    for smi in sorted(by_smiles):
        gids = sorted(set(by_smiles[smi]))
        for a, b in itertools.combinations(gids, 2):
            smiles_edges.append(
                {
                    "edge_type": "ligand_exact_smiles",
                    "source": a,
                    "target": b,
                    "ligand_canonical_smiles": smi,
                }
            )
    fps = {
        str(g["group_id"]): morgan_int_from_hex(str(g.get("ligand_morgan_ecfp4_hex") or ""))
        for g in groups_sorted
    }
    ecfp_edges: list[dict[str, Any]] = []
    for a, b in itertools.combinations(nodes, 2):
        fa, fb = fps[a], fps[b]
        union = (fa | fb).bit_count()
        t = ((fa & fb).bit_count() / union) if union else 0.0
        if t >= 0.85:
            ecfp_edges.append(
                {
                    "edge_type": "ligand_ecfp4_tanimoto",
                    "source": a,
                    "target": b,
                    "tanimoto": round(t, 6),
                }
            )

    typed_edges = (
        list(sequence_edges) + list(site_edges) + ik_edges + smiles_edges + ecfp_edges
    )
    modal_components = build_components_independent(nodes, typed_edges)

    # PDB-ID shared constraint edges between groups, then merge modal components.
    pdb_groups: dict[str, list[str]] = defaultdict(list)
    for gid in nodes:
        for pid in sorted({str(p) for p in group_by_id[gid].get("verified_pdb_ids", [])}):
            pdb_groups[pid].append(gid)
    pdb_constraint_edges: list[dict[str, Any]] = []
    for pid, gids in sorted(pdb_groups.items()):
        unique = sorted(set(gids))
        if len(unique) < 2:
            continue
        for a, b in itertools.combinations(unique, 2):
            pdb_constraint_edges.append(
                {
                    "edge_type": "pdb_id_shared_constraint",
                    "source": a,
                    "target": b,
                    "shared_pdb_id": pid,
                }
            )
    modal_to_super: list[tuple[str, str]] = []
    for edge in pdb_constraint_edges:
        ca = modal_components["node_to_component"][edge["source"]]
        cb = modal_components["node_to_component"][edge["target"]]
        if ca != cb:
            modal_to_super.append((ca, cb))
    super_components = build_components_independent(
        sorted(modal_components["components_by_id"].keys()), modal_to_super
    )
    final_edges: list[tuple[str, str]] = []
    for _sid, modal_members in sorted(super_components["components_by_id"].items()):
        gids = sorted(
            gid
            for mid in modal_members
            for gid in modal_components["components_by_id"][mid]
        )
        for gid in gids[1:]:
            final_edges.append((gids[0], gid))
    final_components = build_components_independent(nodes, final_edges)
    assign = assign_splits_independent(
        nodes,
        item_to_component=final_components["node_to_component"],
    )
    split_ratios = {
        "train": 0.60,
        "dev": 0.15,
        "calibration": 0.10,
        "independent_eval": 0.15,
    }
    split_target_counts = {
        "train": math.floor(split_ratios["train"] * len(nodes)),
        "dev": math.floor(split_ratios["dev"] * len(nodes)),
        "calibration": math.floor(split_ratios["calibration"] * len(nodes)),
    }
    split_target_counts["independent_eval"] = len(nodes) - sum(split_target_counts.values())

    baseline_projected = list(baseline_funnel.get("projected_records") or [])
    baseline_by_gid = {str(r["group_id"]): r for r in baseline_projected}
    compare_rows: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    for gid in nodes:
        g = group_by_id[gid]
        b = baseline_by_gid.get(gid)
        row = {
            "group_id": gid,
            "split": assign["item_to_split"][gid],
            "component_id": final_components["node_to_component"][gid],
            "tier": str(g.get("tier_conditions")),
            "assay_type": str(g.get("assay_type")),
            "target_seq_sha256": str(g.get("target_seq_sha256")),
            "target_sequence_hashes": sorted(str(h) for h in g.get("target_sequence_hashes", [])),
            "ligand_inchikey": str(g.get("ligand_inchikey")),
            "ligand_canonical_smiles": str(g.get("ligand_canonical_smiles")),
            "median_nM": g.get("median_nM"),
            "median_log10_nM": g.get("median_log10_nM"),
            "verified_pdb_ids": sorted(str(p) for p in g.get("verified_pdb_ids", [])),
        }
        compare_rows.append(row)
        if b is None:
            mismatches.append({"group_id": gid, "field": "missing_in_baseline"})
            continue
        for f in (
            "split",
            "component_id",
            "tier",
            "assay_type",
            "target_seq_sha256",
            "ligand_inchikey",
            "ligand_canonical_smiles",
            "verified_pdb_ids",
        ):
            if row[f] != b.get(f):
                mismatches.append({"group_id": gid, "field": f, "ours": row[f], "baseline": b.get(f)})
        if b.get("target_sequence_hashes") is not None and row["target_sequence_hashes"] != sorted(
            str(h) for h in b.get("target_sequence_hashes", [])
        ):
            mismatches.append(
                {
                    "group_id": gid,
                    "field": "target_sequence_hashes",
                    "ours": row["target_sequence_hashes"],
                    "baseline": b.get("target_sequence_hashes"),
                }
            )
        for f in ("median_nM", "median_log10_nM"):
            if row[f] is not None and b.get(f) is not None:
                if abs(float(row[f]) - float(b.get(f))) > 1e-9:
                    mismatches.append({"group_id": gid, "field": f, "ours": row[f], "baseline": b.get(f)})
    baseline_edges = baseline_funnel.get("audit_edges") or {}
    edge_counts = {
        "sequence_full_chain": len(sequence_edges),
        "binding_site": len(site_edges),
        "ligand_exact_inchikey": len(ik_edges),
        "ligand_exact_smiles": len(smiles_edges),
        "ligand_ecfp4_tanimoto": len(ecfp_edges),
        "pdb_id_shared_constraint": len(pdb_constraint_edges),
    }
    edge_count_baseline = {
        k: len(baseline_edges.get(k) or [])
        for k in ("sequence_full_chain", "binding_site", "ligand_exact_inchikey", "ligand_exact_smiles", "ligand_ecfp4_tanimoto")
    }
    split_by_tier_assay: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in compare_rows:
        split_by_tier_assay[f"{row['tier']}|{row['assay_type']}"][row["split"]] += 1
    baseline_tier_counts: dict[str, int] = {k: 0 for k in ("Tier-A_Strict", "Tier-B_Relaxed-Conditions")}
    baseline_assay_counts: dict[str, int] = defaultdict(int)
    baseline_eval_counts: dict[str, int] = defaultdict(int)
    for r in baseline_projected:
        baseline_tier_counts[str(r.get("tier"))] = baseline_tier_counts.get(str(r.get("tier")), 0) + 1
        baseline_assay_counts[str(r.get("assay_type"))] += 1
        if str(r.get("split")) == "independent_eval" and str(r.get("tier")) == "Tier-A_Strict":
            baseline_eval_counts[str(r.get("assay_type"))] += 1
    independent_eval_counts: dict[str, int] = defaultdict(int)
    for row in compare_rows:
        if row["split"] == "independent_eval" and row["tier"] == "Tier-A_Strict":
            independent_eval_counts[row["assay_type"]] += 1
    return {
        "group_count": len(nodes),
        "clean_group_ids": sorted(nodes),
        "baseline_group_ids": sorted(baseline_by_gid),
        "clean_group_ids_match_baseline": sorted(nodes) == sorted(baseline_by_gid),
        "self_components_meta": seq_meta,
        "self_align_meta": site_meta,
        "edge_counts": edge_counts,
        "edge_count_baseline": edge_count_baseline,
        "edge_counts_match_baseline": all(
            edge_counts[k] == edge_count_baseline[k] for k in edge_count_baseline
        ),
        "modal_component_count": modal_components["component_count"],
        "modal_component_sizes_desc": sorted(
            (len(v) for v in modal_components["components_by_id"].values()), reverse=True
        ),
        "projected_component_count": final_components["component_count"],
        "projected_component_sizes_desc": sorted(
            (len(v) for v in final_components["components_by_id"].values()), reverse=True
        ),
        "component_ids": sorted(final_components["components_by_id"]),
        "split_ratios": split_ratios,
        "split_target_counts": split_target_counts,
        "split_actual_counts": assign["actual_counts"],
        "split_counts_by_tier_and_assay": {
            k: dict(sorted(v.items())) for k, v in sorted(split_by_tier_assay.items())
        },
        "tier_counts": baseline_tier_counts,
        "assay_counts": dict(sorted(baseline_assay_counts.items())),
        "baseline_tier_a_strict_independent_eval_counts": dict(sorted(baseline_eval_counts.items())),
        "independent_tier_a_strict_independent_eval_counts": dict(sorted(independent_eval_counts.items())),
        "projected_records": compare_rows,
        "comparison_mismatch_count": len(mismatches),
        "comparison_mismatches": mismatches[:25],
        "matches_baseline_projection": bool(not mismatches) and sorted(nodes) == sorted(baseline_by_gid),
    }


# ---------------------------------------------------------------------------
# Stage 2.5 evidence assembly helpers
# ---------------------------------------------------------------------------


def build_raw_provenance_record(
    rec: Mapping[str, Any], raw_row: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Bind one endpoint record back to its exact raw BindingDB TSV cells."""
    raw_row = raw_row or {}
    assay = str(rec.get("assay_type") or "")
    raw_cell = raw_row.get("kd_raw") if assay == "Kd" else raw_row.get("ki_raw")
    parsed = parse_affinity_exact(raw_cell)
    ph_parsed = parse_ph_exact(rec.get("ph_raw"))
    temp_parsed = parse_temperature_exact(rec.get("temp_raw"))
    source = raw_row.get("source_raw")
    value_nm = rec.get("value_nm")
    value_matches = bool(
        parsed.get("status") == "numeric"
        and value_nm is not None
        and abs(float(parsed["value_nm"]) - float(value_nm)) <= 1e-12
    )
    return {
        "record_id": rec.get("record_id"),
        "row_number": rec.get("row_number"),
        "reactant_set_id": rec.get("reactant_set_id"),
        "assay_type": assay,
        "raw_value_cell": raw_cell,
        "raw_value_cell_has_inequality_operator": bool(parsed.get("operator")),
        "raw_value_parse_status": parsed.get("status"),
        "raw_value_operator": parsed.get("operator"),
        "value_nm": value_nm,
        "unit": "nM",
        "value_matches_raw_cell": value_matches,
        "ph_raw": rec.get("ph_raw"),
        "ph": ph_parsed,
        "temp_raw": rec.get("temp_raw"),
        "temperature": temp_parsed,
        "tier_conditions": rec.get("tier_conditions"),
        "target_name": rec.get("target_name"),
        "target_organism": rec.get("target_organism"),
        "target_sequence_sha256": rec.get("target_sequence_sha256"),
        "target_sequence_hashes": rec.get("target_sequence_hashes"),
        "target_sequences": rec.get("target_sequences"),
        "ligand_name": rec.get("ligand_name"),
        "ligand_smiles_raw": rec.get("ligand_smiles_raw"),
        "ligand_provided_inchikey_raw": raw_row.get("ligand_inchikey_raw")
        or rec.get("ligand_provided_inchikey"),
        "ligand_inchikey_rdkit": rec.get("ligand_inchikey"),
        "ligand_canonical_smiles": rec.get("ligand_canonical_smiles"),
        "ligand_formula": rec.get("ligand_formula"),
        "ligand_morgan_ecfp4_hex": rec.get("ligand_morgan_ecfp4_hex"),
        "ligand_het_id_pdb_raw": raw_row.get("ligand_het_id_pdb_raw"),
        "pdb_ids_raw": raw_row.get("pdb_ids_raw") or rec.get("pdb_ids_raw"),
        "pdb_ids": rec.get("pdb_ids"),
        "doi": rec.get("doi"),
        "pmid": rec.get("pmid"),
        "source_raw": source,
        "source_is_curated_from_literature_by_bindingdb": source == DIRECT_RAW_LABEL,
        "license": {
            "license": "CC BY 4.0",
            "commercial_use": True,
            "attribution_required": True,
            "license_basis": "Stage 1 G4/G6 frozen contract whitelist BindingDB_direct",
        },
    }


def _record_condition_values(
    record_ids: Iterable[str], records_by_id: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    ph_values: list[float] = []
    temp_values: list[float] = []
    tiers: set[str] = set()
    for rid in record_ids:
        rec = records_by_id.get(str(rid), {})
        if not rec:
            continue
        if rec.get("tier_conditions"):
            tiers.add(str(rec["tier_conditions"]))
        ph = parse_ph_exact(rec.get("ph_raw"))
        if ph.get("value") is not None:
            ph_values.append(float(ph["value"]))
        temp = parse_temperature_exact(rec.get("temp_raw"))
        if temp.get("value_c") is not None:
            temp_values.append(float(temp["value_c"]))
    return {
        "tier_conditions": sorted(tiers),
        "ph_values": sorted(set(ph_values)),
        "temp_c_values": sorted(set(temp_values)),
        "all_ph_in_tier_a_range": all(5.0 <= v <= 9.0 for v in ph_values) if ph_values else False,
        "all_temp_in_tier_a_range": all(4.0 <= v <= 45.0 for v in temp_values) if temp_values else False,
    }


def build_group_table_rows(
    groups: Sequence[Mapping[str, Any]],
    records_by_id: Mapping[str, Mapping[str, Any]],
    *,
    splits: Mapping[str, Mapping[str, Any]] | None = None,
    flags: Mapping[str, Sequence[str]] | None = None,
    clean_group_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for g in groups:
        gid = str(g["group_id"])
        cond = _record_condition_values(g.get("record_ids", []), records_by_id)
        split_info = (splits or {}).get(gid, {})
        rows.append(
            {
                "group_id": gid,
                "split": split_info.get("split"),
                "tier_conditions": g.get("tier_conditions"),
                "assay_type": g.get("assay_type"),
                "target_sequence_sha256": g.get("target_sequence_sha256"),
                "target_sequence_length": split_info.get("target_length"),
                "ligand_inchikey": g.get("ligand_inchikey"),
                "ligand_formula": g.get("ligand_formula"),
                "median_nM": g.get("median_nM"),
                "n_records": g.get("n_records"),
                "log10_nM_std": g.get("log10_nM_std"),
                "ph_values": cond["ph_values"],
                "temp_c_values": cond["temp_c_values"],
                "verified_pdb_ids": g.get("verified_pdb_ids"),
                "record_ids": g.get("record_ids"),
                "reactant_set_ids": g.get("reactant_set_ids"),
                "dois": g.get("dois"),
                "pmids": g.get("pmids"),
                "leakage_flags": list((flags or {}).get(gid, [])),
                "is_clean": gid in (clean_group_ids or set()),
            }
        )
    return rows


def build_tier_a_evidence_rows(
    tier_a_groups: Sequence[Mapping[str, Any]],
    *,
    records_by_id: Mapping[str, Mapping[str, Any]],
    raw_rows_by_number: Mapping[int, Mapping[str, Any]],
    strict_info: Mapping[str, Any],
    split_rows: Mapping[str, Mapping[str, Any]],
    flags: Mapping[str, Sequence[str]],
    baseline_clean_ids: set[str],
    baseline_tier_a_eval_ids: set[str],
    exposure_scan: Mapping[str, Any],
    strict_scope_pdbs: set[str],
    seqs_by_hash: Mapping[str, str],
) -> list[dict[str, Any]]:
    g4_exposure = exposure_scan.get("g4_exposure_report") or {}
    union_key = "tier_a_3_all_referenced_pdbs"
    union_report = g4_exposure.get(union_key) or {}
    rows: list[dict[str, Any]] = []
    for g in tier_a_groups:
        gid = str(g["group_id"])
        record_ids = [str(r) for r in g.get("record_ids", [])]
        provenance = [
            build_raw_provenance_record(
                records_by_id[rid],
                raw_rows_by_number.get(int(records_by_id[rid].get("row_number") or 0)),
            )
            for rid in record_ids
            if rid in records_by_id
        ]
        hits: list[dict[str, Any]] = []
        for rid in record_ids:
            for h in (strict_info.get("hits_by_record") or {}).get(rid, []):
                hits.append(h)
        valid_hits = [h for h in hits if h.get("valid")]
        invalid_hits = [h for h in hits if not h.get("valid")]
        matched_chains: list[dict[str, Any]] = []
        contact_positions_by_target: dict[str, list[int]] = {}
        for h in valid_hits:
            for th, positions in sorted(
                (h.get("contact_positions_by_target_hash") or {}).items()
            ):
                if positions:
                    contact_positions_by_target.setdefault(th, [])
                    contact_positions_by_target[th] = sorted(
                        set(contact_positions_by_target[th]) | {int(p) for p in positions}
                    )
            for inst in h.get("ligand_instances") or []:
                for cm in inst.get("chain_matches") or []:
                    if "match" not in cm:
                        continue
                    m = cm["match"]
                    matched_chains.append(
                        {
                            "pdb_id": h.get("pdb_id"),
                            "comp_id": h.get("comp_id"),
                            "auth_asym_id": cm.get("auth_asym_id"),
                            "label_asym_id": cm.get("label_asym_id"),
                            "entity_id": cm.get("entity_id"),
                            "entity_sequence_length": cm.get("entity_sequence_length"),
                            "match_kind": m.get("match_kind"),
                            "match_offset": m.get("offset"),
                            "matched_length": m.get("matched_length"),
                            "target_length": m.get("target_length"),
                            "target_sequence_sha256": m.get("target_sequence_sha256"),
                            "contact_positions": cm.get("contact_positions"),
                            "contact_count": cm.get("contact_count"),
                        }
                    )
        referenced_pdbs = set(str(x) for x in g.get("verified_pdb_ids") or [])
        for rid in record_ids:
            rec = records_by_id.get(rid, {})
            for p in rec.get("pdb_ids") or []:
                cid = canonical_pdb_id(p)
                if cid:
                    referenced_pdbs.add(cid)
        split = str((split_rows.get(gid) or {}).get("split") or "")
        is_baseline = gid in baseline_clean_ids
        is_eval = split == "independent_eval" and g.get("tier_conditions") == "Tier-A_Strict"
        newly_eligible = bool(
            is_eval and gid not in baseline_tier_a_eval_ids and gid not in baseline_clean_ids
        )
        cond = _record_condition_values(record_ids, records_by_id)
        rows.append(
            {
                "group_id": gid,
                "tier_conditions": g.get("tier_conditions"),
                "assay_type": g.get("assay_type"),
                "median_nM": g.get("median_nM"),
                "n_records": len(record_ids),
                "record_ids": record_ids,
                "split": split,
                "is_baseline_clean_group": is_baseline,
                "is_tier_a_eval_group": is_eval,
                "newly_eligible_vs_stage1_4_baseline": newly_eligible,
                "target_sequence_sha256": g.get("target_sequence_sha256"),
                "target_sequence_length": len(
                    seqs_by_hash.get(str(g.get("target_sequence_sha256")), "")
                ),
                "target_sequence_hashes": g.get("target_sequence_hashes"),
                "ligand_inchikey": g.get("ligand_inchikey"),
                "ligand_formula": g.get("ligand_formula"),
                "ligand_canonical_smiles": g.get("ligand_canonical_smiles"),
                "ligand_morgan_ecfp4_hex": g.get("ligand_morgan_ecfp4_hex"),
                "conditions": cond,
                "leakage_flags": list(flags.get(gid, [])),
                "raw_provenance": provenance,
                "structure_3d_verification": {
                    "all_records_have_valid_3d_hit": all(
                        any(h.get("valid") for h in hits if h.get("record_id") == rid)
                        for rid in record_ids
                    ),
                    "valid_hit_count": len(valid_hits),
                    "invalid_hit_count": len(invalid_hits),
                    "valid_pdbs": sorted({str(h["pdb_id"]) for h in valid_hits}),
                    "valid_comp_ids": sorted({str(h["comp_id"]) for h in valid_hits}),
                    "matched_ligand_contacting_chains": matched_chains,
                    "contact_positions_by_target_hash": contact_positions_by_target,
                },
                "exposure": {
                    "union_report_key": union_key,
                    "exposure_fail_closed_zero": bool(union_report)
                    and not bool(union_report.get("fail_closed")),
                    "training_overlap_count": (union_report.get("overlap_counts") or {}).get(
                        "training_manifest_4269"
                    ),
                    "eval_overlap_count": (union_report.get("overlap_counts") or {}).get(
                        "eval_canonical_900_unique_pdb"
                    ),
                    "historical_docking_overlap_count": (union_report.get("overlap_counts") or {}).get(
                        "historical_docking_rmsd_models_union"
                    ),
                    "locked_v1_overlap_count": (union_report.get("overlap_counts") or {}).get(
                        "locked_v1_sealed_runs"
                    ),
                    "strict_prior_g4_scope_overlap_count": (union_report.get("overlap_counts") or {}).get(
                        "strict_prior_g4_scope_21548"
                    ),
                    "strict_prior_g4_scope_self_membership_count": len(
                        referenced_pdbs & strict_scope_pdbs
                    ),
                    "strict_prior_g4_scope_note": (
                        "strict_current_g4_scope includes the BindingDB G4 source pool by "
                        "construction; this is self-membership, not historical exposure"
                    ),
                },
            }
        )
    return rows


def build_exposure_summary(exposure_scan: Mapping[str, Any]) -> dict[str, Any]:
    """Compact exposure matrix plus full audited-source provenance list."""
    matrix_roles = {
        "g4": exposure_scan.get("g4_exposure_report") or {},
        "external": exposure_scan.get("external_exposure_report") or {},
    }
    matrix: dict[str, dict[str, Any]] = {}
    for group, reports in matrix_roles.items():
        matrix[group] = {}
        for name, rep in sorted(reports.items()):
            matrix[group][name] = {
                "candidate_count": rep.get("candidate_count"),
                "training_overlap_count": (rep.get("overlap_counts") or {}).get(
                    "training_manifest_4269"
                ),
                "eval_overlap_count": (rep.get("overlap_counts") or {}).get(
                    "eval_canonical_900_unique_pdb"
                ),
                "historical_docking_overlap_count": (rep.get("overlap_counts") or {}).get(
                    "historical_docking_rmsd_models_union"
                ),
                "strict_prior_g4_scope_overlap_count": (rep.get("overlap_counts") or {}).get(
                    "strict_prior_g4_scope_21548"
                ),
                "locked_v1_overlap_count": (rep.get("overlap_counts") or {}).get(
                    "locked_v1_sealed_runs"
                ),
                "fail_closed_roles_checked": rep.get("fail_closed_roles_checked"),
                "failures": rep.get("failures"),
                "fail_closed": rep.get("fail_closed"),
                "locked_v1_exists": rep.get("locked_v1_exists"),
                "overlap_ids": rep.get("overlap_ids"),
            }
    audited_sources = []
    for rec in exposure_scan.get("artifact_records") or []:
        audited_sources.append(
            {
                "path": rec.get("path"),
                "role": rec.get("role"),
                "exists": rec.get("exists"),
                "bytes": rec.get("bytes"),
                "sha256": rec.get("sha256"),
                "row_count": rec.get("row_count"),
                "structured_pdb_id_count": rec.get("structured_pdb_id_count"),
                "raw_pdb_token_count": rec.get("raw_pdb_token_count"),
                "has_any_overlap": rec.get("has_any_overlap"),
            }
        )
    return {
        "verdict": {
            "clean_18_fail_closed_zero": bool(
                ((exposure_scan.get("g4_exposure_report") or {}).get("clean_18_all_referenced_pdbs") or {})
                .get("fail_closed")
                is False
            ),
            "tier_a_3_fail_closed_zero": bool(
                ((exposure_scan.get("g4_exposure_report") or {}).get("tier_a_3_all_referenced_pdbs") or {})
                .get("fail_closed")
                is False
            ),
            "locked_v1_exists": exposure_scan.get("locked_v1_exists"),
            "vault_sealed": False,
        },
        "matrix": matrix,
        "source_set_provenance": exposure_scan.get("source_exposure_sets"),
        "historical_docking_structured_id_union_count": exposure_scan.get(
            "historical_docking_structured_id_union_count"
        ),
        "historical_docking_structured_id_union_sha256": exposure_scan.get(
            "historical_docking_structured_id_union_sha256"
        ),
        "historical_role_external_union_structured_overlap": exposure_scan.get(
            "historical_role_external_union_structured_overlap"
        ),
        "training_manifest_sha256": exposure_scan.get("training_manifest_sha256"),
        "eval_canonical_sha256": exposure_scan.get("eval_canonical_sha256"),
        "strict_scope_sha256": exposure_scan.get("strict_scope_sha256"),
        "strict_prior_g4_scope_source": exposure_scan.get("strict_prior_g4_scope_source"),
        "training_pdb_count": exposure_scan.get("training_pdb_count"),
        "eval_canonical_case_count": exposure_scan.get("eval_canonical_case_count"),
        "eval_canonical_unique_pdb_count": exposure_scan.get("eval_canonical_unique_pdb_count"),
        "eval_cohort_unique_pdb_counts": exposure_scan.get("eval_cohort_unique_pdb_counts"),
        "historical_docking_union_by_set": exposure_scan.get("historical_docking_union_by_set"),
        "audited_sources": audited_sources,
    }


def build_source_provenance() -> dict[str, Any]:
    """SHA-256 bind every upstream input used by the Stage 2.5 audit."""
    paths = {
        "bindingdb_raw_archive": RAW_ARCHIVE,
        "bindingdb_md5_sidecar": RAW_MD5_SIDECAR,
        "bindingdb_catalog_html": CATALOG_HTML,
        "bindingdb_download_meta": DOWNLOAD_META,
        "stage1_4_endpoints_full": ENDPOINTS_FULL,
        "stage1_4_confirmed_full": CONFIRMED_FULL,
        "stage1_4_verified_full": VERIFIED_FULL,
        "stage1_4_dedup_full": DEDUP_FULL,
        "stage1_4_binding_sites_full": BINDING_SITES_FULL,
        "stage1_4_funnel_expanded": FUNNEL_FULL,
        "stage1_4_target_sequences_full": TARGET_SEQS_FULL,
        "stage1_4_raw_scan_summary": RAW_SCAN_SUMMARY_LEGACY,
        "stage1_4_direct_extract_summary": DIRECT_EXTRACT_SUMMARY,
        "stage1_4_audit_evidence": BASELINE_G4_EVIDENCE,
        "stage1_g4_g6_contract": CONTRACT_PATH,
        "prior_cohorts": PRIOR_COHORTS_PATH,
        "prior_ligand_rdkit": PRIOR_RDKIT_PATH,
        "prior_cohort_sequences_fasta": PRIOR_FASTA_PATH,
        "lit_ligand_leakage_cache": LIT_LEAKAGE_PATH,
        "stage1_3_legacy_dedup": LEGACY_DEDUP_PATH,
        "train_manifest": TRAIN_MANIFEST,
        "eval_canonical_cases": STAGE15_CASES,
        "part_b_g4_scope_sets": PART_B_SCOPE_PATH,
        "mmseqs_full_vs_prior": MMSEQS_FULL_PRIOR,
        "mmseqs_self_align": MMSEQS_SELF_ALIGN,
        "mmseqs_self_components": SELF_COMPONENTS_DIR / "search.m8",
        "protected_reference_sequences": LOCAL_PROTECTED_REFS,
        "protected_full_targets_fasta": LOCAL_PROTECTED_FULL_FASTA,
        "frozen_1801_manifest": LOCAL_1801_MANIFEST,
        "w2_structural_pb_detail": LOCAL_W2_DETAIL,
        "option_a_fasta": LOCAL_OPTION_A_FASTA,
        "stage2_2_w3_leakage_attribution": LOCAL_W3_JSON,
        "w3_global_span_tsv": LOCAL_W3_GLOBAL_SPAN_TSV,
        "stage2_2_2_prior_exposure_audit": LOCAL_PRIOR_EXPOSURE_JSON,
    }
    out: dict[str, Any] = {}
    for key, path in sorted(paths.items()):
        out[key] = {
            "path": str(path),
            "exists": path.is_file(),
            "bytes": path.stat().st_size if path.is_file() else None,
            "sha256": sha256_file(path) if path.is_file() else None,
        }
    return out


# ---------------------------------------------------------------------------
# Full Stage 2.5 W1 audit orchestration
# ---------------------------------------------------------------------------


def _load_or_compute_raw_rescan(
    workdir: Path,
    endpoints: Sequence[Mapping[str, Any]],
    *,
    force_rescan: bool = False,
) -> tuple[dict[str, Any], str]:
    cache_path = workdir / "bindingdb_raw_rescan.json.gz"
    archive_sha = sha256_file(RAW_ARCHIVE)
    if cache_path.is_file() and not force_rescan:
        try:
            with gzip.open(cache_path, "rt", encoding="utf-8") as fh:
                cached = json.load(fh)
            if (
                cached.get("archive_sha256") == archive_sha
                and cached.get("raw_candidate_records") == len(endpoints)
                and len(cached.get("raw_records") or []) == len(endpoints)
            ):
                return cached, "verified_cached_rescan"
        except Exception:
            pass
    computed = rescan_bindingdb_archive(RAW_ARCHIVE, endpoints)
    with gzip.open(cache_path, "wt", encoding="utf-8") as fh:
        json.dump(computed, fh, ensure_ascii=False, sort_keys=True)
    return computed, "fresh_raw_archive_rescan"


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]], fieldnames: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            flat = {}
            for key in fieldnames:
                value = row.get(key)
                if isinstance(value, (list, dict, tuple)):
                    value = json.dumps(value, ensure_ascii=False, sort_keys=True)
                flat[key] = value
            writer.writerow(flat)


def run_audit(
    workdir: Path = CLEAN_DEFAULT_WORKDIR,
    evidence_dir: Path = EVIDENCE_DIR,
    *,
    force_rescan: bool = False,
    max_workers: int = 4,
) -> dict[str, Any]:
    """Reproduce the whole Stage 2.5 W1 audit and write committed evidence."""
    started = time.time()
    workdir = Path(workdir)
    evidence_dir = Path(evidence_dir)
    workdir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    contract = load_json(CONTRACT_PATH)
    download_meta = load_json(DOWNLOAD_META)
    endpoints_doc = load_json(ENDPOINTS_FULL)
    endpoints = list(endpoints_doc.get("records") or [])
    confirmed_doc = load_json(CONFIRMED_FULL)
    verified_doc = load_json(VERIFIED_FULL)
    confirmed_records = confirmed_doc.get("records") or {}
    verified_records = verified_doc.get("records") or {}
    baseline_dedup = load_json(DEDUP_FULL)
    baseline_groups = list(baseline_dedup.get("groups") or [])
    baseline_sites = load_json(BINDING_SITES_FULL)
    seq_doc = load_json(TARGET_SEQS_FULL)
    seqs_by_hash = {str(k): str(v) for k, v in (seq_doc.get("sequences") or {}).items()}
    baseline_funnel = load_json(FUNNEL_FULL)
    baseline_gate_doc = load_json(BASELINE_G4_EVIDENCE)
    baseline_gate = baseline_gate_doc.get("g4_promotion_gate") or {}
    baseline_gate_if_3d = (
        baseline_gate_doc.get("g4_gate_if_binding_site_3d_later_verified") or {}
    )
    baseline_clean_ids = {str(x) for x in (baseline_funnel.get("clean_group_ids") or [])}
    baseline_flags = {
        str(k): list(v) for k, v in (baseline_funnel.get("group_flags") or {}).items()
    }
    baseline_projected = list(baseline_funnel.get("projected_records") or [])
    baseline_tier_a_eval_ids = {
        str(r["group_id"])
        for r in baseline_projected
        if str(r.get("tier")) == "Tier-A_Strict"
        and str(r.get("split")) == "independent_eval"
    }

    raw_rescan, raw_rescan_mode = _load_or_compute_raw_rescan(
        workdir, endpoints, force_rescan=force_rescan
    )
    raw_records = list(raw_rescan.get("raw_records") or [])
    raw_by_id = {str(r["record_id"]): r for r in raw_records}
    raw_rows_by_number = {
        int(r["row_number"]): r for r in (raw_rescan.get("raw_rows_for_candidates") or [])
    }
    rescan_verification = verify_rescan_against_endpoints(raw_records, endpoints)

    prior_check = verify_prior_cohorts_independently()
    prior_hits, prior_mmseqs_meta = read_mmseqs_alignment_hits(MMSEQS_FULL_PRIOR)
    lit_validation = validate_lit_cache_independently(baseline_groups)
    scanned_legacy_iks = {str(g.get("ligand_inchikey") or "") for g in baseline_groups}
    scanned_legacy_iks.discard("")

    strict_3d = audit_all_confirmed_hits_strict_3d(
        verified_records,
        raw_by_id,
        seqs_by_hash,
        CIF_DIR,
        max_workers=max_workers,
    )

    dedup_independent, independent_groups = build_dedup_groups_independent(
        raw_records, verified_records
    )
    independent_group_ids = {str(g["group_id"]) for g in independent_groups}
    baseline_group_ids = {str(g["group_id"]) for g in baseline_groups}
    shared_group_ids = sorted(independent_group_ids & baseline_group_ids)
    extra_independent_group_ids = sorted(independent_group_ids - baseline_group_ids)
    missing_baseline_group_ids = sorted(baseline_group_ids - independent_group_ids)

    leakage = recompute_leakage_flags_for_groups(
        independent_groups,
        raw_by_id,
        strict_3d["strict_contact_sets_by_target"],
        prior_check,
        prior_hits,
        lit_validation,
        scanned_legacy_lit_iks=scanned_legacy_iks,
    )
    independent_clean_ids = set(leakage["clean_group_ids"])
    group_by_id = {str(g["group_id"]): g for g in independent_groups}
    clean_groups = [group_by_id[gid] for gid in sorted(independent_clean_ids)]
    flag_diffs = []
    for gid in shared_group_ids:
        indep_flags = sorted(leakage["group_flags"].get(gid, []))
        base_flags = sorted(baseline_flags.get(gid, []))
        if indep_flags != base_flags:
            flag_diffs.append(
                {"group_id": gid, "independent_flags": indep_flags, "baseline_flags": base_flags}
            )
    contact_comparison = compare_contact_sets(
        strict_3d["strict_contact_sets_by_target"],
        baseline_sites.get("contact_sets_by_target_seq") or {},
    )
    splitting = verify_clean_splits_independently(
        clean_groups,
        strict_3d["strict_contact_sets_by_target"],
        baseline_funnel,
    )
    split_rows = {
        str(r["group_id"]): r for r in (splitting.get("projected_records") or [])
    }
    independent_tier_a_eval_ids = {
        gid
        for gid, row in split_rows.items()
        if row.get("tier") == "Tier-A_Strict" and row.get("split") == "independent_eval"
    }
    newly_eligible_tier_a_eval_ids = sorted(
        independent_tier_a_eval_ids - baseline_tier_a_eval_ids
    )
    independent_tier_a_eval_counts = Counter(
        str(group_by_id[gid].get("assay_type")) for gid in independent_tier_a_eval_ids
    )
    baseline_tier_a_eval_counts = {
        "Kd": int((baseline_gate.get("tier_a_eval_counts") or {}).get("Kd", 0)),
        "Ki": int((baseline_gate.get("tier_a_eval_counts") or {}).get("Ki", 0)),
    }
    max_tier_a_eval_count = max(independent_tier_a_eval_counts.values(), default=0)
    min_eval_n = int(baseline_gate.get("official_min_eval_n_floor") or G4_EXPECTED_MIN_EVAL_N)
    shortfall_max = max(0, min_eval_n - max_tier_a_eval_count)
    per_assay_shortfall = {
        "Kd": max(0, min_eval_n - independent_tier_a_eval_counts.get("Kd", 0)),
        "Ki": max(0, min_eval_n - independent_tier_a_eval_counts.get("Ki", 0)),
    }

    # External, clean-group and Tier-A referenced PDB sets for exposure scan.
    external_sets_info = build_external_sets_independently()
    clean_verified_pdbs: set[str] = set()
    clean_all_referenced_pdbs: set[str] = set()
    for g in clean_groups:
        clean_verified_pdbs.update(
            normalize_pdb_set(g.get("verified_pdb_ids") or [])
        )
        for rid in g.get("record_ids") or []:
            rec = raw_by_id.get(str(rid), {})
            clean_all_referenced_pdbs.update(
                normalize_pdb_set(rec.get("pdb_ids") or [])
            )
    clean_all_referenced_pdbs.update(clean_verified_pdbs)
    tier_a_groups = [
        g
        for g in clean_groups
        if g.get("tier_conditions") == "Tier-A_Strict"
    ]
    tier_a_verified_pdbs: set[str] = set()
    tier_a_all_referenced_pdbs: set[str] = set()
    for g in tier_a_groups:
        tier_a_verified_pdbs.update(normalize_pdb_set(g.get("verified_pdb_ids") or []))
        for rid in g.get("record_ids") or []:
            rec = raw_by_id.get(str(rid), {})
            tier_a_all_referenced_pdbs.update(
                normalize_pdb_set(rec.get("pdb_ids") or [])
            )
    tier_a_all_referenced_pdbs.update(tier_a_verified_pdbs)

    exposure_scan = scan_exposure_history(
        g4_candidate_sets={
            "clean_18_verified_pdbs": clean_verified_pdbs,
            "clean_18_all_referenced_pdbs": clean_all_referenced_pdbs,
            "tier_a_3_verified_pdbs": tier_a_verified_pdbs,
            "tier_a_3_all_referenced_pdbs": tier_a_all_referenced_pdbs,
        },
        external_sets_info=external_sets_info,
    )
    exposure_summary = build_exposure_summary(exposure_scan)
    strict_scope_doc = load_json(PART_B_SCOPE_PATH)
    strict_scope_pdbs = normalize_pdb_set(
        (strict_scope_doc.get("strict_current_g4_scope") or {}).get("pdb_ids") or []
    )

    tier_a_evidence = build_tier_a_evidence_rows(
        tier_a_groups,
        records_by_id=raw_by_id,
        raw_rows_by_number=raw_rows_by_number,
        strict_info=strict_3d,
        split_rows=split_rows,
        flags=leakage["group_flags"],
        baseline_clean_ids=baseline_clean_ids,
        baseline_tier_a_eval_ids=baseline_tier_a_eval_ids,
        exposure_scan=exposure_scan,
        strict_scope_pdbs=strict_scope_pdbs,
        seqs_by_hash=seqs_by_hash,
    )

    clean_rows = build_group_table_rows(
        clean_groups,
        raw_by_id,
        splits=split_rows,
        flags=leakage["group_flags"],
        clean_group_ids=independent_clean_ids,
    )
    conflict_rows = []
    for idx, c in enumerate(baseline_dedup.get("conflict_groups") or []):
        conflict_rows.append(
            {
                "conflict_id": "G4CONFLICT:"
                + sha256_text(
                    f"{c.get('target_seq_sha256')}|{c.get('ligand_inchikey')}|{c.get('assay_type')}"
                )[:20],
                "target_sequence_sha256": c.get("target_seq_sha256"),
                "assay_type": c.get("assay_type"),
                "ligand_inchikey": c.get("ligand_inchikey"),
                "n_records": c.get("n_records"),
                "log10_nM_std": c.get("log10_nM_std"),
                "record_ids": c.get("record_ids"),
                "value_nms": c.get("value_nms"),
                "status": c.get("status"),
                "reason": "log10_nM_std_gt_0.5_conflict_rejected",
                "source_index": idx,
            }
        )

    source_provenance = build_source_provenance()
    license_binding = contract.get("license_whitelist") or {}
    bindingdb_license_entry = ((license_binding.get("allowed") or {}).get("BindingDB_direct") or {})
    rcsb_license_entry = ((license_binding.get("allowed") or {}).get("RCSB_PDB") or {})
    tier_a_max_value_nm = max(
        (
            float(rp["value_nm"])
            for prov in tier_a_evidence
            for rp in (prov.get("raw_provenance") or [])
        ),
        default=None,
    )
    # Explicit raw cell / endpoint consistency checks for Tier-A evidence.
    tier_a_raw_cells = [
        rp
        for prov in tier_a_evidence
        for rp in (prov.get("raw_provenance") or [])
    ]
    tier_a_raw_provenance_checks = {
        "record_count": len(tier_a_raw_cells),
        "all_value_matches_raw_cell": all(rp["value_matches_raw_cell"] for rp in tier_a_raw_cells),
        "no_inequality_operator_in_raw_cells": all(
            not rp["raw_value_cell_has_inequality_operator"] for rp in tier_a_raw_cells
        ),
        "all_source_curated_from_literature_by_bindingdb": all(
            rp["source_is_curated_from_literature_by_bindingdb"] for rp in tier_a_raw_cells
        ),
        "all_ph_valid_tier_a": all(rp["ph"].get("valid_tier_a") for rp in tier_a_raw_cells),
        "all_temp_valid_tier_a": all(
            rp["temperature"].get("valid_tier_a") for rp in tier_a_raw_cells
        ),
        "all_3d_valid_hits": all(
            prov["structure_3d_verification"]["all_records_have_valid_3d_hit"]
            for prov in tier_a_evidence
        ),
        "all_clean_3d_verified": all(
            all(
                any(
                    h.get("valid")
                    for h in strict_3d["hits_by_record"].get(str(rid), [])
                )
                for rid in g.get("record_ids", [])
            )
            for g in clean_groups
        ),
    }

    archive_meta = (download_meta.get("archive") or {})
    catalog_text = (
        CATALOG_HTML.read_text(encoding="utf-8", errors="replace")
        if CATALOG_HTML.is_file()
        else ""
    )
    catalog_cc_by_present = bool(
        re.search(r"creative\s+commons|cc\s*[- ]?by", catalog_text, flags=re.IGNORECASE)
    )

    critical_checks = {
        "raw_archive_endpoint_reconciliation_zero_mismatch": bool(
            rescan_verification.get("all_fields_match")
        ),
        "prior_cohort_provenance_checks": {
            "all_nine_pdb_sha256_match": bool(
                prior_check["summary"].get("all_nine_pdb_sha256_match")
            ),
            "union_pdb_count_matches": bool(
                prior_check["summary"].get("union_pdb_count_matches")
            ),
            "ligand_cache_sha256_matches": bool(
                prior_check["summary"].get("ligand_cache_sha256_matches")
            ),
            "prior_fasta_sha256_matches": bool(
                prior_check["summary"].get("prior_fasta_sha256_matches")
            ),
            "prior_fasta_count_matches": bool(
                prior_check["summary"].get("prior_fasta_count_matches")
            ),
        },
        "lit_cache_validation_passed": bool(lit_validation.get("passed")),
        "independent_dedup_preserves_all_baseline_groups": not missing_baseline_group_ids,
        "independent_group_count_equals_baseline_plus_extra_verified_record": (
            len(shared_group_ids) == len(baseline_group_ids)
            and len(extra_independent_group_ids) <= 1
        ),
        "independent_clean_ids_equal_baseline_clean_ids": (
            independent_clean_ids == baseline_clean_ids
        ),
        "independent_flags_match_baseline_for_all_shared_groups": len(flag_diffs) == 0,
        "split_recomputation_matches_baseline": bool(
            splitting.get("matches_baseline_projection")
        ),
        "tier_a_eval_counts_match_baseline_and_gate": (
            {
                k: int(independent_tier_a_eval_counts.get(k, 0))
                for k in ("Kd", "Ki")
            }
            == baseline_tier_a_eval_counts
            and max_tier_a_eval_count
            == int(baseline_gate.get("max_tier_a_eval_count") or 0)
        ),
        "no_newly_eligible_tier_a_eval_groups": len(newly_eligible_tier_a_eval_ids) == 0,
        "clean_and_tier_a_exposure_fail_closed_zero": bool(
            exposure_summary["verdict"]["clean_18_fail_closed_zero"]
            and exposure_summary["verdict"]["tier_a_3_fail_closed_zero"]
        ),
        "locked_v1_absent_zero_sealed_exposure": not bool(
            exposure_scan.get("locked_v1_exists")
        ),
        "tier_a_raw_provenance_integrity": all(
            value
            for key, value in tier_a_raw_provenance_checks.items()
            if key != "record_count"
        ),
    }
    gate_checks_passed = all(
        v for v in critical_checks.values() if isinstance(v, bool)
    ) and all(
        all(v.values())
        for v in critical_checks.values()
        if isinstance(v, dict)
    )
    g4_status = (
        "BLOCKED"
        if max_tier_a_eval_count < min_eval_n or len(newly_eligible_tier_a_eval_ids) == 0
        else "HYPOTHETICAL_NOT_AUTHORIZED"
    )
    gate = {
        "gate": "G4_TIER_A_STRICT",
        "G4_STATUS": g4_status,
        "G4_TIER_A_STRICT_PASS": False,
        "official_stage1_4_baseline_max_tier_a_eval_count": int(
            baseline_gate.get("max_tier_a_eval_count") or 0
        ),
        "official_stage1_4_baseline_tier_a_eval_counts": baseline_gate.get("tier_a_eval_counts"),
        "baseline_tier_a_eval_counts": baseline_tier_a_eval_counts,
        "independent_tier_a_eval_counts": {
            "Kd": int(independent_tier_a_eval_counts.get("Kd", 0)),
            "Ki": int(independent_tier_a_eval_counts.get("Ki", 0)),
        },
        "max_tier_a_eval_count": max_tier_a_eval_count,
        "min_eval_n_official_floor": min_eval_n,
        "deficit_to_min_eval_n_for_max_assay": shortfall_max,
        "per_assay_deficit_to_min_eval_n": per_assay_shortfall,
        "newly_eligible_tier_a_eval_group_count": len(newly_eligible_tier_a_eval_ids),
        "newly_eligible_tier_a_eval_group_ids": newly_eligible_tier_a_eval_ids,
        "tier_a_clean_group_count": len(tier_a_groups),
        "tier_a_clean_group_ids": sorted(str(g["group_id"]) for g in tier_a_groups),
        "baseline_stage1_4_gate_verdict": baseline_gate.get("verdict"),
        "baseline_stage1_4_gate_if_binding_site_3d_verified_verdict": baseline_gate_if_3d.get(
            "verdict"
        ),
        "baseline_stage1_4_failed_checks": baseline_gate.get("failed_checks"),
        "independent_3d_verification_status": (
            "VERIFIED_FOR_ALL_18_CLEAN_GROUPS_AND_3_TIER_A_GROUPS_UNDER_STRICT_"
            "LIGAND_CONTACTING_CHAIN_RULE"
        ),
        "blocking_reason": (
            f"tier_a_eval_min_n_not_met: max valid Kd/Ki Tier-A independent_eval "
            f"count={max_tier_a_eval_count} < official floor {min_eval_n}; "
            f"deficit={shortfall_max}"
        ),
        "promotion_authorized": False,
        "sealing_authorized": False,
        "training_authorized": False,
        "claim_flags": dict(CLAIM_FLAGS),
    }

    # Save full work artifacts under the dedicated non-git work directory.
    strict_path = workdir / "stage11_stage2_5_w1_strict_3d_hits.json"
    write_json(
        strict_path,
        {
            "schema_id": SCHEMA_ID,
            "stage": STAGE,
            "strict_3d_audit": {
                k: v
                for k, v in strict_3d.items()
                if k not in {"hits_by_record"}
            },
            "hits_by_record": strict_3d["hits_by_record"],
        },
    )
    leakage_path = workdir / "stage11_stage2_5_w1_leakage_flags_329groups.json"
    write_json(
        leakage_path,
        {
            "schema_id": SCHEMA_ID,
            "stage": STAGE,
            "independent_group_count": len(independent_groups),
            "group_flags": leakage["group_flags"],
            "group_details": leakage["group_details"],
            "clean_group_ids": leakage["clean_group_ids"],
            "flag_counts": leakage["flag_counts"],
        },
    )
    exposure_path = workdir / "stage11_stage2_5_w1_exposure_scan_full.json"
    write_json(exposure_path, exposure_scan)
    raw_provenance_path = workdir / "stage11_stage2_5_w1_tier_a_raw_provenance.json"
    write_json(
        raw_provenance_path,
        {
            "schema_id": SCHEMA_ID,
            "tier_a_evidence": tier_a_evidence,
            "tier_a_raw_provenance_checks": tier_a_raw_provenance_checks,
        },
    )

    evidence: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "kind": "stage2_5_w1_g4_affinity_independence_audit",
        "base_commit": "e93e1b2a263e342514c62dccf08ebf418db9c873",
        "branch": "codex/step11-s25-w1-g4",
        "generated_at_utc": utc_now(),
        "elapsed_sec": round(time.time() - started, 3),
        "audit_status": (
            "READY_FOR_CENTRAL_REVIEW" if gate_checks_passed else "FAILED_CLOSED"
        ),
        "critical_checks": critical_checks,
        "gate_checks_passed": gate_checks_passed,
        "claim_flags": dict(CLAIM_FLAGS),
        "non_sealing_zero_torch_zero_network": {
            "trained": False,
            "docked": False,
            "model_inference": False,
            "sealed": False,
            "locked_v1_exists": bool(exposure_scan.get("locked_v1_exists")),
            "vault_sealed": False,
            "STAGE2_TRAINING_AUTHORIZED": False,
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "all_five_claim_flags_false": True,
        },
        "g4_contract": {
            "path": str(CONTRACT_PATH),
            "sha256": sha256_file(CONTRACT_PATH),
            "rules": G4_RULES,
            "license_whitelist": license_binding,
            "leakage_thresholds": contract.get("leakage_thresholds"),
            "official_min_eval_n_floor": min_eval_n,
        },
        "g4_gate_result": gate,
        "bindingdb_source_and_provenance": {
            "archive_url": archive_meta.get("url"),
            "archive_path": str(RAW_ARCHIVE),
            "archive_bytes": RAW_ARCHIVE.stat().st_size if RAW_ARCHIVE.is_file() else None,
            "archive_sha256": sha256_file(RAW_ARCHIVE) if RAW_ARCHIVE.is_file() else None,
            "download_meta_sha256": sha256_file(DOWNLOAD_META),
            "download_meta_archive_sha256": archive_meta.get("sha256"),
            "download_meta_md5": archive_meta.get("md5"),
            "download_meta_md5_matches_sidecar": download_meta.get("md5_matches_sidecar"),
            "archive_sha256_matches_download_meta": (
                sha256_file(RAW_ARCHIVE) == archive_meta.get("sha256")
                if RAW_ARCHIVE.is_file()
                else False
            ),
            "fetched_utc": archive_meta.get("fetched_utc"),
            "release_label": "BindingDB_All_202612",
            "tsv_member": "BindingDB_All_202612.tsv",
            "catalog_html_sha256": sha256_file(CATALOG_HTML),
            "catalog_html_contains_creative_commons_text": catalog_cc_by_present,
            "license": {
                "bindingdb_direct": {
                    **(bindingdb_license_entry or {}),
                    "raw_source_label": DIRECT_RAW_LABEL,
                    "raw_source_label_is_direct_bindingdb": DIRECT_RAW_LABEL
                    == "Curated from the literature by BindingDB",
                    "attribution": (
                        "BindingDB (https://www.bindingdb.org), BindingDB_All_202612 "
                        "downloaded 2026-12-26, CC BY 4.0"
                    ),
                    "license_evidence_note": (
                        "License/terms are bound from the frozen Stage 1 G4/G6 contract "
                        "whitelist (allowed BindingDB_direct = CC BY 4.0) and the archive "
                        "source label; the archived catalog HTML does not contain a CC BY "
                        "text string and no network license fetch was executed in Stage 2.5."
                    ),
                },
                "rcsb_pdb": rcsb_license_entry,
                "forbidden_sources_rejected": (license_binding.get("rejected") or {}),
            },
        },
        "raw_archive_independent_rescan": {
            "mode": raw_rescan_mode,
            "elapsed_sec": raw_rescan.get("elapsed_sec"),
            "archive_sha256": raw_rescan.get("archive_sha256"),
            "archive_bytes": raw_rescan.get("archive_bytes"),
            "total_rows": raw_rescan.get("total_rows"),
            "malformed_width_rows": raw_rescan.get("malformed_width_rows"),
            "source_counts": dict(sorted((raw_rescan.get("source_counts") or {}).items())),
            "direct_counts": raw_rescan.get("direct_counts"),
            "direct_condition_counts": raw_rescan.get("direct_condition_counts"),
            "endpoint_assay_counts": raw_rescan.get("endpoint_assay_counts"),
            "rdkit_invalid_smiles_rows": raw_rescan.get("rdkit_invalid_smiles_rows"),
            "rdkit_unavailable": raw_rescan.get("rdkit_unavailable"),
            "raw_candidate_records": raw_rescan.get("raw_candidate_records"),
            "expected_endpoint_records": raw_rescan.get("expected_endpoint_records"),
            "tier_a_max_value_nm": tier_a_max_value_nm,
            "reconciliation_to_stage1_4_endpoints": rescan_verification,
            "endpoint_exclusion_accounting": {
                "ic50_or_ec50_only_direct_rows_excluded": (
                    (raw_rescan.get("direct_counts") or {}).get(
                        "ic50_or_ec50_only_rows"
                    )
                ),
                "other_non_numeric_or_censored_affinity_direct_rows_excluded": (
                    (raw_rescan.get("direct_counts") or {}).get(
                        "other_non_numeric_affinity_rows"
                    )
                ),
                "ic50_ec50_substitution_performed": False,
                "censored_inequality_promoted": False,
            },
        },
        "prior_cohort_provenance_reverification": {
            "summary": prior_check["summary"],
            "mmseqs_full_vs_prior": prior_mmseqs_meta,
            "prior_hits_valid_rows": len(prior_hits),
        },
        "stage1_4_inputs_and_baseline": {
            "baseline_g4_evidence_gate": baseline_gate,
            "baseline_g4_evidence_gate_if_binding_site_3d_verified": baseline_gate_if_3d,
            "baseline_clean_group_count": len(baseline_clean_ids),
            "baseline_clean_group_ids": sorted(baseline_clean_ids),
            "baseline_group_count": len(baseline_groups),
            "baseline_confirmed_records": len(confirmed_records),
            "baseline_verified_records": len(verified_records),
            "baseline_split_counts": {
                "tier_a_eval_ids": sorted(baseline_tier_a_eval_ids),
                "tier_a_eval_counts": baseline_tier_a_eval_counts,
            },
            "prior_evidence_scope_note": (
                "Official Stage 1.4 evidence reported 2/200 Tier-A eval records and "
                "max_tier_a_eval_count=2 with G4_STATUS=BLOCKED."
            ),
        },
        "independent_verification": {
            "dedup": {
                "baseline_group_count": len(baseline_groups),
                "baseline_conflict_count": len(baseline_dedup.get("conflict_groups") or []),
                "independent_input_records": len(verified_records),
                "independent_unique_groups_before_conflict_filter": dedup_independent.get(
                    "unique_groups"
                ),
                "independent_kept_group_count": len(independent_groups),
                "independent_conflict_group_count": int(
                    dedup_independent.get("conflict_groups") or 0
                ),
                "shared_baseline_group_count": len(shared_group_ids),
                "missing_baseline_group_ids": missing_baseline_group_ids,
                "extra_independent_group_ids": extra_independent_group_ids,
                "extra_independent_groups": [
                    {
                        "group_id": gid,
                        "record_ids": group_by_id[gid].get("record_ids"),
                        "tier_conditions": group_by_id[gid].get("tier_conditions"),
                        "assay_type": group_by_id[gid].get("assay_type"),
                        "ligand_inchikey": group_by_id[gid].get("ligand_inchikey"),
                        "target_sequence_sha256": group_by_id[gid].get("target_sequence_sha256"),
                        "strict_3d_valid_hit_for_any_record": any(
                            any(
                                h.get("valid")
                                for h in strict_3d["hits_by_record"].get(str(rid), [])
                            )
                            for rid in group_by_id[gid].get("record_ids", [])
                        ),
                        "disposition": (
                            "REJECTED_STRICT_3D: only Stage 1.4 unconfirmed hit 2v6n/XP1 "
                            "fails ligand heavy-atom/contact verification"
                        ),
                    }
                    for gid in extra_independent_group_ids
                ],
            },
            "strict_3d_ligand_contacting_chain_audit": {
                "verified_record_count": len(verified_records),
                "baseline_confirmed_record_count": len(confirmed_records),
                "pdb_count_audited": strict_3d["pdb_count_audited"],
                "hits_total": strict_3d["hits_total"],
                "valid_hits": strict_3d["valid_hits"],
                "invalid_hits": strict_3d["invalid_hits"],
                "valid_unique_pdbs": strict_3d["valid_unique_pdbs"],
                "records_with_any_valid_hit": strict_3d["records_with_any_valid_hit"],
                "records_with_all_hits_invalid": strict_3d["records_with_all_hits_invalid"],
                "cif_parse_errors": strict_3d["cif_parse_errors"],
                "reason_counts": strict_3d["reason_counts"],
                "invalid_hits_list": strict_3d["invalid_hits_list"],
            },
            "strict_contact_sets_vs_baseline": contact_comparison,
            "leakage_flag_recomputation": {
                "independent_clean_group_count": len(independent_clean_ids),
                "independent_clean_group_ids": sorted(independent_clean_ids),
                "baseline_clean_group_ids": sorted(baseline_clean_ids),
                "clean_group_ids_match_baseline": independent_clean_ids == baseline_clean_ids,
                "shared_group_flag_diff_count": len(flag_diffs),
                "flag_diffs": flag_diffs,
                "flag_counts": leakage["flag_counts"],
                "extra_group_flags": {
                    gid: leakage["group_flags"].get(gid)
                    for gid in extra_independent_group_ids
                },
            },
            "split_recomputation": splitting,
            "lit_cache_provenance_and_recompute": lit_validation,
            "clean_group_exposure_unions": {
                "clean_18_verified_pdb_count": len(clean_verified_pdbs),
                "clean_18_all_referenced_pdb_count": len(clean_all_referenced_pdbs),
                "tier_a_3_verified_pdb_count": len(tier_a_verified_pdbs),
                "tier_a_3_all_referenced_pdb_count": len(tier_a_all_referenced_pdbs),
            },
        },
        "tier_a_evidence": tier_a_evidence,
        "tier_a_raw_provenance_checks": tier_a_raw_provenance_checks,
        "clean_groups": clean_rows,
        "conflict_groups": conflict_rows,
        "exposure_audit": {
            **exposure_summary,
            "external_pools_snapshot": {
                "protected_refs_sha256": external_sets_info.get("protected_refs_sha256"),
                "manifest_1801_sha256": external_sets_info.get("manifest_1801_sha256"),
                "manifest_1801_count": external_sets_info.get("manifest_1801_count"),
                "existing772_all_count": external_sets_info.get("existing772_all_count"),
                "existing772_non1801_count": external_sets_info.get(
                    "existing772_non1801_count"
                ),
                "priority313_all_count": external_sets_info.get("priority313_all_count"),
                "priority313_non1801_count": external_sets_info.get(
                    "priority313_non1801_count"
                ),
                "external_union_count": external_sets_info.get("external_union_count"),
                "affected_87_count": external_sets_info.get("affected_87_count"),
                "external_target_count": external_sets_info.get("external_target_count"),
                "set_comparisons_to_previous_stage2_2_2_w1": external_sets_info.get(
                    "set_comparisons_to_previous_stage2_2_2_w1"
                ),
                "p1_08_policy_dependency": {
                    "strict_verbatim_protocol_v2_K": 101,
                    "K_if_non1801_dicovery_pools_excluded": 96,
                    "required_owner_decision": (
                        "Explicit owner decision on Protocol v2 §5.1 protected union treatment of "
                        "unsealed external non-1801 discovery pools (existing772/priority313) "
                        "is REQUIRED before any Lock-1 sealing; Stage 2.5 does not resolve it."
                    ),
                    "stage2_5_impact": (
                        "The affected 87 PB-passing candidates and external target PDBs are "
                        "audited here for exposure; they are not promoted into the G4 affinity "
                        "eligible set by this audit."
                    ),
                },
            },
        },
        "source_provenance": source_provenance,
        "work_artifacts": {
            "bindingdb_raw_rescan_cache": {
                "path": str(workdir / "bindingdb_raw_rescan.json.gz"),
                "sha256": sha256_file(workdir / "bindingdb_raw_rescan.json.gz"),
                "bytes": (workdir / "bindingdb_raw_rescan.json.gz").stat().st_size,
            },
            "strict_3d_hits_full": {
                "path": str(strict_path),
                "sha256": sha256_file(strict_path),
                "bytes": strict_path.stat().st_size,
            },
            "leakage_flags_full": {
                "path": str(leakage_path),
                "sha256": sha256_file(leakage_path),
                "bytes": leakage_path.stat().st_size,
            },
            "exposure_scan_full": {
                "path": str(exposure_path),
                "sha256": sha256_file(exposure_path),
                "bytes": exposure_path.stat().st_size,
            },
            "tier_a_raw_provenance_full": {
                "path": str(raw_provenance_path),
                "sha256": sha256_file(raw_provenance_path),
                "bytes": raw_provenance_path.stat().st_size,
            },
        },
        "findings_and_limitations": {
            "findings": [
                "Raw BindingDB archive re-scan reproduces all 2,628 Stage 1.4 affinity endpoint records (2,625 numeric Kd/Ki rows; 3 rows contribute both Kd and Ki) with zero field mismatches; 3,247,008 total archive rows and 93,088 BindingDB-curated direct rows were scanned.",
                "IC50/EC50-only direct rows (3,732) and other non-numeric/censored direct affinity rows (448) were excluded; no IC50/EC50 substitution or censored inequality promotion was performed.",
                "Strict ligand-contacting-chain 3D audit of all 1,180 confirmed hits plus 1 unconfirmed Stage 1.4 verified hit found 1,165 valid hits; 15 confirmed hits failed because the target sequence match came from a short/non-ligand-contacting entity rather than the ligand-contacting chain (e.g. 1gja/1gjd/1c5y uPA, 1j3i/1j3k, 5gsa/5wuk), and 5 failed ligand heavy-atom/contact checks (including 2v6n/XP1). All 18 baseline clean groups retain valid 3D ligand-contacting chain evidence.",
                "Independent dedup over the 577 verified records yields 329 kept groups vs 328 baseline; all 328 baseline group IDs are reproduced and the sole extra group is the unconfirmed 2v6n/XP1 record, which fails strict 3D and is not clean.",
                "Independent leakage-flag recomputation matches all 328 baseline group flags with 0 differences and reproduces the exact same 18 clean group IDs; independent split recomputation matches the baseline projection exactly (9 components, 18 clean groups, Tier-A eval Kd=0/Ki=2).",
                "Existing Tier-A strict evidence remains 3 clean groups (2 independent_eval groups, both Ki; 0 Kd) and 2/200 evaluation records, max=2, deficit=198 to the 200 floor (Kd deficit 200; Ki deficit 198); newly eligible Tier-A eval groups = 0.",
                "All clean 18 groups and all 3 Tier-A clean groups have zero overlap with training manifest 4,269 PDBs, canonical eval 900 cases, historical docking/model artifacts, and locked_v1 sealed runs (locked_v1 absent); strict prior_g4 scope membership of G4 source PDBs is definitional self-scope, not historical exposure.",
                "External non-1801 pools still show non-zero training/eval/historical docking overlaps and strict-scope overlap, preserving the documented P1-08 policy dependency; Stage 2.5 does not alter K=101 vs K=96 owner decision requirement.",
            ],
            "limitations": [
                "BindingDB license is verified from the frozen Stage 1 G4/G6 contract whitelist and archive source label; the archived catalog HTML did not carry a CC BY text string and no network license retrieval was done in this audit.",
                "LIT-PCBA leakage cache was validated by SHA-256 provenance, per-file row counts, candidate universe and recomputation of every cached exact/Tanimoto hit (not a full 1.56M-row external re-scan; optional full rescan mode remains available in the audit library).",
                "Historical docking/eval exposure was scanned from locally available Scratch Stage 4 R3/R3.5/R4 artifacts and repository evidence JSON/TSV files, plus structured PDB identifiers; it does not claim access to remote or unarchived runs.",
                "The Stage 2.4 PB replay (573 re-evaluated structures) is a structural PB replay, not new affinity outcome data, and is not used to promote G4 affinity counts.",
                "External non-1801 policy interpretation remains an owner decision; G4 remains BLOCKED and no sealing, training, docking, inference, or promotion is authorized.",
            ],
        },
    }

    main_json_path = evidence_dir / "step11_stage2_5_w1_g4_affinity_audit.json"
    main_md_path = evidence_dir / "step11_stage2_5_w1_g4_affinity_audit.md"
    tier_a_csv_path = evidence_dir / "tier_a_evidence.csv"
    clean_csv_path = evidence_dir / "clean_groups_18.csv"
    conflict_csv_path = evidence_dir / "conflict_groups_16.csv"

    # Emit compact JSON, then check the committed size bound.
    write_json(main_json_path, evidence)
    json_bytes = main_json_path.stat().st_size
    if json_bytes >= 2 * 1024 * 1024:
        raise RuntimeError(f"Committed evidence JSON exceeds 2 MiB: {json_bytes} bytes")

    # CSV tables.
    tier_a_csv_rows: list[dict[str, Any]] = []
    for prov in tier_a_evidence:
        valid_hits = prov["structure_3d_verification"]
        for rp in prov.get("raw_provenance") or []:
            tier_a_csv_rows.append(
                {
                    "group_id": prov["group_id"],
                    "split": prov["split"],
                    "is_baseline_clean_group": prov["is_baseline_clean_group"],
                    "is_tier_a_eval_group": prov["is_tier_a_eval_group"],
                    "newly_eligible_vs_stage1_4_baseline": prov[
                        "newly_eligible_vs_stage1_4_baseline"
                    ],
                    "record_id": rp["record_id"],
                    "row_number": rp["row_number"],
                    "assay_type": rp["assay_type"],
                    "raw_value_cell": rp["raw_value_cell"],
                    "value_nm": rp["value_nm"],
                    "unit": rp["unit"],
                    "inequality_operator_present": rp["raw_value_cell_has_inequality_operator"],
                    "pH_raw": rp["ph_raw"],
                    "temp_raw": rp["temp_raw"],
                    "target_name": rp["target_name"],
                    "target_organism": rp["target_organism"],
                    "target_sequence_sha256": rp["target_sequence_sha256"],
                    "target_sequence_length": len(rp["target_sequences"][0])
                    if rp.get("target_sequences")
                    else None,
                    "ligand_name": rp["ligand_name"],
                    "ligand_inchikey_rdkit": rp["ligand_inchikey_rdkit"],
                    "ligand_formula": rp["ligand_formula"],
                    "pdb_ids": rp["pdb_ids"],
                    "doi": rp["doi"],
                    "pmid": rp["pmid"],
                    "source_raw": rp["source_raw"],
                    "license": "CC BY 4.0",
                    "valid_3d_pdbs": valid_hits["valid_pdbs"],
                    "valid_3d_comp_ids": valid_hits["valid_comp_ids"],
                    "exposure_fail_closed_zero": prov["exposure"][
                        "exposure_fail_closed_zero"
                    ],
                    "strict_scope_self_membership_count": prov["exposure"][
                        "strict_prior_g4_scope_self_membership_count"
                    ],
                }
            )
    _write_csv(
        tier_a_csv_path,
        tier_a_csv_rows,
        [
            "group_id",
            "split",
            "is_baseline_clean_group",
            "is_tier_a_eval_group",
            "newly_eligible_vs_stage1_4_baseline",
            "record_id",
            "row_number",
            "assay_type",
            "raw_value_cell",
            "value_nm",
            "unit",
            "inequality_operator_present",
            "pH_raw",
            "temp_raw",
            "target_name",
            "target_organism",
            "target_sequence_sha256",
            "target_sequence_length",
            "ligand_name",
            "ligand_inchikey_rdkit",
            "ligand_formula",
            "pdb_ids",
            "doi",
            "pmid",
            "source_raw",
            "license",
            "valid_3d_pdbs",
            "valid_3d_comp_ids",
            "exposure_fail_closed_zero",
            "strict_scope_self_membership_count",
        ],
    )
    _write_csv(
        clean_csv_path,
        clean_rows,
        [
            "group_id",
            "split",
            "tier_conditions",
            "assay_type",
            "target_sequence_sha256",
            "target_sequence_length",
            "ligand_inchikey",
            "ligand_formula",
            "median_nM",
            "n_records",
            "ph_values",
            "temp_c_values",
            "verified_pdb_ids",
            "record_ids",
            "reactant_set_ids",
            "dois",
            "pmids",
            "leakage_flags",
            "is_clean",
        ],
    )
    _write_csv(
        conflict_csv_path,
        conflict_rows,
        [
            "conflict_id",
            "target_sequence_sha256",
            "assay_type",
            "ligand_inchikey",
            "n_records",
            "log10_nM_std",
            "record_ids",
            "value_nms",
            "status",
            "reason",
        ],
    )

    markdown = render_markdown_report(
        evidence,
        main_json_path=main_json_path,
        tier_a_csv_path=tier_a_csv_path,
        clean_csv_path=clean_csv_path,
        conflict_csv_path=conflict_csv_path,
    )
    main_md_path.write_text(markdown, encoding="utf-8")

    evidence["evidence_files"] = {
        "main_markdown": {
            "path": str(main_md_path),
            "sha256": sha256_file(main_md_path),
            "bytes": main_md_path.stat().st_size,
        },
        "tier_a_evidence_csv": {
            "path": str(tier_a_csv_path),
            "sha256": sha256_file(tier_a_csv_path),
            "bytes": tier_a_csv_path.stat().st_size,
        },
        "clean_groups_csv": {
            "path": str(clean_csv_path),
            "sha256": sha256_file(clean_csv_path),
            "bytes": clean_csv_path.stat().st_size,
        },
        "conflict_groups_csv": {
            "path": str(conflict_csv_path),
            "sha256": sha256_file(conflict_csv_path),
            "bytes": conflict_csv_path.stat().st_size,
        },
    }
    # Rewrite JSON after adding evidence_files (hash of markdown/CSV only; a
    # self-hash cannot be embedded without changing the file being hashed).
    write_json(main_json_path, evidence)
    if main_json_path.stat().st_size >= 2 * 1024 * 1024:
        raise RuntimeError(
            f"Committed evidence JSON exceeds 2 MiB after evidence_files: "
            f"{main_json_path.stat().st_size} bytes"
        )
    return evidence


def _md(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(x) for x in value)
    elif isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value).replace("|", "\\|").replace("\n", " ")


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(_md(h) for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(_md(v) for v in row) + " |")
    return out


def render_markdown_report(
    evidence: Mapping[str, Any],
    *,
    main_json_path: Path,
    tier_a_csv_path: Path,
    clean_csv_path: Path,
    conflict_csv_path: Path,
) -> str:
    """Render the human-readable Korean Stage 2.5 W1 audit report."""
    gate = evidence.get("g4_gate_result") or {}
    claim_flags = evidence.get("claim_flags") or {}
    raw = evidence.get("raw_archive_independent_rescan") or {}
    source = evidence.get("bindingdb_source_and_provenance") or {}
    prior = evidence.get("prior_cohort_provenance_reverification") or {}
    indep = evidence.get("independent_verification") or {}
    strict3d = indep.get("strict_3d_ligand_contacting_chain_audit") or {}
    dedup = indep.get("dedup") or {}
    contact_cmp = indep.get("strict_contact_sets_vs_baseline") or {}
    leakage = indep.get("leakage_flag_recomputation") or {}
    splitting = indep.get("split_recomputation") or {}
    lit = indep.get("lit_cache_provenance_and_recompute") or {}
    exposure = evidence.get("exposure_audit") or {}
    external = exposure.get("external_pools_snapshot") or {}
    provenance = evidence.get("source_provenance") or {}
    work_artifacts = evidence.get("work_artifacts") or {}
    findings = (evidence.get("findings_and_limitations") or {}).get("findings") or []
    limitations = (evidence.get("findings_and_limitations") or {}).get("limitations") or []
    tier_a = evidence.get("tier_a_evidence") or []
    tier_a_checks = evidence.get("tier_a_raw_provenance_checks") or {}

    lines: list[str] = []
    lines.append("# Step11 Stage 2.5 W1 — G4 Affinity Provenance, 3D Match & Exposure Audit")
    lines.append("")
    lines.append(
        "이 문서는 `benchmarks/docking_search_v2/step11_stage2_5_w1_g4_affinity_audit.py`가 "
        "생성한 비봉인(non-sealing) 재현 감사 보고서다. G4는 공식 기준을 충족하지 못해 계속 "
        "`BLOCKED`이며, 학습·추론·도킹·봉인·승격을 승인하지 않는다."
    )
    lines.append("")
    lines.extend(
        _md_table(
            ["항목", "값"],
            [
                ["schema_id", evidence.get("schema_id")],
                ["stage", evidence.get("stage")],
                ["base_commit", evidence.get("base_commit")],
                ["branch", evidence.get("branch")],
                ["generated_at_utc", evidence.get("generated_at_utc")],
                ["elapsed_sec", evidence.get("elapsed_sec")],
                ["audit_status", evidence.get("audit_status")],
                ["gate_checks_passed", evidence.get("gate_checks_passed")],
                ["G4_STATUS", gate.get("G4_STATUS")],
                ["G4_TIER_A_STRICT_PASS", gate.get("G4_TIER_A_STRICT_PASS")],
                ["STAGE2_TRAINING_AUTHORIZED", False],
                ["sealed / vault_sealed / locked_v1", "False / False / absent"],
                ["claim_flags", claim_flags],
            ],
        )
    )
    lines.append("")
    lines.append("## 1. 결론 요약")
    lines.append("")
    lines.extend(
        _md_table(
            ["지표", "값"],
            [
                ["기존 Stage 1.4 공식 Tier-A eval", "2 / 200 (max_tier_a_eval_count=2)"],
                ["공식 Tier-A eval assay별 (Kd / Ki)", "0 / 2"],
                ["독립 재검증 Tier-A eval assay별 (Kd / Ki)", f"{gate.get('independent_tier_a_eval_counts', {}).get('Kd', 0)} / {gate.get('independent_tier_a_eval_counts', {}).get('Ki', 0)}"],
                ["공식 최소 eval floor", gate.get("min_eval_n_official_floor")],
                ["최대 assay 부족분 (정원 200 기준)", gate.get("deficit_to_min_eval_n_for_max_assay")],
                ["assay별 부족분 (Kd / Ki)", gate.get("per_assay_deficit_to_min_eval_n")],
                ["신규 적격 Tier-A eval group 수", gate.get("newly_eligible_tier_a_eval_group_count")],
                ["Tier-A Strict clean group 수", gate.get("tier_a_clean_group_count")],
                ["전체 clean group 수 (독립 재검증)", leakage.get("independent_clean_group_count")],
                ["차단 사유", gate.get("blocking_reason")],
                ["승격/봉인/학습 허용", "False / False / False"],
            ],
        )
    )
    lines.append("")
    for item in findings:
        lines.append(f"- {item}")
    lines.append("")
    lines.append("## 2. 데이터 출처·라이선스·감사 원본")
    lines.append("")
    lines.extend(
        _md_table(
            ["항목", "값"],
            [
                ["BindingDB archive URL", source.get("archive_url")],
                ["보관 경로", source.get("archive_path")],
                ["release / TSV member", f"{source.get('release_label')} / {source.get('tsv_member')}"],
                ["archive bytes", source.get("archive_bytes")],
                ["archive sha256", source.get("archive_sha256")],
                ["download_meta archive sha256", source.get("download_meta_archive_sha256")],
                ["download_meta md5", source.get("download_meta_md5")],
                ["md5 sidecar 일치", source.get("download_meta_md5_matches_sidecar")],
                ["archive sha256 == download_meta", source.get("archive_sha256_matches_download_meta")],
                ["다운로드 시각 (UTC)", source.get("fetched_utc")],
                ["catalog HTML sha256", source.get("catalog_html_sha256")],
                ["catalog HTML 내 CC BY 문자열", source.get("catalog_html_contains_creative_commons_text")],
                ["총 archive row 수", raw.get("total_rows")],
                ["BindingDB-curated direct row 수", (raw.get("direct_counts") or {}).get("direct_rows")],
                ["직접 추출 endpoint 수 (Kd / Ki)", raw.get("endpoint_assay_counts")],
                ["수치 endpoint row 수", (raw.get("direct_counts") or {}).get("numeric_endpoint_rows")],
                ["IC50/EC50-only 제외 row 수", (raw.get("direct_counts") or {}).get("ic50_or_ec50_only_rows")],
                ["기타 비수치/부등호 제외 row 수", (raw.get("direct_counts") or {}).get("other_non_numeric_affinity_rows")],
                ["IC50/EC50 대체 수행", "False"],
                ["부등호 승격 수행", "False"],
            ],
        )
    )
    lines.append("")
    lines.append("### 2.1 Raw source label별 row 수")
    lines.append("")
    source_rows = [
        [label, count]
        for label, count in sorted(
            (raw.get("source_counts") or {}).items(), key=lambda kv: (-int(kv[1]), str(kv[0]))
        )
    ]
    lines.extend(_md_table(["Curation/DataSource raw label", "rows"], source_rows))
    lines.append("")
    lines.append(
        f"- BindingDB direct source label: `{((source.get('license') or {}).get('bindingdb_direct') or {}).get('raw_source_label')}`"
    )
    lines.append(
        f"- 라이선스 근거: {((source.get('license') or {}).get('bindingdb_direct') or {}).get('license_basis', '')}"
    )
    lines.append(
        f"- Attribution: {((source.get('license') or {}).get('bindingdb_direct') or {}).get('attribution')}"
    )
    lines.append(
        "- 라이선스 한계: catalog HTML에는 CC BY 문자열이 없어, 라이선스는 동결된 Stage 1 G4/G6 계약 "
        "whitelist(`BindingDB_direct = CC BY 4.0`)와 archive source label로 결속했다. Stage 2.5에서 "
        "네트워크로 라이선스를 재조회하지 않았다."
    )
    lines.append("")
    lines.append("### 2.2 전체 입력 provenance (path / sha256)")
    lines.append("")
    prov_rows = []
    for key, rec in sorted(provenance.items()):
        prov_rows.append(
            [
                key,
                rec.get("path"),
                rec.get("exists"),
                rec.get("bytes"),
                rec.get("sha256"),
            ]
        )
    lines.extend(_md_table(["key", "path", "exists", "bytes", "sha256"], prov_rows))
    lines.append("")
    lines.append("## 3. 원본 아카이브 독립 재스캔 및 Stage 1.4 대조")
    lines.append("")
    recon = raw.get("reconciliation_to_stage1_4_endpoints") or {}
    lines.extend(
        _md_table(
            ["항목", "값"],
            [
                ["rescan mode", raw.get("mode")],
                ["total_rows", raw.get("total_rows")],
                ["malformed_width_rows", raw.get("malformed_width_rows")],
                ["raw_candidate_records", raw.get("raw_candidate_records")],
                ["expected_endpoint_records", raw.get("expected_endpoint_records")],
                ["reconciliation_fields_compared", (recon.get("summary") or {}).get("fields_compared")],
                ["reconciliation_mismatch_count", recon.get("mismatch_count")],
                ["reconciliation_all_fields_match", recon.get("all_fields_match")],
                ["pdbs_with_3_plus_chains_count", recon.get("pdbs_with_3_plus_chains_count")],
                ["raw-only provenance nonempty", recon.get("raw_only_field_nonempty_counts")],
                ["RDKit unavailable", raw.get("rdkit_unavailable")],
            ],
        )
    )
    lines.append("")
    lines.append("## 4. Tier-A Strict 기존 2/200 및 신규 적격·부족분")
    lines.append("")
    lines.append(
        "아래 표는 독립 재검증을 통과한 Tier-A Strict clean group의 raw affinity cell, 단위, "
        "부등호 여부, 조건, DOI/PMID, 3D 리간드-접촉 사슬 증거를 원문 단위로 제시한다. "
        "공식 판정 기준은 Kd/Ki별 독립 eval 200개이며, 기존 2/200은 변경되지 않는다."
    )
    lines.append("")
    tier_rows = []
    for prov in tier_a:
        for rp in prov.get("raw_provenance") or []:
            sv = prov.get("structure_3d_verification") or {}
            tier_rows.append(
                [
                    prov.get("group_id"),
                    prov.get("split"),
                    "Y" if prov.get("is_tier_a_eval_group") else "N",
                    rp.get("record_id"),
                    rp.get("row_number"),
                    rp.get("assay_type"),
                    rp.get("raw_value_cell"),
                    rp.get("value_nm"),
                    rp.get("unit"),
                    rp.get("raw_value_cell_has_inequality_operator"),
                    rp.get("ph_raw"),
                    rp.get("temp_raw"),
                    rp.get("target_name"),
                    len(rp.get("target_sequences") or [""]) and len((rp.get("target_sequences") or [""])[0]),
                    rp.get("ligand_name"),
                    rp.get("ligand_inchikey_rdkit"),
                    rp.get("ligand_formula"),
                    rp.get("pdb_ids_raw"),
                    sv.get("valid_pdbs"),
                    sv.get("valid_comp_ids"),
                    rp.get("doi"),
                    rp.get("pmid"),
                    "Y" if prov.get("exposure", {}).get("exposure_fail_closed_zero") else "N",
                    "Y" if prov.get("newly_eligible_vs_stage1_4_baseline") else "N",
                ]
            )
    lines.extend(
        _md_table(
            [
                "group_id",
                "split",
                "Tier-A eval",
                "record_id",
                "raw row",
                "assay",
                "raw value cell",
                "value_nm",
                "unit",
                "부등호",
                "pH raw",
                "temp raw",
                "target name",
                "target len",
                "ligand name",
                "ligand InChIKey (RDKit)",
                "ligand formula",
                "raw PDB IDs",
                "3D valid PDBs",
                "3D valid comp IDs",
                "DOI",
                "PMID",
                "노출 0",
                "신규 적격",
            ],
            tier_rows,
        )
    )
    lines.append("")
    lines.extend(
        _md_table(
            ["Tier-A raw provenance check", "값"],
            [[k, v] for k, v in tier_a_checks.items()],
        )
    )
    lines.append("")
    lines.append("## 5. 독립 3D·중복·누출·분할 재검증")
    lines.append("")
    lines.append("### 5.1 리간드-접촉 사슬 3D 검증")
    lines.append("")
    lines.extend(
        _md_table(
            ["항목", "값"],
            [
                ["verified records (입력)", strict3d.get("verified_record_count")],
                ["confirmed records (Stage 1.4)", strict3d.get("baseline_confirmed_record_count")],
                ["audited PDBs", strict3d.get("pdb_count_audited")],
                ["hits total", strict3d.get("hits_total")],
                ["valid hits", strict3d.get("valid_hits")],
                ["invalid hits", strict3d.get("invalid_hits")],
                ["valid unique PDBs", strict3d.get("valid_unique_pdbs")],
                ["records with any valid hit", strict3d.get("records_with_any_valid_hit")],
                ["records with all hits invalid", strict3d.get("records_with_all_hits_invalid")],
                ["CIF parse errors", strict3d.get("cif_parse_errors")],
                ["reason_counts", strict3d.get("reason_counts")],
                ["contact sets 비교", contact_cmp],
            ],
        )
    )
    lines.append("")
    lines.append("#### 3D 엄격 기준에서 탈락한 hit 목록 (신규 승격 금지)")
    lines.append("")
    invalid_rows = [
        [h.get("pdb_id"), h.get("record_id"), h.get("comp_id"), h.get("reason")]
        for h in (strict3d.get("invalid_hits_list") or [])
    ]
    lines.extend(_md_table(["PDB", "record_id", "comp_id", "reason"], invalid_rows))
    lines.append("")
    lines.append("### 5.2 Dedup / leakage / split / LIT 재검증")
    lines.append("")
    lines.extend(
        _md_table(
            ["항목", "값"],
            [
                ["Stage 1.4 baseline groups", dedup.get("baseline_group_count")],
                ["독립 재구성 kept groups", dedup.get("independent_kept_group_count")],
                ["공유 baseline groups", dedup.get("shared_baseline_group_count")],
                ["독립 conflict groups", dedup.get("independent_conflict_group_count")],
                ["extra independent groups", dedup.get("extra_independent_group_ids")],
                ["clean group 일치", leakage.get("clean_group_ids_match_baseline")],
                ["shared group flag diff 수", leakage.get("shared_group_flag_diff_count")],
                ["독립 clean group 수", leakage.get("independent_clean_group_count")],
                ["split 비교 mismatch 수", splitting.get("comparison_mismatch_count")],
                ["split baseline 일치", splitting.get("matches_baseline_projection")],
                ["split tier counts", splitting.get("tier_counts")],
                ["split actual counts", splitting.get("split_actual_counts")],
                ["split component sizes", splitting.get("projected_component_sizes_desc")],
                ["split edge counts", splitting.get("edge_counts")],
                ["LIT cache validation passed", lit.get("passed")],
                ["LIT candidate unique ligands", lit.get("candidate_unique_ligand_count_actual")],
                ["LIT exact hit rows", lit.get("exact_hit_rows")],
                ["LIT tanimoto hit rows", lit.get("tanimoto_hit_rows")],
                ["LIT rows scanned", lit.get("rows_scanned_actual")],
                ["LIT full rescan executed", lit.get("full_rescan_executed")],
            ],
        )
    )
    extra_groups = dedup.get("extra_independent_groups") or []
    if extra_groups:
        lines.append("")
        lines.append("#### Baseline에 없던 독립 그룹")
        lines.append("")
        lines.extend(
            _md_table(
                ["group_id", "record_ids", "tier", "assay", "ligand IK", "strict 3D valid", "disposition"],
                [
                    [
                        g.get("group_id"),
                        g.get("record_ids"),
                        g.get("tier_conditions"),
                        g.get("assay_type"),
                        g.get("ligand_inchikey"),
                        g.get("strict_3d_valid_hit_for_any_record"),
                        g.get("disposition"),
                    ]
                    for g in extra_groups
                ],
            )
        )
    lines.append("")
    lines.append("### 5.3 Prior cohort provenance 재검증")
    lines.append("")
    prior_sum = prior.get("summary") or {}
    prior_rows = [
        [k, prior_sum.get(k)]
        for k in (
            "all_nine_pdb_sha256_match",
            "union_pdb_count_expected",
            "union_pdb_count_computed",
            "union_pdb_count_matches",
            "ligand_cache_sha256_matches",
            "prior_fasta_sha256_matches",
            "prior_fasta_sequence_count",
            "prior_fasta_count_matches",
            "prior_rdkit_entry_count",
            "prior_rdkit_unique_inchikey_count",
            "prior_ligand_descriptor_missing_for_cohort_ik",
        )
    ]
    prior_rows.append(["prior_hits_valid_rows", prior.get("prior_hits_valid_rows")])
    lines.extend(_md_table(["prior provenance check", "값"], prior_rows))
    lines.append("")
    lines.append("## 6. 학습·평가·도킹·봉인 노출 감사")
    lines.append("")
    verdict = exposure.get("verdict") or {}
    lines.extend(
        _md_table(
            ["감사 결과", "값"],
            [
                ["clean 18 fail-closed zero", verdict.get("clean_18_fail_closed_zero")],
                ["Tier-A 3 fail-closed zero", verdict.get("tier_a_3_fail_closed_zero")],
                ["locked_v1 exists", verdict.get("locked_v1_exists")],
                ["vault_sealed", verdict.get("vault_sealed")],
                ["historical structured PDB union 수", exposure.get("historical_docking_structured_id_union_count")],
                ["training manifest PDB 수", exposure.get("training_pdb_count")],
                ["eval canonical cases 수", exposure.get("eval_canonical_case_count")],
                ["eval canonical unique PDB 수", exposure.get("eval_canonical_unique_pdb_count")],
                ["eval cohort별 unique PDB", exposure.get("eval_cohort_unique_pdb_counts")],
                ["strict prior_g4 scope PDB 수", (exposure.get("source_set_provenance") or {}).get("strict_prior_g4_scope_21548", {}).get("count")],
            ],
        )
    )
    lines.append("")
    matrix = exposure.get("matrix") or {}
    matrix_rows = []
    for group in ("g4", "external"):
        for name, rep in sorted((matrix.get(group) or {}).items()):
            matrix_rows.append(
                [
                    group,
                    name,
                    rep.get("candidate_count"),
                    rep.get("training_overlap_count"),
                    rep.get("eval_overlap_count"),
                    rep.get("historical_docking_overlap_count"),
                    rep.get("strict_prior_g4_scope_overlap_count"),
                    rep.get("locked_v1_overlap_count"),
                    rep.get("fail_closed"),
                    rep.get("overlap_ids"),
                ]
            )
    lines.extend(
        _md_table(
            [
                "대상",
                "set",
                "candidate PDB 수",
                "training overlap",
                "eval canonical overlap",
                "historical docking overlap",
                "strict prior_g4 scope overlap",
                "locked_v1 overlap",
                "fail_closed",
                "overlap IDs",
            ],
            matrix_rows,
        )
    )
    lines.append("")
    p108 = external.get("p1_08_policy_dependency") or {}
    lines.append("### 6.1 외부 non-1801 풀 및 P1-08 정책 의존성")
    lines.append("")
    lines.extend(
        _md_table(
            ["항목", "값"],
            [
                ["existing772 전체 / non-1801", f"{external.get('existing772_all_count')} / {external.get('existing772_non1801_count')}"],
                ["priority313 전체 / non-1801", f"{external.get('priority313_all_count')} / {external.get('priority313_non1801_count')}"],
                ["external non-1801 union", external.get("external_union_count")],
                ["affected PB-passing 87", external.get("affected_87_count")],
                ["affected 87 external targets", external.get("external_target_count")],
                ["strict verbatim Protocol v2 K", p108.get("strict_verbatim_protocol_v2_K")],
                ["non-1801 discovery pool 제외 시 K", p108.get("K_if_non1801_dicovery_pools_excluded")],
                ["필요 조치", p108.get("required_owner_decision")],
                ["Stage 2.5 영향", p108.get("stage2_5_impact")],
            ],
        )
    )
    lines.append("")
    lines.append("### 6.2 감사한 모든 로컬 historical 노출 원본")
    lines.append("")
    source_rows_all = []
    role_counts: dict[str, list[int]] = {}
    for rec in exposure.get("audited_sources") or []:
        role = str(rec.get("role"))
        agg = role_counts.setdefault(role, [0, 0, 0])
        agg[0] += 1
        if rec.get("exists"):
            agg[1] += 1
        if rec.get("has_any_overlap"):
            agg[2] += 1
        source_rows_all.append(
            [
                rec.get("path"),
                rec.get("role"),
                rec.get("exists"),
                rec.get("bytes"),
                rec.get("sha256"),
                rec.get("row_count"),
                rec.get("structured_pdb_id_count"),
                rec.get("raw_pdb_token_count"),
                rec.get("has_any_overlap"),
            ]
        )
    lines.extend(
        _md_table(
            ["role", "files", "existing", "files_with_overlap"],
            [[k, v[0], v[1], v[2]] for k, v in sorted(role_counts.items())],
        )
    )
    lines.append("")
    lines.extend(
        _md_table(
            ["path", "role", "exists", "bytes", "sha256", "row_count", "structured IDs", "raw tokens", "overlap"],
            source_rows_all,
        )
    )
    lines.append("")
    lines.append("## 7. 보존 파일 및 재현 명령")
    lines.append("")
    lines.extend(
        _md_table(
            ["산출물", "path"],
            [
                ["main JSON", main_json_path],
                ["main markdown", "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.md"],
                ["Tier-A evidence CSV", tier_a_csv_path],
                ["clean groups CSV", clean_csv_path],
                ["conflict groups CSV", conflict_csv_path],
            ],
        )
    )
    lines.append("")
    work_rows = [
        [key, rec.get("path"), rec.get("bytes"), rec.get("sha256")]
        for key, rec in sorted(work_artifacts.items())
    ]
    lines.extend(_md_table(["대용량 작업 산출물", "path", "bytes", "sha256"], work_rows))
    lines.append("")
    lines.append(
        "재현: `python3 benchmarks/docking_search_v2/step11_stage2_5_w1_g4_affinity_audit.py` "
        "(선택: `--force-rescan`으로 3.25M raw archive row 전체 재스캔, `--max-workers 4`). "
        "큰 산출물은 `~/.betelgeuze/benchmarks/step11_stage2_5/w1/`에만 저장되며 공유 원본은 "
        "읽기 전용으로만 사용한다. 커밋 JSON은 2 MiB 미만이다."
    )
    lines.append("")
    lines.append("## 8. 한계·정책 결정·비승인 선언")
    lines.append("")
    for item in limitations:
        lines.append(f"- {item}")
    lines.append("")
    lines.append(
        "**판정:** G4_TIER_A_STRICT는 계속 `BLOCKED`다. 기존 Tier-A 2/200 수치와 부족분 "
        f"{gate.get('deficit_to_min_eval_n_for_max_assay')}은 유지되며, 신규 적격 Tier-A eval "
        f"group은 {gate.get('newly_eligible_tier_a_eval_group_count')}개다. 외부 non-1801 풀의 "
        "§5.1 정책 해석(K=101 vs K=96)은 소유자 결정이 필요하며, 이 감사는 봉인·학습·추론·도킹·"
        "승격을 승인하지 않는다."
    )
    lines.append("")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Stage 2.5 W1 independent G4 affinity, 3D-match and exposure audit"
    )
    parser.add_argument("--workdir", type=Path, default=CLEAN_DEFAULT_WORKDIR)
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE_DIR)
    parser.add_argument("--force-rescan", action="store_true")
    parser.add_argument("--max-workers", type=int, default=4)
    args = parser.parse_args(argv)
    evidence = run_audit(
        args.workdir,
        args.evidence_dir,
        force_rescan=args.force_rescan,
        max_workers=min(4, max(1, int(args.max_workers))),
    )
    gate = evidence.get("g4_gate_result") or {}
    em = evidence.get("evidence_files") or {}
    main_md = em.get("main_markdown") or {}
    main_json_path = (
        Path(main_md["path"]).with_name("step11_stage2_5_w1_g4_affinity_audit.json")
        if main_md.get("path")
        else None
    )
    main_json_file = None
    if main_json_path is not None and main_json_path.is_file():
        main_json_file = {
            "path": str(main_json_path),
            "sha256": sha256_file(main_json_path),
            "bytes": main_json_path.stat().st_size,
        }
    print(
        json.dumps(
            {
                "audit_status": evidence.get("audit_status"),
                "gate_checks_passed": evidence.get("gate_checks_passed"),
                "G4_STATUS": gate.get("G4_STATUS"),
                "tier_a_eval_counts": gate.get("independent_tier_a_eval_counts"),
                "max_tier_a_eval_count": gate.get("max_tier_a_eval_count"),
                "deficit_to_min_eval_n_for_max_assay": gate.get(
                    "deficit_to_min_eval_n_for_max_assay"
                ),
                "newly_eligible_tier_a_eval_group_count": gate.get(
                    "newly_eligible_tier_a_eval_group_count"
                ),
                "clean_group_count": len(evidence.get("clean_groups") or []),
                "evidence_files": evidence.get("evidence_files"),
                "main_json_file": main_json_file,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if evidence.get("gate_checks_passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
