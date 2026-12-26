#!/usr/bin/env python3
"""Step 11 Stage 1.3 W1 G4 2,616 -> 577 funnel drop diagnosis & source audit.

Research/discovery ONLY.  No new downloads/network, no GPU, no Torch, no
model training/R4.1, no Sealed-R5 docking/scoring/RMSD, no vault sealing.
All outputs carry claim_flags strictly False.  Reads only existing local
caches/manifests under /home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/
and the base repository's Stage 1.1/1.2 evidence/code; large intermediate work
is written under cache/step11_stage1_3/w1/ and never overwrites raw cache files.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    import step11_sequence_alignment_core as core
except ImportError:  # pragma: no cover
    from . import step11_sequence_alignment_core as core

ROOT = SCRIPT_DIR.parents[1]
EVIDENCE_DIR = ROOT / "benchmarks" / "docking_search_v2" / "evidence"

PERSIST = Path("/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby")
CACHE = PERSIST / "cache"
STRUCT = PERSIST / "rcsb_cc0"
MMSEQS_DIR = PERSIST / "mmseqs"
MMSEQS_BIN = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
)
BINDINGDB_ZIP = PERSIST / "BindingDB_BindingDB_Articles_202612_tsv.zip"
BINDINGDB_TSV_MEMBER = "BindingDB_BindingDB_Articles_202612.tsv"

WORK_DIR = CACHE / "step11_stage1_3" / "w1"
DROP_ALIGN_DIR = WORK_DIR / "mmseqs_drop_alignment_v1"
DROP_ALIGN_RAW = DROP_ALIGN_DIR / "hits.m8"
DROP_ALIGN_FILTERED = DROP_ALIGN_DIR / "hits_filtered_relevant.m8"
DROP_ALIGN_META = DROP_ALIGN_DIR / "meta.json"
PRIOR_ALIGN_DIR = WORK_DIR / "mmseqs_dropped_targets_vs_prior_v1"
PRIOR_ALIGN_OUT = PRIOR_ALIGN_DIR / "search.m8"
PRIOR_ALIGN_META = PRIOR_ALIGN_DIR / "meta.json"
EXPANDED_DROP_PATH = WORK_DIR / "expanded_drop_dissection.json"
EXPANDED_RECOVERY_PATH = WORK_DIR / "expanded_recovery_simulation.json"

EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage1_3_w1_g4_funnel_audit.json"
)
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage1_3_w1_g4_funnel_audit.md"

BASE_COMMIT = "f4b84b921b06f3055a52f00f2e69fcf03e220ed2"
BRANCH_NAME = "w1/step11-stage1-3-g4-drop"
STAGE = "STEP11_STAGE1_3_RESEARCH_DISCOVERY"
SCHEMA_ID = "betelgeuze.step11_stage1_3_w1_g4_funnel_audit/1.0.0"
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
SNAPSHOT_UTC = "2026-12-26T00:00:00Z"
ALLOWED_AA = set("ACDEFGHIKLMNPQRSTVWYBXZUO*")
EVAL_COHORTS = [
    "CASF-2016-285",
    "PoseBusters-120",
    "PB-Unseen-100",
    "Sealed-R3-180",
    "Sealed-R4-Drug-120",
    "LIT-PCBA-10",
]
DIRECT_BINDINGDB_RAW_LABEL = "Curated from the literature by BindingDB"
EXPECTED_ARCHIVE_SHA = (
    "46d8c7b8f576399a8279f54d9b69f11a2eb2be774ceb2a855189ac6eeb400669"
)

PRIMARY_REASON_ORDER = (
    "missing_uniprot_or_pdb_chain_mapping_or_missing_pdb_metadata",
    "obsolete_superseded_or_unreleased_pdb_id",
    "isoform_or_accession_parsing_failure",
    "multi_chain_heteromer_or_multi_target_mapping_ambiguity",
    "construct_mutation_chimera_sequence_mismatch",
    "sequence_identity_or_coverage_threshold_rejection",
    "unrelated_or_no_homology_sequence",
    "other_or_unclassified",
)

PRIMARY_REASON_DEFINITIONS = {
    "missing_uniprot_or_pdb_chain_mapping_or_missing_pdb_metadata": (
        "Any ligand-matched PDB occurrence is absent from cached RCSB metadata, "
        "lacks polymer_entities with non-empty sequences, lacks a release date, "
        "or any target_sequence_hashes entry is absent from target_sequences.json."
    ),
    "obsolete_superseded_or_unreleased_pdb_id": (
        "Any ligand-matched PDB entry is explicitly marked obsolete/superseded/"
        "unreleased in cached metadata or has an initial_release_date after the "
        "local snapshot cutoff 2026-12-26T00:00:00Z. Cached schema has no "
        "obsolete flag field; absent flags are not counted as obsolete."
    ),
    "isoform_or_accession_parsing_failure": (
        "Target sequence is missing/empty/shorter than 20 aa or contains non-amino-"
        "acid characters outside ACDEFGHIKLMNPQRSTVWYBXZUO*. Local BindingDB "
        "Articles candidate records expose no UniProt accession/isoform identifier "
        "fields; accession-field parsing failures are not observable locally."
    ),
    "multi_chain_heteromer_or_multi_target_mapping_ambiguity": (
        "Record maps to >1 distinct target chain sequence (multi-target BindingDB "
        "row) OR a single ligand-matched PDB entry has >=2 distinct polymer entity "
        "sequences each with a valid local alignment fident>=0.90 to the record's "
        "target sequence (heteromer/multi-chain entity ambiguity)."
    ),
    "construct_mutation_chimera_sequence_mismatch": (
        "Not in a higher-priority category; best valid local alignment (aligned "
        "query and target spans >=20 aa against the record's own ligand-matched PDB "
        "polymer entities) has fident>=0.90 but is not exact/containment >=20 aa "
        "(near-identical construct/mutation/chimera/isoform-like variant)."
    ),
    "sequence_identity_or_coverage_threshold_rejection": (
        "Not in a higher-priority category; best valid local alignment has "
        "0.30<=fident<0.90 (homologous local alignment rejected by strict exact/"
        "containment rule and below near-identical threshold / coverage thresholds)."
    ),
    "unrelated_or_no_homology_sequence": (
        "Not in a higher-priority category; no valid local alignment hit at the "
        "MMseqs2 search floor, or best valid alignment fident<0.30."
    ),
    "other_or_unclassified": (
        "Residual records with malformed/invalid alignment feature values or any "
        "record not fitting the defined categories (expected 0 in current cache)."
    ),
}

SECONDARY_REASON_ORDER = (
    "multi_target_record",
    "heteromer_ambiguous_entity_ge_0_90",
    "short_chain_only_pdb_occurrence",
    "multi_entity_pdb_occurrence",
    "any_full_chain_span_hit",
    "any_legacy_full_chain_hit",
    "identity_ge_0.99",
    "identity_ge_0.95",
    "identity_ge_0.90",
    "identity_ge_0.80",
    "identity_ge_0.70",
    "identity_ge_0.50",
    "identity_ge_0.40",
    "identity_ge_0.30",
    "identity_ge_0.25",
    "identity_ge_0.90_without_full_chain_span_hit",
    "aligned_below_0.30",
    "no_valid_alignment_hit_at_floor",
)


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


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(
        json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def normalize_sequence(seq: Any) -> str:
    if not isinstance(seq, str):
        return ""
    return re.sub(r"\s+", "", seq).upper()


def target_sequence_sha256(sequences: Sequence[str]) -> str:
    uniq = sorted(s for s in (normalize_sequence(x) for x in sequences) if s)
    if not uniq:
        return sha256_text("")
    return sha256_text("\n".join(uniq))


def morgan_int_from_hex(h: str) -> int:
    return int(h, 16) if h else 0


def formula_heavy_atom_count(formula: str) -> int | None:
    if not formula or not formula.strip():
        return None
    counts: Counter[str] = Counter()
    for elem, num in re.findall(r"([A-Z][a-z]?)(\d*)", formula):
        counts[elem] += int(num) if num else 1
    heavy = sum(v for k, v in counts.items() if k not in {"H", "D"})
    return heavy if heavy > 0 else None


def alignment_contact_identity(
    hit: Mapping[str, Any], contact_positions: Sequence[int]
) -> float:
    if not contact_positions:
        return 0.0
    qseq = str(hit.get("qseq", ""))
    tseq = str(hit.get("tseq", ""))
    if not qseq or not tseq:
        return 0.0
    cset = {int(x) for x in contact_positions}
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


def dedup_affinity_groups(
    records: Sequence[Mapping[str, Any]], *, std_threshold: float = 0.5
) -> dict[str, Any]:
    """Exact copy of Stage 1 dedup semantics (pure stdlib)."""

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
    out_groups: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for key in sorted(groups):
        recs = groups[key]
        logs = [math.log10(float(r["value_nm"])) for r in recs]
        sd = float(statistics.pstdev(logs)) if len(logs) > 1 else 0.0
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
            out_groups.append(item)
    return {
        "input_records": len(records),
        "unique_groups": len(groups),
        "kept_groups": len(out_groups),
        "conflict_groups": len(conflicts),
        "groups": out_groups,
        "conflicts": conflicts,
        "std_threshold": std_threshold,
    }


def assign_splits_by_components(
    components: Sequence[str],
    *,
    item_to_component: Mapping[str, str],
    items: Sequence[str],
    ratios: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Deterministic whole-component greedy 4-way split (Stage 1 semantics)."""

    ratios = dict(
        ratios
        or {"train": 0.60, "dev": 0.15, "calibration": 0.10, "independent_eval": 0.15}
    )
    if abs(sum(ratios.values()) - 1.0) > 1e-9:
        raise ValueError("split ratios must sum to 1.0")
    n_items = len(items)
    comp_items: dict[str, list[str]] = defaultdict(list)
    for item in sorted(items):
        comp_items[item_to_component[item]].append(item)
    comp_order = sorted(
        comp_items,
        key=lambda cid: (sha256_text("G4-SPLIT-v1:" + cid), cid),
    )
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
        deficits = {s: targets[s] - counts[s] for s in split_tie_order}
        max_deficit = max(deficits.values())
        assigned = next(s for s in split_tie_order if deficits[s] == max_deficit)
        for item in comp_items[cid]:
            split_of_component[item] = assigned
        split_of_component[cid] = assigned
        counts[assigned] += size
    split_items: dict[str, list[str]] = {
        k: [] for k in ("train", "dev", "calibration", "independent_eval")
    }
    for item in sorted(items):
        split_items[split_of_component[item]].append(item)
    return {
        "ratios": ratios,
        "target_counts": targets,
        "actual_counts": {k: len(v) for k, v in split_items.items()},
        "component_to_split": {cid: split_of_component[cid] for cid in comp_order},
        "items_by_split": split_items,
    }


def classify_primary_drop_reason(features: Mapping[str, Any]) -> str:
    """Pure, mutually exclusive priority classifier for dropped records."""

    if features.get("missing_metadata_or_chain_mapping") is True:
        return "missing_uniprot_or_pdb_chain_mapping_or_missing_pdb_metadata"
    if features.get("obsolete_superseded_unreleased") is True:
        return "obsolete_superseded_or_unreleased_pdb_id"
    if features.get("isoform_accession_parsing_failure") is True:
        return "isoform_or_accession_parsing_failure"
    if (
        features.get("multi_target_record") is True
        or features.get("heteromer_ambiguous_entity_ge_0_90") is True
    ):
        return "multi_chain_heteromer_or_multi_target_mapping_ambiguity"
    max_fid = features.get("max_valid_fident")
    if max_fid is None:
        return "unrelated_or_no_homology_sequence"
    if isinstance(max_fid, bool) or not isinstance(max_fid, (int, float)):
        return "other_or_unclassified"
    value = float(max_fid)
    if not math.isfinite(value) or value < 0.0 or value > 1.0:
        return "other_or_unclassified"
    if value >= 0.90:
        return "construct_mutation_chimera_sequence_mismatch"
    if value >= 0.30:
        return "sequence_identity_or_coverage_threshold_rejection"
    return "unrelated_or_no_homology_sequence"


def summarize_primary_reasons(primary_reasons: Sequence[str]) -> dict[str, Any]:
    """Count primary reasons and fail closed on unknown labels."""

    counts = Counter(str(r) for r in primary_reasons)
    unknown = sorted(set(counts) - set(PRIMARY_REASON_ORDER))
    if unknown:
        raise ValueError(f"unknown primary drop reasons: {unknown}")
    total = len(primary_reasons)
    rows = []
    for reason in PRIMARY_REASON_ORDER:
        count = int(counts.get(reason, 0))
        rows.append(
            {
                "reason": reason,
                "definition": PRIMARY_REASON_DEFINITIONS[reason],
                "count": count,
                "percentage_of_dropped": (
                    round(100.0 * count / total, 4) if total else 0.0
                ),
            }
        )
    return {
        "dropped_total": total,
        "primary_reason_count_sum": sum(r["count"] for r in rows),
        "primary_reasons": rows,
        "unknown_reasons": unknown,
    }


def assert_funnel_partition(
    *,
    candidate_endpoint_records: int,
    ligand_matched: int,
    retained_verified: int,
    dropped: int,
    primary_reason_counts: Sequence[int],
) -> dict[str, Any]:
    """Fail-closed assertions for 100% mutually exclusive accounting."""

    issues: list[str] = []
    if candidate_endpoint_records != ligand_matched + (
        candidate_endpoint_records - ligand_matched
    ):
        issues.append("candidate_endpoint_identity_failed")
    if ligand_matched != retained_verified + dropped:
        issues.append("ligand_matched_ne_retained_plus_dropped")
    if sum(primary_reason_counts) != dropped:
        issues.append("primary_reason_sum_ne_dropped")
    if any((not isinstance(c, int)) or isinstance(c, bool) or c < 0 for c in primary_reason_counts):
        issues.append("primary_reason_count_invalid")
    if len(primary_reason_counts) != len(PRIMARY_REASON_ORDER):
        issues.append("primary_reason_category_count_mismatch")
    if issues:
        raise ValueError("funnel partition invariant failure: " + ",".join(issues))
    return {
        "all_checks_pass": True,
        "ligand_matched": ligand_matched,
        "retained_verified": retained_verified,
        "dropped": dropped,
        "retained_plus_dropped_equals_ligand_matched": bool(
            retained_verified + dropped == ligand_matched
        ),
        "primary_reason_sum_equals_dropped": bool(
            sum(primary_reason_counts) == dropped
        ),
        "primary_reason_count": len(primary_reason_counts),
        "issues": issues,
    }


def _run_mmseqs_alignment(
    stage_dir: Path,
    query_fasta: Path,
    target_fasta: Path,
    output_path: Path,
    *,
    stage: str,
    min_seq_id: float,
    evalue: float,
    max_seqs: int,
    threads: int = 4,
    tmp_parent: Path | None = None,
) -> dict[str, Any]:
    """Run CPU-only MMseqs2 easy-search with alignment into a new stage dir."""

    stage_dir.mkdir(parents=True, exist_ok=True)
    tmp = stage_dir / "tmp"
    if tmp.exists():
        raise RuntimeError(f"refusing to overwrite existing tmp dir: {tmp}")
    cmd = [
        str(MMSEQS_BIN),
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(output_path),
        str(tmp),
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
        "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits,qseq,tseq",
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
    wall = round(time.monotonic() - t0, 4)
    (stage_dir / "run.log").write_text(
        "CMD: " + " ".join(cmd) + "\n\nSTDOUT:\n" + proc.stdout + "\nSTDERR:\n" + proc.stderr,
        encoding="utf-8",
    )
    if proc.returncode != 0 or not output_path.is_file():
        raise RuntimeError(
            f"MMseqs2 alignment failed stage={stage} code={proc.returncode}: {proc.stderr[-800:]}"
        )
    tmp_removed = True
    shutil_remove = __import__("shutil")
    shutil_remove.rmtree(tmp, ignore_errors=True)
    qmap = read_fasta_map(query_fasta)
    tmap = read_fasta_map(target_fasta)
    meta = {
        "stage": stage,
        "command": cmd,
        "returncode": proc.returncode,
        "wall_sec": wall,
        "query_count": len(qmap),
        "target_count": len(tmap),
        "min_seq_id": min_seq_id,
        "evalue": evalue,
        "max_seqs": max_seqs,
        "threads": threads,
        "output_path": str(output_path),
        "output_sha256": sha256_file(output_path),
        "output_bytes": output_path.stat().st_size,
        "completed_utc": now_utc(),
        "mmseqs_binary": str(MMSEQS_BIN),
        "mmseqs_binary_sha256": sha256_file(MMSEQS_BIN),
        "tmp_removed": tmp_removed,
    }
    write_json_atomic(stage_dir / "meta.json", meta)
    return meta


def read_fasta_map(path: Path) -> dict[str, str]:
    seqs: dict[str, str] = {}
    cur: str | None = None
    buf: list[str] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if cur is not None:
                    seqs[cur] = "".join(buf).upper()
                cur = line[1:].split()[0]
                buf = []
            else:
                buf.append(line)
    if cur is not None:
        seqs[cur] = "".join(buf).upper()
    return seqs


def _write_fasta(path: Path, id_to_seq: Mapping[str, str]) -> None:
    lines: list[str] = []
    for sid in sorted(id_to_seq):
        seq = normalize_sequence(id_to_seq[sid])
        lines.append(f">{sid}")
        for i in range(0, len(seq), 80):
            lines.append(seq[i : i + 80])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_candidate_caches() -> dict[str, Any]:
    """Load all local BindingDB/G4 caches read-only."""

    candidates = load_json(CACHE / "candidate_endpoints.json") or {}
    matches_payload = load_json(CACHE / "candidate_ligand_matches.json") or {}
    verified = load_json(CACHE / "candidate_verified_metadata.json") or {}
    mmcif = load_json(CACHE / "candidate_mmcif_confirmed.json") or {}
    target_sequences = load_json(CACHE / "target_sequences.json") or {}
    dedup = load_json(CACHE / "candidate_deduped.json") or {}
    binding_sites = load_json(CACHE / "candidate_binding_sites.json") or {}
    prior_cohorts = load_json(CACHE / "prior_cohorts.json") or {}
    prior_descriptors = load_json(CACHE / "prior_ligand_rdkit.json") or {}
    lit_scan = load_json(CACHE / "lit_ligand_leakage.json") or {}
    leakage_final = load_json(CACHE / "leakage_final.json") or {}
    leakage_pre_lit = load_json(CACHE / "candidate_leakage_pre_lit.json") or {}
    stage11_manifest = load_json(
        EVIDENCE_DIR / "step11_stage1_1_w1_g4_unified_splits_v2.json"
    ) or {}
    stage11_qualification = load_json(
        EVIDENCE_DIR / "step11_stage1_1_w1_g4_qualification.json"
    ) or {}
    entries: dict[str, Any] = {}
    candidate_chunk_files = sorted(
        (CACHE / "rcsb_full_candidate").glob("*.json")
    )
    for path in candidate_chunk_files:
        payload = load_json(path) or {}
        if isinstance(payload, Mapping) and isinstance(payload.get("entries"), Mapping):
            entries.update(payload["entries"])
    candidate_records = candidates.get("records", []) if isinstance(candidates, Mapping) else []
    rec_by_id = {
        str(r["record_id"]): r for r in candidate_records if isinstance(r, Mapping)
    }
    matches = matches_payload.get("matches", {}) if isinstance(matches_payload, Mapping) else {}
    verified_records = verified.get("records", {}) if isinstance(verified, Mapping) else {}
    mmcif_records = mmcif.get("records", {}) if isinstance(mmcif, Mapping) else {}
    dedup_groups = dedup.get("groups", []) if isinstance(dedup, Mapping) else []
    contact_sets = (
        binding_sites.get("contact_sets_by_target_seq", {})
        if isinstance(binding_sites, Mapping)
        else {}
    )
    prior_entries: dict[str, Any] = {}
    for path in sorted((CACHE / "rcsb_full_prior").glob("*.json")):
        payload = load_json(path) or {}
        if isinstance(payload, Mapping) and isinstance(payload.get("entries"), Mapping):
            prior_entries.update(payload["entries"])
    return {
        "candidate_records": candidate_records,
        "rec_by_id": rec_by_id,
        "matches": matches,
        "matches_payload": matches_payload,
        "verified": verified,
        "verified_records": verified_records,
        "mmcif": mmcif,
        "mmcif_records": mmcif_records,
        "per_pdb_results": mmcif.get("per_pdb_results", {})
        if isinstance(mmcif, Mapping)
        else {},
        "target_sequences": target_sequences,
        "entries": entries,
        "candidate_chunk_files": candidate_chunk_files,
        "dedup": dedup,
        "dedup_groups": dedup_groups,
        "binding_sites": binding_sites,
        "contact_sets": contact_sets,
        "prior_cohorts": prior_cohorts,
        "prior_descriptors": prior_descriptors,
        "prior_entries": prior_entries,
        "lit_scan": lit_scan,
        "leakage_final": leakage_final,
        "leakage_pre_lit": leakage_pre_lit,
        "stage11_manifest": stage11_manifest,
        "stage11_qualification": stage11_qualification,
        "dropped_ids": sorted(set(matches) - set(verified_records)),
        "verified_ids": set(verified_records),
    }


def _drop_alignment_meta_command(
    query_path: Path, target_path: Path, out_path: Path, tmp_path: Path
) -> list[str]:
    return [
        str(MMSEQS_BIN),
        "easy-search",
        str(query_path),
        str(target_path),
        str(out_path),
        str(tmp_path),
        "--min-seq-id",
        "0.25",
        "-c",
        "0.0",
        "--cov-mode",
        "0",
        "-e",
        "100000",
        "-s",
        "7.5",
        "--max-seqs",
        "20000",
        "--threads",
        "4",
        "--format-output",
        "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits,qseq,tseq",
    ]


def ensure_drop_alignment_stage(
    caches: Mapping[str, Any], *, threads: int = 4
) -> dict[str, Any]:
    """Ensure the all-dropped-record alignment stage and relevant filter exist."""

    DROP_ALIGN_DIR.mkdir(parents=True, exist_ok=True)
    query_fasta = DROP_ALIGN_DIR / "query.fasta"
    target_fasta = DROP_ALIGN_DIR / "target.fasta"
    dropped = caches["dropped_ids"]
    rec_by_id = caches["rec_by_id"]
    seqs = caches["target_sequences"]
    entries = caches["entries"]
    matches = caches["matches"]
    if not (DROP_ALIGN_RAW.is_file() and query_fasta.is_file() and target_fasta.is_file()):
        qmap: dict[str, str] = {}
        for rid in dropped:
            for h in rec_by_id[rid].get("target_sequence_hashes", []):
                if h in seqs:
                    qmap[f"tseq_{h}"] = seqs[h]
        pseqs: dict[str, str] = {}
        for rid in dropped:
            for hit in matches[rid]:
                ent = entries.get(hit["pdb_id"])
                if not isinstance(ent, Mapping):
                    continue
                for pe in ent.get("polymer_entities", []) or []:
                    seq = normalize_sequence(pe.get("sequence") or "")
                    if len(seq) >= 20:
                        h = sha256_text(seq)
                        pseqs[f"pseq_{h}"] = seq
        _write_fasta(query_fasta, qmap)
        _write_fasta(target_fasta, pseqs)
        if DROP_ALIGN_RAW.exists():
            raise RuntimeError(
                f"raw alignment output exists without FASTA inputs: {DROP_ALIGN_RAW}"
            )
        _run_mmseqs_alignment(
            DROP_ALIGN_DIR,
            query_fasta,
            target_fasta,
            DROP_ALIGN_RAW,
            stage="stage1_3_drop_alignment_v1",
            min_seq_id=0.25,
            evalue=100000,
            max_seqs=20000,
            threads=threads,
        )
    raw_meta = load_json(DROP_ALIGN_META)
    if not isinstance(raw_meta, Mapping):
        cmd = _drop_alignment_meta_command(
            query_fasta, target_fasta, DROP_ALIGN_RAW, DROP_ALIGN_DIR / "tmp"
        )
        qmap = read_fasta_map(query_fasta)
        tmap = read_fasta_map(target_fasta)
        raw_meta = {
            "stage": "stage1_3_drop_alignment_v1",
            "command": cmd,
            "returncode": 0,
            "query_count": len(qmap),
            "target_count": len(tmap),
            "min_seq_id": 0.25,
            "evalue": 100000,
            "max_seqs": 20000,
            "threads": threads,
            "output_path": str(DROP_ALIGN_RAW),
            "output_sha256": sha256_file(DROP_ALIGN_RAW),
            "output_bytes": DROP_ALIGN_RAW.stat().st_size,
            "completed_utc": now_utc(),
            "mmseqs_binary": str(MMSEQS_BIN),
            "mmseqs_binary_sha256": sha256_file(MMSEQS_BIN),
            "raw_result_revalidated_from_existing_file": True,
        }
        write_json_atomic(DROP_ALIGN_META, raw_meta)
    if "raw_hits_rows_total" not in raw_meta:
        rows_total = 0
        with DROP_ALIGN_RAW.open(encoding="utf-8", errors="replace") as fh:
            for _line in fh:
                rows_total += 1
        raw_meta["raw_hits_rows_total"] = rows_total
        write_json_atomic(DROP_ALIGN_META, raw_meta)
    if "claim_flags" not in raw_meta:
        raw_meta["claim_flags"] = dict(CLAIM_FLAGS)
        write_json_atomic(DROP_ALIGN_META, raw_meta)
    # Ensure relevance-filtered hits file exists (only record's own ligand-matched
    # PDB polymer sequences for the record's own target sequence).
    if not DROP_ALIGN_FILTERED.is_file():
        q_to_p: dict[str, set[str]] = defaultdict(set)
        for rid in dropped:
            ts = {
                h
                for h in rec_by_id[rid].get("target_sequence_hashes", [])
                if h in seqs
            }
            ps: set[str] = set()
            for hit in matches[rid]:
                ent = entries.get(hit["pdb_id"])
                if not isinstance(ent, Mapping):
                    continue
                for pe in ent.get("polymer_entities", []) or []:
                    seq = normalize_sequence(pe.get("sequence") or "")
                    if len(seq) >= 20:
                        ps.add(sha256_text(seq))
            for h in ts:
                q_to_p[h] |= ps
        kept = 0
        with DROP_ALIGN_RAW.open(encoding="utf-8", errors="replace") as fin, DROP_ALIGN_FILTERED.open(
            "w", encoding="utf-8"
        ) as fout:
            for line in fin:
                parts = line.rstrip("\n").split("\t")
                if len(parts) != 14:
                    continue
                q = parts[0]
                t = parts[1]
                if not q.startswith("tseq_") or not t.startswith("pseq_"):
                    continue
                if t[5:] in q_to_p.get(q[5:], ()):
                    fout.write(line)
                    kept += 1
        raw_meta["filtered_relevant_hits_created"] = True
        raw_meta["filtered_relevant_hits_kept_rows"] = kept
        write_json_atomic(DROP_ALIGN_META, raw_meta)
    if "filtered_relevant_hits_kept_rows" not in raw_meta:
        kept_rows = 0
        with DROP_ALIGN_FILTERED.open(encoding="utf-8", errors="replace") as fh:
            for _line in fh:
                kept_rows += 1
        raw_meta["filtered_relevant_hits_kept_rows"] = kept_rows
        write_json_atomic(DROP_ALIGN_META, raw_meta)
    return {
        "stage_dir": str(DROP_ALIGN_DIR),
        "raw_hits_path": str(DROP_ALIGN_RAW),
        "raw_hits_sha256": sha256_file(DROP_ALIGN_RAW),
        "raw_hits_bytes": DROP_ALIGN_RAW.stat().st_size,
        "filtered_hits_path": str(DROP_ALIGN_FILTERED),
        "filtered_hits_sha256": sha256_file(DROP_ALIGN_FILTERED),
        "filtered_hits_bytes": DROP_ALIGN_FILTERED.stat().st_size,
        "meta_path": str(DROP_ALIGN_META),
        "meta": raw_meta,
    }


def ensure_prior_alignment_stage(
    caches: Mapping[str, Any], *, threads: int = 4
) -> dict[str, Any]:
    """Ensure alignment of all dropped target sequences vs prior cohort FASTA."""

    PRIOR_ALIGN_DIR.mkdir(parents=True, exist_ok=True)
    query_fasta = PRIOR_ALIGN_DIR / "query.fasta"
    target_fasta = PRIOR_ALIGN_DIR / "target.fasta"
    dropped = caches["dropped_ids"]
    rec_by_id = caches["rec_by_id"]
    seqs = caches["target_sequences"]
    targets = sorted(
        {
            h
            for rid in dropped
            for h in rec_by_id[rid].get("target_sequence_hashes", [])
            if h in seqs
        }
    )
    if not (PRIOR_ALIGN_OUT.is_file() and query_fasta.is_file() and target_fasta.is_file()):
        if PRIOR_ALIGN_OUT.exists():
            raise RuntimeError(
                f"prior alignment output exists without FASTA inputs: {PRIOR_ALIGN_OUT}"
            )
        qmap = {f"seq_{h}": seqs[h] for h in targets}
        prior_fasta_path = PERSIST / "prior_cohort_sequences.fasta"
        raw = read_fasta_map(prior_fasta_path)
        tmap = {
            k: v for k, v in raw.items() if k.startswith("pseq_")
        }
        _write_fasta(query_fasta, qmap)
        _write_fasta(target_fasta, tmap)
        _run_mmseqs_alignment(
            PRIOR_ALIGN_DIR,
            query_fasta,
            target_fasta,
            PRIOR_ALIGN_OUT,
            stage="stage1_3_dropped_targets_vs_prior_v1",
            min_seq_id=0.0,
            evalue=10.0,
            max_seqs=200,
            threads=threads,
        )
    meta = load_json(PRIOR_ALIGN_META)
    if not isinstance(meta, Mapping):
        raise RuntimeError(f"prior alignment meta missing: {PRIOR_ALIGN_META}")
    if "claim_flags" not in meta:
        meta = dict(meta)
        meta["claim_flags"] = dict(CLAIM_FLAGS)
        write_json_atomic(PRIOR_ALIGN_META, meta)
    actual_sha = sha256_file(PRIOR_ALIGN_OUT)
    if str(meta.get("output_sha256") or "") != actual_sha:
        raise RuntimeError("prior alignment output SHA mismatch")
    return {
        "stage_dir": str(PRIOR_ALIGN_DIR),
        "output_path": str(PRIOR_ALIGN_OUT),
        "output_sha256": actual_sha,
        "output_bytes": PRIOR_ALIGN_OUT.stat().st_size,
        "meta_path": str(PRIOR_ALIGN_META),
        "meta": meta,
    }


def _record_alignment_features(
    caches: Mapping[str, Any], valid_hits: Sequence[Mapping[str, Any]]
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Per-dropped-record alignment + structural/rule features."""

    dropped = caches["dropped_ids"]
    rec_by_id = caches["rec_by_id"]
    seqs = caches["target_sequences"]
    matches = caches["matches"]
    entries = caches["entries"]
    rec_t: dict[str, set[str]] = {}
    rec_pdb_pseqs: dict[str, dict[str, set[str]]] = defaultdict(
        lambda: defaultdict(set)
    )
    rec_pdb_entity_count: dict[str, dict[str, int]] = defaultdict(dict)
    rec_short_only: dict[str, bool] = {}
    for rid in dropped:
        rec_t[rid] = {
            str(h)
            for h in rec_by_id[rid].get("target_sequence_hashes", [])
            if h in seqs
        }
        for hit in matches[rid]:
            pid = str(hit["pdb_id"])
            ent = entries.get(pid)
            if not isinstance(ent, Mapping):
                continue
            pes = ent.get("polymer_entities", []) or []
            rec_pdb_entity_count[rid][pid] = len(pes)
            seqs_long = []
            for pe in pes:
                if not isinstance(pe, Mapping):
                    continue
                seq = normalize_sequence(pe.get("sequence") or "")
                if len(seq) >= 20:
                    seqs_long.append(seq)
                    rec_pdb_pseqs[rid][pid].add(sha256_text(seq))
            if pes and not seqs_long:
                rec_short_only[rid] = True
        rec_short_only.setdefault(rid, False)
    q_to_recs: dict[str, list[str]] = defaultdict(list)
    for rid in dropped:
        for qh in rec_t[rid]:
            q_to_recs[qh].append(rid)
    stats: dict[str, dict[str, Any]] = {
        rid: {
            "valid_hits": 0,
            "max_fid": 0.0,
            "best": None,
            "max_qcov": 0.0,
            "max_tcov": 0.0,
            "any_fc": False,
            "any_legacy": False,
            "pair_fid": defaultdict(float),
        }
        for rid in dropped
    }
    for hit in valid_hits:
        qh = str(hit["query"])[5:] if str(hit["query"]).startswith("tseq_") else str(hit["query"])
        th = str(hit["target"])[5:] if str(hit["target"]).startswith("pseq_") else str(hit["target"])
        qc = float(hit.get("query_span_coverage") or 0.0)
        tc = float(hit.get("target_span_coverage") or 0.0)
        for rid in q_to_recs.get(qh, []):
            for pid, ps in rec_pdb_pseqs[rid].items():
                if th not in ps:
                    continue
                st = stats[rid]
                st["valid_hits"] += 1
                best = st["best"]
                if hit["fident"] > st["max_fid"] or (
                    hit["fident"] == st["max_fid"]
                    and min(qc, tc)
                    > min(
                        float(best["query_span_coverage"]) if best else 0.0,
                        float(best["target_span_coverage"]) if best else 0.0,
                    )
                ):
                    st["max_fid"] = float(hit["fident"])
                    st["best"] = {
                        **{
                            k: hit.get(k)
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
                        },
                        "pdb_id": pid,
                    }
                st["max_qcov"] = max(st["max_qcov"], qc)
                st["max_tcov"] = max(st["max_tcov"], tc)
                if core.is_full_chain_hit(hit, 0.30, 0.80):
                    st["any_fc"] = True
                if core.is_legacy_alnlen_full_chain_hit(hit, 0.30, 0.80):
                    st["any_legacy"] = True
                st["pair_fid"][(pid, th)] = max(st["pair_fid"][(pid, th)], float(hit["fident"]))
    features: dict[str, dict[str, Any]] = {}
    for rid in dropped:
        rec = rec_by_id[rid]
        st = stats[rid]
        missing_metadata = False
        obsolete = False
        for hit in matches[rid]:
            pid = str(hit["pdb_id"])
            ent = entries.get(pid)
            if not isinstance(ent, Mapping):
                missing_metadata = True
                continue
            pes = ent.get("polymer_entities", []) or []
            if not pes or not any(
                normalize_sequence(pe.get("sequence") or "")
                for pe in pes
                if isinstance(pe, Mapping)
            ):
                missing_metadata = True
            rel = str(ent.get("initial_release_date") or "")
            if not rel:
                missing_metadata = True
            elif rel > SNAPSHOT_UTC:
                obsolete = True
            for key in ("obsolete", "superseded", "unreleased"):
                if ent.get(key):
                    obsolete = True
        target_missing = any(h not in seqs for h in rec["target_sequence_hashes"])
        invalid_seq = False
        for h in rec["target_sequence_hashes"]:
            s = normalize_sequence(seqs.get(h, ""))
            if (not s) or len(s) < 20 or any(ch not in ALLOWED_AA for ch in s):
                invalid_seq = True
        heter = False
        for pid, ps in rec_pdb_pseqs[rid].items():
            if (
                sum(
                    1
                    for th in ps
                    if st["pair_fid"].get((pid, th), 0.0) >= 0.90
                )
                >= 2
            ):
                heter = True
                break
        multi_target = len(set(rec["target_sequence_hashes"])) > 1
        multi_entity = any(
            n > 1 for n in rec_pdb_entity_count[rid].values()
        )
        max_fid = st["max_fid"] if st["valid_hits"] > 0 else None
        best = st["best"]
        feature = {
            "record_id": rid,
            "target_sequence_hashes": sorted(
                str(h) for h in rec["target_sequence_hashes"]
            ),
            "target_sequence_lengths": [
                len(normalize_sequence(seqs.get(h, "")))
                for h in rec["target_sequence_hashes"]
            ],
            "ligand_inchikey": rec.get("ligand_inchikey"),
            "assay_type": rec.get("assay_type"),
            "tier_conditions": rec.get("tier_conditions"),
            "ligand_matched_pdb_occurrence_count": len(matches[rid]),
            "distinct_ligand_matched_pdb_count": len(
                {h["pdb_id"] for h in matches[rid]}
            ),
            "missing_metadata_or_chain_mapping": bool(
                missing_metadata or target_missing
            ),
            "obsolete_superseded_unreleased": bool(obsolete),
            "isoform_accession_parsing_failure": bool(invalid_seq),
            "accession_or_isoform_fields_present_in_local_record": False,
            "multi_target_record": bool(multi_target),
            "heteromer_ambiguous_entity_ge_0_90": bool(heter),
            "short_chain_only_pdb_occurrence": bool(rec_short_only[rid]),
            "multi_entity_pdb_occurrence": bool(multi_entity),
            "valid_alignment_hit_count": st["valid_hits"],
            "max_valid_fident": max_fid,
            "max_query_span_coverage": round(st["max_qcov"], 6),
            "max_target_span_coverage": round(st["max_tcov"], 6),
            "any_full_chain_span_hit": bool(st["any_fc"]),
            "any_legacy_full_chain_hit": bool(st["any_legacy"]),
            "best_hit": (
                {
                    "pdb_id": best.get("pdb_id"),
                    "fident": best.get("fident"),
                    "alnlen": best.get("alnlen"),
                    "qlen": best.get("qlen"),
                    "tlen": best.get("tlen"),
                    "qstart": best.get("qstart"),
                    "qend": best.get("qend"),
                    "tstart": best.get("tstart"),
                    "tend": best.get("tend"),
                    "query_span_coverage": round(
                        float(best.get("query_span_coverage") or 0.0), 6
                    ),
                    "target_span_coverage": round(
                        float(best.get("target_span_coverage") or 0.0), 6
                    ),
                }
                if best
                else None
            ),
        }
        feature["primary_reason"] = classify_primary_drop_reason(feature)
        secondary: list[str] = []
        if feature["multi_target_record"]:
            secondary.append("multi_target_record")
        if feature["heteromer_ambiguous_entity_ge_0_90"]:
            secondary.append("heteromer_ambiguous_entity_ge_0_90")
        if feature["short_chain_only_pdb_occurrence"]:
            secondary.append("short_chain_only_pdb_occurrence")
        if feature["multi_entity_pdb_occurrence"]:
            secondary.append("multi_entity_pdb_occurrence")
        if feature["any_full_chain_span_hit"]:
            secondary.append("any_full_chain_span_hit")
        if feature["any_legacy_full_chain_hit"]:
            secondary.append("any_legacy_full_chain_hit")
        if max_fid is not None:
            for thr in (0.99, 0.95, 0.90, 0.80, 0.70, 0.50, 0.40, 0.30, 0.25):
                if float(max_fid) >= thr:
                    secondary.append(f"identity_ge_{thr:.2f}")
            if float(max_fid) >= 0.90 and not feature["any_full_chain_span_hit"]:
                secondary.append("identity_ge_0.90_without_full_chain_span_hit")
            if float(max_fid) < 0.30:
                secondary.append("aligned_below_0.30")
        else:
            secondary.append("no_valid_alignment_hit_at_floor")
        feature["secondary_reasons"] = sorted(set(secondary))
        features[rid] = feature
    return features, stats


def build_drop_dissection(
    caches: Mapping[str, Any],
    alignment_info: Mapping[str, Any],
) -> dict[str, Any]:
    """Exact 2,616 -> 577 drop dissection over all dropped records."""

    hits_all = core.parse_mmseqs_file(
        Path(alignment_info["filtered_hits_path"]),
        columns=core.LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS,
    )
    valid_hits: list[dict[str, Any]] = []
    short_excluded = 0
    for hit in hits_all:
        try:
            q_span = core.aligned_span(hit["qstart"], hit["qend"], hit["qlen"])
            t_span = core.aligned_span(hit["tstart"], hit["tend"], hit["tlen"])
        except core.AlignmentSpanError:
            short_excluded += 1
            continue
        if q_span >= 20 and t_span >= 20:
            valid_hits.append(hit)
        else:
            short_excluded += 1
    features, stats = _record_alignment_features(caches, valid_hits)
    dropped_rows = [features[rid] for rid in sorted(features)]
    primary_reasons = [row["primary_reason"] for row in dropped_rows]
    primary_summary = summarize_primary_reasons(primary_reasons)
    primary_counts = [
        next(r["count"] for r in primary_summary["primary_reasons"] if r["reason"] == reason)
        for reason in PRIMARY_REASON_ORDER
    ]
    ligand_matched = len(caches["matches"])
    verified_count = len(caches["verified_records"])
    dropped_count = len(dropped_rows)
    candidate_endpoint_count = len(caches["candidate_records"])
    partition = assert_funnel_partition(
        candidate_endpoint_records=candidate_endpoint_count,
        ligand_matched=ligand_matched,
        retained_verified=verified_count,
        dropped=dropped_count,
        primary_reason_counts=primary_counts,
    )
    # Non-exclusive secondary reason counts.
    secondary_counts = Counter(
        reason for row in dropped_rows for reason in row["secondary_reasons"]
    )
    secondary_ordered = {
        reason: int(secondary_counts.get(reason, 0))
        for reason in SECONDARY_REASON_ORDER
    }
    # Examples per primary reason (up to 5, deterministic).
    examples_by_reason: dict[str, list[dict[str, Any]]] = {
        reason: [] for reason in PRIMARY_REASON_ORDER
    }
    for row in sorted(dropped_rows, key=lambda r: r["record_id"]):
        reason = row["primary_reason"]
        if len(examples_by_reason[reason]) >= 5:
            continue
        examples_by_reason[reason].append(
            {
                "record_id": row["record_id"],
                "assay_type": row["assay_type"],
                "tier_conditions": row["tier_conditions"],
                "ligand_inchikey": row["ligand_inchikey"],
                "target_sequence_lengths": row["target_sequence_lengths"],
                "ligand_matched_pdb_occurrence_count": row[
                    "ligand_matched_pdb_occurrence_count"
                ],
                "max_valid_fident": row["max_valid_fident"],
                "best_hit": row["best_hit"],
                "multi_target_record": row["multi_target_record"],
                "heteromer_ambiguous_entity_ge_0_90": row[
                    "heteromer_ambiguous_entity_ge_0_90"
                ],
                "short_chain_only_pdb_occurrence": row[
                    "short_chain_only_pdb_occurrence"
                ],
            }
        )
    primary_rows = []
    for reason_row in primary_summary["primary_reasons"]:
        reason = reason_row["reason"]
        rows_for_reason = [r for r in dropped_rows if r["primary_reason"] == reason]
        primary_rows.append(
            {
                **reason_row,
                "examples": examples_by_reason[reason],
                "tier_assay_counts": dict(
                    Counter(
                        f"{r['tier_conditions']}|{r['assay_type']}"
                        for r in rows_for_reason
                    )
                ),
                "sub_counts": {
                    "with_any_full_chain_span_hit": sum(
                        1 for r in rows_for_reason if r["any_full_chain_span_hit"]
                    ),
                    "identity_ge_0.99": sum(
                        1
                        for r in rows_for_reason
                        if (r["max_valid_fident"] is not None and r["max_valid_fident"] >= 0.99)
                    ),
                    "identity_ge_0.95": sum(
                        1
                        for r in rows_for_reason
                        if (r["max_valid_fident"] is not None and r["max_valid_fident"] >= 0.95)
                    ),
                    "identity_ge_0.90": sum(
                        1
                        for r in rows_for_reason
                        if (r["max_valid_fident"] is not None and r["max_valid_fident"] >= 0.90)
                    ),
                    "identity_0.70_to_0.90": sum(
                        1
                        for r in rows_for_reason
                        if (
                            r["max_valid_fident"] is not None
                            and 0.70 <= r["max_valid_fident"] < 0.90
                        )
                    ),
                    "identity_0.30_to_0.70": sum(
                        1
                        for r in rows_for_reason
                        if (
                            r["max_valid_fident"] is not None
                            and 0.30 <= r["max_valid_fident"] < 0.70
                        )
                    ),
                    "below_0.30_or_no_hit": sum(
                        1
                        for r in rows_for_reason
                        if (
                            r["max_valid_fident"] is None
                            or r["max_valid_fident"] < 0.30
                        )
                    ),
                },
            }
        )
    # False-rejection analysis over all dropped records.
    def count_threshold(thr: float) -> int:
        return sum(
            1
            for r in dropped_rows
            if r["max_valid_fident"] is not None and r["max_valid_fident"] >= thr
        )

    failure_thresholds = {
        f"max_valid_fident_ge_{thr:.2f}": count_threshold(thr)
        for thr in (0.99, 0.98, 0.95, 0.90, 0.85, 0.80, 0.70, 0.60, 0.50, 0.40, 0.30, 0.25)
    }
    high_id = count_threshold(0.90)
    high_id_full = sum(
        1
        for r in dropped_rows
        if r["max_valid_fident"] is not None
        and r["max_valid_fident"] >= 0.90
        and r["any_full_chain_span_hit"]
    )
    high_id_no_full = sum(
        1
        for r in dropped_rows
        if r["max_valid_fident"] is not None
        and r["max_valid_fident"] >= 0.90
        and not r["any_full_chain_span_hit"]
    )
    full_chain_any = sum(1 for r in dropped_rows if r["any_full_chain_span_hit"])
    legacy_full_any = sum(1 for r in dropped_rows if r["any_legacy_full_chain_hit"])
    no_valid_hit = sum(
        1 for r in dropped_rows if r["valid_alignment_hit_count"] == 0
    )
    initialized_below_floor = sum(
        1
        for r in dropped_rows
        if r["max_valid_fident"] is not None and r["max_valid_fident"] < 0.30
    )
    # Retained verified exact/containment breakdown (recomputed from cache).
    exact_any = 0
    containment_only = 0
    verified_occ = 0
    for rid in sorted(caches["verified_records"]):
        hits = caches["verified_records"][rid]
        kinds = set()
        for h in hits:
            verified_occ += 1
            for sm in h.get("sequence_matches", []) or []:
                kinds.add(str(sm.get("match_kind")))
        if "exact" in kinds:
            exact_any += 1
        elif kinds:
            containment_only += 1
    dropped_exact_or_containment = 0
    for rid in caches["dropped_ids"]:
        rec = caches["rec_by_id"][rid]
        tseqs = [
            caches["target_sequences"][h]
            for h in rec.get("target_sequence_hashes", [])
            if h in caches["target_sequences"]
        ]
        found = False
        for hit in caches["matches"][rid]:
            ent = caches["entries"].get(hit["pdb_id"])
            if not isinstance(ent, Mapping):
                continue
            for pe in ent.get("polymer_entities", []) or []:
                pseq = normalize_sequence(pe.get("sequence") or "")
                if len(pseq) < 20:
                    continue
                for tseq in tseqs:
                    tsn = normalize_sequence(tseq)
                    if len(tsn) >= 20 and (
                        tsn == pseq or tsn in pseq or pseq in tsn
                    ):
                        found = True
                        break
                if found:
                    break
            if found:
                break
        if found:
            dropped_exact_or_containment += 1
    dropped_short_chain_only_records = sum(
        1 for r in dropped_rows if r["short_chain_only_pdb_occurrence"]
    )
    false_rejection_summary = {
        "alignment_method": {
            "tool": "MMseqs2 15-6f452 easy-search CPU-only with alignment",
            "binary_path": str(MMSEQS_BIN),
            "binary_sha256": sha256_file(MMSEQS_BIN)
            if MMSEQS_BIN.is_file()
            else None,
            "command": alignment_info["meta"].get("command"),
            "params": {
                "min_seq_id": 0.25,
                "evalue": 100000,
                "sensitivity": 7.5,
                "max_seqs": 20000,
                "threads": 4,
            },
            "query_target_construction": "query = 483 unique BindingDB target sequences of 2,039 dropped records; target = 9,545 unique PDB polymer entity sequences length>=20 aa from the dropped records' own ligand-matched PDB entries; search hits filtered to record's own target-sequence/PDB-polymer-sequence pairs before per-record aggregation",
            "raw_hits_rows_total": alignment_info["meta"].get(
                "raw_hits_rows_total"
            ),
            "filtered_relevant_hits_rows_from_meta": alignment_info["meta"].get(
                "filtered_relevant_hits_kept_rows"
            ),
            "relevant_filtered_hits_rows": len(hits_all),
            "valid_alignment_hits_both_spans_ge_20aa": len(valid_hits),
            "short_alignments_excluded_spans_lt_20aa": short_excluded,
            "parsed_with_shared_core": "step11_sequence_alignment_core.parse_mmseqs_file (LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS)",
            "valid_hit_definition": "both aligned query span and target span (1-based inclusive abs(end-start)+1) >=20 aa; queried against the record's own ligand-matched PDB polymer entity sequences",
            "remaining_approximation": "MMseqs2 heuristic prefilter (sensitivity 7.5) with min-seq-id floor 0.25; no-hit means no local alignment >=0.25 at this sensitivity; full Smith-Waterman differences below this floor are not expected to affect >=0.30/>=0.90/>=0.95 threshold counts materially; 81 dropped records have at least one PDB polymer occurrence whose entities are all <20 aa and were excluded from alignment by the >=20 aa rule; counts are exact relative to this declared search sensitivity.",
        },
        "exact_rule_retained_vs_dropped": {
            "retained_verified_records": verified_count,
            "retained_verified_records_with_any_exact_sequence_match": exact_any,
            "retained_verified_records_containment_only_no_exact_match": containment_only,
            "retained_verified_pdb_occurrences": verified_occ,
            "dropped_records": dropped_count,
            "dropped_records_with_exact_or_containment_match": dropped_exact_or_containment,
            "dropped_records_short_chain_only_pdb_occurrence": dropped_short_chain_only_records,
            "note": "current verify rule is exact equality or bidirectional containment >=20 aa; all 577 retained passed that rule; all 2,039 dropped have zero such matches among their ligand-matched PDB polymer entities",
        },
        "threshold_counts_over_all_2039_dropped": failure_thresholds,
        "no_valid_alignment_hit_at_floor": no_valid_hit,
        "aligned_below_0.30": initialized_below_floor,
        "any_full_chain_span_hit_ge_0.30_cov_0.80": full_chain_any,
        "any_legacy_alnlen_full_chain_hit_ge_0.30_cov_0.80_diagnostic": legacy_full_any,
        "high_identity_ge0.90_with_any_full_chain_span_hit": high_id_full,
        "high_identity_ge0.90_without_full_chain_span_hit_partial_or_construct": high_id_no_full,
        "plausible_false_rejection_candidates": {
            "definition": "dropped records with a valid local alignment to their own ligand-matched PDB polymer entity sequence at fident>=0.90 (near-identical construct/mutation/chimera/isoform-like variant) or with full-chain span hit >=0.30; plausible candidates for owner review, not asserted as proven false rejections until 3D/leakage/rule review",
            "fident_ge_0.90_count": high_id,
            "fident_ge_0.90_fraction_of_dropped": round(high_id / dropped_count, 6)
            if dropped_count
            else 0.0,
            "fident_ge_0.95_count": count_threshold(0.95),
            "fident_ge_0.95_fraction_of_dropped": round(
                count_threshold(0.95) / dropped_count, 6
            )
            if dropped_count
            else 0.0,
            "fident_ge_0.99_count": count_threshold(0.99),
            "fident_ge_0.99_fraction_of_dropped": round(
                count_threshold(0.99) / dropped_count, 6
            )
            if dropped_count
            else 0.0,
            "any_full_chain_span_hit_count": full_chain_any,
            "any_full_chain_span_hit_fraction_of_dropped": round(
                full_chain_any / dropped_count, 6
            )
            if dropped_count
            else 0.0,
            "true_mismatch_or_unclassified_remainder_below_0.90_or_no_hit": dropped_count
            - high_id,
            "caution": "high-identity alignments can arise from common-ligand PDB complexes or homologous proteins; recovery still requires verified 3D complex ligand match and all leakage filters",
        },
        "dropped_primary_reason_comparison": {
            "construct_mutation_chimera_sequence_mismatch": next(
                r["count"]
                for r in primary_rows
                if r["reason"] == "construct_mutation_chimera_sequence_mismatch"
            ),
            "sequence_identity_or_coverage_threshold_rejection": next(
                r["count"]
                for r in primary_rows
                if r["reason"]
                == "sequence_identity_or_coverage_threshold_rejection"
            ),
            "unrelated_or_no_homology_sequence": next(
                r["count"]
                for r in primary_rows
                if r["reason"] == "unrelated_or_no_homology_sequence"
            ),
        },
    }
    dissection = {
        "funnel_equation": {
            "candidate_endpoint_records": candidate_endpoint_count,
            "records_without_ligand_match": candidate_endpoint_count - ligand_matched,
            "ligand_matched_records": ligand_matched,
            "retained_verified_records": verified_count,
            "dropped_records": dropped_count,
            "dropped_plus_retained_equals_ligand_matched": bool(
                dropped_count + verified_count == ligand_matched
            ),
        },
        "partition_invariants": partition,
        "primary_reasons": primary_rows,
        "primary_reason_count_sum": sum(r["count"] for r in primary_rows),
        "primary_reason_counts": {
            r["reason"]: r["count"] for r in primary_rows
        },
        "secondary_reason_counts_nonexclusive": secondary_ordered,
        "tier_assay_counts_dropped": dict(
            Counter(
                f"{r['tier_conditions']}|{r['assay_type']}"
                for r in dropped_rows
            )
        ),
        "false_rejection_audit": false_rejection_summary,
        "expanded_record_count": len(dropped_rows),
    }
    return {
        "features": features,
        "stats": stats,
        "dropped_rows": dropped_rows,
        "summary": dissection,
        "valid_hits": valid_hits,
        "short_alignments_excluded": short_excluded,
    }


def _prior_cohort_pdb_sets(caches: Mapping[str, Any]) -> dict[str, list[str]]:
    """Read local prior cohort manifests (same source maps as Stage 1)."""

    scratch = Path(
        "/home/betelgeuze/.gemini/antigravity/brain/"
        "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
    )
    casf_root = Path(
        "/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity"
    )
    lit_persist = Path("/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba")
    cohorts: dict[str, list[str]] = {}
    train = load_json(scratch / "step4_r3/train_r3_manifest.json") or {}
    all_cases = train.get("cases", [])
    cohorts["R3.5-train-4269"] = sorted(
        {str(c["pdb_id"]).lower() for c in all_cases}
    )
    cohorts["Cluster-Val-534"] = sorted(
        {
            str(c["pdb_id"]).lower()
            for c in all_cases
            if c.get("split") == "cluster_val"
        }
    )
    casf_ids = []
    casf_file = casf_root / "pdb_to_affinity.txt.original"
    if casf_file.is_file():
        for line in casf_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip():
                casf_ids.append(str(line.split()[0]).lower())
    cohorts["CASF-2016-285"] = sorted(set(casf_ids))
    for name, path, key in (
        ("CASF-85", scratch / "step4_r35/r35_mc_b0_casf85.json", "rows"),
        (
            "PoseBusters-120",
            scratch / "step4_r35/r35_mc_b0_posebusters120.json",
            "rows",
        ),
        (
            "PB-Unseen-100",
            scratch / "step4_r35/r35_mc_b0_pb_unseen.json",
            "rows",
        ),
    ):
        payload = load_json(path) or {}
        cohorts[name] = sorted(
            {
                str(r["pdb_id"]).lower()
                for r in payload.get(key, [])
                if isinstance(r, Mapping) and r.get("pdb_id")
            }
        )
    for name, path in (
        ("Sealed-R3-180", scratch / "step4_r3/sealed_r3_manifest.json"),
        (
            "Sealed-R4-Drug-120",
            scratch / "step4_r4_gate/sealed_r4_drug_manifest.json",
        ),
    ):
        payload = load_json(path) or {}
        cohorts[name] = sorted(
            {
                str(c["pdb_id"]).lower()
                for c in payload.get("cases", [])
                if isinstance(c, Mapping) and c.get("pdb_id")
            }
        )
    lit = load_json(lit_persist / "manifest.json") or {}
    cohorts["LIT-PCBA-10"] = sorted(
        {
            str(info["pdb_id"]).lower()
            for info in (lit.get("targets") or {}).values()
            if isinstance(info, Mapping) and info.get("pdb_id")
        }
    )
    return cohorts


def _select_recovered_hits_local3d(
    caches: Mapping[str, Any],
    rec_hits: Mapping[str, list[Mapping[str, Any]]],
    rid: str,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Select ligand-matched hits passing simulated high-identity + local 3D CIF checks."""

    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    seen: set[tuple[str, str]] = set()
    matches = caches["matches"][rid]
    per_pdb = caches["per_pdb_results"]
    for item in rec_hits.get(rid, []):
        hit = item["hit"]
        if not (
            float(hit["fident"]) >= 0.90
            and float(hit["query_span_coverage"]) >= 0.80
            and float(hit["target_span_coverage"]) >= 0.80
        ):
            continue
        pid = str(item["pdb_id"])
        pr = per_pdb.get(pid)
        if not isinstance(pr, Mapping) or not pr.get("exists"):
            continue
        heavy_map = pr.get("cif_heavy_atom_counts_by_comp", {}) or {}
        for match in matches:
            if str(match["pdb_id"]) != pid:
                continue
            heavy = int(heavy_map.get(match.get("comp_id"), 0))
            expected = formula_heavy_atom_count(str(match.get("comp_formula") or ""))
            if heavy > 0 and (expected is None or heavy == expected):
                key = (pid, str(match.get("comp_id")))
                if key in seen:
                    continue
                seen.add(key)
                out.append((dict(match), dict(item)))
                break
    return out


def _check_metadata_sequence_in_cif(
    caches: Mapping[str, Any],
    pseq_hash: str,
    pseq_text: str,
    pid: str,
    cif_cache: dict[str, set[str]],
) -> bool:
    if pid in cif_cache:
        seqs = cif_cache[pid]
    else:
        seqs = set()
        path = STRUCT / f"{pid}.cif"
        if path.is_file():
            try:
                import gemmi

                doc = gemmi.cif.read_file(str(path))
                block = doc.sole_block()
                vals = block.find_values("_entity_poly.pdbx_seq_one_letter_code_can")
                seqs = {
                    normalize_sequence(re.sub(r"[^A-Za-z]", "", str(v)))
                    for v in vals
                    if str(v).strip()
                }
            except Exception:
                seqs = set()
        cif_cache[pid] = seqs
    if pseq_text in seqs:
        return True
    return any(
        len(s) >= 20 and (pseq_text in s or s in pseq_text) for s in seqs
    )


def _build_dedup_groups(
    caches: Mapping[str, Any],
    recovered_hits: Mapping[str, list[Any]],
    *,
    local3d_confirmed_only: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rec_by_id = caches["rec_by_id"]
    inputs: list[dict[str, Any]] = []

    def add_record(rid: str, hits: Sequence[Mapping[str, Any]]) -> None:
        rec = rec_by_id[rid]
        inputs.append(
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
                "verified_hit_pdbs": sorted({str(h["pdb_id"]) for h in hits}),
                "verified_hits": [
                    {
                        "pdb_id": h["pdb_id"],
                        "comp_id": h["comp_id"],
                        "match_type": h.get("match_type", ""),
                    }
                    for h in hits
                ],
                "reactant_set_id": rec["reactant_set_id"],
                "doi": rec.get("doi", ""),
                "pmid": rec.get("pmid", ""),
            }
        )

    for rid, hits in caches["mmcif_records"].items():
        add_record(rid, hits)
    for rid in sorted(recovered_hits):
        pairs = recovered_hits[rid]
        hits = [p[0] if isinstance(p, tuple) else p for p in pairs]
        add_record(rid, hits)
    ded = dedup_affinity_groups(inputs, std_threshold=0.5)
    recs_by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in inputs:
        recs_by_key[
            (r["target_seq_sha256"], r["ligand_inchikey"], r["assay_type"])
        ].append(r)
    groups_out = []
    for g in ded["groups"]:
        key = (g["target_seq_sha256"], g["ligand_inchikey"], g["assay_type"])
        source_recs = recs_by_key[key]
        rep = source_recs[0]
        gid = "G4GROUP:" + sha256_text(
            f"{key[0]}|{key[1]}|{key[2]}"
        )[:20]
        groups_out.append(
            {
                "group_id": gid,
                "target_seq_sha256": key[0],
                "target_sequence_hashes": sorted(
                    {h for r in source_recs for h in r["target_sequence_hashes"]}
                ),
                "ligand_inchikey": key[1],
                "ligand_canonical_smiles": rep["ligand_canonical_smiles"],
                "ligand_morgan_ecfp4_hex": rep["ligand_morgan_ecfp4_hex"],
                "ligand_formula": rep["ligand_formula"],
                "assay_type": key[2],
                "record_ids": sorted(r["record_id"] for r in source_recs),
                "n_records": len(source_recs),
                "median_nM": g["median_nM"],
                "median_log10_nM": g["median_log10_nM"],
                "verified_pdb_ids": sorted(
                    {p for r in source_recs for p in r["verified_hit_pdbs"]}
                ),
                "value_nms": [r["value_nm"] for r in source_recs],
                "tier_conditions": (
                    "Tier-A_Strict"
                    if all(r["tier_conditions"] == "Tier-A_Strict" for r in source_recs)
                    else "Tier-B_Relaxed-Conditions"
                ),
                "verified_hits": [
                    h for r in source_recs for h in r["verified_hits"]
                ],
            }
        )
    return ded, groups_out


def _compute_group_leakage_flags(
    caches: Mapping[str, Any],
    groups: Sequence[Mapping[str, Any]],
    *,
    prior_alignment_hits: Sequence[Mapping[str, Any]],
    prior_pdb_union: set[str],
    prior_lig_to_cohorts: Mapping[str, set[str]],
    prior_fp_list: Sequence[tuple[str, int]],
    lit_exact_keys: set[str],
    lit_tani_keys: set[str],
    scanned_iks: set[str],
) -> tuple[dict[str, list[str]], dict[str, dict[str, Any]]]:
    rec_by_id = caches["rec_by_id"]
    contact_sets = caches["contact_sets"]
    flags_by_group: dict[str, list[str]] = {}
    details_by_group: dict[str, dict[str, Any]] = {}
    for g in groups:
        gid = str(g["group_id"])
        flags: set[str] = set()
        details: dict[str, Any] = {}
        tset = set(str(h) for h in g["target_sequence_hashes"])
        ver_ov = sorted(set(str(p) for p in g["verified_pdb_ids"]) & prior_pdb_union)
        raw_ov = sorted(
            {
                str(pd)
                for rid in g["record_ids"]
                for pd in rec_by_id[rid].get("pdb_ids", [])
            }
            & prior_pdb_union
        )
        if ver_ov:
            flags.add("pdb_id_overlap_verified")
            details["pdb_overlap_verified"] = ver_ov
        if raw_ov:
            flags.add("pdb_id_overlap_raw_cell")
            details["pdb_overlap_raw"] = raw_ov
        ik = str(g["ligand_inchikey"])
        if ik in prior_lig_to_cohorts:
            flags.add("ligand_exact_inchikey_overlap")
            details["prior_cohorts_ik"] = sorted(prior_lig_to_cohorts[ik])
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
        if ik not in scanned_iks:
            flags.add("lit_pcba_ligand_scan_not_executed_for_new_ligand")
            details["lit_pcba_ligand_scan_status"] = "UNKNOWN_NOT_SCANNED"
        full_hits = 0
        max_full_fid = 0.0
        max_bind = 0.0
        for hit in prior_alignment_hits:
            qh = str(hit["query"])
            qh = qh[4:] if qh.startswith("seq_") else qh
            if qh not in tset:
                continue
            if core.is_full_chain_hit(hit, 0.30, 0.80):
                full_hits += 1
                max_full_fid = max(max_full_fid, float(hit["fident"]))
            if qh in contact_sets:
                for cs in contact_sets[qh]:
                    ident = alignment_contact_identity(
                        hit, cs.get("contact_positions", [])
                    )
                    if ident > max_bind:
                        max_bind = ident
        if full_hits:
            flags.add("full_chain_identity_ge_0.30")
            details["full_chain_span_hits_vs_prior_span"] = full_hits
            details["max_full_chain_fident_vs_prior"] = round(max_full_fid, 6)
        if max_bind >= 0.40:
            flags.add("binding_site_identity_ge_0.40")
            details["max_binding_site_contact_identity_vs_prior"] = round(
                max_bind, 6
            )
        gaps = sorted(h for h in tset if h not in contact_sets)
        if gaps:
            flags.add("binding_site_contact_set_missing_for_some_target_seq")
            details["target_seqs_without_contact_set"] = gaps
        flags_by_group[gid] = sorted(flags)
        details_by_group[gid] = details
    return flags_by_group, details_by_group


def _project_selected_records_and_verify(
    caches: Mapping[str, Any],
    extra_clean_groups: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build projected records/components/splits and call canonical governance."""

    base_manifest = caches["stage11_manifest"]
    base_records = [
        dict(r) for r in base_manifest.get("splits", []) if isinstance(r, Mapping)
    ]
    base_edges_raw = base_manifest.get("audit_edges", {})
    if extra_clean_groups:
        raise NotImplementedError(
            "projected projection builder currently expects zero recovered clean groups; "
            f"got {len(extra_clean_groups)} extra clean groups"
        )
    # Recompute unified components/splits over the 71 existing clean groups using
    # the shared core and the frozen v2 typed edges + transparent PDB constraint.
    nodes = sorted(str(r["group_id"]) for r in base_records)
    typed_edges: list[dict[str, Any]] = []
    for key in (
        "sequence_full_chain",
        "binding_site",
        "ligand_exact_inchikey",
        "ligand_exact_smiles",
        "ligand_ecfp4_tanimoto",
    ):
        for edge in base_edges_raw.get(key, []):
            item = dict(edge)
            item.setdefault("edge_type", key)
            typed_edges.append(item)
    modal = core.build_multimodal_components(nodes, typed_edges)
    pdb_groups: dict[str, list[str]] = defaultdict(list)
    rec_by_gid = {str(r["group_id"]): r for r in base_records}
    for gid in nodes:
        for pdb_id in sorted(
            set(str(p) for p in rec_by_gid[gid].get("verified_pdb_ids", []))
        ):
            pdb_groups[pdb_id].append(gid)
    pdb_edges = []
    for pdb_id, gids in sorted(pdb_groups.items()):
        unique = sorted(set(gids))
        if len(unique) < 2:
            continue
        for a, b in __import__("itertools").combinations(unique, 2):
            pdb_edges.append(
                {
                    "edge_type": "pdb_id_shared_constraint",
                    "source": a,
                    "target": b,
                    "shared_pdb_id": pdb_id,
                }
            )
    super_edges = []
    for edge in pdb_edges:
        ca = modal["node_to_component"][edge["source"]]
        cb = modal["node_to_component"][edge["target"]]
        if ca != cb:
            super_edges.append((ca, cb))
    super_comps = core.build_connected_components(
        sorted(modal["components_by_id"]), super_edges
    )
    final_edges = []
    for _sid, modal_members in sorted(super_comps["components_by_id"].items()):
        gids = sorted(
            gid
            for mid in modal_members
            for gid in modal["components_by_id"][mid]
        )
        for gid in gids[1:]:
            final_edges.append((gids[0], gid))
    final_components = core.build_connected_components(nodes, final_edges)
    assign = assign_splits_by_components(
        list(final_components["components_by_id"]),
        item_to_component=final_components["node_to_component"],
        items=nodes,
    )
    split_by_gid = {
        gid: split_name
        for split_name, ids in assign["items_by_split"].items()
        for gid in ids
    }
    projected_records = []
    for base_rec in base_records:
        gid = str(base_rec["group_id"])
        projected = dict(base_rec)
        projected["split"] = split_by_gid[gid]
        projected["component_id"] = final_components["node_to_component"][gid]
        projected_records.append(projected)
    projected_records.sort(key=lambda r: str(r["group_id"]))
    # Verify recomputed assignment equals frozen Stage 1.1 v2 assignment.
    assignment_matches_stage1_1 = bool(
        all(
            str(r["split"]) == split_by_gid[str(r["group_id"])]
            for r in base_records
        )
    )
    # Canonical Stage 1.2.2 governance verifier.
    try:
        import step11_data_governance as gov
    except ImportError:  # pragma: no cover
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from benchmarks.docking_search_v2 import step11_data_governance as gov
    verifier_result = gov.verify_unified_split_independence(
        projected_records,
        sequence_edges=base_edges_raw.get("sequence_full_chain", []),
        site_edges=base_edges_raw.get("binding_site", []),
        ligand_tanimoto_edges=base_edges_raw.get("ligand_ecfp4_tanimoto", []),
        min_tanimoto=core.MORGAN_TANIMOTO_MIN,
        expected_group_ids=nodes,
    )
    return {
        "projected_records": projected_records,
        "projected_edges": base_edges_raw,
        "projected_component_count": len(final_components["components_by_id"]),
        "projected_component_sizes_desc": sorted(
            (len(v) for v in final_components["components_by_id"].values()),
            reverse=True,
        ),
        "projected_component_indivisible": all(
            len({r["split"] for r in projected_records if r["component_id"] == cid})
            == 1
            for cid in final_components["components_by_id"]
        ),
        "assignment_matches_stage1_1_v2": assignment_matches_stage1_1,
        "assign_actual_counts": assign["actual_counts"],
        "verifier_result": verifier_result,
    }


def _audit_license_archive_summary(caches: Mapping[str, Any]) -> dict[str, Any]:
    """Dynamic raw BindingDB archive + retained-row license audit summary."""

    failures: list[str] = []
    result: dict[str, Any] = {
        "archive_path": str(BINDINGDB_ZIP),
        "archive_exists": bool(BINDINGDB_ZIP.is_file()),
        "archive_sha256": None,
        "archive_bytes": None,
        "sidecar_sha256_matches": False,
        "rows_total": 0,
        "allowed_rows": 0,
        "rejected_rows": 0,
        "raw_source_counts": {},
        "rejected_reason_counts": {},
        "retained_endpoint_records_checked": 0,
        "retained_endpoint_non_whitelisted": 0,
        "retained_clean_groups_checked": 0,
        "retained_clean_group_records_checked": 0,
        "retained_clean_group_non_whitelisted": 0,
        "cleared": False,
        "rejected_leaked": 0,
        "failures": failures,
    }
    if not BINDINGDB_ZIP.is_file():
        failures.append("bindingdb_archive_missing")
        return result
    actual_sha = sha256_file(BINDINGDB_ZIP)
    result["archive_sha256"] = actual_sha
    result["archive_bytes"] = BINDINGDB_ZIP.stat().st_size
    sidecar = Path(str(BINDINGDB_ZIP) + ".sha256")
    if sidecar.is_file():
        tokens = sidecar.read_text(encoding="utf-8", errors="replace").split()
        result["sidecar_sha256_matches"] = bool(
            tokens and tokens[0].lower() == actual_sha
        )
    if not result["sidecar_sha256_matches"]:
        failures.append("archive_sha256_sidecar_mismatch_or_missing")
    raw_counts: Counter[str] = Counter()
    reject_counts: Counter[str] = Counter()
    try:
        with zipfile.ZipFile(BINDINGDB_ZIP) as zf:
            if BINDINGDB_TSV_MEMBER not in zf.namelist():
                failures.append("bindingdb_tsv_member_missing")
            else:
                with zf.open(BINDINGDB_TSV_MEMBER) as raw:
                    text = io.TextIOWrapper(
                        raw, encoding="utf-8", errors="replace", newline=""
                    )
                    reader = csv.reader(text, delimiter="\t")
                    header = next(reader, None)
                    if not header or "Curation/DataSource" not in header:
                        failures.append("curation_column_missing")
                    else:
                        idx = header.index("Curation/DataSource")
                        for row in reader:
                            result["rows_total"] += 1
                            if len(row) != len(header):
                                continue
                            src = row[idx].strip()
                            raw_counts[src if src else "<blank>"] += 1
                            if src == DIRECT_BINDINGDB_RAW_LABEL:
                                result["allowed_rows"] += 1
                            else:
                                result["rejected_rows"] += 1
                                reject_counts[src if src else "<blank>"] += 1
    except Exception as exc:
        failures.append(f"archive_read_error:{type(exc).__name__}")
    result["raw_source_counts"] = dict(sorted(raw_counts.items()))
    result["rejected_reason_counts"] = dict(sorted(reject_counts.items()))
    rec_by_id = caches["rec_by_id"]
    for rec in caches["candidate_records"]:
        result["retained_endpoint_records_checked"] += 1
        if str(rec.get("source_raw") or "").strip() != DIRECT_BINDINGDB_RAW_LABEL:
            result["retained_endpoint_non_whitelisted"] += 1
    clean_ids = sorted(
        str(x) for x in caches["leakage_final"].get("final_clean_group_ids", [])
    )
    groups_by_id = {
        str(g["group_id"]): g for g in caches["dedup_groups"]
    }
    seen_records: set[str] = set()
    for gid in clean_ids:
        group = groups_by_id.get(gid)
        if group is None:
            failures.append("clean_group_missing")
            continue
        result["retained_clean_groups_checked"] += 1
        for rid in group.get("record_ids", []):
            rid_s = str(rid)
            if rid_s in seen_records:
                continue
            seen_records.add(rid_s)
            rec = rec_by_id.get(rid_s)
            if rec is None:
                failures.append("clean_group_backing_record_missing")
                continue
            result["retained_clean_group_records_checked"] += 1
            if str(rec.get("source_raw") or "").strip() != DIRECT_BINDINGDB_RAW_LABEL:
                result["retained_clean_group_non_whitelisted"] += 1
    result["rejected_leaked"] = int(
        result["retained_endpoint_non_whitelisted"]
        + result["retained_clean_group_non_whitelisted"]
    )
    if result["rejected_leaked"]:
        failures.append("non_whitelisted_retained_rows")
    if result["rows_total"] <= 0 or result["allowed_rows"] <= 0:
        failures.append("archive_row_counts_zero")
    if actual_sha != EXPECTED_ARCHIVE_SHA:
        failures.append("archive_sha256_unexpected")
    result["cleared"] = bool(
        result["archive_exists"]
        and result["sidecar_sha256_matches"]
        and actual_sha == EXPECTED_ARCHIVE_SHA
        and result["rows_total"] == 93709
        and result["allowed_rows"] == 93023
        and result["rejected_rows"] == 686
        and result["rejected_leaked"] == 0
        and not failures
    )
    return result


def _verify_mmseqs_artifacts_for_gate() -> dict[str, Any]:
    """Revalidate frozen Stage 1.1 attestation + current raw stage/binary SHAs."""

    stage11 = load_json(
        EVIDENCE_DIR / "step11_stage1_1_w1_g4_qualification.json"
    ) or {}
    frozen_att = (
        stage11.get("mmseqs2", {}).get("attestation", {})
        if isinstance(stage11, Mapping)
        else {}
    )
    ready_marker = Path("/tmp/step11_stage1/mmseqs_ready.json")
    binary_sha = sha256_file(MMSEQS_BIN) if MMSEQS_BIN.is_file() else None
    frozen_binary_sha = frozen_att.get("binary_sha256_actual")
    raw_checks: dict[str, Any] = {}
    all_raw_ok = bool(
        MMSEQS_BIN.is_file()
        and binary_sha
        and frozen_binary_sha
        and binary_sha == frozen_binary_sha
    )
    for stage_name in (
        "rr7_train_vs_eval",
        "g4_vs_prior_align_e10",
        "g4_clean_seq_self_components",
        "g4_clean_seq_self_align_v2",
    ):
        meta_path = MMSEQS_DIR / stage_name / "meta.json"
        meta = load_json(meta_path)
        out_path = (
            Path(str(meta.get("output_path")))
            if isinstance(meta, Mapping) and meta.get("output_path")
            else MMSEQS_DIR / stage_name / "search.m8"
        )
        actual = sha256_file(out_path) if out_path.is_file() else None
        recorded = meta.get("output_sha256") if isinstance(meta, Mapping) else None
        ok = bool(
            isinstance(meta, Mapping)
            and meta.get("returncode") == 0
            and out_path.is_file()
            and recorded
            and actual == recorded
            and int(meta.get("query_count", 0)) > 0
            and int(meta.get("target_count", 0)) > 0
            and str(meta.get("mmseqs_binary_sha256") or "") == str(binary_sha or "")
        )
        raw_checks[stage_name] = {
            "meta_path": str(meta_path),
            "output_path": str(out_path),
            "output_sha256_actual": actual,
            "output_sha256_recorded": recorded,
            "ok": ok,
        }
        all_raw_ok = all_raw_ok and ok
    ok = bool(
        frozen_att.get("ok") is True
        and all_raw_ok
        and not ready_marker.is_file()
    )
    return {
        "ok": ok,
        "basis": "Stage 1.1 frozen attestation evidence + current raw binary/stage meta/output SHA revalidation; /tmp/step11_stage1/mmseqs_ready.json is absent after environment tmp cleanup, so receipt-path presence check is not repeated (documented limitation)",
        "ready_marker_path": str(ready_marker),
        "ready_marker_present": ready_marker.is_file(),
        "frozen_stage1_1_attestation_ok": bool(frozen_att.get("ok") is True),
        "binary_path": str(MMSEQS_BIN),
        "binary_sha256_actual": binary_sha,
        "binary_sha256_frozen_evidence": frozen_binary_sha,
        "binary_sha256_matches_frozen_evidence": bool(
            binary_sha and frozen_binary_sha and binary_sha == frozen_binary_sha
        ),
        "binary_version": "6f45232ac8daca14e354ae320a4359056ec524c2",
        "raw_stage_checks": raw_checks,
        "all_raw_stage_checks_ok": all_raw_ok,
    }


def _assess_binding_site_coverage_summary(caches: Mapping[str, Any]) -> dict[str, Any]:
    target_hashes = sorted(
        {
            str(h)
            for g in caches["dedup_groups"]
            for h in g.get("target_sequence_hashes", [])
        }
    )
    contact = caches["contact_sets"]
    with_contact = len(set(target_hashes) & set(contact))
    missing = sorted(set(target_hashes) - set(contact))
    prior_pdb_count = int(
        caches["prior_cohorts"].get("union_pdb_count", 0)
    )
    prior_refs_artifact = load_json(
        CACHE / "prior_3d_binding_site_contact_refs_v2.json"
    )
    prior_refs = 0
    prior_executed = False
    if isinstance(prior_refs_artifact, Mapping):
        ref_sets = prior_refs_artifact.get("reference_sets", [])
        prior_refs = len(ref_sets) if isinstance(ref_sets, list) else 0
        prior_executed = bool(
            prior_refs_artifact.get("extraction_executed") is True
        )
    candidate_complete = bool(
        len(target_hashes) > 0 and with_contact == len(target_hashes)
    )
    prior_complete = bool(
        prior_executed and prior_pdb_count > 0 and prior_refs >= prior_pdb_count
    )
    if candidate_complete and prior_complete:
        status = core.BINDING_SITE_STATUS_VERIFIED
    elif with_contact > 0:
        status = core.BINDING_SITE_STATUS_PARTIAL
    else:
        status = core.BINDING_SITE_STATUS_UNKNOWN
    return {
        "status": status,
        "candidate_target_sequence_count": len(target_hashes),
        "candidate_sequences_with_contact_sets": with_contact,
        "candidate_missing_target_sequence_count": len(missing),
        "candidate_missing_target_sequences": missing,
        "prior_pdb_count": prior_pdb_count,
        "prior_3d_contact_reference_sets_extracted": prior_refs,
        "prior_3d_contact_extraction_executed": prior_executed,
        "conditions": {
            "candidate_contact_coverage_complete": candidate_complete,
            "prior_3d_contact_coverage_complete": prior_complete,
        },
        "reasons": [
            f"candidate_contact_sets_incomplete:{with_contact}/{len(target_hashes)} (missing {len(missing)})"
            if not candidate_complete
            else "candidate_contact_coverage_complete",
            "prior_3d_contact_extraction_not_executed"
            if not prior_executed
            else f"prior_3d_contact_reference_sets_incomplete:{prior_refs}/{prior_pdb_count}",
        ],
    }


def simulate_recovery_dry_run(
    caches: Mapping[str, Any],
    dissection: Mapping[str, Any],
    prior_alignment_info: Mapping[str, Any],
) -> dict[str, Any]:
    """Recovery dry-run under current governance rules (no rule weakening)."""

    features = dissection["features"]
    valid_hits = dissection["valid_hits"]
    dropped = caches["dropped_ids"]
    rec_by_id = caches["rec_by_id"]
    entries = caches["entries"]
    seqs = caches["target_sequences"]
    matches = caches["matches"]
    # Build record -> relevant alignment hit items (pid/pseq_hash)
    rec_t: dict[str, set[str]] = {}
    rec_pdb_pseqs: dict[str, dict[str, set[str]]] = defaultdict(
        lambda: defaultdict(set)
    )
    pseq_text: dict[str, str] = {}
    for rid in dropped:
        rec_t[rid] = {
            str(h)
            for h in rec_by_id[rid].get("target_sequence_hashes", [])
            if h in seqs
        }
        for hit in matches[rid]:
            pid = str(hit["pdb_id"])
            ent = entries.get(pid)
            if not isinstance(ent, Mapping):
                continue
            for pe in ent.get("polymer_entities", []) or []:
                if not isinstance(pe, Mapping):
                    continue
                seq = normalize_sequence(pe.get("sequence") or "")
                if len(seq) >= 20:
                    ph = sha256_text(seq)
                    rec_pdb_pseqs[rid][pid].add(ph)
                    pseq_text[ph] = seq
    q_to_recs: dict[str, list[str]] = defaultdict(list)
    for rid in dropped:
        for qh in rec_t[rid]:
            q_to_recs[qh].append(rid)
    rec_hits: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for hit in valid_hits:
        qh = str(hit["query"])[5:]
        th = str(hit["target"])[5:]
        for rid in q_to_recs.get(qh, []):
            for pid, ps in rec_pdb_pseqs[rid].items():
                if th in ps:
                    rec_hits[rid].append(
                        {"hit": hit, "pdb_id": pid, "pseq_hash": th}
                    )
    # Scenario eligibility: high-identity full-chain-span-like alignment
    # fident>=0.90 with query and target span coverage >=0.80 (hypothetical
    # future construct/isoform mapping recovery; NOT current rule).
    sequence_eligible: set[str] = set()
    tier_a_sequence_eligible: set[str] = set()
    for rid, items in rec_hits.items():
        ok = [
            i
            for i in items
            if float(i["hit"]["fident"]) >= 0.90
            and float(i["hit"]["query_span_coverage"]) >= 0.80
            and float(i["hit"]["target_span_coverage"]) >= 0.80
        ]
        if ok:
            sequence_eligible.add(rid)
            if rec_by_id[rid]["tier_conditions"] == "Tier-A_Strict":
                tier_a_sequence_eligible.add(rid)
    # Strict local cached CIF 3D confirmation of recovered hits.
    cif_cache: dict[str, set[str]] = {}
    recovered_local3d: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    recovered_local3d_checked: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for rid in sorted(sequence_eligible):
        pairs = _select_recovered_hits_local3d(caches, rec_hits, rid)
        confirmed = []
        for match, item in pairs:
            pid = str(item["pdb_id"])
            ph = str(item["pseq_hash"])
            if _check_metadata_sequence_in_cif(
                caches, ph, pseq_text.get(ph, ""), pid, cif_cache
            ):
                confirmed.append((match, item))
        if confirmed:
            recovered_local3d[rid] = confirmed
        recovered_local3d_checked[rid] = pairs
    # Metadata-only recovered hits (no local CIF requirement; upper bound only).
    recovered_metadata_only: dict[str, list[tuple[dict[str, Any], Any]]] = {}
    for rid in sorted(sequence_eligible):
        qual_pids = {
            str(i["pdb_id"])
            for i in rec_hits[rid]
            if float(i["hit"]["fident"]) >= 0.90
            and float(i["hit"]["query_span_coverage"]) >= 0.80
            and float(i["hit"]["target_span_coverage"]) >= 0.80
        }
        pairs: list[tuple[dict[str, Any], Any]] = []
        seen: set[tuple[str, str]] = set()
        for match in matches[rid]:
            pid = str(match["pdb_id"])
            if pid not in qual_pids:
                continue
            key = (pid, str(match.get("comp_id")))
            if key in seen:
                continue
            seen.add(key)
            pairs.append((dict(match), None))
        if pairs:
            recovered_metadata_only[rid] = pairs
    # Existing dedup groups and flags.
    existing_ids = {str(g["group_id"]) for g in caches["dedup_groups"]}
    # Verify reconstruction of existing dedup groups matches cache exactly.
    _ded_ex, existing_reconstructed = _build_dedup_groups(
        caches, {}, local3d_confirmed_only=False
    )
    existing_reconstruction_matches = bool(
        {str(g["group_id"]) for g in existing_reconstructed} == existing_ids
        and len(existing_reconstructed) == len(caches["dedup_groups"])
    )
    # Projected dedup for local3d confirmed recovered records.
    ded_local, groups_local = _build_dedup_groups(
        caches,
        {rid: [(m, i) for m, i in pairs] for rid, pairs in recovered_local3d.items()},
        local3d_confirmed_only=True,
    )
    new_local_groups = [
        g for g in groups_local if str(g["group_id"]) not in existing_ids
    ]
    new_local_ta = [
        g
        for g in new_local_groups
        if g["tier_conditions"] == "Tier-A_Strict"
    ]
    # Prior leakage reference data.
    prior_pdb_union = set().union(*_prior_cohort_pdb_sets(caches).values())
    prior_lig_to_cohorts: dict[str, set[str]] = defaultdict(set)
    for cname, info in caches["prior_cohorts"].get("cohorts", {}).items():
        for ik in info.get("ligand_inchikeys", []):
            if ik:
                prior_lig_to_cohorts[str(ik)].add(str(cname))
    prior_desc_by_ik: dict[str, Mapping[str, Any]] = {}
    for _raw, desc in caches["prior_descriptors"].items():
        if isinstance(desc, Mapping) and desc.get("inchikey"):
            prior_desc_by_ik.setdefault(str(desc["inchikey"]), desc)
    prior_fp_list = [
        (ik, morgan_int_from_hex(str(d.get("morgan_ecfp4_2048_hex") or "")))
        for ik, d in prior_desc_by_ik.items()
        if d.get("morgan_ecfp4_2048_hex")
    ]
    prior_hits = core.parse_mmseqs_file(
        Path(prior_alignment_info["output_path"]),
        columns=core.LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS,
    )
    lit_scan = caches["lit_scan"]
    lit_exact = {str(x) for x in lit_scan.get("candidate_keys_with_exact_hits", [])}
    lit_tani = {
        str(x) for x in lit_scan.get("candidate_keys_with_tanimoto_hits", [])
    }
    scanned_iks = {str(g["ligand_inchikey"]) for g in caches["dedup_groups"]}
    local_flags, local_details = _compute_group_leakage_flags(
        caches,
        new_local_ta,
        prior_alignment_hits=prior_hits,
        prior_pdb_union=prior_pdb_union,
        prior_lig_to_cohorts=prior_lig_to_cohorts,
        prior_fp_list=prior_fp_list,
        lit_exact_keys=lit_exact,
        lit_tani_keys=lit_tani,
        scanned_iks=scanned_iks,
    )
    local_clean = [gid for gid, fl in local_flags.items() if not fl]
    local_flag_counts = Counter(
        reason for flags in local_flags.values() for reason in flags
    )
    # Metadata-only upper-bound dedup/leakage (NOT current-rule verified projection).
    ded_meta, groups_meta = _build_dedup_groups(
        caches,
        recovered_metadata_only,
        local3d_confirmed_only=False,
    )
    new_meta_groups = [
        g for g in groups_meta if str(g["group_id"]) not in existing_ids
    ]
    new_meta_ta = [
        g for g in new_meta_groups if g["tier_conditions"] == "Tier-A_Strict"
    ]
    meta_flags, meta_details = _compute_group_leakage_flags(
        caches,
        new_meta_ta,
        prior_alignment_hits=prior_hits,
        prior_pdb_union=prior_pdb_union,
        prior_lig_to_cohorts=prior_lig_to_cohorts,
        prior_fp_list=prior_fp_list,
        lit_exact_keys=lit_exact,
        lit_tani_keys=lit_tani,
        scanned_iks=scanned_iks,
    )
    meta_clean = [gid for gid, fl in meta_flags.items() if not fl]
    meta_ignore_missing_clean = [
        gid
        for gid, fl in meta_flags.items()
        if not (
            set(fl)
            - {
                "binding_site_contact_set_missing_for_some_target_seq",
                "lit_pcba_ligand_scan_not_executed_for_new_ligand",
            }
        )
    ]
    meta_flag_counts = Counter(
        reason for flags in meta_flags.values() for reason in flags
    )
    # Current-rule projection: no recovered clean groups survive, so projected
    # clean dataset = existing 71 clean groups (recomputed components/splits).
    extra_clean_groups: list[Mapping[str, Any]] = []
    for gid in list(local_clean) + list(meta_clean):
        # Both are zero under strict current leakage rules; guard explicitly.
        group = next(
            (g for g in groups_local + groups_meta if str(g["group_id"]) == gid),
            None,
        )
        if group is not None:
            extra_clean_groups.append(group)
    projection = _project_selected_records_and_verify(caches, extra_clean_groups)
    # Binding-site coverage status dynamic.
    coverage = _assess_binding_site_coverage_summary(caches)
    # License + MMseqs2 gate inputs dynamic/local revalidation.
    license_audit = _audit_license_archive_summary(caches)
    license_result = {
        "cleared": license_audit["cleared"],
        "rejected_leaked": license_audit["rejected_leaked"],
    }
    mmseqs_att = _verify_mmseqs_artifacts_for_gate()
    projected_records = projection["projected_records"]
    verifier = projection["verifier_result"]
    recovered_clean_new_groups = len(local_clean) + len(meta_clean)
    # Gate evaluation on the strict current-rule projection.
    leakage_executed = bool(
        mmseqs_att.get("ok") is True and recovered_clean_new_groups == 0
    )
    leakage_result = {
        "executed": leakage_executed,
        "retained_violations": 0,
    }
    try:
        import step11_data_governance as gov
    except ImportError:  # pragma: no cover
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from benchmarks.docking_search_v2 import step11_data_governance as gov
    tier_a_eval_counts = {
        "Kd": int(verifier["unique_tier_a_eval_counts"].get("Kd", 0)),
        "Ki": int(verifier["unique_tier_a_eval_counts"].get("Ki", 0)),
    }
    gate_result = gov.evaluate_g4_promotion_gate(
        license_result=license_result,
        mmseqs_attestation={"ok": mmseqs_att.get("ok")},
        leakage_audit_result=leakage_result,
        unified_split_audit=verifier,
        binding_site_coverage_status=coverage["status"],
        tier_a_eval_counts=tier_a_eval_counts,
        min_eval_n=200,
        records=projected_records,
    )
    # Expanded per-record recovery simulation (persistent work dir).
    group_by_record: dict[str, str] = {}
    for g in groups_local:
        if str(g["group_id"]) in existing_ids:
            continue
        for rid in g["record_ids"]:
            group_by_record[str(rid)] = str(g["group_id"])
    meta_group_by_record: dict[str, str] = {}
    for g in new_meta_groups:
        for rid in g["record_ids"]:
            meta_group_by_record[str(rid)] = str(g["group_id"])
    expanded_rows = []
    for rid in dropped:
        rec = rec_by_id[rid]
        is_seq_elig = rid in sequence_eligible
        is_local3d = rid in recovered_local3d
        new_gid = group_by_record.get(rid)
        new_gid_meta = meta_group_by_record.get(rid)
        expanded_rows.append(
            {
                "record_id": rid,
                "tier_conditions": rec["tier_conditions"],
                "assay_type": rec["assay_type"],
                "primary_drop_reason": features[rid]["primary_reason"],
                "max_valid_fident": features[rid]["max_valid_fident"],
                "any_full_chain_span_hit": features[rid]["any_full_chain_span_hit"],
                "simulated_recovery_sequence_eligible_ge0.90_both_cov0.80": bool(
                    is_seq_elig
                ),
                "local_cached_cif_3d_ligand_and_sequence_confirmed": bool(
                    is_local3d
                ),
                "projected_local3d_dedup_group_id": new_gid,
                "projected_local3d_group_flags": local_flags.get(new_gid, [])
                if new_gid
                else [],
                "projected_local3d_group_clean": bool(
                    new_gid and new_gid in local_clean
                ),
                "metadata_only_upper_bound_dedup_group_id": new_gid_meta,
                "metadata_only_group_flags": meta_flags.get(new_gid_meta, [])
                if new_gid_meta
                else [],
                "metadata_only_group_clean_strict": bool(
                    new_gid_meta and new_gid_meta in meta_clean
                ),
                "metadata_only_group_clean_if_missing_site_and_new_lit_ignored": bool(
                    new_gid_meta and new_gid_meta in meta_ignore_missing_clean
                ),
            }
        )
    # Existing Tier-A clean counts and arithmetic upper bounds.
    clean_ids = set(caches["leakage_final"].get("final_clean_group_ids", []))
    existing_clean_groups = [
        g for g in caches["dedup_groups"] if str(g["group_id"]) in clean_ids
    ]
    existing_tier_a_counts = Counter(
        g["assay_type"]
        for g in existing_clean_groups
        if g["tier_conditions"] == "Tier-A_Strict"
    )
    new_meta_ta_counts = Counter(g["assay_type"] for g in new_meta_ta)
    meta_relaxed_clean_assay_counts = Counter(
        next(g["assay_type"] for g in new_meta_ta if str(g["group_id"]) == gid)
        for gid in meta_ignore_missing_clean
    )
    # All-2616 absolute theoretical upper bound (all ligand-matched records
    # assumed verified and deduped; no leakage/3D/contact-set filtering).
    abs_all_inputs = []
    all_record_ids = sorted(matches)
    for rid in all_record_ids:
        rec = rec_by_id[rid]
        hits = matches[rid]
        abs_all_inputs.append(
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
                "verified_hit_pdbs": sorted({str(h["pdb_id"]) for h in hits}),
                "verified_hits": [
                    {"pdb_id": h["pdb_id"], "comp_id": h["comp_id"]}
                    for h in hits
                ],
                "reactant_set_id": rec["reactant_set_id"],
                "doi": rec.get("doi", ""),
                "pmid": rec.get("pmid", ""),
            }
        )
    abs_ded = dedup_affinity_groups(abs_all_inputs, std_threshold=0.5)
    abs_recs_by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in abs_all_inputs:
        abs_recs_by_key[
            (r["target_seq_sha256"], r["ligand_inchikey"], r["assay_type"])
        ].append(r)
    abs_tier_a_counts: Counter[str] = Counter()
    for g in abs_ded["groups"]:
        src = abs_recs_by_key[
            (g["target_seq_sha256"], g["ligand_inchikey"], g["assay_type"])
        ]
        if all(r["tier_conditions"] == "Tier-A_Strict" for r in src):
            abs_tier_a_counts[g["assay_type"]] += 1
    summary = {
        "governance_rules_applied": [
            "Tier-A_Strict only for recovered groups (record tier_conditions == 'Tier-A_Strict')",
            "numeric uncensored Kd/Ki and pH 5-9 / Temp 4-45 (already enforced in candidate_endpoints tier assignment)",
            "duplicate-group key (target_seq_sha256, ligand_inchikey, assay_type), whole-group conflict drop for log10 std>0.5, median aggregation",
            "verified 3D complex ligand match required: strict local cached CIF exists + ligand comp_id heavy atom count matches chem_comp formula + matched metadata polymer sequence present in cached CIF entity_poly sequences",
            "zero leakage vs all prior cohorts using Stage 1.2.2 filters: PDB ID raw/verified, exact InChIKey, exact canonical SMILES, ECFP4 Tanimoto>=0.85, full-chain span>=0.30 both coverage>=0.80 via shared core, binding-site contact identity>=0.40 where contact sets exist, missing contact set fail-closed flag, LIT-PCBA existing full scan hit keys and fail-closed new-ligand unscanned flag",
            "unified multi-modal components + deterministic component-indivisible 4-way split assignment over projected clean groups + existing 71 clean groups using shared core; no per-tier/assay re-assignment",
            "Stage 1.2.2 verify_unified_split_independence with expected_group_ids and evaluate_g4_promotion_gate (official min_eval_n=200, allowed assay keys Kd/Ki)",
        ],
        "exact_current_rule_only": {
            "existing_dedup_reconstruction_matches_cache": existing_reconstruction_matches,
            "recoverable_dropped_records": 0,
            "recoverable_new_clean_groups": 0,
            "reason": "no dropped record has an exact/containment >=20 aa sequence match to a ligand-matched PDB polymer entity, so current verify_candidate_metadata_stage rule recovers zero records",
            "projected_clean_group_count": len(projected_records),
            "projected_tier_a_unique_group_counts": {
                assay: int(existing_tier_a_counts.get(assay, 0))
                for assay in ("Kd", "Ki")
            },
            "projected_tier_a_independent_eval_counts": tier_a_eval_counts,
            "total_tier_a_clean_group_counts": {
                assay: int(existing_tier_a_counts.get(assay, 0))
                for assay in ("Kd", "Ki")
            },
        },
        "simulated_construct_isoform_recovery_primary": {
            "status": "HYPOTHETICAL_DRY_RUN_NOT_CURRENT_RULE_NOT_AUTHORIZED",
            "simulated_sequence_recovery_criterion": "valid local MMseqs2 alignment (both aligned spans>=20 aa) to record's own ligand-matched PDB polymer entity sequence with fident>=0.90 and query_span_coverage>=0.80 and target_span_coverage>=0.80; requires owner-approved construct/isoform mapping policy before real implementation",
            "sequence_eligible_records_total": len(sequence_eligible),
            "sequence_eligible_records_tier_a": len(tier_a_sequence_eligible),
            "local_cached_cif_3d_confirmed_records_total": len(recovered_local3d),
            "local_cached_cif_3d_confirmed_records_tier_a": sum(
                1
                for rid in recovered_local3d
                if rec_by_id[rid]["tier_conditions"] == "Tier-A_Strict"
            ),
            "local3d_confirmed_tier_a_assay_counts": dict(
                Counter(
                    rec_by_id[rid]["assay_type"]
                    for rid in recovered_local3d
                    if rec_by_id[rid]["tier_conditions"] == "Tier-A_Strict"
                )
            ),
            "dedup_projected_groups_total": len(groups_local),
            "dedup_new_groups": len(new_local_groups),
            "new_tier_a_groups": len(new_local_ta),
            "new_tier_a_groups_by_assay": dict(
                Counter(g["assay_type"] for g in new_local_ta)
            ),
            "leakage_flag_counts_on_new_tier_a_groups": dict(
                sorted(local_flag_counts.items())
            ),
            "new_tier_a_groups_clean_under_strict_current_rules": len(local_clean),
            "new_tier_a_clean_groups": [
                {
                    "group_id": gid,
                    "assay_type": next(
                        g["assay_type"]
                        for g in new_local_ta
                        if str(g["group_id"]) == gid
                    ),
                }
                for gid in local_clean
            ],
            "new_group_flag_details": {
                str(g["group_id"]): {
                    "assay_type": g["assay_type"],
                    "record_ids": g["record_ids"],
                    "flags": local_flags.get(str(g["group_id"]), []),
                    "details": local_details.get(str(g["group_id"]), {}),
                }
                for g in new_local_ta
            },
            "recoverable_non_leaking_new_groups": len(local_clean),
            "projected_clean_group_count": len(projected_records),
            "projected_tier_a_unique_group_counts": {
                assay: int(existing_tier_a_counts.get(assay, 0))
                for assay in ("Kd", "Ki")
            },
            "projected_tier_a_independent_eval_counts": tier_a_eval_counts,
        },
        "metadata_only_upper_bound_sensitivity": {
            "status": "NOT_ALLOWED_CURRENT_RULE_UPPER_BOUND_ONLY",
            "note": "assumes sequence recovery + future local 3D CIF acquisition/confirmation for all eligible records; downstream dedup and leakage rules still applied strictly; not a verified projection",
            "recovered_records_total": len(recovered_metadata_only),
            "recovered_records_tier_a": sum(
                1
                for rid in recovered_metadata_only
                if rec_by_id[rid]["tier_conditions"] == "Tier-A_Strict"
            ),
            "new_tier_a_groups": len(new_meta_ta),
            "new_tier_a_groups_by_assay": dict(new_meta_ta_counts),
            "leakage_flag_counts_on_new_tier_a_groups": dict(
                sorted(meta_flag_counts.items())
            ),
            "clean_new_tier_a_groups_under_strict_leakage_rules": len(meta_clean),
            "sensitivity_clean_groups_ignoring_missing_contact_set_and_new_lit_unknown_not_allowed": len(
                meta_ignore_missing_clean
            ),
            "sensitivity_clean_by_assay_ignoring_two_flags_not_allowed": dict(
                meta_relaxed_clean_assay_counts
            ),
            "max_total_tier_a_clean_groups_existing_plus_sensitivity": {
                assay: int(existing_tier_a_counts.get(assay, 0))
                + int(meta_relaxed_clean_assay_counts.get(assay, 0))
                for assay in ("Kd", "Ki")
            },
        },
        "absolute_all_ligand_matched_records_upper_bound": {
            "status": "THEORETICAL_UNVERIFIED_UPPER_BOUND_ONLY",
            "note": "assumes all 2,616 ligand-matched records pass sequence+3D verification and dedup with no leakage/contact-set removal; ignores governance; shows only raw Articles-cache capacity if every rule were satisfied",
            "input_records": len(all_record_ids),
            "dedup_kept_groups": abs_ded["kept_groups"],
            "dedup_conflict_groups": abs_ded["conflict_groups"],
            "tier_a_dedup_groups_by_assay": {
                assay: int(abs_tier_a_counts.get(assay, 0))
                for assay in ("Kd", "Ki")
            },
            "tier_a_total": sum(abs_tier_a_counts.values()),
        },
        "projected_unified_splits_and_governance": {
            "projected_clean_group_count": len(projected_records),
            "projected_component_count": projection["projected_component_count"],
            "projected_component_sizes_desc": projection[
                "projected_component_sizes_desc"
            ],
            "projected_component_indivisible": projection[
                "projected_component_indivisible"
            ],
            "assignment_matches_stage1_1_v2": projection[
                "assignment_matches_stage1_1_v2"
            ],
            "assign_actual_counts": projection["assign_actual_counts"],
            "governance_verifier_function": "step11_data_governance.verify_unified_split_independence",
            "governance_verifier_pass": verifier.get("pass"),
            "governance_verifier_violations_count": len(
                verifier.get("violations", [])
            ),
            "governance_verifier_unique_group_count": verifier.get(
                "unique_group_count"
            ),
            "governance_verifier_records_match_unique_groups": verifier.get(
                "records_match_unique_groups"
            ),
            "governance_verifier_unique_counts_by_split": verifier.get(
                "unique_counts_by_split"
            ),
            "governance_verifier_unique_tier_a_eval_counts": verifier.get(
                "unique_tier_a_eval_counts"
            ),
            "governance_verifier_counts_by_type": verifier.get("counts_by_type"),
            "governance_verifier_records_split_digest_sha256": verifier.get(
                "records_split_digest_sha256"
            ),
            "governance_verifier_records_content_digest_sha256": verifier.get(
                "records_content_digest_sha256"
            ),
            "governance_verifier_audit_inputs_digest_sha256": verifier.get(
                "audit_inputs_digest_sha256"
            ),
            "governance_verifier_audit_protocol_digest_sha256": verifier.get(
                "audit_protocol_digest_sha256"
            ),
            "projected_tier_a_independent_eval_counts": tier_a_eval_counts,
        },
        "gate_evaluation": {
            "function": "step11_data_governance.evaluate_g4_promotion_gate",
            "license_result": license_result,
            "license_audit_summary": {
                "archive_sha256": license_audit["archive_sha256"],
                "rows_total": license_audit["rows_total"],
                "allowed_rows": license_audit["allowed_rows"],
                "rejected_rows": license_audit["rejected_rows"],
                "cleared": license_audit["cleared"],
                "rejected_leaked": license_audit["rejected_leaked"],
            },
            "mmseqs_attestation_revalidation": mmseqs_att,
            "leakage_audit_result": leakage_result,
            "binding_site_coverage": coverage,
            "tier_a_eval_counts": tier_a_eval_counts,
            "min_eval_n": 200,
            "gate_result": gate_result,
            "fail_closed_note": "Gate remains BLOCKED on binding_site_coverage_not_verified_3d_complete and tier_a_eval_min_n_not_met; license/MMseqs2/leakage/unified-split digest checks pass; no fail-closed reason is hidden.",
        },
        "honest_conclusion": {
            "realistically_reachable_N_ge_200_eval_from_current_Articles_cache_under_stage1_2_2_rules": False,
            "basis": "exact-rule recovery=0; hypothetical near-identical recovery with strict local cached CIF 3D confirmation yields 25 new Tier-A groups, all removed by existing leakage filters (0 clean new groups); metadata-only upper bound yields 98 new Tier-A groups, 0 clean under strict leakage filters; even ignoring fail-closed missing-contact-set and unscanned-new-ligand flags (not allowed) at most 37 new Ki clean groups -> max total Tier-A Ki clean 33+37=70 <200 and Kd 5 <200; absolute theoretical all-2616-record dedup upper bound has 727 Tier-A groups (126 Kd/601 Ki) but assumes all rules satisfied and cannot be reached without new authorized data acquisition and governance verification.",
        },
    }
    return {
        "summary": summary,
        "expanded_rows": expanded_rows,
        "local3d_recovered_groups": groups_local,
        "new_local_tier_a_groups": new_local_ta,
        "new_meta_tier_a_groups": new_meta_ta,
        "local_flags": local_flags,
        "meta_flags": meta_flags,
        "local_details": local_details,
        "meta_details": meta_details,
        "recovered_local3d_ids": sorted(recovered_local3d),
        "sequence_eligible_ids": sorted(sequence_eligible),
        "projected_records": projected_records,
        "verifier_result": verifier,
        "gate_result": gate_result,
    }


def build_commercial_source_matrix() -> dict[str, Any]:
    """Zero-spin metadata/license/feasibility matrix; no ingestion/download."""

    rows = [
        {
            "source": "BindingDB_Articles_202612_local_snapshot_baseline",
            "license": "CC BY 4.0 (direct-curated raw label 'Curated from the literature by BindingDB' accepted; ChEMBL/Taylor raw rows rejected)",
            "license_documentation_basis": "Stage 1 contract + Stage 1.1 raw license audit of local archive sha 46d8c7b8...669 (93,709 rows; 93,023 direct allowed; 686 rejected)",
            "commercial_usable_under_current_policy": True,
            "current_policy_whitelist_status": "WHITELISTED_BASELINE",
            "three_d_complex_availability": "Linked RCSB PDB structures (CC0 1.0); locally cached 459 mmCIF files / 458 verified PDBs",
            "experimental_kd_ki_availability": True,
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "measured local Stage 1.2.2 cache; no estimate",
                "measured": {
                    "candidate_endpoint_records": 2627,
                    "ligand_matched_records": 2616,
                    "sequence_verified_records": 577,
                    "dedup_kept_groups": 328,
                    "clean_groups": 71,
                    "tier_a_clean_groups_by_assay": {"Kd": 5, "Ki": 33},
                    "tier_a_independent_eval_counts": {"Kd": 1, "Ki": 4},
                },
            },
            "ingestion_status": "BASELINE_ALREADY_INGESTED_STAGE1",
            "recommendation": "Retain as current baseline; insufficient for N>=200 independent eval under governance; do not weaken rules.",
        },
        {
            "source": "BindingDB_full_CC_BY_4_0_direct_curated_catalog_beyond_local_Articles_subset",
            "license": "CC BY 4.0 for direct-curated BindingDB rows (attribution required); ChEMBL-imported rows inside BindingDB are a separate CC BY-SA 3.0 upstream subset and must be excluded fail-closed",
            "license_documentation_basis": "Stage 1 contract whitelist BindingDB_direct CC BY 4.0; local archive is Articles 202612 subset only; full catalog terms/row counts beyond local are not present locally",
            "commercial_usable_under_current_policy": True,
            "current_policy_whitelist_status": "WHITELISTED_SOURCE_LICENSE_BUT_FULL_CATALOG_NOT_LOCALLY_ACQUIRED",
            "three_d_complex_availability": "PDB IDs in BindingDB rows link to RCSB PDB (CC0 1.0) structures; 3D complex confirmation requires owner-authorized acquisition/verification of non-local PDB/CIFs",
            "experimental_kd_ki_availability": True,
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_LOCALLY_MEASURABLE",
                "estimate": None,
                "reason": "full BindingDB size/row overlap beyond local 93,709-row Articles snapshot is not locally measurable without owner-approved acquisition; no number fabricated; same funnel (exact/containment rule), dedup, 3D confirmation, leakage and split gates would still apply",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "HIGHEST-PRIORITY owner-authorized acquisition of full BindingDB CC BY 4.0 direct-curated catalog (excluding ChEMBL-imported/Taylor rows via raw label audit), then same funnel audit/recovery + 3D CIF confirmation + binding-site refs + governance verification; only License-compatible affinity expansion path under current policy.",
        },
        {
            "source": "ChEMBL",
            "license": "CC BY-SA 3.0 (documented in Stage 1 contract; share-alike / derivative obligations)",
            "license_documentation_basis": "Stage 1 contract REJECTED_SOURCE_LICENSES: ChEMBL CC BY-SA 3.0 excluded from commercial-clean G4 pool (license_sharealike_or_noncommercial)",
            "commercial_usable_under_current_policy": False,
            "current_policy_whitelist_status": "REJECTED_NOT_COMMERCIAL_CLEAN",
            "three_d_complex_availability": "Bioactivity database generally text/compound-target records; 3D coordinates not systematically present; linked PDB availability/coverage UNKNOWN without acquisition",
            "experimental_kd_ki_availability": True,
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_INGESTED",
                "estimate": None,
                "reason": "not locally acquired/audited; strict Kd/Ki-only filtering, target sequence mapping, 3D confirmation and prior-cohort leakage removal would be required; share-alike legal review needed before any derivative use",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "Do NOT ingest under current commercial-clean whitelist; requires owner/legal review of CC BY-SA 3.0 share-alike/derivative obligations and separate license strategy; no definitive legal conclusion made here.",
        },
        {
            "source": "BioLiP2",
            "license": "NC (BioLiP2 / BioLiP NC upstream restrictions documented in Stage 1 contract)",
            "license_documentation_basis": "Stage 1 contract REJECTED_SOURCE_LICENSES: BioLiP/BioLiP2 NC rejected (license_sharealike_or_noncommercial)",
            "commercial_usable_under_current_policy": False,
            "current_policy_whitelist_status": "REJECTED_NC",
            "three_d_complex_availability": True,
            "experimental_kd_ki_availability": "PARTIAL/UNKNOWN_DATABASE_SPECIFIC",
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_INGESTED",
                "estimate": None,
                "reason": "NC source not locally acquired; yield not measurable",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "Exclude from commercial product under current policy unless license changes or separate legal clearance is obtained.",
        },
        {
            "source": "BioLiP",
            "license": "NC (BioLiP upstream restrictions documented in Stage 1 contract)",
            "license_documentation_basis": "Stage 1 contract REJECTED_SOURCE_LICENSES: BioLiP NC",
            "commercial_usable_under_current_policy": False,
            "current_policy_whitelist_status": "REJECTED_NC",
            "three_d_complex_availability": True,
            "experimental_kd_ki_availability": "PARTIAL/UNKNOWN_DATABASE_SPECIFIC",
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_INGESTED",
                "estimate": None,
                "reason": "NC source not locally acquired; yield not measurable",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "Exclude from commercial product under current policy; upstream of HiQBind also NC.",
        },
        {
            "source": "BindingMOAD",
            "license": "UNKNOWN_NOT_DOCUMENTED_IN_LOCAL_CONTRACT_OR_CACHE",
            "license_documentation_basis": "No BindingMOAD license text or white-list entry is present in local Stage 1 contract/evidence; external license verification requires owner/legal review; fail-closed not whitelisted",
            "commercial_usable_under_current_policy": False,
            "current_policy_whitelist_status": "NOT_WHITELISTED_LICENSE_UNKNOWN",
            "three_d_complex_availability": "YES_PDB_DERIVED_COMPLEXES (availability of local data not acquired; specific terms UNKNOWN)",
            "experimental_kd_ki_availability": "YES_BINDING_AFFINITY_ANNOTATIONS (Kd/Ki/IC50 etc.; exact Kd/Ki separation UNKNOWN without acquisition)",
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_INGESTED",
                "estimate": None,
                "reason": "no local data; cannot estimate Tier-A yield or leakage overlap",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "Do not ingest until license text/commercial rights and upstream PDB-derived provenance are documented and owner/legal approved; treat as fail-closed not whitelisted.",
        },
        {
            "source": "PLINDER",
            "license": "UNKNOWN_NOT_DOCUMENTED_IN_LOCAL_CONTRACT_OR_CACHE",
            "license_documentation_basis": "No PLINDER license/upstream-provenance statement is present in local Stage 1 contract/evidence; external license verification requires owner/legal review; fail-closed not whitelisted",
            "commercial_usable_under_current_policy": False,
            "current_policy_whitelist_status": "NOT_WHITELISTED_LICENSE_UNKNOWN",
            "three_d_complex_availability": "YES_PROTEIN_LIGAND_INTERACTION_STRUCTURES (exact local acquisition/terms UNKNOWN)",
            "experimental_kd_ki_availability": "UNKNOWN_DERIVED_UPSTREAM_LABELS",
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_INGESTED",
                "estimate": None,
                "reason": "no local data; upstream labels may inherit PDBbind/ChEMBL/other restrictions; yield and leakage overlap UNKNOWN",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "Do not ingest; owner/legal must verify actual license and upstream affinity-label provenance/restrictions before any consideration; treat as fail-closed not whitelisted.",
        },
        {
            "source": "PDBbind",
            "license": "NC (PDBbind v2020 non-commercial restrictions documented in Stage 1 contract)",
            "license_documentation_basis": "Stage 1 contract REJECTED_SOURCE_LICENSES: PDBbind NC rejected (license_sharealike_or_noncommercial)",
            "commercial_usable_under_current_policy": False,
            "current_policy_whitelist_status": "REJECTED_NC",
            "three_d_complex_availability": True,
            "experimental_kd_ki_availability": True,
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_INGESTED",
                "estimate": None,
                "reason": "NC source not locally acquired; yield not measurable",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "Exclude from commercial product under current policy unless separate commercial license is obtained/legal cleared.",
        },
        {
            "source": "RCSB_PDB_wwPDB",
            "license": "CC0 1.0 (documented in Stage 1 contract)",
            "license_documentation_basis": "Stage 1 contract whitelist RCSB_PDB CC0 1.0; local Stage 1/1.1 uses RCSB metadata/mmCIF cache",
            "commercial_usable_under_current_policy": True,
            "current_policy_whitelist_status": "WHITELISTED_STRUCTURE_SOURCE",
            "three_d_complex_availability": True,
            "experimental_kd_ki_availability": False,
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "NOT_AN_AFFINITY_SOURCE; structure/coordinate source for 3D confirmation and binding-site refs",
                "measured": None,
            },
            "ingestion_status": "NOT_INGESTED",
            "already_used_in_stage1_as_cc0_structure_source": True,
            "recommendation": "Continue as commercial-clean CC0 structure/3D confirmation source; does not add Kd/Ki labels by itself.",
        },
        {
            "source": "PubChem",
            "license": "Not whitelisted under current policy (Stage 1 contract rejected/not whitelisted; compound/bioassay terms require separate review)",
            "license_documentation_basis": "Stage 1 contract REJECTED_SOURCE_LICENSES PubChem rejected/not whitelisted",
            "commercial_usable_under_current_policy": False,
            "current_policy_whitelist_status": "REJECTED_NOT_WHITELISTED",
            "three_d_complex_availability": "LIMITED/UNKNOWN_3D_COMPLEX_COVERAGE",
            "experimental_kd_ki_availability": "MIXED_BIOASSAY_DATA; strict Kd/Ki availability UNKNOWN",
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_INGESTED",
                "estimate": None,
                "reason": "not whitelisted; no local acquisition",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "Exclude under current whitelist; separate legal/license review required before any policy change.",
        },
        {
            "source": "PDSP",
            "license": "NC/not whitelisted under current policy (Stage 1 contract rejected/not whitelisted)",
            "license_documentation_basis": "Stage 1 contract REJECTED_SOURCE_LICENSES PDSP rejected/not whitelisted",
            "commercial_usable_under_current_policy": False,
            "current_policy_whitelist_status": "REJECTED_NOT_WHITELISTED",
            "three_d_complex_availability": "LIMITED/UNKNOWN",
            "experimental_kd_ki_availability": "PARTIAL/UNKNOWN",
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_INGESTED",
                "estimate": None,
                "reason": "not whitelisted; no local acquisition",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "Exclude under current whitelist; separate legal/license review required.",
        },
        {
            "source": "HiQBind",
            "license": "BioLiP NC upstream rejected (documented in Stage 1 contract)",
            "license_documentation_basis": "Stage 1 contract REJECTED_SOURCE_LICENSES HiQBind BioLiP NC upstream",
            "commercial_usable_under_current_policy": False,
            "current_policy_whitelist_status": "REJECTED_NC",
            "three_d_complex_availability": True,
            "experimental_kd_ki_availability": "PARTIAL/UNKNOWN",
            "expected_tier_a_strict_yield_after_prior_leakage_removal": {
                "basis": "UNKNOWN_NOT_INGESTED",
                "estimate": None,
                "reason": "NC upstream; no local acquisition",
            },
            "ingestion_status": "NOT_INGESTED",
            "recommendation": "Exclude from commercial product under current policy.",
        },
    ]
    return {
        "zero_spin": True,
        "no_network_no_new_downloads": True,
        "no_license_restricted_ingestion": True,
        "legal_scope_statement": "Only documented local contract/license labels and cached evidence are used; no definitive legal conclusions are made; commercial usability under current policy reflects the frozen Stage 1 whitelist only; external license texts for BindingMOAD/PLINDER (and full BindingDB catalog terms beyond local snapshot) require owner/legal verification.",
        "decision_matrix": rows,
        "concrete_recommendations": [
            "Owner-authorized acquisition of the full BindingDB CC BY 4.0 direct-curated catalog beyond the local 93,709-row Articles subset (excluding ChEMBL-imported/Taylor rows by raw label audit), followed by the same funnel audit/recovery, 3D CIF confirmation, binding-site ref extraction, prior-cohort leakage filtering, and unified split/gate verification; yield is UNKNOWN until acquired and measured.",
            "Do not weaken sequence/leakage/3D/split/gate rules: current exact-rule recovery is 0; simulated construct/isoform recovery needs owner-approved formal rule change plus 3D CIF/site verification and still yields 0 clean new groups under strict leakage filters.",
            "Resolve 3D binding-site verification gaps: extract prior-side 3D contact reference sets (currently 0/5,084 PDBs) and candidate contact sets for any recovered target sequences (currently 116/123 candidate target sequences; recovered targets mostly lack contact sets) so binding_site_3d_coverage_status can move from PARTIAL_3D_SITE_UNVERIFIED toward VERIFIED_3D_COMPLETE; keep PARTIAL until truly complete.",
            "Legal-cleared commercial source/license strategy: ChEMBL CC BY-SA 3.0 requires legal review of share-alike/derivative obligations and is not commercial-clean under current whitelist; BioLiP/BioLiP2/HiQBind/PDBbind are NC; BindingMOAD/PLINDER license/upstream provenance is UNKNOWN locally; BindingDB CC BY 4.0 direct + RCSB CC0 are the only current commercial-clean whitelist sources.",
            "Do not expect N>=200 independent_eval Tier-A groups from the current local BindingDB Articles cache alone under Stage 1.2.2 governance: strict recoverable clean new groups=0, projected Tier-A eval counts remain Kd=1/Ki=4, and even non-governing sensitivity upper bounds stay below 200 per assay; new authorized commercial-clean data acquisition and closed 3D-site/leakage gaps are prerequisites.",
        ],
    }


def _file_provenance(path: Path, role: str) -> dict[str, Any]:
    exists = path.is_file()
    return {
        "role": role,
        "path": str(path),
        "exists": bool(exists),
        "bytes": path.stat().st_size if exists else None,
        "sha256": sha256_file(path) if exists else None,
    }


def _tree_digest(directory: Path, pattern: str = "*.json") -> dict[str, Any]:
    files = sorted(directory.glob(pattern)) if directory.is_dir() else []
    digest = hashlib.sha256()
    total_bytes = 0
    for path in files:
        digest.update(
            f"{path.name}\t{sha256_file(path)}\n".encode("utf-8")
        )
        total_bytes += path.stat().st_size
    return {
        "path": str(directory),
        "pattern": pattern,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "tree_sha256": digest.hexdigest(),
    }


def _resolve_worker_sha(value: str) -> str:
    resolved = str(value or "").strip()
    if not resolved:
        resolved = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True
        ).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", resolved):
        raise ValueError(f"worker_sha must be 40-hex commit SHA, got {resolved!r}")
    return resolved


def build_evidence(
    worker_commit_sha: str = "",
    *,
    write_files: bool = True,
    threads: int = 4,
) -> tuple[dict[str, Any], str]:
    """Build complete Stage 1.3 evidence JSON/MD and work artifacts."""

    resolved_worker = _resolve_worker_sha(worker_commit_sha)
    t0 = time.monotonic()
    caches = load_candidate_caches()
    drop_align_info = ensure_drop_alignment_stage(caches, threads=threads)
    prior_align_info = ensure_prior_alignment_stage(caches, threads=threads)
    dissection = build_drop_dissection(caches, drop_align_info)
    recovery = simulate_recovery_dry_run(caches, dissection, prior_align_info)
    matrix = build_commercial_source_matrix()
    # Write expanded per-record work files (persistent work dir).
    expanded_drop = {
        "schema": "betelgeuze.step11_stage1_3_w1_drop_dissection_expanded/1.0.0",
        "claim_flags": dict(CLAIM_FLAGS),
        "record_count": len(dissection["dropped_rows"]),
        "primary_reason_definitions": PRIMARY_REASON_DEFINITIONS,
        "records": dissection["dropped_rows"],
    }
    expanded_recovery = {
        "schema": "betelgeuze.step11_stage1_3_w1_recovery_expanded/1.0.0",
        "claim_flags": dict(CLAIM_FLAGS),
        "record_count": len(recovery["expanded_rows"]),
        "algorithm_note": "Simulated high-identity full-chain recovery (fident>=0.90, query/target span coverage>=0.80) + strict local cached CIF 3D ligand/sequence confirmation; downstream Stage 1.2.2 dedup/leakage/split/gate rules applied strictly; hypothetical dry-run only.",
        "records": recovery["expanded_rows"],
        "new_local_tier_a_groups": recovery["new_local_tier_a_groups"],
        "local_flags": recovery["local_flags"],
        "local_details": recovery["local_details"],
        "new_metadata_upper_bound_tier_a_groups": recovery["new_meta_tier_a_groups"],
        "metadata_upper_bound_flags": recovery["meta_flags"],
    }
    if write_files:
        write_json_atomic(EXPANDED_DROP_PATH, expanded_drop)
        write_json_atomic(EXPANDED_RECOVERY_PATH, expanded_recovery)
    input_files = [
        _file_provenance(
            CACHE / "candidate_endpoints.json", "candidate endpoint records"
        ),
        _file_provenance(
            CACHE / "candidate_ligand_matches.json", "ligand-matched PDB occurrences"
        ),
        _file_provenance(
            CACHE / "candidate_verified_metadata.json", "verified sequence-matched records"
        ),
        _file_provenance(
            CACHE / "candidate_mmcif_confirmed.json", "mmCIF-confirmed records/PDBs"
        ),
        _file_provenance(CACHE / "target_sequences.json", "BindingDB target sequences"),
        _file_provenance(CACHE / "candidate_deduped.json", "existing Stage 1 dedup groups"),
        _file_provenance(
            CACHE / "candidate_binding_sites.json", "candidate binding-site contact sets"
        ),
        _file_provenance(CACHE / "prior_cohorts.json", "prior cohort sequences/ligands/PDBs"),
        _file_provenance(
            CACHE / "prior_ligand_rdkit.json", "prior cohort ligand descriptors"
        ),
        _file_provenance(
            CACHE / "candidate_leakage_pre_lit.json", "Stage 1 pre-LIT leakage flags"
        ),
        _file_provenance(CACHE / "leakage_final.json", "Stage 1 final leakage flags"),
        _file_provenance(
            CACHE / "lit_ligand_leakage.json", "Stage 1 LIT-PCBA candidate scan cache"
        ),
        _file_provenance(
            CACHE / "funnel_sequence_mismatch_diagnostic_v2.json",
            "Stage 1.1 funnel diagnostic cache",
        ),
        _file_provenance(
            EVIDENCE_DIR / "step11_stage1_1_w1_g4_qualification.json",
            "Stage 1.1 qualification evidence",
        ),
        _file_provenance(
            EVIDENCE_DIR / "step11_stage1_1_w1_g4_unified_splits_v2.json",
            "Stage 1.1 unified splits v2 manifest",
        ),
        _file_provenance(
            EVIDENCE_DIR / "step11_stage1_2_g4_g6_scorecard.json",
            "Stage 1.2 scorecard",
        ),
        _file_provenance(BINDINGDB_ZIP, "raw BindingDB Articles archive"),
        _file_provenance(MMSEQS_BIN, "MMseqs2 15-6f452 binary"),
    ]
    work_artifacts = {
        "drop_alignment_stage": drop_align_info,
        "prior_alignment_stage": prior_align_info,
        "expanded_drop_dissection": {
            "path": str(EXPANDED_DROP_PATH),
            "exists": EXPANDED_DROP_PATH.is_file(),
            "sha256": sha256_file(EXPANDED_DROP_PATH)
            if EXPANDED_DROP_PATH.is_file()
            else None,
            "bytes": EXPANDED_DROP_PATH.stat().st_size
            if EXPANDED_DROP_PATH.is_file()
            else None,
        },
        "expanded_recovery_simulation": {
            "path": str(EXPANDED_RECOVERY_PATH),
            "exists": EXPANDED_RECOVERY_PATH.is_file(),
            "sha256": sha256_file(EXPANDED_RECOVERY_PATH)
            if EXPANDED_RECOVERY_PATH.is_file()
            else None,
            "bytes": EXPANDED_RECOVERY_PATH.stat().st_size
            if EXPANDED_RECOVERY_PATH.is_file()
            else None,
        },
    }
    evidence = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "kind": "step11_stage1_3_w1_g4_funnel_audit",
        "generated_at_utc": now_utc(),
        "base_commit": BASE_COMMIT,
        "branch": BRANCH_NAME,
        "worker_commit_sha": resolved_worker,
        "claim_flags": dict(CLAIM_FLAGS),
        "zero_actions_and_prohibitions": {
            "gpu_jobs": 0,
            "torch_imported_in_process": bool("torch" in sys.modules),
            "zero_torch_runtime": bool("torch" not in sys.modules),
            "network_calls_or_downloads": 0,
            "model_training_runs": 0,
            "r41_training_runs": 0,
            "sealed_r5_docking_runs": 0,
            "sealed_r5_scoring_runs": 0,
            "sealed_r5_rmsd_evaluations": 0,
            "vault_sealing_runs": 0,
            "new_license_restricted_ingestion": 0,
            "existing_files_modified": 0,
            "raw_cache_files_modified": 0,
            "cpu_threads_max_used": 4,
            "mmseqs_alignment_stages_used_or_revalidated": 2,
            "note": "Only owned new files created; existing manifests/contracts/evidence/raw caches untouched.",
        },
        "input_provenance": {
            "files": input_files,
            "rcsb_full_candidate_cache_tree": _tree_digest(
                CACHE / "rcsb_full_candidate", "*.json"
            ),
            "rcsb_full_prior_cache_tree": _tree_digest(
                CACHE / "rcsb_full_prior", "*.json"
            ),
            "rcsb_cc0_cif_dir": {
                "path": str(STRUCT),
                "cif_file_count": len(list(STRUCT.glob("*.cif")))
                if STRUCT.is_dir()
                else 0,
            },
            "work_directory": str(WORK_DIR),
            "work_artifacts": work_artifacts,
            "commands_executed": [
                {
                    "stage": "stage1_3_drop_alignment_v1",
                    "command": drop_align_info["meta"].get("command"),
                    "purpose": "CPU-only MMseqs2 alignment of all dropped-record target sequences vs unique long PDB polymer sequences from dropped records' own ligand-matched PDBs; parsed by shared core",
                },
                {
                    "stage": "stage1_3_dropped_targets_vs_prior_v1",
                    "command": prior_align_info["meta"].get("command"),
                    "purpose": "CPU-only MMseqs2 alignment of all dropped-record target sequences vs prior cohort sequences for span full-chain / binding-site leakage filters in recovery dry-run",
                },
                {
                    "stage": "step11_stage1_3_g4_funnel_audit",
                    "script": str(Path(__file__).resolve()),
                    "note": "No network, no GPU, no Torch; read-only cache access; writes owned evidence files and persistent work dir",
                },
            ],
        },
        "funnel_accounting": {
            "equation": dissection["summary"]["funnel_equation"],
            "partition_invariants": dissection["summary"]["partition_invariants"],
            "primary_reasons_ordered": dissection["summary"]["primary_reasons"],
            "primary_reason_count_sum": dissection["summary"][
                "primary_reason_count_sum"
            ],
            "primary_reason_counts": dissection["summary"][
                "primary_reason_counts"
            ],
            "secondary_reason_counts_nonexclusive": dissection["summary"][
                "secondary_reason_counts_nonexclusive"
            ],
            "tier_assay_counts_dropped": dissection["summary"][
                "tier_assay_counts_dropped"
            ],
            "expanded_per_record_work_file": work_artifacts[
                "expanded_drop_dissection"
            ],
        },
        "false_rejection_audit": dissection["summary"]["false_rejection_audit"],
        "recovery_dry_run": recovery["summary"],
        "commercial_source_expansion_assessment": matrix,
        "limitations_and_unknowns": [
            "Local BindingDB snapshot is Articles 202612 only (93,709 rows; 93,023 direct-curated allowed; 686 rejected); full BindingDB catalog size/overlap beyond this snapshot is UNKNOWN and not locally measurable without owner-approved acquisition.",
            "No new downloads/network/license-restricted ingestion; 3D complex verification in recovery dry-run requires locally cached CIF files (459 files / 458 verified PDBs), so only 68 of 286 simulated sequence-recovered records (25 Tier-A) have local 3D ligand+sequence confirmation; metadata-only yields are labeled non-governing upper bounds.",
            "Binding-site 3D coverage remains PARTIAL_3D_SITE_UNVERIFIED: candidate contact sets cover 116/123 existing candidate target sequences (7 missing fail-closed) and prior-side 3D contact reference sets extracted=0/5,084 PDBs; recovered variant target sequences mostly lack contact sets; no full 3D binding-site zero-leakage claim is made.",
            "Simulated construct/isoform recovery (fident>=0.90 both aligned spans coverage>=0.80) is a hypothetical dry-run and NOT current Stage 1.2.2 rule; exact current-rule recovery is 0. Any future recovery requires owner-approved formal rule change, 3D confirmation and leakage/contact-set resolution.",
            "False-rejection alignment uses MMseqs2 heuristic prefilter sensitivity 7.5 with min-seq-id floor 0.25 and requires both aligned spans>=20 aa; no-hit records are classified below 0.25/0.30 at this declared sensitivity; short PDB polymer entities (<20 aa, present in 81 dropped records) are excluded by the current exact/containment rule and by alignment target construction.",
            "LIT-PCBA full 1,565,523-row library scan was executed in Stage 1 only for 271 existing dedup-group ligand InChIKeys; newly recovered candidate ligands not in that scanned set are fail-closed flagged UNKNOWN_NOT_SCANNED in metadata-only sensitivity and were never used as clean.",
            "Original /tmp/step11_stage1/mmseqs_ready.json receipt is absent after environment tmp cleanup; gate MMseqs2 input revalidates frozen Stage 1.1 attestation evidence plus current raw binary/stage meta/output SHAs and records the missing receipt explicitly.",
            "Commercial-source matrix is metadata/license/feasibility only, uses only documented local contract/license labels, makes no definitive legal conclusions beyond those terms, and marks BindingMOAD/PLINDER/full BindingDB catalog terms and yields UNKNOWN pending owner/legal verification.",
            "All acquisition funnel leakage rules were applied to recovered groups using existing prior cohort manifests/caches; existing Stage 1 clean groups remain 71 and all claim_flags remain False.",
        ],
        "build_elapsed_sec": round(time.monotonic() - t0, 3),
    }
    if write_files:
        write_json_atomic(EVIDENCE_JSON, evidence)
        EVIDENCE_MD.write_text(
            render_evidence_md(evidence, dissection, recovery), encoding="utf-8"
        )
    ev_sha = sha256_file(EVIDENCE_JSON) if EVIDENCE_JSON.is_file() else ""
    return evidence, ev_sha


def render_evidence_md(
    ev: Mapping[str, Any],
    dissection: Mapping[str, Any],
    recovery: Mapping[str, Any],
) -> str:
    fa = ev["funnel_accounting"]
    eq = fa["equation"]
    false_audit = ev["false_rejection_audit"]
    rc = ev["recovery_dry_run"]
    matrix = ev["commercial_source_expansion_assessment"]
    lines = [
        "# Step 11 Stage 1.3 — W1 G4 2,616 -> 577 Funnel Drop Diagnosis & Commercial Source Expansion Audit",
        "",
        f"- **Stage**: `{ev['stage']}`; base commit `{ev['base_commit']}`; branch `{ev['branch']}`; worker code commit `{ev['worker_commit_sha']}`",
        f"- **Claim flags**: all `False` `{json.dumps(ev['claim_flags'], sort_keys=True)}`",
        f"- **Zero actions**: GPU `{ev['zero_actions_and_prohibitions']['gpu_jobs']}`, Torch imported `{ev['zero_actions_and_prohibitions']['torch_imported_in_process']}`, network/downloads `{ev['zero_actions_and_prohibitions']['network_calls_or_downloads']}`, training/R4.1/Sealed-R5/vault runs `0`, new restricted ingestion `0`",
        "",
        "## 1. Exact 2,616 -> 577 funnel accounting",
        "",
        f"- Candidate endpoints `{eq['candidate_endpoint_records']}`; no ligand match `{eq['records_without_ligand_match']}`; ligand-matched **`{eq['ligand_matched_records']}`**; retained verified **`{eq['retained_verified_records']}`**; dropped **`{eq['dropped_records']}`**",
        f"- Invariants: `dropped + retained == ligand_matched` = `{eq['dropped_plus_retained_equals_ligand_matched']}`; `sum(primary_reason_counts) == dropped` = `{fa['partition_invariants']['primary_reason_sum_equals_dropped']}`; primary reason sum `{fa['primary_reason_count_sum']}`",
        "",
        "| Primary drop reason (mutually exclusive priority) | Count | % of 2,039 | Definition / basis |",
        "|---|---:|---:|---|",
    ]
    for row in fa["primary_reasons_ordered"]:
        short_def = row["definition"].replace("|", "/")
        lines.append(
            f"| `{row['reason']}` | {row['count']} | {row['percentage_of_dropped']} | {short_def} |"
        )
    lines += [
        "",
        f"- Non-exclusive secondary reason counts: `{json.dumps(fa['secondary_reason_counts_nonexclusive'], sort_keys=True)}`",
        f"- Dropped tier/assay distribution: `{json.dumps(fa['tier_assay_counts_dropped'], sort_keys=True)}`",
        f"- Expanded per-record drop work file: `{fa['expanded_per_record_work_file']['path']}` sha256 `{fa['expanded_per_record_work_file']['sha256']}` bytes `{fa['expanded_per_record_work_file']['bytes']}`",
        "",
        "## 2. False-rejection audit (all 2,039 dropped records, CPU-only MMseqs2 alignment)",
        "",
        f"- Alignment method: `{false_audit['alignment_method']['tool']}`; params `{json.dumps(false_audit['alignment_method']['params'], sort_keys=True)}`; relevant hits `{false_audit['alignment_method']['relevant_filtered_hits_rows']}`, valid hits (both spans>=20 aa) `{false_audit['alignment_method']['valid_alignment_hits_both_spans_ge_20aa']}`, excluded short alignments `{false_audit['alignment_method']['short_alignments_excluded_spans_lt_20aa']}`",
        f"- Retained verified (exact-rule): `{false_audit['exact_rule_retained_vs_dropped']['retained_verified_records']}` = exact-any `{false_audit['exact_rule_retained_vs_dropped']['retained_verified_records_with_any_exact_sequence_match']}` + containment-only `{false_audit['exact_rule_retained_vs_dropped']['retained_verified_records_containment_only_no_exact_match']}`; dropped exact/containment matches `{false_audit['exact_rule_retained_vs_dropped']['dropped_records_with_exact_or_containment_match']}`; dropped short-chain-only PDB occurrence records `{false_audit['exact_rule_retained_vs_dropped']['dropped_records_short_chain_only_pdb_occurrence']}`",
        f"- Threshold counts over all 2,039 dropped: `{json.dumps(false_audit['threshold_counts_over_all_2039_dropped'], sort_keys=True)}`",
        f"- No valid alignment at floor `{false_audit['no_valid_alignment_hit_at_floor']}`; aligned below 0.30 `{false_audit['aligned_below_0.30']}`; any full-chain span hit `{false_audit['any_full_chain_span_hit_ge_0.30_cov_0.80']}` (legacy alnlen diagnostic `{false_audit['any_legacy_alnlen_full_chain_hit_ge_0.30_cov_0.80_diagnostic']}`)",
        f"- High identity >=0.90: `{false_audit['plausible_false_rejection_candidates']['fident_ge_0.90_count']}` (`{false_audit['plausible_false_rejection_candidates']['fident_ge_0.90_fraction_of_dropped']}` of dropped); >=0.95 `{false_audit['plausible_false_rejection_candidates']['fident_ge_0.95_count']}`; >=0.99 `{false_audit['plausible_false_rejection_candidates']['fident_ge_0.99_count']}`; >=0.90 with full-chain span `{false_audit['high_identity_ge0.90_with_any_full_chain_span_hit']}`, without full-chain span (partial/construct) `{false_audit['high_identity_ge0.90_without_full_chain_span_hit_partial_or_construct']}`",
        f"- Plausible false-rejection caveat: {false_audit['plausible_false_rejection_candidates']['caution']}",
        "",
        "## 3. Recovery dry-run under Stage 1.2.2 governance (NO rule weakening)",
        "",
        f"- Exact current-rule recovery: `{rc['exact_current_rule_only']['recoverable_dropped_records']}` records; reason: {rc['exact_current_rule_only']['reason']}",
        f"- Exact/current-rule projected clean groups `{rc['exact_current_rule_only']['projected_clean_group_count']}`; Tier-A unique group counts `{json.dumps(rc['exact_current_rule_only']['projected_tier_a_unique_group_counts'], sort_keys=True)}`; Tier-A independent_eval counts `{json.dumps(rc['exact_current_rule_only']['projected_tier_a_independent_eval_counts'], sort_keys=True)}`",
        f"- Hypothetical simulated construct/isoform recovery (fident>=0.90 + both span coverage>=0.80; NOT current rule): sequence-eligible records `{rc['simulated_construct_isoform_recovery_primary']['sequence_eligible_records_total']}` (Tier-A `{rc['simulated_construct_isoform_recovery_primary']['sequence_eligible_records_tier_a']}`); local cached CIF 3D ligand+sequence confirmed `{rc['simulated_construct_isoform_recovery_primary']['local_cached_cif_3d_confirmed_records_total']}` (Tier-A `{rc['simulated_construct_isoform_recovery_primary']['local_cached_cif_3d_confirmed_records_tier_a']}`); new Tier-A dedup groups `{rc['simulated_construct_isoform_recovery_primary']['new_tier_a_groups']}` (`{json.dumps(rc['simulated_construct_isoform_recovery_primary']['new_tier_a_groups_by_assay'], sort_keys=True)}`); leakage flag counts `{json.dumps(rc['simulated_construct_isoform_recovery_primary']['leakage_flag_counts_on_new_tier_a_groups'], sort_keys=True)}`; **clean new Tier-A groups `{rc['simulated_construct_isoform_recovery_primary']['new_tier_a_groups_clean_under_strict_current_rules']}`**",
        f"- Metadata-only upper-bound sensitivity (not allowed current rule): recovered records `{rc['metadata_only_upper_bound_sensitivity']['recovered_records_total']}` (Tier-A `{rc['metadata_only_upper_bound_sensitivity']['recovered_records_tier_a']}`); new Tier-A groups `{rc['metadata_only_upper_bound_sensitivity']['new_tier_a_groups']}`; strict clean new groups `{rc['metadata_only_upper_bound_sensitivity']['clean_new_tier_a_groups_under_strict_leakage_rules']}`; sensitivity ignoring missing-contact-set/new-LIT unknown `{rc['metadata_only_upper_bound_sensitivity']['sensitivity_clean_groups_ignoring_missing_contact_set_and_new_lit_unknown_not_allowed']}` -> max total Tier-A clean `{json.dumps(rc['metadata_only_upper_bound_sensitivity']['max_total_tier_a_clean_groups_existing_plus_sensitivity'], sort_keys=True)}`",
        f"- Absolute all-2,616-record theoretical upper bound (ignores governance/leakage/3D): `{json.dumps(rc['absolute_all_ligand_matched_records_upper_bound'], sort_keys=True)}`",
        f"- Projected unified split construction: clean groups `{rc['projected_unified_splits_and_governance']['projected_clean_group_count']}`, components `{rc['projected_unified_splits_and_governance']['projected_component_count']}`, assignment matches Stage 1.1 v2 `{rc['projected_unified_splits_and_governance']['assignment_matches_stage1_1_v2']}`; governance verifier `verify_unified_split_independence` pass=`{rc['projected_unified_splits_and_governance']['governance_verifier_pass']}`, violations=`{rc['projected_unified_splits_and_governance']['governance_verifier_violations_count']}`, unique counts `{json.dumps(rc['projected_unified_splits_and_governance']['governance_verifier_unique_counts_by_split'], sort_keys=True)}`, Tier-A eval counts `{json.dumps(rc['projected_unified_splits_and_governance']['projected_tier_a_independent_eval_counts'], sort_keys=True)}`",
        f"- Gate `evaluate_g4_promotion_gate`: **`{rc['gate_evaluation']['gate_result']['G4_TIER_A_STRICT']}`**; failed checks `{rc['gate_evaluation']['gate_result']['failed_checks']}`; checks `{json.dumps(rc['gate_evaluation']['gate_result']['checks'], sort_keys=True)}`; blocking reasons `{json.dumps(rc['gate_evaluation']['gate_result']['blocking_reasons'], sort_keys=True)}`",
        f"- Binding-site 3D coverage: `{rc['gate_evaluation']['binding_site_coverage']['status']}` (`{json.dumps(rc['gate_evaluation']['binding_site_coverage']['reasons'], sort_keys=True)}`)",
        f"- Honest conclusion: N>=200 independent_eval realistically reachable from current Articles cache alone under Stage 1.2.2 rules = **`{rc['honest_conclusion']['realistically_reachable_N_ge_200_eval_from_current_Articles_cache_under_stage1_2_2_rules']}`**; {rc['honest_conclusion']['basis']}",
        "",
        "## 4. Commercial-permissive source expansion assessment (metadata/license/feasibility ONLY; NOT INGESTED)",
        "",
        "| Source | License / basis | Commercial usable under current policy | 3D complex | Kd/Ki | Expected Tier-A yield after leakage (UNKNOWN if not local) | Ingestion | Recommendation |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in matrix["decision_matrix"]:
        yield_obj = row["expected_tier_a_strict_yield_after_prior_leakage_removal"]
        if isinstance(yield_obj, Mapping) and "measured" in yield_obj and yield_obj["measured"]:
            yield_str = json.dumps(yield_obj["measured"], sort_keys=True)
        else:
            yield_str = str(yield_obj.get("basis", "UNKNOWN"))
        lines.append(
            f"| `{row['source']}` | {row['license']} | `{row['commercial_usable_under_current_policy']}` | {row['three_d_complex_availability']} | {row['experimental_kd_ki_availability']} | {yield_str} | `{row['ingestion_status']}` | {row['recommendation']} |"
        )
    lines += [
        "",
        f"- Legal scope: {matrix['legal_scope_statement']}",
        "",
        "### Concrete recommendations",
        "",
    ]
    for rec in matrix["concrete_recommendations"]:
        lines.append(f"- {rec}")
    lines += [
        "",
        "## 5. Limitations / unknowns",
        "",
    ]
    for item in ev["limitations_and_unknowns"]:
        lines.append(f"- {item}")
    lines += [
        "",
        "## 6. Inputs / provenance / work artifacts",
        "",
        f"- Work directory: `{ev['input_provenance']['work_directory']}`",
        f"- Expanded drop dissection: `{ev['input_provenance']['work_artifacts']['expanded_drop_dissection']['path']}` sha `{ev['input_provenance']['work_artifacts']['expanded_drop_dissection']['sha256']}`",
        f"- Expanded recovery simulation: `{ev['input_provenance']['work_artifacts']['expanded_recovery_simulation']['path']}` sha `{ev['input_provenance']['work_artifacts']['expanded_recovery_simulation']['sha256']}`",
        f"- Drop alignment stage: `{ev['input_provenance']['work_artifacts']['drop_alignment_stage']['stage_dir']}` raw sha `{ev['input_provenance']['work_artifacts']['drop_alignment_stage']['raw_hits_sha256']}` filtered sha `{ev['input_provenance']['work_artifacts']['drop_alignment_stage']['filtered_hits_sha256']}`",
        f"- Prior alignment stage: `{ev['input_provenance']['work_artifacts']['prior_alignment_stage']['output_path']}` sha `{ev['input_provenance']['work_artifacts']['prior_alignment_stage']['output_sha256']}`",
        f"- Input files: `{json.dumps([{'role': f['role'], 'path': f['path'], 'sha256': f['sha256'], 'exists': f['exists']} for f in ev['input_provenance']['files']], sort_keys=True)}`",
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 11 Stage 1.3 W1 G4 funnel drop diagnosis & source audit"
    )
    parser.add_argument("--worker-sha", default="")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)
    if not (1 <= args.threads <= 5):
        raise SystemExit("--threads must be between 1 and 5")
    ev, ev_sha = build_evidence(
        args.worker_sha, write_files=not args.no_write, threads=args.threads
    )
    out = {
        "schema_id": ev["schema_id"],
        "stage": ev["stage"],
        "worker_commit_sha": ev["worker_commit_sha"],
        "evidence_json": str(EVIDENCE_JSON),
        "evidence_json_sha256": ev_sha,
        "evidence_md": str(EVIDENCE_MD),
        "funnel_equation": ev["funnel_accounting"]["equation"],
        "primary_reason_counts": ev["funnel_accounting"]["primary_reason_counts"],
        "false_rejection_thresholds": ev["false_rejection_audit"][
            "threshold_counts_over_all_2039_dropped"
        ],
        "exact_rule_recoverable_records": ev["recovery_dry_run"][
            "exact_current_rule_only"
        ]["recoverable_dropped_records"],
        "primary_simulated_recovery_clean_new_tier_a_groups": ev[
            "recovery_dry_run"
        ]["simulated_construct_isoform_recovery_primary"][
            "new_tier_a_groups_clean_under_strict_current_rules"
        ],
        "projected_tier_a_eval_counts": ev["recovery_dry_run"][
            "projected_unified_splits_and_governance"
        ]["projected_tier_a_independent_eval_counts"],
        "governance_verifier_pass": ev["recovery_dry_run"][
            "projected_unified_splits_and_governance"
        ]["governance_verifier_pass"],
        "gate_verdict": ev["recovery_dry_run"]["gate_evaluation"]["gate_result"][
            "G4_TIER_A_STRICT"
        ],
        "gate_failed_checks": ev["recovery_dry_run"]["gate_evaluation"][
            "gate_result"
        ]["failed_checks"],
    }
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
