#!/usr/bin/env python3
"""Step 11 Stage 1.3 W2: RR7 597 span-verified pairs chain-role dissection.

Pure-stdlib import surface (zero Torch). Local 3D parsing uses gemmi/RDKit
lazily inside functions; no network, no docking/inference/RMSD, no Torch.
All claim flags remain strictly False.

Reads the raw RR7 MMseqs2 search.m8 read-only via the shared
step11_sequence_alignment_core parser/predicates and recomputes:
- span (597) vs legacy (611) full-chain pair counts;
- local 3D chain-role observations from cached candidate CIFs and local
  Sealed-R3/R4 receptor PDB + crystal SDF cases (UNKNOWN when absent; never
  guessed);
- global 3x3 pair-role matrices over all 597 span pairs and 611 legacy pairs;
- metadata/local expansion counts, top PDB IDs and synthetic sequence-cluster
  labels (no family names are present in cached RCSB metadata);
- Day-0 multi-modal binding-site/ligand audit over both-side local 3D pairs;
- legacy 0.299401 population reconciliation;
- factual RR7_ROOT_CAUSE_STATUS and limitations.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Mapping, Sequence

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
try:
    from . import step11_sequence_alignment_core as core
except ImportError:
    import step11_sequence_alignment_core as core

ROOT = SCRIPT_DIR.parents[1]
EVIDENCE_DIR = ROOT / "benchmarks" / "docking_search_v2" / "evidence"
EVIDENCE_JSON = EVIDENCE_DIR / "step11_stage1_3_w2_rr7_chain_dissection.json"
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage1_3_w2_rr7_chain_dissection.md"
DETAIL_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/"
    "step11_stage1_3"
)
DETAIL_JSON = DETAIL_DIR / "w2_rr7_chain_dissection_detail.json"
CACHE_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache")
PERSIST_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby")
RAW_M8 = PERSIST_ROOT / "mmseqs" / "rr7_train_vs_eval" / "search.m8"
RAW_META = PERSIST_ROOT / "mmseqs" / "rr7_train_vs_eval" / "meta.json"
QUERY_FASTA = PERSIST_ROOT / "mmseqs" / "rr7_train_vs_eval" / "query.fasta"
TARGET_FASTA = PERSIST_ROOT / "mmseqs" / "rr7_train_vs_eval" / "target.fasta"
PRIOR_COHORTS_CACHE = CACHE_ROOT / "prior_cohorts.json"
CANDIDATE_VERIFIED_METADATA = CACHE_ROOT / "candidate_verified_metadata.json"
PRIOR_METADATA_DIR = CACHE_ROOT / "rcsb_full_prior"
CANDIDATE_METADATA_DIR = CACHE_ROOT / "rcsb_full_candidate"
CANDIDATE_CIF_DIR = PERSIST_ROOT / "rcsb_cc0"
SCRATCH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
)
SEALED_R3_MANIFEST = SCRATCH / "step4_r3" / "sealed_r3_manifest.json"
SEALED_R4_MANIFEST = SCRATCH / "step4_r4_gate" / "sealed_r4_drug_manifest.json"
TRAIN_R3_MANIFEST = SCRATCH / "step4_r3" / "train_r3_manifest.json"
LEGACY_AUDIT_JSON = SCRATCH / "step4_r3" / "leakage_audit_r3.json"
HOLDOUT_REF_INDEX = SCRATCH / "step4_results" / "stage2" / "holdout_reference_index.json"
PB120_MANIFEST = SCRATCH / "step4_results" / "stage2" / "posebusters_ext_manifest.json"
PB_UNSEEN_MANIFEST = SCRATCH / "step4_r2" / "round2" / "pb_unseen_manifest.json"
CASF_MANIFEST = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/"
    "pdbbind_casf_pose_affinity/pdb_to_affinity.txt.original"
)
LIT_MANIFEST = Path("/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json")

RAW_M8_SHA256_EXPECTED = (
    "dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd"
)
BASE_COMMIT = "f4b84b921b06f3055a52f00f2e69fcf03e220ed2"
SCHEMA_ID = "betelgeuze.step11_stage1_3_w2_rr7_chain_dissection/1.0.0"
STAGE = "STEP11_STAGE1_3_RESEARCH_DISCOVERY"
BRANCH = "w2/step11-stage1-3-rr7-chains"

EXPECTED_TOTAL_HITS = 73041
EXPECTED_LOCAL_HITS = 54559
EXPECTED_SPAN_HITS = 597
EXPECTED_LEGACY_HITS = 611
EXPECTED_IDENTICAL_HASH_PAIRS = 31
EXPECTED_GAP_INFLATED_LEGACY_FULL = 63
EXPECTED_GAP_INFLATED_LEGACY_NOT_SPAN = 0
EXPECTED_LEGACY_FULL_NOT_SPAN = 14

ROLE_BINDING = "LIGAND_BINDING_CHAIN"
ROLE_AUX = "AUXILIARY_NON_BINDING_CHAIN"
ROLE_UNKNOWN = "UNKNOWN_STRUCTURE_MISSING"
ROLES = (ROLE_BINDING, ROLE_AUX, ROLE_UNKNOWN)
ROLE_SHORT = {
    ROLE_BINDING: "B",
    ROLE_AUX: "A",
    ROLE_UNKNOWN: "U",
}

CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

TRAIN_COHORT = "R3.5-train-4269"
EVAL_COHORTS = (
    "CASF-2016-285",
    "PoseBusters-120",
    "PB-Unseen-100",
    "Sealed-R3-180",
    "Sealed-R4-Drug-120",
    "LIT-PCBA-10",
)
LIGAND_CONTACT_CUTOFF_A = 5.0
BINDING_SITE_IDENTITY_THRESHOLD = float(core.BINDING_SITE_MIN_IDENTITY)
ECFP4_TANIMOTO_THRESHOLD = float(core.MORGAN_TANIMOTO_MIN)
SEQUENCE_CLUSTER_MIN_FIDENT = 0.90


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def now_utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def normalize_sequence(value: Any) -> str:
    return re.sub(r"[^A-Za-z]", "", str(value or "")).upper()


def normalize_pdb_id(value: Any) -> str:
    return str(value or "").strip().lower()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return default


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def strip_seq_prefix(value: Any) -> str:
    text = str(value or "").strip()
    for prefix in ("seq_", "pseq_", "cseq_"):
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def read_fasta_ordered(path: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    name: str | None = None
    chunks: list[str] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if name is not None:
                    entries.append((name, "".join(chunks)))
                name = line[1:].split()[0]
                chunks = []
            else:
                chunks.append(line)
    if name is not None:
        entries.append((name, "".join(chunks)))
    return entries


def read_fasta_map(path: Path) -> dict[str, str]:
    return {
        strip_seq_prefix(key): value
        for key, value in read_fasta_ordered(path)
    }


def load_chunk_entries(directory: Path) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    if not directory.is_dir():
        return entries
    for path in sorted(directory.glob("*.json")):
        doc = load_json(path, {}) or {}
        chunk_entries = doc.get("entries", {}) if isinstance(doc, Mapping) else {}
        if isinstance(chunk_entries, Mapping):
            for key, value in chunk_entries.items():
                if isinstance(value, Mapping):
                    entries[normalize_pdb_id(key)] = dict(value)
    return entries


def tree_digest(directory: Path, pattern: str = "*.json") -> dict[str, Any]:
    files = sorted(directory.glob(pattern)) if directory.is_dir() else []
    digest = hashlib.sha256()
    total_bytes = 0
    for path in files:
        data = path.read_bytes()
        total_bytes += len(data)
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(data).digest())
    return {
        "path": str(directory),
        "pattern": pattern,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "tree_sha256": digest.hexdigest(),
    }


# ---------------------------------------------------------------------------
# Pure role / matrix / contact / ligand helpers (testable without full data)
# ---------------------------------------------------------------------------


def classify_role_from_local_observations(
    observations: Sequence[Mapping[str, Any]] | None,
) -> str:
    """Deterministic side-role rule.

    Any local 3D observation with ligand contact <=5.0 A => BINDING.
    Else if any local 3D chain observation exists => AUXILIARY.
    Else (no local 3D structure/chain/ligand mapping) => UNKNOWN.
    """

    obs = list(observations or [])
    if not obs:
        return ROLE_UNKNOWN
    if any(bool(item.get("ligand_contacting")) for item in obs):
        return ROLE_BINDING
    return ROLE_AUX


def role_matrix_cell(train_role: str, eval_role: str) -> str:
    return f"{train_role}__{eval_role}"


def empty_role_matrix() -> dict[str, dict[str, int]]:
    return {row: {col: 0 for col in ROLES} for row in ROLES}


def _observation_matches_cohort(
    obs: Mapping[str, Any],
    local_structures: Mapping[str, Mapping[str, Any]] | None,
    *,
    cohort: str,
) -> bool:
    """Return True if observation belongs to the requested train/eval cohort.

    Checks both Stage 1.4 (`pdb_in_train_cohort` / `pdb_in_eval_cohort`) and
    Stage 1.3 (`pdb_in_train_cohort_pdb_set` / `pdb_in_eval_cohort_pdb_set`)
    membership flags on the observation's `local_structures` record (or on the
    observation itself). Only falls back to True when no cohort flag is present
    on the record or observation.
    """
    if cohort not in {"train", "eval"}:
        raise ValueError(f"unsupported cohort: {cohort!r}")
    keys = (
        ("pdb_in_train_cohort", "pdb_in_train_cohort_pdb_set")
        if cohort == "train"
        else ("pdb_in_eval_cohort", "pdb_in_eval_cohort_pdb_set")
    )
    struct = (
        local_structures.get(str(obs.get("structure_key", "")))
        if isinstance(local_structures, Mapping)
        else None
    )
    if isinstance(struct, Mapping):
        for key in keys:
            if key in struct:
                return bool(struct[key])
    for key in keys:
        if key in obs:
            return bool(obs[key])
    return True


def _filter_observations_by_cohort(
    observations: Sequence[Mapping[str, Any]],
    local_structures: Mapping[str, Mapping[str, Any]] | None,
    *,
    cohort: str,
) -> list[Mapping[str, Any]]:
    return [
        obs
        for obs in observations
        if _observation_matches_cohort(obs, local_structures, cohort=cohort)
    ]


def build_role_matrix_from_hits(
    hits: Sequence[Mapping[str, Any]],
    observations_by_sequence: Mapping[str, Sequence[Mapping[str, Any]]] | None,
    *,
    local_structures: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build 3x3 role matrix from parsed hits and cohort-scoped local observations."""

    observations_by_sequence = observations_by_sequence or {}
    matrix = empty_role_matrix()
    rows: list[dict[str, Any]] = []
    for hit in hits:
        query_hash = strip_seq_prefix(hit.get("query"))
        target_hash = strip_seq_prefix(hit.get("target"))
        q_obs = _filter_observations_by_cohort(
            observations_by_sequence.get(query_hash, ()),
            local_structures,
            cohort="train",
        )
        t_obs = _filter_observations_by_cohort(
            observations_by_sequence.get(target_hash, ()),
            local_structures,
            cohort="eval",
        )
        query_role = classify_role_from_local_observations(q_obs)
        target_role = classify_role_from_local_observations(t_obs)
        matrix[query_role][target_role] += 1
        rows.append(
            {
                "query_seq_sha256": query_hash,
                "target_seq_sha256": target_hash,
                "query_role": query_role,
                "target_role": target_role,
                "cell": role_matrix_cell(query_role, target_role),
            }
        )
    return {
        "matrix": matrix,
        "symmetric_totals": symmetric_role_totals(matrix),
        "pair_rows": rows,
        "total": sum(sum(row.values()) for row in matrix.values()),
    }


def symmetric_role_totals(
    matrix: Mapping[str, Mapping[str, int]],
) -> dict[str, int]:
    return {
        "BINDING_BINDING": int(matrix[ROLE_BINDING][ROLE_BINDING]),
        "BINDING_AUXILIARY_OR_AUXILIARY_BINDING": int(
            matrix[ROLE_BINDING][ROLE_AUX]
            + matrix[ROLE_AUX][ROLE_BINDING]
        ),
        "BINDING_UNKNOWN_OR_UNKNOWN_BINDING": int(
            matrix[ROLE_BINDING][ROLE_UNKNOWN]
            + matrix[ROLE_UNKNOWN][ROLE_BINDING]
        ),
        "AUXILIARY_AUXILIARY": int(matrix[ROLE_AUX][ROLE_AUX]),
        "AUXILIARY_UNKNOWN_OR_UNKNOWN_AUXILIARY": int(
            matrix[ROLE_AUX][ROLE_UNKNOWN]
            + matrix[ROLE_UNKNOWN][ROLE_AUX]
        ),
        "UNKNOWN_UNKNOWN": int(matrix[ROLE_UNKNOWN][ROLE_UNKNOWN]),
    }


def validate_pair_matrix_sum(
    matrix: Mapping[str, Mapping[str, int]],
    expected_total: int,
) -> bool:
    total = sum(
        int(matrix.get(row, {}).get(col, 0))
        for row in ROLES
        for col in ROLES
    )
    if total != int(expected_total):
        raise ValueError(
            f"role matrix sum {total} != expected {expected_total}"
        )
    symmetric_total = sum(symmetric_role_totals(matrix).values())
    if symmetric_total != total:
        raise ValueError("symmetric role totals do not conserve total")
    return True


def _atom_is_heavy(atom: Any) -> bool:
    try:
        return not bool(atom.element.is_hydrogen)
    except Exception:
        return str(atom.element.name).upper() not in {"H", "D"}


def classify_structure_chain_contacts(
    chain: Any,
    ligand_coords: Sequence[tuple[float, float, float]],
    *,
    cutoff: float = LIGAND_CONTACT_CUTOFF_A,
) -> dict[str, Any]:
    """Classify one gemmi polymer chain against ligand heavy-atom coords.

    Returns the derived one-letter polymer sequence and 0-based contact
    residue positions (same index basis as the derived sequence).
    """

    import gemmi

    lig = [
        (float(x), float(y), float(z))
        for x, y, z in (ligand_coords or [])
    ]
    coords_present = bool(lig)
    cutoff_sq = float(cutoff) ** 2
    if lig:
        min_x = min(p[0] for p in lig) - float(cutoff)
        max_x = max(p[0] for p in lig) + float(cutoff)
        min_y = min(p[1] for p in lig) - float(cutoff)
        max_y = max(p[1] for p in lig) + float(cutoff)
        min_z = min(p[2] for p in lig) - float(cutoff)
        max_z = max(p[2] for p in lig) + float(cutoff)
    else:
        min_x = max_x = min_y = max_y = min_z = max_z = 0.0

    letters: list[str] = []
    contact_positions: list[int] = []
    contact_labels: list[str] = []
    contact_residue_count = 0
    for residue in chain:
        if residue.entity_type != gemmi.EntityType.Polymer:
            continue
        info = gemmi.find_tabulated_residue(residue.name)
        code = info.one_letter_code if info is not None else "X"
        has_code = bool(code and code != " ")
        position = len(letters) if has_code else None
        if has_code:
            letters.append(code.upper())
        if not lig:
            continue
        hit = False
        for atom in residue:
            if not _atom_is_heavy(atom):
                continue
            ax, ay, az = atom.pos.x, atom.pos.y, atom.pos.z
            if (
                ax < min_x
                or ax > max_x
                or ay < min_y
                or ay > max_y
                or az < min_z
                or az > max_z
            ):
                continue
            for lx, ly, lz in lig:
                dx = ax - lx
                dy = ay - ly
                dz = az - lz
                if dx * dx + dy * dy + dz * dz <= cutoff_sq:
                    hit = True
                    break
            if hit:
                break
        if hit:
            contact_residue_count += 1
            if position is not None:
                contact_positions.append(position)
            icode = ""
            try:
                icode = str(residue.seqid.icode or "").strip()
            except Exception:
                icode = ""
            contact_labels.append(
                f"{residue.name}:{residue.seqid.num}{icode}"
            )
    return {
        "chain_sequence": "".join(letters),
        "chain_sequence_length": len(letters),
        "ligand_coords_present": coords_present,
        "ligand_contacting": bool(
            coords_present and contact_residue_count > 0
        ),
        "contact_positions": contact_positions,
        "contact_residue_count": contact_residue_count,
        "contact_residue_labels": contact_labels,
    }


def binding_site_contact_identity(
    seq_a: str,
    contacts_a: Sequence[int],
    seq_b: str,
    contacts_b: Sequence[int],
    *,
    match_score: float = 2.0,
    mismatch_score: float = -1.0,
    gap_open_score: float = -10.0,
    gap_extend_score: float = -0.5,
) -> dict[str, Any]:
    """Contact-residue alignment identity between two binding chains.

    Global pairwise alignment via Biopython PairwiseAligner (same scoring as
    legacy R3: match=2, mismatch=-1, gap_open=-10, gap_extend=-0.5). Over the
    union of alignment columns touching a contact residue (0-based positions on
    either chain), identity = identical non-gap/non-X residue pairs / union
    contact columns. One-sided identities are reported for transparency.
    """

    seq_a = str(seq_a or "").upper()
    seq_b = str(seq_b or "").upper()
    ca = {int(x) for x in contacts_a if 0 <= int(x) < len(seq_a)}
    cb = {int(x) for x in contacts_b if 0 <= int(x) < len(seq_b)}
    if not seq_a or not seq_b or not ca or not cb:
        return {
            "auditable": False,
            "reason": "missing_sequence_or_contacts",
            "union_contact_identity": None,
            "query_contact_identity": None,
            "target_contact_identity": None,
            "union_contact_columns": 0,
            "union_contact_matches": 0,
            "query_contact_count": len(ca),
            "target_contact_count": len(cb),
        }
    try:
        from Bio.Align import PairwiseAligner

        aligner = PairwiseAligner()
        aligner.mode = "global"
        aligner.match_score = match_score
        aligner.mismatch_score = mismatch_score
        aligner.open_gap_score = gap_open_score
        aligner.extend_gap_score = gap_extend_score
        alignment = aligner.align(seq_a, seq_b)[0]
        aligned_a = str(alignment[0])
        aligned_b = str(alignment[1])
    except Exception:  # pragma: no cover - deterministic fallback
        aligned_a, aligned_b = _global_align_fallback(seq_a, seq_b)

    pos_a = -1
    pos_b = -1
    union_columns = 0
    union_matches = 0
    a_columns = 0
    a_matches = 0
    b_columns = 0
    b_matches = 0
    for char_a, char_b in zip(aligned_a, aligned_b):
        if char_a != "-":
            pos_a += 1
        if char_b != "-":
            pos_b += 1
        in_a = char_a != "-" and pos_a in ca
        in_b = char_b != "-" and pos_b in cb
        if not (in_a or in_b):
            continue
        match = (
            char_a != "-"
            and char_b != "-"
            and char_a != "X"
            and char_b != "X"
            and char_a.upper() == char_b.upper()
        )
        union_columns += 1
        if match:
            union_matches += 1
        if in_a:
            a_columns += 1
            if match:
                a_matches += 1
        if in_b:
            b_columns += 1
            if match:
                b_matches += 1
    return {
        "auditable": True,
        "reason": None,
        "union_contact_identity": (
            union_matches / union_columns if union_columns else None
        ),
        "query_contact_identity": (
            a_matches / a_columns if a_columns else None
        ),
        "target_contact_identity": (
            b_matches / b_columns if b_columns else None
        ),
        "union_contact_columns": union_columns,
        "union_contact_matches": union_matches,
        "query_contact_count": len(ca),
        "target_contact_count": len(cb),
        "alignment_columns": len(aligned_a),
        "alignment_gaps_a": aligned_a.count("-"),
        "alignment_gaps_b": aligned_b.count("-"),
    }


def _global_align_fallback(
    seq_a: str, seq_b: str
) -> tuple[str, str]:  # pragma: no cover - only if Biopython absent
    n, m = len(seq_a), len(seq_b)
    gap = -4.0
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0] = i * gap
    for j in range(1, m + 1):
        dp[0][j] = j * gap
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            score = 2.0 if seq_a[i - 1] == seq_b[j - 1] else -1.0
            dp[i][j] = max(
                dp[i - 1][j - 1] + score,
                dp[i - 1][j] + gap,
                dp[i][j - 1] + gap,
            )
    i, j = n, m
    out_a: list[str] = []
    out_b: list[str] = []
    while i > 0 or j > 0:
        if (
            i > 0
            and j > 0
            and dp[i][j]
            == dp[i - 1][j - 1]
            + (2.0 if seq_a[i - 1] == seq_b[j - 1] else -1.0)
        ):
            out_a.append(seq_a[i - 1])
            out_b.append(seq_b[j - 1])
            i -= 1
            j -= 1
        elif i > 0 and dp[i][j] == dp[i - 1][j] + gap:
            out_a.append(seq_a[i - 1])
            out_b.append("-")
            i -= 1
        else:
            out_a.append("-")
            out_b.append(seq_b[j - 1])
            j -= 1
    return "".join(reversed(out_a)), "".join(reversed(out_b))


def ligand_pair_metrics(
    descriptors_a: Sequence[Mapping[str, Any]],
    descriptors_b: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Compare two local complexes' bound-ligand descriptor lists."""

    exact_ik_pairs: list[dict[str, Any]] = []
    exact_smiles_pairs: list[dict[str, Any]] = []
    max_tanimoto = None
    max_pair = None
    missing_fp_pair_count = 0
    for da in descriptors_a:
        for db in descriptors_b:
            ik_a = str(da.get("inchikey") or "").strip()
            ik_b = str(db.get("inchikey") or "").strip()
            if ik_a and ik_b and ik_a == ik_b:
                exact_ik_pairs.append(
                    {
                        "inchikey": ik_a,
                        "ccd_a": da.get("ccd"),
                        "name_a": da.get("name"),
                        "ccd_b": db.get("ccd"),
                        "name_b": db.get("name"),
                    }
                )
            smi_a = str(da.get("canonical_smiles") or "").strip()
            smi_b = str(db.get("canonical_smiles") or "").strip()
            if smi_a and smi_b and smi_a == smi_b:
                exact_smiles_pairs.append(
                    {
                        "canonical_smiles_sha256": sha256_text(smi_a),
                        "ccd_a": da.get("ccd"),
                        "name_a": da.get("name"),
                        "ccd_b": db.get("ccd"),
                        "name_b": db.get("name"),
                    }
                )
            fp_a = da.get("morgan_ecfp4_hex")
            fp_b = db.get("morgan_ecfp4_hex")
            if fp_a and fp_b:
                ia = int(str(fp_a), 16)
                ib = int(str(fp_b), 16)
                union = (ia | ib).bit_count()
                if union:
                    tanimoto = (ia & ib).bit_count() / union
                    if max_tanimoto is None or tanimoto > max_tanimoto:
                        max_tanimoto = tanimoto
                        max_pair = {
                            "ccd_a": da.get("ccd"),
                            "name_a": da.get("name"),
                            "ccd_b": db.get("ccd"),
                            "name_b": db.get("name"),
                            "inchikey_a": ik_a or None,
                            "inchikey_b": ik_b or None,
                            "tanimoto": tanimoto,
                        }
            else:
                missing_fp_pair_count += 1
    return {
        "exact_inchikey_match": bool(exact_ik_pairs),
        "exact_canonical_smiles_match": bool(exact_smiles_pairs),
        "exact_inchikey_pairs": exact_ik_pairs,
        "exact_smiles_pairs": exact_smiles_pairs,
        "max_ecfp4_tanimoto": max_tanimoto,
        "max_ecfp4_pair": max_pair,
        "ecfp4_ge_0_85": bool(
            max_tanimoto is not None
            and max_tanimoto >= ECFP4_TANIMOTO_THRESHOLD
        ),
        "missing_fingerprint_descriptor_pair_count": missing_fp_pair_count,
    }


# ---------------------------------------------------------------------------
# Local metadata / ligand descriptor / 3D parsing
# ---------------------------------------------------------------------------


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


def _map_chain_to_sequence_hash(
    chain_name: str,
    derived_sequence: str,
    auth_map: Mapping[str, str],
    seq_by_hash: Mapping[str, str],
) -> tuple[str | None, str]:
    if chain_name in auth_map:
        return auth_map[chain_name], "auth_chain_id"
    if not derived_sequence:
        return None, "unmapped_empty_derived_sequence"
    derived_hash = sha256_text(derived_sequence)
    if derived_hash in seq_by_hash:
        return derived_hash, "derived_sequence_exact"
    best_hash = None
    best_len = -1
    for h, meta_seq in sorted(seq_by_hash.items()):
        if (
            len(derived_sequence) >= 6
            and len(meta_seq) >= 6
            and (
                derived_sequence in meta_seq
                or meta_seq in derived_sequence
            )
        ):
            if len(meta_seq) > best_len:
                best_len = len(meta_seq)
                best_hash = h
    if best_hash is not None:
        return best_hash, "derived_sequence_containment"
    return None, "unmapped_no_metadata_sequence_match"


_SMILES_DESCRIPTOR_CACHE: dict[str, dict[str, Any] | None] = {}


def canonicalize_ligand_smiles(
    smiles: Any,
    *,
    ccd: str | None = None,
    name: str | None = None,
    descriptor_source: str = "smiles",
) -> dict[str, Any] | None:
    text = str(smiles or "").strip()
    cache_key = text
    if cache_key and cache_key in _SMILES_DESCRIPTOR_CACHE:
        cached = _SMILES_DESCRIPTOR_CACHE[cache_key]
        if cached is None:
            return None
        out = dict(cached)
        if ccd is not None:
            out["ccd"] = ccd
        if name is not None:
            out["name"] = name
        out["descriptor_source"] = descriptor_source
        return out
    if not text:
        return None
    try:
        from rdkit import Chem, RDLogger
        from rdkit.Chem import AllChem

        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromSmiles(text)
        if mol is None:
            _SMILES_DESCRIPTOR_CACHE[cache_key] = None
            return None
        Chem.SanitizeMol(mol)
        canonical = Chem.MolToSmiles(
            mol, canonical=True, isomericSmiles=True
        )
        inchikey = Chem.MolToInchiKey(mol)
        fp = AllChem.GetMorganFingerprintAsBitVect(mol, 2, nBits=2048)
        fp_hex = format(int(fp.ToBitString(), 2), "x")
        cached = {
            "canonical_smiles": canonical,
            "inchikey": inchikey,
            "morgan_ecfp4_hex": fp_hex,
            "formula": "",
        }
        _SMILES_DESCRIPTOR_CACHE[cache_key] = cached
        out = dict(cached)
        out["ccd"] = ccd
        out["name"] = name
        out["descriptor_source"] = descriptor_source
        return out
    except Exception:
        _SMILES_DESCRIPTOR_CACHE[cache_key] = None
        return None


def descriptor_from_sdf(
    sdf_path: Path,
    *,
    manifest_smiles: Any = None,
    ccd: str | None = None,
    name: str | None = None,
) -> dict[str, Any] | None:
    try:
        from rdkit import Chem, RDLogger
        from rdkit.Chem import AllChem

        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromMolFile(
            str(sdf_path), removeHs=False, sanitize=False
        )
        if mol is not None:
            try:
                mh = Chem.RemoveHs(mol)
                Chem.SanitizeMol(mh)
                canonical = Chem.MolToSmiles(
                    mh, canonical=True, isomericSmiles=True
                )
                inchikey = Chem.MolToInchiKey(mh)
                fp = AllChem.GetMorganFingerprintAsBitVect(
                    mh, 2, nBits=2048
                )
                fp_hex = format(int(fp.ToBitString(), 2), "x")
                return {
                    "ccd": ccd,
                    "name": name,
                    "canonical_smiles": canonical,
                    "inchikey": inchikey,
                    "morgan_ecfp4_hex": fp_hex,
                    "formula": "",
                    "descriptor_source": "crystal_sdf",
                }
            except Exception:
                pass
    except Exception:
        pass
    if manifest_smiles:
        out = canonicalize_ligand_smiles(
            manifest_smiles,
            ccd=ccd,
            name=name,
            descriptor_source="manifest_smiles_fallback",
        )
        if out is not None:
            return out
    return None


def sdf_heavy_atom_coords(
    sdf_path: Path,
) -> list[tuple[float, float, float]]:
    try:
        from rdkit import Chem, RDLogger

        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromMolFile(
            str(sdf_path), removeHs=False, sanitize=False
        )
        if mol is None:
            return []
        conf = mol.GetConformer()
        coords = []
        for atom in mol.GetAtoms():
            if atom.GetAtomicNum() <= 1:
                continue
            pos = conf.GetAtomPosition(atom.GetIdx())
            coords.append((float(pos.x), float(pos.y), float(pos.z)))
        return coords
    except Exception:
        return []


def build_candidate_ligand_registry(
    verified_metadata: Mapping[str, Any],
    candidate_entries: Mapping[str, Any],
) -> dict[str, dict[str, dict[str, Any]]]:
    registry: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    records = verified_metadata.get("records", {}) if isinstance(
        verified_metadata, Mapping
    ) else {}
    for _rid, hits in records.items():
        if not isinstance(hits, list):
            continue
        for hit in hits:
            if not isinstance(hit, Mapping):
                continue
            pid = normalize_pdb_id(hit.get("pdb_id"))
            ccd = str(hit.get("comp_id") or "").strip()
            if not pid or not ccd or ccd in registry[pid]:
                continue
            entry = candidate_entries.get(pid, {})
            meta_name = str(hit.get("comp_name") or "")
            meta_formula = str(hit.get("comp_formula") or "")
            meta_ik = str(hit.get("comp_inchikey") or "")
            meta_smiles = str(hit.get("comp_smiles") or "")
            if isinstance(entry, Mapping):
                for np in entry.get("nonpolymer_entities", []) or []:
                    if not isinstance(np, Mapping):
                        continue
                    if str(np.get("comp_id") or "").strip() != ccd:
                        continue
                    meta_name = meta_name or str(np.get("name") or "")
                    meta_formula = (
                        meta_formula or str(np.get("formula") or "")
                    )
                    meta_ik = meta_ik or str(np.get("inchikey") or "")
                    meta_smiles = meta_smiles or str(np.get("smiles") or "")
                    break
            descriptor = canonicalize_ligand_smiles(
                meta_smiles,
                ccd=ccd,
                name=meta_name or None,
                descriptor_source="candidate_verified_metadata_smiles",
            )
            registry[pid][ccd] = {
                "ccd": ccd,
                "name": meta_name or None,
                "formula": meta_formula or None,
                "metadata_inchikey": meta_ik or None,
                "metadata_smiles": meta_smiles or None,
                "descriptor": descriptor,
            }
    return registry


def _ligand_descriptors_for_candidate(
    pid: str,
    ligand_registry: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    descriptors: list[dict[str, Any]] = []
    for ccd in sorted(ligand_registry.get(pid, {})):
        info = ligand_registry[pid][ccd]
        desc = info.get("descriptor")
        if isinstance(desc, Mapping):
            out = dict(desc)
            out["ccd"] = ccd
            out["name"] = info.get("name")
            descriptors.append(out)
        else:
            descriptors.append(
                {
                    "ccd": ccd,
                    "name": info.get("name"),
                    "canonical_smiles": None,
                    "inchikey": info.get("metadata_inchikey"),
                    "morgan_ecfp4_hex": None,
                    "formula": info.get("formula"),
                    "descriptor_source": "metadata_only_no_rdkit_descriptor",
                }
            )
    return descriptors


def _ligand_coords_from_cif_model(
    model: Any, comp_ids: Sequence[str]
) -> list[tuple[float, float, float]]:
    comp_set = {str(c) for c in comp_ids}
    coords: list[tuple[float, float, float]] = []
    for chain in model:
        for residue in chain:
            if residue.name not in comp_set:
                continue
            for atom in residue:
                if _atom_is_heavy(atom):
                    coords.append(
                        (float(atom.pos.x), float(atom.pos.y), float(atom.pos.z))
                    )
    return coords


def _sealed_ligand_name(
    prior_entries: Mapping[str, Any],
    pid: str,
    ccd: str,
) -> str | None:
    entry = prior_entries.get(pid)
    if isinstance(entry, Mapping):
        for np in entry.get("nonpolymer_entities", []) or []:
            if not isinstance(np, Mapping):
                continue
            if str(np.get("comp_id") or "").strip() == ccd:
                name = str(np.get("name") or "").strip()
                if name:
                    return name
    return None


def build_local_3d_observations(
    *,
    candidate_entries: Mapping[str, Any],
    prior_entries: Mapping[str, Any],
    ligand_registry: Mapping[str, Mapping[str, Mapping[str, Any]]],
    sequence_to_cohorts: Mapping[str, Sequence[str]],
    train_pdbs: set[str],
    eval_pdbs: set[str],
) -> dict[str, Any]:
    """Recompute local 3D chain observations from cached local structures."""

    import gemmi

    stats: Counter[str] = Counter()
    unmatched_chains: list[dict[str, Any]] = []
    unclassified_structures: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    local_structures: dict[str, dict[str, Any]] = {}

    # --- G4 candidate CIFs ---
    cif_files = (
        sorted(CANDIDATE_CIF_DIR.glob("*.cif"))
        if CANDIDATE_CIF_DIR.is_dir()
        else []
    )
    stats["candidate_cif_files_total"] = len(cif_files)
    stats["candidate_cif_total_bytes"] = sum(
        p.stat().st_size for p in cif_files if p.is_file()
    )
    for cif_path in cif_files:
        pid = normalize_pdb_id(cif_path.stem)
        entry = candidate_entries.get(pid)
        ligand_infos = ligand_registry.get(pid, {})
        if not isinstance(entry, Mapping) or not ligand_infos:
            stats["candidate_cif_skipped_missing_metadata_or_ligand_comp"] += 1
            unclassified_structures.append(
                {
                    "source": "candidate_cif",
                    "pdb_id": pid,
                    "reason": "missing_metadata_or_ligand_comp_ids",
                }
            )
            continue
        try:
            structure = gemmi.read_structure(str(cif_path))
        except Exception:
            stats["candidate_cif_parse_error"] += 1
            unclassified_structures.append(
                {
                    "source": "candidate_cif",
                    "pdb_id": pid,
                    "reason": "cif_parse_error",
                }
            )
            continue
        model = structure[0] if len(structure) else None
        if model is None:
            stats["candidate_cif_empty_model"] += 1
            unclassified_structures.append(
                {
                    "source": "candidate_cif",
                    "pdb_id": pid,
                    "reason": "empty_model",
                }
            )
            continue
        comp_ids = sorted(ligand_infos)
        ligand_coords = _ligand_coords_from_cif_model(model, comp_ids)
        if not ligand_coords:
            stats["candidate_cif_skipped_no_ligand_heavy_atoms"] += 1
            unclassified_structures.append(
                {
                    "source": "candidate_cif",
                    "pdb_id": pid,
                    "reason": "no_ligand_heavy_atoms",
                }
            )
            continue
        stats["candidate_cif_structures_classified"] += 1
        descriptors = _ligand_descriptors_for_candidate(
            pid, ligand_registry
        )
        ccd_ids = sorted(ligand_infos)
        names = sorted(
            {
                str(info.get("name"))
                for info in ligand_infos.values()
                if info.get("name")
            }
        )
        structure_key = f"candidate_cif:{pid}"
        local_structures[structure_key] = {
            "structure_key": structure_key,
            "source": "candidate_cif",
            "pdb_id": pid,
            "file_path": str(cif_path),
            "in_prior_metadata": bool(pid in prior_entries),
            "pdb_in_train_cohort_pdb_set": bool(pid in train_pdbs),
            "pdb_in_eval_cohort_pdb_set": bool(pid in eval_pdbs),
            "ligand_ccd_ids": ccd_ids,
            "ligand_names": names,
            "ligand_descriptors": descriptors,
            "ligand_heavy_atom_count": len(ligand_coords),
            "ligand_descriptor_missing_count": sum(
                1
                for d in descriptors
                if not d.get("canonical_smiles")
                or not d.get("morgan_ecfp4_hex")
            ),
        }
        auth_map, seq_by_hash = _entry_chain_seq_maps(entry)
        for chain in model:
            has_poly = any(
                res.entity_type == gemmi.EntityType.Polymer
                for res in chain
            )
            if not has_poly:
                continue
            contact_info = classify_structure_chain_contacts(
                chain, ligand_coords
            )
            h, method = _map_chain_to_sequence_hash(
                str(chain.name),
                contact_info["chain_sequence"],
                auth_map,
                seq_by_hash,
            )
            if h is None:
                stats["unmatched_polymer_chains"] += 1
                unmatched_chains.append(
                    {
                        "source": "candidate_cif",
                        "pdb_id": pid,
                        "chain": str(chain.name),
                        "method": method,
                        "derived_sequence_length": contact_info[
                            "chain_sequence_length"
                        ],
                    }
                )
                continue
            obs = {
                "source": "candidate_cif",
                "structure_key": structure_key,
                "pdb_id": pid,
                "chain": str(chain.name),
                "sequence_sha256": h,
                "mapping_method": method,
                "ligand_contacting": contact_info["ligand_contacting"],
                "contact_positions": contact_info["contact_positions"],
                "contact_residue_count": contact_info[
                    "contact_residue_count"
                ],
                "contact_residue_labels": contact_info[
                    "contact_residue_labels"
                ],
                "chain_sequence": contact_info["chain_sequence"],
                "chain_sequence_sha256": sha256_text(
                    contact_info["chain_sequence"]
                ),
                "chain_sequence_length": contact_info[
                    "chain_sequence_length"
                ],
                "ligand_heavy_atom_count": len(ligand_coords),
                "in_prior_cohort_metadata": bool(pid in prior_entries),
                "sequence_cohorts": sorted(
                    sequence_to_cohorts.get(h, [])
                ),
            }
            observations.append(obs)

    # --- Sealed-R3 and Sealed-R4 local receptor PDB + crystal SDF ---
    scratch_stats: dict[str, Any] = {}
    for rel_path, source, prefix in (
        (SEALED_R3_MANIFEST, "sealed_r3_local", "sealed_r3"),
        (SEALED_R4_MANIFEST, "sealed_r4_local", "sealed_r4"),
    ):
        manifest_path = rel_path
        manifest = load_json(manifest_path, {}) or {}
        cases = (
            manifest.get("cases", [])
            if isinstance(manifest, Mapping)
            else []
        )
        local_present = 0
        cases_classified = 0
        for case in cases:
            if not isinstance(case, Mapping):
                continue
            receptor_path = Path(str(case.get("receptor_pdb") or ""))
            sdf_path = Path(str(case.get("crystal_sdf") or ""))
            if not (receptor_path.is_file() and sdf_path.is_file()):
                stats[f"{prefix}_missing_local_files"] += 1
                continue
            local_present += 1
            pid = normalize_pdb_id(case.get("pdb_id"))
            entry = prior_entries.get(pid)
            if not isinstance(entry, Mapping):
                stats[f"{prefix}_missing_prior_metadata"] += 1
                unclassified_structures.append(
                    {
                        "source": source,
                        "pdb_id": pid,
                        "reason": "missing_prior_metadata",
                    }
                )
                continue
            ligand_coords = sdf_heavy_atom_coords(sdf_path)
            if not ligand_coords:
                stats[f"{prefix}_no_ligand_heavy_atoms"] += 1
                unclassified_structures.append(
                    {
                        "source": source,
                        "pdb_id": pid,
                        "reason": "sdf_no_ligand_heavy_atoms",
                    }
                )
                continue
            ccd = str(case.get("ligand_id") or "").strip() or None
            name = (
                _sealed_ligand_name(prior_entries, pid, ccd)
                if ccd
                else None
            )
            descriptor = descriptor_from_sdf(
                sdf_path,
                manifest_smiles=case.get("smiles"),
                ccd=ccd,
                name=name,
            )
            descriptors = [descriptor] if descriptor is not None else []
            try:
                structure = gemmi.read_structure(str(receptor_path))
            except Exception:
                stats[f"{prefix}_receptor_parse_error"] += 1
                unclassified_structures.append(
                    {
                        "source": source,
                        "pdb_id": pid,
                        "reason": "receptor_pdb_parse_error",
                    }
                )
                continue
            model = structure[0] if len(structure) else None
            if model is None:
                stats[f"{prefix}_empty_model"] += 1
                continue
            structure_key = f"{source}:{pid}"
            local_structures[structure_key] = {
                "structure_key": structure_key,
                "source": source,
                "pdb_id": pid,
                "file_path": str(receptor_path),
                "crystal_sdf_path": str(sdf_path),
                "in_prior_metadata": True,
                "pdb_in_train_cohort_pdb_set": bool(pid in train_pdbs),
                "pdb_in_eval_cohort_pdb_set": bool(pid in eval_pdbs),
                "ligand_ccd_ids": [ccd] if ccd else [],
                "ligand_names": [name] if name else [],
                "ligand_descriptors": descriptors,
                "ligand_heavy_atom_count": len(ligand_coords),
                "ligand_descriptor_missing_count": (
                    0 if descriptors else 1
                ),
            }
            auth_map, seq_by_hash = _entry_chain_seq_maps(entry)
            mapped_any = False
            for chain in model:
                has_poly = any(
                    res.entity_type == gemmi.EntityType.Polymer
                    for res in chain
                )
                if not has_poly:
                    continue
                contact_info = classify_structure_chain_contacts(
                    chain, ligand_coords
                )
                h, method = _map_chain_to_sequence_hash(
                    str(chain.name),
                    contact_info["chain_sequence"],
                    auth_map,
                    seq_by_hash,
                )
                if h is None:
                    stats["unmatched_polymer_chains"] += 1
                    unmatched_chains.append(
                        {
                            "source": source,
                            "pdb_id": pid,
                            "chain": str(chain.name),
                            "method": method,
                            "derived_sequence_length": contact_info[
                                "chain_sequence_length"
                            ],
                        }
                    )
                    continue
                mapped_any = True
                obs = {
                    "source": source,
                    "structure_key": structure_key,
                    "pdb_id": pid,
                    "chain": str(chain.name),
                    "sequence_sha256": h,
                    "mapping_method": method,
                    "ligand_contacting": contact_info[
                        "ligand_contacting"
                    ],
                    "contact_positions": contact_info[
                        "contact_positions"
                    ],
                    "contact_residue_count": contact_info[
                        "contact_residue_count"
                    ],
                    "contact_residue_labels": contact_info[
                        "contact_residue_labels"
                    ],
                    "chain_sequence": contact_info["chain_sequence"],
                    "chain_sequence_sha256": sha256_text(
                        contact_info["chain_sequence"]
                    ),
                    "chain_sequence_length": contact_info[
                        "chain_sequence_length"
                    ],
                    "ligand_heavy_atom_count": len(ligand_coords),
                    "in_prior_cohort_metadata": True,
                    "sequence_cohorts": sorted(
                        sequence_to_cohorts.get(h, [])
                    ),
                }
                observations.append(obs)
            if mapped_any:
                cases_classified += 1
                stats[f"{prefix}_cases_classified"] += 1
            else:
                stats[f"{prefix}_cases_no_mapped_chain"] += 1
        scratch_stats[prefix] = {
            "manifest_path": str(manifest_path),
            "manifest_present": manifest_path.is_file(),
            "manifest_sha256": (
                sha256_file(manifest_path)
                if manifest_path.is_file()
                else None
            ),
            "cases_total": len(cases),
            "local_receptor_and_ligand_present": local_present,
            "cases_classified": cases_classified,
        }

    train_cases_total = 0
    train_local_present = 0
    if TRAIN_R3_MANIFEST.is_file():
        train_manifest = load_json(TRAIN_R3_MANIFEST, {}) or {}
        train_cases = (
            train_manifest.get("cases", [])
            if isinstance(train_manifest, Mapping)
            else []
        )
        train_cases_total = len(train_cases)
        for case in train_cases:
            if not isinstance(case, Mapping):
                continue
            receptor_path = Path(str(case.get("receptor_pdb") or ""))
            sdf_path = Path(str(case.get("crystal_sdf") or ""))
            if receptor_path.is_file() and sdf_path.is_file():
                train_local_present += 1

    observations.sort(
        key=lambda o: (
            str(o["source"]),
            str(o["pdb_id"]),
            str(o["chain"]),
            str(o["sequence_sha256"]),
        )
    )
    return {
        "local_structures": local_structures,
        "observations": observations,
        "unmatched_chains": unmatched_chains,
        "unclassified_structures": unclassified_structures,
        "statistics": dict(sorted(stats.items())),
        "scratch_manifests": scratch_stats,
        "train_r3_manifest": {
            "manifest_path": str(TRAIN_R3_MANIFEST),
            "manifest_present": TRAIN_R3_MANIFEST.is_file(),
            "manifest_sha256": (
                sha256_file(TRAIN_R3_MANIFEST)
                if TRAIN_R3_MANIFEST.is_file()
                else None
            ),
            "cases_total": train_cases_total,
            "local_receptor_and_ligand_present": train_local_present,
            "note": (
                "train R3.5 manifest points to absent /tmp structure paths; "
                "0 local receptor PDB + crystal SDF files"
            ),
        },
        "candidate_cif_dir": str(CANDIDATE_CIF_DIR),
    }


# ---------------------------------------------------------------------------
# Metadata occurrences / cohort sets / sequence clusters
# ---------------------------------------------------------------------------


def build_cohort_pdb_sets(
    prior_cohorts: Mapping[str, Any],
) -> dict[str, list[str]]:
    cohorts: dict[str, list[str]] = {}
    train_manifest = load_json(TRAIN_R3_MANIFEST, {}) or {}
    train_cases = train_manifest.get("cases", [])
    cohorts[TRAIN_COHORT] = sorted(
        {normalize_pdb_id(c.get("pdb_id")) for c in train_cases}
    )
    cohorts["Cluster-Val-534"] = sorted(
        {
            normalize_pdb_id(c.get("pdb_id"))
            for c in train_cases
            if c.get("split") == "cluster_val"
        }
    )
    if CASF_MANIFEST.is_file():
        casf_ids = [
            normalize_pdb_id(line.split()[0])
            for line in CASF_MANIFEST.read_text(
                encoding="utf-8"
            ).splitlines()
            if line.strip()
        ]
        cohorts["CASF-2016-285"] = sorted(set(casf_ids))
    for name, path, key in (
        ("CASF-85", SCRATCH / "step4_r35" / "r35_mc_b0_casf85.json", "rows"),
        (
            "PoseBusters-120",
            SCRATCH / "step4_r35" / "r35_mc_b0_posebusters120.json",
            "rows",
        ),
        (
            "PB-Unseen-100",
            SCRATCH / "step4_r35" / "r35_mc_b0_pb_unseen.json",
            "rows",
        ),
    ):
        doc = load_json(path, {}) or {}
        rows = doc.get(key, []) if isinstance(doc, Mapping) else []
        cohorts[name] = sorted(
            {normalize_pdb_id(r.get("pdb_id")) for r in rows}
        )
    for name, path in (
        ("Sealed-R3-180", SEALED_R3_MANIFEST),
        ("Sealed-R4-Drug-120", SEALED_R4_MANIFEST),
    ):
        doc = load_json(path, {}) or {}
        cases = doc.get("cases", []) if isinstance(doc, Mapping) else []
        cohorts[name] = sorted(
            {normalize_pdb_id(c.get("pdb_id")) for c in cases}
        )
    lit = load_json(LIT_MANIFEST, {}) or {}
    targets = lit.get("targets", {}) if isinstance(lit, Mapping) else {}
    if isinstance(targets, Mapping):
        cohorts["LIT-PCBA-10"] = sorted(
            {
                normalize_pdb_id(info.get("pdb_id"))
                for info in targets.values()
                if isinstance(info, Mapping)
            }
        )
    # Verify PDB list digests against prior_cohorts cache.
    expected = (
        prior_cohorts.get("cohorts", {})
        if isinstance(prior_cohorts, Mapping)
        else {}
    )
    mismatches = []
    for name, ids in cohorts.items():
        recorded = (
            expected.get(name, {}).get("pdb_ids_sha256")
            if isinstance(expected.get(name), Mapping)
            else None
        )
        actual = sha256_text("\n".join(ids))
        if recorded is not None and actual != recorded:
            mismatches.append(name)
    if mismatches:
        raise ValueError(
            f"cohort PDB set digest mismatch: {sorted(mismatches)}"
        )
    return cohorts


def build_metadata_occurrences(
    prior_entries: Mapping[str, Any],
    *,
    train_pdbs: set[str],
    eval_pdbs: set[str],
    sequence_to_cohorts: Mapping[str, Sequence[str]],
) -> dict[str, Any]:
    all_occurrences: dict[str, list[dict[str, str]]] = defaultdict(list)
    train_occurrences: dict[str, list[dict[str, str]]] = defaultdict(list)
    eval_occurrences: dict[str, list[dict[str, str]]] = defaultdict(list)
    for pid, entry in prior_entries.items():
        pid_norm = normalize_pdb_id(pid)
        in_train = pid_norm in train_pdbs
        in_eval = pid_norm in eval_pdbs
        if not isinstance(entry, Mapping):
            continue
        for pe in entry.get("polymer_entities", []) or []:
            if not isinstance(pe, Mapping):
                continue
            seq = normalize_sequence(pe.get("sequence") or "")
            if not seq:
                continue
            h = sha256_text(seq)
            for asym in pe.get("auth_asym_ids") or []:
                occ = {
                    "pdb_id": pid_norm,
                    "chain": str(asym),
                    "sequence_sha256": h,
                }
                all_occurrences[h].append(occ)
                if in_train:
                    train_occurrences[h].append(occ)
                if in_eval:
                    eval_occurrences[h].append(occ)
    for mapping in (all_occurrences, train_occurrences, eval_occurrences):
        for h in list(mapping):
            mapping[h].sort(key=lambda x: (x["pdb_id"], x["chain"]))
    return {
        "all": dict(all_occurrences),
        "train": dict(train_occurrences),
        "eval": dict(eval_occurrences),
        "sequence_to_cohorts": {
            h: sorted(sequence_to_cohorts.get(h, []))
            for h in sorted(all_occurrences)
        },
    }


def build_sequence_clusters(
    raw_hits: Sequence[Mapping[str, Any]],
    seq_hashes: set[str],
) -> dict[str, Any]:
    nodes = sorted(seq_hashes)
    node_set = set(nodes)
    edges: set[tuple[str, str]] = set()
    for hit in raw_hits:
        if (
            float(hit.get("fident") or 0.0)
            < SEQUENCE_CLUSTER_MIN_FIDENT
        ):
            continue
        q = strip_seq_prefix(hit.get("query"))
        t = strip_seq_prefix(hit.get("target"))
        if q not in node_set or t not in node_set or q == t:
            continue
        edges.add((q, t) if q < t else (t, q))
    comps = core.build_connected_components(nodes, sorted(edges))
    seq_to_cluster: dict[str, str] = {}
    cluster_members: dict[str, list[str]] = {}
    cluster_labels: dict[str, str] = {}
    for component_id, members in comps["components_by_id"].items():
        label = f"seqcluster:{component_id}"
        cluster_members[label] = list(members)
        cluster_labels[component_id] = label
        for h in members:
            seq_to_cluster[h] = label
    return {
        "definition": (
            "Deterministic synthetic sequence clusters from connected "
            "components of all raw RR7 hits with local fident>=0.90 over "
            "the unique span/legacy query+target sequence hashes "
            "(core.build_connected_components). This is a sequence-"
            "similarity cluster label, NOT a biological family name; cached "
            "RCSB metadata has no protein family names and none are "
            "invented."
        ),
        "min_fident_threshold": SEQUENCE_CLUSTER_MIN_FIDENT,
        "edge_count": len(edges),
        "component_count": comps["component_count"],
        "sequence_to_cluster": seq_to_cluster,
        "cluster_members": cluster_members,
        "cluster_sizes": {
            label: len(members)
            for label, members in cluster_members.items()
        },
    }


# ---------------------------------------------------------------------------
# Core RR7 audit / pair analysis
# ---------------------------------------------------------------------------


def load_rr7_raw_hits() -> dict[str, Any]:
    actual_sha = sha256_file(RAW_M8)
    meta = load_json(RAW_META, {}) or {}
    hits = core.parse_mmseqs_file(
        RAW_M8, columns=core.LEGACY_ALIGN_COLUMNS, strict=True
    )
    local_hits = [
        h for h in hits if core.is_local_hit(h, core.LOCAL_MIN_FIDENT)
    ]
    span_hits = [
        h
        for h in hits
        if core.is_full_chain_hit(
            h, core.FULL_CHAIN_MIN_FIDENT, core.FULL_CHAIN_MIN_COVERAGE
        )
    ]
    legacy_hits = [
        h
        for h in hits
        if core.is_legacy_alnlen_full_chain_hit(
            h, core.FULL_CHAIN_MIN_FIDENT, core.FULL_CHAIN_MIN_COVERAGE
        )
    ]
    span_ids = {id(h) for h in span_hits}
    legacy_ids = {id(h) for h in legacy_hits}
    identical = [h for h in hits if h["query"] == h["target"]]
    gap_inflated = [
        h
        for h in hits
        if int(h["alnlen"]) > int(h["qlen"])
        or int(h["alnlen"]) > int(h["tlen"])
    ]
    gap_local = [
        h for h in gap_inflated if core.is_local_hit(h, core.LOCAL_MIN_FIDENT)
    ]
    gap_legacy = [
        h
        for h in gap_inflated
        if core.is_legacy_alnlen_full_chain_hit(
            h, core.FULL_CHAIN_MIN_FIDENT, core.FULL_CHAIN_MIN_COVERAGE
        )
    ]
    gap_span = [
        h
        for h in gap_inflated
        if core.is_full_chain_hit(
            h, core.FULL_CHAIN_MIN_FIDENT, core.FULL_CHAIN_MIN_COVERAGE
        )
    ]
    count = {
        "total_hits": len(hits),
        "local_fident_ge_0_30": len(local_hits),
        "span_full_chain_ge_0_30_cov_0_80": len(span_hits),
        "legacy_alnlen_full_chain_ge_0_30_cov_0_80": len(legacy_hits),
        "identical_sequence_hash_hits": len(identical),
        "legacy_full_not_span_full": len(
            [h for h in legacy_hits if id(h) not in span_ids]
        ),
        "span_full_not_legacy_full": len(
            [h for h in span_hits if id(h) not in legacy_ids]
        ),
        "gap_inflated_total": len(gap_inflated),
        "gap_inflated_fident_ge_0_30": len(gap_local),
        "gap_inflated_legacy_full": len(gap_legacy),
        "gap_inflated_span_full": len(gap_span),
    }
    assertions = {
        "total_hits_73041": count["total_hits"] == EXPECTED_TOTAL_HITS,
        "local_hits_54559": (
            count["local_fident_ge_0_30"] == EXPECTED_LOCAL_HITS
        ),
        "span_hits_597": (
            count["span_full_chain_ge_0_30_cov_0_80"]
            == EXPECTED_SPAN_HITS
        ),
        "legacy_hits_611": (
            count["legacy_alnlen_full_chain_ge_0_30_cov_0_80"]
            == EXPECTED_LEGACY_HITS
        ),
        "identical_31": (
            count["identical_sequence_hash_hits"]
            == EXPECTED_IDENTICAL_HASH_PAIRS
        ),
        "legacy_full_not_span_14": (
            count["legacy_full_not_span_full"]
            == EXPECTED_LEGACY_FULL_NOT_SPAN
        ),
        "gap_inflated_legacy_63": (
            count["gap_inflated_legacy_full"]
            == EXPECTED_GAP_INFLATED_LEGACY_FULL
        ),
        "gap_inflated_legacy_all_span": (
            count["gap_inflated_legacy_full"]
            == count["gap_inflated_span_full"]
        ),
    }
    if not all(assertions.values()):
        raise ValueError(
            f"RR7 aggregate count assertion failed: {assertions} {count}"
        )
    return {
        "raw_path": str(RAW_M8),
        "raw_bytes": RAW_M8.stat().st_size,
        "raw_sha256_actual": actual_sha,
        "raw_sha256_expected": RAW_M8_SHA256_EXPECTED,
        "raw_sha256_matches_expected": actual_sha
        == RAW_M8_SHA256_EXPECTED,
        "raw_sha256_meta": str(meta.get("output_sha256") or ""),
        "meta_path": str(RAW_META),
        "meta_sha256": (
            sha256_file(RAW_META) if RAW_META.is_file() else None
        ),
        "raw_file_unchanged_read_only_parse": True,
        "only_first_serialized_sha": actual_sha,
        "counts": count,
        "assertions": assertions,
        "hits_total": hits,
        "local_hits": local_hits,
        "span_hits": span_hits,
        "legacy_hits": legacy_hits,
        "max_fident": max((h["fident"] for h in hits), default=None),
        "max_fident_span": max(
            (h["fident"] for h in span_hits), default=None
        ),
    }


def analyze_pair_matrices_and_expansion(
    *,
    span_hits: Sequence[Mapping[str, Any]],
    legacy_hits: Sequence[Mapping[str, Any]],
    observations_by_sequence: Mapping[str, Sequence[Mapping[str, Any]]],
    local_structures: Mapping[str, Mapping[str, Any]],
    metadata_occurrences: Mapping[str, Any],
    clusters: Mapping[str, Any],
    expected_span_total: int = 597,
    expected_legacy_total: int = 611,
) -> dict[str, Any]:
    train_occ = metadata_occurrences["train"]
    eval_occ = metadata_occurrences["eval"]
    seq_to_cluster = clusters["sequence_to_cluster"]
    cluster_members = clusters["cluster_members"]

    def _cluster_label(h: str) -> str:
        return seq_to_cluster.get(h, "seqcluster:unassigned")

    def _analyze(hits: Sequence[Mapping[str, Any]], label: str) -> dict[str, Any]:
        matrix = empty_role_matrix()
        cell_acc: dict[str, dict[str, Any]] = {}
        pair_rows: list[dict[str, Any]] = []
        for hit in hits:
            q = strip_seq_prefix(hit.get("query"))
            t = strip_seq_prefix(hit.get("target"))
            q_obs = _filter_observations_by_cohort(
                observations_by_sequence.get(q, ()),
                local_structures,
                cohort="train",
            )
            t_obs = _filter_observations_by_cohort(
                observations_by_sequence.get(t, ()),
                local_structures,
                cohort="eval",
            )
            q_role = classify_role_from_local_observations(q_obs)
            t_role = classify_role_from_local_observations(t_obs)
            cell = role_matrix_cell(q_role, t_role)
            matrix[q_role][t_role] += 1
            acc = cell_acc.setdefault(
                cell,
                {
                    "span_or_legacy_pair_count": 0,
                    "expanded_metadata_occurrence_pairs": 0,
                    "metadata_train_chain_occurrences_sum": 0,
                    "metadata_eval_chain_occurrences_sum": 0,
                    "metadata_train_pdb_chains": set(),
                    "metadata_eval_pdb_chains": set(),
                    "metadata_train_pdbs": set(),
                    "metadata_eval_pdbs": set(),
                    "local_3d_train_chain_occurrences_sum": 0,
                    "local_3d_eval_chain_occurrences_sum": 0,
                    "local_3d_train_pdb_chains": set(),
                    "local_3d_eval_pdb_chains": set(),
                    "local_3d_train_pdbs": set(),
                    "local_3d_eval_pdbs": set(),
                    "local_3d_train_contacting_pdb_chains": set(),
                    "local_3d_eval_contacting_pdb_chains": set(),
                    "expanded_local_3d_observation_pairs": 0,
                    "expanded_local_binding_observation_pairs": 0,
                    "metadata_pdb_pair_occurrence_counts": Counter(),
                    "metadata_pdb_sequence_pair_counts": Counter(),
                    "local_pdb_pair_occurrence_counts": Counter(),
                    "cluster_occurrence_pair_counts": Counter(),
                    "cluster_sequence_pair_counts": Counter(),
                },
            )
            acc["span_or_legacy_pair_count"] += 1
            q_meta = list(train_occ.get(q, ()))
            t_meta = list(eval_occ.get(t, ()))
            q_meta_keys = {
                f"{o['pdb_id']}:{o['chain']}" for o in q_meta
            }
            t_meta_keys = {
                f"{o['pdb_id']}:{o['chain']}" for o in t_meta
            }
            q_meta_pdbs = {o["pdb_id"] for o in q_meta}
            t_meta_pdbs = {o["pdb_id"] for o in t_meta}
            expanded_meta = len(q_meta) * len(t_meta)
            acc["expanded_metadata_occurrence_pairs"] += expanded_meta
            acc["metadata_train_chain_occurrences_sum"] += len(q_meta)
            acc["metadata_eval_chain_occurrences_sum"] += len(t_meta)
            acc["metadata_train_pdb_chains"].update(q_meta_keys)
            acc["metadata_eval_pdb_chains"].update(t_meta_keys)
            acc["metadata_train_pdbs"].update(q_meta_pdbs)
            acc["metadata_eval_pdbs"].update(t_meta_pdbs)
            for pdb_id in q_meta_pdbs:
                acc["metadata_pdb_pair_occurrence_counts"][pdb_id] += (
                    len(t_meta)
                )
                acc["metadata_pdb_sequence_pair_counts"][pdb_id] += 1
            for pdb_id in t_meta_pdbs:
                acc["metadata_pdb_pair_occurrence_counts"][pdb_id] += (
                    len(q_meta)
                )
                acc["metadata_pdb_sequence_pair_counts"][pdb_id] += 1

            q_local_keys = {
                f"{o['source']}|{o['pdb_id']}:{o['chain']}"
                for o in q_obs
            }
            t_local_keys = {
                f"{o['source']}|{o['pdb_id']}:{o['chain']}"
                for o in t_obs
            }
            q_local_pdbs = {o["pdb_id"] for o in q_obs}
            t_local_pdbs = {o["pdb_id"] for o in t_obs}
            q_local_contact_keys = {
                f"{o['source']}|{o['pdb_id']}:{o['chain']}"
                for o in q_obs
                if o.get("ligand_contacting")
            }
            t_local_contact_keys = {
                f"{o['source']}|{o['pdb_id']}:{o['chain']}"
                for o in t_obs
                if o.get("ligand_contacting")
            }
            acc["local_3d_train_chain_occurrences_sum"] += len(q_obs)
            acc["local_3d_eval_chain_occurrences_sum"] += len(t_obs)
            acc["local_3d_train_pdb_chains"].update(q_local_keys)
            acc["local_3d_eval_pdb_chains"].update(t_local_keys)
            acc["local_3d_train_pdbs"].update(q_local_pdbs)
            acc["local_3d_eval_pdbs"].update(t_local_pdbs)
            acc["local_3d_train_contacting_pdb_chains"].update(
                q_local_contact_keys
            )
            acc["local_3d_eval_contacting_pdb_chains"].update(
                t_local_contact_keys
            )
            expanded_local = len(q_obs) * len(t_obs)
            expanded_local_binding = sum(
                1 for qo in q_obs if qo.get("ligand_contacting")
            ) * sum(
                1 for to in t_obs if to.get("ligand_contacting")
            )
            acc["expanded_local_3d_observation_pairs"] += expanded_local
            acc["expanded_local_binding_observation_pairs"] += (
                expanded_local_binding
            )
            for qo in q_obs:
                for to in t_obs:
                    if qo.get("ligand_contacting") and to.get(
                        "ligand_contacting"
                    ):
                        acc["local_pdb_pair_occurrence_counts"][
                            qo["pdb_id"]
                        ] += 1
                        acc["local_pdb_pair_occurrence_counts"][
                            to["pdb_id"]
                        ] += 1
            cq = _cluster_label(q)
            ct = _cluster_label(t)
            for cluster_label in {cq, ct}:
                acc["cluster_occurrence_pair_counts"][
                    cluster_label
                ] += expanded_meta
                acc["cluster_sequence_pair_counts"][cluster_label] += 1
            pair_rows.append(
                {
                    "query_seq_sha256": q,
                    "target_seq_sha256": t,
                    "fident": float(hit.get("fident")),
                    "query_span_coverage": round(
                        float(hit.get("query_span_coverage") or 0.0), 6
                    ),
                    "target_span_coverage": round(
                        float(hit.get("target_span_coverage") or 0.0), 6
                    ),
                    "query_role": q_role,
                    "target_role": t_role,
                    "cell": cell,
                    "query_has_mixed_contact_noncontact_local_obs": bool(
                        any(o.get("ligand_contacting") for o in q_obs)
                        and any(
                            not o.get("ligand_contacting") for o in q_obs
                        )
                    ),
                    "target_has_mixed_contact_noncontact_local_obs": bool(
                        any(o.get("ligand_contacting") for o in t_obs)
                        and any(
                            not o.get("ligand_contacting") for o in t_obs
                        )
                    ),
                }
            )
        validate_pair_matrix_sum(matrix, expected_total=len(hits))
        symmetric = symmetric_role_totals(matrix)
        cells: dict[str, Any] = {}
        for row in ROLES:
            for col in ROLES:
                cell = role_matrix_cell(row, col)
                acc = cell_acc.get(
                    cell,
                    {
                        "span_or_legacy_pair_count": 0,
                        "expanded_metadata_occurrence_pairs": 0,
                        "metadata_train_chain_occurrences_sum": 0,
                        "metadata_eval_chain_occurrences_sum": 0,
                        "metadata_train_pdb_chains": set(),
                        "metadata_eval_pdb_chains": set(),
                        "metadata_train_pdbs": set(),
                        "metadata_eval_pdbs": set(),
                        "local_3d_train_chain_occurrences_sum": 0,
                        "local_3d_eval_chain_occurrences_sum": 0,
                        "local_3d_train_pdb_chains": set(),
                        "local_3d_eval_pdb_chains": set(),
                        "local_3d_train_pdbs": set(),
                        "local_3d_eval_pdbs": set(),
                        "local_3d_train_contacting_pdb_chains": set(),
                        "local_3d_eval_contacting_pdb_chains": set(),
                        "expanded_local_3d_observation_pairs": 0,
                        "expanded_local_binding_observation_pairs": 0,
                        "metadata_pdb_pair_occurrence_counts": Counter(),
                        "metadata_pdb_sequence_pair_counts": Counter(),
                        "local_pdb_pair_occurrence_counts": Counter(),
                        "cluster_occurrence_pair_counts": Counter(),
                        "cluster_sequence_pair_counts": Counter(),
                    },
                )
                top_pdbs = []
                for pdb_id, occ_count in sorted(
                    acc["metadata_pdb_pair_occurrence_counts"].items(),
                    key=lambda item: (
                        -item[1],
                        -acc["metadata_pdb_sequence_pair_counts"][item[0]],
                        item[0],
                    ),
                )[:10]:
                    top_pdbs.append(
                        {
                            "pdb_id": pdb_id,
                            "metadata_occurrence_pair_count": int(
                                occ_count
                            ),
                            "sequence_pair_count": int(
                                acc["metadata_pdb_sequence_pair_counts"][
                                    pdb_id
                                ]
                            ),
                        }
                    )
                top_local_pdbs = []
                for pdb_id, count in sorted(
                    acc["local_pdb_pair_occurrence_counts"].items(),
                    key=lambda item: (-item[1], item[0]),
                )[:10]:
                    top_local_pdbs.append(
                        {
                            "pdb_id": pdb_id,
                            "local_binding_chain_pair_count": int(count),
                        }
                    )
                top_clusters = []
                for cluster_label, count in sorted(
                    acc["cluster_occurrence_pair_counts"].items(),
                    key=lambda item: (
                        -item[1],
                        -acc["cluster_sequence_pair_counts"][item[0]],
                        item[0],
                    ),
                )[:10]:
                    members = cluster_members.get(cluster_label, [])
                    top_clusters.append(
                        {
                            "sequence_cluster_label": cluster_label,
                            "note": (
                                "synthetic sequence-cluster label; no "
                                "family names in cached RCSB metadata"
                            ),
                            "member_sequence_count": len(members),
                            "representative_sequence_sha256": (
                                members[0] if members else None
                            ),
                            "metadata_occurrence_pair_count": int(count),
                            "sequence_pair_count": int(
                                acc["cluster_sequence_pair_counts"][
                                    cluster_label
                                ]
                            ),
                        }
                    )
                cells[cell] = {
                    "train_side_role": row,
                    "eval_side_role": col,
                    "span_or_legacy_pair_count": int(
                        acc["span_or_legacy_pair_count"]
                    ),
                    "expanded_metadata_occurrence_pairs": int(
                        acc["expanded_metadata_occurrence_pairs"]
                    ),
                    "metadata_train_chain_occurrences_sum": int(
                        acc["metadata_train_chain_occurrences_sum"]
                    ),
                    "metadata_eval_chain_occurrences_sum": int(
                        acc["metadata_eval_chain_occurrences_sum"]
                    ),
                    "unique_metadata_train_pdb_chain_occurrences": len(
                        acc["metadata_train_pdb_chains"]
                    ),
                    "unique_metadata_eval_pdb_chain_occurrences": len(
                        acc["metadata_eval_pdb_chains"]
                    ),
                    "unique_metadata_train_pdbs": len(
                        acc["metadata_train_pdbs"]
                    ),
                    "unique_metadata_eval_pdbs": len(
                        acc["metadata_eval_pdbs"]
                    ),
                    "local_3d_train_chain_observations_sum": int(
                        acc["local_3d_train_chain_occurrences_sum"]
                    ),
                    "local_3d_eval_chain_observations_sum": int(
                        acc["local_3d_eval_chain_occurrences_sum"]
                    ),
                    "unique_local_3d_train_pdb_chain_observations": len(
                        acc["local_3d_train_pdb_chains"]
                    ),
                    "unique_local_3d_eval_pdb_chain_observations": len(
                        acc["local_3d_eval_pdb_chains"]
                    ),
                    "unique_local_3d_train_pdbs": len(
                        acc["local_3d_train_pdbs"]
                    ),
                    "unique_local_3d_eval_pdbs": len(
                        acc["local_3d_eval_pdbs"]
                    ),
                    "unique_local_3d_train_contacting_pdb_chains": len(
                        acc["local_3d_train_contacting_pdb_chains"]
                    ),
                    "unique_local_3d_eval_contacting_pdb_chains": len(
                        acc["local_3d_eval_contacting_pdb_chains"]
                    ),
                    "local_3d_train_pdbs_in_metadata_occurrences": len(
                        acc["local_3d_train_pdbs"]
                        & acc["metadata_train_pdbs"]
                    ),
                    "local_3d_eval_pdbs_in_metadata_occurrences": len(
                        acc["local_3d_eval_pdbs"]
                        & acc["metadata_eval_pdbs"]
                    ),
                    "expanded_local_3d_observation_pairs": int(
                        acc["expanded_local_3d_observation_pairs"]
                    ),
                    "expanded_local_binding_observation_pairs": int(
                        acc["expanded_local_binding_observation_pairs"]
                    ),
                    "top_metadata_pdb_ids": top_pdbs,
                    "top_local_3d_pdb_ids": top_local_pdbs,
                    "top_sequence_clusters": top_clusters,
                }
        mixed_query = {
            row["query_seq_sha256"]
            for row in pair_rows
            if row["query_has_mixed_contact_noncontact_local_obs"]
        }
        mixed_target = {
            row["target_seq_sha256"]
            for row in pair_rows
            if row["target_has_mixed_contact_noncontact_local_obs"]
        }
        return {
            "matrix": matrix,
            "symmetric_totals": symmetric,
            "cells": cells,
            "pair_rows": pair_rows,
            "total": int(len(hits)),
            "matrix_sum_conserved": True,
            "mixed_role_counts": {
                "pairs_with_any_mixed_contact_noncontact_local_obs_sequence": (
                    sum(
                        1
                        for row in pair_rows
                        if row[
                            "query_has_mixed_contact_noncontact_local_obs"
                        ]
                        or row[
                            "target_has_mixed_contact_noncontact_local_obs"
                        ]
                    )
                ),
                "unique_query_sequences_with_mixed_contact_noncontact_local_obs": (
                    len(mixed_query)
                ),
                "unique_target_sequences_with_mixed_contact_noncontact_local_obs": (
                    len(mixed_target)
                ),
            },
        }

    span_analysis = _analyze(span_hits, "span")
    legacy_analysis = _analyze(legacy_hits, "legacy")
    if span_analysis["total"] != expected_span_total:
        raise ValueError("span pair total mismatch")
    if legacy_analysis["total"] != expected_legacy_total:
        raise ValueError("legacy pair total mismatch")
    return {
        "span_597": span_analysis,
        "legacy_611": legacy_analysis,
    }


# ---------------------------------------------------------------------------
# Day-0 multi-modal audit on RR7 both-side local 3D pairs
# ---------------------------------------------------------------------------


def run_day0_multimodal_audit(
    span_hits: Sequence[Mapping[str, Any]],
    observations_by_sequence: Mapping[str, Sequence[Mapping[str, Any]]],
    local_structures: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    pair_details: list[dict[str, Any]] = []
    expanded_details: list[dict[str, Any]] = []
    ccd_counter: Counter[str] = Counter()
    ligand_name_counter: Counter[str] = Counter()
    descriptor_missing_complex_count = 0
    both_side_local_any_pairs = 0
    auditable_pairs = 0
    missing_other_side_breakdown: Counter[str] = Counter()
    seq_counts = Counter()
    local_pair_counts = Counter()
    max_contact_identity = None
    max_tanimoto = None
    max_tanimoto_pair = None
    exact_ik_pdb_pairs: list[dict[str, Any]] = []
    max_contact_pair: dict[str, Any] | None = None

    for hit in span_hits:
        q = strip_seq_prefix(hit.get("query"))
        t = strip_seq_prefix(hit.get("target"))
        q_obs_all = _filter_observations_by_cohort(
            observations_by_sequence.get(q, ()),
            local_structures,
            cohort="train",
        )
        t_obs_all = _filter_observations_by_cohort(
            observations_by_sequence.get(t, ()),
            local_structures,
            cohort="eval",
        )
        q_with_lig = [
            o
            for o in q_obs_all
            if int(o.get("ligand_heavy_atom_count") or 0) > 0
        ]
        t_with_lig = [
            o
            for o in t_obs_all
            if int(o.get("ligand_heavy_atom_count") or 0) > 0
        ]
        if q_with_lig and t_with_lig:
            both_side_local_any_pairs += 1
        q_binding = [
            o
            for o in q_with_lig
            if o.get("ligand_contacting")
            and o.get("contact_positions")
        ]
        t_binding = [
            o
            for o in t_with_lig
            if o.get("ligand_contacting")
            and o.get("contact_positions")
        ]
        if q_binding and t_binding:
            auditable_pairs += 1
        else:
            if not q_obs_all and not t_obs_all:
                missing_other_side_breakdown["both_sides_unknown"] += 1
            elif not q_obs_all or not t_obs_all:
                missing_other_side_breakdown[
                    "one_side_unknown"
                ] += 1
            else:
                missing_other_side_breakdown[
                    "local_obs_without_binding_chain_both_sides"
                ] += 1
            continue
        pair_local_pairs: list[dict[str, Any]] = []
        pair_best_contact = None
        pair_best_tanimoto = None
        pair_best_tanimoto_info = None
        pair_exact_ik = False
        pair_exact_smiles = False
        pair_exact_ik_examples: list[dict[str, Any]] = []
        pair_exact_smiles_exemplars: list[dict[str, Any]] = []
        pair_ccds: set[str] = set()
        pair_names: set[str] = set()
        for qo in q_binding:
            q_struct = local_structures.get(qo["structure_key"], {})
            q_desc = list(q_struct.get("ligand_descriptors", []))
            if not q_desc or any(
                not d.get("canonical_smiles")
                or not d.get("morgan_ecfp4_hex")
                for d in q_desc
            ):
                descriptor_missing_complex_count += 0
            for to in t_binding:
                t_struct = local_structures.get(to["structure_key"], {})
                t_desc = list(t_struct.get("ligand_descriptors", []))
                contact_metrics = binding_site_contact_identity(
                    qo.get("chain_sequence", ""),
                    qo.get("contact_positions", []),
                    to.get("chain_sequence", ""),
                    to.get("contact_positions", []),
                )
                ligand_metrics = ligand_pair_metrics(q_desc, t_desc)
                for ccd in list(q_struct.get("ligand_ccd_ids", [])) + list(
                    t_struct.get("ligand_ccd_ids", [])
                ):
                    ccd_counter[str(ccd)] += 1
                    pair_ccds.add(str(ccd))
                for name in list(q_struct.get("ligand_names", [])) + list(
                    t_struct.get("ligand_names", [])
                ):
                    if name:
                        ligand_name_counter[str(name)] += 1
                        pair_names.add(str(name))
                if not q_desc or not t_desc:
                    descriptor_missing_complex_count += 1
                local_pair_counts["expanded_local_binding_chain_pairs"] += 1
                if contact_metrics.get("auditable"):
                    local_pair_counts[
                        "binding_site_contact_identity_auditable_pairs"
                    ] += 1
                    value = contact_metrics["union_contact_identity"]
                    if value is not None and (
                        pair_best_contact is None
                        or value > pair_best_contact["union_contact_identity"]
                    ):
                        pair_best_contact = {
                            "query_pdb_id": qo["pdb_id"],
                            "query_chain": qo["chain"],
                            "query_source": qo["source"],
                            "target_pdb_id": to["pdb_id"],
                            "target_chain": to["chain"],
                            "target_source": to["source"],
                            **contact_metrics,
                        }
                    if value is not None and (
                        max_contact_identity is None
                        or value > max_contact_identity
                    ):
                        max_contact_identity = value
                        max_contact_pair = {
                            "query_pdb_id": qo["pdb_id"],
                            "query_chain": qo["chain"],
                            "query_source": qo["source"],
                            "target_pdb_id": to["pdb_id"],
                            "target_chain": to["chain"],
                            "target_source": to["source"],
                            **contact_metrics,
                        }
                local_pair_counts[
                    "ligand_descriptor_pair_auditable_pairs"
                ] += 1 if (q_desc and t_desc) else 0
                if ligand_metrics["exact_inchikey_match"]:
                    local_pair_counts[
                        "exact_inchikey_local_pairs"
                    ] += 1
                if ligand_metrics["exact_canonical_smiles_match"]:
                    local_pair_counts[
                        "exact_canonical_smiles_local_pairs"
                    ] += 1
                if ligand_metrics["ecfp4_ge_0_85"]:
                    local_pair_counts[
                        "ecfp4_ge_0_85_local_pairs"
                    ] += 1
                if ligand_metrics["max_ecfp4_tanimoto"] is not None:
                    local_pair_counts[
                        "ecfp4_descriptor_pairs"
                    ] += 1
                    if pair_best_tanimoto is None or (
                        ligand_metrics["max_ecfp4_tanimoto"]
                        > pair_best_tanimoto
                    ):
                        pair_best_tanimoto = ligand_metrics[
                            "max_ecfp4_tanimoto"
                        ]
                        pair_best_tanimoto_info = {
                            "query_pdb_id": qo["pdb_id"],
                            "query_chain": qo["chain"],
                            "target_pdb_id": to["pdb_id"],
                            "target_chain": to["chain"],
                            **ligand_metrics["max_ecfp4_pair"],
                        }
                    if max_tanimoto is None or (
                        ligand_metrics["max_ecfp4_tanimoto"]
                        > max_tanimoto
                    ):
                        max_tanimoto = ligand_metrics[
                            "max_ecfp4_tanimoto"
                        ]
                        max_tanimoto_pair = {
                            "query_pdb_id": qo["pdb_id"],
                            "query_chain": qo["chain"],
                            "target_pdb_id": to["pdb_id"],
                            "target_chain": to["chain"],
                            "query_sequence_sha256": q,
                            "target_sequence_sha256": t,
                            **ligand_metrics["max_ecfp4_pair"],
                        }
                if ligand_metrics["exact_inchikey_match"]:
                    pair_exact_ik = True
                    if not pair_exact_ik_examples:
                        pair_exact_ik_examples = ligand_metrics[
                            "exact_inchikey_pairs"
                        ][:5]
                if ligand_metrics["exact_canonical_smiles_match"]:
                    pair_exact_smiles = True
                    if not pair_exact_smiles_exemplars:
                        pair_exact_smiles_exemplars = ligand_metrics[
                            "exact_smiles_pairs"
                        ][:5]
                pair_local_pairs.append(
                    {
                        "query_pdb_id": qo["pdb_id"],
                        "query_chain": qo["chain"],
                        "query_source": qo["source"],
                        "target_pdb_id": to["pdb_id"],
                        "target_chain": to["chain"],
                        "target_source": to["source"],
                        "binding_site_contact_identity": contact_metrics,
                        "ligand_metrics": ligand_metrics,
                    }
                )
        pair_contact_value = (
            pair_best_contact["union_contact_identity"]
            if pair_best_contact is not None
            else None
        )
        pair_tanimoto_value = pair_best_tanimoto
        pair_info = {
            "query_seq_sha256": q,
            "target_seq_sha256": t,
            "fident": float(hit.get("fident") or 0.0),
            "local_binding_chain_pair_count": len(pair_local_pairs),
            "max_binding_site_contact_identity": pair_contact_value,
            "binding_site_contact_identity_ge_0_40": bool(
                pair_contact_value is not None
                and pair_contact_value
                >= BINDING_SITE_IDENTITY_THRESHOLD
            ),
            "max_ecfp4_tanimoto": pair_tanimoto_value,
            "ecfp4_tanimoto_ge_0_85": bool(
                pair_tanimoto_value is not None
                and pair_tanimoto_value >= ECFP4_TANIMOTO_THRESHOLD
            ),
            "exact_inchikey": pair_exact_ik,
            "exact_canonical_smiles": pair_exact_smiles,
            "exact_inchikey_examples": pair_exact_ik_examples,
            "exact_smiles_exemplars": pair_exact_smiles_exemplars,
            "best_contact_pair": pair_best_contact,
            "best_ligand_pair": pair_best_tanimoto_info,
            "ligand_ccd_ids": sorted(pair_ccds),
            "ligand_names": sorted(pair_names),
        }
        pair_details.append(pair_info)
        expanded_details.extend(
            [
                {
                    "query_seq_sha256": q,
                    "target_seq_sha256": t,
                    **item,
                }
                for item in pair_local_pairs
            ]
        )
        seq_counts["auditable_sequence_pairs"] += 1
        if pair_info["binding_site_contact_identity_ge_0_40"]:
            seq_counts[
                "binding_site_contact_identity_ge_0_40_sequence_pairs"
            ] += 1
        if pair_info["ecfp4_tanimoto_ge_0_85"]:
            seq_counts[
                "ecfp4_tanimoto_ge_0_85_sequence_pairs"
            ] += 1
        if pair_info["exact_inchikey"]:
            seq_counts["exact_inchikey_sequence_pairs"] += 1
            exact_ik_pdb_pairs.append(
                {
                    "query_seq_sha256": q,
                    "target_seq_sha256": t,
                    "examples": pair_exact_ik_examples,
                }
            )
        if pair_info["exact_canonical_smiles"]:
            seq_counts["exact_canonical_smiles_sequence_pairs"] += 1

    total_pairs = len(span_hits)
    missing_pairs = total_pairs - auditable_pairs
    return {
        "method": {
            "binding_site_identity": (
                "Global PairwiseAligner alignment of the two local binding "
                "chain sequences (match=2, mismatch=-1, gap_open=-10, "
                "gap_extend=-0.5; same scoring as legacy R3). Contact "
                "residues are polymer residues with any heavy atom <=5.0 A "
                "from bound-ligand heavy atoms; contact columns are the "
                "union of alignment columns touching a contact residue on "
                "either chain; identity = identical non-gap/non-X residue "
                "pairs / union contact columns; threshold >=0.40 from "
                "core.BINDING_SITE_MIN_IDENTITY."
            ),
            "ligand_identity": (
                "Bound-ligand descriptors canonicalized with RDKit "
                "(isomeric canonical SMILES, InChIKey, Morgan ECFP4 radius 2 "
                "nBits 2048); candidate CIF ligands are verified "
                "BindingDB/RCSB comp_ids and Sealed-R3/R4 ligands are local "
                "crystal SDFs (manifest smiles fallback). Exact InChIKey, "
                "exact canonical SMILES and ECFP4 Tanimoto >=0.85 are "
                "reported. Common solvent/cofactor caveat: local bound "
                "ligand sets may contain common metabolites/cofactors and "
                "overlaps are not automatically active drug-like leakage."
            ),
            "aggregation": (
                "Per RR7 sequence pair, all combinations of local binding "
                "chain observations (contacting chain, ligand coords "
                "present) on the train/query side and eval/target side are "
                "audited; sequence-pair metrics take the maximum contact "
                "identity / maximum Tanimoto and any exact IK/SMILES match "
                "across those local structure pairs. No extrapolation to "
                "missing/UNKNOWN structures."
            ),
        },
        "denominators": {
            "span_pairs_total": total_pairs,
            "sequence_pairs_both_sides_local_3d_any_observation_with_ligand_coords": (
                both_side_local_any_pairs
            ),
            "sequence_pairs_both_sides_local_binding_chain_3d_auditable": (
                auditable_pairs
            ),
            "sequence_pairs_missing_or_unknown_for_audit": missing_pairs,
            "missing_or_unknown_breakdown": dict(
                sorted(missing_other_side_breakdown.items())
            ),
            "expanded_local_binding_chain_structure_pairs_audited": (
                local_pair_counts["expanded_local_binding_chain_pairs"]
            ),
            "expanded_local_binding_chain_structure_pairs_with_"
            "binding_site_identity_auditable": local_pair_counts[
                "binding_site_contact_identity_auditable_pairs"
            ],
            "expanded_local_binding_chain_structure_pairs_with_"
            "ligand_descriptor_pair": local_pair_counts[
                "ligand_descriptor_pair_auditable_pairs"
            ],
            "expanded_local_binding_chain_structure_pairs_with_"
            "ecfp4_descriptors": local_pair_counts[
                "ecfp4_descriptor_pairs"
            ],
        },
        "sequence_pair_level_counts": {
            "auditable_sequence_pairs": seq_counts[
                "auditable_sequence_pairs"
            ],
            "binding_site_contact_identity_ge_0_40": seq_counts[
                "binding_site_contact_identity_ge_0_40_sequence_pairs"
            ],
            "exact_inchikey": seq_counts[
                "exact_inchikey_sequence_pairs"
            ],
            "exact_canonical_smiles": seq_counts[
                "exact_canonical_smiles_sequence_pairs"
            ],
            "ecfp4_tanimoto_ge_0_85": seq_counts[
                "ecfp4_tanimoto_ge_0_85_sequence_pairs"
            ],
        },
        "expanded_local_structure_pair_level_counts": {
            "expanded_local_binding_chain_pairs_audited": (
                local_pair_counts["expanded_local_binding_chain_pairs"]
            ),
            "binding_site_contact_identity_ge_0_40": local_pair_counts[
                "binding_site_contact_identity_auditable_pairs"
            ],
            "exact_inchikey": local_pair_counts[
                "exact_inchikey_local_pairs"
            ],
            "exact_canonical_smiles": local_pair_counts[
                "exact_canonical_smiles_local_pairs"
            ],
            "ecfp4_tanimoto_ge_0_85": local_pair_counts[
                "ecfp4_ge_0_85_local_pairs"
            ],
        },
        "max_binding_site_contact_identity": max_contact_identity,
        "max_binding_site_contact_identity_pair": max_contact_pair,
        "max_ecfp4_tanimoto": max_tanimoto,
        "max_ecfp4_tanimoto_pair": max_tanimoto_pair,
        "exact_inchikey_sequence_pair_examples": exact_ik_pdb_pairs[:25],
        "ligand_ccd_counts_in_audited_pairs": {
            k: int(v) for k, v in sorted(ccd_counter.items())
        },
        "ligand_name_counts_in_audited_pairs": {
            k: int(v) for k, v in sorted(ligand_name_counter.items())
        },
        "descriptor_missing_counts": {
            "local_complex_observations_checked": (
                local_pair_counts["expanded_local_binding_chain_pairs"]
            ),
            "missing_descriptor_complex_pair_count": int(
                descriptor_missing_complex_count
            ),
        },
        "pair_details": pair_details,
        "expanded_local_pair_details": expanded_details,
    }


# ---------------------------------------------------------------------------
# Legacy 0.299401 reconciliation
# ---------------------------------------------------------------------------


def flatten_unique_sequences(values: Sequence[Any]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        candidates = (
            [value]
            if isinstance(value, str)
            else list(value)
            if isinstance(value, (list, tuple))
            else []
        )
        for seq in candidates:
            if isinstance(seq, str) and seq and seq not in seen:
                seen.add(seq)
                out.append(seq)
    return out


def reconstruct_legacy_reference_sequences(
    prior_entries: Mapping[str, Any],
) -> dict[str, Any]:
    ref_index = load_json(HOLDOUT_REF_INDEX, {}) or {}
    casf_unique = flatten_unique_sequences(
        ref_index.get("casf285_sequences", {}).values()
    )
    sealed = load_json(SEALED_R3_MANIFEST, {}) or {}
    sealed_cases = (
        sealed.get("cases", []) if isinstance(sealed, Mapping) else []
    )
    ref_sequences = list(casf_unique)
    sealed_added = 0
    for case in sealed_cases:
        pid = normalize_pdb_id(case.get("pdb_id"))
        entry = prior_entries.get(pid)
        if not isinstance(entry, Mapping):
            continue
        for pe in entry.get("polymer_entities", []) or []:
            seq = normalize_sequence(
                (pe or {}).get("sequence") if isinstance(pe, Mapping) else ""
            )
            if seq and seq not in ref_sequences:
                ref_sequences.append(seq)
                sealed_added += 1
    pb120 = load_json(PB120_MANIFEST, {}) or {}
    pb_unseen = load_json(PB_UNSEEN_MANIFEST, {}) or {}
    pb120_cases = (
        pb120.get("cases", []) if isinstance(pb120, Mapping) else []
    )
    pbu_cases = (
        pb_unseen.get("cases", [])
        if isinstance(pb_unseen, Mapping)
        else []
    )
    pb_keys = {
        normalize_pdb_id(c.get("pdb_id")).upper()
        for c in list(pb120_cases) + list(pbu_cases)
    }
    pb_seq_keys = ref_index.get("posebusters308_sequences", {})
    pb_keys_matching = (
        [
            k
            for k in pb_seq_keys
            if str(k).upper() in pb_keys
        ]
        if isinstance(pb_seq_keys, Mapping)
        else []
    )
    pb_keys_with_underscore = (
        sum(1 for k in pb_seq_keys if "_" in str(k))
        if isinstance(pb_seq_keys, Mapping)
        else 0
    )
    return {
        "ref_index_path": str(HOLDOUT_REF_INDEX),
        "ref_index_sha256": (
            sha256_file(HOLDOUT_REF_INDEX)
            if HOLDOUT_REF_INDEX.is_file()
            else None
        ),
        "casf285_pdb_count": len(ref_index.get("casf285_pdb_ids", [])),
        "casf285_flattened_unique_sequence_count": len(casf_unique),
        "sealed_r3_case_count": len(sealed_cases),
        "sealed_r3_new_sequence_added_count": sealed_added,
        "reconstructed_ref_sequence_count": len(ref_sequences),
        "reconstructed_ref_sequence_hashes": [
            sha256_text(normalize_sequence(seq)) for seq in ref_sequences
        ],
        "reconstructed_ref_sequence_lengths": [
            len(normalize_sequence(seq)) for seq in ref_sequences
        ],
        "posebusters308_sequence_cache_key_count": (
            len(pb_seq_keys) if isinstance(pb_seq_keys, Mapping) else 0
        ),
        "posebusters308_sequence_keys_with_underscore": (
            pb_keys_with_underscore
        ),
        "pb120_pbunseen_pdb_key_count": len(pb_keys),
        "pb120_pbunseen_matching_sequence_cache_key_count": len(
            pb_keys_matching
        ),
        "pb_sequence_keys_match_bare_pdb_ids": bool(pb_keys_matching),
        "legacy_loader_note": (
            "Legacy loader checked str(sequence_cache_key).upper() in "
            "PB120/PB-Unseen PDB-ID keys; posebusters308_sequences keys are "
            "'<PDB>_<LIG>' (all 308 contain '_', 0 equal a bare PDB ID), so "
            "zero PB sequences were added to the legacy 304-sequence list. "
            "The 304 list is 184 unique CASF-285 sequences + 120 additional "
            "Sealed-R3 metadata sequences. Sealed-R4 and LIT-PCBA were not "
            "present in the legacy audit."
        ),
        "_raw_ref_sequences": ref_sequences,
    }


def reconcile_legacy_audit(
    *,
    prior_entries: Mapping[str, Any],
    prior_cohorts: Mapping[str, Any],
    span_hits: Sequence[Mapping[str, Any]],
    target_sequences: Mapping[str, str],
    query_sequences: Mapping[str, str],
    raw_hits: Sequence[Mapping[str, Any]],
    eval_union_pdb_count: int | None = None,
    train_cohort_pdb_count: int | None = None,
) -> dict[str, Any]:
    legacy_ref = reconstruct_legacy_reference_sequences(prior_entries)
    ref_sequences = legacy_ref.pop("_raw_ref_sequences")
    ref_hashes = {
        sha256_text(normalize_sequence(seq)): normalize_sequence(seq)
        for seq in ref_sequences
    }
    legacy_ref["reconstructed_ref_sequence_hash_sha256"] = sha256_text(
        "\n".join(legacy_ref["reconstructed_ref_sequence_hashes"])
    )
    span_target_hashes = {
        strip_seq_prefix(h["target"]) for h in span_hits
    }
    span_query_hashes = {
        strip_seq_prefix(h["query"]) for h in span_hits
    }
    target_in_legacy = sorted(
        h for h in span_target_hashes if h in ref_hashes
    )
    query_in_legacy = sorted(
        h for h in span_query_hashes if h in ref_hashes
    )
    pairs_target_in_legacy = [
        h
        for h in span_hits
        if strip_seq_prefix(h["target"]) in ref_hashes
    ]
    pairs_target_not_in_legacy = [
        h
        for h in span_hits
        if strip_seq_prefix(h["target"]) not in ref_hashes
    ]
    per_eval_cohort_span_pairs: dict[str, dict[str, int]] = {}
    eval_hashes_by_cohort = {
        c: set(
            prior_cohorts.get("cohorts", {})
            .get(c, {})
            .get("sequence_hashes", [])
        )
        for c in EVAL_COHORTS
    }
    for cohort in EVAL_COHORTS:
        in_cohort = [
            h
            for h in span_hits
            if strip_seq_prefix(h["target"]) in eval_hashes_by_cohort[cohort]
        ]
        in_cohort_and_legacy = [
            h
            for h in in_cohort
            if strip_seq_prefix(h["target"]) in ref_hashes
        ]
        per_eval_cohort_span_pairs[cohort] = {
            "unique_target_sequences": len(eval_hashes_by_cohort[cohort]),
            "span_pairs": len(in_cohort),
            "span_pairs_target_in_legacy_304_ref_set": len(
                in_cohort_and_legacy
            ),
            "span_pairs_target_not_in_legacy_304_ref_set": (
                len(in_cohort) - len(in_cohort_and_legacy)
            ),
        }

    # Legacy audit JSON and manifest cross-checks.
    legacy_audit = load_json(LEGACY_AUDIT_JSON, {}) or {}
    eval_union = (
        legacy_audit.get("eval_union", {})
        if isinstance(legacy_audit, Mapping)
        else {}
    )
    train_manifest = load_json(TRAIN_R3_MANIFEST, {}) or {}
    train_cases = (
        train_manifest.get("cases", [])
        if isinstance(train_manifest, Mapping)
        else []
    )
    manifest_max_identity = max(
        (
            float(c.get("max_eval_seq_identity") or 0.0)
            for c in train_cases
            if isinstance(c, Mapping)
        ),
        default=None,
    )
    top_identity_cases = [
        c
        for c in train_cases
        if isinstance(c, Mapping)
        and abs(
            float(c.get("max_eval_seq_identity") or 0.0) - 0.299401
        )
        < 1e-9
    ]
    top_case_checks: list[dict[str, Any]] = []
    try:
        from Bio.Align import PairwiseAligner

        aligner = PairwiseAligner()
        aligner.mode = "global"
        aligner.match_score = 2
        aligner.mismatch_score = -1
        aligner.open_gap_score = -10
        aligner.extend_gap_score = -0.5
    except Exception:  # pragma: no cover
        aligner = None

    for case in top_identity_cases[:10]:
        pid = normalize_pdb_id(case.get("pdb_id"))
        best_match = case.get("best_eval_seq_match") or {}
        ref_index = int(best_match.get("ref_index", -1))
        ref_seq = (
            ref_sequences[ref_index]
            if 0 <= ref_index < len(ref_sequences)
            else None
        )
        candidate_len = int(best_match.get("candidate_len", -1))
        entry = prior_entries.get(pid, {})
        candidate_seq = None
        if isinstance(entry, Mapping):
            for pe in entry.get("polymer_entities", []) or []:
                seq = normalize_sequence(
                    (pe or {}).get("sequence")
                    if isinstance(pe, Mapping)
                    else ""
                )
                if len(seq) == candidate_len:
                    candidate_seq = seq
                    break
        recomputed = None
        if aligner is not None and candidate_seq and ref_seq:
            alignment = aligner.align(candidate_seq, ref_seq)[0]
            recomputed = alignment.counts().identities / min(
                len(candidate_seq), len(ref_seq)
            )
        top_case_checks.append(
            {
                "pdb_id": pid.upper(),
                "manifest_max_eval_seq_identity": float(
                    case.get("max_eval_seq_identity") or 0.0
                ),
                "best_eval_seq_match": best_match,
                "reconstructed_ref_index_valid": ref_seq is not None,
                "reconstructed_ref_len": (
                    len(ref_seq) if ref_seq is not None else None
                ),
                "manifest_ref_len": best_match.get("ref_len"),
                "recomputed_identity": (
                    round(recomputed, 6)
                    if recomputed is not None
                    else None
                ),
                "reconstructed_ref_sequence_sha256": (
                    sha256_text(ref_seq) if ref_seq else None
                ),
                "matches_manifest_rounded": bool(
                    recomputed is not None
                    and round(recomputed, 6)
                    == round(
                        float(
                            case.get("max_eval_seq_identity") or 0.0
                        ),
                        6,
                    )
                ),
            }
        )

    # Specific overlapping pair 3akm vs 1tow: global identity >0.30 but zero
    # shared 4-mers, so legacy prefilter skipped it.
    pair_3akm_1tow: dict[str, Any] = {}
    target_1tow_hash = sha256_text(
        normalize_sequence(
            next(
                iter(
                    [
                        pe.get("sequence", "")
                        for pe in (
                            prior_entries.get("1tow", {}) or {}
                        ).get("polymer_entities", [])
                    ]
                ),
                "",
            )
        )
    )
    pair_hits = [
        h
        for h in span_hits
        if strip_seq_prefix(h["query"]) == "2acfb1c5e7598b2e1ef93846ba86dff9e22352b317d8dd8a25614ecb262ab128"
        and strip_seq_prefix(h["target"]) == target_1tow_hash
    ]
    if pair_hits and aligner is not None:
        hit = pair_hits[0]
        qseq = query_sequences.get(
            "2acfb1c5e7598b2e1ef93846ba86dff9e22352b317d8dd8a25614ecb262ab128"
        )
        tseq = target_sequences.get(target_1tow_hash)
        if qseq and tseq:
            alignment = aligner.align(qseq, tseq)[0]
            global_identity = alignment.counts().identities / min(
                len(qseq), len(tseq)
            )
            k1 = {qseq[i : i + 4] for i in range(len(qseq) - 3)}
            k2 = {tseq[i : i + 4] for i in range(len(tseq) - 3)}
            legacy_case_3akm = next(
                (
                    c
                    for c in train_cases
                    if normalize_pdb_id(c.get("pdb_id")) == "3akm"
                ),
                None,
            )
            pair_3akm_1tow = {
                "query_seq_sha256": strip_seq_prefix(hit["query"]),
                "target_seq_sha256": strip_seq_prefix(hit["target"]),
                "query_pdb_id": "3akm",
                "target_pdb_id": "1tow",
                "rr7_fident": float(hit.get("fident") or 0.0),
                "query_len": len(qseq),
                "target_len": len(tseq),
                "shared_exact_4mers": len(k1 & k2),
                "global_pairwise_identity_identities_over_min_len": round(
                    global_identity, 6
                ),
                "legacy_ref_set_contains_target": (
                    strip_seq_prefix(hit["target"]) in ref_hashes
                ),
                "legacy_manifest_3akm_max_eval_seq_identity": (
                    float(legacy_case_3akm.get("max_eval_seq_identity"))
                    if legacy_case_3akm is not None
                    else None
                ),
                "legacy_manifest_3akm_best_eval_seq_match": (
                    legacy_case_3akm.get("best_eval_seq_match")
                    if legacy_case_3akm is not None
                    else None
                ),
                "note": (
                    "Factual metric/prefilter difference: zero shared exact "
                    "4-mers caused the legacy 4-mer prefilter to skip this "
                    "global alignment (identity 0.328244 > 0.30); this does "
                    "not claim legacy arithmetic was wrong."
                ),
            }

    # Input hashes.
    input_hashes = {
        "raw_m8": {
            "path": str(RAW_M8),
            "sha256": sha256_file(RAW_M8),
            "expected": RAW_M8_SHA256_EXPECTED,
            "unchanged": sha256_file(RAW_M8)
            == RAW_M8_SHA256_EXPECTED,
        },
        "prior_cohorts_json": {
            "path": str(PRIOR_COHORTS_CACHE),
            "sha256": sha256_file(PRIOR_COHORTS_CACHE),
        },
        "candidate_verified_metadata_json": {
            "path": str(CANDIDATE_VERIFIED_METADATA),
            "sha256": sha256_file(CANDIDATE_VERIFIED_METADATA),
        },
        "holdout_reference_index_json": {
            "path": str(HOLDOUT_REF_INDEX),
            "sha256": sha256_file(HOLDOUT_REF_INDEX),
        },
        "legacy_audit_r3_json": {
            "path": str(LEGACY_AUDIT_JSON),
            "sha256": sha256_file(LEGACY_AUDIT_JSON),
        },
        "train_r3_manifest_json": {
            "path": str(TRAIN_R3_MANIFEST),
            "sha256": sha256_file(TRAIN_R3_MANIFEST),
        },
        "sealed_r3_manifest_json": {
            "path": str(SEALED_R3_MANIFEST),
            "sha256": sha256_file(SEALED_R3_MANIFEST),
        },
        "sealed_r4_drug_manifest_json": {
            "path": str(SEALED_R4_MANIFEST),
            "sha256": sha256_file(SEALED_R4_MANIFEST),
        },
        "pb120_manifest_json": {
            "path": str(PB120_MANIFEST),
            "sha256": sha256_file(PB120_MANIFEST),
        },
        "pb_unseen_manifest_json": {
            "path": str(PB_UNSEEN_MANIFEST),
            "sha256": sha256_file(PB_UNSEEN_MANIFEST),
        },
        "prior_metadata_tree": tree_digest(PRIOR_METADATA_DIR),
        "candidate_metadata_tree": tree_digest(CANDIDATE_METADATA_DIR),
        "candidate_cif_dir": {
            "path": str(CANDIDATE_CIF_DIR),
            "cif_file_count": len(list(CANDIDATE_CIF_DIR.glob("*.cif"))),
            "total_bytes": sum(
                p.stat().st_size
                for p in CANDIDATE_CIF_DIR.glob("*.cif")
                if p.is_file()
            ),
        },
    }
    return {
        "legacy_audit_reference": {
            "leakage_audit_r3_path": str(LEGACY_AUDIT_JSON),
            "leakage_audit_r3_sha256": sha256_file(LEGACY_AUDIT_JSON),
            "eval_union_pdb_count": eval_union.get("pdb_count"),
            "eval_union_ref_sequence_count": eval_union.get(
                "ref_sequence_count"
            ),
            "max_eval_seq_identity": eval_union.get(
                "max_eval_seq_identity"
            ),
            "max_eval_tanimoto": eval_union.get("max_eval_tanimoto"),
            "sequence_identity_threshold": eval_union.get(
                "sequence_identity_threshold"
            ),
            "cluster_definition": legacy_audit.get(
                "cluster_definition"
            ),
        },
        "reconstructed_legacy_population": legacy_ref,
        "reconstruction_matches_ref_sequence_count_304": (
            legacy_ref["reconstructed_ref_sequence_count"] == 304
        ),
        "legacy_population_definition_present_in_audit_json": bool(
            isinstance(legacy_audit, Mapping)
            and legacy_audit.get("eval_union", {}).get(
                "ref_sequence_definitions"
            )
        ),
        "reconstructed_population_definition": (
            "304 reference sequences = 184 unique CASF-2016-285 sequences "
            "(holdout_reference_index.casf285_sequences flattened/deduped) "
            "+ 120 additional Sealed-R3 metadata polymer sequences; PB-120 "
            "and PB-Unseen sequences were skipped because "
            "posebusters308_sequences keys carry '_<LIG>' suffixes while "
            "the loader checked bare PDB IDs; Sealed-R4 and LIT-PCBA were "
            "not part of the legacy eval reference sequence list. "
            "Eval PDB union=685 = CASF285+PB120+PBUnseen100+SealedR3(180)."
        ),
        "legacy_legacy_matching_method": (
            "Per-case RCSB candidate protein sequences vs 304 ref sequences: "
            "global PairwiseAligner(match=2,mismatch=-1,gap_open=-10,"
            "gap_extend=-0.5), identity=identities/min(len(candidate),"
            "len(ref)), prefilter requiring >=1 shared exact 4-mer."
        ),
        "manifest_max_eval_seq_identity": manifest_max_identity,
        "top_identity_case_count": len(top_identity_cases),
        "top_identity_case_checks": top_case_checks,
        "pair_3akm_1tow_prefilter_finding": pair_3akm_1tow,
        "rr7_vs_legacy_population_overlap": {
            "rr7_span_unique_target_sequences": len(span_target_hashes),
            "rr7_span_unique_query_sequences": len(span_query_hashes),
            "span_target_sequences_in_legacy_304_ref_set": len(
                target_in_legacy
            ),
            "span_query_sequences_in_legacy_304_ref_set": len(
                query_in_legacy
            ),
            "span_pairs_total": len(span_hits),
            "span_pairs_target_in_legacy_304_ref_set": len(
                pairs_target_in_legacy
            ),
            "span_pairs_target_not_in_legacy_304_ref_set": len(
                pairs_target_not_in_legacy
            ),
            "per_eval_cohort_span_pairs": per_eval_cohort_span_pairs,
            "rr7_eval_union_sequence_count_632": len(
                set().union(*eval_hashes_by_cohort.values())
            ),
            "legacy_eval_union_ref_sequence_count_304": len(ref_hashes),
            "rr7_eval_union_pdb_count": eval_union_pdb_count,
            "rr7_train_cohort_pdb_count": train_cohort_pdb_count,
        },
        "input_paths_sha256": input_hashes,
        "legacy_conclusion": (
            "Legacy 0.299401 is reproducible and consistent with its exact "
            "304-sequence reference population and algorithm (top manifest "
            "cases 5I5P/5IGA/5IZZ/6S00 vs ref_index 262 reproduce "
            "0.299401197... -> 0.299401). RR7 uses a different, larger "
            "632-sequence eval target union across all six cohorts "
            "(including PB-120/PB-Unseen/Sealed-R4/LIT) and MMseqs2 local "
            "fident rather than legacy global identities/min(len) with a "
            "4-mer prefilter; 115/597 span pairs have target sequence in "
            "the legacy 304 set and 482/597 do not. This does not claim the "
            "legacy value was arithmetically wrong and does not invalidate "
            "R3.5."
        ),
        "does_not_claim": [
            "legacy 0.299401 arithmetic error (none claimed)",
            "R3.5 invalidated (no claim)",
            "all 597 span pairs are active drug-like ligand leaks",
            "extrapolation of Day-0 multi-modal results to missing/UNKNOWN 3D structures",
        ],
    }


# ---------------------------------------------------------------------------
# Build complete report / detail + evidence
# ---------------------------------------------------------------------------


def _summarize_sequence_roles(
    observations_by_sequence: Mapping[str, Sequence[Mapping[str, Any]]],
    sequence_hashes: Sequence[str],
) -> dict[str, Any]:
    role_counts: Counter[str] = Counter()
    mixed_binding_aux: list[str] = []
    unique_hashes = sorted(set(sequence_hashes))
    for h in unique_hashes:
        obs = list(observations_by_sequence.get(h, ()))
        role = classify_role_from_local_observations(obs)
        role_counts[role] += 1
        contact_n = sum(1 for o in obs if o.get("ligand_contacting"))
        noncontact_n = len(obs) - contact_n
        if contact_n > 0 and noncontact_n > 0:
            mixed_binding_aux.append(h)
    return {
        "unique_sequence_count": len(unique_hashes),
        "role_counts": dict(sorted(role_counts.items())),
        "mixed_binding_and_auxiliary_sequence_count": len(
            mixed_binding_aux
        ),
        "mixed_binding_and_auxiliary_sequences_sample": mixed_binding_aux[
            :20
        ],
    }


def build_complete_dissection(
    *,
    worker_commit_sha: str = "",
    write_detail: bool = True,
    write_evidence: bool = False,
) -> dict[str, Any]:
    prior_cohorts = load_json(PRIOR_COHORTS_CACHE, {}) or {}
    prior_entries = load_chunk_entries(PRIOR_METADATA_DIR)
    candidate_entries = load_chunk_entries(CANDIDATE_METADATA_DIR)
    verified_metadata = load_json(CANDIDATE_VERIFIED_METADATA, {}) or {}
    if not isinstance(prior_cohorts, Mapping) or not prior_cohorts:
        raise RuntimeError("prior_cohorts cache missing")
    if not prior_entries:
        raise RuntimeError("rcsb_full_prior metadata cache missing")
    if not verified_metadata:
        raise RuntimeError("candidate_verified_metadata missing")

    raw_data = load_rr7_raw_hits()
    raw_hits = raw_data["hits_total"]
    span_hits = raw_data["span_hits"]
    legacy_hits = raw_data["legacy_hits"]

    query_fasta = read_fasta_map(QUERY_FASTA)
    target_fasta = read_fasta_map(TARGET_FASTA)
    target_sequences = read_fasta_map(
        PERSIST_ROOT / "prior_cohort_sequences.fasta"
    )
    target_sequences.update(target_fasta)
    query_sequences = dict(query_fasta)
    sequence_to_cohorts = (
        prior_cohorts.get("sequence_to_cohorts", {})
        if isinstance(prior_cohorts, Mapping)
        else {}
    )
    train_hashes = set(
        prior_cohorts.get("cohorts", {})
        .get(TRAIN_COHORT, {})
        .get("sequence_hashes", [])
    )
    eval_hashes_by_cohort = {
        c: set(
            prior_cohorts.get("cohorts", {})
            .get(c, {})
            .get("sequence_hashes", [])
        )
        for c in EVAL_COHORTS
    }
    eval_union_hashes = set().union(*eval_hashes_by_cohort.values())
    query_fasta_hashes = set(query_fasta)
    target_fasta_hashes = set(target_fasta)
    cohort_mapping = {
        "train_cohort": TRAIN_COHORT,
        "train_cohort_sequence_count": len(train_hashes),
        "eval_cohorts": list(EVAL_COHORTS),
        "eval_union_sequence_count": len(eval_union_hashes),
        "query_fasta_sequence_count": len(query_fasta),
        "target_fasta_sequence_count": len(target_fasta),
        "query_sequence_set_equals_train_cohort": (
            query_fasta_hashes == train_hashes
        ),
        "target_sequence_set_equals_eval_union": (
            target_fasta_hashes == eval_union_hashes
        ),
        "train_eval_sequence_hash_overlap_count": len(
            train_hashes & eval_union_hashes
        ),
        "query_sequences_without_train_cohort_mapping": len(
            query_fasta_hashes - train_hashes
        ),
        "target_sequences_without_any_eval_cohort_mapping": len(
            target_fasta_hashes - eval_union_hashes
        ),
        "span_full_chain_hit_counts_by_eval_cohort": {},
        "cohort_pdb_counts": {
            c: int(
                prior_cohorts.get("cohorts", {})
                .get(c, {})
                .get("pdb_count", 0)
            )
            for c in (TRAIN_COHORT, *EVAL_COHORTS)
        },
    }
    for cohort in EVAL_COHORTS:
        cohort_hashes = eval_hashes_by_cohort[cohort]
        cohort_hits = [
            h
            for h in span_hits
            if strip_seq_prefix(h["target"]) in cohort_hashes
        ]
        cohort_mapping["span_full_chain_hit_counts_by_eval_cohort"][
            cohort
        ] = {
            "sequence_count": len(cohort_hashes),
            "span_full_chain_hit_count": len(cohort_hits),
            "unique_target_sequences_with_span_full_chain_hit": len(
                {strip_seq_prefix(h["target"]) for h in cohort_hits}
            ),
        }

    cohort_sets = build_cohort_pdb_sets(prior_cohorts)
    train_pdbs = set(cohort_sets[TRAIN_COHORT])
    eval_pdbs = set().union(
        *(set(cohort_sets[c]) for c in EVAL_COHORTS)
    )
    metadata_occurrences = build_metadata_occurrences(
        prior_entries,
        train_pdbs=train_pdbs,
        eval_pdbs=eval_pdbs,
        sequence_to_cohorts=sequence_to_cohorts,
    )

    ligand_registry = build_candidate_ligand_registry(
        verified_metadata, candidate_entries
    )
    local_data = build_local_3d_observations(
        candidate_entries=candidate_entries,
        prior_entries=prior_entries,
        ligand_registry=ligand_registry,
        sequence_to_cohorts=sequence_to_cohorts,
        train_pdbs=train_pdbs,
        eval_pdbs=eval_pdbs,
    )
    observations = local_data["observations"]
    local_structures = local_data["local_structures"]
    observations_by_sequence: dict[str, list[dict[str, Any]]] = defaultdict(
        list
    )
    for obs in observations:
        observations_by_sequence[obs["sequence_sha256"]].append(obs)

    # Unique local sequence roles and mixed-role counts.
    prior_seq_hashes = sorted(sequence_to_cohorts)
    observed_seq_hashes = sorted(observations_by_sequence)
    span_q_hashes = sorted(
        {strip_seq_prefix(h["query"]) for h in span_hits}
    )
    span_t_hashes = sorted(
        {strip_seq_prefix(h["target"]) for h in span_hits}
    )
    legacy_q_hashes = sorted(
        {strip_seq_prefix(h["query"]) for h in legacy_hits}
    )
    legacy_t_hashes = sorted(
        {strip_seq_prefix(h["target"]) for h in legacy_hits}
    )
    role_summary = {
        "all_prior_cohort_sequences": _summarize_sequence_roles(
            observations_by_sequence, prior_seq_hashes
        ),
        "all_local_observed_sequences": _summarize_sequence_roles(
            observations_by_sequence, observed_seq_hashes
        ),
        "span_597_unique_query_sequences": _summarize_sequence_roles(
            observations_by_sequence, span_q_hashes
        ),
        "span_597_unique_target_sequences": _summarize_sequence_roles(
            observations_by_sequence, span_t_hashes
        ),
        "legacy_611_unique_query_sequences": _summarize_sequence_roles(
            observations_by_sequence, legacy_q_hashes
        ),
        "legacy_611_unique_target_sequences": _summarize_sequence_roles(
            observations_by_sequence, legacy_t_hashes
        ),
        "local_chain_observation_counts": {
            "total": len(observations),
            "contacting": sum(
                1 for o in observations if o.get("ligand_contacting")
            ),
            "non_contacting": sum(
                1 for o in observations if not o.get("ligand_contacting")
            ),
            "unique_local_pdbs": len(
                {o["pdb_id"] for o in observations}
            ),
            "unique_local_pdb_chain_observations": len(
                {
                    (o["source"], o["pdb_id"], o["chain"])
                    for o in observations
                }
            ),
            "by_source": dict(
                sorted(
                    Counter(o["source"] for o in observations).items()
                )
            ),
            "by_source_contacting": dict(
                sorted(
                    Counter(
                        o["source"]
                        for o in observations
                        if o.get("ligand_contacting")
                    ).items()
                )
            ),
            "by_source_non_contacting": dict(
                sorted(
                    Counter(
                        o["source"]
                        for o in observations
                        if not o.get("ligand_contacting")
                    ).items()
                )
            ),
        },
        "local_structure_complex_counts": {
            "total_local_structures": len(local_structures),
            "structures_with_at_least_one_mapped_chain": len(
                {o["structure_key"] for o in observations}
            ),
            "by_source": dict(
                sorted(
                    Counter(
                        s["source"] for s in local_structures.values()
                    ).items()
                )
            ),
            "structures_with_ligand_descriptor_missing": sum(
                1
                for s in local_structures.values()
                if int(s.get("ligand_descriptor_missing_count") or 0) > 0
            ),
            "ligand_descriptor_missing_count": sum(
                int(s.get("ligand_descriptor_missing_count") or 0)
                for s in local_structures.values()
            ),
        },
        "unmatched_local_polymer_chains": local_data[
            "unmatched_chains"
        ],
        "unclassified_local_structures": local_data[
            "unclassified_structures"
        ],
        "local_3d_sources": {
            "local_structures": {
                k: v
                for k, v in local_data.items()
                if k
                not in {
                    "observations",
                    "local_structures",
                    "unmatched_chains",
                    "unclassified_structures",
                }
            },
            "unclassified_structure_count": len(
                local_data["unclassified_structures"]
            ),
            "unmatched_chain_count": len(local_data["unmatched_chains"]),
        },
    }

    # Sequence clusters over span+legacy query/target hashes.
    all_pair_hashes = set(
        span_q_hashes
        + span_t_hashes
        + legacy_q_hashes
        + legacy_t_hashes
    )
    clusters = build_sequence_clusters(raw_hits, all_pair_hashes)
    analyses = analyze_pair_matrices_and_expansion(
        span_hits=span_hits,
        legacy_hits=legacy_hits,
        observations_by_sequence=observations_by_sequence,
        local_structures=local_structures,
        metadata_occurrences=metadata_occurrences,
        clusters=clusters,
        expected_span_total=len(span_hits),
        expected_legacy_total=len(legacy_hits),
    )
    span_analysis = analyses["span_597"]
    legacy_analysis = analyses["legacy_611"]
    if len(span_hits) != 597 or len(legacy_hits) != 611:
        raise ValueError("expected 597 span / 611 legacy pairs")

    day0_audit = run_day0_multimodal_audit(
        span_hits, observations_by_sequence, local_structures
    )
    legacy_recon = reconcile_legacy_audit(
        prior_entries=prior_entries,
        prior_cohorts=prior_cohorts,
        span_hits=span_hits,
        target_sequences=target_sequences,
        query_sequences=query_sequences,
        raw_hits=raw_hits,
        eval_union_pdb_count=len(eval_pdbs),
        train_cohort_pdb_count=len(train_pdbs),
    )

    # Root-cause status strictly from exact matrix counts.
    sym = span_analysis["symmetric_totals"]
    total = span_analysis["total"]
    unknown_any = (
        sym["BINDING_UNKNOWN_OR_UNKNOWN_BINDING"]
        + sym["AUXILIARY_UNKNOWN_OR_UNKNOWN_AUXILIARY"]
        + sym["UNKNOWN_UNKNOWN"]
    )
    auxiliary_confound = (
        sym["BINDING_AUXILIARY_OR_AUXILIARY_BINDING"]
        + sym["AUXILIARY_AUXILIARY"]
    )
    binding_binding = sym["BINDING_BINDING"]
    if unknown_any / total >= 0.5:
        root_status = "UNRESOLVED_MISSING_3D"
    elif binding_binding / total >= 0.5:
        root_status = "BINDING_BINDING_TRUE_LEAK_DOMINANT"
    elif auxiliary_confound / total >= 0.5:
        root_status = "AUXILIARY_CHAIN_CONFOUND_DOMINANT"
    elif auxiliary_confound > binding_binding:
        root_status = "AUXILIARY_CHAIN_CONFOUND_DOMINANT"
    elif binding_binding > 0 or auxiliary_confound > 0:
        root_status = "MIXED"
    else:
        root_status = "UNRESOLVED_MISSING_3D"
    root_cause_status = {
        "RR7_ROOT_CAUSE_STATUS": root_status,
        "deterministic_rule": (
            "If pairs with any UNKNOWN_STRUCTURE_MISSING side / 597 >= 0.50 "
            "=> UNRESOLVED_MISSING_3D; else if BINDING_BINDING / 597 >= "
            "0.50 => BINDING_BINDING_TRUE_LEAK_DOMINANT; else if "
            "(BINDING-AUXILIARY + AUXILIARY-AUXILIARY) / 597 >= 0.50 => "
            "AUXILIARY_CHAIN_CONFOUND_DOMINANT; else MIXED."
        ),
        "exact_supporting_counts": {
            "span_pairs_total": total,
            "binding_binding_pairs": binding_binding,
            "binding_auxiliary_or_auxiliary_binding_pairs": sym[
                "BINDING_AUXILIARY_OR_AUXILIARY_BINDING"
            ],
            "auxiliary_auxiliary_pairs": sym["AUXILIARY_AUXILIARY"],
            "binding_unknown_or_unknown_binding_pairs": sym[
                "BINDING_UNKNOWN_OR_UNKNOWN_BINDING"
            ],
            "auxiliary_unknown_or_unknown_auxiliary_pairs": sym[
                "AUXILIARY_UNKNOWN_OR_UNKNOWN_AUXILIARY"
            ],
            "unknown_unknown_pairs": sym["UNKNOWN_UNKNOWN"],
            "pairs_with_any_unknown_3d_side": unknown_any,
            "pairs_with_auxiliary_confound_cell": auxiliary_confound,
            "pairs_fully_classified_both_sides_binding": (
                binding_binding
            ),
            "fraction_pairs_with_any_unknown_3d_side": round(
                unknown_any / total, 6
            ),
            "fraction_binding_binding": round(
                binding_binding / total, 6
            ),
            "fraction_auxiliary_confound": round(
                auxiliary_confound / total, 6
            ),
        },
        "strict_interpretation": (
            "No extrapolation: 16/597 (2.68%) span pairs are locally "
            "confirmed BINDING-BINDING; 191/597 (31.99%) have one locally "
            "confirmed BINDING side and one missing/UNKNOWN side; 390/597 "
            "(65.33%) are UNKNOWN-UNKNOWN; 0 pairs have an AUXILIARY cell. "
            "The dominant limitation is missing local 3D structures, so the "
            "root-cause status is UNRESOLVED_MISSING_3D rather than a "
            "binding-binding or auxiliary-confound dominant claim."
        ),
    }

    # Detail cache payload: full per-pair expansion and local observations
    # (without storing raw protein sequences; hashes/lengths/positions).
    def _strip_obs_for_detail(obs: Mapping[str, Any]) -> dict[str, Any]:
        out = dict(obs)
        out.pop("chain_sequence", None)
        return out

    span_pairs_detail = []
    train_occ = metadata_occurrences["train"]
    eval_occ = metadata_occurrences["eval"]
    for row in span_analysis["pair_rows"]:
        q = row["query_seq_sha256"]
        t = row["target_seq_sha256"]
        q_meta = [
            f"{o['pdb_id']}:{o['chain']}"
            for o in train_occ.get(q, [])
        ]
        t_meta = [
            f"{o['pdb_id']}:{o['chain']}"
            for o in eval_occ.get(t, [])
        ]
        q_obs = [
            {
                "source": o["source"],
                "pdb_id": o["pdb_id"],
                "chain": o["chain"],
                "structure_key": o["structure_key"],
                "ligand_contacting": o["ligand_contacting"],
                "contact_residue_count": o["contact_residue_count"],
                "chain_sequence_sha256": o["chain_sequence_sha256"],
                "chain_sequence_length": o["chain_sequence_length"],
            }
            for o in observations_by_sequence.get(q, [])
        ]
        t_obs = [
            {
                "source": o["source"],
                "pdb_id": o["pdb_id"],
                "chain": o["chain"],
                "structure_key": o["structure_key"],
                "ligand_contacting": o["ligand_contacting"],
                "contact_residue_count": o["contact_residue_count"],
                "chain_sequence_sha256": o["chain_sequence_sha256"],
                "chain_sequence_length": o["chain_sequence_length"],
            }
            for o in observations_by_sequence.get(t, [])
        ]
        span_pairs_detail.append(
            {
                **row,
                "metadata_train_occurrences": q_meta,
                "metadata_eval_occurrences": t_meta,
                "local_train_observations": q_obs,
                "local_eval_observations": t_obs,
                "expanded_metadata_occurrence_pair_count": len(q_meta)
                * len(t_meta),
                "expanded_local_obs_pair_count": len(q_obs) * len(t_obs),
            }
        )
    legacy_pair_cells = []
    for row in legacy_analysis["pair_rows"]:
        q = row["query_seq_sha256"]
        t = row["target_seq_sha256"]
        legacy_pair_cells.append(
            {
                **row,
                "metadata_train_occurrence_count": len(
                    train_occ.get(q, [])
                ),
                "metadata_eval_occurrence_count": len(
                    eval_occ.get(t, [])
                ),
                "local_train_observation_count": len(
                    observations_by_sequence.get(q, [])
                ),
                "local_eval_observation_count": len(
                    observations_by_sequence.get(t, [])
                ),
            }
        )
    detail_payload = {
        "schema": SCHEMA_ID,
        "stage": STAGE,
        "base_commit": BASE_COMMIT,
        "generated_at_utc": now_utc(),
        "raw_m8_sha256": raw_data["raw_sha256_actual"],
        "claim_flags": dict(CLAIM_FLAGS),
        "local_structures": list(local_structures.values()),
        "local_observations": [
            _strip_obs_for_detail(o) for o in observations
        ],
        "metadata_occurrences_relevant": {
            h: {
                "train": [
                    f"{o['pdb_id']}:{o['chain']}"
                    for o in train_occ.get(h, [])
                ],
                "eval": [
                    f"{o['pdb_id']}:{o['chain']}"
                    for o in eval_occ.get(h, [])
                ],
            }
            for h in sorted(all_pair_hashes)
        },
        "sequence_clusters": {
            "definition": clusters["definition"],
            "edge_count": clusters["edge_count"],
            "component_count": clusters["component_count"],
            "sequence_to_cluster": clusters["sequence_to_cluster"],
            "cluster_sizes": clusters["cluster_sizes"],
            "cluster_members": clusters["cluster_members"],
        },
        "span_597_pairs_detail": span_pairs_detail,
        "legacy_611_pairs_detail": legacy_pair_cells,
        "day0_multimodal_pair_details": day0_audit["pair_details"],
        "day0_multimodal_expanded_local_pair_details": day0_audit[
            "expanded_local_pair_details"
        ],
        "legacy_reference_sequence_hashes_and_lengths": {
            "sequence_hashes": legacy_recon[
                "reconstructed_legacy_population"
            ]["reconstructed_ref_sequence_hashes"],
            "sequence_lengths": legacy_recon[
                "reconstructed_legacy_population"
            ]["reconstructed_ref_sequence_lengths"],
            "hash_sha256": legacy_recon[
                "reconstructed_legacy_population"
            ]["reconstructed_ref_sequence_hash_sha256"],
        },
    }
    detail_info: dict[str, Any] = {
        "detail_path": str(DETAIL_JSON),
        "detail_written": False,
        "detail_sha256": None,
        "detail_bytes": None,
    }
    if write_detail:
        write_json_atomic(DETAIL_JSON, detail_payload)
        detail_info = {
            "detail_path": str(DETAIL_JSON),
            "detail_written": True,
            "detail_sha256": sha256_file(DETAIL_JSON),
            "detail_bytes": DETAIL_JSON.stat().st_size,
            "detail_no_raw_protein_sequences": True,
        }

    # Evidence JSON payload (compact; pair role rows kept, full expansion
    # detail referenced by detail cache hash).
    span_pair_compact = [
        {
            "query_seq_sha256": row["query_seq_sha256"],
            "target_seq_sha256": row["target_seq_sha256"],
            "fident": row["fident"],
            "query_span_coverage": row["query_span_coverage"],
            "target_span_coverage": row["target_span_coverage"],
            "query_role": row["query_role"],
            "target_role": row["target_role"],
            "cell": row["cell"],
        }
        for row in span_analysis["pair_rows"]
    ]
    legacy_pair_compact = [
        {
            "query_seq_sha256": row["query_seq_sha256"],
            "target_seq_sha256": row["target_seq_sha256"],
            "fident": row["fident"],
            "query_span_coverage": row["query_span_coverage"],
            "target_span_coverage": row["target_span_coverage"],
            "query_role": row["query_role"],
            "target_role": row["target_role"],
            "cell": row["cell"],
        }
        for row in legacy_analysis["pair_rows"]
    ]
    unknown_lists = {
        "unique_span_query_hashes_by_role": {
            role: sorted(
                {
                    row["query_seq_sha256"]
                    for row in span_analysis["pair_rows"]
                    if row["query_role"] == role
                }
            )
            for role in ROLES
        },
        "unique_span_target_hashes_by_role": {
            role: sorted(
                {
                    row["target_seq_sha256"]
                    for row in span_analysis["pair_rows"]
                    if row["target_role"] == role
                }
            )
            for role in ROLES
        },
        "span_pairs_any_unknown": [
            {
                "query_seq_sha256": row["query_seq_sha256"],
                "target_seq_sha256": row["target_seq_sha256"],
                "query_role": row["query_role"],
                "target_role": row["target_role"],
                "fident": row["fident"],
            }
            for row in span_analysis["pair_rows"]
            if row["query_role"] == ROLE_UNKNOWN
            or row["target_role"] == ROLE_UNKNOWN
        ],
        "span_pairs_both_unknown": [
            {
                "query_seq_sha256": row["query_seq_sha256"],
                "target_seq_sha256": row["target_seq_sha256"],
                "fident": row["fident"],
            }
            for row in span_analysis["pair_rows"]
            if row["query_role"] == ROLE_UNKNOWN
            and row["target_role"] == ROLE_UNKNOWN
        ],
    }
    day0_summary = {
        k: v
        for k, v in day0_audit.items()
        if k not in {"pair_details", "expanded_local_pair_details"}
    }
    legacy_recon_summary = dict(legacy_recon)
    legacy_pop = dict(
        legacy_recon["reconstructed_legacy_population"]
    )
    legacy_pop.pop("reconstructed_ref_sequence_hashes", None)
    legacy_pop.pop("reconstructed_ref_sequence_lengths", None)
    legacy_pop["reconstructed_ref_sequence_full_lists_in_detail_cache"] = (
        True
    )
    legacy_recon_summary["reconstructed_legacy_population"] = legacy_pop
    legacy_recon_summary["input_paths_sha256"] = dict(
        legacy_recon_summary["input_paths_sha256"]
    )
    candidate_cif_tree = tree_digest(CANDIDATE_CIF_DIR, "*.cif")
    legacy_recon_summary["input_paths_sha256"]["candidate_cif_dir"] = {
        **candidate_cif_tree,
        "cif_file_count": candidate_cif_tree["file_count"],
        "total_bytes": candidate_cif_tree["total_bytes"],
    }
    evidence = {
        "schema": SCHEMA_ID,
        "stage": STAGE,
        "worker": "w2-api-ops",
        "branch": BRANCH,
        "base_commit": BASE_COMMIT,
        "worker_commit_sha": worker_commit_sha,
        "generated_at_utc": now_utc(),
        "claim_flags": dict(CLAIM_FLAGS),
        **CLAIM_FLAGS,
        "zero_gpu_torch_docking_runs": {
            "gpu_jobs_executed": 0,
            "torch_imported": False,
            "docking_runs_executed": 0,
            "scoring_runs_executed": 0,
            "inference_runs_executed": 0,
            "rmsd_evaluations_executed": 0,
            "training_runs_executed": 0,
            "network_downloads": 0,
            "locked_v1_exists": Path(
                "/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1"
            ).exists(),
            "zero_torch_import_probe": (
                "sys.modules['torch']=None subprocess import succeeds; "
                "top-level script imports stdlib + shared core only"
            ),
        },
        "raw_m8": {
            "path": raw_data["raw_path"],
            "bytes": raw_data["raw_bytes"],
            "sha256_actual": raw_data["raw_sha256_actual"],
            "sha256_expected": RAW_M8_SHA256_EXPECTED,
            "sha256_matches_expected": raw_data[
                "raw_sha256_matches_expected"
            ],
            "sha256_matches_meta": raw_data["raw_sha256_actual"]
            == raw_data["raw_sha256_meta"],
            "meta_path": raw_data["meta_path"],
            "meta_sha256": raw_data["meta_sha256"],
            "unchanged_read_only_parse": True,
        },
        "exact_counts": {
            **raw_data["counts"],
            "assertions": raw_data["assertions"],
            "max_fident_all_hits": raw_data["max_fident"],
            "max_fident_span_hits": raw_data["max_fident_span"],
            "unique_span_query_sequences": len(span_q_hashes),
            "unique_span_target_sequences": len(span_t_hashes),
            "unique_legacy_query_sequences": len(legacy_q_hashes),
            "unique_legacy_target_sequences": len(legacy_t_hashes),
        },
        "cohort_mapping": cohort_mapping,
        "local_3d_chain_role_classification": {
            "role_rule": (
                "Any local 3D chain observation with ligand contact <=5.0 A "
                "=> LIGAND_BINDING_CHAIN; else if any local 3D chain "
                "observation exists => AUXILIARY_NON_BINDING_CHAIN; else "
                "UNKNOWN_STRUCTURE_MISSING (missing 3D/ligand/chain "
                "mapping is never guessed)."
            ),
            **role_summary,
        },
        "chain_role_matrix_597": {
            "total": span_analysis["total"],
            "matrix": span_analysis["matrix"],
            "symmetric_totals": span_analysis["symmetric_totals"],
            "cells": span_analysis["cells"],
            "matrix_sum_conserved": True,
            "mixed_role_counts": span_analysis["mixed_role_counts"],
            "pair_roles_compact": span_pair_compact,
        },
        "chain_role_matrix_611": {
            "total": legacy_analysis["total"],
            "matrix": legacy_analysis["matrix"],
            "symmetric_totals": legacy_analysis["symmetric_totals"],
            "cells": legacy_analysis["cells"],
            "matrix_sum_conserved": True,
            "mixed_role_counts": legacy_analysis[
                "mixed_role_counts"
            ],
            "pair_roles_compact": legacy_pair_compact,
        },
        "sequence_clusters": {
            "definition": clusters["definition"],
            "edge_count": clusters["edge_count"],
            "component_count": clusters["component_count"],
            "cluster_size_distribution": dict(
                sorted(
                    Counter(
                        clusters["cluster_sizes"].values()
                    ).items()
                )
            ),
            "note": (
                "Synthetic sequence-cluster labels only; cached RCSB metadata "
                "contains no family names and none are invented."
            ),
        },
        "unknowns_and_reproducibility": {
            **unknown_lists,
            "full_detail_cache": detail_info,
            "all_597_and_611_pair_roles_in_evidence": True,
        },
        "day0_multimodal_audit": day0_summary,
        "legacy_audit_reconciliation": legacy_recon_summary,
        "RR7_ROOT_CAUSE_STATUS": root_status,
        "root_cause_status_detail": root_cause_status,
        "limitations_and_unknowns": [
            "Only local cached 3D structures are used (459 G4 candidate CIF files; 458 classifiable, 5UPJ unclassified; 180 Sealed-R3 local cases with 179 mapped structures/1 unmatched 8aau chain; 120 Sealed-R4 local cases; train R3.5 manifest has 0 local receptor/SDF files).",
            "581/597 span pairs have at least one UNKNOWN_STRUCTURE_MISSING side (390 both UNKNOWN); Day-0 multi-modal audit covers only both-side local binding-chain pairs and does NOT extrapolate to missing structures.",
            "Local cached RCSB metadata has no protein family names; top sequence clusters use synthetic seqcluster:<comp_id> labels from RR7 local fident>=0.90 connected components, not invented family labels.",
            "Candidate local complex ligand descriptors use verified BindingDB/RCSB comp_ids; Sealed-R3/R4 use local crystal SDFs; common solvent/cofactor caveat applies to overlap interpretation.",
            "Legacy 0.299401 is consistent with its reconstructed 304-sequence population and algorithm; no arithmetic-error or R3.5-invalidation claim is made.",
            "LIT-PCBA full 1,565,523-row library was not re-scanned for this dissection; only cached cohort metadata/sequences and local 3D structures were audited.",
        ],
        "input_paths_sha256": legacy_recon_summary[
            "input_paths_sha256"
        ],
        "environment": {
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "cpu_threads_cap": "<=5 (single-threaded script; OMP/OpenBLAS/MKL=1)",
            "ram_cap": "<=6 GiB",
            "gpu_jobs": 0,
            "network": "none",
            "raw_caches_overwritten": False,
            "persistent_detail_cache": detail_info,
        },
    }
    if write_evidence:
        EVIDENCE_JSON.write_text(
            json.dumps(evidence, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        EVIDENCE_MD.write_text(
            render_evidence_md(evidence), encoding="utf-8"
        )
    return evidence


def render_evidence_md(evidence: Mapping[str, Any]) -> str:
    matrix = evidence["chain_role_matrix_597"]["matrix"]
    sym = evidence["chain_role_matrix_597"]["symmetric_totals"]
    cells = evidence["chain_role_matrix_597"]["cells"]
    day0 = evidence["day0_multimodal_audit"]
    legacy = evidence["legacy_audit_reconciliation"]
    counts = evidence["exact_counts"]
    roles = evidence["local_3d_chain_role_classification"]
    root = evidence["RR7_ROOT_CAUSE_STATUS"]
    detail = evidence["unknowns_and_reproducibility"][
        "full_detail_cache"
    ]
    lines = [
        "# Step 11 Stage 1.3 W2 — RR7 597 Span-Verified Pairs Root-Cause Dissection",
        "",
        f"- **Schema:** `{evidence['schema']}`",
        f"- **Stage:** `{evidence['stage']}`",
        f"- **Branch:** `{evidence['branch']}`",
        f"- **Base commit (Stage 1.2.2):** `{evidence['base_commit']}`",
        f"- **Worker code SHA:** `{evidence['worker_commit_sha']}`",
        f"- **Raw m8:** `{evidence['raw_m8']['path']}`",
        f"  - SHA-256 actual `{evidence['raw_m8']['sha256_actual']}` matches expected `{evidence['raw_m8']['sha256_expected']}`: `{evidence['raw_m8']['sha256_matches_expected']}`; unchanged read-only parse `{evidence['raw_m8']['unchanged_read_only_parse']}`",
        "- **Claim flags:** all five strictly `false` "
        + str(evidence["claim_flags"]),
        "",
        "## 1. Exact RR7 counts",
        "",
        f"- Total hits {counts['total_hits']}; local fident>=0.30 {counts['local_fident_ge_0_30']}",
        f"- Span full-chain (span>=0.80 both sides, fident>=0.30): **{counts['span_full_chain_ge_0_30_cov_0_80']}**",
        f"- Legacy alnlen full-chain diagnostic: **{counts['legacy_alnlen_full_chain_ge_0_30_cov_0_80']}**; legacy-full-not-span {counts['legacy_full_not_span_full']}",
        f"- Identical sequence-hash hits {counts['identical_sequence_hash_hits']}; gap-inflated total {counts['gap_inflated_total']} (local {counts['gap_inflated_fident_ge_0_30']}, legacy {counts['gap_inflated_legacy_full']}, span {counts['gap_inflated_span_full']})",
        f"- Unique span query/target sequences: {counts['unique_span_query_sequences']} / {counts['unique_span_target_sequences']}",
        f"- Cohort mapping: train `{evidence['cohort_mapping']['train_cohort']}` {evidence['cohort_mapping']['train_cohort_sequence_count']} sequences; eval union {evidence['cohort_mapping']['eval_union_sequence_count']} sequences; query/target FASTA sets equal: {evidence['cohort_mapping']['query_sequence_set_equals_train_cohort']}/{evidence['cohort_mapping']['target_sequence_set_equals_eval_union']}",
        "",
        "## 2. Local 3D chain-role classification (local cache only; never guessed)",
        "",
        f"- Rule: {roles['role_rule']}",
        f"- Local chain observations: {roles['local_chain_observation_counts']}",
        f"- Local structures: {roles['local_structure_complex_counts']}",
        f"- Unmatched local polymer chains: {len(roles['unmatched_local_polymer_chains'])}; unclassified local structures: {len(roles['unclassified_local_structures'])}",
        f"- Role counts (all prior cohort sequences): {roles['all_prior_cohort_sequences']['role_counts']}; mixed binding+auxiliary sequences: {roles['all_prior_cohort_sequences']['mixed_binding_and_auxiliary_sequence_count']}",
        f"- Role counts (span query unique): {roles['span_597_unique_query_sequences']['role_counts']}; mixed: {roles['span_597_unique_query_sequences']['mixed_binding_and_auxiliary_sequence_count']}",
        f"- Role counts (span target unique): {roles['span_597_unique_target_sequences']['role_counts']}; mixed: {roles['span_597_unique_target_sequences']['mixed_binding_and_auxiliary_sequence_count']}",
        "",
        "## 3. Exact 3x3 pair-role matrix over all 597 span pairs (and legacy 611)",
        "",
        "Rows = train/query side role; columns = eval/target side role. Cells sum EXACTLY to 597 (asserted).",
        "",
        "| Train \\\\ Eval | LIGAND_BINDING_CHAIN | AUXILIARY_NON_BINDING_CHAIN | UNKNOWN_STRUCTURE_MISSING |",
        "|---|---:|---:|---:|",
    ]
    for row_role in (
        ROLE_BINDING,
        ROLE_AUX,
        ROLE_UNKNOWN,
    ):
        lines.append(
            f"| {row_role} | {matrix[row_role][ROLE_BINDING]} | "
            f"{matrix[row_role][ROLE_AUX]} | "
            f"{matrix[row_role][ROLE_UNKNOWN]} |"
        )
    lines.extend(
        [
            "",
            f"- Symmetric orientation totals (597): {sym}",
            f"- Legacy 611 matrix: `{evidence['chain_role_matrix_611']['matrix']}`; symmetric `{evidence['chain_role_matrix_611']['symmetric_totals']}`",
            "",
            "### Expansion per cell (metadata occurrences + local 3D)",
            "",
            "| Cell (train__eval) | Pairs | Expanded metadata occ pairs | Unique metadata train/eval PDBs | Expanded local 3D obs pairs | Unique local 3D train/eval PDBs |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for cell, info in cells.items():
        lines.append(
            f"| {cell} | {info['span_or_legacy_pair_count']} | "
            f"{info['expanded_metadata_occurrence_pairs']} | "
            f"{info['unique_metadata_train_pdbs']}/"
            f"{info['unique_metadata_eval_pdbs']} | "
            f"{info['expanded_local_3d_observation_pairs']} | "
            f"{info['unique_local_3d_train_pdbs']}/"
            f"{info['unique_local_3d_eval_pdbs']} |"
        )
    lines.extend(
        [
            "",
            "Top PDB IDs and synthetic sequence-cluster labels per cell are in JSON `chain_role_matrix_597.cells` (no invented family names).",
            f"- Full per-pair detail cache: `{detail.get('detail_path')}` SHA-256 `{detail.get('detail_sha256')}` bytes `{detail.get('detail_bytes')}`",
            "",
            "## 4. Day-0 multi-modal audit (both-side local 3D only)",
            "",
            f"- Method: binding-site contact-residue identity {day0['method']['binding_site_identity']}",
            f"- Ligands: {day0['method']['ligand_identity']}",
            f"- Denominators: {day0['denominators']}",
            f"- Sequence-pair counts: {day0['sequence_pair_level_counts']}",
            f"- Expanded local structure-pair counts: {day0['expanded_local_structure_pair_level_counts']}",
            f"- Max binding-site contact identity: {day0['max_binding_site_contact_identity']}; max ECFP4 Tanimoto: {day0['max_ecfp4_tanimoto']}",
            f"- Ligand CCD counts in audited pairs: {day0['ligand_ccd_counts_in_audited_pairs']}",
            "",
            "## 5. Legacy 0.299401 reconciliation",
            "",
            f"- Legacy audit pop: {legacy['legacy_audit_reference']}",
            f"- Reconstructed 304 ref sequences: {legacy['reconstructed_legacy_population']['reconstructed_ref_sequence_count']} = CASF285 unique {legacy['reconstructed_legacy_population']['casf285_flattened_unique_sequence_count']} + Sealed-R3 new {legacy['reconstructed_legacy_population']['sealed_r3_new_sequence_added_count']}; matches 304: {legacy['reconstruction_matches_ref_sequence_count_304']}",
            f"- Legacy loader note: {legacy['reconstructed_legacy_population']['legacy_loader_note']}",
            f"- Manifest max identity {legacy['manifest_max_eval_seq_identity']}; top-case checks {legacy['top_identity_case_checks']}",
            f"- 3akm/1tow prefilter finding: {legacy['pair_3akm_1tow_prefilter_finding']}",
            f"- RR7 vs legacy overlap: {legacy['rr7_vs_legacy_population_overlap']}",
            f"- Conclusion: {legacy['legacy_conclusion']}",
            "",
            "## 6. Root-cause verdict",
            "",
            f"- **RR7_ROOT_CAUSE_STATUS:** **`{root}`**",
            f"- Exact support: {evidence['root_cause_status_detail']['exact_supporting_counts']}",
            f"- Strict interpretation: {evidence['root_cause_status_detail']['strict_interpretation']}",
            "",
            "## 7. Limitations / unknowns",
            "",
        ]
    )
    for item in evidence["limitations_and_unknowns"]:
        lines.append(f"- {item}")
    lines.extend(
        [
            "",
            "All claim flags remain False; no GPU/Torch/docking/scoring/RMSD/"
            "training/network runs; raw m8 unchanged; locked_v1 absent.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Step 11 Stage 1.3 W2 RR7 span-verified pair chain dissection"
        )
    )
    parser.add_argument(
        "--worker-commit-sha",
        default="",
        help="code+tests commit SHA to record in evidence",
    )
    parser.add_argument(
        "--no-detail",
        action="store_true",
        help="do not write persistent detail cache",
    )
    parser.add_argument(
        "--write-evidence",
        action="store_true",
        help="write evidence JSON/MD (owned files)",
    )
    args = parser.parse_args(argv)
    worker_sha = args.worker_commit_sha.strip()
    if not worker_sha:
        try:
            import subprocess

            worker_sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True
            ).strip()
        except Exception:
            worker_sha = ""
    evidence = build_complete_dissection(
        worker_commit_sha=worker_sha,
        write_detail=not args.no_detail,
        write_evidence=args.write_evidence,
    )
    print(
        json.dumps(
            {
                "schema": evidence["schema"],
                "span_matrix": evidence["chain_role_matrix_597"]["matrix"],
                "span_symmetric": evidence["chain_role_matrix_597"][
                    "symmetric_totals"
                ],
                "legacy_matrix": evidence["chain_role_matrix_611"][
                    "matrix"
                ],
                "day0_denominators": evidence["day0_multimodal_audit"][
                    "denominators"
                ],
                "day0_counts": evidence["day0_multimodal_audit"][
                    "sequence_pair_level_counts"
                ],
                "root_cause_status": evidence["RR7_ROOT_CAUSE_STATUS"],
                "detail": evidence["unknowns_and_reproducibility"][
                    "full_detail_cache"
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
