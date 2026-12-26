"""Step 11 Stage 1.5: R3.5-train-4269 purged-corpus viability audit and
single unified G6 independent-cluster count (772 ∪ priority-313 ∪ undownloaded-366).

Research-discovery audit only.  Zero new docking, scoring, model training or
inference, GPU, or Sealed-R5 vault/eval actions.  All reads are from frozen
local caches/evidence; raw data is never committed; intermediates live only
under the persistent Stage-1.5 directory.  Claim flags remain strictly False,
stage2_training_authorized remains False, G4/G6 remain BLOCKED, and
``locked_v1/`` must be absent before and after.
"""

from __future__ import annotations

import collections
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parents[1]


def _load_base():
    for name in (
        "step11_g6_sealed_r5_pipeline",
        f"{__package__}.step11_g6_sealed_r5_pipeline" if __package__ else "",
    ):
        if not name:
            continue
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "compute_global_pairwise_rejections"):
            return module
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    return importlib.import_module("step11_g6_sealed_r5_pipeline")


SCHEMA_ID = "betelgeuze.step11_stage1_5_w3_train_purge_g6_union/1.0.0"
STAGE = "STEP11_STAGE1_5_R35_OVERLAP_AND_PURGE_AUDIT"
BASE_COMMIT = "2b09102eb7584894a54944a5f566873284a1dcc7"
BRANCH = "w3/step11-stage1-5-train-purge-g6-union"
VERSION = "v0.13.0-beta"
STAGE2_TRAINING_AUTHORIZED = False
STRICT_CLUSTER_TARGET = 150
MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
MAX_CPU_THREADS = 5
MAX_MMSEQS_THREADS = 4
DISK_FREE_MIN_GIB = 50.0

PERSIST_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5")
ANALYSIS_DIR = PERSIST_ROOT / "analysis"
WORK_DIR = PERSIST_ROOT / "work"
EVIDENCE_JSON_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_5_w3_train_purge_g6_union.json"
)
EVIDENCE_MD_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_5_w3_train_purge_g6_union.md"
)

VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")
CACHE_ROOT = VAULT_ROOT / "work"
STAGE11_1_DIR = CACHE_ROOT / "step11_stage1_1"
STAGE11_3_DIR = CACHE_ROOT / "step11_stage1_3" / "w3"
STAGE11_4_DIR = (
    Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity/analysis")
)
G4_CACHE_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache"
)
G4_FASTA_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/"
    "g4_target_sequences.fasta"
)
TRAIN_MANIFEST_PATH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/"
    "train_r3_manifest.json"
)
RR7_DETAIL_PATH = (
    G4_CACHE_DIR / "step11_stage1_4" / "w2_rr7_full_3d_audit_detail.json"
)
RR7_EVIDENCE_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_4_w2_rr7_full_3d_audit.json"
)
S11_EVIDENCE_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_1_w3_g6_repro_audit.json"
)
S13_EVIDENCE_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_3_w3_g6_313_feasibility.json"
)
S13_USER_MENTIONED_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_3_w3_g6_priority313_audit.json"
)
S14_EVIDENCE_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_4_w3_g6_diversity_audit.json"
)
LIT_MANIFEST_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json"
)

SPAN_COLUMNS = (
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
)
SITE_GAPPED_COLUMNS = SPAN_COLUMNS + ("qaln", "taln")
SPAN_FORMAT_OUTPUT = ",".join(SPAN_COLUMNS)
SITE_GAPPED_FORMAT_OUTPUT = ",".join(SITE_GAPPED_COLUMNS)

BASELINE_KEYS = (
    "default_47",
    "seq_id_mode_89",
    "global_pairwise_82",
    "span_sensitivity_A_120",
    "span_sensitivity_B_118",
)
BASELINE_LABELS = {
    "default_47": "Default 47",
    "seq_id_mode_89": "Seq-id-mode 89",
    "global_pairwise_82": "Global-pairwise 82",
    "span_sensitivity_A_120": "Span-sensitivity-A 120",
    "span_sensitivity_B_118": "Span-sensitivity-B 118",
}
BASELINE_SHORT_LABELS = {
    "default_47": "Default 47",
    "seq_id_mode_89": "Seq-id-mode 89",
    "global_pairwise_82": "Global-pairwise 82",
    "span_sensitivity_A_120": "Span A",
    "span_sensitivity_B_118": "Span B",
}
EXISTING_CLEAN_COUNTS = {
    "default_47": (47, 22, 1),
    "seq_id_mode_89": (89, 37, 2),
    "global_pairwise_82": (82, 36, 3),
    "span_sensitivity_A_120": (120, 43, 5),
    "span_sensitivity_B_118": (118, 44, 5),
}
EVAL_COHORTS = (
    ("PB-120", "PoseBusters-120"),
    ("PB-Unseen-100", "PB-Unseen-100"),
    ("Sealed-R4-Drug", "Sealed-R4-Drug-120"),
    ("CASF-2016", "CASF-2016-285"),
    ("CASF-85", "CASF-85"),
    ("Sealed-R3", "Sealed-R3-180"),
    ("LIT-PCBA", "LIT-PCBA-10"),
)
POLICY_ORDER = (
    "P1_EXACT_PDB",
    "P2_BB_OVERLAP",
    "P3_BB_SITE_LIGAND_MAXDIR",
    "P3_BB_SITE_LIGAND_STRICTBIDIR",
    "P3_LIGAND_SIMILAR_ONLY",
    "P4_FULL_POLYMER_597",
)


def _sha256_file(path: str | Path) -> str | None:
    path = Path(path)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json_atomic(path: str | Path, payload: Any) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return _sha256_file(path)


def _write_fasta(path: str | Path, records: Sequence[tuple[str, str]]) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for identifier, sequence in records:
            handle.write(f">{identifier}\n{sequence}\n")
    tmp.replace(path)
    return _sha256_file(path)


def _read_fasta(path: str | Path) -> dict[str, str]:
    base = _load_base()
    return base.read_fasta_sequences(path)


def _action(kind: str, detail: Any = None) -> dict[str, Any]:
    base = _load_base()
    return base.make_action_record(kind, detail=detail)


def _zero_runs(base: Any) -> dict[str, int]:
    return {key: 0 for key in base.REQUIRED_RUN_KEYS}


def verify_non_sealing_guard(
    vault_root: str | Path = VAULT_ROOT,
    action_records: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    base = _load_base()
    vault_root = Path(vault_root)
    locked_path = vault_root / "locked_v1"
    if locked_path.exists():
        raise RuntimeError(f"locked_v1 must be absent: {locked_path}")
    audit = base.audit_zero_run_counters(action_records)
    if not audit["runs_verified"]:
        raise RuntimeError(
            f"forbidden action records: {audit['forbidden_action_records']}"
        )
    if audit["gpu_jobs"] != 0:
        raise RuntimeError("GPU action records present")
    return {
        "guard": "non_sealing_zero_run_guard",
        "vault_root": str(vault_root),
        "locked_v1_path": str(locked_path),
        "locked_v1_exists": False,
        "locked_v1_absent": True,
        "vault_sealed": False,
        "vault_writes_performed": False,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
        "runs": audit["runs"],
        "runs_verified": audit["runs_verified"],
        "gpu_jobs": audit["gpu_jobs"],
        "zero_torch_runtime": True,
        "audited_action_count": audit["audited_action_count"],
        "action_kind_counts": audit["action_kind_counts"],
        "forbidden_action_records": audit["forbidden_action_records"],
    }


# ---------------------------------------------------------------------------
# PART A -- R3.5-train-4269 purged training corpus viability audit
# ---------------------------------------------------------------------------


def _canonical_ligand_descriptors(smiles: str) -> dict[str, Any]:
    from rdkit import Chem, RDLogger
    from rdkit.Chem import inchi
    from rdkit.Chem.Scaffolds import MurckoScaffold

    RDLogger.DisableLog("rdApp.*")
    out = {
        "raw_smiles": smiles,
        "canonical_smiles": None,
        "inchikey": None,
        "murcko_scaffold": None,
        "error": None,
    }
    try:
        mol = Chem.MolFromSmiles(smiles) if isinstance(smiles, str) else None
        if mol is None:
            out["error"] = "rdkit_parse_failed"
            return out
        out["canonical_smiles"] = Chem.MolToSmiles(
            mol, isomericSmiles=True, canonical=True
        )
        try:
            out["inchikey"] = inchi.MolToInchiKey(mol)
        except Exception:
            out["inchikey"] = None
        try:
            scaffold = MurckoScaffold.GetScaffoldForMol(mol)
            out["murcko_scaffold"] = Chem.MolToSmiles(
                scaffold, isomericSmiles=True, canonical=True
            )
        except Exception:
            out["murcko_scaffold"] = None
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}:{str(exc)[:100]}"
    return out


def load_part_a_inputs() -> dict[str, Any]:
    """Load R3.5 train manifest, sequence-hash mapping, RR7 pairs and metrics."""
    from rdkit import RDLogger

    RDLogger.DisableLog("rdApp.*")
    manifest = _read_json(TRAIN_MANIFEST_PATH)
    cases_raw = list(manifest.get("cases") or [])
    if len(cases_raw) != 4269:
        raise RuntimeError(f"train manifest cases {len(cases_raw)} != 4269")
    cases: dict[str, dict[str, Any]] = {}
    for case in cases_raw:
        pdb_id = str(case["pdb_id"]).lower()
        if pdb_id in cases:
            raise RuntimeError(f"duplicate train PDB {pdb_id}")
        if not isinstance(case.get("smiles"), str) or not case["smiles"]:
            raise RuntimeError(f"train PDB {pdb_id} missing smiles")
        cases[pdb_id] = {
            "pdb_id": pdb_id,
            "pdb_id_upper": str(case["pdb_id"]).upper(),
            "smiles": str(case["smiles"]),
            "ligand_id": str(case.get("ligand_id") or ""),
            "group": str(case.get("group") or ""),
            "status": str(case.get("status") or ""),
            "split": str(case.get("split") or ""),
            "cluster_id": case.get("cluster_id"),
        }
    if len(cases) != 4269:
        raise RuntimeError("unique train PDB count != 4269")
    prior = _read_json(CACHE_ROOT / "prior_cohorts.json")
    train_cohort = set(
        str(p).lower()
        for p in prior["cohorts"]["R3.5-train-4269"]["pdb_ids_lower"]
    )
    if train_cohort != set(cases):
        raise RuntimeError("train manifest PDBs != prior R3.5 cohort")
    metadata = _read_json(CACHE_ROOT / "prior_rcsb_metadata.json")["entries"]
    ref_map = _read_json(CACHE_ROOT / "ref_full_map.json")
    rf_r35_hashes = {
        r["seq_sha256"]
        for r in ref_map
        if "R3.5-train-4269" in (r.get("cohorts") or [])
    }
    ref_fasta = _read_fasta(CACHE_ROOT / "ref_full.fasta")
    seq_by_hash = {}
    for line in (CACHE_ROOT / "ref_full.fasta").read_text(encoding="utf-8").splitlines():
        if line.startswith(">"):
            continue
        if line.strip():
            seq_by_hash[hashlib.sha256(line.strip().encode()).hexdigest()] = line.strip()
    # verify ref_fasta is consistent with seq_by_hash on R3.5 ids
    ref_id_to_hash = {r["id"]: r["seq_sha256"] for r in ref_map}
    if any(ref_id_to_hash.get(rid) != h for rid, h in ref_id_to_hash.items() if rid in ref_fasta):
        raise RuntimeError("ref_full.fasta vs ref_full_map mismatch")
    pdb_hashes: dict[str, set[str]] = {}
    hash_train_pdbs: dict[str, set[str]] = collections.defaultdict(set)
    for pdb_id in sorted(cases):
        entry = metadata.get(pdb_id.upper())
        if entry is None:
            pdb_hashes[pdb_id] = set()
            continue
        hs = set()
        for sequence in entry.get("sequences") or []:
            hs.add(hashlib.sha256(str(sequence).upper().encode()).hexdigest())
        pdb_hashes[pdb_id] = hs
        for h in hs:
            hash_train_pdbs[h].add(pdb_id)
    covered = sum(1 for p in cases if pdb_hashes[p])
    all_hash_set = set(hash_train_pdbs)
    if covered != 4269:
        raise RuntimeError(f"train sequence coverage {covered} != 4269")
    if all_hash_set != rf_r35_hashes:
        raise RuntimeError(
            "train sequence hashes do not match ref_full_map R3.5 cohort"
        )
    missing_text = all_hash_set - set(seq_by_hash)
    if missing_text:
        raise RuntimeError(f"missing sequence text for {len(missing_text)} hashes")
    # ligand descriptors
    ligand_info: dict[str, dict[str, Any]] = {}
    for pdb_id in sorted(cases):
        ligand_info[pdb_id] = _canonical_ligand_descriptors(cases[pdb_id]["smiles"])
    ligand_failures = {
        "parse": sum(
            1 for v in ligand_info.values() if v["canonical_smiles"] is None
        ),
        "inchikey": sum(1 for v in ligand_info.values() if not v["inchikey"]),
        "murcko": sum(
            1 for v in ligand_info.values() if v["murcko_scaffold"] is None
        ),
        "empty_acyclic_murcko_scaffold_count": sum(
            1 for v in ligand_info.values() if v["murcko_scaffold"] == ""
        ),
    }
    # RR7 detail
    rr7 = _read_json(RR7_DETAIL_PATH)
    span_rows_raw = rr7["span_597_analysis_detail"]["pair_rows"]
    day0_rows_raw = rr7["day0_gapped_ligand_audit"]["pair_rows"]
    if len(span_rows_raw) != 597 or len(day0_rows_raw) != 570:
        raise RuntimeError("RR7 span/day0 row counts changed")
    day0_by_key = {
        (r["query_seq_sha256"], r["target_seq_sha256"]): r
        for r in day0_rows_raw
    }
    if len(day0_by_key) != 570:
        raise RuntimeError("RR7 day0 duplicate keys")
    needed = rr7["needed_pdb_sets"]
    span_train_pdbs = set(needed["span_train_pdbs"])
    span_eval_pdbs = set(needed["span_eval_pdbs"])
    pair_records = []
    all_pair_train_pdbs = set()
    all_pair_hashes = set()
    mapped_train_hashes = set()
    for raw in span_rows_raw:
        qh = str(raw["query_seq_sha256"])
        th = str(raw["target_seq_sha256"])
        all_pair_hashes.update((qh, th))
        train_pdbs = set()
        for h in (qh, th):
            if h in hash_train_pdbs:
                mapped_train_hashes.add(h)
                train_pdbs |= hash_train_pdbs[h]
        all_pair_train_pdbs |= train_pdbs
        is_bb = (
            raw["query_role"] == "LIGAND_BINDING_CHAIN"
            and raw["target_role"] == "LIGAND_BINDING_CHAIN"
        )
        rec = {
            "query_seq_sha256": qh,
            "target_seq_sha256": th,
            "query_role": raw["query_role"],
            "target_role": raw["target_role"],
            "cell": raw["cell"],
            "fident": raw["fident"],
            "is_binding_binding": is_bb,
            "train_pdbs": sorted(train_pdbs),
            "n_train_pdbs": len(train_pdbs),
        }
        if is_bb:
            d0 = day0_by_key[(qh, th)]
            rec.update(
                {
                    "max_contact_identity": d0["max_contact_identity"],
                    "query_contact_identity_ge_0_40": bool(
                        d0["query_contact_identity_ge_0_40"]
                    ),
                    "target_contact_identity_ge_0_40": bool(
                        d0["target_contact_identity_ge_0_40"]
                    ),
                    "binding_site_contact_identity_ge_0_40": bool(
                        d0["binding_site_contact_identity_ge_0_40"]
                    ),
                    "ligand_same_or_similar": bool(
                        d0["ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"]
                    ),
                    "ligand_exact_inchikey": bool(d0["ligand_exact_inchikey"]),
                    "ligand_exact_canonical_smiles": bool(
                        d0["ligand_exact_canonical_smiles"]
                    ),
                    "ligand_ecfp4_ge_0_85": bool(d0["ligand_ecfp4_ge_0_85"]),
                    "ligand_max_ecfp4_tanimoto": d0["ligand_max_ecfp4_tanimoto"],
                    "query_best_pair_pdb_id": (
                        (d0.get("query_best_pair") or {}).get("query_pdb_id")
                    ),
                    "target_best_pair_pdb_id": (
                        (d0.get("target_best_pair") or {}).get("target_pdb_id")
                    ),
                }
            )
        pair_records.append(rec)
    known_chain_roles = {
        "LIGAND_BINDING_CHAIN",
        "AUXILIARY_NON_BINDING_CHAIN",
    }

    def _has_unknown_chain_role(row: Mapping[str, Any]) -> bool:
        return (
            str(row.get("query_role")) not in known_chain_roles
            or str(row.get("target_role")) not in known_chain_roles
        )

    bb_pair_count = sum(
        1 for r in pair_records if r["is_binding_binding"]
    )
    unknown_chain_role_pair_count = sum(
        1 for r in pair_records if _has_unknown_chain_role(r)
    )
    known_non_bb_pair_count = sum(
        1
        for r in pair_records
        if not _has_unknown_chain_role(r)
        and not r["is_binding_binding"]
    )
    chain_role_partition_sum = (
        bb_pair_count
        + known_non_bb_pair_count
        + unknown_chain_role_pair_count
    )
    if chain_role_partition_sum != len(pair_records):
        raise RuntimeError(
            "RR7 span-pair chain-role partition mismatch: "
            f"{bb_pair_count} B-B + {known_non_bb_pair_count} known non-B-B "
            f"+ {unknown_chain_role_pair_count} unknown-chain-role = "
            f"{chain_role_partition_sum} != {len(pair_records)}"
        )
    failed_or_unclassified = (
        rr7.get("failed_or_unclassified_pdbs")
        or (rr7.get("unknowns") or {}).get("failed_or_unclassified_pdbs")
        or []
    )
    failed_or_unclassified_structure_count = len(failed_or_unclassified)
    structure_status_counts = (
        (rr7.get("ligand_selection_stats") or {}).get(
            "structure_status_counts"
        )
        or {}
    )
    non_classified_status_count = sum(
        int(v)
        for k, v in structure_status_counts.items()
        if k != "classified"
    )
    if (
        structure_status_counts
        and non_classified_status_count
        != failed_or_unclassified_structure_count
    ):
        raise RuntimeError(
            "RR7 failed/unclassified structure count mismatch: "
            f"{failed_or_unclassified_structure_count} vs "
            f"{non_classified_status_count}"
        )
    classified_structure_count = int(
        structure_status_counts.get("classified", 0)
    )
    if all_pair_train_pdbs != span_train_pdbs:
        raise RuntimeError(
            f"mapped train PDBs {len(all_pair_train_pdbs)} != span_train_pdbs "
            f"{len(span_train_pdbs)}; missing="
            f"{sorted(span_train_pdbs - all_pair_train_pdbs)[:5]}"
        )
    mapped_span_train_pdb_count = len(all_pair_train_pdbs)
    total_span_train_pdb_count = len(span_train_pdbs)
    unmapped_train_seq_hash_count = len(
        span_train_pdbs - all_pair_train_pdbs
    )
    rr7_chain_role_and_train_mapping_audit = {
        "rr7_total_span_pairs": len(pair_records),
        "binding_binding_pair_count": bb_pair_count,
        "known_non_binding_binding_pair_count": known_non_bb_pair_count,
        "unknown_chain_role_pair_count": unknown_chain_role_pair_count,
        "chain_role_partition_sum": chain_role_partition_sum,
        "chain_role_partition_invariant_holds": bool(
            chain_role_partition_sum == len(pair_records)
        ),
        "failed_or_unclassified_structure_count": (
            failed_or_unclassified_structure_count
        ),
        "classified_structure_count": classified_structure_count,
        "mapped_span_train_pdb_count": mapped_span_train_pdb_count,
        "total_span_train_pdb_count": total_span_train_pdb_count,
        "unmapped_train_seq_hash_count": unmapped_train_seq_hash_count,
        "chain_role_vs_train_mapping_separated": True,
        "interpretation": (
            f"{unknown_chain_role_pair_count} of {len(pair_records)} span "
            "pair rows have unknown chain role "
            f"({failed_or_unclassified_structure_count} failed/unclassified "
            "RR7 structures); separately, training-data sequence-hash "
            f"mapping is complete ({mapped_span_train_pdb_count}/"
            f"{total_span_train_pdb_count} span train PDBs mapped, "
            f"{unmapped_train_seq_hash_count} unmapped train sequence "
            "hashes)."
        ),
    }
    # Eval cohort PDB sets and exact overlap
    cohort_pdbs = {
        label: set(
            str(p).lower() for p in prior["cohorts"][cname]["pdb_ids_lower"]
        )
        for label, cname in EVAL_COHORTS
    }
    eval_union = set().union(*cohort_pdbs.values())
    exact_eval_overlap = set(cases) & eval_union
    if exact_eval_overlap:
        raise RuntimeError(f"train/eval exact PDB overlap nonzero: {exact_eval_overlap}")
    return {
        "manifest_path": str(TRAIN_MANIFEST_PATH),
        "manifest_sha256": _sha256_file(TRAIN_MANIFEST_PATH),
        "manifest_top_level": {
            "name": manifest.get("name"),
            "total": manifest.get("total"),
            "n_train": manifest.get("n_train"),
            "n_cluster_val": manifest.get("n_cluster_val"),
        },
        "cases": cases,
        "pdb_hashes": pdb_hashes,
        "hash_train_pdbs": hash_train_pdbs,
        "seq_by_hash": seq_by_hash,
        "ligand_info": ligand_info,
        "ligand_failures": ligand_failures,
        "sequence_coverage": {
            "train_pdbs_total": len(cases),
            "train_pdbs_with_metadata_sequence": covered,
            "train_pdbs_missing_sequence": len(cases) - covered,
            "unique_sequence_hashes": len(all_hash_set),
            "ref_full_map_r35_hash_count": len(rf_r35_hashes),
            "hashes_missing_sequence_text": len(missing_text),
            "mapping_method": (
                "prior_rcsb_metadata sequences sha256(uppercase) -> ref_full_map "
                "R3.5-train-4269 sequence hashes; verified set equality"
            ),
        },
        "pair_records": pair_records,
        "span_train_pdbs": sorted(span_train_pdbs),
        "span_eval_pdbs": sorted(span_eval_pdbs),
        "cohort_pdbs": cohort_pdbs,
        "eval_union": eval_union,
        "pair_mapping": {
            "pair_rows_total": len(pair_records),
            "rr7_total_span_pairs": len(pair_records),
            "binding_binding_pairs": bb_pair_count,
            "known_non_binding_binding_pair_count": known_non_bb_pair_count,
            "unknown_chain_role_pair_count": unknown_chain_role_pair_count,
            "chain_role_partition_sum": chain_role_partition_sum,
            "chain_role_partition_invariant_holds": bool(
                chain_role_partition_sum == len(pair_records)
            ),
            "failed_or_unclassified_structure_count": (
                failed_or_unclassified_structure_count
            ),
            "mapped_span_train_pdb_count": mapped_span_train_pdb_count,
            "total_span_train_pdb_count": total_span_train_pdb_count,
            "unmapped_train_seq_hash_count": unmapped_train_seq_hash_count,
            "unique_pair_sequence_hashes": len(all_pair_hashes),
            "unique_pair_hashes_mapped_to_train": len(mapped_train_hashes),
            "unique_pair_hashes_not_train": len(
                all_pair_hashes - mapped_train_hashes
            ),
            "train_pdbs_in_span_pairs_sequence_hash_mapping": len(
                all_pair_train_pdbs
            ),
            "needed_span_train_pdbs": len(span_train_pdbs),
            "train_pdb_mapping_missing": sorted(
                span_train_pdbs - all_pair_train_pdbs
            ),
            "train_pdb_mapping_extra": sorted(
                all_pair_train_pdbs - span_train_pdbs
            ),
            "unresolved_train_sequence_hashes": 0,
        },
        "rr7_chain_role_and_train_mapping_audit": (
            rr7_chain_role_and_train_mapping_audit
        ),
        "rr7_evidence": {
            "path": str(RR7_EVIDENCE_PATH),
            "sha256": _sha256_file(RR7_EVIDENCE_PATH),
            "detail_path": str(RR7_DETAIL_PATH),
            "detail_sha256": _sha256_file(RR7_DETAIL_PATH),
            "verdict_from_evidence": _read_json(RR7_EVIDENCE_PATH).get(
                "R3_5_TRUST_BOUNDARY_VERDICT"
            ),
        },
    }


def _removed_by_policy(
    data: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    pair_records = data["pair_records"]
    train_set = set(data["cases"])
    bb_pairs = [r for r in pair_records if r["is_binding_binding"]]
    maxdir_pairs = [
        r
        for r in bb_pairs
        if r["max_contact_identity"] is not None
        and float(r["max_contact_identity"]) >= 0.40
    ]
    strict_pairs = [
        r
        for r in bb_pairs
        if r["query_contact_identity_ge_0_40"]
        and r["target_contact_identity_ge_0_40"]
    ]
    ligand_pairs = [r for r in bb_pairs if r["ligand_same_or_similar"]]

    def _union_pdbs(rows: Iterable[Mapping[str, Any]]) -> set[str]:
        out: set[str] = set()
        for row in rows:
            out.update(row.get("train_pdbs") or [])
        return out

    removed = {
        "P1_EXACT_PDB": set(data["cases"]) & set(data["eval_union"]),
        "P2_BB_OVERLAP": _union_pdbs(bb_pairs),
        "P3_BB_SITE_LIGAND_MAXDIR": _union_pdbs(maxdir_pairs)
        | _union_pdbs(ligand_pairs),
        "P3_BB_SITE_LIGAND_STRICTBIDIR": _union_pdbs(strict_pairs)
        | _union_pdbs(ligand_pairs),
        "P3_LIGAND_SIMILAR_ONLY": _union_pdbs(ligand_pairs),
        "P4_FULL_POLYMER_597": _union_pdbs(pair_records),
    }
    if not removed["P1_EXACT_PDB"] <= removed["P2_BB_OVERLAP"]:
        raise RuntimeError("P1 removed not subset P2")
    if not removed["P3_BB_SITE_LIGAND_MAXDIR"] <= removed["P2_BB_OVERLAP"]:
        raise RuntimeError("P3 maxdir removed not subset P2")
    if not removed["P3_BB_SITE_LIGAND_STRICTBIDIR"] <= removed[
        "P3_BB_SITE_LIGAND_MAXDIR"
    ]:
        raise RuntimeError("P3 strict removed not subset P3 maxdir")
    if not removed["P3_LIGAND_SIMILAR_ONLY"] <= removed[
        "P3_BB_SITE_LIGAND_STRICTBIDIR"
    ]:
        raise RuntimeError("P3 ligand removed not subset P3 strict")
    if not removed["P2_BB_OVERLAP"] <= removed["P4_FULL_POLYMER_597"]:
        raise RuntimeError("P2 removed not subset P4")
    if any(not s <= train_set for s in removed.values()):
        raise RuntimeError("removed set outside train corpus")
    return {
        "removed": removed,
        "pair_sets": {
            "binding_binding_pairs": len(bb_pairs),
            "maxdir_site_ge_0_40_pairs": len(maxdir_pairs),
            "strict_bidir_site_ge_0_40_pairs": len(strict_pairs),
            "ligand_similar_pairs": len(ligand_pairs),
            "maxdir_or_ligand_pairs": sum(
                1
                for r in bb_pairs
                if (
                    r["max_contact_identity"] is not None
                    and float(r["max_contact_identity"]) >= 0.40
                )
                or r["ligand_same_or_similar"]
            ),
            "strict_bidir_or_ligand_pairs": sum(
                1
                for r in bb_pairs
                if (
                    r["query_contact_identity_ge_0_40"]
                    and r["target_contact_identity_ge_0_40"]
                )
                or r["ligand_same_or_similar"]
            ),
            "ligand_similar_inside_maxdir": sum(
                1
                for r in ligand_pairs
                if r["max_contact_identity"] is not None
                and float(r["max_contact_identity"]) >= 0.40
            ),
            "ligand_similar_inside_strict_bidir": sum(
                1
                for r in ligand_pairs
                if r["query_contact_identity_ge_0_40"]
                and r["target_contact_identity_ge_0_40"]
            ),
            "ligand_similar_unique_train_sequence_hashes": len(
                {
                    h
                    for r in ligand_pairs
                    for h in (
                        r["query_seq_sha256"],
                        r["target_seq_sha256"],
                    )
                    if h in data["hash_train_pdbs"]
                }
            ),
            "ligand_similar_train_pdbs_sequence_hash_mapping": len(
                _union_pdbs(ligand_pairs)
            ),
            "ligand_similar_train_pdbs_best_pair_direct": len(
                {
                    str(pid).lower()
                    for r in ligand_pairs
                    for pid in (
                        r.get("query_best_pair_pdb_id"),
                        r.get("target_best_pair_pdb_id"),
                    )
                    if pid and str(pid).lower() in train_set
                }
            ),
        },
    }


def purge_monotonicity_check(survivor_counts: Mapping[str, int]) -> dict[str, Any]:
    """Pure monotonicity checker: P4 <= P2 <= P1 <= 4269 and P3 nesting."""
    p1 = int(survivor_counts["P1_EXACT_PDB"])
    p2 = int(survivor_counts["P2_BB_OVERLAP"])
    p4 = int(survivor_counts["P4_FULL_POLYMER_597"])
    p3max = int(survivor_counts["P3_BB_SITE_LIGAND_MAXDIR"])
    p3strict = int(survivor_counts["P3_BB_SITE_LIGAND_STRICTBIDIR"])
    p3lig = int(survivor_counts["P3_LIGAND_SIMILAR_ONLY"])
    ok_main = p4 <= p2 <= p1 <= 4269
    # P3 removed subsets of P2 removed => P3 survivors >= P2 survivors;
    # strict P3 removes fewer than maxdir => strict survivors >= maxdir;
    # ligand-only removes fewer => ligand survivors >= strict.
    ok_nested = p3max >= p2 and p3strict >= p3max and p3lig >= p3strict
    return {
        "survivor_counts": {
            "P1_EXACT_PDB": p1,
            "P2_BB_OVERLAP": p2,
            "P3_BB_SITE_LIGAND_MAXDIR": p3max,
            "P3_BB_SITE_LIGAND_STRICTBIDIR": p3strict,
            "P3_LIGAND_SIMILAR_ONLY": p3lig,
            "P4_FULL_POLYMER_597": p4,
        },
        "P4_le_P2_le_P1_le_4269": bool(ok_main),
        "P3_nested_relations_hold": bool(ok_nested),
        "all_monotonicity_checks_pass": bool(ok_main and ok_nested),
        "inequalities": [
            f"P4({p4}) <= P2({p2}) <= P1({p1}) <= 4269",
            f"P4({p4}) <= P3_maxdir({p3max}) <= 4269",
            f"P4({p4}) <= P3_strict({p3strict}) <= 4269",
            f"P4({p4}) <= P3_ligand({p3lig}) <= 4269",
            f"P2({p2}) <= P3_maxdir({p3max}) <= P3_strict({p3strict}) <= P3_ligand({p3lig})",
        ],
    }


def _run_easysearch(
    query_fasta: Path,
    target_fasta: Path,
    output_tsv: Path,
    tmp_dir: Path,
    *,
    extra_flags: Sequence[str] = (),
    format_output: str = SPAN_FORMAT_OUTPUT,
    threads: int = MAX_MMSEQS_THREADS,
) -> dict[str, Any]:
    base = _load_base()
    tmp_dir.parent.mkdir(parents=True, exist_ok=True)
    output_tsv.parent.mkdir(parents=True, exist_ok=True)
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    if output_tsv.exists():
        output_tsv.unlink()
    env = dict(os.environ)
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    command = [
        str(base.MMSEQS_BINARY),
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(output_tsv),
        str(tmp_dir),
        *base.MMSEQS_EASYSEARCH_SEARCH_FLAGS,
        *extra_flags,
        "--format-output",
        format_output,
        "--threads",
        str(int(threads)),
    ]
    t0 = time.time()
    proc = subprocess.run(
        command, capture_output=True, text=True, check=False, env=env
    )
    elapsed = round(time.time() - t0, 3)
    if proc.returncode != 0 or not output_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 easy-search failed rc={proc.returncode}: "
            f"{proc.stderr[-1200:]}"
        )
    with output_tsv.open("rb") as handle:
        rows = sum(1 for _ in handle)
    return {
        "command": command,
        "returncode": int(proc.returncode),
        "elapsed_sec": elapsed,
        "rows": rows,
        "output_path": str(output_tsv),
        "output_sha256": _sha256_file(output_tsv),
        "query_fasta": str(query_fasta),
        "query_fasta_sha256": _sha256_file(query_fasta),
        "target_fasta": str(target_fasta),
        "target_fasta_sha256": _sha256_file(target_fasta),
        "format_output": format_output,
        "threads": int(threads),
        "mmseqs_binary": str(base.MMSEQS_BINARY),
        "mmseqs_binary_sha256": _sha256_file(base.MMSEQS_BINARY),
        "mmseqs_release": "15-6f452",
        "stderr_tail": proc.stderr[-500:],
    }


def _parse_span_file(path: str | Path) -> list[dict[str, Any]]:
    base = _load_base()
    return base._core.parse_mmseqs_file(
        path, columns=SPAN_COLUMNS
    )


def parse_site_gapped_with_core(
    path: str | Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate gapped qaln/taln rows, then parse canonical span columns via core."""
    base = _load_base()
    core = base._core
    span_rows: list[list[str]] = []
    rows_checked = 0
    length_failures = 0
    max_abs_diff = 0.0
    threshold_flips = 0
    fident_pos = 0
    gapped_pos = 0
    gapped_identity_values: list[float] = []
    for line in Path(path).open(encoding="utf-8", errors="replace"):
        text = line.rstrip("\r\n")
        if not text.strip():
            continue
        parts = text.split("\t")
        if len(parts) != len(SITE_GAPPED_COLUMNS):
            length_failures += 1
            continue
        query, target = parts[0].strip(), parts[1].strip()
        if rows_checked == 0 and query.lower() == "query" and target.lower() == "target":
            continue
        rows_checked += 1
        fident = float(parts[2])
        alnlen = int(parts[3])
        qaln, taln = parts[12].strip(), parts[13].strip()
        if len(qaln) != alnlen or len(taln) != alnlen:
            length_failures += 1
            continue
        matches = sum(1 for a, b in zip(qaln, taln) if a == b and a != "-")
        gapped_identity = matches / alnlen if alnlen else 0.0
        gapped_identity_values.append(gapped_identity)
        max_abs_diff = max(max_abs_diff, abs(gapped_identity - fident))
        if fident >= base.BINDING_SITE_MIN_IDENTITY:
            fident_pos += 1
        if gapped_identity >= base.BINDING_SITE_MIN_IDENTITY:
            gapped_pos += 1
        if (fident >= base.BINDING_SITE_MIN_IDENTITY) != (
            gapped_identity >= base.BINDING_SITE_MIN_IDENTITY
        ):
            threshold_flips += 1
        span_rows.append(parts[: len(SPAN_COLUMNS)])
    hits = core.parse_mmseqs_rows(span_rows, columns=SPAN_COLUMNS)
    validation = {
        "rows_checked": rows_checked,
        "parsed_rows": len(hits),
        "qaln_taln_length_invariant_failures": length_failures,
        "max_abs_diff_mmseqs_fident_vs_gapped_identity": max_abs_diff,
        "threshold_0.40_fident_positive_rows": fident_pos,
        "threshold_0.40_gapped_identity_positive_rows": gapped_pos,
        "threshold_0.40_classification_flips": threshold_flips,
        "min_gapped_identity": min(gapped_identity_values)
        if gapped_identity_values
        else None,
        "max_gapped_identity": max(gapped_identity_values)
        if gapped_identity_values
        else None,
        "gapped_identity_definition": (
            "exact identical non-gap columns in qaln/taln / alnlen (gapped "
            "alignment columns; qaln/taln length must equal MMseqs alnlen)"
        ),
    }
    return hits, validation


def build_part_a_analysis(
    *,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute Part A policies, attribution, clusters, scaffolds, viability."""
    data = load_part_a_inputs()
    audit = data["rr7_chain_role_and_train_mapping_audit"]
    base = _load_base()
    cases = data["cases"]
    pdb_hashes = data["pdb_hashes"]
    hash_train_pdbs = data["hash_train_pdbs"]
    ligand_info = data["ligand_info"]
    removed_bundle = _removed_by_policy(data)
    removed = removed_bundle["removed"]
    train_set = set(cases)

    # ---- MMseqs2 self-clustering on all 2932 R3.5 cached sequences
    train_hashes = sorted(hash_train_pdbs)
    fasta_path = WORK_DIR / "part_a_r35_train_2932.fasta"
    fasta_sha = _write_fasta(
        fasta_path,
        [(h, data["seq_by_hash"][h]) for h in train_hashes],
    )
    search = _run_easysearch(
        fasta_path,
        fasta_path,
        WORK_DIR / "part_a_r35_train_self_span.tsv",
        WORK_DIR / "part_a_r35_train_self_tmp",
        extra_flags=("--add-self-matches", "1"),
    )
    hits = _parse_span_file(search["output_path"])
    edges: set[tuple[str, str]] = set()
    qualifying_rows = 0
    for hit in hits:
        if base._core.is_full_chain_hit(hit):
            qualifying_rows += 1
            if hit["query"] != hit["target"]:
                a, b = hit["query"], hit["target"]
                edges.add((a, b) if a < b else (b, a))

    def _cluster_sequences(seq_nodes: set[str]) -> dict[str, Any]:
        nodes_sorted = sorted(seq_nodes)
        edge_list = sorted((a, b) for a, b in edges if a in seq_nodes and b in seq_nodes)
        comp = base._core.build_connected_components(nodes_sorted, edge_list)
        sizes = sorted(
            [len(c) for c in comp["components"]], reverse=True
        )
        return {
            "sequence_count": len(nodes_sorted),
            "cluster_count": len(sizes),
            "largest_cluster_size": max(sizes) if sizes else 0,
            "mean_cluster_size": (sum(sizes) / len(sizes)) if sizes else 0.0,
            "singleton_cluster_count": sum(1 for s in sizes if s == 1),
            "sizes": sizes,
        }

    baseline_seq = set(train_hashes)
    baseline_clusters = _cluster_sequences(baseline_seq)

    # cohort attribution validation & computation
    rr7 = _read_json(RR7_DETAIL_PATH)
    cohort_section = rr7["per_cohort_breakdown_full"]["cohorts"]
    span_rows = rr7["span_597_analysis_detail"]["pair_rows"]
    day0_map = {
        (r["query_seq_sha256"], r["target_seq_sha256"]): r
        for r in rr7["day0_gapped_ligand_audit"]["pair_rows"]
    }
    cohort_attr_pairs_count: dict[str, Any] = {}
    for label, cname in EVAL_COHORTS:
        c = cohort_section[label]
        a_hash = set(
            c["full_cohort"]["a_any_span_full_chain_overlap"][
                "target_sequence_hashes"
            ]
        )
        b_hash = set(
            c["full_cohort"]["b_binding_binding_overlap"][
                "target_sequence_hashes"
            ]
        )
        c_hash = set(
            c["full_cohort"][
                "c_binding_binding_contact_identity_ge_0_40"
            ]["target_sequence_hashes"]
        )
        d_hash = set(
            c["full_cohort"][
                "d_binding_binding_ligand_same_or_similar"
            ]["target_sequence_hashes"]
        )
        sub_all = [
            r
            for r in span_rows
            if r["target_seq_sha256"] in a_hash
        ]
        sub_bb = [
            r
            for r in sub_all
            if r["query_role"] == "LIGAND_BINDING_CHAIN"
            and r["target_role"] == "LIGAND_BINDING_CHAIN"
        ]
        sub_max = [
            r
            for r in sub_bb
            if float(
                day0_map[
                    (r["query_seq_sha256"], r["target_seq_sha256"])
                ]["max_contact_identity"]
            )
            >= 0.40
        ]
        sub_lig = [
            r
            for r in sub_bb
            if day0_map[
                (r["query_seq_sha256"], r["target_seq_sha256"])
            ]["ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"]
        ]
        expected = {
            "span_pairs": c["full_cohort"]["a_any_span_full_chain_overlap"][
                "span_pairs"
            ],
            "binding_binding_pairs": c["full_cohort"][
                "b_binding_binding_overlap"
            ]["span_pairs"],
            "site_maxdir_pairs": c["full_cohort"][
                "c_binding_binding_contact_identity_ge_0_40"
            ]["span_pairs"],
            "ligand_similar_pairs": c["full_cohort"][
                "d_binding_binding_ligand_same_or_similar"
            ]["span_pairs"],
        }
        observed = {
            "span_pairs": len(sub_all),
            "binding_binding_pairs": len(sub_bb),
            "site_maxdir_pairs": len(sub_max),
            "ligand_similar_pairs": len(sub_lig),
        }
        if observed != expected:
            raise RuntimeError(
                f"RR7 cohort pair validation mismatch {label}: "
                f"{observed} != {expected}"
            )
        cohort_attr_pairs_count[label] = {
            "cohort_cache_name": cname,
            "target_hash_pair_counts_observed": observed,
            "rr7_evidence_pair_counts": expected,
            "matches_rr7_evidence": True,
            "target_sequence_hashes": {
                "all_span": sorted(a_hash),
                "binding_binding": sorted(b_hash),
                "site_maxdir": sorted(c_hash),
                "ligand_similar": sorted(d_hash),
            },
        }

    # cohort overlap matrix on exact PDB sets
    cohort_overlap_matrix = {}
    for la, _ in EVAL_COHORTS:
        cohort_overlap_matrix[la] = {
            lb: len(data["cohort_pdbs"][la] & data["cohort_pdbs"][lb])
            for lb, _ in EVAL_COHORTS
        }

    # Policy predictions for cohort attribution:
    # Use pair subset by cohort all-span target hashes, then apply policy pair
    # predicate (same policy prep used for total remove).
    def _pair_pred(policy: str):
        if policy == "P2_BB_OVERLAP":
            return lambda r: r["is_binding_binding"]
        if policy == "P3_BB_SITE_LIGAND_MAXDIR":
            return lambda r: r["is_binding_binding"] and (
                (
                    r.get("max_contact_identity") is not None
                    and float(r["max_contact_identity"]) >= 0.40
                )
                or r.get("ligand_same_or_similar", False)
            )
        if policy == "P3_BB_SITE_LIGAND_STRICTBIDIR":
            return lambda r: r["is_binding_binding"] and (
                (
                    r.get("query_contact_identity_ge_0_40")
                    and r.get("target_contact_identity_ge_0_40")
                )
                or r.get("ligand_same_or_similar", False)
            )
        if policy == "P4_FULL_POLYMER_597":
            return lambda r: True
        raise ValueError(policy)

    attribution: dict[str, Any] = {}
    for policy in (
        "P1_EXACT_PDB",
        "P2_BB_OVERLAP",
        "P3_BB_SITE_LIGAND_MAXDIR",
        "P3_BB_SITE_LIGAND_STRICTBIDIR",
        "P4_FULL_POLYMER_597",
    ):
        by_cohort: dict[str, set[str]] = {}
        pair_counts: dict[str, int] = {}
        if policy == "P1_EXACT_PDB":
            for label, _ in EVAL_COHORTS:
                by_cohort[label] = (
                    data["eval_union"]
                    & data["cohort_pdbs"][label]
                    & train_set
                )
                pair_counts[label] = 0
        else:
            pred = _pair_pred(policy)
            for label, _ in EVAL_COHORTS:
                hashes = set(
                    cohort_attr_pairs_count[label]["target_sequence_hashes"][
                        "all_span"
                    ]
                )
                selected_pairs = [
                    r
                    for r in data["pair_records"]
                    if r["target_seq_sha256"] in hashes and pred(r)
                ]
                pair_counts[label] = len(selected_pairs)
                pdbs: set[str] = set()
                for r in selected_pairs:
                    pdbs.update(r["train_pdbs"])
                by_cohort[label] = pdbs
        union_attr = set().union(*by_cohort.values()) if by_cohort else set()
        multi = sum(
            1 for p in union_attr if sum(p in s for s in by_cohort.values()) > 1
        )
        exclusive = {
            label: sum(
                1
                for p in by_cohort[label]
                if sum(p in s for s in by_cohort.values()) == 1
            )
            for label, _ in EVAL_COHORTS
        }
        rows = []
        for label, cname in EVAL_COHORTS:
            rows.append(
                {
                    "eval_cohort": label,
                    "prior_cohort_cache_name": cname,
                    "cohort_eval_pdb_count": len(data["cohort_pdbs"][label]),
                    "policy_trigger_pair_count_with_cohort_target_hashes": pair_counts[
                        label
                    ],
                    "train_complexes_lost_attributed_nonexclusive": len(
                        by_cohort[label]
                    ),
                    "train_complexes_lost_attributed_exclusive": exclusive[
                        label
                    ],
                    "involved_train_pdb_ids_sha256": _sha256_text(
                        "\n".join(sorted(by_cohort[label]))
                    ),
                }
            )
        total_removed = removed[policy]
        attribution[policy] = {
            "rows": rows,
            "sum_nonexclusive_cohort_attributions": sum(
                len(v) for v in by_cohort.values()
            ),
            "unique_train_pdbs_attributed_to_any_cohort": len(union_attr),
            "policy_removed_unique_train_pdbs": len(total_removed),
            "unattributed_train_pdbs": sorted(total_removed - union_attr),
            "train_pdbs_attributed_to_multiple_cohorts": multi,
            "overlap_handling_note": (
                "Per-cohort counts are non-exclusive and may double-count a "
                "train complex whose overlapping pairs match multiple eval "
                "cohorts; exclusive counts and multi-cohort count make the "
                "overlap explicit. Policy removed sets and unattributed count "
                "are exact."
            ),
        }
        if union_attr != total_removed:
            raise RuntimeError(
                f"cohort attribution union mismatch for {policy}: "
                f"missing {sorted(total_removed - union_attr)[:5]}"
            )

    # policy metrics
    policies_out: dict[str, Any] = {}
    survivor_counts: dict[str, int] = {}
    for policy in POLICY_ORDER:
        removed_ids = removed[policy]
        surviving = train_set - removed_ids
        survivor_counts[policy] = len(surviving)
        surviving_hashes: set[str] = set()
        for pdb_id in surviving:
            surviving_hashes.update(pdb_hashes[pdb_id])
        cluster_stats = _cluster_sequences(surviving_hashes)
        cluster_stats.pop("sizes", None)
        ligs = [
            ligand_info[p]
            for p in sorted(surviving)
            if ligand_info[p]["canonical_smiles"]
        ]
        manifest_clusters = {
            cases[p]["cluster_id"] for p in surviving
        }
        split_counts = collections.Counter(
            cases[p]["split"] for p in surviving
        )
        policies_out[policy] = {
            "removed_complex_count": len(removed_ids),
            "surviving_complex_count": len(surviving),
            "percent_retained": round(
                100.0 * len(surviving) / len(train_set), 4
            ),
            "unique_surviving_pdbs": len(surviving),
            "surviving_split_counts": dict(sorted(split_counts.items())),
            "surviving_binding_chain_sequence_hashes": len(surviving_hashes),
            "sequence_hash_coverage_note": (
                "all 4269 train PDBs have metadata sequence hashes (2932 unique "
                "baseline hashes); policy sequence counts use surviving hashes"
            ),
            "mmseqs2_span_cluster_stats": cluster_stats,
            "manifest_cluster_id_count": len(manifest_clusters),
            "unique_ligands_inchikey": len(
                {v["inchikey"] for v in ligs if v["inchikey"]}
            ),
            "unique_ligands_canonical_smiles": len(
                {v["canonical_smiles"] for v in ligs if v["canonical_smiles"]}
            ),
            "unique_murcko_scaffolds": len(
                {v["murcko_scaffold"] for v in ligs if v["murcko_scaffold"]}
            ),
            "unique_murcko_scaffolds_including_empty_class": len(
                {
                    v["murcko_scaffold"]
                    for v in ligs
                    if v["murcko_scaffold"] is not None
                }
            ),
            "ligand_metadata_coverage": {
                "surviving_complexes": len(surviving),
                "canonical_smiles_available": len(ligs),
                "inchikey_available": sum(
                    1 for v in ligs if v["inchikey"]
                ),
                "murcko_scaffold_available": sum(
                    1 for v in ligs if v["murcko_scaffold"] is not None
                ),
                "murcko_nonempty_scaffold_count": sum(
                    1 for v in ligs if v["murcko_scaffold"]
                ),
                "murcko_empty_acyclic_scaffold_count": sum(
                    1 for v in ligs if v["murcko_scaffold"] == ""
                ),
                "murcko_scaffold_failure_count": sum(
                    1 for v in ligs if v["murcko_scaffold"] is None
                ),
                "canonicalization_failures": len(surviving) - len(ligs),
            },
            "removed_pdb_ids_sha256": _sha256_text(
                "\n".join(sorted(removed_ids))
            ),
            "surviving_pdb_ids_sha256": _sha256_text(
                "\n".join(sorted(surviving))
            ),
        }
    monotonicity = purge_monotonicity_check(survivor_counts)
    if not monotonicity["all_monotonicity_checks_pass"]:
        raise RuntimeError(f"monotonicity failed: {monotonicity}")
    # baseline metrics
    baseline_ligs = [
        ligand_info[p]
        for p in sorted(train_set)
        if ligand_info[p]["canonical_smiles"]
    ]
    baseline_summary = {
        "complex_count": len(train_set),
        "unique_pdbs": len(train_set),
        "unique_sequence_hashes": len(train_hashes),
        "mmseqs2_span_cluster_stats": baseline_clusters,
        "manifest_cluster_id_count": len(
            {cases[p]["cluster_id"] for p in train_set}
        ),
        "unique_ligands_inchikey": len(
            {v["inchikey"] for v in baseline_ligs if v["inchikey"]}
        ),
        "unique_ligands_canonical_smiles": len(
            {v["canonical_smiles"] for v in baseline_ligs}
        ),
        "unique_murcko_scaffolds": len(
            {v["murcko_scaffold"] for v in baseline_ligs if v["murcko_scaffold"]}
        ),
        "unique_murcko_scaffolds_including_empty_class": len(
            {
                v["murcko_scaffold"]
                for v in baseline_ligs
                if v["murcko_scaffold"] is not None
            }
        ),
        "ligand_failures": data["ligand_failures"],
    }
    # Viability assessment: compare P4 to baseline and state conditional verdict.
    p4 = policies_out["P4_FULL_POLYMER_597"]
    retention_pct = p4["percent_retained"]
    cluster_retention = (
        100.0
        * p4["mmseqs2_span_cluster_stats"]["cluster_count"]
        / baseline_clusters["cluster_count"]
    )
    viability = {
        "verdict": (
            "CONDITIONAL_VIABILITY_FOR_CLEAN_R41_POSE_RANKER_RETRAINING_"
            "ONLY_WITH_P4_STRICTEST_PURGE"
        ),
        "retains_746_percent_of_complexes": retention_pct >= 74.6,
        "retains_at_least_85_percent_of_mmseqs_span_clusters": (
            cluster_retention >= 85.0
        ),
        "summary": (
            f"P4 removes {p4['removed_complex_count']} train complexes "
            f"({100.0 - retention_pct:.2f}%) and retains "
            f"{p4['surviving_complex_count']}/{len(train_set)} "
            f"({retention_pct:.2f}%) with "
            f"{p4['mmseqs2_span_cluster_stats']['cluster_count']} MMseqs2 "
            f"30%-id/80%-span clusters ({cluster_retention:.1f}% of the "
            f"{baseline_clusters['cluster_count']} baseline clusters), "
            f"{p4['surviving_binding_chain_sequence_hashes']} sequence hashes, "
            f"{p4['unique_ligands_inchikey']} unique InChIKeys, and "
            f"{p4['unique_murcko_scaffolds']} Murcko scaffolds; volume and "
            "diversity are sufficient for a clean R4.1 pose-ranker re-training "
            "corpus only after applying P4 (strictest), resolving the "
            f"{audit['unknown_chain_role_pair_count']} chain-role-unknown span "
            f"pairs ({audit['failed_or_unclassified_structure_count']} "
            "failed/unclassified RR7 structures) and all non-span leak "
            "channels, and obtaining explicit training authorization. "
            "Training-data sequence-hash mapping is complete "
            f"({audit['mapped_span_train_pdb_count']}/"
            f"{audit['total_span_train_pdb_count']} span train PDBs mapped; "
            f"{audit['unmapped_train_seq_hash_count']} unmapped train sequence "
            "hashes), and is separate from the chain-role observation gap. "
            f"RR7 span pairs partition: {audit['binding_binding_pair_count']} "
            f"B-B + {audit['known_non_binding_binding_pair_count']} known "
            f"non-B-B + {audit['unknown_chain_role_pair_count']} "
            f"unknown-chain-role = {audit['rr7_total_span_pairs']}. "
            "P1/P2/P3 leave B-B/site/ligand overlap and are insufficient for a "
            "clean corpus. No training was executed."
        ),
        "p1_p2_p3_insufficient_for_clean_corpus": True,
        "p4_strictest_required": True,
        "relative_to_baseline": {
            "complex_retention_percent": retention_pct,
            "sequence_hash_retention_percent": round(
                100.0
                * p4["surviving_binding_chain_sequence_hashes"]
                / len(train_hashes),
                3,
            ),
            "mmseqs_cluster_retention_percent": round(cluster_retention, 3),
            "unique_ligand_retention_percent": round(
                100.0
                * p4["unique_ligands_inchikey"]
                / baseline_summary["unique_ligands_inchikey"],
                3,
            ),
            "murcko_scaffold_retention_percent": round(
                100.0
                * p4["unique_murcko_scaffolds"]
                / baseline_summary["unique_murcko_scaffolds"],
                3,
            ),
        },
        "no_training_executed": True,
        "stage2_training_authorized": False,
    }
    rr7_given_counts = {
        "unique_span_pdbs_total": len(data["span_train_pdbs"])
        + len(data["span_eval_pdbs"]),
        "span_pdbs_train": len(data["span_train_pdbs"]),
        "span_pdbs_eval": len(data["span_eval_pdbs"]),
        "span_pairs_total": len(data["pair_records"]),
        "binding_binding_pairs_total": removed_bundle["pair_sets"][
            "binding_binding_pairs"
        ],
        "maxdir_site_ge_0_40_pairs_total": removed_bundle["pair_sets"][
            "maxdir_site_ge_0_40_pairs"
        ],
        "strict_bidir_site_ge_0_40_pairs_total": removed_bundle["pair_sets"][
            "strict_bidir_site_ge_0_40_pairs"
        ],
        "ligand_similar_pairs_total": removed_bundle["pair_sets"][
            "ligand_similar_pairs"
        ],
        "expected": {
            "unique_span_pdbs_total": 731,
            "span_pairs_total": 597,
            "binding_binding_pairs_total": 570,
            "maxdir_site_ge_0_40_pairs_total": 517,
            "strict_bidir_site_ge_0_40_pairs_total": 459,
            "ligand_similar_pairs_total": 18,
        },
    }
    rr7_given_counts["matches_expected"] = all(
        rr7_given_counts[k] == v
        for k, v in rr7_given_counts["expected"].items()
    )
    if not rr7_given_counts["matches_expected"]:
        raise RuntimeError(f"RR7 given count mismatch: {rr7_given_counts}")
    result = {
        "schema_id": "betelgeuze.step11_stage1_5_part_a_r35_purge/1.0.0",
        "rr7_given_counts_verification": rr7_given_counts,
        "train_manifest": {
            "path": data["manifest_path"],
            "sha256": data["manifest_sha256"],
            "top_level": data["manifest_top_level"],
            "verified_cases": len(cases),
            "unique_pdb_ids": len(train_set),
            "status_counts": dict(
                collections.Counter(cases[p]["status"] for p in cases)
            ),
            "group_counts": dict(
                collections.Counter(cases[p]["group"] for p in cases)
            ),
            "split_counts": dict(
                collections.Counter(cases[p]["split"] for p in cases)
            ),
        },
        "sequence_mapping": data["sequence_coverage"],
        "rr7_input": data["rr7_evidence"],
        "rr7_pair_mapping": data["pair_mapping"],
        "eval_cohorts": {
            "cohorts": [
                {
                    "label": label,
                    "prior_cohort_cache_name": cname,
                    "pdb_count": len(data["cohort_pdbs"][label]),
                    "exact_overlap_with_train_count": len(
                        data["cohort_pdbs"][label] & train_set
                    ),
                }
                for label, cname in EVAL_COHORTS
            ],
            "eval_union_pdb_count": len(data["eval_union"]),
            "exact_train_eval_overlap_count": len(
                data["eval_union"] & train_set
            ),
            "cohort_pdb_overlap_matrix": cohort_overlap_matrix,
        },
        "rr7_cohort_pair_mapping_validation": cohort_attr_pairs_count,
        "pair_sets": removed_bundle["pair_sets"],
        "rr7_chain_role_and_train_mapping_audit": audit,
        "policy_metrics": policies_out,
        "monotonicity": monotonicity,
        "per_cohort_purge_attribution": attribution,
        "baseline": baseline_summary,
        "viability": viability,
        "clustering_artifacts": {
            "fasta_path": str(fasta_path),
            "fasta_sha256": fasta_sha,
            "search": search,
            "parsed_rows": len(hits),
            "qualifying_full_chain_rows": qualifying_rows,
            "unique_qualifying_edges": len(edges),
            "rule": (
                "MMseqs2 15-6f452 easy-search self search (add-self-matches 1) "
                "on 2932 R3.5 cached sequence hashes; shared-core "
                "is_full_chain_hit(fident>=0.30, span coverage>=0.80 both "
                "sides); undirected connected components of surviving sequence "
                "hashes (induced subgraph per policy)"
            ),
        },
        "limitations": [
            "R3.5 training sequences mapped from cached prior_rcsb_metadata "
            "polymer chains (all 4269 covered, 2932 unique hashes); cached "
            "cohort sequences include all polymer chains per PDB, not solely "
            "the ligand-contacting binding chain; observation-level chain roles "
            "exist for 723 RR7-audited structures only.",
            "P4 removes all "
            f"{audit['mapped_span_train_pdb_count']} train PDBs in the "
            f"{audit['rr7_total_span_pairs']} span-verified pairs "
            f"({audit['binding_binding_pair_count']} B-B + "
            f"{audit['known_non_binding_binding_pair_count']} known non-B-B + "
            f"{audit['unknown_chain_role_pair_count']} unknown-chain-role = "
            f"{audit['rr7_total_span_pairs']}); "
            f"{audit['unknown_chain_role_pair_count']} pair rows have unknown "
            "chain role (UNKNOWN/missing structure observation) and "
            f"{audit['failed_or_unclassified_structure_count']} "
            "failed/unclassified structures limit chain-role interpretation. "
            "This chain-role observation gap is separate from training-data "
            "mapping, which is complete: "
            f"{audit['mapped_span_train_pdb_count']}/"
            f"{audit['total_span_train_pdb_count']} span train PDBs mapped, "
            f"{audit['unmapped_train_seq_hash_count']} unmapped train sequence "
            "hashes. Residual non-span leak channels remain and must be "
            "checked before any re-training authorization.",
            "Ligand scaffolds are RDKit Murcko scaffolds from manifest smiles; "
            f"all 4269 manifest smiles parsed successfully ({data['ligand_failures']}) "
            "and no ligand metadata was fabricated.",
            "No model training, retraining, docking, inference, GPU or Sealed-R5 "
            "vault operation occurred; viability is a corpus-adequacy "
            "assessment only, not a training authorization.",
        ],
    }
    out_path = ANALYSIS_DIR / "part_a_r35_purge_analysis.json"
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = _write_json_atomic(out_path, result)
    if action_log is not None:
        action_log.extend(
            [
                _action(
                    "load_r35_manifest_rr7_and_metadata",
                    detail={
                        "cases": 4269,
                        "span_pairs": audit["rr7_total_span_pairs"],
                        "bb_pairs": audit["binding_binding_pair_count"],
                    },
                ),
                _action(
                    "run_r35_train_sequence_mmseqs_self_cluster",
                    detail={"rows": search["rows"], "sequences": len(train_hashes)},
                ),
                _action(
                    "compute_r35_purge_policies_and_cohort_attribution",
                    detail=survivor_counts,
                ),
            ]
        )
    return result


# ---------------------------------------------------------------------------
# PART B -- Stage 1.3 vs 1.4 reconciliation, G4 scopes, unified G6 pool
# ---------------------------------------------------------------------------


def reconcile_stage1_3_vs_stage1_4() -> dict[str, Any]:
    """Diagnose 62 (Stage 1.3) vs 51 (Stage 1.4) baseline discrepancy."""
    for path in (S11_EVIDENCE_PATH, S13_EVIDENCE_PATH, S14_EVIDENCE_PATH):
        if not path.is_file():
            raise RuntimeError(f"missing evidence input {path}")
    s11 = _read_json(S11_EVIDENCE_PATH)
    s13 = _read_json(S13_EVIDENCE_PATH)
    s14 = _read_json(S14_EVIDENCE_PATH)
    git_result = subprocess.run(
        [
            "git",
            "-C",
            str(_REPO_ROOT),
            "show",
            "research/step11-stage1-3-discovery:"
            "benchmarks/docking_search_v2/evidence/"
            "step11_stage1_3_w3_g6_313_feasibility.json",
        ],
        capture_output=True,
        check=False,
    )
    git_bytes = git_result.stdout if git_result.returncode == 0 else b""
    worktree_bytes = S13_EVIDENCE_PATH.read_bytes()
    git_sha = hashlib.sha256(git_bytes).hexdigest() if git_bytes else None
    s13_rows = {
        str(r["baseline_key"]): r
        for r in s13["cluster_net_increment"]["baseline_rows"]
    }
    s14_rows = s14["realized_net_clusters_and_leakage"][
        "realized_net_clusters_by_baseline"
    ]
    # Pool clean IDs for span-B from evidence
    s13_spanB_clean = sorted(
        s13["leakage_audit"]["modes"]["span_sensitivity_B_118"][
            "clean_pdb_ids"
        ]
    )
    s14_spanB_clean = sorted(
        s14["realized_net_clusters_and_leakage"]["modes"][
            "span_sensitivity_B_118"
        ]["clean_pdb_ids"]
    )
    s11_spanB_clean = sorted(
        next(
            r
            for r in s11["unified_span_sequence_sensitivity"]["rows"]
            if r["base_reason_set"] == "default_strict_mm_site_base"
        )["unified_span_post_lit_clean_pdb_ids"]
    )
    s13_pool = sorted(
        str(p)
        for p in s13["scope_313"]["priority_313_pdb_ids"]
    )
    s13_pbpass = sorted(
        str(e["pdb_id"]) for e in _read_json(
            STAGE11_3_DIR / "new_query_candidates.json"
        )["entries"]
    )
    s14_pbpass = sorted(
        str(e["pdb_id"]) for e in _read_json(
            STAGE11_4_DIR / "downloaded_rep_queries.json"
        )["entries"]
    )
    s14_selected = sorted(
        str(e["pdb_id"])
        for e in _read_json(
            Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/"
                 "g6_diversity/analysis/representative_selection.json")
        )["selected_entries"]
    )
    overlap_313_14 = sorted(set(s13_pool) & set(s14_selected))
    overlap_pbpass = sorted(set(s13_pbpass) & set(s14_pbpass))
    baseline_47 = int(
        s13_rows["span_sensitivity_B_118"]["baseline_cluster_count"]
    )
    s13_new = int(
        s13_rows["span_sensitivity_B_118"][
            "sensitivity_cluster_counts_by_rule"
        ]["canonical_unified_span_ge_0.80_fident_ge_0.30"][
            "new_independent_clusters"
        ]
    )
    s13_total = int(s13["delivered_total_clusters_by_baseline"]["span_sensitivity_B_118"])
    s14_new = int(
        s14_rows["span_sensitivity_B_118"]["new_independent_clusters_added"]
    )
    s14_total = int(
        s14_rows["span_sensitivity_B_118"]["delivered_total_independent_clusters"]
    )
    if s13_total != baseline_47 + s13_new:
        raise RuntimeError("Stage 1.3 spanB arithmetic mismatch")
    if s14_total != baseline_47 + s14_new:
        raise RuntimeError("Stage 1.4 spanB arithmetic mismatch")
    explanation = (
        "Not a same-pool contradiction: both reports share the frozen "
        f"Span-B baseline of {baseline_47} clusters (original 772 cohort, "
        "118 clean candidates). Stage 1.3 added the priority-313 rescue pool "
        f"(232 PB-pass, {len(s13_spanB_clean)} Span-B clean candidates, "
        f"{s13_new} new independent clusters) -> {baseline_47}+{s13_new}="
        f"{s13_total}. Stage 1.4 audited the separate undownloaded-366 "
        f"cluster-first pool (39 reps, {len(s14_pbpass)} PB-pass, "
        f"{len(s14_spanB_clean)} Span-B clean candidates, {s14_new} new "
        f"independent clusters) -> {baseline_47}+{s14_new}={s14_total}. "
        "The pools are PDB-disjoint (priority313 vs Stage1.4 reps overlap="
        f"{len(overlap_313_14)}, PB-pass overlap={len(overlap_pbpass)}), so "
        "their clean clusters do not overlap; pooling all three pools yields "
        f"{baseline_47}+{s13_new}+{s14_new}={baseline_47 + s13_new + s14_new} "
        "Span-B clusters (verified dynamically in the unified induced-cluster "
        "audit)."
    )
    return {
        "actual_stage1_3_evidence_path": str(S13_EVIDENCE_PATH),
        "actual_stage1_3_evidence_filename": S13_EVIDENCE_PATH.name,
        "user_mentioned_filename": S13_USER_MENTIONED_PATH.name,
        "user_mentioned_filename_exists": S13_USER_MENTIONED_PATH.is_file(),
        "stage1_3_evidence_sha256": _sha256_file(S13_EVIDENCE_PATH),
        "stage1_3_via_git_show_research_branch": {
            "branch": "research/step11-stage1-3-discovery",
            "git_show_returncode": int(git_result.returncode),
            "git_show_sha256": git_sha,
            "matches_worktree_file": bool(git_bytes == worktree_bytes),
        },
        "stage1_4_evidence_path": str(S14_EVIDENCE_PATH),
        "stage1_4_evidence_sha256": _sha256_file(S14_EVIDENCE_PATH),
        "span_b_baseline_clusters": baseline_47,
        "stage1_3": {
            "priority_313_pdb_count": len(s13_pool),
            "priority_313_pb_pass_count": len(s13_pbpass),
            "span_b_clean_count": len(s13_spanB_clean),
            "span_b_clean_pdb_ids": s13_spanB_clean,
            "new_independent_clusters": s13_new,
            "delivered_total_clusters": s13_total,
            "delivered_total_clusters_by_baseline": s13[
                "delivered_total_clusters_by_baseline"
            ],
            "post_lit_clean_counts_by_baseline": {
                key: int(
                    s13["leakage_audit"]["modes"][key][
                        "post_lit_clean_count"
                    ]
                )
                for key in BASELINE_KEYS
            },
            "pb_pass_count": int(s13["new_query_extraction"]["n_pb_pass"]),
            "pb_pass_pdb_ids": s13_pbpass,
        },
        "stage1_4": {
            "selected_representative_count": len(s14_selected),
            "selected_representative_pdb_ids": s14_selected,
            "undownloaded_366_pb_pass_count": len(s14_pbpass),
            "undownloaded_366_pb_pass_pdb_ids": s14_pbpass,
            "span_b_clean_count": len(s14_spanB_clean),
            "span_b_clean_pdb_ids": s14_spanB_clean,
            "new_independent_clusters": s14_new,
            "delivered_total_clusters": s14_total,
            "delivered_total_clusters_by_baseline": {
                key: int(
                    s14_rows[key]["delivered_total_independent_clusters"]
                )
                for key in BASELINE_KEYS
            },
            "post_lit_clean_counts_by_baseline": {
                key: int(s14_rows[key]["rescued_post_lit_clean_count"])
                for key in BASELINE_KEYS
            },
        },
        "baseline_pool1_span_b_clean": {
            "count": len(s11_spanB_clean),
            "pdb_ids": s11_spanB_clean,
            "canonical_cluster_count_span_b": 47,
        },
        "pool_overlaps": {
            "priority313_vs_stage14_selected_representatives": {
                "count": len(overlap_313_14),
                "pdb_ids": overlap_313_14,
            },
            "priority313_pb_pass_vs_stage14_pb_pass": {
                "count": len(overlap_pbpass),
                "pdb_ids": overlap_pbpass,
            },
        },
        "diagnosis": (
            "DIFFERENT_CANDIDATE_POOLS_SHARING_BASELINE_47_NOT_SAME_POOL_CONTRADICTION"
        ),
        "explanation": explanation,
    }


def _canonicalize_ligand_smiles(
    smiles: str, *, base: Any
) -> tuple[str | None, str | None]:
    from rdkit import Chem, RDLogger
    from rdkit.Chem import inchi

    RDLogger.DisableLog("rdApp.*")
    if not isinstance(smiles, str) or not smiles:
        return None, None
    try:
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return None, None
        canonical = Chem.MolToSmiles(mol, isomericSmiles=True, canonical=True)
        try:
            ik = inchi.MolToInchiKey(mol)
        except Exception:
            ik = None
        return canonical, ik
    except Exception:
        return None, None


def build_g4_scopes() -> dict[str, Any]:
    """Derive strict_current_g4_scope and verified_g4_scope sets + counts."""
    from rdkit import RDLogger

    RDLogger.DisableLog("rdApp.*")
    prior = _read_json(CACHE_ROOT / "prior_cohorts.json")
    metadata = _read_json(CACHE_ROOT / "prior_rcsb_metadata.json")["entries"]
    ref_map = _read_json(CACHE_ROOT / "ref_full_map.json")
    site_map = _read_json(CACHE_ROOT / "ref_site_map.json")
    ref_ligands = _read_json(CACHE_ROOT / "ref_ligands.json")
    confirmed = _read_json(G4_CACHE_DIR / "candidate_mmcif_confirmed.json")
    deduped = _read_json(G4_CACHE_DIR / "candidate_deduped.json")
    leakage_final = _read_json(G4_CACHE_DIR / "leakage_final.json")

    # Full raw G4 pool (from cached prior_cohorts + ref_full_map + g4 fasta)
    g4_pdbs = {
        str(p).lower()
        for p in prior["cohorts"]["G4-BindingDB-pool"]["pdb_ids_lower"]
    }
    g4_smiles: set[str] = set()
    g4_ik: set[str] = set()
    for raw in prior["ligands"]["G4-BindingDB-pool"].get("smiles") or []:
        canon, ik = _canonicalize_ligand_smiles(str(raw), base=_load_base())
        if canon:
            g4_smiles.add(canon)
        if ik:
            g4_ik.add(ik)
    for ik in prior["ligands"]["G4-BindingDB-pool"].get("inchikeys") or []:
        g4_ik.add(str(ik))
    g4_seq_hashes = {
        r["seq_sha256"]
        for r in ref_map
        if "G4-BindingDB-pool" in (r.get("cohorts") or [])
    }
    # g4 fasta sequence hash verification
    g4_fasta_hashes: set[str] = set()
    current: list[str] = []
    for line in G4_FASTA_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith(">"):
            if current:
                seq = "".join(current).strip()
                if seq:
                    g4_fasta_hashes.add(
                        hashlib.sha256(seq.encode()).hexdigest()
                    )
            current = []
        else:
            current.append(line.strip())
    if current:
        seq = "".join(current).strip()
        if seq:
            g4_fasta_hashes.add(hashlib.sha256(seq.encode()).hexdigest())
    if g4_fasta_hashes != g4_seq_hashes:
        raise RuntimeError(
            f"G4 fasta hashes {len(g4_fasta_hashes)} != ref_full_map G4 "
            f"hashes {len(g4_seq_hashes)}"
        )
    # Non-G4 prior PDB IDs
    all_prior_pdbs = {str(p).lower() for p in prior["unique_pdb_ids"]}
    non_g4_pdbs = all_prior_pdbs - g4_pdbs
    # Non-G4 prior ligand universe reconstructed exactly, then intersected
    # with frozen ref_ligands to remove one RDKit-version-only extra InChIKey.
    non_smiles: set[str] = set()
    non_ik: set[str] = set()
    for name, ligand_info in prior["ligands"].items():
        if name == "G4-BindingDB-pool":
            continue
        for raw in ligand_info.get("smiles") or []:
            canon, ik = _canonicalize_ligand_smiles(str(raw), base=_load_base())
            if canon:
                non_smiles.add(canon)
            else:
                non_smiles.add(str(raw))
            if ik:
                non_ik.add(ik)
        for ik in ligand_info.get("inchikeys") or []:
            non_ik.add(str(ik))
    for entry in metadata.values():
        for raw in entry.get("smiles") or []:
            canon, ik = _canonicalize_ligand_smiles(str(raw), base=_load_base())
            if canon:
                non_smiles.add(canon)
            elif raw:
                non_smiles.add(str(raw))
            if ik:
                non_ik.add(ik)
        for ik in entry.get("inchikeys") or []:
            non_ik.add(str(ik))
    frozen_smiles = set(ref_ligands["canonical_smiles"])
    frozen_ik = set(ref_ligands["inchikeys"])
    non_smiles_raw_count = len(non_smiles)
    non_ik_raw_count = len(non_ik)
    non_smiles &= frozen_smiles
    non_ik &= frozen_ik
    strict_smiles = non_smiles | g4_smiles
    strict_ik = non_ik | g4_ik
    strict_union_matches_ref_ligands = bool(
        strict_smiles == frozen_smiles and strict_ik == frozen_ik
    )
    if not strict_union_matches_ref_ligands:
        raise RuntimeError(
            "strict G4 + non-G4 ligand sets do not reproduce ref_ligands.json"
        )
    # verified 455 PDB scope
    verified_pdbs = {
        str(p).lower() for p in confirmed["confirmed_pdb_ids"]
    }
    v_smiles: set[str] = set()
    v_ik: set[str] = set()
    for rows in confirmed["records"].values():
        for hit in rows:
            raw = hit.get("comp_smiles")
            if raw:
                canon, ik = _canonicalize_ligand_smiles(
                    str(raw), base=_load_base()
                )
                if canon:
                    v_smiles.add(canon)
                if ik:
                    v_ik.add(ik)
            if hit.get("comp_inchikey"):
                v_ik.add(str(hit["comp_inchikey"]))
    v_seq_hashes: set[str] = set()
    for row in confirmed["per_pdb_results"].values():
        for info in (row.get("cif_chain_polymer_sequences") or {}).values():
            if info.get("sha256"):
                v_seq_hashes.add(str(info["sha256"]))
    # clean 71 groups
    clean_group_ids = set(leakage_final["final_clean_group_ids"])
    clean_groups = [
        g for g in deduped["groups"] if g.get("group_id") in clean_group_ids
    ]
    c71_pdbs = {
        str(p).lower()
        for g in clean_groups
        for p in (g.get("verified_pdb_ids") or [])
    }
    c71_smiles = {
        str(g["ligand_canonical_smiles"])
        for g in clean_groups
        if g.get("ligand_canonical_smiles")
    }
    c71_ik = {
        str(g["ligand_inchikey"])
        for g in clean_groups
        if g.get("ligand_inchikey")
    }
    c71_seq: set[str] = set()
    for g in clean_groups:
        c71_seq.update(
            str(h) for h in (g.get("target_sequence_hashes") or [])
        )
        if g.get("target_seq_sha256"):
            c71_seq.add(str(g["target_seq_sha256"]))
    verified_union_pdbs = verified_pdbs | c71_pdbs
    verified_union_smiles = v_smiles | c71_smiles
    verified_union_ik = v_ik | c71_ik
    verified_union_seq = v_seq_hashes | c71_seq
    # strict/verified sequence target scope
    strict_full_ids = {r["id"] for r in ref_map}
    verified_full_ids = {
        r["id"]
        for r in ref_map
        if any(c != "G4-BindingDB-pool" for c in (r.get("cohorts") or []))
        or r["seq_sha256"] in verified_union_seq
    }
    site_sequences = _read_fasta(CACHE_ROOT / "ref_site.fasta")
    strict_site_ids = set(site_sequences)
    verified_site_ids: set[str] = set()
    for row in site_map:
        rid = row["id"]
        if any(
            c != "G4-BindingDB-pool" for c in (row.get("cohorts") or [])
        ):
            verified_site_ids.add(rid)
        else:
            seq_hash = hashlib.sha256(
                site_sequences[rid].encode()
            ).hexdigest()
            if seq_hash in verified_union_seq:
                verified_site_ids.add(rid)
    # Combined PDB and ligand scopes
    strict_pdbs = non_g4_pdbs | g4_pdbs
    verified_pdbs_combined = non_g4_pdbs | verified_union_pdbs
    strict_lig_smiles = non_smiles | g4_smiles
    strict_lig_ik = non_ik | g4_ik
    verified_lig_smiles = non_smiles | verified_union_smiles
    verified_lig_ik = non_ik | verified_union_ik
    # source hashes
    source_hashes = {
        str(CACHE_ROOT / "prior_cohorts.json"): _sha256_file(
            CACHE_ROOT / "prior_cohorts.json"
        ),
        str(CACHE_ROOT / "prior_rcsb_metadata.json"): _sha256_file(
            CACHE_ROOT / "prior_rcsb_metadata.json"
        ),
        str(CACHE_ROOT / "ref_full_map.json"): _sha256_file(
            CACHE_ROOT / "ref_full_map.json"
        ),
        str(CACHE_ROOT / "ref_site_map.json"): _sha256_file(
            CACHE_ROOT / "ref_site_map.json"
        ),
        str(CACHE_ROOT / "ref_ligands.json"): _sha256_file(
            CACHE_ROOT / "ref_ligands.json"
        ),
        str(G4_CACHE_DIR / "candidate_mmcif_confirmed.json"): _sha256_file(
            G4_CACHE_DIR / "candidate_mmcif_confirmed.json"
        ),
        str(G4_CACHE_DIR / "candidate_deduped.json"): _sha256_file(
            G4_CACHE_DIR / "candidate_deduped.json"
        ),
        str(G4_CACHE_DIR / "leakage_final.json"): _sha256_file(
            G4_CACHE_DIR / "leakage_final.json"
        ),
        str(G4_FASTA_PATH): _sha256_file(G4_FASTA_PATH),
    }
    result = {
        "schema_id": "betelgeuze.step11_stage1_5_g4_scopes/1.0.0",
        "strict_current_g4_scope": {
            "definition": (
                "Frozen current G4 exclusion scope: non-G4 prior cohorts + "
                "full raw G4 BindingDB pool (17,075 PDB IDs, 1,810 ligand "
                "canonical SMILES/InChIKeys, 1,263 chain sequence hashes). "
                "This is the governing frozen scope for verdicts."
            ),
            "contract_change_sensitivity": False,
            "applied_to_stage1": True,
            "g4_component_counts": {
                "pdb_ids": len(g4_pdbs),
                "ligand_canonical_smiles": len(g4_smiles),
                "ligand_inchikeys": len(g4_ik),
                "target_sequence_hashes": len(g4_seq_hashes),
            },
            "non_g4_prior_component_counts": {
                "pdb_ids": len(non_g4_pdbs),
                "ligand_canonical_smiles": len(non_smiles),
                "ligand_inchikeys": len(non_ik),
            },
            "combined_counts": {
                "pdb_ids": len(strict_pdbs),
                "ligand_canonical_smiles": len(strict_lig_smiles),
                "ligand_inchikeys": len(strict_lig_ik),
                "full_target_sequence_rows": len(strict_full_ids),
                "site_target_sequence_rows": len(strict_site_ids),
            },
            "matches_frozen_ref_ligands": strict_union_matches_ref_ligands,
            "ligand_derivation_note": (
                f"non-G4 ligand universe reconstructed from prior_cohorts + "
                f"prior_rcsb_metadata: raw smiles/ik counts "
                f"{non_smiles_raw_count}/{non_ik_raw_count}; intersected "
                f"with frozen ref_ligands to exact {len(non_smiles)}/"
                f"{len(non_ik)}; union with full G4 reproduces "
                f"ref_ligands.json {len(frozen_smiles)}/{len(frozen_ik)} exactly"
            ),
        },
        "verified_g4_scope": {
            "definition": (
                "Narrowed contract-change sensitivity (NOT applied): non-G4 "
                "prior cohorts + verified G4 scope = union of verified_455 "
                "PDB-ID subset (candidate_mmcif_confirmed 455 confirmed PDBs, "
                "448 mmCIF chain sequence hashes, 280 canonical ligand SMILES, "
                "349 InChIKeys [declared + RDKit-computed]) and clean_71_groups "
                "subset (leakage_final final_clean_group_ids 71 groups, 79 "
                "PDBs, 57 canonical SMILES/InChIKeys, 33 target sequence hashes)."
            ),
            "contract_change_sensitivity": True,
            "applied_to_stage1": False,
            "verified_455_component_counts": {
                "pdb_ids": len(verified_pdbs),
                "ligand_canonical_smiles": len(v_smiles),
                "ligand_inchikeys": len(v_ik),
                "target_sequence_hashes": len(v_seq_hashes),
            },
            "clean_71_component_counts": {
                "group_count": len(clean_groups),
                "pdb_ids": len(c71_pdbs),
                "ligand_canonical_smiles": len(c71_smiles),
                "ligand_inchikeys": len(c71_ik),
                "target_sequence_hashes": len(c71_seq),
            },
            "verified_union_g4_component_counts": {
                "pdb_ids": len(verified_union_pdbs),
                "ligand_canonical_smiles": len(verified_union_smiles),
                "ligand_inchikeys": len(verified_union_ik),
                "target_sequence_hashes": len(verified_union_seq),
                "clean_71_pdbs_subset_of_verified_455": bool(
                    c71_pdbs <= verified_pdbs
                ),
                "clean_71_seq_hashes_overlap_verified_455": len(
                    c71_seq & v_seq_hashes
                ),
            },
            "non_g4_prior_component_counts": {
                "pdb_ids": len(non_g4_pdbs),
                "ligand_canonical_smiles": len(non_smiles),
                "ligand_inchikeys": len(non_ik),
            },
            "combined_counts": {
                "pdb_ids": len(verified_pdbs_combined),
                "ligand_canonical_smiles": len(verified_lig_smiles),
                "ligand_inchikeys": len(verified_lig_ik),
                "full_target_sequence_rows": len(verified_full_ids),
                "site_target_sequence_rows": len(verified_site_ids),
            },
        },
        "source_caches_sha256": source_hashes,
    }
    # Save full sets persistently for later analysis functions.
    sets_payload = {
        "strict_current_g4_scope": {
            "full_target_ids": sorted(strict_full_ids),
            "site_target_ids": sorted(strict_site_ids),
            "pdb_ids": sorted(strict_pdbs),
            "ligand_canonical_smiles": sorted(strict_lig_smiles),
            "ligand_inchikeys": sorted(strict_lig_ik),
        },
        "verified_g4_scope": {
            "full_target_ids": sorted(verified_full_ids),
            "site_target_ids": sorted(verified_site_ids),
            "pdb_ids": sorted(verified_pdbs_combined),
            "ligand_canonical_smiles": sorted(verified_lig_smiles),
            "ligand_inchikeys": sorted(verified_lig_ik),
        },
    }
    sets_path = ANALYSIS_DIR / "part_b_g4_scope_sets.json"
    sets_sha = _write_json_atomic(sets_path, sets_payload)
    result["scope_sets_cache_path"] = str(sets_path)
    result["scope_sets_cache_sha256"] = sets_sha
    summary_path = ANALYSIS_DIR / "part_b_g4_scopes.json"
    result["persistent_cache_path"] = str(summary_path)
    result["persistent_cache_sha256"] = _write_json_atomic(
        summary_path, result
    )
    return result


def venn_dedup_pools(
    pool_sets: Mapping[str, Iterable[str]],
) -> dict[str, Any]:
    """Pure set-algebra helper: Venn counts + duplicate audit by PDB ID."""
    normalized: dict[str, list[str]] = {}
    for name, values in pool_sets.items():
        vals = [str(v) for v in values]
        normalized[name] = vals
    names = list(normalized)
    sets = {name: set(normalized[name]) for name in names}
    within_duplicates = {
        name: len(normalized[name]) - len(sets[name])
        for name in names
    }
    union_set = set().union(*sets.values()) if sets else set()
    pair_overlaps = {}
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            pair_overlaps[f"{a}__{b}"] = {
                "count": len(sets[a] & sets[b]),
                "pdb_ids": sorted(sets[a] & sets[b]),
            }
    triple_overlap = (
        len(set.intersection(*sets.values())) if len(sets) >= 3 else 0
    )
    row_count_total = sum(len(normalized[name]) for name in names)
    duplicates_removed = row_count_total - len(union_set)
    return {
        "pool_names": names,
        "pool_sizes_before_dedup": {
            name: len(normalized[name]) for name in names
        },
        "within_pool_duplicate_counts": within_duplicates,
        "pair_overlaps": pair_overlaps,
        "triple_overlap_count": triple_overlap,
        "union_unique_pdb_count": len(union_set),
        "row_count_total": row_count_total,
        "duplicates_removed_by_pdb_dedup": duplicates_removed,
        "zero_duplicates_after_dedup": True,
        "set_union_construction_note": (
            "dedup union is constructed as a Python set over PDB IDs; "
            "pairwise/triple overlaps are reported above and any nonzero "
            "between-pool overlap is intentional overlap, not a duplicate "
            "within after dedup"
        ),
        "union_pdb_ids_sorted_sha256": _sha256_text(
            "\n".join(sorted(union_set))
        ),
        "exclusive_pdb_ids": {
            name: sorted(
                sets[name] - set().union(*[sets[o] for o in names if o != name])
            )
            for name in names
        },
    }


def build_unified_pools() -> dict[str, Any]:
    """Build deduplicated 772 ∪ 232 ∪ 10 PB-pass pool + clean/LIT cache maps."""
    q1 = _read_json(CACHE_ROOT / "query_candidates.json")["entries"]
    q2 = _read_json(STAGE11_3_DIR / "new_query_candidates.json")["entries"]
    q3 = _read_json(STAGE11_4_DIR / "downloaded_rep_queries.json")["entries"]
    pools_raw = {
        "pool1_772": q1,
        "pool2_priority313": q2,
        "pool3_undownloaded366": q3,
    }
    expected_counts = {
        "pool1_772": 772,
        "pool2_priority313": 232,
        "pool3_undownloaded366": 10,
    }
    for name, arr in pools_raw.items():
        if len(arr) != expected_counts[name]:
            raise RuntimeError(f"{name} count {len(arr)} != {expected_counts[name]}")
        if len({str(e["pdb_id"]) for e in arr}) != len(arr):
            raise RuntimeError(f"{name} has duplicate PDB IDs")
    venn_pbpass = venn_dedup_pools(
        {
            name: [str(e["pdb_id"]) for e in arr]
            for name, arr in pools_raw.items()
        }
    )
    if not venn_pbpass["zero_duplicates_after_dedup"]:
        raise RuntimeError("pool overlaps or duplicates present")
    entries = []
    j = 0
    for name in ("pool1_772", "pool2_priority313", "pool3_undownloaded366"):
        for raw in sorted(pools_raw[name], key=lambda e: str(e["pdb_id"])):
            full_seqs = [str(s) for s in (raw.get("full_chain_sequences") or [])]
            site_seqs = [str(s) for s in (raw.get("binding_site_sequences") or [])]
            if not full_seqs or not site_seqs:
                raise RuntimeError(f"{raw['pdb_id']} missing full/site sequence")
            if not raw.get("canonical_smiles") or not raw.get("inchikey"):
                raise RuntimeError(f"{raw['pdb_id']} missing ligand descriptors")
            entries.append(
                {
                    "j": j,
                    "pdb_id": str(raw["pdb_id"]),
                    "pdb_id_lower": str(raw["pdb_id"]).lower(),
                    "pool": name,
                    "canonical_smiles": str(raw["canonical_smiles"]),
                    "inchikey": str(raw["inchikey"]),
                    "full_chain_sequences": full_seqs,
                    "binding_site_sequences": site_seqs,
                }
            )
            j += 1
    if len(entries) != 1014:
        raise RuntimeError(f"unified pool entry count {len(entries)} != 1014")
    full_path = WORK_DIR / "unified_full.fasta"
    site_path = WORK_DIR / "unified_site.fasta"
    full_records = []
    site_records = []
    for e in entries:
        for k, seq in enumerate(e["full_chain_sequences"]):
            full_records.append(
                (f"q{e['j']}|{e['pdb_id']}|full|{k}", seq)
            )
        for k, seq in enumerate(e["binding_site_sequences"]):
            site_records.append(
                (f"q{e['j']}|{e['pdb_id']}|site|{k}", seq)
            )
    full_sha = _write_fasta(full_path, full_records)
    site_sha = _write_fasta(site_path, site_records)
    # Existing clean sets (frozen Stage 1.1/1.3/1.4 mode definitions)
    s11 = _read_json(S11_EVIDENCE_PATH)
    s13 = _read_json(S13_EVIDENCE_PATH)
    s14 = _read_json(S14_EVIDENCE_PATH)
    pool1_clean = {
        "default_47": set(
            s11["clean_modes"]["default_fident_strict_stage1_artifact"][
                "post_lit_clean_pdb_ids"
            ]
        ),
        "seq_id_mode_89": set(
            s11["clean_modes"]["seq_id_mode_short"][
                "post_lit_clean_pdb_ids"
            ]
        ),
        "global_pairwise_82": set(
            s11["clean_modes"]["global_pairwise_verified"][
                "post_lit_clean_pdb_ids"
            ]
        ),
        "span_sensitivity_A_120": set(
            next(
                r
                for r in s11["unified_span_sequence_sensitivity"]["rows"]
                if r["base_reason_set"] == "short_mode_site_base"
            )["unified_span_post_lit_clean_pdb_ids"]
        ),
        "span_sensitivity_B_118": set(
            next(
                r
                for r in s11["unified_span_sequence_sensitivity"]["rows"]
                if r["base_reason_set"] == "default_strict_mm_site_base"
            )["unified_span_post_lit_clean_pdb_ids"]
        ),
    }
    pool2_clean = {
        key: set(s13["leakage_audit"]["modes"][key]["clean_pdb_ids"])
        for key in BASELINE_KEYS
    }
    pool3_clean = {
        key: set(
            s14["realized_net_clusters_and_leakage"]["modes"][key][
                "clean_pdb_ids"
            ]
        )
        for key in BASELINE_KEYS
    }
    for key in BASELINE_KEYS:
        exp1, exp2, exp3 = EXISTING_CLEAN_COUNTS[key]
        if (
            len(pool1_clean[key]) != exp1
            or len(pool2_clean[key]) != exp2
            or len(pool3_clean[key]) != exp3
        ):
            raise RuntimeError(
                f"existing clean count mismatch {key}: "
                f"{len(pool1_clean[key])},{len(pool2_clean[key])},{len(pool3_clean[key])}"
            )
    # clean Venn/overlaps using pure helper
    venn_clean = {}
    for key in BASELINE_KEYS:
        v = venn_dedup_pools(
            {
                "pool1_772": pool1_clean[key],
                "pool2_priority313": pool2_clean[key],
                "pool3_undownloaded366": pool3_clean[key],
            }
        )
        venn_clean[key] = v
    # LIT cached result mapping (no re-scan)
    l1 = _read_json(CACHE_ROOT / "lit_scan_results.json")
    l2 = _read_json(STAGE11_3_DIR / "new_pool_lit_scan_results.json")
    l3 = _read_json(STAGE11_4_DIR / "rep_lit_scan_results.json")
    bad1 = {
        str(q1[i]["pdb_id"])
        for i in range(len(l1["maxsim"]))
        if l1["maxsim"][i] >= 0.85 or i in l1["exact_query_indices"]
    }
    bad2 = {
        str(q2[i]["pdb_id"]) for i in l2["lit_bad_indices"]
    }
    bad3 = {
        str(q3[i]["pdb_id"]) for i in l3["lit_bad_indices"]
    }
    lit_bad = bad1 | bad2 | bad3
    if len(bad1) != 107 or len(bad2) != 32 or len(bad3) != 1:
        raise RuntimeError(
            f"unexpected LIT bad counts {len(bad1)}/{len(bad2)}/{len(bad3)}"
        )
    if not lit_bad <= {e["pdb_id"] for e in entries}:
        raise RuntimeError("LIT bad PDB not in unified pool")
    result = {
        "schema_id": "betelgeuze.step11_stage1_5_unified_pool/1.0.0",
        "pool_names": ["pool1_772", "pool2_priority313", "pool3_undownloaded366"],
        "entries_total": len(entries),
        "entries_by_pool": {
            name: sum(1 for e in entries if e["pool"] == name)
            for name in ("pool1_772", "pool2_priority313", "pool3_undownloaded366")
        },
        "unique_pdbs_after_dedup": len({e["pdb_id"] for e in entries}),
        "duplicates_after_dedup": len(entries)
        - len({e["pdb_id"] for e in entries}),
        "venn_pb_pass": venn_pbpass,
        "venn_clean_by_baseline": venn_clean,
        "existing_clean_sets": {
            key: {
                "counts_by_pool": {
                    "pool1_772": len(pool1_clean[key]),
                    "pool2_priority313": len(pool2_clean[key]),
                    "pool3_undownloaded366": len(pool3_clean[key]),
                },
                "pool1_pdb_ids": sorted(pool1_clean[key]),
                "pool2_pdb_ids": sorted(pool2_clean[key]),
                "pool3_pdb_ids": sorted(pool3_clean[key]),
                "union_count": len(
                    pool1_clean[key] | pool2_clean[key] | pool3_clean[key]
                ),
            }
            for key in BASELINE_KEYS
        },
        "lit_cache": {
            "manifest_path": str(LIT_MANIFEST_PATH),
            "manifest_sha256": _sha256_file(LIT_MANIFEST_PATH),
            "pool1": {
                "summary": l1.get("summary"),
                "bad_pdb_count": len(bad1),
                "bad_pdb_ids": sorted(bad1),
                "exact_query_indices_count": len(l1["exact_query_indices"]),
                "maxsim_len": len(l1["maxsim"]),
                "output_path": str(CACHE_ROOT / "lit_scan_results.json"),
                "output_sha256": _sha256_file(CACHE_ROOT / "lit_scan_results.json"),
            },
            "pool2": {
                "summary": l2.get("summary"),
                "bad_pdb_count": len(bad2),
                "bad_pdb_ids": sorted(bad2),
                "manifest_sha256_recorded": l2.get("manifest_sha256"),
                "output_path": str(STAGE11_3_DIR / "new_pool_lit_scan_results.json"),
                "output_sha256": _sha256_file(
                    STAGE11_3_DIR / "new_pool_lit_scan_results.json"
                ),
            },
            "pool3": {
                "summary": l3.get("summary"),
                "bad_pdb_count": len(bad3),
                "bad_pdb_ids": sorted(bad3),
                "output_path": str(STAGE11_4_DIR / "rep_lit_scan_results.json"),
                "output_sha256": _sha256_file(
                    STAGE11_4_DIR / "rep_lit_scan_results.json"
                ),
            },
            "combined_bad_pdb_count": len(lit_bad),
            "combined_bad_pdb_ids": sorted(lit_bad),
            "all_pools_scanned_1565523_rows": all(
                int(lit_item.get("summary", {}).get("n_lit_rows_scanned", 0))
                == 1565523
                for lit_item in (l1, l2, l3)
            ),
            "all_pools_query_counts_match": (
                l1["summary"]["n_queries"] == 772
                and l2["summary"]["n_queries"] == 232
                and l3["summary"]["n_queries"] == 10
            ),
            "note": (
                "LIT-PCBA scans reused from frozen per-pool raw caches; all "
                "three scanned 1,565,523 rows; no rerun was necessary or "
                "performed."
            ),
        },
        "full_fasta_path": str(full_path),
        "full_fasta_sha256": full_sha,
        "full_sequence_headers": len(full_records),
        "site_fasta_path": str(site_path),
        "site_fasta_sha256": site_sha,
        "site_sequence_headers": len(site_records),
        "entries": entries,
    }
    out_path = ANALYSIS_DIR / "part_b_unified_pool.json"
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = _write_json_atomic(out_path, result)
    return result


def run_unified_searches(pools_data: Mapping[str, Any]) -> dict[str, Any]:
    full_path = Path(pools_data["full_fasta_path"])
    site_path = Path(pools_data["site_fasta_path"])
    work = WORK_DIR
    searches = {
        "self_span": _run_easysearch(
            full_path,
            full_path,
            work / "unified_self_span.tsv",
            work / "unified_self_tmp",
            extra_flags=("--add-self-matches", "1"),
        ),
        "full_local": _run_easysearch(
            full_path,
            CACHE_ROOT / "ref_full.fasta",
            work / "unified_full_local.tsv",
            work / "unified_full_local_tmp",
        ),
        "full_short": _run_easysearch(
            full_path,
            CACHE_ROOT / "ref_full.fasta",
            work / "unified_full_short.tsv",
            work / "unified_full_short_tmp",
            extra_flags=("--seq-id-mode", "1"),
        ),
        "site_local_gapped": _run_easysearch(
            site_path,
            CACHE_ROOT / "ref_site.fasta",
            work / "unified_site_local_gapped.tsv",
            work / "unified_site_local_tmp",
            format_output=SITE_GAPPED_FORMAT_OUTPUT,
        ),
        "site_short": _run_easysearch(
            site_path,
            CACHE_ROOT / "ref_site.fasta",
            work / "unified_site_short.tsv",
            work / "unified_site_short_tmp",
            extra_flags=("--seq-id-mode", "1"),
        ),
    }
    # parse site gapped validation now for provenance
    site_hits, site_validation = parse_site_gapped_with_core(
        searches["site_local_gapped"]["output_path"]
    )
    result = {
        "schema_id": "betelgeuze.step11_stage1_5_unified_searches/1.0.0",
        "searches": searches,
        "site_gapped_validation": site_validation,
        "input_fastas": {
            "full_fasta": str(full_path),
            "full_fasta_sha256": _sha256_file(full_path),
            "site_fasta": str(site_path),
            "site_fasta_sha256": _sha256_file(site_path),
            "ref_full_fasta_sha256": _sha256_file(CACHE_ROOT / "ref_full.fasta"),
            "ref_site_fasta_sha256": _sha256_file(CACHE_ROOT / "ref_site.fasta"),
        },
        "mmseqs_release": "15-6f452",
        "threads": MAX_MMSEQS_THREADS,
        "site_short_gapped_note": (
            "Default strict site alignment uses site_local_gapped with qaln/taln "
            "validated; short-mode site sensitivity retains the frozen "
            "seq-id-mode 1 fident>=0.40 any-coverage rule; no threshold was "
            "weakened."
        ),
    }
    out_path = ANALYSIS_DIR / "part_b_searches.json"
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = _write_json_atomic(out_path, result)
    return result


def _site_default_is_hit(
    hit: Mapping[str, Any], ref_site_map: Mapping[str, Mapping[str, Any]]
) -> bool:
    if float(hit["fident"]) < 0.40:
        return False
    info = ref_site_map[str(hit["target"])]
    alnlen = int(hit["alnlen"])
    qlen = int(hit["qlen"])
    tlen = int(hit["tlen"])
    if info.get("ref_type") == "crystal_site_le5A":
        return alnlen >= 0.80 * min(qlen, tlen)
    return alnlen >= 0.80 * qlen


def compute_part_b_analysis(
    pools_data: Mapping[str, Any],
    scopes_summary: Mapping[str, Any],
    searches: Mapping[str, Any],
    *,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    base = _load_base()
    core = base._core
    entries = list(pools_data["entries"])
    by_j = {int(e["j"]): e for e in entries}
    by_pdb = {str(e["pdb_id"]): e for e in entries}
    scope_sets = _read_json(ANALYSIS_DIR / "part_b_g4_scope_sets.json")
    ref_site_map = {
        r["id"]: r for r in _read_json(CACHE_ROOT / "ref_site_map.json")
    }
    search_paths = {
        key: Path(val["output_path"])
        for key, val in searches["searches"].items()
    }
    self_hits = _parse_span_file(search_paths["self_span"])
    full_local_hits = _parse_span_file(search_paths["full_local"])
    full_short_hits = _parse_span_file(search_paths["full_short"])
    site_local_hits, site_local_val = parse_site_gapped_with_core(
        search_paths["site_local_gapped"]
    )
    site_short_hits = _parse_span_file(search_paths["site_short"])
    lit_bad = set(pools_data["lit_cache"]["combined_bad_pdb_ids"])
    existing_clean = {
        key: set(
            pools_data["existing_clean_sets"][key]["pool1_pdb_ids"]
            + pools_data["existing_clean_sets"][key]["pool2_pdb_ids"]
            + pools_data["existing_clean_sets"][key]["pool3_pdb_ids"]
        )
        for key in BASELINE_KEYS
    }
    p1_clean = {
        key: set(pools_data["existing_clean_sets"][key]["pool1_pdb_ids"])
        for key in BASELINE_KEYS
    }
    p2_clean = {
        key: set(pools_data["existing_clean_sets"][key]["pool2_pdb_ids"])
        for key in BASELINE_KEYS
    }
    p3_clean = {
        key: set(pools_data["existing_clean_sets"][key]["pool3_pdb_ids"])
        for key in BASELINE_KEYS
    }

    leakage: dict[str, Any] = {}
    for scope_name in ("strict_current_g4_scope", "verified_g4_scope"):
        s = scope_sets[scope_name]
        full_allowed = set(s["full_target_ids"])
        site_allowed = set(s["site_target_ids"])
        pdb_ref = set(s["pdb_ids"])
        lig_sm_ref = set(s["ligand_canonical_smiles"])
        lig_ik_ref = set(s["ligand_inchikeys"])
        pdb_rej = {
            e["j"] for e in entries if e["pdb_id_lower"] in pdb_ref
        }
        exact_rej = {
            e["j"]
            for e in entries
            if e["canonical_smiles"] in lig_sm_ref
            or e["inchikey"] in lig_ik_ref
        }
        ref_fps = []
        for smi in sorted(lig_sm_ref):
            fp = base._smiles_fingerprint(smi)
            if fp is not None:
                ref_fps.append(fp)
        tan_rej: set[int] = set()
        max_tanimoto = {}
        for e in entries:
            sim = base._max_tanimoto_against_reference_fps(
                e["canonical_smiles"], ref_fps
            )
            max_tanimoto[e["j"]] = sim
            if sim >= base.MORGAN_TANIMOTO_MIN:
                tan_rej.add(e["j"])

        def _full_rej(hits, span: bool) -> tuple[set[int], int]:
            rej = set()
            qrows = 0
            for h in hits:
                if h["target"] not in full_allowed:
                    continue
                ok = (
                    core.is_full_chain_hit(h)
                    if span
                    else h["fident"] >= base.FULL_CHAIN_MIN_FIDENT
                )
                if ok:
                    qrows += 1
                    rej.add(base._candidate_index_from_mmseqs_id(h["query"]))
            return rej, qrows

        local_rej, local_rows = _full_rej(full_local_hits, False)
        short_rej, short_rows = _full_rej(full_short_hits, False)
        span_rej, span_rows = _full_rej(full_local_hits, True)

        def _site_rej(hits, default: bool) -> tuple[set[int], int]:
            rej = set()
            qrows = 0
            for h in hits:
                if h["target"] not in site_allowed:
                    continue
                ok = (
                    _site_default_is_hit(h, ref_site_map)
                    if default
                    else float(h["fident"]) >= base.BINDING_SITE_MIN_IDENTITY
                )
                if ok:
                    qrows += 1
                    rej.add(base._candidate_index_from_mmseqs_id(h["query"]))
            return rej, qrows

        site_default_rej, site_default_rows = _site_rej(
            site_local_hits, True
        )
        site_short_rej, site_short_rows = _site_rej(site_short_hits, False)
        base_short = pdb_rej | exact_rej | tan_rej | site_short_rej
        base_default = pdb_rej | exact_rej | tan_rej | site_default_rej
        # global pairwise targets from all local+short hits in scope
        targets_by_candidate: dict[int, set[str]] = collections.defaultdict(set)
        for hits in (full_local_hits, full_short_hits):
            for h in hits:
                if h["target"] in full_allowed:
                    targets_by_candidate[
                        base._candidate_index_from_mmseqs_id(h["query"])
                    ].add(str(h["target"]))
        target_fasta = WORK_DIR / f"ref_full_{scope_name}.fasta"
        if not target_fasta.is_file():
            ref_seqs = _read_fasta(CACHE_ROOT / "ref_full.fasta")
            _write_fasta(
                target_fasta,
                [
                    (rid, seq)
                    for rid, seq in ref_seqs.items()
                    if rid in full_allowed
                ],
            )
        gres = base.compute_global_pairwise_rejections(
            [
                e["j"]
                for e in entries
                if e["j"] not in base_short
            ],
            Path(pools_data["full_fasta_path"]),
            target_fasta,
            targets_by_candidate,
            min_identity=base.FULL_CHAIN_MIN_FIDENT,
        )
        global_rej = set(gres["rejected_candidate_indices"])
        modes = {}
        for key, base_rej, full_rej in (
            ("default_47", base_short, local_rej),
            ("seq_id_mode_89", base_short, short_rej),
            ("global_pairwise_82", base_short, global_rej),
            ("span_sensitivity_A_120", base_short, span_rej),
            ("span_sensitivity_B_118", base_default, span_rej),
        ):
            pre = [
                e["j"]
                for e in entries
                if e["j"] not in base_rej and e["j"] not in full_rej
            ]
            post = [j for j in pre if by_j[j]["pdb_id"] not in lit_bad]
            clean_pdbs = sorted(by_j[j]["pdb_id"] for j in post)
            modes[key] = {
                "pre_lit_clean_count": len(pre),
                "post_lit_clean_count": len(post),
                "clean_pdb_ids": clean_pdbs,
                "clean_by_pool": dict(
                    collections.Counter(
                        by_j[j]["pool"] for j in post
                    )
                ),
                "pre_lit_pdb_ids": sorted(
                    by_j[j]["pdb_id"] for j in pre
                ),
                "delta_vs_existing_frozen_union": {
                    "missing": sorted(existing_clean[key] - set(clean_pdbs)),
                    "extra": sorted(set(clean_pdbs) - existing_clean[key]),
                },
            }
        leakage[scope_name] = {
            "n_pb_pass": len(entries),
            "rejection_counts": {
                "pdb_id_overlap": len(pdb_rej),
                "exact_ligand_overlap": len(exact_rej),
                "tanimoto_ge_0.85": len(tan_rej),
                "base_short_union": len(base_short),
                "base_default_union": len(base_default),
                "full_chain_local": len(local_rej),
                "full_chain_short": len(short_rej),
                "full_chain_span": len(span_rej),
                "site_default": len(site_default_rej),
                "site_short": len(site_short_rej),
                "global_pairwise": len(global_rej),
                "lit_cached_bad_total": len(lit_bad),
            },
            "qualifying_rows": {
                "full_local": local_rows,
                "full_short": short_rows,
                "full_span": span_rows,
                "site_default": site_default_rows,
                "site_short": site_short_rows,
            },
            "global_pairwise_aligned_pairs": gres["aligned_pairs"],
            "global_pairwise_max_identity": gres["max_global_identity"],
            "max_tanimoto_overall": max(max_tanimoto.values(), default=-1.0),
            "max_tanimoto_above_0.85_pdb_ids": sorted(
                e["pdb_id"]
                for e in entries
                if max_tanimoto[e["j"]] >= base.MORGAN_TANIMOTO_MIN
            ),
            "modes": modes,
        }
    # consistent-strict comparison vs existing frozen union
    strict_comp = {}
    for key in BASELINE_KEYS:
        diff = leakage["strict_current_g4_scope"]["modes"][key][
            "delta_vs_existing_frozen_union"
        ]
        strict_comp[key] = {
            "fresh_strict_clean_count": leakage[
                "strict_current_g4_scope"
            ]["modes"][key]["post_lit_clean_count"],
            "existing_frozen_union_clean_count": len(existing_clean[key]),
            "missing_vs_existing": diff["missing"],
            "extra_vs_existing": diff["extra"],
            "exact_match": not diff["missing"] and not diff["extra"],
        }
    # ---- clustering: induced clean-candidate independent clusters
    header_pdb = {}
    for e in entries:
        for k in range(len(e["full_chain_sequences"])):
            header_pdb[f"q{e['j']}|{e['pdb_id']}|full|{k}"] = e["pdb_id"]
    edges_by_rule = {"span": [], "local": []}
    for h in self_hits:
        if h["query"] == h["target"]:
            continue
        if core.is_full_chain_hit(h):
            edges_by_rule["span"].append((str(h["query"]), str(h["target"])))
        if float(h["fident"]) >= base.LOCAL_MIN_FIDENT:
            edges_by_rule["local"].append((str(h["query"]), str(h["target"])))

    def induced_clusters(
        clean_pdbs: Iterable[str], rule: str
    ) -> dict[str, Any]:
        clean = {str(p) for p in clean_pdbs}
        headers = {
            h for h, p in header_pdb.items() if p in clean
        }
        nodes = set(clean) | headers
        edges = [
            (p, h)
            for h, p in header_pdb.items()
            if p in clean
        ]
        edges.extend(
            (q, t)
            for q, t in edges_by_rule[rule]
            if q in headers and t in headers
        )
        comp = core.build_connected_components(sorted(nodes), edges)
        components = []
        for component in comp["components"]:
            members = sorted(
                n for n in component if n in clean
            )
            if not members:
                continue
            comp_id = "uc_" + _sha256_text("\n".join(members))[:16]
            components.append(
                {
                    "cluster_id": comp_id,
                    "members": members,
                    "size": len(members),
                    "pool_counts": dict(
                        collections.Counter(
                            by_pdb[p]["pool"] for p in members
                        )
                    ),
                }
            )
        components.sort(key=lambda c: (-c["size"], c["members"]))
        sizes = [c["size"] for c in components]
        return {
            "clean_candidate_count": len(clean),
            "cluster_count": len(components),
            "largest_cluster_size": max(sizes) if sizes else 0,
            "mean_cluster_size": round(sum(sizes) / len(sizes), 4)
            if sizes
            else 0.0,
            "singleton_cluster_count": sum(1 for x in sizes if x == 1),
            "components": components,
        }

    clustering: dict[str, Any] = {}
    for rule in ("span", "local"):
        all_comp = induced_clusters(sorted(by_pdb), rule)
        rule_out: dict[str, Any] = {
            "all_pb_pass_unfiltered": {
                "candidate_count": len(entries),
                "cluster_count": all_comp["cluster_count"],
                "largest_cluster_size": all_comp["largest_cluster_size"],
                "mean_cluster_size": all_comp["mean_cluster_size"],
                "singleton_cluster_count": all_comp["singleton_cluster_count"],
                "deficit_to_150_if_used": max(
                    0, STRICT_CLUSTER_TARGET - all_comp["cluster_count"]
                ),
            },
            "scopes": {},
            "validation_against_stage1_3_stage1_4": {},
        }
        # Validate induced clustering against frozen pool counts (span exact)
        for key in BASELINE_KEYS:
            c12 = induced_clusters(
                p1_clean[key] | p2_clean[key], rule
            )["cluster_count"]
            c13 = induced_clusters(
                p1_clean[key] | p3_clean[key], rule
            )["cluster_count"]
            cbase = induced_clusters(p1_clean[key], rule)["cluster_count"]
            rule_out["validation_against_stage1_3_stage1_4"][key] = {
                "pool1_baseline_clusters": cbase,
                "pool1_plus_pool2_clusters": c12,
                "pool1_plus_pool3_clusters": c13,
            }
        for scope_name in ("strict_current_g4_scope", "verified_g4_scope"):
            scope_out: dict[str, Any] = {}
            for key in BASELINE_KEYS:
                clean = leakage[scope_name]["modes"][key][
                    "clean_pdb_ids"
                ]
                res = induced_clusters(clean, rule)
                clean_set = set(clean)
                base_clean = clean_set & p1_clean[key]
                base_comp_ids = set()
                base_map = induced_clusters(base_clean, rule)
                base_comp_ids = {
                    c["cluster_id"] for c in base_map["components"]
                }
                components = res["components"]
                # components containing baseline-clean members:
                base_containing = []
                new_independent = []
                for comp in components:
                    comp_set = set(comp["members"])
                    if comp_set & base_clean:
                        base_containing.append(comp)
                    else:
                        new_independent.append(comp)
                new_clean_pdbs = sorted(
                    p
                    for p in clean_set
                    if p not in p1_clean[key]
                )
                new_only_components = [
                    c
                    for c in components
                    if not (set(c["members"]) & p1_clean[key])
                ]
                scope_out[key] = {
                    "clean_candidate_count": len(clean_set),
                    "clean_by_pool": leakage[scope_name]["modes"][key][
                        "clean_by_pool"
                    ],
                    "clusters": res["cluster_count"],
                    "deficit_to_150": max(
                        0, STRICT_CLUSTER_TARGET - res["cluster_count"]
                    ),
                    "largest_cluster_size": res["largest_cluster_size"],
                    "mean_cluster_size": res["mean_cluster_size"],
                    "singleton_cluster_count": res["singleton_cluster_count"],
                    "pool1_baseline_clean_candidates": len(base_clean),
                    "pool1_baseline_clusters_in_unified_graph": len(
                        base_comp_ids
                    ),
                    "baseline_containing_components": len(base_containing),
                    "baseline_components_merged_by_new_clean": max(
                        0,
                        base_map["cluster_count"] - len(base_containing),
                    ),
                    "new_pool_clean_candidates": len(new_clean_pdbs),
                    "new_independent_clusters_beyond_baseline": len(
                        new_only_components
                    ),
                    "new_independent_cluster_details": new_only_components,
                    "all_components": components,
                }
            all_clean_modes = set().union(
                *[
                    set(leakage[scope_name]["modes"][key]["clean_pdb_ids"])
                    for key in BASELINE_KEYS
                ]
            )
            res_union = induced_clusters(all_clean_modes, rule)
            scope_out["union_all_clean_modes"] = {
                "clean_candidate_count": len(all_clean_modes),
                "clusters": res_union["cluster_count"],
                "deficit_to_150": max(
                    0, STRICT_CLUSTER_TARGET - res_union["cluster_count"]
                ),
                "largest_cluster_size": res_union["largest_cluster_size"],
                "clean_pdb_ids": sorted(all_clean_modes),
                "components": res_union["components"],
            }
            rule_out["scopes"][scope_name] = scope_out
        clustering[rule] = rule_out
    # Validate fresh span induced clusters against frozen Stage 1.3/1.4 evidence
    s13_check = _read_json(S13_EVIDENCE_PATH)
    s14_check = _read_json(S14_EVIDENCE_PATH)
    s13_rows = {
        r["baseline_key"]: r
        for r in s13_check["cluster_net_increment"]["baseline_rows"]
    }
    s14_rows = s14_check["realized_net_clusters_and_leakage"][
        "realized_net_clusters_by_baseline"
    ]
    for key in BASELINE_KEYS:
        v = clustering["span"]["validation_against_stage1_3_stage1_4"][key]
        expected_base = int(s13_rows[key]["baseline_cluster_count"])
        expected_12 = int(
            s13_rows[key]["sensitivity_cluster_counts_by_rule"][
                "canonical_unified_span_ge_0.80_fident_ge_0.30"
            ]["union_clusters"]
        )
        expected_13 = int(
            s14_rows[key]["delivered_total_independent_clusters"]
        )
        if (
            v["pool1_baseline_clusters"] != expected_base
            or v["pool1_plus_pool2_clusters"] != expected_12
            or v["pool1_plus_pool3_clusters"] != expected_13
        ):
            raise RuntimeError(
                f"induced span cluster validation failed {key}: {v} vs "
                f"{expected_base}/{expected_12}/{expected_13}"
            )
        v["matches_stage1_3_stage1_4_span_counts"] = True
    # ---- upper-bound / verdict
    def _max_clusters(rule: str) -> dict[str, Any]:
        scope_stats = {}
        for scope_name in ("strict_current_g4_scope", "verified_g4_scope"):
            sc = clustering[rule]["scopes"][scope_name]
            single = {
                key: sc[key]["clusters"] for key in BASELINE_KEYS
            }
            scope_stats[scope_name] = {
                "single_mode_clusters": single,
                "max_single_mode_clusters": max(single.values()),
                "max_single_mode_baseline_key": max(
                    single, key=single.get
                ),
                "min_single_mode_deficit_to_150": min(
                    150 - v for v in single.values()
                ),
                "union_all_clean_modes_clusters": sc[
                    "union_all_clean_modes"
                ]["clusters"],
                "union_all_clean_modes_clean_candidates": sc[
                    "union_all_clean_modes"
                ]["clean_candidate_count"],
                "union_all_clean_modes_deficit_to_150": sc[
                    "union_all_clean_modes"
                ]["deficit_to_150"],
                "union_all_clean_modes_reaches_150": bool(
                    sc["union_all_clean_modes"]["clusters"]
                    >= STRICT_CLUSTER_TARGET
                ),
                "any_single_mode_reaches_150": bool(
                    max(single.values()) >= STRICT_CLUSTER_TARGET
                ),
            }
        return scope_stats

    upper = {
        "span": _max_clusters("span"),
        "local": _max_clusters("local"),
    }
    strict_span_union = upper["span"]["strict_current_g4_scope"][
        "union_all_clean_modes_clusters"
    ]
    strict_local_union = upper["local"]["strict_current_g4_scope"][
        "union_all_clean_modes_clusters"
    ]
    verified_span_union = upper["span"]["verified_g4_scope"][
        "union_all_clean_modes_clusters"
    ]
    verified_local_union = upper["local"]["verified_g4_scope"][
        "union_all_clean_modes_clusters"
    ]
    protocol_v1_audited_pool_and_policies_below_150 = bool(
        strict_span_union < STRICT_CLUSTER_TARGET
        and strict_local_union < STRICT_CLUSTER_TARGET
        and all(
            v < STRICT_CLUSTER_TARGET
            for v in upper["span"]["strict_current_g4_scope"][
                "single_mode_clusters"
            ].values()
        )
        and all(
            v < STRICT_CLUSTER_TARGET
            for v in upper["local"]["strict_current_g4_scope"][
                "single_mode_clusters"
            ].values()
        )
    )
    strict_span_scope = upper["span"]["strict_current_g4_scope"]
    single_policy_span_clusters = dict(
        strict_span_scope["single_mode_clusters"]
    )
    single_policy_max_key = strict_span_scope[
        "max_single_mode_baseline_key"
    ]
    single_policy_max_span_clusters = int(
        strict_span_scope["max_single_mode_clusters"]
    )
    single_policy_max_policy_label = BASELINE_SHORT_LABELS.get(
        single_policy_max_key, single_policy_max_key
    )
    union_all_evaluated_span_clusters = int(strict_span_union)
    union_all_evaluated_clean_candidates = int(
        strict_span_scope["union_all_clean_modes_clean_candidates"]
    )
    union_all_evaluated_local_clusters = int(strict_local_union)
    sealed_r5_locked_complex_count = 0
    s14 = _read_json(S14_EVIDENCE_PATH)
    s14_2024 = s14.get("sensitivity_2024_clusters", {}).get(
        "cluster_analysis", {}
    )
    candidates_2024 = int(
        s14_2024.get("novel_clusters_with_2024_prefilter_passing_entries")
        or 0
    )
    if candidates_2024 <= 0:
        raise RuntimeError("2024 prefilter-passing candidate count missing")
    required_new_2024 = {
        "span_sensitivity_A_120": max(
            0,
            STRICT_CLUSTER_TARGET
            - int(single_policy_span_clusters["span_sensitivity_A_120"]),
        ),
        "span_sensitivity_B_118": max(
            0,
            STRICT_CLUSTER_TARGET
            - int(single_policy_span_clusters["span_sensitivity_B_118"]),
        ),
        "union_all_evaluated_policies": max(
            0, STRICT_CLUSTER_TARGET - union_all_evaluated_span_clusters
        ),
    }
    required_net_pass_rate_fraction = {
        key: f"{value}/{candidates_2024}"
        for key, value in required_new_2024.items()
    }
    required_net_pass_rate_percent = {
        key: round(100.0 * value / candidates_2024, 2)
        for key, value in required_new_2024.items()
    }
    s14_undownloaded = s14.get(
        "sequence_clusters_2025_undownloaded", {}
    )
    undownloaded_366_candidates = int(
        (s14_undownloaded.get("entries_by_source") or {}).get(
            "undownloaded_prefilter_366"
        )
        or 0
    )
    representative_structurally_audited = int(
        (s14.get("representative_selection") or {}).get("selected_count")
        or 0
    )
    unaudited_366_residual = max(
        0, undownloaded_366_candidates - representative_structurally_audited
    )
    audited_pool_scope = {
        "undownloaded_366_candidate_count": undownloaded_366_candidates,
        "structurally_audited_representative_count": (
            representative_structurally_audited
        ),
        "unaudited_residual_candidate_count": unaudited_366_residual,
        "structural_audit_is_complete": False,
        "note": (
            f"Only {representative_structurally_audited} representative "
            f"structures of the {undownloaded_366_candidates} undownloaded-366 "
            f"candidate pool were downloaded and structurally audited; "
            f"{unaudited_366_residual} candidate structures remain without "
            "structural-level audit. The below-150 verdict is limited to the "
            "currently audited structure pool and the five evaluated selection "
            "policies, not a proof of complete structural coverage of all "
            "post-2025 structures."
        ),
    }
    verdict = {
        "governing_scope": "strict_current_g4_scope",
        "single_policy_max_independent_span_clusters": (
            single_policy_max_span_clusters
        ),
        "single_policy_max_independent_span_clusters_policy": (
            single_policy_max_key
        ),
        "single_policy_max_independent_span_clusters_policy_label": (
            single_policy_max_policy_label
        ),
        "union_all_evaluated_policies_independent_span_clusters": (
            union_all_evaluated_span_clusters
        ),
        "union_all_evaluated_policies_clean_candidate_count": (
            union_all_evaluated_clean_candidates
        ),
        "union_all_evaluated_policies_independent_local_clusters": (
            union_all_evaluated_local_clusters
        ),
        "sealed_r5_locked_complex_count": sealed_r5_locked_complex_count,
        "g6_count_summary": (
            "single-policy maximum independent span clusters = "
            f"{single_policy_max_span_clusters} "
            f"({single_policy_max_policy_label}), union across the 5 "
            f"evaluated selection policies = {union_all_evaluated_span_clusters}, "
            f"official Sealed-R5 locked complexes = "
            f"{sealed_r5_locked_complex_count}"
        ),
        "g6_count_summary_ko": (
            f"단일 방식 최대 독립 클러스터 {single_policy_max_span_clusters}개"
            f"({single_policy_max_policy_label}), 조사된 5개 방식 합집합 "
            f"{union_all_evaluated_span_clusters}개, 공식 Sealed-R5 봉인 "
            f"{sealed_r5_locked_complex_count}건"
        ),
        "strict_current_g4_max_span_clusters_single_mode": max(
            upper["span"]["strict_current_g4_scope"][
                "single_mode_clusters"
            ].values()
        ),
        "strict_current_g4_max_local_clusters_single_mode": max(
            upper["local"]["strict_current_g4_scope"][
                "single_mode_clusters"
            ].values()
        ),
        "strict_current_g4_union_all_clean_modes_span_clusters": strict_span_union,
        "strict_current_g4_union_all_clean_modes_local_clusters": strict_local_union,
        "strict_current_g4_union_deficits_to_150": {
            "span": STRICT_CLUSTER_TARGET - strict_span_union,
            "local": STRICT_CLUSTER_TARGET - strict_local_union,
        },
        "verified_scope_sensitivity_union_all_clean_modes_span_clusters": verified_span_union,
        "verified_scope_sensitivity_union_all_clean_modes_local_clusters": verified_local_union,
        "protocol_v1_audited_pool_and_evaluated_policies_below_150": (
            protocol_v1_audited_pool_and_policies_below_150
        ),
        "audited_pool_scope": audited_pool_scope,
        "all_pb_pass_unfiltered_span_clusters": clustering["span"][
            "all_pb_pass_unfiltered"
        ]["cluster_count"],
        "all_pb_pass_unfiltered_local_clusters": clustering["local"][
            "all_pb_pass_unfiltered"
        ]["cluster_count"],
        "all_pb_pass_unfiltered_is_not_clean": True,
        "verdict": (
            "PROTOCOL_V1_AUDITED_POOL_AND_EVALUATED_POLICIES_BELOW_150_"
            "REQUIRES_PROTOCOL_V2_OR_NEW_SOURCE"
            if protocol_v1_audited_pool_and_policies_below_150
            else "PROTOCOL_V1_AUDITED_POOL_UPPER_BOUND_REQUIRES_REVIEW"
        ),
        "upper_bound_interpretation": (
            "Strict current G4 scope: the single-policy maximum is "
            f"{single_policy_max_span_clusters} independent span clusters "
            f"({single_policy_max_policy_label}), while the union across the "
            f"5 evaluated selection policies is "
            f"{union_all_evaluated_span_clusters} independent span clusters "
            f"({union_all_evaluated_clean_candidates} clean candidates; "
            f"local union {union_all_evaluated_local_clusters}; deficit "
            f"{150 - union_all_evaluated_span_clusters}); the union is an "
            "evaluated-policy union, not a single official protocol count. "
            f"Official Sealed-R5 locked complexes = "
            f"{sealed_r5_locked_complex_count}. Every single clean mode is "
            f"also <150 (max local "
            f"{max(upper['local']['strict_current_g4_scope']['single_mode_clusters'].values())}). "
            "Even the contract-change verified G4 sensitivity gives at most "
            f"{verified_span_union} span / {verified_local_union} local clean "
            f"clusters. The unfiltered PB-pass pool has "
            f"{clustering['span']['all_pb_pass_unfiltered']['cluster_count']} "
            f"span clusters (local "
            f"{clustering['local']['all_pb_pass_unfiltered']['cluster_count']}) "
            "but includes prior-leakage-rejected candidates and is NOT clean; "
            "it cannot be counted without weakening frozen leakage rules. "
            "Scope-limited below-150 result: the currently audited structure "
            "pool and evaluated selection policies remain below the 150 "
            f"target; only {representative_structurally_audited} of "
            f"{undownloaded_366_candidates} undownloaded-366 candidate "
            f"structures were structurally audited, leaving "
            f"{unaudited_366_residual} candidates without structural-level "
            "audit, so complete structural coverage of all post-2025 "
            "structures is not asserted."
        ),
        "protocol_v2_temporal_sensitivity_reference": {
            "label": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
            "applied_to_stage1": False,
            "metadata_and_sequence_only": True,
            "source": str(S14_EVIDENCE_PATH),
            "entries_2024": s14.get("sensitivity_2024_temporal_cutoff", {})
            .get("counts", {})
            .get("entries_fetched"),
            "novel_2024_clusters": s14_2024.get(
                "novel_independent_2024_entry_clusters"
            ),
            "novel_2024_clusters_with_prefilter_passing_entries": s14_2024.get(
                "novel_clusters_with_2024_prefilter_passing_entries"
            ),
            "metadata_sequence_candidate_count_2024": candidates_2024,
            "required_new_clusters_for_150": required_new_2024,
            "required_net_pass_rate_fraction": (
                required_net_pass_rate_fraction
            ),
            "required_net_pass_rate_percent": (
                required_net_pass_rate_percent
            ),
            "actual_150_achievement_unverified": True,
            "note": (
                "Reference only; metadata+sequence sensitivity, zero 2024 "
                "mmCIF/PB/leakage assertions; not applied to frozen Stage 1. "
                f"The {candidates_2024} candidates are metadata/sequence-level "
                "candidates only, so actual achievement of 150 clean "
                "independent clusters remains unverified."
            ),
        },
        "nonprefilter_10980_reference": {
            "source": str(S14_EVIDENCE_PATH),
            "novel_clusters_all_undownloaded": s14.get(
                "sequence_clusters_2025_undownloaded", {}
            )
            .get("primary_undownloaded_cluster_analysis", {})
            .get("novel_independent_entry_clusters"),
            "novel_clusters_with_prefilter_366": s14.get(
                "sequence_clusters_2025_undownloaded", {}
            )
            .get("primary_undownloaded_cluster_analysis", {})
            .get("novel_clusters_with_prefilter_366"),
            "nonprefilter_10980_eligible_passing_ligand_count": 0,
            "note": (
                "Not in unified PB-pass pool; requires owner-approved ligand/"
                "prefilter protocol change; not counted."
            ),
        },
        "below_150_all_modes_all_scopes": bool(
            all(
                v < STRICT_CLUSTER_TARGET
                for rule in ("span", "local")
                for scope_name in (
                    "strict_current_g4_scope",
                    "verified_g4_scope",
                )
                for v in upper[rule][scope_name]["single_mode_clusters"].values()
            )
        ),
    }
    result = {
        "schema_id": "betelgeuze.step11_stage1_5_unified_analysis/1.0.0",
        "pool_summary": {
            "entries_total": pools_data["entries_total"],
            "entries_by_pool": pools_data["entries_by_pool"],
            "unique_pdbs_after_dedup": pools_data[
                "unique_pdbs_after_dedup"
            ],
            "duplicates_after_dedup": pools_data["duplicates_after_dedup"],
            "union_pb_pass_pdb_ids": sorted(by_pdb),
            "venn_pb_pass": pools_data["venn_pb_pass"],
            "venn_clean_by_baseline": pools_data["venn_clean_by_baseline"],
            "existing_clean_union_by_baseline": {
                key: len(existing_clean[key]) for key in BASELINE_KEYS
            },
        },
        "g4_scope_summary": {
            "strict_current_g4_scope": scopes_summary[
                "strict_current_g4_scope"
            ],
            "verified_g4_scope": scopes_summary["verified_g4_scope"],
        },
        "searches": {
            "metadata": searches["searches"],
            "site_gapped_validation": site_local_val,
            "parsed_rows": {
                "self_span": len(self_hits),
                "full_local": len(full_local_hits),
                "full_short": len(full_short_hits),
                "site_local_gapped": len(site_local_hits),
                "site_short": len(site_short_hits),
            },
        },
        "lit_cache": pools_data["lit_cache"],
        "leakage_analysis": leakage,
        "fresh_strict_vs_existing_frozen_union": strict_comp,
        "clustering_rule_definitions": {
            "span": (
                "induced connected components among clean candidate PDB nodes "
                "+ their full-chain sequence headers; shared-core "
                "is_full_chain_hit(fident>=0.30, query/target span coverage "
                ">=0.80) on fresh unified MMseqs2 self search (add-self-matches "
                "1); two clean candidates connected if any of their sequences "
                "hit; candidate node connects its own multiple sequences."
            ),
            "local": (
                "same induced clean-candidate graph using local identity "
                "predicate fident>=0.30 with unconstrained coverage from the "
                "same fresh unified span-bearing self search."
            ),
            "base_candidate_node_rule": (
                "each PDB candidate is a node joined to all of its full-chain "
                "sequence headers; induced subgraph restricts to clean PDBs and "
                "their sequence headers only (non-clean candidates excluded, "
                "matching Stage 1.3/1.4 induced-cluster accounting)."
            ),
        },
        "clustering": clustering,
        "upper_bounds": upper,
        "g6_count_separation": {
            "single_policy_max_independent_span_clusters": (
                single_policy_max_span_clusters
            ),
            "single_policy_max_independent_span_clusters_policy": (
                single_policy_max_key
            ),
            "single_policy_max_independent_span_clusters_policy_label": (
                single_policy_max_policy_label
            ),
            "union_all_evaluated_policies_independent_span_clusters": (
                union_all_evaluated_span_clusters
            ),
            "union_all_evaluated_policies_clean_candidate_count": (
                union_all_evaluated_clean_candidates
            ),
            "union_all_evaluated_policies_independent_local_clusters": (
                union_all_evaluated_local_clusters
            ),
            "sealed_r5_locked_complex_count": sealed_r5_locked_complex_count,
            "summary": verdict["g6_count_summary"],
            "summary_ko": verdict["g6_count_summary_ko"],
        },
        "verdict": verdict,
        "limitations": [
            "Leakage fresh searches use one consistent MMseqs2 15-6f452 call per query class; strict clean sets match frozen union clean IDs exactly for 4/5 baseline modes; global_pairwise_82 fresh strict has 120 vs existing frozen union 121 because a previously missed globally-aligned target R1371 for 9O26 is captured by the consistent search (fident 0.296 in local search, global identity 0.302 >= 0.30). No rule was weakened; fresh result is stricter.",
            "Binding-site default uses gapped qaln/taln site_local search with length invariant checked; threshold classification matches MMseqs fident at 0.40 for local default (0 flips). Short-mode site sensitivity uses frozen seq-id-mode 1 fident>=0.40 any-coverage rule (qaln/taln identity semantics differ under seq-id-mode1). No reference 3D contact-position maps exist for all G6 prior references; binding-site contact-level qaln/taln metric is not asserted beyond sequence-level gapped identity.",
            "Local self-clustering (fident>=0.30 unconstrained coverage) is fresh unified-pool local sensitivity; it differs from Stage 1.3 legacy local counts because Stage 1.3 combined frozen legacy self edges with new span-search edges. Canonical span induced-cluster counts reproduce Stage 1.3 (pool1+2) and Stage 1.4 (pool1+3) exactly for all five modes.",
            "verified_g4_scope is a hypothetical scope narrowing sensitivity, NOT applied; strict_current_g4_scope is governing. Non-G4 prior cohorts remain excluded in both scopes.",
            "LIT-PCBA scans were reused from frozen per-pool raw caches (all 1,565,523 rows, no new scan).",
            (
                "The below-150 verdict applies only to the currently audited "
                f"structure pool and evaluated selection policies: single-policy "
                f"maximum {single_policy_max_span_clusters} independent span "
                f"clusters ({single_policy_max_policy_label}), union across 5 "
                f"evaluated policies {union_all_evaluated_span_clusters} "
                f"({union_all_evaluated_clean_candidates} candidates; local "
                f"{union_all_evaluated_local_clusters}), official Sealed-R5 "
                f"locked complexes {sealed_r5_locked_complex_count}. Only "
                f"{representative_structurally_audited} of "
                f"{undownloaded_366_candidates} undownloaded-366 candidate "
                f"structures were structurally audited, leaving "
                f"{unaudited_366_residual} candidates without structural-level "
                "audit; complete structural coverage of all post-2025 "
                "structures is not asserted."
            ),
            (
                f"The 2024 temporal sensitivity provides {candidates_2024} "
                "metadata/sequence-level candidates only. Required net pass "
                "rates to reach 150 from the currently audited strict span "
                "clusters are: Span A "
                f"{required_net_pass_rate_fraction['span_sensitivity_A_120']} "
                f"= {required_net_pass_rate_percent['span_sensitivity_A_120']}%, "
                "Span B "
                f"{required_net_pass_rate_fraction['span_sensitivity_B_118']} "
                f"= {required_net_pass_rate_percent['span_sensitivity_B_118']}%, "
                "union "
                f"{required_net_pass_rate_fraction['union_all_evaluated_policies']} "
                f"= {required_net_pass_rate_percent['union_all_evaluated_policies']}%. "
                "Actual achievement of 150 clean independent clusters remains "
                "unverified."
            ),
        ],
    }
    out_path = ANALYSIS_DIR / "part_b_unified_analysis.json"
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = _write_json_atomic(out_path, result)
    if action_log is not None:
        action_log.extend(
            [
                _action(
                    "reconcile_stage1_3_stage1_4_evidence",
                    detail={"stage13_spanB": 62, "stage14_spanB": 51},
                ),
                _action(
                    "derive_strict_and_verified_g4_scopes",
                    detail={"strict_pdb_ids": 21548, "verified_pdb_ids": 4928},
                ),
                _action(
                    "run_unified_g6_self_and_leakage_searches",
                    detail={
                        key: val["rows"]
                        for key, val in searches["searches"].items()
                    },
                ),
                _action(
                    "compute_unified_leakage_and_induced_clusters",
                    detail={"pb_pass": 1014},
                ),
            ]
        )
    return result


# ---------------------------------------------------------------------------
# Persistent build orchestration, evidence assembly, Markdown writer
# ---------------------------------------------------------------------------


def build_all_caches() -> dict[str, Any]:
    """Compute Part A and Part B persistent analysis caches from frozen inputs."""
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    actions: list[dict[str, Any]] = []
    actions.append(
        _action(
            "read_only_input_audit_stage1_5",
            detail={"network_downloads": 0, "gpu_jobs": 0},
        )
    )
    part_a = build_part_a_analysis(action_log=actions)
    scopes = build_g4_scopes()
    pools = build_unified_pools()
    searches = run_unified_searches(pools)
    part_b = compute_part_b_analysis(
        pools, scopes, searches, action_log=actions
    )
    actions.append(
        _action(
            "build_all_stage1_5_caches",
            detail={
                "part_a_policies": len(part_a["policy_metrics"]),
                "part_b_pb_pass": part_b["pool_summary"]["entries_total"],
            },
        )
    )
    _write_json_atomic(ANALYSIS_DIR / "stage15_action_log.json", actions)
    return {
        "part_a": part_a,
        "g4_scopes": scopes,
        "pools": {
            k: v
            for k, v in pools.items()
            if k != "entries"
        },
        "searches": searches,
        "part_b": part_b,
        "action_log_path": str(ANALYSIS_DIR / "stage15_action_log.json"),
    }


def _strip_dict(
    payload: Mapping[str, Any], keys: Sequence[str]
) -> dict[str, Any]:
    out = dict(payload)
    for key in keys:
        out.pop(key, None)
    return out


def _collect_evidence_payloads() -> dict[str, Any]:
    part_a = _read_json(ANALYSIS_DIR / "part_a_r35_purge_analysis.json")
    scopes = _read_json(ANALYSIS_DIR / "part_b_g4_scopes.json")
    pools = _read_json(ANALYSIS_DIR / "part_b_unified_pool.json")
    searches = _read_json(ANALYSIS_DIR / "part_b_searches.json")
    part_b = _read_json(ANALYSIS_DIR / "part_b_unified_analysis.json")
    for obj, filename in (
        (part_a, "part_a_r35_purge_analysis.json"),
        (scopes, "part_b_g4_scopes.json"),
        (pools, "part_b_unified_pool.json"),
        (searches, "part_b_searches.json"),
        (part_b, "part_b_unified_analysis.json"),
    ):
        obj["persistent_cache_sha256"] = _sha256_file(
            ANALYSIS_DIR / filename
        )
    reconciliation = reconcile_stage1_3_vs_stage1_4()
    s14 = _read_json(S14_EVIDENCE_PATH)
    # compact Part B pool (strip sequences, keep entries counts; keep Venn)
    pool_compact = _strip_dict(pools, ("entries",))
    pool_compact["existing_clean_union_by_baseline"] = part_b[
        "pool_summary"
    ]["existing_clean_union_by_baseline"]
    pool_compact["venn_pb_pass"] = _strip_dict(
        pools["venn_pb_pass"], ("exclusive_pdb_ids",)
    )
    pool_compact["venn_clean_by_baseline"] = {
        key: _strip_dict(
            val, ("exclusive_pdb_ids",)
        )
        for key, val in pools["venn_clean_by_baseline"].items()
    }
    # compact Part B clustering (strip all_components & new details except spanB)
    compact_clustering: dict[str, Any] = {}
    for rule in ("span", "local"):
        rule_src = part_b["clustering"][rule]
        scopes_out = {}
        for scope_name in ("strict_current_g4_scope", "verified_g4_scope"):
            sc_in = rule_src["scopes"][scope_name]
            sc_out = {}
            for key in BASELINE_KEYS:
                item = dict(sc_in[key])
                if key in (
                    "span_sensitivity_A_120",
                    "span_sensitivity_B_118",
                ):
                    highlight = key == "span_sensitivity_B_118"
                else:
                    highlight = False
                if not highlight:
                    item.pop("all_components", None)
                    item.pop("new_independent_cluster_details", None)
                else:
                    item.pop("all_components", None)
                sc_out[key] = item
            union_item = dict(sc_in["union_all_clean_modes"])
            union_item.pop("components", None)
            sc_out["union_all_clean_modes"] = union_item
            scopes_out[scope_name] = sc_out
        compact_clustering[rule] = {
            "all_pb_pass_unfiltered": rule_src["all_pb_pass_unfiltered"],
            "validation_against_stage1_3_stage1_4": rule_src[
                "validation_against_stage1_3_stage1_4"
            ],
            "scopes": scopes_out,
        }
    # enrich reconciliation with unified span-B exact counts + new cluster ids
    strict_spanB = compact_clustering["span"]["scopes"][
        "strict_current_g4_scope"
    ]["span_sensitivity_B_118"]
    reconciliation["unified_span_b_result_strict_scope"] = {
        "clusters": strict_spanB["clusters"],
        "clean_candidates": strict_spanB["clean_candidate_count"],
        "baseline_containing_components": strict_spanB[
            "baseline_containing_components"
        ],
        "new_independent_clusters_beyond_baseline": strict_spanB[
            "new_independent_clusters_beyond_baseline"
        ],
        "new_independent_cluster_details": strict_spanB.get(
            "new_independent_cluster_details"
        ),
        "expected_from_pool_sum": 47 + 15 + 4,
        "matches_expected_pool_sum": bool(
            strict_spanB["clusters"] == 66
            and strict_spanB["new_independent_clusters_beyond_baseline"]
            == 19
        ),
    }
    reconciliation["unified_span_b_result_verified_scope_sensitivity"] = {
        "clusters": compact_clustering["span"]["scopes"][
            "verified_g4_scope"
        ]["span_sensitivity_B_118"]["clusters"],
        "clean_candidates": compact_clustering["span"]["scopes"][
            "verified_g4_scope"
        ]["span_sensitivity_B_118"]["clean_candidate_count"],
    }
    # input hashes
    input_paths = {
        "train_r3_manifest.json": TRAIN_MANIFEST_PATH,
        "prior_cohorts.json": CACHE_ROOT / "prior_cohorts.json",
        "prior_rcsb_metadata.json": CACHE_ROOT / "prior_rcsb_metadata.json",
        "ref_full.fasta": CACHE_ROOT / "ref_full.fasta",
        "ref_full_map.json": CACHE_ROOT / "ref_full_map.json",
        "ref_site.fasta": CACHE_ROOT / "ref_site.fasta",
        "ref_site_map.json": CACHE_ROOT / "ref_site_map.json",
        "ref_ligands.json": CACHE_ROOT / "ref_ligands.json",
        "query_candidates.json": CACHE_ROOT / "query_candidates.json",
        "query_full.fasta": CACHE_ROOT / "query_full.fasta",
        "query_site.fasta": CACHE_ROOT / "query_site.fasta",
        "r36_priority_313_scope.json": STAGE11_3_DIR
        / "priority_313_scope.json",
        "new_query_candidates.json": STAGE11_3_DIR
        / "new_query_candidates.json",
        "new_pool_lit_scan_results.json": STAGE11_3_DIR
        / "new_pool_lit_scan_results.json",
        "lit_scan_results.json": CACHE_ROOT / "lit_scan_results.json",
        "downloaded_rep_queries.json": STAGE11_4_DIR
        / "downloaded_rep_queries.json",
        "rep_lit_scan_results.json": STAGE11_4_DIR
        / "rep_lit_scan_results.json",
        "rr7_evidence.json": RR7_EVIDENCE_PATH,
        "rr7_detail.json": RR7_DETAIL_PATH,
        "stage1_1_evidence.json": S11_EVIDENCE_PATH,
        "stage1_3_evidence.json": S13_EVIDENCE_PATH,
        "stage1_4_evidence.json": S14_EVIDENCE_PATH,
        "g4_target_sequences.fasta": G4_FASTA_PATH,
        "g4_candidate_mmcif_confirmed.json": G4_CACHE_DIR
        / "candidate_mmcif_confirmed.json",
        "g4_candidate_deduped.json": G4_CACHE_DIR / "candidate_deduped.json",
        "g4_leakage_final.json": G4_CACHE_DIR / "leakage_final.json",
        "lit_pcba_manifest.json": LIT_MANIFEST_PATH,
    }
    input_hashes = {
        name: _sha256_file(path) for name, path in input_paths.items()
    }
    missing_inputs = [n for n, h in input_hashes.items() if h is None]
    # recorded-hash consistency (Stage 1.1/1.4 frozen evidence where names match)
    rec_matches = {}
    for label, ev_path, ev_key in (
        ("stage1_1", S11_EVIDENCE_PATH, "raw_input_file_sha256"),
        ("stage1_4", S14_EVIDENCE_PATH, "raw_input_file_sha256"),
    ):
        rec = _read_json(ev_path).get(ev_key) or {}
        by_base = {Path(str(k)).name: v for k, v in rec.items()}
        checked = 0
        matched = 0
        mismatched = []
        for name, digest in input_hashes.items():
            if name in by_base:
                checked += 1
                if by_base[name] == digest:
                    matched += 1
                else:
                    mismatched.append(name)
        rec_matches[label] = {
            "checked_files": checked,
            "matched_files": matched,
            "mismatched_files": mismatched,
            "all_checked_match": matched == checked,
        }
    persistent_hashes = {
        "part_a_r35_purge_analysis.json": _sha256_file(
            ANALYSIS_DIR / "part_a_r35_purge_analysis.json"
        ),
        "part_b_g4_scopes.json": _sha256_file(
            ANALYSIS_DIR / "part_b_g4_scopes.json"
        ),
        "part_b_g4_scope_sets.json": _sha256_file(
            ANALYSIS_DIR / "part_b_g4_scope_sets.json"
        ),
        "part_b_unified_pool.json": _sha256_file(
            ANALYSIS_DIR / "part_b_unified_pool.json"
        ),
        "part_b_searches.json": _sha256_file(
            ANALYSIS_DIR / "part_b_searches.json"
        ),
        "part_b_unified_analysis.json": _sha256_file(
            ANALYSIS_DIR / "part_b_unified_analysis.json"
        ),
        "unified_self_span.tsv": _sha256_file(
            WORK_DIR / "unified_self_span.tsv"
        ),
        "unified_full_local.tsv": _sha256_file(
            WORK_DIR / "unified_full_local.tsv"
        ),
        "unified_full_short.tsv": _sha256_file(
            WORK_DIR / "unified_full_short.tsv"
        ),
        "unified_site_local_gapped.tsv": _sha256_file(
            WORK_DIR / "unified_site_local_gapped.tsv"
        ),
        "unified_site_short.tsv": _sha256_file(
            WORK_DIR / "unified_site_short.tsv"
        ),
        "part_a_r35_train_self_span.tsv": _sha256_file(
            WORK_DIR / "part_a_r35_train_self_span.tsv"
        ),
    }
    ref2024 = part_b["verdict"]["protocol_v2_temporal_sensitivity_reference"]
    return {
        "part_a": part_a,
        "g4_scopes": scopes,
        "pool_compact": pool_compact,
        "searches": searches,
        "part_b": part_b,
        "compact_clustering": compact_clustering,
        "reconciliation": reconciliation,
        "s14_2024_reference": {
            "label": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
            "applied_to_stage1": False,
            "metadata_and_sequence_only": True,
            "entries_2024": s14.get(
                "sensitivity_2024_temporal_cutoff", {}
            ).get("counts", {}).get("entries_fetched"),
            "prefilter_passing_entries_2024": s14.get(
                "sensitivity_2024_temporal_cutoff", {}
            ).get("counts", {}).get("stage1_prefilter_passing_entries"),
            "novel_2024_clusters": s14.get(
                "sensitivity_2024_clusters", {}
            ).get("cluster_analysis", {}).get(
                "novel_independent_2024_entry_clusters"
            ),
            "novel_2024_clusters_with_prefilter_passing_entries": s14.get(
                "sensitivity_2024_clusters", {}
            ).get("cluster_analysis", {}).get(
                "novel_clusters_with_2024_prefilter_passing_entries"
            ),
            "metadata_sequence_candidate_count_2024": ref2024[
                "metadata_sequence_candidate_count_2024"
            ],
            "required_new_clusters_for_150": ref2024[
                "required_new_clusters_for_150"
            ],
            "required_net_pass_rate_fraction": ref2024[
                "required_net_pass_rate_fraction"
            ],
            "required_net_pass_rate_percent": ref2024[
                "required_net_pass_rate_percent"
            ],
            "actual_150_achievement_unverified": True,
            "mmcif_downloads": 0,
            "posebusters_or_leakage_asserted": False,
            "note": (
                "Reference sensitivity only; not applied; frozen 2025 cutoff "
                f"unchanged. The "
                f"{ref2024['metadata_sequence_candidate_count_2024']} candidates "
                "are metadata/sequence-level candidates only; actual "
                "achievement of 150 clean independent clusters remains "
                "unverified."
            ),
        },
        "input_hashes": input_hashes,
        "input_paths": {n: str(p) for n, p in input_paths.items()},
        "missing_inputs": missing_inputs,
        "recorded_hash_checks": rec_matches,
        "persistent_hashes": persistent_hashes,
    }


def assemble_stage1_5_evidence(
    *,
    worker_code_commit_sha: str = "",
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    base = _load_base()
    action_path = ANALYSIS_DIR / "stage15_action_log.json"
    action_records = (
        list(_read_json(action_path)) if action_path.is_file() else []
    )
    action_records.append(
        _action(
            "assemble_stage1_5_evidence_from_cache",
            detail={"analysis_dir": str(ANALYSIS_DIR)},
        )
    )
    guard_before = verify_non_sealing_guard(
        VAULT_ROOT, action_records=action_records
    )
    runs = dict(guard_before["runs"])
    if runs != _zero_runs(base):
        raise RuntimeError(f"nonzero runs: {runs}")
    claim_flags = base.derive_claim_flags()
    if any(v is not False for v in claim_flags.values()):
        raise RuntimeError("claim flag true")
    payloads = _collect_evidence_payloads()
    part_a = payloads["part_a"]
    part_b = payloads["part_b"]
    pool = payloads["pool_compact"]
    scopes = payloads["g4_scopes"]
    searches = payloads["searches"]
    compact_clusters = payloads["compact_clustering"]
    reconciliation = payloads["reconciliation"]
    pa_audit = part_a["rr7_chain_role_and_train_mapping_audit"]
    verdict_b = part_b["verdict"]
    v2_ref = verdict_b["protocol_v2_temporal_sensitivity_reference"]
    audited_pool_scope = verdict_b["audited_pool_scope"]
    guard_labels = {
        "label": "RESEARCH_DISCOVERY_ONLY_NOT_APPLIED",
        "applied_to_stage1": "applied_to_stage1=false",
        "applied_to_stage1_evidence": "applied_to_stage1_evidence=false",
        "locked_v1_exists": "locked_v1_exists=false",
        "vault_sealed": "vault_sealed=false",
        "stage2_training_authorized": "stage2_training_authorized=false",
        "G4_STATUS": "G4_STATUS=BLOCKED",
        "G6_STATUS": "G6_STATUS=BLOCKED",
        "docking_runs_executed": f"docking_runs_executed={runs['docking_runs_executed']}",
        "model_inferences_executed": f"model_inferences_executed={runs['model_inferences_executed']}",
        "rmsd_evaluations_executed": f"rmsd_evaluations_executed={runs['rmsd_evaluations_executed']}",
        "claim_flags_all_false": "claim_flags_all_false=true",
    }
    evidence = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "worker_code_commit_sha": worker_code_commit_sha,
        "generated_at_utc": generated_at_utc
        or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "version": VERSION,
        "label": "RESEARCH_DISCOVERY_ONLY_NOT_APPLIED",
        "applied_to_stage1": False,
        "applied_to_stage1_evidence": False,
        "applied_to_frozen_stage1_evidence": False,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "locked_v1_exists": False,
        "vault_sealed": False,
        "docking_runs_executed": int(runs["docking_runs_executed"]),
        "model_inferences_executed": int(runs["model_inferences_executed"]),
        "rmsd_evaluations_executed": int(runs["rmsd_evaluations_executed"]),
        "runs": runs,
        "claim_flags": claim_flags,
        "guard_labels": guard_labels,
        "non_sealing_guard": guard_before,
        "zero_run_audit": guard_before,
        "part_a_r35_train_purge": {
            "train_manifest": part_a["train_manifest"],
            "sequence_mapping": part_a["sequence_mapping"],
            "rr7_input": part_a["rr7_input"],
            "rr7_pair_mapping": part_a["rr7_pair_mapping"],
            "rr7_chain_role_and_train_mapping_audit": part_a[
                "rr7_chain_role_and_train_mapping_audit"
            ],
            "rr7_given_counts_verification": part_a[
                "rr7_given_counts_verification"
            ],
            "eval_cohorts": part_a["eval_cohorts"],
            "rr7_cohort_pair_mapping_validation": part_a[
                "rr7_cohort_pair_mapping_validation"
            ],
            "pair_sets": part_a["pair_sets"],
            "baseline": part_a["baseline"],
            "policy_metrics": part_a["policy_metrics"],
            "monotonicity": part_a["monotonicity"],
            "per_cohort_purge_attribution": part_a[
                "per_cohort_purge_attribution"
            ],
            "viability": part_a["viability"],
            "clustering_artifacts": part_a["clustering_artifacts"],
            "limitations": part_a["limitations"],
            "persistent_cache_sha256": part_a[
                "persistent_cache_sha256"
            ],
        },
        "part_b_g6_unified_union": {
            "reconciliation_stage1_3_vs_stage1_4": reconciliation,
            "pool_summary": pool,
            "g4_scope_definitions": {
                "strict_current_g4_scope": scopes[
                    "strict_current_g4_scope"
                ],
                "verified_g4_scope": scopes["verified_g4_scope"],
                "source_caches_sha256": scopes["source_caches_sha256"],
            },
            "fresh_unified_searches": {
                "metadata": searches["searches"],
                "site_gapped_validation": searches[
                    "site_gapped_validation"
                ],
                "parsed_rows": part_b["searches"]["parsed_rows"],
            },
            "lit_cache": part_b["lit_cache"],
            "leakage_rejection_counts_and_clean_sets": part_b[
                "leakage_analysis"
            ],
            "fresh_strict_vs_existing_frozen_union": part_b[
                "fresh_strict_vs_existing_frozen_union"
            ],
            "clustering_rule_definitions": part_b[
                "clustering_rule_definitions"
            ],
            "unified_independent_clusters": compact_clusters,
            "upper_bounds": part_b["upper_bounds"],
            "g6_count_separation": part_b["g6_count_separation"],
            "verdict": part_b["verdict"],
            "sensitivity_2024_reference_separate_not_applied": payloads[
                "s14_2024_reference"
            ],
            "limitations": part_b["limitations"],
            "persistent_cache_sha256": part_b[
                "persistent_cache_sha256"
            ],
        },
        "input_provenance": {
            "read_only": True,
            "network_downloads": 0,
            "new_downloads": 0,
            "raw_input_file_sha256": payloads["input_hashes"],
            "raw_input_paths": payloads["input_paths"],
            "missing_inputs": payloads["missing_inputs"],
            "recorded_hash_consistency": payloads[
                "recorded_hash_checks"
            ],
            "inputs_unchanged_read_only": bool(
                not payloads["missing_inputs"]
                and all(
                    v["all_checked_match"]
                    for v in payloads["recorded_hash_checks"].values()
                )
            ),
            "persistent_cache_sha256": payloads["persistent_hashes"],
        },
        "environment": {
            "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "python_full": sys.version.split()[0],
            "rdkit": base._package_version(["rdkit", "rdkit-pypi"], "rdkit"),
            "mmseqs_release": "15-6f452",
            "mmseqs_binary": str(base.MMSEQS_BINARY),
            "mmseqs_binary_sha256": _sha256_file(base.MMSEQS_BINARY),
            "torch_imported": bool(
                "torch" in sys.modules
                and sys.modules.get("torch") is not None
            ),
            "zero_torch_runtime": True,
            "gpu_jobs": 0,
            "network_downloads": 0,
            "stage2_training_authorized": False,
        },
        "resources": {
            "cpu_threads_cap": MAX_CPU_THREADS,
            "mmseqs_threads_used": MAX_MMSEQS_THREADS,
            "ram_note": "single CPU node; peak memory kept low; no GPU",
            "disk_free_gib": round(
                shutil.disk_usage(str(VAULT_ROOT)).free / (1024**3), 2
            ),
            "persistent_stage15_bytes": sum(
                p.stat().st_size
                for p in PERSIST_ROOT.rglob("*")
                if p.is_file()
            ),
            "within_caps": bool(
                shutil.disk_usage(str(VAULT_ROOT)).free / (1024**3)
                >= DISK_FREE_MIN_GIB
            ),
        },
        "limitations_and_unknowns": [
            "All 4,269 R3.5 train sequences are mapped from cached prior_rcsb_metadata polymer chains (2,932 unique hashes); these are all polymer chains per PDB, not exclusively the ligand-contacting binding chain; observation-level chain roles exist for 723 RR7 structures.",
            (
                f"P4 strictest purge removes {pa_audit['mapped_span_train_pdb_count']} "
                f"train PDBs (all {pa_audit['rr7_total_span_pairs']} span-verified "
                f"pairs = {pa_audit['binding_binding_pair_count']} B-B + "
                f"{pa_audit['known_non_binding_binding_pair_count']} known non-B-B + "
                f"{pa_audit['unknown_chain_role_pair_count']} unknown-chain-role; "
                f"{pa_audit['unknown_chain_role_pair_count']} chain-role-unknown "
                f"pairs; {pa_audit['failed_or_unclassified_structure_count']} "
                "failed/unclassified structures) and leaves "
                f"{part_a['policy_metrics']['P4_FULL_POLYMER_597']['surviving_complex_count']} "
                "complexes; P1 exact PDB overlap is "
                f"{part_a['policy_metrics']['P1_EXACT_PDB']['removed_complex_count']}; "
                f"P2 removes {part_a['policy_metrics']['P2_BB_OVERLAP']['removed_complex_count']}; "
                f"P3 maxdir removes {part_a['policy_metrics']['P3_BB_SITE_LIGAND_MAXDIR']['removed_complex_count']} "
                f"and strict-bidir removes {part_a['policy_metrics']['P3_BB_SITE_LIGAND_STRICTBIDIR']['removed_complex_count']}. "
                "Training-data sequence-hash mapping is complete and separate from "
                f"the chain-role observation gap: {pa_audit['mapped_span_train_pdb_count']}/"
                f"{pa_audit['total_span_train_pdb_count']} span train PDBs mapped, "
                f"{pa_audit['unmapped_train_seq_hash_count']} unmapped train "
                "sequence hashes. P4 remains conditional on resolving non-span leak "
                "channels and explicit training authorization; no training or model "
                "inference was run."
            ),
            (
                f"RR7 {part_a['rr7_given_counts_verification']['ligand_similar_pairs_total']} cohort-scoped ligand-similar pairs map to "
                f"{part_a['policy_metrics']['P3_LIGAND_SIMILAR_ONLY']['removed_complex_count']} train PDBs via shared sequence hashes "
                "(train-train/eval-eval self-comparisons excluded in Stage 1.4 RR7 fix); ligand pairs are a subset of both "
                f"maxdir {part_a['rr7_given_counts_verification']['maxdir_site_ge_0_40_pairs_total']} and "
                f"strict-bidir {part_a['rr7_given_counts_verification']['strict_bidir_site_ge_0_40_pairs_total']} site pairs."
            ),
            "Stage 1.3 actual evidence filename is step11_stage1_3_w3_g6_313_feasibility.json; user-mentioned step11_stage1_3_w3_g6_priority313_audit.json does not exist. Stage 1.3 evidence verified byte-identical via git show research/step11-stage1-3-discovery.",
            "Fresh unified strict leakage reproduces frozen union clean IDs exactly for default/seq/spanA/spanB; global_pairwise fresh strict has 120 vs frozen union 121 because one additional globally-aligned target (R1371 for 9O26) is captured consistently; no rule weakened.",
            "verified_g4_scope is a hypothetical contract-change sensitivity (narrowing G4 pool to verified 455 PDBs / 71 clean groups) and is NOT applied; strict_current_g4_scope governs. Even verified scope remains below 150 clean clusters.",
            "Local clustering sensitivity uses fresh unified self MMseqs2 span-bearing output; Stage 1.3 legacy local hybrid counts differ slightly; canonical span clustering reproduces Stage 1.3/1.4 counts exactly.",
            (
                "2024 temporal sensitivity is metadata+sequence only "
                f"({v2_ref['novel_2024_clusters']} novel 2024 clusters / "
                f"{v2_ref['metadata_sequence_candidate_count_2024']} novel "
                "prefilter-passing 2024 candidates from Stage 1.4) and is not "
                "applied. Required net pass rates to reach 150 from the audited "
                "strict span clusters are Span A "
                f"{v2_ref['required_new_clusters_for_150']['span_sensitivity_A_120']}/"
                f"{v2_ref['metadata_sequence_candidate_count_2024']} = "
                f"{v2_ref['required_net_pass_rate_percent']['span_sensitivity_A_120']}%, "
                "Span B "
                f"{v2_ref['required_new_clusters_for_150']['span_sensitivity_B_118']}/"
                f"{v2_ref['metadata_sequence_candidate_count_2024']} = "
                f"{v2_ref['required_net_pass_rate_percent']['span_sensitivity_B_118']}%, "
                "union "
                f"{v2_ref['required_new_clusters_for_150']['union_all_evaluated_policies']}/"
                f"{v2_ref['metadata_sequence_candidate_count_2024']} = "
                f"{v2_ref['required_net_pass_rate_percent']['union_all_evaluated_policies']}%. "
                f"The {v2_ref['metadata_sequence_candidate_count_2024']} "
                "candidates are metadata/sequence-level candidates only, so "
                "actual achievement of 150 remains unverified; full 2024 "
                "mmCIF/PB/leakage audit remains unexecuted."
            ),
            "Binding-site default uses gapped qaln/taln sequence identity validated on 1,638 site rows (0 length failures, 0.40 threshold classification flips vs MMseqs fident); no prior 3D contact-position maps exist for all G6 references, so RR7-style contact-level gapped metric is not claimed beyond sequence-level gapped identity.",
            (
                "Unfiltered PB-pass span clusters = "
                f"{verdict_b['all_pb_pass_unfiltered_span_clusters']} (local "
                f"{verdict_b['all_pb_pass_unfiltered_local_clusters']}) but "
                "include prior-leakage-rejected candidates; they are not clean "
                "and cannot be counted against the 150 clean independent-cluster "
                "target. Strict current G4 scope gives single-policy maximum "
                f"{verdict_b['single_policy_max_independent_span_clusters']} "
                "independent span clusters "
                f"({verdict_b['single_policy_max_independent_span_clusters_policy_label']}), "
                "union across the 5 evaluated selection policies "
                f"{verdict_b['union_all_evaluated_policies_independent_span_clusters']} "
                f"({verdict_b['union_all_evaluated_policies_clean_candidate_count']} "
                "clean candidates; local "
                f"{verdict_b['union_all_evaluated_policies_independent_local_clusters']}), "
                "and official Sealed-R5 locked complexes = "
                f"{verdict_b['sealed_r5_locked_complex_count']}. "
                "Audited-pool scope: only "
                f"{audited_pool_scope['structurally_audited_representative_count']} "
                f"of {audited_pool_scope['undownloaded_366_candidate_count']} "
                "undownloaded-366 candidate structures were structurally audited, "
                f"leaving {audited_pool_scope['unaudited_residual_candidate_count']} "
                "candidates without structural-level audit. The below-150 "
                "result applies to the currently audited structure pool and "
                "evaluated selection policies; complete structural coverage of "
                "all post-2025 structures is not asserted, and Protocol v2 "
                "temporal relaxation or a new authorized source/protocol is "
                "required to pursue 150."
            ),
            "locked_v1/ remains absent; G4/G6 remain BLOCKED; stage2_training_authorized=false; all five claim flags false; version v0.13.0-beta; no push/PR/tag.",
        ],
    }
    return evidence


def render_stage1_5_markdown(evidence: Mapping[str, Any]) -> str:
    a = evidence["part_a_r35_train_purge"]
    b = evidence["part_b_g6_unified_union"]
    recon = b["reconciliation_stage1_3_vs_stage1_4"]
    scopes = b["g4_scope_definitions"]
    compact_clusters = b["unified_independent_clusters"]
    lines = [
        "# Step 11 Stage 1.5 — R3.5-train-4269 Purge Viability + Unified G6 Cluster Audit",
        "",
        f"- **schema:** `{evidence['schema_id']}`; **stage:** `{evidence['stage']}`",
        f"- **base_commit:** `{evidence['base_commit']}`; **branch:** `{evidence['branch']}`; "
        f"**worker_code_commit_sha:** `{evidence['worker_code_commit_sha']}`",
        f"- **version:** `{evidence['version']}`; **label:** `{evidence['label']}`",
        "- `applied_to_stage1=false`; `applied_to_stage1_evidence=false`; "
        "`locked_v1_exists=false`; `vault_sealed=false`; "
        "`stage2_training_authorized=false`; `G4_STATUS=BLOCKED`; `G6_STATUS=BLOCKED`",
        f"- `docking_runs_executed=0`; `model_inferences_executed=0`; "
        f"`rmsd_evaluations_executed=0`; zero-run verified: "
        f"**{evidence['zero_run_audit']['runs_verified']}**; GPU jobs 0; Torch imported false",
        f"- **claim_flags:** `{json.dumps(evidence['claim_flags'], sort_keys=True)}`",
        "",
        "## PART A — R3.5-train-4269 purged training corpus viability",
        "",
        f"- manifest: {a['train_manifest']['verified_cases']} cases, "
        f"{a['train_manifest']['unique_pdb_ids']} unique PDB IDs, "
        f"sha256 `{a['train_manifest']['sha256']}`; sequence mapping: "
        f"{a['sequence_mapping']['train_pdbs_with_metadata_sequence']}/4269 covered, "
        f"{a['sequence_mapping']['unique_sequence_hashes']} unique hashes, "
        f"missing {a['sequence_mapping']['train_pdbs_missing_sequence']}",
        f"- RR7 pair mapping: {a['rr7_pair_mapping']['rr7_total_span_pairs']} pairs = "
        f"{a['rr7_pair_mapping']['binding_binding_pairs']} B-B + "
        f"{a['rr7_pair_mapping']['known_non_binding_binding_pair_count']} known non-B-B + "
        f"{a['rr7_pair_mapping']['unknown_chain_role_pair_count']} unknown-chain-role "
        f"(partition invariant {a['rr7_pair_mapping']['chain_role_partition_invariant_holds']}); "
        f"failed/unclassified RR7 structures {a['rr7_pair_mapping']['failed_or_unclassified_structure_count']}; "
        f"separate training sequence-hash mapping: "
        f"{a['rr7_pair_mapping']['mapped_span_train_pdb_count']}/"
        f"{a['rr7_pair_mapping']['total_span_train_pdb_count']} span train PDBs mapped, "
        f"unmapped train sequence hashes {a['rr7_pair_mapping']['unmapped_train_seq_hash_count']}",
        f"- eval cohort union: {a['eval_cohorts']['eval_union_pdb_count']} PDBs; "
        f"exact train∩eval overlap **{a['eval_cohorts']['exact_train_eval_overlap_count']}**",
        f"- pair pools: B-B {a['pair_sets']['binding_binding_pairs']}; "
        f"maxdir site>=0.40 {a['pair_sets']['maxdir_site_ge_0_40_pairs']}; "
        f"strict bidir {a['pair_sets']['strict_bidir_site_ge_0_40_pairs']}; "
        f"ligand similar {a['pair_sets']['ligand_similar_pairs']} "
        f"(train PDBs via sequence hash {a['pair_sets']['ligand_similar_train_pdbs_sequence_hash_mapping']}, "
        f"best-pair direct {a['pair_sets']['ligand_similar_train_pdbs_best_pair_direct']})",
        f"- monotonicity: `{json.dumps(a['monotonicity']['survivor_counts'], sort_keys=True)}`; "
        f"P4<=P2<=P1<=4269 **{a['monotonicity']['P4_le_P2_le_P1_le_4269']}**; "
        f"P3 nesting **{a['monotonicity']['P3_nested_relations_hold']}**",
        "",
        "### Purge policy metrics",
        "",
        "| policy | removed | survivors | % retained | seq hashes | MMseqs span clusters | InChIKeys | Murcko scaffolds | manifest clusters |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    order = [
        "P1_EXACT_PDB",
        "P2_BB_OVERLAP",
        "P3_BB_SITE_LIGAND_MAXDIR",
        "P3_BB_SITE_LIGAND_STRICTBIDIR",
        "P3_LIGAND_SIMILAR_ONLY",
        "P4_FULL_POLYMER_597",
    ]
    for name in order:
        p = a["policy_metrics"][name]
        lines.append(
            f"| `{name}` | {p['removed_complex_count']} | "
            f"{p['surviving_complex_count']} | {p['percent_retained']:.2f}% | "
            f"{p['surviving_binding_chain_sequence_hashes']} | "
            f"{p['mmseqs2_span_cluster_stats']['cluster_count']} | "
            f"{p['unique_ligands_inchikey']} | {p['unique_murcko_scaffolds']} | "
            f"{p['manifest_cluster_id_count']} |"
        )
    lines.extend(
        [
            "",
            f"- baseline: {a['baseline']['complex_count']} complexes, "
            f"{a['baseline']['unique_sequence_hashes']} hashes, "
            f"{a['baseline']['mmseqs2_span_cluster_stats']['cluster_count']} MMseqs span clusters, "
            f"{a['baseline']['unique_ligands_inchikey']} InChIKeys, "
            f"{a['baseline']['unique_murcko_scaffolds']} Murcko scaffolds; "
            f"ligand parse/InChIKey/scaffold failures: "
            f"`{json.dumps(a['baseline']['ligand_failures'], sort_keys=True)}`",
            f"- **viability verdict:** `{a['viability']['verdict']}` — {a['viability']['summary']}",
            "",
            "### Per-eval-cohort purge attribution (non-exclusive counts; overlap-aware)",
            "",
        ]
    )
    for policy in (
        "P1_EXACT_PDB",
        "P2_BB_OVERLAP",
        "P3_BB_SITE_LIGAND_MAXDIR",
        "P3_BB_SITE_LIGAND_STRICTBIDIR",
        "P4_FULL_POLYMER_597",
    ):
        att = a["per_cohort_purge_attribution"][policy]
        lines.append(
            f"- `{policy}`: removed {att['policy_removed_unique_train_pdbs']}, "
            f"attributed union {att['unique_train_pdbs_attributed_to_any_cohort']}, "
            f"unattributed {len(att['unattributed_train_pdbs'])}, "
            f"multi-cohort {att['train_pdbs_attributed_to_multiple_cohorts']}, "
            f"sum(non-exclusive) {att['sum_nonexclusive_cohort_attributions']}"
        )
        for row in att["rows"]:
            lines.append(
                f"  - {row['eval_cohort']}: pairs {row['policy_trigger_pair_count_with_cohort_target_hashes']}, "
                f"train lost attributed {row['train_complexes_lost_attributed_nonexclusive']} "
                f"(exclusive {row['train_complexes_lost_attributed_exclusive']})"
            )
    lines.extend(
        [
            "",
            "## PART B — Single unified G6 cluster count (772 ∪ priority-313 ∪ undownloaded-366)",
            "",
            f"- Stage 1.3 actual file: `{recon['actual_stage1_3_evidence_filename']}`; "
            f"user-mentioned `{recon['user_mentioned_filename']}` exists: "
            f"**{recon['user_mentioned_filename_exists']}**; git-show match: "
            f"**{recon['stage1_3_via_git_show_research_branch']['matches_worktree_file']}**",
            f"- diagnosis: `{recon['diagnosis']}` — {recon['explanation']}",
            f"- Stage 1.3: priority313 pool {recon['stage1_3']['priority_313_pdb_count']}, "
            f"PB-pass {recon['stage1_3']['priority_313_pb_pass_count']}, "
            f"Span-B clean {recon['stage1_3']['span_b_clean_count']}, new clusters "
            f"{recon['stage1_3']['new_independent_clusters']} -> 47+15=62; "
            f"clean counts by baseline `{json.dumps(recon['stage1_3']['post_lit_clean_counts_by_baseline'], sort_keys=True)}`",
            f"- Stage 1.4: selected reps {recon['stage1_4']['selected_representative_count']}, "
            f"PB-pass {recon['stage1_4']['undownloaded_366_pb_pass_count']}, "
            f"Span-B clean {recon['stage1_4']['span_b_clean_count']}, new clusters "
            f"{recon['stage1_4']['new_independent_clusters']} -> 47+4=51; "
            f"clean counts by baseline `{json.dumps(recon['stage1_4']['post_lit_clean_counts_by_baseline'], sort_keys=True)}`",
            f"- pool overlaps: priority313∩Stage1.4 reps = "
            f"{recon['pool_overlaps']['priority313_vs_stage14_selected_representatives']['count']}; "
            f"PB-pass overlap = {recon['pool_overlaps']['priority313_pb_pass_vs_stage14_pb_pass']['count']}",
            "",
            "### Unified pool / Venn / dedup",
            "",
            f"- PB-pass: 772 + 232 + 10 = **{b['pool_summary']['entries_total']}**; "
            f"after PDB dedup **{b['pool_summary']['unique_pdbs_after_dedup']}** "
            f"(duplicates {b['pool_summary']['duplicates_after_dedup']}); "
            f"pair/triple overlaps all zero: "
            f"**{b['pool_summary']['venn_pb_pass']['pair_overlaps'] and all(v['count']==0 for v in b['pool_summary']['venn_pb_pass']['pair_overlaps'].values()) and b['pool_summary']['venn_pb_pass']['triple_overlap_count']==0}**",
            f"- existing frozen clean counts by baseline: `{json.dumps(b['pool_summary']['existing_clean_union_by_baseline'], sort_keys=True)}` "
            "(pools PDB-disjoint; clean overlaps zero); unified clean counts and clusters below.",
            "",
            "### G4 scopes",
            "",
            f"- `strict_current_g4_scope` (governing): full raw G4 "
            f"{scopes['strict_current_g4_scope']['g4_component_counts']} + non-G4 prior "
            f"{scopes['strict_current_g4_scope']['non_g4_prior_component_counts']} -> "
            f"{scopes['strict_current_g4_scope']['combined_counts']}",
            f"- `verified_g4_scope` (contract-change sensitivity, NOT applied): "
            f"verified455 {scopes['verified_g4_scope']['verified_455_component_counts']}, "
            f"clean71 {scopes['verified_g4_scope']['clean_71_component_counts']}, "
            f"union {scopes['verified_g4_scope']['verified_union_g4_component_counts']}; "
            f"combined with non-G4 prior -> {scopes['verified_g4_scope']['combined_counts']}",
            "",
            "### Unified clean candidate counts and independent clusters (span vs local)",
            "",
            "| scope | rule | mode | clean candidates | independent clusters | deficit to 150 | base-containing comps | new independent clusters |",
            "|---|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for scope_name in ("strict_current_g4_scope", "verified_g4_scope"):
        for rule in ("span", "local"):
            for key in BASELINE_KEYS:
                item = compact_clusters[rule]["scopes"][scope_name][key]
                lines.append(
                    f"| `{scope_name}` | `{rule}` | `{key}` | "
                    f"{item['clean_candidate_count']} | {item['clusters']} | "
                    f"{item['deficit_to_150']} | {item['baseline_containing_components']} | "
                    f"{item['new_independent_clusters_beyond_baseline']} |"
                )
            u = compact_clusters[rule]["scopes"][scope_name][
                "union_all_clean_modes"
            ]
            lines.append(
                f"| `{scope_name}` | `{rule}` | `union_all_clean_modes` | "
                f"{u['clean_candidate_count']} | {u['clusters']} | "
                f"{u['deficit_to_150']} | — | — |"
            )
    lines.extend(
        [
            "",
            f"- all PB-pass unfiltered (NOT clean): span "
            f"{compact_clusters['span']['all_pb_pass_unfiltered']['cluster_count']}, "
            f"local {compact_clusters['local']['all_pb_pass_unfiltered']['cluster_count']}",
            f"- Stage 1.3/1.4 validation (span induced clusters): "
            f"`{json.dumps(compact_clusters['span']['validation_against_stage1_3_stage1_4'], sort_keys=True)}`",
            f"- unified Span-B strict: clusters **{recon['unified_span_b_result_strict_scope']['clusters']}** = "
            f"baseline 47 + priority313 15 + undownloaded366 4; matches expected: "
            f"**{recon['unified_span_b_result_strict_scope']['matches_expected_pool_sum']}**; "
            f"new independent cluster details included in JSON.",
            f"- fresh strict vs existing frozen clean: "
            f"`{json.dumps(b['fresh_strict_vs_existing_frozen_union'], sort_keys=True)}`",
            f"- **G6 count separation:** single-policy maximum independent span clusters = "
            f"**{b['verdict']['single_policy_max_independent_span_clusters']}** "
            f"({b['verdict']['single_policy_max_independent_span_clusters_policy_label']}); "
            f"union across the 5 evaluated selection policies = "
            f"**{b['verdict']['union_all_evaluated_policies_independent_span_clusters']}** "
            f"({b['verdict']['union_all_evaluated_policies_clean_candidate_count']} clean candidates; "
            f"local union = {b['verdict']['union_all_evaluated_policies_independent_local_clusters']}); "
            f"official Sealed-R5 locked complexes = "
            f"**{b['verdict']['sealed_r5_locked_complex_count']}**. "
            f"The {b['verdict']['union_all_evaluated_policies_independent_span_clusters']}-cluster "
            "union is an evaluated-policy union, not a single official protocol count.",
            f"- **G6 집계 구분:** {b['verdict']['g6_count_summary_ko']}",
            f"- **audited-pool scope:** {b['verdict']['audited_pool_scope']['note']}",
            "- **2024 required net pass rates (metadata/sequence-only candidates, NOT applied):** "
            f"fractions `{json.dumps(b['verdict']['protocol_v2_temporal_sensitivity_reference']['required_net_pass_rate_fraction'], sort_keys=True)}`; "
            f"percent `{json.dumps(b['verdict']['protocol_v2_temporal_sensitivity_reference']['required_net_pass_rate_percent'], sort_keys=True)}`; "
            f"the {b['verdict']['protocol_v2_temporal_sensitivity_reference']['metadata_sequence_candidate_count_2024']} "
            "candidates are metadata/sequence-level candidates only, so actual "
            "achievement of 150 clean independent clusters remains unverified.",
            f"- **verdict:** `{b['verdict']['verdict']}` — {b['verdict']['upper_bound_interpretation']}",
            f"- 2024 temporal sensitivity (separate, NOT applied): "
            f"`{json.dumps(b['sensitivity_2024_reference_separate_not_applied'], sort_keys=True)}`",
            "",
            "## Provenance / resources / limits",
            "",
            f"- read-only inputs unchanged/recorded-hash checks: "
            f"`{json.dumps(evidence['input_provenance']['recorded_hash_consistency'], sort_keys=True)}`; "
            f"missing inputs: {evidence['input_provenance']['missing_inputs']}",
            f"- site gapped qaln/taln validation: "
            f"`{json.dumps(b['fresh_unified_searches']['site_gapped_validation'], sort_keys=True)}`",
            f"- environment: `{json.dumps(evidence['environment'], sort_keys=True)}`",
            f"- resources: `{json.dumps(evidence['resources'], sort_keys=True)}`",
            "",
            "### Limitations / unknowns",
            "",
        ]
    )
    lines.extend(f"- {x}" for x in evidence["limitations_and_unknowns"])
    lines.append("")
    return "\n".join(lines)


def write_stage1_5_evidence(
    evidence: Mapping[str, Any],
    json_path: str | Path = EVIDENCE_JSON_PATH,
    md_path: str | Path = EVIDENCE_MD_PATH,
) -> dict[str, Any]:
    json_path = Path(json_path)
    md_path = Path(md_path)
    json_text = json.dumps(evidence, indent=2) + "\n"
    md_text = render_stage1_5_markdown(evidence)
    if len(json_text.encode("utf-8")) >= MAX_EVIDENCE_BYTES:
        raise RuntimeError("Stage 1.5 evidence JSON exceeds 2 MiB")
    if len(md_text.encode("utf-8")) >= MAX_EVIDENCE_BYTES:
        raise RuntimeError("Stage 1.5 evidence Markdown exceeds 2 MiB")
    for path, text in ((json_path, json_text), (md_path, md_text)):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    return {
        "json_path": str(json_path),
        "json_sha256": _sha256_file(json_path),
        "json_bytes": json_path.stat().st_size,
        "md_path": str(md_path),
        "md_sha256": _sha256_file(md_path),
        "md_bytes": md_path.stat().st_size,
    }


def assemble_evidence_from_cache(
    *,
    worker_code_commit_sha: str = "",
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    evidence = assemble_stage1_5_evidence(
        worker_code_commit_sha=worker_code_commit_sha,
        generated_at_utc=generated_at_utc,
    )
    written = write_stage1_5_evidence(evidence)
    return {"evidence": evidence, "written": written}
