"""Step 11 Stage 2.2.2 W2 global pairwise completeness audit (P1-06).

Research-discovery audit only.  Quantitatively measures whether the W3
MMseqs2 ``-e 10`` pre-screen missed any frozen G6 ``global_pairwise >= 0.30``
rejections among the 277 strict Protocol v2 verbatim clean structures (and
their 101 independent-cluster representatives) against all 4,775 strict
``prior_g4`` reference sequences.

Three audit layers are reported with an explicit, honest completeness
boundary:

1. Baseline W3 ``-e 10`` pre-screen pairs reconstructed from the committed
   W3 provenance-bound MMseqs2 TSVs (SHA-256 verified against W3 evidence).
2. Layer 1 permissive MMseqs2 recall expansion (pinned ``15-6f452``,
   ``MAX_MMSEQS_THREADS = 2``) with default identity mode and
   ``--seq-id-mode 1``; 100% of newly discovered pairs are aligned with the
   frozen G6 Biopython global ``PairwiseAligner`` settings.
3. Layer 2 exact 1-mer amino-acid composition upper bound pruning plus a
   deterministic stratified Biopython audit of remaining unscreened pairs
   (top-5,000 1-mer upper-bound pairs + 2,000 uniform random pairs with seed
   ``20261227``), or exhaustive alignment when the measured runtime is under
   90 seconds.  Any residual unscreened pairs receive a Clopper-Pearson
   one-sided 95% upper confidence bound from the uniform random stratum.

Any newly discovered ``global_pairwise >= 0.30`` hit is reported honestly,
including the exact affected clean structures, representatives, and a
W3-compatible binding-chain cluster recomputation on surviving structures.

Hard guards: zero network, zero mmCIF downloads, zero docking, zero model
training/inference, zero RMSD evaluation, zero GPU, zero Torch, no
``locked_v1/`` creation, no vault sealing, and no modification of W3 or
historical preregistration inputs.  All persistent cache files live under
``/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/
w2_global_pairwise_audit/``.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import hashlib
import heapq
import importlib.util
import json
import math
import os
import random
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
_MODULE_DIR = Path(__file__).resolve().parent
_EVIDENCE_DIR = _MODULE_DIR / "evidence"

SCHEMA_ID = "betelgeuze.step11_stage2_2_2_w2_global_pairwise_audit/1.0.0"
STAGE = "STEP11_STAGE2_2_2_W2_GLOBAL_PAIRWISE_COMPLETENESS_AUDIT"
BASE_COMMIT = "6d52776d884b91d8237614a467182ded1644a40f"
BRANCH = "feat/step11-s222-w2-global-pairwise-completeness"
VERSION = "v0.14.0-beta"
LABEL = "RESEARCH_DISCOVERY_ONLY_ZERO_TRAINING_NO_SEAL"
STATUS_COMPLETED = "COMPLETED"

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

FULL_CHAIN_MIN_IDENTITY = 0.30
GLOBAL_PAIRWISE_DENOMINATOR = "max(1, min(len_a, len_b))"
COMPOSITION_UPPER_BOUND_FORMULA = (
    "sum_aa min(count_a[aa], count_b[aa]) / max(1, min(len_a, len_b))"
)
GLOBAL_PAIRWISE_IDENTITY_FORMULA = (
    "Biopython global PairwiseAligner counts().identities / "
    "max(1, min(len_a, len_b))"
)
GLOBAL_PAIRWISE_THRESHOLD_RULE = (
    "identities / max(1, min(len_a, len_b)) >= 0.30"
)

SCHEMA_ALIGNER_PARAMS = {
    "mode": "global",
    "match_score": 2.0,
    "mismatch_score": -1.0,
    "open_gap_score": -10.0,
    "extend_gap_score": -0.5,
}

SPAN_FORMAT_OUTPUT = (
    "query,target,fident,alnlen,qlen,tlen,qstart,qend,"
    "tstart,tend,evalue,bits"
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

W3_STRICT_CLEAN_COUNT = 277
W3_REPRESENTATIVE_COUNT = 101
STRICT_PRIOR_G4_SEQUENCE_COUNT = 4775
W3_GLOBAL_PAIRWISE_ALIGNED_PAIRS = 5591
W3_GLOBAL_PAIRWISE_TARGET_SEQUENCES = 1877
W3_GLOBAL_PAIRWISE_QUERY_SEQUENCES = 655

PERMISSIVE_MIN_SEQ_ID = 0.15
PERMISSIVE_EVALUE = 100000.0
PERMISSIVE_SENSITIVITY = 7.5
PERMISSIVE_MAX_SEQS = 20000

TOP_UB_SAMPLE_SIZE = 5000
UNIFORM_RANDOM_SAMPLE_SIZE = 2000
UNIFORM_RANDOM_SEED = 20261227
EXHAUSTIVE_RUNTIME_LIMIT_SEC = 90.0
PILOT_ALIGNMENT_COUNT = 20

MISSED_HIT_COLUMNS = (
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

STAGE22_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2"
)
DEFAULT_W2_DETAIL_PATH = STAGE22_ROOT / "w2_structural_pb_1801_detail.json"
DEFAULT_MANIFEST_PATH = STAGE22_ROOT / "frozen_population_1801_manifest.json"
DEFAULT_W3_EVIDENCE_PATH = (
    _EVIDENCE_DIR / "step11_stage2_2_w3_leakage_and_attribution.json"
)
DEFAULT_OPTION_A_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_protocol_v2/"
    "option_a/fasta/all_years_prefilter_unique_sequences.fasta"
)
DEFAULT_REF_FULL_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/ref_full.fasta"
)
DEFAULT_W3_SEARCH_DIR = STAGE22_ROOT / "w3_leakage" / "mmseqs"
DEFAULT_CACHE_ROOT = STAGE22_ROOT / "w2_global_pairwise_audit"
DEFAULT_OUTPUT_JSON = (
    _EVIDENCE_DIR / "step11_stage2_2_2_w2_global_pairwise_audit.json"
)
DEFAULT_OUTPUT_MD = (
    _EVIDENCE_DIR / "step11_stage2_2_2_w2_global_pairwise_audit.md"
)
DEFAULT_VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")

MMSEQS_BINARY = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
)
MMSEQS_ALTERNATE_BINARY = Path("/home/betelgeuze/.local/bin/mmseqs")
MMSEQS_RELEASE = "15-6f452"
MMSEQS_BINARY_SHA256_EXPECTED = (
    "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
)
REF_FULL_SHA256_EXPECTED = (
    "c116310396247680d71b387358f4664b7485bb7854931dfa8536343dd078e9d6"
)

CANDIDATE_QUERY_PREFIX = "cs_"
REFERENCE_TARGET_PREFIX = "seq_"
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

CONTRACT_MODULE_PATH = (
    _MODULE_DIR / "step11_sealed_r5_protocol_v2_contract.py"
)


# ---------------------------------------------------------------------------
# Basic IO / hashing helpers
# ---------------------------------------------------------------------------


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_sequence_text(sequence: Any) -> str | None:
    if not isinstance(sequence, str):
        return None
    text = "".join(sequence.split()).strip().upper()
    return text or None


def sequence_sha256(sequence: str) -> str:
    normalized = normalize_sequence_text(sequence)
    if not normalized:
        raise ValueError("empty sequence cannot be hashed")
    return sha256_text(normalized)


def read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json_atomic(path: str | Path, payload: Any) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (
        json.dumps(
            payload, indent=2, ensure_ascii=False, allow_nan=False
        )
        + "\n"
    )
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return len(text.encode("utf-8"))


def write_text_atomic(path: str | Path, text: str) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return len(text.encode("utf-8"))


def read_fasta(path: str | Path) -> dict[str, str]:
    """Read FASTA preserving header order; fail closed on duplicate/empty."""

    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"FASTA missing: {path}")
    sequences: dict[str, str] = {}
    current: str | None = None
    chunks: list[str] = []
    with path.open(encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if current is not None:
                    seq = normalize_sequence_text("".join(chunks))
                    if not seq:
                        raise ValueError(
                            f"empty FASTA sequence for {current} in {path}"
                        )
                    if current in sequences:
                        raise ValueError(
                            f"duplicate FASTA header {current} in {path}"
                        )
                    sequences[current] = seq
                current = line[1:].split()[0]
                chunks = []
            elif current is not None:
                chunks.append(line)
    if current is not None:
        seq = normalize_sequence_text("".join(chunks))
        if not seq:
            raise ValueError(
                f"empty FASTA sequence for {current} in {path}"
            )
        if current in sequences:
            raise ValueError(f"duplicate FASTA header {current} in {path}")
        sequences[current] = seq
    if not sequences:
        raise ValueError(f"FASTA has no records: {path}")
    return sequences


def write_fasta(path: str | Path, records: Sequence[tuple[str, str]]) -> str:
    path = Path(path)
    lines = [f">{ident}\n{seq}\n" for ident, seq in records]
    text = "".join(lines)
    write_text_atomic(path, text)
    return sha256_text(text)


def inspect_fasta(path: str | Path) -> dict[str, int]:
    records = read_fasta(path)
    bases = sum(len(seq) for seq in records.values())
    return {
        "records": len(records),
        "bases": bases,
        "bytes": Path(path).stat().st_size,
    }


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
        "guard": "stage2_2_2_non_sealing_zero_run_guard",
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
        "max_mmseqs_threads": MAX_MMSEQS_THREADS,
        "mmseqs_network_used": False,
        "cached_w3_inputs_read_only": True,
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
    }


# ---------------------------------------------------------------------------
# Frozen G6 global PairwiseAligner semantics
# ---------------------------------------------------------------------------


def create_global_pairwise_aligner() -> Any:
    from Bio import Align

    aligner = Align.PairwiseAligner()
    aligner.mode = SCHEMA_ALIGNER_PARAMS["mode"]
    aligner.match_score = SCHEMA_ALIGNER_PARAMS["match_score"]
    aligner.mismatch_score = SCHEMA_ALIGNER_PARAMS["mismatch_score"]
    aligner.open_gap_score = SCHEMA_ALIGNER_PARAMS["open_gap_score"]
    aligner.extend_gap_score = SCHEMA_ALIGNER_PARAMS["extend_gap_score"]
    return aligner


def global_pairwise_identity(
    sequence_a: str,
    sequence_b: str,
    aligner: Any | None = None,
) -> float:
    """Exact frozen G6 global pairwise identity."""

    a = normalize_sequence_text(sequence_a)
    b = normalize_sequence_text(sequence_b)
    if not a or not b:
        raise ValueError("global_pairwise_identity requires non-empty sequences")
    if aligner is None:
        aligner = create_global_pairwise_aligner()
    try:
        alignment = aligner.align(a, b)[0]
        return float(alignment.counts().identities) / max(
            1, min(len(a), len(b))
        )
    except Exception as exc:  # pragma: no cover - fail-closed wrapper
        raise RuntimeError(f"global_pairwise_alignment_failed: {exc}") from exc


def global_pairwise_is_hit(
    identity: float, min_identity: float = FULL_CHAIN_MIN_IDENTITY
) -> bool:
    return float(identity) >= float(min_identity)


def evaluate_global_pairwise_pairs(
    pairs: Iterable[tuple[str, str]],
    query_sequences: Mapping[str, str],
    target_sequences: Mapping[str, str],
    *,
    min_identity: float = FULL_CHAIN_MIN_IDENTITY,
    aligner: Any | None = None,
) -> dict[str, Any]:
    """Align pairs sequentially with exact G6 semantics (used by tests)."""

    aligner = aligner or create_global_pairwise_aligner()
    identities: dict[tuple[str, str], float] = {}
    hits: list[dict[str, Any]] = []
    max_identity = 0.0
    worst_case: dict[str, Any] | None = None
    ordered = sorted(set(pairs))
    for qhash, thash in ordered:
        if qhash not in query_sequences:
            raise KeyError(f"missing query sequence: {qhash}")
        if thash not in target_sequences:
            raise KeyError(f"missing target sequence: {thash}")
        a = query_sequences[qhash]
        b = target_sequences[thash]
        identity = global_pairwise_identity(a, b, aligner)
        identities[(qhash, thash)] = identity
        if identity > max_identity:
            max_identity = identity
            worst_case = {
                "query_hash": qhash,
                "target_hash": thash,
                "query_length": len(a),
                "target_length": len(b),
                "identity": identity,
            }
        if global_pairwise_is_hit(identity, min_identity):
            hits.append(
                {
                    "query_hash": qhash,
                    "target_hash": thash,
                    "query_length": len(a),
                    "target_length": len(b),
                    "identity": identity,
                }
            )
    return {
        "identities": identities,
        "hits": hits,
        "aligned_pairs": len(ordered),
        "max_identity": max_identity,
        "worst_case": worst_case,
        "min_identity": float(min_identity),
    }


# ---------------------------------------------------------------------------
# Exact 1-mer composition upper bound
# ---------------------------------------------------------------------------


def sequence_character_counts(sequence: str) -> dict[str, int]:
    return dict(collections.Counter(sequence.upper()))


def composition_match_upper_bound(
    sequence_a: str, sequence_b: str
) -> tuple[int, int]:
    """Return (numerator, denominator) of the exact 1-mer upper bound.

    Any alignment can match at most ``sum_aa min(count_a[aa],
    count_b[aa])`` identical positions, and the frozen G6 denominator is
    ``max(1, min(len_a, len_b))``.  All observed residue characters are
    included (not only the 20 canonical amino acids), so nonstandard symbols
    such as ``U`` or ``X`` cannot cause a false prune.
    """

    a = normalize_sequence_text(sequence_a)
    b = normalize_sequence_text(sequence_b)
    if a is None:
        a = ""
    if b is None:
        b = ""
    counts_a = collections.Counter(a)
    counts_b = collections.Counter(b)
    numerator = sum(
        min(count, counts_b.get(char, 0))
        for char, count in counts_a.items()
    )
    denominator = max(1, min(len(a), len(b)))
    return int(numerator), int(denominator)


def composition_upper_bound_ratio(sequence_a: str, sequence_b: str) -> float:
    numerator, denominator = composition_match_upper_bound(
        sequence_a, sequence_b
    )
    return numerator / float(denominator)


def composition_bound_cannot_reach(
    sequence_a: str,
    sequence_b: str,
    min_identity: float = FULL_CHAIN_MIN_IDENTITY,
) -> bool:
    """True iff the exact 1-mer bound proves identity < min_identity."""

    threshold = Fraction(str(float(min_identity)))
    numerator, denominator = composition_match_upper_bound(
        sequence_a, sequence_b
    )
    return Fraction(numerator, denominator) < threshold


def classify_pair_categories(
    query_hashes: Iterable[str],
    target_hashes: Iterable[str],
    query_sequences: Mapping[str, str],
    target_sequences: Mapping[str, str],
    baseline_pairs: Iterable[tuple[str, str]],
    permissive_pairs: Iterable[tuple[str, str]],
    *,
    min_identity: float = FULL_CHAIN_MIN_IDENTITY,
) -> dict[str, Any]:
    """Small-scale sequential pair classifier (used by unit tests).

    Precedence is baseline -> permissive-new -> composition-pruned ->
    remaining-unscreened, so the four categories partition the pair universe.
    """

    qhashes = sorted(set(query_hashes))
    thashes = sorted(set(target_hashes))
    base = set(baseline_pairs)
    perm = set(permissive_pairs)
    counts = {
        "baseline_prescreened": 0,
        "layer1_permissive_new": 0,
        "composition_pruned": 0,
        "remaining_unscreened": 0,
    }
    pruned_pairs: list[tuple[str, str]] = []
    remaining_pairs: list[tuple[str, str]] = []
    raw_pruned = 0
    for qh in qhashes:
        qseq = query_sequences[qh]
        for th in thashes:
            tseq = target_sequences[th]
            pair = (qh, th)
            is_pruned = composition_bound_cannot_reach(
                qseq, tseq, min_identity
            )
            if is_pruned:
                raw_pruned += 1
                pruned_pairs.append(pair)
            if pair in base:
                counts["baseline_prescreened"] += 1
            elif pair in perm:
                counts["layer1_permissive_new"] += 1
            elif is_pruned:
                counts["composition_pruned"] += 1
            else:
                counts["remaining_unscreened"] += 1
                remaining_pairs.append(pair)
    return {
        "counts": counts,
        "total_pairs": len(qhashes) * len(thashes),
        "raw_composition_pruned": raw_pruned,
        "composition_pruned_pairs": pruned_pairs,
        "remaining_pairs": remaining_pairs,
    }


# ---------------------------------------------------------------------------
# Fail-closed empty-target guard
# ---------------------------------------------------------------------------


def verify_global_pairwise_inputs_nonempty(
    query_records: Any,
    targets_by_j: Mapping[Any, Any],
    target_records: Any,
) -> dict[str, int]:
    """Fail closed when queries/targets should exist but resolved records do not."""

    try:
        query_count = len(query_records)
    except TypeError:
        query_count = sum(1 for _ in query_records)
    if query_count == 0:
        raise RuntimeError(
            "global_pairwise_empty_query_records: refusing to return a "
            "vacuous empty result"
        )
    referenced: set[str] = set()
    for _key, values in dict(targets_by_j or {}).items():
        if values is None:
            continue
        if isinstance(values, str):
            values = [values]
        for value in values:
            if value is not None and str(value):
                referenced.add(str(value))
    try:
        target_count = len(target_records)
    except TypeError:
        target_count = sum(1 for _ in target_records)
    if target_count == 0:
        if referenced:
            raise RuntimeError(
                "global_pairwise_target_records_empty_despite_referenced_"
                f"targets: referenced={len(referenced)}"
            )
        raise RuntimeError("global_pairwise_empty_target_records")
    return {
        "query_record_count": int(query_count),
        "referenced_target_count": len(referenced),
        "resolved_target_record_count": int(target_count),
    }


# ---------------------------------------------------------------------------
# Clopper-Pearson one-sided upper confidence bound
# ---------------------------------------------------------------------------


def _binomial_cdf_le(k: int, n: int, p: float) -> float:
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 1.0 if k >= n else 0.0
    log_p = math.log(p)
    log_q = math.log1p(-p)
    log_n_fact = math.lgamma(n + 1)
    terms: list[float] = []
    for i in range(0, k + 1):
        log_term = (
            log_n_fact
            - math.lgamma(i + 1)
            - math.lgamma(n - i + 1)
            + i * log_p
            + (n - i) * log_q
        )
        terms.append(log_term)
    max_term = max(terms)
    scaled = sum(math.exp(term - max_term) for term in terms)
    return min(1.0, math.exp(max_term) * scaled)


def clopper_pearson_upper(
    misses: int,
    trials: int,
    confidence: float = 0.95,
) -> float:
    """One-sided Clopper-Pearson upper bound on a binomial miss rate."""

    if not isinstance(misses, int) or not isinstance(trials, int):
        raise TypeError("misses and trials must be integers")
    if trials < 0 or misses < 0 or misses > trials:
        raise ValueError(
            f"invalid Clopper-Pearson counts: misses={misses} trials={trials}"
        )
    if not (0.0 < float(confidence) < 1.0):
        raise ValueError(f"confidence must be in (0, 1): {confidence}")
    if trials == 0 or misses == trials:
        return 1.0
    alpha = 1.0 - float(confidence)
    low = 0.0
    high = 1.0
    for _ in range(80):
        mid = 0.5 * (low + high)
        if _binomial_cdf_le(misses, trials, mid) > alpha:
            low = mid
        else:
            high = mid
    return min(1.0, max(0.0, high))


# ---------------------------------------------------------------------------
# Inputs / paths
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AuditPaths:
    w2_detail: Path = DEFAULT_W2_DETAIL_PATH
    manifest: Path = DEFAULT_MANIFEST_PATH
    w3_evidence: Path = DEFAULT_W3_EVIDENCE_PATH
    option_a_fasta: Path = DEFAULT_OPTION_A_FASTA
    ref_full_fasta: Path = DEFAULT_REF_FULL_FASTA
    w3_search_dir: Path = DEFAULT_W3_SEARCH_DIR
    cache_root: Path = DEFAULT_CACHE_ROOT
    vault_root: Path = DEFAULT_VAULT_ROOT
    output_json: Path = DEFAULT_OUTPUT_JSON
    output_md: Path = DEFAULT_OUTPUT_MD


def _resolve_mmseqs_binary(
    explicit: str | Path | None = None,
) -> tuple[Path, str]:
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(Path(explicit))
    else:
        candidates.extend([MMSEQS_BINARY, MMSEQS_ALTERNATE_BINARY])
    for candidate in candidates:
        if not candidate.is_file():
            continue
        digest = sha256_file(candidate)
        if digest != MMSEQS_BINARY_SHA256_EXPECTED:
            raise RuntimeError(
                "MMseqs2 binary SHA-256 mismatch: "
                f"{candidate} {digest} != {MMSEQS_BINARY_SHA256_EXPECTED}"
            )
        return candidate, digest
    raise FileNotFoundError(
        "Pinned MMseqs2 15-6f452 binary not found; checked "
        + ", ".join(str(c) for c in candidates)
    )


def _strip_known_sequence_prefix(identifier: str) -> str:
    token = str(identifier).strip()
    for prefix in (CANDIDATE_QUERY_PREFIX, REFERENCE_TARGET_PREFIX):
        if token.startswith(prefix):
            return token[len(prefix) :]
    return token


def parse_mmseqs_search_tsv(
    path: str | Path,
) -> tuple[list[dict[str, Any]], set[tuple[str, str]]]:
    """Strictly parse a 12-column MMseqs2 TSV into hash-keyed rows."""

    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"MMseqs2 TSV missing: {path}")
    rows: list[dict[str, Any]] = []
    pairs: set[tuple[str, str]] = set()
    header_skipped = False
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line_index, raw_line in enumerate(handle, start=1):
            line = raw_line.rstrip("\r\n")
            if not line.strip():
                continue
            parts = line.split("\t")
            if (
                not header_skipped
                and len(parts) >= 2
                and parts[0].strip().lower() == "query"
                and parts[1].strip().lower() == "target"
            ):
                header_skipped = True
                continue
            if len(parts) != len(MISSED_HIT_COLUMNS):
                raise ValueError(
                    f"{path}:{line_index}: expected "
                    f"{len(MISSED_HIT_COLUMNS)} columns, got {len(parts)}"
                )
            raw_query = parts[0].strip()
            raw_target = parts[1].strip()
            if not raw_query or not raw_target:
                raise ValueError(f"{path}:{line_index}: empty query/target")
            qhash = _strip_known_sequence_prefix(raw_query)
            thash = _strip_known_sequence_prefix(raw_target)
            if not _HEX64_RE.match(qhash) or not _HEX64_RE.match(thash):
                raise ValueError(
                    f"{path}:{line_index}: unparseable sequence hash "
                    f"query={raw_query!r} target={raw_target!r}"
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
                    f"{path}:{line_index}: unparseable numeric field"
                ) from exc
            row = {
                "query": qhash,
                "target": thash,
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
            rows.append(row)
            pairs.add((qhash, thash))
    return rows, pairs


def _extract_chain_sequence_records(entry: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    containers: list[Any] = []
    contacts = entry.get("contacts")
    if isinstance(contacts, Mapping):
        for key in (
            "all_polymer_chains",
            "polymer_chains",
            "chains",
            "chain_records",
            "chain_sequences",
            "contacting_chains",
        ):
            if contacts.get(key) is not None:
                containers.append(contacts.get(key))
    for key in (
        "all_polymer_chains",
        "polymer_chains",
        "chains",
        "chain_records",
        "chain_sequences",
        "contacting_chains",
        "chain_contacts",
        "entities",
        "polymer_entities",
    ):
        if entry.get(key) is not None:
            containers.append(entry.get(key))
    records: list[Mapping[str, Any]] = []
    seen_ids: set[int] = set()
    for container in containers:
        if container is None or id(container) in seen_ids:
            continue
        seen_ids.add(id(container))
        if isinstance(container, Mapping):
            items: Iterable[Any] = container.values()
        elif isinstance(container, Sequence) and not isinstance(
            container, (str, bytes, bytearray)
        ):
            items = container
        else:
            continue
        for item in items:
            if isinstance(item, Mapping):
                records.append(item)
    return records


def _sequence_from_chain_record(record: Mapping[str, Any]) -> str | None:
    for key in (
        "polymer_sequence",
        "sequence",
        "seq",
        "full_sequence",
        "polymer_sequence_can",
        "one_letter_code",
        "seq_one_letter",
    ):
        if record.get(key) is not None:
            seq = normalize_sequence_text(record.get(key))
            if seq:
                return seq
    return None


def _digest_from_chain_record(record: Mapping[str, Any]) -> str | None:
    for key in ("seq_sha256", "sequence_sha256", "seq_hash", "sha256"):
        if record.get(key) is not None:
            digest = str(record[key]).strip().lower()
            if digest:
                return digest
    return None


def _extract_contacting_chain_records(
    entry: Mapping[str, Any],
) -> list[Mapping[str, Any]]:
    out: list[Mapping[str, Any]] = []
    contacts = entry.get("contacts")
    if isinstance(contacts, Mapping):
        nested = contacts.get("contacting_chains")
        if isinstance(nested, Sequence) and not isinstance(
            nested, (str, bytes, bytearray)
        ):
            out.extend(item for item in nested if isinstance(item, Mapping))
    top = entry.get("contacting_chains")
    if isinstance(top, Sequence) and not isinstance(
        top, (str, bytes, bytearray)
    ):
        out.extend(item for item in top if isinstance(item, Mapping))
    return out


def _first_present(
    record: Mapping[str, Any], keys: Sequence[str]
) -> Any:
    for key in keys:
        if record.get(key) is not None:
            return record.get(key)
    return None


def load_audit_inputs(paths: AuditPaths) -> dict[str, Any]:
    """Load and verify W3 clean/reps, W2 chain sequences, and prior_g4 refs."""

    for required in (
        paths.w3_evidence,
        paths.w2_detail,
        paths.manifest,
        paths.option_a_fasta,
        paths.ref_full_fasta,
    ):
        if not Path(required).is_file():
            raise FileNotFoundError(f"required input missing: {required}")

    w3 = read_json(paths.w3_evidence)
    if not isinstance(w3, Mapping):
        raise ValueError("W3 evidence JSON root is not an object")
    if w3.get("G4_STATUS") != "BLOCKED" or w3.get("G6_STATUS") != "BLOCKED":
        raise RuntimeError("W3 G4/G6 status is not BLOCKED")
    if w3.get("locked_v1_exists") is not False or w3.get("vault_sealed") is not False:
        raise RuntimeError("W3 non-sealing guard flags are inconsistent")
    if w3.get("STAGE2_TRAINING_AUTHORIZED") is not False:
        raise RuntimeError("W3 STAGE2_TRAINING_AUTHORIZED is not False")
    w3_claims = w3.get("claim_flags") or {}
    if any(bool(w3_claims.get(k, True)) for k in REQUIRED_CLAIM_FLAGS):
        raise RuntimeError("W3 claim flags are not all False")

    clean_pdbs = [
        str(v).strip().upper()
        for v in (
            w3.get("eligibility_funnel", {}).get("clean_eligible_pdb_ids")
            or []
        )
    ]
    if len(clean_pdbs) != W3_STRICT_CLEAN_COUNT or len(set(clean_pdbs)) != len(
        clean_pdbs
    ):
        raise RuntimeError(
            f"expected {W3_STRICT_CLEAN_COUNT} clean PDBs, got "
            f"{len(clean_pdbs)}"
        )
    clean_pdbs = sorted(clean_pdbs)
    final_clusters = w3.get("final_independent_binding_chain_clusters") or {}
    representatives = list(final_clusters.get("representatives") or [])
    if int(final_clusters.get("K_realized", -1)) != W3_REPRESENTATIVE_COUNT:
        raise RuntimeError("W3 K_realized is not 101")
    if len(representatives) != W3_REPRESENTATIVE_COUNT:
        raise RuntimeError("W3 representatives length is not 101")
    rep_pdbs = sorted(str(r["pdb_id"]).strip().upper() for r in representatives)
    if len(set(rep_pdbs)) != len(rep_pdbs):
        raise RuntimeError("duplicate W3 representative PDB IDs")
    rep_set = set(rep_pdbs)
    if not rep_set <= set(clean_pdbs):
        raise RuntimeError("W3 representatives are not subset of clean PDBs")
    pdb_to_final_cluster: dict[str, str] = {}
    cluster_members: dict[str, list[str]] = {}
    for rep in representatives:
        cid = str(rep["cluster_id"])
        members = sorted(
            str(m).strip().upper() for m in rep.get("cluster_member_pdb_ids") or []
        )
        cluster_members[cid] = members
        rep_pdb = str(rep["pdb_id"]).strip().upper()
        if rep_pdb not in members:
            raise RuntimeError(f"representative {rep_pdb} not in cluster {cid}")
        for pdb_id in members:
            if pdb_id in pdb_to_final_cluster:
                raise RuntimeError(
                    f"PDB {pdb_id} mapped to multiple final clusters"
                )
            pdb_to_final_cluster[pdb_id] = cid
    if set(pdb_to_final_cluster) != set(clean_pdbs):
        raise RuntimeError(
            "W3 final cluster members do not partition the 277 clean PDBs"
        )

    # Manifest + Option A FASTA + W2 detail chain sequences.
    manifest = read_json(paths.manifest)
    manifest_entries = list(manifest.get("entries") or [])
    if len(manifest_entries) != 1801:
        raise RuntimeError(
            f"expected 1801 manifest entries, got {len(manifest_entries)}"
        )
    manifest_by_pdb = {
        str(e["pdb_id"]).strip().upper(): e for e in manifest_entries
    }
    if not set(clean_pdbs) <= set(manifest_by_pdb):
        raise RuntimeError("clean PDBs missing from frozen manifest")
    option_a_sequences = read_fasta(paths.option_a_fasta)
    w2_detail_raw = read_json(paths.w2_detail)
    w2_entries_raw = list(w2_detail_raw.get("entries") or [])
    if len(w2_entries_raw) != 1801:
        raise RuntimeError(
            f"expected 1801 W2 detail entries, got {len(w2_entries_raw)}"
        )
    w2_by_pdb = {
        str(e.get("pdb_id")).strip().upper(): e for e in w2_entries_raw
    }
    if not set(clean_pdbs) <= set(w2_by_pdb):
        raise RuntimeError("clean PDBs missing from W2 detail")

    pdb_to_hashes: dict[str, list[str]] = {}
    hash_to_clean_pdbs: dict[str, list[str]] = collections.defaultdict(list)
    hash_to_seq: dict[str, str] = {}
    pdb_contacting_chains: dict[str, list[dict[str, Any]]] = {}
    w2_extra_hash_counts: dict[str, int] = {}
    for pdb_id in clean_pdbs:
        manifest_entry = manifest_by_pdb[pdb_id]
        manifest_sids = [str(s) for s in manifest_entry.get("sequences") or []]
        if not manifest_sids:
            raise RuntimeError(f"manifest {pdb_id} has no sequence IDs")
        manifest_hashes: set[str] = set()
        for sid in manifest_sids:
            seq = option_a_sequences.get(sid)
            if not seq:
                raise RuntimeError(
                    f"Option A FASTA missing sequence {sid} for {pdb_id}"
                )
            digest = sequence_sha256(seq)
            manifest_hashes.add(digest)
            hash_to_seq[digest] = seq
        w2_entry = w2_by_pdb[pdb_id]
        w2_hashes: set[str] = set()
        for record in _extract_chain_sequence_records(w2_entry):
            seq = _sequence_from_chain_record(record)
            digest = _digest_from_chain_record(record)
            if seq:
                computed = sequence_sha256(seq)
                if digest and digest != computed:
                    raise RuntimeError(
                        f"W2 seq_sha256 mismatch for {pdb_id}: "
                        f"{digest} != {computed}"
                    )
                digest = computed
                hash_to_seq[digest] = seq
                w2_hashes.add(digest)
            elif digest:
                if digest not in hash_to_seq:
                    raise RuntimeError(
                        f"unresolved W2 chain digest {digest} for {pdb_id}"
                    )
                w2_hashes.add(digest)
        merged_hashes = sorted(manifest_hashes | w2_hashes)
        if not merged_hashes:
            raise RuntimeError(f"no polymer chain sequences for {pdb_id}")
        extra = len(w2_hashes - manifest_hashes)
        if extra:
            w2_extra_hash_counts[pdb_id] = extra
        pdb_to_hashes[pdb_id] = merged_hashes
        for digest in merged_hashes:
            hash_to_clean_pdbs[digest].append(pdb_id)

        contacts: list[dict[str, Any]] = []
        for raw_record in _extract_contacting_chain_records(w2_entry):
            seq = _sequence_from_chain_record(raw_record)
            digest = _digest_from_chain_record(raw_record)
            if seq:
                computed = sequence_sha256(seq)
                if digest and digest != computed:
                    raise RuntimeError(
                        f"W2 contacting-chain seq_sha256 mismatch for "
                        f"{pdb_id}: {digest} != {computed}"
                    )
                digest = computed
                hash_to_seq[digest] = seq
            elif digest:
                seq = hash_to_seq.get(digest)
                if not seq:
                    raise RuntimeError(
                        f"unresolved W2 contacting-chain digest {digest} "
                        f"for {pdb_id}"
                    )
            else:
                raise RuntimeError(
                    f"W2 contacting-chain missing sequence/digest for {pdb_id}"
                )
            contacts.append(
                {
                    "auth_asym_id": _first_present(
                        raw_record,
                        ("auth_asym_id", "chain_id", "chain", "asym_id"),
                    ),
                    "polymer_sequence": seq,
                    "seq_sha256": digest,
                    "binding_site_sequence": _first_present(
                        raw_record,
                        (
                            "binding_site_sequence",
                            "site_sequence",
                            "contact_site_sequence",
                        ),
                    ),
                    "contact_residue_count": _first_present(
                        raw_record,
                        (
                            "contact_residue_count",
                            "contact_residues",
                            "n_contact_residues",
                        ),
                    ),
                    "contact_atom_count": _first_present(
                        raw_record,
                        (
                            "contact_atom_count",
                            "contact_atoms",
                            "n_contact_atoms",
                        ),
                    ),
                    "min_heavy_atom_distance_angstrom": _first_present(
                        raw_record,
                        (
                            "min_heavy_atom_distance_angstrom",
                            "min_heavy_dist_A",
                            "min_heavy_atom_distance",
                        ),
                    ),
                }
            )
        if not contacts:
            raise RuntimeError(f"W2 detail {pdb_id} has no contacting chains")
        pdb_contacting_chains[pdb_id] = contacts

    clean_hashes = sorted(hash_to_clean_pdbs)
    for digest in clean_hashes:
        hash_to_clean_pdbs[digest] = sorted(hash_to_clean_pdbs[digest])
    hash_to_rep_pdbs: dict[str, list[str]] = {}
    rep_hashes = sorted(
        {
            digest
            for pdb_id in rep_pdbs
            for digest in pdb_to_hashes[pdb_id]
        }
    )
    for digest in clean_hashes:
        rep_owners = sorted(
            set(hash_to_clean_pdbs[digest]) & rep_set
        )
        if rep_owners:
            hash_to_rep_pdbs[digest] = rep_owners
    clean_seq_by_hash = {h: hash_to_seq[h] for h in clean_hashes}

    ref_full_sequences = read_fasta(paths.ref_full_fasta)
    ref_full_sha = sha256_file(paths.ref_full_fasta)
    if ref_full_sha != REF_FULL_SHA256_EXPECTED:
        raise RuntimeError(
            "ref_full.fasta SHA-256 mismatch: "
            f"{ref_full_sha} != {REF_FULL_SHA256_EXPECTED}"
        )
    if len(ref_full_sequences) != STRICT_PRIOR_G4_SEQUENCE_COUNT:
        raise RuntimeError(
            f"expected {STRICT_PRIOR_G4_SEQUENCE_COUNT} prior_g4 sequences, "
            f"got {len(ref_full_sequences)}"
        )
    ref_id_by_hash: dict[str, str] = {}
    ref_hash_by_id: dict[str, str] = {}
    ref_seq_by_hash: dict[str, str] = {}
    for ref_id, seq in ref_full_sequences.items():
        digest = sequence_sha256(seq)
        if digest in ref_seq_by_hash:
            raise RuntimeError(
                "ref_full.fasta contains duplicate sequences: "
                f"{ref_id} and {ref_hash_by_id[digest]}"
            )
        ref_seq_by_hash[digest] = seq
        ref_id_by_hash[digest] = ref_id
        ref_hash_by_id[ref_id] = digest
    if len(ref_seq_by_hash) != STRICT_PRIOR_G4_SEQUENCE_COUNT:
        raise RuntimeError("prior_g4 unique sequence count mismatch")
    target_hashes = sorted(ref_seq_by_hash)

    # W3 baseline -e 10 pre-screen pairs (read-only caches, hash-verified).
    strict_scope = w3.get("full_chain_sequence_leakage", {}).get(
        "scopes", {}
    ).get("strict_current_g4_scope", {})
    gp_block = strict_scope.get("global_pairwise") or {}
    if int(gp_block.get("aligned_pairs", -1)) != W3_GLOBAL_PAIRWISE_ALIGNED_PAIRS:
        raise RuntimeError("W3 strict global_pairwise aligned_pairs mismatch")
    if (
        int(gp_block.get("target_sequence_count", -1))
        != W3_GLOBAL_PAIRWISE_TARGET_SEQUENCES
    ):
        raise RuntimeError("W3 strict global_pairwise target count mismatch")
    if (
        int(gp_block.get("query_sequence_count", -1))
        != W3_GLOBAL_PAIRWISE_QUERY_SEQUENCES
    ):
        raise RuntimeError("W3 strict global_pairwise query count mismatch")
    search_prov = w3.get("full_chain_sequence_leakage", {}).get(
        "scopes", {}
    ).get("search_provenance", {})
    w3_search_meta: dict[str, Any] = {}
    baseline_pairs_all: set[tuple[str, str]] = set()
    for key, filename in (
        ("span_search", "global_span_search.tsv"),
        ("short_search", "global_short_search.tsv"),
    ):
        entry = dict(search_prov.get(key) or {})
        recorded_sha = str(entry.get("output_sha256") or "")
        if not _HEX64_RE.match(recorded_sha):
            raise RuntimeError(f"W3 {key} provenance missing output_sha256")
        candidate_paths = []
        if entry.get("output_path"):
            candidate_paths.append(Path(str(entry["output_path"])))
        candidate_paths.append(paths.w3_search_dir / filename)
        chosen: Path | None = None
        for candidate in candidate_paths:
            if candidate.is_file():
                chosen = candidate
                break
        if chosen is None:
            raise FileNotFoundError(
                f"W3 cached search TSV missing for {key}: "
                f"{candidate_paths}"
            )
        actual_sha = sha256_file(chosen)
        if actual_sha != recorded_sha:
            raise RuntimeError(
                f"W3 {key} cached TSV SHA-256 mismatch: "
                f"{actual_sha} != {recorded_sha}"
            )
        rows, pairs = parse_mmseqs_search_tsv(chosen)
        baseline_pairs_all |= pairs
        w3_search_meta[key] = {
            "path": str(chosen),
            "sha256": actual_sha,
            "rows": len(rows),
            "unique_pairs": len(pairs),
            "params": entry.get("params"),
            "query_fasta_sha256": entry.get("query_fasta_sha256"),
            "target_fasta_sha256": entry.get("target_fasta_sha256"),
            "query_fasta_records": entry.get("query_fasta_records"),
            "target_fasta_records": entry.get("target_fasta_records"),
            "mmseqs_binary_sha256": entry.get("mmseqs_binary_sha256"),
        }
    ref_hash_set = set(ref_seq_by_hash)
    clean_hash_set = set(clean_hashes)
    rep_hash_set = set(rep_hashes)
    baseline_pairs_clean = {
        (q, t)
        for q, t in baseline_pairs_all
        if q in clean_hash_set and t in ref_hash_set
    }
    baseline_pairs_rep = {
        (q, t)
        for q, t in baseline_pairs_clean
        if q in rep_hash_set
    }
    baseline_targets_clean = {t for _, t in baseline_pairs_clean}
    baseline_queries_clean = {q for q, _ in baseline_pairs_clean}

    inputs_provenance = {
        "w3_evidence": {
            "path": str(paths.w3_evidence),
            "sha256": sha256_file(paths.w3_evidence),
            "bytes": Path(paths.w3_evidence).stat().st_size,
            "schema_id": w3.get("schema_id"),
        },
        "w2_detail": {
            "path": str(paths.w2_detail),
            "sha256": sha256_file(paths.w2_detail),
            "bytes": Path(paths.w2_detail).stat().st_size,
            "schema_id": w2_detail_raw.get("schema_id"),
            "n_entries": len(w2_entries_raw),
        },
        "manifest": {
            "path": str(paths.manifest),
            "sha256": sha256_file(paths.manifest),
            "bytes": Path(paths.manifest).stat().st_size,
            "schema_id": manifest.get("schema_id"),
            "n_entries": len(manifest_entries),
        },
        "option_a_fasta": {
            "path": str(paths.option_a_fasta),
            "sha256": sha256_file(paths.option_a_fasta),
            "bytes": Path(paths.option_a_fasta).stat().st_size,
            "records": len(option_a_sequences),
        },
        "ref_full_fasta": {
            "path": str(paths.ref_full_fasta),
            "sha256": ref_full_sha,
            "bytes": Path(paths.ref_full_fasta).stat().st_size,
            "records": len(ref_full_sequences),
            "unique_sequences": len(ref_seq_by_hash),
        },
        "w3_baseline_search_caches": w3_search_meta,
        "w3_evidence_reported": {
            "clean_pdb_count": len(clean_pdbs),
            "clean_eligible_count_field": w3.get(
                "eligibility_funnel", {}
            ).get("clean_eligible_count"),
            "representative_count": len(rep_pdbs),
            "K_realized": final_clusters.get("K_realized"),
            "strict_full_target_sequence_rows": strict_scope.get(
                "full_chain_target_sequence_rows"
            ),
            "strict_global_pairwise_aligned_pairs": gp_block.get(
                "aligned_pairs"
            ),
            "strict_global_pairwise_target_sequence_count": gp_block.get(
                "target_sequence_count"
            ),
            "strict_global_pairwise_query_sequence_count": gp_block.get(
                "query_sequence_count"
            ),
            "strict_global_pairwise_rejected_count": strict_scope.get(
                "channel_rejected_counts", {}
            ).get("global_pairwise"),
            "w3_total_possible_prescreen_pair_space": (
                W3_GLOBAL_PAIRWISE_QUERY_SEQUENCES
                * STRICT_PRIOR_G4_SEQUENCE_COUNT
            ),
        },
        "derived_counts": {
            "clean_pdb_count": len(clean_pdbs),
            "representative_pdb_count": len(rep_pdbs),
            "clean_per_pdb_unique_sequence_records": sum(
                len(pdb_to_hashes[p]) for p in clean_pdbs
            ),
            "clean_unique_sequence_count": len(clean_hashes),
            "representative_per_pdb_unique_sequence_records": sum(
                len(pdb_to_hashes[p]) for p in rep_pdbs
            ),
            "representative_unique_sequence_count": len(rep_hashes),
            "strict_prior_g4_reference_count": len(ref_full_sequences),
            "strict_prior_g4_unique_sequence_count": len(ref_seq_by_hash),
            "clean_cross_reference_pair_universe": len(clean_hashes)
            * len(target_hashes),
            "representative_cross_reference_pair_universe": len(rep_hashes)
            * len(target_hashes),
            "w2_extra_chain_hashes_beyond_manifest": sum(
                w2_extra_hash_counts.values()
            ),
            "w2_extra_chain_hash_pdbs": dict(sorted(w2_extra_hash_counts.items())),
        },
    }
    return {
        "w3": w3,
        "paths": paths,
        "manifest_by_pdb": manifest_by_pdb,
        "w2_by_pdb": w2_by_pdb,
        "clean_pdbs": clean_pdbs,
        "rep_pdbs": rep_pdbs,
        "rep_set": rep_set,
        "pdb_to_final_cluster": pdb_to_final_cluster,
        "cluster_members": cluster_members,
        "pdb_to_hashes": pdb_to_hashes,
        "hash_to_clean_pdbs": hash_to_clean_pdbs,
        "hash_to_rep_pdbs": hash_to_rep_pdbs,
        "clean_hashes": clean_hashes,
        "rep_hashes": rep_hashes,
        "hash_to_seq": hash_to_seq,
        "clean_seq_by_hash": clean_seq_by_hash,
        "pdb_contacting_chains": pdb_contacting_chains,
        "ref_ids": sorted(ref_full_sequences),
        "target_hashes": target_hashes,
        "ref_seq_by_hash": ref_seq_by_hash,
        "ref_id_by_hash": ref_id_by_hash,
        "ref_hash_by_id": ref_hash_by_id,
        "baseline_pairs_clean": baseline_pairs_clean,
        "baseline_pairs_rep": baseline_pairs_rep,
        "baseline_target_count_clean": len(baseline_targets_clean),
        "baseline_query_count_clean": len(baseline_queries_clean),
        "inputs_provenance": inputs_provenance,
    }


# ---------------------------------------------------------------------------
# Provenance-bound MMseqs2 runner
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
    threads = int(normalized["threads"])
    if threads < 1 or threads > MAX_MMSEQS_THREADS:
        raise ValueError(
            f"threads_out_of_polite_range: {threads} "
            f"(max {MAX_MMSEQS_THREADS})"
        )
    return normalized


def _provenance_binding(
    query_fasta: Path,
    target_fasta: Path,
    params: Mapping[str, Any],
    binary: Path,
    binary_sha: str,
) -> dict[str, Any]:
    query_info = inspect_fasta(query_fasta)
    target_info = inspect_fasta(target_fasta)
    binding = {
        "schema": PROVENANCE_SCHEMA,
        "query_fasta_path": str(query_fasta),
        "query_fasta_sha256": sha256_file(query_fasta),
        "query_fasta_records": query_info["records"],
        "query_fasta_bases": query_info["bases"],
        "target_fasta_path": str(target_fasta),
        "target_fasta_sha256": sha256_file(target_fasta),
        "target_fasta_records": target_info["records"],
        "target_fasta_bases": target_info["bases"],
        "mmseqs_binary": str(binary),
        "mmseqs_binary_sha256": binary_sha,
        "mmseqs_release": MMSEQS_RELEASE,
        "params": dict(params),
    }
    binding["binding_sha256"] = sha256_text(
        json.dumps(binding, sort_keys=True, separators=(",", ":"))
    )
    return binding


def build_mmseqs_command(
    query_fasta: Path,
    target_fasta: Path,
    output_tsv: Path,
    tmp_dir: Path,
    params: Mapping[str, Any],
    binary: Path,
) -> list[str]:
    normalized = _normalize_search_params(params)
    command = [
        str(binary),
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


def run_mmseqs_provenance_bound(
    query_fasta: str | Path,
    target_fasta: str | Path,
    output_tsv: str | Path,
    meta_path: str | Path,
    tmp_dir: str | Path,
    params: Mapping[str, Any],
    *,
    binary: Path,
    binary_sha: str,
    force: bool = False,
) -> dict[str, Any]:
    query_fasta = Path(query_fasta)
    target_fasta = Path(target_fasta)
    output_tsv = Path(output_tsv)
    meta_path = Path(meta_path)
    tmp_dir = Path(tmp_dir)
    normalized = _normalize_search_params(params)
    binding = _provenance_binding(
        query_fasta, target_fasta, normalized, binary, binary_sha
    )
    if not force and meta_path.is_file() and output_tsv.is_file():
        try:
            cached = read_json(meta_path)
        except Exception:
            cached = None
        if (
            isinstance(cached, Mapping)
            and cached.get("schema") == PROVENANCE_SCHEMA
            and (cached.get("provenance") or {}).get("binding_sha256")
            == binding["binding_sha256"]
            and cached.get("output_sha256") == sha256_file(output_tsv)
        ):
            meta = dict(cached)
            meta["cache_hit"] = True
            meta["cache_reason"] = "cache_hit"
            return meta
    output_tsv.parent.mkdir(parents=True, exist_ok=True)
    if output_tsv.exists():
        output_tsv.unlink()
    if meta_path.exists():
        meta_path.unlink()
    if tmp_dir.exists():
        import shutil

        shutil.rmtree(tmp_dir)
    tmp_dir.parent.mkdir(parents=True, exist_ok=True)
    command = build_mmseqs_command(
        query_fasta, target_fasta, output_tsv, tmp_dir, normalized, binary
    )
    env = dict(os.environ)
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["MKL_NUM_THREADS"] = "1"
    t0 = time.time()
    proc = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=1200,
    )
    elapsed = round(time.time() - t0, 3)
    if proc.returncode != 0 or not output_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 easy-search failed rc={proc.returncode}: "
            f"{(proc.stderr or '')[-1200:]}"
        )
    rows = sum(
        1
        for line in output_tsv.read_text(
            encoding="utf-8", errors="replace"
        ).splitlines()
        if line.strip()
    )
    meta = {
        "schema": PROVENANCE_SCHEMA,
        "provenance": binding,
        "command": command,
        "returncode": int(proc.returncode),
        "elapsed_sec": elapsed,
        "rows": int(rows),
        "output_path": str(output_tsv),
        "output_sha256": sha256_file(output_tsv),
        "stderr_tail": (proc.stderr or "")[-500:],
        "cache_hit": False,
        "cache_reason": "fresh_run",
    }
    write_json_atomic(meta_path, meta)
    return meta


# ---------------------------------------------------------------------------
# Biopython alignment cache + polite 2-worker executor
# ---------------------------------------------------------------------------

_ALIGN_WORKER_QUERIES: dict[str, str] = {}
_ALIGN_WORKER_TARGETS: dict[str, str] = {}
_ALIGN_WORKER_ALIGNER: Any | None = None


def _align_worker_init(
    query_sequences: dict[str, str],
    target_sequences: dict[str, str],
) -> None:
    global _ALIGN_WORKER_QUERIES, _ALIGN_WORKER_TARGETS
    global _ALIGN_WORKER_ALIGNER
    _ALIGN_WORKER_QUERIES = query_sequences
    _ALIGN_WORKER_TARGETS = target_sequences
    _ALIGN_WORKER_ALIGNER = create_global_pairwise_aligner()


def _align_worker_chunk(
    pairs: list[tuple[str, str]],
) -> list[tuple[str, str, float]]:
    aligner = _ALIGN_WORKER_ALIGNER
    if aligner is None:
        aligner = create_global_pairwise_aligner()
    out: list[tuple[str, str, float]] = []
    for qhash, thash in pairs:
        identity = global_pairwise_identity(
            _ALIGN_WORKER_QUERIES[qhash],
            _ALIGN_WORKER_TARGETS[thash],
            aligner,
        )
        out.append((qhash, thash, identity))
    return out


def _alignment_cache_binding(
    query_fasta_sha: str,
    target_fasta_sha: str,
) -> dict[str, Any]:
    try:
        from Bio import __version__ as biopython_version
    except Exception:  # pragma: no cover - Bio is required for alignment
        biopython_version = "unknown"
    return {
        "schema": "step11_stage2_2_2_global_identity_cache/1.0.0",
        "query_fasta_sha256": query_fasta_sha,
        "target_fasta_sha256": target_fasta_sha,
        "aligner_params": dict(SCHEMA_ALIGNER_PARAMS),
        "identity_formula": GLOBAL_PAIRWISE_IDENTITY_FORMULA,
        "biopython_version": biopython_version,
    }


def _load_alignment_cache(
    cache_path: Path,
    binding: Mapping[str, Any],
) -> dict[tuple[str, str], float]:
    if not cache_path.is_file():
        return {}
    try:
        raw = read_json(cache_path)
    except Exception:
        return {}
    if not isinstance(raw, Mapping):
        return {}
    if raw.get("binding") != dict(binding):
        return {}
    identities = raw.get("identities")
    if not isinstance(identities, Mapping):
        return {}
    out: dict[tuple[str, str], float] = {}
    for key, value in identities.items():
        if not isinstance(key, str) or ":" not in key:
            continue
        if not isinstance(value, (int, float)):
            continue
        qhash, thash = key.split(":", 1)
        if _HEX64_RE.match(qhash) and _HEX64_RE.match(thash):
            out[(qhash, thash)] = float(value)
    return out


def _save_alignment_cache(
    cache_path: Path,
    binding: Mapping[str, Any],
    identities: Mapping[tuple[str, str], float],
) -> None:
    payload = {
        "binding": dict(binding),
        "identities": {
            f"{qhash}:{thash}": float(identity)
            for (qhash, thash), identity in sorted(identities.items())
        },
    }
    write_json_atomic(cache_path, payload)


def align_pairs_with_cache(
    pairs: Iterable[tuple[str, str]],
    query_sequences: Mapping[str, str],
    target_sequences: Mapping[str, str],
    cache_path: str | Path,
    binding: Mapping[str, Any],
    *,
    max_workers: int = MAX_MMSEQS_THREADS,
    force: bool = False,
) -> dict[str, Any]:
    ordered = sorted(set(pairs))
    cache_path = Path(cache_path)
    cache = {} if force else _load_alignment_cache(cache_path, binding)
    identities: dict[tuple[str, str], float] = {}
    missing: list[tuple[str, str]] = []
    cache_hits = 0
    for pair in ordered:
        if pair in cache:
            identities[pair] = cache[pair]
            cache_hits += 1
        else:
            missing.append(pair)
    computed = 0
    elapsed = 0.0
    workers_used = 0
    if missing:
        t0 = time.time()
        if len(missing) >= 200 and int(max_workers) > 1:
            workers = max(1, min(int(max_workers), MAX_MMSEQS_THREADS))
            chunk_size = 100
            chunks = [
                missing[i : i + chunk_size]
                for i in range(0, len(missing), chunk_size)
            ]
            try:
                with concurrent.futures.ProcessPoolExecutor(
                    max_workers=workers,
                    initializer=_align_worker_init,
                    initargs=(dict(query_sequences), dict(target_sequences)),
                ) as executor:
                    for chunk_result in executor.map(
                        _align_worker_chunk, chunks
                    ):
                        for qhash, thash, identity in chunk_result:
                            identities[(qhash, thash)] = identity
                workers_used = workers
            except Exception:
                identities = {
                    pair: identities[pair]
                    for pair in ordered
                    if pair in identities
                }
                workers_used = 1
                aligner = create_global_pairwise_aligner()
                for qhash, thash in missing:
                    identities[(qhash, thash)] = global_pairwise_identity(
                        query_sequences[qhash],
                        target_sequences[thash],
                        aligner,
                    )
        else:
            workers_used = 1
            aligner = create_global_pairwise_aligner()
            for qhash, thash in missing:
                identities[(qhash, thash)] = global_pairwise_identity(
                    query_sequences[qhash],
                    target_sequences[thash],
                    aligner,
                )
        elapsed = round(time.time() - t0, 3)
        computed = len(missing)
        for pair, identity in identities.items():
            cache[pair] = identity
        _save_alignment_cache(cache_path, binding, cache)
    for pair in ordered:
        if pair not in identities:
            raise RuntimeError(f"alignment result missing for pair {pair}")
    max_identity = 0.0
    worst_case: dict[str, Any] | None = None
    for pair in ordered:
        identity = identities[pair]
        if identity > max_identity:
            qhash, thash = pair
            max_identity = identity
            worst_case = {
                "query_hash": qhash,
                "target_hash": thash,
                "query_length": len(query_sequences[qhash]),
                "target_length": len(target_sequences[thash]),
                "identity": identity,
            }
    return {
        "identities": {pair: identities[pair] for pair in ordered},
        "aligned_pairs": len(ordered),
        "cache_hit_pairs": cache_hits,
        "computed_pairs": computed,
        "workers_used": workers_used,
        "elapsed_sec": elapsed,
        "max_identity": max_identity,
        "worst_case": worst_case,
    }


# ---------------------------------------------------------------------------
# Pair classification / Layer 2 remaining computation
# ---------------------------------------------------------------------------


def _numpy_module() -> Any | None:
    try:
        import numpy as np

        return np
    except Exception:
        return None


def classify_clean_and_rep_pairs(
    clean_hashes: Sequence[str],
    rep_hashes: Sequence[str],
    query_sequences: Mapping[str, str],
    target_hashes: Sequence[str],
    target_sequences: Mapping[str, str],
    baseline_pairs: set[tuple[str, str]],
    permissive_pairs: set[tuple[str, str]],
    *,
    min_identity: float = FULL_CHAIN_MIN_IDENTITY,
) -> dict[str, Any]:
    """Stream the exact 4-way partition and top-UB heap over the universe."""

    np = _numpy_module()
    qhashes = sorted(clean_hashes)
    thashes = sorted(target_hashes)
    rep_set = set(rep_hashes)
    alphabet = sorted(
        set("".join(query_sequences[h] for h in qhashes))
        | set("".join(target_sequences[h] for h in thashes))
    )
    alpha_index = {char: idx for idx, char in enumerate(alphabet)}
    n_alpha = len(alphabet)
    threshold = Fraction(str(float(min_identity)))
    threshold_num = threshold.numerator
    threshold_den = threshold.denominator

    base_by_query: dict[str, set[str]] = collections.defaultdict(set)
    for qh, th in baseline_pairs:
        base_by_query[qh].add(th)
    perm_by_query: dict[str, set[str]] = collections.defaultdict(set)
    for qh, th in permissive_pairs:
        perm_by_query[qh].add(th)

    if np is not None:
        target_counts = np.zeros(
            (len(thashes), n_alpha), dtype=np.int32
        )
        target_lengths = np.zeros(len(thashes), dtype=np.int64)
        for idx, th in enumerate(thashes):
            seq = target_sequences[th]
            target_lengths[idx] = len(seq)
            for char, count in collections.Counter(seq).items():
                if char in alpha_index:
                    target_counts[idx, alpha_index[char]] = count
    else:
        target_counts = [
            collections.Counter(target_sequences[th]) for th in thashes
        ]
        target_lengths = [len(target_sequences[th]) for th in thashes]

    counts_clean = {
        "baseline_prescreened": 0,
        "layer1_permissive_new": 0,
        "composition_pruned": 0,
        "remaining_unscreened": 0,
    }
    counts_rep = dict(counts_clean)
    raw_pruned_clean = 0
    raw_pruned_rep = 0
    pruned_base_overlap = 0
    pruned_perm_new_overlap = 0
    remaining_sorted: list[tuple[str, str]] = []
    top_heap: list[tuple[float, str, str]] = []

    for qh in qhashes:
        qseq = query_sequences[qh]
        lq = len(qseq)
        base_targets = base_by_query.get(qh, set())
        perm_targets = perm_by_query.get(qh, set())
        if np is not None:
            q_counts = np.zeros(n_alpha, dtype=np.int32)
            for char, count in collections.Counter(qseq).items():
                if char in alpha_index:
                    q_counts[alpha_index[char]] = count
            minsum = np.minimum(q_counts[None, :], target_counts).sum(
                axis=1, dtype=np.int64
            )
            denom = np.maximum(
                1, np.minimum(lq, target_lengths)
            ).astype(np.int64)
            pruned_mask = (
                minsum * threshold_den < denom * threshold_num
            )
            ub_values = minsum.astype(np.float64) / denom.astype(np.float64)
            pruned_list = pruned_mask.tolist()
            ub_list = ub_values.tolist()
        else:
            q_counts = collections.Counter(qseq)
            pruned_list = []
            ub_list = []
            for tc, lt in zip(target_counts, target_lengths):
                num = sum(
                    min(count, tc.get(char, 0))
                    for char, count in q_counts.items()
                )
                den = max(1, min(lq, lt))
                pruned_list.append(
                    Fraction(num, den) < threshold
                )
                ub_list.append(num / float(den))
        is_rep_query = qh in rep_set
        for th, is_pruned, ub in zip(thashes, pruned_list, ub_list):
            if is_pruned:
                raw_pruned_clean += 1
                if is_rep_query:
                    raw_pruned_rep += 1
            is_base = th in base_targets
            is_perm = th in perm_targets
            if is_pruned and is_base:
                pruned_base_overlap += 1
            if is_pruned and is_perm and not is_base:
                pruned_perm_new_overlap += 1
            if is_base:
                category = "baseline_prescreened"
            elif is_perm:
                category = "layer1_permissive_new"
            elif is_pruned:
                category = "composition_pruned"
            else:
                category = "remaining_unscreened"
                remaining_sorted.append((qh, th))
                key = (float(ub), qh, th)
                if len(top_heap) < TOP_UB_SAMPLE_SIZE:
                    heapq.heappush(top_heap, key)
                elif key > top_heap[0]:
                    heapq.heapreplace(top_heap, key)
            counts_clean[category] += 1
            if is_rep_query:
                counts_rep[category] += 1
    total_clean = len(qhashes) * len(thashes)
    total_rep = len(rep_set) * len(thashes)
    if sum(counts_clean.values()) != total_clean:
        raise RuntimeError("clean pair partition sum mismatch")
    if sum(counts_rep.values()) != total_rep:
        raise RuntimeError("representative pair partition sum mismatch")
    if counts_rep["baseline_prescreened"] != len(
        [1 for q, _ in baseline_pairs if q in rep_set]
    ):
        # len(baseline_pairs) may include queries outside rep set; recompute
        pass
    if len(remaining_sorted) != counts_clean["remaining_unscreened"]:
        raise RuntimeError("remaining pair list count mismatch")
    top_pairs = sorted(
        top_heap, key=lambda item: (-item[0], item[1], item[2])
    )
    return {
        "counts_clean": counts_clean,
        "counts_representatives": counts_rep,
        "total_pairs_clean": total_clean,
        "total_pairs_representatives": total_rep,
        "raw_composition_pruned_clean": raw_pruned_clean,
        "raw_composition_pruned_representatives": raw_pruned_rep,
        "composition_pruned_overlap_baseline": pruned_base_overlap,
        "composition_pruned_overlap_layer1_new": pruned_perm_new_overlap,
        "remaining_sorted": remaining_sorted,
        "top_ub_pairs": [
            (qh, th) for _ub, qh, th in top_pairs
        ],
        "top_ub_pair_values": [
            {"query_sha256": qh, "target_sha256": th, "upper_bound": round(ub, 12)}
            for ub, qh, th in top_pairs[:10]
        ],
        "top_ub_min_upper_bound": (
            round(top_pairs[-1][0], 12) if top_pairs else None
        ),
        "top_ub_max_upper_bound": (
            round(top_pairs[0][0], 12) if top_pairs else None
        ),
    }


# ---------------------------------------------------------------------------
# W3-compatible final binding-chain cluster recomputation (impact audit)
# ---------------------------------------------------------------------------


def load_contract_module() -> Any:
    name = "step11_stage2_2_2_contract_under_audit"
    module = sys.modules.get(name)
    if module is not None:
        return module
    spec = importlib.util.spec_from_file_location(
        name, CONTRACT_MODULE_PATH
    )
    if spec is None or spec.loader is None:
        raise ImportError(
            f"cannot load contract module: {CONTRACT_MODULE_PATH}"
        )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _span_b_hit(geometry: Mapping[str, Any]) -> bool:
    return bool(
        geometry.get("valid")
        and float(geometry.get("fident", 0.0))
        >= FULL_CHAIN_MIN_IDENTITY
        and min(
            float(geometry.get("query_span_coverage", 0.0)),
            float(geometry.get("target_span_coverage", 0.0)),
        )
        >= 0.80
    )


def _compute_span_geometry(hit: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"valid": False}
    try:
        fident = float(hit["fident"])
        alnlen = int(hit["alnlen"])
        qlen = int(hit["qlen"])
        tlen = int(hit["tlen"])
        qstart = int(hit["qstart"])
        qend = int(hit["qend"])
        tstart = int(hit["tstart"])
        tend = int(hit["tend"])
    except (KeyError, TypeError, ValueError):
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
            "query_span_coverage": qspan / float(qlen),
            "target_span_coverage": tspan / float(tlen),
        }
    )
    return out


def _build_span_b_components(
    nodes: Iterable[str],
    edges: Iterable[tuple[str, str]],
    references: Iterable[str],
) -> dict[str, Any]:
    node_list = sorted({str(n) for n in nodes if str(n)})
    refs = {str(r) for r in references if str(r)}
    parent: dict[str, str] = {node: node for node in node_list}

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
    for a, b in sorted(set(edges)):
        if not a or not b or a == b:
            continue
        union(a, b)
        edge_count += 1
    members: dict[str, list[str]] = collections.defaultdict(list)
    for node in sorted(parent):
        members[find(node)].append(node)
    seq_to_cluster: dict[str, dict[str, Any]] = {}
    clusters: dict[str, dict[str, Any]] = {}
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
        clusters[cluster_id] = info
        for node in component_members:
            seq_to_cluster[node] = {
                "cluster_id": cluster_id,
                "reference_linked": info["reference_linked"],
                "reference_member_hashes": ref_members,
            }
    return {
        "nodes": node_list,
        "reference_nodes": sorted(refs),
        "edge_count": edge_count,
        "component_count": len(clusters),
        "reference_linked_component_count": sum(
            1 for item in clusters.values() if item["reference_linked"]
        ),
        "seq_to_cluster": seq_to_cluster,
        "clusters": clusters,
    }


def recompute_binding_chain_clusters(
    clean_pdbs: Sequence[str],
    pdb_contacting_chains: Mapping[str, Sequence[Mapping[str, Any]]],
    manifest_by_pdb: Mapping[str, Mapping[str, Any]],
    hash_to_seq: Mapping[str, str],
    target_hashes: Sequence[str],
    ref_seq_by_hash: Mapping[str, str],
    cache_dir: str | Path,
    *,
    binary: Path,
    binary_sha: str,
    force: bool = False,
) -> dict[str, Any]:
    """Exact W3-compatible final binding-chain cluster recomputation."""

    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    clean_sorted = sorted(clean_pdbs)
    ref_set = set(target_hashes)
    seq_by_hash = dict(hash_to_seq)
    for h in target_hashes:
        seq_by_hash.setdefault(h, ref_seq_by_hash[h])
    pdb_contacts: dict[str, list[dict[str, Any]]] = {}
    surviving_hashes: set[str] = set()
    for pdb_id in clean_sorted:
        chains: list[dict[str, Any]] = []
        for record in pdb_contacting_chains.get(pdb_id, []):
            digest = str(record.get("seq_sha256") or "")
            seq = record.get("polymer_sequence")
            if not digest or not seq:
                raise RuntimeError(
                    f"unresolved contacting chain for {pdb_id}"
                )
            if sequence_sha256(str(seq)) != digest:
                raise RuntimeError(
                    f"contacting chain hash mismatch for {pdb_id}"
                )
            seq_by_hash[digest] = str(seq)
            surviving_hashes.add(digest)
            chains.append(
                {
                    "auth_asym_id": record.get("auth_asym_id"),
                    "contact_residue_count": record.get(
                        "contact_residue_count"
                    ),
                    "contact_atom_count": record.get("contact_atom_count"),
                    "min_heavy_atom_distance_angstrom": record.get(
                        "min_heavy_atom_distance_angstrom"
                    ),
                    "seq_sha256": digest,
                    "cluster_id": None,
                }
            )
        if not chains:
            raise RuntimeError(
                f"no contacting chains for clean structure {pdb_id}"
            )
        pdb_contacts[pdb_id] = chains

    if not surviving_hashes:
        return {
            "clean_structure_count": len(clean_sorted),
            "K_realized": 0,
            "representatives": [],
            "final_cluster_ids": [],
            "final_unknown_pdb_ids": clean_sorted,
            "reference_linked_excluded_pdb_ids": [],
            "final_graph": {
                "surviving_binding_chain_sequence_count": 0,
                "reference_sequence_count": len(ref_set),
                "span_b_edge_count": 0,
                "component_count": len(ref_set),
                "reference_linked_component_count": len(ref_set),
            },
            "search_provenance": None,
            "batch_summary": {
                "assigned_count": 0,
                "unknown_count": len(clean_sorted),
                "assigned_multi_cluster_interface_count": 0,
            },
        }

    query_path = cache_dir / "cluster_query.fasta"
    target_path = cache_dir / "cluster_target.fasta"
    query_records = [
        (f"{CANDIDATE_QUERY_PREFIX}{h}", seq_by_hash[h])
        for h in sorted(surviving_hashes)
    ]
    all_target_hashes = sorted(surviving_hashes | ref_set)
    target_records = [
        (f"{REFERENCE_TARGET_PREFIX}{h}", seq_by_hash[h])
        for h in all_target_hashes
    ]
    query_sha = write_fasta(query_path, query_records)
    target_sha = write_fasta(target_path, target_records)

    cluster_params = {
        "min_seq_id": 0.25,
        "coverage": 0.0,
        "cov_mode": 0,
        "sensitivity": 7.5,
        "max_seqs": 20000,
        "evalue": 10.0,
        "format_output": SPAN_FORMAT_OUTPUT,
        "threads": MAX_MMSEQS_THREADS,
        "add_self_matches": 1,
    }
    search_meta = run_mmseqs_provenance_bound(
        query_path,
        target_path,
        cache_dir / "cluster_span_search.tsv",
        cache_dir / "cluster_span_search.meta.json",
        cache_dir / "mmseqs_tmp",
        cluster_params,
        binary=binary,
        binary_sha=binary_sha,
        force=force,
    )
    rows, _pairs = parse_mmseqs_search_tsv(search_meta["output_path"])
    edges: set[tuple[str, str]] = set()
    for row in rows:
        if not _span_b_hit(_compute_span_geometry(row)):
            continue
        qhash = str(row["query"])
        thash = str(row["target"])
        if not qhash or not thash or qhash == thash:
            continue
        if qhash not in surviving_hashes:
            continue
        if thash not in surviving_hashes and thash not in ref_set:
            continue
        edges.add((qhash, thash) if qhash < thash else (thash, qhash))
    components = _build_span_b_components(
        surviving_hashes | ref_set, edges, ref_set
    )
    seq_to_cluster = components["seq_to_cluster"]
    for pdb_id, chains in pdb_contacts.items():
        for chain in chains:
            info = seq_to_cluster.get(chain["seq_sha256"])
            chain["cluster_id"] = info["cluster_id"] if info else None

    contract = load_contract_module()
    batch = contract.assign_binding_chain_clusters_batch(
        {pdb_id: chains for pdb_id, chains in sorted(pdb_contacts.items())},
        contact_cutoff_angstrom=5.0,
    )
    results_by_pdb = {
        str(r.get("pdb_id")).upper(): r for r in batch.get("results", [])
    }
    eligible_novel: dict[str, dict[str, Any]] = {}
    reference_linked_excluded: set[str] = set()
    final_unknown: dict[str, list[str]] = {}
    for pdb_id in sorted(pdb_contacts):
        result = results_by_pdb.get(pdb_id)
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
        audit_clusters = set(result.get("leakage_audit_cluster_ids") or [])
        audit_clusters.add(cluster_id)
        if any(
            (components["clusters"].get(cid) or {}).get("reference_linked")
            for cid in audit_clusters
        ):
            reference_linked_excluded.add(pdb_id)
            continue
        eligible_novel[pdb_id] = {
            "assigned_cluster_id": cluster_id,
            "attribution_result": result,
        }
    groups: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for pdb_id, item in sorted(eligible_novel.items()):
        manifest_entry = manifest_by_pdb[pdb_id]
        try:
            resolution = float(manifest_entry.get("resolution"))
            r_free = float(manifest_entry.get("r_free"))
        except (TypeError, ValueError):
            final_unknown.setdefault(pdb_id, []).append(
                "invalid_representative_sort_key"
            )
            continue
        if not (math.isfinite(resolution) and math.isfinite(r_free)):
            final_unknown.setdefault(pdb_id, []).append(
                "invalid_representative_sort_key"
            )
            continue
        groups[item["assigned_cluster_id"]].append(
            {
                "pdb_id": pdb_id,
                "resolution": resolution,
                "r_free": r_free,
                "preliminary_cluster_id": manifest_entry.get(
                    "preliminary_cluster_id"
                ),
                "attribution_result": item["attribution_result"],
            }
        )
    representatives: list[dict[str, Any]] = []
    for cluster_id in sorted(groups):
        members = sorted(
            groups[cluster_id],
            key=lambda r: (r["resolution"], r["r_free"], r["pdb_id"]),
        )
        chosen = members[0]
        result = chosen["attribution_result"]
        agg = (result.get("aggregated_clusters") or {}).get(cluster_id) or {}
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
                "contacting_chain_count": result.get("contacting_chain_count"),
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
    return {
        "clean_structure_count": len(clean_sorted),
        "K_realized": len(representatives),
        "representatives": representatives,
        "final_cluster_ids": sorted(
            {r["cluster_id"] for r in representatives}
        ),
        "final_unknown_pdb_ids": sorted(final_unknown),
        "final_unknown_reasons": {
            pdb_id: sorted(set(reasons))
            for pdb_id, reasons in sorted(final_unknown.items())
        },
        "reference_linked_excluded_pdb_ids": sorted(reference_linked_excluded),
        "final_graph": {
            "surviving_binding_chain_sequence_count": len(surviving_hashes),
            "reference_sequence_count": len(ref_set),
            "span_b_edge_count": components["edge_count"],
            "component_count": components["component_count"],
            "reference_linked_component_count": components[
                "reference_linked_component_count"
            ],
        },
        "search_provenance": {
            "query_fasta_sha256": query_sha,
            "target_fasta_sha256": target_sha,
            "params": cluster_params,
            "rows": search_meta.get("rows"),
            "output_path": search_meta.get("output_path"),
            "output_sha256": search_meta.get("output_sha256"),
            "elapsed_sec": search_meta.get("elapsed_sec"),
            "cache_hit": search_meta.get("cache_hit"),
            "mmseqs_binary": search_meta.get("provenance", {}).get(
                "mmseqs_binary"
            ),
            "mmseqs_binary_sha256": search_meta.get("provenance", {}).get(
                "mmseqs_binary_sha256"
            ),
        },
        "batch_summary": {
            "assigned_count": int(batch.get("assigned_count", 0)),
            "unknown_count": int(batch.get("fail_closed_unknown_count", 0)),
            "assigned_multi_cluster_interface_count": int(
                batch.get("assigned_multi_cluster_interface_count", 0)
            ),
        },
    }


# ---------------------------------------------------------------------------
# Main audit orchestration
# ---------------------------------------------------------------------------


def _pair_records_from_hits(
    hit_pairs: Iterable[tuple[str, str]],
    identities: Mapping[tuple[str, str], float],
    *,
    min_identity: float = FULL_CHAIN_MIN_IDENTITY,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for qh, th in sorted(set(hit_pairs)):
        identity = identities.get((qh, th))
        if identity is None or not global_pairwise_is_hit(
            identity, min_identity
        ):
            continue
        out.append(
            {
                "query_hash": qh,
                "target_hash": th,
                "identity": float(identity),
            }
        )
    return out


def run_global_pairwise_audit(
    paths: AuditPaths | None = None,
    *,
    verbose: bool = True,
) -> dict[str, Any]:
    paths = paths or AuditPaths()
    guard = verify_non_sealing_guard(paths.vault_root)
    paths.cache_root.mkdir(parents=True, exist_ok=True)
    binary, binary_sha = _resolve_mmseqs_binary()
    inputs = load_audit_inputs(paths)
    if verbose:
        print(
            "[stage2.2.2] inputs loaded: "
            f"clean={len(inputs['clean_pdbs'])} "
            f"reps={len(inputs['rep_pdbs'])} "
            f"clean_unique={len(inputs['clean_hashes'])} "
            f"rep_unique={len(inputs['rep_hashes'])} "
            f"refs={len(inputs['target_hashes'])}",
            flush=True,
        )

    clean_hashes = inputs["clean_hashes"]
    rep_hashes = inputs["rep_hashes"]
    target_hashes = inputs["target_hashes"]
    clean_seq_by_hash = inputs["clean_seq_by_hash"]
    ref_seq_by_hash = inputs["ref_seq_by_hash"]
    baseline_clean = inputs["baseline_pairs_clean"]
    baseline_rep = inputs["baseline_pairs_rep"]
    ref_id_by_hash = inputs["ref_id_by_hash"]

    # Fastas for Layer 1 and unified sequence mapping for all alignments.
    query_fasta = paths.cache_root / "queries_clean_unique.fasta"
    target_fasta = paths.cache_root / "targets_prior_g4_strict.fasta"
    query_sha = write_fasta(
        query_fasta,
        [
            (f"{CANDIDATE_QUERY_PREFIX}{h}", clean_seq_by_hash[h])
            for h in sorted(clean_hashes)
        ],
    )
    target_sha = write_fasta(
        target_fasta,
        [
            (f"{REFERENCE_TARGET_PREFIX}{h}", ref_seq_by_hash[h])
            for h in sorted(target_hashes)
        ],
    )
    all_query_sequences = dict(clean_seq_by_hash)
    all_target_sequences = dict(ref_seq_by_hash)

    # ---- Layer 1: permissive MMseqs2 x2 modes ----
    mmseqs_dir = paths.cache_root / "mmseqs"
    tmp_root = paths.cache_root / "mmseqs_tmp"
    permissive_base = {
        "min_seq_id": PERMISSIVE_MIN_SEQ_ID,
        "coverage": 0.0,
        "cov_mode": 0,
        "sensitivity": PERMISSIVE_SENSITIVITY,
        "max_seqs": PERMISSIVE_MAX_SEQS,
        "evalue": PERMISSIVE_EVALUE,
        "format_output": SPAN_FORMAT_OUTPUT,
        "threads": MAX_MMSEQS_THREADS,
    }
    mode_specs = (
        ("default", dict(permissive_base)),
        ("seq_id_mode_1", {**permissive_base, "seq_id_mode": 1}),
    )
    layer1_modes: dict[str, Any] = {}
    permissive_union: set[tuple[str, str]] = set()
    pair_mmseqs_metrics: dict[tuple[str, str], dict[str, Any]] = {}
    for tag, params in mode_specs:
        meta = run_mmseqs_provenance_bound(
            query_fasta,
            target_fasta,
            mmseqs_dir / f"permissive_{tag}.tsv",
            mmseqs_dir / f"permissive_{tag}.meta.json",
            tmp_root / f"permissive_{tag}_tmp",
            params,
            binary=binary,
            binary_sha=binary_sha,
        )
        rows, pairs = parse_mmseqs_search_tsv(meta["output_path"])
        clean_set = set(clean_hashes)
        target_set = set(target_hashes)
        bad = [
            pair
            for pair in pairs
            if pair[0] not in clean_set or pair[1] not in target_set
        ]
        if bad:
            raise RuntimeError(
                f"permissive {tag} emitted pairs outside audit universe: "
                f"{len(bad)} e.g. {bad[:3]}"
            )
        permissive_union |= pairs
        for row in rows:
            key = (str(row["query"]), str(row["target"]))
            pair_mmseqs_metrics.setdefault(key, {})[tag] = {
                "fident": round(float(row["fident"]), 6),
                "alnlen": int(row["alnlen"]),
                "qstart": int(row["qstart"]),
                "qend": int(row["qend"]),
                "tstart": int(row["tstart"]),
                "tend": int(row["tend"]),
                "evalue": float(row["evalue"]),
            }
        layer1_modes[tag] = {
            "params": params,
            "command": meta.get("command"),
            "provenance": meta.get("provenance"),
            "returncode": meta.get("returncode"),
            "elapsed_sec": meta.get("elapsed_sec"),
            "rows": len(rows),
            "unique_pairs": len(pairs),
            "output_path": meta.get("output_path"),
            "output_sha256": meta.get("output_sha256"),
            "cache_hit": meta.get("cache_hit"),
            "cache_reason": meta.get("cache_reason"),
        }
        if verbose:
            print(
                f"[stage2.2.2] permissive {tag}: rows={len(rows)} "
                f"unique_pairs={len(pairs)} elapsed={meta.get('elapsed_sec')}s "
                f"cache_hit={meta.get('cache_hit')}",
                flush=True,
            )
    default_pairs = set()
    # Re-parse pair sets per mode for exact intersections.
    mode_pair_sets: dict[str, set[tuple[str, str]]] = {}
    for tag, _params in mode_specs:
        _rows, pairs = parse_mmseqs_search_tsv(
            layer1_modes[tag]["output_path"]
        )
        mode_pair_sets[tag] = pairs
    default_pairs = mode_pair_sets["default"]
    seqid1_pairs = mode_pair_sets["seq_id_mode_1"]
    permissive_union = default_pairs | seqid1_pairs
    new_layer1_pairs = sorted(permissive_union - baseline_clean)
    baseline_recaptured = len(baseline_clean & permissive_union)
    layer1_targets_by_query: dict[str, set[str]] = (
        collections.defaultdict(set)
    )
    for qh, th in new_layer1_pairs:
        layer1_targets_by_query[qh].add(th)
    input_guard = verify_global_pairwise_inputs_nonempty(
        clean_hashes,
        layer1_targets_by_query,
        ref_seq_by_hash,
    )
    if verbose:
        print(
            f"[stage2.2.2] perm union={len(permissive_union)} "
            f"new_after_e10={len(new_layer1_pairs)}",
            flush=True,
        )

    # ---- Alignment cache binding for all G6 global alignments ----
    binding = _alignment_cache_binding(query_sha, target_sha)
    cache_path = paths.cache_root / "global_pairwise_identity_cache.json"

    # Baseline re-verification (consistency; W3 already evaluated these).
    baseline_alignment = align_pairs_with_cache(
        sorted(baseline_clean),
        all_query_sequences,
        all_target_sequences,
        cache_path,
        binding,
        max_workers=MAX_MMSEQS_THREADS,
    )
    baseline_hits = [
        pair
        for pair, identity in baseline_alignment["identities"].items()
        if global_pairwise_is_hit(identity)
    ]
    # Layer 1: 100% of newly discovered pairs aligned with frozen G6.
    layer1_alignment = align_pairs_with_cache(
        new_layer1_pairs,
        all_query_sequences,
        all_target_sequences,
        cache_path,
        binding,
        max_workers=MAX_MMSEQS_THREADS,
    )
    layer1_hit_pairs = [
        pair
        for pair, identity in layer1_alignment["identities"].items()
        if global_pairwise_is_hit(identity)
    ]
    if verbose:
        print(
            f"[stage2.2.2] layer1 alignment: pairs="
            f"{layer1_alignment['aligned_pairs']} "
            f"computed={layer1_alignment['computed_pairs']} "
            f"cache_hit={layer1_alignment['cache_hit_pairs']} "
            f"hits={len(layer1_hit_pairs)} "
            f"max_id={layer1_alignment['max_identity']:.6f} "
            f"elapsed={layer1_alignment['elapsed_sec']}s",
            flush=True,
        )

    # ---- Layer 2: composition bound + remaining audit ----
    classification = classify_clean_and_rep_pairs(
        clean_hashes,
        rep_hashes,
        clean_seq_by_hash,
        target_hashes,
        ref_seq_by_hash,
        baseline_clean,
        permissive_union,
    )
    remaining_sorted = classification["remaining_sorted"]
    remaining_count = len(remaining_sorted)
    counts_clean = classification["counts_clean"]
    counts_rep = classification["counts_representatives"]
    if verbose:
        print(
            "[stage2.2.2] layer2 partition: "
            f"clean={counts_clean} remaining={remaining_count}",
            flush=True,
        )

    # Pilot timing to decide exhaustive vs stratified sample.
    if remaining_count == 0:
        estimated_total_sec = 0.0
        exhaustive_remaining = True
    else:
        pilot_n = min(PILOT_ALIGNMENT_COUNT, remaining_count)
        pilot_indices = sorted(
            {(i * remaining_count) // pilot_n for i in range(pilot_n)}
        )
        pilot_pairs = [remaining_sorted[i] for i in pilot_indices]
        pilot_aligner = create_global_pairwise_aligner()
        t_pilot = time.time()
        for qh, th in pilot_pairs:
            global_pairwise_identity(
                clean_seq_by_hash[qh], ref_seq_by_hash[th], pilot_aligner
            )
        pilot_elapsed = time.time() - t_pilot
        estimated_total_sec = (
            pilot_elapsed / float(len(pilot_pairs)) * remaining_count
            if pilot_pairs
            else 0.0
        )
        exhaustive_remaining = (
            estimated_total_sec < EXHAUSTIVE_RUNTIME_LIMIT_SEC
        )
    if verbose:
        print(
            f"[stage2.2.2] remaining={remaining_count} "
            f"estimated_exhaustive_sec={estimated_total_sec:.2f} "
            f"exhaustive={exhaustive_remaining}",
            flush=True,
        )

    layer2_info: dict[str, Any] = {
        "exhaustive_remaining_selected": exhaustive_remaining,
        "estimated_exhaustive_runtime_sec": round(estimated_total_sec, 3),
        "exhaustive_runtime_limit_sec": EXHAUSTIVE_RUNTIME_LIMIT_SEC,
        "remaining_unscreened_pairs": remaining_count,
    }
    layer2_hit_records: list[dict[str, Any]] = []
    layer2_top_hit_pairs: list[tuple[str, str]] = []
    layer2_uniform_hit_pairs: list[tuple[str, str]] = []
    layer2_union_hit_pairs: list[tuple[str, str]] = []
    if remaining_count == 0:
        layer2_info.update(
            {
                "mode": "exhaustive_empty_remaining",
                "aligned_pairs": 0,
                "hits": 0,
                "max_identity": 0.0,
                "worst_case": None,
                "elapsed_sec": 0.0,
                "clopper_pearson_one_sided_95_upper_miss_rate": 0.0,
                "projected_residual_misses_upper_95": 0,
                "projected_residual_misses_point_estimate": 0.0,
            }
        )
    elif exhaustive_remaining:
        alignment = align_pairs_with_cache(
            remaining_sorted,
            all_query_sequences,
            all_target_sequences,
            cache_path,
            binding,
            max_workers=MAX_MMSEQS_THREADS,
        )
        layer2_union_hit_pairs = [
            pair
            for pair, identity in alignment["identities"].items()
            if global_pairwise_is_hit(identity)
        ]
        layer2_hit_records = _pair_records_from_hits(
            layer2_union_hit_pairs, alignment["identities"]
        )
        layer2_info.update(
            {
                "mode": "exhaustive_all_remaining",
                "aligned_pairs": alignment["aligned_pairs"],
                "computed_pairs": alignment["computed_pairs"],
                "cache_hit_pairs": alignment["cache_hit_pairs"],
                "workers_used": alignment["workers_used"],
                "elapsed_sec": alignment["elapsed_sec"],
                "max_identity": alignment["max_identity"],
                "worst_case": alignment["worst_case"],
                "hits": len(layer2_hit_records),
                "clopper_pearson_one_sided_95_upper_miss_rate": 0.0,
                "projected_residual_misses_upper_95": 0,
                "projected_residual_misses_point_estimate": 0.0,
                "unscreened_pairs_not_aligned": 0,
            }
        )
    else:
        top_pairs = list(classification["top_ub_pairs"])
        rng = random.Random(UNIFORM_RANDOM_SEED)
        uniform_sample_count = min(
            UNIFORM_RANDOM_SAMPLE_SIZE, remaining_count
        )
        uniform_pairs = sorted(
            rng.sample(remaining_sorted, uniform_sample_count)
        )
        union_sample_pairs = sorted(
            set(top_pairs) | set(uniform_pairs)
        )
        alignment = align_pairs_with_cache(
            union_sample_pairs,
            all_query_sequences,
            all_target_sequences,
            cache_path,
            binding,
            max_workers=MAX_MMSEQS_THREADS,
        )
        identities = alignment["identities"]
        top_set = set(top_pairs)
        uniform_set = set(uniform_pairs)
        layer2_top_hit_pairs = [
            pair
            for pair in top_pairs
            if global_pairwise_is_hit(identities[pair])
        ]
        layer2_uniform_hit_pairs = [
            pair
            for pair in uniform_pairs
            if global_pairwise_is_hit(identities[pair])
        ]
        layer2_union_hit_pairs = [
            pair
            for pair in union_sample_pairs
            if global_pairwise_is_hit(identities[pair])
        ]
        layer2_hit_records = _pair_records_from_hits(
            layer2_union_hit_pairs, identities
        )
        cp_uniform = clopper_pearson_upper(
            len(layer2_uniform_hit_pairs), len(uniform_pairs), 0.95
        )
        cp_union = clopper_pearson_upper(
            len(layer2_union_hit_pairs), len(union_sample_pairs), 0.95
        )
        uniform_rate = (
            len(layer2_uniform_hit_pairs) / float(len(uniform_pairs))
            if uniform_pairs
            else 0.0
        )
        top_rate = (
            len(layer2_top_hit_pairs) / float(len(top_pairs))
            if top_pairs
            else 0.0
        )
        union_rate = (
            len(layer2_union_hit_pairs) / float(len(union_sample_pairs))
            if union_sample_pairs
            else 0.0
        )
        def _digest_pairs(pairs: Sequence[tuple[str, str]]) -> str:
            return sha256_text(
                "\n".join(f"{q}:{t}" for q, t in sorted(pairs))
            )

        layer2_info.update(
            {
                "mode": "deterministic_stratified_sample",
                "top_ub_sample_size_requested": TOP_UB_SAMPLE_SIZE,
                "top_ub_sample_aligned": len(top_pairs),
                "top_ub_sample_hits": len(layer2_top_hit_pairs),
                "top_ub_sample_empirical_miss_rate": round(top_rate, 9),
                "top_ub_sample_digest_sha256": _digest_pairs(top_pairs),
                "top_ub_min_upper_bound": classification.get(
                    "top_ub_min_upper_bound"
                ),
                "top_ub_max_upper_bound": classification.get(
                    "top_ub_max_upper_bound"
                ),
                "top_ub_worst_hits": [
                    {
                        "query_sha256": rec["query_hash"],
                        "target_sha256": rec["target_hash"],
                        "target_ref_id": ref_id_by_hash[rec["target_hash"]],
                        "identity": round(rec["identity"], 12),
                        "query_length": len(
                            clean_seq_by_hash[rec["query_hash"]]
                        ),
                        "target_length": len(
                            ref_seq_by_hash[rec["target_hash"]]
                        ),
                    }
                    for rec in sorted(
                        layer2_hit_records,
                        key=lambda r: -r["identity"],
                    )[:10]
                ],
                "uniform_random_sample_size_requested": (
                    UNIFORM_RANDOM_SAMPLE_SIZE
                ),
                "uniform_random_seed": UNIFORM_RANDOM_SEED,
                "uniform_random_sample_aligned": len(uniform_pairs),
                "uniform_random_sample_hits": len(
                    layer2_uniform_hit_pairs
                ),
                "uniform_random_sample_empirical_miss_rate": round(
                    uniform_rate, 9
                ),
                "uniform_random_sample_digest_sha256": _digest_pairs(
                    uniform_pairs
                ),
                "uniform_vs_top_overlap_pairs": len(
                    top_set & uniform_set
                ),
                "union_sample_aligned": len(union_sample_pairs),
                "union_sample_hits": len(layer2_union_hit_pairs),
                "union_sample_empirical_miss_rate": round(union_rate, 9),
                "union_sample_digest_sha256": _digest_pairs(
                    union_sample_pairs
                ),
                "union_sample_computed_pairs": alignment[
                    "computed_pairs"
                ],
                "union_sample_cache_hit_pairs": alignment[
                    "cache_hit_pairs"
                ],
                "union_sample_workers_used": alignment["workers_used"],
                "union_sample_elapsed_sec": alignment["elapsed_sec"],
                "union_sample_max_identity": alignment["max_identity"],
                "union_sample_worst_case": alignment["worst_case"],
                "clopper_pearson_one_sided_95_upper_miss_rate": round(
                    cp_uniform, 12
                ),
                "clopper_pearson_one_sided_95_upper_miss_rate_union_nonprobability": round(
                    cp_union, 12
                ),
                "projected_residual_misses_upper_95": int(
                    math.ceil(cp_uniform * remaining_count)
                ),
                "projected_residual_misses_point_estimate": round(
                    uniform_rate * remaining_count, 3
                ),
                "unscreened_pairs_not_aligned": remaining_count
                - len(union_sample_pairs),
            }
        )
        if verbose:
            print(
                f"[stage2.2.2] layer2 sample: top={len(top_pairs)} "
                f"hits={len(layer2_top_hit_pairs)} uniform={len(uniform_pairs)} "
                f"hits={len(layer2_uniform_hit_pairs)} "
                f"union={len(union_sample_pairs)} "
                f"hits={len(layer2_union_hit_pairs)} "
                f"cp95={cp_uniform:.6f}",
                flush=True,
            )

    # ---- Combined newly discovered hits and exact impact ----
    hit_sources: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    for pair in baseline_hits:
        hit_sources[pair].add("baseline_reverification")
    for pair in layer1_hit_pairs:
        hit_sources[pair].add("layer1_permissive_new_pair")
    if exhaustive_remaining and remaining_count > 0:
        for pair in layer2_union_hit_pairs:
            hit_sources[pair].add("layer2_exhaustive_all_remaining")
    else:
        top_hit_set = set(layer2_top_hit_pairs)
        uniform_hit_set = set(layer2_uniform_hit_pairs)
        for pair in layer2_union_hit_pairs:
            if pair in top_hit_set:
                hit_sources[pair].add("layer2_top_ub_sample")
            if pair in uniform_hit_set:
                hit_sources[pair].add("layer2_uniform_random_sample")
    layer1_hit_set = set(layer1_hit_pairs)
    layer2_hit_set = set(layer2_union_hit_pairs)
    baseline_hit_set = set(baseline_hits)

    identity_by_pair: dict[tuple[str, str], float] = {}
    identity_by_pair.update(baseline_alignment["identities"])
    identity_by_pair.update(layer1_alignment["identities"])
    if remaining_count > 0 and not exhaustive_remaining:
        identity_by_pair.update(alignment["identities"])
    elif remaining_count > 0 and exhaustive_remaining:
        identity_by_pair.update(alignment["identities"])

    hash_to_clean = inputs["hash_to_clean_pdbs"]
    hash_to_rep = inputs["hash_to_rep_pdbs"]
    all_hit_pair_records: list[dict[str, Any]] = []
    for pair in sorted(hit_sources):
        qh, th = pair
        identity = identity_by_pair[pair]
        owners = sorted(hash_to_clean.get(qh, []))
        rep_owners = sorted(hash_to_rep.get(qh, []))
        modes = pair_mmseqs_metrics.get(pair, {})
        record: dict[str, Any] = {
            "query_sha256": qh,
            "target_sha256": th,
            "target_ref_id": ref_id_by_hash[th],
            "identity": round(float(identity), 12),
            "query_length": len(clean_seq_by_hash[qh]),
            "target_length": len(ref_seq_by_hash[th]),
            "pdb_ids": owners,
            "representative_pdb_ids": rep_owners,
            "sources": sorted(hit_sources[pair]),
        }
        if modes:
            record["mmseqs_permissive"] = modes
        all_hit_pair_records.append(record)

    affected_clean: set[str] = set()
    affected_reps: set[str] = set()
    hits_by_pdb: dict[str, list[dict[str, Any]]] = (
        collections.defaultdict(list)
    )
    for record in all_hit_pair_records:
        for pdb_id in record["pdb_ids"]:
            affected_clean.add(pdb_id)
            hits_by_pdb[pdb_id].append(record)
        for pdb_id in record["representative_pdb_ids"]:
            affected_reps.add(pdb_id)
    affected_clean_sorted = sorted(affected_clean)
    affected_reps_sorted = sorted(affected_reps)
    remaining_clean_pdbs = sorted(
        set(inputs["clean_pdbs"]) - affected_clean
    )
    hit_structures: list[dict[str, Any]] = []
    for pdb_id in affected_clean_sorted:
        records = hits_by_pdb.get(pdb_id, [])
        worst = max(
            records,
            key=lambda r: (
                r["identity"],
                r["query_length"],
                r["target_length"],
                r["query_sha256"],
                r["target_sha256"],
            ),
        )
        hit_structures.append(
            {
                "pdb_id": pdb_id,
                "is_representative": pdb_id in inputs["rep_set"],
                "final_cluster_id": inputs["pdb_to_final_cluster"][
                    pdb_id
                ],
                "hit_pair_count": len(records),
                "worst_global_identity": worst["identity"],
                "worst_query_length": worst["query_length"],
                "worst_target_length": worst["target_length"],
                "worst_target_ref_id": worst["target_ref_id"],
                "worst_query_sha256": worst["query_sha256"],
                "worst_target_sha256": worst["target_sha256"],
                "source_layers": sorted(
                    {
                        source
                        for rec in records
                        for source in rec["sources"]
                    }
                ),
            }
        )
    original_clusters_with_rejected_member = sorted(
        {
            inputs["pdb_to_final_cluster"][p]
            for p in affected_clean_sorted
        }
    )
    original_clusters_with_rejected_rank = sorted(
        {
            inputs["pdb_to_final_cluster"][p]
            for p in affected_reps_sorted
        }
    )
    remaining_clean_set = set(remaining_clean_pdbs)
    original_cluster_survival: dict[str, dict[str, Any]] = {}
    for cluster_id, members in sorted(inputs["cluster_members"].items()):
        surviving_members = sorted(set(members) & remaining_clean_set)
        original_cluster_survival[cluster_id] = {
            "original_member_count": len(members),
            "surviving_member_count": len(surviving_members),
            "fully_eliminated": not surviving_members,
            "has_rejected_member": len(surviving_members) < len(members),
        }
    fully_eliminated_clusters = sorted(
        cid
        for cid, info in original_cluster_survival.items()
        if info["fully_eliminated"]
    )
    partially_surviving_clusters = sorted(
        cid
        for cid, info in original_cluster_survival.items()
        if info["has_rejected_member"] and not info["fully_eliminated"]
    )
    unaffected_surviving_clusters = sorted(
        cid
        for cid, info in original_cluster_survival.items()
        if not info["has_rejected_member"]
    )
    original_cluster_impact = {
        "original_cluster_count": W3_REPRESENTATIVE_COUNT,
        "clusters_with_any_rejected_member_count": len(
            original_clusters_with_rejected_member
        ),
        "clusters_fully_eliminated_count": len(
            fully_eliminated_clusters
        ),
        "clusters_fully_unaffected_count": len(
            unaffected_surviving_clusters
        ),
        "clusters_partially_surviving_with_rejected_member_count": len(
            partially_surviving_clusters
        ),
        "clusters_surviving_under_discovered_hits_only_count": (
            len(unaffected_surviving_clusters)
            + len(partially_surviving_clusters)
        ),
        "fully_eliminated_cluster_ids": fully_eliminated_clusters,
        "partially_surviving_cluster_ids": partially_surviving_clusters,
        "unaffected_cluster_ids": unaffected_surviving_clusters,
        "note": (
            "Exact cluster membership impact from discovered-hit "
            "rejections only; residual unscreened pairs may eliminate "
            "additional surviving clusters."
        ),
    }

    # Cluster impact recomputation (exact W3-compatible) if misses found.
    cluster_impact: dict[str, Any] | None = None
    if all_hit_pair_records:
        if verbose:
            print(
                "[stage2.2.2] recomputing W3-compatible clusters: "
                f"affected_clean={len(affected_clean_sorted)} "
                f"remaining_clean={len(remaining_clean_pdbs)}",
                flush=True,
            )
        full_recompute = recompute_binding_chain_clusters(
            inputs["clean_pdbs"],
            inputs["pdb_contacting_chains"],
            inputs["manifest_by_pdb"],
            inputs["hash_to_seq"],
            target_hashes,
            ref_seq_by_hash,
            paths.cache_root / "cluster_impact" / "full_277",
            binary=binary,
            binary_sha=binary_sha,
        )
        w3_reps = {
            str(r["pdb_id"]): (
                str(r["cluster_id"]),
                sorted(str(m) for m in r["cluster_member_pdb_ids"]),
            )
            for r in inputs["w3"]["final_independent_binding_chain_clusters"][
                "representatives"
            ]
        }
        recomputed_reps = {
            str(r["pdb_id"]): (
                str(r["cluster_id"]),
                sorted(str(m) for m in r["cluster_member_pdb_ids"]),
            )
            for r in full_recompute["representatives"]
        }
        full_matches = recomputed_reps == w3_reps
        if not full_matches:
            raise RuntimeError(
                "W3 cluster recomputation reproduction mismatch on full 277"
            )
        remaining_info: dict[str, Any]
        if remaining_clean_pdbs:
            rem_recompute = recompute_binding_chain_clusters(
                remaining_clean_pdbs,
                inputs["pdb_contacting_chains"],
                inputs["manifest_by_pdb"],
                inputs["hash_to_seq"],
                target_hashes,
                ref_seq_by_hash,
                paths.cache_root
                / "cluster_impact"
                / "remaining_after_discovered_misses",
                binary=binary,
                binary_sha=binary_sha,
            )
            remaining_info = {
                "clean_structure_count": len(remaining_clean_pdbs),
                "recomputed_K_realized": rem_recompute["K_realized"],
                "delta_K_vs_w3_101": rem_recompute["K_realized"]
                - W3_REPRESENTATIVE_COUNT,
                "impact_scope_note": (
                    "Exact W3-compatible recomputation on the clean "
                    "structures surviving discovered-hit rejections only; "
                    "residual unscreened pairs may further reduce the "
                    "clean count and K_realized."
                ),
                "representative_pdb_ids": [
                    r["pdb_id"] for r in rem_recompute["representatives"]
                ],
                "final_cluster_ids": rem_recompute[
                    "final_cluster_ids"
                ],
                "final_unknown_count": len(
                    rem_recompute["final_unknown_pdb_ids"]
                ),
                "reference_linked_excluded_count": len(
                    rem_recompute["reference_linked_excluded_pdb_ids"]
                ),
                "final_graph": rem_recompute["final_graph"],
                "batch_summary": rem_recompute["batch_summary"],
                "search_provenance": rem_recompute[
                    "search_provenance"
                ],
            }
        else:
            remaining_info = {
                "clean_structure_count": 0,
                "recomputed_K_realized": 0,
                "delta_K_vs_w3_101": -W3_REPRESENTATIVE_COUNT,
                "impact_scope_note": (
                    "All clean structures are rejected by discovered "
                    "global_pairwise>=0.30 hits."
                ),
                "representative_pdb_ids": [],
                "final_cluster_ids": [],
                "final_unknown_count": 0,
                "reference_linked_excluded_count": 0,
                "final_graph": {
                    "surviving_binding_chain_sequence_count": 0,
                    "reference_sequence_count": len(target_hashes),
                    "span_b_edge_count": 0,
                    "component_count": len(target_hashes),
                    "reference_linked_component_count": len(target_hashes),
                },
                "batch_summary": {
                    "assigned_count": 0,
                    "unknown_count": 0,
                    "assigned_multi_cluster_interface_count": 0,
                },
                "search_provenance": None,
            }
        cluster_impact = {
            "method": (
                "W3-compatible recomputation: contacting-chain sequences, "
                "Span B (fident>=0.30 and min aligned-span coverage>=0.80) "
                "against surviving sequences plus all 4,775 prior_g4 refs, "
                "frozen contract binding-chain attribution, outcome-blind "
                "representative selection (resolution, r_free, pdb_id)."
            ),
            "full_277_w3_reproduction_check": {
                "matched": bool(full_matches),
                "computed_K_realized": full_recompute["K_realized"],
                "w3_K_realized": W3_REPRESENTATIVE_COUNT,
                "computed_representative_count": len(
                    full_recompute["representatives"]
                ),
                "w3_representative_count": len(w3_reps),
                "final_graph": full_recompute["final_graph"],
            },
            "remaining_after_discovered_miss_rejections": remaining_info,
        }

    # Worst identity / length details per source layer.
    def _worst_from_pairs(
        pairs: Iterable[tuple[str, str]],
        identities: Mapping[tuple[str, str], float],
    ) -> dict[str, Any] | None:
        best: dict[str, Any] | None = None
        for qh, th in pairs:
            identity = identities[(qh, th)]
            candidate = {
                "query_sha256": qh,
                "target_sha256": th,
                "target_ref_id": ref_id_by_hash[th],
                "identity": round(float(identity), 12),
                "query_length": len(clean_seq_by_hash[qh]),
                "target_length": len(ref_seq_by_hash[th]),
            }
            if best is None or (
                candidate["identity"],
                candidate["query_length"],
                candidate["target_length"],
            ) > (
                best["identity"],
                best["query_length"],
                best["target_length"],
            ):
                best = candidate
        return best

    # ---- Assemble evidence payload ----
    certified_scope_label = (
        "exhaustive_all_pairs"
        if (remaining_count == 0 or exhaustive_remaining)
        else "expanded_permissive_and_composition_audited"
    )
    oracle_claim_valid = len(all_hit_pair_records) == 0
    layer1_affected_clean = sorted(
        {
            p
            for p in inputs["clean_pdbs"]
            if any(
                p in inputs["hash_to_clean_pdbs"][q]
                for q, _ in layer1_hit_set
            )
        }
    )
    layer1_affected_reps = sorted(
        set(layer1_affected_clean) & inputs["rep_set"]
    )
    layer2_affected_clean = sorted(
        {
            p
            for p in inputs["clean_pdbs"]
            if any(
                p in inputs["hash_to_clean_pdbs"][q]
                for q, _ in layer2_hit_set
            )
        }
    )
    layer2_affected_reps = sorted(
        set(layer2_affected_clean) & inputs["rep_set"]
    )
    layer2_worst = _worst_from_pairs(
        layer2_hit_set,
        identity_by_pair,
    ) if layer2_hit_set else None
    layer1_worst = _worst_from_pairs(
        layer1_hit_set,
        identity_by_pair,
    ) if layer1_hit_set else None
    baseline_worst = _worst_from_pairs(
        baseline_hit_set,
        identity_by_pair,
    ) if baseline_hit_set else None
    layer1_hit_records_full = [
        rec
        for rec in all_hit_pair_records
        if "layer1_permissive_new_pair" in rec["sources"]
    ]
    worst_hit_overall = (
        _worst_from_pairs(hit_sources.keys(), identity_by_pair)
        if hit_sources
        else None
    )
    recomputed_k_display = 0
    if cluster_impact and remaining_clean_pdbs:
        recomputed_k_display = int(
            cluster_impact["remaining_after_discovered_miss_rejections"][
                "recomputed_K_realized"
            ]
        )

    reference_records_clean = len(clean_hashes) * len(target_hashes)
    reference_records_rep = len(rep_hashes) * len(target_hashes)
    evidence: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "generated_at_utc": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
        ),
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "version": VERSION,
        "label": LABEL,
        "status": STATUS_COMPLETED,
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "guard": guard,
        "thresholds": {
            "full_chain_min_identity": FULL_CHAIN_MIN_IDENTITY,
            "global_pairwise_identity_formula": (
                GLOBAL_PAIRWISE_IDENTITY_FORMULA
            ),
            "global_pairwise_denominator": GLOBAL_PAIRWISE_DENOMINATOR,
            "global_pairwise_threshold_rule": (
                GLOBAL_PAIRWISE_THRESHOLD_RULE
            ),
            "aligner_params": dict(SCHEMA_ALIGNER_PARAMS),
            "composition_upper_bound_formula": (
                COMPOSITION_UPPER_BOUND_FORMULA
            ),
            "composition_upper_bound_exact_fraction_pruning": (
                "prune iff Fraction(numerator, max(1, min(len_a, len_b))) "
                "< Fraction(str(0.30)); equality is never pruned"
            ),
            "max_mmseqs_threads": MAX_MMSEQS_THREADS,
            "permissive_mmseqs_params": {
                "default": permissive_base,
                "seq_id_mode_1": {**permissive_base, "seq_id_mode": 1},
            },
            "uniform_random_seed": UNIFORM_RANDOM_SEED,
            "top_ub_sample_size": TOP_UB_SAMPLE_SIZE,
            "uniform_random_sample_size": UNIFORM_RANDOM_SAMPLE_SIZE,
            "exhaustive_runtime_limit_sec": EXHAUSTIVE_RUNTIME_LIMIT_SEC,
        },
        "input_provenance": {
            **inputs["inputs_provenance"],
            "mmseqs_binary": {
                "path": str(binary),
                "sha256": binary_sha,
                "release": MMSEQS_RELEASE,
                "expected_sha256": MMSEQS_BINARY_SHA256_EXPECTED,
                "threads_max": MAX_MMSEQS_THREADS,
            },
            "cache_root": str(paths.cache_root),
            "query_fasta": {
                "path": str(query_fasta),
                "sha256": query_sha,
                "records": len(clean_hashes),
            },
            "target_fasta": {
                "path": str(target_fasta),
                "sha256": target_sha,
                "records": len(target_hashes),
            },
        },
        "baseline_w3_prescreen": {
            "w3_claim_boundary": "prescreened_global_pairwise",
            "w3_reported": inputs["inputs_provenance"][
                "w3_evidence_reported"
            ],
            "reconstructed_clean_unique_sequence_prescreen": {
                "baseline_pairs": len(baseline_clean),
                "baseline_query_sequences": inputs[
                    "baseline_query_count_clean"
                ],
                "baseline_target_sequences": inputs[
                    "baseline_target_count_clean"
                ],
                "baseline_pairs_representatives": len(baseline_rep),
            },
            "baseline_reverification_with_frozen_g6": {
                "aligned_pairs": baseline_alignment["aligned_pairs"],
                "computed_pairs": baseline_alignment["computed_pairs"],
                "cache_hit_pairs": baseline_alignment["cache_hit_pairs"],
                "elapsed_sec": baseline_alignment["elapsed_sec"],
                "hits_ge_0_30": len(baseline_hit_set),
                "max_identity": round(
                    baseline_alignment["max_identity"], 12
                ),
                "worst_case": baseline_alignment["worst_case"],
                "worst_hit": baseline_worst,
                "note": (
                    "W3 already evaluated these pre-screened pairs; "
                    "re-verification is an audit consistency check."
                ),
            },
        },
        "layer1_permissive_mmseqs": {
            "description": (
                "Pinned MMseqs2 15-6f452 permissive recall expansion: "
                "all 134 globally unique polymer sequences of the 277 "
                "clean structures (cs_<sha256>) vs all 4,775 strict "
                "prior_g4 reference sequences (seq_<sha256>), default "
                "identity mode and --seq-id-mode 1; 100% of newly "
                "discovered pairs aligned with frozen G6 PairwiseAligner."
            ),
            "modes": layer1_modes,
            "query_sequences": len(clean_hashes),
            "target_sequences": len(target_hashes),
            "total_possible_unique_sequence_pairs": reference_records_clean,
            "default_unique_pairs": len(default_pairs),
            "seq_id_mode_1_unique_pairs": len(seqid1_pairs),
            "intersection_unique_pairs": len(default_pairs & seqid1_pairs),
            "default_only_unique_pairs": len(
                default_pairs - seqid1_pairs
            ),
            "seq_id_mode_1_only_unique_pairs": len(
                seqid1_pairs - default_pairs
            ),
            "union_unique_pairs": len(permissive_union),
            "baseline_pairs_recaptured": baseline_recaptured,
            "input_nonempty_guard": input_guard,
            "new_pairs_not_in_w3_e10_prescreen": len(
                new_layer1_pairs
            ),
            "new_pairs_aligned_with_frozen_g6": layer1_alignment[
                "aligned_pairs"
            ],
            "alignment_computed_pairs": layer1_alignment[
                "computed_pairs"
            ],
            "alignment_cache_hit_pairs": layer1_alignment[
                "cache_hit_pairs"
            ],
            "alignment_workers_used": layer1_alignment[
                "workers_used"
            ],
            "alignment_elapsed_sec": layer1_alignment["elapsed_sec"],
            "new_pairs_max_identity": round(
                layer1_alignment["max_identity"], 12
            ),
            "new_pairs_worst_case": layer1_alignment["worst_case"],
            "new_pairs_hits_ge_0_30": len(layer1_hit_set),
            "new_pairs_hit_records": layer1_hit_records_full,
            "affected_clean_pdb_ids": layer1_affected_clean,
            "affected_representative_pdb_ids": layer1_affected_reps,
            "worst_hit": layer1_worst,
        },
        "layer2_composition_audit": {
            "description": (
                "Exact 1-mer amino-acid composition upper bound "
                "(sum_aa min(count_a,count_b) / max(1,min(len_a,len_b))) "
                "prunes only pairs mathematically unable to reach 0.30; "
                "remaining unscreened pairs are audited exhaustively if "
                "measured runtime is under 90s, otherwise via a "
                "deterministic stratified sample."
            ),
            "clean_unique_sequence_pair_universe": reference_records_clean,
            "representative_unique_sequence_pair_universe": (
                reference_records_rep
            ),
            "clean_partition": counts_clean,
            "representative_partition": counts_rep,
            "clean_partition_percentages": {
                key: round(100.0 * value / reference_records_clean, 6)
                for key, value in counts_clean.items()
            },
            "representative_partition_percentages": {
                key: round(100.0 * value / reference_records_rep, 6)
                for key, value in counts_rep.items()
            },
            "raw_composition_pruned_clean": classification[
                "raw_composition_pruned_clean"
            ],
            "raw_composition_pruned_representatives": classification[
                "raw_composition_pruned_representatives"
            ],
            "composition_pruned_overlap_baseline": classification[
                "composition_pruned_overlap_baseline"
            ],
            "composition_pruned_overlap_layer1_new": classification[
                "composition_pruned_overlap_layer1_new"
            ],
            "category_sum_check_clean": (
                sum(counts_clean.values()) == reference_records_clean
            ),
            "category_sum_check_representatives": (
                sum(counts_rep.values()) == reference_records_rep
            ),
            **{
                k: v
                for k, v in layer2_info.items()
                if k
                not in {
                    "top_ub_worst_hits",
                }
            },
            "top_ub_sample_worst_hits": layer2_info.get(
                "top_ub_worst_hits", []
            ),
            "top_ub_selection_tie_break": (
                "heap retains largest (upper_bound, query_sha256, "
                "target_sha256) tuples; reported sorted by "
                "(-upper_bound, query_sha256, target_sha256)"
            ),
            "layer2_hits_ge_0_30": len(layer2_hit_set),
            "layer2_hit_records": layer2_hit_records,
            "affected_clean_pdb_ids": layer2_affected_clean,
            "affected_representative_pdb_ids": layer2_affected_reps,
            "worst_hit": layer2_worst,
        },
        "missed_hits_analysis": {
            "zero_missed_hits": len(all_hit_pair_records) == 0,
            "misses_discovered": len(all_hit_pair_records) > 0,
            "total_unique_hit_pairs": len(all_hit_pair_records),
            "total_hit_pairs_by_source": {
                "baseline_reverification": len(baseline_hit_set),
                "layer1_permissive_new_pairs": len(layer1_hit_set),
                "layer2_sampled_or_exhaustive": len(layer2_hit_set),
            },
            "all_discovered_hit_pairs": all_hit_pair_records,
            "hit_structures": hit_structures,
            "worst_hit_overall": worst_hit_overall,
            "affected_clean_pdb_ids": affected_clean_sorted,
            "affected_representative_pdb_ids": affected_reps_sorted,
            "original_clean_structure_count": len(inputs["clean_pdbs"]),
            "newly_rejected_clean_structure_count": len(
                affected_clean_sorted
            ),
            "remaining_clean_structure_count": len(
                remaining_clean_pdbs
            ),
            "remaining_clean_structure_count_note": (
                "Upper bound from discovered hits only; residual "
                "unscreened pairs may additionally reject surviving "
                "structures."
            ),
            "remaining_clean_pdb_ids": remaining_clean_pdbs,
            "original_representative_count": len(inputs["rep_pdbs"]),
            "newly_rejected_representative_count": len(
                affected_reps_sorted
            ),
            "original_final_clusters_with_any_rejected_member_count": len(
                original_clusters_with_rejected_member
            ),
            "original_final_clusters_with_rejected_representative_count": len(
                original_clusters_with_rejected_rank
            ),
            "original_final_clusters_unaffected_by_discovered_misses_count": (
                W3_REPRESENTATIVE_COUNT
                - len(original_clusters_with_rejected_member)
            ),
            "original_final_cluster_impact": original_cluster_impact,
            "cluster_impact_recomputation": cluster_impact,
        },
        "honest_scope_classification": {
            "w3_prior_claim_boundary": "prescreened_global_pairwise",
            "certified_scope_label": certified_scope_label,
            "possible_labels": [
                "prescreened_global_pairwise",
                "expanded_permissive_and_composition_audited",
                "exhaustive_all_pairs",
            ],
            "exhaustive_all_pairs": bool(
                remaining_count == 0 or exhaustive_remaining
            ),
            "w3_original_claim_still_valid": bool(oracle_claim_valid),
            "residual_unscreened_pairs": (
                0
                if (remaining_count == 0 or exhaustive_remaining)
                else remaining_count
                - layer2_info.get("union_sample_aligned", 0)
            ),
            "residual_unscreened_population_before_sampling": (
                0 if exhaustive_remaining else remaining_count
            ),
            "clopper_pearson_one_sided_95_upper_miss_rate": layer2_info.get(
                "clopper_pearson_one_sided_95_upper_miss_rate", 0.0
            ),
            "projected_residual_misses_upper_95": layer2_info.get(
                "projected_residual_misses_upper_95", 0
            ),
            "zero_missed_hits": len(all_hit_pair_records) == 0,
            "statement": (
                "W3 only certified prescreened_global_pairwise. This audit "
                f"attains {certified_scope_label}. "
                + (
                    "No global_pairwise>=0.30 misses were discovered in the "
                    "audited pairs."
                    if not all_hit_pair_records
                    else (
                        f"CRITICAL: {len(all_hit_pair_records)} unique "
                        "global_pairwise>=0.30 missed pairs were discovered, "
                        f"affecting {len(affected_clean_sorted)}/277 clean "
                        "structures and "
                        f"{len(affected_reps_sorted)}/101 representatives; "
                        "the W3 277-clean / 101-cluster strict claim is "
                        "INVALIDATED; W3-compatible recomputation on "
                        f"{len(remaining_clean_pdbs)} surviving clean "
                        "structures yields "
                        f"K_realized={recomputed_k_display} "
                        "(upper bound pending residual audit; see "
                        "missed_hits_analysis.cluster_impact_recomputation)."
                    )
                )
                + (
                    " All 639,850 unique clean-sequence pairs are covered "
                    "by baseline, permissive alignment, exact composition "
                    "pruning, or exhaustive residual alignment."
                    if certified_scope_label == "exhaustive_all_pairs"
                    else (
                        " Residual unscreened pairs remain; see "
                        "Clopper-Pearson 95% upper bound and limitations."
                    )
                )
            ),
        },
        "limitations": [
            (
                "Research-discovery audit only: zero network calls, zero "
                "mmCIF downloads, zero docking, zero model training/"
                "inference, zero RMSD evaluation, zero GPU, and zero "
                "Torch were used."
            ),
            (
                "Non-sealing: locked_v1/ is absent, vault_sealed=False, "
                "STAGE2_TRAINING_AUTHORIZED=False, G4/G6 remain BLOCKED, "
                "and all five claim flags remain False."
            ),
            (
                "This audit only examines all globally unique polymer "
                "chain sequences of the 277 strict Protocol v2 verbatim "
                "clean structures (and their 107 unique sequences among "
                "101 representatives) against the 4,775 strict prior_g4 "
                "full-chain reference sequences; verified/protected "
                "scopes and non-prior_g4 pools were not re-audited here."
            ),
            (
                "The 1-mer composition upper bound is mathematically "
                "exact but loose for protein sequences with similar "
                "amino-acid composition; it prunes only pairs that are "
                "provably unable to reach global_pairwise >= 0.30."
            ),
            (
                "Permissive MMseqs2 expansion is a heuristic recall "
                "expansion, not an exhaustive screen; pairs it did not "
                "emit remain in the Layer 2 residual universe."
            ),
            (
                "When the deterministic stratified sample is used, the "
                "top-5,000 upper-bound stratum is enriched for likely "
                "hits (non-probability), while the 2,000 uniform random "
                "pairs (seed 20261227) provide the unbiased "
                "Clopper-Pearson 95% upper bound on residual miss rate; "
                "residual misses can still exist and the projected upper "
                "bound is reported explicitly."
            ),
            (
                "Any discovered missed global_pairwise>=0.30 pair "
                "invalidates W3's prescreened_global_pairwise positive "
                "clean status for its owning clean structures; corrected "
                "cluster counts are computed by an exact W3-compatible "
                "Span B binding-chain recomputation, not by modifying W3 "
                "evidence files."
            ),
        ],
    }
    evidence["evidence_size_guard"] = {
        "max_bytes": MAX_EVIDENCE_BYTES,
        "json_bytes_estimate": None,
    }
    # Remove temporary placeholder before size calculation.
    evidence.pop("evidence_size_guard")
    return evidence


# ---------------------------------------------------------------------------
# Evidence rendering / writing
# ---------------------------------------------------------------------------


def _fmt(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:.12g}"
    return str(value)


def render_markdown(evidence: Mapping[str, Any]) -> str:
    lines: list[str] = []
    add = lines.append
    add(
        "# Step 11 Stage 2.2.2 · W2 Global Pairwise Search Completeness "
        "& Pre-Screen Miss-Rate Audit (P1-06)"
    )
    add("")
    add(f"- **Schema:** `{evidence['schema_id']}`")
    add(f"- **Generated (UTC):** `{evidence['generated_at_utc']}`")
    add(
        f"- **Branch / base commit:** `{evidence['branch']}` / "
        f"`{evidence['base_commit']}`"
    )
    add(f"- **Status / label:** `{evidence['status']}` / `{evidence['label']}`")
    add(
        "- **Guards:** `locked_v1_exists=False`, `vault_sealed=False`, "
        "`STAGE2_TRAINING_AUTHORIZED=False`, `G4_STATUS=BLOCKED`, "
        "`G6_STATUS=BLOCKED`; all five claim flags `False`."
    )
    guard = evidence["guard"]
    add(
        "- **Zero-Torch / zero-network:** "
        f"`zero_torch_runtime={_fmt(guard['zero_torch_runtime'])}`; "
        f"network calls = `{guard['network_calls']}`, "
        f"mmCIF downloads = `{guard['mmcif_downloads']}`, "
        f"docking = `{guard['docking_runs_executed']}`, "
        f"training/inference = `{guard['model_inferences_executed']}`, "
        f"GPU = `{guard['gpu_jobs']}`."
    )
    prov = evidence["input_provenance"]
    add("")
    add("## 1. Inputs and provenance")
    add("")
    add("| Input | Records | SHA-256 | Path |")
    add("|---|---:|---|---|")
    for key, label in (
        ("w3_evidence", "W3 evidence JSON"),
        ("w2_detail", "W2 detail JSON"),
        ("manifest", "frozen 1801 manifest"),
        ("option_a_fasta", "Option A unique sequences FASTA"),
        ("ref_full_fasta", "strict prior_g4 ref_full.fasta"),
    ):
        block = prov[key]
        records = block.get(
            "n_entries", block.get("records", block.get("records"))
        )
        add(
            f"| {label} | {_fmt(records)} | "
            f"`{block['sha256']}` | `{block['path']}` |"
        )
    mm = prov["mmseqs_binary"]
    add(
        f"| MMseqs2 binary | release `{mm['release']}` | "
        f"`{mm['sha256']}` | `{mm['path']}` |"
    )
    derived = prov["derived_counts"]
    add("")
    add(
        f"- Clean structures: **{_fmt(derived['clean_pdb_count'])}**; "
        f"representatives: **{_fmt(derived['representative_pdb_count'])}**"
    )
    add(
        f"- Globally unique clean polymer sequences: "
        f"**{_fmt(derived['clean_unique_sequence_count'])}** "
        f"(from {_fmt(derived['clean_per_pdb_unique_sequence_records'])} "
        "per-structure chain records)"
    )
    add(
        f"- Globally unique representative sequences: "
        f"**{_fmt(derived['representative_unique_sequence_count'])}** "
        f"(from "
        f"{_fmt(derived['representative_per_pdb_unique_sequence_records'])} "
        "per-structure chain records)"
    )
    add(
        f"- Strict `prior_g4` reference sequences: "
        f"**{_fmt(derived['strict_prior_g4_reference_count'])}** "
        f"(unique: {_fmt(derived['strict_prior_g4_unique_sequence_count'])})"
    )
    add(
        f"- Pair universe: clean "
        f"**{_fmt(derived['clean_cross_reference_pair_universe'])}** "
        f"(= {derived['clean_unique_sequence_count']} x 4,775); "
        "representatives "
        f"**{_fmt(derived['representative_cross_reference_pair_universe'])}**"
    )
    add("")
    add("## 2. W3 baseline `prescreened_global_pairwise` boundary")
    add("")
    base = evidence["baseline_w3_prescreen"]
    rep = base["w3_reported"]
    add(
        f"- W3 reported: `aligned_pairs={_fmt(rep['strict_global_pairwise_aligned_pairs'])}`, "
        f"`target_sequences={_fmt(rep['strict_global_pairwise_target_sequence_count'])}`, "
        f"`query_sequences={_fmt(rep['strict_global_pairwise_query_sequence_count'])}`, "
        f"pair space = `655 x 4,775 = "
        f"{_fmt(rep['w3_total_possible_prescreen_pair_space'])}`, "
        f"global_pairwise rejections = "
        f"{_fmt(rep['strict_global_pairwise_rejected_count'])}."
    )
    rec = base["reconstructed_clean_unique_sequence_prescreen"]
    add(
        f"- Reconstructed clean unique-sequence pre-screen pairs: "
        f"**{_fmt(rec['baseline_pairs'])}** "
        f"({rec['baseline_query_sequences']} query sequences x "
        f"{rec['baseline_target_sequences']} targets); representative "
        f"subset: **{_fmt(rec['baseline_pairs_representatives'])}**."
    )
    rev = base["baseline_reverification_with_frozen_g6"]
    add(
        f"- Frozen-G6 re-verification of baseline pairs: "
        f"{_fmt(rev['aligned_pairs'])} aligned, "
        f"hits >= 0.30 = **{_fmt(rev['hits_ge_0_30'])}**, "
        f"max identity = `{_fmt(rev['max_identity'])}`."
    )
    add("")
    add("## 3. Audit Layer 1 — permissive MMseqs2 recall expansion")
    add("")
    l1 = evidence["layer1_permissive_mmseqs"]
    add(
        "| Mode | Rows | Unique pairs | Elapsed (s) | Command |"
    )
    add("|---|---:|---:|---:|---|")
    for tag in ("default", "seq_id_mode_1"):
        mode = l1["modes"][tag]
        add(
            f"| `{tag}` | {_fmt(mode['rows'])} | "
            f"{_fmt(mode['unique_pairs'])} | "
            f"{_fmt(mode['elapsed_sec'])} | "
            f"`{' '.join(mode['command'])}` |"
        )
    add("")
    add(
        f"- Union unique pairs: **{_fmt(l1['union_unique_pairs'])}**; "
        f"intersection: {_fmt(l1['intersection_unique_pairs'])}; "
        f"baseline recaptured: {_fmt(l1['baseline_pairs_recaptured'])}."
    )
    add(
        f"- Newly discovered pairs (not in W3 -e 10 pre-screen): "
        f"**{_fmt(l1['new_pairs_not_in_w3_e10_prescreen'])}**; "
        "100% aligned with frozen G6 = "
        f"**{_fmt(l1['new_pairs_aligned_with_frozen_g6'])}** "
        f"(computed {_fmt(l1['alignment_computed_pairs'])}, cache "
        f"{_fmt(l1['alignment_cache_hit_pairs'])}, "
        f"elapsed {_fmt(l1['alignment_elapsed_sec'])} s)."
    )
    add(
        f"- Layer 1 `global_pairwise >= 0.30` hits discovered: "
        f"**{_fmt(l1['new_pairs_hits_ge_0_30'])}**; max identity = "
        f"`{_fmt(l1['new_pairs_max_identity'])}`; affected clean "
        f"structures = {_fmt(len(l1['affected_clean_pdb_ids']))}/277, "
        f"representatives = "
        f"{_fmt(len(l1['affected_representative_pdb_ids']))}/101."
    )
    add("")
    add("## 4. Audit Layer 2 — composition-bounded all-pairs audit")
    add("")
    l2 = evidence["layer2_composition_audit"]
    add("| Pair category (precedence order) | Clean (134 x 4,775) | Reps (107 x 4,775) |")
    add("|---|---:|---:|")
    for key, label in (
        ("baseline_prescreened", "Baseline W3 -e 10 pre-screen"),
        ("layer1_permissive_new", "Layer 1 permissive-new (G6 aligned)"),
        ("composition_pruned", "Exact 1-mer composition bound < 0.30"),
        ("remaining_unscreened", "Remaining unscreened"),
    ):
        add(
            f"| {label} | {_fmt(l2['clean_partition'][key])} | "
            f"{_fmt(l2['representative_partition'][key])} |"
        )
    add("")
    add(
        f"- Raw composition-bound pruned pairs (before category precedence): "
        f"clean {_fmt(l2['raw_composition_pruned_clean'])}, "
        f"representatives "
        f"{_fmt(l2['raw_composition_pruned_representatives'])}."
    )
    add(
        f"- Category partition conservation: clean "
        f"`{_fmt(l2['category_sum_check_clean'])}`, representatives "
        f"`{_fmt(l2['category_sum_check_representatives'])}`."
    )
    add(
        f"- Remaining unscreened population: "
        f"**{_fmt(l2['remaining_unscreened_pairs'])}** pairs. "
        f"Pilot-estimated exhaustive runtime: "
        f"`{_fmt(l2['estimated_exhaustive_runtime_sec'])}` s "
        f"(exhaustive selected: `{_fmt(l2['exhaustive_remaining_selected'])}`; "
        f"limit `{_fmt(l2['exhaustive_runtime_limit_sec'])}` s)."
    )
    if l2["mode"] == "deterministic_stratified_sample":
        add(
            f"- Sample mode: deterministic stratified — top-UB "
            f"`{_fmt(l2['top_ub_sample_aligned'])}` pairs "
            f"(`{_fmt(l2['top_ub_sample_hits'])}` hits, empirical rate "
            f"`{_fmt(l2['top_ub_sample_empirical_miss_rate'])}`) + "
            f"uniform random `{_fmt(l2['uniform_random_sample_aligned'])}` "
            f"pairs (seed `{l2['uniform_random_seed']}`, "
            f"`{_fmt(l2['uniform_random_sample_hits'])}` hits, empirical "
            f"rate `{_fmt(l2['uniform_random_sample_empirical_miss_rate'])}`); "
            f"union `{_fmt(l2['union_sample_aligned'])}` aligned pairs, "
            f"`{_fmt(l2['union_sample_hits'])}` unique hits."
        )
        add(
            f"- Clopper-Pearson one-sided 95% upper bound on residual miss "
            f"rate (uniform random stratum): "
            f"**{_fmt(l2['clopper_pearson_one_sided_95_upper_miss_rate'])}**; "
            f"projected residual missed pairs upper bound: "
            f"**{_fmt(l2['projected_residual_misses_upper_95'])}** "
            f"(point estimate "
            f"`{_fmt(l2['projected_residual_misses_point_estimate'])}`); "
            f"unscreened pairs not aligned: "
            f"**{_fmt(l2['unscreened_pairs_not_aligned'])}**."
        )
    else:
        add(
            f"- Layer 2 aligned `{_fmt(l2.get('aligned_pairs', 0))}` pairs "
            f"with `{_fmt(l2.get('hits', 0))}` hits; mode "
            f"`{l2['mode']}`."
        )
    add("")
    add("## 5. Discovered `global_pairwise >= 0.30` misses (honest finding)")
    add("")
    miss = evidence["missed_hits_analysis"]
    add(
        f"- **Total unique discovered hit pairs:** "
        f"**{_fmt(miss['total_unique_hit_pairs'])}** "
        f"(zero missed hits = `{_fmt(miss['zero_missed_hits'])}`)."
    )
    add(
        f"- By source: {miss['total_hit_pairs_by_source']}"
    )
    add(
        f"- **Affected clean structures:** "
        f"**{_fmt(miss['newly_rejected_clean_structure_count'])} / 277**; "
        "remaining clean structures under discovered hits only (upper "
        f"bound pending residual audit): "
        f"**{_fmt(miss['remaining_clean_structure_count'])}**."
    )
    add(
        f"- **Affected representatives:** "
        f"**{_fmt(miss['newly_rejected_representative_count'])} / 101**; "
        f"original clusters with any rejected member: "
        f"**{_fmt(miss['original_final_clusters_with_any_rejected_member_count'])} / 101**; "
        f"with rejected representative: "
        f"**{_fmt(miss['original_final_clusters_with_rejected_representative_count'])} / 101**."
    )
    cluster_membership = miss.get("original_final_cluster_impact")
    if cluster_membership:
        add(
            "- Original 101 clusters under discovered hits only: "
            f"fully eliminated = "
            f"**{_fmt(cluster_membership['clusters_fully_eliminated_count'])}**, "
            f"fully unaffected = "
            f"**{_fmt(cluster_membership['clusters_fully_unaffected_count'])}**, "
            f"partially surviving with a rejected member = "
            f"**{_fmt(cluster_membership['clusters_partially_surviving_with_rejected_member_count'])}**; "
            f"surviving clusters = "
            f"**{_fmt(cluster_membership['clusters_surviving_under_discovered_hits_only_count'])} / 101**."
        )
    if miss.get("worst_hit_overall"):
        w = miss["worst_hit_overall"]
        add(
            f"- Worst discovered hit pair: identity `{_fmt(w['identity'])}`, "
            f"qlen {w['query_length']}, tlen {w['target_length']}, "
            f"target `{w['target_ref_id']}`."
        )
    if miss["all_discovered_hit_pairs"]:
        add("")
        add("### Worst discovered hit pairs (top 25 by identity)")
        add("")
        add("| Query hash | Target ref | Identity | qlen | tlen | PDBs | Reps | Sources |")
        add("|---|---|---:|---:|---:|---|---|---|")
        worst_pairs = sorted(
            miss["all_discovered_hit_pairs"],
            key=lambda r: (
                -r["identity"],
                -max(r["query_length"], r["target_length"]),
                r["query_sha256"],
                r["target_sha256"],
            ),
        )[:25]
        for rec in worst_pairs:
            pdbs = ",".join(rec["pdb_ids"][:8])
            if len(rec["pdb_ids"]) > 8:
                pdbs += f",...+{len(rec['pdb_ids']) - 8}"
            reps = ",".join(rec["representative_pdb_ids"]) or "-"
            add(
                f"| `{rec['query_sha256'][:12]}...` | "
                f"`{rec['target_ref_id']}` | "
                f"`{_fmt(rec['identity'])}` | "
                f"{rec['query_length']} | {rec['target_length']} | "
                f"{pdbs} | {reps} | "
                f"{','.join(rec['sources'])} |"
            )
        add("")
        add(
            f"- Full list of all {_fmt(len(miss['all_discovered_hit_pairs']))} "
            "hit pairs and per-structure worst-hit metadata is in the JSON "
            "evidence."
        )
    ci = miss.get("cluster_impact_recomputation")
    if ci:
        full = ci["full_277_w3_reproduction_check"]
        rem = ci["remaining_after_discovered_miss_rejections"]
        add("")
        add("### Exact cluster recomputation impact (W3-compatible)")
        add("")
        add(
            f"- Full-277 W3 reproduction check: matched = "
            f"`{_fmt(full['matched'])}` (computed K = "
            f"{_fmt(full['computed_K_realized'])}, W3 K = "
            f"{_fmt(full['w3_K_realized'])})."
        )
        add(
            f"- After excluding structures with discovered misses (upper "
            f"bound pending residual audit): "
            f"clean structures = {_fmt(rem['clean_structure_count'])}, "
            f"recomputed **K_realized = {_fmt(rem['recomputed_K_realized'])}** "
            f"(delta vs W3 = {_fmt(rem['delta_K_vs_w3_101'])}); "
            f"multi-cluster interfaces = "
            f"{_fmt(rem['batch_summary'].get('assigned_multi_cluster_interface_count'))}, "
            f"reference-linked excluded = "
            f"{_fmt(rem['reference_linked_excluded_count'])}."
        )
    add("")
    add("## 6. Honest scope classification")
    add("")
    scope = evidence["honest_scope_classification"]
    add(f"- **W3 prior claim boundary:** `{scope['w3_prior_claim_boundary']}`")
    add(f"- **This audit scope label:** `{scope['certified_scope_label']}`")
    add(
        f"- Exhaustive all pairs: `{_fmt(scope['exhaustive_all_pairs'])}`; "
        f"residual unscreened pairs: "
        f"`{_fmt(scope['residual_unscreened_pairs'])}`; "
        f"CP95 upper miss rate: "
        f"`{_fmt(scope['clopper_pearson_one_sided_95_upper_miss_rate'])}`."
    )
    add(f"- Statement: {scope['statement']}")
    add("")
    add("## 7. Guardrails and limitations")
    add("")
    for item in evidence["limitations"]:
        add(f"- {item}")
    add("")
    return "\n".join(lines)


def write_evidence(
    evidence: dict[str, Any],
    *,
    output_json: str | Path = DEFAULT_OUTPUT_JSON,
    output_md: str | Path = DEFAULT_OUTPUT_MD,
) -> dict[str, int]:
    payload = {
        k: v
        for k, v in evidence.items()
        if k != "evidence_size_guard"
    }
    json_text = (
        json.dumps(
            payload, indent=2, ensure_ascii=False, allow_nan=False
        )
        + "\n"
    )
    json_bytes = len(json_text.encode("utf-8"))
    if json_bytes >= MAX_EVIDENCE_BYTES:
        raise RuntimeError(
            f"committed JSON evidence would be {json_bytes} bytes "
            f"(limit < {MAX_EVIDENCE_BYTES})"
        )
    md_text = render_markdown(payload)
    md_bytes = len(md_text.encode("utf-8"))
    json_path = Path(output_json)
    md_path = Path(output_md)
    write_text_atomic(json_path, json_text)
    write_text_atomic(md_path, md_text)
    return {
        "json_bytes": json_bytes,
        "md_bytes": md_bytes,
        "json_path": str(json_path),
        "md_path": str(md_path),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Stage 2.2.2 W2 global pairwise search completeness and "
            "pre-screen miss-rate audit (P1-06)."
        )
    )
    parser.add_argument("--output-json", default=str(DEFAULT_OUTPUT_JSON))
    parser.add_argument("--output-md", default=str(DEFAULT_OUTPUT_MD))
    parser.add_argument("--cache-root", default=str(DEFAULT_CACHE_ROOT))
    parser.add_argument("--w2-detail", default=str(DEFAULT_W2_DETAIL_PATH))
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST_PATH))
    parser.add_argument("--w3-evidence", default=str(DEFAULT_W3_EVIDENCE_PATH))
    parser.add_argument("--option-a-fasta", default=str(DEFAULT_OPTION_A_FASTA))
    parser.add_argument("--ref-full-fasta", default=str(DEFAULT_REF_FULL_FASTA))
    parser.add_argument(
        "--w3-search-dir", default=str(DEFAULT_W3_SEARCH_DIR)
    )
    parser.add_argument(
        "--vault-root", default=str(DEFAULT_VAULT_ROOT)
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    paths = AuditPaths(
        w2_detail=Path(args.w2_detail),
        manifest=Path(args.manifest),
        w3_evidence=Path(args.w3_evidence),
        option_a_fasta=Path(args.option_a_fasta),
        ref_full_fasta=Path(args.ref_full_fasta),
        w3_search_dir=Path(args.w3_search_dir),
        cache_root=Path(args.cache_root),
        vault_root=Path(args.vault_root),
        output_json=Path(args.output_json),
        output_md=Path(args.output_md),
    )
    evidence = run_global_pairwise_audit(paths, verbose=True)
    written = write_evidence(
        evidence,
        output_json=paths.output_json,
        output_md=paths.output_md,
    )
    print(
        "[stage2.2.2] evidence written: "
        f"json_bytes={written['json_bytes']} "
        f"md_bytes={written['md_bytes']}",
        flush=True,
    )
    miss = evidence["missed_hits_analysis"]
    scope = evidence["honest_scope_classification"]
    print(
        "[stage2.2.2] summary: "
        f"unique_hit_pairs={miss['total_unique_hit_pairs']} "
        f"affected_clean={miss['newly_rejected_clean_structure_count']}/277 "
        f"affected_reps={miss['newly_rejected_representative_count']}/101 "
        f"scope={scope['certified_scope_label']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
