"""Step 11 Stage 2.0 W3: P4 clean training corpus residual-leakage audit and
P5 candidate purge-policy comparison.

Research-discovery audit only.  Strictly read-only against frozen Stage 1.4/
1.5 caches and local manifests; ZERO network calls, ZERO mmCIF downloads,
ZERO docking/scoring, ZERO model training or inference, ZERO GPU, ZERO Torch.
All large intermediates (FASTA/TSV/MMseqs search caches) live only under the
persistent Stage-2.0 W3 work root; raw data is never committed.  Claim flags,
G4/G6 status, Stage-2 authorization, vault seal and ``locked_v1/`` guards
remain fail-closed and False/absent.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import numpy as np

_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parents[1]


def _load_stage15():
    for name in (
        "step11_stage1_5_train_purge_and_g6_union",
        (
            f"{__package__}.step11_stage1_5_train_purge_and_g6_union"
            if __package__
            else ""
        ),
    ):
        if not name:
            continue
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "load_part_a_inputs"):
            return module
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    return importlib.import_module("step11_stage1_5_train_purge_and_g6_union")


SCHEMA_ID = "betelgeuze.step11_stage2_w3_p4_corpus_audit/1.0.0"
STAGE = "STEP11_STAGE2_P4_CORPUS_RESIDUAL_LEAKAGE_AUDIT"
BASE_COMMIT = "c4e2d263c9d88db1d0509fb85e7424ba37f46f72"
BRANCH = "feat/step11-s2-w3-p4-corpus-audit-and-doc"
VERSION = "v0.13.0-beta"
LABEL = "RESEARCH_DISCOVERY_ONLY_ZERO_TRAINING_NO_SEAL"

MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
MAX_MMSEQS_THREADS = 2
STAGE2_TRAINING_AUTHORIZED = False
G4_STATUS = "BLOCKED"
G6_STATUS = "BLOCKED"
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

PERSIST_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_protocol_v2/"
    "w3_p4_audit"
)
WORK_DIR = PERSIST_ROOT / "work"
SEARCH_DIR = PERSIST_ROOT / "mmseqs"
VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")

EVIDENCE_JSON_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_w3_p4_corpus_audit.json"
)
EVIDENCE_MD_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_w3_p4_corpus_audit.md"
)

STAGE15_SCRIPT_PATH = (
    _MODULE_DIR / "step11_stage1_5_train_purge_and_g6_union.py"
)
TRAIN_MANIFEST_PATH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/"
    "train_r3_manifest.json"
)
RR7_DETAIL_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/"
    "step11_stage1_4/w2_rr7_full_3d_audit_detail.json"
)
PART_A_ANALYSIS_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis/"
    "part_a_r35_purge_analysis.json"
)
CANONICAL_CASES_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/"
    "canonical_r35_rr7_cases.json"
)
PROTECTED_REFS_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity/"
    "analysis/protected_reference_sequences.json"
)
MMSEQS_BINARY = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
)
MMSEQS_RELEASE = "15-6f452"
MMSEQS_BINARY_SHA256_EXPECTED = (
    "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
)

SCRATCH_ROOT = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
)
EVAL_COHORT_ORDER = (
    "CASF-85",
    "PoseBusters-120",
    "PB-Unseen-100",
    "Sealed-R3-180",
    "Sealed-R4-Drug-120",
)
COHORT_SHORT_LABELS = {
    "CASF-85": "CASF-85",
    "PoseBusters-120": "PB-120",
    "PB-Unseen-100": "PB-Unseen-100",
    "Sealed-R3-180": "Sealed-R3",
    "Sealed-R4-Drug-120": "Sealed-R4-Drug",
}
CANONICAL_COHORT_LABELS = {
    "CASF-85": "CASF-85",
    "PoseBusters-120": "PB-120",
    "PB-Unseen-100": "PB-Unseen-100",
    "Sealed-R3-180": "Sealed-R3",
    "Sealed-R4-Drug-120": "Sealed-R4-Drug",
}
EVAL_MANIFEST_PATHS = {
    "CASF-85": SCRATCH_ROOT
    / "step4_results/stage2/casf85_manifest.json",
    "PoseBusters-120": SCRATCH_ROOT
    / "step4_results/stage2/posebusters_ext_manifest.json",
    "PB-Unseen-100": SCRATCH_ROOT
    / "step4_r2/round2/pb_unseen_manifest.json",
    "Sealed-R3-180": SCRATCH_ROOT
    / "step4_r3/sealed_r3_manifest.json",
    "Sealed-R4-Drug-120": SCRATCH_ROOT
    / "step4_r4_gate/sealed_r4_drug_manifest.json",
}

KNOWN_CHAIN_ROLES = {
    "LIGAND_BINDING_CHAIN",
    "AUXILIARY_NON_BINDING_CHAIN",
}
SEQ_COLUMNS = (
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
SEQ_FORMAT_OUTPUT = ",".join(SEQ_COLUMNS)
LOCAL_SEARCH_PARAMS = {
    "min_seq_id": 0.25,
    "coverage": 0.0,
    "cov_mode": 0,
    "sensitivity": 7.5,
    "max_seqs": 10000,
    "evalue": 100000.0,
    "format_output": SEQ_FORMAT_OUTPUT,
    "threads": MAX_MMSEQS_THREADS,
}
SELF_SEARCH_PARAMS = {
    "min_seq_id": 0.25,
    "coverage": 0.0,
    "cov_mode": 0,
    "sensitivity": 7.5,
    "max_seqs": 5000,
    "evalue": 10.0,
    "add_self_matches": 1,
    "format_output": SEQ_FORMAT_OUTPUT,
    "threads": MAX_MMSEQS_THREADS,
}
PROVENANCE_SCHEMA = "v2_provenance_bound"

SEQ_METRIC_DEFINITIONS = {
    "any_local_ge_0_30": "fident >= 0.30 (unrestricted alignment length)",
    "domain_ge_0_30_aln_ge_50": (
        "fident >= 0.30 AND alnlen >= 50 (substantive domain local hit)"
    ),
    "high_domain_ge_0_50_aln_ge_50": (
        "fident >= 0.50 AND alnlen >= 50 (high-identity domain hit)"
    ),
    "near_span_ge_0_30_max_cov_ge_0_50": (
        "fident >= 0.30 AND max(query_span_coverage, "
        "target_span_coverage) >= 0.50"
    ),
}
LIGAND_METRIC_DEFINITIONS = {
    "exact_canonical_smiles": "exact RDKit canonical isomeric SMILES match",
    "exact_inchikey": "exact full InChIKey match",
    "ecfp4_ge_0_85": "Morgan ECFP4 (r=2, 2048-bit) Tanimoto >= 0.85",
    "ecfp4_ge_0_70": "Morgan ECFP4 (r=2, 2048-bit) Tanimoto >= 0.70",
    "exact_murcko_scaffold": (
        "exact non-empty Bemis-Murcko scaffold canonical SMILES match"
    ),
}
P5B_DEEP_AUDIT_ZERO_CHANNEL_DEFINITIONS = {
    "exact_pdb_overlap": (
        "P5b survivor PDB IDs present in the evaluation cohort PDB set"
    ),
    "exact_canonical_smiles": (
        "P5b survivor train PDBs with an exact RDKit canonical isomeric "
        "SMILES match to any ligand in the evaluation scope"
    ),
    "exact_inchikey": (
        "P5b survivor train PDBs with an exact full InChIKey match to any "
        "ligand in the evaluation scope"
    ),
    "ligand_ecfp4_ge_0_85": (
        "P5b survivor train PDBs with Morgan ECFP4 (r=2, 2048-bit) "
        "Tanimoto >= 0.85 to any ligand in the evaluation scope"
    ),
    "sequence_high_domain_ge_0_50_aln_ge_50": (
        "P5b survivor train PDBs with any local sequence hit "
        "fident >= 0.50 AND alnlen >= 50 in the evaluation scope"
    ),
    "unknown_role_train_pdbs": (
        "P5b survivor train PDBs involved in unknown-chain-role RR7 pairs"
    ),
}
P5B_DEEP_AUDIT_RESIDUAL_CHANNEL_DEFINITIONS = {
    "ligand_ecfp4_in_0_70_0_85": (
        "P5b survivor train PDBs with Morgan ECFP4 Tanimoto in [0.70, 0.85)"
    ),
    "ligand_exact_nonempty_murcko_scaffold": (
        "P5b survivor train PDBs with an exact non-empty Bemis-Murcko "
        "scaffold match"
    ),
    "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": (
        "P5b survivor train PDBs with any local domain hit fident in "
        "[0.30, 0.50) AND alnlen >= 50"
    ),
    "sequence_near_span_ge_0_30_max_cov_ge_0_50": (
        "P5b survivor train PDBs with any local hit fident >= 0.30 AND "
        "max(query_span_coverage, target_span_coverage) >= 0.50"
    ),
    "sequence_any_local_ge_0_30": (
        "P5b survivor train PDBs with any local sequence hit fident >= 0.30 "
        "(unrestricted alignment length/coverage)"
    ),
}


# ---------------------------------------------------------------------------
# Generic provenance / IO helpers
# ---------------------------------------------------------------------------


def sha256_file(path: str | Path) -> str | None:
    path = Path(path)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_ids(ids: Iterable[str]) -> str:
    return sha256_text("\n".join(sorted(str(i) for i in ids)))


def read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json_atomic(path: str | Path, payload: Any) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    expected = _json_sanitize(payload)
    if expected != payload:
        raise RuntimeError(
            f"non-JSON-safe payload for {path}: expected roundtrip changed"
        )
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return len(text.encode("utf-8"))


def _json_sanitize(payload: Any) -> Any:
    """Return a JSON-round-tripped deep copy for fail-closed serialization."""
    return json.loads(json.dumps(payload))


def write_fasta(path: str | Path, records: Sequence[tuple[str, str]]) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    with path.open("w", encoding="utf-8") as handle:
        for identifier, sequence in records:
            if not identifier or any(ch.isspace() for ch in identifier):
                raise ValueError(f"invalid FASTA identifier: {identifier!r}")
            if identifier in seen:
                raise ValueError(f"duplicate FASTA identifier: {identifier}")
            seen.add(identifier)
            seq = str(sequence).strip().upper()
            if not seq:
                raise ValueError(f"empty FASTA sequence for {identifier}")
            handle.write(f">{identifier}\n{seq}\n")
    if not records:
        raise ValueError(f"refusing to write empty FASTA: {path}")
    return sha256_file(path) or ""


def inspect_fasta(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file() or path.stat().st_size <= 0:
        raise RuntimeError(f"FASTA missing or empty: {path}")
    records = 0
    bases = 0
    empty_records = 0
    current_has_sequence = False
    with path.open(encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if records > 0 and not current_has_sequence:
                    empty_records += 1
                records += 1
                current_has_sequence = False
            else:
                current_has_sequence = True
                bases += len(line)
        if records > 0 and not current_has_sequence:
            empty_records += 1
    if records <= 0 or bases <= 0 or empty_records:
        raise RuntimeError(
            f"invalid FASTA {path}: records={records} bases={bases} "
            f"empty_records={empty_records}"
        )
    return {
        "records": records,
        "bases": bases,
        "empty_records": empty_records,
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def torch_import_status() -> dict[str, Any]:
    torch_prefix = "torch" + "."
    loaded = sorted(
        name
        for name in list(sys.modules)
        if (name == "torch" or name.startswith(torch_prefix))
        and sys.modules.get(name) is not None
    )
    return {
        "torch_imported": bool(loaded),
        "torch_modules_loaded": loaded[:10],
        "zero_torch_runtime": not loaded,
    }


def verify_non_sealing_guard() -> dict[str, Any]:
    stage15 = _load_stage15()
    base = stage15._load_base()
    locked_path = VAULT_ROOT / "locked_v1"
    if locked_path.exists():
        raise RuntimeError(f"locked_v1 must be absent: {locked_path}")
    runs = {key: 0 for key in base.REQUIRED_RUN_KEYS}
    torch_status = torch_import_status()
    return {
        "guard": "non_sealing_zero_run_read_only_guard",
        "vault_root": str(VAULT_ROOT),
        "locked_v1_path": str(locked_path),
        "locked_v1_exists": False,
        "locked_v1_absent": True,
        "vault_sealed": False,
        "vault_writes_performed": False,
        "stage14_15_cache_writes_performed": False,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "runs": runs,
        "network_calls": 0,
        "mmcif_downloads": 0,
        "docking_runs_executed": 0,
        "model_training_runs": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
        "gpu_jobs": 0,
        "portable_gpu_free": True,
        "torch": torch_status,
        "max_mmseqs_threads": MAX_MMSEQS_THREADS,
        "claim_flags": dict(CLAIM_FLAGS),
    }


def collect_frozen_input_provenance() -> dict[str, Any]:
    inputs = {
        "stage1_5_train_purge_script": STAGE15_SCRIPT_PATH,
        "train_r3_manifest": TRAIN_MANIFEST_PATH,
        "rr7_full_3d_audit_detail": RR7_DETAIL_PATH,
        "part_a_r35_purge_analysis": PART_A_ANALYSIS_PATH,
        "canonical_r35_rr7_cases": CANONICAL_CASES_PATH,
        "protected_reference_sequences": PROTECTED_REFS_PATH,
        "mmseqs2_binary_15_6f452": MMSEQS_BINARY,
    }
    provenance: dict[str, Any] = {}
    for key, path in inputs.items():
        path = Path(path)
        if not path.is_file():
            raise RuntimeError(f"required frozen input missing: {key}: {path}")
        provenance[key] = {
            "path": str(path),
            "exists": True,
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
    if (
        provenance["mmseqs2_binary_15_6f452"]["sha256"]
        != MMSEQS_BINARY_SHA256_EXPECTED
    ):
        raise RuntimeError(
            "MMseqs2 binary sha256 mismatch: "
            f"{provenance['mmseqs2_binary_15_6f452']['sha256']} != "
            f"{MMSEQS_BINARY_SHA256_EXPECTED}"
        )
    provenance["mmseqs2_binary_15_6f452"]["sha256_expected"] = (
        MMSEQS_BINARY_SHA256_EXPECTED
    )
    provenance["mmseqs2_binary_15_6f452"]["mmseqs_release"] = MMSEQS_RELEASE
    return provenance


# ---------------------------------------------------------------------------
# Input loading (reusing Stage 1.5 frozen helper) and evaluation cohorts
# ---------------------------------------------------------------------------


def load_p4_baseline() -> dict[str, Any]:
    stage15 = _load_stage15()
    data = stage15.load_part_a_inputs()
    removed_bundle = stage15._removed_by_policy(data)
    removed = removed_bundle["removed"]
    p4_removed = set(removed["P4_FULL_POLYMER_597"])
    all_train = set(data["cases"])
    p4_survivors = all_train - p4_removed
    if len(all_train) != 4269:
        raise RuntimeError(f"train manifest count changed: {len(all_train)}")
    if len(p4_removed) != 525 or len(p4_survivors) != 3744:
        raise RuntimeError(
            f"P4 baseline changed: removed={len(p4_removed)} "
            f"survivors={len(p4_survivors)}"
        )
    return {
        "stage15": stage15,
        "data": data,
        "removed_bundle": removed_bundle,
        "all_train": all_train,
        "p4_removed": p4_removed,
        "p4_survivors": p4_survivors,
    }


def load_eval_cohorts(baseline: Mapping[str, Any]) -> dict[str, Any]:
    stage15 = baseline["stage15"]
    prior_cohorts = read_json(stage15.CACHE_ROOT / "prior_cohorts.json")
    prior_metadata = read_json(
        stage15.CACHE_ROOT / "prior_rcsb_metadata.json"
    )["entries"]
    canonical_cases = read_json(CANONICAL_CASES_PATH)
    canonical_by_cohort: dict[str, set[str]] = collections.defaultdict(set)
    canonical_case_counts: dict[str, int] = collections.Counter()
    for case in canonical_cases.get("cases") or []:
        cohort = str(case.get("cohort"))
        canonical_case_counts[cohort] += 1
        canonical_by_cohort[cohort].add(
            str(case.get("pdb_id_normalized") or case.get("pdb_id_raw")).lower()
        )
    eval_cohorts: dict[str, Any] = {}
    for cohort in EVAL_COHORT_ORDER:
        manifest_path = EVAL_MANIFEST_PATHS[cohort]
        if not manifest_path.is_file():
            raise RuntimeError(
                f"evaluation manifest missing for {cohort}: {manifest_path}"
            )
        manifest = read_json(manifest_path)
        manifest_cases = manifest.get("cases")
        if not isinstance(manifest_cases, list) or not manifest_cases:
            raise RuntimeError(f"evaluation manifest empty: {manifest_path}")
        prior_pdbs = set(
            str(p).lower()
            for p in prior_cohorts["cohorts"][cohort]["pdb_ids_lower"]
        )
        manifest_pdbs: set[str] = set()
        ligands: dict[str, str | None] = {}
        for case in manifest_cases:
            pdb_id = str(case.get("pdb_id") or "").lower()
            if not pdb_id:
                raise RuntimeError(f"missing pdb_id in {manifest_path}")
            if pdb_id in manifest_pdbs:
                raise RuntimeError(
                    f"duplicate eval PDB {pdb_id} in {manifest_path}"
                )
            manifest_pdbs.add(pdb_id)
            smiles = case.get("smiles")
            ligands[pdb_id] = (
                str(smiles) if isinstance(smiles, str) and smiles.strip() else None
            )
        if manifest_pdbs != prior_pdbs:
            raise RuntimeError(
                f"eval PDB set mismatch for {cohort}: "
                f"manifest={len(manifest_pdbs)} prior={len(prior_pdbs)}"
            )
        canonical_label = CANONICAL_COHORT_LABELS[cohort]
        canonical_set = canonical_by_cohort.get(canonical_label, set())
        if canonical_set and canonical_set != manifest_pdbs:
            raise RuntimeError(
                f"canonical_r35_rr7_cases PDB set mismatch for {cohort}: "
                f"{len(canonical_set)} != {len(manifest_pdbs)}"
            )
        if canonical_case_counts.get(canonical_label, 0) not in (
            0,
            len(manifest_pdbs),
        ):
            raise RuntimeError(
                f"canonical case count mismatch for {cohort}: "
                f"{canonical_case_counts.get(canonical_label, 0)}"
            )
        sequences: dict[str, list[str]] = {}
        missing_sequence_pdbs: list[str] = []
        for pdb_id in sorted(manifest_pdbs):
            entry = prior_metadata.get(pdb_id.upper()) or {}
            seqs = [
                str(s).strip().upper()
                for s in (entry.get("sequences") or [])
                if isinstance(s, str) and s.strip()
            ]
            if not seqs:
                missing_sequence_pdbs.append(pdb_id)
                sequences[pdb_id] = []
            else:
                sequences[pdb_id] = seqs
        eval_cohorts[cohort] = {
            "cohort": cohort,
            "short_label": COHORT_SHORT_LABELS[cohort],
            "manifest_path": str(manifest_path),
            "manifest_sha256": sha256_file(manifest_path),
            "manifest_bytes": manifest_path.stat().st_size,
            "pdbs": manifest_pdbs,
            "ligand_smiles_by_pdb": ligands,
            "sequences_by_pdb": sequences,
            "missing_sequence_pdbs": missing_sequence_pdbs,
            "prior_cohort_cache_name": cohort,
            "manifest_top_level": {
                k: manifest.get(k)
                for k in ("name", "total", "n_train", "n_cluster_val")
                if k in manifest
            },
        }
    # Also record prior cohort/reference cache provenance.
    extra_inputs = {
        "prior_cohorts_cache": {
            "path": str(stage15.CACHE_ROOT / "prior_cohorts.json"),
            "sha256": sha256_file(stage15.CACHE_ROOT / "prior_cohorts.json"),
            "bytes": (stage15.CACHE_ROOT / "prior_cohorts.json").stat().st_size,
        },
        "prior_rcsb_metadata_cache": {
            "path": str(stage15.CACHE_ROOT / "prior_rcsb_metadata.json"),
            "sha256": sha256_file(
                stage15.CACHE_ROOT / "prior_rcsb_metadata.json"
            ),
            "bytes": (
                stage15.CACHE_ROOT / "prior_rcsb_metadata.json"
            ).stat().st_size,
        },
        "canonical_cases_cohort_case_counts": dict(
            sorted(canonical_case_counts.items())
        ),
    }
    for cohort, info in eval_cohorts.items():
        extra_inputs[f"eval_manifest::{cohort}"] = {
            "path": info["manifest_path"],
            "sha256": info["manifest_sha256"],
            "bytes": info["manifest_bytes"],
        }
    return {
        "prior_cohorts": prior_cohorts,
        "prior_metadata": prior_metadata,
        "canonical_cases": canonical_cases,
        "cohorts": eval_cohorts,
        "extra_inputs": extra_inputs,
    }


# ---------------------------------------------------------------------------
# RDKit ligand descriptors and overlap computation
# ---------------------------------------------------------------------------

_MORGAN_GENERATOR = None


def _morgan_generator():
    global _MORGAN_GENERATOR
    if _MORGAN_GENERATOR is None:
        from rdkit.Chem import rdFingerprintGenerator

        _MORGAN_GENERATOR = rdFingerprintGenerator.GetMorganGenerator(
            radius=2, fpSize=2048
        )
    return _MORGAN_GENERATOR


def canonical_ligand_record(smiles: Any) -> dict[str, Any]:
    """Return canonical descriptors, marking missing/unparseable as UNKNOWN."""
    from rdkit import Chem, RDLogger
    from rdkit.Chem import inchi
    from rdkit.Chem.Scaffolds import MurckoScaffold

    RDLogger.DisableLog("rdApp.*")
    rec: dict[str, Any] = {
        "raw_smiles": smiles if isinstance(smiles, str) else None,
        "status": "UNKNOWN",
        "canonical_smiles": None,
        "inchikey": None,
        "murcko_scaffold": None,
        "morgan_ecfp4_hex": None,
        "morgan_ecfp4_bit_count": None,
        "error": None,
    }
    if not isinstance(smiles, str) or not smiles.strip():
        rec["error"] = "missing_smiles"
        return rec
    try:
        mol = Chem.MolFromSmiles(smiles)
    except Exception as exc:  # pragma: no cover - defensive RDKit guard
        rec["error"] = f"{type(exc).__name__}:{str(exc)[:80]}"
        return rec
    if mol is None:
        rec["error"] = "rdkit_parse_failed"
        return rec
    try:
        canonical = Chem.MolToSmiles(
            mol, isomericSmiles=True, canonical=True
        )
    except Exception as exc:  # pragma: no cover - defensive RDKit guard
        rec["error"] = f"{type(exc).__name__}:{str(exc)[:80]}"
        return rec
    if not canonical:
        rec["error"] = "empty_canonical_smiles"
        return rec
    rec["canonical_smiles"] = canonical
    rec["status"] = "OK"
    try:
        ik = inchi.MolToInchiKey(mol)
        rec["inchikey"] = ik or None
    except Exception as exc:
        rec["inchikey"] = None
        rec["inchikey_error"] = f"{type(exc).__name__}:{str(exc)[:80]}"
    try:
        scaffold = MurckoScaffold.GetScaffoldForMol(mol)
        rec["murcko_scaffold"] = Chem.MolToSmiles(
            scaffold, isomericSmiles=True, canonical=True
        )
    except Exception as exc:
        rec["murcko_scaffold"] = None
        rec["murcko_error"] = f"{type(exc).__name__}:{str(exc)[:80]}"
    try:
        fp = _morgan_generator().GetFingerprint(mol)
        bitstring = fp.ToBitString()
        if len(bitstring) != 2048 or set(bitstring) - {"0", "1"}:
            raise ValueError("unexpected ECFP4 bitstring")
        rec["morgan_ecfp4_hex"] = format(int(bitstring, 2), "0512x")
        rec["morgan_ecfp4_bit_count"] = int(fp.GetNumOnBits())
    except Exception as exc:
        rec["morgan_ecfp4_hex"] = None
        rec["morgan_ecfp4_bit_count"] = None
        rec["fingerprint_error"] = f"{type(exc).__name__}:{str(exc)[:80]}"
    return rec


def fp_bits_from_hex(hex_str: str) -> np.ndarray:
    if not isinstance(hex_str, str) or len(hex_str) != 512:
        raise ValueError("morgan_ecfp4_hex must be 512 hex chars (2048 bits)")
    raw = bytes.fromhex(hex_str)
    bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8))
    if bits.size != 2048:
        raise ValueError("decoded fingerprint must have 2048 bits")
    return bits.astype(np.float32)


def ligand_coverage_stats(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    recs = list(records)
    ok = [r for r in recs if r.get("status") == "OK"]
    return {
        "complex_count": len(recs),
        "status_ok": len(ok),
        "unknown_count": len(recs) - len(ok),
        "canonical_smiles_available": sum(
            1 for r in recs if r.get("canonical_smiles")
        ),
        "inchikey_available": sum(1 for r in recs if r.get("inchikey")),
        "murcko_scaffold_available": sum(
            1 for r in recs if r.get("murcko_scaffold") is not None
        ),
        "murcko_nonempty_scaffold_count": sum(
            1 for r in recs if r.get("murcko_scaffold")
        ),
        "murcko_empty_acyclic_scaffold_count": sum(
            1 for r in recs if r.get("murcko_scaffold") == ""
        ),
        "fingerprint_available": sum(
            1 for r in recs if r.get("morgan_ecfp4_hex")
        ),
        "unknown_errors": dict(
            collections.Counter(
                str(r.get("error") or "unknown")
                for r in recs
                if r.get("status") != "OK"
            )
        ),
    }


def _empty_ligand_metric_sets() -> dict[str, set[str]]:
    return {metric: set() for metric in LIGAND_METRIC_DEFINITIONS}


def compute_ligand_overlap_sets(
    train_records: Mapping[str, Mapping[str, Any]],
    eval_records_by_cohort: Mapping[str, Mapping[str, Mapping[str, Any]]],
    cohort_order: Sequence[str] = EVAL_COHORT_ORDER,
    *,
    top_k: int = 10,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute exact/EFP4/scaffold overlap train-PDB sets, pooled and per-cohort."""
    train_pdbs = sorted(train_records)
    valid_train = [
        pdb
        for pdb in train_pdbs
        if train_records[pdb].get("status") == "OK"
        and train_records[pdb].get("morgan_ecfp4_hex")
    ]
    if valid_train:
        train_matrix = np.vstack(
            [
                fp_bits_from_hex(
                    str(train_records[pdb]["morgan_ecfp4_hex"])
                )
                for pdb in valid_train
            ]
        )
        train_bits = train_matrix.sum(axis=1, dtype=np.float64)
    else:
        train_matrix = np.zeros((0, 2048), dtype=np.float32)
        train_bits = np.zeros((0,), dtype=np.float64)

    eval_entries: list[tuple[str, str, Mapping[str, Any]]] = []
    eval_coverage: dict[str, Any] = {}
    for cohort in cohort_order:
        recs = eval_records_by_cohort.get(cohort, {})
        eval_coverage[cohort] = ligand_coverage_stats(recs.values())
        for pdb in sorted(recs):
            rec = recs[pdb]
            eval_entries.append((cohort, pdb, rec))
    valid_eval = [
        (cohort, pdb, rec)
        for cohort, pdb, rec in eval_entries
        if rec.get("status") == "OK" and rec.get("morgan_ecfp4_hex")
    ]
    if valid_eval:
        eval_matrix = np.vstack(
            [
                fp_bits_from_hex(str(rec["morgan_ecfp4_hex"]))
                for _, _, rec in valid_eval
            ]
        )
        eval_bits = eval_matrix.sum(axis=1, dtype=np.float64)
        inter = train_matrix @ eval_matrix.T
        union = train_bits[:, None] + eval_bits[None, :] - inter
        with np.errstate(divide="ignore", invalid="ignore"):
            tanimoto = np.where(union > 0, inter / union, 0.0).astype(
                np.float64
            )
    else:
        eval_matrix = np.zeros((0, 2048), dtype=np.float32)
        eval_bits = np.zeros((0,), dtype=np.float64)
        tanimoto = np.zeros((len(valid_train), 0), dtype=np.float64)

    metric_sets: dict[str, Any] = {
        "pooled": _empty_ligand_metric_sets(),
        "per_cohort": {
            cohort: _empty_ligand_metric_sets() for cohort in cohort_order
        },
    }
    eval_pdb_matched: dict[str, Any] = {
        "pooled": {
            metric: set() for metric in LIGAND_METRIC_DEFINITIONS
        },
        "per_cohort": {
            cohort: {
                metric: set() for metric in LIGAND_METRIC_DEFINITIONS
            }
            for cohort in cohort_order
        },
    }

    # Exact matches operating on descriptor strings.
    pooled_eval_smiles: dict[str, set[str]] = collections.defaultdict(set)
    pooled_eval_ik: dict[str, set[str]] = collections.defaultdict(set)
    pooled_eval_scaffold: dict[str, set[str]] = collections.defaultdict(set)
    for cohort, pdb, rec in eval_entries:
        cs = rec.get("canonical_smiles")
        ik = rec.get("inchikey")
        sc = rec.get("murcko_scaffold")
        if cs:
            pooled_eval_smiles[str(cs)].add(pdb)
        if ik:
            pooled_eval_ik[str(ik)].add(pdb)
        if sc:
            pooled_eval_scaffold[str(sc)].add(pdb)

    def _record_exact(metric: str, train_pdb: str, rec: Mapping[str, Any]) -> None:
        cs = rec.get("canonical_smiles")
        ik = rec.get("inchikey")
        sc = rec.get("murcko_scaffold")
        if metric == "exact_canonical_smiles" and cs:
            matched = pooled_eval_smiles.get(str(cs))
            if matched:
                metric_sets["pooled"][metric].add(train_pdb)
                eval_pdb_matched["pooled"][metric].update(matched)
                for cohort in cohort_order:
                    cohort_eval = eval_records_by_cohort.get(cohort, {})
                    for eval_pdb in matched:
                        eval_rec = cohort_eval.get(eval_pdb)
                        if (
                            eval_rec
                            and eval_rec.get("canonical_smiles") == cs
                        ):
                            metric_sets["per_cohort"][cohort][metric].add(
                                train_pdb
                            )
                            eval_pdb_matched["per_cohort"][cohort][
                                metric
                            ].add(eval_pdb)
        elif metric == "exact_inchikey" and ik:
            matched = pooled_eval_ik.get(str(ik))
            if matched:
                metric_sets["pooled"][metric].add(train_pdb)
                eval_pdb_matched["pooled"][metric].update(matched)
                for cohort in cohort_order:
                    cohort_eval = eval_records_by_cohort.get(cohort, {})
                    for eval_pdb in matched:
                        eval_rec = cohort_eval.get(eval_pdb)
                        if eval_rec and eval_rec.get("inchikey") == ik:
                            metric_sets["per_cohort"][cohort][metric].add(
                                train_pdb
                            )
                            eval_pdb_matched["per_cohort"][cohort][
                                metric
                            ].add(eval_pdb)
        elif metric == "exact_murcko_scaffold" and sc:
            matched = pooled_eval_scaffold.get(str(sc))
            if matched:
                metric_sets["pooled"][metric].add(train_pdb)
                eval_pdb_matched["pooled"][metric].update(matched)
                for cohort in cohort_order:
                    cohort_eval = eval_records_by_cohort.get(cohort, {})
                    for eval_pdb in matched:
                        eval_rec = cohort_eval.get(eval_pdb)
                        if eval_rec and eval_rec.get("murcko_scaffold") == sc:
                            metric_sets["per_cohort"][cohort][metric].add(
                                train_pdb
                            )
                            eval_pdb_matched["per_cohort"][cohort][
                                metric
                            ].add(eval_pdb)

    for pdb in train_pdbs:
        rec = train_records[pdb]
        if rec.get("status") != "OK":
            continue
        for metric in (
            "exact_canonical_smiles",
            "exact_inchikey",
            "exact_murcko_scaffold",
        ):
            _record_exact(metric, pdb, rec)

    # ECFP4 thresholds pooled and per cohort.
    def _collect_tanimoto_hits(
        threshold: float,
        metric: str,
        column_indices: Sequence[int],
        target_metric_sets: set[str],
        target_eval_matched: set[str],
    ) -> None:
        if not valid_train or not column_indices:
            return
        columns = list(column_indices)
        sub = tanimoto[:, columns]
        hit_rows, hit_cols = np.where(sub >= (threshold - 1e-12))
        for row_idx, col_idx in zip(hit_rows, hit_cols):
            train_pdb = valid_train[int(row_idx)]
            eval_pdb = valid_eval[int(columns[int(col_idx)])][1]
            target_metric_sets.add(train_pdb)
            target_eval_matched.add(eval_pdb)

    all_columns = list(range(len(valid_eval)))
    for metric, threshold in (
        ("ecfp4_ge_0_85", 0.85),
        ("ecfp4_ge_0_70", 0.70),
    ):
        _collect_tanimoto_hits(
            threshold,
            metric,
            all_columns,
            metric_sets["pooled"][metric],
            eval_pdb_matched["pooled"][metric],
        )
        for cohort in cohort_order:
            cols = [
                i
                for i, (c, _, _) in enumerate(valid_eval)
                if c == cohort
            ]
            _collect_tanimoto_hits(
                threshold,
                metric,
                cols,
                metric_sets["per_cohort"][cohort][metric],
                eval_pdb_matched["per_cohort"][cohort][metric],
            )

    max_pooled = float(tanimoto.max()) if tanimoto.size else None
    max_by_cohort: dict[str, float | None] = {}
    for cohort in cohort_order:
        cols = [i for i, (c, _, _) in enumerate(valid_eval) if c == cohort]
        max_by_cohort[cohort] = (
            float(tanimoto[:, cols].max())
            if tanimoto.size and cols
            else None
        )
    top_matches: list[dict[str, Any]] = []
    if tanimoto.size:
        flat_order = np.argsort(-tanimoto, axis=None, kind="stable")[:top_k]
        for flat in flat_order:
            row, col = np.unravel_index(int(flat), tanimoto.shape)
            value = float(tanimoto[row, col])
            if value <= 0.0:
                break
            cohort, eval_pdb, _ = valid_eval[int(col)]
            top_matches.append(
                {
                    "train_pdb": valid_train[int(row)],
                    "eval_pdb": eval_pdb,
                    "eval_cohort": cohort,
                    "tanimoto": round(value, 6),
                }
            )

    # Summary over train PDB sets (sets are returned separately for policy use).
    def _scope_summary(scope_sets: Mapping[str, set[str]]) -> dict[str, Any]:
        any_union: set[str] = set()
        for s in scope_sets.values():
            any_union |= s
        p5a_union = (
            scope_sets["exact_canonical_smiles"]
            | scope_sets["exact_inchikey"]
            | scope_sets["ecfp4_ge_0_85"]
        )
        return {
            "train_pdbs_overlapping": {
                metric: len(scope_sets[metric])
                for metric in LIGAND_METRIC_DEFINITIONS
            },
            "any_ligand_overlap_train_pdbs": len(any_union),
            "p5a_ligand_union_train_pdbs": len(p5a_union),
        }

    summary: dict[str, Any] = {
        "train_complex_count": len(train_records),
        "eval_complex_count": len(eval_entries),
        "train_ligand_coverage": ligand_coverage_stats(
            train_records.values()
        ),
        "eval_ligand_coverage_by_cohort": eval_coverage,
        "metric_definitions": dict(LIGAND_METRIC_DEFINITIONS),
        "unknown_handling": (
            "Missing/unparseable ligand SMILES are retained as status=UNKNOWN, "
            "reported in coverage counts, and excluded from positive match "
            "numerators (never silently dropped). Empty acyclic Bemis-Murcko "
            "scaffolds ('') are reported separately and excluded from exact "
            "scaffold matching."
        ),
        "pooled": {
            "overlap": _scope_summary(metric_sets["pooled"]),
            "train_pdbs_overlapping_by_metric": {
                metric: sorted(metric_sets["pooled"][metric])
                for metric in LIGAND_METRIC_DEFINITIONS
            },
            "eval_pdbs_matched_by_metric": {
                metric: len(eval_pdb_matched["pooled"][metric])
                for metric in LIGAND_METRIC_DEFINITIONS
            },
            "max_ecfp4_tanimoto": max_pooled,
            "max_ecfp4_tanimoto_by_cohort": max_by_cohort,
            "top_ecfp4_matches": top_matches,
        },
        "per_cohort": {
            cohort: {
                "overlap": _scope_summary(metric_sets["per_cohort"][cohort]),
                "eval_pdbs_matched_by_metric": {
                    metric: len(
                        eval_pdb_matched["per_cohort"][cohort][metric]
                    )
                    for metric in LIGAND_METRIC_DEFINITIONS
                },
                "max_ecfp4_tanimoto": max_by_cohort[cohort],
            }
            for cohort in cohort_order
        },
    }
    raw_sets = {
        "pooled": {
            metric: set(metric_sets["pooled"][metric])
            for metric in LIGAND_METRIC_DEFINITIONS
        },
        "per_cohort": {
            cohort: {
                metric: set(metric_sets["per_cohort"][cohort][metric])
                for metric in LIGAND_METRIC_DEFINITIONS
            }
            for cohort in cohort_order
        },
    }
    return summary, raw_sets


# ---------------------------------------------------------------------------
# Sequence similarity computation
# ---------------------------------------------------------------------------


def classify_sequence_hit(hit: Mapping[str, Any]) -> dict[str, bool]:
    fident = float(hit["fident"])
    alnlen = int(hit["alnlen"])
    qcov = hit.get("query_span_coverage")
    tcov = hit.get("target_span_coverage")
    if qcov is None:
        qlen = int(hit["qlen"])
        qstart, qend = int(hit["qstart"]), int(hit["qend"])
        qcov = max(0, qend - qstart + 1) / qlen if qlen > 0 else 0.0
    if tcov is None:
        tlen = int(hit["tlen"])
        tstart, tend = int(hit["tstart"]), int(hit["tend"])
        tcov = max(0, tend - tstart + 1) / tlen if tlen > 0 else 0.0
    max_cov = max(float(qcov), float(tcov))
    return {
        "any_local_ge_0_30": fident >= 0.30,
        "domain_ge_0_30_aln_ge_50": fident >= 0.30 and alnlen >= 50,
        "high_domain_ge_0_50_aln_ge_50": (
            fident >= 0.50 and alnlen >= 50
        ),
        "near_span_ge_0_30_max_cov_ge_0_50": (
            fident >= 0.30 and max_cov >= 0.50
        ),
    }


def compute_sequence_similarity_summary(
    hits: Sequence[Mapping[str, Any]],
    train_seq_to_pdbs: Mapping[str, set[str]],
    eval_seq_to_cohorts: Mapping[str, set[str]],
    eval_seq_to_pdbs: Mapping[str, set[str]],
    cohort_order: Sequence[str] = EVAL_COHORT_ORDER,
    *,
    eval_seq_to_cohort_pdbs: Mapping[str, Mapping[str, set[str]]] | None = None,
    cohort_to_eval_pdbs: Mapping[str, set[str]] | None = None,
    top_k: int = 20,
) -> tuple[dict[str, Any], dict[str, Any]]:
    metric_names = tuple(SEQ_METRIC_DEFINITIONS)

    def _empty_scope() -> dict[str, dict[str, Any]]:
        return {
            metric: {
                "train_pdbs": set(),
                "train_sequences": set(),
                "eval_sequences": set(),
                "eval_pdbs": set(),
                "hit_rows": 0,
                "max_fident": None,
                "max_alnlen": None,
            }
            for metric in metric_names
        }

    pooled = _empty_scope()
    per_cohort = {cohort: _empty_scope() for cohort in cohort_order}
    top_hits: list[dict[str, Any]] = []
    max_fident_overall = 0.0
    max_alnlen_overall = 0
    unmapped_queries: set[str] = set()
    unmapped_targets: set[str] = set()
    for hit in hits:
        query = str(hit["query"])
        target = str(hit["target"])
        if query not in train_seq_to_pdbs:
            unmapped_queries.add(query)
            continue
        if target not in eval_seq_to_cohorts:
            unmapped_targets.add(target)
            continue
        fident = float(hit["fident"])
        alnlen = int(hit["alnlen"])
        max_fident_overall = max(max_fident_overall, fident)
        max_alnlen_overall = max(max_alnlen_overall, alnlen)
        flags = classify_sequence_hit(hit)
        train_pdbs = train_seq_to_pdbs[query]
        eval_pdbs = eval_seq_to_pdbs.get(target, set())
        cohorts = eval_seq_to_cohorts[target]
        qcov = float(
            hit.get("query_span_coverage")
            if hit.get("query_span_coverage") is not None
            else max(0, int(hit["qend"]) - int(hit["qstart"]) + 1)
            / max(1, int(hit["qlen"]))
        )
        tcov = float(
            hit.get("target_span_coverage")
            if hit.get("target_span_coverage") is not None
            else max(0, int(hit["tend"]) - int(hit["tstart"]) + 1)
            / max(1, int(hit["tlen"]))
        )
        top_hits.append(
            {
                "query_seq_id": query,
                "target_seq_id": target,
                "fident": fident,
                "alnlen": alnlen,
                "qcov": round(qcov, 6),
                "tcov": round(tcov, 6),
                "eval_cohorts": sorted(cohorts),
                "train_pdb_sample": sorted(train_pdbs)[:5],
                "eval_pdb_sample": sorted(eval_pdbs)[:5],
            }
        )
        if len(top_hits) >= max(top_k * 8, 32):
            top_hits.sort(
                key=lambda h: (
                    -h["fident"],
                    -h["alnlen"],
                    h["query_seq_id"],
                    h["target_seq_id"],
                )
            )
            del top_hits[top_k:]
        for metric, passed in flags.items():
            if not passed:
                continue
            bucket = pooled[metric]
            bucket["train_pdbs"].update(train_pdbs)
            bucket["train_sequences"].add(query)
            bucket["eval_sequences"].add(target)
            bucket["eval_pdbs"].update(eval_pdbs)
            bucket["hit_rows"] += 1
            bucket["max_fident"] = (
                fident
                if bucket["max_fident"] is None
                else max(float(bucket["max_fident"]), fident)
            )
            bucket["max_alnlen"] = (
                alnlen
                if bucket["max_alnlen"] is None
                else max(int(bucket["max_alnlen"]), alnlen)
            )
            for cohort in cohorts:
                if cohort not in per_cohort:
                    continue
                if eval_seq_to_cohort_pdbs is not None:
                    cohort_eval_pdbs = set(
                        eval_seq_to_cohort_pdbs.get(target, {}).get(
                            cohort, set()
                        )
                    )
                elif cohort_to_eval_pdbs is not None:
                    cohort_eval_pdbs = eval_pdbs & set(
                        cohort_to_eval_pdbs.get(cohort, set())
                    )
                else:
                    cohort_eval_pdbs = eval_pdbs
                c = per_cohort[cohort][metric]
                c["train_pdbs"].update(train_pdbs)
                c["train_sequences"].add(query)
                c["eval_sequences"].add(target)
                c["eval_pdbs"].update(cohort_eval_pdbs)
                c["hit_rows"] += 1
                c["max_fident"] = (
                    fident
                    if c["max_fident"] is None
                    else max(float(c["max_fident"]), fident)
                )
                c["max_alnlen"] = (
                    alnlen
                    if c["max_alnlen"] is None
                    else max(int(c["max_alnlen"]), alnlen)
                )
    top_hits.sort(
        key=lambda h: (
            -h["fident"],
            -h["alnlen"],
            h["query_seq_id"],
            h["target_seq_id"],
        )
    )

    def _summarize(scope: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        return {
            metric: {
                "train_pdbs_hit": len(scope[metric]["train_pdbs"]),
                "train_sequences_hit": len(scope[metric]["train_sequences"]),
                "eval_sequences_hit": len(scope[metric]["eval_sequences"]),
                "eval_pdbs_hit": len(scope[metric]["eval_pdbs"]),
                "hit_rows": int(scope[metric]["hit_rows"]),
                "max_fident": scope[metric]["max_fident"],
                "max_alnlen": scope[metric]["max_alnlen"],
            }
            for metric in metric_names
        }

    summary = {
        "query_sequence_count": len(train_seq_to_pdbs),
        "target_sequence_count": len(eval_seq_to_cohorts),
        "hit_rows_total": len(hits),
        "unmapped_query_id_count": len(unmapped_queries),
        "unmapped_target_id_count": len(unmapped_targets),
        "metric_definitions": dict(SEQ_METRIC_DEFINITIONS),
        "max_fident_overall": max_fident_overall if hits else None,
        "max_alnlen_overall": max_alnlen_overall if hits else None,
        "pooled": _summarize(pooled),
        "per_cohort": {
            cohort: _summarize(per_cohort[cohort])
            for cohort in cohort_order
        },
        "top_hits": top_hits[:top_k],
    }
    if unmapped_queries or unmapped_targets:
        raise RuntimeError(
            "MMseqs2 hits contain unmapped sequence IDs: "
            f"queries={len(unmapped_queries)} targets={len(unmapped_targets)}"
        )
    raw_sets = {
        "pooled": {
            metric: set(pooled[metric]["train_pdbs"])
            for metric in metric_names
        },
        "per_cohort": {
            cohort: {
                metric: set(per_cohort[cohort][metric]["train_pdbs"])
                for metric in metric_names
            }
            for cohort in cohort_order
        },
    }
    return summary, raw_sets


# ---------------------------------------------------------------------------
# Provenance-bound MMseqs2 easy-search cache
# ---------------------------------------------------------------------------


def compute_provenance_binding(
    query_fasta: str | Path,
    target_fasta: str | Path,
    params: Mapping[str, Any],
) -> dict[str, Any]:
    query_fasta = Path(query_fasta)
    target_fasta = Path(target_fasta)
    query_info = inspect_fasta(query_fasta)
    target_info = inspect_fasta(target_fasta)
    if not MMSEQS_BINARY.is_file():
        raise RuntimeError(f"MMseqs2 binary missing: {MMSEQS_BINARY}")
    binary_sha = sha256_file(MMSEQS_BINARY)
    if binary_sha != MMSEQS_BINARY_SHA256_EXPECTED:
        raise RuntimeError(
            f"MMseqs2 binary sha256 mismatch: {binary_sha}"
        )
    binding: dict[str, Any] = {
        "schema": PROVENANCE_SCHEMA,
        "query_fasta_path": str(query_fasta),
        "query_fasta_sha256": query_info["sha256"],
        "query_fasta_records": query_info["records"],
        "query_fasta_bases": query_info["bases"],
        "target_fasta_path": str(target_fasta),
        "target_fasta_sha256": target_info["sha256"],
        "target_fasta_records": target_info["records"],
        "target_fasta_bases": target_info["bases"],
        "mmseqs_binary": str(MMSEQS_BINARY),
        "mmseqs_binary_sha256": binary_sha,
        "mmseqs_release": MMSEQS_RELEASE,
        "params": json.loads(json.dumps(dict(params), sort_keys=True)),
    }
    binding["binding_sha256"] = sha256_text(
        json.dumps(binding, sort_keys=True, separators=(",", ":"))
    )
    return binding


def validate_provenance_cache(
    meta_path: str | Path,
    output_path: str | Path,
    expected_binding: Mapping[str, Any],
) -> tuple[bool, str]:
    meta_path = Path(meta_path)
    output_path = Path(output_path)
    if not meta_path.is_file():
        return False, "meta_missing"
    if not output_path.is_file() or output_path.stat().st_size <= 0:
        return False, "output_missing_or_empty"
    try:
        meta = read_json(meta_path)
    except Exception:
        return False, "meta_unreadable"
    if meta.get("schema") != PROVENANCE_SCHEMA:
        return False, "schema_mismatch"
    provenance = meta.get("provenance") or {}
    if provenance.get("schema") != PROVENANCE_SCHEMA:
        return False, "provenance_schema_mismatch"
    if provenance.get("binding_sha256") != expected_binding.get(
        "binding_sha256"
    ):
        return False, "binding_sha256_mismatch"
    for key in (
        "query_fasta_sha256",
        "target_fasta_sha256",
        "mmseqs_binary_sha256",
        "params",
        "query_fasta_records",
        "target_fasta_records",
    ):
        if provenance.get(key) != expected_binding.get(key):
            return False, f"{key}_mismatch"
    if meta.get("output_sha256") != sha256_file(output_path):
        return False, "output_sha256_mismatch"
    return True, "cache_hit"


def _default_command_runner(command: Sequence[str], env: Mapping[str, str]):
    return subprocess.run(
        list(command),
        capture_output=True,
        text=True,
        check=False,
        env=dict(env),
    )


def build_easysearch_command(
    query_fasta: str | Path,
    target_fasta: str | Path,
    output_tsv: str | Path,
    tmp_dir: str | Path,
    params: Mapping[str, Any],
) -> list[str]:
    extra = [
        "--min-seq-id",
        str(params["min_seq_id"]),
        "-c",
        str(params["coverage"]),
        "--cov-mode",
        str(params["cov_mode"]),
        "-s",
        str(params["sensitivity"]),
        "--max-seqs",
        str(params["max_seqs"]),
        "-e",
        str(params["evalue"]),
    ]
    if int(params.get("add_self_matches", 0) or 0) == 1:
        extra += ["--add-self-matches", "1"]
    extra += [
        "--format-output",
        str(params["format_output"]),
        "--threads",
        str(int(params["threads"])),
    ]
    return [
        str(MMSEQS_BINARY),
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(output_tsv),
        str(tmp_dir),
        *extra,
    ]


def ensure_provenance_bound_search(
    query_fasta: str | Path,
    target_fasta: str | Path,
    output_tsv: str | Path,
    meta_path: str | Path,
    tmp_dir: str | Path,
    params: Mapping[str, Any],
    *,
    force: bool = False,
    command_runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run/reuse provenance-bound MMseqs2 easy-search with fail-closed cache."""
    query_fasta = Path(query_fasta)
    target_fasta = Path(target_fasta)
    output_tsv = Path(output_tsv)
    meta_path = Path(meta_path)
    tmp_dir = Path(tmp_dir)
    binding = compute_provenance_binding(query_fasta, target_fasta, params)
    if not force:
        valid, reason = validate_provenance_cache(
            meta_path, output_tsv, binding
        )
        if valid:
            meta = read_json(meta_path)
            meta["cache_hit"] = True
            meta["cache_reason"] = reason
            return meta
        cache_status = {"cache_hit": False, "cache_reason": reason}
    else:
        cache_status = {"cache_hit": False, "cache_reason": "force_rerun"}
    output_tsv.parent.mkdir(parents=True, exist_ok=True)
    if output_tsv.exists():
        output_tsv.unlink()
    if meta_path.exists():
        meta_path.unlink()
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    command = build_easysearch_command(
        query_fasta, target_fasta, output_tsv, tmp_dir, params
    )
    env = dict(os.environ)
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    runner = command_runner or _default_command_runner
    t0 = time.time()
    proc = runner(command, env)
    elapsed = round(time.time() - t0, 3)
    returncode = int(getattr(proc, "returncode", 1))
    stderr = str(getattr(proc, "stderr", "") or "")
    if returncode != 0 or not output_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 easy-search failed rc={returncode}: {stderr[-1200:]}"
        )
    meta = {
        "schema": PROVENANCE_SCHEMA,
        "provenance": binding,
        "command": command,
        "returncode": returncode,
        "elapsed_sec": elapsed,
        "rows": sum(
            1
            for line in output_tsv.open(
                encoding="utf-8", errors="replace"
            )
            if line.strip()
        ),
        "output_path": str(output_tsv),
        "output_sha256": sha256_file(output_tsv),
        "stderr_tail": stderr[-500:],
        "cache_hit": False,
        "cache_reason": cache_status["cache_reason"],
    }
    write_json_atomic(meta_path, meta)
    return meta


def parse_easysearch_output(path: str | Path) -> list[dict[str, Any]]:
    stage15 = _load_stage15()
    base = stage15._load_base()
    return base._core.parse_mmseqs_file(path, columns=SEQ_COLUMNS)


# ---------------------------------------------------------------------------
# Unknown-chain-role RR7 pair dissection
# ---------------------------------------------------------------------------


def _failure_details(
    pdb_id: str, failed_registry: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    detail = failed_registry.get(pdb_id)
    if detail is None:
        return {
            "pdb_id": pdb_id,
            "failure_status": "NOT_IN_FAILED_REGISTRY",
            "failure_category": "unclassified_not_in_failed_registry",
            "ligand_selection_method": None,
            "present_nonpoly_ccds": [],
            "rejected_ccd_reasons": [],
            "failure_reason_summary": (
                "referenced by unknown-chain-role pair but absent from "
                "failed_or_unclassified_pdbs"
            ),
        }
    status = str(detail.get("status") or "")
    present = [str(c) for c in (detail.get("present_nonpoly_ccds") or [])]
    rejected = []
    for item in detail.get("rejected_candidate_reasons") or []:
        rejected.append(
            {
                "ccd": item.get("ccd"),
                "reason": item.get("reason"),
                "heavy_atom_count": item.get("heavy_atom_count"),
            }
        )
    if status == "no_true_ligand_ccd_selected":
        category = "missing_ligand_no_true_ligand_ccd_selected"
        summary = (
            "no true non-solvent drug-like ligand selected; present non-poly "
            f"CCDs [{', '.join(present) or 'NONE'}] all rejected "
            f"[{', '.join(sorted({str(r['reason']) for r in rejected})) or 'NONE'}]"
        )
    elif "download" in status.lower() or "mmcif" in status.lower():
        category = "missing_or_failed_mmcif"
        summary = f"mmCIF missing/failed with status={status}"
    elif "chain" in status.lower():
        category = "chain_resolution_error"
        summary = f"chain resolution error with status={status}"
    else:
        category = f"other:{status or 'UNKNOWN'}"
        summary = f"failure status={status or 'UNKNOWN'}"
    return {
        "pdb_id": pdb_id,
        "failure_status": status or "UNKNOWN",
        "failure_category": category,
        "ligand_selection_method": detail.get(
            "ligand_selection_method"
        ),
        "source": detail.get("source"),
        "present_nonpoly_ccds": present,
        "rejected_ccd_reasons": rejected,
        "failure_reason_summary": summary,
    }


def compute_unknown_role_dissection(
    rr7_detail: Mapping[str, Any],
    pair_records: Sequence[Mapping[str, Any]],
    p4_removed: set[str],
    p4_survivors: set[str],
    train_hash_to_pdbs: Mapping[str, set[str]],
    eval_hash_to_cohorts_pdbs: Mapping[str, set[tuple[str, str]]],
    failed_registry: Mapping[str, Mapping[str, Any]],
    all_train_pdbs: set[str],
) -> dict[str, Any]:
    """Dissect unknown-chain-role RR7 span pairs against P4 disposition."""
    pdb_to_eval_cohorts: dict[str, set[str]] = collections.defaultdict(set)
    for cohort, pdb in (
        pair
        for pairs in eval_hash_to_cohorts_pdbs.values()
        for pair in pairs
    ):
        pdb_to_eval_cohorts[str(pdb)].add(str(cohort))
    span_rows = rr7_detail["span_597_analysis_detail"]["pair_rows"]
    pair_by_key = {}
    for rec in pair_records:
        key = (rec["query_seq_sha256"], rec["target_seq_sha256"])
        if key in pair_by_key:
            raise RuntimeError(f"duplicate RR7 pair key {key}")
        pair_by_key[key] = rec
    pair_rows_unknown = []
    for row in span_rows:
        qrole = str(row.get("query_role"))
        trole = str(row.get("target_role"))
        if qrole in KNOWN_CHAIN_ROLES and trole in KNOWN_CHAIN_ROLES:
            continue
        pair_rows_unknown.append(row)

    unknown_pairs: list[dict[str, Any]] = []
    pair_train_pdb_union: set[str] = set()
    unknown_side_pdb_union: set[str] = set()
    role_partition: dict[str, int] = collections.Counter()
    for index, row in enumerate(pair_rows_unknown):
        qrole = str(row.get("query_role"))
        trole = str(row.get("target_role"))
        qh = str(row["query_seq_sha256"])
        th = str(row["target_seq_sha256"])
        role_partition[f"{qrole}__{trole}"] += 1
        pair_rec = pair_by_key.get((qh, th))
        if pair_rec is None:
            raise RuntimeError(
                f"unknown-role RR7 pair missing from pair_records: "
                f"{qh[:8]}__{th[:8]}"
            )
        pair_train_pdbs = set(pair_rec.get("train_pdbs") or [])
        if not pair_train_pdbs:
            pair_train_pdbs = set(train_hash_to_pdbs.get(qh, set())) | set(
                train_hash_to_pdbs.get(th, set())
            )
        pair_train_pdb_union |= pair_train_pdbs
        unknown_roles: list[str] = []
        unknown_hashes: list[str] = []
        if qrole not in KNOWN_CHAIN_ROLES:
            unknown_roles.append(qrole)
            unknown_hashes.append(qh)
        if trole not in KNOWN_CHAIN_ROLES:
            unknown_roles.append(trole)
            unknown_hashes.append(th)
        unknown_pdb_ids = sorted(
            {
                pdb
                for h in unknown_hashes
                for pdb in (
                    set(train_hash_to_pdbs.get(h, set()))
                    | {
                        pid
                        for _, pid in eval_hash_to_cohorts_pdbs.get(h, set())
                    }
                )
            }
        )
        unknown_side_pdb_union.update(unknown_pdb_ids)
        unknown_detail_list = [
            _failure_details(pdb, failed_registry)
            for pdb in unknown_pdb_ids
        ]
        # map failure details to cohorts for eval-side unknown PDBs
        for entry in unknown_detail_list:
            pdb = entry["pdb_id"]
            entry["is_train_pdb"] = pdb in all_train_pdbs
            entry["eval_cohort_memberships"] = sorted(
                pdb_to_eval_cohorts.get(pdb, set())
            )
        q_eval = sorted(eval_hash_to_cohorts_pdbs.get(qh, set()))
        t_eval = sorted(eval_hash_to_cohorts_pdbs.get(th, set()))
        unknown_pairs.append(
            {
                "pair_index": index,
                "query_seq_sha256": qh,
                "target_seq_sha256": th,
                "query_role": qrole,
                "target_role": trole,
                "cell": row.get("cell"),
                "fident": row.get("fident"),
                "query_span_coverage": row.get("query_span_coverage"),
                "target_span_coverage": row.get("target_span_coverage"),
                "unknown_roles": unknown_roles,
                "unknown_side": (
                    "both"
                    if len(unknown_hashes) == 2
                    else ("query" if qrole not in KNOWN_CHAIN_ROLES else "target")
                ),
                "query_train_pdbs": sorted(
                    train_hash_to_pdbs.get(qh, set())
                ),
                "target_train_pdbs": sorted(
                    train_hash_to_pdbs.get(th, set())
                ),
                "query_eval_pdb_cohorts": [
                    {"cohort": c, "pdb_id": p} for c, p in q_eval
                ],
                "target_eval_pdb_cohorts": [
                    {"cohort": c, "pdb_id": p} for c, p in t_eval
                ],
                "unknown_side_pdb_details": unknown_detail_list,
                "train_pdbs_in_pair_record": sorted(pair_train_pdbs),
                "train_pdbs_in_p4_removed": sorted(
                    pair_train_pdbs & p4_removed
                ),
                "train_pdbs_surviving_p4": sorted(
                    pair_train_pdbs & p4_survivors
                ),
                "train_pdbs_not_in_p4_removed": sorted(
                    pair_train_pdbs - p4_removed
                ),
                "all_involved_train_pdbs_removed_by_p4": bool(
                    pair_train_pdbs <= p4_removed
                ),
                "no_train_pdb_survives_p4": not bool(
                    pair_train_pdbs & p4_survivors
                ),
            }
        )

    failed_pdbs = sorted(failed_registry)
    failed_detail = [
        _failure_details(pdb, failed_registry) for pdb in failed_pdbs
    ]
    failed_train = [d for d in failed_detail if d["pdb_id"] in all_train_pdbs]
    failed_eval = [d for d in failed_detail if d["pdb_id"] not in all_train_pdbs]
    for entry in failed_eval:
        entry["is_train_pdb"] = False
        entry["eval_cohort_memberships"] = sorted(
            pdb_to_eval_cohorts.get(entry["pdb_id"], set())
        )
    for entry in failed_train:
        entry["is_train_pdb"] = True
        entry["eval_cohort_memberships"] = sorted(
            pdb_to_eval_cohorts.get(entry["pdb_id"], set())
        )
    failed_train_removed = [
        d["pdb_id"] for d in failed_train if d["pdb_id"] in p4_removed
    ]
    failed_train_surviving = [
        d["pdb_id"] for d in failed_train if d["pdb_id"] in p4_survivors
    ]
    unknown_pair_train_removed = sorted(pair_train_pdb_union & p4_removed)
    unknown_pair_train_surviving = sorted(pair_train_pdb_union & p4_survivors)
    status_counts = collections.Counter(
        d["failure_status"] for d in failed_detail
    )
    category_counts = collections.Counter(
        d["failure_category"] for d in failed_detail
    )
    rejected_reason_counts: dict[str, int] = collections.Counter()
    present_ccd_counts: dict[str, int] = collections.Counter()
    for d in failed_detail:
        for r in d["rejected_ccd_reasons"]:
            rejected_reason_counts[str(r.get("reason"))] += 1
        for ccd in d["present_nonpoly_ccds"]:
            present_ccd_counts[ccd] += 1
    unmapped_train_hash_count = 0
    span_train_pdbs = set(
        (rr7_detail.get("needed_pdb_sets") or {}).get("span_train_pdbs") or []
    )
    mapped_train = set()
    for rec in pair_records:
        mapped_train.update(rec.get("train_pdbs") or [])
    unmapped_train_hash_count = len(span_train_pdbs - mapped_train)
    return {
        "rr7_total_span_pairs": len(span_rows),
        "unknown_chain_role_pair_count": len(unknown_pairs),
        "known_role_pair_count": len(span_rows) - len(unknown_pairs),
        "unknown_pair_role_partition": dict(sorted(role_partition.items())),
        "unmapped_train_seq_hash_count": unmapped_train_hash_count,
        "mapped_span_train_pdb_count": len(mapped_train),
        "span_train_pdb_count": len(span_train_pdbs),
        "chain_role_unknown_vs_train_mapping_separated": True,
        "separation_note": (
            f"{len(unknown_pairs)} unknown-chain-role span pairs are a chain-"
            "role observation gap, distinct from training sequence-hash "
            f"mapping completeness ({len(mapped_train)}/"
            f"{len(span_train_pdbs)} span train PDBs mapped, "
            f"{unmapped_train_hash_count} unmapped train hashes)."
        ),
        "failed_or_unclassified_structure_count": len(failed_detail),
        "failed_failure_status_counts": dict(sorted(status_counts.items())),
        "failed_failure_category_counts": dict(sorted(category_counts.items())),
        "failed_rejected_ccd_reason_counts": dict(
            sorted(rejected_reason_counts.items())
        ),
        "failed_present_nonpoly_ccd_counts": dict(
            sorted(present_ccd_counts.items())
        ),
        "missing_or_failed_mmcif_count": sum(
            1
            for d in failed_detail
            if d["failure_category"] == "missing_or_failed_mmcif"
        ),
        "missing_true_ligand_count": sum(
            1
            for d in failed_detail
            if d["failure_category"]
            == "missing_ligand_no_true_ligand_ccd_selected"
        ),
        "chain_resolution_error_count": sum(
            1
            for d in failed_detail
            if d["failure_category"] == "chain_resolution_error"
        ),
        "failed_train_pdb_count": len(failed_train),
        "failed_eval_pdb_count": len(failed_eval),
        "failed_train_pdbs": [d["pdb_id"] for d in failed_train],
        "failed_eval_pdb_details": failed_eval,
        "failed_train_pdbs_removed_by_p4": sorted(failed_train_removed),
        "failed_train_pdbs_surviving_p4": sorted(failed_train_surviving),
        "failed_train_pdb_disposition": {
            "total": len(failed_train),
            "removed_by_p4": len(failed_train_removed),
            "surviving_p4": len(failed_train_surviving),
        },
        "unknown_pair_involved_train_pdb_count": len(pair_train_pdb_union),
        "unknown_pair_involved_train_pdbs": sorted(pair_train_pdb_union),
        "unknown_pair_involved_train_pdbs_removed_by_p4": (
            unknown_pair_train_removed
        ),
        "unknown_pair_involved_train_pdbs_surviving_p4": (
            unknown_pair_train_surviving
        ),
        "unknown_pair_involved_train_pdb_disposition": {
            "total": len(pair_train_pdb_union),
            "removed_by_p4": len(unknown_pair_train_removed),
            "surviving_p4": len(unknown_pair_train_surviving),
            "all_removed_by_p4": bool(
                pair_train_pdb_union <= p4_removed
            ),
            "zero_surviving_p4": not bool(
                pair_train_pdb_union & p4_survivors
            ),
        },
        "unknown_side_pdb_union": sorted(unknown_side_pdb_union),
        "pairs": unknown_pairs,
    }


# ---------------------------------------------------------------------------
# Policy comparison
# ---------------------------------------------------------------------------


def _cluster_stats(
    seq_nodes: Iterable[str],
    full_chain_edges: Iterable[tuple[str, str]],
    core: Any,
) -> dict[str, Any]:
    node_set = {str(n) for n in seq_nodes}
    edge_list = sorted(
        (a, b)
        for a, b in full_chain_edges
        if a in node_set and b in node_set
    )
    comp = core.build_connected_components(sorted(node_set), edge_list)
    sizes = sorted((len(c) for c in comp["components"]), reverse=True)
    return {
        "sequence_count": len(node_set),
        "cluster_count": len(sizes),
        "largest_cluster_size": max(sizes) if sizes else 0,
        "mean_cluster_size": (sum(sizes) / len(sizes)) if sizes else 0.0,
        "singleton_cluster_count": sum(1 for s in sizes if s == 1),
        "edge_count": len(edge_list),
    }


def evaluate_p5_policies(
    *,
    stage15: Any,
    core: Any | None = None,
    all_train_pdbs: set[str],
    p4_removed: set[str],
    p4_survivors: set[str],
    ligand_overlap_train_pdbs: set[str],
    high_domain_train_pdbs: set[str],
    broad_domain_train_pdbs: set[str],
    pdb_hashes: Mapping[str, set[str]],
    ligand_records: Mapping[str, Mapping[str, Any]],
    full_chain_edges: Sequence[tuple[str, str]],
) -> dict[str, Any]:
    if core is None:
        base = stage15._load_base()
        core = base._core
    ligand_set = set(ligand_overlap_train_pdbs)
    high_set = set(high_domain_train_pdbs)
    broad_set = set(broad_domain_train_pdbs)
    for name, s in (
        ("ligand_overlap", ligand_set),
        ("high_domain", high_set),
        ("broad_domain", broad_set),
    ):
        outside = s - p4_survivors
        if outside:
            raise RuntimeError(
                f"{name} contains non-P4-survivor train PDBs: "
                f"{sorted(outside)[:5]}"
            )
    if not high_set <= broad_set:
        raise RuntimeError("high-domain set must be subset of broad-domain set")

    definitions = {
        "P4": {
            "label": "P4_FULL_POLYMER_597",
            "rule": "current span-overlap purge (597 RR7 span pairs)",
            "removed_from_p4": set(),
        },
        "P5a": {
            "label": "P5a_LIGAND_OVERLAP_VS_5_EVAL",
            "rule": (
                "P4 minus train PDBs with ligand exact canonical SMILES OR "
                "exact InChIKey OR Morgan ECFP4 Tanimoto >= 0.85 vs ANY of "
                "the 5 evaluation cohorts"
            ),
            "removed_from_p4": ligand_set,
        },
        "P5b": {
            "label": "P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50",
            "rule": (
                "P5a minus train PDBs with any local domain hit fident >= "
                "0.50 AND alnlen >= 50 vs ANY of the 5 evaluation cohorts"
            ),
            "removed_from_p4": ligand_set | high_set,
        },
        "P5c": {
            "label": "P5c_LIGAND_OR_BROAD_DOMAIN_0_30_50",
            "rule": (
                "P5a minus train PDBs with any local domain hit fident >= "
                "0.30 AND alnlen >= 50 vs ANY of the 5 evaluation cohorts"
            ),
            "removed_from_p4": ligand_set | broad_set,
        },
    }
    policy_survivors: dict[str, set[str]] = {}
    policy_removed: dict[str, set[str]] = {}
    policies_out: dict[str, Any] = {}
    for name, spec in definitions.items():
        removed_from_p4 = set(spec["removed_from_p4"])
        survivors = p4_survivors - removed_from_p4
        removed_from_train = p4_removed | removed_from_p4
        policy_survivors[name] = survivors
        policy_removed[name] = removed_from_train
        surviving_seq_hashes: set[str] = set()
        for pdb in survivors:
            surviving_seq_hashes.update(pdb_hashes.get(pdb, set()))
        clusters = _cluster_stats(
            surviving_seq_hashes, full_chain_edges, core
        )
        recs = [ligand_records[p] for p in sorted(survivors)]
        coverage = ligand_coverage_stats(recs)
        policies_out[name] = {
            "policy": spec["label"],
            "rule": spec["rule"],
            "surviving_complex_count": len(survivors),
            "removed_from_p4_count": len(removed_from_p4),
            "removed_from_p4_pdb_ids_sha256": sha256_ids(removed_from_p4),
            "removed_from_p4_sample_pdb_ids": sorted(removed_from_p4)[:10],
            "removed_from_p4_4269_count": len(removed_from_train),
            "removed_from_4269_pdb_ids_sha256": sha256_ids(
                removed_from_train
            ),
            "retention_percent": round(
                100.0 * len(survivors) / len(all_train_pdbs), 4
            ),
            "unique_sequences": len(surviving_seq_hashes),
            "mmseqs2_clusters": clusters,
            "unique_ligands_canonical_smiles": len(
                {
                    ligand_records[p]["canonical_smiles"]
                    for p in survivors
                    if ligand_records[p].get("canonical_smiles")
                }
            ),
            "unique_ligands_inchikey": len(
                {
                    ligand_records[p]["inchikey"]
                    for p in survivors
                    if ligand_records[p].get("inchikey")
                }
            ),
            "unique_murcko_scaffolds": len(
                {
                    ligand_records[p]["murcko_scaffold"]
                    for p in survivors
                    if ligand_records[p].get("murcko_scaffold")
                }
            ),
            "unique_murcko_scaffolds_including_empty_class": len(
                {
                    ligand_records[p]["murcko_scaffold"]
                    for p in survivors
                    if ligand_records[p].get("murcko_scaffold") is not None
                }
            ),
            "ligand_coverage": coverage,
            "surviving_pdb_ids_sha256": sha256_ids(survivors),
        }

    counts = [len(policy_survivors[k]) for k in ("P4", "P5a", "P5b", "P5c")]
    removed_p4_list = [set(definitions[k]["removed_from_p4"]) for k in ("P4", "P5a", "P5b", "P5c")]
    nested_removed = all(
        removed_p4_list[i] <= removed_p4_list[i + 1] for i in range(3)
    )
    nested_survivors = bool(
        policy_survivors["P5c"] <= policy_survivors["P5b"] <= policy_survivors["P5a"] <= policy_survivors["P4"]
    )
    monotonicity = {
        "policy_order": ["P4", "P5a", "P5b", "P5c"],
        "survivor_counts": {
            k: len(policy_survivors[k]) for k in ("P4", "P5a", "P5b", "P5c")
        },
        "P4_ge_P5a_ge_P5b_ge_P5c": bool(counts[0] >= counts[1] >= counts[2] >= counts[3]),
        "removed_from_p4_sets_nested": bool(nested_removed),
        "survivor_sets_nested": bool(nested_survivors),
        "high_domain_subset_of_broad_domain": bool(high_set <= broad_set),
        "all_monotonicity_checks_pass": bool(
            counts[0] >= counts[1] >= counts[2] >= counts[3]
            and nested_removed
            and nested_survivors
            and high_set <= broad_set
        ),
        "inequalities": [
            f"P4({counts[0]}) >= P5a({counts[1]}) >= P5b({counts[2]}) >= P5c({counts[3]})"
        ],
    }
    if not monotonicity["all_monotonicity_checks_pass"]:
        raise RuntimeError(f"P5 monotonicity failed: {monotonicity}")
    return {
        "policies": policies_out,
        "monotonicity": monotonicity,
        "removed_set_definitions": {
            "P5a_removed_from_p4": sorted(ligand_set),
            "P5b_additional_removed_from_p5a": sorted(high_set),
            "P5c_additional_removed_from_p5a": sorted(broad_set),
        },
    }


def _require_ligand_coverage(coverage: Mapping[str, Any], expected: int, scope: str) -> None:
    """An UNKNOWN descriptor cannot support a measured zero."""
    for field in (
        "complex_count", "status_ok", "canonical_smiles_available",
        "inchikey_available", "fingerprint_available", "murcko_scaffold_available",
        "unknown_count",
    ):
        count = coverage.get(field)
        if type(count) is not int or count != (0 if field == "unknown_count" else expected):
            raise RuntimeError(f"incomplete P5b ligand coverage: {scope}/{field}")


def compute_p5b_residual_leakage_deep_audit(
    *,
    p4_survivors: set[str],
    p5b_survivors: set[str],
    ligand_sets: Mapping[str, Any],
    seq_sets: Mapping[str, Any],
    eval_cohort_pdbs: Mapping[str, set[str]],
    unknown_role_train_pdbs: set[str],
    cohort_order: Sequence[str] = EVAL_COHORT_ORDER,
    total_train_count: int | None = 4269,
) -> dict[str, Any]:
    """Quantify zero and remaining leakage channels on P5b survivors."""
    if (
        not isinstance(cohort_order, Sequence)
        or isinstance(cohort_order, str)
        or not cohort_order
        or any(not isinstance(c, str) or not c.strip() for c in cohort_order)
        or len(set(cohort_order)) != len(cohort_order)
    ):
        raise RuntimeError("P5b requires distinct nonempty cohort names")
    cohorts = set(cohort_order)

    def _check_ids(ids: Any, label: str) -> None:
        if not isinstance(ids, (set, frozenset)) or any(
            not isinstance(p, str) or not p or p != p.strip().lower() for p in ids
        ):
            raise RuntimeError(f"invalid P5b PDB set: {label}")

    _check_ids(p4_survivors, "P4")
    _check_ids(p5b_survivors, "P5b")
    p4, p5b = p4_survivors, p5b_survivors
    if not p4 or not p5b:
        raise RuntimeError("P5b verification requires nonempty P4 and P5b survivors")
    if not p5b <= p4:
        raise RuntimeError(
            "P5b survivors must be a subset of P4 survivors: "
            f"{len(p5b - p4)} non-P4 PDBs"
        )
    _check_ids(unknown_role_train_pdbs, "unknown_role_train_pdbs")
    unknown_role = unknown_role_train_pdbs
    if not isinstance(eval_cohort_pdbs, Mapping) or set(eval_cohort_pdbs) != cohorts:
        raise RuntimeError("P5b evaluation cohort scope mismatch")
    eval_union: set[str] = set()
    for cohort, pdbs in eval_cohort_pdbs.items():
        _check_ids(pdbs, cohort)
        if not pdbs:
            raise RuntimeError(f"empty P5b evaluation cohort: {cohort}")
        eval_union.update(pdbs)

    for kind, channels, metrics in (
        ("ligand", ligand_sets, LIGAND_METRIC_DEFINITIONS),
        ("sequence", seq_sets, SEQ_METRIC_DEFINITIONS),
    ):
        if (
            not isinstance(channels, Mapping)
            or not isinstance(channels.get("per_cohort"), Mapping)
            or set(channels["per_cohort"]) != cohorts
        ):
            raise RuntimeError(f"P5b {kind} cohort scope mismatch")
        by_cohort = channels["per_cohort"]
        for name, scope in [("pooled", channels.get("pooled")), *by_cohort.items()]:
            if not isinstance(scope, Mapping) or set(scope) != set(metrics):
                raise RuntimeError(f"incomplete P5b {kind} channels: {name}")
            for key, ids in scope.items():
                _check_ids(ids, f"{kind}/{name}/{key}")
                if not ids <= p4:
                    raise RuntimeError(f"non-P4 PDB in {kind}/{name}/{key}")
            if kind == "ligand":
                if not scope["ecfp4_ge_0_85"] <= scope["ecfp4_ge_0_70"]:
                    raise RuntimeError(f"inconsistent P5b ECFP4 thresholds: {name}")
            elif not (
                scope["domain_ge_0_30_aln_ge_50"]
                | scope["near_span_ge_0_30_max_cov_ge_0_50"]
            ) <= scope["any_local_ge_0_30"]:
                raise RuntimeError(f"inconsistent P5b local sequence hits: {name}")
        for key in metrics:
            union = set().union(*(scope[key] for scope in by_cohort.values()))
            if channels["pooled"][key] != union:
                raise RuntimeError(f"P5b pooled/cohort union mismatch: {kind}/{key}")

    def _zero_block(
        lig_scope: Mapping[str, Any],
        seq_scope: Mapping[str, Any],
        eval_pdbs: set[str],
    ) -> dict[str, Any]:
        counts = {
            "exact_pdb_overlap": len(
                p5b & eval_pdbs
            ),
            "exact_canonical_smiles": len(
                p5b & lig_scope["exact_canonical_smiles"]
            ),
            "exact_inchikey": len(
                p5b & lig_scope["exact_inchikey"]
            ),
            "ligand_ecfp4_ge_0_85": len(
                p5b & lig_scope["ecfp4_ge_0_85"]
            ),
            "sequence_high_domain_ge_0_50_aln_ge_50": len(
                p5b
                & seq_scope["high_domain_ge_0_50_aln_ge_50"]
            ),
            "unknown_role_train_pdbs": len(p5b & unknown_role),
        }
        failing = {
            key: value for key, value in counts.items() if value != 0
        }
        if failing:
            raise RuntimeError(
                f"P5b zero-leakage channel verification failed: {failing}"
            )
        return {**counts, "all_zero_verified": True}

    def _residual_block(
        lig_scope: Mapping[str, Any],
        seq_scope: Mapping[str, Any],
    ) -> dict[str, int]:
        ecfp4_ge_0_70 = lig_scope["ecfp4_ge_0_70"]
        ecfp4_ge_0_85 = lig_scope["ecfp4_ge_0_85"]
        domain_broad = seq_scope["domain_ge_0_30_aln_ge_50"]
        high_domain = seq_scope["high_domain_ge_0_50_aln_ge_50"]
        if not high_domain <= domain_broad:
            raise RuntimeError(
                "high-domain set must be a subset of broad-domain set"
            )
        return {
            "ligand_ecfp4_in_0_70_0_85": len(
                p5b & (ecfp4_ge_0_70 - ecfp4_ge_0_85)
            ),
            "ligand_exact_nonempty_murcko_scaffold": len(
                p5b & lig_scope["exact_murcko_scaffold"]
            ),
            "sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50": len(
                p5b & (domain_broad - high_domain)
            ),
            "sequence_near_span_ge_0_30_max_cov_ge_0_50": len(
                p5b
                & seq_scope["near_span_ge_0_30_max_cov_ge_0_50"]
            ),
            "sequence_any_local_ge_0_30": len(
                p5b & seq_scope["any_local_ge_0_30"]
            ),
        }

    pooled_zero = _zero_block(
        ligand_sets["pooled"], seq_sets["pooled"], eval_union
    )
    pooled_residual = _residual_block(
        ligand_sets["pooled"], seq_sets["pooled"]
    )
    per_cohort: dict[str, Any] = {}
    residual_any = False
    for cohort in cohort_order:
        per_cohort[cohort] = {
            "zero_leakage_channels": _zero_block(
                ligand_sets["per_cohort"][cohort],
                seq_sets["per_cohort"][cohort],
                eval_cohort_pdbs[cohort],
            ),
            "remaining_residual_channels": _residual_block(
                ligand_sets["per_cohort"][cohort],
                seq_sets["per_cohort"][cohort],
            ),
        }
    for block in [pooled_residual] + [
        entry["remaining_residual_channels"]
        for entry in per_cohort.values()
    ]:
        if any(value > 0 for value in block.values()):
            residual_any = True

    return {
        "P5B_ZERO_LEAKAGE_CERTIFIED": False,
        "policy": "P5b_LIGAND_OR_HIGH_DOMAIN_0_50_50",
        "audit_unit": "distinct P5b-survivor train PDBs",
        "definition": {
            "zero_leakage_channels": dict(
                P5B_DEEP_AUDIT_ZERO_CHANNEL_DEFINITIONS
            ),
            "remaining_residual_channels": dict(
                P5B_DEEP_AUDIT_RESIDUAL_CHANNEL_DEFINITIONS
            ),
        },
        "total_train_complex_count": total_train_count,
        "p4_survivor_count": len(p4),
        "p5b_survivor_count": len(p5b),
        "p5b_removed_from_p4_count": len(p4 - p5b),
        "p5b_survival_percent_of_total_train": (
            round(100.0 * len(p5b) / total_train_count, 4)
            if total_train_count
            else None
        ),
        "p5b_survivor_pdb_ids_sha256": sha256_ids(p5b),
        "eval_cohorts": list(cohort_order),
        "eval_union_pdb_count": len(eval_union),
        "zero_leakage_channels_verified_all_scopes": True,
        "residual_channels_present_on_p5b_survivors": bool(
            residual_any
        ),
        "pooled": {
            "zero_leakage_channels": pooled_zero,
            "remaining_residual_channels": pooled_residual,
        },
        "per_cohort": per_cohort,
        "certification_blockers": [
            (
                "Moderate ligand similarity (ECFP4 Tanimoto in [0.70, 0.85)) "
                "remains on P5b survivors."
            ),
            (
                "Exact non-empty Bemis-Murcko scaffold matches remain on "
                "P5b survivors."
            ),
            (
                "Broad local domain homology (fident in [0.30, 0.50) AND "
                "alnlen >= 50) remains on P5b survivors."
            ),
            (
                "Near-span (fident >= 0.30 AND max(qcov, tcov) >= 0.50) and "
                "any-local (fident >= 0.30) sequence hits remain on P5b "
                "survivors."
            ),
            (
                "Sealed-R5 Lock-1 has not been built/frozen and the "
                "bidirectional Lock-1 <-> training-corpus cross-leakage "
                "audit has not been run."
            ),
        ],
        "priority_clean_training_candidate_status": (
            "P5b is the priority clean training candidate ONLY after "
            "Sealed-R5 Lock-1 is built, frozen, and passes the bidirectional "
            "Lock-1 <-> training-corpus cross-leakage audit (Protocol v2 "
            "§8.1 step 3); STAGE2_TRAINING_AUTHORIZED remains False."
        ),
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
    }


# ---------------------------------------------------------------------------
# Main audit orchestration
# ---------------------------------------------------------------------------


def build_audit_evidence(*, force_search: bool = False) -> dict[str, Any]:
    guard = verify_non_sealing_guard()
    if guard["torch"]["torch_imported"]:
        raise RuntimeError(
            "Torch must not be imported in the Zero-Torch runtime: "
            f"{guard['torch']['trade_modules_loaded']}"
        )
    inputs = collect_frozen_input_provenance()
    baseline = load_p4_baseline()
    stage15 = baseline["stage15"]
    data = baseline["data"]
    all_train = baseline["all_train"]
    p4_removed = baseline["p4_removed"]
    p4_survivors = baseline["p4_survivors"]
    evals = load_eval_cohorts(baseline)
    eval_cohorts = evals["cohorts"]

    # ---- 1. P4 baseline verification and exact PDB overlap -----------------
    part_a = read_json(PART_A_ANALYSIS_PATH)
    part_a_p4 = part_a["policy_metrics"]["P4_FULL_POLYMER_597"]
    eval_union = set().union(*(info["pdbs"] for info in eval_cohorts.values()))
    if len(eval_union) != 605:
        raise RuntimeError(f"5-cohort eval union changed: {len(eval_union)}")
    per_cohort_overlap = {
        cohort: len(p4_survivors & info["pdbs"])
        for cohort, info in eval_cohorts.items()
    }
    full_train_per_cohort_overlap = {
        cohort: len(all_train & info["pdbs"])
        for cohort, info in eval_cohorts.items()
    }
    if any(per_cohort_overlap.values()) or any(
        full_train_per_cohort_overlap.values()
    ):
        raise RuntimeError(
            "exact PDB overlap between training corpus and evaluation cohort "
            "is nonzero"
        )
    p4_sha_removed = sha256_ids(p4_removed)
    p4_sha_surviving = sha256_ids(p4_survivors)
    protected_refs = read_json(PROTECTED_REFS_PATH)
    p4_baseline = {
        "total_train_complexes": len(all_train),
        "p4_rule": "P4_FULL_POLYMER_597 (union of train PDBs in all 597 RR7 span pairs)",
        "p4_removed_count": len(p4_removed),
        "p4_removed_percent": round(
            100.0 * len(p4_removed) / len(all_train), 4
        ),
        "p4_surviving_count": len(p4_survivors),
        "p4_survival_percent": round(
            100.0 * len(p4_survivors) / len(all_train), 4
        ),
        "p4_survival_percent_2dp": f"{100.0 * len(p4_survivors) / len(all_train):.2f}",
        "p4_removed_pdb_ids_sha256": p4_sha_removed,
        "p4_surviving_pdb_ids_sha256": p4_sha_surviving,
        "stage1_5_report_crosscheck": {
            "path": str(PART_A_ANALYSIS_PATH),
            "reported_removed": part_a_p4.get("removed_complex_count"),
            "reported_surviving": part_a_p4.get(
                "surviving_complex_count"
            ),
            "reported_percent_retained": part_a_p4.get(
                "percent_retained"
            ),
            "reported_unique_sequences": part_a_p4.get(
                "surviving_binding_chain_sequence_hashes"
            ),
            "reported_mmseqs_clusters": (
                part_a_p4.get("mmseqs2_span_cluster_stats") or {}
            ).get("cluster_count"),
            "reported_unique_inchikey": part_a_p4.get(
                "unique_ligands_inchikey"
            ),
            "reported_unique_murcko_scaffolds": part_a_p4.get(
                "unique_murcko_scaffolds"
            ),
            "matches_recomputed_counts": bool(
                part_a_p4.get("removed_complex_count") == len(p4_removed)
                and part_a_p4.get("surviving_complex_count")
                == len(p4_survivors)
                and part_a_p4.get("percent_retained")
                == round(100.0 * len(p4_survivors) / len(all_train), 4)
            ),
        },
        "eval_cohorts_audited": list(EVAL_COHORT_ORDER),
        "eval_cohort_pdb_counts": {
            cohort: len(info["pdbs"])
            for cohort, info in eval_cohorts.items()
        },
        "eval_union_pdb_count": len(eval_union),
        "exact_pdb_overlap_p4_survivors_vs_eval_pooled": len(
            p4_survivors & eval_union
        ),
        "exact_pdb_overlap_p4_survivors_per_eval_cohort": per_cohort_overlap,
        "exact_pdb_overlap_all_4269_train_vs_eval_pooled": len(
            all_train & eval_union
        ),
        "exact_pdb_overlap_all_4269_train_per_eval_cohort": (
            full_train_per_cohort_overlap
        ),
        "exact_pdb_overlap_zero_verified": bool(
            not (p4_survivors & eval_union)
            and len(p4_survivors) == 3744
            and len(p4_removed) == 525
        ),
        "protected_reference_summary": {
            "path": str(PROTECTED_REFS_PATH),
            "counts": protected_refs.get("counts"),
        },
        "canonical_cases_cohort_case_counts": evals["extra_inputs"][
            "canonical_cases_cohort_case_counts"
        ],
    }

    # ---- 2. Unknown-chain-role RR7 pair dissection -------------------------
    rr7_detail = read_json(RR7_DETAIL_PATH)
    failed_registry = {}
    for entry in (
        rr7_detail.get("failed_or_unclassified_pdbs")
        or (rr7_detail.get("unknowns") or {}).get(
            "failed_or_unclassified_pdbs"
        )
        or []
    ):
        failed_registry[str(entry["pdb_id"]).lower()] = entry
    # Build hash -> cohorts/pdb mapping for all prior eval cohorts (needed to
    # resolve RR7 target hashes such as CASF-2016 that are outside the 5-cohort
    # ligand/sequence audit while remaining part of the RR7 span-pair universe).
    eval_hash_to_cohorts_pdbs: dict[str, set[tuple[str, str]]] = (
        collections.defaultdict(set)
    )
    prior_cohorts = evals["prior_cohorts"]
    prior_metadata = evals["prior_metadata"]
    rr7_eval_cohort_cache_names = (
        "CASF-2016-285",
        "CASF-85",
        "PoseBusters-120",
        "PB-Unseen-100",
        "Sealed-R3-180",
        "Sealed-R4-Drug-120",
        "LIT-PCBA-10",
    )
    for cache_name in rr7_eval_cohort_cache_names:
        for pdb_lower in prior_cohorts["cohorts"][cache_name][
            "pdb_ids_lower"
        ]:
            pdb_upper = str(pdb_lower).upper()
            entry = prior_metadata.get(pdb_upper) or {}
            for seq in entry.get("sequences") or []:
                seq = str(seq).strip().upper()
                if not seq:
                    continue
                h = hashlib.sha256(seq.encode()).hexdigest()
                eval_hash_to_cohorts_pdbs[h].add((cache_name, str(pdb_lower)))
    unknown_dissection = compute_unknown_role_dissection(
        rr7_detail=rr7_detail,
        pair_records=data["pair_records"],
        p4_removed=p4_removed,
        p4_survivors=p4_survivors,
        train_hash_to_pdbs=data["hash_train_pdbs"],
        eval_hash_to_cohorts_pdbs=eval_hash_to_cohorts_pdbs,
        failed_registry=failed_registry,
        all_train_pdbs=all_train,
    )
    if unknown_dissection["unknown_chain_role_pair_count"] != 15:
        raise RuntimeError(
            "RR7 unknown-chain-role pair count changed: "
            f"{unknown_dissection['unknown_chain_role_pair_count']}"
        )
    if unknown_dissection["unmapped_train_seq_hash_count"] != 0:
        raise RuntimeError("unmapped train seq hash count changed")
    if (
        unknown_dissection["unknown_pair_involved_train_pdb_disposition"][
            "surviving_p4"
        ]
        != 0
    ):
        raise RuntimeError(
            "unknown-chain-role train PDB survived P4 unexpectedly"
        )

    # ---- 3. Residual ligand / scaffold overlap audit -----------------------
    train_ligands = {
        pdb: canonical_ligand_record(data["cases"][pdb]["smiles"])
        for pdb in sorted(p4_survivors)
    }
    # cross-check descriptors against Stage 1.5 ligand_info for survivors
    ligand_crosscheck_mismatches = 0
    for pdb, rec in train_ligands.items():
        old = data["ligand_info"].get(pdb) or {}
        if rec.get("canonical_smiles") != old.get("canonical_smiles"):
            ligand_crosscheck_mismatches += 1
        if rec.get("inchikey") != old.get("inchikey"):
            ligand_crosscheck_mismatches += 1
        if rec.get("murcko_scaffold") != old.get("murcko_scaffold"):
            ligand_crosscheck_mismatches += 1
    eval_ligands: dict[str, dict[str, dict[str, Any]]] = {}
    for cohort, info in eval_cohorts.items():
        eval_ligands[cohort] = {
            pdb: canonical_ligand_record(
                info["ligand_smiles_by_pdb"].get(pdb)
            )
            for pdb in sorted(info["pdbs"])
        }
    ligand_summary, ligand_sets = compute_ligand_overlap_sets(
        train_ligands, eval_ligands, EVAL_COHORT_ORDER
    )
    ligand_summary["train_ligand_crosscheck_vs_stage1_5_mismatches"] = (
        ligand_crosscheck_mismatches
    )
    ligand_summary["train_ligand_unknown_pdb_ids"] = sorted(
        pdb
        for pdb, rec in train_ligands.items()
        if rec.get("status") != "OK"
    )
    ligand_summary["eval_ligand_unknown_pdb_ids_by_cohort"] = {
        cohort: sorted(
            pdb
            for pdb, rec in eval_ligands[cohort].items()
            if rec.get("status") != "OK"
        )
        for cohort in EVAL_COHORT_ORDER
    }
    if ligand_crosscheck_mismatches:
        raise RuntimeError(
            f"ligand descriptor cross-check mismatches: "
            f"{ligand_crosscheck_mismatches}"
        )

    _require_ligand_coverage(
        ligand_summary["train_ligand_coverage"], len(p4_survivors), "P4"
    )
    for cohort in EVAL_COHORT_ORDER:
        _require_ligand_coverage(
            ligand_summary["eval_ligand_coverage_by_cohort"][cohort],
            len(eval_cohorts[cohort]["pdbs"]),
            cohort,
        )

    # ---- 4. Residual local sequence similarity audit -----------------------
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    SEARCH_DIR.mkdir(parents=True, exist_ok=True)
    train_seq_to_pdbs: dict[str, set[str]] = collections.defaultdict(set)
    seq_text_by_id: dict[str, str] = {}
    for pdb in sorted(p4_survivors):
        for h in sorted(data["pdb_hashes"].get(pdb, set())):
            seq_text = data["seq_by_hash"].get(h)
            if not seq_text:
                raise RuntimeError(
                    f"missing sequence text for train hash {h} ({pdb})"
                )
            seq_id = f"tr_{h}"
            train_seq_to_pdbs[seq_id].add(pdb)
            seq_text_by_id[seq_id] = str(seq_text).strip().upper()
    eval_seq_to_cohorts: dict[str, set[str]] = collections.defaultdict(set)
    eval_seq_to_pdbs: dict[str, set[str]] = collections.defaultdict(set)
    eval_seq_to_cohort_pdbs: dict[str, dict[str, set[str]]] = (
        collections.defaultdict(lambda: collections.defaultdict(set))
    )
    for cohort in EVAL_COHORT_ORDER:
        info = eval_cohorts[cohort]
        if info["missing_sequence_pdbs"]:
            raise RuntimeError(
                f"eval cohort {cohort} missing sequences for "
                f"{info['missing_sequence_pdbs'][:5]}"
            )
        for pdb in sorted(info["pdbs"]):
            for seq in info["sequences_by_pdb"][pdb]:
                seq_upper = str(seq).strip().upper()
                h = hashlib.sha256(seq_upper.encode()).hexdigest()
                seq_id = f"ev_{h}"
                eval_seq_to_cohorts[seq_id].add(cohort)
                eval_seq_to_pdbs[seq_id].add(pdb)
                eval_seq_to_cohort_pdbs[seq_id][cohort].add(pdb)
                if seq_id in seq_text_by_id and seq_text_by_id[seq_id] != seq_upper:
                    raise RuntimeError(f"sequence text mismatch for {seq_id}")
                seq_text_by_id[seq_id] = seq_upper
    if set().union(*train_seq_to_pdbs.values()) != p4_survivors:
        raise RuntimeError("incomplete P5b train sequence coverage")
    if set().union(*eval_seq_to_pdbs.values()) != eval_union:
        raise RuntimeError("incomplete P5b evaluation sequence coverage")
    query_fasta = SEARCH_DIR / "p4_survivors_2615_query.fasta"
    target_fasta = SEARCH_DIR / "eval_5cohorts_target.fasta"
    query_sha = write_fasta(
        query_fasta,
        [(sid, seq_text_by_id[sid]) for sid in sorted(train_seq_to_pdbs)],
    )
    target_sha = write_fasta(
        target_fasta,
        [(sid, seq_text_by_id[sid]) for sid in sorted(eval_seq_to_cohorts)],
    )
    query_info = inspect_fasta(query_fasta)
    target_info = inspect_fasta(target_fasta)
    if query_info["records"] != len(train_seq_to_pdbs) or target_info[
        "records"
    ] != len(eval_seq_to_cohorts):
        raise RuntimeError("FASTA record count mismatch")
    search_meta = ensure_provenance_bound_search(
        query_fasta,
        target_fasta,
        WORK_DIR / "p4_vs_eval5_easysearch.tsv",
        WORK_DIR / "p4_vs_eval5_easysearch.meta.json",
        WORK_DIR / "p4_vs_eval5_easysearch_tmp",
        LOCAL_SEARCH_PARAMS,
        force=force_search,
    )
    if type(search_meta.get("returncode")) is not int or search_meta["returncode"] != 0:
        raise RuntimeError("P5b sequence search did not complete successfully")
    hits = parse_easysearch_output(search_meta["output_path"])
    if len(hits) != search_meta["rows"]:
        raise RuntimeError(
            f"parsed hit rows {len(hits)} != raw rows {search_meta['rows']}"
        )
    seq_summary, seq_sets = compute_sequence_similarity_summary(
        hits,
        train_seq_to_pdbs,
        eval_seq_to_cohorts,
        eval_seq_to_pdbs,
        EVAL_COHORT_ORDER,
        eval_seq_to_cohort_pdbs=eval_seq_to_cohort_pdbs,
    )
    for cohort in EVAL_COHORT_ORDER:
        cohort_size = len(eval_cohorts[cohort]["pdbs"])
        for metric, mstats in seq_summary["per_cohort"][cohort].items():
            if mstats["eval_pdbs_hit"] > cohort_size:
                raise RuntimeError(
                    f"per-cohort eval_pdbs_hit {mstats['eval_pdbs_hit']} "
                    f"exceeds cohort size {cohort_size} for {cohort}/{metric}"
                )
    seq_summary["mmseqs_search_provenance"] = {
        "schema": search_meta["schema"],
        "provenance": search_meta["provenance"],
        "command": search_meta["command"],
        "returncode": search_meta["returncode"],
        "rows_raw": search_meta["rows"],
        "rows_parsed": len(hits),
        "elapsed_sec": search_meta["elapsed_sec"],
        "output_path": search_meta["output_path"],
        "output_sha256": search_meta["output_sha256"],
        "cache_hit": search_meta.get("cache_hit"),
        "cache_reason": search_meta.get("cache_reason"),
    }
    seq_summary["query_fasta_info"] = query_info
    seq_summary["target_fasta_info"] = target_info
    if query_sha != query_info["sha256"] or target_sha != target_info[
        "sha256"
    ]:
        raise RuntimeError("FASTA sha mismatch after write")
    seq_summary["train_sequence_universe"] = {
        "p4_survivor_count": len(p4_survivors),
        "unique_sequences": len(train_seq_to_pdbs),
        "multichain_pdb_count": sum(
            1
            for pdb in p4_survivors
            if len(data["pdb_hashes"].get(pdb, set())) > 1
        ),
    }
    seq_summary["eval_sequence_universe"] = {
        cohort: {
            "pdbs": len(eval_cohorts[cohort]["pdbs"]),
            "unique_sequences": len(
                {
                    hashlib.sha256(str(s).upper().encode()).hexdigest()
                    for pdb in eval_cohorts[cohort]["pdbs"]
                    for s in eval_cohorts[cohort]["sequences_by_pdb"][pdb]
                }
            ),
        }
        for cohort in EVAL_COHORT_ORDER
    }

    # ---- 5. P4 self-clustering of surviving sequences ----------------------
    self_fasta = SEARCH_DIR / "p4_survivors_self.fasta"
    write_fasta(
        self_fasta,
        [(sid, seq_text_by_id[sid]) for sid in sorted(train_seq_to_pdbs)],
    )
    self_meta = ensure_provenance_bound_search(
        self_fasta,
        self_fasta,
        WORK_DIR / "p4_survivors_self_easysearch.tsv",
        WORK_DIR / "p4_survivors_self_easysearch.meta.json",
        WORK_DIR / "p4_survivors_self_easysearch_tmp",
        SELF_SEARCH_PARAMS,
        force=force_search,
    )
    self_hits = parse_easysearch_output(self_meta["output_path"])
    core = stage15._load_base()._core
    full_chain_edges: set[tuple[str, str]] = set()
    qualifying_self_rows = 0
    for hit in self_hits:
        if core.is_full_chain_hit(hit):
            qualifying_self_rows += 1
            a, b = str(hit["query"]), str(hit["target"])
            if a.startswith("tr_"):
                a = a[3:]
            if b.startswith("tr_"):
                b = b[3:]
            if a != b:
                full_chain_edges.add((a, b) if a < b else (b, a))
    self_cluster_summary = {
        "mmseqs_search_provenance": {
            "schema": self_meta["schema"],
            "provenance": self_meta["provenance"],
            "command": self_meta["command"],
            "rows_raw": self_meta["rows"],
            "rows_parsed": len(self_hits),
            "elapsed_sec": self_meta["elapsed_sec"],
            "output_path": self_meta["output_path"],
            "output_sha256": self_meta["output_sha256"],
            "cache_hit": self_meta.get("cache_hit"),
            "cache_reason": self_meta.get("cache_reason"),
            "qualifying_full_chain_rows": qualifying_self_rows,
            "unique_full_chain_edges": len(full_chain_edges),
        }
    }

    # ---- 6. P4 vs P5a/b/c policy comparison --------------------------------
    ligand_overlap_p5a = set(
        ligand_sets["pooled"]["exact_canonical_smiles"]
        | ligand_sets["pooled"]["exact_inchikey"]
        | ligand_sets["pooled"]["ecfp4_ge_0_85"]
    )
    high_domain_hits = set(
        seq_sets["pooled"]["high_domain_ge_0_50_aln_ge_50"]
    )
    broad_domain_hits = set(
        seq_sets["pooled"]["domain_ge_0_30_aln_ge_50"]
    )
    policies = evaluate_p5_policies(
        stage15=stage15,
        all_train_pdbs=all_train,
        p4_removed=p4_removed,
        p4_survivors=p4_survivors,
        ligand_overlap_train_pdbs=ligand_overlap_p5a,
        high_domain_train_pdbs=high_domain_hits,
        broad_domain_train_pdbs=broad_domain_hits,
        pdb_hashes=data["pdb_hashes"],
        ligand_records=train_ligands,
        full_chain_edges=sorted(full_chain_edges),
    )
    p5b_survivors = p4_survivors - (
        ligand_overlap_p5a | high_domain_hits
    )
    if len(p5b_survivors) != 3413:
        raise RuntimeError(
            f"P5b survivor count changed: {len(p5b_survivors)}"
        )
    p5b_policy = policies["policies"]["P5b"]
    if p5b_policy["surviving_complex_count"] != len(p5b_survivors):
        raise RuntimeError(
            "P5b deep-audit survivor count disagrees with P5b policy: "
            f"{len(p5b_survivors)} != "
            f"{p5b_policy['surviving_complex_count']}"
        )
    p5b_deep_audit = compute_p5b_residual_leakage_deep_audit(
        p4_survivors=p4_survivors,
        p5b_survivors=p5b_survivors,
        ligand_sets={
            "pooled": ligand_sets["pooled"],
            "per_cohort": ligand_sets["per_cohort"],
        },
        seq_sets={
            "pooled": seq_sets["pooled"],
            "per_cohort": seq_sets["per_cohort"],
        },
        eval_cohort_pdbs={
            cohort: eval_cohorts[cohort]["pdbs"]
            for cohort in EVAL_COHORT_ORDER
        },
        unknown_role_train_pdbs=set(
            unknown_dissection["unknown_pair_involved_train_pdbs"]
        ),
        cohort_order=EVAL_COHORT_ORDER,
        total_train_count=len(all_train),
    )
    if (
        p5b_deep_audit["p5b_survivor_pdb_ids_sha256"]
        != p5b_policy["surviving_pdb_ids_sha256"]
    ):
        raise RuntimeError(
            "P5b deep-audit survivor PDB-ID sha256 disagrees with policy"
        )
    p5b_deep_audit["policy_context"] = {
        "policy": p5b_policy["policy"],
        "rule": p5b_policy["rule"],
        "surviving_complex_count": p5b_policy[
            "surviving_complex_count"
        ],
        "removed_from_p4_count": p5b_policy["removed_from_p4_count"],
        "retention_percent": p5b_policy["retention_percent"],
        "unique_sequences": p5b_policy["unique_sequences"],
        "mmseqs2_cluster_count": p5b_policy["mmseqs2_clusters"][
            "cluster_count"
        ],
        "unique_ligands_canonical_smiles": p5b_policy[
            "unique_ligands_canonical_smiles"
        ],
        "unique_ligands_inchikey": p5b_policy["unique_ligands_inchikey"],
        "unique_murcko_scaffolds": p5b_policy[
            "unique_murcko_scaffolds"
        ],
        "surviving_pdb_ids_sha256": p5b_policy[
            "surviving_pdb_ids_sha256"
        ],
    }
    policies["p4_self_cluster_reproduction"] = {
        "mmseqs_span_cluster_count": _cluster_stats(
            {
                hashlib.sha256(
                    seq_text_by_id[sid].encode()
                ).hexdigest()
                for sid in train_seq_to_pdbs
            },
            full_chain_edges,
            core,
        )["cluster_count"],
        "stage1_5_reported_cluster_count": (
            part_a_p4.get("mmseqs2_span_cluster_stats") or {}
        ).get("cluster_count"),
        **self_cluster_summary,
    }
    p4_policy = policies["policies"]["P4"]
    p4_reproduction = {
        "unique_sequences_matches_stage1_5": (
            p4_policy["unique_sequences"]
            == part_a_p4.get("surviving_binding_chain_sequence_hashes")
        ),
        "mmseqs_clusters_matches_stage1_5": (
            p4_policy["mmseqs2_clusters"]["cluster_count"]
            == (part_a_p4.get("mmseqs2_span_cluster_stats") or {}).get(
                "cluster_count"
            )
        ),
        "unique_inchikey_matches_stage1_5": (
            p4_policy["unique_ligands_inchikey"]
            == part_a_p4.get("unique_ligands_inchikey")
        ),
        "unique_murcko_scaffolds_matches_stage1_5": (
            p4_policy["unique_murcko_scaffolds"]
            == part_a_p4.get("unique_murcko_scaffolds")
        ),
    }
    if not all(p4_reproduction.values()):
        raise RuntimeError(
            f"P4 reproduction mismatch vs Stage 1.5: {p4_reproduction}"
        )
    policies["p4_reproduction_checks"] = p4_reproduction

    # ---- 7. Verdict --------------------------------------------------------
    residual_ligand_pdbs = set().union(*ligand_sets["pooled"].values())
    residual_local_pdbs = set(seq_sets["pooled"]["any_local_ge_0_30"])
    residual_broad_domain_pdbs = set(
        seq_sets["pooled"]["domain_ge_0_30_aln_ge_50"]
    )
    residual_high_domain_pdbs = set(
        seq_sets["pooled"]["high_domain_ge_0_50_aln_ge_50"]
    )
    residual_near_span_pdbs = set(
        seq_sets["pooled"]["near_span_ge_0_30_max_cov_ge_0_50"]
    )
    p4_zero_leakage_certified = not (
        residual_ligand_pdbs or residual_local_pdbs
    )
    p4_residual_channels = {
        "ligand_exact_canonical_smiles_train_pdbs": len(
            ligand_sets["pooled"]["exact_canonical_smiles"]
        ),
        "ligand_exact_inchikey_train_pdbs": len(
            ligand_sets["pooled"]["exact_inchikey"]
        ),
        "ligand_ecfp4_ge_0_85_train_pdbs": len(
            ligand_sets["pooled"]["ecfp4_ge_0_85"]
        ),
        "ligand_ecfp4_ge_0_70_train_pdbs": len(
            ligand_sets["pooled"]["ecfp4_ge_0_70"]
        ),
        "ligand_exact_murcko_scaffold_train_pdbs": len(
            ligand_sets["pooled"]["exact_murcko_scaffold"]
        ),
        "ligand_any_audited_channel_union_train_pdbs": len(
            residual_ligand_pdbs
        ),
        "sequence_any_local_hit_ge_0_30_train_pdbs": len(
            residual_local_pdbs
        ),
        "sequence_domain_ge_0_30_aln_ge_50_train_pdbs": len(
            residual_broad_domain_pdbs
        ),
        "sequence_high_domain_ge_0_50_aln_ge_50_train_pdbs": len(
            residual_high_domain_pdbs
        ),
        "sequence_near_span_ge_0_30_max_cov_ge_0_50_train_pdbs": len(
            residual_near_span_pdbs
        ),
    }
    verdict = {
        "P4_ZERO_LEAKAGE_CERTIFIED": bool(p4_zero_leakage_certified),
        "P5B_ZERO_LEAKAGE_CERTIFIED": bool(
            p5b_deep_audit["P5B_ZERO_LEAKAGE_CERTIFIED"]
        ),
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "residual_channel_counts_on_p4_survivors": p4_residual_channels,
        "p4_zero_leakage_certified_explanation": (
            "False: P4 removes only the 525 train complexes participating in "
            "597 RR7 span-overlap pairs; non-span residual ligand overlap and "
            "local protein homology remain on the 3,744 P4 survivors."
            if not p4_zero_leakage_certified
            else "True: no residual ligand/local sequence overlap detected"
        ),
        "p5b_zero_leakage_certified_explanation": (
            "False: P5b removes ligand exact canonical SMILES/InChIKey/"
            "ECFP4>=0.85 and high-identity domain (fident>=0.50, "
            "alnlen>=50) overlap versus the 5 evaluation cohorts, leaving "
            f"{p5b_deep_audit['p5b_survivor_count']:,} survivors on which "
            "moderate ligand similarity ECFP4 [0.70, 0.85), exact "
            "non-empty Bemis-Murcko scaffold matches, broad local domain "
            "homology fident [0.30, 0.50) with alnlen>=50, near-span and "
            "any-local sequence hits remain; the future Sealed-R5 Lock-1 "
            "bidirectional cross-leakage audit also remains outstanding."
        ),
        "p5b_priority_clean_training_candidate": True,
        "p5b_pending_lock1_freeze_and_bidirectional_cross_leakage_audit": (
            True
        ),
        "p5b_survivor_count": p5b_deep_audit["p5b_survivor_count"],
        "p5_strictest_candidate": "P5c",
        "p5_strictest_survivors": policies["policies"]["P5c"][
            "surviving_complex_count"
        ],
        "training_boundary_note": (
            "R4.1 clean pose-ranker training STILL waits until Sealed-R5 "
            "Lock-1 is built, frozen, and cross-checked against the final "
            "training corpus (cross-leakage gate), followed by explicit owner "
            "authorization; STAGE2_TRAINING_AUTHORIZED is and remains False."
        ),
        "r41_training_waiting_on_sealed_r5_lock1_freeze": True,
        "protocol_v2_draft_path": (
            "docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md"
        ),
    }

    evidence = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "generated_at_utc": utc_now(),
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "version": VERSION,
        "label": LABEL,
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "guard": guard,
        "input_provenance": {
            "primary_inputs": inputs,
            "extra_inputs": evals["extra_inputs"],
        },
        "p4_baseline_verification": p4_baseline,
        "unknown_chain_role_pair_dissection": unknown_dissection,
        "residual_ligand_scaffold_overlap_audit": ligand_summary,
        "residual_sequence_similarity_audit": seq_summary,
        "p4_vs_p5_candidate_policy_comparison": policies,
        "p5b_residual_leakage_deep_audit": p5b_deep_audit,
        "verdict": verdict,
        "limitations": [
            (
                "Audit is strictly read-only discovery/evidence work: no "
                "network, mmCIF downloads, docking/scoring, model training or "
                "inference, GPU, or Torch were used."
            ),
            (
                "P4 baseline removes only 597 span-pair train PDBs (525); "
                "non-span local homology, ligand/scaffold similarity, and the "
                "15 unknown-chain-role RR7 pairs (all train PDBs involved are "
                "already in the 525 P4-removed set; 0 survive P4) are "
                "quantified here as residual leakage channels."
            ),
            (
                "Evaluation cohorts audited are the five cohorts with paired "
                "local raw predictions: CASF-85, PoseBusters-120, "
                "PB-Unseen-100, Sealed-R3-180, Sealed-R4-Drug-120 (605 unique "
                "PDBs). CASF-2016-285 and LIT-PCBA-10 are outside this "
                "five-cohort residual audit except where their RR7 span-pair "
                "target hashes clarify an unknown-role pair."
            ),
            (
                "Ligand ECFP4 is RDKit Morgan radius 2, 2048 bits; Murcko "
                "scaffold matching excludes empty acyclic scaffolds (reported "
                "separately). Missing/unparseable ligand SMILES are retained "
                "as UNKNOWN and excluded from positive match numerators."
            ),
            (
                "P5a/P5b/P5c are candidate stricter purge policies evaluated "
                "in silico only; selecting any policy requires owner approval, "
                "Sealed-R5 Lock-1 freeze, and the cross-leakage gate. "
                "STAGE2_TRAINING_AUTHORIZED remains False and locked_v1/ is "
                "absent."
            ),
            (
                "P5b deep audit verifies zero exact PDB/SMILES/InChIKey/"
                "ECFP4>=0.85/high-domain(0.50,50)/unknown-role overlap on "
                "the 3,413 P5b survivors, but moderate ligand similarity "
                "[0.70, 0.85), exact Murcko scaffold matches, broad local "
                "domain homology [0.30, 0.50), and near-span/any-local "
                "sequence hits remain; P5B_ZERO_LEAKAGE_CERTIFIED is False "
                "and P5b is the priority clean training candidate only "
                "after Lock-1 freeze and the bidirectional cross-leakage "
                "audit."
            ),
        ],
    }
    return evidence


def render_markdown(evidence: Mapping[str, Any]) -> str:
    baseline = evidence["p4_baseline_verification"]
    unknown = evidence["unknown_chain_role_pair_dissection"]
    ligand = evidence["residual_ligand_scaffold_overlap_audit"]
    seq = evidence["residual_sequence_similarity_audit"]
    policies = evidence["p4_vs_p5_candidate_policy_comparison"]
    p5b = evidence["p5b_residual_leakage_deep_audit"]
    verdict = evidence["verdict"]
    lines: list[str] = []
    lines.append(
        "# Step 11 Stage 2.0 W3 — P4 Clean Training Corpus Residual-Leakage "
        "Audit & P5 Candidate Purge Comparison"
    )
    lines.append("")
    lines.append(
        f"- **schema:** `{evidence['schema_id']}`; **stage:** "
        f"`{evidence['stage']}`"
    )
    lines.append(
        f"- **base_commit:** `{evidence['base_commit']}`; **branch:** "
        f"`{evidence['branch']}`; **version:** `{evidence['version']}`; "
        f"**label:** `{evidence['label']}`"
    )
    lines.append(
        "- **claim_flags:** all `False` (`claim_safe`, `calibrated`, "
        "`scientifically_validated`, `scientific_validity_green`, "
        "`product_qualified`)"
    )
    lines.append(
        "- **guards:** `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`, "
        "`STAGE2_TRAINING_AUTHORIZED=false`, `locked_v1_exists=false`, "
        "`vault_sealed=false`; 0 network/mmCIF/docking/training/inference/"
        "RMSD/GPU/Torch; `MAX_MMSEQS_THREADS=2`"
    )
    lines.append("")
    lines.append("## 1. P4 Baseline Verification")
    lines.append("")
    lines.append(
        f"- Total train complexes: **{baseline['total_train_complexes']}**"
    )
    lines.append(
        f"- P4 (`{baseline['p4_rule']}`): removed "
        f"**{baseline['p4_removed_count']}** "
        f"({baseline['p4_removed_percent']:.2f}%), survivors "
        f"**{baseline['p4_surviving_count']}** "
        f"({baseline['p4_survival_percent_2dp']}%)"
    )
    lines.append(
        f"- Stage 1.5 reported-vs-recomputed count match: "
        f"**{baseline['stage1_5_report_crosscheck']['matches_recomputed_counts']}**"
    )
    lines.append(
        f"- Exact PDB-ID overlap of **3,744 P4 survivors** with pooled 5 eval "
        f"cohorts ({baseline['eval_union_pdb_count']} PDBs): "
        f"**{baseline['exact_pdb_overlap_p4_survivors_vs_eval_pooled']}**; "
        "per-cohort: "
        + ", ".join(
            f"{cohort} {count}"
            for cohort, count in baseline[
                "exact_pdb_overlap_p4_survivors_per_eval_cohort"
            ].items()
        )
    )
    lines.append("")
    lines.append("## 2. Dissection of the 15 Unknown-Chain-Role RR7 Pairs")
    lines.append("")
    lines.append(
        f"- Unknown-chain-role span pairs: **{unknown['unknown_chain_role_pair_count']}** "
        f"(`{unknown['unknown_pair_role_partition']}`); distinct from "
        f"mapped span train PDBs **{unknown['mapped_span_train_pdb_count']}/"
        f"{unknown['span_train_pdb_count']}** and unmapped train sequence "
        f"hashes **{unknown['unmapped_train_seq_hash_count']}**."
    )
    lines.append(
        f"- Failed/unclassified RR7 structures: "
        f"**{unknown['failed_or_unclassified_structure_count']}** "
        f"({unknown['failed_train_pdb_count']} train, "
        f"{unknown['failed_eval_pdb_count']} eval); failure status counts "
        f"`{unknown['failed_failure_status_counts']}`; categories "
        f"`{unknown['failed_failure_category_counts']}`; missing/failed mmCIF "
        f"`{unknown['missing_or_failed_mmcif_count']}`, chain-resolution "
        f"error `{unknown['chain_resolution_error_count']}`."
    )
    lines.append(
        f"- Unknown-pair-involved train PDBs: "
        f"**{unknown['unknown_pair_involved_train_pdb_count']}** -> "
        f"already P4-removed "
        f"**{unknown['unknown_pair_involved_train_pdb_disposition']['removed_by_p4']}**, "
        f"surviving P4 "
        f"**{unknown['unknown_pair_involved_train_pdb_disposition']['surviving_p4']}** "
        f"(all_removed_by_p4="
        f"`{unknown['unknown_pair_involved_train_pdb_disposition']['all_removed_by_p4']}`, "
        f"zero_surviving_p4="
        f"`{unknown['unknown_pair_involved_train_pdb_disposition']['zero_surviving_p4']}`)."
    )
    lines.append(
        f"- Rejected CCD reason counts across failed structures: "
        f"`{unknown['failed_rejected_ccd_reason_counts']}`; present non-poly "
        f"CCD occurrence counts: `{unknown['failed_present_nonpoly_ccd_counts']}`."
    )
    lines.append("")
    lines.append(
        "| # | query_role -> target_role | fident | unknown-side PDB(s) / failure | train PDBs in pair (P4 removed / surviving) | eval PDBs in pair |"
    )
    lines.append("|---:|---|---:|---|---|---|")
    for pair in unknown["pairs"]:
        unknown_pdbs = "; ".join(
            f"{d['pdb_id']} [{d['failure_status']}]"
            for d in pair["unknown_side_pdb_details"]
        )
        eval_pdbs = "; ".join(
            f"{x['pdb_id']} ({x['cohort']})"
            for x in (
                pair["query_eval_pdb_cohorts"]
                + pair["target_eval_pdb_cohorts"]
            )
        ) or "—"
        lines.append(
            f"| {pair['pair_index']} | `{pair['query_role']}` -> "
            f"`{pair['target_role']}` | {float(pair['fident']):.3f} | "
            f"{unknown_pdbs} | "
            f"{', '.join(pair['train_pdbs_in_pair_record'])} "
            f"({len(pair['train_pdbs_in_p4_removed'])}/"
            f"{len(pair['train_pdbs_surviving_p4'])}) | {eval_pdbs} |"
        )
    lines.append("")
    seen_unknown_pdbs: set[str] = set()
    lines.append(
        "### Unknown-side failed-structure reasons (unique PDBs in the 15 pairs)"
    )
    lines.append("")
    lines.append(
        "| PDB | train/eval | eval cohorts | failure status | present non-poly CCDs | rejected CCD reasons |"
    )
    lines.append("|---|---|---|---|---|---|")
    for pair in unknown["pairs"]:
        for detail in pair["unknown_side_pdb_details"]:
            pdb = str(detail["pdb_id"])
            if pdb in seen_unknown_pdbs:
                continue
            seen_unknown_pdbs.add(pdb)
            present = (
                ", ".join(detail.get("present_nonpoly_ccds") or []) or "—"
            )
            rejected = (
                "; ".join(
                    f"{r.get('ccd')}:{r.get('reason')}"
                    for r in detail.get("rejected_ccd_reasons") or []
                )
                or "—"
            )
            side = "train" if detail.get("is_train_pdb") else "eval"
            cohorts = (
                ", ".join(detail.get("eval_cohort_memberships") or [])
                or "—"
            )
            lines.append(
                f"| {pdb} | {side} | {cohorts} | "
                f"`{detail.get('failure_status')}` | {present} | "
                f"{rejected} |"
            )
    lines.append("")
    lines.append("## 3. Residual Non-Span Local Sequence Similarity (P4 survivors vs 5 eval cohorts)")
    lines.append("")
    prov = seq["mmseqs_search_provenance"]
    lines.append(
        f"- MMseqs2 `{prov['provenance']['mmseqs_release']}` easy-search "
        f"(schema `{prov['schema']}`): query "
        f"{seq['query_sequence_count']} unique sequences of 3,744 P4 survivors "
        f"(sha256 `{prov['provenance']['query_fasta_sha256']}`), target "
        f"{seq['target_sequence_count']} unique eval sequences across 5 "
        f"cohorts (sha256 `{prov['provenance']['target_fasta_sha256']}`); "
        f"parsed rows {prov['rows_parsed']}, threads {prov['provenance']['params']['threads']}."
    )
    lines.append("")
    lines.append(
        "| Scope | any local fident>=0.30 (train PDBs) | domain fident>=0.30 & alnlen>=50 | high domain fident>=0.50 & alnlen>=50 | near-span fident>=0.30 & max(cov)>=0.50 |"
    )
    lines.append("|---|---:|---:|---:|---:|")
    pooled_seq = seq["pooled"]

    def _seq_row(label: str, block: Mapping[str, Any]) -> str:
        return (
            f"| {label} | {block['any_local_ge_0_30']['train_pdbs_hit']} | "
            f"{block['domain_ge_0_30_aln_ge_50']['train_pdbs_hit']} | "
            f"{block['high_domain_ge_0_50_aln_ge_50']['train_pdbs_hit']} | "
            f"{block['near_span_ge_0_30_max_cov_ge_0_50']['train_pdbs_hit']} |"
        )

    lines.append(_seq_row("**Pooled 5 cohorts**", pooled_seq))
    for cohort in EVAL_COHORT_ORDER:
        lines.append(_seq_row(cohort, seq["per_cohort"][cohort]))
    lines.append("")
    lines.append("## 4. Residual Ligand & Scaffold Overlap (RDKit Morgan ECFP4 r=2, 2048-bit)")
    lines.append("")
    tr_cov = ligand["train_ligand_coverage"]
    lines.append(
        f"- P4 survivor ligand coverage: status OK "
        f"**{tr_cov['status_ok']}/{tr_cov['complex_count']}**, UNKNOWN "
        f"**{tr_cov['unknown_count']}**, InChIKey available "
        f"**{tr_cov['inchikey_available']}**, non-empty Murcko scaffolds "
        f"**{tr_cov['murcko_nonempty_scaffold_count']}** (empty acyclic "
        f"{tr_cov['murcko_empty_acyclic_scaffold_count']})."
    )
    lines.append(
        "- Eval ligand coverage (UNKNOWN counts by cohort): "
        + ", ".join(
            f"{cohort} {ligand['eval_ligand_coverage_by_cohort'][cohort]['status_ok']}/"
            f"{ligand['eval_ligand_coverage_by_cohort'][cohort]['complex_count']} "
            f"(UNKNOWN {ligand['eval_ligand_coverage_by_cohort'][cohort]['unknown_count']})"
            for cohort in EVAL_COHORT_ORDER
        )
    )
    lines.append("")
    lines.append(
        "| Scope | exact SMILES | exact InChIKey | ECFP4>=0.85 | ECFP4>=0.70 | exact non-empty Murcko scaffold | any audited ligand channel |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|")

    def _lig_row(label: str, block: Mapping[str, Any]) -> str:
        ov = block["train_pdbs_overlapping"]
        return (
            f"| {label} | {ov['exact_canonical_smiles']} | "
            f"{ov['exact_inchikey']} | {ov['ecfp4_ge_0_85']} | "
            f"{ov['ecfp4_ge_0_70']} | {ov['exact_murcko_scaffold']} | "
            f"{block['any_ligand_overlap_train_pdbs']} |"
        )

    lines.append(_lig_row("**Pooled 5 cohorts**", ligand["pooled"]["overlap"]))
    for cohort in EVAL_COHORT_ORDER:
        lines.append(
            _lig_row(cohort, ligand["per_cohort"][cohort]["overlap"])
        )
    lines.append("")
    lines.append(
        f"- Maximum ECFP4 Tanimoto pooled: **{ligand['pooled']['max_ecfp4_tanimoto']}**; "
        + ", ".join(
            f"{cohort} {value}"
            for cohort, value in ligand["pooled"][
                "max_ecfp4_tanimoto_by_cohort"
            ].items()
        )
    )
    lines.append("")
    lines.append("## 5. P4 vs P5 Candidate Purge Policy Comparison")
    lines.append("")
    lines.append(
        "| Policy | Removed from P4 | Survivors | Retention % | Unique seqs | MMseqs2 clusters | Unique ligands (canonical SMILES) | Unique InChIKeys | Unique Murcko scaffolds |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for name in ("P4", "P5a", "P5b", "P5c"):
        pol = policies["policies"][name]
        lines.append(
            f"| `{pol['policy']}` | {pol['removed_from_p4_count']} | "
            f"{pol['surviving_complex_count']} | "
            f"{pol['retention_percent']:.4f} | "
            f"{pol['unique_sequences']} | "
            f"{pol['mmseqs2_clusters']['cluster_count']} | "
            f"{pol['unique_ligands_canonical_smiles']} | "
            f"{pol['unique_ligands_inchikey']} | "
            f"{pol['unique_murcko_scaffolds']} |"
        )
    mono = policies["monotonicity"]
    lines.append("")
    lines.append(
        f"- Monotonicity: `P4 >= P5a >= P5b >= P5c` = "
        f"**{mono['P4_ge_P5a_ge_P5b_ge_P5c']}** "
        f"(`{mono['inequalities'][0]}`); nested removed/survivor sets: "
        f"**{mono['removed_from_p4_sets_nested']}** / "
        f"**{mono['survivor_sets_nested']}**."
    )
    lines.append(
        f"- P4 reproduction vs Stage 1.5: `{policies['p4_reproduction_checks']}`."
    )
    lines.append("")
    lines.append(
        "## 6. P5b Residual-Leakage Deep Audit (3,413 Survivors)"
    )
    lines.append("")
    ctx = p5b["policy_context"]
    lines.append(
        f"- Policy: `{ctx['policy']}` — survivors "
        f"**{ctx['surviving_complex_count']}** (removed from P4 "
        f"**{ctx['removed_from_p4_count']}**; retention "
        f"**{ctx['retention_percent']:.4f}%**); unique sequences "
        f"**{ctx['unique_sequences']}**, MMseqs2 clusters "
        f"**{ctx['mmseqs2_cluster_count']}**, unique canonical SMILES "
        f"**{ctx['unique_ligands_canonical_smiles']}**, unique InChIKeys "
        f"**{ctx['unique_ligands_inchikey']}**, unique Murcko scaffolds "
        f"**{ctx['unique_murcko_scaffolds']}**; survivor PDB-ID sha256 "
        f"`{p5b['p5b_survivor_pdb_ids_sha256']}`."
    )
    lines.append(
        f"- **P5B_ZERO_LEAKAGE_CERTIFIED = "
        f"`{p5b['P5B_ZERO_LEAKAGE_CERTIFIED']}`** — zero channels are "
        "verified 0 on all 3,413 P5b survivors, but residual channels "
        "remain and the Sealed-R5 Lock-1 bidirectional cross-leakage audit "
        "is still pending."
    )
    lines.append("")
    lines.append(
        "### 6.1 Zero-Leakage Channel Verification (must all be 0)"
    )
    lines.append("")
    lines.append(
        "| Scope | exact PDB overlap | exact SMILES | exact InChIKey | ECFP4>=0.85 | high domain fident>=0.50 & alnlen>=50 | unknown-role train PDBs | all zero verified |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---|")

    def _p5b_zero_row(label: str, block: Mapping[str, Any]) -> str:
        return (
            f"| {label} | {block['exact_pdb_overlap']} | "
            f"{block['exact_canonical_smiles']} | "
            f"{block['exact_inchikey']} | "
            f"{block['ligand_ecfp4_ge_0_85']} | "
            f"{block['sequence_high_domain_ge_0_50_aln_ge_50']} | "
            f"{block['unknown_role_train_pdbs']} | "
            f"{block['all_zero_verified']} |"
        )

    lines.append(
        _p5b_zero_row(
            "**Pooled 5 cohorts**",
            p5b["pooled"]["zero_leakage_channels"],
        )
    )
    for cohort in EVAL_COHORT_ORDER:
        lines.append(
            _p5b_zero_row(
                cohort,
                p5b["per_cohort"][cohort]["zero_leakage_channels"],
            )
        )
    lines.append("")
    lines.append(
        "### 6.2 Remaining Residual Leakage Channels on P5b Survivors"
    )
    lines.append("")
    lines.append(
        "| Scope | moderate ligand ECFP4 [0.70, 0.85) | exact non-empty Murcko scaffold | broad local domain fident [0.30, 0.50) & alnlen>=50 | near-span fident>=0.30 & max(cov)>=0.50 | any local fident>=0.30 |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|")

    def _p5b_residual_row(
        label: str, block: Mapping[str, Any]
    ) -> str:
        return (
            f"| {label} | "
            f"{block['ligand_ecfp4_in_0_70_0_85']} | "
            f"{block['ligand_exact_nonempty_murcko_scaffold']} | "
            f"{block['sequence_broad_domain_ge_0_30_lt_0_50_aln_ge_50']} | "
            f"{block['sequence_near_span_ge_0_30_max_cov_ge_0_50']} | "
            f"{block['sequence_any_local_ge_0_30']} |"
        )

    lines.append(
        _p5b_residual_row(
            "**Pooled 5 cohorts**",
            p5b["pooled"]["remaining_residual_channels"],
        )
    )
    for cohort in EVAL_COHORT_ORDER:
        lines.append(
            _p5b_residual_row(
                cohort,
                p5b["per_cohort"][cohort][
                    "remaining_residual_channels"
                ],
            )
        )
    lines.append("")
    lines.append(
        "- Certification blockers: "
        + " ".join(
            f"({i + 1}) {item}"
            for i, item in enumerate(p5b["certification_blockers"])
        )
    )
    lines.append(
        f"- Priority clean training candidate status: "
        f"{p5b['priority_clean_training_candidate_status']}"
    )
    lines.append("")
    lines.append("## 7. Verdict & Training Boundary")
    lines.append("")
    lines.append(
        f"- **P4_ZERO_LEAKAGE_CERTIFIED = "
        f"`{verdict['P4_ZERO_LEAKAGE_CERTIFIED']}`** — "
        f"{verdict['p4_zero_leakage_certified_explanation']}"
    )
    lines.append(
        f"- **P5B_ZERO_LEAKAGE_CERTIFIED = "
        f"`{verdict['P5B_ZERO_LEAKAGE_CERTIFIED']}`** — "
        f"{verdict['p5b_zero_leakage_certified_explanation']}"
    )
    lines.append(
        f"- Residual channel counts on P4 survivors: "
        f"`{verdict['residual_channel_counts_on_p4_survivors']}`"
    )
    lines.append(
        f"- **STAGE2_TRAINING_AUTHORIZED = `{verdict['STAGE2_TRAINING_AUTHORIZED']}`**; "
        f"`G4_STATUS={verdict['G4_STATUS']}`, `G6_STATUS={verdict['G6_STATUS']}`, "
        f"`locked_v1_exists={verdict['locked_v1_exists']}`, "
        f"`vault_sealed={verdict['vault_sealed']}`."
    )
    lines.append(
        f"- **Training boundary:** {verdict['training_boundary_note']}"
    )
    lines.append(
        f"- Protocol v2 preregistration draft: "
        f"`{verdict['protocol_v2_draft_path']}`."
    )
    lines.append("")
    lines.append("## 8. Limitations")
    lines.append("")
    for item in evidence["limitations"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def write_evidence(evidence: Mapping[str, Any]) -> dict[str, Any]:
    json_bytes = write_json_atomic(EVIDENCE_JSON_PATH, evidence)
    if json_bytes >= MAX_EVIDENCE_BYTES:
        raise RuntimeError(
            f"committed JSON exceeds 2 MiB: {json_bytes} bytes"
        )
    markdown = render_markdown(evidence)
    md_path = Path(EVIDENCE_MD_PATH)
    tmp = md_path.with_name(md_path.name + ".tmp")
    tmp.write_text(markdown, encoding="utf-8")
    tmp.replace(md_path)
    return {
        "json_bytes": json_bytes,
        "json_sha256": sha256_file(EVIDENCE_JSON_PATH),
        "markdown_bytes": EVIDENCE_MD_PATH.stat().st_size,
        "markdown_sha256": sha256_file(EVIDENCE_MD_PATH),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 11 Stage 2.0 W3 P4 corpus residual-leakage audit"
    )
    parser.add_argument(
        "--force-search",
        action="store_true",
        help="Force provenance-bound MMseqs2 reruns (default reuses valid cache)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    evidence = build_audit_evidence(force_search=args.force_search)
    artifacts = write_evidence(evidence)
    print(
        json.dumps(
            {
                "schema_id": evidence["schema_id"],
                "P4_ZERO_LEAKAGE_CERTIFIED": evidence["verdict"][
                    "P4_ZERO_LEAKAGE_CERTIFIED"
                ],
                "P5B_ZERO_LEAKAGE_CERTIFIED": evidence["verdict"][
                    "P5B_ZERO_LEAKAGE_CERTIFIED"
                ],
                "survivors": {
                    k: v["surviving_complex_count"]
                    for k, v in evidence[
                        "p4_vs_p5_candidate_policy_comparison"
                    ]["policies"].items()
                },
                "unknown_role_pairs": evidence[
                    "unknown_chain_role_pair_dissection"
                ]["unknown_chain_role_pair_count"],
                "artifacts": artifacts,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
