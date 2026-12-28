"""Step 11 Stage 2.2 W3 eligibility gate engine.

Research-discovery audit only.  Consumes the persistent W2 1,801-candidate
structural/crystallography/PoseBusters 0.3.1 detail JSON and executes every
remaining Protocol v2.1 eligibility gate without weakening any threshold:

1. Binding-chain-anchored cluster attribution (<= 5.0 A) via the frozen
   ``step11_sealed_r5_protocol_v2_contract`` batch implementation, including
   fail-closed contradiction guards.
2. Full-chain sequence zero-leakage (< 0.30) against governing
   ``strict_current_g4_scope`` and sensitivity ``verified_g4_scope`` using
   pinned MMseqs2 ``15-6f452`` (``MAX_MMSEQS_THREADS = 2``) with provenance
   bound ``v2_provenance_bound`` caches, Span B / Span A / local-strict rules
   and independent Biopython global pairwise verification
   (``identities / max(1, min(len_a, len_b)) >= 0.30``).
3. True crystal 3D binding-site gapped leakage (< 0.40) with ``qaln,taln``
   exact gapped identity against ``protected_site_targets.fasta`` (true
   crystal sites plus honestly labelled ``PARTIAL_3D_SITE_UNVERIFIED``
   full-chain fallback rows).
4. Ligand zero-leakage (exact SMILES/InChIKey/PDB = 0, Morgan ECFP4
   r=2/2048-bit Tanimoto < 0.85) plus the full LIT-PCBA 1,565,523-row
   streaming scan with fail-closed row-count and invalid-row assertions.
5. Post-eligibility independent binding-chain cluster recomputation, one
   deterministic outcome-blind representative per cluster, and exact mapping
   from the 479 preliminary clusters to ``K_realized`` clean clusters.
6. Bidirectional P4 (3,744) and P5b (3,413) clean-training-corpus
   cross-leakage audit reusing the local P4 audit caches.
7. Contract-bound 3-state Lock-1 classification, strictly non-sealing.

Hard guards: no network calls, no mmCIF downloads, no docking, no model
training/inference/RMSD, no GPU, no Torch, no ``locked_v1/`` creation, no
vault sealing, and no writes to existing Stage 1/2.0/2.1 caches.  All
persistent work/MMseqs2 intermediates live under the Stage 2.2 W3 work root.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import gzip
import hashlib
import importlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
_MODULE_DIR = Path(__file__).resolve().parent

SCHEMA_ID = "betelgeuze.step11_stage2_2_leakage_and_attribution/1.0.0"
STAGE = "STEP11_STAGE2_2_ELIGIBILITY_GATE_ENGINE"
BASE_COMMIT = "32f19d174ea3eefb65732c202cf3fbb22bbdc752"
BRANCH = "feat/step11-s22-w3-leakage-and-attribution"
VERSION = "v0.13.0-beta"
LABEL = "RESEARCH_DISCOVERY_ONLY_ZERO_TRAINING_NO_SEAL"

MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
MAX_MMSEQS_THREADS = 2
PROVENANCE_SCHEMA = "v2_provenance_bound"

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
REQUIRED_CLAIM_FLAGS = tuple(CLAIM_FLAGS)

# Frozen Protocol v2.1 thresholds (never weaken).
FULL_CHAIN_MIN_FIDENT = 0.30
FULL_CHAIN_MIN_COVERAGE = 0.80
BINDING_SITE_MIN_IDENTITY = 0.40
LIGAND_ECFP4_TANIMOTO_MAX = 0.85
BINDING_SITE_CONTACT_CUTOFF_ANGSTROM = 5.0
MORGAN_ECFP4_RADIUS = 2
MORGAN_ECFP4_NBITS = 2048
LIT_PCBA_EXPECTED_ROWS = 1565523
LIT_PCBA_EXPECTED_TARGETS = 10
LIT_PCBA_MAX_INVALID_ROWS = 0
RESOLUTION_MAX_ANGSTROM = 2.5
R_FREE_MAX = 0.28
LIGAND_HEAVY_ATOMS_MIN = 10
LIGAND_HEAVY_ATOMS_MAX = 60
LIGAND_MW_MIN_DA = 150.0
LIGAND_MW_MAX_DA = 750.0
LIGAND_ROTATABLE_BONDS_MAX = 15

MMSEQS_BINARY = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
)
MMSEQS_RELEASE = "15-6f452"
MMSEQS_BINARY_SHA256_EXPECTED = (
    "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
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

RULE_SPAN_B = "span_b"
RULE_SPAN_A = "span_a"
RULE_LOCAL = "local_strict"
SEQUENCE_RULE_ORDER = (RULE_SPAN_B, RULE_SPAN_A, RULE_LOCAL)

SCOPE_STRICT = "strict_current_g4_scope"
SCOPE_VERIFIED = "verified_g4_scope"
SCOPE_COMBINED = "protected_combined_scope"
SCOPE_ORDER = (SCOPE_STRICT, SCOPE_VERIFIED, SCOPE_COMBINED)

SITE_STATUS_TRUE_CRYSTAL = "VERIFIED_3D_CRYSTAL_SITE"
SITE_STATUS_PARTIAL_FALLBACK = "PARTIAL_3D_SITE_UNVERIFIED"

FULL_TARGET_PREFIX = "seq_"
FULL_QUERY_PREFIX = "cs_"
SITE_QUERY_PREFIX = "ss_"
SITE_TARGET_PREFIX = "st_"

# Default persistent paths (all W3 intermediates stay under WORK_ROOT).
STAGE22_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2")
DEFAULT_MANIFEST_PATH = STAGE22_ROOT / "frozen_population_1801_manifest.json"
DEFAULT_W2_DETAIL_PATH = STAGE22_ROOT / "w2_structural_pb_1801_detail.json"
DEFAULT_WORK_ROOT = STAGE22_ROOT / "w3_leakage"
DEFAULT_VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")
DEFAULT_OPTION_A_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_protocol_v2/"
    "option_a/fasta/all_years_prefilter_unique_sequences.fasta"
)
DEFAULT_SCOPE_SETS_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis/"
    "part_b_g4_scope_sets.json"
)
DEFAULT_REF_FULL_FASTA = DEFAULT_VAULT_ROOT / "work" / "ref_full.fasta"
DEFAULT_REF_SITE_FASTA = DEFAULT_VAULT_ROOT / "work" / "ref_site.fasta"
DEFAULT_REF_FULL_MAP = DEFAULT_VAULT_ROOT / "work" / "ref_full_map.json"
DEFAULT_REF_SITE_MAP = DEFAULT_VAULT_ROOT / "work" / "ref_site_map.json"
DEFAULT_PROTECTED_REFS_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity/"
    "analysis/protected_reference_sequences.json"
)
DEFAULT_PROTECTED_FULL_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity/"
    "analysis/protected_full_targets.fasta"
)
DEFAULT_PROTECTED_SITE_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity/"
    "analysis/protected_site_targets.fasta"
)
DEFAULT_LIT_MANIFEST_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json"
)
DEFAULT_TRAIN_MANIFEST_PATH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/"
    "train_r3_manifest.json"
)
DEFAULT_P4_AUDIT_EVIDENCE_PATH = (
    _MODULE_DIR / "evidence" / "step11_stage2_w3_p4_corpus_audit.json"
)
DEFAULT_P4_AUDIT_WORK_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_protocol_v2/"
    "w3_p4_audit/work"
)
DEFAULT_P4_AUDIT_MMSEQS_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_protocol_v2/"
    "w3_p4_audit/mmseqs"
)
DEFAULT_EVIDENCE_JSON = (
    _MODULE_DIR
    / "evidence"
    / "step11_stage2_2_w3_leakage_and_attribution.json"
)
DEFAULT_EVIDENCE_MD = (
    _MODULE_DIR
    / "evidence"
    / "step11_stage2_2_w3_leakage_and_attribution.md"
)
CONTRACT_MODULE_PATH = _MODULE_DIR / "step11_sealed_r5_protocol_v2_contract.py"
AMENDMENT_MODULE_PATH = (
    _MODULE_DIR / "step11_sealed_r5_protocol_v2_1_amendment.py"
)
PARENT_CONTRACT_JSON_PATH = (
    _MODULE_DIR
    / "evidence"
    / "step11_stage2_sealed_r5_protocol_v2_contract.json"
)
W1_PROTOCOL_V2_1_CONTRACT_JSON = (
    _MODULE_DIR / "evidence" / "step11_stage2_2_w1_protocol_v2_1_contract.json"
)
G6_MODULE_PATH = _MODULE_DIR / "step11_g6_sealed_r5_pipeline.py"
CORE_MODULE_PATH = _MODULE_DIR / "step11_sequence_alignment_core.py"
P4_AUDIT_MODULE_PATH = _MODULE_DIR / "step11_stage2_p4_corpus_audit.py"

FROZEN_SCOPE_COUNTS = {
    SCOPE_STRICT: {
        "pdb_ids": 21548,
        "ligand_canonical_smiles": 7050,
        "ligand_inchikeys": 7312,
        "full_target_sequence_rows": 4775,
        "site_target_sequence_rows": 5083,
    },
    SCOPE_VERIFIED: {
        "pdb_ids": 4928,
        "ligand_canonical_smiles": 5727,
        "ligand_inchikeys": 6048,
        "full_target_sequence_rows": 3590,
        "site_target_sequence_rows": 3898,
    },
}
FROZEN_P4_SURVIVORS = 3744
FROZEN_P5B_SURVIVORS = 3413
FROZEN_P5B_PDB_IDS_SHA256 = (
    "d09a93a10ac39877143b0bc4a7f055ae1e4185e68bd332d65262831531078617"
)
FROZEN_P4_PDB_IDS_SHA256 = (
    "80ac406baa6c38c9a9431f487cad264bfa7073e25a1f1134953c6a53f44c06e0"
)

DEFAULT_LOCAL_SEARCH_PARAMS = {
    "min_seq_id": 0.25,
    "coverage": 0.0,
    "cov_mode": 0,
    "sensitivity": 7.5,
    "max_seqs": 20000,
    "evalue": 10.0,
    "format_output": SPAN_FORMAT_OUTPUT,
    "threads": MAX_MMSEQS_THREADS,
}
DEFAULT_SELF_SEARCH_PARAMS = {
    **DEFAULT_LOCAL_SEARCH_PARAMS,
    "add_self_matches": 1,
}
DEFAULT_SHORT_SEARCH_PARAMS = {
    **DEFAULT_SELF_SEARCH_PARAMS,
    "seq_id_mode": 1,
}
DEFAULT_SITE_SEARCH_PARAMS = {
    **DEFAULT_LOCAL_SEARCH_PARAMS,
    "max_seqs": 20000,
    "format_output": SITE_GAPPED_FORMAT_OUTPUT,
}

_LOCK_ERROR_MESSAGE = "W2 structural/PB detail is not ready or incomplete"


class W2DetailNotReadyError(RuntimeError):
    """Raised when the W2 persistent detail file is absent or incomplete."""


class EnginePaths:
    """All input/output paths for the Stage 2.2 W3 engine."""

    def __init__(
        self,
        manifest: Path = DEFAULT_MANIFEST_PATH,
        w2_detail: Path = DEFAULT_W2_DETAIL_PATH,
        work_root: Path = DEFAULT_WORK_ROOT,
        option_a_fasta: Path = DEFAULT_OPTION_A_FASTA,
        scope_sets: Path = DEFAULT_SCOPE_SETS_PATH,
        ref_full_fasta: Path = DEFAULT_REF_FULL_FASTA,
        ref_site_fasta: Path = DEFAULT_REF_SITE_FASTA,
        ref_full_map: Path = DEFAULT_REF_FULL_MAP,
        ref_site_map: Path = DEFAULT_REF_SITE_MAP,
        protected_refs: Path = DEFAULT_PROTECTED_REFS_PATH,
        protected_full_fasta: Path = DEFAULT_PROTECTED_FULL_FASTA,
        protected_site_fasta: Path = DEFAULT_PROTECTED_SITE_FASTA,
        lit_manifest: Path = DEFAULT_LIT_MANIFEST_PATH,
        train_manifest: Path = DEFAULT_TRAIN_MANIFEST_PATH,
        p4_audit_evidence: Path = DEFAULT_P4_AUDIT_EVIDENCE_PATH,
        p4_audit_work_dir: Path = DEFAULT_P4_AUDIT_WORK_DIR,
        p4_audit_mmseqs_dir: Path = DEFAULT_P4_AUDIT_MMSEQS_DIR,
        evidence_json: Path = DEFAULT_EVIDENCE_JSON,
        evidence_md: Path = DEFAULT_EVIDENCE_MD,
        vault_root: Path = DEFAULT_VAULT_ROOT,
        contract_module: Path = CONTRACT_MODULE_PATH,
        amendment_module: Path = AMENDMENT_MODULE_PATH,
        w1_contract_json: Path = W1_PROTOCOL_V2_1_CONTRACT_JSON,
        parent_contract_json: Path = PARENT_CONTRACT_JSON_PATH,
        g6_module: Path = G6_MODULE_PATH,
        core_module: Path = CORE_MODULE_PATH,
        p4_audit_module: Path = P4_AUDIT_MODULE_PATH,
        enforce_frozen_scope_counts: bool = True,
        default_manifest_is_frozen_1801: bool | None = None,
    ) -> None:
        self.manifest = Path(manifest)
        self.w2_detail = Path(w2_detail)
        self.work_root = Path(work_root)
        self.option_a_fasta = Path(option_a_fasta)
        self.scope_sets = Path(scope_sets)
        self.ref_full_fasta = Path(ref_full_fasta)
        self.ref_site_fasta = Path(ref_site_fasta)
        self.ref_full_map = Path(ref_full_map)
        self.ref_site_map = Path(ref_site_map)
        self.protected_refs = Path(protected_refs)
        self.protected_full_fasta = Path(protected_full_fasta)
        self.protected_site_fasta = Path(protected_site_fasta)
        self.lit_manifest = Path(lit_manifest)
        self.train_manifest = Path(train_manifest)
        self.p4_audit_evidence = Path(p4_audit_evidence)
        self.p4_audit_work_dir = Path(p4_audit_work_dir)
        self.p4_audit_mmseqs_dir = Path(p4_audit_mmseqs_dir)
        self.evidence_json = Path(evidence_json)
        self.evidence_md = Path(evidence_md)
        self.vault_root = Path(vault_root)
        self.contract_module = Path(contract_module)
        self.amendment_module = Path(amendment_module)
        self.w1_contract_json = Path(w1_contract_json)
        self.parent_contract_json = Path(parent_contract_json)
        self.g6_module = Path(g6_module)
        self.core_module = Path(core_module)
        self.p4_audit_module = Path(p4_audit_module)
        self.enforce_frozen_scope_counts = bool(enforce_frozen_scope_counts)
        if default_manifest_is_frozen_1801 is None:
            self.default_manifest_is_frozen_1801 = (
                self.manifest.resolve() == DEFAULT_MANIFEST_PATH.resolve()
            )
        else:
            self.default_manifest_is_frozen_1801 = bool(
                default_manifest_is_frozen_1801
            )

    def ensure_work_root(self) -> Path:
        self.work_root.mkdir(parents=True, exist_ok=True)
        return self.work_root

    def sequence_dir(self) -> Path:
        path = self.work_root / "sequences"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def search_dir(self) -> Path:
        path = self.work_root / "mmseqs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def lit_dir(self) -> Path:
        path = self.work_root / "lit_pcba"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def reference_dir(self) -> Path:
        path = self.work_root / "references"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def detail_dir(self) -> Path:
        path = self.work_root / "detail"
        path.mkdir(parents=True, exist_ok=True)
        return path


# ---------------------------------------------------------------------------
# Small utilities / hashing / JSON / FASTA
# ---------------------------------------------------------------------------


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str | None:
    path = Path(path)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_ids(ids: Iterable[str]) -> str:
    return sha256_text("\n".join(sorted(str(i) for i in ids)))


def canonical_json_text(obj: Any) -> str:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_text_atomic(path: str | Path, text: str) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return sha256_file(path) or ""


def write_json_atomic(path: str | Path, payload: Any) -> str:
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    return write_text_atomic(path, text)


def write_fasta(
    path: str | Path, records: Sequence[tuple[str, str]]
) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    if not records:
        raise ValueError(f"refusing to write empty FASTA: {path}")
    lines: list[str] = []
    for identifier, sequence in records:
        identifier = str(identifier)
        if not identifier or any(ch.isspace() for ch in identifier):
            raise ValueError(f"invalid FASTA identifier: {identifier!r}")
        if identifier in seen:
            raise ValueError(f"duplicate FASTA identifier: {identifier}")
        seen.add(identifier)
        seq = str(sequence).strip().upper()
        if not seq:
            raise ValueError(f"empty FASTA sequence for {identifier}")
        lines.append(f">{identifier}\n{seq}\n")
    return write_text_atomic(path, "".join(lines))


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


def read_fasta_sequences(path: str | Path) -> dict[str, str]:
    sequences: dict[str, str] = {}
    current: str | None = None
    chunks: list[str] = []
    with Path(path).open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if current is not None:
                    sequences[current] = "".join(chunks).upper()
                current = line[1:].split()[0]
                chunks = []
            elif current is not None:
                chunks.append(line)
    if current is not None:
        sequences[current] = "".join(chunks).upper()
    return sequences


def normalize_sequence_text(sequence: Any) -> str | None:
    if not isinstance(sequence, str):
        return None
    text = "".join(sequence.split()).strip().upper()
    return text or None


def sequence_sha256(sequence: str) -> str:
    normalized = normalize_sequence_text(sequence)
    if not normalized:
        raise ValueError("empty sequence cannot be hashed")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Dynamic module imports (repo-local only, Zero-Torch)
# ---------------------------------------------------------------------------


def _import_repo_module(
    attribute: str,
    *candidate_names: str,
    file_path: Path | None = None,
) -> Any:
    for name in candidate_names:
        if not name:
            continue
        module = sys.modules.get(name)
        if module is not None and hasattr(module, attribute):
            return module
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    for name in candidate_names:
        if not name:
            continue
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue
        if hasattr(module, attribute):
            return module
    if file_path is not None and file_path.is_file():
        spec = importlib.util.spec_from_file_location(
            f"_stage22_{file_path.stem}", file_path
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load module from {file_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if hasattr(module, attribute):
            return module
    raise ImportError(f"cannot import module exposing {attribute!r}")


def load_contract_module(paths: EnginePaths | None = None) -> Any:
    paths = paths or EnginePaths()
    return _import_repo_module(
        "assign_binding_chain_clusters_batch",
        "step11_sealed_r5_protocol_v2_contract",
        f"{__package__}.step11_sealed_r5_protocol_v2_contract"
        if __package__
        else "",
        file_path=paths.contract_module,
    )


def load_amendment_module(paths: EnginePaths | None = None) -> Any:
    paths = paths or EnginePaths()
    return _import_repo_module(
        "classify_lock1_cluster_count_status_v2_1",
        "step11_sealed_r5_protocol_v2_1_amendment",
        f"{__package__}.step11_sealed_r5_protocol_v2_1_amendment"
        if __package__
        else "",
        file_path=paths.amendment_module,
    )


def load_g6_module(paths: EnginePaths | None = None) -> Any:
    paths = paths or EnginePaths()
    return _import_repo_module(
        "compute_global_pairwise_rejections",
        "step11_g6_sealed_r5_pipeline",
        f"{__package__}.step11_g6_sealed_r5_pipeline"
        if __package__
        else "",
        file_path=paths.g6_module,
    )


def load_core_module(paths: EnginePaths | None = None) -> Any:
    paths = paths or EnginePaths()
    return _import_repo_module(
        "parse_mmseqs_rows",
        "step11_sequence_alignment_core",
        f"{__package__}.step11_sequence_alignment_core"
        if __package__
        else "",
        file_path=paths.core_module,
    )


def load_p4_audit_module(paths: EnginePaths | None = None) -> Any:
    paths = paths or EnginePaths()
    return _import_repo_module(
        "load_p4_baseline",
        "step11_stage2_p4_corpus_audit",
        f"{__package__}.step11_stage2_p4_corpus_audit"
        if __package__
        else "",
        file_path=paths.p4_audit_module,
    )


# ---------------------------------------------------------------------------
# Zero-Torch / non-sealing guard
# ---------------------------------------------------------------------------


def torch_import_status() -> dict[str, Any]:
    loaded = sys.modules.get("torch")
    return {
        "torch_imported": loaded is not None,
        "torch_module_present": "torch" in sys.modules,
        "torch_is_none_sentinel": "torch" in sys.modules
        and sys.modules.get("torch") is None,
    }


def verify_non_sealing_guard(
    vault_root: str | Path = DEFAULT_VAULT_ROOT,
) -> dict[str, Any]:
    """Fail-closed non-sealing / zero-run / Zero-Torch guard."""

    vault_root = Path(vault_root)
    locked_path = vault_root / "locked_v1"
    if locked_path.exists():
        raise RuntimeError(f"locked_v1 must be absent: {locked_path}")
    torch_status = torch_import_status()
    if torch_status["torch_imported"]:
        raise RuntimeError(
            "Torch must not be imported in the Stage 2.2 Zero-Torch runtime"
        )
    if dict(CLAIM_FLAGS) != {key: False for key in REQUIRED_CLAIM_FLAGS}:
        raise RuntimeError("claim flags are not all False")
    if G4_STATUS != "BLOCKED" or G6_STATUS != "BLOCKED":
        raise RuntimeError("G4/G6 status must remain BLOCKED")
    if STAGE2_TRAINING_AUTHORIZED is not False:
        raise RuntimeError("STAGE2_TRAINING_AUTHORIZED must remain False")
    return {
        "guard": "stage2_2_non_sealing_zero_run_guard",
        "vault_root": str(vault_root),
        "locked_v1_path": str(locked_path),
        "locked_v1_exists": False,
        "locked_v1_absent": True,
        "vault_sealed": False,
        "vault_writes_performed": False,
        "network_calls": 0,
        "mmcif_downloads": 0,
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
        "gpu_jobs": 0,
        "zero_torch_runtime": not torch_status["torch_imported"],
        "torch": torch_status,
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
    }


# ---------------------------------------------------------------------------
# Manifest and W2 detail loading / normalization
# ---------------------------------------------------------------------------


def _canonical_pdb_id(value: Any) -> str:
    return str(value).strip().upper()


def load_population_manifest(
    path: str | Path,
    *,
    expected_entries: int | None = None,
    expected_preliminary_clusters: int | None = None,
) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"frozen population manifest missing: {path}")
    raw = read_json(path)
    if not isinstance(raw, Mapping):
        raise ValueError("manifest must be a JSON object")
    entries_raw = raw.get("entries")
    if not isinstance(entries_raw, list) or not entries_raw:
        raise ValueError("manifest entries must be a non-empty list")
    n_entries = int(raw.get("n_entries", len(entries_raw)))
    if n_entries != len(entries_raw):
        raise ValueError(
            f"manifest n_entries={n_entries} != len(entries)={len(entries_raw)}"
        )
    if expected_entries is not None and n_entries != int(expected_entries):
        raise ValueError(
            f"manifest n_entries={n_entries} != expected {expected_entries}"
        )
    entries: list[dict[str, Any]] = []
    by_pdb: dict[str, dict[str, Any]] = {}
    for index, raw_entry in enumerate(entries_raw):
        if not isinstance(raw_entry, Mapping):
            raise ValueError(f"manifest entry {index} must be an object")
        pdb_id = _canonical_pdb_id(raw_entry.get("pdb_id"))
        if not pdb_id:
            raise ValueError(f"manifest entry {index} missing pdb_id")
        if pdb_id in by_pdb:
            raise ValueError(f"duplicate manifest PDB ID: {pdb_id}")
        sequences = raw_entry.get("sequences")
        if not isinstance(sequences, list) or not sequences:
            raise ValueError(f"manifest {pdb_id} missing sequences")
        preliminary_id = str(raw_entry.get("preliminary_cluster_id") or "")
        if not preliminary_id:
            raise ValueError(f"manifest {pdb_id} missing preliminary_cluster_id")
        chosen = raw_entry.get("chosen_ligand")
        if not isinstance(chosen, Mapping) or not str(chosen.get("smiles") or ""):
            raise ValueError(f"manifest {pdb_id} missing chosen_ligand.smiles")
        entry = {
            "j": index,
            "pdb_id": pdb_id,
            "pdb_id_lower": pdb_id.lower(),
            "year": int(raw_entry.get("year")),
            "initial_release_date": str(
                raw_entry.get("initial_release_date") or ""
            ),
            "resolution": raw_entry.get("resolution"),
            "r_free": raw_entry.get("r_free"),
            "chosen_ligand": dict(chosen),
            "sequences": [str(s) for s in sequences],
            "preliminary_cluster_id": preliminary_id,
            "preliminary_cluster_size": int(
                raw_entry.get("preliminary_cluster_size") or 0
            ),
            "passing_ligand_count": raw_entry.get("passing_ligand_count"),
            "source_flags": dict(raw_entry.get("source_flags") or {}),
        }
        entries.append(entry)
        by_pdb[pdb_id] = entry
    prelim_raw = raw.get("preliminary_clusters")
    if not isinstance(prelim_raw, list) or not prelim_raw:
        raise ValueError("manifest preliminary_clusters must be non-empty")
    preliminary: dict[str, dict[str, Any]] = {}
    for index, cluster in enumerate(prelim_raw):
        if not isinstance(cluster, Mapping):
            raise ValueError(f"preliminary cluster {index} must be an object")
        cid = str(cluster.get("cluster_id") or "")
        members = [_canonical_pdb_id(m) for m in (cluster.get("members") or [])]
        if not cid or not members:
            raise ValueError(f"invalid preliminary cluster {index}")
        if cid in preliminary:
            raise ValueError(f"duplicate preliminary cluster ID: {cid}")
        if len(set(members)) != len(members):
            raise ValueError(f"duplicate member in preliminary cluster {cid}")
        preliminary[cid] = {
            "cluster_id": cid,
            "members": sorted(members),
            "size": len(members),
        }
    if len(preliminary) != int(raw.get("n_preliminary_clusters", len(preliminary))):
        raise ValueError("n_preliminary_clusters mismatch")
    if (
        expected_preliminary_clusters is not None
        and len(preliminary) != int(expected_preliminary_clusters)
    ):
        raise ValueError(
            f"preliminary cluster count {len(preliminary)} != "
            f"expected {expected_preliminary_clusters}"
        )
    members_seen: set[str] = set()
    for cid, cluster in preliminary.items():
        for member in cluster["members"]:
            if member not in by_pdb:
                raise ValueError(
                    f"preliminary cluster {cid} references unknown PDB {member}"
                )
            if member in members_seen:
                raise ValueError(
                    f"PDB {member} appears in multiple preliminary clusters"
                )
            members_seen.add(member)
            if by_pdb[member]["preliminary_cluster_id"] != cid:
                raise ValueError(
                    f"manifest prelim cluster mismatch for {member}"
                )
    if members_seen != set(by_pdb):
        raise ValueError("preliminary clusters do not cover all manifest entries")
    for pdb_id, entry in by_pdb.items():
        cid = entry["preliminary_cluster_id"]
        if entry["preliminary_cluster_size"] not in (0, preliminary[cid]["size"]):
            raise ValueError(
                f"preliminary_cluster_size mismatch for {pdb_id}"
            )
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
        "schema_id": raw.get("schema_id"),
        "window": raw.get("window"),
        "reference_scope": raw.get("reference_scope"),
        "rule": raw.get("rule"),
        "n_entries": n_entries,
        "n_preliminary_clusters": len(preliminary),
        "entries": entries,
        "entries_by_pdb": by_pdb,
        "preliminary_clusters": preliminary,
        "raw_top_level": {
            key: raw.get(key)
            for key in (
                "schema_id",
                "window",
                "window_start_utc",
                "window_end_utc",
                "reference_scope",
                "rule",
                "option_a_evidence_sha256",
                "component_sha256",
                "n_entries",
                "n_preliminary_clusters",
            )
        },
    }


def _pass_like(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        token = value.strip().lower()
        if token in {"pass", "passed", "ok", "success", "true"}:
            return True
        if token in {
            "reject",
            "rejected",
            "fail",
            "failed",
            "false",
            "error",
            "not_pass",
        }:
            return False
    return None


def _extract_pb_pass(raw: Mapping[str, Any]) -> tuple[bool, str | None]:
    explicit_flag = False
    for key in (
        "pb_pass",
        "posebusters_pass",
        "passes_posebusters",
        "posebusters_passed",
        "pb_passed",
    ):
        if key in raw and raw[key] is not None:
            parsed = _pass_like(raw[key])
            if parsed is True:
                explicit_flag = True
                break
            if parsed is False:
                return False, "posebusters_flag_false"
    pb = raw.get("posebusters")
    if pb is None:
        pb = raw.get("pb_result")
    if isinstance(pb, bool):
        return pb, None if pb else "posebusters_false"
    if isinstance(pb, Mapping):
        status = pb.get("status")
        status_pass = _pass_like(status)
        payload = pb.get("pb") if isinstance(pb.get("pb"), Mapping) else pb
        config_pass: dict[str, bool] = {}
        failed_checks: list[str] = []
        for config in ("dock", "redock"):
            config_block = payload.get(config) if isinstance(payload, Mapping) else None
            if isinstance(config_block, Mapping):
                all_pass = config_block.get("all_pass")
                failed = config_block.get("failed") or []
                if isinstance(all_pass, bool):
                    config_pass[config] = bool(all_pass and not failed)
                elif "failed" in config_block:
                    config_pass[config] = not failed
                for item in failed:
                    failed_checks.append(f"{config}:{item}")
        if isinstance(payload, Mapping):
            if isinstance(payload.get("all_pass"), bool) and not payload["all_pass"]:
                return False, "posebusters_all_pass_false"
            failed_top = payload.get("failed") or []
            if failed_top:
                return False, "posebusters_failed_checks:" + "|".join(
                    str(x) for x in failed_top
                )
        if config_pass:
            if all(config_pass.values()) and status_pass is not False:
                return True, None
            return False, (
                "posebusters_config_failure:"
                + ",".join(
                    f"{k}={'pass' if v else 'fail'}"
                    for k, v in sorted(config_pass.items())
                )
            )
        if status_pass is not None:
            if status_pass:
                if failed_checks:
                    return False, "posebusters_failed_checks:" + "|".join(
                        failed_checks
                    )
                return True, None
            return False, f"posebusters_status:{status}"
        if "all_pass" in pb and _pass_like(pb.get("all_pass")) is not None:
            ok = bool(_pass_like(pb.get("all_pass")))
            return ok, None if ok else "posebusters_all_pass_false"
        if explicit_flag:
            return True, None
        return False, "posebusters_status_missing"
    if explicit_flag:
        return True, None
    status = raw.get("status")
    if isinstance(status, str):
        token = status.strip().lower()
        if token in {"pb_pass", "posebusters_pass"}:
            return True, None
        if token in {"pb_reject", "posebusters_reject", "pb_fail"}:
            return False, f"status:{status}"
    return False, "posebusters_result_missing"


def _extract_structural_pass(
    raw: Mapping[str, Any],
) -> tuple[bool | None, str | None]:
    for key in (
        "structural_pass",
        "structurally_passed",
        "crystallography_pass",
    ):
        if key in raw and raw[key] is not None:
            parsed = _pass_like(raw[key])
            if parsed is not None:
                return parsed, None if parsed else "structural_flag_false"
    for key in ("structural", "crystallography", "cryst"):
        block = raw.get(key)
        if isinstance(block, bool):
            return block, None if block else "structural_false"
        if isinstance(block, Mapping):
            status_pass = _pass_like(block.get("status"))
            if status_pass is not None:
                if status_pass:
                    return True, None
                reason = block.get("reason") or "structural_reject"
                return False, f"structural_{reason}"
            if isinstance(block.get("all_pass"), bool):
                ok = bool(block["all_pass"])
                return ok, None if ok else "structural_all_pass_false"
    return None, None


def _chain_id_from_record(record: Mapping[str, Any]) -> Any:
    for key in (
        "auth_asym_id",
        "auth_asym_id_",
        "chain_id",
        "chain",
        "asym_id",
        "label_asym_id",
        "name",
    ):
        if key in record and record[key] is not None:
            return record[key]
    return None


def _sequence_from_record(record: Mapping[str, Any]) -> str | None:
    for key in (
        "polymer_sequence",
        "sequence",
        "seq",
        "full_sequence",
        "polymer_sequence_can",
        "one_letter_code",
        "seq_one_letter",
        "sequence_upper",
        "full_chain_sequence",
        "binding_chain_sequence",
    ):
        if key in record and record[key] is not None:
            seq = normalize_sequence_text(record[key])
            if seq:
                return seq
    return None


def _seq_sha_from_record(record: Mapping[str, Any]) -> str | None:
    for key in (
        "seq_sha256",
        "sequence_sha256",
        "seq_hash",
        "sequence_hash",
        "sha256",
    ):
        if key in record and record[key] is not None:
            raw = str(record[key]).strip().lower()
            if raw:
                return raw
    return None


def _binding_site_from_record(record: Mapping[str, Any]) -> str | None:
    for key in (
        "binding_site_sequence",
        "site_sequence",
        "contact_site_sequence",
        "site_seq",
        "binding_site_seq",
        "contacting_residue_sequence",
    ):
        if key in record and record[key] is not None:
            seq = normalize_sequence_text(record[key])
            if seq:
                return seq
    return None


def _iter_chain_records(raw_entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen_containers: set[int] = set()
    containers: list[tuple[str, Any]] = []
    nested_contacts = raw_entry.get("contacts")
    if isinstance(nested_contacts, Mapping):
        for nested_key in (
            "polymer_chains",
            "all_polymer_chains",
            "chains",
            "chain_records",
            "chain_sequences",
        ):
            if nested_contacts.get(nested_key) is not None:
                containers.append(
                    (f"contacts.{nested_key}", nested_contacts[nested_key])
                )
    for key in (
        "polymer_chains",
        "all_polymer_chains",
        "chains",
        "chain_records",
        "chain_sequences",
        "mmcif_chains",
        "entities",
        "polymer_entities",
    ):
        if raw_entry.get(key) is not None:
            containers.append((key, raw_entry[key]))
    for _key, container in containers:
        if container is None or id(container) in seen_containers:
            continue
        seen_containers.add(id(container))
        if isinstance(container, Mapping):
            for chain_id, value in container.items():
                if isinstance(value, Mapping):
                    rec = {"auth_asym_id": str(chain_id), **dict(value)}
                else:
                    rec = {"auth_asym_id": str(chain_id), "sequence": value}
                records.append(rec)
        elif isinstance(container, list):
            for index, item in enumerate(container):
                if isinstance(item, Mapping):
                    records.append(dict(item))
                elif isinstance(item, str):
                    token = item.strip()
                    if re.fullmatch(r"s\d{6}", token):
                        continue
                    if token:
                        records.append(
                            {
                                "auth_asym_id": f"_seq_{index}",
                                "sequence": token,
                            }
                        )
    mapping_container = raw_entry.get("polymer_sequences")
    if isinstance(mapping_container, Mapping):
        for chain_id, value in mapping_container.items():
            records.append(
                {"auth_asym_id": str(chain_id), "sequence": value}
            )
    return records


def _iter_contact_records(raw_entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    contacts: list[dict[str, Any]] = []
    containers: list[tuple[str, Any]] = []
    nested_contacts = raw_entry.get("contacts")
    if isinstance(nested_contacts, Mapping):
        for nested_key in (
            "contacting_chains",
            "contacting_chain_records",
            "contact_chains",
            "chain_contacts",
        ):
            if nested_contacts.get(nested_key) is not None:
                containers.append(
                    (f"contacts.{nested_key}", nested_contacts[nested_key])
                )
    for key in (
        "contacting_chains",
        "contacting_chain_records",
        "contact_chains",
        "chain_contacts",
        "ligand_contacting_chains",
        "binding_chains",
        "ligand_binding_chains",
        "interfaces",
        "contacts",
    ):
        if raw_entry.get(key) is not None and not (
            key == "contacts"
            and isinstance(raw_entry.get(key), Mapping)
            and any(
                k in raw_entry.get(key)
                for k in (
                    "contacting_chains",
                    "all_polymer_chains",
                    "ligand_ccd",
                )
            )
        ):
            containers.append((key, raw_entry[key]))
    for _key, container in containers:
        if container is None:
            continue
        if isinstance(container, Mapping):
            if any(
                k in container
                for k in (
                    "auth_asym_id",
                    "chain_id",
                    "chain",
                    "contact_residue_count",
                    "contact_atom_count",
                )
            ):
                contacts.append(dict(container))
            else:
                for chain_id, value in container.items():
                    if isinstance(value, Mapping):
                        rec = {"auth_asym_id": str(chain_id), **dict(value)}
                        contacts.append(rec)
        elif isinstance(container, list):
            for item in container:
                if isinstance(item, Mapping):
                    rec = dict(item)
                    for nested_key in ("contact_metrics", "metrics", "contact"):
                        nested = rec.get(nested_key)
                        if isinstance(nested, Mapping):
                            for nk, nv in nested.items():
                                rec.setdefault(nk, nv)
                    contacts.append(rec)
    return contacts


def _first_field(record: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in record and record[key] is not None:
            return record[key]
    return None


def _normalize_contact_record(
    raw_record: Mapping[str, Any],
    chain_sequence_by_id: Mapping[str, dict[str, Any]],
) -> dict[str, Any]:
    raw_id = _chain_id_from_record(raw_record)
    auth_asym_id = None if raw_id is None else str(raw_id)
    sequence = _sequence_from_record(raw_record)
    digest = _seq_sha_from_record(raw_record)
    chain_lookup = chain_sequence_by_id.get(auth_asym_id or "")
    if chain_lookup:
        if not sequence:
            sequence = chain_lookup.get("sequence")
        if not digest:
            digest = chain_lookup.get("seq_sha256")
    computed_digest = sequence_sha256(sequence) if sequence else None
    precheck_errors: list[str] = []
    if digest and sequence and digest != computed_digest:
        precheck_errors.append(
            f"seq_sha256_sequence_mismatch:{auth_asym_id or 'unknown'}"
        )
    effective_digest = digest or computed_digest
    residue_count = _first_field(
        raw_record,
        (
            "contact_residue_count",
            "contact_residues",
            "n_contact_residues",
            "residue_count",
            "contact_residue_count_le_5A",
            "contacts_le_5A_residues",
        ),
    )
    atom_count = _first_field(
        raw_record,
        (
            "contact_atom_count",
            "contact_atoms",
            "n_contact_atoms",
            "atom_count",
            "contact_atom_count_le_5A",
            "contacts_le_5A_atoms",
        ),
    )
    min_distance = _first_field(
        raw_record,
        (
            "min_heavy_atom_distance_angstrom",
            "min_heavy_dist_A",
            "min_heavy_atom_distance",
            "min_distance_angstrom",
            "min_heavy_dist",
            "min_dist_A",
            "min_dist",
        ),
    )
    return {
        "auth_asym_id": auth_asym_id,
        "contact_residue_count": residue_count,
        "contact_atom_count": atom_count,
        "min_heavy_atom_distance_angstrom": min_distance,
        "seq_sha256": effective_digest,
        "polymer_sequence": sequence,
        "binding_site_sequence": _binding_site_from_record(raw_record),
        "precheck_errors": precheck_errors,
        "raw": dict(raw_record),
    }


def normalize_w2_entry(
    raw_entry: Mapping[str, Any],
    manifest_entry: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize one W2 detail entry with fail-closed PB/structural fields."""

    pdb_id = _canonical_pdb_id(raw_entry.get("pdb_id"))
    if not pdb_id and manifest_entry is not None:
        pdb_id = _canonical_pdb_id(manifest_entry.get("pdb_id"))
    if not pdb_id:
        raise ValueError("W2 entry missing pdb_id")
    raw_pb_pass, raw_pb_reason = _extract_pb_pass(raw_entry)
    structural_pass, structural_reason = _extract_structural_pass(raw_entry)
    download_block = raw_entry.get("download")
    download_ok = (
        download_block.get("ok")
        if isinstance(download_block, Mapping)
        and isinstance(download_block.get("ok"), bool)
        else None
    )
    notes: list[str] = []
    if structural_pass is None:
        if raw_pb_pass:
            structural_pass_effective = True
            notes.append("structural_status_inferred_from_pb_pass")
        else:
            structural_pass_effective = False
    else:
        structural_pass_effective = bool(structural_pass)
    effective_pb_pass = bool(raw_pb_pass and structural_pass_effective)
    pb_reason = raw_pb_reason
    if download_ok is False:
        pb_reason = "download_failed"
    elif raw_pb_pass and not structural_pass_effective:
        pb_reason = structural_reason or "structural_not_pass"
    elif (
        not raw_pb_pass
        and structural_reason
        and str(structural_reason).startswith("structural_")
    ):
        pb_reason = structural_reason
    chain_records_raw = _iter_chain_records(raw_entry)
    chains: list[dict[str, Any]] = []
    for rec in chain_records_raw:
        chain_id = _chain_id_from_record(rec)
        seq = _sequence_from_record(rec)
        digest = _seq_sha_from_record(rec)
        computed = sequence_sha256(seq) if seq else None
        if digest and computed and digest != computed:
            notes.append(
                f"chain_seq_sha256_mismatch:"
                f"{chain_id if chain_id is not None else 'unknown'}"
            )
        chains.append(
            {
                "auth_asym_id": None if chain_id is None else str(chain_id),
                "polymer_sequence": seq,
                "seq_sha256": digest or computed,
                "raw": dict(rec),
            }
        )
    chain_by_id: dict[str, dict[str, Any]] = {}
    for chain in chains:
        cid = chain.get("auth_asym_id")
        if cid is not None and cid not in chain_by_id:
            chain_by_id[cid] = {
                "sequence": chain.get("polymer_sequence"),
                "seq_sha256": chain.get("seq_sha256"),
            }
    contact_records = [
        _normalize_contact_record(rec, chain_by_id)
        for rec in _iter_contact_records(raw_entry)
    ]
    site_sequences: list[str] = []
    for rec in contact_records:
        site = rec.get("binding_site_sequence")
        if site and site not in site_sequences:
            site_sequences.append(site)
    for key in (
        "binding_site_sequences",
        "site_sequences",
        "contact_site_sequences",
        "binding_site_sequence_by_chain",
        "site_sequences_by_chain",
        "binding_site_by_chain",
    ):
        container = raw_entry.get(key)
        if container is None:
            continue
        if isinstance(container, str):
            seq = normalize_sequence_text(container)
            if seq and seq not in site_sequences:
                site_sequences.append(seq)
        elif isinstance(container, Mapping):
            for chain_id, value in container.items():
                seq = (
                    normalize_sequence_text(value)
                    if isinstance(value, str)
                    else normalize_sequence_text(
                        (value or {}).get("sequence")
                    )
                    if isinstance(value, Mapping)
                    else None
                )
                if seq and seq not in site_sequences:
                    site_sequences.append(seq)
            for rec in contact_records:
                cid = rec.get("auth_asym_id")
                if cid in container and not rec.get("binding_site_sequence"):
                    value = container[cid]
                    seq = (
                        normalize_sequence_text(value)
                        if isinstance(value, str)
                        else normalize_sequence_text(
                            (value or {}).get("sequence")
                        )
                        if isinstance(value, Mapping)
                        else None
                    )
                    if seq:
                        rec["binding_site_sequence"] = seq
        elif isinstance(container, list):
            for item in container:
                if isinstance(item, str):
                    seq = normalize_sequence_text(item)
                    if seq and seq not in site_sequences:
                        site_sequences.append(seq)
                elif isinstance(item, Mapping):
                    seq = _binding_site_from_record(item)
                    if seq and seq not in site_sequences:
                        site_sequences.append(seq)
    if not site_sequences:
        single = _first_field(
            raw_entry,
            ("binding_site_sequence", "site_sequence"),
        )
        seq = normalize_sequence_text(single)
        if seq:
            site_sequences.append(seq)
    resolution = _first_field(raw_entry, ("resolution", "resolution_combined"))
    if resolution is None and manifest_entry is not None:
        resolution = manifest_entry.get("resolution")
    r_free = _first_field(raw_entry, ("r_free", "R_free"))
    if r_free is None and manifest_entry is not None:
        r_free = manifest_entry.get("r_free")
    chosen_ligand = raw_entry.get("chosen_ligand")
    if not isinstance(chosen_ligand, Mapping) and manifest_entry is not None:
        chosen_ligand = manifest_entry.get("chosen_ligand")
    return {
        "pdb_id": pdb_id,
        "j": (
            int(manifest_entry.get("j", -1))
            if manifest_entry is not None
            else -1
        ),
        "preliminary_cluster_id": (
            manifest_entry.get("preliminary_cluster_id")
            if manifest_entry is not None
            else raw_entry.get("preliminary_cluster_id")
        ),
        "preliminary_cluster_size": (
            manifest_entry.get("preliminary_cluster_size")
            if manifest_entry is not None
            else raw_entry.get("preliminary_cluster_size")
        ),
        "year": (
            manifest_entry.get("year")
            if manifest_entry is not None
            else raw_entry.get("year")
        ),
        "pb_pass": effective_pb_pass,
        "pb_reason": pb_reason,
        "download_ok": download_ok,
        "raw_pb_pass": raw_pb_pass,
        "structural_pass": structural_pass_effective,
        "structural_reason": structural_reason,
        "structural_status_present": structural_pass is not None,
        "chains": chains,
        "contacting_chains": contact_records,
        "binding_site_sequences": site_sequences,
        "resolution": resolution,
        "r_free": r_free,
        "chosen_ligand": dict(chosen_ligand or {}),
        "normalization_notes": sorted(set(notes)),
        "raw_entry": dict(raw_entry),
    }


def _w2_entries_container(raw: Mapping[str, Any]) -> tuple[Any, str]:
    for key in (
        "entries",
        "pdbs",
        "details",
        "structures",
        "results",
        "per_pdb",
    ):
        if key in raw and raw[key] is not None:
            return raw[key], key
    raise ValueError("W2 detail JSON missing entries container")


def _validate_w2_detail_completeness(
    entries: Sequence[Mapping[str, Any]],
) -> list[str]:
    """Mirror W2's strict completion validation for all 1,801 entries."""

    errors: list[str] = []
    for entry in entries:
        pdb_id = _canonical_pdb_id(entry.get("pdb_id"))
        download = entry.get("download")
        if not isinstance(download, Mapping) or not isinstance(
            download.get("ok"), bool
        ):
            errors.append(f"missing_or_invalid_download_record:{pdb_id}")
            continue
        download_ok = download.get("ok") is True
        cryst = entry.get("crystallography")
        pb = entry.get("posebusters")
        if not download_ok:
            if cryst is not None:
                errors.append(
                    f"download_failed_but_crystallography_present:{pdb_id}"
                )
            continue
        if not isinstance(cryst, Mapping):
            errors.append(f"missing_crystallography_record:{pdb_id}")
            continue
        cryst_status = cryst.get("status")
        if cryst_status == "pass":
            if not isinstance(pb, Mapping):
                errors.append(f"missing_posebusters_record:{pdb_id}")
                continue
            pb_status = pb.get("status")
            if pb_status not in ("pass", "reject"):
                errors.append(f"invalid_posebusters_status:{pdb_id}")
                continue
            declared_pb_pass = entry.get("pb_pass")
            if not isinstance(declared_pb_pass, bool):
                errors.append(f"missing_pb_pass_flag:{pdb_id}")
                continue
            if declared_pb_pass != (pb_status == "pass"):
                errors.append(f"pb_pass_flag_mismatch:{pdb_id}")
                continue
            if declared_pb_pass:
                contacts = entry.get("contacts")
                if not isinstance(contacts, Mapping):
                    errors.append(f"missing_contacts_record:{pdb_id}")
                    continue
                if not isinstance(
                    contacts.get("contacting_chains"), list
                ) or not isinstance(
                    contacts.get("all_polymer_chains"), list
                ):
                    errors.append(f"malformed_contacts_record:{pdb_id}")
        elif cryst_status == "reject":
            if pb is not None:
                errors.append(
                    f"crystallography_reject_has_posebusters:{pdb_id}"
                )
        else:
            errors.append(f"invalid_crystallography_status:{pdb_id}")
    return errors


def load_w2_detail(
    path: str | Path,
    manifest: Mapping[str, Any],
    *,
    require_completed_status: bool = True,
) -> dict[str, Any]:
    """Load and validate persistent W2 structural/PB detail (fail-closed)."""

    path = Path(path)
    if not path.is_file():
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: file absent: {path}"
        )
    try:
        raw = read_json(path)
    except Exception as exc:
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: unreadable JSON {path}: {exc}"
        ) from exc
    if not isinstance(raw, Mapping):
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: detail JSON root is not an object"
        )
    status = raw.get("status")
    status_norm = (
        str(status).strip().upper() if status is not None else None
    )
    complete_flag = raw.get("completed")
    if require_completed_status and status is not None:
        if status_norm not in {"COMPLETED", "COMPLETE"}:
            raise W2DetailNotReadyError(
                f"{_LOCK_ERROR_MESSAGE}: status={status!r}"
            )
    if (
        require_completed_status
        and status is None
        and complete_flag is not True
        and raw.get("n_entries") is None
    ):
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: missing completion status"
        )
    try:
        container, container_key = _w2_entries_container(raw)
    except ValueError as exc:
        raise W2DetailNotReadyError(f"{_LOCK_ERROR_MESSAGE}: {exc}") from exc
    if isinstance(container, Mapping):
        iterable = []
        for key, value in container.items():
            if not isinstance(value, Mapping):
                raise W2DetailNotReadyError(
                    f"{_LOCK_ERROR_MESSAGE}: entry {key} is not an object"
                )
            item = dict(value)
            item.setdefault("pdb_id", key)
            iterable.append(item)
    elif isinstance(container, list):
        iterable = list(container)
    else:
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: entries container must be list/dict"
        )
    manifest_entries = manifest["entries_by_pdb"]
    expected_count = int(manifest["n_entries"])
    n_declared = raw.get("n_entries")
    if n_declared is not None and int(n_declared) != expected_count:
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: n_entries={n_declared} != {expected_count}"
        )
    if len(iterable) != expected_count:
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: entry count {len(iterable)} != "
            f"{expected_count}"
        )
    if (
        raw.get("manifest_sha256") is not None
        and manifest.get("sha256") is not None
        and str(raw.get("manifest_sha256")) != str(manifest["sha256"])
    ):
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: manifest_sha256 mismatch "
            f"{raw.get('manifest_sha256')} != {manifest['sha256']}"
        )
    completeness_errors = _validate_w2_detail_completeness(iterable)
    if completeness_errors:
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: {len(completeness_errors)} incomplete "
            f"entries e.g. {completeness_errors[:5]}"
        )
    normalized_entries: dict[str, dict[str, Any]] = {}
    for raw_entry in iterable:
        if not isinstance(raw_entry, Mapping):
            raise W2DetailNotReadyError(
                f"{_LOCK_ERROR_MESSAGE}: entry is not an object"
            )
        pdb_id = _canonical_pdb_id(
            raw_entry.get("pdb_id") or raw_entry.get("rcsb_id")
        )
        if not pdb_id:
            raise W2DetailNotReadyError(
                f"{_LOCK_ERROR_MESSAGE}: entry missing pdb_id"
            )
        if pdb_id in normalized_entries:
            raise W2DetailNotReadyError(
                f"{_LOCK_ERROR_MESSAGE}: duplicate PDB {pdb_id}"
            )
        if pdb_id not in manifest_entries:
            raise W2DetailNotReadyError(
                f"{_LOCK_ERROR_MESSAGE}: unexpected PDB {pdb_id}"
            )
        normalized_entries[pdb_id] = normalize_w2_entry(
            raw_entry, manifest_entries[pdb_id]
        )
    missing = sorted(set(manifest_entries) - set(normalized_entries))
    if missing:
        raise W2DetailNotReadyError(
            f"{_LOCK_ERROR_MESSAGE}: missing {len(missing)} manifest PDB IDs "
            f"e.g. {missing[:5]}"
        )
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
        "schema_id": raw.get("schema_id"),
        "status": status,
        "status_normalized": status_norm,
        "n_entries": len(normalized_entries),
        "n_entries_declared": n_declared,
        "entries_container_key": container_key,
        "entries": normalized_entries,
        "raw_top_level_keys": sorted(str(k) for k in raw.keys()),
    }


# ---------------------------------------------------------------------------
# Frozen reference bundle loading
# ---------------------------------------------------------------------------


def load_option_a_sid_sequences(path: str | Path) -> dict[str, str]:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Option A sequence FASTA missing: {path}")
    return read_fasta_sequences(path)


def load_reference_bundle(
    paths: EnginePaths,
    *,
    enforce_frozen_counts: bool | None = None,
) -> dict[str, Any]:
    """Load strict/verified/protected reference sets and target metadata."""

    if enforce_frozen_counts is None:
        enforce_frozen_counts = bool(paths.enforce_frozen_scope_counts)
    for required in (
        paths.scope_sets,
        paths.ref_full_fasta,
        paths.ref_site_fasta,
        paths.ref_full_map,
        paths.ref_site_map,
        paths.protected_refs,
        paths.protected_full_fasta,
        paths.protected_site_fasta,
    ):
        if not Path(required).is_file():
            raise FileNotFoundError(f"frozen reference input missing: {required}")
    scope_raw = read_json(paths.scope_sets)
    scopes: dict[str, dict[str, Any]] = {}
    for scope in (SCOPE_STRICT, SCOPE_VERIFIED):
        block = scope_raw.get(scope)
        if not isinstance(block, Mapping):
            raise ValueError(f"scope {scope} missing from scope sets")
        entry = {
            "pdb_ids": set(str(v).lower() for v in block.get("pdb_ids") or []),
            "ligand_canonical_smiles": set(
                str(v) for v in block.get("ligand_canonical_smiles") or []
            ),
            "ligand_inchikeys": set(
                str(v) for v in block.get("ligand_inchikeys") or []
            ),
            "full_target_ids": set(
                str(v) for v in block.get("full_target_ids") or []
            ),
            "site_target_ids": set(
                str(v) for v in block.get("site_target_ids") or []
            ),
        }
        if enforce_frozen_counts:
            expected = FROZEN_SCOPE_COUNTS[scope]
            actual = {
                "pdb_ids": len(entry["pdb_ids"]),
                "ligand_canonical_smiles": len(
                    entry["ligand_canonical_smiles"]
                ),
                "ligand_inchikeys": len(entry["ligand_inchikeys"]),
                "full_target_sequence_rows": len(entry["full_target_ids"]),
                "site_target_sequence_rows": len(entry["site_target_ids"]),
            }
            if actual != expected:
                raise RuntimeError(
                    f"frozen scope count mismatch for {scope}: "
                    f"{actual} != {expected}"
                )
        if not all(
            entry[key]
            for key in (
                "pdb_ids",
                "ligand_canonical_smiles",
                "ligand_inchikeys",
                "full_target_ids",
                "site_target_ids",
            )
        ):
            raise RuntimeError(f"scope {scope} has an empty required set")
        scopes[scope] = entry

    ref_full = read_fasta_sequences(paths.ref_full_fasta)
    ref_site = read_fasta_sequences(paths.ref_site_fasta)
    ref_full_map_raw = read_json(paths.ref_full_map)
    ref_site_map_raw = read_json(paths.ref_site_map)
    if isinstance(ref_full_map_raw, Mapping):
        ref_full_map_list = list(ref_full_map_raw.values())
    else:
        ref_full_map_list = list(ref_full_map_raw)
    if isinstance(ref_site_map_raw, Mapping):
        ref_site_map_list = list(ref_site_map_raw.values())
    else:
        ref_site_map_list = list(ref_site_map_raw)
    ref_full_map = {str(r["id"]): dict(r) for r in ref_full_map_list}
    ref_site_map = {str(r["id"]): dict(r) for r in ref_site_map_list}
    if set(ref_full_map) != set(ref_full):
        raise RuntimeError("ref_full.fasta vs ref_full_map mismatch")
    if set(ref_site_map) != set(ref_site):
        raise RuntimeError("ref_site.fasta vs ref_site_map mismatch")
    for rid, meta in ref_full_map.items():
        digest = str(meta.get("seq_sha256") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise RuntimeError(f"invalid ref_full seq_sha256 for {rid}")
        if digest != sequence_sha256(ref_full[rid]):
            raise RuntimeError(f"ref_full seq_sha256 mismatch for {rid}")
    for scope in (SCOPE_STRICT, SCOPE_VERIFIED):
        if not scopes[scope]["full_target_ids"] <= set(ref_full):
            raise RuntimeError(
                f"{scope} full_target_ids not subset of ref_full.fasta"
            )
        if not scopes[scope]["site_target_ids"] <= set(ref_site):
            raise RuntimeError(
                f"{scope} site_target_ids not subset of ref_site.fasta"
            )
    protected_full = read_fasta_sequences(paths.protected_full_fasta)
    protected_site = read_fasta_sequences(paths.protected_site_fasta)
    protected_refs = read_json(paths.protected_refs)
    full_sources = dict(protected_refs.get("full_target_sources") or {})
    site_sources = dict(protected_refs.get("site_target_sources") or {})
    if set(protected_full) != set(full_sources):
        raise RuntimeError("protected_full_targets vs sources mismatch")
    if set(protected_site) != set(site_sources):
        raise RuntimeError("protected_site_targets vs sources mismatch")
    prior_g4_ids = {
        tid for tid, src in full_sources.items() if src == "prior_g4"
    }
    if prior_g4_ids != set(ref_full):
        raise RuntimeError("protected_full prior_g4 IDs != ref_full")
    for tid in ref_full:
        if protected_full[tid] != ref_full[tid]:
            raise RuntimeError(
                f"protected_full prior_g4 sequence mismatch: {tid}"
            )
    # Build combined protected scope sets.
    sets_by_source = protected_refs.get("reference_ligand_sets_by_source") or {}
    combined_smiles = set(
        protected_refs.get("reference_ligand_smiles") or []
    ) | set(sets_by_source.get("prior_g4_smiles") or []) | set(
        sets_by_source.get("existing772_smiles") or []
    ) | set(sets_by_source.get("priority313_smiles") or [])
    combined_ik = set(
        protected_refs.get("reference_ligand_inchikeys") or []
    ) | set(sets_by_source.get("prior_g4_inchikeys") or []) | set(
        sets_by_source.get("existing772_inchikeys") or []
    ) | set(sets_by_source.get("priority313_inchikeys") or [])
    combined_pdb = set(
        str(v).lower() for v in protected_refs.get("reference_pdb_ids") or []
    )
    pdb_by_source = protected_refs.get("reference_pdb_ids_by_source") or {}
    combined_pdb |= set(
        str(v).lower() for v in pdb_by_source.get("prior_g4_lower") or []
    )
    combined_pdb |= set(
        str(v).lower() for v in pdb_by_source.get("existing772_lower") or []
    )
    combined_pdb |= set(
        str(v).lower() for v in pdb_by_source.get("priority313_lower") or []
    )
    if not combined_smiles:
        combined_smiles = set(scopes[SCOPE_STRICT]["ligand_canonical_smiles"])
    if not combined_ik:
        combined_ik = set(scopes[SCOPE_STRICT]["ligand_inchikeys"])
    if not combined_pdb:
        combined_pdb = set(scopes[SCOPE_STRICT]["pdb_ids"])
    scopes[SCOPE_COMBINED] = {
        "pdb_ids": combined_pdb,
        "ligand_canonical_smiles": combined_smiles,
        "ligand_inchikeys": combined_ik,
        "full_target_ids": set(protected_full),
        "site_target_ids": set(protected_site),
    }
    ref_seq_by_hash: dict[str, str] = {}
    ref_hash_meta: dict[str, dict[str, Any]] = {}

    def _register_ref(sequence: str) -> str:
        seq = normalize_sequence_text(sequence)
        if not seq:
            raise RuntimeError("empty reference sequence")
        digest = sequence_sha256(seq)
        if digest not in ref_seq_by_hash:
            ref_seq_by_hash[digest] = seq
            ref_hash_meta[digest] = {
                "seq_sha256": digest,
                "length": len(seq),
                "in_strict_full": False,
                "in_verified_full": False,
                "in_combined_full": False,
                "in_strict_site": False,
                "in_verified_site": False,
                "in_protected_site": False,
                "in_ref_site": False,
                "ref_types": set(),
                "sources": set(),
            }
        return digest

    strict_full_hashes: set[str] = set()
    verified_full_hashes: set[str] = set()
    combined_full_hashes: set[str] = set()
    for rid in sorted(scopes[SCOPE_STRICT]["full_target_ids"]):
        digest = _register_ref(ref_full[rid])
        strict_full_hashes.add(digest)
        ref_hash_meta[digest]["in_strict_full"] = True
        ref_hash_meta[digest]["sources"].add(
            full_sources.get(rid, "unknown")
        )
    for rid in sorted(scopes[SCOPE_VERIFIED]["full_target_ids"]):
        digest = _register_ref(ref_full[rid])
        verified_full_hashes.add(digest)
        ref_hash_meta[digest]["in_verified_full"] = True
        ref_hash_meta[digest]["sources"].add(
            full_sources.get(rid, "unknown")
        )
    for rid in sorted(protected_full):
        digest = _register_ref(protected_full[rid])
        combined_full_hashes.add(digest)
        ref_hash_meta[digest]["in_combined_full"] = True
        ref_hash_meta[digest]["sources"].add(
            full_sources.get(rid, "unknown")
        )
    strict_site_hashes: set[str] = set()
    verified_site_hashes: set[str] = set()
    protected_site_hashes: set[str] = set()
    site_target_entries: list[dict[str, Any]] = []
    verified_site_orig_ids = set(scopes[SCOPE_VERIFIED]["site_target_ids"])
    for rid in sorted(scopes[SCOPE_STRICT]["site_target_ids"]):
        digest = _register_ref(ref_site[rid])
        strict_site_hashes.add(digest)
        meta = ref_hash_meta[digest]
        meta["in_strict_site"] = True
        meta["in_ref_site"] = True
        ref_map_entry = ref_site_map.get(rid, {})
        ref_type = str(ref_map_entry.get("ref_type") or "")
        meta["ref_types"].add(ref_type)
        source = (
            "prior_g4_crystal_site_le5A"
            if ref_type == "crystal_site_le5A"
            else "prior_g4_full_chain_fallback"
        )
        meta["sources"].add(source)
        site_target_entries.append(
            {
                "orig_id": rid,
                "seq_sha256": digest,
                "source": source,
                "ref_type": ref_type,
                "is_fallback": ref_type != "crystal_site_le5A",
                "in_strict_scope": True,
                "in_verified_scope": rid in verified_site_orig_ids,
            }
        )
    for rid in sorted(scopes[SCOPE_VERIFIED]["site_target_ids"]):
        digest = _register_ref(ref_site[rid])
        verified_site_hashes.add(digest)
        meta = ref_hash_meta[digest]
        meta["in_verified_site"] = True
        meta["in_ref_site"] = True
    for rid in sorted(protected_site):
        digest = _register_ref(protected_site[rid])
        protected_site_hashes.add(digest)
        meta = ref_hash_meta[digest]
        meta["in_protected_site"] = True
        source = site_sources.get(rid, "unknown")
        meta["sources"].add(source)
        ref_type = (
            "crystal_site_le5A"
            if "crystal_site_le5A" in source
            else "full_chain_fallback"
        )
        meta["ref_types"].add(ref_type)
        if rid not in ref_site_map:
            site_target_entries.append(
                {
                    "orig_id": rid,
                    "seq_sha256": digest,
                    "source": source,
                    "ref_type": ref_type,
                    "is_fallback": ref_type != "crystal_site_le5A",
                    "in_strict_scope": False,
                    "in_verified_scope": False,
                }
            )
    site_target_entries.sort(key=lambda item: item["orig_id"])
    for meta in ref_hash_meta.values():
        meta["ref_types"] = sorted(meta["ref_types"])
        meta["sources"] = sorted(meta["sources"])
    scopes[SCOPE_STRICT]["full_target_hashes"] = strict_full_hashes
    scopes[SCOPE_VERIFIED]["full_target_hashes"] = verified_full_hashes
    scopes[SCOPE_COMBINED]["full_target_hashes"] = combined_full_hashes
    scopes[SCOPE_STRICT]["site_target_hashes"] = strict_site_hashes
    scopes[SCOPE_VERIFIED]["site_target_hashes"] = verified_site_hashes
    scopes[SCOPE_COMBINED]["site_target_hashes"] = protected_site_hashes
    return {
        "scopes": scopes,
        "scope_sets_path": str(paths.scope_sets),
        "scope_sets_sha256": sha256_file(paths.scope_sets),
        "ref_full_fasta_path": str(paths.ref_full_fasta),
        "ref_full_fasta_sha256": sha256_file(paths.ref_full_fasta),
        "ref_site_fasta_path": str(paths.ref_site_fasta),
        "ref_site_fasta_sha256": sha256_file(paths.ref_site_fasta),
        "ref_full_map_path": str(paths.ref_full_map),
        "ref_full_map_sha256": sha256_file(paths.ref_full_map),
        "ref_site_map_path": str(paths.ref_site_map),
        "ref_site_map_sha256": sha256_file(paths.ref_site_map),
        "protected_refs_path": str(paths.protected_refs),
        "protected_refs_sha256": sha256_file(paths.protected_refs),
        "protected_full_fasta_path": str(paths.protected_full_fasta),
        "protected_full_fasta_sha256": sha256_file(paths.protected_full_fasta),
        "protected_site_fasta_path": str(paths.protected_site_fasta),
        "protected_site_fasta_sha256": sha256_file(paths.protected_site_fasta),
        "ref_full_fasta": ref_full,
        "ref_site_fasta": ref_site,
        "protected_full_fasta": protected_full,
        "protected_site_fasta": protected_site,
        "ref_full_map": ref_full_map,
        "ref_site_map": ref_site_map,
        "full_sources": full_sources,
        "site_sources": site_sources,
        "site_target_entries": site_target_entries,
        "ref_seq_by_hash": ref_seq_by_hash,
        "ref_hash_meta": ref_hash_meta,
        "counts": {
            "strict_full_target_ids": len(scopes[SCOPE_STRICT]["full_target_ids"]),
            "verified_full_target_ids": len(
                scopes[SCOPE_VERIFIED]["full_target_ids"]
            ),
            "protected_full_target_ids": len(protected_full),
            "protected_site_target_rows": len(protected_site),
            "protected_site_true_crystal_rows": sum(
                1 for item in site_target_entries if not item["is_fallback"]
            ),
            "protected_site_fallback_rows": sum(
                1 for item in site_target_entries if item["is_fallback"]
            ),
            "ref_full_sequences": len(ref_full),
            "ref_site_sequences": len(ref_site),
            "ref_unique_sequence_hashes": len(ref_seq_by_hash),
            "strict_ligand_smiles": len(
                scopes[SCOPE_STRICT]["ligand_canonical_smiles"]
            ),
            "verified_ligand_smiles": len(
                scopes[SCOPE_VERIFIED]["ligand_canonical_smiles"]
            ),
            "combined_ligand_smiles": len(
                scopes[SCOPE_COMBINED]["ligand_canonical_smiles"]
            ),
            "combined_ligand_inchikeys": len(
                scopes[SCOPE_COMBINED]["ligand_inchikeys"]
            ),
            "combined_pdb_ids": len(scopes[SCOPE_COMBINED]["pdb_ids"]),
        },
    }


# ---------------------------------------------------------------------------
# Provenance-bound MMseqs2 easy-search runner (v2_provenance_bound)
# ---------------------------------------------------------------------------


def _normalize_search_params(params: Mapping[str, Any]) -> dict[str, Any]:
    required = (
        "min_seq_id",
        "coverage",
        "cov_mode",
        "sensitivity",
        "max_seqs",
        "evalue",
        "format_output",
        "threads",
    )
    for key in required:
        if key not in params:
            raise ValueError(f"MMseqs2 params missing required key: {key}")
    normalized: dict[str, Any] = {}
    for key, value in params.items():
        if isinstance(value, bool):
            normalized[str(key)] = bool(value)
        elif isinstance(value, float):
            normalized[str(key)] = float(value)
        elif isinstance(value, int):
            normalized[str(key)] = int(value)
        elif isinstance(value, str):
            normalized[str(key)] = value
        elif value is None:
            normalized[str(key)] = None
        else:
            raise TypeError(
                f"unsupported MMseqs2 param type for {key}: {type(value)}"
            )
    threads = normalized["threads"]
    if not isinstance(threads, int) or threads < 1 or threads > MAX_MMSEQS_THREADS:
        raise ValueError(
            f"threads_out_of_polite_range: {threads} (max {MAX_MMSEQS_THREADS})"
        )
    if not str(normalized.get("format_output") or "").strip():
        raise ValueError("MMseqs2 params format_output must be non-empty")
    return json.loads(json.dumps(normalized, sort_keys=True))


def compute_provenance_binding(
    query_fasta: str | Path,
    target_fasta: str | Path,
    params: Mapping[str, Any],
    *,
    mmseqs_binary: str | Path | None = None,
    expected_binary_sha256: str | None = None,
) -> dict[str, Any]:
    """Build the v2_provenance_bound binding with non-empty FASTA guards."""

    query_info = inspect_fasta(query_fasta)
    target_info = inspect_fasta(target_fasta)
    binary = Path(mmseqs_binary if mmseqs_binary is not None else MMSEQS_BINARY)
    expected_sha = (
        expected_binary_sha256
        if expected_binary_sha256 is not None
        else MMSEQS_BINARY_SHA256_EXPECTED
    )
    if not binary.is_file():
        raise RuntimeError(f"MMseqs2 binary missing: {binary}")
    binary_sha = sha256_file(binary)
    if binary_sha != expected_sha:
        raise RuntimeError(
            f"MMseqs2 binary sha256 mismatch: {binary_sha} != {expected_sha}"
        )
    normalized_params = _normalize_search_params(params)
    binding: dict[str, Any] = {
        "schema": PROVENANCE_SCHEMA,
        "query_fasta_path": str(Path(query_fasta)),
        "query_fasta_sha256": query_info["sha256"],
        "query_fasta_records": query_info["records"],
        "query_fasta_bases": query_info["bases"],
        "target_fasta_path": str(Path(target_fasta)),
        "target_fasta_sha256": target_info["sha256"],
        "target_fasta_records": target_info["records"],
        "target_fasta_bases": target_info["bases"],
        "mmseqs_binary": str(binary),
        "mmseqs_binary_sha256": binary_sha,
        "mmseqs_release": MMSEQS_RELEASE,
        "params": normalized_params,
    }
    binding["binding_sha256"] = sha256_text(
        json.dumps(binding, sort_keys=True, separators=(",", ":"))
    )
    return binding


def build_mmseqs_command(
    query_fasta: str | Path,
    target_fasta: str | Path,
    output_tsv: str | Path,
    tmp_dir: str | Path,
    params: Mapping[str, Any],
    *,
    mmseqs_binary: str | Path | None = None,
) -> list[str]:
    normalized = _normalize_search_params(params)
    binary = str(
        Path(mmseqs_binary if mmseqs_binary is not None else MMSEQS_BINARY)
    )
    command = [
        binary,
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(output_tsv),
        str(tmp_dir),
        "--min-seq-id",
        str(normalized["min_seq_id"]),
        "-c",
        str(normalized["coverage"]),
        "--cov-mode",
        str(normalized["cov_mode"]),
        "-s",
        str(normalized["sensitivity"]),
        "--max-seqs",
        str(normalized["max_seqs"]),
        "-e",
        str(normalized["evalue"]),
    ]
    if (
        int(normalized.get("add_self_matches") or 0) == 1
        and Path(query_fasta).resolve() == Path(target_fasta).resolve()
    ):
        command += ["--add-self-matches", "1"]
    if normalized.get("seq_id_mode") is not None:
        command += ["--seq-id-mode", str(normalized["seq_id_mode"])]
    command += [
        "--format-output",
        str(normalized["format_output"]),
        "--threads",
        str(int(normalized["threads"])),
    ]
    return command


def validate_provenance_cache(
    meta_path: str | Path,
    output_path: str | Path,
    expected_binding: Mapping[str, Any],
) -> tuple[bool, str]:
    meta_path = Path(meta_path)
    output_path = Path(output_path)
    if not meta_path.is_file():
        return False, "meta_missing"
    if not output_path.is_file() or output_path.stat().st_size < 0:
        return False, "output_missing"
    try:
        meta = read_json(meta_path)
    except Exception:
        return False, "meta_unreadable"
    if not isinstance(meta, Mapping):
        return False, "meta_not_mapping"
    if meta.get("schema") != PROVENANCE_SCHEMA:
        return False, "schema_mismatch"
    provenance = meta.get("provenance") or {}
    if not isinstance(provenance, Mapping):
        return False, "provenance_missing"
    if provenance.get("schema") != PROVENANCE_SCHEMA:
        return False, "provenance_schema_mismatch"
    if provenance.get("binding_sha256") != expected_binding.get(
        "binding_sha256"
    ):
        return False, "binding_sha256_mismatch"
    for key in (
        "query_fasta_sha256",
        "query_fasta_records",
        "query_fasta_bases",
        "target_fasta_sha256",
        "target_fasta_records",
        "target_fasta_bases",
        "mmseqs_binary_sha256",
        "mmseqs_release",
        "params",
    ):
        if provenance.get(key) != expected_binding.get(key):
            return False, f"{key}_mismatch"
    if meta.get("output_sha256") != sha256_file(output_path):
        return False, "output_sha256_mismatch"
    return True, "cache_hit"


def _count_nonempty_lines(path: Path) -> int:
    with path.open(encoding="utf-8", errors="replace") as handle:
        return sum(1 for line in handle if line.strip())


def run_provenance_bound_search(
    query_fasta: str | Path,
    target_fasta: str | Path,
    output_tsv: str | Path,
    meta_path: str | Path,
    tmp_dir: str | Path,
    params: Mapping[str, Any],
    *,
    force: bool = False,
    mmseqs_binary: str | Path | None = None,
    expected_binary_sha256: str | None = None,
    command_runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run/reuse a provenance-bound MMseqs2 easy-search with fail-closed cache."""

    query_fasta = Path(query_fasta)
    target_fasta = Path(target_fasta)
    output_tsv = Path(output_tsv)
    meta_path = Path(meta_path)
    tmp_dir = Path(tmp_dir)
    binary = Path(mmseqs_binary if mmseqs_binary is not None else MMSEQS_BINARY)
    expected_sha = (
        expected_binary_sha256
        if expected_binary_sha256 is not None
        else MMSEQS_BINARY_SHA256_EXPECTED
    )
    binding = compute_provenance_binding(
        query_fasta,
        target_fasta,
        params,
        mmseqs_binary=binary,
        expected_binary_sha256=expected_sha,
    )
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
    tmp_dir.parent.mkdir(parents=True, exist_ok=True)
    command = build_mmseqs_command(
        query_fasta,
        target_fasta,
        output_tsv,
        tmp_dir,
        params,
        mmseqs_binary=binary,
    )
    env = dict(os.environ)
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["MKL_NUM_THREADS"] = "1"
    runner = command_runner or (
        lambda cmd, env_map: subprocess.run(
            cmd, capture_output=True, text=True, check=False, env=env_map
        )
    )
    t0 = time.time()
    proc = runner(command, env)
    elapsed = round(time.time() - t0, 3)
    returncode = int(getattr(proc, "returncode", 1))
    stderr = str(getattr(proc, "stderr", "") or "")
    if returncode != 0 or not output_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 easy-search failed rc={returncode}: {stderr[-1200:]}"
        )
    rows = _count_nonempty_lines(output_tsv)
    meta = {
        "schema": PROVENANCE_SCHEMA,
        "provenance": binding,
        "command": command,
        "returncode": returncode,
        "elapsed_sec": elapsed,
        "rows": rows,
        "output_path": str(output_tsv),
        "output_sha256": sha256_file(output_tsv),
        "stderr_tail": stderr[-500:],
        "cache_hit": False,
        "cache_reason": cache_status["cache_reason"],
    }
    write_json_atomic(meta_path, meta)
    return meta


# ---------------------------------------------------------------------------
# MMseqs2 parsing and hit predicates
# ---------------------------------------------------------------------------


def parse_span_output(
    path: str | Path,
    *,
    columns: Sequence[str] = SPAN_COLUMNS,
    core: Any | None = None,
) -> list[dict[str, Any]]:
    core = core or load_core_module()
    return core.parse_mmseqs_file(
        path, columns=tuple(columns), strict=True
    )


def compute_span_geometry(hit: Mapping[str, Any]) -> dict[str, Any]:
    """Compute exact aligned-span coverage ``(end-start+1)/length``."""

    out: dict[str, Any] = {
        "valid": False,
        "fident": None,
        "alnlen": None,
        "qlen": None,
        "tlen": None,
        "qstart": None,
        "qend": None,
        "tstart": None,
        "tend": None,
        "query_span": None,
        "target_span": None,
        "query_span_coverage": None,
        "target_span_coverage": None,
        "rule_span_b": False,
        "rule_span_a": False,
        "rule_local_strict": False,
    }
    try:
        fident = float(hit.get("fident"))
        alnlen = int(hit.get("alnlen"))
        qlen = int(hit.get("qlen"))
        tlen = int(hit.get("tlen"))
        qstart = int(hit.get("qstart"))
        qend = int(hit.get("qend"))
        tstart = int(hit.get("tstart"))
        tend = int(hit.get("tend"))
    except (TypeError, ValueError):
        return out
    if not math.isfinite(fident) or fident < 0.0:
        return out
    if qlen <= 0 or tlen <= 0 or alnlen < 0:
        return out
    if min(qstart, qend, tstart, tend) <= 0:
        return out
    qspan = abs(qend - qstart) + 1
    tspan = abs(tend - tstart) + 1
    if qspan > qlen or tspan > tlen:
        return out
    qcov = qspan / float(qlen)
    tcov = tspan / float(tlen)
    span_b = bool(
        fident >= FULL_CHAIN_MIN_FIDENT
        and min(qcov, tcov) >= FULL_CHAIN_MIN_COVERAGE
    )
    span_a = bool(
        fident >= FULL_CHAIN_MIN_FIDENT
        and max(qcov, tcov) >= FULL_CHAIN_MIN_COVERAGE
    )
    local = bool(fident >= FULL_CHAIN_MIN_FIDENT)
    out.update(
        {
            "valid": True,
            "fident": fident,
            "alnlen": alnlen,
            "qlen": qlen,
            "tlen": tlen,
            "qstart": qstart,
            "qend": qend,
            "tstart": tstart,
            "tend": tend,
            "query_span": qspan,
            "target_span": tspan,
            "query_span_coverage": qcov,
            "target_span_coverage": tcov,
            "rule_span_b": span_b,
            "rule_span_a": span_a,
            "rule_local_strict": local,
        }
    )
    return out


def evaluate_span_hit(
    hit: Mapping[str, Any],
    *,
    min_fident: float = FULL_CHAIN_MIN_FIDENT,
    min_cov: float = FULL_CHAIN_MIN_COVERAGE,
) -> dict[str, bool]:
    geometry = compute_span_geometry(hit)
    if not geometry["valid"]:
        return {
            RULE_SPAN_B: False,
            RULE_SPAN_A: False,
            RULE_LOCAL: False,
        }
    fident = float(geometry["fident"])
    qcov = float(geometry["query_span_coverage"])
    tcov = float(geometry["target_span_coverage"])
    local = fident >= float(min_fident)
    return {
        RULE_SPAN_B: bool(
            local and min(qcov, tcov) >= float(min_cov)
        ),
        RULE_SPAN_A: bool(
            local and max(qcov, tcov) >= float(min_cov)
        ),
        RULE_LOCAL: bool(local),
    }


def parse_site_gapped_output(
    path: str | Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse qaln/taln rows with exact gapped-identity validation.

    Gapped identity is ``identical non-gap columns / alnlen``; any malformed
    row, column count mismatch, or ``len(qaln) != len(taln) != alnlen`` fails
    closed by raising ``ValueError``.
    """

    hits: list[dict[str, Any]] = []
    rows_checked = 0
    header_skipped = 0
    max_abs_diff = 0.0
    gapped_values: list[float] = []
    fident_pos = 0
    gapped_pos = 0
    flips = 0
    min_identity = None
    max_identity = None
    with Path(path).open(encoding="utf-8", errors="replace") as handle:
        for line_index, raw_line in enumerate(handle, start=1):
            line = raw_line.rstrip("\r\n")
            if not line.strip():
                continue
            parts = line.split("\t")
            if (
                header_skipped == 0
                and len(parts) >= 2
                and parts[0].strip().lower() == "query"
                and parts[1].strip().lower() == "target"
            ):
                header_skipped = 1
                continue
            if len(parts) != len(SITE_GAPPED_COLUMNS):
                raise ValueError(
                    f"site gapped row {line_index}: expected "
                    f"{len(SITE_GAPPED_COLUMNS)} columns, got {len(parts)}"
                )
            query = parts[0].strip()
            target = parts[1].strip()
            if not query or not target:
                raise ValueError(
                    f"site gapped row {line_index}: empty query/target"
                )
            try:
                fident = float(parts[2])
                alnlen = int(parts[3])
                qlen = int(parts[4])
                tlen = int(parts[5])
                qstart = int(parts[6])
                qend = int(parts[7])
                tstart = int(parts[8])
                tend = int(parts[9])
                evalue = float(parts[10])
                bits = float(parts[11])
            except ValueError as exc:
                raise ValueError(
                    f"site gapped row {line_index}: unparseable numeric field"
                ) from exc
            qaln = parts[12].strip()
            taln = parts[13].strip()
            if alnlen <= 0:
                raise ValueError(
                    f"site gapped row {line_index}: non-positive alnlen"
                )
            if len(qaln) != alnlen or len(taln) != alnlen:
                raise ValueError(
                    f"site gapped row {line_index}: qaln/taln length "
                    f"invariant failure qaln={len(qaln)} taln={len(taln)} "
                    f"alnlen={alnlen}"
                )
            matches = sum(
                1 for a, b in zip(qaln, taln) if a == b and a != "-"
            )
            gapped_identity = matches / float(alnlen)
            rows_checked += 1
            gapped_values.append(gapped_identity)
            max_abs_diff = max(max_abs_diff, abs(gapped_identity - fident))
            if fident >= BINDING_SITE_MIN_IDENTITY:
                fident_pos += 1
            if gapped_identity >= BINDING_SITE_MIN_IDENTITY:
                gapped_pos += 1
            if (fident >= BINDING_SITE_MIN_IDENTITY) != (
                gapped_identity >= BINDING_SITE_MIN_IDENTITY
            ):
                flips += 1
            min_identity = (
                gapped_identity
                if min_identity is None
                else min(min_identity, gapped_identity)
            )
            max_identity = (
                gapped_identity
                if max_identity is None
                else max(max_identity, gapped_identity)
            )
            geometry_hit = {
                "query": query,
                "target": target,
                "fident": fident,
                "alnlen": alnlen,
                "qlen": qlen,
                "tlen": tlen,
                "qstart": qstart,
                "qend": qend,
                "tstart": tstart,
                "tend": tend,
                "evalue": evalue,
                "bits": bits,
            }
            geometry = compute_span_geometry(geometry_hit)
            hits.append(
                {
                    **geometry_hit,
                    "qaln": qaln,
                    "taln": taln,
                    "identical_nongap_columns": matches,
                    "gapped_identity": gapped_identity,
                    "rule_binding_site_reject": bool(
                        gapped_identity >= BINDING_SITE_MIN_IDENTITY
                    ),
                    "query_span_coverage": geometry["query_span_coverage"],
                    "target_span_coverage": geometry["target_span_coverage"],
                }
            )
    validation = {
        "rows_checked": rows_checked,
        "parsed_rows": len(hits),
        "header_skipped": header_skipped,
        "qaln_taln_length_invariant_failures": 0,
        "max_abs_diff_mmseqs_fident_vs_gapped_identity": max_abs_diff,
        "threshold_0.40_fident_positive_rows": fident_pos,
        "threshold_0.40_gapped_identity_positive_rows": gapped_pos,
        "threshold_0.40_classification_flips": flips,
        "min_gapped_identity": min_identity,
        "max_gapped_identity": max_identity,
        "gapped_identity_definition": (
            "exact identical non-gap columns in qaln/taln / alnlen "
            "(qaln/taln length must equal MMseqs alnlen)"
        ),
    }
    return hits, validation


# ---------------------------------------------------------------------------
# Span B connected components / deterministic cluster IDs
# ---------------------------------------------------------------------------


def build_span_b_components(
    node_hashes: Iterable[str],
    edge_pairs: Iterable[tuple[str, str]],
    reference_hashes: Iterable[str],
) -> dict[str, Any]:
    """Build deterministic Span B connected components over sequence hashes."""

    nodes = sorted({str(h) for h in node_hashes if str(h)})
    refs = {str(h) for h in reference_hashes if str(h)}
    parent: dict[str, str] = {node: node for node in nodes}
    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        if a not in parent:
            parent[a] = a
        if b not in parent:
            parent[b] = b
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if ra < rb:
            parent[rb] = ra
        else:
            parent[ra] = rb

    edge_count = 0
    for a, b in edge_pairs:
        a = str(a)
        b = str(b)
        if not a or not b or a == b:
            continue
        union(a, b)
        edge_count += 1
    members: dict[str, list[str]] = collections.defaultdict(list)
    for node in sorted(parent):
        members[find(node)].append(node)
    seq_to_cluster: dict[str, dict[str, Any]] = {}
    cluster_info: dict[str, dict[str, Any]] = {}
    for root in sorted(members):
        component_members = sorted(members[root])
        cluster_id = sha256_text("\n".join(component_members))
        ref_members = sorted(set(component_members) & refs)
        info = {
            "cluster_id": cluster_id,
            "member_hashes": component_members,
            "member_count": len(component_members),
            "reference_linked": bool(ref_members),
            "reference_member_hashes": ref_members,
            "reference_member_count": len(ref_members),
        }
        cluster_info[cluster_id] = info
        for node in component_members:
            seq_to_cluster[node] = {
                "cluster_id": cluster_id,
                "reference_linked": info["reference_linked"],
                "reference_member_hashes": ref_members,
            }
    return {
        "nodes": nodes,
        "reference_nodes": sorted(refs),
        "edge_count": edge_count,
        "component_count": len(cluster_info),
        "reference_linked_component_count": sum(
            1 for item in cluster_info.values() if item["reference_linked"]
        ),
        "seq_to_cluster": seq_to_cluster,
        "clusters": cluster_info,
    }


# ---------------------------------------------------------------------------
# Candidate sequence universe construction
# ---------------------------------------------------------------------------


def build_candidate_sequence_universe(
    w2_detail: Mapping[str, Any],
    manifest: Mapping[str, Any],
    sid_sequences: Mapping[str, str],
) -> dict[str, Any]:
    """Resolve candidate polymer-chain sequences from W2 + manifest metadata."""

    manifest_entries = manifest["entries_by_pdb"]
    w2_entries = w2_detail["entries"]
    metadata_seq_by_hash: dict[str, str] = {}
    metadata_hashes_by_pdb: dict[str, list[str]] = {}
    for pdb_id, entry in manifest_entries.items():
        hashes: list[str] = []
        for sid in entry["sequences"]:
            normalized = normalize_sequence_text(sid_sequences.get(str(sid)))
            if not normalized:
                raise ValueError(
                    f"Unresolved manifest sequence for {pdb_id}: {sid}"
                )
            digest = sequence_sha256(normalized)
            metadata_seq_by_hash[digest] = normalized
            if digest not in hashes:
                hashes.append(digest)
        metadata_hashes_by_pdb[pdb_id] = hashes
    seq_text_by_hash: dict[str, str] = dict(metadata_seq_by_hash)
    w2_chain_records_by_pdb: dict[str, list[dict[str, Any]]] = {}
    unresolved_chain_hashes_by_pdb: dict[str, list[str]] = {}
    for pdb_id, normalized in w2_entries.items():
        chains: list[dict[str, Any]] = []
        unresolved: list[str] = []
        for chain in normalized.get("chains") or []:
            seq = normalize_sequence_text(chain.get("polymer_sequence"))
            digest = str(chain.get("seq_sha256") or "").strip().lower()
            if seq:
                computed = sequence_sha256(seq)
                if digest and digest != computed:
                    unresolved.append(f"mismatch:{digest}")
                digest = computed
                seq_text_by_hash[digest] = seq
            elif digest and digest in seq_text_by_hash:
                seq = seq_text_by_hash[digest]
            elif digest:
                unresolved.append(digest)
            if digest:
                chains.append(
                    {
                        "auth_asym_id": chain.get("auth_asym_id"),
                        "seq_sha256": digest,
                        "polymer_sequence": seq,
                        "source": "w2_all_polymer_chains",
                    }
                )
        for record in normalized.get("contacting_chains") or []:
            seq = normalize_sequence_text(record.get("polymer_sequence"))
            digest = str(record.get("seq_sha256") or "").strip().lower()
            if seq:
                computed = sequence_sha256(seq)
                if digest and digest != computed:
                    unresolved.append(f"mismatch:{digest}")
                digest = computed
                seq_text_by_hash[digest] = seq
            elif digest and digest in seq_text_by_hash:
                seq = seq_text_by_hash[digest]
            elif digest:
                unresolved.append(digest)
            if digest:
                chains.append(
                    {
                        "auth_asym_id": record.get("auth_asym_id"),
                        "seq_sha256": digest,
                        "polymer_sequence": seq,
                        "source": "w2_contacting_chains",
                    }
                )
        w2_chain_records_by_pdb[pdb_id] = chains
        if unresolved:
            unresolved_chain_hashes_by_pdb[pdb_id] = sorted(set(unresolved))
    # Resolve any remaining unresolved digests from metadata map (one pass).
    for pdb_id, unresolved in list(unresolved_chain_hashes_by_pdb.items()):
        still: list[str] = []
        chains = w2_chain_records_by_pdb.get(pdb_id) or []
        for token in unresolved:
            if token.startswith("mismatch:"):
                still.append(token)
                continue
            seq = seq_text_by_hash.get(token)
            if seq:
                for chain in chains:
                    if chain.get("seq_sha256") == token and not chain.get(
                        "polymer_sequence"
                    ):
                        chain["polymer_sequence"] = seq
            else:
                still.append(token)
        if still:
            unresolved_chain_hashes_by_pdb[pdb_id] = sorted(set(still))
        else:
            unresolved_chain_hashes_by_pdb.pop(pdb_id, None)
    # Per-PB-passing structure screening chain hashes (union fail-closed:
    # W2 all polymer chains + contacting chains + manifest metadata hashes).
    screening_hashes_by_pdb: dict[str, list[str]] = {}
    screening_chains_by_pdb: dict[str, list[dict[str, Any]]] = {}
    for pdb_id, normalized in sorted(w2_entries.items()):
        if not normalized.get("pb_pass"):
            continue
        by_hash: dict[str, dict[str, Any]] = {}
        for rec in w2_chain_records_by_pdb.get(pdb_id, []):
            digest = rec.get("seq_sha256")
            if not digest:
                continue
            if digest not in seq_text_by_hash:
                continue
            existing = by_hash.get(digest)
            if existing is None or (
                rec.get("source") == "w2_all_polymer_chains"
                and existing.get("source") != "w2_all_polymer_chains"
            ):
                by_hash[digest] = {
                    "auth_asym_id": rec.get("auth_asym_id"),
                    "seq_sha256": digest,
                    "polymer_sequence": seq_text_by_hash[digest],
                    "source": rec.get("source"),
                }
        for digest in metadata_hashes_by_pdb.get(pdb_id, []):
            if digest not in by_hash and digest in seq_text_by_hash:
                by_hash[digest] = {
                    "auth_asym_id": None,
                    "seq_sha256": digest,
                    "polymer_sequence": seq_text_by_hash[digest],
                    "source": "manifest_metadata_sequence",
                }
        screening_chains_by_pdb[pdb_id] = [
            by_hash[h] for h in sorted(by_hash)
        ]
        screening_hashes_by_pdb[pdb_id] = sorted(by_hash)
    # Global candidate graph node set: all W2 chain sequences + all manifest
    # metadata sequences.
    candidate_hashes = sorted(seq_text_by_hash)
    return {
        "seq_text_by_hash": seq_text_by_hash,
        "metadata_hashes_by_pdb": metadata_hashes_by_pdb,
        "w2_chain_records_by_pdb": w2_chain_records_by_pdb,
        "unresolved_chain_hashes_by_pdb": unresolved_chain_hashes_by_pdb,
        "screening_hashes_by_pdb": screening_hashes_by_pdb,
        "screening_chains_by_pdb": screening_chains_by_pdb,
        "candidate_hashes": candidate_hashes,
        "n_candidate_unique_sequences": len(candidate_hashes),
        "n_metadata_unique_sequences": len(metadata_seq_by_hash),
        "n_w2_polymer_chain_occurrences": sum(
            len(v) for v in w2_chain_records_by_pdb.values()
        ),
    }


def _strip_sequence_id_prefix(identifier: Any) -> str:
    token = str(identifier).strip()
    for prefix in (
        FULL_QUERY_PREFIX,
        FULL_TARGET_PREFIX,
        SITE_QUERY_PREFIX,
        SITE_TARGET_PREFIX,
    ):
        if token.startswith(prefix):
            return token[len(prefix):]
    return token


def _hash_from_train_id(identifier: Any) -> str:
    token = str(identifier).strip()
    if token.startswith("TR_"):
        token = token[3:]
    return _strip_sequence_id_prefix(token)


def _hash_from_candidate_id(identifier: Any) -> str:
    token = str(identifier).strip()
    if token.startswith("CS_"):
        token = token[3:]
    return _strip_sequence_id_prefix(token)


def _query_structure_index(identifier: Any) -> int | None:
    token = str(identifier).split("|", 1)[0].strip()
    if token.startswith("q") and token[1:].isdigit():
        return int(token[1:])
    if token.startswith("s") and token[1:].isdigit():
        return int(token[1:])
    return None


def write_graph_sequence_fastas(
    paths: EnginePaths,
    candidate_universe: Mapping[str, Any],
    reference_bundle: Mapping[str, Any],
    *,
    tag: str = "global",
) -> dict[str, Any]:
    """Write candidate query FASTA and candidate+reference target FASTA."""

    seq_dir = paths.sequence_dir()
    seq_text_by_hash = dict(candidate_universe["seq_text_by_hash"])
    candidate_hashes = sorted(candidate_universe["candidate_hashes"])
    ref_seq_by_hash = reference_bundle["ref_seq_by_hash"]
    all_target_hashes = sorted(set(candidate_hashes) | set(ref_seq_by_hash))
    for digest in all_target_hashes:
        if digest not in seq_text_by_hash:
            seq_text_by_hash[digest] = str(ref_seq_by_hash[digest])
    query_path = seq_dir / f"{tag}_candidate_query.fasta"
    target_path = seq_dir / f"{tag}_candidate_plus_reference_target.fasta"
    query_sha = write_fasta(
        query_path,
        [
            (FULL_QUERY_PREFIX + digest, seq_text_by_hash[digest])
            for digest in candidate_hashes
        ],
    )
    target_sha = write_fasta(
        target_path,
        [
            (FULL_TARGET_PREFIX + digest, seq_text_by_hash[digest])
            for digest in all_target_hashes
        ],
    )
    return {
        "query_fasta": str(query_path),
        "query_fasta_sha256": query_sha,
        "query_fasta_info": inspect_fasta(query_path),
        "target_fasta": str(target_path),
        "target_fasta_sha256": target_sha,
        "target_fasta_info": inspect_fasta(target_path),
        "n_candidate_hashes": len(candidate_hashes),
        "n_target_hashes": len(all_target_hashes),
    }


def run_full_chain_searches(
    paths: EnginePaths,
    candidate_universe: Mapping[str, Any],
    reference_bundle: Mapping[str, Any],
    *,
    force_search: bool = False,
) -> dict[str, Any]:
    fastas = write_graph_sequence_fastas(
        paths, candidate_universe, reference_bundle, tag="global"
    )
    search_dir = paths.search_dir()
    span_meta = run_provenance_bound_search(
        fastas["query_fasta"],
        fastas["target_fasta"],
        search_dir / "global_span_search.tsv",
        search_dir / "global_span_search.meta.json",
        paths.work_root / "mmseqs_tmp" / "global_span_search_tmp",
        DEFAULT_SELF_SEARCH_PARAMS,
        force=force_search,
    )
    short_meta = run_provenance_bound_search(
        fastas["query_fasta"],
        fastas["target_fasta"],
        search_dir / "global_short_search.tsv",
        search_dir / "global_short_search.meta.json",
        paths.work_root / "mmseqs_tmp" / "global_short_search_tmp",
        DEFAULT_SHORT_SEARCH_PARAMS,
        force=force_search,
    )
    span_hits = parse_span_output(span_meta["output_path"])
    short_hits = parse_span_output(short_meta["output_path"])
    return {
        "fastas": fastas,
        "span_search": span_meta,
        "short_search": short_meta,
        "span_hits": span_hits,
        "short_hits": short_hits,
    }


def build_global_span_b_cluster_graph(
    candidate_universe: Mapping[str, Any],
    reference_bundle: Mapping[str, Any],
    span_hits: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Span B graph over all candidate + strict prior_g4 reference sequences."""

    candidate_hashes = set(candidate_universe["candidate_hashes"])
    ref_hashes = set(
        reference_bundle["scopes"][SCOPE_STRICT]["full_target_hashes"]
    )
    edge_pairs: set[tuple[str, str]] = set()
    for hit in span_hits:
        flags = evaluate_span_hit(hit)
        if not flags[RULE_SPAN_B]:
            continue
        qhash = _strip_sequence_id_prefix(hit.get("query"))
        thash = _strip_sequence_id_prefix(hit.get("target"))
        if not qhash or not thash:
            continue
        if qhash not in candidate_hashes and qhash not in ref_hashes:
            continue
        if thash not in candidate_hashes and thash not in ref_hashes:
            continue
        if qhash == thash:
            continue
        edge_pairs.add(
            (qhash, thash) if qhash < thash else (thash, qhash)
        )
    components = build_span_b_components(
        candidate_hashes | ref_hashes,
        edge_pairs,
        ref_hashes,
    )
    return components


def evaluate_global_pairwise_rejections(
    paths: EnginePaths,
    pb_entries: Sequence[Mapping[str, Any]],
    screening_hashes_by_pdb: Mapping[str, Sequence[str]],
    seq_text_by_hash: Mapping[str, str],
    targets_by_structure_j: Mapping[int, set[str]],
    *,
    min_identity: float = FULL_CHAIN_MIN_FIDENT,
    total_scope_target_count: int | None = None,
) -> dict[str, Any]:
    """Reuse the frozen G6 Biopython global pairwise implementation."""

    seq_dir = paths.sequence_dir()
    query_records: list[tuple[str, str]] = []
    j_to_pdb: dict[int, str] = {}
    for entry in pb_entries:
        j = int(entry["j"])
        pdb_id = str(entry["pdb_id"])
        j_to_pdb[j] = pdb_id
        for k, digest in enumerate(
            sorted(screening_hashes_by_pdb.get(pdb_id, []))
        ):
            seq = seq_text_by_hash.get(digest)
            if seq:
                query_records.append(
                    (f"q{j}|{pdb_id}|full|{k}", seq)
                )
    all_target_ids = sorted(
        {
            tid
            for values in targets_by_structure_j.values()
            for tid in values
            if tid
        }
    )
    total_targets = (
        int(total_scope_target_count)
        if total_scope_target_count is not None
        else len(all_target_ids)
    )
    if total_targets < 0:
        raise RuntimeError(
            "total_scope_target_count must be non-negative"
        )
    if len(all_target_ids) > total_targets:
        raise RuntimeError(
            "global pairwise target candidates exceed total_scope_target_count: "
            f"{len(all_target_ids)} > {total_targets}"
        )

    def _completeness_provenance(
        aligned_pairs: int,
        *,
        target_count: int,
        query_count: int,
    ) -> dict[str, Any]:
        possible = query_count * total_targets
        return {
            "search_completeness_scope": (
                "mmseqs2_prescreened_candidates_not_exhaustive_all_pairs"
            ),
            "possible_all_pairs_count": possible,
            "aligned_pair_fraction_of_all_pairs": (
                float(aligned_pairs) / float(possible) if possible > 0 else 0.0
            ),
            "target_sequence_count": target_count,
            "query_sequence_count": query_count,
        }

    if all_target_ids:
        missing_target_digests = sorted(
            {
                digest
                for tid in all_target_ids
                for digest in [_strip_sequence_id_prefix(tid)]
                if not seq_text_by_hash.get(digest)
            }
        )
        if missing_target_digests:
            raise RuntimeError(
                "global pairwise target sequence text missing for "
                f"{len(missing_target_digests)} candidate digest(s): "
                f"{missing_target_digests[:5]}"
            )
    if not query_records or not all_target_ids:
        return {
            "rejected_pdb_ids": [],
            "rejected_structure_indices": [],
            "aligned_pairs": 0,
            "max_global_identity": 0.0,
            "worst_case": None,
            "min_identity": min_identity,
            **_completeness_provenance(
                0,
                target_count=len(all_target_ids),
                query_count=len(query_records),
            ),
        }
    query_fasta = seq_dir / "global_pairwise_query.fasta"
    target_fasta = seq_dir / "global_pairwise_target.fasta"
    write_fasta(query_fasta, query_records)
    target_records: list[tuple[str, str]] = []
    for tid in all_target_ids:
        digest = _strip_sequence_id_prefix(tid)
        seq = seq_text_by_hash.get(digest)
        if not seq:
            raise RuntimeError(
                "global pairwise target sequence text missing for "
                f"candidate digest {digest!r}"
            )
        target_records.append(
            (FULL_TARGET_PREFIX + digest, seq)
        )
    if all_target_ids and not target_records:
        raise RuntimeError(
            "global pairwise empty target records despite non-empty "
            f"candidate target ids ({len(all_target_ids)})"
        )
    write_fasta(target_fasta, target_records)
    # Normalize targets_by_candidate keys to final target FASTA IDs.
    normalized_targets: dict[int, set[str]] = {}
    valid_target_ids = {identifier for identifier, _ in target_records}
    for j, values in targets_by_structure_j.items():
        normalized = {
            FULL_TARGET_PREFIX + _strip_sequence_id_prefix(tid)
            for tid in values
            if FULL_TARGET_PREFIX + _strip_sequence_id_prefix(tid)
            in valid_target_ids
        }
        if normalized:
            normalized_targets[int(j)] = normalized
    g6 = load_g6_module(paths)
    base_clean_indices = sorted(j_to_pdb)
    result = g6.compute_global_pairwise_rejections(
        base_clean_indices,
        query_fasta,
        target_fasta,
        normalized_targets,
        min_identity=min_identity,
    )
    rejected_indices = sorted(
        int(j) for j in (result.get("rejected_candidate_indices") or set())
    )
    rejected_pdbs = sorted(
        j_to_pdb[j] for j in rejected_indices if j in j_to_pdb
    )
    aligned_pairs = int(result.get("aligned_pairs", 0))
    return {
        "rejected_pdb_ids": rejected_pdbs,
        "rejected_structure_indices": rejected_indices,
        "aligned_pairs": aligned_pairs,
        "max_global_identity": result.get("max_global_identity"),
        "worst_case": result.get("worst_case"),
        "min_identity": result.get("min_identity", min_identity),
        **_completeness_provenance(
            aligned_pairs,
            target_count=len(target_records),
            query_count=len(query_records),
        ),
    }


def evaluate_full_chain_leakage(
    paths: EnginePaths,
    pb_entries: Sequence[Mapping[str, Any]],
    candidate_universe: Mapping[str, Any],
    reference_bundle: Mapping[str, Any],
    search_results: Mapping[str, Any],
) -> dict[str, Any]:
    """Evaluate Span B / Span A / local / global pairwise per reference scope."""

    span_hits = list(search_results["span_hits"])
    short_hits = list(search_results["short_hits"])
    screening_hashes_by_pdb = candidate_universe["screening_hashes_by_pdb"]
    seq_text_by_hash = candidate_universe["seq_text_by_hash"]
    all_seq_text_by_hash = {
        **reference_bundle["ref_seq_by_hash"],
        **seq_text_by_hash,
    }
    query_hash_to_owners: dict[str, list[str]] = collections.defaultdict(list)
    for pdb_id in sorted(screening_hashes_by_pdb):
        for digest in screening_hashes_by_pdb[pdb_id]:
            query_hash_to_owners[digest].append(pdb_id)
    pb_entries = list(pb_entries)
    pb_pdbs = sorted(str(e["pdb_id"]) for e in pb_entries)
    j_by_pdb = {str(e["pdb_id"]): int(e["j"]) for e in pb_entries}
    scopes_result: dict[str, Any] = {}
    for scope_name in SCOPE_ORDER:
        scope = reference_bundle["scopes"][scope_name]
        full_hashes = scope["full_target_hashes"]
        rejected: dict[str, set[str]] = {
            RULE_SPAN_B: set(),
            RULE_SPAN_A: set(),
            RULE_LOCAL: set(),
            "pdb_id_overlap": set(),
            "global_pairwise": set(),
        }
        channel_hit_counts = {
            RULE_SPAN_B: 0,
            RULE_SPAN_A: 0,
            RULE_LOCAL: 0,
        }
        worst_hits: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
        targets_by_j: dict[int, set[str]] = collections.defaultdict(set)
        for hit in span_hits:
            qhash = _strip_sequence_id_prefix(hit.get("query"))
            thash = _strip_sequence_id_prefix(hit.get("target"))
            owners = query_hash_to_owners.get(qhash)
            if not owners:
                continue
            if thash not in full_hashes:
                continue
            for pdb_id in owners:
                j = j_by_pdb.get(pdb_id)
                if j is not None:
                    targets_by_j[j].add(FULL_TARGET_PREFIX + thash)
            flags = evaluate_span_hit(hit)
            if not any(flags.values()):
                continue
            geometry = compute_span_geometry(hit)
            for rule in SEQUENCE_RULE_ORDER:
                if not flags.get(rule):
                    continue
                channel_hit_counts[rule] += 1
                for pdb_id in owners:
                    rejected[rule].add(pdb_id)
                if len(worst_hits[rule]) < 50:
                    worst_hits[rule].append(
                        {
                            "pdb_ids": owners[:10],
                            "target_seq_sha256": thash,
                            "fident": geometry["fident"],
                            "qcov": geometry["query_span_coverage"],
                            "tcov": geometry["target_span_coverage"],
                            "target_ref_meta": {
                                "in_strict_full": reference_bundle[
                                    "ref_hash_meta"
                                ][thash]["in_strict_full"],
                                "in_verified_full": reference_bundle[
                                    "ref_hash_meta"
                                ][thash]["in_verified_full"],
                                "in_combined_full": reference_bundle[
                                    "ref_hash_meta"
                                ][thash]["in_combined_full"],
                                "sources": reference_bundle["ref_hash_meta"][
                                    thash
                                ]["sources"],
                            },
                        }
                    )
        for hit in short_hits:
            qhash = _strip_sequence_id_prefix(hit.get("query"))
            thash = _strip_sequence_id_prefix(hit.get("target"))
            owners = query_hash_to_owners.get(qhash)
            if not owners or thash not in full_hashes:
                continue
            for pdb_id in owners:
                j = j_by_pdb.get(pdb_id)
                if j is not None:
                    targets_by_j[j].add(FULL_TARGET_PREFIX + thash)
        for pdb_id in pb_pdbs:
            if pdb_id.lower() in scope["pdb_ids"]:
                rejected["pdb_id_overlap"].add(pdb_id)
        global_pairwise = evaluate_global_pairwise_rejections(
            paths,
            pb_entries,
            screening_hashes_by_pdb,
            all_seq_text_by_hash,
            targets_by_j,
            min_identity=FULL_CHAIN_MIN_FIDENT,
            total_scope_target_count=len(full_hashes),
        )
        rejected["global_pairwise"] = set(
            global_pairwise["rejected_pdb_ids"]
        )
        governing_full = rejected[RULE_SPAN_B] | rejected["global_pairwise"]
        span_b_or_global = rejected[RULE_SPAN_B] | rejected["global_pairwise"]
        scopes_result[scope_name] = {
            "full_chain_target_sequence_rows": len(full_hashes),
            "pdb_reference_ids": len(scope["pdb_ids"]),
            "channel_rejected_counts": {
                "pdb_id_overlap": len(rejected["pdb_id_overlap"]),
                RULE_SPAN_B: len(rejected[RULE_SPAN_B]),
                RULE_SPAN_A: len(rejected[RULE_SPAN_A]),
                RULE_LOCAL: len(rejected[RULE_LOCAL]),
                "global_pairwise": len(rejected["global_pairwise"]),
                "governing_span_b_or_global_pairwise_union": len(
                    span_b_or_global
                ),
            },
            "channel_qualifying_hit_counts": channel_hit_counts,
            "rejected_pdb_ids": {
                rule: sorted(values)
                for rule, values in rejected.items()
            },
            "governing_full_chain_rejected_pdb_ids": sorted(governing_full),
            "span_b_vs_global_pairwise_discrepancy": {
                "span_b_only": sorted(
                    rejected[RULE_SPAN_B] - rejected["global_pairwise"]
                ),
                "global_pairwise_only": sorted(
                    rejected["global_pairwise"] - rejected[RULE_SPAN_B]
                ),
            },
            "global_pairwise": {
                key: value
                for key, value in global_pairwise.items()
                if key not in {"rejected_pdb_ids", "rejected_structure_indices"}
            },
            "worst_span_b_hits": worst_hits[RULE_SPAN_B],
            "worst_span_a_hits": worst_hits[RULE_SPAN_A],
            "worst_local_strict_hits": worst_hits[RULE_LOCAL],
        }
    return {
        "scopes": scopes_result,
        "span_search_provenance": _search_provenance_summary(
            search_results["span_search"]
        ),
        "short_search_provenance": _search_provenance_summary(
            search_results["short_search"]
        ),
        "fastas": {
            key: value
            for key, value in search_results["fastas"].items()
            if key
            in {
                "query_fasta",
                "query_fasta_sha256",
                "target_fasta",
                "target_fasta_sha256",
                "n_candidate_hashes",
                "n_target_hashes",
                "query_fasta_info",
                "target_fasta_info",
            }
        },
    }


def _search_provenance_summary(meta: Mapping[str, Any]) -> dict[str, Any]:
    provenance = meta.get("provenance") or {}
    return {
        "schema": meta.get("schema"),
        "query_fasta_sha256": provenance.get("query_fasta_sha256"),
        "target_fasta_sha256": provenance.get("target_fasta_sha256"),
        "query_fasta_records": provenance.get("query_fasta_records"),
        "target_fasta_records": provenance.get("target_fasta_records"),
        "params": provenance.get("params"),
        "mmseqs_binary": provenance.get("mmseqs_binary"),
        "mmseqs_binary_sha256": provenance.get("mmseqs_binary_sha256"),
        "mmseqs_release": provenance.get("mmseqs_release"),
        "binding_sha256": provenance.get("binding_sha256"),
        "rows": meta.get("rows"),
        "output_path": meta.get("output_path"),
        "output_sha256": meta.get("output_sha256"),
        "returncode": meta.get("returncode"),
        "elapsed_sec": meta.get("elapsed_sec"),
        "cache_hit": meta.get("cache_hit"),
        "cache_reason": meta.get("cache_reason"),
    }


# ---------------------------------------------------------------------------
# Binding-chain attribution wrapper (contract batch + fail-closed guards)
# ---------------------------------------------------------------------------


def build_binding_chain_assignments(
    manifest: Mapping[str, Any],
    w2_detail: Mapping[str, Any],
    cluster_graph: Mapping[str, Any],
) -> dict[str, Any]:
    """Build contract batch inputs for all manifest entries."""

    seq_to_cluster = cluster_graph["seq_to_cluster"]
    assignments: dict[str, list[dict[str, Any]]] = {}
    precheck_errors_by_pdb: dict[str, list[str]] = {}
    pb_pass_pdbs: set[str] = set()
    for pdb_id, manifest_entry in sorted(
        manifest["entries_by_pdb"].items()
    ):
        normalized = w2_detail["entries"].get(pdb_id)
        if normalized is None or not normalized.get("pb_pass"):
            assignments[pdb_id] = []
            continue
        pb_pass_pdbs.add(pdb_id)
        chains: list[dict[str, Any]] = []
        precheck_errors: list[str] = []
        for note in normalized.get("normalization_notes") or []:
            if "seq_sha256_mismatch" in note:
                precheck_errors.append(note)
        for record in normalized.get("contacting_chains") or []:
            precheck_errors.extend(record.get("precheck_errors") or [])
            digest = record.get("seq_sha256")
            digest_text = (
                str(digest).strip().lower()
                if isinstance(digest, str) and digest.strip()
                else None
            )
            cluster_info = (
                seq_to_cluster.get(digest_text) if digest_text else None
            )
            cluster_id = (
                cluster_info.get("cluster_id") if cluster_info else None
            )
            chains.append(
                {
                    "auth_asym_id": record.get("auth_asym_id"),
                    "contact_residue_count": record.get(
                        "contact_residue_count"
                    ),
                    "contact_atom_count": record.get(
                        "contact_atom_count"
                    ),
                    "min_heavy_atom_distance_angstrom": record.get(
                        "min_heavy_atom_distance_angstrom"
                    ),
                    "seq_sha256": digest,
                    "cluster_id": cluster_id,
                }
            )
        assignments[pdb_id] = chains
        if precheck_errors:
            precheck_errors_by_pdb[pdb_id] = sorted(set(precheck_errors))
    return {
        "assignments": assignments,
        "precheck_errors_by_pdb": precheck_errors_by_pdb,
        "pb_pass_pdbs": sorted(pb_pass_pdbs),
        "n_manifest_entries": len(assignments),
    }


def run_contract_batch_attribution(
    assignments: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    precheck_errors_by_pdb: Mapping[str, Sequence[str]] | None = None,
    paths: EnginePaths | None = None,
    contact_cutoff_angstrom: float = BINDING_SITE_CONTACT_CUTOFF_ANGSTROM,
) -> dict[str, Any]:
    """Call the frozen contract batch attribution with fail-closed guards."""

    paths = paths or EnginePaths()
    contract = load_contract_module(paths)
    batch = contract.assign_binding_chain_clusters_batch(
        dict(assignments),
        contact_cutoff_angstrom=float(contact_cutoff_angstrom),
    )
    precheck = {
        str(k): [str(e) for e in v]
        for k, v in (precheck_errors_by_pdb or {}).items()
        if v
    }
    results_by_pdb: dict[str, dict[str, Any]] = {}
    for result in batch["results"]:
        pdb_id = _canonical_pdb_id(result.get("pdb_id"))
        extra_errors = precheck.get(pdb_id) or []
        if extra_errors:
            errors = sorted(
                set(result.get("validation_errors") or [])
                | set(extra_errors)
            )
            observed = sorted(
                set(result.get("observed_raw_cluster_ids") or [])
                | set(result.get("leakage_audit_cluster_ids") or [])
            )
            result = {
                **result,
                "status": contract.ATTRIBUTION_STATUS_UNKNOWN,
                "assigned_cluster_id": None,
                "is_usable_for_sealed_r5": False,
                "attribution_mode": None,
                "is_multi_cluster_interface": False,
                "tie_break_reason": None,
                "aggregated_clusters": {},
                "observed_raw_cluster_ids": observed,
                "leakage_audit_cluster_ids": observed,
                "all_contacting_cluster_ids": result.get(
                    "all_contacting_cluster_ids", []
                ),
                "validation_errors": errors,
                "fail_closed_reason": "; ".join(errors),
                "fail_closed_reasons": errors,
            }
        results_by_pdb[pdb_id] = result
    unknown = [
        result
        for result in results_by_pdb.values()
        if result.get("status") == contract.ATTRIBUTION_STATUS_UNKNOWN
    ]
    assigned = [
        result
        for result in results_by_pdb.values()
        if result.get("status") == contract.ATTRIBUTION_STATUS_ASSIGNED
    ]
    reason_counter: collections.Counter[str] = collections.Counter()
    for result in unknown:
        for reason in result.get("fail_closed_reasons") or [
            result.get("fail_closed_reason") or "unknown"
        ]:
            tokens = str(reason).split(":")
            reason_counter[tokens[0]] += 1
    return {
        "total_pdbs": len(results_by_pdb),
        "assigned_count": len(assigned),
        "unknown_count": len(unknown),
        "assigned_single_cluster_count": sum(
            1
            for result in assigned
            if not result.get("is_multi_cluster_interface")
        ),
        "assigned_multi_cluster_interface_count": sum(
            1 for result in assigned if result.get("is_multi_cluster_interface")
        ),
        "unknown_pdb_ids": sorted(
            _canonical_pdb_id(r.get("pdb_id")) for r in unknown
        ),
        "unknown_reason_counts": dict(sorted(reason_counter.items())),
        "unique_assigned_cluster_count": len(
            {
                r.get("assigned_cluster_id")
                for r in assigned
                if r.get("assigned_cluster_id")
            }
        ),
        "leakage_audit_unique_cluster_count": len(
            {
                cid
                for r in results_by_pdb.values()
                for cid in (r.get("leakage_audit_cluster_ids") or [])
            }
        ),
        "cross_pdb_seq_cluster_conflicts": batch.get(
            "cross_pdb_seq_cluster_conflicts", {}
        ),
        "validation_errors": batch.get("validation_errors", []),
        "results": results_by_pdb,
    }


# ---------------------------------------------------------------------------
# True crystal 3D binding-site gapped leakage
# ---------------------------------------------------------------------------


def collect_site_sequences_by_pdb(
    pb_entries: Sequence[Mapping[str, Any]],
) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for entry in pb_entries:
        pdb_id = str(entry["pdb_id"])
        sequences: list[str] = []
        for seq in entry.get("binding_site_sequences") or []:
            normalized = normalize_sequence_text(seq)
            if normalized and normalized not in sequences:
                sequences.append(normalized)
        for record in entry.get("contacting_chains") or []:
            normalized = normalize_sequence_text(
                record.get("binding_site_sequence")
            )
            if normalized and normalized not in sequences:
                sequences.append(normalized)
        out[pdb_id] = sequences
    return out


def write_site_search_fastas(
    paths: EnginePaths,
    pb_entries: Sequence[Mapping[str, Any]],
    site_sequences_by_pdb: Mapping[str, Sequence[str]],
    reference_bundle: Mapping[str, Any],
) -> dict[str, Any]:
    seq_dir = paths.sequence_dir()
    query_records: list[tuple[str, str]] = []
    query_index_to_pdb: dict[int, str] = {}
    missing_site_pdbs: list[str] = []
    for entry in pb_entries:
        j = int(entry["j"])
        pdb_id = str(entry["pdb_id"])
        query_index_to_pdb[j] = pdb_id
        sequences = list(site_sequences_by_pdb.get(pdb_id) or [])
        if not sequences:
            missing_site_pdbs.append(pdb_id)
            continue
        for k, sequence in enumerate(sequences):
            query_records.append(
                (f"s{j}|{pdb_id}|site|{k}", sequence)
            )
    target_records: list[tuple[str, str]] = []
    target_map: list[dict[str, Any]] = []
    ref_seq_by_hash = reference_bundle["ref_seq_by_hash"]
    # Screen strictly against prior_g4 (in_strict_scope) site targets ONLY
    # (308 crystal_site_le5A + 4,775 full_chain_fallback = 5,083 ref_site rows).
    # Excluding existing772/priority313 prevents self-exclusion of 2025 Option A
    # candidates that appear inside protected_site_targets.fasta.
    strict_site_entries = [
        item
        for item in reference_bundle["site_target_entries"]
        if item.get("in_strict_scope")
    ]
    for index, item in enumerate(strict_site_entries):
        sequence = ref_seq_by_hash.get(item["seq_sha256"])
        if not sequence:
            continue
        target_id = f"{SITE_TARGET_PREFIX}{index}"
        target_records.append((target_id, sequence))
        target_map.append(
            {
                **item,
                "target_id": target_id,
                "target_index": index,
            }
        )
    if not target_records:
        raise RuntimeError("empty strict prior_g4 site target FASTA")
    if not query_records:
        return {
            "query_fasta": None,
            "target_fasta": None,
            "target_map": target_map,
            "query_index_to_pdb": query_index_to_pdb,
            "missing_site_pdbs": sorted(missing_site_pdbs),
            "n_query_records": 0,
            "n_target_records": len(target_records),
        }
    query_path = seq_dir / "site_gapped_query.fasta"
    target_path = seq_dir / "strict_prior_g4_site_targets_sanitized.fasta"
    query_sha = write_fasta(query_path, query_records)
    target_sha = write_fasta(target_path, target_records)
    return {
        "query_fasta": str(query_path),
        "query_fasta_sha256": query_sha,
        "query_fasta_info": inspect_fasta(query_path),
        "target_fasta": str(target_path),
        "target_fasta_sha256": target_sha,
        "target_fasta_info": inspect_fasta(target_path),
        "target_map": target_map,
        "query_index_to_pdb": query_index_to_pdb,
        "missing_site_pdbs": sorted(missing_site_pdbs),
        "n_query_records": len(query_records),
        "n_target_records": len(target_records),
    }


def _site_hit_passes_coverage_rule(
    hit: Mapping[str, Any], *, is_fallback: bool
) -> bool:
    """Frozen Stage 1.5 coverage-normalized binding-site hit predicate.

    Requires exact gapped_identity >= 0.40 AND:
    - for true crystal_site_le5A targets: alnlen >= 0.80 * min(qlen, tlen)
    - for full_chain_fallback targets: alnlen >= 0.80 * qlen
    Prevents short spurious local peptide hits (e.g., 3-residue tripeptides)
    from triggering false binding-site rejections.
    """

    if float(hit["gapped_identity"]) < BINDING_SITE_MIN_IDENTITY:
        return False
    alnlen = int(hit["alnlen"])
    qlen = int(hit["qlen"])
    tlen = int(hit["tlen"])
    if is_fallback:
        return alnlen >= 0.80 * qlen
    return alnlen >= 0.80 * min(qlen, tlen)


def screen_binding_site_gapped_leakage(
    paths: EnginePaths,
    pb_entries: Sequence[Mapping[str, Any]],
    reference_bundle: Mapping[str, Any],
    *,
    force_search: bool = False,
) -> dict[str, Any]:
    site_sequences_by_pdb = collect_site_sequences_by_pdb(pb_entries)
    fastas = write_site_search_fastas(
        paths, pb_entries, site_sequences_by_pdb, reference_bundle
    )
    q_to_pdb = {
        str(k): v for k, v in fastas["query_index_to_pdb"].items()
    }
    target_by_id = {
        item["target_id"]: item for item in fastas["target_map"]
    }
    rejected_by_pdb: dict[str, dict[str, Any]] = {}
    max_identity_by_pdb: dict[str, float] = {}
    validation: dict[str, Any] = {
        "rows_checked": 0,
        "parsed_rows": 0,
        "qaln_taln_length_invariant_failures": 0,
        "max_abs_diff_mmseqs_fident_vs_gapped_identity": 0.0,
        "threshold_0.40_fident_positive_rows": 0,
        "threshold_0.40_gapped_identity_positive_rows": 0,
        "threshold_0.40_classification_flips": 0,
        "min_gapped_identity": None,
        "max_gapped_identity": None,
        "gapped_identity_definition": (
            "exact identical non-gap columns in qaln/taln / alnlen "
            "(qaln/taln length must equal MMseqs alnlen)"
        ),
    }
    meta = None
    hits: list[dict[str, Any]] = []
    if fastas.get("query_fasta"):
        search_dir = paths.search_dir()
        meta = run_provenance_bound_search(
            fastas["query_fasta"],
            fastas["target_fasta"],
            search_dir / "site_gapped_search.tsv",
            search_dir / "site_gapped_search.meta.json",
            paths.work_root / "mmseqs_tmp" / "site_gapped_search_tmp",
            DEFAULT_SITE_SEARCH_PARAMS,
            force=force_search,
        )
        hits, validation = parse_site_gapped_output(meta["output_path"])
    true_reject: set[str] = set()
    fallback_reject: set[str] = set()
    strict_scope_reject: set[str] = set()
    verified_scope_reject: set[str] = set()
    cov_true_reject: set[str] = set()
    cov_fallback_reject: set[str] = set()
    cov_verified_reject: set[str] = set()
    worst_hits: list[dict[str, Any]] = []
    for hit in hits:
        pdb_id = _query_pdb_from_site_header(hit.get("query"), q_to_pdb)
        if pdb_id is None:
            continue
        target_info = target_by_id.get(str(hit.get("target")))
        if target_info is None:
            continue
        if not target_info.get("in_strict_scope"):
            continue
        identity = float(hit["gapped_identity"])
        max_identity_by_pdb[pdb_id] = max(
            identity, max_identity_by_pdb.get(pdb_id, -1.0)
        )
        # Stage 1.5 coverage-normalized diagnostic (secondary sensitivity).
        if _site_hit_passes_coverage_rule(
            hit, is_fallback=bool(target_info["is_fallback"])
        ):
            if target_info["is_fallback"]:
                cov_fallback_reject.add(pdb_id)
            else:
                cov_true_reject.add(pdb_id)
            if target_info["in_verified_scope"]:
                cov_verified_reject.add(pdb_id)
        # Protocol v2 §5.3 verbatim governing rule: gapped_identity >= 0.40
        # without any unpreregistered extra coverage filter.
        if not hit.get("rule_binding_site_reject"):
            continue
        info = rejected_by_pdb.setdefault(
            pdb_id,
            {
                "pdb_id": pdb_id,
                "max_gapped_identity": identity,
                "true_crystal_hit_count": 0,
                "fallback_partial_3d_site_unverified_hit_count": 0,
                "strict_scope_hit_count": 0,
                "verified_scope_hit_count": 0,
                "worst_hit": None,
            },
        )
        info["max_gapped_identity"] = max(
            float(info["max_gapped_identity"]), identity
        )
        if target_info["is_fallback"]:
            info[
                "fallback_partial_3d_site_unverified_hit_count"
            ] += 1
            fallback_reject.add(pdb_id)
        else:
            info["true_crystal_hit_count"] += 1
            true_reject.add(pdb_id)
        if target_info["in_strict_scope"]:
            info["strict_scope_hit_count"] += 1
            strict_scope_reject.add(pdb_id)
        if target_info["in_verified_scope"]:
            info["verified_scope_hit_count"] += 1
            verified_scope_reject.add(pdb_id)
        candidate_worst = {
            "pdb_id": pdb_id,
            "target_orig_id": target_info["orig_id"],
            "target_source": target_info["source"],
            "target_status": (
                SITE_STATUS_PARTIAL_FALLBACK
                if target_info["is_fallback"]
                else SITE_STATUS_TRUE_CRYSTAL
            ),
            "gapped_identity": identity,
            "alnlen": hit["alnlen"],
            "qlen": hit["qlen"],
            "tlen": hit["tlen"],
            "evalue": hit["evalue"],
            "fident": hit["fident"],
            "passes_stage15_coverage_rule": _site_hit_passes_coverage_rule(
                hit, is_fallback=bool(target_info["is_fallback"])
            ),
        }
        if (
            info["worst_hit"] is None
            or identity > float(info["worst_hit"]["gapped_identity"])
        ):
            info["worst_hit"] = candidate_worst
        if len(worst_hits) < 100 and identity >= BINDING_SITE_MIN_IDENTITY:
            worst_hits.append(candidate_worst)
    worst_hits.sort(key=lambda h: -float(h["gapped_identity"]))
    worst_hits = worst_hits[:100]
    missing_site = set(fastas["missing_site_pdbs"])
    reject_all = set(rejected_by_pdb) | missing_site
    cov_union = cov_true_reject | cov_fallback_reject | missing_site
    for pdb_id in missing_site:
        rejected_by_pdb[pdb_id] = {
            "pdb_id": pdb_id,
            "max_gapped_identity": None,
            "true_crystal_hit_count": 0,
            "fallback_partial_3d_site_unverified_hit_count": 0,
            "strict_scope_hit_count": 0,
            "verified_scope_hit_count": 0,
            "worst_hit": None,
            "missing_binding_site_sequence": True,
            "fail_closed_reason": "binding_site_sequence_missing",
        }
    strict_site_rows = [
        item
        for item in reference_bundle["site_target_entries"]
        if item.get("in_strict_scope")
    ]
    counts = {
        "pb_pass_structures_screened": len(pb_entries),
        "missing_binding_site_sequence_pdb_ids": sorted(missing_site),
        "governing_site_rule": "protocol_v2_sec5_3_verbatim_gapped_identity_ge_0.40",
        "rejected_union_count": len(reject_all),
        "rejected_true_crystal_site_count": len(true_reject),
        "rejected_fallback_partial_3d_site_unverified_count": len(
            fallback_reject
        ),
        "rejected_strict_scope_count": len(strict_scope_reject),
        "rejected_verified_scope_count": len(verified_scope_reject),
        "rejected_true_crystal_pdb_ids": sorted(true_reject),
        "rejected_fallback_partial_3d_site_unverified_pdb_ids": sorted(
            fallback_reject
        ),
        "rejected_strict_scope_pdb_ids": sorted(strict_scope_reject),
        "rejected_verified_scope_pdb_ids": sorted(verified_scope_reject),
        "rejected_union_pdb_ids": sorted(reject_all),
        "stage15_coverage_sensitivity_true_crystal_count": len(cov_true_reject),
        "stage15_coverage_sensitivity_fallback_count": len(cov_fallback_reject),
        "stage15_coverage_sensitivity_union_count": len(cov_union),
        "stage15_coverage_sensitivity_verified_count": len(cov_verified_reject),
        "stage15_coverage_sensitivity_true_crystal_pdb_ids": sorted(cov_true_reject),
        "stage15_coverage_sensitivity_fallback_pdb_ids": sorted(cov_fallback_reject),
        "stage15_coverage_sensitivity_union_pdb_ids": sorted(cov_union),
        "verbatim_vs_stage15_coverage_delta_count": len(reject_all - cov_union),
        "verbatim_only_extra_rejected_pdb_ids": sorted(reject_all - cov_union),
        "coverage_rule_definition": (
            "Primary governing rule enforces Protocol v2 §5.3 verbatim: exact "
            "gapped_identity >= 0.40 over strict prior_g4 site targets (308 "
            "crystal_site_le5A + 4,775 full_chain_fallback = 5,083 rows). "
            "Stage 1.5 coverage-normalized predicate (alnlen >= 0.80 * "
            "min(qlen,tlen) for crystal; alnlen >= 0.80 * qlen for fallback) "
            "is tracked separately as stage15_coverage_sensitivity."
        ),
        "max_gapped_identity_overall": (
            max(max_identity_by_pdb.values())
            if max_identity_by_pdb
            else None
        ),
        "fallback_portion_label": SITE_STATUS_PARTIAL_FALLBACK,
        "fallback_portion_caveat": (
            "Rows sourced from the 4,775 full-chain fallback sequences are "
            "conservatively labelled PARTIAL_3D_SITE_UNVERIFIED; no "
            "certified 3D-site zero-leakage claim is made for that portion."
        ),
    }
    return {
        "counts": counts,
        "rejected_by_pdb": rejected_by_pdb,
        "worst_hits": worst_hits,
        "gapped_validation": validation,
        "target_fasta": {
            "path": reference_bundle["ref_site_fasta_path"],
            "sha256": reference_bundle["ref_site_fasta_sha256"],
            "rows": len(strict_site_rows),
            "true_crystal_rows": sum(
                1 for item in strict_site_rows if not item["is_fallback"]
            ),
            "fallback_rows": sum(
                1 for item in strict_site_rows if item["is_fallback"]
            ),
            "strict_scope_subset_rows": len(
                reference_bundle["scopes"][SCOPE_STRICT]["site_target_ids"]
            ),
            "verified_scope_subset_rows": len(
                reference_bundle["scopes"][SCOPE_VERIFIED]["site_target_ids"]
            ),
            "protected_site_fasta_excluded_self_rows": (
                len(reference_bundle["site_target_entries"])
                - len(strict_site_rows)
            ),
        },
        "search_provenance": (
            _search_provenance_summary(meta) if meta is not None else None
        ),
        "query_fasta_info": {
            key: value
            for key, value in (
                fastas.get("query_fasta_info") or {}
            ).items()
        }
        if fastas.get("query_fasta_info")
        else None,
        "target_fasta_info": fastas.get("target_fasta_info"),
        "n_query_records": fastas["n_query_records"],
        "n_target_records": fastas["n_target_records"],
        "site_sequences_union_fail_closed": True,
    }


def _query_pdb_from_site_header(
    header: Any, q_to_pdb: Mapping[str, str]
) -> str | None:
    token = str(header)
    first = token.split("|", 1)[0].strip()
    if first.startswith("s") and first[1:].isdigit():
        return q_to_pdb.get(first[1:])
    return None


# ---------------------------------------------------------------------------
# Ligand canonicalization / ECFP4 / scope zero-leakage screening
# ---------------------------------------------------------------------------

_MORGAN_GENERATOR = None
_LIGAND_DESCRIPTOR_CACHE: dict[str, dict[str, Any]] = {}


def _get_morgan_generator():
    global _MORGAN_GENERATOR
    if _MORGAN_GENERATOR is None:
        from rdkit.Chem import rdFingerprintGenerator

        _MORGAN_GENERATOR = rdFingerprintGenerator.GetMorganGenerator(
            radius=MORGAN_ECFP4_RADIUS, fpSize=MORGAN_ECFP4_NBITS
        )
    return _MORGAN_GENERATOR


def _rdkit_mol_fp(smiles: Any) -> dict[str, Any]:
    """Parse a SMILES with RDKit and return descriptors plus runtime fp."""

    from rdkit import Chem, RDLogger
    from rdkit.Chem import inchi

    RDLogger.DisableLog("rdApp.*")
    result: dict[str, Any] = {
        "raw_smiles": smiles if isinstance(smiles, str) else None,
        "status": "UNKNOWN",
        "canonical_smiles": None,
        "inchikey": None,
        "error": None,
        "fp": None,
        "morgan_ecfp4_hex": None,
        "morgan_bit_count": None,
    }
    if not isinstance(smiles, str) or not smiles.strip():
        result["error"] = "missing_smiles"
        return result
    try:
        mol = Chem.MolFromSmiles(smiles)
    except Exception as exc:  # pragma: no cover - defensive
        result["error"] = f"{type(exc).__name__}:{str(exc)[:80]}"
        return result
    if mol is None:
        result["error"] = "rdkit_parse_failed"
        return result
    canonical = Chem.MolToSmiles(
        mol, isomericSmiles=True, canonical=True
    )
    if not canonical:
        result["error"] = "empty_canonical_smiles"
        return result
    result["canonical_smiles"] = canonical
    result["status"] = "OK"
    try:
        result["inchikey"] = inchi.MolToInchiKey(mol) or None
    except Exception as exc:  # pragma: no cover - defensive
        result["inchikey"] = None
        result["inchikey_error"] = f"{type(exc).__name__}:{str(exc)[:80]}"
    try:
        fp = _get_morgan_generator().GetFingerprint(mol)
        result["fp"] = fp
        bitstring = fp.ToBitString()
        if len(bitstring) != MORGAN_ECFP4_NBITS:
            raise ValueError("unexpected Morgan ECFP4 bit length")
        result["morgan_ecfp4_hex"] = format(
            int(bitstring, 2), "0512x"
        )
        result["morgan_bit_count"] = int(fp.GetNumOnBits())
    except Exception as exc:  # pragma: no cover - defensive
        result["fp"] = None
        result["error"] = f"fingerprint_error:{type(exc).__name__}"
    return result


def canonical_ligand_descriptors(smiles: Any) -> dict[str, Any]:
    """JSON-safe ligand descriptors (no runtime fingerprint object)."""

    if isinstance(smiles, str) and smiles in _LIGAND_DESCRIPTOR_CACHE:
        cached = _LIGAND_DESCRIPTOR_CACHE[smiles]
        return {
            key: value
            for key, value in cached.items()
            if key != "fp"
        }
    result = _rdkit_mol_fp(smiles)
    if isinstance(smiles, str):
        _LIGAND_DESCRIPTOR_CACHE[smiles] = result
    return {key: value for key, value in result.items() if key != "fp"}


def _max_tanimoto_against_fps(fp: Any, ref_fps: Sequence[Any]) -> float:
    if fp is None or not ref_fps:
        return -1.0
    from rdkit import DataStructs

    sims = DataStructs.BulkTanimotoSimilarity(fp, list(ref_fps))
    return float(max(sims)) if sims else -1.0


def _build_reference_fingerprints(
    smiles_set: set[str] | Iterable[str],
) -> tuple[list[Any], dict[str, Any]]:
    fps: list[Any] = []
    invalid: list[str] = []
    cache: dict[str, Any] = {}
    for raw in sorted({str(s) for s in smiles_set}):
        if raw not in cache:
            desc = _rdkit_mol_fp(raw)
            cache[raw] = desc
        desc = cache[raw]
        if desc.get("fp") is None:
            invalid.append(raw)
        else:
            fps.append(desc["fp"])
    info = {
        "reference_smiles": len(cache),
        "reference_fingerprints": len(fps),
        "invalid_reference_smiles_count": len(invalid),
        "invalid_reference_smiles_sample": sorted(invalid)[:10],
    }
    if invalid:
        raise RuntimeError(
            f"reference ligand SMILES failed RDKit parsing: "
            f"{len(invalid)} e.g. {sorted(invalid)[:3]}"
        )
    return fps, info


def screen_ligands_against_scopes(
    paths: EnginePaths,
    pb_entries: Sequence[Mapping[str, Any]],
    manifest: Mapping[str, Any],
    reference_bundle: Mapping[str, Any],
) -> dict[str, Any]:
    """Screen candidate ligands against strict/verified/combined scopes."""

    manifest_by_pdb = manifest["entries_by_pdb"]
    ref_fps_by_scope: dict[str, list[Any]] = {}
    ref_fp_info: dict[str, Any] = {}
    for scope_name in SCOPE_ORDER:
        fps, info = _build_reference_fingerprints(
            reference_bundle["scopes"][scope_name][
                "ligand_canonical_smiles"
            ]
        )
        ref_fps_by_scope[scope_name] = fps
        ref_fp_info[scope_name] = info
    rows: dict[str, dict[str, Any]] = {}
    for entry in pb_entries:
        pdb_id = str(entry["pdb_id"])
        manifest_entry = manifest_by_pdb[pdb_id]
        chosen = manifest_entry.get("chosen_ligand") or {}
        raw_smiles = str(chosen.get("smiles") or "")
        raw_inchikey = str(chosen.get("inchikey") or "")
        if not raw_smiles:
            w2_chosen = entry.get("chosen_ligand") or {}
            raw_smiles = str(w2_chosen.get("smiles") or "")
            raw_inchikey = raw_inchikey or str(
                w2_chosen.get("inchikey") or ""
            )
        descriptor = _rdkit_mol_fp(raw_smiles)
        row: dict[str, Any] = {
            "pdb_id": pdb_id,
            "raw_smiles": raw_smiles,
            "raw_inchikey": raw_inchikey,
            "status": descriptor["status"],
            "error": descriptor["error"],
            "canonical_smiles": descriptor["canonical_smiles"],
            "inchikey": descriptor["inchikey"],
            "scopes": {},
        }
        for scope_name in SCOPE_ORDER:
            scope = reference_bundle["scopes"][scope_name]
            ref_smiles = scope["ligand_canonical_smiles"]
            ref_ik = scope["ligand_inchikeys"]
            canonical = descriptor["canonical_smiles"]
            computed_ik = descriptor["inchikey"]
            exact_smiles = bool(
                (canonical and canonical in ref_smiles)
                or (raw_smiles and raw_smiles in ref_smiles)
            )
            exact_ik = bool(
                (computed_ik and computed_ik in ref_ik)
                or (raw_inchikey and raw_inchikey in ref_ik)
            )
            max_sim = _max_tanimoto_against_fps(
                descriptor.get("fp"), ref_fps_by_scope[scope_name]
            )
            tanimoto_hit = bool(
                max_sim >= LIGAND_ECFP4_TANIMOTO_MAX
            )
            pdb_overlap = bool(pdb_id.lower() in scope["pdb_ids"])
            parse_failed = descriptor["status"] != "OK"
            excluded = bool(
                parse_failed
                or exact_smiles
                or exact_ik
                or tanimoto_hit
                or pdb_overlap
            )
            reasons = []
            if parse_failed:
                reasons.append("ligand_parse_failed")
            if exact_smiles:
                reasons.append("exact_canonical_smiles")
            if exact_ik:
                reasons.append("exact_inchikey")
            if tanimoto_hit:
                reasons.append("ecfp4_tanimoto_ge_0.85")
            if pdb_overlap:
                reasons.append("pdb_id_overlap")
            row["scopes"][scope_name] = {
                "exact_canonical_smiles": exact_smiles,
                "exact_inchikey": exact_ik,
                "max_tanimoto": round(max_sim, 6),
                "tanimoto_ge_0.85": tanimoto_hit,
                "pdb_id_overlap": pdb_overlap,
                "excluded": excluded,
                "exclusion_reasons": reasons,
            }
        rows[pdb_id] = row
    scope_summary: dict[str, Any] = {}
    for scope_name in SCOPE_ORDER:
        scope_rows = {
            pdb_id: row["scopes"][scope_name]
            for pdb_id, row in rows.items()
        }
        scope_summary[scope_name] = {
            "reference_pdb_ids": len(
                reference_bundle["scopes"][scope_name]["pdb_ids"]
            ),
            "reference_ligand_canonical_smiles": len(
                reference_bundle["scopes"][scope_name][
                    "ligand_canonical_smiles"
                ]
            ),
            "reference_ligand_inchikeys": len(
                reference_bundle["scopes"][scope_name]["ligand_inchikeys"]
            ),
            "reference_fingerprints": ref_fp_info[scope_name][
                "reference_fingerprints"
            ],
            "candidates_screened": len(rows),
            "candidates_with_valid_ligand": sum(
                1 for row in rows.values() if row["status"] == "OK"
            ),
            "candidates_parse_failed": sum(
                1 for row in rows.values() if row["status"] != "OK"
            ),
            "exact_smiles_rejected_count": sum(
                1
                for r in scope_rows.values()
                if r["exact_canonical_smiles"]
            ),
            "exact_inchikey_rejected_count": sum(
                1 for r in scope_rows.values() if r["exact_inchikey"]
            ),
            "tanimoto_ge_0.85_rejected_count": sum(
                1 for r in scope_rows.values() if r["tanimoto_ge_0.85"]
            ),
            "pdb_id_overlap_rejected_count": sum(
                1 for r in scope_rows.values() if r["pdb_id_overlap"]
            ),
            "excluded_union_count": sum(
                1 for r in scope_rows.values() if r["excluded"]
            ),
            "max_tanimoto_overall": max(
                (r["max_tanimoto"] for r in scope_rows.values()),
                default=None,
            ),
            "rejected_pdb_ids_by_channel": {
                "ligand_parse_failed": sorted(
                    pdb_id
                    for pdb_id, row in rows.items()
                    if row["status"] != "OK"
                ),
                "exact_canonical_smiles": sorted(
                    pdb_id
                    for pdb_id, r in scope_rows.items()
                    if r["exact_canonical_smiles"]
                ),
                "exact_inchikey": sorted(
                    pdb_id
                    for pdb_id, r in scope_rows.items()
                    if r["exact_inchikey"]
                ),
                "tanimoto_ge_0.85": sorted(
                    pdb_id
                    for pdb_id, r in scope_rows.items()
                    if r["tanimoto_ge_0.85"]
                ),
                "pdb_id_overlap": sorted(
                    pdb_id
                    for pdb_id, r in scope_rows.items()
                    if r["pdb_id_overlap"]
                ),
                "excluded_union": sorted(
                    pdb_id
                    for pdb_id, r in scope_rows.items()
                    if r["excluded"]
                ),
            },
        }
    return {
        "rows_by_pdb": rows,
        "scopes": scope_summary,
        "reference_fingerprint_info": ref_fp_info,
        "morgan_radius": MORGAN_ECFP4_RADIUS,
        "morgan_nbits": MORGAN_ECFP4_NBITS,
        "tanimoto_threshold": LIGAND_ECFP4_TANIMOTO_MAX,
        "exact_match_policy": "zero_allowed",
    }


# ---------------------------------------------------------------------------
# Full LIT-PCBA streaming ligand scan (fail-closed row accounting)
# ---------------------------------------------------------------------------


def _lit_scan_file_worker(task: tuple[Any, ...]) -> dict[str, Any]:
    (
        query_smiles,
        query_inchikeys_by_index,
        target_id,
        kind,
        path_str,
        declared_rows,
    ) = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    from rdkit import Chem, DataStructs, RDLogger
    from rdkit.Chem import rdFingerprintGenerator

    RDLogger.DisableLog("rdApp.*")
    generator = rdFingerprintGenerator.GetMorganGenerator(
        radius=MORGAN_ECFP4_RADIUS, fpSize=MORGAN_ECFP4_NBITS
    )
    canonical_to_indices: dict[str, list[int]] = collections.defaultdict(list)
    for index, smiles in enumerate(query_smiles):
        canonical_to_indices[str(smiles)].append(index)
    query_fps: list[Any] = []
    valid_query_fps: list[tuple[int, Any]] = []
    for index, smiles in enumerate(query_smiles):
        mol = Chem.MolFromSmiles(str(smiles))
        fp = generator.GetFingerprint(mol) if mol is not None else None
        query_fps.append(fp)
        if fp is not None:
            valid_query_fps.append((index, fp))
    valid_fp_vector = [fp for _, fp in valid_query_fps]
    n_queries = len(query_smiles)
    maxsim = [-1.0] * n_queries
    best: list[str | None] = [None] * n_queries
    exact: set[int] = set()
    exact_inchikey: set[int] = set()
    n_rows = 0
    invalid_rows = 0
    malformed_rows = 0
    header_columns: list[str] = []
    has_inchikey_column = False
    with gzip.open(path_str, "rt", encoding="utf-8", errors="strict") as handle:
        header = handle.readline()
        if not header:
            raise RuntimeError(f"LIT-PCBA file is empty: {path_str}")
        header_columns = [
            col.strip().lower() for col in header.rstrip("\r\n").split("\t")
        ]
        if len(header_columns) < 2 or header_columns[0] != "ligand_id":
            raise RuntimeError(
                f"LIT-PCBA file header malformed: {path_str}: "
                f"{header_columns[:4]}"
            )
        has_inchikey_column = (
            len(header_columns) >= 3
            and "inchikey" in header_columns[2]
        )
        for raw_line in handle:
            line = raw_line.rstrip("\r\n")
            if line == "":
                malformed_rows += 1
                continue
            parts = line.split("\t")
            n_rows += 1
            if len(parts) < 2 or (
                has_inchikey_column and len(parts) < 3
            ):
                malformed_rows += 1
                continue
            smiles = parts[1].strip()
            if not smiles:
                invalid_rows += 1
                continue
            try:
                mol = Chem.MolFromSmiles(smiles)
            except Exception:
                mol = None
            if mol is None:
                invalid_rows += 1
                continue
            try:
                fp = generator.GetFingerprint(mol)
                canonical = Chem.MolToSmiles(
                    mol, isomericSmiles=True, canonical=True
                )
            except Exception:
                invalid_rows += 1
                continue
            for index in canonical_to_indices.get(canonical, []):
                exact.add(index)
            for index in canonical_to_indices.get(smiles, []):
                exact.add(index)
            if has_inchikey_column:
                ik = parts[2].strip()
                if ik:
                    for index, query_ik in query_inchikeys_by_index.items():
                        if query_ik and ik == query_ik:
                            exact_inchikey.add(int(index))
            if valid_fp_vector:
                similarities = DataStructs.BulkTanimotoSimilarity(
                    fp, valid_fp_vector
                )
                for (index, _), similarity in zip(
                    valid_query_fps, similarities
                ):
                    value = float(similarity)
                    if value > maxsim[index]:
                        maxsim[index] = value
                        best[index] = smiles
            else:
                canonical = None
    if n_rows != int(declared_rows):
        raise RuntimeError(
            f"LIT-PCBA file row count mismatch for {target_id}/{kind}: "
            f"{n_rows} != declared {declared_rows}"
        )
    return {
        "target": target_id,
        "kind": kind,
        "path": path_str,
        "declared_rows": int(declared_rows),
        "n_rows": n_rows,
        "invalid_rows": invalid_rows,
        "malformed_rows": malformed_rows,
        "header_columns": header_columns,
        "has_inchikey_column": has_inchikey_column,
        "exact_indices": sorted(exact),
        "exact_inchikey_indices": sorted(exact_inchikey),
        "maxsim": maxsim,
        "best": best,
    }


def _lit_pcba_inputs(
    manifest_path: Path,
    *,
    expected_rows: int,
    expected_targets: int,
) -> dict[str, Any]:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"LIT-PCBA manifest missing: {manifest_path}")
    manifest = read_json(manifest_path)
    targets = manifest.get("targets")
    if not isinstance(targets, Mapping) or len(targets) != int(expected_targets):
        raise RuntimeError(
            f"LIT-PCBA target count mismatch: "
            f"{len(targets) if isinstance(targets, Mapping) else None} != "
            f"{expected_targets}"
        )
    input_files: list[dict[str, Any]] = []
    tasks: list[dict[str, Any]] = []
    declared_total = 0
    manifest_matched_total = 0
    for target_id, target_info in sorted(targets.items()):
        if not isinstance(target_info, Mapping):
            raise RuntimeError(f"LIT-PCBA target {target_id} malformed")
        if target_info.get("status") != "ok":
            raise RuntimeError(
                f"LIT-PCBA target {target_id} status not ok: "
                f"{target_info.get('status')}"
            )
        manifest_matched_total += int(target_info.get("matched_smiles") or 0)
        metadata_path = Path(str(target_info.get("metadata_path") or ""))
        if not metadata_path.is_file():
            raise FileNotFoundError(
                f"LIT-PCBA metadata missing for {target_id}: {metadata_path}"
            )
        metadata = read_json(metadata_path)
        ligand_sets = metadata.get("ligand_sets") or {}
        for kind in ("actives", "decoys"):
            ligand_set = ligand_sets.get(f"{kind}_tsv_gz")
            if not isinstance(ligand_set, Mapping):
                raise RuntimeError(
                    f"LIT-PCBA ligand_set missing: {target_id}/{kind}"
                )
            path = Path(str(ligand_set.get("path") or ""))
            if not path.is_file():
                raise FileNotFoundError(f"LIT ligand file missing: {path}")
            declared_rows = int(ligand_set.get("n") or 0)
            live_sha = sha256_file(path)
            recorded_sha = ligand_set.get("sha256")
            if recorded_sha is not None and str(recorded_sha) != live_sha:
                raise RuntimeError(
                    f"LIT ligand file sha256 mismatch: {path}"
                )
            declared_total += declared_rows
            item = {
                "target": str(target_id),
                "kind": kind,
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": live_sha,
                "declared_rows": declared_rows,
            }
            input_files.append(item)
            tasks.append(item)
    if declared_total != int(expected_rows):
        raise RuntimeError(
            f"LIT-PCBA declared row total mismatch: {declared_total} != "
            f"{expected_rows}"
        )
    if manifest_matched_total != int(expected_rows):
        raise RuntimeError(
            f"LIT-PCBA manifest matched_smiles total mismatch: "
            f"{manifest_matched_total} != {expected_rows}"
        )
    return {
        "manifest": manifest,
        "manifest_sha256": sha256_file(manifest_path),
        "target_count": len(targets),
        "declared_total_rows": declared_total,
        "manifest_matched_total": manifest_matched_total,
        "input_files": input_files,
        "tasks": tasks,
    }


def run_lit_pcba_streaming_scan(
    query_records: Sequence[Mapping[str, Any]],
    manifest_path: str | Path,
    work_dir: str | Path,
    *,
    expected_rows: int = LIT_PCBA_EXPECTED_ROWS,
    expected_targets: int = LIT_PCBA_EXPECTED_TARGETS,
    max_workers: int = MAX_MMSEQS_THREADS,
    force: bool = False,
) -> dict[str, Any]:
    """Stream every LIT-PCBA row and reject exact/ECFP4>=0.85 ligands."""

    manifest_path = Path(manifest_path)
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    queries_raw = sorted(
        {
            (
                str(record.get("canonical_smiles") or ""),
                str(record.get("inchikey") or ""),
            )
            for record in query_records
            if str(record.get("canonical_smiles") or "")
        }
    )
    query_smiles = [item[0] for item in queries_raw]
    query_inchikeys_by_index = {
        index: item[1]
        for index, item in enumerate(queries_raw)
        if item[1]
    }
    query_digest = sha256_text(
        canonical_json_text(
            {
                "query_smiles": query_smiles,
                "expected_rows": int(expected_rows),
                "expected_targets": int(expected_targets),
            }
        )
    )
    inputs = _lit_pcba_inputs(
        manifest_path,
        expected_rows=expected_rows,
        expected_targets=expected_targets,
    )
    results_path = work_dir / "lit_scan_results.json"
    meta_path = work_dir / "lit_scan_meta.json"
    provenance = {
        "schema": "stage2_2_lit_pcba_streaming_v1",
        "manifest_path": str(manifest_path),
        "manifest_sha256": inputs["manifest_sha256"],
        "query_digest_sha256": query_digest,
        "n_queries": len(query_smiles),
        "expected_rows": int(expected_rows),
        "expected_targets": int(expected_targets),
        "input_files": inputs["input_files"],
        "workers": int(max(1, min(int(max_workers), MAX_MMSEQS_THREADS))),
    }
    provenance["binding_sha256"] = sha256_text(
        canonical_json_text(provenance)
    )
    if not force and meta_path.is_file() and results_path.is_file():
        try:
            cached_meta = read_json(meta_path)
            cached_results = read_json(results_path)
        except Exception:
            cached_meta = None
            cached_results = None
        if (
            isinstance(cached_meta, Mapping)
            and isinstance(cached_results, Mapping)
            and cached_meta.get("schema") == provenance["schema"]
            and cached_meta.get("provenance") == provenance
            and cached_meta.get("output_sha256")
            == sha256_file(results_path)
        ):
            cached_results = dict(cached_results)
            cached_results["cache_hit"] = True
            cached_results["cache_reason"] = "cache_hit"
            cached_results["meta_path"] = str(meta_path)
            cached_results["results_path"] = str(results_path)
            return cached_results
    workers = max(1, min(int(max_workers), MAX_MMSEQS_THREADS))
    tasks = [
        (
            query_smiles,
            query_inchikeys_by_index,
            item["target"],
            item["kind"],
            item["path"],
            int(item["declared_rows"]),
        )
        for item in inputs["tasks"]
    ]
    t0 = time.time()
    if workers == 1 or len(tasks) <= 1:
        worker_results = [_lit_scan_file_worker(task) for task in tasks]
    else:
        previous = {
            key: os.environ.get(key)
            for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
        }
        os.environ["OMP_NUM_THREADS"] = "1"
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        os.environ["MKL_NUM_THREADS"] = "1"
        try:
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=workers
            ) as executor:
                worker_results = list(
                    executor.map(_lit_scan_file_worker, tasks)
                )
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    elapsed = round(time.time() - t0, 3)
    n_queries = len(query_smiles)
    maxsim = [-1.0] * n_queries
    best: list[str | None] = [None] * n_queries
    exact: set[int] = set()
    exact_ik: set[int] = set()
    total_rows = 0
    total_invalid = 0
    total_malformed = 0
    any_inchikey_column = False
    per_file_summary: list[dict[str, Any]] = []
    for result in worker_results:
        total_rows += int(result["n_rows"])
        total_invalid += int(result["invalid_rows"])
        total_malformed += int(result["malformed_rows"])
        any_inchikey_column = any_inchikey_column or bool(
            result["has_inchikey_column"]
        )
        exact.update(int(j) for j in result["exact_indices"])
        exact_ik.update(int(j) for j in result["exact_inchikey_indices"])
        for j in range(n_queries):
            if result["maxsim"][j] > maxsim[j]:
                maxsim[j] = float(result["maxsim"][j])
                best[j] = result["best"][j]
        per_file_summary.append(
            {
                "target": result["target"],
                "kind": result["kind"],
                "path": result["path"],
                "declared_rows": result["declared_rows"],
                "n_rows": result["n_rows"],
                "invalid_rows": result["invalid_rows"],
                "malformed_rows": result["malformed_rows"],
            }
        )
    if total_rows != int(expected_rows):
        raise RuntimeError(
            f"LIT-PCBA total row count mismatch: {total_rows} != "
            f"{expected_rows}"
        )
    if total_invalid != 0:
        raise RuntimeError(
            f"LIT-PCBA invalid row count must be 0, got {total_invalid}"
        )
    if total_malformed != 0:
        raise RuntimeError(
            f"LIT-PCBA malformed row count must be 0, got {total_malformed}"
        )
    tanimoto_ge = {
        j for j, value in enumerate(maxsim)
        if value >= LIGAND_ECFP4_TANIMOTO_MAX
    }
    bad = exact | exact_ik | tanimoto_ge
    bad_canonical_smiles = sorted(query_smiles[j] for j in bad)
    summary = {
        "n_queries": n_queries,
        "n_targets_scanned": inputs["target_count"],
        "n_lit_files_scanned": len(inputs["tasks"]),
        "n_lit_rows_scanned": total_rows,
        "declared_total_rows": int(expected_rows),
        "row_count_matches_declared_total": bool(
            total_rows == int(expected_rows)
        ),
        "invalid_rows": total_invalid,
        "malformed_rows": total_malformed,
        "invalid_rows_zero": bool(total_invalid == 0),
        "n_exact_canonical_smiles_overlap": len(exact),
        "n_exact_inchikey_overlap": len(exact_ik),
        "n_tanimoto_ge_0.85": len(tanimoto_ge),
        "n_bad_queries_union": len(bad),
        "max_tanimoto": max(maxsim) if maxsim else None,
        "elapsed_sec": elapsed,
        "library_inchikey_column_present_in_any_file": any_inchikey_column,
    }
    hits = [
        {
            "query_index": j,
            "canonical_smiles": query_smiles[j],
            "exact_smiles_overlap": j in exact,
            "exact_inchikey_overlap": j in exact_ik,
            "max_tanimoto": maxsim[j],
            "best_library_smiles": best[j],
            "tanimoto_ge_0.85": j in tanimoto_ge,
        }
        for j in sorted(bad)
    ]
    result_payload = {
        "schema": "stage2_2_lit_pcba_streaming_v1",
        "summary": summary,
        "query_smiles": query_smiles,
        "exact_query_indices": sorted(exact),
        "exact_inchikey_query_indices": sorted(exact_ik),
        "tanimoto_ge_0.85_query_indices": sorted(tanimoto_ge),
        "lit_bad_query_indices": sorted(bad),
        "bad_canonical_smiles": bad_canonical_smiles,
        "maxsim": maxsim,
        "hits": hits,
        "per_file_summary": per_file_summary,
        "manifest_path": str(manifest_path),
        "manifest_sha256": inputs["manifest_sha256"],
        "input_files": inputs["input_files"],
        "provenance": provenance,
        "cache_hit": False,
        "cache_reason": "fresh_scan",
    }
    output_sha = write_json_atomic(results_path, result_payload)
    meta = {
        "schema": provenance["schema"],
        "provenance": provenance,
        "output_path": str(results_path),
        "output_sha256": output_sha,
        "rows": total_rows,
        "elapsed_sec": elapsed,
    }
    write_json_atomic(meta_path, meta)
    result_payload["meta_path"] = str(meta_path)
    result_payload["results_path"] = str(results_path)
    return result_payload


# ---------------------------------------------------------------------------
# P4 / P5b clean-training-corpus reference reconstruction and cross-audit
# ---------------------------------------------------------------------------


def load_p4_p5b_reference(paths: EnginePaths) -> dict[str, Any]:
    """Reconstruct P4/P5b training references from local frozen caches."""

    p4audit = load_p4_audit_module(paths)
    for required in (
        paths.train_manifest,
        paths.p4_audit_evidence,
        paths.p4_audit_work_dir / "p4_vs_eval5_easysearch.tsv",
        paths.p4_audit_work_dir / "p4_vs_eval5_easysearch.meta.json",
    ):
        if not Path(required).is_file():
            raise FileNotFoundError(f"P4/P5b local cache missing: {required}")
    baseline = p4audit.load_p4_baseline()
    data = baseline["data"]
    all_train = baseline["all_train"]
    p4_removed = baseline["p4_removed"]
    p4_survivors = baseline["p4_survivors"]
    if len(all_train) != 4269:
        raise RuntimeError(f"P4 baseline all_train changed: {len(all_train)}")
    if len(p4_removed) != 525 or len(p4_survivors) != FROZEN_P4_SURVIVORS:
        raise RuntimeError(
            f"P4 baseline changed: removed={len(p4_removed)} "
            f"survivors={len(p4_survivors)}"
        )
    p4_sha = sha256_ids(p4_survivors)
    if p4_sha != FROZEN_P4_PDB_IDS_SHA256:
        raise RuntimeError(
            f"P4 survivor PDB-ID sha256 mismatch: {p4_sha}"
        )
    evals = p4audit.load_eval_cohorts(baseline)
    train_ligands = {
        pdb: p4audit.canonical_ligand_record(data["cases"][pdb]["smiles"])
        for pdb in sorted(p4_survivors)
    }
    eval_ligands = {}
    for cohort in p4audit.EVAL_COHORT_ORDER:
        info = evals["cohorts"][cohort]
        eval_ligands[cohort] = {
            pdb: p4audit.canonical_ligand_record(
                info["ligand_smiles_by_pdb"].get(pdb)
            )
            for pdb in sorted(info["pdbs"])
        }
    ligand_summary, ligand_sets = p4audit.compute_ligand_overlap_sets(
        train_ligands, eval_ligands, p4audit.EVAL_COHORT_ORDER
    )
    meta_path = paths.p4_audit_work_dir / "p4_vs_eval5_easysearch.meta.json"
    tsv_path = paths.p4_audit_work_dir / "p4_vs_eval5_easysearch.tsv"
    meta = read_json(meta_path)
    if meta.get("schema") != PROVENANCE_SCHEMA:
        raise RuntimeError("P4 audit MMseqs2 cache schema mismatch")
    if meta.get("output_sha256") != sha256_file(tsv_path):
        raise RuntimeError("P4 audit MMseqs2 cache output SHA mismatch")
    hits = p4audit.parse_easysearch_output(tsv_path)
    if len(hits) != int(meta.get("rows", -1)):
        raise RuntimeError("P4 audit MMseqs2 cached rows mismatch")
    hash_to_train_pdbs: dict[str, set[str]] = collections.defaultdict(set)
    for pdb in sorted(p4_survivors):
        for digest in sorted(data["pdb_hashes"].get(pdb, set())):
            hash_to_train_pdbs[f"tr_{digest}"].add(pdb)
    high_domain_pdbs: set[str] = set()
    unmapped_queries: set[str] = set()
    for hit in hits:
        query = str(hit["query"])
        pdbs = hash_to_train_pdbs.get(query)
        if pdbs is None:
            unmapped_queries.add(query)
            continue
        if float(hit["fident"]) >= 0.50 and int(hit["alnlen"]) >= 50:
            high_domain_pdbs.update(pdbs)
    if unmapped_queries:
        raise RuntimeError(
            f"P4/P5b cached sequence search has unmapped queries: "
            f"{len(unmapped_queries)}"
        )
    ligand_overlap_p5a = (
        set(ligand_sets["pooled"]["exact_canonical_smiles"])
        | set(ligand_sets["pooled"]["exact_inchikey"])
        | set(ligand_sets["pooled"]["ecfp4_ge_0_85"])
    )
    p5b_survivors = p4_survivors - (
        ligand_overlap_p5a | high_domain_pdbs
    )
    if len(p5b_survivors) != FROZEN_P5B_SURVIVORS:
        raise RuntimeError(
            f"P5b survivor count changed: {len(p5b_survivors)}"
        )
    p5b_sha = sha256_ids(p5b_survivors)
    if p5b_sha != FROZEN_P5B_PDB_IDS_SHA256:
        raise RuntimeError(
            f"P5b survivor PDB-ID sha256 mismatch: {p5b_sha}"
        )
    evidence = read_json(paths.p4_audit_evidence)
    evidence_p4 = evidence.get("p4_baseline_verification") or {}
    evidence_p5b = evidence.get("p5b_residual_leakage_deep_audit") or {}
    if int(evidence_p4.get("p4_surviving_count", -1)) != len(p4_survivors):
        raise RuntimeError("P4 audit evidence survivor count mismatch")
    if int(evidence_p5b.get("p5b_survivor_count", -1)) != len(p5b_survivors):
        raise RuntimeError("P5b audit evidence survivor count mismatch")
    if (
        evidence_p5b.get("p5b_survivor_pdb_ids_sha256")
        != p5b_sha
    ):
        raise RuntimeError("P5b audit evidence survivor SHA mismatch")
    seq_by_hash = data["seq_by_hash"]
    pdb_hashes = data["pdb_hashes"]

    def _scope_block(scope_pdbs: set[str]) -> dict[str, Any]:
        ligand_records: dict[str, dict[str, Any]] = {}
        canonical_smiles: set[str] = set()
        inchikeys: set[str] = set()
        sequence_texts: dict[str, str] = {}
        sequence_to_pdbs: dict[str, set[str]] = collections.defaultdict(set)
        for pdb in sorted(scope_pdbs):
            raw_smiles = data["cases"][pdb]["smiles"]
            rec = train_ligands[pdb]
            canonical = rec.get("canonical_smiles")
            ik = rec.get("inchikey")
            ligand_records[pdb] = {
                "raw_smiles": raw_smiles,
                "canonical_smiles": canonical,
                "inchikey": ik,
                "status": rec.get("status"),
            }
            if canonical:
                canonical_smiles.add(str(canonical))
            if ik:
                inchikeys.add(str(ik))
            for digest in sorted(pdb_hashes.get(pdb, set())):
                text = seq_by_hash.get(digest)
                if not text:
                    raise RuntimeError(
                        f"missing train sequence text for {pdb}/{digest}"
                    )
                sequence_texts[digest] = str(text).strip().upper()
                sequence_to_pdbs[digest].add(pdb)
        if set().union(*sequence_to_pdbs.values()) != set(scope_pdbs):
            raise RuntimeError("incomplete train sequence coverage in scope")
        return {
            "pdb_ids": sorted(scope_pdbs),
            "pdb_count": len(scope_pdbs),
            "ligand_records": ligand_records,
            "ligand_canonical_smiles": sorted(canonical_smiles),
            "ligand_inchikeys": sorted(inchikeys),
            "sequence_texts_by_hash": sequence_texts,
            "sequence_to_pdbs": {
                digest: sorted(pdbs)
                for digest, pdbs in sorted(sequence_to_pdbs.items())
            },
        }

    return {
        "scopes": {
            "P4": _scope_block(p4_survivors),
            "P5b": _scope_block(p5b_survivors),
        },
        "provenance": {
            "train_manifest_path": str(paths.train_manifest),
            "train_manifest_sha256": sha256_file(paths.train_manifest),
            "p4_audit_evidence_path": str(paths.p4_audit_evidence),
            "p4_audit_evidence_sha256": sha256_file(
                paths.p4_audit_evidence
            ),
            "p4_audit_sequence_meta_path": str(meta_path),
            "p4_audit_sequence_meta_sha256": sha256_file(meta_path),
            "p4_audit_sequence_tsv_path": str(tsv_path),
            "p4_audit_sequence_tsv_sha256": sha256_file(tsv_path),
            "all_train_count": len(all_train),
            "p4_removed_count": len(p4_removed),
            "p4_surviving_count": len(p4_survivors),
            "p4_surviving_pdb_ids_sha256": p4_sha,
            "p5b_surviving_count": len(p5b_survivors),
            "p5b_surviving_pdb_ids_sha256": p5b_sha,
            "p5b_removed_from_p4_count": len(p4_survivors) - len(
                p5b_survivors
            ),
            "ligand_overlap_p5a_count_within_p4": len(ligand_overlap_p5a),
            "high_domain_ge_0_50_aln_ge_50_pdbs_within_p4": len(
                high_domain_pdbs
            ),
            "ligand_overlap_pooled_counts": {
                key: len(value)
                for key, value in sorted(ligand_sets["pooled"].items())
            },
        },
    }


def _scope_set(values: Any) -> set[str]:
    return {str(v) for v in (values or [])}


def _prepare_p4_p5b_scope(
    scope_name: str,
    block: Mapping[str, Any],
) -> dict[str, Any]:
    ligand_records = dict(block.get("ligand_records") or {})
    canonical_smiles: set[str] = _scope_set(
        block.get("ligand_canonical_smiles")
    )
    inchikeys: set[str] = _scope_set(block.get("ligand_inchikeys"))
    train_ligand_records: dict[str, dict[str, Any]] = {}
    if ligand_records:
        for pdb, rec in sorted(ligand_records.items()):
            if isinstance(rec, Mapping):
                raw_smiles = str(
                    rec.get("raw_smiles") or rec.get("smiles") or ""
                )
                canonical = rec.get("canonical_smiles")
                ik = rec.get("inchikey")
            else:
                raw_smiles = str(rec or "")
                canonical = None
                ik = None
            if not canonical or not ik:
                desc = _rdkit_mol_fp(raw_smiles)
                canonical = canonical or desc.get("canonical_smiles")
                ik = ik or desc.get("inchikey")
            if canonical:
                canonical_smiles.add(str(canonical))
            if ik:
                inchikeys.add(str(ik))
            train_ligand_records[pdb] = {
                "raw_smiles": raw_smiles,
                "canonical_smiles": canonical,
                "inchikey": ik,
            }
    else:
        for canonical in sorted(canonical_smiles):
            desc = _rdkit_mol_fp(canonical)
            if desc.get("inchikey"):
                inchikeys.add(str(desc["inchikey"]))
    ligand_fps: list[Any] = []
    canonical_to_pdbs: dict[str, set[str]] = collections.defaultdict(set)
    ik_to_pdbs: dict[str, set[str]] = collections.defaultdict(set)
    for pdb, rec in sorted(train_ligand_records.items()):
        smiles = rec.get("canonical_smiles") or rec.get("raw_smiles")
        if smiles:
            fp = _rdkit_mol_fp(smiles).get("fp")
            if fp is not None:
                ligand_fps.append((pdb, fp))
        if rec.get("canonical_smiles"):
            canonical_to_pdbs[str(rec["canonical_smiles"])].add(pdb)
        if rec.get("inchikey"):
            ik_to_pdbs[str(rec["inchikey"])].add(pdb)
    sequence_texts = {
        str(h): str(seq).strip().upper()
        for h, seq in (block.get("sequence_texts_by_hash") or {}).items()
    }
    sequence_to_pdbs = {
        str(h): set(str(p) for p in (pdbs or []))
        for h, pdbs in (block.get("sequence_to_pdbs") or {}).items()
    }
    pdb_sequence_hashes: dict[str, set[str]] = collections.defaultdict(set)
    for digest, pdbs in sequence_to_pdbs.items():
        for pdb in pdbs:
            pdb_sequence_hashes[pdb].add(digest)
    return {
        "scope_name": scope_name,
        "pdb_ids": _scope_set(block.get("pdb_ids")),
        "ligand_canonical_smiles": canonical_smiles,
        "ligand_inchikeys": inchikeys,
        "train_ligand_records": train_ligand_records,
        "ligand_fps": ligand_fps,
        "canonical_to_pdbs": canonical_to_pdbs,
        "ik_to_pdbs": ik_to_pdbs,
        "sequence_texts_by_hash": sequence_texts,
        "sequence_to_pdbs": sequence_to_pdbs,
        "pdb_sequence_hashes": pdb_sequence_hashes,
    }


def cross_audit_p4_p5b(
    paths: EnginePaths,
    clean_entries: Sequence[Mapping[str, Any]],
    selected_representative_pdbs: Sequence[str],
    candidate_universe: Mapping[str, Any],
    manifest: Mapping[str, Any],
    ligand_screen: Mapping[str, Any],
    p4_p5b_reference: Mapping[str, Any],
    *,
    force_search: bool = False,
) -> dict[str, Any]:
    """Bidirectional P4/P5b ligand, PDB and sequence cross-leakage audit."""

    clean_entries = list(clean_entries)
    clean_pdbs = sorted(str(e["pdb_id"]) for e in clean_entries)
    selected_pdbs = sorted(str(p) for p in selected_representative_pdbs)
    selected_set = set(selected_pdbs)
    manifest_by_pdb = manifest["entries_by_pdb"]
    scopes = {
        name: _prepare_p4_p5b_scope(name, block)
        for name, block in sorted((p4_p5b_reference.get("scopes") or {}).items())
    }
    for required in ("P4", "P5b"):
        if required not in scopes:
            raise ValueError(f"P4/P5b reference missing scope {required}")
    # Candidate ligand descriptors.
    candidate_ligands: dict[str, dict[str, Any]] = {}
    for pdb_id in clean_pdbs:
        chosen = manifest_by_pdb[pdb_id].get("chosen_ligand") or {}
        raw = str(chosen.get("smiles") or "")
        desc = _rdkit_mol_fp(raw)
        candidate_ligands[pdb_id] = {
            "raw_smiles": raw,
            "canonical_smiles": desc.get("canonical_smiles"),
            "inchikey": desc.get("inchikey"),
            "fp": desc.get("fp"),
            "status": desc.get("status"),
        }
    # Candidate sequence universe for clean pool (all polymer chains).
    screening_hashes_by_pdb = candidate_universe["screening_hashes_by_pdb"]
    seq_text_by_hash = candidate_universe["seq_text_by_hash"]
    candidate_seq_to_pdbs: dict[str, set[str]] = collections.defaultdict(set)
    for pdb_id in clean_pdbs:
        for digest in screening_hashes_by_pdb.get(pdb_id, []):
            if digest in seq_text_by_hash:
                candidate_seq_to_pdbs[digest].add(pdb_id)
    candidate_seq_texts = {
        digest: seq_text_by_hash[digest]
        for digest in sorted(candidate_seq_to_pdbs)
    }
    seq_dir = paths.sequence_dir()
    search_dir = paths.search_dir()
    forward_meta = None
    reverse_meta = None
    forward_hits: list[dict[str, Any]] = []
    reverse_hits: list[dict[str, Any]] = []
    train_union_hashes: set[str] = set()
    train_union_texts: dict[str, str] = {}
    for name, scope in scopes.items():
        train_union_hashes |= set(scope["sequence_texts_by_hash"])
        for digest, text in scope["sequence_texts_by_hash"].items():
            train_union_texts[digest] = text
    if clean_pdbs and candidate_seq_texts and train_union_texts:
        fwd_query = seq_dir / "p4p5b_forward_candidate_query.fasta"
        fwd_target = seq_dir / "p4p5b_forward_train_target.fasta"
        write_fasta(
            fwd_query,
            [
                (FULL_QUERY_PREFIX + digest, candidate_seq_texts[digest])
                for digest in sorted(candidate_seq_texts)
            ],
        )
        write_fasta(
            fwd_target,
            [
                ("TR_" + digest, train_union_texts[digest])
                for digest in sorted(train_union_texts)
            ],
        )
        forward_meta = run_provenance_bound_search(
            fwd_query,
            fwd_target,
            search_dir / "p4p5b_forward_search.tsv",
            search_dir / "p4p5b_forward_search.meta.json",
            paths.work_root / "mmseqs_tmp" / "p4p5b_forward_tmp",
            DEFAULT_LOCAL_SEARCH_PARAMS,
            force=force_search,
        )
        forward_hits = parse_span_output(forward_meta["output_path"])
        rev_query = seq_dir / "p4p5b_reverse_train_query.fasta"
        rev_target = seq_dir / "p4p5b_reverse_candidate_target.fasta"
        write_fasta(
            rev_query,
            [
                ("TR_" + digest, train_union_texts[digest])
                for digest in sorted(train_union_texts)
            ],
        )
        write_fasta(
            rev_target,
            [
                ("CS_" + digest, candidate_seq_texts[digest])
                for digest in sorted(candidate_seq_texts)
            ],
        )
        reverse_meta = run_provenance_bound_search(
            rev_query,
            rev_target,
            search_dir / "p4p5b_reverse_search.tsv",
            search_dir / "p4p5b_reverse_search.meta.json",
            paths.work_root / "mmseqs_tmp" / "p4p5b_reverse_tmp",
            DEFAULT_LOCAL_SEARCH_PARAMS,
            force=force_search,
        )
        reverse_hits = parse_span_output(reverse_meta["output_path"])

    def _classify_sequence_hits(
        hits: Sequence[Mapping[str, Any]],
        scope: Mapping[str, Any],
        *,
        candidate_side_query: bool,
    ) -> dict[str, Any]:
        scope_seq_hashes = set(scope["sequence_texts_by_hash"])
        metrics = (
            "span_b",
            "span_a",
            "local_ge_0_30",
            "domain_ge_0_30_aln_ge_50",
            "high_domain_ge_0_50_aln_ge_50",
            "near_span_ge_0_30_max_cov_ge_0_50",
        )
        cand_hits: dict[str, set[str]] = {m: set() for m in metrics}
        train_hits: dict[str, set[str]] = {m: set() for m in metrics}
        worst: list[dict[str, Any]] = []
        for hit in hits:
            query_id = str(hit.get("query"))
            target_id = str(hit.get("target"))
            if candidate_side_query:
                cand_hash = _strip_sequence_id_prefix(query_id)
                train_hash = _hash_from_train_id(target_id)
            else:
                cand_hash = _hash_from_candidate_id(target_id)
                train_hash = _hash_from_train_id(query_id)
            if train_hash not in scope_seq_hashes:
                continue
            cand_pdbs = candidate_seq_to_pdbs.get(cand_hash)
            train_pdbs = scope["sequence_to_pdbs"].get(train_hash)
            if not cand_pdbs or not train_pdbs:
                continue
            flags = evaluate_span_hit(hit)
            geometry = compute_span_geometry(hit)
            fident = float(geometry["fident"]) if geometry["valid"] else 0.0
            alnlen = int(geometry["alnlen"] or 0)
            max_cov = (
                max(
                    float(geometry["query_span_coverage"]),
                    float(geometry["target_span_coverage"]),
                )
                if geometry["valid"]
                else 0.0
            )
            matched_metrics = []
            if flags[RULE_SPAN_B]:
                matched_metrics.append("span_b")
            if flags[RULE_SPAN_A]:
                matched_metrics.append("span_a")
            if flags[RULE_LOCAL]:
                matched_metrics.append("local_ge_0_30")
            if fident >= 0.30 and alnlen >= 50:
                matched_metrics.append("domain_ge_0_30_aln_ge_50")
            if fident >= 0.50 and alnlen >= 50:
                matched_metrics.append("high_domain_ge_0_50_aln_ge_50")
            if fident >= 0.30 and max_cov >= 0.50:
                matched_metrics.append("near_span_ge_0_30_max_cov_ge_0_50")
            for metric in matched_metrics:
                cand_hits[metric].update(cand_pdbs)
                train_hits[metric].update(train_pdbs)
            if "span_b" in matched_metrics and len(worst) < 50:
                worst.append(
                    {
                        "candidate_pdb_ids": sorted(cand_pdbs),
                        "train_pdb_ids": sorted(train_pdbs)[:10],
                        "fident": fident,
                        "qcov": geometry["query_span_coverage"],
                        "tcov": geometry["target_span_coverage"],
                        "alnlen": alnlen,
                    }
                )
        return {
            "candidate_hit_counts": {
                metric: len(cand_hits[metric]) for metric in metrics
            },
            "candidate_hit_pdb_ids": {
                metric: sorted(cand_hits[metric]) for metric in metrics
            },
            "candidate_hit_pdb_ids_in_selected_representatives": {
                metric: sorted(cand_hits[metric] & selected_set)
                for metric in metrics
            },
            "candidate_hit_counts_in_selected_representatives": {
                metric: len(cand_hits[metric] & selected_set)
                for metric in metrics
            },
            "train_pdb_hit_counts": {
                metric: len(train_hits[metric]) for metric in metrics
            },
            "train_pdb_hit_ids": {
                metric: sorted(train_hits[metric]) for metric in metrics
            },
            "worst_span_b_hits": worst,
        }

    scope_results: dict[str, Any] = {}
    for scope_name in ("P4", "P5b"):
        scope = scopes[scope_name]
        scope_pdb_lower = {p.lower() for p in scope["pdb_ids"]}
        exact_pdb_hits = sorted(
            p for p in clean_pdbs if p.lower() in scope_pdb_lower
        )
        exact_smiles_hits: set[str] = set()
        exact_ik_hits: set[str] = set()
        tanimoto_hits: set[str] = set()
        max_tanimoto = -1.0
        for pdb_id in clean_pdbs:
            cand = candidate_ligands[pdb_id]
            canonical = cand.get("canonical_smiles")
            ik = cand.get("inchikey")
            raw_smiles = cand.get("raw_smiles")
            exact_smiles = bool(
                (canonical and canonical in scope["ligand_canonical_smiles"])
                or (
                    raw_smiles
                    and raw_smiles in scope["ligand_canonical_smiles"]
                )
            )
            exact_ik = bool(
                (ik and ik in scope["ligand_inchikeys"])
                or (
                    candidate_ligands[pdb_id].get("inchikey")
                    and candidate_ligands[pdb_id]["inchikey"]
                    in scope["ligand_inchikeys"]
                )
            )
            if exact_smiles:
                exact_smiles_hits.add(pdb_id)
            if exact_ik:
                exact_ik_hits.add(pdb_id)
            fp = cand.get("fp")
            max_sim = -1.0
            if fp is not None and scope["ligand_fps"]:
                from rdkit import DataStructs

                sims = DataStructs.BulkTanimotoSimilarity(
                    fp, [fp_item for _, fp_item in scope["ligand_fps"]]
                )
                if sims:
                    max_sim = float(max(sims))
                    max_tanimoto = max(max_tanimoto, max_sim)
                    if max_sim >= LIGAND_ECFP4_TANIMOTO_MAX:
                        tanimoto_hits.add(pdb_id)
        train_pdbs_ligand_exact_smiles: set[str] = set()
        train_pdbs_ligand_exact_ik: set[str] = set()
        train_pdbs_ligand_tanimoto: set[str] = set()
        for pdb_id in clean_pdbs:
            cand = candidate_ligands[pdb_id]
            canonical = cand.get("canonical_smiles")
            ik = cand.get("inchikey")
            if canonical:
                train_pdbs_ligand_exact_smiles.update(
                    scope["canonical_to_pdbs"].get(canonical, set())
                )
            if ik:
                train_pdbs_ligand_exact_ik.update(
                    scope["ik_to_pdbs"].get(ik, set())
                )
            fp = cand.get("fp")
            if fp is not None and scope["ligand_fps"]:
                from rdkit import DataStructs

                sims = DataStructs.BulkTanimotoSimilarity(
                    fp, [fp_item for _, fp_item in scope["ligand_fps"]]
                )
                for (train_pdb, _), sim in zip(scope["ligand_fps"], sims):
                    if float(sim) >= LIGAND_ECFP4_TANIMOTO_MAX:
                        train_pdbs_ligand_tanimoto.add(train_pdb)
        forward = _classify_sequence_hits(
            forward_hits, scope, candidate_side_query=True
        )
        reverse = _classify_sequence_hits(
            reverse_hits, scope, candidate_side_query=False
        )
        scope_results[scope_name] = {
            "train_pdb_count": len(scope["pdb_ids"]),
            "train_unique_sequence_count": len(
                scope["sequence_texts_by_hash"]
            ),
            "train_unique_canonical_smiles": len(
                scope["ligand_canonical_smiles"]
            ),
            "train_unique_inchikeys": len(scope["ligand_inchikeys"]),
            "clean_candidate_count": len(clean_pdbs),
            "selected_representative_count": len(selected_pdbs),
            "exact_pdb_overlap": {
                "candidate_count": len(exact_pdb_hits),
                "candidate_pdb_ids": exact_pdb_hits,
                "selected_representative_count": len(
                    set(exact_pdb_hits) & selected_set
                ),
            },
            "ligand_overlap": {
                "exact_canonical_smiles_candidate_count": len(
                    exact_smiles_hits
                ),
                "exact_canonical_smiles_candidate_pdb_ids": sorted(
                    exact_smiles_hits
                ),
                "exact_inchikey_candidate_count": len(exact_ik_hits),
                "exact_inchikey_candidate_pdb_ids": sorted(exact_ik_hits),
                "ecfp4_ge_0_85_candidate_count": len(tanimoto_hits),
                "ecfp4_ge_0_85_candidate_pdb_ids": sorted(tanimoto_hits),
                "max_tanimoto_overall": (
                    round(max_tanimoto, 6)
                    if max_tanimoto >= 0
                    else None
                ),
                "exact_smiles_selected_representative_count": len(
                    exact_smiles_hits & selected_set
                ),
                "exact_inchikey_selected_representative_count": len(
                    exact_ik_hits & selected_set
                ),
                "ecfp4_ge_0_85_selected_representative_count": len(
                    tanimoto_hits & selected_set
                ),
                "train_pdbs_with_exact_smiles_match": len(
                    train_pdbs_ligand_exact_smiles
                ),
                "train_pdbs_with_exact_inchikey_match": len(
                    train_pdbs_ligand_exact_ik
                ),
                "train_pdbs_with_ecfp4_ge_0_85_match": len(
                    train_pdbs_ligand_tanimoto
                ),
            },
            "sequence_forward_candidate_to_train": forward,
            "sequence_reverse_train_to_candidate": reverse,
            "span_b_zero_overlap": bool(
                forward["candidate_hit_counts"]["span_b"] == 0
                and reverse["candidate_hit_counts"]["span_b"] == 0
            ),
            "exact_pdb_zero_overlap": bool(len(exact_pdb_hits) == 0),
            "ligand_exact_zero_overlap": bool(
                not exact_smiles_hits and not exact_ik_hits
            ),
            "ligand_ecfp4_ge_0_85_zero_overlap": bool(
                len(tanimoto_hits) == 0
            ),
        }
    return {
        "audit_unit": (
            "clean_eligible_stage2_2_candidate_pool with selected "
            "representatives reported separately"
        ),
        "clean_eligible_count": len(clean_pdbs),
        "selected_representative_count": len(selected_pdbs),
        "P4": scope_results["P4"],
        "P5b": scope_results["P5b"],
        "forward_reverse_search_performed": bool(
            forward_meta is not None and reverse_meta is not None
        ),
        "forward_search_provenance": (
            _search_provenance_summary(forward_meta)
            if forward_meta is not None
            else None
        ),
        "reverse_search_provenance": (
            _search_provenance_summary(reverse_meta)
            if reverse_meta is not None
            else None
        ),
        "reference_provenance": p4_p5b_reference.get("provenance"),
        "comparison_of_p4_and_p5b_candidate_hit_counts": {
            "p4_span_b_candidate_count": scope_results["P4"][
                "sequence_forward_candidate_to_train"
            ]["candidate_hit_counts"]["span_b"],
            "p5b_span_b_candidate_count": scope_results["P5b"][
                "sequence_forward_candidate_to_train"
            ]["candidate_hit_counts"]["span_b"],
            "p4_exact_ligand_candidate_count": (
                scope_results["P4"]["ligand_overlap"][
                    "exact_canonical_smiles_candidate_count"
                ]
                + scope_results["P4"]["ligand_overlap"][
                    "exact_inchikey_candidate_count"
                ]
            ),
            "p5b_exact_ligand_candidate_count": (
                scope_results["P5b"]["ligand_overlap"][
                    "exact_canonical_smiles_candidate_count"
                ]
                + scope_results["P5b"]["ligand_overlap"][
                    "exact_inchikey_candidate_count"
                ]
            ),
        },
        "honest_reporting_note": (
            "Exact overlap counts are reported without filtering, hiding, "
            "or weakening; P4/P5b cross-leakage is an audit gate before any "
            "future training and does not authorize training."
        ),
    }


# ---------------------------------------------------------------------------
# Post-eligibility independent binding-chain cluster recomputation
# ---------------------------------------------------------------------------


def _resolve_contact_sequence(
    record: Mapping[str, Any],
    candidate_universe: Mapping[str, Any],
    reference_bundle: Mapping[str, Any],
) -> tuple[str | None, str | None, list[str]]:
    seq = normalize_sequence_text(record.get("polymer_sequence"))
    digest = record.get("seq_sha256")
    digest_text = (
        str(digest).strip().lower()
        if isinstance(digest, str) and digest.strip()
        else None
    )
    errors: list[str] = []
    if seq:
        computed = sequence_sha256(seq)
        if digest_text and digest_text != computed:
            errors.append("seq_sha256_sequence_mismatch")
        digest_text = computed
    elif digest_text:
        seq = candidate_universe["seq_text_by_hash"].get(digest_text)
        if not seq:
            seq = reference_bundle["ref_seq_by_hash"].get(digest_text)
        if not seq:
            errors.append("missing_sequence_text_for_seq_sha256")
    else:
        errors.append("missing_seq_sha256")
    if not digest_text:
        errors.append("missing_seq_sha256")
    return digest_text, seq, errors


def recompute_final_binding_chain_clusters(
    paths: EnginePaths,
    clean_entries: Sequence[Mapping[str, Any]],
    candidate_universe: Mapping[str, Any],
    reference_bundle: Mapping[str, Any],
    *,
    force_search: bool = False,
    search_tag: str = "final_bc",
) -> dict[str, Any]:
    """Recompute Span B binding-chain clusters over surviving structures."""

    clean_entries = sorted(
        clean_entries, key=lambda e: str(e["pdb_id"])
    )
    seq_text_by_hash: dict[str, str] = {}
    # Strictly prior_g4 reference sequences ONLY (4,775); never mark own
    # 2025 candidates from existing772/priority313 as reference-linked.
    reference_hashes = set(
        reference_bundle["scopes"][SCOPE_STRICT]["full_target_hashes"]
    )
    final_unknown: dict[str, list[str]] = {}
    pdb_contact_hashes: dict[str, list[str]] = {}
    surviving_hashes: set[str] = set()
    for entry in clean_entries:
        pdb_id = str(entry["pdb_id"])
        hashes: list[str] = []
        errors: list[str] = []
        contacts = list(entry.get("contacting_chains") or [])
        if not contacts:
            final_unknown[pdb_id] = ["no_contacting_chains"]
            continue
        for record in contacts:
            digest, seq, chain_errors = _resolve_contact_sequence(
                record, candidate_universe, reference_bundle
            )
            errors.extend(chain_errors)
            if digest and seq:
                seq_text_by_hash[digest] = seq
                hashes.append(digest)
        if errors or not hashes:
            final_unknown[pdb_id] = sorted(set(errors) or ["no_contacting_chains"])
            continue
        pdb_contact_hashes[pdb_id] = sorted(set(hashes))
        surviving_hashes.update(hashes)
    search_meta = None
    hits: list[dict[str, Any]] = []
    components = build_span_b_components(
        surviving_hashes | reference_hashes,
        [],
        reference_hashes,
    )
    if surviving_hashes:
        seq_dir = paths.sequence_dir()
        search_dir = paths.search_dir()
        safe_tag = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(search_tag or "final_bc"))
        query_path = seq_dir / f"{safe_tag}_query.fasta"
        target_path = seq_dir / f"{safe_tag}_target.fasta"
        all_target_hashes = sorted(surviving_hashes | reference_hashes)
        for digest in all_target_hashes:
            if digest not in seq_text_by_hash:
                seq_text_by_hash[digest] = str(
                    reference_bundle["ref_seq_by_hash"][digest]
                )
        write_fasta(
            query_path,
            [
                (FULL_QUERY_PREFIX + digest, seq_text_by_hash[digest])
                for digest in sorted(surviving_hashes)
            ],
        )
        write_fasta(
            target_path,
            [
                (FULL_TARGET_PREFIX + digest, seq_text_by_hash[digest])
                for digest in all_target_hashes
            ],
        )
        search_meta = run_provenance_bound_search(
            query_path,
            target_path,
            search_dir / f"{safe_tag}_span_search.tsv",
            search_dir / f"{safe_tag}_span_search.meta.json",
            paths.work_root / "mmseqs_tmp" / f"{safe_tag}_span_tmp",
            DEFAULT_SELF_SEARCH_PARAMS,
            force=force_search,
        )
        hits = parse_span_output(search_meta["output_path"])
        edges: set[tuple[str, str]] = set()
        for hit in hits:
            flags = evaluate_span_hit(hit)
            if not flags[RULE_SPAN_B]:
                continue
            qhash = _strip_sequence_id_prefix(hit.get("query"))
            thash = _strip_sequence_id_prefix(hit.get("target"))
            if not qhash or not thash or qhash == thash:
                continue
            if qhash not in surviving_hashes:
                continue
            if thash not in surviving_hashes and thash not in reference_hashes:
                continue
            edges.add((qhash, thash) if qhash < thash else (thash, qhash))
        components = build_span_b_components(
            surviving_hashes | reference_hashes,
            edges,
            reference_hashes,
        )
    final_seq_to_cluster = components["seq_to_cluster"]
    assignments: dict[str, list[dict[str, Any]]] = {}
    precheck_errors: dict[str, list[str]] = {}
    for entry in clean_entries:
        pdb_id = str(entry["pdb_id"])
        if pdb_id not in pdb_contact_hashes:
            continue
        chains: list[dict[str, Any]] = []
        errors: list[str] = []
        for record in entry.get("contacting_chains") or []:
            digest, _seq, chain_errors = _resolve_contact_sequence(
                record, candidate_universe, reference_bundle
            )
            errors.extend(chain_errors)
            cluster_info = (
                final_seq_to_cluster.get(digest) if digest else None
            )
            chains.append(
                {
                    "auth_asym_id": record.get("auth_asym_id"),
                    "contact_residue_count": record.get(
                        "contact_residue_count"
                    ),
                    "contact_atom_count": record.get(
                        "contact_atom_count"
                    ),
                    "min_heavy_atom_distance_angstrom": record.get(
                        "min_heavy_atom_distance_angstrom"
                    ),
                    "seq_sha256": digest,
                    "cluster_id": (
                        cluster_info.get("cluster_id")
                        if cluster_info
                        else None
                    ),
                }
            )
        assignments[pdb_id] = chains
        if errors:
            precheck_errors[pdb_id] = sorted(set(errors))
    batch = (
        run_contract_batch_attribution(
            assignments,
            precheck_errors_by_pdb=precheck_errors,
            paths=paths,
        )
        if assignments
        else {
            "results": {},
            "assigned_count": 0,
            "unknown_count": 0,
        }
    )
    reference_linked_excluded: dict[str, dict[str, Any]] = {}
    eligible_novel: dict[str, dict[str, Any]] = {}
    for pdb_id in sorted(pdb_contact_hashes):
        result = batch["results"].get(pdb_id)
        if (
            result is None
            or result.get("status") != "ASSIGNED"
            or not result.get("assigned_cluster_id")
            or not result.get("is_usable_for_sealed_r5")
        ):
            final_unknown[pdb_id] = sorted(
                set(
                    (result or {}).get("fail_closed_reasons")
                    or (result or {}).get("validation_errors")
                    or ["final_binding_chain_attribution_unknown"]
                )
            )
            continue
        cluster_id = str(result["assigned_cluster_id"])
        audit_clusters = set(
            result.get("leakage_audit_cluster_ids") or []
        )
        audit_clusters.add(cluster_id)
        reference_linked_clusters = sorted(
            cid
            for cid in audit_clusters
            if components["clusters"].get(cid, {}).get("reference_linked")
        )
        if reference_linked_clusters:
            reference_linked_excluded[pdb_id] = {
                "pdb_id": pdb_id,
                "assigned_cluster_id": cluster_id,
                "reference_linked_cluster_ids": reference_linked_clusters,
            }
            continue
        eligible_novel[pdb_id] = {
            "pdb_id": pdb_id,
            "assigned_cluster_id": cluster_id,
            "attribution_result": result,
        }
    groups: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    by_pdb_entry = {str(e["pdb_id"]): e for e in clean_entries}
    invalid_sort_keys: list[str] = []
    for pdb_id, item in sorted(eligible_novel.items()):
        entry = by_pdb_entry[pdb_id]
        try:
            resolution = float(entry.get("resolution"))
            r_free = float(entry.get("r_free"))
        except (TypeError, ValueError):
            invalid_sort_keys.append(pdb_id)
            continue
        if not (math.isfinite(resolution) and math.isfinite(r_free)):
            invalid_sort_keys.append(pdb_id)
            continue
        groups[item["assigned_cluster_id"]].append(
            {
                "pdb_id": pdb_id,
                "resolution": resolution,
                "r_free": r_free,
                "preliminary_cluster_id": entry.get(
                    "preliminary_cluster_id"
                ),
                "attribution_result": item["attribution_result"],
            }
        )
    representatives: list[dict[str, Any]] = []
    structure_final_cluster_by_pdb: dict[str, str] = {}
    for cluster_id in sorted(groups):
        members = sorted(groups[cluster_id], key=representative_sort_key)
        chosen = members[0]
        for member in members:
            structure_final_cluster_by_pdb[str(member["pdb_id"])] = cluster_id
        result = chosen["attribution_result"]
        agg = (result.get("aggregated_clusters") or {}).get(
            cluster_id
        ) or {}
        representatives.append(
            {
                "cluster_id": cluster_id,
                "pdb_id": chosen["pdb_id"],
                "resolution": float(chosen["resolution"]),
                "r_free": float(chosen["r_free"]),
                "preliminary_cluster_id": chosen["preliminary_cluster_id"],
                "attribution_mode": result.get("attribution_mode"),
                "is_multi_cluster_interface": result.get(
                    "is_multi_cluster_interface"
                ),
                "primary_contact_chain_ids": agg.get("chain_ids", []),
                "contacting_chain_count": result.get(
                    "contacting_chain_count"
                ),
                "leakage_audit_cluster_ids": result.get(
                    "leakage_audit_cluster_ids", []
                ),
                "cluster_member_pdb_ids": sorted(
                    str(m["pdb_id"]) for m in members
                ),
                "cluster_member_count": len(members),
            }
        )
    representatives.sort(key=lambda r: str(r["pdb_id"]))
    for pdb_id in invalid_sort_keys:
        final_unknown.setdefault(pdb_id, []).append(
            "invalid_representative_sort_key"
        )
    return {
        "recomputation_after_all_gates": True,
        "K_realized": len(representatives),
        "representatives": representatives,
        "structure_final_cluster_by_pdb": structure_final_cluster_by_pdb,
        "final_cluster_ids": sorted(
            {r["cluster_id"] for r in representatives}
        ),
        "final_unknown_pdb_ids": sorted(final_unknown),
        "final_unknown_reasons": {
            pdb_id: sorted(set(reasons))
            for pdb_id, reasons in sorted(final_unknown.items())
        },
        "reference_linked_excluded_pdb_ids": sorted(
            reference_linked_excluded
        ),
        "reference_linked_excluded_details": [
            reference_linked_excluded[p]
            for p in sorted(reference_linked_excluded)
        ],
        "reference_linked_final_cluster_count": sum(
            1
            for cid in {r["cluster_id"] for r in representatives}
            if components["clusters"].get(cid, {}).get("reference_linked")
        ),
        "selected_representative_reference_linked_count": 0,
        "search_provenance": (
            _search_provenance_summary(search_meta)
            if search_meta is not None
            else None
        ),
        "final_graph": {
            "surviving_binding_chain_sequence_count": len(surviving_hashes),
            "reference_sequence_count": len(reference_hashes),
            "span_b_edge_count": components["edge_count"],
            "component_count": components["component_count"],
            "reference_linked_component_count": components[
                "reference_linked_component_count"
            ],
            "reference_linked_candidate_sequence_count": sum(
                1
                for digest in surviving_hashes
                if (final_seq_to_cluster.get(digest) or {}).get(
                    "reference_linked"
                )
            ),
        },
        "attribution_batch_summary": {
            "assigned_count": int(batch.get("assigned_count", 0)),
            "unknown_count": int(batch.get("unknown_count", 0)),
            "assigned_multi_cluster_interface_count": int(
                batch.get("assigned_multi_cluster_interface_count", 0)
            ),
        },
    }


def representative_sort_key(record: Mapping[str, Any]) -> tuple[Any, ...]:
    """Outcome-blind deterministic representative order (never sees outcomes)."""

    return (
        float(record["resolution"]),
        float(record["r_free"]),
        str(record["pdb_id"]),
    )


def select_cluster_representative(
    members: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if not members:
        raise ValueError("cannot select representative from an empty cluster")
    return dict(sorted(members, key=representative_sort_key)[0])


def compute_preliminary_to_final_cluster_mapping(
    manifest: Mapping[str, Any],
    clean_eligible_pdbs: Iterable[str],
    final_result: Mapping[str, Any],
    selected_representative_pdbs: Iterable[str],
) -> dict[str, Any]:
    """Exact mapping from 479 preliminary clusters to realized clusters."""

    manifest_by_pdb = manifest["entries_by_pdb"]
    prelim = manifest["preliminary_clusters"]
    clean_set = {str(p) for p in clean_eligible_pdbs}
    final_map = dict(
        final_result.get("structure_final_cluster_by_pdb") or {}
    )
    selected_set = {str(p) for p in selected_representative_pdbs}
    clean_counts: dict[str, int] = {}
    clean_members_by_prelim: dict[str, list[str]] = {}
    for cid in sorted(prelim):
        members = sorted(
            p
            for p in prelim[cid]["members"]
            if p in clean_set
        )
        clean_members_by_prelim[cid] = members
        clean_counts[cid] = len(members)
    hist = {
        "0": sum(1 for v in clean_counts.values() if v == 0),
        "1": sum(1 for v in clean_counts.values() if v == 1),
        "ge2": sum(1 for v in clean_counts.values() if v >= 2),
    }
    prelim_to_final: dict[str, list[str]] = {}
    prelim_to_pdbs: dict[str, dict[str, list[str]]] = {}
    prelim_split: list[dict[str, Any]] = []
    for cid in sorted(prelim):
        members = clean_members_by_prelim[cid]
        cluster_map: dict[str, list[str]] = collections.defaultdict(list)
        for pdb_id in members:
            final_cid = final_map.get(pdb_id)
            if final_cid:
                cluster_map[str(final_cid)].append(pdb_id)
        prelim_to_final[cid] = sorted(cluster_map)
        prelim_to_pdbs[cid] = {
            final_cid: sorted(pdbs)
            for final_cid, pdbs in sorted(cluster_map.items())
        }
        if len(cluster_map) > 1:
            prelim_split.append(
                {
                    "preliminary_cluster_id": cid,
                    "clean_structure_count": len(members),
                    "final_cluster_count": len(cluster_map),
                    "final_cluster_ids": sorted(cluster_map),
                    "final_cluster_to_pdb_ids": prelim_to_pdbs[cid],
                }
            )
    mapping_hist = {
        "0": sum(1 for v in prelim_to_final.values() if len(v) == 0),
        "1": sum(1 for v in prelim_to_final.values() if len(v) == 1),
        "ge2": sum(1 for v in prelim_to_final.values() if len(v) >= 2),
    }
    final_to_prelim: dict[str, set[str]] = collections.defaultdict(set)
    final_members: dict[str, set[str]] = collections.defaultdict(set)
    for pdb_id, final_cid in final_map.items():
        prelim_cid = str(
            manifest_by_pdb[pdb_id]["preliminary_cluster_id"]
        )
        final_to_prelim[str(final_cid)].add(prelim_cid)
        final_members[str(final_cid)].add(pdb_id)
    merged_final: list[dict[str, Any]] = []
    for final_cid in sorted(final_to_prelim):
        prelims = sorted(final_to_prelim[final_cid])
        if len(prelims) > 1:
            merged_final.append(
                {
                    "final_cluster_id": final_cid,
                    "preliminary_cluster_ids": prelims,
                    "clean_structure_pdb_ids": sorted(
                        final_members[final_cid]
                    ),
                }
            )
    clean_but_not_final = sorted(
        p
        for p in clean_set
        if p not in final_map
    )
    return {
        "n_preliminary_clusters": len(prelim),
        "n_clean_eligible_structures": len(clean_set),
        "n_selected_representatives": len(selected_set),
        "preliminary_clusters_yielding_clean_structures_histogram": hist,
        "preliminary_clusters_with_0_clean_structures": hist["0"],
        "preliminary_clusters_with_1_clean_structure": hist["1"],
        "preliminary_clusters_with_ge2_clean_structures": hist["ge2"],
        "preliminary_clusters_mapping_to_final_clusters_histogram": mapping_hist,
        "preliminary_clusters_mapping_to_0_final_clusters": mapping_hist["0"],
        "preliminary_clusters_mapping_to_1_final_cluster": mapping_hist["1"],
        "preliminary_clusters_split_into_multiple_final_clusters_count": len(
            prelim_split
        ),
        "preliminary_clusters_split_details": prelim_split,
        "final_clusters_merging_multiple_preliminary_clusters_count": len(
            merged_final
        ),
        "final_clusters_merging_preliminary_details": merged_final,
        "preliminary_cluster_clean_structure_counts": {
            cid: clean_counts[cid] for cid in sorted(clean_counts)
        },
        "preliminary_to_final_cluster_ids": {
            cid: prelim_to_final[cid] for cid in sorted(prelim_to_final)
        },
        "preliminary_to_final_cluster_pdb_mapping": {
            cid: prelim_to_pdbs[cid] for cid in sorted(prelim_to_pdbs)
        },
        "clean_structures_excluded_at_final_recomputation": clean_but_not_final,
        "selected_representatives_by_preliminary_cluster": {
            cid: sorted(set(prelim[cid]["members"]) & selected_set)
            for cid in sorted(prelim)
        },
    }


def classify_lock1_with_contract(
    k_realized: int,
    paths: EnginePaths | None = None,
) -> dict[str, Any]:
    """Protocol v2.1 contract-bound 3-state Lock-1 classification.

    P1-05: The governing contract for the 2015-2026 cohort is the validated
    W1 Protocol v2.1 amendment. Parent Protocol v2 lineage is verified
    against the canonical parent contract evidence file and recorded
    explicitly alongside the v2.1 digests. Sealing is never authorized.
    """

    paths = paths or EnginePaths()
    contract = load_contract_module(paths)
    amendment = load_amendment_module(paths)
    if not paths.w1_contract_json.is_file():
        raise RuntimeError(
            "W1 Protocol v2.1 contract evidence missing: "
            f"{paths.w1_contract_json}"
        )
    w1_contract = read_json(paths.w1_contract_json)
    if not isinstance(w1_contract, Mapping):
        raise RuntimeError(
            "W1 Protocol v2.1 contract evidence must be a JSON object"
        )
    validation = amendment.validate_protocol_v2_1_amendment(w1_contract)
    if not (
        validation.get("valid") is True
        and validation.get("digest_verified") is True
    ):
        raise RuntimeError(
            "W1 Protocol v2.1 contract validation failed: "
            f"{validation.get('errors')}"
        )
    if not paths.parent_contract_json.is_file():
        raise RuntimeError(
            "Parent Protocol v2 contract evidence missing: "
            f"{paths.parent_contract_json}"
        )
    parent_contract = read_json(paths.parent_contract_json)
    parent_validation = contract.validate_protocol_v2_contract(
        parent_contract
    )
    if not (
        parent_validation.get("valid") is True
        and parent_validation.get("digest_verified") is True
    ):
        raise RuntimeError(
            "Parent Protocol v2 contract validation failed: "
            f"{parent_validation.get('errors')}"
        )
    parent_sha = str(parent_contract["protocol_sha256"])
    if w1_contract.get("parent_protocol_v2_sha256") != parent_sha:
        raise RuntimeError(
            "Protocol v2.1 parent lineage digest mismatch: "
            f"{w1_contract.get('parent_protocol_v2_sha256')!r} != "
            f"{parent_sha!r}"
        )
    parent_file_sha = sha256_file(paths.parent_contract_json)
    if (
        parent_file_sha is not None
        and w1_contract.get("parent_protocol_v2_contract_file_sha256")
        != parent_file_sha
    ):
        raise RuntimeError(
            "Protocol v2.1 parent contract file SHA-256 mismatch"
        )
    classification = amendment.classify_lock1_cluster_count_status_v2_1(
        int(k_realized),
        contract=w1_contract,
    )
    parent_classification = contract.classify_lock1_cluster_count_status(
        int(k_realized), contract=parent_contract
    )
    if parent_classification.get("status") != classification.get("status"):
        raise RuntimeError(
            "Protocol v2 and v2.1 Lock-1 classification divergence: "
            f"{parent_classification.get('status')!r} != "
            f"{classification.get('status')!r}"
        )
    allowed = {
        contract.LOCK1_STATE_BLOCKED_HARD_MIN_NOT_MET,
        contract.LOCK1_STATE_HARD_MIN_MET_TARGET_NOT_MET,
        contract.LOCK1_STATE_TARGET_MET_PENDING_OTHER_GATES,
    }
    status = classification.get("status")
    if status not in allowed:
        raise RuntimeError(f"unexpected Lock-1 status: {status!r}")
    expected_lock1_allowed = False
    protocol_v2_1_sha = str(w1_contract["protocol_v2_1_sha256"])
    parent_protocol_v2_sha = str(w1_contract["parent_protocol_v2_sha256"])
    return {
        **classification,
        "protocol_version": str(
            w1_contract.get("protocol_version", "2.1.0-draft-amendment")
        ),
        "protocol_v2_1_sha256": protocol_v2_1_sha,
        "parent_protocol_v2_sha256": parent_protocol_v2_sha,
        "protocol_sha256": protocol_v2_1_sha,
        "lock1_sealing_allowed": expected_lock1_allowed,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "STAGE2_TRAINING_AUTHORIZED": False,
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "allowed_state_strings": sorted(allowed),
        "contract_module": str(paths.contract_module),
        "amendment_module": str(paths.amendment_module),
        "w1_contract_json": str(paths.w1_contract_json),
    }


def _manifest_structural_metadata_gate(
    manifest_entry: Mapping[str, Any],
) -> str | None:
    try:
        resolution = float(manifest_entry.get("resolution"))
        r_free = float(manifest_entry.get("r_free"))
    except (TypeError, ValueError):
        return "resolution_or_r_free_missing"
    if not (math.isfinite(resolution) and math.isfinite(r_free)):
        return "resolution_or_r_free_nonfinite"
    if resolution > RESOLUTION_MAX_ANGSTROM:
        return "resolution_gt_2.5A"
    if r_free > R_FREE_MAX:
        return "r_free_gt_0.28"
    chosen = manifest_entry.get("chosen_ligand") or {}
    try:
        heavy = int(chosen.get("heavy_atoms"))
        mw = float(chosen.get("mw"))
        rotors = int(chosen.get("rotors"))
    except (TypeError, ValueError):
        return "ligand_size_fields_missing"
    if not (
        LIGAND_HEAVY_ATOMS_MIN <= heavy <= LIGAND_HEAVY_ATOMS_MAX
    ):
        return "ligand_heavy_atoms_out_of_range"
    if not (LIGAND_MW_MIN_DA <= mw <= LIGAND_MW_MAX_DA):
        return "ligand_mw_out_of_range"
    if not (0 <= rotors <= LIGAND_ROTATABLE_BONDS_MAX):
        return "ligand_rotatable_bonds_out_of_range"
    if chosen.get("stereo_specified") is not True:
        return "ligand_stereo_not_fully_specified"
    return None


def _compact_cross_audit_for_evidence(
    cross: Mapping[str, Any],
    *,
    train_sample_limit: int = 50,
    worst_sample_limit: int = 20,
) -> dict[str, Any]:
    compact = json.loads(
        json.dumps(
            cross,
            default=str,
        )
    )
    for scope_name in ("P4", "P5b"):
        scope = compact.get(scope_name)
        if not isinstance(scope, dict):
            continue
        for direction in (
            "sequence_forward_candidate_to_train",
            "sequence_reverse_train_to_candidate",
        ):
            block = scope.get(direction)
            if not isinstance(block, dict):
                continue
            train_ids = block.get("train_pdb_hit_ids")
            if isinstance(train_ids, dict):
                for metric, values in list(train_ids.items()):
                    if isinstance(values, list):
                        block.setdefault(
                            "train_pdb_hit_ids_complete_counts", {}
                        )[metric] = len(values)
                        train_ids[metric] = values[:train_sample_limit]
                block["train_pdb_hit_ids_truncated_to_sample"] = True
            worst = block.get("worst_span_b_hits")
            if isinstance(worst, list) and len(worst) > worst_sample_limit:
                block["worst_span_b_hits"] = worst[:worst_sample_limit]
                block["worst_span_b_hits_truncated"] = True
    return compact


def _extract_protected_owner_pdb(target_id: str) -> str | None:
    """Extract canonical uppercase PDB ID from protected FASTA headers like ex:10QF:0."""

    token = str(target_id or "").strip()
    if ":" in token:
        parts = token.split(":")
        if len(parts) >= 2 and parts[1].strip():
            return parts[1].strip().upper()
    if "|" in token:
        parts = token.split("|")
        if len(parts) >= 2 and parts[1].strip():
            return parts[1].strip().upper()
    return None


def analyze_non_prior_g4_protected_pool_separation(
    pb_pdbs: Sequence[str],
    manifest: Mapping[str, Any],
    candidate_universe: Mapping[str, Any],
    reference_bundle: Mapping[str, Any],
    span_hits: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Separate exact self-comparison, intra-1801 sibling, and external non-1801 hits.

    Resolves Stage 2.2 P1-04: protected_full_targets.fasta contains unsealed
    historical post-2025 discovery pools (existing772, priority313) that overlap
    with our 1,801 Option A candidate population. Rather than silently discarding
    all non-prior_g4 comparisons, we separate:
      1) exact_same_pdb_self_match (query_pdb == target_pdb)
      2) intra_1801_pool_sibling (different PDB ID inside our 1,801 pool)
      3) external_non1801_unsealed_discovery_pool (target PDB outside 1,801;
         zero training/docking/evaluation exposure, tracked explicitly for
         sensitivity graph rebuilds).
    """

    pb_set = {str(p).upper() for p in pb_pdbs}
    man_pdbs = {str(p).upper() for p in manifest["entries_by_pdb"]}
    seq_to_non_prior_owners: dict[str, set[tuple[str, str]]] = (
        collections.defaultdict(set)
    )
    non_prior_pdb_ids: set[str] = set()
    for tid, src in reference_bundle["full_sources"].items():
        if src == "prior_g4":
            continue
        seq = reference_bundle["protected_full_fasta"].get(tid)
        if not seq:
            continue
        digest = sequence_sha256(seq)
        owner_pdb = _extract_protected_owner_pdb(tid)
        if owner_pdb:
            seq_to_non_prior_owners[digest].add((str(src), owner_pdb))
            non_prior_pdb_ids.add(owner_pdb)
    q2p: dict[str, list[str]] = collections.defaultdict(list)
    for pdb_id in sorted(pb_set):
        for digest in candidate_universe["screening_hashes_by_pdb"].get(
            pdb_id, []
        ):
            q2p[digest].append(pdb_id)
    same_pdb_self_only: set[str] = set()
    intra_1801_sibling_only: set[str] = set()
    external_non1801_span_b: set[str] = set()
    external_examples: list[dict[str, Any]] = []
    for hit in span_hits:
        flags = evaluate_span_hit(hit)
        if not flags[RULE_SPAN_B]:
            continue
        qhash = _strip_sequence_id_prefix(hit.get("query"))
        thash = _strip_sequence_id_prefix(hit.get("target"))
        if qhash not in q2p or thash not in seq_to_non_prior_owners:
            continue
        owners = seq_to_non_prior_owners[thash]
        target_pdbs = {tp for _, tp in owners}
        for qp in q2p[qhash]:
            if target_pdbs == {qp}:
                same_pdb_self_only.add(qp)
            else:
                other_pdbs = target_pdbs - {qp}
                ext_pdbs = other_pdbs - man_pdbs
                if ext_pdbs:
                    external_non1801_span_b.add(qp)
                    if len(external_examples) < 25:
                        external_examples.append(
                            {
                                "query_pdb_id": qp,
                                "external_target_pdb_ids": sorted(ext_pdbs)[:5],
                                "fident": float(hit.get("fident", 0.0)),
                            }
                        )
                else:
                    intra_1801_sibling_only.add(qp)
    same_pdb_self_only -= external_non1801_span_b | intra_1801_sibling_only
    intra_1801_sibling_only -= external_non1801_span_b
    pdb_self_overlap = sorted(pb_set & non_prior_pdb_ids & man_pdbs)
    pdb_external_overlap = sorted((pb_set & non_prior_pdb_ids) - man_pdbs)
    return {
        "note": (
            "Separates exact self-comparison (same PDB ID) and intra-1801 "
            "Option A pool siblings from cross-structure overlaps against "
            "non-1801 entries in existing772/priority313 (unsealed historical "
            "discovery pools with 0 training, 0 docking, and 0 evaluation "
            "exposure; locked_v1 was never created)."
        ),
        "pdb_id_same_pdb_self_match_count": len(pdb_self_overlap),
        "pdb_id_external_non1801_count": len(pdb_external_overlap),
        "span_b_same_pdb_self_only_count": len(same_pdb_self_only),
        "span_b_intra_1801_sibling_only_count": len(intra_1801_sibling_only),
        "span_b_external_non1801_count": len(external_non1801_span_b),
        "span_b_external_non1801_pdb_ids": sorted(external_non1801_span_b),
        "span_b_total_non_prior_g4_union_count": len(
            same_pdb_self_only
            | intra_1801_sibling_only
            | external_non1801_span_b
        ),
        "external_non1801_sample_hits": external_examples[:15],
    }


def build_stage2_2_evidence(
    paths: EnginePaths | None = None,
    *,
    force_search: bool = False,
    force_lit_scan: bool = False,
    p4_p5b_reference: Mapping[str, Any] | None = None,
    lit_expected_rows: int = LIT_PCBA_EXPECTED_ROWS,
    lit_expected_targets: int = LIT_PCBA_EXPECTED_TARGETS,
    lit_max_workers: int = MAX_MMSEQS_THREADS,
    manifest_expected_entries: int | None = None,
    manifest_expected_preliminary_clusters: int | None = None,
    write_detail: bool = True,
    verbose: bool = False,
) -> dict[str, Any]:
    """Execute the complete Stage 2.2 eligibility gate engine."""

    paths = paths or EnginePaths()
    if paths.default_manifest_is_frozen_1801:
        if manifest_expected_entries is None:
            manifest_expected_entries = 1801
        if manifest_expected_preliminary_clusters is None:
            manifest_expected_preliminary_clusters = 479
    paths.ensure_work_root()
    guard = verify_non_sealing_guard(paths.vault_root)
    manifest = load_population_manifest(
        paths.manifest,
        expected_entries=manifest_expected_entries,
        expected_preliminary_clusters=manifest_expected_preliminary_clusters,
    )
    if verbose:
        print(
            f"[stage2_2] manifest={manifest['n_entries']} entries / "
            f"{manifest['n_preliminary_clusters']} preliminary clusters",
            flush=True,
        )
    w2_detail = load_w2_detail(paths.w2_detail, manifest)
    if verbose:
        print(
            f"[stage2_2] W2 detail loaded: {w2_detail['n_entries']} entries "
            f"status={w2_detail['status']}",
            flush=True,
        )
    sid_sequences = load_option_a_sid_sequences(paths.option_a_fasta)
    reference_bundle = load_reference_bundle(paths)
    candidate_universe = build_candidate_sequence_universe(
        w2_detail, manifest, sid_sequences
    )
    if verbose:
        print(
            f"[stage2_2] candidate sequences: "
            f"{candidate_universe['n_candidate_unique_sequences']} unique",
            flush=True,
        )
    search_results = run_full_chain_searches(
        paths,
        candidate_universe,
        reference_bundle,
        force_search=force_search,
    )
    if verbose:
        print(
            f"[stage2_2] full-chain MMseqs2 searches: span_rows="
            f"{search_results['span_search']['rows']} short_rows="
            f"{search_results['short_search']['rows']}",
            flush=True,
        )
    cluster_graph = build_global_span_b_cluster_graph(
        candidate_universe, reference_bundle, search_results["span_hits"]
    )
    assignment_payload = build_binding_chain_assignments(
        manifest, w2_detail, cluster_graph
    )
    attribution = run_contract_batch_attribution(
        assignment_payload["assignments"],
        precheck_errors_by_pdb=assignment_payload[
            "precheck_errors_by_pdb"
        ],
        paths=paths,
    )
    full_chain_leakage = evaluate_full_chain_leakage(
        paths,
        [
            w2_detail["entries"][e["pdb_id"]]
            for e in sorted(
                manifest["entries"], key=lambda x: str(x["pdb_id"])
            )
            if e["pdb_id"] in w2_detail["entries"]
            and w2_detail["entries"][e["pdb_id"]].get("pb_pass")
        ],
        candidate_universe,
        reference_bundle,
        search_results,
    )
    if verbose:
        print("[stage2_2] full-chain leakage evaluated", flush=True)
    site_leakage = screen_binding_site_gapped_leakage(
        paths,
        [
            w2_detail["entries"][e["pdb_id"]]
            for e in sorted(
                manifest["entries"], key=lambda x: str(x["pdb_id"])
            )
            if e["pdb_id"] in w2_detail["entries"]
            and w2_detail["entries"][e["pdb_id"]].get("pb_pass")
        ],
        reference_bundle,
        force_search=force_search,
    )
    if verbose:
        print(
            f"[stage2_2] site gapped leakage: "
            f"rejected={site_leakage['counts']['rejected_union_count']}",
            flush=True,
        )
    ligand_screen = screen_ligands_against_scopes(
        paths,
        [
            w2_detail["entries"][e["pdb_id"]]
            for e in sorted(
                manifest["entries"], key=lambda x: str(x["pdb_id"])
            )
            if e["pdb_id"] in w2_detail["entries"]
            and w2_detail["entries"][e["pdb_id"]].get("pb_pass")
        ],
        manifest,
        reference_bundle,
    )
    if verbose:
        print("[stage2_2] ligand scope screening complete", flush=True)
    lit_query_records = [
        {
            "pdb_id": pdb_id,
            "canonical_smiles": row["canonical_smiles"],
            "inchikey": row["inchikey"],
        }
        for pdb_id, row in sorted(
            ligand_screen["rows_by_pdb"].items()
        )
        if row.get("status") == "OK" and row.get("canonical_smiles")
    ]
    if verbose:
        print(
            f"[stage2_2] LIT-PCBA streaming scan: "
            f"{len({r['canonical_smiles'] for r in lit_query_records})} "
            f"unique query ligands vs {lit_expected_rows} rows",
            flush=True,
        )
    lit_scan = run_lit_pcba_streaming_scan(
        lit_query_records,
        paths.lit_manifest,
        paths.lit_dir(),
        expected_rows=lit_expected_rows,
        expected_targets=lit_expected_targets,
        max_workers=lit_max_workers,
        force=force_lit_scan,
    )
    if verbose:
        print(
            f"[stage2_2] LIT-PCBA scan rows="
            f"{lit_scan['summary']['n_lit_rows_scanned']} invalid="
            f"{lit_scan['summary']['invalid_rows']} bad_queries="
            f"{lit_scan['summary']['n_bad_queries_union']}",
            flush=True,
        )
    bad_lit_smiles = set(lit_scan.get("bad_canonical_smiles") or [])
    lit_bad_pdbs = sorted(
        pdb_id
        for pdb_id, row in ligand_screen["rows_by_pdb"].items()
        if row.get("canonical_smiles") in bad_lit_smiles
    )
    # ---- Build eligibility funnel over PB-passing entries -----------------
    pb_entries = [
        w2_detail["entries"][e["pdb_id"]]
        for e in sorted(
            manifest["entries"], key=lambda x: str(x["pdb_id"])
        )
        if e["pdb_id"] in w2_detail["entries"]
        and w2_detail["entries"][e["pdb_id"]].get("pb_pass")
    ]
    pb_pdbs = sorted(str(e["pdb_id"]) for e in pb_entries)
    pb_set = set(pb_pdbs)
    non_pb_pdbs = sorted(
        p
        for p in manifest["entries_by_pdb"]
        if p not in pb_set
    )
    non_pb_breakdown: collections.Counter[str] = collections.Counter()
    non_pb_reasons_by_pdb: dict[str, str] = {}
    for pdb_id in non_pb_pdbs:
        normalized = w2_detail["entries"].get(pdb_id)
        reason = (
            str(normalized.get("pb_reason") or "missing_w2_entry")
            if normalized is not None
            else "missing_w2_entry"
        )
        non_pb_reasons_by_pdb[pdb_id] = reason
        if reason == "download_failed":
            non_pb_breakdown["download_failed"] += 1
        elif reason.startswith("structural"):
            non_pb_breakdown["structural_rejected"] += 1
        elif reason.startswith("posebusters"):
            non_pb_breakdown["posebusters_rejected"] += 1
        else:
            non_pb_breakdown["other_fail_closed"] += 1
    pb_attr_assigned = {
        p
        for p in pb_pdbs
        if (
            attribution["results"].get(p) or {}
        ).get("status")
        == "ASSIGNED"
    }
    pb_attr_unknown = pb_set - pb_attr_assigned
    channels: dict[str, set[str]] = {}

    def _add_channel(name: str, values: Iterable[str]) -> None:
        channels[name] = {
            str(v) for v in values if str(v) in pb_set
        }

    _add_channel("binding_chain_attribution_unknown", pb_attr_unknown)
    metadata_gate_reasons: dict[str, list[str]] = {}
    metadata_gate_pdbs: set[str] = set()
    for pdb_id in pb_pdbs:
        reason = _manifest_structural_metadata_gate(
            manifest["entries_by_pdb"][pdb_id]
        )
        if reason:
            metadata_gate_pdbs.add(pdb_id)
            metadata_gate_reasons.setdefault(reason, []).append(pdb_id)
    _add_channel(
        "manifest_structural_or_ligand_metadata_revalidation",
        metadata_gate_pdbs,
    )
    missing_polymer = set()
    for pdb_id in pb_pdbs:
        unresolved = candidate_universe[
            "unresolved_chain_hashes_by_pdb"
        ].get(pdb_id)
        if unresolved or not candidate_universe[
            "screening_hashes_by_pdb"
        ].get(pdb_id):
            missing_polymer.add(pdb_id)
    _add_channel("polymer_chain_sequences_missing", missing_polymer)
    strict_scope = full_chain_leakage["scopes"][SCOPE_STRICT]
    verified_scope = full_chain_leakage["scopes"][SCOPE_VERIFIED]
    combined_scope = full_chain_leakage["scopes"][SCOPE_COMBINED]
    # Primary governing tier enforces Protocol v2 §5.2 & §5.3 VERBATIM on
    # strict_current_g4_scope (prior_g4 ONLY — no self-exclusion of 2025
    # candidates):
    #   - §5.2 full-chain Span B < 0.30 AND mandatory global_pairwise < 0.30
    #   - §5.3 verbatim gapped binding-site identity < 0.40 (no extra coverage
    #     filter)
    #   - §5.4 strict ligand ECFP4 < 0.85 / exact SMILES, IK, PDB = 0 +
    #     LIT-PCBA 1,565,523 rows
    # Extended Span B + Stage 1.5 coverage rule and all other policy variants
    # are rebuilt independently from scratch in policy_graph_rebuilds.
    _add_channel(
        "full_chain_span_b_strict_current_g4_scope",
        strict_scope["rejected_pdb_ids"][RULE_SPAN_B],
    )
    _add_channel(
        "full_chain_global_pairwise_strict_current_g4_scope",
        strict_scope["rejected_pdb_ids"]["global_pairwise"],
    )
    _add_channel(
        "pdb_id_overlap_strict_current_g4_scope",
        strict_scope["rejected_pdb_ids"]["pdb_id_overlap"],
    )
    ligand_rows = ligand_screen["rows_by_pdb"]
    _add_channel(
        "ligand_parse_failed",
        [
            p
            for p in pb_pdbs
            if ligand_rows.get(p, {}).get("status") != "OK"
        ],
    )
    _add_channel(
        "ligand_exact_smiles_or_inchikey_strict_current_g4_scope",
        [
            p
            for p in pb_pdbs
            if (
                ligand_rows.get(p, {})
                .get("scopes", {})
                .get(SCOPE_STRICT, {})
                .get("exact_canonical_smiles")
            )
            or (
                ligand_rows.get(p, {})
                .get("scopes", {})
                .get(SCOPE_STRICT, {})
                .get("exact_inchikey")
            )
        ],
    )
    _add_channel(
        "ligand_ecfp4_ge_0.85_strict_current_g4_scope",
        [
            p
            for p in pb_pdbs
            if ligand_rows.get(p, {})
            .get("scopes", {})
            .get(SCOPE_STRICT, {})
            .get("tanimoto_ge_0.85")
        ],
    )
    _add_channel(
        "binding_site_gapped_true_crystal_ge_0.40",
        site_leakage["counts"]["rejected_true_crystal_pdb_ids"],
    )
    _add_channel(
        "binding_site_gapped_fallback_partial_3d_site_unverified_ge_0.40",
        site_leakage["counts"][
            "rejected_fallback_partial_3d_site_unverified_pdb_ids"
        ],
    )
    _add_channel(
        "binding_site_sequence_missing",
        site_leakage["counts"]["missing_binding_site_sequence_pdb_ids"],
    )
    _add_channel("lit_pcba_ligand_overlap", lit_bad_pdbs)
    reject_union: set[str] = set()
    for values in channels.values():
        reject_union |= values
    clean_pdbs = sorted(pb_set - reject_union)
    clean_entries = [
        w2_detail["entries"][pdb_id] for pdb_id in clean_pdbs
    ]
    if verbose:
        print(
            f"[stage2_2] eligibility funnel (strict Protocol v2 verbatim): "
            f"pb_pass={len(pb_pdbs)} rejected_union={len(reject_union)} "
            f"clean={len(clean_pdbs)}",
            flush=True,
        )
    # Verified-scope sensitivity funnel (does not alter governing clean set).
    verified_channels: dict[str, set[str]] = {}
    for name in (
        "binding_chain_attribution_unknown",
        "manifest_structural_or_ligand_metadata_revalidation",
        "polymer_chain_sequences_missing",
        "binding_site_sequence_missing",
        "ligand_parse_failed",
        "lit_pcba_ligand_overlap",
    ):
        verified_channels[name] = set(channels.get(name, set()))
    verified_channels["full_chain_span_b_verified_g4_scope"] = {
        str(v) for v in verified_scope["rejected_pdb_ids"][RULE_SPAN_B]
    }
    verified_channels["full_chain_global_pairwise_verified_g4_scope"] = {
        str(v) for v in verified_scope["rejected_pdb_ids"]["global_pairwise"]
    }
    verified_channels["pdb_id_overlap_verified_g4_scope"] = {
        str(v)
        for v in verified_scope["rejected_pdb_ids"]["pdb_id_overlap"]
    }
    verified_channels[
        "ligand_exact_smiles_or_inchikey_verified_g4_scope"
    ] = {
        p
        for p in pb_pdbs
        if (
            ligand_rows.get(p, {})
            .get("scopes", {})
            .get(SCOPE_VERIFIED, {})
            .get("exact_canonical_smiles")
        )
        or (
            ligand_rows.get(p, {})
            .get("scopes", {})
            .get(SCOPE_VERIFIED, {})
            .get("exact_inchikey")
        )
    }
    verified_channels["ligand_ecfp4_ge_0.85_verified_g4_scope"] = {
        p
        for p in pb_pdbs
        if ligand_rows.get(p, {})
        .get("scopes", {})
        .get(SCOPE_VERIFIED, {})
        .get("tanimoto_ge_0.85")
    }
    verified_channels["binding_site_gapped_verified_scope"] = {
        str(v)
        for v in site_leakage["counts"]["rejected_verified_scope_pdb_ids"]
    }
    verified_reject_union: set[str] = set()
    for values in verified_channels.values():
        verified_reject_union |= {
            v for v in values if v in pb_set
        }
    verified_clean_among_pb = sorted(pb_set - verified_reject_union)
    strict_clean_verified_clean = sorted(
        set(clean_pdbs) - verified_reject_union
    )
    # ---- Post-eligibility final cluster recomputation (PRIMARY: strict v2 verbatim) ----
    final_result = recompute_final_binding_chain_clusters(
        paths,
        clean_entries,
        candidate_universe,
        reference_bundle,
        force_search=force_search,
        search_tag="final_bc_strict_v2_verbatim",
    )
    selected_rep_pdbs = [
        str(r["pdb_id"]) for r in final_result["representatives"]
    ]
    if verbose:
        print(
            f"[stage2_2] final binding-chain clusters (strict v2 verbatim): "
            f"K_realized={final_result['K_realized']}",
            flush=True,
        )
    preliminary_mapping = compute_preliminary_to_final_cluster_mapping(
        manifest,
        clean_pdbs,
        final_result,
        selected_rep_pdbs,
    )
    if p4_p5b_reference is None:
        if verbose:
            print(
                "[stage2_2] reconstructing P4/P5b training references",
                flush=True,
            )
        p4_p5b_reference = load_p4_p5b_reference(paths)
    cross_audit = cross_audit_p4_p5b(
        paths,
        clean_entries,
        selected_rep_pdbs,
        candidate_universe,
        manifest,
        ligand_screen,
        p4_p5b_reference,
        force_search=force_search,
    )
    if verbose:
        print(
            f"[stage2_2] P4/P5b cross-audit complete: "
            f"P4 span_b={cross_audit['P4']['sequence_forward_candidate_to_train']['candidate_hit_counts']['span_b']} "
            f"P5b span_b={cross_audit['P5b']['sequence_forward_candidate_to_train']['candidate_hit_counts']['span_b']}",
            flush=True,
        )
    # ---- P1-04: Non-prior_g4 protected pool self vs sibling vs external separation ----
    non_prior_g4_separation = analyze_non_prior_g4_protected_pool_separation(
        pb_pdbs,
        manifest,
        candidate_universe,
        reference_bundle,
        search_results["span_hits"],
    )
    # ---- P1-02: Independent post-eligibility graph rebuilds across ALL policy tiers ----
    # Common fail-closed base gates shared by every strict_current_g4_scope tier.
    base_non_seq_site_reject: set[str] = set()
    for base_key in (
        "binding_chain_attribution_unknown",
        "manifest_structural_or_ligand_metadata_revalidation",
        "polymer_chain_sequences_missing",
        "pdb_id_overlap_strict_current_g4_scope",
        "ligand_parse_failed",
        "ligand_exact_smiles_or_inchikey_strict_current_g4_scope",
        "ligand_ecfp4_ge_0.85_strict_current_g4_scope",
        "binding_site_sequence_missing",
        "lit_pcba_ligand_overlap",
    ):
        base_non_seq_site_reject |= set(channels.get(base_key, set()))
    site_verbatim_reject = {
        str(p)
        for p in site_leakage["counts"]["rejected_union_pdb_ids"]
        if str(p) in pb_set
    }
    site_stage15_cov_reject = {
        str(p)
        for p in site_leakage["counts"][
            "stage15_coverage_sensitivity_union_pdb_ids"
        ]
        if str(p) in pb_set
    }
    span_b_rej = {
        str(p)
        for p in strict_scope["rejected_pdb_ids"][RULE_SPAN_B]
        if str(p) in pb_set
    }
    global_pw_rej = {
        str(p)
        for p in strict_scope["rejected_pdb_ids"]["global_pairwise"]
        if str(p) in pb_set
    }
    span_a_rej = {
        str(p)
        for p in strict_scope["rejected_pdb_ids"][RULE_SPAN_A]
        if str(p) in pb_set
    }
    local_rej = {
        str(p)
        for p in strict_scope["rejected_pdb_ids"][RULE_LOCAL]
        if str(p) in pb_set
    }
    ext_non1801_rej = {
        str(p)
        for p in non_prior_g4_separation["span_b_external_non1801_pdb_ids"]
        if str(p) in pb_set
    }

    policy_definitions: list[tuple[str, str, str, set[str]]] = [
        (
            "strict_protocol_v2_verbatim",
            "GOVERNING_PROTOCOL_V2_VERBATIM",
            "Span B < 0.30 + Global Pairwise < 0.30 (§5.2) + Verbatim Gapped Site < 0.40 (§5.3)",
            base_non_seq_site_reject
            | span_b_rej
            | global_pw_rej
            | site_verbatim_reject,
        ),
        (
            "global_pairwise_plus_stage15_site_cov",
            "SENSITIVITY_STAGE15_SITE_COVERAGE",
            "Span B < 0.30 + Global Pairwise < 0.30 (§5.2) + Stage 1.5 Coverage Site < 0.40",
            base_non_seq_site_reject
            | span_b_rej
            | global_pw_rej
            | site_stage15_cov_reject,
        ),
        (
            "span_b_plus_verbatim_site",
            "SENSITIVITY_NO_GLOBAL_PAIRWISE",
            "Span B < 0.30 (omits §5.2 Global Pairwise) + Verbatim Gapped Site < 0.40 (§5.3)",
            base_non_seq_site_reject | span_b_rej | site_verbatim_reject,
        ),
        (
            "span_b_plus_stage15_site_cov",
            "EXTENDED_EXPLORATORY_REQUIRES_PROTOCOL_AMENDMENT",
            "Span B < 0.30 + Stage 1.5 Coverage Site < 0.40 (post-hoc relaxed vs §5.2/§5.3; requires owner amendment)",
            base_non_seq_site_reject | span_b_rej | site_stage15_cov_reject,
        ),
        (
            "span_a_plus_stage15_site_cov",
            "SENSITIVITY_SPAN_A_STAGE15_SITE",
            "Span A < 0.30 + Stage 1.5 Coverage Site < 0.40",
            base_non_seq_site_reject | span_a_rej | site_stage15_cov_reject,
        ),
        (
            "span_a_and_global_plus_verbatim_site",
            "SENSITIVITY_STRICTER_SPAN_A_AND_GLOBAL_VERBATIM",
            "Span A < 0.30 + Global Pairwise < 0.30 + Verbatim Gapped Site < 0.40",
            base_non_seq_site_reject
            | span_a_rej
            | global_pw_rej
            | site_verbatim_reject,
        ),
        (
            "local_strict_plus_verbatim_site",
            "SENSITIVITY_EXTREME_LOCAL_STRICT",
            "Local Strict < 0.30 (unrestricted coverage) + Verbatim Gapped Site < 0.40",
            base_non_seq_site_reject | local_rej | site_verbatim_reject,
        ),
        (
            "strict_protocol_v2_verbatim_excl_external_non1801",
            "DIAGNOSTIC_P1_04_EXCL_UNSEALED_EXTERNAL_DISCOVERY",
            "Strict Protocol v2 Verbatim + additionally excluding non-1801 existing772/priority313 Span B hits",
            base_non_seq_site_reject
            | span_b_rej
            | global_pw_rej
            | site_verbatim_reject
            | ext_non1801_rej,
        ),
    ]

    policy_raw_results: dict[str, dict[str, Any]] = {}
    for policy_id, _tier, _desc, rej_set in policy_definitions:
        pol_clean_pdbs = sorted(pb_set - rej_set)
        if policy_id == "strict_protocol_v2_verbatim":
            rebuilt = final_result
        else:
            pol_entries = [w2_detail["entries"][p] for p in pol_clean_pdbs]
            rebuilt = recompute_final_binding_chain_clusters(
                paths,
                pol_entries,
                candidate_universe,
                reference_bundle,
                force_search=force_search,
                search_tag=f"final_bc_{policy_id}",
            )
        policy_raw_results[policy_id] = {
            "clean_pdbs": pol_clean_pdbs,
            "rejected_count": len(rej_set),
            "rebuilt": rebuilt,
        }

    # Reference baseline cluster map from extended Span B + Stage 1.5 coverage
    # to quantify stale-survival vs true-graph-rebuild delta (P1-02).
    ext_baseline_cluster_by_pdb = policy_raw_results[
        "span_b_plus_stage15_site_cov"
    ]["rebuilt"]["structure_final_cluster_by_pdb"]
    ext_baseline_rep_pdbs = {
        str(r["pdb_id"])
        for r in policy_raw_results["span_b_plus_stage15_site_cov"][
            "rebuilt"
        ]["representatives"]
    }

    policy_graph_rebuilds: dict[str, dict[str, Any]] = {}
    for policy_id, tier, desc, _rej_set in policy_definitions:
        raw = policy_raw_results[policy_id]
        rebuilt = raw["rebuilt"]
        pol_clean = raw["clean_pdbs"]
        pol_clean_set = set(pol_clean)
        stale_clusters = {
            ext_baseline_cluster_by_pdb[p]
            for p in pol_clean
            if p in ext_baseline_cluster_by_pdb
        }
        pol_lock1 = classify_lock1_with_contract(
            int(rebuilt["K_realized"]), paths
        )
        policy_graph_rebuilds[policy_id] = {
            "tier": tier,
            "description": desc,
            "independent_graph_rebuilt": True,
            "pb_rejected_union_count": raw["rejected_count"],
            "clean_structure_count": len(pol_clean),
            "rebuilt_K_realized": int(rebuilt["K_realized"]),
            "stale_cluster_survival_vs_extended_span_b": len(stale_clusters),
            "graph_rebuild_vs_stale_delta": (
                int(rebuilt["K_realized"]) - len(stale_clusters)
            ),
            "extended_span_b_reps_surviving_count": len(
                ext_baseline_rep_pdbs & pol_clean_set
            ),
            "reference_linked_final_cluster_count": int(
                rebuilt["reference_linked_final_cluster_count"]
            ),
            "reference_linked_excluded_count": len(
                rebuilt["reference_linked_excluded_pdb_ids"]
            ),
            "final_unknown_count": len(rebuilt["final_unknown_pdb_ids"]),
            "lock1_status": pol_lock1["status"],
            "lock1_sealing_allowed": bool(pol_lock1["lock1_sealing_allowed"]),
            "protocol_v2_1_sha256": pol_lock1["protocol_v2_1_sha256"],
            "parent_protocol_v2_sha256": (
                pol_lock1["parent_protocol_v2_sha256"]
            ),
            "meets_hard_min_100": int(rebuilt["K_realized"]) >= 100,
            "meets_target_150": int(rebuilt["K_realized"]) >= 150,
            "representative_pdb_ids": sorted(
                str(r["pdb_id"]) for r in rebuilt["representatives"]
            ),
        }

    # Explicit nested overlap between two recommended tiers (Strict Verbatim vs Extended Span B).
    strict_v2_clean_set = set(
        policy_raw_results["strict_protocol_v2_verbatim"]["clean_pdbs"]
    )
    extended_sb_clean_set = set(
        policy_raw_results["span_b_plus_stage15_site_cov"]["clean_pdbs"]
    )
    strict_v2_rep_set = set(
        policy_graph_rebuilds["strict_protocol_v2_verbatim"][
            "representative_pdb_ids"
        ]
    )
    extended_sb_rep_set = set(
        policy_graph_rebuilds["span_b_plus_stage15_site_cov"][
            "representative_pdb_ids"
        ]
    )
    two_tier_overlap = {
        "strict_verbatim_is_subset_of_extended_span_b": bool(
            strict_v2_clean_set <= extended_sb_clean_set
        ),
        "strict_verbatim_clean_count": len(strict_v2_clean_set),
        "extended_span_b_clean_count": len(extended_sb_clean_set),
        "shared_clean_structures_count": len(
            strict_v2_clean_set & extended_sb_clean_set
        ),
        "strict_verbatim_rebuilt_K": policy_graph_rebuilds[
            "strict_protocol_v2_verbatim"
        ]["rebuilt_K_realized"],
        "extended_span_b_rebuilt_K": policy_graph_rebuilds[
            "span_b_plus_stage15_site_cov"
        ]["rebuilt_K_realized"],
        "shared_representative_pdb_count": len(
            strict_v2_rep_set & extended_sb_rep_set
        ),
        "note": (
            "The strict Protocol v2 verbatim pool is strictly nested inside "
            "the extended Span B + Stage 1.5 coverage pool; the two tiers "
            "overlap and are NOT independent cohorts."
        ),
    }

    # Backwards-compatible summary dict reflecting exact rebuilt cluster counts.
    full_chain_rule_sensitivities = {
        "global_pairwise_ge_0.30_strict_prior_g4": {
            "pb_rejected_count": len(global_pw_rej),
            "clean_remaining_count": policy_graph_rebuilds[
                "global_pairwise_plus_stage15_site_cov"
            ]["clean_structure_count"],
            "final_clusters_remaining_count": policy_graph_rebuilds[
                "global_pairwise_plus_stage15_site_cov"
            ]["rebuilt_K_realized"],
            "independent_graph_rebuilt": True,
        },
        "span_a_ge_0.30_strict_prior_g4": {
            "pb_rejected_count": len(span_a_rej),
            "clean_remaining_count": policy_graph_rebuilds[
                "span_a_plus_stage15_site_cov"
            ]["clean_structure_count"],
            "final_clusters_remaining_count": policy_graph_rebuilds[
                "span_a_plus_stage15_site_cov"
            ]["rebuilt_K_realized"],
            "independent_graph_rebuilt": True,
        },
        "local_strict_ge_0.30_strict_prior_g4": {
            "pb_rejected_count": len(local_rej),
            "clean_remaining_count": policy_graph_rebuilds[
                "local_strict_plus_verbatim_site"
            ]["clean_structure_count"],
            "final_clusters_remaining_count": policy_graph_rebuilds[
                "local_strict_plus_verbatim_site"
            ]["rebuilt_K_realized"],
            "independent_graph_rebuilt": True,
        },
    }
    combined_protected_self_overlap_diagnostic = {
        **non_prior_g4_separation,
        "pb_pdb_id_overlap_count": len(
            set(combined_scope["rejected_pdb_ids"]["pdb_id_overlap"]) & pb_set
        ),
        "pb_full_chain_span_b_overlap_count": len(
            set(combined_scope["rejected_pdb_ids"][RULE_SPAN_B]) & pb_set
        ),
    }
    lock1_classification = classify_lock1_with_contract(
        final_result["K_realized"], paths
    )
    # ---- Denominator conservation assertions ------------------------------
    non_pb_count = len(non_pb_pdbs)
    n_manifest = int(manifest["n_entries"])
    conservation = {
        "manifest_entries": n_manifest,
        "non_pb_pass": non_pb_count,
        "pb_pass": len(pb_pdbs),
        "manifest_equals_non_pb_plus_pb": bool(
            n_manifest == non_pb_count + len(pb_pdbs)
        ),
        "attribution_batch_total_pdbs": int(attribution["total_pdbs"]),
        "attribution_batch_equals_manifest": bool(
            int(attribution["total_pdbs"]) == n_manifest
        ),
        "pb_attribution_assigned": len(pb_attr_assigned),
        "pb_attribution_unknown": len(pb_attr_unknown),
        "pb_pass_equals_assigned_plus_unknown": bool(
            len(pb_pdbs)
            == len(pb_attr_assigned) + len(pb_attr_unknown)
        ),
        "pb_pass_equals_clean_plus_rejected_union": bool(
            len(pb_pdbs) == len(clean_pdbs) + len(reject_union)
        ),
        "clean_eligible": len(clean_pdbs),
        "governing_rejected_union": len(reject_union),
        "clean_equals_final_unknown_plus_reference_linked_plus_final_members": bool(
            len(clean_pdbs)
            == len(final_result["final_unknown_pdb_ids"])
            + len(final_result["reference_linked_excluded_pdb_ids"])
            + len(final_result["structure_final_cluster_by_pdb"])
        ),
        "clean_equals_cluster_member_sum_plus_excluded": bool(
            sum(
                int(r["cluster_member_count"])
                for r in final_result["representatives"]
            )
            + len(final_result["final_unknown_pdb_ids"])
            + len(final_result["reference_linked_excluded_pdb_ids"])
            == len(clean_pdbs)
        ),
        "k_realized_equals_representative_count": bool(
            int(final_result["K_realized"])
            == len(final_result["representatives"])
        ),
        "preliminary_cluster_count": int(manifest["n_preliminary_clusters"]),
        "preliminary_histogram_sum_equals_preliminary_count": bool(
            sum(
                preliminary_mapping[
                    "preliminary_clusters_yielding_clean_structures_histogram"
                ].values()
            )
            == int(manifest["n_preliminary_clusters"])
        ),
        "preliminary_clean_count_sum_equals_clean_count": bool(
            sum(
                preliminary_mapping[
                    "preliminary_cluster_clean_structure_counts"
                ].values()
            )
            == len(clean_pdbs)
        ),
        "lock1_status_matches_k_realized": bool(
            int(lock1_classification["n_independent_clusters"])
            == int(final_result["K_realized"])
        ),
        "all_conservation_checks_pass": False,
    }
    conservation["all_conservation_checks_pass"] = bool(
        all(
            value
            for key, value in conservation.items()
            if isinstance(value, bool)
            and key != "all_conservation_checks_pass"
        )
    )
    if not conservation["all_conservation_checks_pass"]:
        failed = [
            key
            for key, value in conservation.items()
            if isinstance(value, bool) and not value
        ]
        raise RuntimeError(
            f"Stage 2.2 denominator conservation failed: {failed}"
        )
    # ---- Full per-candidate detail (persistent work dir only) --------------
    detail_rows: list[dict[str, Any]] = []
    for manifest_entry in sorted(
        manifest["entries"], key=lambda x: str(x["pdb_id"])
    ):
        pdb_id = str(manifest_entry["pdb_id"])
        normalized = w2_detail["entries"].get(pdb_id)
        attr = attribution["results"].get(pdb_id) or {}
        ligand_row = ligand_rows.get(pdb_id) or {}
        final_cid = final_result["structure_final_cluster_by_pdb"].get(
            pdb_id
        )
        detail_rows.append(
            {
                "pdb_id": pdb_id,
                "preliminary_cluster_id": manifest_entry[
                    "preliminary_cluster_id"
                ],
                "pb_pass": bool(normalized and normalized.get("pb_pass")),
                "pb_reason": (
                    normalized.get("pb_reason")
                    if normalized is not None
                    else "missing_w2_entry"
                ),
                "attribution_status": attr.get("status"),
                "assigned_cluster_id": attr.get("assigned_cluster_id"),
                "attribution_mode": attr.get("attribution_mode"),
                "leakage_audit_cluster_ids": attr.get(
                    "leakage_audit_cluster_ids", []
                ),
                "attribution_validation_errors": attr.get(
                    "validation_errors", []
                ),
                "governing_rejection_channels": sorted(
                    name
                    for name, values in channels.items()
                    if pdb_id in values
                ),
                "clean_eligible": pdb_id in set(clean_pdbs),
                "final_cluster_id": final_cid,
                "selected_representative": pdb_id
                in set(selected_rep_pdbs),
                "ligand_canonical_smiles": ligand_row.get(
                    "canonical_smiles"
                ),
                "ligand_inchikey": ligand_row.get("inchikey"),
                "ligand_scope_results": {
                    scope_name: (
                        ligand_row.get("scopes", {}).get(scope_name)
                    )
                    for scope_name in SCOPE_ORDER
                },
            }
        )
    detail_payload = {
        "schema": "stage2_2_w3_full_candidate_detail/1.0.0",
        "generated_at_utc": utc_now(),
        "manifest_sha256": manifest["sha256"],
        "w2_detail_sha256": w2_detail["sha256"],
        "candidates": detail_rows,
        "governing_channels": {
            name: sorted(values) for name, values in channels.items()
        },
        "binding_chain_attribution_results": {
            pdb_id: {
                key: value
                for key, value in result.items()
                if key not in {"original_sequence_ids"}
            }
            for pdb_id, result in attribution["results"].items()
            if result.get("status") == "ASSIGNED"
        },
        "final_recomputation": {
            key: value
            for key, value in final_result.items()
            if key
            not in {
                "representatives",
                "structure_final_cluster_by_pdb",
            }
        },
        "preliminary_mapping": preliminary_mapping,
        "p4_p5b_cross_audit": cross_audit,
    }
    detail_info = None
    if write_detail:
        detail_path = paths.detail_dir() / "full_candidate_detail.json"
        detail_bytes = write_json_atomic(detail_path, detail_payload)
        detail_info = {
            "path": str(detail_path),
            "bytes": detail_path.stat().st_size,
            "sha256": detail_bytes,
        }
    compact_cross = _compact_cross_audit_for_evidence(cross_audit)
    evidence: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "generated_at_utc": utc_now(),
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "version": VERSION,
        "label": LABEL,
        "status": "COMPLETED",
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "guard": guard,
        "thresholds": {
            "resolution_max_angstrom": RESOLUTION_MAX_ANGSTROM,
            "r_free_max": R_FREE_MAX,
            "binding_site_contact_cutoff_angstrom": (
                BINDING_SITE_CONTACT_CUTOFF_ANGSTROM
            ),
            "full_chain_min_fident": FULL_CHAIN_MIN_FIDENT,
            "full_chain_min_coverage": FULL_CHAIN_MIN_COVERAGE,
            "binding_site_min_identity": BINDING_SITE_MIN_IDENTITY,
            "ligand_ecfp4_tanimoto_max": LIGAND_ECFP4_TANIMOTO_MAX,
            "morgan_radius": MORGAN_ECFP4_RADIUS,
            "morgan_nbits": MORGAN_ECFP4_NBITS,
            "max_mmseqs_threads": MAX_MMSEQS_THREADS,
            "lit_pcba_expected_rows": LIT_PCBA_EXPECTED_ROWS,
            "lit_pcba_expected_targets": LIT_PCBA_EXPECTED_TARGETS,
            "lit_pcba_max_invalid_rows": LIT_PCBA_MAX_INVALID_ROWS,
        },
        "input_provenance": {
            "manifest": {
                "path": manifest["path"],
                "sha256": manifest["sha256"],
                "bytes": manifest["bytes"],
                "n_entries": manifest["n_entries"],
                "n_preliminary_clusters": manifest[
                    "n_preliminary_clusters"
                ],
                "schema_id": manifest.get("schema_id"),
                "window": manifest.get("window"),
                "reference_scope": manifest.get("reference_scope"),
                "rule": manifest.get("rule"),
            },
            "w2_detail": {
                "path": w2_detail["path"],
                "sha256": w2_detail["sha256"],
                "bytes": w2_detail["bytes"],
                "schema_id": w2_detail.get("schema_id"),
                "status": w2_detail.get("status"),
                "n_entries": w2_detail["n_entries"],
                "entries_container_key": w2_detail[
                    "entries_container_key"
                ],
            },
            "option_a_sequence_fasta": {
                "path": str(paths.option_a_fasta),
                "sha256": sha256_file(paths.option_a_fasta),
                "records": len(sid_sequences),
            },
            "reference_bundle": {
                **reference_bundle["counts"],
                "scope_sets_path": reference_bundle["scope_sets_path"],
                "scope_sets_sha256": reference_bundle["scope_sets_sha256"],
                "ref_full_fasta_path": reference_bundle[
                    "ref_full_fasta_path"
                ],
                "ref_full_fasta_sha256": reference_bundle[
                    "ref_full_fasta_sha256"
                ],
                "ref_site_fasta_path": reference_bundle[
                    "ref_site_fasta_path"
                ],
                "ref_site_fasta_sha256": reference_bundle[
                    "ref_site_fasta_sha256"
                ],
                "protected_refs_path": reference_bundle[
                    "protected_refs_path"
                ],
                "protected_refs_sha256": reference_bundle[
                    "protected_refs_sha256"
                ],
                "protected_full_fasta_sha256": reference_bundle[
                    "protected_full_fasta_sha256"
                ],
                "protected_site_fasta_sha256": reference_bundle[
                    "protected_site_fasta_sha256"
                ],
            },
            "lit_pcba_manifest": {
                "path": str(paths.lit_manifest),
                "sha256": lit_scan.get("manifest_sha256"),
                "declared_total_rows": lit_scan["summary"][
                    "declared_total_rows"
                ],
                "targets_scanned": lit_scan["summary"][
                    "n_targets_scanned"
                ],
            },
            "p4_p5b_reference": p4_p5b_reference.get("provenance"),
            "contract_module": {
                "path": str(paths.contract_module),
                "sha256": sha256_file(paths.contract_module),
            },
            "amendment_module": {
                "path": str(paths.amendment_module),
                "sha256": sha256_file(paths.amendment_module),
            },
            "w1_protocol_v2_1_contract": {
                "path": str(paths.w1_contract_json),
                "sha256": sha256_file(paths.w1_contract_json),
                "protocol_v2_1_sha256": lock1_classification[
                    "protocol_v2_1_sha256"
                ],
                "parent_protocol_v2_sha256": lock1_classification[
                    "parent_protocol_v2_sha256"
                ],
            },
            "full_candidate_detail": detail_info,
        },
        "w2_funnel": {
            "manifest_entries": n_manifest,
            "pb_pass_count": len(pb_pdbs),
            "non_pb_pass_count": non_pb_count,
            "non_pb_breakdown": dict(sorted(non_pb_breakdown.items())),
            "non_pb_reason_counts": dict(
                sorted(
                    collections.Counter(
                        non_pb_reasons_by_pdb.values()
                    ).items()
                )
            ),
            "pb_pass_pdb_ids": pb_pdbs,
            "non_pb_pass_pdb_ids": non_pb_pdbs,
            "conservation": conservation,
        },
        "binding_chain_attribution": {
            "policy": "binding_chain_anchored_5A_heavy_atom",
            "contact_cutoff_angstrom": (
                BINDING_SITE_CONTACT_CUTOFF_ANGSTROM
            ),
            "batch_total_pdbs": attribution["total_pdbs"],
            "manifest_scope_assigned_count": attribution["assigned_count"],
            "manifest_scope_unknown_count": attribution["unknown_count"],
            "pb_pass_assigned_count": len(pb_attr_assigned),
            "pb_pass_unknown_count": len(pb_attr_unknown),
            "pb_pass_assigned_single_cluster_count": sum(
                1
                for p in pb_attr_assigned
                if not (
                    attribution["results"].get(p) or {}
                ).get("is_multi_cluster_interface")
            ),
            "pb_pass_assigned_multi_cluster_interface_count": sum(
                1
                for p in pb_attr_assigned
                if (
                    attribution["results"].get(p) or {}
                ).get("is_multi_cluster_interface")
            ),
            "unknown_pdb_ids": attribution["unknown_pdb_ids"],
            "unknown_reason_counts": attribution[
                "unknown_reason_counts"
            ],
            "cross_pdb_seq_cluster_conflicts": attribution[
                "cross_pdb_seq_cluster_conflicts"
            ],
            "sequence_graph_components": {
                "candidate_unique_sequences": candidate_universe[
                    "n_candidate_unique_sequences"
                ],
                "metadata_unique_sequences": candidate_universe[
                    "n_metadata_unique_sequences"
                ],
                "reference_unique_sequences": len(
                    reference_bundle["ref_seq_by_hash"]
                ),
                "total_components": cluster_graph["component_count"],
                "reference_linked_components": cluster_graph[
                    "reference_linked_component_count"
                ],
                "span_b_edges": cluster_graph["edge_count"],
            },
        },
        "full_chain_sequence_leakage": {
            "span_b_definition": (
                "fident >= 0.30 AND min(query_span_coverage, "
                "target_span_coverage) >= 0.80 using exact aligned-span "
                "(end - start + 1) / sequence_length"
            ),
            "global_pairwise_definition": (
                "Biopython global PairwiseAligner identities / "
                "max(1, min(len_a, len_b)) >= 0.30"
            ),
            "span_a_sensitivity_definition": (
                "fident >= 0.30 AND max(query_span_coverage, "
                "target_span_coverage) >= 0.80"
            ),
            "local_strict_sensitivity_definition": (
                "fident >= 0.30 unrestricted coverage"
            ),
            "union_fail_closed_all_polymer_chains": True,
            "scopes": {
                scope_name: {
                    "full_chain_target_sequence_rows": block[
                        "full_chain_target_sequence_rows"
                    ],
                    "pdb_reference_ids": block["pdb_reference_ids"],
                    "channel_rejected_counts": block[
                        "channel_rejected_counts"
                    ],
                    "channel_qualifying_hit_counts": block[
                        "channel_qualifying_hit_counts"
                    ],
                    "rejected_pdb_ids": block["rejected_pdb_ids"],
                    "governing_full_chain_rejected_pdb_ids": block[
                        "governing_full_chain_rejected_pdb_ids"
                    ],
                    "span_b_vs_global_pairwise_discrepancy": block[
                        "span_b_vs_global_pairwise_discrepancy"
                    ],
                    "global_pairwise": block["global_pairwise"],
                    "worst_span_b_hits": block[
                        "worst_span_b_hits"
                    ],
                    "worst_span_a_hits": block[
                        "worst_span_a_hits"
                    ],
                    "worst_local_strict_hits": block[
                        "worst_local_strict_hits"
                    ],
                }
                for scope_name, block in full_chain_leakage[
                    "scopes"
                ].items()
            }
            | {
                "search_provenance": {
                    "span_search": full_chain_leakage[
                        "span_search_provenance"
                    ],
                    "short_search": full_chain_leakage[
                        "short_search_provenance"
                    ],
                    "fastas": full_chain_leakage["fastas"],
                }
            },
        },
        "binding_site_gapped_leakage": {
            **site_leakage["counts"],
            "gapped_identity_definition": (
                "exact identical non-gap columns in qaln/taln / alnlen"
            ),
            "gapped_validation": site_leakage["gapped_validation"],
            "target_fasta": site_leakage["target_fasta"],
            "worst_hits": site_leakage["worst_hits"],
            "search_provenance": site_leakage["search_provenance"],
            "n_query_records": site_leakage["n_query_records"],
            "n_target_records": site_leakage["n_target_records"],
            "site_sequences_union_fail_closed": site_leakage[
                "site_sequences_union_fail_closed"
            ],
        },
        "ligand_zero_leakage": {
            "morgan_radius": MORGAN_ECFP4_RADIUS,
            "morgan_nbits": MORGAN_ECFP4_NBITS,
            "tanimoto_threshold": LIGAND_ECFP4_TANIMOTO_MAX,
            "exact_match_policy": "zero_allowed",
            "scopes": {
                scope_name: ligand_screen["scopes"][scope_name]
                for scope_name in SCOPE_ORDER
            },
        },
        "lit_pcba_scan": {
            "summary": lit_scan["summary"],
            "manifest_path": lit_scan["manifest_path"],
            "manifest_sha256": lit_scan["manifest_sha256"],
            "bad_canonical_smiles": lit_scan[
                "bad_canonical_smiles"
            ],
            "lit_bad_pdb_ids": lit_bad_pdbs,
            "hits": lit_scan["hits"],
            "per_file_summary": lit_scan["per_file_summary"],
            "input_files": lit_scan["input_files"],
            "provenance": lit_scan["provenance"],
            "cache_hit": lit_scan.get("cache_hit"),
            "row_count_matches_declared_total": bool(
                lit_scan["summary"]["n_lit_rows_scanned"]
                == int(lit_expected_rows)
            ),
            "invalid_rows_zero": bool(
                int(lit_scan["summary"]["invalid_rows"]) == 0
            ),
            "library_inchikey_note": (
                "LIT-PCBA TSV files contain ligand_id and smiles columns; "
                "exact canonical SMILES identity enforces exact structure "
                "match. If a file supplies an inchikey column, exact "
                "InChIKey identity is additionally compared directly."
            ),
        },
        "eligibility_funnel": {
            "pb_pass_count": len(pb_pdbs),
            "governing_channel_rejected_counts": {
                name: len(values)
                for name, values in sorted(channels.items())
            },
            "governing_channel_rejected_pdb_ids": {
                name: sorted(values)
                for name, values in sorted(channels.items())
            },
            "governing_rejected_union_count": len(reject_union),
            "governing_rejected_union_pdb_ids": sorted(reject_union),
            "clean_eligible_count": len(clean_pdbs),
            "clean_eligible_pdb_ids": clean_pdbs,
            "verified_scope_sensitivity": {
                "verified_channel_rejected_counts": {
                    name: len(values)
                    for name, values in sorted(
                        verified_channels.items()
                    )
                },
                "verified_rejected_union_count": len(
                    verified_reject_union
                ),
                "verified_clean_among_pb_count": len(
                    verified_clean_among_pb
                ),
                "strict_clean_also_verified_clean_count": len(
                    strict_clean_verified_clean
                ),
                "strict_clean_lost_under_verified_scope": sorted(
                    set(clean_pdbs) - set(strict_clean_verified_clean)
                ),
            },
            "full_chain_rule_sensitivities": full_chain_rule_sensitivities,
            "policy_graph_rebuilds": policy_graph_rebuilds,
            "two_tier_overlap": two_tier_overlap,
            "combined_protected_self_overlap_diagnostic": (
                combined_protected_self_overlap_diagnostic
            ),
            "governing_policy_id": "strict_protocol_v2_verbatim",
            "clean_equals_pb_minus_rejected_union": bool(
                len(clean_pdbs) == len(pb_pdbs) - len(reject_union)
            ),
        },
        "final_independent_binding_chain_clusters": {
            "recomputation_after_all_gates": True,
            "K_realized": int(final_result["K_realized"]),
            "representatives": final_result["representatives"],
            "final_cluster_ids": final_result["final_cluster_ids"],
            "reference_linked_final_cluster_count": int(
                final_result["reference_linked_final_cluster_count"]
            ),
            "reference_linked_excluded_count": len(
                final_result["reference_linked_excluded_pdb_ids"]
            ),
            "reference_linked_excluded_pdb_ids": final_result[
                "reference_linked_excluded_pdb_ids"
            ],
            "selected_representative_reference_linked_count": 0,
            "final_unknown_count": len(
                final_result["final_unknown_pdb_ids"]
            ),
            "final_unknown_pdb_ids": final_result[
                "final_unknown_pdb_ids"
            ],
            "final_unknown_reasons": final_result[
                "final_unknown_reasons"
            ],
            "search_provenance": final_result["search_provenance"],
            "final_graph": final_result["final_graph"],
            "attribution_batch_summary": final_result[
                "attribution_batch_summary"
            ],
            "representative_selection_order": (
                "(resolution_combined ascending, R_free ascending, "
                "pdb_id lexicographically ascending)"
            ),
        },
        "preliminary_to_final_cluster_mapping": preliminary_mapping,
        "p4_p5b_cross_leakage_audit": compact_cross,
        "lock1_classification": lock1_classification,
        "limitations": [
            (
                "Research-discovery eligibility gate evidence only: no "
                "network, mmCIF downloads, docking, model training/inference, "
                "RMSD evaluation, GPU, or Torch was used by W3."
            ),
            (
                "Lock-1 is NOT sealed; locked_v1/ is absent, vault_sealed is "
                "False, STAGE2_TRAINING_AUTHORIZED is False, G4/G6 remain "
                "BLOCKED, and all five claim flags remain False."
            ),
            (
                "The 4,775 full-chain fallback rows in protected_site_targets."
                "fasta are honestly labelled PARTIAL_3D_SITE_UNVERIFIED; no "
                "certified 3D-site zero-leakage claim is made for that portion."
            ),
            (
                "LIT-PCBA TSV library rows provide ligand_id and smiles only; "
                "exact canonical isomeric SMILES matching enforces exact "
                "structure identity (and direct InChIKey comparison is "
                "performed whenever an inchikey column is present)."
            ),
            (
                "P4/P5b cross-leakage imposes no training authorization; "
                "any overlap counts are reported honestly and the future "
                "owner-approved Lock-1/training gate remains outstanding."
            ),
        ],
    }
    evidence_text = json.dumps(evidence, indent=2) + "\n"
    if len(evidence_text.encode("utf-8")) >= MAX_EVIDENCE_BYTES:
        raise RuntimeError(
            f"committed evidence JSON would be >= {MAX_EVIDENCE_BYTES} bytes: "
            f"{len(evidence_text.encode('utf-8'))}"
        )
    return evidence


def render_stage2_2_markdown(evidence: Mapping[str, Any]) -> str:
    w2 = evidence["w2_funnel"]
    attribution = evidence["binding_chain_attribution"]
    funnel = evidence["eligibility_funnel"]
    final_clusters = evidence[
        "final_independent_binding_chain_clusters"
    ]
    prelim = evidence["preliminary_to_final_cluster_mapping"]
    lock1 = evidence["lock1_classification"]
    cross = evidence["p4_p5b_cross_leakage_audit"]
    lit = evidence["lit_pcba_scan"]["summary"]
    site = evidence["binding_site_gapped_leakage"]
    ligand = evidence["ligand_zero_leakage"]["scopes"]
    full = evidence["full_chain_sequence_leakage"]["scopes"]
    lines = [
        "# Step 11 Stage 2.2 · W3 Leakage, Binding-Chain Attribution & Final Cluster Engine",
        "",
        f"- **Schema:** `{evidence['schema_id']}`",
        f"- **Generated (UTC):** `{evidence['generated_at_utc']}`",
        f"- **Status:** `{evidence['status']}`",
        f"- **Guards:** `locked_v1_exists={evidence['locked_v1_exists']}`, "
        f"`vault_sealed={evidence['vault_sealed']}`, "
        f"`STAGE2_TRAINING_AUTHORIZED={evidence['STAGE2_TRAINING_AUTHORIZED']}`, "
        f"`G4_STATUS={evidence['G4_STATUS']}`, "
        f"`G6_STATUS={evidence['G6_STATUS']}`",
        "- **Claim flags:** all five `False`.",
        "- **Zero-Torch runtime:** "
        f"`{evidence['guard']['zero_torch_runtime']}`; network calls = "
        f"`{evidence['guard']['network_calls']}`, mmCIF downloads = "
        f"`{evidence['guard']['mmcif_downloads']}`.",
        "",
        "## 1. W2 structural/PB funnel and attribution",
        "",
        f"- Manifest entries: **{w2['manifest_entries']:,}** "
        f"(479 preliminary clusters when frozen manifest is used).",
        f"- PB-passing structures: **{w2['pb_pass_count']:,}**; "
        f"non-PB-passing: **{w2['non_pb_pass_count']:,}** "
        f"`{w2['non_pb_breakdown']}`.",
        f"- Binding-chain batch attribution: total "
        f"**{attribution['batch_total_pdbs']:,}**, assigned "
        f"**{attribution['manifest_scope_assigned_count']:,}**, unknown "
        f"**{attribution['manifest_scope_unknown_count']:,}**; among PB-pass: "
        f"assigned **{attribution['pb_pass_assigned_count']:,}** "
        f"(single-cluster **{attribution['pb_pass_assigned_single_cluster_count']:,}**, "
        f"multi-cluster interface **{attribution['pb_pass_assigned_multi_cluster_interface_count']:,}**), "
        f"unknown **{attribution['pb_pass_unknown_count']:,}**.",
        "",
        "## 2. Zero-leakage gates (governing strict scope)",
        "",
        "| Gate | PB-passing structures | Notes |",
        "|---|---:|---|",
        f"| Full-chain Span B `< 0.30` (strict scope) | rejected "
        f"**{full['strict_current_g4_scope']['channel_rejected_counts']['span_b']:,}** | "
        f"Span A sens. {full['strict_current_g4_scope']['channel_rejected_counts']['span_a']:,}, "
        f"local sens. {full['strict_current_g4_scope']['channel_rejected_counts']['local_strict']:,}, "
        f"global pairwise {full['strict_current_g4_scope']['channel_rejected_counts']['global_pairwise']:,} |",
        f"| Full-chain Span B `< 0.30` (verified sens.) | rejected "
        f"**{full['verified_g4_scope']['channel_rejected_counts']['span_b']:,}** | "
        f"global pairwise {full['verified_g4_scope']['channel_rejected_counts']['global_pairwise']:,} |",
        f"| Binding-site gapped `< 0.40` | rejected "
        f"**{site['rejected_union_count']:,}** | true crystal "
        f"{site['rejected_true_crystal_site_count']:,}, fallback "
        f"`{site['fallback_portion_label']}` "
        f"{site['rejected_fallback_partial_3d_site_unverified_count']:,}, "
        f"missing {len(site['missing_binding_site_sequence_pdb_ids']):,} |",
        f"| Ligand ECFP4 `< 0.85` / exact = 0 (strict) | excluded "
        f"**{ligand['strict_current_g4_scope']['excluded_union_count']:,}** | "
        f"exact SMILES {ligand['strict_current_g4_scope']['exact_smiles_rejected_count']:,}, "
        f"exact InChIKey {ligand['strict_current_g4_scope']['exact_inchikey_rejected_count']:,}, "
        f"ECFP4>=0.85 {ligand['strict_current_g4_scope']['tanimoto_ge_0.85_rejected_count']:,}, "
        f"PDB overlap {ligand['strict_current_g4_scope']['pdb_id_overlap_rejected_count']:,} |",
        f"| LIT-PCBA streaming scan | bad ligands "
        f"**{lit['n_bad_queries_union']:,}** | rows scanned "
        f"**{lit['n_lit_rows_scanned']:,}** / declared "
        f"**{lit['declared_total_rows']:,}**; invalid rows "
        f"**{lit['invalid_rows']:,}**; exact SMILES "
        f"{lit['n_exact_canonical_smiles_overlap']:,}, exact InChIKey "
        f"{lit['n_exact_inchikey_overlap']:,}, ECFP4>=0.85 "
        f"{lit['n_tanimoto_ge_0.85']:,} |",
        "",
        "## 3. Eligibility funnel and denominator conservation",
        "",
        f"- PB-passing: **{funnel['pb_pass_count']:,}**",
        f"- Governing policy (`{funnel['governing_policy_id']}`): Span B `< 0.30` + Global Pairwise `< 0.30` (§5.2) + Verbatim Gapped Site `< 0.40` (§5.3)",
        f"- Governing rejected union: **{funnel['governing_rejected_union_count']:,}**",
        f"- Clean eligible Stage 2.2 pool (strict Protocol v2 verbatim): **{funnel['clean_eligible_count']:,}**",
        f"- Verified-scope sensitivity clean among PB: "
        f"**{funnel['verified_scope_sensitivity']['verified_clean_among_pb_count']:,}** "
        f"(strict-clean also verified-clean: "
        f"**{funnel['verified_scope_sensitivity']['strict_clean_also_verified_clean_count']:,}**)",
        f"- All denominator conservation assertions: "
        f"`{w2['conservation']['all_conservation_checks_pass']}`",
        "",
        "### Independent Post-Eligibility Graph Rebuild Matrix (All 8 Policy Tiers)",
        "",
        "| Policy Tier | Clean | Rebuilt K_realized | Stale Survival | Graph Δ | Lock-1 Status |",
        "|---|---:|---:|---:|---:|---|",
        *[
            f"| `{pid}` | {pblk['clean_structure_count']:,} | **{pblk['rebuilt_K_realized']:,}** | {pblk['stale_cluster_survival_vs_extended_span_b']:,} | {pblk['graph_rebuild_vs_stale_delta']:+d} | `{pblk['lock1_status']}` |"
            for pid, pblk in funnel["policy_graph_rebuilds"].items()
        ],
        "",
        "## 4. Post-eligibility independent binding-chain clusters",
        "",
        f"- **K_realized = {final_clusters['K_realized']}** independent novel "
        f"binding-chain clusters.",
        f"- Reference-linked final clusters remaining: "
        f"**{final_clusters['reference_linked_final_cluster_count']}**; "
        f"reference-linked structures excluded: "
        f"**{final_clusters['reference_linked_excluded_count']}**.",
        f"- Selected representatives (one per cluster, outcome-blind order): "
        f"**{len(final_clusters['representatives'])}**.",
        f"- Preliminary cluster mapping: 0 clean structures = "
        f"**{prelim['preliminary_clusters_with_0_clean_structures']}**, "
        f"exactly 1 = **{prelim['preliminary_clusters_with_1_clean_structure']}**, "
        f">=2 = **{prelim['preliminary_clusters_with_ge2_clean_structures']}**; "
        f"split prelim clusters = "
        f"**{prelim['preliminary_clusters_split_into_multiple_final_clusters_count']}**, "
        f"merged final clusters = "
        f"**{prelim['final_clusters_merging_multiple_preliminary_clusters_count']}**.",
        "",
        "## 5. Contract-bound 3-state Lock-1 classification (NON-SEALING)",
        "",
        f"- **Status:** `{lock1['status']}`",
        f"- **N = {lock1['n_independent_clusters']}** (hard min "
        f"`{lock1['hard_min']}`, target `{lock1['target']}`), "
        f"`lock1_sealing_allowed = {lock1['lock1_sealing_allowed']}`, "
        f"`requires_protocol_amendment_with_new_digest = "
        f"{lock1['requires_protocol_amendment_with_new_digest']}`.",
        f"- **Governing protocol contract:** Protocol v2.1 amendment "
        f"`{lock1['protocol_v2_1_sha256']}` "
        f"(`protocol_sha256 = {lock1['protocol_sha256']}`, "
        f"`protocol_version = {lock1['protocol_version']}`); parent "
        f"Protocol v2 lineage `{lock1['parent_protocol_v2_sha256']}`.",
        "- `locked_v1_exists = False`, `vault_sealed = False`, "
        "`STAGE2_TRAINING_AUTHORIZED = False`, all five claim flags `False`, "
        "`G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`.",
        "",
        "## 6. Bidirectional P4/P5b clean-training-corpus cross-leakage audit",
        "",
        "| Training corpus | Train PDBs | Exact PDB overlap | Exact ligand SMILES | Exact ligand InChIKey | ECFP4>=0.85 | Span B hits (fwd) | Span B hits (rev) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in ("P4", "P5b"):
        block = cross[name]
        lo = block["ligand_overlap"]
        fwd = block["sequence_forward_candidate_to_train"]
        rev = block["sequence_reverse_train_to_candidate"]
        lines.append(
            f"| `{name}` | {block['train_pdb_count']:,} | "
            f"{block['exact_pdb_overlap']['candidate_count']:,} | "
            f"{lo['exact_canonical_smiles_candidate_count']:,} | "
            f"{lo['exact_inchikey_candidate_count']:,} | "
            f"{lo['ecfp4_ge_0_85_candidate_count']:,} | "
            f"{fwd['candidate_hit_counts']['span_b']:,} | "
            f"{rev['candidate_hit_counts']['span_b']:,} |"
        )
    lines.extend(
        [
            "",
            "Local/domain sensitivities (candidate-side counts, forward P4/P5b):",
            "",
        ]
    )
    for name in ("P4", "P5b"):
        block = cross[name]["sequence_forward_candidate_to_train"]
        lines.append(
            f"- `{name}`: local>=0.30 "
            f"{block['candidate_hit_counts']['local_ge_0_30']:,}, "
            f"domain>=0.30&aln>=50 "
            f"{block['candidate_hit_counts']['domain_ge_0_30_aln_ge_50']:,}, "
            f"high-domain>=0.50&aln>=50 "
            f"{block['candidate_hit_counts']['high_domain_ge_0_50_aln_ge_50']:,}."
        )
    lines.extend(
        [
            "",
            "## 7. Guardrails and limitations",
            "",
        ]
    )
    for item in evidence["limitations"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def write_stage2_2_evidence(
    evidence: Mapping[str, Any],
    paths: EnginePaths | None = None,
) -> dict[str, Any]:
    paths = paths or EnginePaths()
    json_text = json.dumps(evidence, indent=2) + "\n"
    json_bytes = json_text.encode("utf-8")
    if len(json_bytes) >= MAX_EVIDENCE_BYTES:
        raise RuntimeError(
            f"evidence JSON exceeds {MAX_EVIDENCE_BYTES} bytes: "
            f"{len(json_bytes)}"
        )
    md_text = render_stage2_2_markdown(evidence)
    json_sha = write_text_atomic(paths.evidence_json, json_text)
    md_sha = write_text_atomic(paths.evidence_md, md_text)
    return {
        "json_path": str(paths.evidence_json),
        "json_bytes": len(json_bytes),
        "json_sha256": json_sha,
        "md_path": str(paths.evidence_md),
        "md_bytes": len(md_text.encode("utf-8")),
        "md_sha256": md_sha,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Step 11 Stage 2.2 W3 eligibility gate engine: binding-chain "
            "attribution, full/3D/LIT-PCBA zero-leakage, final cluster "
            "recomputation and P4/P5b cross-audit."
        )
    )
    parser.add_argument(
        "--manifest", default=str(DEFAULT_MANIFEST_PATH)
    )
    parser.add_argument(
        "--w2-detail", default=str(DEFAULT_W2_DETAIL_PATH)
    )
    parser.add_argument(
        "--work-root", default=str(DEFAULT_WORK_ROOT)
    )
    parser.add_argument(
        "--output-json", default=str(DEFAULT_EVIDENCE_JSON)
    )
    parser.add_argument(
        "--output-md", default=str(DEFAULT_EVIDENCE_MD)
    )
    parser.add_argument(
        "--force-search", action="store_true", default=False
    )
    parser.add_argument(
        "--force-lit-scan", action="store_true", default=False
    )
    parser.add_argument(
        "--check-w2-ready", action="store_true", default=False
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    paths = EnginePaths(
        manifest=Path(args.manifest),
        w2_detail=Path(args.w2_detail),
        work_root=Path(args.work_root),
        evidence_json=Path(args.output_json),
        evidence_md=Path(args.output_md),
    )
    if args.check_w2_ready:
        try:
            manifest = load_population_manifest(paths.manifest)
            detail = load_w2_detail(paths.w2_detail, manifest)
        except Exception as exc:
            print(f"W2_NOT_READY: {exc}", file=sys.stderr)
            return 2
        print(
            f"W2_READY: status={detail['status']} "
            f"n_entries={detail['n_entries']} "
            f"sha256={detail['sha256']}"
        )
        return 0
    try:
        evidence = build_stage2_2_evidence(
            paths,
            force_search=bool(args.force_search),
            force_lit_scan=bool(args.force_lit_scan),
            verbose=True,
        )
    except W2DetailNotReadyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    output_info = write_stage2_2_evidence(evidence, paths)
    print(
        json.dumps(
            {
                "status": evidence["status"],
                "evidence_json": output_info,
                "manifest_entries": evidence["w2_funnel"][
                    "manifest_entries"
                ],
                "pb_pass": evidence["w2_funnel"]["pb_pass_count"],
                "clean_eligible": evidence["eligibility_funnel"][
                    "clean_eligible_count"
                ],
                "K_realized": evidence[
                    "final_independent_binding_chain_clusters"
                ]["K_realized"],
                "lock1_status": evidence["lock1_classification"]["status"],
                "locked_v1_exists": evidence["locked_v1_exists"],
                "vault_sealed": evidence["vault_sealed"],
                "STAGE2_TRAINING_AUTHORIZED": evidence[
                    "STAGE2_TRAINING_AUTHORIZED"
                ],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
