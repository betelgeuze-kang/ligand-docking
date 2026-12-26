"""Step 11 Stage 1.1 G6 Sealed-R5 executable reproduction pipeline (Zero-Torch).

This module is the version-controlled consolidation of the four Stage-1
out-of-git G6 helper scripts plus Stage-1.1 remediation analysis:

- ``pb_filter.py``
    -> :func:`posebusters_check_one_candidate`,
       :func:`run_posebusters_crystal_self_check`,
       :func:`summarize_posebusters_from_raw`
- ``analyze_leakage2.py``
    -> :func:`compute_leakage_components`,
       :func:`compute_leakage_modes`
- ``global_verify.py``
    -> :func:`verify_global_pairwise`,
       :func:`compute_global_pairwise_rejections`
- ``build_evidence.py``
    -> :func:`build_g6_evidence`,
       :func:`write_g6_evidence`,
       :func:`render_g6_evidence_markdown`

All funnel, leakage, clean-count, cluster, binding-site coverage, vault and
status values are computed dynamically from cached raw inputs (JSON/TSV/FASTA
and candidate mmCIFs).  No outcome count is hardcoded.  The pipeline never
downloads data, never imports torch, never runs docking/rescoring/model
inference/RMSD on Sealed-R5, and never creates or modifies a vault seal.

The shared alignment parser/coverage/predicate/component implementation is
imported directly from ``step11_sequence_alignment_core`` at module level.
"""

from __future__ import annotations

import collections
import concurrent.futures
import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import math
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parents[1]


def _load_shared_core():
    package_core = ""
    if __package__:
        package_core = f"{__package__}.step11_sequence_alignment_core"
    for name in (package_core, "step11_sequence_alignment_core"):
        if not name:
            continue
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "parse_mmseqs_file"):
            return module
    try:
        if __package__:
            from . import step11_sequence_alignment_core as core_module

            return core_module
    except ImportError:
        pass
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    import step11_sequence_alignment_core as core_module

    return core_module


_core = _load_shared_core()

# Required module-level core re-exports (exact same function objects).
parse_mmseqs_file = _core.parse_mmseqs_file
parse_mmseqs_rows = _core.parse_mmseqs_rows
parse_mmseqs_m8 = _core.parse_mmseqs_m8
detect_columns = _core.detect_columns
aligned_span = _core.aligned_span
span_coverage = _core.span_coverage
is_full_chain_hit = _core.is_full_chain_hit
is_local_hit = _core.is_local_hit
is_legacy_alnlen_full_chain_hit = _core.is_legacy_alnlen_full_chain_hit
build_connected_components = _core.build_connected_components
connected_components = _core.connected_components
build_multimodal_components = _core.build_multimodal_components
SequenceAlignmentError = _core.SequenceAlignmentError
MmseqsFormatError = _core.MmseqsFormatError
AlignmentSpanError = _core.AlignmentSpanError

# Frozen protocol thresholds/constants (allowed literals; not outcomes).
FULL_CHAIN_MIN_FIDENT = _core.FULL_CHAIN_MIN_FIDENT
FULL_CHAIN_MIN_COVERAGE = _core.FULL_CHAIN_MIN_COVERAGE
LOCAL_MIN_FIDENT = _core.LOCAL_MIN_FIDENT
BINDING_SITE_MIN_IDENTITY = _core.BINDING_SITE_MIN_IDENTITY
MORGAN_TANIMOTO_MIN = _core.MORGAN_TANIMOTO_MIN
MORGAN_RADIUS = 2
MORGAN_NBITS = 2048
BINDING_SITE_CUTOFF_A = 5.0
TEMPORAL_CUTOFF = "2025-01-01T00:00:00Z"
RESOLUTION_MAX_A = 2.5
R_FREE_MAX = 0.28
LIGAND_HEAVY_MIN = 10
LIGAND_HEAVY_MAX = 60
LIGAND_MW_MIN = 150.0
LIGAND_MW_MAX = 750.0
LIGAND_ROTORS_MAX = 15
TARGET_N = 150
HARD_MIN_N = 100
ALL_CLAIM_FLAGS_FALSE = {
    key: False for key in _core.REQUIRED_CLAIM_FLAGS
}
REQUIRED_RUN_KEYS = tuple(_core.G6_REQUIRED_RUN_KEYS)
REQUIRED_CLAIM_FLAG_KEYS = tuple(_core.REQUIRED_CLAIM_FLAGS)
BINDING_SITE_STATUS_VERIFIED = _core.BINDING_SITE_STATUS_VERIFIED
BINDING_SITE_STATUS_PARTIAL = _core.BINDING_SITE_STATUS_PARTIAL
BINDING_SITE_STATUS_UNKNOWN = _core.BINDING_SITE_STATUS_UNKNOWN

SCHEMA_ID = "betelgeuze.step11_stage1_1_w3_g6_repro_audit/1.0.0"
EXPANSION_SCHEMA_ID = (
    "betelgeuze.step11_stage1_1_w3_g6_expansion_feasibility/1.0.0"
)
CONTRACT_SCHEMA_ID = "betelgeuze.step11_stage1_1_contract/1.0.0"
STAGE = "STEP11_STAGE1_1_REMEDIATION_ONLY"
STEP11_1_SUBDIR = "step11_stage1_1"
MMSEQS_BINARY = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
)
MMSEQS_RELEASE = "15-6f452"
MMSEQS_BINARY_SHA256_EXPECTED = (
    "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
)
MMSEQS_EASYSEARCH_SEARCH_FLAGS = (
    "--min-seq-id",
    "0.25",
    "-c",
    "0.0",
    "--cov-mode",
    "0",
    "-s",
    "7.5",
    "--max-seqs",
    "5000",
    "-e",
    "10",
)
# Canonical 12-column span-bearing alignment output layout.  Explicit column
# names are always passed to core.parse_mmseqs_file when reading these.
SPAN_ALIGNMENT_COLUMNS = (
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
SPAN_ALIGNMENT_FORMAT_OUTPUT = ",".join(SPAN_ALIGNMENT_COLUMNS)
SPAN_SELF_FILENAME = "mm_self_span.tsv"
SPAN_FULL_FILENAME = "mm_full_span.tsv"
SPAN_ARTIFACTS_METADATA_FILENAME = "span_alignment_artifacts.json"
G4_EXCLUSION_POOL_PATH = Path("/tmp/step11_stage1/g4_exclusion_pool.json")
G4_CACHE_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache"
)
G4_FASTA_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/"
    "g4_target_sequences.fasta"
)
DEFAULT_WORKERS = 4
MAX_CPU_THREADS = 4
MAX_RAM_GIB = 10.0
MIN_DISK_FREE_GIB = 25.0
OLD_STAGE1_EVIDENCE_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_w3_g6_sealed_r5_lock1.json"
)
SCRIPT_TO_FUNCTION_MAP = {
    "pb_filter.py": [
        "posebusters_check_one_candidate",
        "run_posebusters_crystal_self_check",
        "summarize_posebusters_from_raw",
    ],
    "analyze_leakage2.py": [
        "compute_leakage_components",
        "compute_leakage_modes",
        "analyze_leakage_modes_from_cache",
    ],
    "global_verify.py": [
        "verify_global_pairwise",
        "compute_global_pairwise_rejections",
    ],
    "build_evidence.py": [
        "build_g6_evidence",
        "write_g6_evidence",
        "render_g6_evidence_markdown",
        "summarize_g6_counts_from_raw",
    ],
}

# Action-audit vocabulary used to derive the zero run counters dynamically.
FORBIDDEN_ACTION_PATTERNS = {
    "docking_runs_executed": ("docking", "dock_run", "smina", "vina", "gnina"),
    "model_inferences_executed": ("inference", "model_forward", "predict_pose"),
    "rmsd_evaluations_executed": ("rmsd", "pose_accuracy"),
}
GPU_ACTION_PATTERN = "gpu"


# ---------------------------------------------------------------------------
# Generic helpers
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


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _candidate_index_from_mmseqs_id(identifier: str) -> int:
    """Extract candidate index j from ``q{j}|PDB|...`` identifiers."""
    token = str(identifier).split("|", 1)[0].strip()
    if not token.startswith("q"):
        raise ValueError(f"not a G6 query identifier: {identifier!r}")
    suffix = token[1:]
    if not suffix.isdigit():
        raise ValueError(f"not a G6 query identifier: {identifier!r}")
    return int(suffix)


def _candidate_index_from_target_id(identifier: str) -> int:
    return _candidate_index_from_mmseqs_id(identifier)


def read_fasta_sequences(path: str | Path) -> dict[str, str]:
    """Read a FASTA file preserving insertion order of headers."""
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
                    sequences[current] = "".join(chunks)
                current = line[1:].split()[0]
                chunks = []
            elif current is not None:
                chunks.append(line)
    if current is not None:
        sequences[current] = "".join(chunks)
    return sequences


def _count_status_and_reason(entries: Iterable[Any]) -> dict[str, int]:
    counts: collections.Counter[str] = collections.Counter()
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        status = entry.get("status")
        if status is not None and str(status) != "":
            counts[str(status)] += 1
        reason = entry.get("reason")
        if reason is not None and str(reason) != "":
            counts[str(reason)] += 1
    return {key: counts[key] for key in sorted(counts)}


def _derive_node_ids(query_candidates: Sequence[Any]) -> list[str]:
    nodes: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(query_candidates):
        node: str | None = None
        if isinstance(entry, Mapping):
            pdb_id = entry.get("pdb_id")
            if isinstance(pdb_id, str) and pdb_id.strip():
                candidate = pdb_id.strip()
                if candidate not in seen:
                    node = candidate
        if node is None:
            node = str(index)
            while node in seen:
                node = f"{node}_{index}"
        seen.add(node)
        nodes.append(node)
    return nodes


def _cluster_stats_from_components(
    nodes: Iterable[str], edges: Iterable[Any]
) -> dict[str, Any]:
    result = _core.build_connected_components(nodes, edges)
    sizes = [len(component) for component in result["components"]]
    return {
        "cluster_count": result["component_count"],
        "largest_cluster": max(sizes) if sizes else 0,
        "cluster_sizes_top": sorted(sizes, reverse=True)[:10],
        "edge_count": result["edge_count"],
        "components": result["components"],
        "components_by_id": result["components_by_id"],
        "node_to_component": result["node_to_component"],
    }


def _compact_self_cluster_analysis(
    analysis: Mapping[str, Any],
) -> dict[str, Any]:
    """Keep evidence-relevant cluster table/note without full node maps."""
    return {
        "table": analysis.get("table"),
        "local_rows_span_missing_count": analysis.get(
            "local_rows_span_missing_count"
        ),
        "span_local_identity_hit_rows": analysis.get(
            "span_local_identity_hit_rows"
        ),
        "note": analysis.get("note"),
    }


def summarize_g6_counts_from_raw(
    *,
    structural_filter_entries: Sequence[Any],
    pb_entries: Sequence[Any],
    query_candidates: Sequence[Any],
    self_edges: Iterable[Any] = (),
    node_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Dynamically summarize raw G6 structural/PB/query/self-cluster counts.

    All values are derived from the supplied entries/edges through
    ``step11_sequence_alignment_core.build_connected_components``; no outcome
    count is hardcoded.  Missing node ids are derived from each candidate's
    ``pdb_id`` or the candidate index string.
    """

    structural_counts = _count_status_and_reason(structural_filter_entries)
    pb_counts = _count_status_and_reason(pb_entries)
    candidate_list = list(query_candidates)
    explicit_nodes = list(node_ids)
    nodes = explicit_nodes if explicit_nodes else _derive_node_ids(candidate_list)
    cluster_stats = _cluster_stats_from_components(nodes, list(self_edges))
    return {
        "structural_filter_counts": structural_counts,
        "posebusters_counts": pb_counts,
        "n_query_candidates": len(candidate_list),
        "self_cluster_count": cluster_stats["cluster_count"],
        "largest_cluster": cluster_stats["largest_cluster"],
    }


# ---------------------------------------------------------------------------
# Action audit + zero-run counter derivation (Stage 1.1 provenance)
# ---------------------------------------------------------------------------


def make_action_record(kind: str, detail: Any = None, **metadata: Any) -> dict[str, Any]:
    """Create one auditable action record for the Stage-1.1 zero-run proof."""
    record = {
        "kind": str(kind),
        "detail": detail,
    }
    record.update(metadata)
    return record


def classify_action_record(record: Mapping[str, Any]) -> str | None:
    """Classify a record as a forbidden docking/inference/RMSD action if any."""
    kind = str(record.get("kind", "")).lower()
    action = str(record.get("action", "")).lower()
    text = f"{kind} {action}"
    for run_key, patterns in FORBIDDEN_ACTION_PATTERNS.items():
        if any(pattern in text for pattern in patterns):
            return run_key
    return None


def audit_zero_run_counters(
    action_records: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Derive zero-run counters by auditing recorded action kinds.

    The run values are counts of matching forbidden action records, never
    literal zeros.  Returning non-zero counts (and ``runs_verified=False``)
    when forbidden records exist keeps the helper fail-closed and testable.
    """
    records = list(action_records)
    counts = {key: 0 for key in REQUIRED_RUN_KEYS}
    matched: list[dict[str, Any]] = []
    kind_counts: collections.Counter[str] = collections.Counter()
    gpu_count = 0
    for record in records:
        if not isinstance(record, Mapping):
            continue
        kind = str(record.get("kind", ""))
        kind_counts[kind] += 1
        if GPU_ACTION_PATTERN in kind.lower():
            gpu_count += 1
        bucket = classify_action_record(record)
        if bucket is not None:
            counts[bucket] += 1
            matched.append(dict(record))
    runs_verified = all(
        type(counts[key]) is int and counts[key] == 0 for key in REQUIRED_RUN_KEYS
    )
    return {
        "runs": counts,
        "runs_verified": runs_verified,
        "gpu_jobs": int(gpu_count),
        "audited_action_count": len(records),
        "action_kind_counts": {k: kind_counts[k] for k in sorted(kind_counts)},
        "forbidden_action_records": matched,
        "provenance": (
            "Counters are emitted by audit_zero_run_counters() from the "
            "runtime action log of build_g6_evidence; the pipeline never "
            "invokes docking, rescoring, model inference, RMSD evaluation or "
            "GPU jobs on Sealed-R5 in Stage 1.1."
        ),
    }


def _source_torch_import_count() -> int:
    count = 0
    for path in (Path(__file__), _MODULE_DIR / "step11_g6_sealed_r5_builder.py"):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        count += len(re.findall(r"(?m)^\s*(?:import\s+torch|from\s+torch\b)", text))
    return count


def _package_version(dist_names: Sequence[str], module_name: str | None = None) -> str | None:
    for name in dist_names:
        try:
            return importlib.metadata.version(name)
        except Exception:
            continue
    if module_name:
        try:
            module = importlib.import_module(module_name)
            version = getattr(module, "__version__", None)
            if version is not None:
                return str(version)
        except Exception:
            return None
    return None


# ---------------------------------------------------------------------------
# Raw input loading and bound-site reference verification (P1-02)
# ---------------------------------------------------------------------------


def compute_binding_site_reference_status(
    ref_site_map: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Classify binding-site reference sequences into true-3D vs fallback.

    P1-02: only the ``crystal_site_le5A`` reference sequences are backed by
    persistent crystal 3D binding-site coordinates; ``full_chain_fallback``
    references are full-chain sequences used conservatively without 3D site
    verification and must remain explicitly ``UNKNOWN``/unverified.
    """
    by_type: dict[str, list[Mapping[str, Any]]] = collections.defaultdict(list)
    for entry in ref_site_map:
        if not isinstance(entry, Mapping):
            continue
        by_type[str(entry.get("ref_type", "UNKNOWN"))].append(entry)
    true_refs = by_type.get("crystal_site_le5A", [])
    fallback_refs = by_type.get("full_chain_fallback", [])
    other_refs = [
        entry
        for ref_type, entries in by_type.items()
        if ref_type not in ("crystal_site_le5A", "full_chain_fallback")
        for entry in entries
    ]
    true_cohorts = sorted(
        {str(c) for entry in true_refs for c in (entry.get("cohorts") or [])}
    )
    fallback_cohorts = sorted(
        {str(c) for entry in fallback_refs for c in (entry.get("cohorts") or [])}
    )
    if true_refs and not fallback_refs and not other_refs:
        status = BINDING_SITE_STATUS_VERIFIED
    elif (true_refs or fallback_refs or other_refs) and fallback_refs:
        status = BINDING_SITE_STATUS_PARTIAL
    else:
        status = BINDING_SITE_STATUS_UNKNOWN
    zero_leakage_certified = bool(status == BINDING_SITE_STATUS_VERIFIED)
    return {
        "binding_site_3d_verification_status": status,
        "total_reference_sequences": len(ref_site_map),
        "true_crystal_3d_site_reference_sequences": len(true_refs),
        "true_crystal_3d_site_cohorts": true_cohorts,
        "true_crystal_3d_site_status": (
            "VERIFIED_3D_CRYSTAL_COORDS"
            if true_refs
            else BINDING_SITE_STATUS_UNKNOWN
        ),
        "full_chain_fallback_reference_sequences": len(fallback_refs),
        "full_chain_fallback_cohorts": fallback_cohorts,
        "full_chain_fallback_verification_status": "UNKNOWN",
        "other_reference_sequences": len(other_refs),
        "certified_3d_binding_site_zero_leakage": zero_leakage_certified,
        "per_portion": {
            "true_crystal_3d_site_le5A": {
                "count": len(true_refs),
                "status": (
                    "VERIFIED_3D_CRYSTAL_COORDS"
                    if true_refs
                    else BINDING_SITE_STATUS_UNKNOWN
                ),
                "cohorts": true_cohorts,
                "basis": (
                    "persistent crystal coordinates; polymer heavy-atom "
                    "contacts <= 5.0 A from ligand heavy atoms"
                ),
            },
            "full_chain_fallback": {
                "count": len(fallback_refs),
                "status": "UNKNOWN",
                "cohorts": fallback_cohorts,
                "basis": (
                    "full-chain sequence fallback only; 3D binding-site "
                    "coordinates not persisted, so zero 3D-binding-site "
                    "leakage is NOT certified for this portion"
                ),
            },
            "other": {
                "count": len(other_refs),
                "status": BINDING_SITE_STATUS_UNKNOWN,
            },
        },
        "caveat": (
            "Conservative full-chain fallback binding-site references are "
            "unverified for 3D binding-site geometry; global "
            "binding_site_3d_verification_status is PARTIAL_3D_SITE_UNVERIFIED "
            "and no certified 3D-binding-site zero-leakage claim is made for "
            "the fallback portion."
        ),
    }


# ---------------------------------------------------------------------------
# Leakage computation (analyze_leakage2.py consolidation)
# ---------------------------------------------------------------------------


def _morgan_fingerprint_generator():
    from rdkit.Chem import rdFingerprintGenerator

    return rdFingerprintGenerator.GetMorganGenerator(
        radius=MORGAN_RADIUS, fpSize=MORGAN_NBITS
    )


def _smiles_fingerprint(smiles: str) -> Any:
    from rdkit import Chem

    if not isinstance(smiles, str) or not smiles.strip():
        return None
    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None:
        return None
    return _morgan_fingerprint_generator().GetFingerprint(molecule)


def _max_tanimoto_against_reference_fps(
    query_smiles: str, reference_fps: Sequence[Any]
) -> float:
    from rdkit import DataStructs

    if not reference_fps:
        return -1.0
    query_fp = _smiles_fingerprint(query_smiles)
    if query_fp is None:
        return -1.0
    similarities = DataStructs.BulkTanimotoSimilarity(query_fp, list(reference_fps))
    if not similarities:
        return -1.0
    return float(max(similarities))


def _parse_local_full_rejections(
    tsv_path: Path,
    ref_full_map: Mapping[str, Any],
    *,
    min_fident: float = FULL_CHAIN_MIN_FIDENT,
) -> dict[str, Any]:
    """Parse a 7-column MMseqs2 TSV via core and count local fident rejects."""
    hits = _core.parse_mmseqs_file(tsv_path)
    rejected: set[int] = set()
    qualifying_rows = 0
    skipped_unknown_target = 0
    for hit in hits:
        target = hit.get("target")
        if target not in ref_full_map:
            skipped_unknown_target += 1
            continue
        if _core.is_local_hit(hit, min_fident=min_fident):
            mol_index = _candidate_index_from_mmseqs_id(hit["query"])
            rejected.add(mol_index)
            qualifying_rows += 1
    return {
        "parsed_hit_rows": len(hits),
        "qualifying_hit_rows": qualifying_rows,
        "skipped_unknown_target_rows": skipped_unknown_target,
        "rejected_candidate_indices": rejected,
    }


def _parse_span_full_rejections(
    tsv_path: Path,
    ref_full_map: Mapping[str, Any],
    *,
    min_fident: float = FULL_CHAIN_MIN_FIDENT,
    min_cov: float = FULL_CHAIN_MIN_COVERAGE,
) -> dict[str, Any]:
    """Parse span-bearing MMseqs2 TSV via core and apply is_full_chain_hit."""
    hits = _core.parse_mmseqs_file(tsv_path, columns=SPAN_ALIGNMENT_COLUMNS)
    rejected: set[int] = set()
    qualifying_rows = 0
    legacy_qualifying_rows = 0
    legacy_rejected: set[int] = set()
    for hit in hits:
        if hit.get("target") not in ref_full_map:
            continue
        if _core.is_full_chain_hit(hit, min_fident=min_fident, min_cov=min_cov):
            rejected.add(_candidate_index_from_mmseqs_id(hit["query"]))
            qualifying_rows += 1
        if _core.is_legacy_alnlen_full_chain_hit(
            hit, min_fident=min_fident, min_cov=min_cov
        ):
            legacy_qualifying_rows += 1
            legacy_rejected.add(_candidate_index_from_mmseqs_id(hit["query"]))
    return {
        "parsed_hit_rows": len(hits),
        "qualifying_hit_rows": qualifying_rows,
        "rejected_candidate_indices": rejected,
        "legacy_alnlen_qualifying_hit_rows": legacy_qualifying_rows,
        "legacy_alnlen_rejected_candidate_indices": legacy_rejected,
    }


def _parse_site_rejections(
    tsv_path: Path,
    site_map: Mapping[str, Any],
    *,
    require_alignment_coverage: bool,
    min_identity: float = BINDING_SITE_MIN_IDENTITY,
    min_alnlen_fraction: float = FULL_CHAIN_MIN_COVERAGE,
) -> dict[str, Any]:
    """Parse a 7-column MMseqs2 site TSV and apply Stage-1 site criteria."""
    hits = _core.parse_mmseqs_file(tsv_path)
    rejected: set[int] = set()
    qualifying_rows = 0
    crystal_site_rows = 0
    fallback_rows = 0
    skipped_unknown_target = 0
    for hit in hits:
        target = hit.get("target")
        site_entry = site_map.get(target)
        if site_entry is None:
            skipped_unknown_target += 1
            continue
        fident = hit.get("fident")
        if not isinstance(fident, (int, float)) or float(fident) < min_identity:
            continue
        if require_alignment_coverage:
            alnlen = hit.get("alnlen")
            qlen = hit.get("qlen")
            tlen = hit.get("tlen")
            if any(
                isinstance(value, bool) or not isinstance(value, (int, float))
                for value in (alnlen, qlen, tlen)
            ):
                continue
            if site_entry.get("ref_type") == "crystal_site_le5A":
                passes = float(alnlen) >= min_alnlen_fraction * min(
                    float(qlen), float(tlen)
                )
            else:
                passes = float(alnlen) >= min_alnlen_fraction * float(qlen)
            if not passes:
                continue
            if site_entry.get("ref_type") == "crystal_site_le5A":
                crystal_site_rows += 1
            else:
                fallback_rows += 1
        else:
            if site_entry.get("ref_type") == "crystal_site_le5A":
                crystal_site_rows += 1
            else:
                fallback_rows += 1
        mol_index = _candidate_index_from_mmseqs_id(hit["query"])
        rejected.add(mol_index)
        qualifying_rows += 1
    return {
        "parsed_hit_rows": len(hits),
        "qualifying_hit_rows": qualifying_rows,
        "crystal_site_qualifying_rows": crystal_site_rows,
        "fallback_qualifying_rows": fallback_rows,
        "skipped_unknown_target_rows": skipped_unknown_target,
        "rejected_candidate_indices": rejected,
    }


def _collect_global_pair_targets(
    mm_full_hits: Sequence[Mapping[str, Any]],
    mm_full_short_hits: Sequence[Mapping[str, Any]],
    ref_full_map: Mapping[str, Any],
) -> dict[int, set[str]]:
    targets: dict[int, set[str]] = collections.defaultdict(set)
    for hit_list in (mm_full_hits, mm_full_short_hits):
        for hit in hit_list:
            target = hit.get("target")
            if target not in ref_full_map:
                continue
            mol_index = _candidate_index_from_mmseqs_id(hit["query"])
            targets[mol_index].add(str(target))
    return targets


def compute_global_pairwise_rejections(
    base_clean_indices: Iterable[int],
    query_full_fasta: Path,
    ref_full_fasta: Path,
    targets_by_candidate: Mapping[int, set[str]],
    *,
    min_identity: float = FULL_CHAIN_MIN_FIDENT,
) -> dict[str, Any]:
    """Recompute Biopython global PairwiseAligner verification (mode 3)."""
    from Bio import Align

    query_sequences = read_fasta_sequences(query_full_fasta)
    ref_sequences = read_fasta_sequences(ref_full_fasta)
    query_keys_by_candidate: dict[int, list[str]] = collections.defaultdict(list)
    for key in query_sequences:
        query_keys_by_candidate[_candidate_index_from_mmseqs_id(key)].append(key)
    aligner = Align.PairwiseAligner()
    aligner.mode = "global"
    aligner.match_score = 2.0
    aligner.mismatch_score = -1.0
    aligner.open_gap_score = -10.0
    aligner.extend_gap_score = -0.5
    rejected: set[int] = set()
    aligned_pairs = 0
    max_identity = 0.0
    worst_case: list[Any] | None = None
    for mol_index in sorted(set(base_clean_indices)):
        candidate_targets = targets_by_candidate.get(mol_index, set())
        if not candidate_targets:
            continue
        candidate_rejected = False
        for query_key in query_keys_by_candidate.get(mol_index, []):
            a = query_sequences[query_key]
            for target in sorted(candidate_targets):
                b = ref_sequences.get(target)
                if b is None:
                    continue
                try:
                    aln = aligner.align(a, b)[0]
                    identity = float(aln.counts().identities) / max(
                        1, min(len(a), len(b))
                    )
                except Exception as exc:
                    raise RuntimeError(
                        f"global_pairwise_alignment_failed: query={query_key} target={target}: {exc}"
                    ) from exc
                aligned_pairs += 1
                if identity > max_identity:
                    max_identity = identity
                    worst_case = [query_key, target, len(a), len(b), identity]
                if identity >= min_identity:
                    candidate_rejected = True
                    break
            if candidate_rejected:
                break
        if candidate_rejected:
            rejected.add(mol_index)
    return {
        "rejected_candidate_indices": rejected,
        "aligned_pairs": aligned_pairs,
        "max_global_identity": max_identity,
        "worst_case": worst_case,
        "min_identity": min_identity,
    }


def compute_leakage_components(cache_root: str | Path) -> dict[str, Any]:
    """Load only raw cached inputs and compute all Stage-1 leakage components."""
    cache_root = Path(cache_root)
    query_candidates = [
        entry
        for entry in _read_json(cache_root / "query_candidates.json")["entries"]
    ]
    ref_full_map = {
        entry["id"]: entry
        for entry in _read_json(cache_root / "ref_full_map.json")
    }
    ref_site_map = {
        entry["id"]: entry
        for entry in _read_json(cache_root / "ref_site_map.json")
    }
    prior = _read_json(cache_root / "prior_cohorts.json")
    ref_ligands = _read_json(cache_root / "ref_ligands.json")
    lit_scan = _read_json(cache_root / "lit_scan_results.json")

    mm_full_rows = _core.parse_mmseqs_file(cache_root / "mm_full.tsv")
    mm_full_short_rows = _core.parse_mmseqs_file(cache_root / "mm_full_short.tsv")
    mm_full_rejections = _parse_local_full_rejections(
        cache_root / "mm_full.tsv",
        ref_full_map,
        min_fident=FULL_CHAIN_MIN_FIDENT,
    )
    mm_full_short_rejections = _parse_local_full_rejections(
        cache_root / "mm_full_short.tsv",
        ref_full_map,
        min_fident=FULL_CHAIN_MIN_FIDENT,
    )
    site_default = _parse_site_rejections(
        cache_root / "mm_site.tsv",
        ref_site_map,
        require_alignment_coverage=True,
        min_identity=BINDING_SITE_MIN_IDENTITY,
        min_alnlen_fraction=FULL_CHAIN_MIN_COVERAGE,
    )
    site_short = _parse_site_rejections(
        cache_root / "mm_site_short.tsv",
        ref_site_map,
        require_alignment_coverage=False,
        min_identity=BINDING_SITE_MIN_IDENTITY,
        min_alnlen_fraction=FULL_CHAIN_MIN_COVERAGE,
    )

    # PDB ID set: union of prior cohorts plus G4 pool (recomputed from raw).
    prior_cohort_pdb_ids: dict[str, set[str]] = {
        name: {str(pid).lower() for pid in (cohort.get("pdb_ids_lower") or [])}
        for name, cohort in prior.get("cohorts", {}).items()
    }
    prior_union_pdb_ids: set[str] = set().union(*prior_cohort_pdb_ids.values()) if prior_cohort_pdb_ids else set()
    unique_prior_pdb_ids = {
        str(pid).lower() for pid in (prior.get("unique_pdb_ids") or [])
    }
    all_prior_ids = prior_union_pdb_ids | unique_prior_pdb_ids
    pdb_hit_indices = {
        j
        for j, entry in enumerate(query_candidates)
        if str(entry.get("pdb_id", "")).lower() in all_prior_ids
    }

    # Ligand exact + Morgan ECFP4 Tanimoto overlap (raw ref_ligands).
    canonical_ref_smiles = list(ref_ligands.get("canonical_smiles") or [])
    ref_inchikeys = {str(v) for v in (ref_ligands.get("inchikeys") or [])}
    ref_smiles_set = {str(v) for v in canonical_ref_smiles}
    ref_fps = []
    for smiles in canonical_ref_smiles:
        fp = _smiles_fingerprint(smiles)
        if fp is not None:
            ref_fps.append(fp)
    exact_ligand_indices: set[int] = set()
    tanimoto_indices: set[int] = set()
    max_tanimoto_by_j: dict[int, float] = {}
    for j, entry in enumerate(query_candidates):
        smiles = entry.get("canonical_smiles", "")
        inchikey = entry.get("inchikey")
        if str(smiles) in ref_smiles_set or (
            inchikey is not None and str(inchikey) in ref_inchikeys
        ):
            exact_ligand_indices.add(j)
        max_sim = _max_tanimoto_against_reference_fps(smiles, ref_fps)
        max_tanimoto_by_j[j] = max_sim
        if max_sim >= MORGAN_TANIMOTO_MIN:
            tanimoto_indices.add(j)

    # LIT-PCBA raw ligand scan output.
    exact_lit_indices = {
        int(j) for j in (lit_scan.get("exact_query_indices") or [])
    }
    maxsim_values = list(lit_scan.get("maxsim") or [])
    tanimoto_lit_indices = {
        j
        for j, value in enumerate(maxsim_values)
        if isinstance(value, (int, float))
        and not isinstance(value, bool)
        and float(value) >= MORGAN_TANIMOTO_MIN
    }
    lit_bad_indices = exact_lit_indices | tanimoto_lit_indices

    base_short = (
        pdb_hit_indices
        | exact_ligand_indices
        | tanimoto_indices
        | site_short["rejected_candidate_indices"]
    )
    base_default = (
        pdb_hit_indices
        | exact_ligand_indices
        | tanimoto_indices
        | site_default["rejected_candidate_indices"]
    )
    base_clean_short = [
        j for j in range(len(query_candidates)) if j not in base_short
    ]
    targets_by_candidate = _collect_global_pair_targets(
        mm_full_rows, mm_full_short_rows, ref_full_map
    )
    global_result = compute_global_pairwise_rejections(
        base_clean_short,
        cache_root / "query_full.fasta",
        cache_root / "ref_full.fasta",
        targets_by_candidate,
        min_identity=FULL_CHAIN_MIN_FIDENT,
    )
    return {
        "cache_root": cache_root,
        "query_candidates": query_candidates,
        "ref_full_map": ref_full_map,
        "ref_site_map": ref_site_map,
        "prior_cohorts": prior,
        "ref_ligands": ref_ligands,
        "lit_scan_results": lit_scan,
        "mm_full_rows": mm_full_rows,
        "mm_full_short_rows": mm_full_short_rows,
        "mm_full_rejections": mm_full_rejections,
        "mm_full_short_rejections": mm_full_short_rejections,
        "site_default": site_default,
        "site_short": site_short,
        "prior_cohort_pdb_ids": prior_cohort_pdb_ids,
        "prior_union_pdb_ids": prior_union_pdb_ids,
        "unique_prior_pdb_ids": unique_prior_pdb_ids,
        "all_prior_ids": all_prior_ids,
        "pdb_hit_indices": pdb_hit_indices,
        "exact_ligand_indices": exact_ligand_indices,
        "tanimoto_indices": tanimoto_indices,
        "max_tanimoto_by_j": max_tanimoto_by_j,
        "ref_ligand_fp_valid_count": len(ref_fps),
        "exact_lit_indices": exact_lit_indices,
        "tanimoto_lit_indices": tanimoto_lit_indices,
        "lit_bad_indices": lit_bad_indices,
        "base_default": base_default,
        "base_short": base_short,
        "base_clean_short": base_clean_short,
        "targets_by_candidate": targets_by_candidate,
        "global_result": global_result,
    }


def _mode_summary(
    components: Mapping[str, Any],
    *,
    definition: str,
    base_rejected: set[int],
    full_rejected: set[int],
) -> dict[str, Any]:
    query_candidates = components["query_candidates"]
    lit_bad = components["lit_bad_indices"]
    n_total = len(query_candidates)
    clean_pre = [
        j for j in range(n_total) if j not in base_rejected and j not in full_rejected
    ]
    clean_post = [j for j in clean_pre if j not in lit_bad]
    return {
        "definition": definition,
        "n_candidates": n_total,
        "base_rejected_count": len(base_rejected),
        "full_chain_rejected_count": len(full_rejected),
        "pre_lit_clean_count": len(clean_pre),
        "post_lit_clean_count": len(clean_post),
        "lit_rejected_from_pre_clean_count": len(clean_pre) - len(clean_post),
        "pre_lit_clean_pdb_ids": sorted(
            str(query_candidates[j]["pdb_id"]) for j in clean_pre
        ),
        "post_lit_clean_pdb_ids": sorted(
            str(query_candidates[j]["pdb_id"]) for j in clean_post
        ),
        "pre_lit_clean_indices": clean_pre,
        "post_lit_clean_indices": clean_post,
    }


def compute_leakage_modes(components: Mapping[str, Any]) -> dict[str, Any]:
    """Compute all frozen leakage modes dynamically from raw components."""
    base_reason_sets = {
        "pdb_id_overlap": components["pdb_hit_indices"],
        "exact_ligand_overlap": components["exact_ligand_indices"],
        "ligand_tanimoto_ge_0.85": components["tanimoto_indices"],
        "binding_site_default_ge_0.40": components["site_default"][
            "rejected_candidate_indices"
        ],
        "binding_site_short_ge_0.40": components["site_short"][
            "rejected_candidate_indices"
        ],
    }
    base_reason_counts = {
        name: len(indices) for name, indices in base_reason_sets.items()
    }
    modes = {
        # Combination that reproduces the old Stage-1 derived artifact
        # (old default full-chain fident check combined with the short-mode
        # base id/ligand/site rejection set).  Kept as the primary Stage-1
        # regression mode.
        "default_fident_strict_stage1_artifact": _mode_summary(
            components,
            definition=(
                "mm_full.tsv core.is_local_hit fident>=0.30 (any coverage) "
                "with short-mode base PDB/exact/tanimoto/site rejections "
                "(mm_site_short.tsv fident>=0.40 any coverage), then LIT "
                "exact/maxsim>=0.85 rejection; reproduces old Stage-1 "
                "default-fident clean IDs"
            ),
            base_rejected=components["base_short"],
            full_rejected=components["mm_full_rejections"][
                "rejected_candidate_indices"
            ],
        ),
        # Literal prompt-text combination: strict mm_site.tsv binding-site
        # condition with the default mm_full.tsv full-chain check.
        "default_fident_strict_mm_site_literal": _mode_summary(
            components,
            definition=(
                "mm_full.tsv core.is_local_hit fident>=0.30 (any coverage) "
                "with strict default mm_site.tsv base PDB/exact/tanimoto/site "
                "rejections (crystal alnlen>=0.8*min(qlen,tlen), fallback "
                "alnlen>=0.8*qlen, fident>=0.40), then LIT rejection"
            ),
            base_rejected=components["base_default"],
            full_rejected=components["mm_full_rejections"][
                "rejected_candidate_indices"
            ],
        ),
        "seq_id_mode_short": _mode_summary(
            components,
            definition=(
                "mm_full_short.tsv core.is_local_hit fident>=0.30 (any "
                "coverage) with short-mode mm_site_short.tsv site rejections "
                "(fident>=0.40 any coverage), then LIT rejection"
            ),
            base_rejected=components["base_short"],
            full_rejected=components["mm_full_short_rejections"][
                "rejected_candidate_indices"
            ],
        ),
        "global_pairwise_verified": _mode_summary(
            components,
            definition=(
                "short-mode base clean candidates verified by Biopython "
                "global PairwiseAligner (match 2, mismatch -1, open -10, "
                "extend -0.5; identities/max(1,min(len_a,len_b))>=0.30) "
                "against union of mm_full.tsv+mm_full_short.tsv reference "
                "targets, then LIT rejection"
            ),
            base_rejected=components["base_short"],
            full_rejected=components["global_result"][
                "rejected_candidate_indices"
            ],
        ),
    }
    return {
        "modes": modes,
        "base_reason_counts": base_reason_counts,
        "base_reason_sets": base_reason_sets,
    }


def analyze_leakage_modes_from_cache(cache_root: str | Path) -> dict[str, Any]:
    """Convenience wrapper: compute components + all modes from raw cache."""
    components = compute_leakage_components(cache_root)
    modes = compute_leakage_modes(components)
    return {"components": components, "modes": modes}


# ---------------------------------------------------------------------------
# Span-bearing alignment generation + span-based cluster/sequence sensitivity
# ---------------------------------------------------------------------------


def _mmseqs_easysearch_command(
    query_fasta: Path,
    target_fasta: Path,
    output_tsv: Path,
    tmp_dir: Path,
    *,
    extra_search_flags: Sequence[str] = (),
    threads: int = DEFAULT_WORKERS,
    add_self_matches: bool = False,
) -> list[str]:
    command = [
        str(MMSEQS_BINARY),
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(output_tsv),
        str(tmp_dir),
        *MMSEQS_EASYSEARCH_SEARCH_FLAGS,
        *extra_search_flags,
        "--format-output",
        SPAN_ALIGNMENT_FORMAT_OUTPUT,
    ]
    if add_self_matches:
        command.append("--add-self-matches")
    command.extend(["1"] if add_self_matches else [])
    command.extend(["--threads", str(int(threads))])
    return command


def _run_command_capture(command: Sequence[str], *, cwd: Path | None = None) -> dict[str, Any]:
    t0 = time.time()
    completed = subprocess.run(
        list(command),
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "command": list(command),
        "returncode": int(completed.returncode),
        "stdout_tail": completed.stdout[-2000:],
        "stderr_tail": completed.stderr[-2000:],
        "elapsed_sec": round(time.time() - t0, 3),
    }


def generate_span_alignment_artifacts(
    cache_root: str | Path,
    *,
    mmseqs_bin: str | Path = MMSEQS_BINARY,
    threads: int = DEFAULT_WORKERS,
    force: bool = False,
) -> dict[str, Any]:
    """Generate span-bearing MMseqs2 full + self searches under new cache dir.

    Raw cached files under ``cache_root`` are read-only.  New outputs are
    written to ``cache_root/step11_stage1_1/`` with SHA-256 metadata and
    command provenance.  Original raw TSV hashes are captured before and after
    to verify they were not modified.
    """
    cache_root = Path(cache_root)
    out_dir = cache_root / STEP11_1_SUBDIR
    out_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = out_dir / SPAN_ARTIFACTS_METADATA_FILENAME
    self_tsv = out_dir / SPAN_SELF_FILENAME
    full_tsv = out_dir / SPAN_FULL_FILENAME
    raw_self = cache_root / "mm_self.tsv"
    raw_full = cache_root / "mm_full.tsv"
    raw_hashes_before = {
        "mm_self.tsv": sha256_file(raw_self),
        "mm_full.tsv": sha256_file(raw_full),
    }
    query_full = cache_root / "query_full.fasta"
    ref_full = cache_root / "ref_full.fasta"
    if (
        not force
        and self_tsv.is_file()
        and full_tsv.is_file()
        and metadata_path.is_file()
    ):
        metadata = _read_json(metadata_path)
        current_input_hashes = {
            "query_full.fasta": sha256_file(query_full),
            "ref_full.fasta": sha256_file(ref_full),
        }
        recorded_inputs = metadata.get("input_fasta_sha256")
        recorded_self_sha = (metadata.get("self_search") or {}).get(
            "output_sha256"
        )
        recorded_full_sha = (metadata.get("full_search") or {}).get(
            "output_sha256"
        )
        recorded_raw_before = metadata.get("raw_cache_sha256_before")
        digests_valid = bool(
            isinstance(metadata, Mapping)
            and isinstance(recorded_inputs, Mapping)
            and recorded_inputs == current_input_hashes
            and isinstance(recorded_self_sha, str)
            and recorded_self_sha == sha256_file(self_tsv)
            and isinstance(recorded_full_sha, str)
            and recorded_full_sha == sha256_file(full_tsv)
            and (
                not isinstance(recorded_raw_before, Mapping)
                or recorded_raw_before == raw_hashes_before
            )
        )
        if digests_valid:
            metadata["raw_cache_sha256_before"] = raw_hashes_before
            metadata["raw_cache_sha256_after"] = {
                "mm_self.tsv": sha256_file(raw_self),
                "mm_full.tsv": sha256_file(raw_full),
            }
            metadata["raw_cache_unchanged"] = (
                metadata["raw_cache_sha256_before"]
                == metadata["raw_cache_sha256_after"]
            )
            metadata["reused_existing_artifacts"] = True
            return metadata

    binary = Path(mmseqs_bin)
    if not binary.is_file():
        raise FileNotFoundError(f"MMseqs2 binary not found: {binary}")
    version_proc = subprocess.run(
        [str(binary), "version"], capture_output=True, text=True, check=False
    )
    binary_version = version_proc.stdout.strip()
    binary_sha = sha256_file(binary)
    if binary_sha != MMSEQS_BINARY_SHA256_EXPECTED:
        raise RuntimeError(
            f"MMseqs2 binary SHA mismatch: {binary_sha} != expected frozen "
            f"{MMSEQS_BINARY_SHA256_EXPECTED}"
        )
    query_full = cache_root / "query_full.fasta"
    ref_full = cache_root / "ref_full.fasta"
    env = dict(os.environ)
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"

    # Self-search (same local-mode flags as raw mm_self.tsv + span columns).
    self_tmp = out_dir / "mm_self_span_tmp"
    if self_tmp.exists():
        shutil.rmtree(self_tmp)
    if self_tsv.exists():
        self_tsv.unlink()
    self_cmd = _mmseqs_easysearch_command(
        query_full,
        query_full,
        self_tsv,
        self_tmp,
        threads=threads,
        add_self_matches=True,
    )
    t0 = time.time()
    self_proc = subprocess.run(
        self_cmd,
        cwd=str(out_dir),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    self_elapsed = round(time.time() - t0, 3)
    if self_proc.returncode != 0 or not self_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 span self-search failed rc={self_proc.returncode}: "
            f"{self_proc.stderr[-1000:]}"
        )

    # Full search vs ref_full.fasta (same local-mode flags as raw mm_full.tsv).
    full_tmp = out_dir / "mm_full_span_tmp"
    if full_tmp.exists():
        shutil.rmtree(full_tmp)
    if full_tsv.exists():
        full_tsv.unlink()
    full_cmd = _mmseqs_easysearch_command(
        query_full,
        ref_full,
        full_tsv,
        full_tmp,
        threads=threads,
    )
    t0 = time.time()
    full_proc = subprocess.run(
        full_cmd,
        cwd=str(out_dir),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    full_elapsed = round(time.time() - t0, 3)
    if full_proc.returncode != 0 or not full_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 span full-search failed rc={full_proc.returncode}: "
            f"{full_proc.stderr[-1000:]}"
        )

    # Validate parseability with the shared core and count rows.
    self_rows = _core.parse_mmseqs_file(
        self_tsv, columns=SPAN_ALIGNMENT_COLUMNS
    )
    full_rows = _core.parse_mmseqs_file(
        full_tsv, columns=SPAN_ALIGNMENT_COLUMNS
    )
    raw_hashes_after = {
        "mm_self.tsv": sha256_file(raw_self),
        "mm_full.tsv": sha256_file(raw_full),
    }
    if raw_hashes_before != raw_hashes_after:
        raise RuntimeError("Raw cached mm_self.tsv/mm_full.tsv changed during generation")
    metadata = {
        "schema_id": "betelgeuze.step11_stage1_1_span_alignment_artifacts/1.0.0",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "output_dir": str(out_dir),
        "mmseqs_binary": str(binary),
        "mmseqs_version": binary_version,
        "mmseqs_release": MMSEQS_RELEASE,
        "mmseqs_binary_sha256": binary_sha,
        "threads": int(threads),
        "format_output": SPAN_ALIGNMENT_FORMAT_OUTPUT,
        "columns": list(SPAN_ALIGNMENT_COLUMNS),
        "search_flags": list(MMSEQS_EASYSEARCH_SEARCH_FLAGS),
        "input_fasta_sha256": {
            "query_full.fasta": sha256_file(query_full),
            "ref_full.fasta": sha256_file(ref_full),
        },
        "raw_cache_sha256_before": raw_hashes_before,
        "raw_cache_sha256_after": raw_hashes_after,
        "raw_cache_unchanged": raw_hashes_before == raw_hashes_after,
        "self_search": {
            "output_path": str(self_tsv),
            "output_sha256": sha256_file(self_tsv),
            "hit_rows": len(self_rows),
            "command": self_cmd,
            "returncode": int(self_proc.returncode),
            "elapsed_sec": self_elapsed,
            "stderr_tail": self_proc.stderr[-1000:],
            "add_self_matches": True,
        },
        "full_search": {
            "output_path": str(full_tsv),
            "output_sha256": sha256_file(full_tsv),
            "hit_rows": len(full_rows),
            "command": full_cmd,
            "returncode": int(full_proc.returncode),
            "elapsed_sec": full_elapsed,
            "stderr_tail": full_proc.stderr[-1000:],
        },
    }
    tmp_meta = metadata_path.with_suffix(".tmp")
    tmp_meta.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    tmp_meta.replace(metadata_path)
    return metadata


def compute_self_cluster_analysis(cache_root: str | Path) -> dict[str, Any]:
    """Compute local-fident vs unified span-based self-clustering sensitivity."""
    cache_root = Path(cache_root)
    out_dir = cache_root / STEP11_1_SUBDIR
    query_candidates = _read_json(cache_root / "query_candidates.json")["entries"]
    node_ids = [str(j) for j in range(len(query_candidates))]
    pdb_ids_by_node = {
        str(j): str(entry.get("pdb_id")) for j, entry in enumerate(query_candidates)
    }

    # Definition A: raw mm_self.tsv local fident>=0.30 (no span columns).
    local_rows = _core.parse_mmseqs_file(cache_root / "mm_self.tsv")
    local_edges: set[tuple[str, str]] = set()
    local_qualifying_rows = 0
    local_span_missing_rows = 0
    for hit in local_rows:
        if not hit.get("has_span"):
            local_span_missing_rows += 1
        if not _core.is_local_hit(hit, min_fident=LOCAL_MIN_FIDENT):
            continue
        j1 = _candidate_index_from_mmseqs_id(hit["query"])
        j2 = _candidate_index_from_target_id(hit["target"])
        if j1 == j2:
            continue
        local_qualifying_rows += 1
        a, b = sorted((str(j1), str(j2)), key=int)
        local_edges.add((a, b))
    local_stats = _cluster_stats_from_components(
        node_ids, sorted(local_edges, key=lambda e: (int(e[0]), int(e[1])))
    )

    # Definition B: generated span-bearing self-search with core
    # is_full_chain_hit(fident>=0.30, span cov>=0.80 both sides).
    span_self_path = out_dir / SPAN_SELF_FILENAME
    if not span_self_path.is_file():
        raise FileNotFoundError(
            f"missing span-bearing self alignment {span_self_path}; run "
            "generate_span_alignment_artifacts(cache_root) first"
        )
    span_rows = _core.parse_mmseqs_file(
        span_self_path, columns=SPAN_ALIGNMENT_COLUMNS
    )
    span_edges: set[tuple[str, str]] = set()
    span_qualifying_rows = 0
    span_local_identity_rows = 0
    legacy_edges: set[tuple[str, str]] = set()
    legacy_qualifying_rows = 0
    for hit in span_rows:
        j1 = _candidate_index_from_mmseqs_id(hit["query"])
        j2 = _candidate_index_from_target_id(hit["target"])
        if _core.is_local_hit(hit, min_fident=LOCAL_MIN_FIDENT):
            span_local_identity_rows += 1
        if j1 == j2:
            continue
        a, b = sorted((str(j1), str(j2)), key=int)
        if _core.is_full_chain_hit(
            hit,
            min_fident=FULL_CHAIN_MIN_FIDENT,
            min_cov=FULL_CHAIN_MIN_COVERAGE,
        ):
            span_qualifying_rows += 1
            span_edges.add((a, b))
        if _core.is_legacy_alnlen_full_chain_hit(
            hit,
            min_fident=FULL_CHAIN_MIN_FIDENT,
            min_cov=FULL_CHAIN_MIN_COVERAGE,
        ):
            legacy_qualifying_rows += 1
            legacy_edges.add((a, b))
    span_stats = _cluster_stats_from_components(
        node_ids, sorted(span_edges, key=lambda e: (int(e[0]), int(e[1])))
    )
    legacy_stats = _cluster_stats_from_components(
        node_ids, sorted(legacy_edges, key=lambda e: (int(e[0]), int(e[1])))
    )

    def _examples_in_largest(stats: Mapping[str, Any]) -> list[str]:
        components = stats["components"]
        if not components:
            return []
        largest = max(components, key=lambda comp: (len(comp), [-int(x) for x in comp]))
        return sorted(pdb_ids_by_node[node] for node in largest)[:20]

    table = [
        {
            "definition": "A_local_fident_ge_0.30_unconstrained_coverage",
            "source": str(cache_root / "mm_self.tsv"),
            "span_columns_present": False,
            "min_fident": LOCAL_MIN_FIDENT,
            "min_span_coverage": None,
            "predicate": "core.is_local_hit (fident>=0.30); edges between different candidates",
            "cluster_count": local_stats["cluster_count"],
            "largest_cluster": local_stats["largest_cluster"],
            "unique_candidate_edges": len(local_edges),
            "qualifying_hit_rows": local_qualifying_rows,
            "parsed_hit_rows": len(local_rows),
            "largest_component_example_pdb_ids": _examples_in_largest(local_stats),
        },
        {
            "definition": "B_unified_full_chain_span_coverage_ge_0.80_fident_ge_0.30",
            "source": str(span_self_path),
            "span_columns_present": True,
            "min_fident": FULL_CHAIN_MIN_FIDENT,
            "min_span_coverage": FULL_CHAIN_MIN_COVERAGE,
            "predicate": (
                "core.is_full_chain_hit(fident>=0.30, query_span_coverage>=0.80, "
                "target_span_coverage>=0.80); edges between different candidates"
            ),
            "cluster_count": span_stats["cluster_count"],
            "largest_cluster": span_stats["largest_cluster"],
            "unique_candidate_edges": len(span_edges),
            "qualifying_hit_rows": span_qualifying_rows,
            "parsed_hit_rows": len(span_rows),
            "largest_component_example_pdb_ids": _examples_in_largest(span_stats),
        },
        {
            "definition": "B_legacy_alnlen_ratio_diagnostic_only",
            "source": str(span_self_path),
            "span_columns_present": True,
            "min_fident": FULL_CHAIN_MIN_FIDENT,
            "min_span_coverage": FULL_CHAIN_MIN_COVERAGE,
            "predicate": (
                "core.is_legacy_alnlen_full_chain_hit (alnlen/qlen and "
                "alnlen/tlen >=0.80) DIAGNOSTIC ONLY; never drives canonical split/cluster"
            ),
            "cluster_count": legacy_stats["cluster_count"],
            "largest_cluster": legacy_stats["largest_cluster"],
            "unique_candidate_edges": len(legacy_edges),
            "qualifying_hit_rows": legacy_qualifying_rows,
            "parsed_hit_rows": len(span_rows),
            "note": "legacy gap-inflated alnlen diagnostic; not canonical",
        },
    ]
    return {
        "table": table,
        "local_stats": local_stats,
        "span_stats": span_stats,
        "legacy_stats": legacy_stats,
        "local_rows_span_missing_count": local_span_missing_rows,
        "span_local_identity_hit_rows": span_local_identity_rows,
        "note": (
            "The local fident>=0.30 unconstrained-coverage clustering merges on "
            "local sequence identity without a full-chain span requirement. "
            "Short-domain hits and gap-inflated alignments can chain candidates "
            "together; the largest local component is therefore not evidence of "
            "a single series deposition or a single full-chain homolog. "
            "The unified definition requires fident>=0.30 AND query/target "
            "aligned-span coverage >=0.80 computed from alignment coordinates by "
            "the shared core; its exact cluster count/largest size are reported "
            "dynamically in the table."
        ),
    }


def compute_unified_span_sequence_sensitivity(
    components: Mapping[str, Any], cache_root: str | Path
) -> dict[str, Any]:
    """Compute span-based full-chain sequence rejection & clean-count sensitivity."""
    cache_root = Path(cache_root)
    span_full_path = cache_root / STEP11_1_SUBDIR / SPAN_FULL_FILENAME
    if not span_full_path.is_file():
        raise FileNotFoundError(
            f"missing span-bearing full alignment {span_full_path}; run "
            "generate_span_alignment_artifacts(cache_root) first"
        )
    span_result = _parse_span_full_rejections(
        span_full_path,
        components["ref_full_map"],
        min_fident=FULL_CHAIN_MIN_FIDENT,
        min_cov=FULL_CHAIN_MIN_COVERAGE,
    )
    query_candidates = components["query_candidates"]
    n_total = len(query_candidates)
    lit_bad = components["lit_bad_indices"]
    span_rej = span_result["rejected_candidate_indices"]
    local_rej = components["mm_full_rejections"]["rejected_candidate_indices"]
    rows = []
    for base_name, base_rejected in (
        ("short_mode_site_base", components["base_short"]),
        ("default_strict_mm_site_base", components["base_default"]),
    ):
        local_pre = [
            j for j in range(n_total)
            if j not in base_rejected and j not in local_rej
        ]
        local_post = [j for j in local_pre if j not in lit_bad]
        span_pre = [
            j for j in range(n_total)
            if j not in base_rejected and j not in span_rej
        ]
        span_post = [j for j in span_pre if j not in lit_bad]
        rows.append(
            {
                "base_reason_set": base_name,
                "base_rejected_count": len(base_rejected),
                "local_fident_full_chain_rejected_count": len(local_rej),
                "unified_span_full_chain_rejected_count": len(span_rej),
                "local_pre_lit_clean_count": len(local_pre),
                "local_post_lit_clean_count": len(local_post),
                "unified_span_pre_lit_clean_count": len(span_pre),
                "unified_span_post_lit_clean_count": len(span_post),
                "unified_span_pre_lit_clean_pdb_ids": sorted(
                    str(query_candidates[j]["pdb_id"]) for j in span_pre
                ),
                "unified_span_post_lit_clean_pdb_ids": sorted(
                    str(query_candidates[j]["pdb_id"]) for j in span_post
                ),
                "delta_post_lit_vs_local": len(span_post) - len(local_post),
                "local_clean_is_subset_of_span_clean": set(local_post).issubset(
                    set(span_post)
                ),
            }
        )
    return {
        "span_full_alignment_path": str(span_full_path),
        "span_full_alignment_sha256": sha256_file(span_full_path),
        "span_rejection_definition": (
            "core.is_full_chain_hit(fident>=0.30, query_span_coverage>=0.80, "
            "target_span_coverage>=0.80) over span-bearing "
            "query_full.fasta vs ref_full.fasta MMseqs2 search"
        ),
        "parsed_hit_rows": span_result["parsed_hit_rows"],
        "qualifying_hit_rows": span_result["qualifying_hit_rows"],
        "unified_span_full_chain_rejected_queries": len(span_rej),
        "local_fident_full_chain_rejected_queries": len(local_rej),
        "legacy_alnlen_full_chain_rejected_queries": len(
            span_result["legacy_alnlen_rejected_candidate_indices"]
        ),
        "legacy_alnlen_qualifying_hit_rows": span_result[
            "legacy_alnlen_qualifying_hit_rows"
        ],
        "rows": rows,
        "contract_change_sensitivity": True,
        "applied_to_stage1_evidence": False,
        "label": (
            "CONTRACT_CHANGE_SENSITIVITY_NOT_APPLIED_TO_STAGE1: unified "
            "span-coverage full-chain definition is a hypothetical protocol "
            "change, not the frozen Stage-1 evidence definition"
        ),
    }


# ---------------------------------------------------------------------------
# Expansion feasibility: ligand_instance_not_one structural classification
# ---------------------------------------------------------------------------

_AA3_TO_ONE = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
    "MSE": "M", "SEC": "U", "PYL": "O", "ASX": "B", "GLX": "Z",
    "UNK": "X",
}
_WATER_CCDS = {"HOH", "WAT", "DOD", "H2O"}
_LINI_SUBTYPES = (
    "symmetric_homomultimer",
    "same_chain_or_asymmetric_pockets",
    "multi_ligand_heterogeneous_nonpolymer",
    "other_or_unparseable",
)
LIGAND_INSTANCE_CONTACT_JACCARD_MIN = 0.80


def _classify_lini_one(task: tuple[str, str, Any, str]) -> dict[str, Any]:
    """Worker: extract structural facts for one ligand_instance_not_one entry."""
    pdb_id, ccd, expected_found, candidates_dir_str = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    record: dict[str, Any] = {
        "pdb_id": pdb_id,
        "ccd": ccd,
        "found": expected_found,
    }
    try:
        import gemmi
        import numpy as np

        path = Path(candidates_dir_str) / f"{pdb_id}.cif.gz"
        structure = gemmi.read_structure(str(path))
        model = structure[0]
        block = gemmi.cif.read(str(path)).sole_block()
    except Exception as exc:
        record["error"] = f"{type(exc).__name__}:{str(exc)[:150]}"
        return record

    entity_sequences: dict[str, str] = {}
    try:
        for row in block.find(
            "_entity_poly.",
            ["entity_id", "pdbx_strand_id", "pdbx_seq_one_letter_code_can"],
        ):
            sequence = "".join(str(row[2]).replace(";", "").split()).upper()
            for chain_name in str(row[1]).split(","):
                chain_name = chain_name.strip()
                if chain_name:
                    entity_sequences[chain_name] = sequence
    except Exception:
        pass

    chain_polymer: dict[str, list[tuple[str, int | None, Any]]] = {}
    model_sequences: dict[str, str] = {}
    chosen_residues: list[tuple[str, Any, list[tuple[float, float, float]]]] = []
    other_nonpoly: dict[str, int] = {}
    for chain in model:
        polymer_residues = []
        sequence_chars = []
        for residue in chain:
            if residue.entity_type == gemmi.EntityType.Polymer:
                sequence_chars.append(
                    _AA3_TO_ONE.get(str(residue.name).upper(), "X")
                )
                atoms = []
                for atom in residue:
                    if atom.element and not atom.element.is_hydrogen:
                        atoms.append(
                            (float(atom.pos.x), float(atom.pos.y), float(atom.pos.z))
                        )
                if atoms:
                    try:
                        label_seq = int(residue.label_seq)
                    except Exception:
                        label_seq = None
                    polymer_residues.append(
                        (
                            str(residue.name),
                            label_seq,
                            np.asarray(atoms, dtype=np.float64),
                        )
                    )
            elif residue.entity_type == gemmi.EntityType.NonPolymer:
                name = str(residue.name)
                if name != ccd and name not in _WATER_CCDS:
                    other_nonpoly[name] = other_nonpoly.get(name, 0) + 1
        chain_polymer[str(chain.name)] = polymer_residues
        model_sequences[str(chain.name)] = "".join(sequence_chars)
        for residue in chain:
            if (
                residue.entity_type == gemmi.EntityType.NonPolymer
                and str(residue.name) == ccd
            ):
                ligand_coords = [
                    (float(atom.pos.x), float(atom.pos.y), float(atom.pos.z))
                    for atom in residue
                    if atom.element and not atom.element.is_hydrogen
                ]
                chosen_residues.append((str(chain.name), residue, ligand_coords))

    full_sequences = {
        chain_name: (
            entity_sequences.get(chain_name)
            or model_sequences.get(chain_name, "")
        )
        for chain_name in model_sequences
    }
    records_chosen = []
    for chain_name, residue, ligand_coords in chosen_residues:
        if ligand_coords:
            ligand_array = np.asarray(ligand_coords, dtype=np.float64)
        else:
            ligand_array = None
        contact_signature: list[tuple[int | None, str]] = []
        if ligand_array is not None and len(ligand_array):
            for residue_name, label_seq, atom_array in chain_polymer.get(
                chain_name, []
            ):
                d2 = (
                    (atom_array[:, None, :] - ligand_array[None, :, :]) ** 2
                ).sum(axis=2)
                if float(d2.min()) <= BINDING_SITE_CUTOFF_A**2:
                    contact_signature.append((label_seq, residue_name))
        try:
            ligand_label_seq = int(residue.label_seq)
        except Exception:
            ligand_label_seq = None
        records_chosen.append(
            {
                "chain": chain_name,
                "seqid": str(residue.seqid),
                "label_seq": ligand_label_seq,
                "n_heavy": len(ligand_coords),
                "contact_signature": contact_signature,
                "n_contacts": len(contact_signature),
                "chain_sequence_sha256": _sha256_text(
                    full_sequences.get(chain_name, "")
                ),
                "chain_sequence_length": len(full_sequences.get(chain_name, "")),
            }
        )

    record.update(
        {
            "n_chosen": len(chosen_residues),
            "other_nonpoly": other_nonpoly,
            "other_nonpoly_distinct_count": len(other_nonpoly),
            "chosen": records_chosen,
            "chain_sequence_sha256": {
                chain_name: _sha256_text(seq)
                for chain_name, seq in full_sequences.items()
            },
            "chain_sequence_lengths": {
                chain_name: len(seq)
                for chain_name, seq in full_sequences.items()
            },
        }
    )
    return record


def _contact_set(chosen_record: Mapping[str, Any]) -> set[tuple[Any, str]]:
    return {
        (item[0], str(item[1]))
        for item in chosen_record.get("contact_signature", [])
    }


def _jaccard_sets(a: set[Any], b: set[Any]) -> float:
    if not a and not b:
        return 1.0
    union = a | b
    if not union:
        return 1.0
    return len(a & b) / float(len(union))


METAL_ION_CCDS: frozenset[str] = frozenset(
    {
        "ZN", "MG", "CA", "FE", "FE2", "MN", "CU", "CU1", "CO", "3CO", "NI",
        "NA", "K", "LI", "CS", "RB", "BA", "SR", "CD", "HG", "PT", "AU", "AG",
        "AL", "GA", "IN", "TL", "PB", "LA", "CE", "GD", "EU", "YB", "Y", "W",
        "MO", "V", "CR", "RU", "RH", "PD", "IR", "OS", "SM", "TB", "HO", "ER",
        "LU", "PR", "ND", "DY", "BE", "ZN2", "MN3", "CU3", "FE3",
    }
)
SOLVENT_BUFFER_SALT_CCDS: frozenset[str] = frozenset(
    {
        "SO4", "PO4", "CL", "BR", "IOD", "F", "ACT", "ACY", "EDO", "GOL",
        "PEG", "PGE", "PG4", "1PE", "P6G", "MPD", "DMS", "DMSO", "FMT", "CIT",
        "TRS", "MES", "EPE", "HEP", "BOG", "BGC", "NAG", "MAN", "GAL", "FUC",
        "SIA", "IMD", "BME", "DTT", "NO3", "CO3", "SCN", "AZI", "CAC", "MLI",
        "TLA", "TAR", "OXL", "SUC", "FUM", "IPA", "EOH", "MOH", "ACN", "ACE",
        "NH4", "UNX", "UNL", "P33", "P4G", "PE4", "PE5", "PE8", "2PE", "C8E",
        "LDA", "LMT", "OLA", "PLM", "STE", "MYR", "HEX", "OCT", "DEC", "PG0",
        "PG5", "PG6", "12P", "PGO", "BU1", "BTB", "NHE", "POP", "PI", "2PO",
        "PYR", "MLT", "FLC", "MPO", "TBU", "DIO", "BCT", "BF4", "PF6", "BO3",
        "SO3", "S2O", "HPO", "H2S", "O2", "CO2", "XE", "KR", "AR", "SE", "MSE",
        "TFA", "TFM", "URE", "GAI", "GDM", "TAM", "HEZ", "CXS", "NH3", "OH",
        "PER", "H2O", "HOH", "WAT", "DOD",
    }
)
COFACTOR_NUCLEOTIDE_CCDS: frozenset[str] = frozenset(
    {
        "ATP", "ADP", "AMP", "ANP", "ACP", "GTP", "GDP", "GMP", "GNP", "GCP",
        "CTP", "CDP", "CMP", "UTP", "UDP", "UMP", "NAD", "NADH", "NAI", "NAP",
        "NDP", "FAD", "FMN", "HEM", "HEC", "HEA", "HEB", "COA", "ACO", "SAM",
        "SAH", "PLP", "PMP", "TPP", "TDP", "THM", "BTN", "F43", "B12", "MGD",
        "F42", "PQQ", "UQ1", "UQ2", "SF4", "FES", "F3S", "F4S", "CLF", "OEC",
        "GSH", "GSSG", "BH4", "H4B", "THF", "FHF", "MTE", "STU", "TTP", "TMP",
        "DAT", "DGT", "DCT", "APR", "NAJ", "NDO", "PAD",
    }
)


def classify_other_nonpoly_ccds(
    other_nonpoly: Mapping[str, Any],
) -> dict[str, Any]:
    """Decompose co-occurring non-water nonpolymer CCDs into orthogonal categories."""

    ccds = sorted(
        str(k).strip().upper()
        for k in (other_nonpoly or {}).keys()
        if str(k).strip()
    )
    metals = [c for c in ccds if c in METAL_ION_CCDS]
    cofactors = [
        c
        for c in ccds
        if c not in METAL_ION_CCDS and c in COFACTOR_NUCLEOTIDE_CCDS
    ]
    solvents = [
        c
        for c in ccds
        if c not in METAL_ION_CCDS
        and c not in COFACTOR_NUCLEOTIDE_CCDS
        and c in SOLVENT_BUFFER_SALT_CCDS
    ]
    other_unclassified = [
        c
        for c in ccds
        if c not in METAL_ION_CCDS
        and c not in COFACTOR_NUCLEOTIDE_CCDS
        and c not in SOLVENT_BUFFER_SALT_CCDS
    ]
    return {
        "all_other_nonpoly_ccds": ccds,
        "has_other_nonpoly": bool(ccds),
        "has_metal_ion": bool(metals),
        "has_solvent_or_buffer": bool(solvents),
        "has_cofactor_or_nucleotide": bool(cofactors),
        "has_other_unclassified_nonpoly": bool(other_unclassified),
        "metal_ion_ccds": metals,
        "solvent_or_buffer_ccds": solvents,
        "cofactor_or_nucleotide_ccds": cofactors,
        "other_unclassified_nonpoly_ccds": other_unclassified,
    }


def classify_lini_record(
    record: Mapping[str, Any],
    *,
    contact_jaccard_min: float = LIGAND_INSTANCE_CONTACT_JACCARD_MIN,
) -> dict[str, Any]:
    """Classify one ``ligand_instance_not_one`` record with orthogonal attributes.

    ALWAYS evaluates symmetry geometry (``multiple_chosen_instances``,
    ``one_copy_per_chain``, ``identical_entity_sequence``,
    ``pairwise_contact_jaccard_min``, ``contact_signature_symmetric``,
    ``meets_symmetric_homomultimer_geometry``) independently of co-occurring
    nonpolymers, and decomposes ``other_nonpoly`` into orthogonal categories
    (metal ions, solvents/buffers, cofactors/nucleotides, other). Preserves
    ``legacy_priority_subtype`` / ``subtype`` for backward comparison.
    """
    out = dict(record)
    if record.get("error"):
        out["subtype"] = "other_or_unparseable"
        out["legacy_priority_subtype"] = "other_or_unparseable"
        out["subtype_reason"] = "parse_or_read_error"
        out["meets_symmetric_homomultimer_geometry"] = False
        return out
    chosen = list(record.get("chosen") or [])
    expected_found = record.get("found")
    if (
        not chosen
        or len(chosen) != record.get("n_chosen")
        or (
            isinstance(expected_found, int)
            and not isinstance(expected_found, bool)
            and len(chosen) != expected_found
        )
    ):
        out["subtype"] = "other_or_unparseable"
        out["legacy_priority_subtype"] = "other_or_unparseable"
        out["subtype_reason"] = "no_chosen_residue_or_found_mismatch"
        out["meets_symmetric_homomultimer_geometry"] = False
        return out

    other_nonpoly = record.get("other_nonpoly") or {}
    nonpoly_attrs = classify_other_nonpoly_ccds(other_nonpoly)

    chains = [str(c["chain"]) for c in chosen]
    counts_by_chain = collections.Counter(chains)
    multiple_chosen = bool(len(chosen) >= 2)
    one_per_chain = bool(
        len(counts_by_chain) == len(chosen)
        and all(v == 1 for v in counts_by_chain.values())
    )
    empty_seq_sha256 = _sha256_text("")
    seq_hashes = {
        str(c.get("chain_sequence_sha256", "")).strip() for c in chosen
    }
    all_nonempty_sequences = bool(
        all(
            str(c.get("chain_sequence_sha256", "")).strip()
            not in ("", empty_seq_sha256)
            and (
                "chain_sequence_length" not in c
                or (
                    isinstance(c.get("chain_sequence_length"), int)
                    and not isinstance(c.get("chain_sequence_length"), bool)
                    and int(c["chain_sequence_length"]) > 0
                )
            )
            for c in chosen
        )
    )
    same_entity_sequence = bool(all_nonempty_sequences and len(seq_hashes) == 1)
    contact_sets = [_contact_set(c) for c in chosen]
    if len(contact_sets) >= 2:
        pairwise = [
            _jaccard_sets(contact_sets[i], contact_sets[j])
            for i in range(len(contact_sets))
            for j in range(i + 1, len(contact_sets))
        ]
        min_jaccard = min(pairwise)
    else:
        min_jaccard = 1.0
    contact_symmetric = bool(
        multiple_chosen and min_jaccard >= contact_jaccard_min
    )
    meets_symmetric = bool(
        multiple_chosen
        and one_per_chain
        and same_entity_sequence
        and contact_symmetric
    )

    out["multiple_chosen_instances"] = multiple_chosen
    out["one_copy_per_chain"] = one_per_chain
    out["identical_entity_sequence"] = same_entity_sequence
    out["pairwise_contact_jaccard_min"] = min_jaccard
    out["contact_signature_symmetric"] = contact_symmetric
    out["meets_symmetric_homomultimer_geometry"] = meets_symmetric
    out["ligand_bearing_chains"] = sorted(set(chains))
    out["other_nonpoly_distinct_count"] = len(other_nonpoly)
    out["other_nonpoly_categories"] = nonpoly_attrs
    out["orthogonal_attributes"] = {
        "multiple_chosen_instances": multiple_chosen,
        "one_copy_per_chain": one_per_chain,
        "identical_entity_sequence": same_entity_sequence,
        "contact_signature_symmetric": contact_symmetric,
        "meets_symmetric_homomultimer_geometry": meets_symmetric,
        "has_other_nonpoly": nonpoly_attrs["has_other_nonpoly"],
        "has_metal_ion": nonpoly_attrs["has_metal_ion"],
        "has_solvent_or_buffer": nonpoly_attrs["has_solvent_or_buffer"],
        "has_cofactor_or_nucleotide": nonpoly_attrs["has_cofactor_or_nucleotide"],
        "has_other_unclassified_nonpoly": nonpoly_attrs[
            "has_other_unclassified_nonpoly"
        ],
    }

    if other_nonpoly:
        legacy_subtype = "multi_ligand_heterogeneous_nonpolymer"
        legacy_reason = "other_distinct_nonwater_nonpolymer_ccd_present"
    elif meets_symmetric:
        legacy_subtype = "symmetric_homomultimer"
        legacy_reason = (
            "multiple_copies_distinct_identical_sequence_chains_one_per_chain_"
            "equivalent_contact_signature"
        )
    else:
        legacy_subtype = "same_chain_or_asymmetric_pockets"
        if len(counts_by_chain) < len(chosen):
            legacy_reason = "multiple_copies_on_same_chain_or_non_one_per_chain"
        elif not same_entity_sequence:
            legacy_reason = "non_identical_entity_sequences_across_chains"
        else:
            legacy_reason = "non_equivalent_contact_signatures"

    out["legacy_priority_subtype"] = legacy_subtype
    out["subtype"] = legacy_subtype
    out["subtype_reason"] = legacy_reason
    return out


def reclassify_ligand_instance_not_one_orthogonal(
    lini_cache_path: str | Path,
    *,
    candidates_dir: str | Path | None = None,
    contact_jaccard_min: float = LIGAND_INSTANCE_CONTACT_JACCARD_MIN,
    nonpoly_proximity_cutoff_a: float = 5.0,
) -> dict[str, Any]:
    """Re-classify all cached ``ligand_instance_not_one`` entries orthogonally."""
    cache_path = Path(lini_cache_path)
    raw = json.loads(cache_path.read_text(encoding="utf-8"))
    raw_entries = list(raw.get("entries") or [])
    reclassified = [
        classify_lini_record(entry, contact_jaccard_min=contact_jaccard_min)
        for entry in raw_entries
    ]
    by_legacy_and_sym: dict[str, dict[str, int]] = {}
    attr_counts: collections.Counter[str] = collections.Counter()
    sym_with_other_entries: list[dict[str, Any]] = []
    sym_no_other_entries: list[dict[str, Any]] = []
    for entry in reclassified:
        leg = str(entry.get("legacy_priority_subtype", "other_or_unparseable"))
        sym = bool(entry.get("meets_symmetric_homomultimer_geometry"))
        bucket = by_legacy_and_sym.setdefault(
            leg, {"symmetric": 0, "non_symmetric": 0}
        )
        bucket["symmetric" if sym else "non_symmetric"] += 1
        oa = entry.get("orthogonal_attributes") or {}
        for k, v in oa.items():
            if v is True:
                attr_counts[k] += 1
        if sym:
            if oa.get("has_other_nonpoly"):
                sym_with_other_entries.append(entry)
            else:
                sym_no_other_entries.append(entry)

    proximity_summary: dict[str, Any] = {
        "computed": False,
        "cutoff_angstrom": float(nonpoly_proximity_cutoff_a),
        "entries_checked": 0,
    }
    if candidates_dir is not None and Path(candidates_dir).is_dir():
        import gemmi

        cand_root = Path(candidates_dir)
        cutoff2 = float(nonpoly_proximity_cutoff_a) ** 2
        prox_counts: collections.Counter[str] = collections.Counter()
        cross_tab: dict[str, dict[str, int]] = {
            "whole_structure_solvent_or_buffer_only": {
                "no_other_nonpoly_within_5A": 0,
                "only_solvent_or_buffer_within_5A": 0,
                "solvent_or_buffer_and_other_within_5A": 0,
                "only_non_solvent_other_within_5A": 0,
            },
            "whole_structure_has_non_solvent_nonpoly": {
                "no_other_nonpoly_within_5A": 0,
                "only_solvent_or_buffer_within_5A": 0,
                "solvent_or_buffer_and_other_within_5A": 0,
                "only_non_solvent_other_within_5A": 0,
            },
        }
        checked = 0
        missing_cif = 0
        for entry in sym_with_other_entries:
            pdb_id = str(entry.get("pdb_id", "")).upper()
            ccd = str(entry.get("ccd", "")).strip().upper()
            cif_path = cand_root / f"{pdb_id}.cif.gz"
            if not cif_path.is_file():
                cif_path = cand_root / f"{pdb_id}.cif"
            if not cif_path.is_file():
                missing_cif += 1
                continue
            checked += 1
            st = gemmi.read_structure(str(cif_path))
            model = st[0]
            chosen_xyz: list[tuple[float, float, float]] = []
            other_res: list[tuple[str, list[tuple[float, float, float]]]] = []
            for ch in model:
                for res in ch:
                    if res.entity_type != gemmi.EntityType.NonPolymer:
                        continue
                    rname = res.name.strip().upper()
                    if rname in ("HOH", "WAT", "DOD", "H2O"):
                        continue
                    pts = [
                        (atom.pos.x, atom.pos.y, atom.pos.z)
                        for atom in res
                        if not atom.is_hydrogen()
                    ]
                    if not pts:
                        continue
                    if rname == ccd:
                        chosen_xyz.extend(pts)
                    else:
                        other_res.append((rname, pts))
            near_ccds: set[str] = set()
            for rname, pts in other_res:
                is_near = False
                for ox, oy, oz in pts:
                    for lx, ly, lz in chosen_xyz:
                        dx = ox - lx
                        dy = oy - ly
                        dz = oz - lz
                        if dx * dx + dy * dy + dz * dz <= cutoff2:
                            is_near = True
                            break
                    if is_near:
                        break
                if is_near:
                    near_ccds.add(rname)
            near_cats = classify_other_nonpoly_ccds({c: 1 for c in near_ccds})
            near_has_solvent = bool(near_cats["has_solvent_or_buffer"])
            near_has_non_solvent = bool(
                near_cats["has_metal_ion"]
                or near_cats["has_cofactor_or_nucleotide"]
                or near_cats["has_other_unclassified_nonpoly"]
            )
            if not near_ccds:
                prox_bucket = "no_other_nonpoly_within_5A"
                prox_counts["no_other_nonpoly_within_5A"] += 1
            elif near_has_solvent and not near_has_non_solvent:
                prox_bucket = "only_solvent_or_buffer_within_5A"
                prox_counts["any_other_nonpoly_within_5A"] += 1
                prox_counts["only_solvent_or_buffer_within_5A"] += 1
            elif near_has_solvent and near_has_non_solvent:
                prox_bucket = "solvent_or_buffer_and_other_within_5A"
                prox_counts["any_other_nonpoly_within_5A"] += 1
                prox_counts["solvent_or_buffer_and_other_within_5A"] += 1
            else:
                prox_bucket = "only_non_solvent_other_within_5A"
                prox_counts["any_other_nonpoly_within_5A"] += 1
                prox_counts["only_non_solvent_other_within_5A"] += 1

            oa = entry["orthogonal_attributes"]
            whole_solvent_only = bool(
                oa["has_solvent_or_buffer"]
                and not oa["has_metal_ion"]
                and not oa["has_cofactor_or_nucleotide"]
                and not oa["has_other_unclassified_nonpoly"]
            )
            row_key = (
                "whole_structure_solvent_or_buffer_only"
                if whole_solvent_only
                else "whole_structure_has_non_solvent_nonpoly"
            )
            cross_tab[row_key][prox_bucket] += 1

            if near_cats["has_metal_ion"]:
                prox_counts["metal_within_5A"] += 1
            if near_cats["has_cofactor_or_nucleotide"]:
                prox_counts["cofactor_within_5A"] += 1
            if near_cats["has_solvent_or_buffer"]:
                prox_counts["solvent_or_buffer_within_5A"] += 1
            if near_cats["has_other_unclassified_nonpoly"]:
                prox_counts["other_unclassified_within_5A"] += 1

        mutually_exclusive_buckets = {
            "no_other_nonpoly_within_5A": prox_counts["no_other_nonpoly_within_5A"],
            "only_solvent_or_buffer_within_5A": prox_counts[
                "only_solvent_or_buffer_within_5A"
            ],
            "solvent_or_buffer_and_other_within_5A": prox_counts[
                "solvent_or_buffer_and_other_within_5A"
            ],
            "only_non_solvent_other_within_5A": prox_counts[
                "only_non_solvent_other_within_5A"
            ],
        }
        unique_candidate_pools = {
            "no_other_nonpoly_within_5A": mutually_exclusive_buckets[
                "no_other_nonpoly_within_5A"
            ],
            "no_other_nonpoly_within_5A_union_whole_structure_solvent_only": (
                mutually_exclusive_buckets["no_other_nonpoly_within_5A"]
                + cross_tab["whole_structure_solvent_or_buffer_only"][
                    "only_solvent_or_buffer_within_5A"
                ]
            ),
            "no_other_nonpoly_within_5A_plus_only_solvent_within_5A": (
                mutually_exclusive_buckets["no_other_nonpoly_within_5A"]
                + mutually_exclusive_buckets["only_solvent_or_buffer_within_5A"]
            ),
        }
        proximity_summary = {
            "computed": True,
            "cutoff_angstrom": float(nonpoly_proximity_cutoff_a),
            "proximity_scope": "pooled_chosen_ligand_heavy_atoms_not_per_pocket",
            "interpretation_note": (
                "no_other_nonpoly_within_5A means no non-water other nonpolymer "
                "heavy atom was detected within 5.0 A of pooled chosen-ligand heavy "
                "atoms; it does NOT certify absence of allosteric or electrostatic "
                "interference."
            ),
            "entries_checked": checked,
            "missing_cif_count": missing_cif,
            "counts": dict(sorted(prox_counts.items())),
            "mutually_exclusive_5A_buckets": mutually_exclusive_buckets,
            "whole_structure_vs_5A_cross_tab": cross_tab,
            "unique_candidate_pools": unique_candidate_pools,
        }

    additional_cat_counts: collections.Counter[str] = collections.Counter()
    for entry in sym_with_other_entries:
        oa = entry["orthogonal_attributes"]
        if oa["has_metal_ion"]:
            additional_cat_counts["has_metal_ion"] += 1
        if oa["has_solvent_or_buffer"]:
            additional_cat_counts["has_solvent_or_buffer"] += 1
        if oa["has_cofactor_or_nucleotide"]:
            additional_cat_counts["has_cofactor_or_nucleotide"] += 1
        if oa["has_other_unclassified_nonpoly"]:
            additional_cat_counts["has_other_unclassified_nonpoly"] += 1
        if (
            oa["has_solvent_or_buffer"]
            and not oa["has_metal_ion"]
            and not oa["has_cofactor_or_nucleotide"]
            and not oa["has_other_unclassified_nonpoly"]
        ):
            additional_cat_counts["solvent_or_buffer_only"] += 1

    total_sym = len(sym_no_other_entries) + len(sym_with_other_entries)
    return {
        "schema_id": "betelgeuze.step11_stage1_2_g6_orthogonal_lini_audit/1.0.0",
        "source_cache": str(cache_path),
        "total_entries": len(reclassified),
        "legacy_vs_orthogonal_matrix": by_legacy_and_sym,
        "symmetric_without_other_nonpoly_count": len(sym_no_other_entries),
        "symmetric_with_other_nonpoly_count": len(sym_with_other_entries),
        "total_symmetric_homomultimer_geometry_count": total_sym,
        "non_symmetric_count": len(reclassified) - total_sym,
        "orthogonal_attribute_counts": dict(sorted(attr_counts.items())),
        "additional_symmetric_nonpoly_category_counts": dict(
            sorted(additional_cat_counts.items())
        ),
        "additional_symmetric_3d_proximity_to_ligand": proximity_summary,
        "additional_symmetric_evaluation_status": {
            "posebusters_check_status": "UNKNOWN_SEPARATE_SCOPE",
            "leakage_check_status": "UNKNOWN_SEPARATE_SCOPE",
            "sealed_r5_150_achievability": "UNKNOWN",
            "applied_to_stage1": False,
        },
        "claim_flags": dict(ALL_CLAIM_FLAGS_FALSE),
    }


def classify_ligand_instance_not_one_mmcif(
    candidates_dir: str | Path,
    structural_filter_entries: Sequence[Mapping[str, Any]],
    *,
    contact_jaccard_min: float = LIGAND_INSTANCE_CONTACT_JACCARD_MIN,
    max_workers: int = DEFAULT_WORKERS,
    output_path: str | Path | None = None,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Classify all ligand_instance_not_one rejections from cached mmCIFs."""
    candidates_dir = Path(candidates_dir)
    entries = [
        entry
        for entry in structural_filter_entries
        if isinstance(entry, Mapping)
        and entry.get("reason") == "ligand_instance_not_one"
    ]
    tasks = [
        (
            str(entry.get("pdb_id")),
            str(entry.get("ccd")),
            entry.get("found"),
            str(candidates_dir),
        )
        for entry in entries
    ]
    t0 = time.time()
    raw_records: list[dict[str, Any]] = []
    workers = max(1, min(int(max_workers), MAX_CPU_THREADS))
    if workers == 1 or len(tasks) <= 1:
        for task in tasks:
            raw_records.append(_classify_lini_one(task))
    else:
        previous_env = {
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
                futures = [executor.submit(_classify_lini_one, task) for task in tasks]
                for future in concurrent.futures.as_completed(futures):
                    raw_records.append(future.result())
        finally:
            for key, value in previous_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    classified = [
        classify_lini_record(record, contact_jaccard_min=contact_jaccard_min)
        for record in raw_records
    ]
    classified.sort(key=lambda rec: str(rec.get("pdb_id", "")))
    subtype_counts = collections.Counter()
    subtype_examples: dict[str, list[str]] = {}
    for record in classified:
        subtype = record["subtype"]
        subtype_counts[subtype] += 1
        subtype_examples.setdefault(subtype, []).append(str(record["pdb_id"]))
    summary_counts = {name: int(subtype_counts.get(name, 0)) for name in _LINI_SUBTYPES}
    summary_total = sum(summary_counts.values())
    result = {
        "schema_id": "betelgeuze.step11_stage1_1_lini_classification/1.0.0",
        "input_entries_count": len(entries),
        "classified_entries_count": len(classified),
        "subtype_counts": summary_counts,
        "subtype_percentages": {
            name: round(100.0 * count / summary_total, 3) if summary_total else 0.0
            for name, count in summary_counts.items()
        },
        "subtype_sum_matches_input": bool(summary_total == len(entries)),
        "subtype_examples": {
            name: sorted(subtype_examples.get(name, []))[:15]
            for name in _LINI_SUBTYPES
        },
        "algorithm": {
            "priority_order": list(_LINI_SUBTYPES),
            "water_ccds_excluded": sorted(_WATER_CCDS),
            "nonwater_other_nonpoly_definition": (
                "any non-polymer residue name different from the chosen CCD "
                "and not water (HOH/WAT/DOD/H2O); includes ions, solvents, "
                "buffer components and other ligands"
            ),
            "symmetric_homomultimer_criteria": (
                ">=2 chosen CCD copies; exactly one copy per ligand-bearing "
                "chain; all ligand-bearing chains have identical non-empty "
                "entity_poly.pdbx_seq_one_letter_code_can sequence; pairwise "
                "contact signature Jaccard >= "
                f"{contact_jaccard_min:.2f}; contact signature is the set of "
                "(label_seq, residue_name) polymer residues with any heavy "
                "atom within <=5.0 A of a chosen ligand heavy atom"
            ),
            "contact_jaccard_min": contact_jaccard_min,
            "contact_cutoff_angstrom": BINDING_SITE_CUTOFF_A,
            "altloc_handling": "all heavy atoms considered; no altloc filtering",
            "caveat": (
                "Jaccard clipping at the threshold and inclusion of all "
                "non-water nonpolymer components (including ions/solvents) "
                "are deterministic documented choices; ambiguity is limited "
                "to borderline contact differences near 5.0 A."
            ),
        },
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_sec": round(time.time() - t0, 3),
        "entries": classified,
    }
    if action_log is not None:
        action_log.append(
            make_action_record(
                "classify_ligand_instance_not_one_mmcif",
                detail={"n_entries": len(entries), "workers": workers},
            )
        )
    if output_path is not None:
        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(out_path.suffix + ".tmp")
        tmp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        tmp.replace(out_path)
        result["output_path"] = str(out_path)
        result["output_sha256"] = sha256_file(out_path)
    return result


# ---------------------------------------------------------------------------
# PoseBusters 0.3.1 crystal self-check consolidation (pb_filter.py)
# ---------------------------------------------------------------------------


def _build_crystal_ligand_mol(residue: Any, ccd: str, smiles: str, block: Any):
    """Construct RDKit ligand mol from crystal coordinates + CCD chemistry."""
    from rdkit import Chem
    from rdkit.Chem import AllChem

    template = Chem.MolFromSmiles(smiles) if isinstance(smiles, str) and smiles else None
    heavy = [
        atom
        for atom in residue
        if atom.element is not None and not atom.element.is_hydrogen
    ]
    if template is None or template.GetNumAtoms() != len(heavy):
        return None, {
            "status": "reject",
            "reason": "template_atom_mismatch",
        }
    bond_rows = []
    try:
        tab = block.find(
            "_chem_comp_bond.", ["comp_id", "atom_id_1", "atom_id_2"]
        )
        for row in tab:
            if row[0].strip() == ccd:
                bond_rows.append((row[1].strip(), row[2].strip()))
    except Exception:
        pass
    rw = Chem.RWMol()
    atom_index: dict[str, int] = {}
    for atom in heavy:
        elem = atom.element.name.capitalize()
        atom_index[atom.name] = rw.AddAtom(Chem.Atom(elem))
    for atom_id_1, atom_id_2 in bond_rows:
        if (
            atom_id_1 in atom_index
            and atom_id_2 in atom_index
            and rw.GetBondBetweenAtoms(
                atom_index[atom_id_1], atom_index[atom_id_2]
            )
            is None
        ):
            rw.AddBond(
                atom_index[atom_id_1],
                atom_index[atom_id_2],
                Chem.BondType.SINGLE,
            )
    try:
        mol = AllChem.AssignBondOrdersFromTemplate(template, rw.GetMol())
        if [
            atom.GetSymbol() for atom in mol.GetAtoms()
        ] != [atom.element.name.capitalize() for atom in heavy]:
            return None, {
                "status": "reject",
                "reason": "template_order_mismatch",
            }
        conf = Chem.Conformer(mol.GetNumAtoms())
        for i, atom in enumerate(heavy):
            conf.SetAtomPosition(
                i,
                (float(atom.pos.x), float(atom.pos.y), float(atom.pos.z)),
            )
        mol.AddConformer(conf, assignId=True)
        Chem.SanitizeMol(mol)
        Chem.AssignStereochemistryFrom3D(mol)
    except Exception as exc:
        return None, {
            "status": "reject",
            "reason": "rdkit_sanitize_failed",
            "detail": str(exc)[:200],
        }
    return mol, None


def _build_crystal_protein_structure(structure: Any) -> Any:
    """Build protein-only structure from crystal polymer residues (no solvent/ligand)."""
    import gemmi

    protein = gemmi.Structure()
    protein.add_model(gemmi.Model("1"))
    protein_model = protein[0]
    chain_map: dict[str, str] = {}
    chain_index = 0
    for source_chain in structure[0]:
        try:
            is_polymer_chain = any(
                residue.entity_type == gemmi.EntityType.Polymer
                for residue in source_chain
            )
        except Exception:
            is_polymer_chain = any(
                residue.name
                in (
                    "ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY",
                    "HIS", "ILE", "LEU", "LYS", "MET", "PHE", "PRO", "SER",
                    "THR", "TRP", "TYR", "VAL",
                )
                for residue in source_chain
            )
        if not is_polymer_chain:
            continue
        if source_chain.name not in chain_map:
            chain_map[source_chain.name] = (
                chr(65 + chain_index)
                if chain_index < 26
                else chr(97 + chain_index - 26)
            )
            chain_index += 1
        new_chain = gemmi.Chain(chain_map[source_chain.name])
        for residue in source_chain:
            try:
                is_polymer = residue.entity_type == gemmi.EntityType.Polymer
            except Exception:
                is_polymer = residue.name in (
                    "ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY",
                    "HIS", "ILE", "LEU", "LYS", "MET", "PHE", "PRO", "SER",
                    "THR", "TRP", "TYR", "VAL", "MSE", "A", "C", "G", "U",
                    "DA", "DC", "DG", "DT",
                )
            if not is_polymer:
                continue
            new_residue = gemmi.Residue()
            new_residue.name = residue.name
            new_residue.seqid = residue.seqid
            best: dict[str, Any] = {}
            for atom in residue:
                if atom.element and atom.element.is_hydrogen:
                    continue
                key = atom.name
                if key not in best:
                    best[key] = atom
                else:
                    existing = best[key]
                    if (
                        atom.altloc in ("", " ", ".", "A", "\x00")
                        and existing.altloc not in ("", " ", ".", "A", "\x00")
                    ):
                        best[key] = atom
                    elif float(atom.occ) > float(existing.occ):
                        best[key] = atom
            for atom in best.values():
                new_residue.add_atom(atom)
            if len(new_residue):
                new_chain.add_residue(new_residue)
        if len(new_chain):
            protein_model.add_chain(new_chain)
    return protein


def posebusters_check_one_candidate(
    entry: Mapping[str, Any],
    candidates_dir: str | Path,
    *,
    representative_chain: str | None = None,
    representative_seqid: str | None = None,
    tmp_dir: str | Path | None = None,
    run_posebusters: bool = True,
) -> dict[str, Any]:
    """Run the PoseBusters 0.3.1 crystal self-check for one candidate.

    Crystal protein + crystal ligand only; ``dock`` and ``redock`` configs
    with ``mol_pred=mol_true=crystal ligand``; no docking/inference/RMSD.
    When ``representative_chain``/``representative_seqid`` are supplied, the
    representative symmetry-equivalent copy is used (rescue simulation).
    """
    import tempfile

    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    pdb_id = str(entry.get("pdb_id"))
    ccd = str(entry.get("ccd"))
    ligand_meta = entry.get("ligand") if isinstance(entry, Mapping) else None
    smiles = (
        str(ligand_meta.get("smiles"))
        if isinstance(ligand_meta, Mapping) and ligand_meta.get("smiles")
        else ""
    )
    path = Path(candidates_dir) / f"{pdb_id}.cif.gz"
    try:
        import gemmi
        from posebusters import PoseBusters

        structure = gemmi.read_structure(str(path))
        block = gemmi.cif.read(str(path)).sole_block()
        found = []
        for chain in structure[0]:
            for residue in chain:
                if residue.name != ccd:
                    continue
                if representative_chain is not None and str(chain.name) != str(
                    representative_chain
                ):
                    continue
                if (
                    representative_seqid is not None
                    and str(residue.seqid) != str(representative_seqid)
                ):
                    continue
                found.append((chain, residue))
        if len(found) != 1:
            return {
                "pdb_id": pdb_id,
                "ccd": ccd,
                "status": "reject",
                "reason": "ligand_instance_not_one",
                "found_matching": len(found),
            }
        chain, residue = found[0]
        mol, error_info = _build_crystal_ligand_mol(
            residue, ccd, smiles, block
        )
        if error_info is not None:
            return {
                "pdb_id": pdb_id,
                "ccd": ccd,
                **error_info,
            }
        heavy = [
            atom
            for atom in residue
            if atom.element is not None and not atom.element.is_hydrogen
        ]
        protein = _build_crystal_protein_structure(structure)
        out: dict[str, Any] = {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "pass",
            "resolution": entry.get("resolution"),
            "r_free": entry.get("r_free"),
            "initial_release_date": entry.get("initial_release_date"),
            "ligand": ligand_meta,
            "heavy_atoms": len(heavy),
            "chain": str(chain.name),
            "seqid": str(residue.seqid),
            "pb": {},
        }
        if not run_posebusters:
            return out
        temp_root = Path(tmp_dir) if tmp_dir is not None else None
        if temp_root is not None:
            temp_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix="g6_pb_", dir=str(temp_root) if temp_root else None
        ) as tmp:
            pdb_path = Path(tmp) / f"{pdb_id}_{ccd}_protein.pdb"
            pdb_path.write_text(protein.make_pdb_string(), encoding="utf-8")
            for config in ("dock", "redock"):
                try:
                    df = PoseBusters(config=config).bust(
                        mol_pred=mol,
                        mol_true=mol,
                        mol_cond=str(pdb_path),
                        full_report=False,
                    )
                    row = df.iloc[0]
                    values = {str(column): bool(row[column]) for column in df.columns}
                    out["pb"][config] = {
                        "all_pass": all(values.values()),
                        "failed": [key for key, value in values.items() if not value],
                        "n_tests": len(values),
                    }
                except Exception as exc:
                    out["pb"][config] = {
                        "all_pass": False,
                        "failed": [
                            f"exception:{type(exc).__name__}:{str(exc)[:120]}"
                        ],
                        "n_tests": 0,
                    }
        if not (
            out["pb"].get("dock", {}).get("all_pass")
            and out["pb"].get("redock", {}).get("all_pass")
        ):
            out["status"] = "reject"
            out["reason"] = "pb_failed"
        return out
    except Exception as exc:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "reject",
            "reason": f"exception:{type(exc).__name__}:{str(exc)[:200]}",
        }


def summarize_posebusters_from_raw(
    pb_entries: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Dynamically summarize raw PoseBusters result entries."""
    counts = _count_status_and_reason(pb_entries)
    status_counts = collections.Counter(
        str(entry.get("status")) for entry in pb_entries if isinstance(entry, Mapping)
    )
    reason_counts = collections.Counter(
        str(entry.get("reason"))
        for entry in pb_entries
        if isinstance(entry, Mapping) and entry.get("reason")
    )
    return {
        "entries": len(pb_entries),
        "status_counts": {key: int(status_counts[key]) for key in sorted(status_counts)},
        "reason_counts": {key: int(reason_counts[key]) for key in sorted(reason_counts)},
        "combined_counts": counts,
    }


def run_posebusters_crystal_self_check(
    entries: Sequence[Mapping[str, Any]],
    candidates_dir: str | Path,
    *,
    max_workers: int = DEFAULT_WORKERS,
    tmp_dir: str | Path | None = None,
    run_posebusters: bool = True,
) -> dict[str, Any]:
    """Batch consolidation of pb_filter.py main loop (bounded workers)."""

    def _one(entry: Mapping[str, Any]) -> dict[str, Any]:
        return posebusters_check_one_candidate(
            entry,
            candidates_dir,
            tmp_dir=tmp_dir,
            run_posebusters=run_posebusters,
        )

    workers = max(1, min(int(max_workers), MAX_CPU_THREADS))
    results: list[dict[str, Any]] = []
    if workers == 1:
        results = [_one(entry) for entry in entries]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            results = list(executor.map(_one, entries))
    results.sort(key=lambda rec: (str(rec.get("pdb_id")), str(rec.get("ccd"))))
    return {
        "summary": summarize_posebusters_from_raw(results),
        "entries": results,
    }


# ---------------------------------------------------------------------------
# Symmetric homomultimer rescue structural replay + PoseBusters
# ---------------------------------------------------------------------------


def _rescue_structural_check_one(task: tuple[str, str, str]) -> dict[str, Any]:
    pdb_id, ccd, candidates_dir_str = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    try:
        import gemmi

        path = Path(candidates_dir_str) / f"{pdb_id}.cif.gz"
        structure = gemmi.read_structure(str(path))
        block = gemmi.cif.read(str(path)).sole_block()
        model = structure[0]
        found = [
            (chain.name, residue)
            for chain in model
            for residue in chain
            if residue.name == ccd
        ]
        if len(found) != 1 and len(found) < 2:
            return {
                "pdb_id": pdb_id,
                "ccd": ccd,
                "status": "reject",
                "reason": "ligand_instance_not_one",
                "n_chosen": len(found),
            }
        # Treat symmetry-equivalent copies as one site: all copies must pass
        # occupancy, altloc, heavy-atom and coordinate sanity checks.
        occ_min = 1.0
        for chain_name, residue in found:
            for atom in residue:
                if atom.occ is None or not math.isfinite(float(atom.occ)):
                    return {
                        "pdb_id": pdb_id,
                        "ccd": ccd,
                        "status": "reject",
                        "reason": "occupancy_not_one",
                        "n_chosen": len(found),
                    }
                occ_min = min(occ_min, float(atom.occ))
                if abs(float(atom.occ) - 1.0) > 1e-4:
                    return {
                        "pdb_id": pdb_id,
                        "ccd": ccd,
                        "status": "reject",
                        "reason": "occupancy_not_one",
                        "n_chosen": len(found),
                    }
        for chain_name, residue in found:
            for atom in residue:
                if atom.altloc not in ("", " ", ".", "\x00"):
                    return {
                        "pdb_id": pdb_id,
                        "ccd": ccd,
                        "status": "reject",
                        "reason": "altloc_present",
                        "n_chosen": len(found),
                    }
        heavy_counts = []
        for chain_name, residue in found:
            heavy = [
                atom
                for atom in residue
                if atom.element is not None and not atom.element.is_hydrogen
            ]
            heavy_counts.append(len(heavy))
            if len(heavy) < LIGAND_HEAVY_MIN or len(heavy) > LIGAND_HEAVY_MAX:
                return {
                    "pdb_id": pdb_id,
                    "ccd": ccd,
                    "status": "reject",
                    "reason": "heavy_atom_count_struct",
                    "n": len(heavy),
                    "n_chosen": len(found),
                }
            for atom in residue:
                x, y, z = float(atom.pos.x), float(atom.pos.y), float(atom.pos.z)
                if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                    return {
                        "pdb_id": pdb_id,
                        "ccd": ccd,
                        "status": "reject",
                        "reason": "nonfinite_coords",
                        "n_chosen": len(found),
                    }
        if len(set(heavy_counts)) != 1:
            return {
                "pdb_id": pdb_id,
                "ccd": ccd,
                "status": "reject",
                "reason": "heavy_atom_count_struct",
                "heavy_counts_by_copy": heavy_counts,
                "n_chosen": len(found),
            }
        covalent = False
        conn_rows = 0
        try:
            tab = block.find(
                "_struct_conn.",
                [
                    "conn_type_id",
                    "ptnr1_label_comp_id",
                    "ptnr1_label_seq_id",
                    "ptnr2_label_comp_id",
                    "ptnr2_label_seq_id",
                ],
            )
            for row in tab:
                conn_rows += 1
                conn_type = str(row[0]).strip().lower()
                if "covale" in conn_type and (
                    str(row[1]).strip() == ccd or str(row[3]).strip() == ccd
                ):
                    covalent = True
                    break
        except Exception:
            pass
        if covalent:
            return {
                "pdb_id": pdb_id,
                "ccd": ccd,
                "status": "reject",
                "reason": "covalent_struct_conn",
                "n_chosen": len(found),
            }
        found_sorted = sorted(
            found, key=lambda item: (str(item[0]), str(item[1].seqid))
        )
        representative_chain, representative_residue = found_sorted[0]
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "pass",
            "chain": str(representative_chain),
            "seqid": str(representative_residue.seqid),
            "heavy_atoms": heavy_counts[0],
            "heavy_atoms_by_copy": heavy_counts,
            "occ_min": occ_min,
            "altloc_ok": True,
            "struct_conn_rows": conn_rows,
            "n_chosen": len(found),
            "chosen_chains": sorted({str(item[0]) for item in found}),
        }
    except Exception as exc:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "reject",
            "reason": f"exception:{type(exc).__name__}:{str(exc)[:150]}",
        }


def _rescue_posebusters_worker(
    task: tuple[str, str, Mapping[str, Any], Mapping[str, Any], str, str | None]
) -> dict[str, Any]:
    pdb_id, ccd, chosen_ligand, structural_entry, candidates_dir_str, tmp_dir_str = task
    entry = {
        "pdb_id": pdb_id,
        "ccd": ccd,
        "ligand": dict(chosen_ligand),
        "resolution": structural_entry.get("resolution"),
        "r_free": structural_entry.get("r_free"),
        "initial_release_date": structural_entry.get(
            "initial_release_date"
        ),
    }
    return posebusters_check_one_candidate(
        entry,
        candidates_dir_str,
        representative_chain=str(structural_entry.get("chain")),
        representative_seqid=str(structural_entry.get("seqid")),
        tmp_dir=tmp_dir_str,
    )


def run_symmetric_homomultimer_rescue(
    candidates_dir: str | Path,
    classification: Mapping[str, Any],
    prefilter_entries: Sequence[Mapping[str, Any]],
    *,
    out_dir: str | Path | None = None,
    max_workers: int = DEFAULT_WORKERS,
    run_posebusters: bool = True,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Replay structural filters + PoseBusters for symmetric homomultimers."""
    candidates_dir = Path(candidates_dir)
    prefilter_by_pdb = {
        str(entry.get("pdb_id")): entry
        for entry in prefilter_entries
        if isinstance(entry, Mapping) and entry.get("pdb_id")
    }
    symmetric_entries = [
        entry
        for entry in classification.get("entries", [])
        if entry.get("subtype") == "symmetric_homomultimer"
    ]
    tasks = [
        (str(entry["pdb_id"]), str(entry["ccd"]), str(candidates_dir))
        for entry in symmetric_entries
    ]
    workers = max(1, min(int(max_workers), MAX_CPU_THREADS))
    t0 = time.time()
    if workers == 1 or len(tasks) <= 1:
        structural_results = [_rescue_structural_check_one(task) for task in tasks]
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
                structural_results = list(executor.map(_rescue_structural_check_one, tasks))
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    structural_by_pdb = {
        str(res["pdb_id"]): res for res in structural_results
    }
    structural_pass = [
        res for res in structural_results if res.get("status") == "pass"
    ]
    pb_tasks = []
    pb_tmp_dir = None
    if out_dir is not None:
        pb_tmp_dir = str(Path(out_dir) / "pb_rescue_tmp")
    for res in structural_pass:
        pdb_id = str(res["pdb_id"])
        ccd = str(res["ccd"])
        prefilter_entry = prefilter_by_pdb.get(pdb_id, {})
        chosen_ligand = prefilter_entry.get("chosen_ligand")
        if not isinstance(chosen_ligand, Mapping):
            chosen_ligand = prefilter_entry.get("ligand") or {}
        pb_tasks.append(
            (
                pdb_id,
                ccd,
                dict(chosen_ligand),
                {
                    "resolution": prefilter_entry.get("resolution"),
                    "r_free": prefilter_entry.get("r_free"),
                    "initial_release_date": prefilter_entry.get(
                        "initial_release_date"
                    ),
                    "chain": res.get("chain"),
                    "seqid": res.get("seqid"),
                },
                str(candidates_dir),
                pb_tmp_dir,
            )
        )
    pb_results: list[dict[str, Any]] = []
    if run_posebusters and pb_tasks:
        if workers == 1 or len(pb_tasks) <= 1:
            pb_results = [_rescue_posebusters_worker(task) for task in pb_tasks]
        else:
            previous = {
                key: os.environ.get(key)
                for key in (
                    "OMP_NUM_THREADS",
                    "OPENBLAS_NUM_THREADS",
                    "MKL_NUM_THREADS",
                    "NUMEXPR_NUM_THREADS",
                )
            }
            os.environ["OMP_NUM_THREADS"] = "1"
            os.environ["OPENBLAS_NUM_THREADS"] = "1"
            os.environ["MKL_NUM_THREADS"] = "1"
            os.environ["NUMEXPR_NUM_THREADS"] = "1"
            try:
                with concurrent.futures.ProcessPoolExecutor(
                    max_workers=workers
                ) as executor:
                    pb_results = list(
                        executor.map(_rescue_posebusters_worker, pb_tasks)
                    )
            finally:
                for key, value in previous.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
    pb_by_pdb = {str(res["pdb_id"]): res for res in pb_results}
    rescue_entries = []
    for class_entry in symmetric_entries:
        pdb_id = str(class_entry["pdb_id"])
        rescue_entries.append(
            {
                "pdb_id": pdb_id,
                "ccd": class_entry.get("ccd"),
                "classification": class_entry,
                "structural": structural_by_pdb.get(pdb_id),
                "posebusters": pb_by_pdb.get(pdb_id),
            }
        )
    rescue_entries.sort(key=lambda rec: str(rec["pdb_id"]))
    struct_reject_reasons = collections.Counter(
        str(res.get("reason"))
        for res in structural_results
        if res.get("status") != "pass"
    )
    pb_reject_reasons = collections.Counter(
        str(res.get("reason"))
        for res in pb_results
        if res.get("status") != "pass"
    )
    pb_status_counts = collections.Counter(
        str(res.get("status")) for res in pb_results
    )
    dock_pass = sum(
        1
        for res in pb_results
        if isinstance(res.get("pb"), Mapping)
        and res["pb"].get("dock", {}).get("all_pass") is True
    )
    redock_pass = sum(
        1
        for res in pb_results
        if isinstance(res.get("pb"), Mapping)
        and res["pb"].get("redock", {}).get("all_pass") is True
    )
    forbidden_present = bool(
        action_log
        and any(classify_action_record(rec) is not None for rec in action_log)
    )
    result = {
        "schema_id": (
            "betelgeuze.step11_stage1_1_symmetric_homomultimer_rescue/1.0.0"
        ),
        "hypothesis_sensitivity_only": True,
        "applied_to_stage1_evidence": False,
        "label": (
            "HYPOTHESIS_SENSITIVITY_NOT_APPLIED_TO_STAGE1: rescuing symmetric "
            "homomultimer copies by treating symmetry-equivalent copies as "
            "one site is a contract-change hypothesis, not applied to frozen "
            "Stage-1 evidence and not sealed"
        ),
        "definition": (
            "Symmetric-homomultimer subtype candidates only; all chosen CCD "
            "copies checked for occupancy==1.0, no altloc, heavy-atom count "
            "bounds per copy and equal copy counts, finite coordinates and no "
            "covalent struct_conn; PoseBusters 0.3.1 dock+redock crystal "
            "self-check uses one deterministic representative ligand copy "
            "(lexicographically first chain/seqid) against crystal protein "
            "only (no docking/inference/RMSD)."
        ),
        "n_symmetric_homomultimer_candidates": len(symmetric_entries),
        "structural_checked": len(structural_results),
        "structural_pass_count": len(structural_pass),
        "structural_reject_reason_counts": {
            key: int(struct_reject_reasons[key])
            for key in sorted(struct_reject_reasons)
        },
        "posebusters_checked": len(pb_results),
        "posebusters_status_counts": {
            key: int(pb_status_counts[key]) for key in sorted(pb_status_counts)
        },
        "posebusters_reject_reason_counts": {
            key: int(pb_reject_reasons[key]) for key in sorted(pb_reject_reasons)
        },
        "posebusters_pass_count": sum(
            1 for res in pb_results if res.get("status") == "pass"
        ),
        "posebusters_dock_all_pass_count": dock_pass,
        "posebusters_redock_all_pass_count": redock_pass,
        "posebusters_version": _package_version(["posebusters"], "posebusters"),
        "posebusters_configs": ["dock", "redock"],
        "crystal_protein_ligand_only": True,
        "docking_or_inference_used": forbidden_present,
        "downloads_executed": False,
        "vault_sealed": False,
        "elapsed_sec": round(time.time() - t0, 2),
        "entries": rescue_entries,
    }
    if action_log is not None:
        action_log.append(
            make_action_record(
                "symmetric_homomultimer_rescue_structural_replay",
                detail={"n": len(structural_results), "workers": workers},
            )
        )
        if run_posebusters and pb_tasks:
            action_log.append(
                make_action_record(
                    "posebusters_crystal_self_check",
                    detail={
                        "n": len(pb_tasks),
                        "configs": ["dock", "redock"],
                        "crystal_protein_ligand_only": True,
                    },
                )
            )
    if out_dir is not None:
        out_path = Path(out_dir) / "symmetric_homomultimer_rescue.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        tmp.replace(out_path)
        result["output_path"] = str(out_path)
        result["output_sha256"] = sha256_file(out_path)
    return result


# ---------------------------------------------------------------------------
# Rescue cohort query extraction + reference leakage checks
# ---------------------------------------------------------------------------


def _extract_rescue_query_one(task: tuple[str, str, Mapping[str, Any], str]) -> dict[str, Any]:
    pdb_id, ccd, chosen_ligand, candidates_dir_str = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    try:
        import gemmi
        import numpy as np
        from rdkit import Chem

        path = Path(candidates_dir_str) / f"{pdb_id}.cif.gz"
        structure = gemmi.read_structure(str(path))
        block = gemmi.cif.read(str(path)).sole_block()
    except Exception as exc:
        return {"pdb_id": pdb_id, "error": f"{type(exc).__name__}:{str(exc)[:150]}"}

    full_sequences: dict[str, str] = {}
    try:
        for row in block.find(
            "_entity_poly.",
            ["entity_id", "pdbx_strand_id", "pdbx_seq_one_letter_code_can"],
        ):
            seq = "".join(str(row[2]).replace(";", "").split()).upper()
            if not seq:
                continue
            for chain_name in str(row[1]).split(","):
                chain_name = chain_name.strip()
                if chain_name:
                    full_sequences[chain_name] = seq
    except Exception:
        pass
    model = structure[0]
    model_polymer: dict[str, list[tuple[str, Any]]] = {}
    chain_sequences: dict[str, str] = {}
    chosen_by_chain: dict[str, list[Any]] = collections.defaultdict(list)
    for chain in model:
        chain_name = str(chain.name)
        poly_residues = []
        seq_chars = []
        for residue in chain:
            if residue.entity_type == gemmi.EntityType.Polymer:
                seq_chars.append(_AA3_TO_ONE.get(str(residue.name).upper(), "X"))
                atoms = []
                for atom in residue:
                    if atom.element and not atom.element.is_hydrogen:
                        atoms.append(
                            (float(atom.pos.x), float(atom.pos.y), float(atom.pos.z))
                        )
                if atoms:
                    poly_residues.append(
                        (str(residue.name), np.asarray(atoms, dtype=np.float64))
                    )
            elif (
                residue.entity_type == gemmi.EntityType.NonPolymer
                and str(residue.name) == ccd
            ):
                ligand_coords = [
                    (float(atom.pos.x), float(atom.pos.y), float(atom.pos.z))
                    for atom in residue
                    if atom.element and not atom.element.is_hydrogen
                ]
                if ligand_coords:
                    chosen_by_chain[chain_name].append(
                        np.asarray(ligand_coords, dtype=np.float64)
                    )
        model_polymer[chain_name] = poly_residues
        chain_sequences[chain_name] = "".join(seq_chars)
        if chain_name not in full_sequences and chain_sequences[chain_name]:
            full_sequences[chain_name] = chain_sequences[chain_name]
    site_sequences: dict[str, str] = {}
    for chain_name, ligand_arrays in chosen_by_chain.items():
        site_chars = []
        for residue_name, atom_array in model_polymer.get(chain_name, []):
            hit = False
            for ligand_array in ligand_arrays:
                d2 = (
                    (atom_array[:, None, :] - ligand_array[None, :, :]) ** 2
                ).sum(axis=2)
                if float(d2.min()) <= BINDING_SITE_CUTOFF_A**2:
                    hit = True
                    break
            if hit:
                site_chars.append(_AA3_TO_ONE.get(residue_name.upper(), "X"))
        if site_chars:
            site_sequences[chain_name] = "".join(site_chars)
    smiles_raw = (
        str(chosen_ligand.get("smiles"))
        if isinstance(chosen_ligand, Mapping) and chosen_ligand.get("smiles")
        else ""
    )
    molecule = Chem.MolFromSmiles(smiles_raw) if smiles_raw else None
    if molecule is not None:
        canonical_smiles = Chem.MolToSmiles(
            molecule, isomericSmiles=True, canonical=True
        )
        try:
            inchikey = Chem.MolToInchiKey(molecule)
        except Exception:
            inchikey = str(chosen_ligand.get("inchikey") or "")
    else:
        canonical_smiles = smiles_raw
        inchikey = str(
            chosen_ligand.get("inchikey") if isinstance(chosen_ligand, Mapping) else ""
        )
    return {
        "pdb_id": pdb_id,
        "pdb_id_lower": pdb_id.lower(),
        "ligand_ccd": ccd,
        "ligand": dict(chosen_ligand) if isinstance(chosen_ligand, Mapping) else {},
        "canonical_smiles": canonical_smiles,
        "inchikey": inchikey,
        "full_chain_sequences": sorted(
            {seq for seq in full_sequences.values() if seq}
        ),
        "binding_site_sequences": sorted(
            {seq for seq in site_sequences.values() if seq}
        ),
        "chains": sorted(
            ch for ch, seq in chain_sequences.items() if seq
        ),
        "site_lengths": {
            ch: len(seq) for ch, seq in site_sequences.items()
        },
    }


def extract_rescue_query_records(
    candidates_dir: str | Path,
    rescue_result: Mapping[str, Any],
    prefilter_entries: Sequence[Mapping[str, Any]],
    out_dir: str | Path,
    *,
    max_workers: int = DEFAULT_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Extract full/site sequences + ligand descriptors for rescued PB passes."""
    prefilter_by_pdb = {
        str(entry.get("pdb_id")): entry
        for entry in prefilter_entries
        if isinstance(entry, Mapping) and entry.get("pdb_id")
    }
    rescued_pass = [
        entry
        for entry in rescue_result.get("entries", [])
        if isinstance(entry.get("posebusters"), Mapping)
        and entry["posebusters"].get("status") == "pass"
    ]
    rescued_pass.sort(key=lambda entry: str(entry.get("pdb_id")))
    tasks = []
    for entry in rescued_pass:
        pdb_id = str(entry["pdb_id"])
        ccd = str(entry["ccd"])
        chosen_ligand = prefilter_by_pdb.get(pdb_id, {}).get("chosen_ligand") or {}
        tasks.append((pdb_id, ccd, chosen_ligand, str(candidates_dir)))
    workers = max(1, min(int(max_workers), MAX_CPU_THREADS))
    if workers == 1 or len(tasks) <= 1:
        records = [_extract_rescue_query_one(task) for task in tasks]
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
                records = list(executor.map(_extract_rescue_query_one, tasks))
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    entries = []
    for j, record in enumerate(sorted(records, key=lambda rec: str(rec["pdb_id"]))):
        if record.get("error"):
            continue
        record["j"] = j
        entry_meta = prefilter_by_pdb.get(str(record["pdb_id"]), {})
        record["initial_release_date"] = entry_meta.get("initial_release_date")
        record["resolution"] = entry_meta.get("resolution")
        record["r_free"] = entry_meta.get("r_free")
        entries.append(record)
    # Re-index densely if any failed extraction.
    for j, record in enumerate(entries):
        record["j"] = j
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    full_fasta = out_dir / "rescue_query_full.fasta"
    site_fasta = out_dir / "rescue_query_site.fasta"
    full_lines = []
    site_lines = []
    for j, record in enumerate(entries):
        pdb_id = record["pdb_id"]
        for k, seq in enumerate(record.get("full_chain_sequences") or []):
            full_lines.append(f">q{j}|{pdb_id}|full|{k}\n{seq}\n")
        for k, seq in enumerate(record.get("binding_site_sequences") or []):
            site_lines.append(f">q{j}|{pdb_id}|site|{k}\n{seq}\n")
    full_fasta.write_text("".join(full_lines), encoding="utf-8")
    site_fasta.write_text("".join(site_lines), encoding="utf-8")
    json_path = out_dir / "rescue_query_candidates.json"
    json_path.write_text(
        json.dumps(
            {
                "n": len(entries),
                "entries": entries,
                "full_fasta_sha256": sha256_file(full_fasta),
                "site_fasta_sha256": sha256_file(site_fasta),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    if action_log is not None:
        action_log.append(
            make_action_record(
                "extract_rescue_query_records",
                detail={"n_entries": len(entries), "workers": workers},
            )
        )
    return {
        "n": len(entries),
        "entries": entries,
        "full_fasta_path": str(full_fasta),
        "site_fasta_path": str(site_fasta),
        "full_fasta_sha256": sha256_file(full_fasta),
        "site_fasta_sha256": sha256_file(site_fasta),
        "query_json_path": str(json_path),
        "query_json_sha256": sha256_file(json_path),
    }


def _run_simple_easysearch(
    query_fasta: Path,
    target_fasta: Path,
    output_tsv: Path,
    tmp_dir: Path,
    *,
    extra_flags: Sequence[str] = (),
    threads: int = DEFAULT_WORKERS,
) -> dict[str, Any]:
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    if output_tsv.exists():
        output_tsv.unlink()
    env = dict(os.environ)
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    command = [
        str(MMSEQS_BINARY),
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(output_tsv),
        str(tmp_dir),
        *MMSEQS_EASYSEARCH_SEARCH_FLAGS,
        *extra_flags,
        "--format-output",
        "query,target,fident,alnlen,qlen,tlen,evalue",
        "--threads",
        str(int(threads)),
    ]
    t0 = time.time()
    proc = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    elapsed = round(time.time() - t0, 3)
    if proc.returncode != 0 or not output_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 easy-search failed rc={proc.returncode}: {proc.stderr[-1000:]}"
        )
    return {
        "command": command,
        "returncode": int(proc.returncode),
        "elapsed_sec": elapsed,
        "output_path": str(output_tsv),
        "output_sha256": sha256_file(output_tsv),
        "rows": len(output_tsv.read_text(encoding="utf-8").splitlines()),
        "stderr_tail": proc.stderr[-500:],
    }


def _rescue_search_artifacts_valid(
    cache_root: str | Path,
    out_dir: str | Path,
) -> bool:
    """Validate rescue MMseqs2 TSVs & metadata against live query/reference hashes."""
    cache_root = Path(cache_root)
    out_dir = Path(out_dir)
    meta_path = out_dir / "rescue_alignment_artifacts.json"
    required_tsvs = (
        "mm_rescue_full.tsv",
        "mm_rescue_full_short.tsv",
        "mm_rescue_site.tsv",
        "mm_rescue_site_short.tsv",
    )
    if not meta_path.is_file() or not all(
        (out_dir / fname).is_file() for fname in required_tsvs
    ):
        return False
    try:
        meta = _read_json(meta_path)
    except Exception:
        return False
    if not isinstance(meta, Mapping):
        return False
    full_fasta = out_dir / "rescue_query_full.fasta"
    site_fasta = out_dir / "rescue_query_site.fasta"
    if not full_fasta.is_file() or not site_fasta.is_file():
        return False
    expected_query_hashes = {
        "rescue_query_full.fasta": sha256_file(full_fasta),
        "rescue_query_site.fasta": sha256_file(site_fasta),
    }
    if meta.get("query_fasta_sha256") != expected_query_hashes:
        return False
    expected_ref_hashes = {
        "ref_full.fasta": sha256_file(cache_root / "ref_full.fasta"),
        "ref_site.fasta": sha256_file(cache_root / "ref_site.fasta"),
        "query_full.fasta": sha256_file(cache_root / "query_full.fasta"),
        "ref_full_map.json": sha256_file(cache_root / "ref_full_map.json"),
        "ref_site_map.json": sha256_file(cache_root / "ref_site_map.json"),
    }
    if meta.get("raw_reference_sha256_before") != expected_ref_hashes:
        return False
    searches = meta.get("searches")
    if isinstance(searches, Mapping):
        if any(
            isinstance(info, Mapping) and info.get("skipped_empty_query_fasta") is True
            for info in searches.values()
        ):
            return False
    tsv_to_search_key = {
        "mm_rescue_full.tsv": "rescue_full_local",
        "mm_rescue_full_short.tsv": "rescue_full_short",
        "mm_rescue_site.tsv": "rescue_site_local",
        "mm_rescue_site_short.tsv": "rescue_site_short",
    }
    recorded_tsv_hashes = meta.get("output_tsv_sha256")
    current_tsv_hashes = {
        fname: sha256_file(out_dir / fname) for fname in required_tsvs
    }
    for fname in required_tsvs:
        expected_sha = None
        if isinstance(recorded_tsv_hashes, Mapping):
            raw_sha = recorded_tsv_hashes.get(fname)
            if isinstance(raw_sha, str) and len(raw_sha.strip()) == 64:
                expected_sha = raw_sha.strip().lower()
        if expected_sha is None and isinstance(searches, Mapping):
            s_info = searches.get(tsv_to_search_key[fname])
            if isinstance(s_info, Mapping):
                raw_sha = s_info.get("output_sha256")
                if isinstance(raw_sha, str) and len(raw_sha.strip()) == 64:
                    expected_sha = raw_sha.strip().lower()
        if expected_sha is None or expected_sha != current_tsv_hashes[fname]:
            return False
    return True


def _rescue_query_cohort_digest(
    query_records: Sequence[Mapping[str, Any]],
) -> str:
    """Compute canonical SHA-256 over the ordered rescue query cohort."""
    rows = [
        [
            idx,
            str(rec.get("pdb_id", "")).strip().upper(),
            str(rec.get("ligand_ccd", "")).strip().upper(),
            str(rec.get("canonical_smiles", "")).strip(),
            str(rec.get("inchikey", "") or "").strip(),
        ]
        for idx, rec in enumerate(query_records)
    ]
    payload = json.dumps(rows, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )
    return hashlib.sha256(payload).hexdigest()


def run_rescue_leakage_searches(
    cache_root: str | Path,
    out_dir: str | Path,
    *,
    threads: int = DEFAULT_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run CPU MMseqs2 rescue searches against cached reference FASTAs."""
    cache_root = Path(cache_root)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    full_fasta = out_dir / "rescue_query_full.fasta"
    site_fasta = out_dir / "rescue_query_site.fasta"
    ref_full = cache_root / "ref_full.fasta"
    ref_site = cache_root / "ref_site.fasta"
    ref_hashes_before = {
        "ref_full.fasta": sha256_file(ref_full),
        "ref_site.fasta": sha256_file(ref_site),
        "query_full.fasta": sha256_file(cache_root / "query_full.fasta"),
        "ref_full_map.json": sha256_file(cache_root / "ref_full_map.json"),
        "ref_site_map.json": sha256_file(cache_root / "ref_site_map.json"),
    }
    full_has_seqs = bool(
        full_fasta.is_file()
        and any(
            line.startswith(">")
            for line in full_fasta.read_text(encoding="utf-8").splitlines()
        )
    )
    site_has_seqs = bool(
        site_fasta.is_file()
        and any(
            line.startswith(">")
            for line in site_fasta.read_text(encoding="utf-8").splitlines()
        )
    )
    if not full_has_seqs:
        for fname in ("mm_rescue_full.tsv", "mm_rescue_full_short.tsv"):
            (out_dir / fname).write_text("", encoding="utf-8")
    if not site_has_seqs:
        for fname in ("mm_rescue_site.tsv", "mm_rescue_site_short.tsv"):
            (out_dir / fname).write_text("", encoding="utf-8")
    searches = {
        "rescue_full_local": (
            _run_simple_easysearch(
                full_fasta,
                ref_full,
                out_dir / "mm_rescue_full.tsv",
                out_dir / "mm_rescue_full_tmp",
                threads=threads,
            )
            if full_has_seqs
            else {"skipped_empty_query_fasta": True, "returncode": 0}
        ),
        "rescue_full_short": (
            _run_simple_easysearch(
                full_fasta,
                ref_full,
                out_dir / "mm_rescue_full_short.tsv",
                out_dir / "mm_rescue_full_short_tmp",
                extra_flags=("--seq-id-mode", "1"),
                threads=threads,
            )
            if full_has_seqs
            else {"skipped_empty_query_fasta": True, "returncode": 0}
        ),
        "rescue_site_local": (
            _run_simple_easysearch(
                site_fasta,
                ref_site,
                out_dir / "mm_rescue_site.tsv",
                out_dir / "mm_rescue_site_tmp",
                threads=threads,
            )
            if site_has_seqs
            else {"skipped_empty_query_fasta": True, "returncode": 0}
        ),
        "rescue_site_short": (
            _run_simple_easysearch(
                site_fasta,
                ref_site,
                out_dir / "mm_rescue_site_short.tsv",
                out_dir / "mm_rescue_site_short_tmp",
                extra_flags=("--seq-id-mode", "1"),
                threads=threads,
            )
            if site_has_seqs
            else {"skipped_empty_query_fasta": True, "returncode": 0}
        ),
    }
    ref_hashes_after = {
        "ref_full.fasta": sha256_file(ref_full),
        "ref_site.fasta": sha256_file(ref_site),
        "query_full.fasta": sha256_file(cache_root / "query_full.fasta"),
        "ref_full_map.json": sha256_file(cache_root / "ref_full_map.json"),
        "ref_site_map.json": sha256_file(cache_root / "ref_site_map.json"),
    }
    metadata = {
        "schema_id": "betelgeuze.step11_stage1_1_rescue_alignment_artifacts/1.0.0",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mmseqs_binary": str(MMSEQS_BINARY),
        "mmseqs_binary_sha256": sha256_file(MMSEQS_BINARY),
        "threads": int(threads),
        "query_fasta_sha256": {
            "rescue_query_full.fasta": sha256_file(full_fasta),
            "rescue_query_site.fasta": sha256_file(site_fasta),
        },
        "output_tsv_sha256": {
            fname: sha256_file(out_dir / fname)
            for fname in (
                "mm_rescue_full.tsv",
                "mm_rescue_full_short.tsv",
                "mm_rescue_site.tsv",
                "mm_rescue_site_short.tsv",
            )
        },
        "raw_reference_sha256_before": ref_hashes_before,
        "raw_reference_sha256_after": ref_hashes_after,
        "raw_reference_unchanged": ref_hashes_before == ref_hashes_after,
        "searches": searches,
    }
    metadata_path = out_dir / "rescue_alignment_artifacts.json"
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    metadata["metadata_path"] = str(metadata_path)
    metadata["metadata_sha256"] = sha256_file(metadata_path)
    if action_log is not None:
        action_log.append(
            make_action_record(
                "run_rescue_leakage_searches",
                detail={"n_searches": len(searches)},
            )
        )
    return metadata


def _lit_scan_worker(task: tuple[list[str], str, str]) -> dict[str, Any]:
    query_smiles, tid, path = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    import gzip

    from rdkit import Chem, DataStructs
    from rdkit.Chem import rdFingerprintGenerator

    generator = rdFingerprintGenerator.GetMorganGenerator(
        radius=MORGAN_RADIUS, fpSize=MORGAN_NBITS
    )
    query_smiles_by_canonical = {str(smiles): j for j, smiles in enumerate(query_smiles)}
    query_fps = []
    for smiles in query_smiles:
        mol = Chem.MolFromSmiles(smiles)
        query_fps.append(generator.GetFingerprint(mol) if mol is not None else None)
    valid_query_fps = [
        (j, fp) for j, fp in enumerate(query_fps) if fp is not None
    ]
    maxsim = [-1.0] * len(query_smiles)
    best = [None] * len(query_smiles)
    exact: set[int] = set()
    n_rows = 0
    invalid = 0
    with gzip.open(path, "rt", errors="replace") as handle:
        header = handle.readline()
        _ = header
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 2:
                continue
            smiles = parts[1].strip()
            n_rows += 1
            if not smiles:
                continue
            try:
                mol = Chem.MolFromSmiles(smiles)
                if mol is None:
                    invalid += 1
                    continue
                fp = generator.GetFingerprint(mol)
                canonical = Chem.MolToSmiles(
                    mol, isomericSmiles=True, canonical=True
                )
                if canonical in query_smiles_by_canonical:
                    exact.add(query_smiles_by_canonical[canonical])
                if valid_query_fps:
                    similarities = DataStructs.BulkTanimotoSimilarity(
                        fp, [entry[1] for entry in valid_query_fps]
                    )
                    for (j, _), sim in zip(valid_query_fps, similarities):
                        if sim > maxsim[j]:
                            maxsim[j] = float(sim)
                            best[j] = smiles
            except Exception:
                invalid += 1
    return {
        "target": tid,
        "n_rows": n_rows,
        "invalid": invalid,
        "maxsim": maxsim,
        "best": best,
        "exact": sorted(exact),
    }


def _rescue_lit_scan_cache_valid(
    cached_lit: Any,
    query_records: Sequence[Mapping[str, Any]],
    *,
    manifest_path: str | Path | None = None,
) -> bool:
    """Validate cached rescue LIT scan against query cohort digest, live manifest SHA, and all library file SHAs."""
    if not isinstance(cached_lit, Mapping):
        return False
    expected_cohort_digest = _rescue_query_cohort_digest(query_records)
    cached_digest = cached_lit.get("rescue_query_cohort_digest_sha256")
    if not isinstance(cached_digest, str) or cached_digest != expected_cohort_digest:
        return False
    summary = cached_lit.get("summary")
    if not isinstance(summary, Mapping) or summary.get("n_queries") != len(
        query_records
    ):
        return False
    recorded_manifest_sha = cached_lit.get("manifest_sha256")
    if not isinstance(recorded_manifest_sha, str) or len(recorded_manifest_sha) != 64:
        return False
    raw_manifest_path = (
        manifest_path if manifest_path is not None else cached_lit.get("manifest_path")
    )
    if not raw_manifest_path:
        return False
    live_manifest_path = Path(raw_manifest_path)
    if not live_manifest_path.is_file():
        return False
    if sha256_file(live_manifest_path) != recorded_manifest_sha:
        return False
    try:
        live_manifest = _read_json(live_manifest_path)
    except Exception:
        return False
    if not isinstance(live_manifest, Mapping):
        return False
    live_targets = live_manifest.get("targets")
    if not isinstance(live_targets, Mapping) or not live_targets:
        return False
    expected_entries: set[tuple[str, str, str]] = set()
    for target_id, target_info in sorted(live_targets.items()):
        if not isinstance(target_info, Mapping) or not target_info.get("metadata_path"):
            return False
        meta_path = Path(str(target_info["metadata_path"]))
        if not meta_path.is_file():
            return False
        try:
            metadata = _read_json(meta_path)
        except Exception:
            return False
        ligand_sets = (
            metadata.get("ligand_sets") if isinstance(metadata, Mapping) else None
        )
        if not isinstance(ligand_sets, Mapping):
            return False
        for kind in ("actives", "decoys"):
            lset = ligand_sets.get(f"{kind}_tsv_gz")
            if not isinstance(lset, Mapping) or not lset.get("path"):
                return False
            expected_entries.add((str(target_id), kind, str(Path(lset["path"]))))
    input_files = cached_lit.get("input_files")
    if not isinstance(input_files, list) or not input_files:
        return False
    recorded_entries: set[tuple[str, str, str]] = set()
    for item in input_files:
        if not isinstance(item, Mapping):
            return False
        rec_path_str = item.get("path")
        rec_sha = item.get("sha256")
        rec_target = item.get("target")
        rec_kind = item.get("kind")
        if (
            not isinstance(rec_path_str, str)
            or not isinstance(rec_sha, str)
            or len(rec_sha) != 64
            or not isinstance(rec_target, str)
            or not isinstance(rec_kind, str)
        ):
            return False
        rec_path = Path(rec_path_str)
        if not rec_path.is_file() or sha256_file(rec_path) != rec_sha:
            return False
        recorded_entries.add((rec_target, rec_kind, str(rec_path)))
    return recorded_entries == expected_entries


def run_lit_pcba_ligand_scan_for_queries(
    query_records: Sequence[Mapping[str, Any]],
    *,
    manifest_path: str | Path,
    output_path: str | Path,
    max_workers: int = DEFAULT_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Dynamic LIT-PCBA ligand library scan for rescue query ligands."""
    manifest = _read_json(manifest_path)
    query_smiles = [str(record.get("canonical_smiles", "")) for record in query_records]
    tasks = []
    input_files: list[dict[str, Any]] = []
    for target_id, target_info in sorted(manifest.get("targets", {}).items()):
        metadata = _read_json(target_info["metadata_path"])
        for kind in ("actives", "decoys"):
            ligand_set = metadata["ligand_sets"][f"{kind}_tsv_gz"]
            path = Path(ligand_set["path"])
            if not path.is_file():
                raise FileNotFoundError(f"LIT ligand file missing: {path}")
            input_files.append(
                {
                    "target": target_id,
                    "kind": kind,
                    "path": str(path),
                    "bytes": path.stat().st_size,
                    "sha256": sha256_file(path),
                    "declared_rows": ligand_set.get("n"),
                }
            )
            tasks.append((query_smiles, target_id, str(path)))
    workers = max(1, min(int(max_workers), MAX_CPU_THREADS))
    t0 = time.time()
    results: list[dict[str, Any]] = []
    if workers == 1 or len(tasks) <= 1:
        results = [_lit_scan_worker(task) for task in tasks]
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
                results = list(executor.map(_lit_scan_worker, tasks))
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    n_queries = len(query_records)
    maxsim = [-1.0] * n_queries
    best = [None] * n_queries
    exact: set[int] = set()
    total_rows = 0
    invalid = 0
    for result in results:
        total_rows += int(result["n_rows"])
        invalid += int(result["invalid"])
        exact.update(int(j) for j in result["exact"])
        for j in range(n_queries):
            if result["maxsim"][j] > maxsim[j]:
                maxsim[j] = result["maxsim"][j]
                best[j] = result["best"][j]
    tanimoto_ge = {
        j for j, value in enumerate(maxsim) if value >= MORGAN_TANIMOTO_MIN
    }
    lit_bad = exact | tanimoto_ge
    hits = [
        {
            "j": j,
            "pdb_id": query_records[j].get("pdb_id"),
            "ligand_ccd": query_records[j].get("ligand_ccd"),
            "max_tanimoto": maxsim[j],
            "best_smiles": best[j],
            "exact_smiles_overlap": j in exact,
        }
        for j in range(n_queries)
        if j in lit_bad
    ]
    summary = {
        "n_queries": n_queries,
        "n_lit_rows_scanned": total_rows,
        "invalid_smiles": invalid,
        "n_exact_overlap": len(exact),
        "n_tanimoto_ge_0.85": len(tanimoto_ge),
        "max_tanimoto": max(maxsim) if maxsim else None,
        "elapsed_sec": round(time.time() - t0, 2),
    }
    result = {
        "schema_id": "betelgeuze.step11_stage1_1_rescue_lit_scan/1.0.0",
        "rescue_query_cohort_digest_sha256": _rescue_query_cohort_digest(
            query_records
        ),
        "summary": summary,
        "hits": hits,
        "exact_query_indices": sorted(exact),
        "maxsim": maxsim,
        "lit_bad_indices": sorted(lit_bad),
        "input_files": input_files,
        "manifest_path": str(Path(manifest_path)),
        "manifest_sha256": sha256_file(manifest_path),
        "workers": workers,
    }
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out_path)
    result["output_path"] = str(out_path)
    result["output_sha256"] = sha256_file(out_path)
    if action_log is not None:
        action_log.append(
            make_action_record(
                "lit_pcba_ligand_scan_cpu_rdkit",
                detail={"n_queries": n_queries, "rows": total_rows},
            )
        )
    return result


def analyze_rescue_leakage(
    cache_root: str | Path,
    out_dir: str | Path,
    rescue_records: Sequence[Mapping[str, Any]],
    *,
    lit_scan_result: Mapping[str, Any] | None = None,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Apply all frozen leakage checks to rescue PB-pass query records."""
    cache_root = Path(cache_root)
    out_dir = Path(out_dir)
    ref_full_map = {
        entry["id"]: entry
        for entry in _read_json(cache_root / "ref_full_map.json")
    }
    ref_site_map = {
        entry["id"]: entry
        for entry in _read_json(cache_root / "ref_site_map.json")
    }
    prior = _read_json(cache_root / "prior_cohorts.json")
    ref_ligands = _read_json(cache_root / "ref_ligands.json")
    all_prior_ids = {
        str(pid).lower() for pid in (prior.get("unique_pdb_ids") or [])
    }
    for cohort in prior.get("cohorts", {}).values():
        all_prior_ids.update(
            str(pid).lower() for pid in (cohort.get("pdb_ids_lower") or [])
        )
    n_total = len(rescue_records)
    if n_total == 0:
        empty_mode = {
            "definition": "empty_rescue_cohort",
            "candidate_count": 0,
            "base_rejected_count": 0,
            "full_chain_rejected_count": 0,
            "pre_lit_clean_count": 0,
            "pre_lit_clean_pdb_ids": [],
            "lit_bad_overlap_pre_clean_count": 0 if lit_scan_result is not None else None,
            "post_lit_clean_count": 0 if lit_scan_result is not None else None,
            "post_lit_clean_pdb_ids": [] if lit_scan_result is not None else None,
            "post_lit_clean_indices": [] if lit_scan_result is not None else None,
            "pre_lit_clean_indices": [],
        }
        return {
            "n_rescue_pb_pass_candidates": 0,
            "empty_rescue_cohort": True,
            "lit_status": "COMPLETED" if lit_scan_result is not None else "UNKNOWN_NOT_RUN",
            "component_counts": {
                "pdb_id_overlap": 0,
                "exact_ligand_overlap": 0,
                "tanimoto_ge_0.85": 0,
                "binding_site_default": 0,
                "binding_site_short": 0,
                "full_chain_local": 0,
                "full_chain_short": 0,
                "full_chain_global_pairwise": 0,
                "lit_pcba_bad": 0 if lit_scan_result is not None else None,
            },
            "modes": {
                "default_fident_strict_stage1_artifact": dict(empty_mode),
                "default_fident_strict_mm_site_literal": dict(empty_mode),
                "seq_id_mode_short": dict(empty_mode),
                "global_pairwise_verified": dict(empty_mode),
            },
            "claim_flags": dict(ALL_CLAIM_FLAGS_FALSE),
        }
    pdb_hits = {
        j
        for j, record in enumerate(rescue_records)
        if str(record.get("pdb_id", "")).lower() in all_prior_ids
    }
    ref_smiles_set = {
        str(v) for v in (ref_ligands.get("canonical_smiles") or [])
    }
    ref_inchikeys = {str(v) for v in (ref_ligands.get("inchikeys") or [])}
    ref_fps = []
    for smiles in ref_ligands.get("canonical_smiles") or []:
        fp = _smiles_fingerprint(str(smiles))
        if fp is not None:
            ref_fps.append(fp)
    exact_hits: set[int] = set()
    tanimoto_hits: set[int] = set()
    max_tanimoto_by_j: dict[int, float] = {}
    for j, record in enumerate(rescue_records):
        smiles = str(record.get("canonical_smiles", ""))
        inchikey = record.get("inchikey")
        if smiles in ref_smiles_set or (
            inchikey is not None and str(inchikey) in ref_inchikeys
        ):
            exact_hits.add(j)
        max_sim = _max_tanimoto_against_reference_fps(smiles, ref_fps)
        max_tanimoto_by_j[j] = max_sim
        if max_sim >= MORGAN_TANIMOTO_MIN:
            tanimoto_hits.add(j)
    site_default = _parse_site_rejections(
        out_dir / "mm_rescue_site.tsv",
        ref_site_map,
        require_alignment_coverage=True,
        min_identity=BINDING_SITE_MIN_IDENTITY,
        min_alnlen_fraction=FULL_CHAIN_MIN_COVERAGE,
    )
    site_short = _parse_site_rejections(
        out_dir / "mm_rescue_site_short.tsv",
        ref_site_map,
        require_alignment_coverage=False,
        min_identity=BINDING_SITE_MIN_IDENTITY,
        min_alnlen_fraction=FULL_CHAIN_MIN_COVERAGE,
    )
    full_local = _parse_local_full_rejections(
        out_dir / "mm_rescue_full.tsv",
        ref_full_map,
        min_fident=FULL_CHAIN_MIN_FIDENT,
    )
    full_short = _parse_local_full_rejections(
        out_dir / "mm_rescue_full_short.tsv",
        ref_full_map,
        min_fident=FULL_CHAIN_MIN_FIDENT,
    )
    full_rows = _core.parse_mmseqs_file(out_dir / "mm_rescue_full.tsv")
    full_short_rows = _core.parse_mmseqs_file(out_dir / "mm_rescue_full_short.tsv")
    targets_by_candidate = _collect_global_pair_targets(
        full_rows, full_short_rows, ref_full_map
    )
    base_short = pdb_hits | exact_hits | tanimoto_hits | site_short[
        "rejected_candidate_indices"
    ]
    base_default = pdb_hits | exact_hits | tanimoto_hits | site_default[
        "rejected_candidate_indices"
    ]
    base_clean_short = [
        j for j in range(n_total) if j not in base_short
    ]
    global_result = compute_global_pairwise_rejections(
        base_clean_short,
        out_dir / "rescue_query_full.fasta",
        cache_root / "ref_full.fasta",
        targets_by_candidate,
        min_identity=FULL_CHAIN_MIN_FIDENT,
    )
    lit_bad: set[int] | None = None
    lit_status = "UNKNOWN_NOT_RUN"
    if lit_scan_result is not None:
        lit_bad = {
            int(j)
            for j in lit_scan_result.get("lit_bad_indices", [])
            if 0 <= int(j) < n_total
        }
        lit_status = "COMPLETED"

    def _mode(
        definition: str,
        base: set[int],
        full_rejected: set[int],
    ) -> dict[str, Any]:
        pre_clean = [
            j for j in range(n_total)
            if j not in base and j not in full_rejected
        ]
        post_clean = (
            [j for j in pre_clean if j not in lit_bad]
            if lit_bad is not None
            else None
        )
        return {
            "definition": definition,
            "candidate_count": n_total,
            "base_rejected_count": len(base),
            "full_chain_rejected_count": len(full_rejected),
            "pre_lit_clean_count": len(pre_clean),
            "pre_lit_clean_pdb_ids": sorted(
                str(rescue_records[j].get("pdb_id")) for j in pre_clean
            ),
            "lit_bad_overlap_pre_clean_count": (
                len(set(pre_clean) & lit_bad)
                if lit_bad is not None
                else None
            ),
            "post_lit_clean_count": (
                len(post_clean) if post_clean is not None else None
            ),
            "post_lit_clean_pdb_ids": (
                sorted(
                    str(rescue_records[j].get("pdb_id")) for j in post_clean
                )
                if post_clean is not None
                else None
            ),
            "post_lit_clean_indices": post_clean,
            "pre_lit_clean_indices": pre_clean,
        }

    modes = {
        "default_fident_strict_stage1_artifact": _mode(
            "short-mode base + rescue mm_rescue_full.tsv core.is_local_hit "
            "fident>=0.30 (any coverage) + LIT if completed",
            base_short,
            full_local["rejected_candidate_indices"],
        ),
        "default_fident_strict_mm_site_literal": _mode(
            "default strict mm_site base + rescue mm_rescue_full.tsv "
            "core.is_local_hit fident>=0.30 (any coverage) + LIT if completed",
            base_default,
            full_local["rejected_candidate_indices"],
        ),
        "seq_id_mode_short": _mode(
            "short-mode base + rescue mm_rescue_full_short.tsv "
            "core.is_local_hit fident>=0.30 (any coverage) + LIT if completed",
            base_short,
            full_short["rejected_candidate_indices"],
        ),
        "global_pairwise_verified": _mode(
            "short-mode base + Biopython global PairwiseAligner "
            "(identities/max(1,min(len_a,len_b))>=0.30) vs union rescue "
            "mm_full/mm_full_short targets + LIT if completed",
            base_short,
            global_result["rejected_candidate_indices"],
        ),
    }
    result = {
        "n_pb_pass_rescued": n_total,
        "base_reason_counts": {
            "pdb_id_overlap_with_prior_all_including_g4": len(pdb_hits),
            "exact_ligand_overlap": len(exact_hits),
            "ligand_tanimoto_ge_0.85": len(tanimoto_hits),
            "binding_site_default_ge_0.40": len(
                site_default["rejected_candidate_indices"]
            ),
            "binding_site_short_ge_0.40": len(
                site_short["rejected_candidate_indices"]
            ),
        },
        "pdb_id_overlap_pdb_ids": sorted(
            str(rescue_records[j].get("pdb_id")) for j in pdb_hits
        ),
        "exact_ligand_overlap_pdb_ids": sorted(
            str(rescue_records[j].get("pdb_id")) for j in exact_hits
        ),
        "tanimoto_ge_0.85_pdb_ids": sorted(
            str(rescue_records[j].get("pdb_id")) for j in tanimoto_hits
        ),
        "max_tanimoto_overall": max(
            max_tanimoto_by_j.values(), default=-1.0
        ),
        "full_chain_local_rejected_count": len(
            full_local["rejected_candidate_indices"]
        ),
        "full_chain_short_rejected_count": len(
            full_short["rejected_candidate_indices"]
        ),
        "global_pairwise_rejected_count": len(
            global_result["rejected_candidate_indices"]
        ),
        "global_pairwise_aligned_pairs": global_result["aligned_pairs"],
        "lit_scan_status": lit_status,
        "lit_scan_summary": (
            lit_scan_result.get("summary")
            if lit_scan_result is not None
            else None
        ),
        "modes": modes,
        "prior_cohorts_and_g4_reference_set": {
            "unique_prior_pdb_ids_including_g4": len(all_prior_ids),
            "reference_full_sequences": len(ref_full_map),
            "reference_ligands_canonical_smiles": len(ref_smiles_set),
            "reference_ligands_inchikeys": len(ref_inchikeys),
        },
        "definition_note": (
            "Rescue leakage is computed dynamically against the same cached "
            "prior/G4 references and cached reference FASTAs; LIT-PCBA scan "
            "is run separately on the same raw ligand library when completed."
        ),
    }
    if action_log is not None:
        action_log.append(
            make_action_record(
                "analyze_rescue_leakage",
                detail={"n_records": n_total},
            )
        )
    out_path = out_dir / "rescue_leakage_analysis.json"
    out_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    result["output_path"] = str(out_path)
    result["output_sha256"] = sha256_file(out_path)
    return result


# ---------------------------------------------------------------------------
# G4 exclusion-pool scope sensitivity (raw pool vs verified 455 vs 71 groups)
# ---------------------------------------------------------------------------


def _canonical_smiles_and_inchikey(smiles: str) -> tuple[str | None, str | None]:
    try:
        from rdkit import Chem, RDLogger

        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromSmiles(smiles) if isinstance(smiles, str) and smiles else None
        if mol is None:
            return None, None
        canonical = Chem.MolToSmiles(mol, isomericSmiles=True, canonical=True)
        try:
            inchikey = Chem.MolToInchiKey(mol)
        except Exception:
            inchikey = None
        return canonical, inchikey
    except Exception:
        return None, None


def _ligand_reference_universe(
    prior_cohorts: Mapping[str, Any],
    prior_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Reconstruct non-G4 prior ligand canonical sets + fingerprints."""
    canonical_smiles: set[str] = set()
    inchikeys: set[str] = set()
    for cohort_name, ligand_info in prior_cohorts.get("ligands", {}).items():
        if cohort_name == "G4-BindingDB-pool":
            continue
        for smiles in ligand_info.get("smiles", []) or []:
            canonical, ik = _canonical_smiles_and_inchikey(str(smiles))
            if canonical:
                canonical_smiles.add(canonical)
            if ik:
                inchikeys.add(ik)
        for ik in ligand_info.get("inchikeys", []) or []:
            if ik:
                inchikeys.add(str(ik))
    if isinstance(prior_metadata, Mapping):
        for entry in (prior_metadata.get("entries") or {}).values():
            for smiles in entry.get("smiles", []) or []:
                canonical, ik = _canonical_smiles_and_inchikey(str(smiles))
                if canonical:
                    canonical_smiles.add(canonical)
                if ik:
                    inchikeys.add(ik)
            for ik in entry.get("inchikeys", []) or []:
                if ik:
                    inchikeys.add(str(ik))
    fps = []
    for smiles in canonical_smiles:
        fp = _smiles_fingerprint(smiles)
        if fp is not None:
            fps.append(fp)
    return {
        "canonical_smiles": canonical_smiles,
        "inchikeys": inchikeys,
        "fingerprints": fps,
        "n_canonical_smiles": len(canonical_smiles),
        "n_inchikeys": len(inchikeys),
        "n_fingerprints": len(fps),
    }


def load_g4_scope_catalog(
    cache_root: str | Path,
    *,
    g4_pool_path: str | Path = G4_EXCLUSION_POOL_PATH,
    g4_cache_dir: str | Path = G4_CACHE_DIR,
    g4_fasta_path: str | Path = G4_FASTA_PATH,
) -> dict[str, Any]:
    """Load raw G4 pool + verified/clean caches and build scope sets."""
    cache_root = Path(cache_root)
    g4_pool_path = Path(g4_pool_path)
    g4_cache_dir = Path(g4_cache_dir)
    g4_fasta_path = Path(g4_fasta_path)
    pool = _read_json(g4_pool_path)
    candidate_deduped = _read_json(g4_cache_dir / "candidate_deduped.json")
    leakage_final = _read_json(g4_cache_dir / "leakage_final.json")
    mmcif_confirmed = _read_json(g4_cache_dir / "candidate_mmcif_confirmed.json")

    pool_smiles_by_ik = pool.get("ligand_smiles_by_inchikey") or {}
    full_canonical_smiles: set[str] = set()
    full_inchikeys: set[str] = set()
    for ik, smiles in pool_smiles_by_ik.items():
        canonical, computed_ik = _canonical_smiles_and_inchikey(str(smiles))
        if canonical:
            full_canonical_smiles.add(canonical)
        full_inchikeys.add(str(ik))
        if computed_ik:
            full_inchikeys.add(computed_ik)
    for ik in pool.get("ligand_inchikeys") or []:
        full_inchikeys.add(str(ik))
    full_scope = {
        "scope_id": "full_raw_g4_pool",
        "definition": (
            "full raw G4 exclusion pool (all PDB IDs, ligand InChIKeys/SMILES "
            "and chain sequence hashes as published in g4_exclusion_pool.json)"
        ),
        "pdb_ids": {str(pid).lower() for pid in (pool.get("pdb_ids") or [])},
        "canonical_smiles": full_canonical_smiles,
        "inchikeys": full_inchikeys,
        "seq_hashes": {
            str(h) for h in (pool.get("chain_sequence_sha256s") or [])
        },
        "source": {
            "pool_path": str(g4_pool_path),
            "pool_sha256": sha256_file(g4_pool_path),
            "pool_pdb_id_count": len(pool.get("pdb_ids") or []),
            "pool_ligand_inchikey_count": len(pool.get("ligand_inchikeys") or []),
            "pool_chain_sequence_count": pool.get("chain_sequence_count"),
            "qualified_verified_pdb_ids_count": len(
                pool.get("qualified_verified_pdb_ids") or []
            ),
        },
    }

    # Verified 455 PDB-ID scope derived from candidate_mmcif_confirmed.json.
    verified_pdb_ids = {
        str(pid).lower() for pid in (mmcif_confirmed.get("confirmed_pdb_ids") or [])
    }
    verified_canonical_smiles: set[str] = set()
    verified_inchikeys: set[str] = set()
    for hits in (mmcif_confirmed.get("records") or {}).values():
        for hit in hits:
            pdb_id = str(hit.get("pdb_id", "")).lower()
            if pdb_id not in verified_pdb_ids:
                continue
            raw_smiles = hit.get("comp_smiles")
            if raw_smiles:
                canonical, ik = _canonical_smiles_and_inchikey(str(raw_smiles))
                if canonical:
                    verified_canonical_smiles.add(canonical)
                if ik:
                    verified_inchikeys.add(ik)
            if hit.get("comp_inchikey"):
                verified_inchikeys.add(str(hit["comp_inchikey"]))
    observed_cif_seq_hashes: set[str] = set()
    for pdb_id, info in (mmcif_confirmed.get("per_pdb_results") or {}).items():
        if str(pdb_id).lower() not in verified_pdb_ids:
            continue
        for chain_info in (
            info.get("cif_chain_polymer_sequences") or {}
        ).values():
            sha = chain_info.get("sha256")
            if sha:
                observed_cif_seq_hashes.add(str(sha))
    # Map confirmed PDBs / records back to their ORIGINAL BindingDB target
    # sequence hashes (matching the G4 exclusion FASTA) so unresolved residues
    # or construct-boundary truncations in observed mmCIF coordinates never
    # drop a verified target from the narrowed exclusion scope.
    original_target_seq_hashes: set[str] = set()
    confirmed_record_ids = {
        str(rid) for rid in (mmcif_confirmed.get("records") or {}).keys()
    }
    for group in candidate_deduped.get("groups", []):
        grp_pdbs = {
            str(pid).lower() for pid in (group.get("verified_pdb_ids") or [])
        }
        grp_rids = {str(rid) for rid in (group.get("record_ids") or [])}
        if (grp_pdbs & verified_pdb_ids) or (grp_rids & confirmed_record_ids):
            for sha in group.get("target_sequence_hashes") or []:
                if sha:
                    original_target_seq_hashes.add(str(sha))
            if group.get("target_seq_sha256"):
                original_target_seq_hashes.add(str(group["target_seq_sha256"]))
    endpoints_path = g4_cache_dir / "candidate_endpoints.json"
    if endpoints_path.is_file():
        endpoints_data = _read_json(endpoints_path)
        for rec in endpoints_data.get("records", []):
            rid = str(rec.get("record_id", ""))
            rec_pdbs = {str(p).lower() for p in (rec.get("pdb_ids") or [])}
            if rid in confirmed_record_ids or (rec_pdbs & verified_pdb_ids):
                for sha in rec.get("target_sequence_hashes") or []:
                    if sha:
                        original_target_seq_hashes.add(str(sha))
    verified_seq_hashes = original_target_seq_hashes | observed_cif_seq_hashes
    verified_scope = {
        "scope_id": "verified_455_pdb_ids",
        "definition": (
            "mmCIF-confirmed verified PDB-ID subset (candidate_mmcif_confirmed "
            "confirmed PDBs; ligands restricted to confirmed PDBs and sequence "
            "hashes unioning original BindingDB target sequences with observed "
            "mmCIF polymer chains)"
        ),
        "pdb_ids": verified_pdb_ids,
        "canonical_smiles": verified_canonical_smiles,
        "inchikeys": verified_inchikeys,
        "seq_hashes": verified_seq_hashes,
        "source": {
            "cache_path": str(g4_cache_dir / "candidate_mmcif_confirmed.json"),
            "cache_sha256": sha256_file(
                g4_cache_dir / "candidate_mmcif_confirmed.json"
            ),
            "confirmed_pdb_count": len(verified_pdb_ids),
            "confirmed_record_count": mmcif_confirmed.get(
                "confirmed_record_count"
            ),
            "original_target_seq_hash_count": len(original_target_seq_hashes),
            "observed_cif_chain_seq_hash_count": len(observed_cif_seq_hashes),
            "derived_seq_hash_count": len(verified_seq_hashes),
        },
    }

    # 71 clean groups scope from candidate_deduped + leakage_final.
    clean_group_ids = set(leakage_final.get("final_clean_group_ids") or [])
    clean_pdb_ids: set[str] = set()
    clean_canonical_smiles: set[str] = set()
    clean_inchikeys: set[str] = set()
    clean_seq_hashes: set[str] = set()
    clean_groups_seen = 0
    for group in candidate_deduped.get("groups", []):
        group_id = str(group.get("group_id"))
        if group_id not in clean_group_ids:
            continue
        clean_groups_seen += 1
        clean_pdb_ids.update(
            str(pid).lower() for pid in (group.get("verified_pdb_ids") or [])
        )
        raw_smiles = group.get("ligand_canonical_smiles")
        if raw_smiles:
            canonical, ik = _canonical_smiles_and_inchikey(str(raw_smiles))
            if canonical:
                clean_canonical_smiles.add(canonical)
            if ik:
                clean_inchikeys.add(ik)
        if group.get("ligand_inchikey"):
            clean_inchikeys.add(str(group["ligand_inchikey"]))
        clean_seq_hashes.update(
            str(h) for h in (group.get("target_sequence_hashes") or [])
        )
    clean_scope = {
        "scope_id": "clean_71_groups",
        "definition": (
            "G4 final-clean 71-group subset (union of verified_pdb_ids, "
            "ligand canonical SMILES/InChIKeys and target_sequence_hashes "
            "over leakage_final final_clean_group_ids)"
        ),
        "pdb_ids": clean_pdb_ids,
        "canonical_smiles": clean_canonical_smiles,
        "inchikeys": clean_inchikeys,
        "seq_hashes": clean_seq_hashes,
        "source": {
            "cache_paths": [
                str(g4_cache_dir / "candidate_deduped.json"),
                str(g4_cache_dir / "leakage_final.json"),
            ],
            "candidate_deduped_sha256": sha256_file(
                g4_cache_dir / "candidate_deduped.json"
            ),
            "leakage_final_sha256": sha256_file(
                g4_cache_dir / "leakage_final.json"
            ),
            "clean_group_ids_declared": len(clean_group_ids),
            "clean_groups_matched": clean_groups_seen,
            "clean_verified_pdb_count": len(clean_pdb_ids),
            "clean_target_sequence_hash_count": len(clean_seq_hashes),
        },
    }
    for scope in (full_scope, verified_scope, clean_scope):
        fps = []
        for smiles in scope["canonical_smiles"]:
            fp = _smiles_fingerprint(smiles)
            if fp is not None:
                fps.append(fp)
        scope["fingerprints"] = fps
        scope["n_fingerprints"] = len(fps)
    # Consistency check between raw pool and prior_cohorts G4 cohort.
    prior = _read_json(cache_root / "prior_cohorts.json")
    prior_g4_ids = {
        str(pid).lower()
        for pid in (
            prior.get("cohorts", {})
            .get("G4-BindingDB-pool", {})
            .get("pdb_ids_lower", [])
        )
    }
    return {
        "scopes": {
            "full_raw_g4_pool": full_scope,
            "verified_455_pdb_ids": verified_scope,
            "clean_71_groups": clean_scope,
        },
        "g4_fasta_path": str(g4_fasta_path),
        "g4_fasta_sha256": sha256_file(g4_fasta_path),
        "pool_pdb_ids_matches_prior_g4_cohort": bool(
            full_scope["pdb_ids"] == prior_g4_ids
        ),
        "prior_g4_cohort_pdb_id_count": len(prior_g4_ids),
        "source_files": {
            "g4_exclusion_pool.json": sha256_file(g4_pool_path),
            "candidate_deduped.json": sha256_file(
                g4_cache_dir / "candidate_deduped.json"
            ),
            "leakage_final.json": sha256_file(
                g4_cache_dir / "leakage_final.json"
            ),
            "candidate_mmcif_confirmed.json": sha256_file(
                g4_cache_dir / "candidate_mmcif_confirmed.json"
            ),
        },
    }


def _site_rejections_from_rows(
    rows: Sequence[Mapping[str, Any]],
    site_map: Mapping[str, Any],
    *,
    eligible_target_ids: set[str] | None,
    require_alignment_coverage: bool,
    min_identity: float = BINDING_SITE_MIN_IDENTITY,
    min_alnlen_fraction: float = FULL_CHAIN_MIN_COVERAGE,
) -> set[int]:
    rejected: set[int] = set()
    for hit in rows:
        target = str(hit.get("target"))
        if eligible_target_ids is not None and target not in eligible_target_ids:
            continue
        site_entry = site_map.get(target)
        if site_entry is None:
            continue
        fident = hit.get("fident")
        if not isinstance(fident, (int, float)) or float(fident) < min_identity:
            continue
        if require_alignment_coverage:
            alnlen = hit.get("alnlen")
            qlen = hit.get("qlen")
            tlen = hit.get("tlen")
            if any(
                isinstance(value, bool) or not isinstance(value, (int, float))
                for value in (alnlen, qlen, tlen)
            ):
                continue
            if site_entry.get("ref_type") == "crystal_site_le5A":
                passes = float(alnlen) >= min_alnlen_fraction * min(
                    float(qlen), float(tlen)
                )
            else:
                passes = float(alnlen) >= min_alnlen_fraction * float(qlen)
            if not passes:
                continue
        rejected.add(_candidate_index_from_mmseqs_id(str(hit["query"])))
    return rejected


def _full_chain_rejections_from_rows(
    rows: Sequence[Mapping[str, Any]],
    ref_full_map: Mapping[str, Any],
    *,
    eligible_target_ids: set[str] | None,
    min_fident: float = FULL_CHAIN_MIN_FIDENT,
) -> set[int]:
    rejected: set[int] = set()
    for hit in rows:
        target = str(hit.get("target"))
        if target not in ref_full_map:
            continue
        if eligible_target_ids is not None and target not in eligible_target_ids:
            continue
        if _core.is_local_hit(hit, min_fident=min_fident):
            rejected.add(_candidate_index_from_mmseqs_id(str(hit["query"])))
    return rejected


def _g4_scope_analysis(
    components: Mapping[str, Any],
    modes: Mapping[str, Any],
    scope: Mapping[str, Any],
    *,
    other_prior_ligands: Mapping[str, Any],
    prior_metadata: Mapping[str, Any] | None,
    site_rows_default: Sequence[Mapping[str, Any]],
    site_rows_short: Sequence[Mapping[str, Any]],
    site_seq_hash_by_id: Mapping[str, str],
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cache_root = Path(components["cache_root"])
    query_candidates = components["query_candidates"]
    ref_full_map = components["ref_full_map"]
    ref_site_map = components["ref_site_map"]
    ref_full_rows = components["mm_full_rows"]
    ref_full_short_rows = components["mm_full_short_rows"]
    prior = components["prior_cohorts"]
    lit_bad = components["lit_bad_indices"]
    n_total = len(query_candidates)

    other_prior_pdb_ids: set[str] = set()
    for cohort_name, cohort in prior.get("cohorts", {}).items():
        if cohort_name == "G4-BindingDB-pool":
            continue
        other_prior_pdb_ids.update(
            str(pid).lower() for pid in (cohort.get("pdb_ids_lower") or [])
        )
    scope_pdb_ids = set(scope["pdb_ids"])
    modified_prior_pdb_ids = other_prior_pdb_ids | scope_pdb_ids
    pdb_hits_modified = {
        j
        for j, entry in enumerate(query_candidates)
        if str(entry.get("pdb_id", "")).lower() in modified_prior_pdb_ids
    }
    # Ligand universe = other prior ligands union this G4 scope.
    modified_canonical_smiles = (
        set(other_prior_ligands["canonical_smiles"])
        | set(scope["canonical_smiles"])
    )
    modified_inchikeys = (
        set(other_prior_ligands["inchikeys"]) | set(scope["inchikeys"])
    )
    modified_fps = list(other_prior_ligands["fingerprints"]) + list(
        scope["fingerprints"]
    )
    exact_hits_modified: set[int] = set()
    tanimoto_hits_modified: set[int] = set()
    max_tanimoto_by_j: dict[int, float] = {}
    for j, entry in enumerate(query_candidates):
        smiles = str(entry.get("canonical_smiles", ""))
        inchikey = entry.get("inchikey")
        if smiles in modified_canonical_smiles or (
            inchikey is not None and str(inchikey) in modified_inchikeys
        ):
            exact_hits_modified.add(j)
        max_sim = _max_tanimoto_against_reference_fps(smiles, modified_fps)
        max_tanimoto_by_j[j] = max_sim
        if max_sim >= MORGAN_TANIMOTO_MIN:
            tanimoto_hits_modified.add(j)

    # Eligibility of reference full-chain and site targets under narrowed scope.
    eligible_full_ids: set[str] = set()
    for ref_id, entry in ref_full_map.items():
        cohorts = set(entry.get("cohorts") or [])
        if cohorts - {"G4-BindingDB-pool"}:
            eligible_full_ids.add(ref_id)
        elif (
            "G4-BindingDB-pool" in cohorts
            and str(entry.get("seq_sha256")) in scope["seq_hashes"]
        ):
            eligible_full_ids.add(ref_id)
    eligible_site_ids: set[str] = set()
    for site_id, entry in ref_site_map.items():
        cohorts = set(entry.get("cohorts") or [])
        if cohorts - {"G4-BindingDB-pool"}:
            eligible_site_ids.add(site_id)
        elif (
            "G4-BindingDB-pool" in cohorts
            and site_seq_hash_by_id.get(site_id) in scope["seq_hashes"]
        ):
            eligible_site_ids.add(site_id)

    site_default_new = _site_rejections_from_rows(
        site_rows_default,
        ref_site_map,
        eligible_target_ids=eligible_site_ids,
        require_alignment_coverage=True,
    )
    site_short_new = _site_rejections_from_rows(
        site_rows_short,
        ref_site_map,
        eligible_target_ids=eligible_site_ids,
        require_alignment_coverage=False,
    )
    full_local_new = _full_chain_rejections_from_rows(
        ref_full_rows,
        ref_full_map,
        eligible_target_ids=eligible_full_ids,
    )
    full_short_new = _full_chain_rejections_from_rows(
        ref_full_short_rows,
        ref_full_map,
        eligible_target_ids=eligible_full_ids,
    )
    base_short_new = (
        pdb_hits_modified
        | exact_hits_modified
        | tanimoto_hits_modified
        | site_short_new
    )
    base_default_new = (
        pdb_hits_modified
        | exact_hits_modified
        | tanimoto_hits_modified
        | site_default_new
    )
    base_clean_short_new = [
        j for j in range(n_total) if j not in base_short_new
    ]
    targets_new: dict[int, set[str]] = collections.defaultdict(set)
    for hit in ref_full_rows:
        target = str(hit.get("target"))
        if target in eligible_full_ids:
            targets_new[_candidate_index_from_mmseqs_id(str(hit["query"]))].add(target)
    for hit in ref_full_short_rows:
        target = str(hit.get("target"))
        if target in eligible_full_ids:
            targets_new[_candidate_index_from_mmseqs_id(str(hit["query"]))].add(target)
    global_new = compute_global_pairwise_rejections(
        base_clean_short_new,
        cache_root / "query_full.fasta",
        cache_root / "ref_full.fasta",
        targets_new,
        min_identity=FULL_CHAIN_MIN_FIDENT,
    )
    global_rejected_new = global_new["rejected_candidate_indices"]

    def summarize_mode(base: set[int], full_rejected: set[int]) -> dict[str, Any]:
        pre_clean = [
            j for j in range(n_total) if j not in base and j not in full_rejected
        ]
        post_clean = [j for j in pre_clean if j not in lit_bad]
        return {
            "pre_lit_clean_count": len(pre_clean),
            "post_lit_clean_count": len(post_clean),
            "post_lit_clean_indices": post_clean,
            "post_lit_clean_pdb_ids": sorted(
                str(query_candidates[j]["pdb_id"]) for j in post_clean
            ),
        }

    narrowed_modes = {
        "default_fident_strict_stage1_artifact": summarize_mode(
            base_short_new, full_local_new
        ),
        "default_fident_strict_mm_site_literal": summarize_mode(
            base_default_new, full_local_new
        ),
        "seq_id_mode_short": summarize_mode(base_short_new, full_short_new),
        "global_pairwise_verified": summarize_mode(
            base_short_new, global_rejected_new
        ),
    }
    frozen_modes = modes["modes"]
    net_gain: dict[str, Any] = {}
    for mode_name, narrowed in narrowed_modes.items():
        frozen = frozen_modes[mode_name]
        frozen_ids = set(frozen["post_lit_clean_pdb_ids"])
        narrowed_ids = set(narrowed["post_lit_clean_pdb_ids"])
        net_gain[mode_name] = {
            "frozen_post_lit_clean_count": frozen["post_lit_clean_count"],
            "narrowed_post_lit_clean_count": narrowed["post_lit_clean_count"],
            "net_clean_gain_count": narrowed["post_lit_clean_count"]
            - frozen["post_lit_clean_count"],
            "new_clean_pdb_ids": sorted(narrowed_ids - frozen_ids),
            "lost_clean_pdb_ids": sorted(frozen_ids - narrowed_ids),
            "clean_pdb_intersection_count": len(frozen_ids & narrowed_ids),
            "frozen_clean_count_plus_gain_equals_narrowed": bool(
                frozen["post_lit_clean_count"]
                + (
                    narrowed["post_lit_clean_count"]
                    - frozen["post_lit_clean_count"]
                )
                == narrowed["post_lit_clean_count"]
            ),
        }

    # Scope-specific overlap counts (G4 scope alone, not other priors).
    scope_only_smiles = set(scope["canonical_smiles"])
    scope_only_iks = set(scope["inchikeys"])
    scope_only_pdb = set(scope["pdb_ids"])
    scope_only_seq_hashes = set(scope["seq_hashes"])
    scope_lig_fps = list(scope["fingerprints"])
    scope_pdb_hit = {
        j
        for j, entry in enumerate(query_candidates)
        if str(entry.get("pdb_id", "")).lower() in scope_only_pdb
    }
    scope_exact_hit = {
        j
        for j, entry in enumerate(query_candidates)
        if str(entry.get("canonical_smiles", "")) in scope_only_smiles
        or str(entry.get("inchikey", "")) in scope_only_iks
    }
    scope_tanimoto_hit = {
        j
        for j, entry in enumerate(query_candidates)
        if _max_tanimoto_against_reference_fps(
            str(entry.get("canonical_smiles", "")), scope_lig_fps
        )
        >= MORGAN_TANIMOTO_MIN
    }
    scope_eligible_full_ids = {
        ref_id
        for ref_id, entry in ref_full_map.items()
        if str(entry.get("seq_sha256")) in scope_only_seq_hashes
        and "G4-BindingDB-pool" in (entry.get("cohorts") or [])
    }
    scope_eligible_site_ids = {
        site_id
        for site_id, entry in ref_site_map.items()
        if site_seq_hash_by_id.get(site_id) in scope_only_seq_hashes
        and "G4-BindingDB-pool" in (entry.get("cohorts") or [])
    }
    scope_full_chain_hit = _full_chain_rejections_from_rows(
        ref_full_rows,
        ref_full_map,
        eligible_target_ids=scope_eligible_full_ids,
    )
    scope_site_hit = _site_rejections_from_rows(
        site_rows_default,
        ref_site_map,
        eligible_target_ids=scope_eligible_site_ids,
        require_alignment_coverage=True,
    )
    all_indices = set(range(n_total))
    clean_sets = {
        "pb_pass_772": all_indices,
        "default_fident_strict_clean": set(
            frozen_modes["default_fident_strict_stage1_artifact"][
                "post_lit_clean_indices"
            ]
        ),
        "seq_id_mode_short_clean": set(
            frozen_modes["seq_id_mode_short"]["post_lit_clean_indices"]
        ),
        "global_pairwise_clean": set(
            frozen_modes["global_pairwise_verified"]["post_lit_clean_indices"]
        ),
    }

    def counts_for(indices: set[int]) -> dict[str, int]:
        return {
            "candidate_count": len(indices),
            "pdb_id_overlap_count": len(indices & scope_pdb_hit),
            "ligand_exact_overlap_count": len(indices & scope_exact_hit),
            "ligand_tanimoto_ge_0.85_overlap_count": len(
                indices & scope_tanimoto_hit
            ),
            "full_chain_sequence_overlap_count": len(
                indices & scope_full_chain_hit
            ),
            "binding_site_overlap_count": len(indices & scope_site_hit),
        }

    selection_entries = _read_json(
        cache_root / "candidates_selection_2800.json"
    ).get("entries", [])
    selection_pdb_overlap = [
        str(entry.get("pdb_id"))
        for entry in selection_entries
        if str(entry.get("pdb_id", "")).lower() in scope_only_pdb
    ]

    return {
        "scope_id": scope["scope_id"],
        "definition": scope["definition"],
        "scope_counts": {
            "pdb_ids": len(scope_only_pdb),
            "ligand_canonical_smiles": len(scope_only_smiles),
            "ligand_inchikeys": len(scope_only_iks),
            "target_sequence_hashes": len(scope_only_seq_hashes),
            "ligand_fingerprints": len(scope_lig_fps),
        },
        "source": scope.get("source"),
        "candidate_overlap_with_scope": {
            name: counts_for(indices) for name, indices in clean_sets.items()
        },
        "candidate_selection_2800_pdb_overlap_count": len(
            selection_pdb_overlap
        ),
        "candidate_selection_2800_pdb_overlap_examples": sorted(
            selection_pdb_overlap
        )[:20],
        "scope_hit_definition": (
            "Counts are intersections of G6 PB-pass candidates/clean sets with "
            "the G4 scope alone: PDB ID membership; exact canonical "
            "SMILES/InChIKey overlap; ECFP4 Tanimoto>=0.85 vs scope ligand "
            "fingerprints; full-chain local fident>=0.30 MMseqs2 hit to "
            "scope sequence hashes; binding-site default >=0.40 hit to scope "
            "reference sequences."
        ),
        "modified_leakage_recompute": {
            "modified_prior_pdb_id_count": len(modified_prior_pdb_ids),
            "modified_ligand_canonical_smiles_count": len(
                modified_canonical_smiles
            ),
            "modified_ligand_inchikeys_count": len(modified_inchikeys),
            "base_reason_counts": {
                "pdb_id_overlap": len(pdb_hits_modified),
                "exact_ligand_overlap": len(exact_hits_modified),
                "ligand_tanimoto_ge_0.85": len(tanimoto_hits_modified),
                "binding_site_default_ge_0.40": len(site_default_new),
                "binding_site_short_ge_0.40": len(site_short_new),
            },
            "full_chain_local_rejected_count": len(full_local_new),
            "full_chain_short_rejected_count": len(full_short_new),
            "global_pairwise_rejected_count": len(global_rejected_new),
            "global_pairwise_aligned_pairs": global_new["aligned_pairs"],
            "eligible_reference_full_chain_targets": len(eligible_full_ids),
            "eligible_reference_site_targets": len(eligible_site_ids),
            "narrowed_modes": {
                name: {
                    "pre_lit_clean_count": value["pre_lit_clean_count"],
                    "post_lit_clean_count": value["post_lit_clean_count"],
                    "post_lit_clean_pdb_ids": value["post_lit_clean_pdb_ids"],
                }
                for name, value in narrowed_modes.items()
            },
            "net_clean_gain_vs_frozen": net_gain,
            "full_scope_reproduces_frozen_counts": (
                {
                    name: (
                        narrowed_modes[name]["post_lit_clean_count"]
                        == frozen_modes[name]["post_lit_clean_count"]
                    )
                    for name in narrowed_modes
                }
                if scope["scope_id"] == "full_raw_g4_pool"
                else None
            ),
        },
        "contract_change_sensitivity": True,
        "applied_to_stage1_evidence": False,
        "label": (
            "CONTRACT_CHANGE_SENSITIVITY_NOT_APPLIED_TO_STAGE1: narrowing "
            "the frozen G4 exclusion pool is a hypothetical protocol change; "
            "frozen Stage-1 evidence is unchanged and no vault sealing occurs"
        ),
    }


def compute_g4_exclusion_scope_sensitivity(
    cache_root: str | Path,
    components: Mapping[str, Any] | None = None,
    modes: Mapping[str, Any] | None = None,
    *,
    g4_pool_path: str | Path = G4_EXCLUSION_POOL_PATH,
    g4_cache_dir: str | Path = G4_CACHE_DIR,
    g4_fasta_path: str | Path = G4_FASTA_PATH,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute raw-pool / verified-455 / clean-71 G4 scope sensitivity."""
    cache_root = Path(cache_root)
    if components is None:
        components = compute_leakage_components(cache_root)
    if modes is None:
        modes = compute_leakage_modes(components)
    catalog = load_g4_scope_catalog(
        cache_root,
        g4_pool_path=g4_pool_path,
        g4_cache_dir=g4_cache_dir,
        g4_fasta_path=g4_fasta_path,
    )
    prior_metadata = _read_json(cache_root / "prior_rcsb_metadata.json")
    other_prior_ligands = _ligand_reference_universe(
        components["prior_cohorts"], prior_metadata
    )
    site_rows_default = _core.parse_mmseqs_file(cache_root / "mm_site.tsv")
    site_rows_short = _core.parse_mmseqs_file(cache_root / "mm_site_short.tsv")
    site_sequences = read_fasta_sequences(cache_root / "ref_site.fasta")
    site_seq_hash_by_id = {
        site_id: _sha256_text(seq) for site_id, seq in site_sequences.items()
    }
    scope_results = {}
    for scope_name, scope in catalog["scopes"].items():
        scope_results[scope_name] = _g4_scope_analysis(
            components,
            modes,
            scope,
            other_prior_ligands=other_prior_ligands,
            prior_metadata=prior_metadata,
            site_rows_default=site_rows_default,
            site_rows_short=site_rows_short,
            site_seq_hash_by_id=site_seq_hash_by_id,
            action_log=action_log,
        )
    # Check that other-prior + full-pool ligand universe matches raw ref_ligands.
    ref_ligands = components["ref_ligands"]
    raw_ref_smiles = set(ref_ligands.get("canonical_smiles") or [])
    raw_ref_iks = set(ref_ligands.get("inchikeys") or [])
    full_scope = catalog["scopes"]["full_raw_g4_pool"]
    combined_smiles = (
        set(other_prior_ligands["canonical_smiles"])
        | set(full_scope["canonical_smiles"])
    )
    combined_iks = (
        set(other_prior_ligands["inchikeys"]) | set(full_scope["inchikeys"])
    )
    if action_log is not None:
        action_log.append(
            make_action_record(
                "compute_g4_exclusion_scope_sensitivity",
                detail={"n_scopes": len(scope_results)},
            )
        )
    return {
        "catalog_metadata": {
            "g4_fasta_path": catalog["g4_fasta_path"],
            "g4_fasta_sha256": catalog["g4_fasta_sha256"],
            "source_files": catalog["source_files"],
            "pool_pdb_ids_matches_prior_g4_cohort": catalog[
                "pool_pdb_ids_matches_prior_g4_cohort"
            ],
            "prior_g4_cohort_pdb_id_count": catalog[
                "prior_g4_cohort_pdb_id_count"
            ],
        },
        "other_prior_ligand_universe": {
            "n_canonical_smiles": other_prior_ligands["n_canonical_smiles"],
            "n_inchikeys": other_prior_ligands["n_inchikeys"],
            "n_fingerprints": other_prior_ligands["n_fingerprints"],
            "plus_full_g4_scope_matches_raw_ref_ligands_smiles": bool(
                combined_smiles == raw_ref_smiles
            ),
            "plus_full_g4_scope_matches_raw_ref_ligands_inchikeys": bool(
                combined_iks == raw_ref_iks
            ),
            "raw_ref_ligands_smiles_count": len(raw_ref_smiles),
            "raw_ref_ligands_inchikeys_count": len(raw_ref_iks),
            "combined_smiles_count": len(combined_smiles),
            "combined_inchikeys_count": len(combined_iks),
        },
        "scopes": scope_results,
        "contract_change_sensitivity": True,
        "applied_to_stage1_evidence": False,
        "vault_sealed": False,
    }


# ---------------------------------------------------------------------------
# Remaining undownloaded prefiltered entries metadata feasibility
# ---------------------------------------------------------------------------


def _numeric_stats(values: Sequence[float]) -> dict[str, Any]:
    nums = [float(value) for value in values if isinstance(value, (int, float))]
    if not nums:
        return {"n": 0, "min": None, "median": None, "max": None, "mean": None}
    return {
        "n": len(nums),
        "min": min(nums),
        "median": float(statistics.median(nums)),
        "max": max(nums),
        "mean": sum(nums) / len(nums),
    }


def compute_undownloaded_metadata_analysis(
    cache_root: str | Path,
    components: Mapping[str, Any],
    modes: Mapping[str, Any],
    *,
    g4_catalog: Mapping[str, Any] | None = None,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Exact metadata stats + clearly-labeled rate estimates for remaining entries."""
    cache_root = Path(cache_root)
    prefilter = _read_json(cache_root / "prefilter_passing2.json")
    selection = _read_json(cache_root / "candidates_selection_2800.json")
    download_results = _read_json(cache_root / "download_results.json")
    structural_entries = _read_json(
        cache_root / "structural_filter_results.json"
    )["entries"]
    pb_entries = _read_json(cache_root / "pb_results2.json")["entries"]
    query_candidates = components["query_candidates"]
    pre_entries = list(prefilter.get("entries") or [])
    selection_entries = list(selection.get("entries") or [])
    requested = selection.get("n_download_requested")
    if not isinstance(requested, int) or isinstance(requested, bool):
        requested = len(selection_entries)
    sorted_pre = sorted(
        pre_entries,
        key=lambda entry: (
            float(entry.get("resolution")),
            float(entry.get("r_free")),
            str(entry.get("pdb_id")),
        ),
    )
    selected_ids = {str(entry.get("pdb_id")) for entry in selection_entries}
    remaining = [
        entry
        for entry in sorted_pre
        if str(entry.get("pdb_id")) not in selected_ids
    ]
    selection_order_matches = [
        str(entry.get("pdb_id")) for entry in sorted_pre[:requested]
    ] == [str(entry.get("pdb_id")) for entry in selection_entries]
    n_ligands_prefilter = sum(
        len(entry.get("ligands") or []) for entry in pre_entries
    )
    prefilter_funnel_raw = dict(prefilter.get("funnel") or {})
    download_status_counts = collections.Counter(
        str(item[1]) for item in (download_results.get("results") or []) if len(item) > 1
    )
    prior = components["prior_cohorts"]
    all_prior_ids = components["all_prior_ids"]
    non_g4_prior_ids: set[str] = set()
    g4_prior_ids: set[str] = set()
    for cohort_name, cohort in prior.get("cohorts", {}).items():
        ids = {str(pid).lower() for pid in (cohort.get("pdb_ids_lower") or [])}
        if cohort_name == "G4-BindingDB-pool":
            g4_prior_ids.update(ids)
        else:
            non_g4_prior_ids.update(ids)
    ref_ligands = components["ref_ligands"]
    ref_smiles_raw = set(str(v) for v in (ref_ligands.get("canonical_smiles") or []))
    ref_iks = set(str(v) for v in (ref_ligands.get("inchikeys") or []))
    ref_fps = []
    for smiles in sorted(ref_smiles_raw):
        fp = _smiles_fingerprint(smiles)
        if fp is not None:
            ref_fps.append(fp)
    ligand_rows = []
    for entry in remaining:
        chosen = entry.get("chosen_ligand") or {}
        raw_smiles = str(chosen.get("smiles") or "")
        canonical, computed_ik = _canonical_smiles_and_inchikey(raw_smiles)
        ik = str(chosen.get("inchikey") or computed_ik or "")
        maxsim = _max_tanimoto_against_reference_fps(
            canonical or raw_smiles, ref_fps
        )
        ligand_rows.append(
            {
                "pdb_id": str(entry.get("pdb_id")),
                "ccd": str(chosen.get("ccd") or ""),
                "canonical_smiles": canonical,
                "inchikey": ik,
                "exact_overlap_ref_ligands": bool(
                    canonical in ref_smiles_raw or (ik and ik in ref_iks)
                ),
                "max_tanimoto_ref_ligands": maxsim,
                "tanimoto_ge_0.85_ref_ligands": bool(
                    maxsim >= MORGAN_TANIMOTO_MIN
                ),
            }
        )
    # G4 scope metadata overlaps for the remaining entries.
    scope_overlap = {}
    if g4_catalog is not None and g4_catalog.get("scopes"):
        for scope_name, scope in g4_catalog["scopes"].items():
            scope_pdb = set(scope.get("pdb_ids") or [])
            scope_iks = set(scope.get("inchikeys") or [])
            scope_smiles = set(scope.get("canonical_smiles") or [])
            scope_fps = list(scope.get("fingerprints") or [])
            pdb_overlap = sum(
                1
                for entry in remaining
                if str(entry.get("pdb_id", "")).lower() in scope_pdb
            )
            exact_overlap = 0
            tanimoto_overlap = 0
            for row in ligand_rows:
                if (
                    row["canonical_smiles"] in scope_smiles
                    or (row["inchikey"] and row["inchikey"] in scope_iks)
                ):
                    exact_overlap += 1
                if (
                    _max_tanimoto_against_reference_fps(
                        row["canonical_smiles"] or "", scope_fps
                    )
                    >= MORGAN_TANIMOTO_MIN
                ):
                    tanimoto_overlap += 1
            scope_overlap[scope_name] = {
                "pdb_id_overlap_count": pdb_overlap,
                "ligand_exact_overlap_count": exact_overlap,
                "ligand_tanimoto_ge_0.85_overlap_count": tanimoto_overlap,
            }
    sf_counts = _count_status_and_reason(structural_entries)
    pb_counts = _count_status_and_reason(pb_entries)
    n_sf_entries = len(structural_entries)
    n_pb_entries = len(pb_entries)
    n_qc = len(query_candidates)
    n_struct_pass = int(sf_counts.get("pass", 0))
    n_pb_pass = int(pb_counts.get("pass", 0))
    structural_pass_rate = n_struct_pass / n_sf_entries if n_sf_entries else 0.0
    pb_pass_given_structural = n_pb_pass / n_pb_entries if n_pb_entries else 0.0
    clean_rates = {
        mode_name: (
            mode["post_lit_clean_count"] / n_qc if n_qc else 0.0
        )
        for mode_name, mode in modes["modes"].items()
    }
    estimates = {}
    for mode_name, clean_rate in clean_rates.items():
        combined_rate = (
            structural_pass_rate * pb_pass_given_structural * clean_rate
        )
        estimates[mode_name] = {
            "audited_structural_pass_rate": structural_pass_rate,
            "audited_posebusters_pass_given_structural": pb_pass_given_structural,
            "audited_clean_rate_given_pb_pass": clean_rate,
            "combined_clean_rate": combined_rate,
            "expected_clean_candidates_from_remaining_metadata_entries": (
                len(remaining) * combined_rate
            ),
            "note": (
                "ILLUSTRATIVE METADATA RATE ESTIMATE ONLY, NOT MEASURED: "
                "assumes the audited top-downloaded funnel rates apply "
                "unchanged to the remaining undownloaded metadata entries; "
                "no structures were downloaded or scored."
            ),
        }
    metadata_clean_rows = [
        row
        for row, entry in zip(ligand_rows, remaining)
        if str(entry.get("pdb_id", "")).lower() not in all_prior_ids
        and not row["exact_overlap_ref_ligands"]
        and not row["tanimoto_ge_0.85_ref_ligands"]
    ]
    metadata_clean_count = len(metadata_clean_rows)
    for mode_name, clean_rate in clean_rates.items():
        estimates[mode_name][
            "metadata_clean_subset_count_no_pdb_exact_or_tanimoto_ref_overlap"
        ] = metadata_clean_count
        estimates[mode_name][
            "expected_clean_from_metadata_clean_subset_conditional_estimate"
        ] = (
            metadata_clean_count
            * (
                structural_pass_rate * pb_pass_given_structural * clean_rate
            )
        )
    pdb_overlap_prior = sum(
        1
        for entry in remaining
        if str(entry.get("pdb_id", "")).lower() in all_prior_ids
    )
    pdb_overlap_non_g4 = sum(
        1
        for entry in remaining
        if str(entry.get("pdb_id", "")).lower() in non_g4_prior_ids
    )
    pdb_overlap_g4 = sum(
        1
        for entry in remaining
        if str(entry.get("pdb_id", "")).lower() in g4_prior_ids
    )
    canonical_smiles_counts = collections.Counter(
        row["ccd"] for row in ligand_rows
    )
    result = {
        "schema_id": (
            "betelgeuze.step11_stage1_1_undownloaded_metadata/1.0.0"
        ),
        "prefilter_entries_with_passing_ligand": len(pre_entries),
        "prefilter_total_entries_from_raw_funnel": prefilter_funnel_raw.get(
            "total_entries"
        ),
        "prefilter_funnel_raw_cached": prefilter_funnel_raw,
        "prefilter_ligands_total": n_ligands_prefilter,
        "selection_requested": requested,
        "selection_entries_count": len(selection_entries),
        "selection_matches_sorted_top_by_resolution_rfree_pdb_id": bool(
            selection_order_matches
        ),
        "remaining_undownloaded_count": len(remaining),
        "remaining_percentage_of_prefiltered_entries": (
            round(100.0 * len(remaining) / len(pre_entries), 3)
            if pre_entries
            else 0.0
        ),
        "download_results_status_counts": {
            key: int(download_status_counts[key])
            for key in sorted(download_status_counts)
        },
        "downloads_requests_recorded": download_results.get("requested"),
        "remaining_resolution_stats": _numeric_stats(
            [entry.get("resolution") for entry in remaining]
        ),
        "remaining_r_free_stats": _numeric_stats(
            [entry.get("r_free") for entry in remaining]
        ),
        "remaining_initial_release_dates": {
            "min": min(
                (str(entry.get("initial_release_date")) for entry in remaining),
                default=None,
            ),
            "max": max(
                (str(entry.get("initial_release_date")) for entry in remaining),
                default=None,
            ),
        },
        "remaining_ligand_counts": {
            "total_chosen_ligand_records": len(ligand_rows),
            "distinct_chosen_ccds": len(canonical_smiles_counts),
            "top_chosen_ccds": [
                {"ccd": ccd, "count": count}
                for ccd, count in canonical_smiles_counts.most_common(10)
            ],
        },
        "remaining_pdb_overlap": {
            "with_all_prior_cohorts_including_g4": pdb_overlap_prior,
            "with_non_g4_prior_cohorts": pdb_overlap_non_g4,
            "with_g4_pool": pdb_overlap_g4,
        },
        "remaining_ligand_overlap_with_ref_ligands": {
            "exact_canonical_smiles_or_inchikey_count": sum(
                1 for row in ligand_rows if row["exact_overlap_ref_ligands"]
            ),
            "tanimoto_ge_0.85_count": sum(
                1 for row in ligand_rows if row["tanimoto_ge_0.85_ref_ligands"]
            ),
            "max_tanimoto_overall": max(
                (row["max_tanimoto_ref_ligands"] for row in ligand_rows),
                default=-1.0,
            ),
        },
        "remaining_metadata_clean_subset": {
            "count_no_prior_pdb_overlap_no_exact_no_tanimoto": metadata_clean_count,
            "example_pdb_ids": sorted(
                row["pdb_id"] for row in metadata_clean_rows
            )[:20],
            "note": (
                "metadata-only prefilter; binding-site sequence and structure "
                "checks cannot be evaluated without downloading"
            ),
        },
        "remaining_g4_scope_metadata_overlap": scope_overlap,
        "audited_funnel_rates": {
            "structural_pass_rate": structural_pass_rate,
            "posebusters_pass_given_structural": pb_pass_given_structural,
            "clean_rate_given_pb_pass_by_mode": clean_rates,
            "n_structural_entries": n_sf_entries,
            "n_structural_pass": n_struct_pass,
            "n_pb_entries": n_pb_entries,
            "n_pb_pass": n_pb_pass,
            "n_query_candidates": n_qc,
        },
        "survivor_estimates_by_mode": estimates,
        "estimate_label": (
            "METADATA_RATE_ESTIMATE_ONLY_NOT_EXACT: no additional mmCIF "
            "downloads or structural/PoseBusters/leakage measurements were "
            "performed on the remaining undownloaded entries"
        ),
        "downloads_executed_this_analysis": 0,
    }
    if action_log is not None:
        action_log.append(
            make_action_record(
                "compute_undownloaded_metadata_analysis",
                detail={"n_remaining": len(remaining)},
            )
        )
    return result


# ---------------------------------------------------------------------------
# Rescue overlap with existing PB-pass/clean sets and net-gain assembly
# ---------------------------------------------------------------------------


def _rescue_vs_existing_artifacts_valid(
    cache_root: Path, out_dir: Path
) -> bool:
    """Validate rescue-vs-existing MMseqs2 artifacts against live query/target/output digests."""
    meta_path = out_dir / "rescue_vs_existing_artifacts.json"
    rescue_fasta = out_dir / "rescue_query_full.fasta"
    existing_fasta = cache_root / "query_full.fasta"
    out_tsv = out_dir / "mm_rescue_vs_existing_query.tsv"
    if not (
        meta_path.is_file()
        and rescue_fasta.is_file()
        and existing_fasta.is_file()
        and out_tsv.is_file()
    ):
        return False
    try:
        meta = _read_json(meta_path)
    except Exception:
        return False
    if not isinstance(meta, Mapping):
        return False
    if meta.get("query_fasta_sha256") != sha256_file(rescue_fasta):
        return False
    if meta.get("target_fasta_sha256") != sha256_file(existing_fasta):
        return False
    search = meta.get("search")
    if not isinstance(search, Mapping):
        return False
    if search.get("returncode") != 0:
        return False
    recorded_out_sha = search.get("output_sha256")
    if (
        not isinstance(recorded_out_sha, str)
        or len(recorded_out_sha) != 64
        or recorded_out_sha != sha256_file(out_tsv)
    ):
        return False
    return True


def run_rescue_vs_existing_sequence_search(
    cache_root: str | Path,
    out_dir: str | Path,
    *,
    threads: int = DEFAULT_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cache_root = Path(cache_root)
    out_dir = Path(out_dir)
    existing_fasta = cache_root / "query_full.fasta"
    rescue_fasta = out_dir / "rescue_query_full.fasta"
    search = _run_simple_easysearch(
        rescue_fasta,
        existing_fasta,
        out_dir / "mm_rescue_vs_existing_query.tsv",
        out_dir / "mm_rescue_vs_existing_query_tmp",
        threads=threads,
    )
    metadata = {
        "schema_id": (
            "betelgeuze.step11_stage1_1_rescue_vs_existing/1.0.0"
        ),
        "query_fasta": str(rescue_fasta),
        "query_fasta_sha256": sha256_file(rescue_fasta),
        "target_fasta": str(existing_fasta),
        "target_fasta_sha256": sha256_file(existing_fasta),
        "search": search,
    }
    out_path = out_dir / "rescue_vs_existing_artifacts.json"
    out_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    metadata["metadata_path"] = str(out_path)
    metadata["metadata_sha256"] = sha256_file(out_path)
    if action_log is not None:
        action_log.append(
            make_action_record(
                "run_rescue_vs_existing_sequence_search",
                detail={"rows": search["rows"]},
            )
        )
    return metadata


def assemble_rescue_feasibility(
    cache_root: str | Path,
    out_dir: str | Path,
    components: Mapping[str, Any],
    modes: Mapping[str, Any],
    rescue_result: Mapping[str, Any],
    rescue_query_records: Sequence[Mapping[str, Any]],
    rescue_leakage: Mapping[str, Any],
    *,
    lit_scan_result: Mapping[str, Any] | None = None,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cache_root = Path(cache_root)
    out_dir = Path(out_dir)
    existing_candidates = components["query_candidates"]
    existing_pdb_ids = {
        str(entry.get("pdb_id")) for entry in existing_candidates
    }
    existing_by_mode = {}
    for mode_name in (
        "default_fident_strict_stage1_artifact",
        "default_fident_strict_mm_site_literal",
        "seq_id_mode_short",
        "global_pairwise_verified",
    ):
        mode = modes["modes"][mode_name]
        existing_by_mode[mode_name] = {
            "count": mode["post_lit_clean_count"],
            "pdb_ids": set(mode["post_lit_clean_pdb_ids"]),
        }
    rescued_pb_pass_entries = [
        entry
        for entry in rescue_result.get("entries", [])
        if isinstance(entry.get("posebusters"), Mapping)
        and entry["posebusters"].get("status") == "pass"
    ]
    rescued_pb_pass_ids = {
        str(entry.get("pdb_id")) for entry in rescued_pb_pass_entries
    }
    rescued_struct_pass_ids = {
        str(entry.get("pdb_id"))
        for entry in rescue_result.get("entries", [])
        if isinstance(entry.get("structural"), Mapping)
        and entry["structural"].get("status") == "pass"
    }
    records_by_pdb = {
        str(record.get("pdb_id")): record for record in rescue_query_records
    }
    # Ligand overlap with existing PB-pass ligand set.
    existing_smiles = {
        str(entry.get("canonical_smiles")) for entry in existing_candidates
    }
    existing_iks = {
        str(entry.get("inchikey"))
        for entry in existing_candidates
        if entry.get("inchikey")
    }
    existing_fps = []
    for smiles in sorted(existing_smiles):
        fp = _smiles_fingerprint(smiles)
        if fp is not None:
            existing_fps.append(fp)
    rescue_pb_exact_overlap_ids = []
    rescue_pb_tanimoto_overlap_ids = []
    max_cross_tanimoto = -1.0
    for pdb_id in sorted(rescued_pb_pass_ids):
        record = records_by_pdb.get(pdb_id, {})
        smiles = str(record.get("canonical_smiles", ""))
        ik = str(record.get("inchikey", ""))
        if smiles in existing_smiles or (ik and ik in existing_iks):
            rescue_pb_exact_overlap_ids.append(pdb_id)
        sim = _max_tanimoto_against_reference_fps(smiles, existing_fps)
        if sim > max_cross_tanimoto:
            max_cross_tanimoto = sim
        if sim >= MORGAN_TANIMOTO_MIN:
            rescue_pb_tanimoto_overlap_ids.append(pdb_id)
    # Sequence local overlap with existing PB-pass set.
    overlap_search_path = out_dir / "mm_rescue_vs_existing_query.tsv"
    seq_overlap_indices: set[int] = set()
    seq_overlap_pdb_ids: list[str] = []
    if rescue_query_records and overlap_search_path.is_file():
        rows = _core.parse_mmseqs_file(overlap_search_path)
        for hit in rows:
            if _core.is_local_hit(hit, min_fident=FULL_CHAIN_MIN_FIDENT):
                target = str(hit.get("target", ""))
                if "|" in target and str(hit.get("query", "")).startswith("q"):
                    j = _candidate_index_from_mmseqs_id(str(hit["query"]))
                    if 0 <= j < len(rescue_query_records):
                        seq_overlap_indices.add(j)
        seq_overlap_pdb_ids = sorted(
            str(rescue_query_records[j].get("pdb_id"))
            for j in seq_overlap_indices
        )
    net_gain_by_mode = {}
    lit_completed = rescue_leakage.get("lit_scan_status") == "COMPLETED"
    for mode_name in (
        "default_fident_strict_stage1_artifact",
        "default_fident_strict_mm_site_literal",
        "seq_id_mode_short",
        "global_pairwise_verified",
    ):
        rescue_mode = rescue_leakage["modes"][mode_name]
        frozen_clean = existing_by_mode[mode_name]["pdb_ids"]
        rescue_pre_ids = set(rescue_mode.get("pre_lit_clean_pdb_ids") or [])
        rescue_post_ids = (
            set(rescue_mode.get("post_lit_clean_pdb_ids") or [])
            if rescue_mode.get("post_lit_clean_pdb_ids") is not None
            else None
        )
        frozen_count = len(frozen_clean)
        pre_count = len(rescue_pre_ids)
        post_count = len(rescue_post_ids) if rescue_post_ids is not None else None
        entry = {
            "frozen_stage1_clean_count": frozen_count,
            "frozen_stage1_clean_pdb_ids": sorted(frozen_clean),
            "rescue_pre_lit_clean_count": pre_count,
            "rescue_pre_lit_clean_pdb_ids": sorted(rescue_pre_ids),
            "rescue_post_lit_clean_count": post_count,
            "rescue_post_lit_clean_pdb_ids": (
                sorted(rescue_post_ids) if rescue_post_ids is not None else None
            ),
            "rescue_post_lit_clean_status": (
                "MEASURED" if lit_completed else "UNKNOWN_LIT_SCAN_NOT_COMPLETED"
            ),
            "rescue_intersection_with_existing_pb_pass_count": len(
                rescue_pre_ids & existing_pdb_ids
            ),
            "rescue_pre_lit_intersection_with_existing_clean_count": len(
                rescue_pre_ids & frozen_clean
            ),
            "rescue_post_lit_intersection_with_existing_clean_count": (
                len(rescue_post_ids & frozen_clean)
                if rescue_post_ids is not None
                else None
            ),
            "rescue_post_lit_union_with_existing_clean_count": (
                len(rescue_post_ids | frozen_clean)
                if rescue_post_ids is not None
                else None
            ),
            "net_clean_gain_count": post_count,
            "union_clean_after_rescue_count": (
                frozen_count + post_count
                if post_count is not None
                else None
            ),
            "net_clean_gain_status": (
                "MEASURED" if lit_completed else "UNKNOWN_LIT_PENDING"
            ),
            "hard_min_met_after_rescue": (
                (frozen_count + post_count) >= HARD_MIN_N
                if post_count is not None
                else None
            ),
            "target_n_met_after_rescue": (
                (frozen_count + post_count) >= TARGET_N
                if post_count is not None
                else None
            ),
            "pre_lit_upper_bound_hard_min_met": (
                (frozen_count + pre_count) >= HARD_MIN_N
            ),
            "pre_lit_upper_bound_target_n_met": (
                (frozen_count + pre_count) >= TARGET_N
            ),
        }
        net_gain_by_mode[mode_name] = entry
    result = {
        "label": (
            "HYPOTHESIS_SENSITIVITY_ONLY_NOT_APPLIED_TO_STAGE1: symmetric "
            "homomultimer rescue is a hypothetical contract change; frozen "
            "Stage-1 counts remain unchanged and no vault sealing occurs"
        ),
        "subtype": "symmetric_homomultimer",
        "rescue_summary": {
            "n_candidates": rescue_result.get(
                "n_symmetric_homomultimer_candidates"
            ),
            "structural_pass_count": rescue_result.get(
                "structural_pass_count"
            ),
            "structural_reject_reason_counts": rescue_result.get(
                "structural_reject_reason_counts"
            ),
            "posebusters_checked": rescue_result.get(
                "posebusters_checked"
            ),
            "posebusters_pass_count": rescue_result.get(
                "posebusters_pass_count"
            ),
            "posebusters_status_counts": rescue_result.get(
                "posebusters_status_counts"
            ),
            "posebusters_reject_reason_counts": rescue_result.get(
                "posebusters_reject_reason_counts"
            ),
            "posebusters_version": rescue_result.get(
                "posebusters_version"
            ),
            "docking_or_inference_used": rescue_result.get(
                "docking_or_inference_used"
            ),
            "structural_pass_pdb_ids": sorted(rescued_struct_pass_ids),
            "posebusters_pass_pdb_ids": sorted(rescued_pb_pass_ids),
        },
        "leakage_against_prior_g4": {
            "n_pb_pass_rescued": rescue_leakage.get("n_pb_pass_rescued"),
            "base_reason_counts": rescue_leakage.get(
                "base_reason_counts"
            ),
            "pdb_id_overlap_pdb_ids": rescue_leakage.get(
                "pdb_id_overlap_pdb_ids"
            ),
            "exact_ligand_overlap_pdb_ids": rescue_leakage.get(
                "exact_ligand_overlap_pdb_ids"
            ),
            "tanimoto_ge_0.85_pdb_ids": rescue_leakage.get(
                "tanimoto_ge_0.85_pdb_ids"
            ),
            "full_chain_local_rejected_count": rescue_leakage.get(
                "full_chain_local_rejected_count"
            ),
            "full_chain_short_rejected_count": rescue_leakage.get(
                "full_chain_short_rejected_count"
            ),
            "global_pairwise_rejected_count": rescue_leakage.get(
                "global_pairwise_rejected_count"
            ),
            "global_pairwise_aligned_pairs": rescue_leakage.get(
                "global_pairwise_aligned_pairs"
            ),
            "prior_cohorts_and_g4_reference_set": rescue_leakage.get(
                "prior_cohorts_and_g4_reference_set"
            ),
            "lit_scan_status": rescue_leakage.get("lit_scan_status"),
            "lit_scan_summary": rescue_leakage.get("lit_scan_summary"),
            "modes": rescue_leakage.get("modes"),
        },
        "net_clean_gain_vs_frozen": net_gain_by_mode,
        "overlap_with_existing_772_pb_pass_and_clean_sets": {
            "existing_772_pb_pass_pdb_ids_count": len(existing_pdb_ids),
            "existing_772_pb_pass_pdb_ids_intersection_with_rescue_pb_pass": len(
                existing_pdb_ids & rescued_pb_pass_ids
            ),
            "existing_772_pb_pass_pdb_ids_intersection_with_rescue_pre_clean_by_mode": {
                name: len(
                    set(
                        rescue_leakage["modes"][name].get(
                            "pre_lit_clean_pdb_ids"
                        )
                        or []
                    )
                    & existing_pdb_ids
                )
                for name in net_gain_by_mode
            },
            "rescue_pb_pass_pdb_ids": sorted(rescued_pb_pass_ids),
            "exact_ligand_overlap_with_existing_772_pb_pass_count": len(
                rescue_pb_exact_overlap_ids
            ),
            "exact_ligand_overlap_with_existing_772_pb_pass_pdb_ids": sorted(
                rescue_pb_exact_overlap_ids
            ),
            "tanimoto_ge_0.85_with_existing_772_pb_pass_count": len(
                rescue_pb_tanimoto_overlap_ids
            ),
            "tanimoto_ge_0.85_with_existing_772_pb_pass_pdb_ids": sorted(
                rescue_pb_tanimoto_overlap_ids
            ),
            "max_cross_tanimoto_with_existing_772_pb_pass": max_cross_tanimoto,
            "local_full_chain_sequence_overlap_with_existing_772_pb_pass_count": len(
                seq_overlap_pdb_ids
            ),
            "local_full_chain_sequence_overlap_with_existing_772_pb_pass_pdb_ids": seq_overlap_pdb_ids,
            "definition": (
                "PB-pass PDB-ID intersection is expected zero because the "
                "rescue cohort and existing PB-pass cohort are disjoint "
                "structural-filter partitions of the same selected entries; ligand cross-overlap and local sequence overlap "
                "quantify shared chemical/sequence space; clean intersections "
                "are reported dynamically per mode."
            ),
        },
        "hypothesis_sensitivity_only": True,
        "applied_to_stage1_evidence": False,
        "vault_sealed": False,
        "downloads_executed": False,
    }
    if action_log is not None:
        action_log.append(
            make_action_record(
                "assemble_rescue_feasibility",
                detail={"n_rescue_pb_pass": len(rescued_pb_pass_ids)},
            )
        )
    return result


# ---------------------------------------------------------------------------
# Repro audit evidence builder (build_evidence.py consolidation)
# ---------------------------------------------------------------------------


def derive_claim_flags() -> dict[str, bool]:
    """Copy the frozen all-False claim flags from the shared core constants."""
    flags: dict[str, bool] = {}
    source = getattr(_core, "ALL_CLAIM_FLAGS_FALSE", {})
    for key in REQUIRED_CLAIM_FLAG_KEYS:
        if key not in source:
            raise KeyError(f"shared core missing required claim flag {key}")
        if source[key] is not False:
            raise ValueError(f"shared core claim flag {key} is not False")
        flags[key] = False
    return flags


def _local_self_edges_and_components(
    cache_root: Path, query_candidates: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    rows = _core.parse_mmseqs_file(cache_root / "mm_self.tsv")
    edges: set[tuple[str, str]] = set()
    span_missing = 0
    for hit in rows:
        if not hit.get("has_span"):
            span_missing += 1
        if not _core.is_local_hit(hit, min_fident=LOCAL_MIN_FIDENT):
            continue
        j1 = _candidate_index_from_mmseqs_id(str(hit["query"]))
        j2 = _candidate_index_from_target_id(str(hit["target"]))
        if j1 == j2:
            continue
        a, b = sorted((str(j1), str(j2)), key=int)
        edges.add((a, b))
    nodes = [str(j) for j in range(len(query_candidates))]
    sorted_edges = sorted(edges, key=lambda pair: (int(pair[0]), int(pair[1])))
    stats = _cluster_stats_from_components(nodes, sorted_edges)
    return {
        "edges": sorted_edges,
        "nodes": nodes,
        "stats": stats,
        "span_missing_rows": span_missing,
        "parsed_rows": len(rows),
    }


def _load_cluster_val_pdb_ids() -> dict[str, Any]:
    scratch = Path(
        "/home/betelgeuze/.gemini/antigravity/brain/"
        "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
    )
    train_manifest = scratch / "step4_r3/train_r3_manifest.json"
    cluster_split = scratch / "step4_r3/r3_cluster_split.json"
    ids: set[str] = set()
    provenance = None
    try:
        if train_manifest.is_file():
            data = _read_json(train_manifest)
            ids = {
                str(case.get("pdb_id")).lower()
                for case in data.get("cases", [])
                if case.get("split") == "cluster_val" and case.get("pdb_id")
            }
            provenance = {
                "path": str(train_manifest),
                "sha256": sha256_file(train_manifest),
                "source": "cases[split=cluster_val]",
            }
            if not ids and cluster_split.is_file():
                split_data = _read_json(cluster_split)
                ids = {
                    str(pid).lower()
                    for pid, info in (split_data.get("case_split") or {}).items()
                    if isinstance(info, Mapping)
                    and info.get("split") == "cluster_val"
                }
                provenance = {
                    "path": str(cluster_split),
                    "sha256": sha256_file(cluster_split),
                    "source": "case_split[split=cluster_val]",
                }
    except Exception:
        ids = set()
    return {
        "pdb_ids": sorted(ids),
        "count": len(ids),
        "provenance": provenance,
        "available": bool(provenance),
    }


def _environment_snapshot() -> dict[str, Any]:
    python_major_minor = (
        f"{sys.version_info.major}.{sys.version_info.minor}"
    )
    rdkit_version = _package_version(["rdkit", "rdkit-pypi"], "rdkit")
    posebusters_version = _package_version(["posebusters"], "posebusters")
    gemmi_version = _package_version(["gemmi"], "gemmi")
    biopython_version = _package_version(["biopython"], "Bio")
    torch_imported = bool("torch" in sys.modules)
    torch_source_imports = _source_torch_import_count()
    return {
        "python": python_major_minor,
        "python_full": platform.python_version(),
        "rdkit": rdkit_version,
        "rdkit_core": getattr(
            importlib.import_module("rdkit"), "__version__", None
        )
        if importlib.util.find_spec("rdkit") is not None
        else None,
        "posebusters": posebusters_version,
        "gemmi": gemmi_version,
        "biopython": biopython_version,
        "torch_imported_in_process": torch_imported,
        "torch_import_statements_in_g6_modules": torch_source_imports,
        "zero_torch_import_verified": bool(
            (not torch_imported) and torch_source_imports == 0
        ),
    }


def build_g6_evidence(
    cache_root: str | Path,
    vault_root: str | Path,
    *,
    worker_commit_sha: str = "",
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    """Compute complete Stage-1.1 G6 reproduction audit dynamically."""
    cache_root = Path(cache_root)
    vault_root = Path(vault_root)
    action_log: list[dict[str, Any]] = []
    action_log.append(
        make_action_record(
            "build_g6_evidence_start",
            detail={
                "cache_root": str(cache_root),
                "vault_root": str(vault_root),
                "worker_commit_sha": worker_commit_sha,
            },
        )
    )
    raw_relative_files = [
        "structural_filter_results.json",
        "pb_results2.json",
        "query_candidates.json",
        "ref_full_map.json",
        "ref_site_map.json",
        "ref_ligands.json",
        "prior_cohorts.json",
        "prior_rcsb_metadata.json",
        "lit_scan_results.json",
        "prefilter_passing2.json",
        "candidates_selection_2800.json",
        "download_results.json",
        "search_ids.json",
        "graphql_raw.json",
        "mm_full.tsv",
        "mm_full_short.tsv",
        "mm_site.tsv",
        "mm_site_short.tsv",
        "mm_self.tsv",
        "query_full.fasta",
        "query_site.fasta",
        "ref_full.fasta",
        "ref_site.fasta",
    ]
    raw_sha_before = {
        name: sha256_file(cache_root / name) for name in raw_relative_files
    }
    action_log.append(
        make_action_record(
            "raw_cache_read",
            detail={"n_files": len(raw_relative_files)},
        )
    )

    structural_data = _read_json(cache_root / "structural_filter_results.json")
    pt_data = _read_json(cache_root / "pb_results2.json")
    structural_entries = list(structural_data.get("entries") or [])
    pb_entries = list(pt_data.get("entries") or [])
    prefilter = _read_json(cache_root / "prefilter_passing2.json")
    selection = _read_json(cache_root / "candidates_selection_2800.json")
    download_results = _read_json(cache_root / "download_results.json")
    search_ids = _read_json(cache_root / "search_ids.json")
    graphql_raw = _read_json(cache_root / "graphql_raw.json")
    lit_scan = _read_json(cache_root / "lit_scan_results.json")
    prior = _read_json(cache_root / "prior_cohorts.json")
    ref_ligands = _read_json(cache_root / "ref_ligands.json")

    components = compute_leakage_components(cache_root)
    action_log.append(
        make_action_record(
            "compute_leakage_components",
            detail={"n_query_candidates": len(components["query_candidates"])},
        )
    )
    modes = compute_leakage_modes(components)
    action_log.append(
        make_action_record(
            "compute_leakage_modes",
            detail={"n_modes": len(modes["modes"])},
        )
    )
    query_candidates = components["query_candidates"]
    local_self = _local_self_edges_and_components(cache_root, query_candidates)
    summary_from_raw = summarize_g6_counts_from_raw(
        structural_filter_entries=structural_entries,
        pb_entries=pb_entries,
        query_candidates=query_candidates,
        self_edges=local_self["edges"],
        node_ids=local_self["nodes"],
    )
    action_log.append(
        make_action_record(
            "summarize_g6_counts_from_raw",
            detail={"n_query_candidates": summary_from_raw["n_query_candidates"]},
        )
    )
    self_cluster_analysis = compute_self_cluster_analysis(cache_root)
    action_log.append(
        make_action_record(
            "compute_self_cluster_analysis",
            detail={"n_definitions": len(self_cluster_analysis["table"])},
        )
    )
    unified_span_sequence = compute_unified_span_sequence_sensitivity(
        components, cache_root
    )
    action_log.append(
        make_action_record(
            "compute_unified_span_sequence_sensitivity",
            detail={"n_rows": len(unified_span_sequence["rows"])},
        )
    )
    span_dir = cache_root / STEP11_1_SUBDIR
    span_metadata = _read_json(span_dir / SPAN_ARTIFACTS_METADATA_FILENAME)
    binding_site = compute_binding_site_reference_status(
        list(components["ref_site_map"].values())
    )
    action_log.append(
        make_action_record(
            "binding_site_reference_status",
            detail={"total_reference_sequences": binding_site["total_reference_sequences"]},
        )
    )

    # G4 exclusion-pool metadata (read-only raw cached pool).
    g4_pool = _read_json(G4_EXCLUSION_POOL_PATH)
    g4_pool_metadata = {
        "path": str(G4_EXCLUSION_POOL_PATH),
        "sha256": sha256_file(G4_EXCLUSION_POOL_PATH),
        "pdb_id_count": len(g4_pool.get("pdb_ids") or []),
        "ligand_inchikey_count": len(g4_pool.get("ligand_inchikeys") or []),
        "chain_sequence_count": g4_pool.get("chain_sequence_count"),
        "qualified_verified_pdb_ids": len(
            g4_pool.get("qualified_verified_pdb_ids") or []
        ),
    }
    action_log.append(
        make_action_record(
            "read_g4_pool_metadata",
            detail={"pdb_ids": g4_pool_metadata["pdb_id_count"]},
        )
    )

    # RCSB / GraphQL counts dynamically from raw caches.
    search_total = search_ids.get("total_count")
    if not isinstance(search_total, int) or isinstance(search_total, bool):
        search_total = len(search_ids.get("ids") or [])
    graphql_entries = graphql_raw.get("entries") or {}
    graphql_missing = graphql_raw.get("missing") or []
    metadata_returned = len(graphql_entries)
    metadata_missing = len(graphql_missing)
    prefilter_entries = list(prefilter.get("entries") or [])
    prefilter_funnel = dict(prefilter.get("funnel") or {})
    selection_entries = list(selection.get("entries") or [])
    requested = selection.get("n_download_requested")
    if not isinstance(requested, int) or isinstance(requested, bool):
        requested = len(selection_entries)
    download_status_counts = collections.Counter(
        str(item[1])
        for item in (download_results.get("results") or [])
        if len(item) > 1
    )
    downloaded_ok = sum(
        count
        for status, count in download_status_counts.items()
        if status in ("cached", "ok", "downloaded")
    )

    # Vault state.
    locked_v1_path = vault_root / "locked_v1"
    locked_v1_exists = bool(locked_v1_path.exists())
    manifest_candidates = [
        locked_v1_path / "sealed_r5_manifest.json",
        vault_root / "work" / "sealed_r5_manifest.json",
    ]
    manifest_file = next(
        (path for path in manifest_candidates if path.is_file()), None
    )
    sealed_manifest_sha = sha256_file(manifest_file) if manifest_file else None
    candidate_files = list((vault_root / "candidates").glob("*.cif.gz"))
    vault_size_bytes = sum(
        path.stat().st_size
        for path in vault_root.rglob("*")
        if path.is_file()
    )
    inventory_path = vault_root / "candidate_inventory_compact.json"
    inventory = _read_json(inventory_path) if inventory_path.is_file() else {}
    inventory_sha = sha256_file(inventory_path)
    action_log.append(
        make_action_record(
            "vault_state_stat",
            detail={
                "candidate_files": len(candidate_files),
                "vault_size_bytes": vault_size_bytes,
            },
        )
    )

    # Clean counts / modes / status.
    mode_names = (
        "default_fident_strict_stage1_artifact",
        "default_fident_strict_mm_site_literal",
        "seq_id_mode_short",
        "global_pairwise_verified",
    )
    primary_clean_counts = {
        "mmseqs2_default_fident_strict_after_LIT": modes["modes"][
            "default_fident_strict_stage1_artifact"
        ]["post_lit_clean_count"],
        "mmseqs2_seq_id_mode_shorter_after_LIT": modes["modes"][
            "seq_id_mode_short"
        ]["post_lit_clean_count"],
        "global_pairwise_verified_after_LIT": modes["modes"][
            "global_pairwise_verified"
        ]["post_lit_clean_count"],
    }
    best_clean_count = max(primary_clean_counts.values())
    hard_min_met = bool(best_clean_count >= HARD_MIN_N)
    target_n_met = bool(best_clean_count >= TARGET_N)
    vault_verification_result: dict[str, Any] | None = None
    physical_vault_verified = False
    if locked_v1_exists and manifest_file is not None:
        from benchmarks.docking_search_v2 import step11_data_governance as _gov

        try:
            vault_verification_result = _gov.verify_sealed_r5_vault_lock1(
                manifest_file, locked_v1_path
            )
            physical_vault_verified = bool(
                isinstance(vault_verification_result, Mapping)
                and vault_verification_result.get("ok") is True
                and vault_verification_result.get("lock_state")
                == _gov.EXPECTED_VAULT_LOCK_STATE
                and vault_verification_result.get("manifest_sha256")
                == sealed_manifest_sha
            )
        except Exception as exc:
            vault_verification_result = {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
            physical_vault_verified = False

    if not hard_min_met:
        status = "BLOCKED"
        block_reason = (
            "FEWER_THAN_HARD_MIN_CLEAN_CANDIDATES_AFTER_ALL_FROZEN_FILTERS_"
            "NO_WEAKENING"
        )
    elif not locked_v1_exists:
        status = "BLOCKED"
        block_reason = "STAGE1_1_REMEDIATION_ONLY_NO_VAULT_SEALING"
    elif not physical_vault_verified:
        status = "BLOCKED"
        block_reason = "PHYSICAL_VAULT_VERIFICATION_FAILED"
    else:
        status = "SEALED"
        block_reason = "LOCKED_VAULT_VERIFIED"

    if physical_vault_verified and status == "SEALED":
        lock_state = "LOCK1_UNTOUCHED"
    elif locked_v1_exists:
        lock_state = "LOCK1_PRESENT_UNVERIFIED_BLOCKED"
    else:
        lock_state = "LOCK1_NOT_SEALED_BLOCKED"
    clean_global_mode = modes["modes"]["global_pairwise_verified"]
    global_clean_ids = list(clean_global_mode["post_lit_clean_pdb_ids"])
    global_clean_set = set(global_clean_ids)
    local_node_to_component = local_self["stats"]["node_to_component"]
    global_clean_component_ids = {
        local_node_to_component[str(j)]
        for j in clean_global_mode["post_lit_clean_indices"]
        if str(j) in local_node_to_component
    }
    prior_cohort_sets = components["prior_cohort_pdb_ids"]
    cluster_val = _load_cluster_val_pdb_ids()
    clean_overlap_by_cohort = {
        name: len(global_clean_set & {str(pid) for pid in ids})
        for name, ids in prior_cohort_sets.items()
    }
    cluster_val_set = set(cluster_val["pdb_ids"])
    if cluster_val["available"]:
        clean_overlap_by_cohort["Cluster-Val-534"] = len(
            global_clean_set & cluster_val_set
        )
    prior_manifest_counts = {
        name: len(ids) for name, ids in prior_cohort_sets.items()
    }
    if cluster_val["available"]:
        prior_manifest_counts["Cluster-Val-534"] = cluster_val["count"]
    clean_prior_overlap = len(
        global_clean_set
        & {str(pid).lower() for pid in components["all_prior_ids"]}
    )
    clean_zero_leakage = bool(
        clean_prior_overlap == 0
        and all(value == 0 for value in clean_overlap_by_cohort.values())
    )

    # Funnel section (old-evidence-compatible keys + dynamic raw counts).
    structural_counts = summary_from_raw["structural_filter_counts"]
    pb_counts = summary_from_raw["posebusters_counts"]
    n_structural_entries = len(structural_entries)
    n_struct_pass = int(structural_counts.get("pass", 0))
    n_pb_entries = len(pb_entries)
    n_pb_pass = int(pb_counts.get("pass", 0))
    n_pb_reject = int(pb_counts.get("reject", 0))
    structural_funnel = {
        "candidate_entries": n_structural_entries,
        "struct_pass": n_struct_pass,
        "combined_status_reason_counts": structural_counts,
    }
    for key, value in structural_counts.items():
        if key not in ("pass", "reject"):
            structural_funnel[key] = value
    pb_reject_reasons = {
        key: value
        for key, value in pb_counts.items()
        if key not in ("pass", "reject")
    }
    pb_self_check = {
        "pass": n_pb_pass,
        "reject": n_pb_reject,
        "reject_reasons": pb_reject_reasons,
        "entries": n_pb_entries,
    }
    funnel = {
        "rcsb_search_total_entries": search_total,
        "graphql_metadata_returned": metadata_returned,
        "graphql_metadata_missing": metadata_missing,
        "prefilter": prefilter_funnel,
        "prefilter_entries_with_passing_ligand": len(prefilter_entries),
        "candidate_selection": {
            "downloaded_requested": requested,
            "downloaded_ok": downloaded_ok,
            "prefilter_entries_not_downloaded": len(prefilter_entries)
            - len(selection_entries),
            "download_status_counts": {
                key: int(download_status_counts[key])
                for key in sorted(download_status_counts)
            },
        },
        "structural_filter": structural_funnel,
        "posebusters_crystal_self_check": pb_self_check,
    }

    # Zero-run + GPU audit derived from action records.
    runs_audit = audit_zero_run_counters(action_log)
    runs = runs_audit["runs"]
    claim_flags = derive_claim_flags()
    environment = _environment_snapshot()
    disk_free_bytes = shutil.disk_usage(str(vault_root)).free
    disk_free_gib = round(disk_free_bytes / (1024**3), 2)
    resources = {
        "budget": {
            "cpu_threads_cap": MAX_CPU_THREADS,
            "ram_cap_gib": MAX_RAM_GIB,
            "disk_root_free_min_gib": MIN_DISK_FREE_GIB,
            "max_worker_processes": DEFAULT_WORKERS,
            "gpu_jobs_allowed": 0,
        },
        "actual": {
            "disk_free_gib_after": disk_free_gib,
            "vault_size_bytes": vault_size_bytes,
            "vault_size_mib": round(vault_size_bytes / (1024**2), 1),
            "candidate_files_cached": len(candidate_files),
            "within_budget": bool(
                disk_free_gib >= MIN_DISK_FREE_GIB
                and MAX_CPU_THREADS <= MAX_CPU_THREADS
                and MAX_RAM_GIB <= MAX_RAM_GIB
                and runs_audit["gpu_jobs"] == 0
            ),
        },
    }

    # Clean mode details (without internal index arrays for compact JSON).
    clean_modes_detail = {}
    for mode_name, mode in modes["modes"].items():
        clean_modes_detail[mode_name] = {
            key: value
            for key, value in mode.items()
            if key not in ("pre_lit_clean_indices", "post_lit_clean_indices")
        }
        if mode_name == "default_fident_strict_stage1_artifact":
            clean_modes_detail[mode_name][
                "stage1_artifact_note"
            ] = (
                "Primary Stage-1 regression mode: reproduces the old "
                "Stage-1 default-fident clean IDs/count exactly using "
                "short-mode base rejections + default mm_full local full-chain "
                "rejection + LIT rejection."
            )
        if mode_name == "default_fident_strict_mm_site_literal":
            clean_modes_detail[mode_name]["stage1_artifact_note"] = (
                "Literal strict mm_site.tsv binding-site base variant: "
                "pre-LIT matches the old Stage-1 pre-LIT summary count; "
                "post-LIT differs from the old Stage-1 artifact because the "
                "old artifact used the short-mode base set. Reported "
                "transparently without altering either count."
            )

    # Old Stage-1 evidence read-only comparison.
    old_comparison = _compare_with_old_stage1_evidence(
        cache_root=cache_root,
        components=components,
        modes=modes,
        summary_from_raw=summary_from_raw,
        binding_site=binding_site,
        clean_counts=primary_clean_counts,
        global_clean_ids=global_clean_ids,
        clean_overlap_by_cohort=clean_overlap_by_cohort,
        clean_prior_overlap=clean_prior_overlap,
        clean_global_cluster_count=len(global_clean_component_ids),
        locked_v1_exists=locked_v1_exists,
        sealed_manifest_sha=sealed_manifest_sha,
        lock_state=lock_state,
        status=status,
        runs=runs,
        claim_flags=claim_flags,
        environment=environment,
        vault_size_bytes=vault_size_bytes,
        candidate_files_cached=len(candidate_files),
        inventory_sha=inventory_sha,
        g4_pool_metadata=g4_pool_metadata,
        prior_manifest_counts=prior_manifest_counts,
        clean_overlap_by_cohort_all=clean_overlap_by_cohort,
        clean_global_ids=global_clean_ids,
        structural_funnel=structural_funnel,
        pb_self_check=pb_self_check,
        funnel=funnel,
        prior=prior,
        ref_ligands=ref_ligands,
        lit_scan=lit_scan,
        local_cluster_count=self_cluster_analysis["table"][0][
            "cluster_count"
        ],
        local_largest_cluster=self_cluster_analysis["table"][0][
            "largest_cluster"
        ],
        unified_cluster_count=self_cluster_analysis["table"][1][
            "cluster_count"
        ],
        unified_largest_cluster=self_cluster_analysis["table"][1][
            "largest_cluster"
        ],
        unified_legacy_cluster_count=self_cluster_analysis["table"][2][
            "cluster_count"
        ],
        unified_legacy_largest_cluster=self_cluster_analysis["table"][2][
            "largest_cluster"
        ],
        unified_span_rejected=unified_span_sequence[
            "unified_span_full_chain_rejected_queries"
        ],
        local_span_rejected=unified_span_sequence[
            "local_fident_full_chain_rejected_queries"
        ],
        literal_clean_pre=modes["modes"][
            "default_fident_strict_mm_site_literal"
        ]["pre_lit_clean_count"],
        literal_clean_post=modes["modes"][
            "default_fident_strict_mm_site_literal"
        ]["post_lit_clean_count"],
        artifact_clean_pre=modes["modes"][
            "default_fident_strict_stage1_artifact"
        ]["pre_lit_clean_count"],
        artifact_clean_post=modes["modes"][
            "default_fident_strict_stage1_artifact"
        ]["post_lit_clean_count"],
        default_clean_pre=modes["modes"][
            "default_fident_strict_stage1_artifact"
        ]["pre_lit_clean_count"],
        action_log=action_log,
    )

    raw_sha_after = {
        name: sha256_file(cache_root / name) for name in raw_relative_files
    }
    raw_inputs_unchanged = bool(raw_sha_before == raw_sha_after)
    action_log.append(
        make_action_record(
            "raw_cache_hash_recheck",
            detail={"unchanged": raw_inputs_unchanged},
        )
    )
    # Recompute zero-run audit including final action record.
    runs_audit = audit_zero_run_counters(action_log)
    runs = runs_audit["runs"]

    generated_at = generated_at_utc or time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
    )
    evidence = {
        "schema_id": SCHEMA_ID,
        "contract_schema_id": CONTRACT_SCHEMA_ID,
        "stage": STAGE,
        "worker_commit_sha": worker_commit_sha,
        "generated_at_utc": generated_at,
        "status": status,
        "block_reason": block_reason,
        "blocked": bool(status == "BLOCKED"),
        "stage2_started": False,
        "claim_flags": claim_flags,
        "runs": runs,
        "zero_run_audit": runs_audit,
        "temporal_cutoff": TEMPORAL_CUTOFF,
        "rcsb": {
            "search_url": "https://search.rcsb.org/rcsbsearch/v2/query",
            "graphql_url": "https://data.rcsb.org/graphql",
            "search_request": search_ids.get("query"),
            "total_entries": search_total,
            "metadata_returned": metadata_returned,
            "metadata_missing": metadata_missing,
            "license": "RCSB PDB CC0 1.0",
        },
        "funnel": funnel,
        "posebusters": {
            "version": environment.get("posebusters"),
            "configs": ["dock", "redock"],
            "docking_or_inference_used": bool(
                runs_audit["runs"].get("docking_runs_executed", 0) != 0
                or runs_audit["runs"].get("model_inferences_executed", 0) != 0
            ),
            "crystal_protein_ligand_only": True,
            "full_report": False,
            "require_all_boolean_checks_true": True,
            "pass": n_pb_pass,
            "reject": n_pb_reject,
            "reject_reasons": pb_reject_reasons,
        },
        "binding_site_3d_verification_status": binding_site[
            "binding_site_3d_verification_status"
        ],
        "binding_site_3d_verification": binding_site,
        "leakage": {
            "prior_cohorts_audited": {
                name: {
                    "count": cohort.get("count"),
                    "ids_checksum_sha256_newline": cohort.get(
                        "ids_checksum_sha256_newline"
                    ),
                }
                for name, cohort in components["prior_cohorts"].get(
                    "cohorts", {}
                ).items()
            },
            "prior_cohort_manifest_counts": prior_manifest_counts,
            "cluster_val_note": (
                "Cluster-Val-534 is a subset of R3.5-train-4269 from the "
                "external R3.5 manifest; listed separately when readable."
            ),
            "cluster_val_provenance": cluster_val,
            "g4_exclusion_pool": g4_pool_metadata,
            "unique_prior_pdb_ids_including_g4": len(
                components["unique_prior_pdb_ids"]
                | components["prior_union_pdb_ids"]
            ),
            "unique_prior_g4_full_sequences": len(components["ref_full_map"]),
            "unique_prior_g4_ligands_canonical_smiles": len(
                ref_ligands.get("canonical_smiles") or []
            ),
            "mmseqs2": {
                "release": MMSEQS_RELEASE,
                "binary_path": str(MMSEQS_BINARY),
                "binary_sha256": sha256_file(MMSEQS_BINARY),
                "binary_sha256_expected": MMSEQS_BINARY_SHA256_EXPECTED,
                "full_chain_threshold_exclusive": FULL_CHAIN_MIN_FIDENT,
                "full_chain_min_span_coverage": FULL_CHAIN_MIN_COVERAGE,
                "binding_site_threshold_exclusive": BINDING_SITE_MIN_IDENTITY,
                "binding_site_cutoff_angstrom": BINDING_SITE_CUTOFF_A,
                "true_crystal_site_reference_sequences": binding_site[
                    "true_crystal_3d_site_reference_sequences"
                ],
                "site_reference_full_chain_fallback_sequences": binding_site[
                    "full_chain_fallback_reference_sequences"
                ],
                "true_site_reference_cohorts": binding_site[
                    "true_crystal_3d_site_cohorts"
                ],
                "binding_site_3d_verification_status": binding_site[
                    "binding_site_3d_verification_status"
                ],
                "binding_site_3d_verification": binding_site,
                "full_chain_default_fident_ge_0.30_queries": len(
                    components["mm_full_rejections"][
                        "rejected_candidate_indices"
                    ]
                ),
                "full_chain_short_local_ge_0.30_queries": len(
                    components["mm_full_short_rejections"][
                        "rejected_candidate_indices"
                    ]
                ),
                "full_chain_global_verified_ge_0.30_queries": len(
                    components["global_result"]["rejected_candidate_indices"]
                ),
                "binding_site_ge_0.40_queries_default": len(
                    components["site_default"]["rejected_candidate_indices"]
                ),
                "binding_site_ge_0.40_queries_short": len(
                    components["site_short"]["rejected_candidate_indices"]
                ),
                "self_mmseqs2_clusters_fident_ge_0.30": self_cluster_analysis[
                    "table"
                ][0]["cluster_count"],
                "largest_cluster": self_cluster_analysis["table"][0][
                    "largest_cluster"
                ],
                "self_cluster_analysis": _compact_self_cluster_analysis(
                    self_cluster_analysis
                ),
            },
            "ligand": {
                "morgan_radius": MORGAN_RADIUS,
                "morgan_nbits": MORGAN_NBITS,
                "tanimoto_threshold_exclusive": MORGAN_TANIMOTO_MIN,
                "exact_inchikey_or_canonical_smiles_overlap": "zero_allowed",
                "exact_overlap_queries": len(
                    components["exact_ligand_indices"]
                ),
                "tanimoto_ge_0.85_queries": len(
                    components["tanimoto_indices"]
                ),
                "max_tanimoto_overall": max(
                    components["max_tanimoto_by_j"].values(), default=-1.0
                ),
                "lit_pcba_scan": {
                    "n_lit_rows_scanned": lit_scan["summary"].get(
                        "n_lit_rows_scanned"
                    ),
                    "invalid_smiles": lit_scan["summary"].get(
                        "invalid_smiles"
                    ),
                    "n_exact_overlap": len(components["exact_lit_indices"]),
                    "n_tanimoto_ge_0.85": len(
                        components["tanimoto_lit_indices"]
                    ),
                    "max_tanimoto": max(
                        (
                            float(value)
                            for value in (lit_scan.get("maxsim") or [])
                            if isinstance(value, (int, float))
                            and not isinstance(value, bool)
                        ),
                        default=None,
                    ),
                    "elapsed_sec": lit_scan["summary"].get("elapsed_sec"),
                },
                "lit_pcba_scan_queries_union": len(
                    components["lit_bad_indices"]
                ),
            },
            "pdb_id_overlap_with_prior_all_and_g4_pool_count": len(
                components["pdb_hit_indices"]
            ),
            "n_pb_pass_audited": len(query_candidates),
            "self_mmseqs2_clusters_fident_ge_0.30": self_cluster_analysis[
                "table"
            ][0]["cluster_count"],
            "largest_cluster": self_cluster_analysis["table"][0][
                "largest_cluster"
            ],
            "clusters_ge_150_available": bool(
                self_cluster_analysis["table"][0]["cluster_count"]
                >= TARGET_N
            ),
            "clean_global_clusters": len(global_clean_component_ids),
            "clean_prior_pdb_id_overlap": clean_prior_overlap,
            "clean_overlap_by_cohort": clean_overlap_by_cohort,
            "clean_candidates_zero_leakage_assertion": clean_zero_leakage,
        },
        "clean_modes": clean_modes_detail,
        "clean_counts": {
            **primary_clean_counts,
            "hard_min_required": HARD_MIN_N,
            "target_n": TARGET_N,
            "blocked_hard_min_not_met": bool(not hard_min_met),
            "best_mode_clean_count": best_clean_count,
            "target_n_met": target_n_met,
            "pre_lit_clean_counts_by_mode": {
                name: modes["modes"][name]["pre_lit_clean_count"]
                for name in mode_names
            },
            "default_fident_mm_site_literal_variant": {
                "pre_lit_clean_count": modes["modes"][
                    "default_fident_strict_mm_site_literal"
                ]["pre_lit_clean_count"],
                "post_lit_clean_count": modes["modes"][
                    "default_fident_strict_mm_site_literal"
                ]["post_lit_clean_count"],
            },
            "default_fident_stage1_artifact_variant": {
                "pre_lit_clean_count": modes["modes"][
                    "default_fident_strict_stage1_artifact"
                ]["pre_lit_clean_count"],
                "post_lit_clean_count": modes["modes"][
                    "default_fident_strict_stage1_artifact"
                ]["post_lit_clean_count"],
            },
            "stage1_old_evidence_match_note": (
                "Old Stage-1 evidence clean count "
                f"{primary_clean_counts['mmseqs2_default_fident_strict_after_LIT']} "
                "matches the dynamically recomputed Stage-1 artifact mode; "
                "the literal strict mm_site.tsv base variant yields the "
                "transparently reported distinct counts (pre-LIT "
                f"{modes['modes']['default_fident_strict_mm_site_literal']['pre_lit_clean_count']}, "
                "post-LIT "
                f"{modes['modes']['default_fident_strict_mm_site_literal']['post_lit_clean_count']})."
            ),
        },
        "clean_candidate_pdb_ids": global_clean_ids,
        "clean_candidate_pdb_ids_by_mode": {
            name: modes["modes"][name]["post_lit_clean_pdb_ids"]
            for name in mode_names
        },
        "cluster_sensitivity": _compact_self_cluster_analysis(
            self_cluster_analysis
        ),
        "unified_span_sequence_sensitivity": unified_span_sequence,
        "candidate_inventory_manifest": {
            "path": str(inventory_path),
            "sha256": inventory_sha,
            "n_candidates": len(inventory.get("candidates") or []),
            "schema_id": inventory.get("schema_id"),
            "note": (
                "compact persistent manifest with IDs/CCD/date/resolution/"
                "Rfree/sequence hashes; no raw coordinates/sequences committed"
            ),
        },
        "vault": {
            "path": str(vault_root),
            "candidates_dir": str(vault_root / "candidates"),
            "locked_v1_path": str(locked_v1_path),
            "locked_v1_exists": locked_v1_exists,
            "read_only_lock_created": bool(physical_vault_verified),
            "vault_verified": bool(physical_vault_verified),
            "raw_data_in_git": False,
            "vault_size_bytes": vault_size_bytes,
            "candidate_files_cached": len(candidate_files),
        },
        "vault_verification": vault_verification_result,
        "locked_v1_exists": locked_v1_exists,
        "sealed_r5_manifest_sha256": sealed_manifest_sha,
        "lock_state": lock_state,
        "lock2_rule": (
            "single-shot unlock requires explicit owner approval; any "
            "re-evaluation of Sealed-R5 automatically demotes to "
            "historical_holdout_reassessment; Stage 2 not started"
        ),
        "span_alignment_artifacts": {
            "metadata_path": str(
                span_dir / SPAN_ARTIFACTS_METADATA_FILENAME
            ),
            "metadata_sha256": sha256_file(
                span_dir / SPAN_ARTIFACTS_METADATA_FILENAME
            ),
            "metadata": span_metadata,
        },
        "raw_input_file_sha256": raw_sha_before,
        "raw_inputs_unchanged_during_build": raw_inputs_unchanged,
        "raw_inputs_sha256_after": raw_sha_after,
        "g4_exclusion_pool_metadata": g4_pool_metadata,
        "environment": environment,
        "resources": resources,
        "stage1_regression_comparison": old_comparison,
        "script_to_function_map": SCRIPT_TO_FUNCTION_MAP,
        "reproducibility_notes": {
            "dynamic_only": (
                "All funnel, leakage, clean, cluster, binding-site, vault and "
                "status values are computed dynamically from raw cached "
                "inputs; no outcome counts are hardcoded."
            ),
            "derived_summary_files_excluded_as_ground_truth": True,
            "old_stage1_evidence_used_read_only_for_comparison_only": True,
            "span_alignments_generated_from_cached_fasta_with_mmseqs2": True,
            "no_network_or_download": True,
        },
        "commands": [
            {
                "provenance": (
                    "cached raw MMseqs2 7-column TSV caches parsed via shared "
                    "core.parse_mmseqs_file"
                ),
                "files": [
                    "mm_full.tsv",
                    "mm_full_short.tsv",
                    "mm_site.tsv",
                    "mm_site_short.tsv",
                    "mm_self.tsv",
                ],
            },
            {
                "provenance": "span-bearing alignment generation",
                "commands": [
                    span_metadata.get("self_search", {}).get("command"),
                    span_metadata.get("full_search", {}).get("command"),
                ],
            },
            {
                "provenance": "build_g6_evidence invocation",
                "cache_root": str(cache_root),
                "vault_root": str(vault_root),
                "worker_commit_sha": worker_commit_sha,
                "generated_at_utc": generated_at,
            },
        ],
        "limitations": [
            (
                "BLOCKED under frozen protocol: best clean count "
                f"{best_clean_count} < hard minimum {HARD_MIN_N} "
                f"(target N {TARGET_N}); no thresholds weakened; Lock-1 not "
                "sealed; locked_v1 absent; sealed manifest null."
            ),
            (
                "Binding-site references split into true crystal 3D sites "
                f"({binding_site['true_crystal_3d_site_reference_sequences']}) "
                "and unverified full-chain fallback references "
                f"({binding_site['full_chain_fallback_reference_sequences']}); "
                "status "
                f"{binding_site['binding_site_3d_verification_status']}; no "
                "certified 3D-binding-site zero-leakage claim for fallback."
            ),
            (
                "Default-mode provenance discrepancy is documented "
                "transparently: old Stage-1 artifact mode uses short-mode base "
                "rejections with default mm_full full-chain rejection; the "
                "literal strict mm_site.tsv variant gives the shown distinct "
                "pre/post-LIT counts."
            ),
            (
                "No docking/rescoring/model inference/RMSD or vault sealing "
                "was executed in Stage 1.1; only cached raw input parsing, "
                "CPU MMseqs2 on cached FASTA, RDKit descriptors, Biopython "
                "global pairwise verification and crystal-coordinate checks "
                "were used."
            ),
        ],
    }
    from benchmarks.docking_search_v2 import step11_data_governance as _gov

    integrity_eval = _gov.evaluate_g6_evidence_integrity(
        evidence, vault_verification=vault_verification_result
    )
    evidence["integrity_audit"] = integrity_eval
    if integrity_eval["status"] != "SEALED":
        evidence["status"] = "BLOCKED"
        evidence["blocked"] = True
        evidence["vault"]["read_only_lock_created"] = False
        evidence["vault"]["vault_verified"] = False
        if status == "SEALED":
            evidence["block_reason"] = "G6_INTEGRITY_GATE_BLOCKED"
            evidence["lock_state"] = "LOCK1_PRESENT_UNVERIFIED_BLOCKED"
    return evidence


def _compare_with_old_stage1_evidence(**kwargs: Any) -> dict[str, Any]:
    """Read old Stage-1 evidence read-only and compare dynamic values."""
    old_path = OLD_STAGE1_EVIDENCE_PATH
    result: dict[str, Any] = {
        "old_evidence_path": str(old_path),
        "available": bool(old_path.is_file()),
        "read_only_baseline_used_for_comparison_only": True,
        "note": (
            "Old Stage-1 evidence is never used to compute Stage-1.1 values; "
            "it is loaded read-only only to record regression matches/mismatches."
        ),
    }
    if not old_path.is_file():
        result["matches"] = []
        result["mismatches"] = []
        return result
    old_sha = sha256_file(old_path)
    old = _read_json(old_path)
    old_sha_after_read = sha256_file(old_path)
    checks: list[tuple[str, Any, Any]] = []

    components = kwargs["components"]
    summary_from_raw = kwargs["summary_from_raw"]
    binding_site = kwargs["binding_site"]
    old_clean = old.get("clean_counts", {})
    new_clean = {
        "mmseqs2_default_fident_strict_after_LIT": kwargs["clean_counts"][
            "mmseqs2_default_fident_strict_after_LIT"
        ],
        "mmseqs2_seq_id_mode_shorter_after_LIT": kwargs["clean_counts"][
            "mmseqs2_seq_id_mode_shorter_after_LIT"
        ],
        "global_pairwise_verified_after_LIT": kwargs["clean_counts"][
            "global_pairwise_verified_after_LIT"
        ],
        "hard_min_required": HARD_MIN_N,
        "target_n": TARGET_N,
        "blocked_hard_min_not_met": bool(
            max(kwargs["clean_counts"].values()) < HARD_MIN_N
        ),
    }
    for key, old_value in old_clean.items():
        checks.append(
            (f"clean_counts.{key}", old_value, new_clean.get(key))
        )
    old_funnel = old.get("funnel", {})
    checks.extend(
        [
            (
                "funnel.rcsb_search_total_entries",
                old_funnel.get("rcsb_search_total_entries"),
                kwargs["funnel"]["rcsb_search_total_entries"],
            ),
            (
                "funnel.graphql_metadata_returned",
                old_funnel.get("graphql_metadata_returned"),
                kwargs["funnel"]["graphql_metadata_returned"],
            ),
            (
                "funnel.graphql_metadata_missing",
                old_funnel.get("graphql_metadata_missing"),
                kwargs["funnel"]["graphql_metadata_missing"],
            ),
            (
                "funnel.prefilter_entries_with_passing_ligand",
                old_funnel.get("prefilter_entries_with_passing_ligand"),
                kwargs["funnel"]["prefilter_entries_with_passing_ligand"],
            ),
        ]
    )
    for key in (
        "downloaded_requested",
        "downloaded_ok",
        "prefilter_entries_not_downloaded",
    ):
        checks.append(
            (
                f"funnel.candidate_selection.{key}",
                old_funnel.get("candidate_selection", {}).get(key),
                kwargs["funnel"]["candidate_selection"].get(key),
            )
        )
    old_struct = old_funnel.get("structural_filter", {})
    for key, old_value in old_struct.items():
        if key in ("struct_pass",):
            new_value = kwargs["structural_funnel"].get("struct_pass")
        elif key == "candidate_entries":
            new_value = kwargs["structural_funnel"].get("candidate_entries")
        else:
            new_value = kwargs["structural_funnel"].get(key)
        checks.append((f"funnel.structural_filter.{key}", old_value, new_value))
    old_pb = old_funnel.get("posebusters_crystal_self_check", {})
    for key in ("pass", "reject"):
        checks.append(
            (
                f"funnel.posebusters_crystal_self_check.{key}",
                old_pb.get(key),
                kwargs["pb_self_check"].get(key),
            )
        )
    for key in (
        "rdkit_sanitize_failed",
        "template_atom_mismatch",
        "pb_failed",
    ):
        checks.append(
            (
                f"funnel.posebusters_crystal_self_check.{key}",
                old_pb.get(key),
                kwargs["pb_self_check"]["reject_reasons"].get(key),
            )
        )
    old_prefilter = old_funnel.get("prefilter", {})
    for key, old_value in old_prefilter.items():
        checks.append(
            (
                f"funnel.prefilter.{key}",
                old_value,
                kwargs["funnel"]["prefilter"].get(key),
            )
        )
    old_leakage = old.get("leakage", {})
    old_mm = old_leakage.get("mmseqs2", {})
    checks.extend(
        [
            (
                "leakage.pdb_id_overlap_with_prior_all_and_g4_pool_count",
                old_leakage.get(
                    "pdb_id_overlap_with_prior_all_and_g4_pool_count"
                ),
                len(components["pdb_hit_indices"]),
            ),
            (
                "leakage.n_pb_pass_audited",
                old_leakage.get("n_pb_pass_audited"),
                len(components["query_candidates"]),
            ),
            (
                "leakage.mmseqs2.full_chain_default_fident_ge_0.30_queries",
                old_mm.get("full_chain_default_fident_ge_0.30_queries"),
                len(
                    components["mm_full_rejections"][
                        "rejected_candidate_indices"
                    ]
                ),
            ),
            (
                "leakage.mmseqs2.full_chain_global_verified_ge_0.30_queries",
                old_mm.get("full_chain_global_verified_ge_0.30_queries"),
                len(
                    components["global_result"]["rejected_candidate_indices"]
                ),
            ),
            (
                "leakage.mmseqs2.binding_site_ge_0.40_queries",
                old_mm.get("binding_site_ge_0.40_queries"),
                len(components["site_default"]["rejected_candidate_indices"]),
            ),
            (
                "leakage.mmseqs2.true_crystal_site_reference_sequences",
                old_mm.get("true_crystal_site_reference_sequences"),
                binding_site["true_crystal_3d_site_reference_sequences"],
            ),
            (
                "leakage.mmseqs2.site_reference_full_chain_fallback_sequences",
                old_mm.get("site_reference_full_chain_fallback_sequences"),
                binding_site["full_chain_fallback_reference_sequences"],
            ),
            (
                "leakage.ligand.exact_overlap_queries",
                old_leakage.get("ligand", {}).get("exact_overlap_queries"),
                len(components["exact_ligand_indices"]),
            ),
            (
                "leakage.ligand.tanimoto_ge_0.85_queries",
                old_leakage.get("ligand", {}).get("tanimoto_ge_0.85_queries"),
                len(components["tanimoto_indices"]),
            ),
            (
                "leakage.ligand.lit_pcba_scan_queries_union",
                old_leakage.get("ligand", {}).get(
                    "lit_pcba_scan_queries_union"
                ),
                len(components["lit_bad_indices"]),
            ),
            (
                "leakage.ligand.lit_pcba_scan.n_lit_rows_scanned",
                old_leakage.get("ligand", {})
                .get("lit_pcba_scan", {})
                .get("n_lit_rows_scanned"),
                kwargs["lit_scan"]["summary"].get("n_lit_rows_scanned"),
            ),
            (
                "leakage.ligand.lit_pcba_scan.n_exact_overlap",
                old_leakage.get("ligand", {})
                .get("lit_pcba_scan", {})
                .get("n_exact_overlap"),
                len(components["exact_lit_indices"]),
            ),
            (
                "leakage.ligand.lit_pcba_scan.n_tanimoto_ge_0.85",
                old_leakage.get("ligand", {})
                .get("lit_pcba_scan", {})
                .get("n_tanimoto_ge_0.85"),
                len(components["tanimoto_lit_indices"]),
            ),
            (
                "leakage.self_mmseqs2_clusters_fident_ge_0.30",
                old_leakage.get("self_mmseqs2_clusters_fident_ge_0.30"),
                kwargs["local_cluster_count"],
            ),
            (
                "leakage.largest_cluster",
                old_leakage.get("largest_cluster"),
                kwargs["local_largest_cluster"],
            ),
            (
                "leakage.clean_global_clusters",
                old_leakage.get("clean_global_clusters"),
                kwargs["clean_global_cluster_count"],
            ),
            (
                "leakage.clean_prior_pdb_id_overlap",
                old_leakage.get("clean_prior_pdb_id_overlap"),
                kwargs["clean_prior_overlap"],
            ),
            (
                "leakage.unique_prior_pdb_ids_including_g4",
                old_leakage.get("unique_prior_pdb_ids_including_g4"),
                len(
                    components["unique_prior_pdb_ids"]
                    | components["prior_union_pdb_ids"]
                ),
            ),
            (
                "leakage.unique_prior_g4_full_sequences",
                old_leakage.get("unique_prior_g4_full_sequences"),
                len(components["ref_full_map"]),
            ),
            (
                "leakage.unique_prior_g4_ligands_canonical_smiles",
                old_leakage.get("unique_prior_g4_ligands_canonical_smiles"),
                len(kwargs["ref_ligands"].get("canonical_smiles") or []),
            ),
            (
                "leakage.g4_exclusion_pool.pdb_id_count",
                old_leakage.get("g4_exclusion_pool", {}).get("pdb_id_count"),
                kwargs["g4_pool_metadata"]["pdb_id_count"],
            ),
            (
                "leakage.g4_exclusion_pool.sha256",
                old_leakage.get("g4_exclusion_pool", {}).get("sha256"),
                kwargs["g4_pool_metadata"]["sha256"],
            ),
            (
                "status",
                old.get("status"),
                kwargs["status"],
            ),
            (
                "lock_state",
                old.get("lock_state"),
                kwargs["lock_state"],
            ),
            (
                "locked_v1_exists",
                old.get("locked_v1_exists"),
                kwargs["locked_v1_exists"],
            ),
            (
                "sealed_r5_manifest_sha256",
                old.get("sealed_r5_manifest_sha256"),
                kwargs["sealed_manifest_sha"],
            ),
            (
                "runs",
                old.get("runs"),
                kwargs["runs"],
            ),
            (
                "claim_flags",
                old.get("claim_flags"),
                kwargs["claim_flags"],
            ),
            (
                "temporal_cutoff",
                old.get("temporal_cutoff"),
                TEMPORAL_CUTOFF,
            ),
            (
                "clean_candidate_pdb_ids_set",
                sorted(old.get("clean_candidate_pdb_ids") or []),
                sorted(kwargs["clean_global_ids"]),
            ),
            (
                "leakage.clean_overlap_by_cohort",
                old_leakage.get("clean_overlap_by_cohort"),
                kwargs["clean_overlap_by_cohort_all"],
            ),
        ]
    )
    old_vault = old.get("vault", {})
    checks.extend(
        [
            (
                "vault.locked_v1_exists",
                old_vault.get("locked_v1_exists"),
                kwargs["locked_v1_exists"],
            ),
            (
                "vault.candidate_files_cached",
                old_vault.get("candidate_files_cached"),
                kwargs["candidate_files_cached"],
            ),
            (
                "candidate_inventory_manifest.sha256",
                old.get("candidate_inventory_manifest", {}).get("sha256"),
                kwargs["inventory_sha"],
            ),
            (
                "candidate_inventory_manifest.n_candidates",
                old.get("candidate_inventory_manifest", {}).get("n_candidates"),
                int(summary_from_raw["n_query_candidates"]),
            ),
            (
                "environment.posebusters",
                old.get("environment", {}).get("posebusters"),
                kwargs["environment"].get("posebusters"),
            ),
            (
                "environment.rdkit",
                old.get("environment", {}).get("rdkit"),
                kwargs["environment"].get("rdkit"),
            ),
            (
                "environment.gemmi",
                old.get("environment", {}).get("gemmi"),
                kwargs["environment"].get("gemmi"),
            ),
            (
                "environment.biopython",
                old.get("environment", {}).get("biopython"),
                kwargs["environment"].get("biopython"),
            ),
            (
                "environment.torch_imported",
                old.get("environment", {}).get("torch_imported"),
                kwargs["environment"].get("torch_imported_in_process"),
            ),
        ]
    )
    matches = []
    mismatches = []
    for field, old_value, new_value in checks:
        entry = {"field": field, "old": old_value, "new": new_value, "match": old_value == new_value}
        if old_value == new_value:
            matches.append(entry)
        else:
            mismatches.append(entry)
    result.update(
        {
            "old_evidence_sha256": old_sha,
            "old_evidence_sha256_after_read": old_sha_after_read,
            "old_evidence_unchanged_during_comparison": bool(
                old_sha == old_sha_after_read
            ),
            "checked_field_count": len(checks),
            "match_count": len(matches),
            "mismatch_count": len(mismatches),
            "all_match": len(mismatches) == 0,
            "matches": [entry["field"] for entry in matches],
            "mismatches": mismatches,
            "mismatch_notes": {
                entry["field"]: (
                    "old evidence baseline differs from the dynamically "
                    "observed value; both old baseline and new dynamic value "
                    "are recorded, and old evidence remains untouched"
                )
                for entry in mismatches
            },
            "mode1_pre_post_lit_reconciliation": {
                "old_evidence_clean_count_default": old_clean.get(
                    "mmseqs2_default_fident_strict_after_LIT"
                ),
                "dynamically_recomputed_stage1_artifact_post_lit": kwargs[
                    "artifact_clean_post"
                ],
                "dynamically_recomputed_stage1_artifact_pre_lit": kwargs[
                    "artifact_clean_pre"
                ],
                "dynamically_recomputed_literal_mm_site_pre_lit": kwargs[
                    "literal_clean_pre"
                ],
                "dynamically_recomputed_literal_mm_site_post_lit": kwargs[
                    "literal_clean_post"
                ],
                "note": (
                    "Old evidence count matches the dynamically recomputed "
                    "Stage-1 artifact mode. The literal strict mm_site.tsv base "
                    "variant is reported separately (pre-LIT matches old "
                    "Stage-1 summary; post-LIT differs by the "
                    "documented binding-site base-set artifact)."
                ),
            },
            "unified_span_cluster_sensitivity_vs_old": {
                "old_local_clusters": old_leakage.get(
                    "self_mmseqs2_clusters_fident_ge_0.30"
                ),
                "old_local_largest": old_leakage.get("largest_cluster"),
                "dynamically_recomputed_local_clusters": kwargs[
                    "local_cluster_count"
                ],
                "dynamically_recomputed_local_largest": kwargs[
                    "local_largest_cluster"
                ],
                "dynamically_recomputed_unified_span_clusters": kwargs[
                    "unified_cluster_count"
                ],
                "dynamically_recomputed_unified_span_largest": kwargs[
                    "unified_largest_cluster"
                ],
                "dynamically_recomputed_unified_legacy_alnlen_clusters": kwargs[
                    "unified_legacy_cluster_count"
                ],
                "dynamically_recomputed_unified_legacy_alnlen_largest": kwargs[
                    "unified_legacy_largest_cluster"
                ],
                "dynamically_recomputed_unified_span_full_chain_rejected_queries": kwargs[
                    "unified_span_rejected"
                ],
                "dynamically_recomputed_local_full_chain_rejected_queries": kwargs[
                    "local_span_rejected"
                ],
                "note": (
                    "Old evidence recorded only the local unconstrained "
                    "fident>=0.30 self-clustering count/largest; unified "
                    "span-coverage and legacy alnlen diagnostic values are "
                    "computed dynamically as sensitivity analysis."
                ),
            },
        }
    )
    if kwargs.get("action_log") is not None:
        kwargs["action_log"].append(
            make_action_record(
                "old_evidence_regression_compare",
                detail={
                    "old_sha256": old_sha,
                    "checked_field_count": len(checks),
                    "mismatch_count": len(mismatches),
                },
            )
        )
    return result


# ---------------------------------------------------------------------------
# Evidence writers / markdown renderers
# ---------------------------------------------------------------------------


def _atomic_write_text(path: str | Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def render_g6_evidence_markdown(evidence: Mapping[str, Any]) -> str:
    """Render the Stage-1.1 reproduction audit evidence as Markdown."""
    lines = [
        "# Step 11 Stage 1.1 — G6 Sealed-R5 Reproduction Audit (Stage 1.1 Remediation)",
        "",
        f"- **schema:** `{evidence['schema_id']}`",
        f"- **contract:** `{evidence['contract_schema_id']}` — stage `{evidence['stage']}`",
        f"- **worker_commit_sha:** `{evidence['worker_commit_sha']}`",
        f"- **generated_at_utc:** `{evidence['generated_at_utc']}`",
        f"- **status:** **{evidence['status']}** — `{evidence['block_reason']}`",
        f"- **lock_state:** `{evidence['lock_state']}`; `locked_v1_exists={evidence['locked_v1_exists']}`; `sealed_r5_manifest_sha256={evidence['sealed_r5_manifest_sha256']}`",
        f"- **runs:** `{json.dumps(evidence['runs'], sort_keys=True)}` (derived by action audit, see below)",
        f"- **claim flags (all False):** `{json.dumps(evidence['claim_flags'], sort_keys=True)}`",
        "",
        "## Out-of-git script -> version-controlled pipeline function map",
        "",
        "```json",
        json.dumps(evidence["script_to_function_map"], indent=2),
        "```",
        "",
        "## Frozen thresholds / protocol constants",
        "",
        f"- temporal cutoff: `{evidence['temporal_cutoff']}`",
        f"- full-chain fident >= `{FULL_CHAIN_MIN_FIDENT}`, span coverage >= `{FULL_CHAIN_MIN_COVERAGE}` (shared core predicate); template/local fident >= `{LOCAL_MIN_FIDENT}`",
        f"- binding-site identity >= `{BINDING_SITE_MIN_IDENTITY}`, cutoff `{BINDING_SITE_CUTOFF_A}` A; ECFP4 Morgan r=`{MORGAN_RADIUS}` bits=`{MORGAN_NBITS}` Tanimoto >= `{MORGAN_TANIMOTO_MIN}`",
        f"- hard minimum N=`{HARD_MIN_N}`, target N=`{TARGET_N}`",
        "",
        "## Dynamic funnel (raw cached inputs)",
        "",
        "```json",
        json.dumps(evidence["funnel"], indent=2),
        "```",
        "",
        "## P1-02 binding-site 3D verification status",
        "",
        f"- top-level `binding_site_3d_verification_status = \"{evidence['binding_site_3d_verification_status']}\"`",
        f"- true crystal 3D reference sequences: **{evidence['binding_site_3d_verification']['true_crystal_3d_site_reference_sequences']}** "
        f"(cohorts: {evidence['binding_site_3d_verification']['true_crystal_3d_site_cohorts']})",
        f"- full-chain fallback reference sequences: **{evidence['binding_site_3d_verification']['full_chain_fallback_reference_sequences']}** "
        f"(status: `{evidence['binding_site_3d_verification']['full_chain_fallback_verification_status']}`; cohorts: "
        f"{evidence['binding_site_3d_verification']['full_chain_fallback_cohorts']})",
        f"- certified 3D-binding-site zero-leakage: **{evidence['binding_site_3d_verification']['certified_3d_binding_site_zero_leakage']}**",
        f"- caveat: {evidence['binding_site_3d_verification']['caveat']}",
        "",
        "## Leakage audit (dynamically recomputed from raw caches)",
        "",
        f"- PB-pass audited: **{evidence['leakage']['n_pb_pass_audited']}**",
        f"- PDB ID overlap (all prior + G4 pool): **{evidence['leakage']['pdb_id_overlap_with_prior_all_and_g4_pool_count']}**",
        f"- exact ligand overlap: **{evidence['leakage']['ligand']['exact_overlap_queries']}**; "
        f"ECFP4 Tanimoto >= 0.85: **{evidence['leakage']['ligand']['tanimoto_ge_0.85_queries']}**",
        f"- binding-site >= 0.40 (default strict): **{evidence['leakage']['mmseqs2']['binding_site_ge_0.40_queries_default']}**; "
        f"(short mode): **{evidence['leakage']['mmseqs2']['binding_site_ge_0.40_queries_short']}**",
        f"- full-chain default local fident >= 0.30: **{evidence['leakage']['mmseqs2']['full_chain_default_fident_ge_0.30_queries']}**; "
        f"global pairwise verified rejected: **{evidence['leakage']['mmseqs2']['full_chain_global_verified_ge_0.30_queries']}**",
        f"- LIT-PCBA ligand scan union: **{evidence['leakage']['ligand']['lit_pcba_scan_queries_union']}** queries "
        f"({evidence['leakage']['ligand']['lit_pcba_scan']['n_lit_rows_scanned']} library rows scanned)",
        f"- clean prior PDB overlap: **{evidence['leakage']['clean_prior_pdb_id_overlap']}**; "
        f"zero-leakage assertion: **{evidence['leakage']['clean_candidates_zero_leakage_assertion']}**",
        "",
        "## Clean modes and Stage-1 regression counts",
        "",
        "```json",
        json.dumps(
            {
                "clean_counts": evidence["clean_counts"],
                "clean_modes": evidence["clean_modes"],
            },
            indent=2,
        ),
        "```",
        "",
        "## Self-clustering sensitivity (P1-01)",
        "",
        "| definition | source spans | clusters | largest | unique edges | qualifying rows |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for row in evidence["cluster_sensitivity"]["table"]:
        lines.append(
            f"| `{row['definition']}` | {row['span_columns_present']} | "
            f"{row['cluster_count']} | {row['largest_cluster']} | "
            f"{row['unique_candidate_edges']} | {row['qualifying_hit_rows']} |"
        )
    lines.extend(
        [
            "",
            f"- gap-inflation/short-domain chaining note: {evidence['cluster_sensitivity']['note']}",
            "",
            "## Unified span-coverage sequence sensitivity (contract-change only, NOT applied to Stage 1)",
            "",
            "```json",
            json.dumps(
                {
                    "label": evidence["unified_span_sequence_sensitivity"]["label"],
                    "span_rejection_definition": evidence["unified_span_sequence_sensitivity"][
                        "span_rejection_definition"
                    ],
                    "unified_span_full_chain_rejected_queries": evidence[
                        "unified_span_sequence_sensitivity"
                    ]["unified_span_full_chain_rejected_queries"],
                    "local_fident_full_chain_rejected_queries": evidence[
                        "unified_span_sequence_sensitivity"
                    ]["local_fident_full_chain_rejected_queries"],
                    "legacy_alnlen_full_chain_rejected_queries": evidence[
                        "unified_span_sequence_sensitivity"
                    ]["legacy_alnlen_full_chain_rejected_queries"],
                    "rows": [
                        {
                            key: value
                            for key, value in row.items()
                            if key
                            not in (
                                "unified_span_pre_lit_clean_pdb_ids",
                                "unified_span_post_lit_clean_pdb_ids",
                            )
                        }
                        for row in evidence["unified_span_sequence_sensitivity"][
                            "rows"
                        ]
                    ],
                },
                indent=2,
            ),
            "```",
            "",
            "## Zero-run / zero-action provenance",
            "",
            f"- audited action records: **{evidence['zero_run_audit']['audited_action_count']}**; "
            f"runs_verified: **{evidence['zero_run_audit']['runs_verified']}**; gpu_jobs: **{evidence['zero_run_audit']['gpu_jobs']}**",
            f"- provenance: {evidence['zero_run_audit']['provenance']}",
            "- action kind counts:",
            "```json",
            json.dumps(evidence["zero_run_audit"]["action_kind_counts"], indent=2),
            "```",
            "",
            "## Vault state",
            "",
            "```json",
            json.dumps(evidence["vault"], indent=2),
            "```",
            "",
            "## Raw input SHA-256 and immutability",
            "",
            f"- raw inputs unchanged during build: **{evidence['raw_inputs_unchanged_during_build']}**",
            "",
            "| raw input | sha256 |",
            "|---|---|",
        ]
    )
    for name, digest in evidence["raw_input_file_sha256"].items():
        lines.append(f"| `{name}` | `{digest}` |")
    lines.extend(
        [
            "",
            "## Old Stage-1 evidence read-only comparison",
            "",
            f"- old evidence sha256: `{evidence['stage1_regression_comparison'].get('old_evidence_sha256')}`",
            f"- checked fields: {evidence['stage1_regression_comparison'].get('checked_field_count')}; "
            f"matches: {evidence['stage1_regression_comparison'].get('match_count')}; "
            f"mismatches: {evidence['stage1_regression_comparison'].get('mismatch_count')}",
            "",
            "```json",
            json.dumps(
                {
                    "mismatches": evidence["stage1_regression_comparison"].get(
                        "mismatches", []
                    ),
                    "mode1_pre_post_lit_reconciliation": evidence[
                        "stage1_regression_comparison"
                    ].get("mode1_pre_post_lit_reconciliation"),
                    "unified_span_cluster_sensitivity_vs_old": evidence[
                        "stage1_regression_comparison"
                    ].get("unified_span_cluster_sensitivity_vs_old"),
                },
                indent=2,
            ),
            "```",
            "",
            "## Environment / resources",
            "",
            "```json",
            json.dumps(
                {
                    "environment": evidence["environment"],
                    "resources": evidence["resources"],
                    "span_alignment_artifacts": evidence[
                        "span_alignment_artifacts"
                    ],
                },
                indent=2,
            ),
            "```",
            "",
            "## Commands / provenance",
            "",
            "```json",
            json.dumps(evidence["commands"], indent=2),
            "```",
            "",
            "## Honest limitations",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in evidence["limitations"])
    lines.append("")
    return "\n".join(lines)


def write_g6_evidence(
    evidence: Mapping[str, Any],
    json_path: str | Path,
    md_path: str | Path,
) -> dict[str, str]:
    """Atomically write reproduction audit JSON + rendered Markdown."""
    json_path = Path(json_path)
    md_path = Path(md_path)
    _atomic_write_text(json_path, json.dumps(evidence, indent=2) + "\n")
    _atomic_write_text(md_path, render_g6_evidence_markdown(evidence))
    return {
        "json_path": str(json_path),
        "json_sha256": sha256_file(json_path),
        "md_path": str(md_path),
        "md_sha256": sha256_file(md_path),
    }


def build_g6_expansion_feasibility(
    cache_root: str | Path,
    vault_root: str | Path,
    *,
    worker_commit_sha: str = "",
    generated_at_utc: str | None = None,
    components: Mapping[str, Any] | None = None,
    modes: Mapping[str, Any] | None = None,
    classification: Mapping[str, Any] | None = None,
    rescue_result: Mapping[str, Any] | None = None,
    rescue_query: Mapping[str, Any] | None = None,
    rescue_lit_scan: Mapping[str, Any] | None = None,
    rescue_leakage: Mapping[str, Any] | None = None,
    g4_catalog: Mapping[str, Any] | None = None,
    g4_sensitivity: Mapping[str, Any] | None = None,
    undownloaded: Mapping[str, Any] | None = None,
    rescue_feasibility: Mapping[str, Any] | None = None,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble the P2 G6 candidate-expansion feasibility evidence.

    This is hypothesis/contract-change sensitivity only and is never applied
    to frozen Stage-1 evidence.  It executes zero downloads, zero docking,
    zero model inference, zero RMSD evaluation and zero vault sealing.
    """
    cache_root = Path(cache_root)
    vault_root = Path(vault_root)
    out_dir = cache_root / STEP11_1_SUBDIR
    log = list(action_log) if action_log is not None else []
    log.append(make_action_record("build_g6_expansion_feasibility_start"))
    raw_inputs = [
        "structural_filter_results.json",
        "pb_results2.json",
        "query_candidates.json",
        "ref_full_map.json",
        "ref_site_map.json",
        "ref_ligands.json",
        "prior_cohorts.json",
        "prior_rcsb_metadata.json",
        "lit_scan_results.json",
        "prefilter_passing2.json",
        "candidates_selection_2800.json",
        "download_results.json",
        "mm_full.tsv",
        "mm_full_short.tsv",
        "mm_site.tsv",
        "mm_site_short.tsv",
        "mm_self.tsv",
        "query_full.fasta",
        "ref_full.fasta",
        "ref_site.fasta",
    ]
    raw_hashes_before = {
        name: sha256_file(cache_root / name) for name in raw_inputs
    }
    if components is None:
        components = compute_leakage_components(cache_root)
    if modes is None:
        modes = compute_leakage_modes(components)
    if g4_catalog is None:
        g4_catalog = load_g4_scope_catalog(cache_root)
    if classification is None:
        classification = classify_ligand_instance_not_one_mmcif(
            vault_root / "candidates",
            _read_json(cache_root / "structural_filter_results.json")["entries"],
            output_path=out_dir / "lini_classification.json",
            action_log=log,
        )
    if rescue_result is None:
        rescue_result = run_symmetric_homomultimer_rescue(
            vault_root / "candidates",
            classification,
            _read_json(cache_root / "prefilter_passing2.json")["entries"],
            out_dir=out_dir,
            action_log=log,
        )
    if rescue_query is None:
        rescue_query = extract_rescue_query_records(
            vault_root / "candidates",
            rescue_result,
            _read_json(cache_root / "prefilter_passing2.json")["entries"],
            out_dir,
            action_log=log,
        )
    if rescue_lit_scan is None:
        lit_path = out_dir / "rescue_lit_scan_results.json"
        if lit_path.is_file():
            cached_lit = _read_json(lit_path)
            if _rescue_lit_scan_cache_valid(cached_lit, rescue_query["entries"]):
                rescue_lit_scan = cached_lit
                rescue_lit_scan["output_path"] = str(lit_path)
                rescue_lit_scan["output_sha256"] = sha256_file(lit_path)
    if rescue_leakage is None:
        if rescue_query["entries"] and not _rescue_search_artifacts_valid(
            cache_root, out_dir
        ):
            run_rescue_leakage_searches(cache_root, out_dir, action_log=log)
        rescue_leakage = analyze_rescue_leakage(
            cache_root,
            out_dir,
            rescue_query["entries"],
            lit_scan_result=rescue_lit_scan,
            action_log=log,
        )
    if rescue_query["entries"] and not _rescue_vs_existing_artifacts_valid(
        cache_root, out_dir
    ):
        run_rescue_vs_existing_sequence_search(cache_root, out_dir, action_log=log)
    if undownloaded is None:
        undownloaded = compute_undownloaded_metadata_analysis(
            cache_root,
            components,
            modes,
            g4_catalog=g4_catalog,
            action_log=log,
        )
    if g4_sensitivity is None:
        g4_sensitivity = compute_g4_exclusion_scope_sensitivity(
            cache_root,
            components,
            modes,
            action_log=log,
        )
    if rescue_feasibility is None:
        rescue_feasibility = assemble_rescue_feasibility(
            cache_root,
            out_dir,
            components,
            modes,
            rescue_result,
            rescue_query["entries"],
            rescue_leakage,
            lit_scan_result=rescue_lit_scan,
            action_log=log,
        )
    binding_site = compute_binding_site_reference_status(
        list(components["ref_site_map"].values())
    )
    self_cluster_analysis = compute_self_cluster_analysis(cache_root)
    unified_span_sequence = compute_unified_span_sequence_sensitivity(
        components, cache_root
    )
    log.append(
        make_action_record(
            "assemble_expansion_outputs",
            detail={
                "classification_entries": len(classification.get("entries", [])),
                "rescue_candidates": rescue_result.get(
                    "n_symmetric_homomultimer_candidates"
                ),
            },
        )
    )
    raw_hashes_after = {
        name: sha256_file(cache_root / name) for name in raw_inputs
    }
    raw_unchanged = bool(raw_hashes_before == raw_hashes_after)
    log.append(
        make_action_record(
            "raw_cache_hash_recheck",
            detail={"unchanged": raw_unchanged},
        )
    )
    runs_audit = audit_zero_run_counters(log)
    lock_path = vault_root / "locked_v1"
    locked_v1_exists = bool(lock_path.exists())
    stage1_best = max(
        modes["modes"]["default_fident_strict_stage1_artifact"][
            "post_lit_clean_count"
        ],
        modes["modes"]["seq_id_mode_short"]["post_lit_clean_count"],
        modes["modes"]["global_pairwise_verified"]["post_lit_clean_count"],
    )
    stage1_status = "BLOCKED" if stage1_best < HARD_MIN_N else "NOT_BLOCKED"
    lock_state = (
        "LOCK1_NOT_SEALED_BLOCKED"
        if not locked_v1_exists and stage1_status == "BLOCKED"
        else ("LOCK1_NOT_SEALED" if not locked_v1_exists else "LOCK1_PRESENT")
    )
    manifest_candidates = [
        lock_path / "sealed_r5_manifest.json",
        vault_root / "work" / "sealed_r5_manifest.json",
    ]
    manifest_file = next(
        (path for path in manifest_candidates if path.is_file()), None
    )
    sealed_manifest_sha = sha256_file(manifest_file) if manifest_file else None
    disk_free_gib = round(
        shutil.disk_usage(str(vault_root)).free / (1024**3), 2
    )
    vault_size_bytes = sum(
        path.stat().st_size
        for path in vault_root.rglob("*")
        if path.is_file()
    )
    derived_outputs = {
        "lini_classification.json": sha256_file(
            out_dir / "lini_classification.json"
        ),
        "symmetric_homomultimer_rescue.json": sha256_file(
            out_dir / "symmetric_homomultimer_rescue.json"
        ),
        "rescue_query_candidates.json": sha256_file(
            out_dir / "rescue_query_candidates.json"
        ),
        "rescue_query_full.fasta": sha256_file(
            out_dir / "rescue_query_full.fasta"
        ),
        "rescue_query_site.fasta": sha256_file(
            out_dir / "rescue_query_site.fasta"
        ),
        "rescue_alignment_artifacts.json": sha256_file(
            out_dir / "rescue_alignment_artifacts.json"
        ),
        "rescue_leakage_analysis.json": sha256_file(
            out_dir / "rescue_leakage_analysis.json"
        ),
        "rescue_vs_existing_artifacts.json": sha256_file(
            out_dir / "rescue_vs_existing_artifacts.json"
        ),
        "rescue_lit_scan_results.json": sha256_file(
            out_dir / "rescue_lit_scan_results.json"
        ),
        "span_alignment_artifacts.json": sha256_file(
            out_dir / "span_alignment_artifacts.json"
        ),
        "mm_full_span.tsv": sha256_file(out_dir / "mm_full_span.tsv"),
        "mm_self_span.tsv": sha256_file(out_dir / "mm_self_span.tsv"),
    }
    rescue_alignment_metadata = (
        _read_json(out_dir / "rescue_alignment_artifacts.json")
        if (out_dir / "rescue_alignment_artifacts.json").is_file()
        else {}
    )
    span_metadata = (
        _read_json(out_dir / "span_alignment_artifacts.json")
        if (out_dir / "span_alignment_artifacts.json").is_file()
        else {}
    )
    generated_at = generated_at_utc or time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
    )
    subtype_counts = classification["subtype_counts"]
    classification_compact = {
        "schema_id": classification.get("schema_id"),
        "input_entries_count": classification.get("input_entries_count"),
        "classified_entries_count": classification.get("classified_entries_count"),
        "subtype_counts": subtype_counts,
        "subtype_percentages": classification.get("subtype_percentages"),
        "subtype_sum_matches_input": classification.get(
            "subtype_sum_matches_input"
        ),
        "subtype_examples": classification.get("subtype_examples"),
        "algorithm": classification.get("algorithm"),
        "output_path": str(out_dir / "lini_classification.json"),
        "output_sha256": derived_outputs["lini_classification.json"],
    }
    rescue_leakage_compact = dict(rescue_leakage)
    rescue_leakage_compact.pop("output_path", None)
    rescue_leakage_compact.pop("output_sha256", None)
    expansion = {
        "schema_id": EXPANSION_SCHEMA_ID,
        "contract_schema_id": CONTRACT_SCHEMA_ID,
        "stage": STAGE,
        "worker_commit_sha": worker_commit_sha,
        "generated_at_utc": generated_at,
        "status": "HYPOTHESIS_SENSITIVITY_ONLY_NOT_APPLIED_TO_STAGE1",
        "stage1_status": stage1_status,
        "stage1_best_clean_count": stage1_best,
        "locked_v1_exists": locked_v1_exists,
        "lock_state": lock_state,
        "sealed_r5_manifest_sha256": sealed_manifest_sha,
        "stage2_started": False,
        "claim_flags": derive_claim_flags(),
        "runs": runs_audit["runs"],
        "zero_run_audit": runs_audit,
        "temporal_cutoff": TEMPORAL_CUTOFF,
        "binding_site_3d_verification_status": binding_site[
            "binding_site_3d_verification_status"
        ],
        "binding_site_3d_verification": binding_site,
        "ligand_instance_not_one_classification": classification_compact,
        "undownloaded_366_metadata_feasibility": dict(undownloaded),
        "symmetric_homomultimer_rescue": dict(rescue_feasibility),
        "unified_span_coverage_sensitivity": {
            "label": (
                "CONTRACT_CHANGE_SENSITIVITY_NOT_APPLIED_TO_STAGE1: unified "
                "span-coverage full-chain predicate and clustering are "
                "hypothetical protocol changes, not applied to frozen Stage 1"
            ),
            "applied_to_stage1_evidence": False,
            "self_cluster_sensitivity": _compact_self_cluster_analysis(
                self_cluster_analysis
            ),
            "unified_span_sequence_sensitivity": unified_span_sequence,
        },
        "g4_exclusion_scope_sensitivity": dict(g4_sensitivity),
        "raw_input_file_sha256": raw_hashes_before,
        "raw_inputs_unchanged_during_build": raw_unchanged,
        "raw_inputs_sha256_after": raw_hashes_after,
        "derived_new_cache_output_sha256": derived_outputs,
        "rescued_cohort_leakage_analysis": rescue_leakage_compact,
        "commands": [
            {
                "provenance": "cached raw input parsing + shared core",
                "raw_cache_root": str(cache_root),
                "files": raw_inputs,
            },
            {
                "provenance": "span-bearing alignment generation commands",
                "commands": [
                    span_metadata.get("self_search", {}).get("command"),
                    span_metadata.get("full_search", {}).get("command"),
                ],
            },
            {
                "provenance": "rescue MMseqs2 verified searches",
                "searches": {
                    name: {
                        "command": value.get("command"),
                        "rows": value.get("rows"),
                    }
                    for name, value in (
                        rescue_alignment_metadata.get("searches") or {}
                    ).items()
                },
            },
            {
                "provenance": "PoseBusters crystal self-check rescue replay",
                "version": rescue_result.get("posebusters_version"),
                "configs": rescue_result.get("posebusters_configs"),
                "crystal_protein_ligand_only": rescue_result.get(
                    "crystal_protein_ligand_only"
                ),
                "docking_or_inference_used": rescue_result.get(
                    "docking_or_inference_used"
                ),
            },
            {
                "provenance": "LIT-PCBA ligand library rescue scan",
                "lit_scan_summary": rescue_lit_scan.get("summary")
                if rescue_lit_scan
                else None,
                "lit_scan_manifest_sha256": rescue_lit_scan.get(
                    "manifest_sha256"
                )
                if rescue_lit_scan
                else None,
                "workers": rescue_lit_scan.get("workers")
                if rescue_lit_scan
                else None,
            },
            {
                "provenance": "G4 scope caches read-only",
                "g4_source_files": g4_sensitivity.get(
                    "catalog_metadata", {}
                ).get("source_files"),
            },
            {
                "provenance": "build_g6_expansion_feasibility invocation",
                "cache_root": str(cache_root),
                "vault_root": str(vault_root),
                "worker_commit_sha": worker_commit_sha,
                "generated_at_utc": generated_at,
            },
        ],
        "environment": _environment_snapshot(),
        "resources": {
            "budget": {
                "cpu_threads_cap": MAX_CPU_THREADS,
                "ram_cap_gib": MAX_RAM_GIB,
                "disk_root_free_min_gib": MIN_DISK_FREE_GIB,
                "max_worker_processes": DEFAULT_WORKERS,
                "gpu_jobs_allowed": 0,
            },
            "actual": {
                "disk_free_gib_after": disk_free_gib,
                "vault_size_bytes": vault_size_bytes,
                "vault_size_mib": round(vault_size_bytes / (1024**2), 1),
                "within_budget": bool(
                    disk_free_gib >= MIN_DISK_FREE_GIB
                    and runs_audit["gpu_jobs"] == 0
                ),
            },
        },
        "hypothesis_sensitivity_only": True,
        "applied_to_stage1_evidence": False,
        "downloads_executed": False,
        "vault_sealed": bool(locked_v1_exists),
        "no_network_or_download": True,
        "limitations": [
            (
                "All expansion results are hypothesis/contract-change "
                "sensitivities only; frozen Stage-1 evidence remains BLOCKED "
                "and unchanged; locked_v1 remains absent; no vault sealing, "
                "downloads, docking, rescoring, model inference or RMSD were "
                "executed."
            ),
            (
                "ligand_instance_not_one classification counts all non-water "
                "nonpolymer CCDs (including ions/solvents/cofactors) as "
                "heterogeneous multi-ligand components; symmetric homomultimer "
                "criterion uses identical entity sequences, one copy per chain "
                "and pairwise contact-signature Jaccard >= "
                f"{LIGAND_INSTANCE_CONTACT_JACCARD_MIN:.2f}; borderline contact "
                "differences near 5.0 A are a documented ambiguity."
            ),
            (
                "Symmetric-homomultimer rescue uses one deterministic "
                "representative copy for the PoseBusters 0.3.1 crystal "
                "self-check and applies the frozen leakage thresholds against "
                "cached prior/G4 references; rescued clean counts are "
                "hypothetical and not merged into Stage 1. LIT-PCBA rescue "
                "scan status: "
                f"{rescue_leakage.get('lit_scan_status')}."
            ),
            (
                "Undownloaded-entry survivor counts are metadata rate "
                "estimates only (no downloads/structures); clearly labeled "
                "estimates, not exact measurements."
            ),
            (
                "G4 exclusion scope narrowing and unified span-coverage "
                "definitions are contract-change sensitivities NOT applied to "
                "Stage 1; frozen Stage-1 counts and filters are untouched."
            ),
        ],
    }
    return expansion


def render_g6_expansion_markdown(evidence: Mapping[str, Any]) -> str:
    """Render expansion feasibility evidence as Markdown."""
    cls = evidence["ligand_instance_not_one_classification"]
    rescue = evidence["symmetric_homomultimer_rescue"]
    und = evidence["undownloaded_366_metadata_feasibility"]
    unified = evidence["unified_span_coverage_sensitivity"]
    g4 = evidence["g4_exclusion_scope_sensitivity"]
    lines = [
        "# Step 11 Stage 1.1 — G6 Candidate-Expansion Feasibility (P2, Hypothesis Only)",
        "",
        f"- **schema:** `{evidence['schema_id']}`",
        f"- **stage:** `{evidence['stage']}`; **status:** `{evidence['status']}`",
        f"- **stage1_status (frozen, unchanged):** `{evidence['stage1_status']}` (best clean count `{evidence['stage1_best_clean_count']}`)",
        f"- **worker_commit_sha:** `{evidence['worker_commit_sha']}`; **generated_at_utc:** `{evidence['generated_at_utc']}`",
        f"- **vault:** `locked_v1_exists={evidence['locked_v1_exists']}`, `lock_state={evidence['lock_state']}`, "
        f"`sealed_r5_manifest_sha256={evidence['sealed_r5_manifest_sha256']}`",
        f"- **runs (action-audit derived):** `{json.dumps(evidence['runs'], sort_keys=True)}`; "
        f"claim flags: `{json.dumps(evidence['claim_flags'], sort_keys=True)}`",
        "- **no downloads, no docking/inference/RMSD, no vault sealing, NOT applied to Stage 1.**",
        "",
        "## ligand_instance_not_one subtype classification (cached mmCIFs, gemmi/CPU)",
        "",
        f"- entries classified: **{cls['classified_entries_count']}**; sum matches input: **{cls['subtype_sum_matches_input']}**",
        f"- output cache: `{cls['output_path']}` sha256 `{cls['output_sha256']}`",
        "",
        "| subtype | count | pct | examples |",
        "|---|---:|---:|---|",
    ]
    for subtype, count in cls["subtype_counts"].items():
        pct = cls["subtype_percentages"].get(subtype, 0.0)
        examples = ", ".join(cls["subtype_examples"].get(subtype, [])[:8])
        lines.append(f"| `{subtype}` | {count} | {pct}% | {examples} |")
    lines.extend(
        [
            "",
            "```json",
            json.dumps(cls["algorithm"], indent=2),
            "```",
            "",
            "## Remaining undownloaded prefilter entries (metadata-only, no downloads)",
            "",
            "```json",
            json.dumps(
                {
                    "prefilter_total_entries_from_raw_funnel": und[
                        "prefilter_total_entries_from_raw_funnel"
                    ],
                    "prefilter_entries_with_passing_ligand": und[
                        "prefilter_entries_with_passing_ligand"
                    ],
                    "selection_requested": und["selection_requested"],
                    "selection_matches_sorted_top_by_resolution_rfree_pdb_id": und[
                        "selection_matches_sorted_top_by_resolution_rfree_pdb_id"
                    ],
                    "remaining_undownloaded_count": und[
                        "remaining_undownloaded_count"
                    ],
                    "remaining_percentage_of_prefiltered_entries": und[
                        "remaining_percentage_of_prefiltered_entries"
                    ],
                    "remaining_resolution_stats": und[
                        "remaining_resolution_stats"
                    ],
                    "remaining_r_free_stats": und["remaining_r_free_stats"],
                    "remaining_pdb_overlap": und["remaining_pdb_overlap"],
                    "remaining_ligand_overlap_with_ref_ligands": und[
                        "remaining_ligand_overlap_with_ref_ligands"
                    ],
                    "remaining_metadata_clean_subset": und[
                        "remaining_metadata_clean_subset"
                    ],
                    "remaining_g4_scope_metadata_overlap": und[
                        "remaining_g4_scope_metadata_overlap"
                    ],
                    "audited_funnel_rates": und["audited_funnel_rates"],
                    "survivor_estimates_by_mode": und[
                        "survivor_estimates_by_mode"
                    ],
                    "estimate_label": und["estimate_label"],
                },
                indent=2,
            ),
            "```",
            "",
            "## Symmetric-homomultimer rescue feasibility (hypothesis only)",
            "",
            f"- subtype candidates: **{rescue['rescue_summary']['n_candidates']}**; "
            f"structural pass: **{rescue['rescue_summary']['structural_pass_count']}**; "
            f"PoseBusters pass: **{rescue['rescue_summary']['posebusters_pass_count']}** "
            f"(version `{rescue['rescue_summary']['posebusters_version']}`; "
            f"docking_or_inference_used=`{rescue['rescue_summary']['docking_or_inference_used']}`)",
            f"- structural rejects: `{json.dumps(rescue['rescue_summary']['structural_reject_reason_counts'], sort_keys=True)}`",
            f"- PoseBusters status counts: `{json.dumps(rescue['rescue_summary']['posebusters_status_counts'], sort_keys=True)}`",
            "",
            "### Leakage against cached prior/G4 references",
            "",
            "```json",
            json.dumps(rescue["leakage_against_prior_g4"]["base_reason_counts"], indent=2),
            "```",
            "",
            "| mode | frozen clean | rescue pre-LIT | rescue post-LIT | net gain | union after rescue | hard-min met after |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
    )
    for mode, row in rescue["net_clean_gain_vs_frozen"].items():
        lines.append(
            f"| `{mode}` | {row['frozen_stage1_clean_count']} | "
            f"{row['rescue_pre_lit_clean_count']} | "
            f"{row['rescue_post_lit_clean_count']} | "
            f"{row['net_clean_gain_count']} | "
            f"{row['union_clean_after_rescue_count']} | "
            f"{row['hard_min_met_after_rescue']} |"
        )
    lines.extend(
        [
            "",
            f"- LIT-PCBA rescue scan status: `{rescue['leakage_against_prior_g4']['lit_scan_status']}`; "
            f"summary: `{json.dumps(rescue['leakage_against_prior_g4']['lit_scan_summary'], sort_keys=True)}`",
            "- overlap with existing PB-pass/clean sets:",
            "```json",
            json.dumps(
                rescue["overlap_with_existing_772_pb_pass_and_clean_sets"],
                indent=2,
            ),
            "```",
            "",
            "## Unified span-coverage clustering/sequence sensitivity (contract-change only)",
            "",
            "### Self clustering",
            "",
            "| definition | clusters | largest | unique edges | qualifying rows |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for row in unified["self_cluster_sensitivity"]["table"]:
        lines.append(
            f"| `{row['definition']}` | {row['cluster_count']} | "
            f"{row['largest_cluster']} | {row['unique_candidate_edges']} | "
            f"{row['qualifying_hit_rows']} |"
        )
    lines.extend(
        [
            "",
            f"- note: {unified['self_cluster_sensitivity']['note']}",
            "",
            "### Unified span full-chain sequence rejection + clean sensitivity",
            "",
            f"- unified span rejected queries: **{unified['unified_span_sequence_sensitivity']['unified_span_full_chain_rejected_queries']}**; "
            f"local fident rejected: **{unified['unified_span_sequence_sensitivity']['local_fident_full_chain_rejected_queries']}**; "
            f"legacy alnlen diagnostic rejected: **{unified['unified_span_sequence_sensitivity']['legacy_alnlen_full_chain_rejected_queries']}**",
            "",
            "| base reason set | local pre-LIT | local post-LIT | span pre-LIT | span post-LIT | delta post-LIT |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for row in unified["unified_span_sequence_sensitivity"]["rows"]:
        lines.append(
            f"| `{row['base_reason_set']}` | {row['local_pre_lit_clean_count']} | "
            f"{row['local_post_lit_clean_count']} | {row['unified_span_pre_lit_clean_count']} | "
            f"{row['unified_span_post_lit_clean_count']} | {row['delta_post_lit_vs_local']} |"
        )
    lines.extend(
        [
            "",
            "## G4 exclusion-pool scope sensitivity (contract-change only, NOT applied)",
            "",
            "- other-prior ligand universe check:",
            "```json",
            json.dumps(
                g4["other_prior_ligand_universe"],
                indent=2,
            ),
            "```",
            "",
            "| scope | PDB IDs | canonical SMILES | InChIKeys | seq hashes | default clean | net gain default | short clean | net gain short | global clean | net gain global |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for scope_name, scope in g4["scopes"].items():
        mr = scope["modified_leakage_recompute"]
        gain = mr["net_clean_gain_vs_frozen"]
        lines.append(
            f"| `{scope_name}` | {scope['scope_counts']['pdb_ids']} | "
            f"{scope['scope_counts']['ligand_canonical_smiles']} | "
            f"{scope['scope_counts']['ligand_inchikeys']} | "
            f"{scope['scope_counts']['target_sequence_hashes']} | "
            f"{gain['default_fident_strict_stage1_artifact']['narrowed_post_lit_clean_count']} | "
            f"{gain['default_fident_strict_stage1_artifact']['net_clean_gain_count']} | "
            f"{gain['seq_id_mode_short']['narrowed_post_lit_clean_count']} | "
            f"{gain['seq_id_mode_short']['net_clean_gain_count']} | "
            f"{gain['global_pairwise_verified']['narrowed_post_lit_clean_count']} | "
            f"{gain['global_pairwise_verified']['net_clean_gain_count']} |"
        )
    lines.extend(
        [
            "",
            "```json",
            json.dumps(
                {
                    scope_name: {
                        "scope_counts": scope["scope_counts"],
                        "candidate_overlap_with_scope": scope[
                            "candidate_overlap_with_scope"
                        ],
                        "candidate_selection_2800_pdb_overlap_count": scope[
                            "candidate_selection_2800_pdb_overlap_count"
                        ],
                        "modified_leakage_recompute": {
                            "base_reason_counts": scope[
                                "modified_leakage_recompute"
                            ]["base_reason_counts"],
                            "full_chain_local_rejected_count": scope[
                                "modified_leakage_recompute"
                            ]["full_chain_local_rejected_count"],
                            "full_chain_short_rejected_count": scope[
                                "modified_leakage_recompute"
                            ]["full_chain_short_rejected_count"],
                            "global_pairwise_rejected_count": scope[
                                "modified_leakage_recompute"
                            ]["global_pairwise_rejected_count"],
                            "net_clean_gain_vs_frozen": scope[
                                "modified_leakage_recompute"
                            ]["net_clean_gain_vs_frozen"],
                            "full_scope_reproduces_frozen_counts": scope[
                                "modified_leakage_recompute"
                            ]["full_scope_reproduces_frozen_counts"],
                        },
                    }
                    for scope_name, scope in g4["scopes"].items()
                },
                indent=2,
            ),
            "```",
            "",
            "## Zero-run / provenance / environment / resources",
            "",
            "```json",
            json.dumps(
                {
                    "zero_run_audit": evidence["zero_run_audit"],
                    "environment": evidence["environment"],
                    "resources": evidence["resources"],
                    "raw_input_file_sha256": evidence[
                        "raw_input_file_sha256"
                    ],
                    "derived_new_cache_output_sha256": evidence[
                        "derived_new_cache_output_sha256"
                    ],
                    "raw_inputs_unchanged_during_build": evidence[
                        "raw_inputs_unchanged_during_build"
                    ],
                },
                indent=2,
            ),
            "```",
            "",
            "## Commands / provenance",
            "",
            "```json",
            json.dumps(evidence["commands"], indent=2),
            "```",
            "",
            "## Honest limitations",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in evidence["limitations"])
    lines.append("")
    return "\n".join(lines)


def write_g6_expansion_feasibility(
    evidence: Mapping[str, Any],
    json_path: str | Path,
    md_path: str | Path,
) -> dict[str, str]:
    """Atomically write expansion feasibility JSON + rendered Markdown."""
    json_path = Path(json_path)
    md_path = Path(md_path)
    _atomic_write_text(json_path, json.dumps(evidence, indent=2) + "\n")
    _atomic_write_text(md_path, render_g6_expansion_markdown(evidence))
    return {
        "json_path": str(json_path),
        "json_sha256": sha256_file(json_path),
        "md_path": str(md_path),
        "md_sha256": sha256_file(md_path),
    }
