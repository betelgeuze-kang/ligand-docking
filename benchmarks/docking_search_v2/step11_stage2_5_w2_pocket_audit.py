#!/usr/bin/env python3
"""Stage 2.5 W2 independent structural domain/pocket audit for 97 boundary cases.

The audit is strictly evidential and non-sealing.  It uses actual coordinates
from the frozen candidate and prior PDB caches, the frozen MMseqs2 binary and
re-runs, and pre-registered rules recorded in
``evidence/step11_stage2_5/w2/pre_registration.json`` (plus amendment 1).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import gemmi
import numpy as np
from Bio import Align, SeqIO
from scipy.spatial import cKDTree
from scipy.stats import beta as scipy_beta


REPO_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2"
STAGE24_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_4"
PROTOCOL_PATH = REPO_ROOT / "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md"
W2_EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_2"
PRE_REG_PATH = EVIDENCE_DIR / "pre_registration.json"
AMENDMENT_PATH = EVIDENCE_DIR / "pre_registration_amendment_1.json"
CACHE_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w2")

EXPECTED_PRE_REG_SHA = "1bb2522cb31b19c8dfcb88a3fd22c00af16019f645a9003442cd77d4418b1824"
EXPECTED_AMENDMENT_SHA = "b42f5be169ae4392926aa78bcdc0847c89869f9c129de7b34b664250eb597c53"
EXPECTED_PROTOCOL_SHA = "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"

SCHEMA_ID = "betelgeuze.step11_stage2_5_w2_pocket_audit_summary/1.0.0"
STAGE = "STEP11_STAGE2_5_W2_INDEPENDENT_DOMAIN_POCKET_CONTROL_AUDIT"

CONTACT_CUTOFF = 5.0
POCKET_RADIUS = 3.0
OVERLAP_SUPPORTED = 0.50
OVERLAP_PARTIAL = 0.20
MIN_RESOLVED_PAIRS = 40
MIN_ALIGNMENT_FRACTION = 0.50
MAX_CA_RMSD = 4.0
MIN_CA_WITHIN5_FRACTION = 0.60
CA_WITHIN_DISTANCE = 5.0

MATCH_SCORE = 2.0
MISMATCH_SCORE = -1.0
GAP_OPEN_SCORE = -2.0
GAP_EXTEND_SCORE = -0.5

MMSEQS_BIN = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs"
)
MMSEQS_SHA = "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
MMSEQS_THREADS = 2

EXCLUDED_ADDITIVE_CCDS = frozenset(
    {
        "HOH",
        "DOD",
        "WAT",
        "GOL",
        "EDO",
        "PGE",
        "PG4",
        "1PE",
        "P6G",
        "PEG",
        "MPD",
        "DMS",
        "DMSO",
        "TRS",
        "EPE",
        "HEP",
        "MES",
        "BIS",
        "ADA",
        "FMT",
        "ACT",
        "SO4",
        "PO4",
        "NA",
        "K",
        "MG",
        "ZN",
        "CA",
        "MN",
        "FE",
        "CU",
        "NI",
        "CD",
        "HG",
        "BR",
        "CL",
        "LI",
        "IOD",
        "NO3",
        "NH4",
        "AZI",
        "SCN",
        "CNS",
        "CO3",
        "BCT",
        "NAG",
        "NDG",
        "BMA",
        "MAN",
        "FUC",
        "FUL",
        "GAL",
        "GLC",
        "GLB",
        "GLA",
        "SIA",
        "XYS",
        "XYL",
        "RAM",
        "RHA",
        "TRE",
        "SUC",
        "FRU",
        "MAL",
        "LAG",
    }
)

CALLS = (
    "UNRESOLVED_DATA",
    "NONCONTACT_CANDIDATE_CHAIN",
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "PARTIAL_DOMAIN_POCKET_OVERLAP",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
    "NO_DOMAIN_HIT",
)

CONTROL_GROUPS = {
    "P_": "positive_homolog",
    "N_0": "nonhomolog_negative",
    "N_07": "domain_matched_pocket_discordant_negative",
}


class AuditError(RuntimeError):
    """Raised when a frozen invariant or fail-closed requirement is violated."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_json(path: Path | str) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _json_default(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"object of type {type(value).__name__} is not JSON serializable")


def write_json(path: Path | str, payload: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(
            payload,
            handle,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
            default=_json_default,
        )
        handle.write("\n")
    os.replace(tmp, path)


def write_tsv(path: Path | str, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({key: tsv_value(row.get(key)) for key in fieldnames})
    os.replace(tmp, path)


def tsv_value(value: Any) -> str:
    if value is None:
        return "NA"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return "NA"
        return f"{value:.6f}"
    if isinstance(value, (list, tuple)):
        return ",".join(str(item) for item in value)
    return str(value)


def read_fasta_sequences(path: Path | str, *, hash_id: bool = False) -> dict[str, str]:
    records: dict[str, str] = {}
    for record in SeqIO.parse(str(path), "fasta"):
        seq = str(record.seq).strip().upper()
        key = sha256_text(seq) if hash_id else str(record.id)
        records[key] = seq
    return records


def read_fasta_hash_records(path: Path | str) -> dict[str, dict[str, str]]:
    records: dict[str, dict[str, str]] = {}
    for record in SeqIO.parse(str(path), "fasta"):
        seq = str(record.seq).strip().upper()
        seq_hash = sha256_text(seq)
        records[seq_hash] = {"id": str(record.id), "sequence": seq}
    return records


@dataclass
class PolymerResidue:
    auth_seqid: str
    seqid_num: int
    resname: str
    aa: str
    ca: np.ndarray | None
    heavy: np.ndarray


@dataclass
class PolymerChain:
    auth: str
    label: str
    residues: list[PolymerResidue]

    @property
    def sequence(self) -> str:
        return "".join(residue.aa for residue in self.residues)


@dataclass
class Ligand:
    ccd: str
    auth: str
    label: str
    seqid: str
    seqid_num: int
    heavy: np.ndarray
    heavy_count: int
    has_carbon: bool

    @property
    def eligible(self) -> bool:
        return (
            self.heavy_count >= 6
            and self.has_carbon
            and self.ccd.upper() not in EXCLUDED_ADDITIVE_CCDS
        )


@dataclass
class StructureData:
    path: str
    sha256: str
    polymer_chains: list[PolymerChain] = field(default_factory=list)
    ligands: list[Ligand] = field(default_factory=list)


@dataclass
class ChainMapping:
    chain_index: int
    mapping: dict[int, int]  # full-sequence 0-based pos -> residue index
    mapped_count: int
    coverage: float
    identity_non_x: float


def _gemmi_heavy_coords(residue: gemmi.Residue) -> np.ndarray:
    coords = []
    for atom in residue:
        if atom.element.atomic_number > 1:
            coords.append([atom.pos.x, atom.pos.y, atom.pos.z])
    if not coords:
        return np.empty((0, 3), dtype=float)
    return np.asarray(coords, dtype=float)


def _gemmi_ca_coord(residue: gemmi.Residue) -> np.ndarray | None:
    for atom in residue:
        if atom.name == "CA" and atom.element.atomic_number == 6:
            return np.asarray([atom.pos.x, atom.pos.y, atom.pos.z], dtype=float)
    return None


def parse_structure(path: Path | str, *, expected_sha: str | None = None) -> StructureData:
    path = Path(path)
    digest = sha256_file(path)
    if expected_sha is not None and digest != expected_sha:
        raise AuditError(f"structure hash mismatch for {path}: {digest} != {expected_sha}")
    structure = gemmi.read_structure(str(path))
    model = structure[0]
    structure_data = StructureData(path=str(path), sha256=digest)
    polymer_groups: dict[tuple[str, str], list[PolymerResidue]] = {}
    for chain in model:
        auth = chain.name
        for residue in chain:
            if residue.entity_type == gemmi.EntityType.Polymer:
                info = gemmi.find_tabulated_residue(residue.name)
                if not info.is_amino_acid() or not residue:
                    continue
                code = info.one_letter_code
                if not code or code == "?":
                    code = "X"
                label = residue.subchain
                key = (auth, label)
                residue_data = PolymerResidue(
                    auth_seqid=f"{residue.seqid.num}{residue.seqid.icode}".strip(),
                    seqid_num=int(residue.seqid.num),
                    resname=residue.name.strip().upper(),
                    aa=code.upper(),
                    ca=_gemmi_ca_coord(residue),
                    heavy=_gemmi_heavy_coords(residue),
                )
                polymer_groups.setdefault(key, []).append(residue_data)
            elif residue.entity_type == gemmi.EntityType.NonPolymer:
                coords = _gemmi_heavy_coords(residue)
                elements = [
                    atom.element.name.upper()
                    for atom in residue
                    if atom.element.atomic_number > 1
                ]
                ccd = residue.name.strip().upper()
                seqid_str = str(residue.seqid)
                structure_data.ligands.append(
                    Ligand(
                        ccd=ccd,
                        auth=auth,
                        label=residue.subchain,
                        seqid=seqid_str,
                        seqid_num=int(residue.seqid.num),
                        heavy=coords,
                        heavy_count=int(len(coords)),
                        has_carbon=("C" in elements),
                    )
                )
    for (auth, label), residues in sorted(polymer_groups.items()):
        structure_data.polymer_chains.append(
            PolymerChain(auth=auth, label=label, residues=residues)
        )
    return structure_data


_ALIGNER: Align.PairwiseAligner | None = None


def get_global_aligner() -> Align.PairwiseAligner:
    global _ALIGNER
    if _ALIGNER is None:
        aligner = Align.PairwiseAligner()
        aligner.mode = "global"
        aligner.match_score = MATCH_SCORE
        aligner.mismatch_score = MISMATCH_SCORE
        aligner.open_gap_score = GAP_OPEN_SCORE
        aligner.extend_gap_score = GAP_EXTEND_SCORE
        try:
            aligner.max_number_of_alignments = 1
        except AttributeError:
            pass
        _ALIGNER = aligner
    return _ALIGNER


def map_chain_to_full(
    chain: PolymerChain, full_sequence: str, *, chain_index: int = 0
) -> ChainMapping | None:
    """Map observed chain residues onto a full sequence with the frozen rule."""
    observed = chain.sequence
    full_sequence = full_sequence.upper()
    if not observed or not full_sequence:
        return None
    aligner = get_global_aligner()
    try:
        alignments = aligner.align(observed, full_sequence)
        alignment = alignments[0]
    except Exception:
        return None
    mapping: dict[int, int] = {}
    aligned_obs = 0
    non_x_total = 0
    non_x_equal = 0
    try:
        blocks_obs = alignment.aligned[0]
        blocks_full = alignment.aligned[1]
    except Exception:
        return None
    for (obs_start, obs_end), (full_start, full_end) in zip(blocks_obs, blocks_full):
        obs_start_i = int(obs_start)
        obs_end_i = int(obs_end)
        full_start_i = int(full_start)
        full_end_i = int(full_end)
        if (obs_end_i - obs_start_i) != (full_end_i - full_start_i):
            continue
        for offset in range(obs_end_i - obs_start_i):
            obs_idx = obs_start_i + offset
            full_idx = full_start_i + offset
            obs_aa = observed[obs_idx]
            full_aa = full_sequence[full_idx]
            aligned_obs += 1
            if obs_aa != "X":
                non_x_total += 1
                if obs_aa != full_aa:
                    return None
                non_x_equal += 1
            mapping[full_idx] = obs_idx
    if aligned_obs / len(full_sequence) < 0.50:
        return None
    if non_x_total and non_x_equal != non_x_total:
        return None
    return ChainMapping(
        chain_index=chain_index,
        mapping=mapping,
        mapped_count=aligned_obs,
        coverage=aligned_obs / len(full_sequence),
        identity_non_x=(non_x_equal / non_x_total) if non_x_total else 1.0,
    )


def residue_contact_distances(
    chain: PolymerChain, ligand: Ligand, cache: dict[tuple[int, int, int], np.ndarray]
) -> np.ndarray:
    key = (id(chain), id(ligand), 5)
    cached = cache.get(key)
    if cached is not None:
        return cached
    n_res = len(chain.residues)
    if n_res == 0 or len(ligand.heavy) == 0:
        distances = np.full(n_res, np.inf, dtype=float)
    else:
        tree = cKDTree(ligand.heavy)
        distances = np.full(n_res, np.inf, dtype=float)
        for idx, residue in enumerate(chain.residues):
            if len(residue.heavy):
                distances[idx] = float(tree.query(residue.heavy)[0].min())
    cache[key] = distances
    return distances


def contact_indices(
    distances: np.ndarray, cutoff: float = CONTACT_CUTOFF
) -> np.ndarray:
    return np.where(distances <= cutoff + 1e-9)[0]


def pocket_coords_for_indices(
    chain: PolymerChain, indices: np.ndarray
) -> np.ndarray:
    if len(indices) == 0:
        return np.empty((0, 3), dtype=float)
    chunks = [chain.residues[int(i)].heavy for i in indices if len(chain.residues[int(i)].heavy)]
    if not chunks:
        return np.empty((0, 3), dtype=float)
    return np.vstack(chunks)


def kabsch(P: np.ndarray, Q: np.ndarray) -> dict[str, Any]:
    """Superpose P onto Q, no reflection; return rotation and translation."""
    if len(P) == 0 or len(P) != len(Q):
        raise ValueError("Kabsch requires equal non-zero point sets")
    P = np.asarray(P, dtype=float)
    Q = np.asarray(Q, dtype=float)
    p_center = P.mean(axis=0)
    q_center = Q.mean(axis=0)
    P0 = P - p_center
    Q0 = Q - q_center
    if len(P) == 1:
        rotation = np.eye(3, dtype=float)
    else:
        covariance = P0.T @ Q0
        U, _, Vt = np.linalg.svd(covariance)
        sign = 1.0 if np.linalg.det(U @ Vt) >= 0 else -1.0
        D = np.diag([1.0, 1.0, sign])
        rotation = U @ D @ Vt
    translation = q_center - p_center @ rotation
    aligned = P @ rotation + translation
    residuals = np.linalg.norm(aligned - Q, axis=1)
    rmsd = float(np.sqrt(np.mean(residuals**2)))
    return {
        "rotation": rotation,
        "translation": translation,
        "p_center": p_center,
        "q_center": q_center,
        "aligned": aligned,
        "rmsd": rmsd,
        "distances": residuals,
    }


def apply_transform(points: np.ndarray, transform: dict[str, Any]) -> np.ndarray:
    if len(points) == 0:
        return np.empty((0, 3), dtype=float)
    rotation = transform["rotation"]
    translation = transform["translation"]
    return np.asarray(points, dtype=float) @ rotation + translation


def pocket_overlap_at_radii(
    query_coords: np.ndarray,
    reference_coords: np.ndarray,
    transform: dict[str, Any] | None,
    radii: tuple[float, ...] = (2.5, 3.0, 3.5),
) -> dict[float, dict[str, float] | None]:
    results: dict[float, dict[str, float] | None] = {}
    if (
        transform is None
        or len(query_coords) == 0
        or len(reference_coords) == 0
    ):
        return {radius: None for radius in radii}
    transformed = apply_transform(query_coords, transform)
    q_tree = cKDTree(transformed)
    r_tree = cKDTree(reference_coords)
    q_to_r_dists = r_tree.query(transformed)[0]
    r_to_q_dists = q_tree.query(reference_coords)[0]
    for radius in radii:
        q_to_r = float(np.mean(q_to_r_dists <= radius + 1e-9))
        r_to_q = float(np.mean(r_to_q_dists <= radius + 1e-9))
        results[radius] = {
            "query_to_reference_atom_fraction": q_to_r,
            "reference_to_query_atom_fraction": r_to_q,
            "primary_pocket_overlap": min(q_to_r, r_to_q),
            "query_pocket_atom_count": int(len(query_coords)),
            "reference_pocket_atom_count": int(len(reference_coords)),
            "radius_angstrom": float(radius),
        }
    return results


def parse_alignment_strings(
    qaln: str,
    taln: str,
    qstart: int,
    qend: int,
    tstart: int,
    tend: int,
) -> list[tuple[int, int]]:
    """Return aligned full-position pairs (0-based) from MMseqs qaln/taln."""
    qpos = int(qstart) - 1
    tpos = int(tstart) - 1
    pairs: list[tuple[int, int]] = []
    if len(qaln) != len(taln):
        raise ValueError("qaln and taln lengths differ")
    for q_char, t_char in zip(qaln, taln):
        has_q = q_char != "-"
        has_t = t_char != "-"
        if has_q and has_t:
            pairs.append((qpos, tpos))
        if has_q:
            qpos += 1
        if has_t:
            tpos += 1
    if qpos != int(qend) or tpos != int(tend):
        raise ValueError(
            f"alignment endpoint mismatch: got {qpos},{tpos} expected {qend},{tend}"
        )
    return pairs


def field_round_agreement(rerun_fident: float, frozen_fident: float) -> bool:
    return abs(round(float(rerun_fident), 3) - float(frozen_fident)) <= 0.0006 + 1e-12


def evaluate_domain_metrics(
    aligned_residue_pairs: list[tuple[int, int]],
    query_chain: PolymerChain,
    reference_chain: PolymerChain,
    original_alnlen: int,
    *,
    max_ca_rmsd: float = MAX_CA_RMSD,
    min_ca_fraction: float = MIN_ALIGNMENT_FRACTION,
    min_resolved_pairs: int = MIN_RESOLVED_PAIRS,
    min_within5_fraction: float = MIN_CA_WITHIN5_FRACTION,
) -> dict[str, Any]:
    query_ca: list[np.ndarray] = []
    reference_ca: list[np.ndarray] = []
    for query_idx, reference_idx in aligned_residue_pairs:
        q_ca = query_chain.residues[query_idx].ca
        r_ca = reference_chain.residues[reference_idx].ca
        if q_ca is not None and r_ca is not None:
            query_ca.append(q_ca)
            reference_ca.append(r_ca)
    n_resolved_ca = len(query_ca)
    alignment_fraction = n_resolved_ca / max(int(original_alnlen), 1)
    metrics: dict[str, Any] = {
        "n_aligned_residue_pairs": int(len(aligned_residue_pairs)),
        "n_resolved_ca_pairs": int(n_resolved_ca),
        "alignment_fraction_resolved": float(alignment_fraction),
        "ca_rmsd_angstrom": None,
        "fraction_of_resolved_ca_pairs_within_5A": None,
        "domain_structurally_supported": False,
        "transform": None,
    }
    if n_resolved_ca == 0:
        return metrics
    transform = kabsch(np.asarray(query_ca), np.asarray(reference_ca))
    within_fraction = float(np.mean(transform["distances"] <= CA_WITHIN_DISTANCE + 1e-9))
    supported = bool(
        n_resolved_ca >= min_resolved_pairs
        and alignment_fraction >= min_ca_fraction
        and transform["rmsd"] <= max_ca_rmsd
        and within_fraction >= min_within5_fraction
    )
    metrics.update(
        {
            "ca_rmsd_angstrom": float(transform["rmsd"]),
            "fraction_of_resolved_ca_pairs_within_5A": within_fraction,
            "domain_structurally_supported": supported,
            "transform": transform,
        }
    )
    return metrics


def evaluate_contact_metrics(
    aligned_residue_pairs: list[tuple[int, int]],
    query_contacts: set[int],
    reference_contacts: set[int],
) -> dict[str, Any]:
    n_query = len(query_contacts)
    n_reference = len(reference_contacts)
    both = sum(
        1
        for q_idx, r_idx in aligned_residue_pairs
        if q_idx in query_contacts and r_idx in reference_contacts
    )
    recall_query = both / n_query if n_query else 0.0
    recall_reference = both / n_reference if n_reference else 0.0
    union = n_query + n_reference - both
    jaccard = both / union if union > 0 else 0.0
    return {
        "n_query_contacts": int(n_query),
        "n_reference_contacts": int(n_reference),
        "n_aligned_pair_both_contact": int(both),
        "contact_pair_recall_query": float(recall_query),
        "contact_pair_recall_reference": float(recall_reference),
        "contact_jaccard_aligned": float(jaccard),
    }


def classify_hit(
    domain_supported: bool,
    primary_pocket_overlap: float | None,
    *,
    query_contacts: int,
    supported_threshold: float = OVERLAP_SUPPORTED,
    partial_threshold: float = OVERLAP_PARTIAL,
) -> str:
    if query_contacts == 0:
        return "NONCONTACT_CANDIDATE_CHAIN"
    if primary_pocket_overlap is None:
        return "UNRESOLVED_DATA"
    if domain_supported:
        if primary_pocket_overlap >= supported_threshold:
            return "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        if primary_pocket_overlap >= partial_threshold:
            return "PARTIAL_DOMAIN_POCKET_OVERLAP"
        return "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    if primary_pocket_overlap >= supported_threshold:
        return "INDETERMINATE_WEAK_DOMAIN_POCKET"
    return "WEAK_DOMAIN_NO_POCKET_SUPPORT"


def clopper_pearson_interval(
    successes: int, trials: int, alpha: float = 0.05
) -> dict[str, Any]:
    if trials <= 0:
        return {
            "successes": int(successes),
            "trials": int(trials),
            "proportion": None,
            "lower_95": None,
            "upper_95": None,
            "note": "undefined_zero_trials",
        }
    k = int(successes)
    n = int(trials)
    if k < 0 or k > n:
        raise ValueError("invalid binomial counts")
    if k == 0:
        lower = 0.0
    else:
        lower = float(scipy_beta.ppf(alpha / 2.0, k, n - k + 1))
    if k == n:
        upper = 1.0
    else:
        upper = float(scipy_beta.ppf(1.0 - alpha / 2.0, k + 1, n - k))
    return {
        "successes": k,
        "trials": n,
        "proportion": k / n,
        "lower_95": lower,
        "upper_95": upper,
        "zero_event_rule": bool(k == 0),
    }


def safe_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        val = float(value)
    else:
        text = str(value).strip()
        if not text or text.upper() in {"NA", "NAN", "NONE"}:
            return None
        try:
            val = float(text)
        except ValueError:
            return None
    if math.isnan(val) or math.isinf(val):
        return None
    return val


def verify_pre_registration() -> dict[str, Any]:
    for path, expected in (
        (PRE_REG_PATH, EXPECTED_PRE_REG_SHA),
        (AMENDMENT_PATH, EXPECTED_AMENDMENT_SHA),
        (PROTOCOL_PATH, EXPECTED_PROTOCOL_SHA),
    ):
        if not path.exists():
            raise AuditError(f"required pre-registration/protocol file missing: {path}")
        actual = sha256_file(path)
        if actual != expected:
            raise AuditError(f"hash mismatch for {path}: {actual} != {expected}")
    pre_reg = read_json(PRE_REG_PATH)
    for key, record in pre_reg["input_provenance"].items():
        path = Path(record["path"])
        if not path.exists():
            raise AuditError(f"input provenance file missing: {key} {path}")
        actual = sha256_file(path)
        if actual != record["sha256"]:
            raise AuditError(f"input provenance hash mismatch for {key}: {actual}")
    if MMSEQS_BIN.exists():
        actual_mmseqs = sha256_file(MMSEQS_BIN)
        if actual_mmseqs != MMSEQS_SHA:
            raise AuditError(f"pinned MMseqs2 hash mismatch: {actual_mmseqs}")
    return pre_reg


def non_sealing_guard() -> dict[str, Any]:
    locked_path = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")
    guard = {
        "vault_sealed": False,
        "STAGE2_TRAINING_AUTHORIZED": False,
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "claim_flags": {
            "calibrated": False,
            "claim_safe": False,
            "product_qualified": False,
            "scientific_validity_green": False,
            "scientifically_validated": False,
        },
        "locked_v1_path": str(locked_path),
        "locked_v1_exists": bool(locked_path.exists()),
        "non_sealing_audit_only": True,
    }
    if guard["locked_v1_exists"]:
        raise AuditError("locked_v1 unexpectedly exists; refusing non-sealing audit")
    if any(guard["claim_flags"].values()):
        raise AuditError("claim_flags must remain all false")
    return guard


def w2_owned_hashes(w2_record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    owned: dict[str, dict[str, Any]] = {}
    for chain in w2_record["contacts"].get("all_polymer_chains", []):
        seq_hash = str(chain["seq_sha256"])
        record = owned.setdefault(
            seq_hash,
            {
                "sequence": str(chain["polymer_sequence"]).strip().upper(),
                "auth_asym_ids": set(),
                "label_asym_ids": set(),
            },
        )
        record["auth_asym_ids"].add(str(chain.get("auth_asym_id", "")))
        for label in chain.get("label_asym_ids", []):
            record["label_asym_ids"].add(str(label))
        if chain.get("label_asym_id") is not None:
            record["label_asym_ids"].add(str(chain["label_asym_id"]))
    return owned


def find_fixed_candidate_ligand(
    structure: StructureData, w2_record: dict[str, Any]
) -> dict[str, Any]:
    contacts = w2_record["contacts"]
    ccd = str(contacts["ligand_ccd"]).strip().upper()
    label = str(contacts["ligand_label_asym_id"]).strip()
    seqid = str(contacts["ligand_seqid"]).strip()
    auth_hint = str(contacts.get("ligand_chain", "")).strip()
    matches = [
        ligand
        for ligand in structure.ligands
        if ligand.ccd == ccd
        and ligand.label == label
        and ligand.seqid == seqid
    ]
    if len(matches) > 1 and auth_hint:
        filtered = [ligand for ligand in matches if ligand.auth == auth_hint]
        if len(filtered) == 1:
            matches = filtered
    if len(matches) != 1:
        return {
            "ok": False,
            "reason": "candidate_ligand_not_unique_or_missing",
            "expected": {
                "ccd": ccd,
                "label_asym_id": label,
                "seqid": seqid,
                "auth_hint": auth_hint,
            },
            "n_matches": len(matches),
        }
    ligand = matches[0]
    return {
        "ok": True,
        "ligand": ligand,
        "ligand_auth_chain": ligand.auth,
        "ligand_label_asym_id": ligand.label,
        "ligand_seqid": ligand.seqid,
        "w2_ligand_auth_chain_hint": auth_hint,
        "heavy_atom_count": ligand.heavy_count,
    }


def select_candidate_chain_for_row(
    structure: StructureData,
    w2_record: dict[str, Any],
    query_hash: str,
    query_sequence: str,
    contact_cache: dict[tuple[int, int, int], np.ndarray],
) -> dict[str, Any]:
    fixed = find_fixed_candidate_ligand(structure, w2_record)
    if not fixed["ok"]:
        return {
            "ok": False,
            "reason": fixed["reason"],
            "ligand_info": fixed,
        }
    ligand: Ligand = fixed["ligand"]
    owned = w2_owned_hashes(w2_record)
    if query_hash not in owned:
        return {
            "ok": False,
            "reason": "query_hash_not_owned_by_candidate_pdb_in_w2",
            "ligand_info": fixed,
        }
    if sha256_text(query_sequence) != query_hash:
        return {
            "ok": False,
            "reason": "query_sequence_hash_mismatch",
            "ligand_info": fixed,
        }
    candidates: list[dict[str, Any]] = []
    for chain_index, chain in enumerate(structure.polymer_chains):
        mapping = map_chain_to_full(chain, query_sequence, chain_index=chain_index)
        if mapping is None:
            continue
        owned_auths = owned[query_hash]["auth_asym_ids"]
        if chain.auth not in owned_auths:
            continue
        distances = residue_contact_distances(chain, ligand, contact_cache)
        contacts = contact_indices(distances, CONTACT_CUTOFF)
        candidates.append(
            {
                "chain": chain,
                "mapping": mapping,
                "distances": distances,
                "contact_indices": contacts,
                "contact_count": int(len(contacts)),
                "pocket_coords": pocket_coords_for_indices(chain, contacts),
                "w2_ownership_verified": True,
            }
        )
    if not candidates:
        return {
            "ok": False,
            "reason": "no_candidate_chain_matches_row_query_sequence_with_w2_ownership",
            "ligand_info": fixed,
        }
    candidates.sort(
        key=lambda item: (
            -item["contact_count"],
            item["chain"].auth,
            item["chain"].label,
        )
    )
    selected = candidates[0]
    selected.update(
        {
            "ok": True,
            "ligand": ligand,
            "ligand_info": fixed,
            "query_hash": query_hash,
            "n_matching_chains": len(candidates),
            "matching_chain_auth_asym_ids": [c["chain"].auth for c in candidates],
        }
    )
    return selected


def rank_chain_ligands(
    chain: PolymerChain,
    ligands: list[Ligand],
    contact_cache: dict[tuple[int, int, int], np.ndarray],
) -> list[dict[str, Any]]:
    ranked: list[dict[str, Any]] = []
    for ligand in ligands:
        distances = residue_contact_distances(chain, ligand, contact_cache)
        contacts = contact_indices(distances, CONTACT_CUTOFF)
        if len(contacts) == 0:
            continue
        ranked.append(
            {
                "ligand": ligand,
                "distances": distances,
                "contact_indices": contacts,
                "contact_count": int(len(contacts)),
                "pocket_coords": pocket_coords_for_indices(chain, contacts),
            }
        )
    ranked.sort(
        key=lambda item: (
            -item["contact_count"],
            -item["ligand"].heavy_count,
            item["ligand"].ccd,
            item["ligand"].seqid,
            item["ligand"].auth,
            item["ligand"].label,
        )
    )
    return ranked


def select_prior_side(
    reference_hash: str,
    prior_pdb_id: str,
    structure: StructureData,
    reference_sequence: str,
    contact_cache: dict[tuple[int, int, int], np.ndarray],
) -> dict[str, Any]:
    if sha256_text(reference_sequence) != reference_hash:
        return {
            "ok": False,
            "reason": "reference_sequence_hash_mismatch",
            "prior_pdb_id": prior_pdb_id,
        }
    matching: list[dict[str, Any]] = []
    for chain_index, chain in enumerate(structure.polymer_chains):
        mapping = map_chain_to_full(
            chain, reference_sequence, chain_index=chain_index
        )
        if mapping is not None:
            matching.append({"chain": chain, "mapping": mapping})
    if not matching:
        return {
            "ok": False,
            "reason": "no_prior_chain_matches_reference_full_sequence",
            "prior_pdb_id": prior_pdb_id,
        }
    eligible_ligands = [ligand for ligand in structure.ligands if ligand.eligible]
    if not eligible_ligands:
        return {
            "ok": False,
            "reason": "no_eligible_prior_ligand_in_structure",
            "prior_pdb_id": prior_pdb_id,
        }
    pairs: list[dict[str, Any]] = []
    for entry in matching:
        chain = entry["chain"]
        for ligand in eligible_ligands:
            distances = residue_contact_distances(chain, ligand, contact_cache)
            contacts = contact_indices(distances, CONTACT_CUTOFF)
            if len(contacts) == 0:
                continue
            pairs.append(
                {
                    "chain": chain,
                    "mapping": entry["mapping"],
                    "ligand": ligand,
                    "distances": distances,
                    "contact_indices": contacts,
                    "contact_count": int(len(contacts)),
                    "pocket_coords": pocket_coords_for_indices(chain, contacts),
                }
            )
    if not pairs:
        return {
            "ok": False,
            "reason": "no_matching_prior_chain_eligible_ligand_with_contact",
            "prior_pdb_id": prior_pdb_id,
        }
    pairs.sort(
        key=lambda item: (
            -item["contact_count"],
            -item["ligand"].heavy_count,
            item["chain"].auth,
            item["ligand"].ccd,
            item["ligand"].seqid,
        )
    )
    selected = pairs[0]
    ranked = rank_chain_ligands(
        selected["chain"], eligible_ligands, contact_cache
    )
    selected.update(
        {
            "ok": True,
            "prior_pdb_id": prior_pdb_id,
            "reference_hash": reference_hash,
            "matching_chain_auth_asym_ids": [
                item["chain"].auth for item in matching
            ],
            "ranked_ligands": ranked,
            "n_eligible_ligands": len(eligible_ligands),
        }
    )
    return selected


def select_control_side(
    structure: StructureData,
    contact_cache: dict[tuple[int, int, int], np.ndarray],
) -> dict[str, Any]:
    eligible_ligands = [ligand for ligand in structure.ligands if ligand.eligible]
    if not eligible_ligands:
        return {"ok": False, "reason": "no_eligible_control_ligand"}
    pairs: list[dict[str, Any]] = []
    for chain_index, chain in enumerate(structure.polymer_chains):
        mapping = map_chain_to_full(
            chain, chain.sequence, chain_index=chain_index
        )
        if mapping is None:
            return {
                "ok": False,
                "reason": "control_observed_chain_identity_mapping_failed",
            }
        for ligand in eligible_ligands:
            distances = residue_contact_distances(chain, ligand, contact_cache)
            contacts = contact_indices(distances, CONTACT_CUTOFF)
            if len(contacts) == 0:
                continue
            pairs.append(
                {
                    "chain": chain,
                    "mapping": mapping,
                    "ligand": ligand,
                    "distances": distances,
                    "contact_indices": contacts,
                    "contact_count": int(len(contacts)),
                    "pocket_coords": pocket_coords_for_indices(chain, contacts),
                }
            )
    if not pairs:
        return {
            "ok": False,
            "reason": "no_eligible_control_ligand_with_contact",
        }
    pairs.sort(
        key=lambda item: (
            -item["contact_count"],
            -item["ligand"].heavy_count,
            item["chain"].auth,
            item["ligand"].ccd,
            item["ligand"].seqid,
        )
    )
    selected = pairs[0]
    ranked = rank_chain_ligands(
        selected["chain"], eligible_ligands, contact_cache
    )
    selected.update(
        {
            "ok": True,
            "ranked_ligands": ranked,
            "full_sequence": selected["chain"].sequence,
        }
    )
    return selected


MMSEQS_EXTENDED_FIELDS = (
    "query",
    "target",
    "fident",
    "alnlen",
    "qstart",
    "qend",
    "tstart",
    "tend",
    "evalue",
    "bits",
    "qseq",
    "tseq",
    "qaln",
    "taln",
)

MMSEQS_ORIGINAL_FIELDS = (
    "query",
    "target",
    "fident",
    "alnlen",
    "qstart",
    "qend",
    "tstart",
    "tend",
    "evalue",
    "bits",
)

MMSEQS_COMMON_PARAMS = [
    "--min-seq-id",
    "0.25",
    "-c",
    "0.0",
    "--cov-mode",
    "0",
    "-s",
    "7.5",
    "--max-seqs",
    "20000",
    "-e",
    "10.0",
    "--threads",
    str(MMSEQS_THREADS),
]


def parse_mmseqs_tsv(path: Path | str, fields: tuple[str, ...]) -> list[dict[str, Any]]:
    path = Path(path)
    rows: list[dict[str, Any]] = []
    if not path.exists() or path.stat().st_size == 0:
        return rows
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.rstrip("\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) != len(fields):
                raise AuditError(
                    f"unexpected MMseqs output column count in {path}: "
                    f"{len(parts)} != {len(fields)}"
                )
            rows.append(dict(zip(fields, parts)))
    return rows


def run_mmseqs_easy_search(
    query_fasta: Path,
    target_fasta: Path,
    out_tsv: Path,
    tmp_dir: Path,
    fields: tuple[str, ...],
    *,
    log_path: Path | None = None,
) -> dict[str, Any]:
    out_tsv.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    if out_tsv.exists():
        out_tsv.unlink()
    command = [
        str(MMSEQS_BIN),
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(out_tsv),
        str(tmp_dir),
        *MMSEQS_COMMON_PARAMS,
        "--format-output",
        ",".join(fields),
    ]
    proc = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as handle:
            handle.write("COMMAND: " + " ".join(command) + "\n")
            handle.write("RETURN_CODE: " + str(proc.returncode) + "\n")
            handle.write("STDOUT:\n" + proc.stdout + "\n")
            handle.write("STDERR:\n" + proc.stderr + "\n")
    if proc.returncode != 0:
        raise AuditError(
            f"MMseqs2 easy-search failed (return code {proc.returncode}): "
            f"{proc.stderr[-1000:]}"
        )
    rows = parse_mmseqs_tsv(out_tsv, fields)
    return {
        "command": command,
        "return_code": proc.returncode,
        "rows": rows,
        "output_sha256": sha256_file(out_tsv) if out_tsv.exists() else None,
    }


def write_fasta_map(path: Path, sequences: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        for header, sequence in sequences.items():
            handle.write(f">{header}\n{sequence}\n")


def mmseqs_row_sort_key(row: dict[str, Any]) -> tuple[float, float, float, int]:
    return (
        float(row["bits"]),
        -float(row["evalue"]),
        float(row["fident"]),
        int(float(row["alnlen"])),
    )


def validate_rerun_against_frozen(
    frozen: dict[str, Any], rerun: dict[str, Any] | None
) -> tuple[bool, str | None]:
    if rerun is None:
        return False, "missing_frozen_pair_in_mmseqs_rerun"
    try:
        fident_ok = field_round_agreement(
            float(rerun["fident"]), float(frozen["fident"])
        )
    except (TypeError, ValueError):
        return False, "invalid_fident_in_rerun_or_frozen"
    if not fident_ok:
        return False, "rerun_fident_mismatch"
    for key in ("qstart", "qend", "tstart", "tend"):
        try:
            if int(float(rerun[key])) != int(float(frozen[key])):
                return False, f"rerun_endpoint_mismatch_{key}"
        except (TypeError, ValueError):
            return False, f"invalid_endpoint_{key}"
    return True, None


def load_stage25_fixture(pre_reg: dict[str, Any]) -> dict[str, Any]:
    review_path = STAGE24_DIR / "domain_review_97.tsv"
    all573_path = STAGE24_DIR / "all_573.tsv"
    expected_review_sha = pre_reg["frozen_scope"]["review_tsv"]["sha256"]
    expected_all_sha = pre_reg["frozen_scope"]["all_573_tsv"]["sha256"]
    if sha256_file(review_path) != expected_review_sha:
        raise AuditError("domain_review_97.tsv hash mismatch")
    if sha256_file(all573_path) != expected_all_sha:
        raise AuditError("all_573.tsv hash mismatch")
    with open(review_path, "r", encoding="utf-8", newline="") as handle:
        review_rows = list(csv.DictReader(handle, delimiter="\t"))
    with open(all573_path, "r", encoding="utf-8", newline="") as handle:
        all573_rows = list(csv.DictReader(handle, delimiter="\t"))
    if len(review_rows) != int(pre_reg["frozen_scope"]["expected_review_rows"]):
        raise AuditError(
            f"unexpected review row count: {len(review_rows)}"
        )
    review_ids = {row["pdb_id"] for row in review_rows}
    if len(review_ids) != len(review_rows):
        raise AuditError("duplicate review PDB IDs in domain_review_97.tsv")
    cluster_members: dict[str, list[str]] = defaultdict(list)
    all573_by_pdb = {row["pdb_id"]: row for row in all573_rows}
    for row in all573_rows:
        if row["primary"] != "EXCLUDED":
            cluster_members[row["primary"]].append(row["pdb_id"])
    for cluster_id in cluster_members:
        cluster_members[cluster_id].sort()
    affected_reps = sorted({row["primary_representative"] for row in review_rows})
    losing_reps = sorted(
        rep
        for rep in affected_reps
        if all(member in review_ids for member in cluster_members.get(rep, []))
    )
    if len(affected_reps) != int(
        pre_reg["frozen_scope"]["expected_review_primary_clusters_affected"]
    ):
        raise AuditError(
            f"unexpected affected primary cluster count: {len(affected_reps)}"
        )
    if len(losing_reps) != int(
        pre_reg["frozen_scope"][
            "expected_review_primary_clusters_losing_all_members"
        ]
    ):
        raise AuditError(
            f"unexpected losing primary cluster count: {len(losing_reps)}"
        )
    for row in review_rows:
        pdb_id = row["pdb_id"]
        rep = row["primary_representative"]
        if rep not in affected_reps:
            raise AuditError(f"missing affected primary representative for {pdb_id}")
        if pdb_id not in all573_by_pdb:
            raise AuditError(f"review PDB missing from all_573.tsv: {pdb_id}")
        if all573_by_pdb[pdb_id]["primary"] != rep:
            raise AuditError(
                f"Stage 2.4 primary rep mismatch for {pdb_id}: "
                f"{all573_by_pdb[pdb_id]['primary']} != {rep}"
            )
        computed_loses = rep in losing_reps
        if int(row["primary_cluster_loses_all_members"]) != int(computed_loses):
            raise AuditError(
                f"loses-all-members flag mismatch for review case {pdb_id}"
            )
    w2_path = Path(pre_reg["input_provenance"]["w2_detail"]["path"])
    w2_detail = read_json(w2_path)
    w2_by_pdb = {entry["pdb_id"]: entry for entry in w2_detail["entries"]}
    for pdb_id in cluster_members:
        if pdb_id in review_ids and pdb_id not in w2_by_pdb:
            raise AuditError(f"review PDB missing from W2 detail: {pdb_id}")
    query_path = Path(pre_reg["input_provenance"]["w3_candidate_query_fasta"]["path"])
    query_records = read_fasta_hash_records(query_path)
    query_sequences = {
        seq_hash: record["sequence"] for seq_hash, record in query_records.items()
    }
    for seq_hash, record in query_records.items():
        if record["id"] != f"cs_{seq_hash}":
            raise AuditError(
                f"unexpected W3 query FASTA ID {record['id']} for {seq_hash}"
            )
    ref_path = Path(pre_reg["input_provenance"]["ref_full_fasta"]["path"])
    ref_records = read_fasta_hash_records(ref_path)
    target_sequences = {
        seq_hash: record["sequence"] for seq_hash, record in ref_records.items()
    }
    if len(target_sequences) != int(
        pre_reg["frozen_scope"]["expected_reference_target_universe"]
    ):
        raise AuditError(
            f"unexpected reference target universe: {len(target_sequences)}"
        )
    owned_by_pdb: dict[str, set[str]] = {}
    pdb_owners: dict[str, set[str]] = defaultdict(set)
    for pdb_id in sorted(review_ids):
        owned = w2_owned_hashes(w2_by_pdb[pdb_id])
        owned_by_pdb[pdb_id] = set(owned)
        for seq_hash, record in owned.items():
            if seq_hash not in query_sequences:
                raise AuditError(
                    f"owned query hash missing from W3 query FASTA: {pdb_id} {seq_hash}"
                )
            if sha256_text(record["sequence"]) != seq_hash:
                raise AuditError(f"W2 owned sequence hash mismatch: {pdb_id} {seq_hash}")
            if query_sequences[seq_hash] != record["sequence"]:
                raise AuditError(
                    f"W2/W3 query sequence mismatch: {pdb_id} {seq_hash}"
                )
            pdb_owners[seq_hash].add(pdb_id)
    all_owned_hashes = set(pdb_owners)
    return {
        "review_rows": review_rows,
        "review_by_pdb": {row["pdb_id"]: row for row in review_rows},
        "review_ids": review_ids,
        "all573_rows": all573_rows,
        "all573_by_pdb": all573_by_pdb,
        "cluster_members": dict(cluster_members),
        "affected_reps": affected_reps,
        "losing_reps": losing_reps,
        "w2_by_pdb": w2_by_pdb,
        "query_sequences": query_sequences,
        "target_sequences": target_sequences,
        "owned_by_pdb": owned_by_pdb,
        "pdb_owners": {hash_: sorted(owners) for hash_, owners in pdb_owners.items()},
        "all_owned_hashes": all_owned_hashes,
    }


def load_frozen_hits(
    pre_reg: dict[str, Any], fixture: dict[str, Any]
) -> list[dict[str, Any]]:
    search_param = pre_reg["input_provenance"]["w3_global_span_search_tsv"]
    search_path = Path(search_param["path"])
    param = pre_reg["input_provenance"]["w3_global_span_meta"]
    if sha256_file(search_path) != search_param["sha256"]:
        raise AuditError("W3 global_span_search.tsv hash mismatch")
    if sha256_file(Path(param["path"])) != param["sha256"]:
        raise AuditError("W3 global_span_search.meta.json hash mismatch")
    meta = read_json(param["path"])
    frozen_params = meta["provenance"]["params"]
    if (
        int(frozen_params["min_seq_id"] * 100) != 25
        or float(frozen_params["coverage"]) != 0.0
        or int(frozen_params["cov_mode"]) != 0
        or float(frozen_params["sensitivity"]) != 7.5
        or int(frozen_params["max_seqs"]) != 20000
        or float(frozen_params["evalue"]) != 10.0
        or int(frozen_params["threads"]) != 2
    ):
        raise AuditError("unexpected frozen W3 MMseqs2 parameters")
    fields = (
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
    raw_rows = parse_mmseqs_tsv(search_path, fields)
    owned_hashes = set(fixture["pdb_owners"])
    target_sequences = fixture["target_sequences"]
    qualifying: list[dict[str, Any]] = []
    for index, row in enumerate(raw_rows):
        if not row["query"].startswith("cs_") or not row["target"].startswith("seq_"):
            continue
        query_hash = row["query"][3:]
        target_hash = row["target"][4:]
        if query_hash not in owned_hashes or target_hash not in target_sequences:
            continue
        fident = float(row["fident"])
        alnlen = int(float(row["alnlen"]))
        if fident < 0.30 or alnlen < 50:
            continue
        if row["query"] != f"cs_{query_hash}" or row["target"] != f"seq_{target_hash}":
            raise AuditError("malformed W3 query/target identifier")
        qualifying.append(
            {
                "row_index": index,
                "query_hash": query_hash,
                "target_hash": target_hash,
                "fingerprint": f"{row['query']}|{row['target']}|"
                f"{row['qstart']}|{row['qend']}|{row['tstart']}|{row['tend']}",
                "fident": fident,
                "alnlen": alnlen,
                "qlen": int(float(row["qlen"])),
                "tlen": int(float(row["tlen"])),
                "qstart": int(float(row["qstart"])),
                "qend": int(float(row["qend"])),
                "tstart": int(float(row["tstart"])),
                "tend": int(float(row["tend"])),
                "evalue": float(row["evalue"]),
                "bits": float(row["bits"]),
            }
        )
    expected_rows = int(pre_reg["frozen_scope"]["expected_domain_hit_rows"])
    expected_queries = int(pre_reg["frozen_scope"]["expected_unique_query_hashes"])
    expected_targets = int(
        pre_reg["frozen_scope"]["expected_unique_reference_sequences"]
    )
    actual_queries = {row["query_hash"] for row in qualifying}
    actual_targets = {row["target_hash"] for row in qualifying}
    if (
        len(qualifying) != expected_rows
        or len(actual_queries) != expected_queries
        or len(actual_targets) != expected_targets
    ):
        raise AuditError(
            "frozen hit scope mismatch: "
            f"rows={len(qualifying)} queries={len(actual_queries)} "
            f"targets={len(actual_targets)}"
        )
    return qualifying


def recompute_prior_mapping(
    pre_reg: dict[str, Any], frozen_hits: list[dict[str, Any]], fixture: dict[str, Any]
) -> dict[str, Any]:
    metadata = read_json(pre_reg["input_provenance"]["prior_rcsb_metadata"]["path"])
    g4_data = read_json(pre_reg["input_provenance"]["g4_pool_sequences"]["path"])
    target_hash_set = set(fixture["target_sequences"])
    mapping: dict[str, set[str]] = defaultdict(set)
    for pdb_id, entry in metadata["entries"].items():
        upper_hit = str(pdb_id).strip().upper()
        for sequence in entry.get("sequences", []):
            seq_hash = sha256_text(str(sequence).strip().upper())
            if seq_hash in target_hash_set:
                mapping[seq_hash].add(upper_hit)
    for entry in g4_data["valid_pdb_rows"]:
        pdb_ids = {
            str(item).strip().upper()
            for item in entry.get("pdb_ids", [])
            if str(item).strip()
        }
        if not pdb_ids:
            continue
        for seq_hash in entry.get("target_sequence_hashes", []):
            if seq_hash in target_hash_set:
                mapping[seq_hash].update(pdb_ids)
    if len(mapping) != len(target_hash_set):
        raise AuditError(
            f"not all reference sequences map to prior PDB IDs: "
            f"{len(mapping)}/{len(target_hash_set)}"
        )
    hit_targets = sorted({row["target_hash"] for row in frozen_hits})
    lexfirst = {
        seq_hash: sorted(mapping[seq_hash])[0]
        for seq_hash in hit_targets
        if mapping.get(seq_hash)
    }
    plan_path = CACHE_ROOT / "prior_selection_plan.json"
    provenance_path = CACHE_ROOT / "prior_cif_provenance.json"
    if not plan_path.exists():
        raise AuditError(f"missing frozen prior selection plan: {plan_path}")
    if not provenance_path.exists():
        raise AuditError(f"missing prior CIF provenance: {provenance_path}")
    plan = read_json(plan_path)
    provenance = read_json(provenance_path)
    planned_lexfirst = plan.get("lexfirst", {})
    for seq_hash in hit_targets:
        if planned_lexfirst.get(seq_hash) != lexfirst.get(seq_hash):
            raise AuditError(
                f"prior lexfirst plan mismatch for {seq_hash}: "
                f"{planned_lexfirst.get(seq_hash)} != {lexfirst.get(seq_hash)}"
            )
        planned_ids = plan.get("ref_to_prior_ids", {}).get(seq_hash, [])
        if set(planned_ids) != set(mapping.get(seq_hash, set())):
            raise AuditError(f"prior mapping plan mismatch for {seq_hash}")
    unique_lexfirst = sorted(set(lexfirst.values()))
    hit_provenance: dict[str, str] = {}
    for pdb_id in unique_lexfirst:
        record = provenance.get(pdb_id)
        if record is None:
            raise AuditError(f"missing prior CIF provenance for {pdb_id}")
        cache_path = Path(record["cache_path"])
        if not cache_path.exists():
            raise AuditError(f"missing prior CIF cache file for {pdb_id}: {cache_path}")
        if sha256_file(cache_path) != record["sha256"]:
            raise AuditError(f"prior CIF provenance hash mismatch for {pdb_id}")
        hit_provenance[pdb_id] = record["sha256"]
    if len(hit_targets) != int(
        pre_reg["frozen_scope"]["expected_unique_reference_sequences"]
    ):
        raise AuditError("hit target count changed while building prior mapping")
    return {
        "ref_to_prior_ids": {
            seq_hash: sorted(mapping[seq_hash]) for seq_hash in hit_targets
        },
        "lexfirst": lexfirst,
        "provenance": provenance,
        "unique_lexfirst": unique_lexfirst,
        "plan_sha256": sha256_file(plan_path),
        "provenance_sha256": sha256_file(provenance_path),
    }


def make_empty_context(base: dict[str, Any]) -> dict[str, Any]:
    context = dict(base)
    context.setdefault("call", "UNRESOLVED_DATA")
    context.setdefault("unresolved_reason", None)
    context.setdefault("is_control", False)
    context.setdefault("group", "review_case")
    context.setdefault("q_chain", None)
    context.setdefault("r_chain", None)
    context.setdefault("q_ligand", None)
    context.setdefault("r_ligand", None)
    context.setdefault("q_selection", None)
    context.setdefault("r_selection", None)
    context.setdefault("domain_metrics", None)
    context.setdefault("contact_metrics", None)
    context.setdefault("overlap_by_radius", None)
    context.setdefault("primary_pocket_overlap", None)
    context.setdefault("aligned_residue_pairs", [])
    context.setdefault("original_row", None)
    context.setdefault("extended_row", None)
    context.setdefault("q_contact_indices", set())
    context.setdefault("r_contact_indices", set())
    context.setdefault("q_pocket_coords", np.empty((0, 3), dtype=float))
    context.setdefault("r_pocket_coords", np.empty((0, 3), dtype=float))
    context.setdefault("transform", None)
    return context


def resolve_mappings_for_alignment(
    aligned_full_pairs: list[tuple[int, int]],
    query_mapping: dict[int, int],
    reference_mapping: dict[int, int],
) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    for query_full_pos, reference_full_pos in aligned_full_pairs:
        if query_full_pos in query_mapping and reference_full_pos in reference_mapping:
            pairs.append(
                (query_mapping[query_full_pos], reference_mapping[reference_full_pos])
            )
    return pairs


def evaluate_selected_pair(
    base: dict[str, Any],
    query_selection: dict[str, Any],
    reference_selection: dict[str, Any],
    original_row: dict[str, Any],
    extended_row: dict[str, Any] | None,
    *,
    reason_prefix_candidate: str = "candidate",
    reason_prefix_reference: str = "reference",
) -> dict[str, Any]:
    context = make_empty_context(base)
    context["q_selection"] = query_selection
    context["r_selection"] = reference_selection
    context["original_row"] = original_row
    context["extended_row"] = extended_row
    if not query_selection.get("ok"):
        context["unresolved_reason"] = (
            f"{reason_prefix_candidate}_selection_failed:"
            f"{query_selection.get('reason')}"
        )
        return context
    if not reference_selection.get("ok"):
        context["unresolved_reason"] = (
            f"{reason_prefix_reference}_selection_failed:"
            f"{reference_selection.get('reason')}"
        )
        return context
    if extended_row is None:
        context["unresolved_reason"] = "missing_extended_alignment_row"
        return context
    valid, reason = validate_rerun_against_frozen(original_row, extended_row)
    if not valid:
        context["unresolved_reason"] = reason
        return context
    query_chain: PolymerChain = query_selection["chain"]
    reference_chain: PolymerChain = reference_selection["chain"]
    query_ligand: Ligand = query_selection["ligand"]
    reference_ligand: Ligand = reference_selection["ligand"]
    context["q_chain"] = query_chain
    context["r_chain"] = reference_chain
    context["q_ligand"] = query_ligand
    context["r_ligand"] = reference_ligand
    try:
        aligned_full_pairs = parse_alignment_strings(
            str(extended_row["qaln"]),
            str(extended_row["taln"]),
            int(float(extended_row["qstart"])),
            int(float(extended_row["qend"])),
            int(float(extended_row["tstart"])),
            int(float(extended_row["tend"])),
        )
    except (ValueError, KeyError) as error:
        context["unresolved_reason"] = f"alignment_string_parse_failed:{error}"
        return context
    aligned_residue_pairs = resolve_mappings_for_alignment(
        aligned_full_pairs,
        query_selection["mapping"].mapping,
        reference_selection["mapping"].mapping,
    )
    context["aligned_residue_pairs"] = aligned_residue_pairs
    original_alnlen = int(float(original_row["alnlen"]))
    domain_metrics = evaluate_domain_metrics(
        aligned_residue_pairs,
        query_chain,
        reference_chain,
        original_alnlen,
    )
    context["domain_metrics"] = domain_metrics
    context["transform"] = domain_metrics["transform"]
    q_contact_indices = set(int(i) for i in query_selection["contact_indices"])
    r_contact_indices = set(int(i) for i in reference_selection["contact_indices"])
    context["q_contact_indices"] = q_contact_indices
    context["r_contact_indices"] = r_contact_indices
    context["q_pocket_coords"] = query_selection["pocket_coords"]
    context["r_pocket_coords"] = reference_selection["pocket_coords"]
    contact_metrics = evaluate_contact_metrics(
        aligned_residue_pairs, q_contact_indices, r_contact_indices
    )
    context["contact_metrics"] = contact_metrics
    transform = domain_metrics["transform"]
    if len(q_contact_indices) == 0:
        context["call"] = "NONCONTACT_CANDIDATE_CHAIN"
        context["unresolved_reason"] = None
        return context
    if transform is None:
        context["unresolved_reason"] = "no_resolved_ca_pairs_for_pocket_transform"
        context["call"] = "UNRESOLVED_DATA"
        return context
    overlaps = pocket_overlap_at_radii(
        query_selection["pocket_coords"],
        reference_selection["pocket_coords"],
        transform,
    )
    context["overlap_by_radius"] = overlaps
    primary_overlap = (
        overlaps.get(POCKET_RADIUS, {}).get("primary_pocket_overlap")
        if overlaps.get(POCKET_RADIUS)
        else None
    )
    context["primary_pocket_overlap"] = primary_overlap
    context["call"] = classify_hit(
        bool(domain_metrics["domain_structurally_supported"]),
        primary_overlap,
        query_contacts=len(q_contact_indices),
    )
    context["unresolved_reason"] = (
        "no_pocket_overlap_computable"
        if primary_overlap is None and context["call"] == "UNRESOLVED_DATA"
        else None
    )
    return context


def lookup_selected_ligand(
    selection: dict[str, Any], ligand: Ligand
) -> dict[str, Any] | None:
    for item in selection.get("ranked_ligands", []):
        if item["ligand"] is ligand:
            return item
    return None


def evaluate_controls(
    pre_reg: dict[str, Any],
    contact_cache: dict[tuple[int, int, int], np.ndarray],
    search_root: Path,
) -> dict[str, Any]:
    control_panel = pre_reg["control_panel"]
    expected_hashes = control_panel["control_cif_sha256"]
    pairs: list[dict[str, Any]] = []
    for item in control_panel["positive_homolog_pairs"]:
        pairs.append({**item, "group": "positive_homolog"})
    for item in control_panel["nonhomolog_negative_pairs"]:
        pairs.append({**item, "group": "nonhomolog_negative"})
    for item in control_panel["domain_matched_pocket_discordant_negative_pairs"]:
        pairs.append(
            {**item, "group": "domain_matched_pocket_discordant_negative"}
        )
    for item in pairs:
        for key in ("query_pdb", "reference_pdb"):
            pdb_id = item[key]
            if pdb_id not in expected_hashes:
                raise AuditError(f"missing pre-registered control CIF hash: {pdb_id}")
    structure_cache: dict[str, StructureData] = {}
    control_rows: list[dict[str, Any]] = []
    control_contexts: list[dict[str, Any]] = []
    for item in pairs:
        pair_id = item["pair_id"]
        query_pdb = item["query_pdb"]
        reference_pdb = item["reference_pdb"]
        for pdb_id in (query_pdb, reference_pdb):
            if pdb_id not in structure_cache:
                path = CACHE_ROOT / "control_cif" / f"{pdb_id}.cif.gz"
                structure_cache[pdb_id] = parse_structure(
                    path, expected_sha=expected_hashes[pdb_id]
                )
        query_structure = structure_cache[query_pdb]
        reference_structure = structure_cache[reference_pdb]
        query_side = select_control_side(query_structure, contact_cache)
        reference_side = select_control_side(reference_structure, contact_cache)
        base = {
            "is_control": True,
            "group": item["group"],
            "pair_id": pair_id,
            "query_pdb": query_pdb,
            "reference_pdb": reference_pdb,
            "expected_primary_call": item["expected_primary_call"],
            "rationale": item["rationale"],
        }
        if not query_side.get("ok") or not reference_side.get("ok"):
            context = make_empty_context(base)
            context["q_selection"] = query_side
            context["r_selection"] = reference_side
            context["unresolved_reason"] = (
                f"control_selection_failed:q={query_side.get('reason')};"
                f"r={reference_side.get('reason')}"
            )
            context["call"] = "UNRESOLVED_DATA"
            context["sensitivity_available"] = False
            context["expected_match"] = False
            context["gate_pass"] = False
            control_contexts.append(context)
            control_rows.append(control_context_to_row(context))
            continue
        query_seq = query_side["chain"].sequence
        reference_seq = reference_side["chain"].sequence
        pair_dir = search_root / pair_id
        pair_dir.mkdir(parents=True, exist_ok=True)
        q_fasta = pair_dir / "query.fasta"
        t_fasta = pair_dir / "target.fasta"
        write_fasta_map(
            q_fasta, {f"control_query_{pair_id}": query_seq}
        )
        write_fasta_map(
            t_fasta, {f"control_target_{pair_id}": reference_seq}
        )
        original_result = run_mmseqs_easy_search(
            q_fasta,
            t_fasta,
            pair_dir / "original.tsv",
            pair_dir / "tmp_original",
            MMSEQS_ORIGINAL_FIELDS,
            log_path=pair_dir / "original.log",
        )
        original_all = original_result["rows"]
        qualifying = [
            row
            for row in original_all
            if float(row["fident"]) >= 0.30
            and int(float(row["alnlen"])) >= 50
        ]
        if not qualifying:
            context = make_empty_context(base)
            context.update(
                {
                    "q_selection": query_side,
                    "r_selection": reference_side,
                    "call": "NO_DOMAIN_HIT",
                    "expected_match": item["expected_primary_call"] == "NO_DOMAIN_HIT",
                    "sensitivity_available": False,
                }
            )
            if item["group"] == "positive_homolog":
                context["gate_pass"] = False
            elif item["group"] == "nonhomolog_negative":
                context["gate_pass"] = True
            else:
                context["gate_pass"] = False
            context["control_mmseqs"] = {
                "original_rows": len(original_all),
                "qualifying_rows": 0,
                "selected_original": None,
                "extended_run": False,
            }
            control_contexts.append(context)
            control_rows.append(control_context_to_row(context))
            continue
        qualifying.sort(key=mmseqs_row_sort_key, reverse=True)
        chosen = qualifying[0]
        extended_result = run_mmseqs_easy_search(
            q_fasta,
            t_fasta,
            pair_dir / "extended.tsv",
            pair_dir / "tmp_extended",
            MMSEQS_EXTENDED_FIELDS,
            log_path=pair_dir / "extended.log",
        )
        matching_extended: list[dict[str, Any]] = []
        for row in extended_result["rows"]:
            ok, _ = validate_rerun_against_frozen(chosen, row)
            if ok:
                matching_extended.append(row)
        matching_extended.sort(key=mmseqs_row_sort_key, reverse=True)
        extended_chosen = matching_extended[0] if matching_extended else None
        context = evaluate_selected_pair(
            base,
            query_side,
            reference_side,
            chosen,
            extended_chosen,
            reason_prefix_candidate="control_query",
            reason_prefix_reference="control_reference",
        )
        context["control_mmseqs"] = {
            "original_rows": len(original_all),
            "qualifying_rows": len(qualifying),
            "selected_original": {
                "fident": float(chosen["fident"]),
                "alnlen": int(float(chosen["alnlen"])),
                "qstart": int(float(chosen["qstart"])),
                "qend": int(float(chosen["qend"])),
                "tstart": int(float(chosen["tstart"])),
                "tend": int(float(chosen["tend"])),
                "evalue": float(chosen["evalue"]),
                "bits": float(chosen["bits"]),
            },
            "extended_run": True,
            "extended_matching_rows": len(matching_extended),
            "original_output_sha256": original_result["output_sha256"],
            "extended_output_sha256": extended_result["output_sha256"],
        }
        context["expected_match"] = (
            context["call"] == item["expected_primary_call"]
        )
        if item["group"] == "positive_homolog":
            context["gate_pass"] = (
                context["call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            )
        elif item["group"] == "nonhomolog_negative":
            context["gate_pass"] = context["call"] in {
                "NO_DOMAIN_HIT",
                "WEAK_DOMAIN_NO_POCKET_SUPPORT",
                "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
                "NONCONTACT_CANDIDATE_CHAIN",
            }
        else:
            context["gate_pass"] = (
                context["call"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
            )
        context["sensitivity_available"] = (
            context["call"] != "UNRESOLVED_DATA"
            and context.get("q_chain") is not None
            and context.get("r_chain") is not None
        )
        control_contexts.append(context)
        control_rows.append(control_context_to_row(context))
    n_pairs = len(pairs)
    n_pass = sum(1 for context in control_contexts if context.get("gate_pass"))
    panel_pass = bool(n_pairs > 0 and n_pass == n_pairs)
    by_group: dict[str, dict[str, Any]] = {}
    for group in (
        "positive_homolog",
        "nonhomolog_negative",
        "domain_matched_pocket_discordant_negative",
    ):
        group_contexts = [
            context for context in control_contexts if context["group"] == group
        ]
        if not group_contexts:
            continue
        successes = sum(1 for context in group_contexts if context["gate_pass"])
        by_group[group] = {
            "n": len(group_contexts),
            "successes": successes,
            "gate_pass_interval": clopper_pearson_interval(
                successes, len(group_contexts)
            ),
            "expected_matches": sum(
                1 for context in group_contexts if context.get("expected_match")
            ),
            "call_counts": dict(
                Counter(context["call"] for context in group_contexts)
            ),
        }
    return {
        "pre_registered_control_pdbs_disjointness": control_panel["disjointness"],
        "control_pair_count": n_pairs,
        "control_pdb_count": len(structure_cache),
        "n_gate_pass": n_pass,
        "panel_gate_pass": panel_pass,
        "validation_gate": control_panel["validation_gate"],
        "by_group": by_group,
        "contexts": control_contexts,
        "rows": control_rows,
    }


def control_context_to_row(context: dict[str, Any]) -> dict[str, Any]:
    domain_metrics = context.get("domain_metrics") or {}
    contact_metrics = context.get("contact_metrics") or {}
    q_chain = context.get("q_chain")
    r_chain = context.get("r_chain")
    q_lig = context.get("q_ligand")
    r_lig = context.get("r_ligand")
    overlap = context.get("overlap_by_radius") or {}
    radius3 = overlap.get(3.0) or {}
    mm = context.get("control_mmseqs") or {}
    original = context.get("original_row") or {}
    return {
        "pair_id": context.get("pair_id"),
        "group": context.get("group"),
        "query_pdb": context.get("query_pdb"),
        "reference_pdb": context.get("reference_pdb"),
        "expected_primary_call": context.get("expected_primary_call"),
        "observed_call": context.get("call"),
        "expected_match": context.get("expected_match"),
        "gate_pass": context.get("gate_pass"),
        "query_selected_chain": q_chain.auth if q_chain else None,
        "query_chain_label_asym_id": q_chain.label if q_chain else None,
        "query_ligand_ccd": q_lig.ccd if q_lig else None,
        "query_ligand_auth_chain": q_lig.auth if q_lig else None,
        "query_ligand_label_asym_id": q_lig.label if q_lig else None,
        "query_ligand_seqid": q_lig.seqid if q_lig else None,
        "query_ligand_heavy_atoms": q_lig.heavy_count if q_lig else None,
        "query_contact_residues": len(context.get("q_contact_indices") or []),
        "reference_selected_chain": r_chain.auth if r_chain else None,
        "reference_chain_label_asym_id": r_chain.label if r_chain else None,
        "reference_ligand_ccd": r_lig.ccd if r_lig else None,
        "reference_ligand_auth_chain": r_lig.auth if r_lig else None,
        "reference_ligand_label_asym_id": r_lig.label if r_lig else None,
        "reference_ligand_seqid": r_lig.seqid if r_lig else None,
        "reference_ligand_heavy_atoms": r_lig.heavy_count if r_lig else None,
        "reference_contact_residues": len(context.get("r_contact_indices") or []),
        "mmseqs_original_fident": safe_float(original.get("fident")),
        "mmseqs_original_alnlen": safe_float(original.get("alnlen")),
        "mmseqs_qstart": safe_float(original.get("qstart")),
        "mmseqs_qend": safe_float(original.get("qend")),
        "mmseqs_tstart": safe_float(original.get("tstart")),
        "mmseqs_tend": safe_float(original.get("tend")),
        "mmseqs_evalue": safe_float(original.get("evalue")),
        "mmseqs_bits": safe_float(original.get("bits")),
        "mmseqs_original_rows": mm.get("original_rows"),
        "mmseqs_qualifying_rows": mm.get("qualifying_rows"),
        "n_aligned_residue_pairs": domain_metrics.get("n_aligned_residue_pairs"),
        "n_resolved_ca_pairs": domain_metrics.get("n_resolved_ca_pairs"),
        "alignment_fraction_resolved": domain_metrics.get(
            "alignment_fraction_resolved"
        ),
        "ca_rmsd_angstrom": domain_metrics.get("ca_rmsd_angstrom"),
        "fraction_ca_within_5a": domain_metrics.get(
            "fraction_of_resolved_ca_pairs_within_5A"
        ),
        "domain_structurally_supported": domain_metrics.get(
            "domain_structurally_supported"
        ),
        "n_both_contact": contact_metrics.get("n_aligned_pair_both_contact"),
        "contact_pair_recall_query": contact_metrics.get(
            "contact_pair_recall_query"
        ),
        "contact_pair_recall_reference": contact_metrics.get(
            "contact_pair_recall_reference"
        ),
        "contact_jaccard_aligned": contact_metrics.get("contact_jaccard_aligned"),
        "query_to_reference_pocket_fraction": radius3.get(
            "query_to_reference_atom_fraction"
        ),
        "reference_to_query_pocket_fraction": radius3.get(
            "reference_to_query_atom_fraction"
        ),
        "primary_pocket_overlap": context.get("primary_pocket_overlap"),
        "query_pocket_atom_count": radius3.get("query_pocket_atom_count"),
        "reference_pocket_atom_count": radius3.get("reference_pocket_atom_count"),
        "unresolved_reason": context.get("unresolved_reason"),
        "rationale": context.get("rationale"),
    }


W3_CANDIDATE_CIF_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/mmcif"
)


def select_best_valid_rerun_row(
    frozen: dict[str, Any], candidate_rows: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, list[str]]:
    valid: list[dict[str, Any]] = []
    rejection_reasons: list[str] = []
    for row in candidate_rows:
        ok, reason = validate_rerun_against_frozen(frozen, row)
        if ok:
            valid.append(row)
        elif reason is not None:
            rejection_reasons.append(reason)
    valid.sort(key=mmseqs_row_sort_key, reverse=True)
    return (valid[0] if valid else None), rejection_reasons


def run_hit_mmseqs_reruns(
    pre_reg: dict[str, Any],
    fixture: dict[str, Any],
    frozen_hits: list[dict[str, Any]],
    workdir: Path,
) -> dict[str, Any]:
    pair_set = sorted(
        {(row["query_hash"], row["target_hash"]) for row in frozen_hits}
    )
    if len(pair_set) != int(
        pre_reg["frozen_scope"]["expected_domain_hit_rows"]
    ):
        raise AuditError(
            f"frozen hit rows do not form unique query-target pairs: {len(pair_set)}"
        )
    rerun_dir = workdir / "hit_mmseqs"
    rerun_dir.mkdir(parents=True, exist_ok=True)
    query_fasta = rerun_dir / "query.fasta"
    target_fasta = rerun_dir / "target.fasta"
    query_sequences = {
        f"cs_{query_hash}": fixture["query_sequences"][query_hash]
        for query_hash, _ in pair_set
    }
    target_sequences = {
        f"seq_{target_hash}": fixture["target_sequences"][target_hash]
        for _, target_hash in pair_set
    }
    write_fasta_map(query_fasta, query_sequences)
    write_fasta_map(target_fasta, target_sequences)
    result = run_mmseqs_easy_search(
        query_fasta,
        target_fasta,
        rerun_dir / "extended.tsv",
        rerun_dir / "tmp",
        MMSEQS_EXTENDED_FIELDS,
        log_path=rerun_dir / "mmseqs.log",
    )
    rows_by_pair: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in result["rows"]:
        if not str(row["query"]).startswith("cs_") or not str(
            row["target"]
        ).startswith("seq_"):
            continue
        rows_by_pair[(str(row["query"])[3:], str(row["target"])[4:])].append(row)
    matched_by_frozen_index: dict[int, dict[str, Any] | None] = {}
    missing_count = 0
    mismatch_count = 0
    unmatched_pairs: list[dict[str, Any]] = []
    rejection_examples: list[dict[str, Any]] = []
    for frozen in frozen_hits:
        candidate_rows = rows_by_pair.get(
            (frozen["query_hash"], frozen["target_hash"]), []
        )
        matched, rejection_reasons = select_best_valid_rerun_row(
            frozen, candidate_rows
        )
        matched_by_frozen_index[frozen["row_index"]] = matched
        if matched is None:
            if not candidate_rows:
                missing_count += 1
                kind = "missing_pair_in_rerun"
            else:
                mismatch_count += 1
                kind = "endpoint_or_fident_mismatch_in_rerun"
            if len(unmatched_pairs) < 50:
                unmatched_pairs.append(
                    {
                        "frozen_row_index": frozen["row_index"],
                        "query_hash": frozen["query_hash"],
                        "target_hash": frozen["target_hash"],
                        "kind": kind,
                        "reason": (
                            rejection_reasons[0]
                            if rejection_reasons
                            else "no_candidate_rows"
                        ),
                    }
                )
        elif rejection_reasons and len(rejection_examples) < 20:
            rejection_examples.append(
                {
                    "frozen_row_index": frozen["row_index"],
                    "query_hash": frozen["query_hash"],
                    "target_hash": frozen["target_hash"],
                    "rejected_row_reasons": rejection_reasons,
                    "n_valid_rows": len(
                        [
                            row
                            for row in candidate_rows
                            if validate_rerun_against_frozen(frozen, row)[0]
                        ]
                    ),
                }
            )
    meta = {
        "command": result["command"],
        "params": {
            "min_seq_id": 0.25,
            "coverage": 0.0,
            "cov_mode": 0,
            "sensitivity": 7.5,
            "max_seqs": 20000,
            "evalue": 10.0,
            "threads": MMSEQS_THREADS,
            "format_output": list(MMSEQS_EXTENDED_FIELDS),
        },
        "query_count": len(query_sequences),
        "target_count": len(target_sequences),
        "frozen_pair_count": len(pair_set),
        "extended_output_rows": len(result["rows"]),
        "matched_frozen_rows": len(pair_set) - missing_count - mismatch_count,
        "missing_pairs": missing_count,
        "mismatch_pairs": mismatch_count,
        "unmatched": unmatched_pairs,
        "rejection_examples": rejection_examples,
        "query_fasta_sha256": sha256_file(query_fasta),
        "target_fasta_sha256": sha256_file(target_fasta),
        "extended_tsv_sha256": result["output_sha256"],
    }
    write_json(workdir / "hit_mmseqs_rerun_meta.json", meta)
    return {
        "matched_by_frozen_index": matched_by_frozen_index,
        "meta": meta,
    }


def evaluate_hit_instances(
    pre_reg: dict[str, Any],
    fixture: dict[str, Any],
    frozen_hits: list[dict[str, Any]],
    prior_mapping: dict[str, Any],
    rerun: dict[str, Any],
    workdir: Path,
    contact_cache: dict[tuple[int, int, int], np.ndarray],
) -> dict[str, Any]:
    frozen_by_query: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in frozen_hits:
        frozen_by_query[row["query_hash"]].append(row)
    for rows in frozen_by_query.values():
        rows.sort(key=lambda row: row["row_index"])
    candidate_cache: dict[str, StructureData | None] = {}
    prior_cache: dict[str, StructureData | None] = {}
    candidate_selection_cache: dict[tuple[str, str], dict[str, Any]] = {}
    prior_selection_cache: dict[str, dict[str, Any]] = {}
    provenance = prior_mapping["provenance"]
    lexfirst = prior_mapping["lexfirst"]
    contexts: list[dict[str, Any]] = []
    seen_frozen_indices: set[int] = set()
    for pdb_id in sorted(fixture["review_ids"]):
        review_row = fixture["review_by_pdb"][pdb_id]
        w2_record = fixture["w2_by_pdb"][pdb_id]
        query_hashes = sorted(fixture["owned_by_pdb"][pdb_id])
        candidate_path = W3_CANDIDATE_CIF_DIR / f"{pdb_id}.cif.gz"
        if pdb_id not in candidate_cache:
            try:
                candidate_cache[pdb_id] = parse_structure(candidate_path)
            except (OSError, RuntimeError, ValueError) as error:
                candidate_cache[pdb_id] = None
                candidate_load_error = f"candidate_structure_load_failed:{error}"
            else:
                candidate_load_error = None
        else:
            candidate_load_error = None
        candidate_structure = candidate_cache[pdb_id]
        for query_hash in query_hashes:
            case_frozen = frozen_by_query.get(query_hash, [])
            if not case_frozen:
                continue
            query_sequence = fixture["query_sequences"][query_hash]
            selection_key = (pdb_id, query_hash)
            if selection_key not in candidate_selection_cache:
                if candidate_structure is None:
                    candidate_selection_cache[selection_key] = {
                        "ok": False,
                        "reason": candidate_load_error
                        or "candidate_structure_missing",
                    }
                else:
                    candidate_selection_cache[selection_key] = (
                        select_candidate_chain_for_row(
                            candidate_structure,
                            w2_record,
                            query_hash,
                            query_sequence,
                            contact_cache,
                        )
                    )
            query_selection = candidate_selection_cache[selection_key]
            for frozen in case_frozen:
                seen_frozen_indices.add(int(frozen["row_index"]))
                reference_hash = frozen["target_hash"]
                prior_pdb_id = lexfirst[reference_hash]
                if reference_hash not in prior_selection_cache:
                    if reference_hash not in prior_cache:
                        record = provenance[prior_pdb_id]
                        try:
                            prior_cache[reference_hash] = parse_structure(
                                Path(record["cache_path"]),
                                expected_sha=record["sha256"],
                            )
                        except (OSError, RuntimeError, ValueError) as error:
                            prior_cache[reference_hash] = None
                            prior_load_error = f"prior_structure_load_failed:{error}"
                        else:
                            prior_load_error = None
                    else:
                        prior_load_error = None
                    prior_structure = prior_cache[reference_hash]
                    if prior_structure is None:
                        prior_selection_cache[reference_hash] = {
                            "ok": False,
                            "reason": prior_load_error or "prior_structure_missing",
                            "prior_pdb_id": prior_pdb_id,
                        }
                    else:
                        prior_selection_cache[reference_hash] = select_prior_side(
                            reference_hash,
                            prior_pdb_id,
                            prior_structure,
                            fixture["target_sequences"][reference_hash],
                            contact_cache,
                        )
                reference_selection = prior_selection_cache[reference_hash]
                base = {
                    "is_control": False,
                    "group": "review_case",
                    "pdb_id": pdb_id,
                    "primary_representative": review_row["primary_representative"],
                    "primary_cluster_loses_all_members": int(
                        review_row["primary_cluster_loses_all_members"]
                    ),
                    "all_flags": review_row["all_flags"],
                    "query_hash": query_hash,
                    "query_sequence_length": len(query_sequence),
                    "reference_hash": reference_hash,
                    "reference_sequence_length": len(
                        fixture["target_sequences"][reference_hash]
                    ),
                    "prior_pdb_id": prior_pdb_id,
                    "frozen_row_index": int(frozen["row_index"]),
                    "candidate_cif_sha256": (
                        candidate_structure.sha256
                        if candidate_structure is not None
                        else None
                    ),
                    "prior_cif_sha256": (
                        prior_cache[reference_hash].sha256
                        if prior_cache.get(reference_hash) is not None
                        else provenance[prior_pdb_id]["sha256"]
                    ),
                }
                extended_row = rerun["matched_by_frozen_index"].get(
                    int(frozen["row_index"])
                )
                context = evaluate_selected_pair(
                    base,
                    query_selection,
                    reference_selection,
                    frozen,
                    extended_row,
                    reason_prefix_candidate="candidate",
                    reason_prefix_reference="prior",
                )
                contexts.append(context)
    if len(seen_frozen_indices) != len(frozen_hits):
        raise AuditError(
            "not all frozen hit rows evaluated in case expansion: "
            f"{len(seen_frozen_indices)}/{len(frozen_hits)}"
        )
    return {
        "contexts": contexts,
        "n_hit_instances": len(contexts),
        "n_unique_frozen_rows_seen": len(seen_frozen_indices),
        "n_unique_cases": len(fixture["review_ids"]),
    }


HIT_ROW_FIELDS = [
    "pdb_id",
    "primary_representative",
    "primary_cluster_loses_all_members",
    "all_flags",
    "query_hash",
    "query_sequence_length",
    "reference_hash",
    "reference_sequence_length",
    "prior_pdb_id",
    "frozen_row_index",
    "call",
    "unresolved_reason",
    "q_selected_chain",
    "q_chain_label",
    "q_ligand_ccd",
    "q_ligand_auth_chain",
    "q_ligand_label_asym_id",
    "q_ligand_seqid",
    "q_ligand_heavy_atom_count",
    "q_contact_count",
    "q_pocket_heavy_atom_count",
    "q_n_matching_chains",
    "q_matching_chain_auth_ids",
    "r_selected_chain",
    "r_chain_label",
    "r_ligand_ccd",
    "r_ligand_auth_chain",
    "r_ligand_label_asym_id",
    "r_ligand_seqid",
    "r_ligand_heavy_atom_count",
    "r_contact_count",
    "r_pocket_heavy_atom_count",
    "r_matching_chain_auth_ids",
    "r_n_eligible_ligands",
    "r_ranked_ligand_count",
    "mmseqs_fident_frozen",
    "mmseqs_alnlen_frozen",
    "mmseqs_qlen",
    "mmseqs_tlen",
    "mmseqs_qstart",
    "mmseqs_qend",
    "mmseqs_tstart",
    "mmseqs_tend",
    "mmseqs_evalue",
    "mmseqs_bits",
    "rerun_fident",
    "rerun_alnlen",
    "rerun_qstart",
    "rerun_qend",
    "rerun_tstart",
    "rerun_tend",
    "n_aligned_residue_pairs",
    "n_resolved_ca_pairs",
    "alignment_fraction_resolved",
    "ca_rmsd_angstrom",
    "fraction_of_resolved_ca_pairs_within_5A",
    "domain_structurally_supported",
    "n_query_contacts",
    "n_reference_contacts",
    "n_aligned_pair_both_contact",
    "contact_pair_recall_query",
    "contact_pair_recall_reference",
    "contact_jaccard_aligned",
    "overlap_2.5_primary",
    "overlap_2.5_primary_q_to_r",
    "overlap_2.5_primary_r_to_q",
    "overlap_3.0_primary",
    "overlap_3.0_primary_q_to_r",
    "overlap_3.0_primary_r_to_q",
    "overlap_3.5_primary",
    "overlap_3.5_primary_q_to_r",
    "overlap_3.5_primary_r_to_q",
    "primary_pocket_overlap",
    "candidate_cif_sha256",
    "prior_cif_sha256",
]


def safe_len(value: Any) -> int:
    if value is None:
        return 0
    return len(value)


def hit_context_to_row(context: dict[str, Any]) -> dict[str, Any]:
    domain_metrics = context.get("domain_metrics") or {}
    contact_metrics = context.get("contact_metrics") or {}
    original = context.get("original_row") or {}
    extended = context.get("extended_row") or {}
    q_side = context.get("q_selection") or {}
    r_side = context.get("r_selection") or {}
    q_chain = context.get("q_chain")
    r_chain = context.get("r_chain")
    q_ligand = context.get("q_ligand")
    r_ligand = context.get("r_ligand")
    overlaps = context.get("overlap_by_radius") or {}
    row: dict[str, Any] = {
        "pdb_id": context.get("pdb_id"),
        "primary_representative": context.get("primary_representative"),
        "primary_cluster_loses_all_members": context.get(
            "primary_cluster_loses_all_members"
        ),
        "all_flags": context.get("all_flags"),
        "query_hash": context.get("query_hash"),
        "query_sequence_length": context.get("query_sequence_length"),
        "reference_hash": context.get("reference_hash"),
        "reference_sequence_length": context.get("reference_sequence_length"),
        "prior_pdb_id": context.get("prior_pdb_id"),
        "frozen_row_index": context.get("frozen_row_index"),
        "call": context.get("call"),
        "unresolved_reason": context.get("unresolved_reason"),
        "q_selected_chain": q_chain.auth if q_chain else None,
        "q_chain_label": q_chain.label if q_chain else None,
        "q_ligand_ccd": q_ligand.ccd if q_ligand else None,
        "q_ligand_auth_chain": q_ligand.auth if q_ligand else None,
        "q_ligand_label_asym_id": q_ligand.label if q_ligand else None,
        "q_ligand_seqid": q_ligand.seqid if q_ligand else None,
        "q_ligand_heavy_atom_count": q_ligand.heavy_count if q_ligand else None,
        "q_contact_count": contact_metrics.get("n_query_contacts"),
        "q_pocket_heavy_atom_count": safe_len(context.get("q_pocket_coords")),
        "q_n_matching_chains": q_side.get("n_matching_chains")
        if q_side.get("ok")
        else None,
        "q_matching_chain_auth_ids": q_side.get(
            "matching_chain_auth_asym_ids"
        ),
        "r_selected_chain": r_chain.auth if r_chain else None,
        "r_chain_label": r_chain.label if r_chain else None,
        "r_ligand_ccd": r_ligand.ccd if r_ligand else None,
        "r_ligand_auth_chain": r_ligand.auth if r_ligand else None,
        "r_ligand_label_asym_id": r_ligand.label if r_ligand else None,
        "r_ligand_seqid": r_ligand.seqid if r_ligand else None,
        "r_ligand_heavy_atom_count": r_ligand.heavy_count if r_ligand else None,
        "r_contact_count": contact_metrics.get("n_reference_contacts"),
        "r_pocket_heavy_atom_count": safe_len(context.get("r_pocket_coords")),
        "r_matching_chain_auth_ids": r_side.get("matching_chain_auth_asym_ids"),
        "r_n_eligible_ligands": r_side.get("n_eligible_ligands"),
        "r_ranked_ligand_count": len(r_side.get("ranked_ligands", []))
        if r_side.get("ok")
        else None,
        "mmseqs_fident_frozen": safe_float(original.get("fident")),
        "mmseqs_alnlen_frozen": safe_float(original.get("alnlen")),
        "mmseqs_qlen": safe_float(original.get("qlen")),
        "mmseqs_tlen": safe_float(original.get("tlen")),
        "mmseqs_qstart": safe_float(original.get("qstart")),
        "mmseqs_qend": safe_float(original.get("qend")),
        "mmseqs_tstart": safe_float(original.get("tstart")),
        "mmseqs_tend": safe_float(original.get("tend")),
        "mmseqs_evalue": safe_float(original.get("evalue")),
        "mmseqs_bits": safe_float(original.get("bits")),
        "rerun_fident": safe_float(extended.get("fident")),
        "rerun_alnlen": safe_float(extended.get("alnlen")),
        "rerun_qstart": safe_float(extended.get("qstart")),
        "rerun_qend": safe_float(extended.get("qend")),
        "rerun_tstart": safe_float(extended.get("tstart")),
        "rerun_tend": safe_float(extended.get("tend")),
        "n_aligned_residue_pairs": domain_metrics.get("n_aligned_residue_pairs"),
        "n_resolved_ca_pairs": domain_metrics.get("n_resolved_ca_pairs"),
        "alignment_fraction_resolved": domain_metrics.get(
            "alignment_fraction_resolved"
        ),
        "ca_rmsd_angstrom": domain_metrics.get("ca_rmsd_angstrom"),
        "fraction_of_resolved_ca_pairs_within_5A": domain_metrics.get(
            "fraction_of_resolved_ca_pairs_within_5A"
        ),
        "domain_structurally_supported": domain_metrics.get(
            "domain_structurally_supported"
        ),
        "n_query_contacts": contact_metrics.get("n_query_contacts"),
        "n_reference_contacts": contact_metrics.get("n_reference_contacts"),
        "n_aligned_pair_both_contact": contact_metrics.get(
            "n_aligned_pair_both_contact"
        ),
        "contact_pair_recall_query": contact_metrics.get(
            "contact_pair_recall_query"
        ),
        "contact_pair_recall_reference": contact_metrics.get(
            "contact_pair_recall_reference"
        ),
        "contact_jaccard_aligned": contact_metrics.get(
            "contact_jaccard_aligned"
        ),
        "primary_pocket_overlap": context.get("primary_pocket_overlap"),
        "candidate_cif_sha256": context.get("candidate_cif_sha256"),
        "prior_cif_sha256": context.get("prior_cif_sha256"),
    }
    for radius in (2.5, 3.0, 3.5):
        overlap = overlaps.get(radius) or {}
        tag = f"{radius:.1f}"
        row[f"overlap_{tag}_primary"] = overlap.get("primary_pocket_overlap")
        row[f"overlap_{tag}_primary_q_to_r"] = overlap.get(
            "query_to_reference_atom_fraction"
        )
        row[f"overlap_{tag}_primary_r_to_q"] = overlap.get(
            "reference_to_query_atom_fraction"
        )
    return {field: row.get(field) for field in HIT_ROW_FIELDS}


def call_evidence_class(call: str) -> str:
    if call == "SUPPORTED_DOMAIN_POCKET_OVERLAP":
        return "supported"
    if call in ("PARTIAL_DOMAIN_POCKET_OVERLAP", "INDETERMINATE_WEAK_DOMAIN_POCKET"):
        return "indeterminate"
    if call == "UNRESOLVED_DATA":
        return "unresolved"
    if call == "NONCONTACT_CANDIDATE_CHAIN":
        return "noncontact"
    return "no_supported"


def aggregate_case_rows(
    fixture: dict[str, Any],
    contexts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_pdb: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for context in contexts:
        by_pdb[context["pdb_id"]].append(context)
    case_rows: list[dict[str, Any]] = []
    for pdb_id in sorted(fixture["review_ids"]):
        review_row = fixture["review_by_pdb"][pdb_id]
        case_contexts = by_pdb.get(pdb_id, [])
        call_counts = Counter(context["call"] for context in case_contexts)
        if call_counts["SUPPORTED_DOMAIN_POCKET_OVERLAP"] > 0:
            case_call = "SUPPORTED_OVERLAP"
        elif (
            call_counts["PARTIAL_DOMAIN_POCKET_OVERLAP"]
            + call_counts["INDETERMINATE_WEAK_DOMAIN_POCKET"]
            > 0
        ):
            case_call = "INDETERMINATE_OVERLAP"
        elif call_counts["UNRESOLVED_DATA"] > 0:
            case_call = "UNRESOLVED"
        elif case_contexts and all(
            context["call"] == "NONCONTACT_CANDIDATE_CHAIN"
            for context in case_contexts
        ):
            case_call = "NONCONTACT_CHAIN_ONLY"
        else:
            case_call = "EVALUATED_NO_SUPPORTED_OVERLAP"

        def finite_values(key_path: tuple[str, ...]) -> list[float]:
            values: list[float] = []
            for context in case_contexts:
                cursor: Any = context
                for key in key_path:
                    if not isinstance(cursor, dict):
                        cursor = None
                        break
                    cursor = cursor.get(key)
                value = safe_float(cursor)
                if value is not None:
                    values.append(value)
            return values

        primary_overlaps = finite_values(("primary_pocket_overlap",))
        ca_rmsds = finite_values(("domain_metrics", "ca_rmsd_angstrom"))
        ca_fractions = finite_values(
            ("domain_metrics", "fraction_of_resolved_ca_pairs_within_5A")
        )
        resolved_ca_counts = finite_values(
            ("domain_metrics", "n_resolved_ca_pairs")
        )
        q_to_r = [
            safe_float((context.get("overlap_by_radius") or {}).get(3.0, {}).get(
                "query_to_reference_atom_fraction"
            ))
            for context in case_contexts
        ]
        r_to_q = [
            safe_float((context.get("overlap_by_radius") or {}).get(3.0, {}).get(
                "reference_to_query_atom_fraction"
            ))
            for context in case_contexts
        ]
        q_to_r_values = [value for value in q_to_r if value is not None]
        r_to_q_values = [value for value in r_to_q if value is not None]
        recall_q = finite_values(("contact_metrics", "contact_pair_recall_query"))
        recall_r = finite_values(
            ("contact_metrics", "contact_pair_recall_reference")
        )
        jaccard = finite_values(("contact_metrics", "contact_jaccard_aligned"))
        component_counts = ";".join(
            f"{call}:{call_counts[call]}"
            for call in CALLS
            if call_counts.get(call, 0)
        )
        case_rows.append(
            {
                "pdb_id": pdb_id,
                "primary_representative": review_row["primary_representative"],
                "primary_cluster_loses_all_members": int(
                    review_row["primary_cluster_loses_all_members"]
                ),
                "all_flags": review_row["all_flags"],
                "case_call": case_call,
                "n_hit_instances": len(case_contexts),
                "n_unique_query_hashes": len(
                    {
                        context["query_hash"] for context in case_contexts
                    }
                ),
                "n_unique_reference_hashes": len(
                    {
                        context["reference_hash"] for context in case_contexts
                    }
                ),
                "n_unique_prior_pdbs": len(
                    {
                        context["prior_pdb_id"] for context in case_contexts
                    }
                ),
                "call_component_counts": component_counts,
                "n_supported_hits": call_counts[
                    "SUPPORTED_DOMAIN_POCKET_OVERLAP"
                ],
                "n_partial_hits": call_counts[
                    "PARTIAL_DOMAIN_POCKET_OVERLAP"
                ],
                "n_domain_no_overlap_hits": call_counts[
                    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
                ],
                "n_indeterminate_weak_hits": call_counts[
                    "INDETERMINATE_WEAK_DOMAIN_POCKET"
                ],
                "n_weak_domain_no_pocket_hits": call_counts[
                    "WEAK_DOMAIN_NO_POCKET_SUPPORT"
                ],
                "n_noncontact_hits": call_counts[
                    "NONCONTACT_CANDIDATE_CHAIN"
                ],
                "n_unresolved_hits": call_counts["UNRESOLVED_DATA"],
                "has_supported_overlap": bool(
                    call_counts["SUPPORTED_DOMAIN_POCKET_OVERLAP"] > 0
                ),
                "has_partial_overlap": bool(
                    call_counts["PARTIAL_DOMAIN_POCKET_OVERLAP"] > 0
                ),
                "has_indeterminate_weak_overlap": bool(
                    call_counts["INDETERMINATE_WEAK_DOMAIN_POCKET"] > 0
                ),
                "has_unknown_or_unresolved": bool(
                    call_counts["UNRESOLVED_DATA"] > 0
                    or call_counts["INDETERMINATE_WEAK_DOMAIN_POCKET"] > 0
                ),
                "best_primary_pocket_overlap": (
                    max(primary_overlaps) if primary_overlaps else None
                ),
                "worst_primary_pocket_overlap": (
                    min(primary_overlaps) if primary_overlaps else None
                ),
                "best_query_to_reference_pocket_fraction": (
                    max(q_to_r_values) if q_to_r_values else None
                ),
                "worst_query_to_reference_pocket_fraction": (
                    min(q_to_r_values) if q_to_r_values else None
                ),
                "best_reference_to_query_pocket_fraction": (
                    max(r_to_q_values) if r_to_q_values else None
                ),
                "worst_reference_to_query_pocket_fraction": (
                    min(r_to_q_values) if r_to_q_values else None
                ),
                "best_ca_rmsd_angstrom": (
                    min(ca_rmsds) if ca_rmsds else None
                ),
                "worst_ca_rmsd_angstrom": (
                    max(ca_rmsds) if ca_rmsds else None
                ),
                "best_fraction_ca_within_5A": (
                    max(ca_fractions) if ca_fractions else None
                ),
                "worst_fraction_ca_within_5A": (
                    min(ca_fractions) if ca_fractions else None
                ),
                "min_resolved_ca_pairs": (
                    min(resolved_ca_counts) if resolved_ca_counts else None
                ),
                "max_resolved_ca_pairs": (
                    max(resolved_ca_counts) if resolved_ca_counts else None
                ),
                "best_contact_pair_recall_query": (
                    max(recall_q) if recall_q else None
                ),
                "worst_contact_pair_recall_query": (
                    min(recall_q) if recall_q else None
                ),
                "best_contact_pair_recall_reference": (
                    max(recall_r) if recall_r else None
                ),
                "worst_contact_pair_recall_reference": (
                    min(recall_r) if recall_r else None
                ),
                "best_contact_jaccard_aligned": (
                    max(jaccard) if jaccard else None
                ),
                "worst_contact_jaccard_aligned": (
                    min(jaccard) if jaccard else None
                ),
                "hit_prior_pdb_ids": ",".join(
                    sorted(
                        {
                            str(context.get("prior_pdb_id"))
                            for context in case_contexts
                        }
                    )
                ),
            }
        )
    return case_rows


def categorical_counts_with_intervals(
    labels: list[str], categories: list[str]
) -> dict[str, Any]:
    counts = Counter(labels)
    total = len(labels)
    result: dict[str, Any] = {}
    for category in categories:
        count = int(counts.get(category, 0))
        result[category] = {
            "count": count,
            "denominator": total,
            "interval_95": clopper_pearson_interval(count, total),
        }
    return {
        "total": total,
        "categories": result,
        "raw_counts": {category: int(counts.get(category, 0)) for category in categories},
    }


def compute_hit_statistics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    calls = [str(row["call"]) for row in rows]
    by_call = categorical_counts_with_intervals(calls, list(CALLS))
    by_call["raw_counts"].update(
        {
            call: int(count)
            for call, count in Counter(calls).items()
            if call not in CALLS
        }
    )
    classes = [call_evidence_class(str(row["call"])) for row in rows]
    evidence_classes = categorical_counts_with_intervals(
        classes,
        ["supported", "indeterminate", "unresolved", "noncontact", "no_supported"],
    )
    return {
        "n_hit_rows": len(rows),
        "by_call": by_call,
        "by_evidence_class": evidence_classes,
    }


def compute_case_statistics(case_rows: list[dict[str, Any]]) -> dict[str, Any]:
    categories = [
        "SUPPORTED_OVERLAP",
        "INDETERMINATE_OVERLAP",
        "UNRESOLVED",
        "NONCONTACT_CHAIN_ONLY",
        "EVALUATED_NO_SUPPORTED_OVERLAP",
    ]
    labels = [row["case_call"] for row in case_rows]
    stats = categorical_counts_with_intervals(labels, categories)
    stats["resolved_no_supported_derived"] = {
        "definition": "EVALUATED_NO_SUPPORTED_OVERLAP + NONCONTACT_CHAIN_ONLY",
        "count": int(
            stats["raw_counts"]["EVALUATED_NO_SUPPORTED_OVERLAP"]
            + stats["raw_counts"]["NONCONTACT_CHAIN_ONLY"]
        ),
        "denominator": len(labels),
        "interval_95": clopper_pearson_interval(
            stats["raw_counts"]["EVALUATED_NO_SUPPORTED_OVERLAP"]
            + stats["raw_counts"]["NONCONTACT_CHAIN_ONLY"],
            len(labels),
        ),
    }
    stats["n_cases_in_losing_all_members_clusters"] = int(
        sum(int(row["primary_cluster_loses_all_members"]) for row in case_rows)
    )
    return stats


def build_cluster_rows(
    fixture: dict[str, Any], case_rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    case_by_pdb = {row["pdb_id"]: row for row in case_rows}
    review_ids = fixture["review_ids"]
    rows: list[dict[str, Any]] = []
    for rep in fixture["affected_reps"]:
        cluster_review_ids = sorted(
            pdb_id
            for pdb_id in fixture["cluster_members"].get(rep, [])
            if pdb_id in review_ids
        )
        cluster_cases = [case_by_pdb[pdb_id] for pdb_id in cluster_review_ids]
        call_counts = Counter(row["case_call"] for row in cluster_cases)
        n_total_members = len(fixture["cluster_members"].get(rep, []))
        loses_all = rep in fixture["losing_reps"]
        rows.append(
            {
                "primary_representative": rep,
                "n_primary_cluster_members": n_total_members,
                "n_review_members": len(cluster_review_ids),
                "primary_cluster_loses_all_members": int(loses_all),
                "review_member_pdb_ids": ",".join(cluster_review_ids),
                "n_supported_cases": call_counts["SUPPORTED_OVERLAP"],
                "n_indeterminate_cases": call_counts["INDETERMINATE_OVERLAP"],
                "n_unresolved_cases": call_counts["UNRESOLVED"],
                "n_noncontact_only_cases": call_counts["NONCONTACT_CHAIN_ONLY"],
                "n_evaluated_no_supported_cases": call_counts[
                    "EVALUATED_NO_SUPPORTED_OVERLAP"
                ],
                "any_supported_case": bool(call_counts["SUPPORTED_OVERLAP"] > 0),
                "any_indeterminate_case": bool(
                    call_counts["INDETERMINATE_OVERLAP"] > 0
                ),
                "any_unresolved_case": bool(call_counts["UNRESOLVED"] > 0),
                "any_evaluated_no_supported_case": bool(
                    call_counts["EVALUATED_NO_SUPPORTED_OVERLAP"] > 0
                ),
                "all_cases_noncontact_only": bool(
                    cluster_cases
                    and all(
                        row["case_call"] == "NONCONTACT_CHAIN_ONLY"
                        for row in cluster_cases
                    )
                ),
                "all_cases_resolved_no_supported": bool(
                    cluster_cases
                    and all(
                        row["case_call"]
                        in (
                            "EVALUATED_NO_SUPPORTED_OVERLAP",
                            "NONCONTACT_CHAIN_ONLY",
                        )
                        for row in cluster_cases
                    )
                ),
            }
        )
    return rows


def bootstrap_cluster_statistics(
    fixture: dict[str, Any],
    case_rows: list[dict[str, Any]],
    *,
    replicates: int = 10000,
    seed: int = 20261227,
) -> dict[str, Any]:
    case_by_pdb = {row["pdb_id"]: row for row in case_rows}
    reps = sorted(fixture["affected_reps"])
    categories = [
        "SUPPORTED_OVERLAP",
        "INDETERMINATE_OVERLAP",
        "UNRESOLVED",
        "NONCONTACT_CHAIN_ONLY",
        "EVALUATED_NO_SUPPORTED_OVERLAP",
    ]
    cluster_categories = [
        [case_by_pdb[pdb_id]["case_call"] for pdb_id in fixture["cluster_members"][rep]
         if pdb_id in fixture["review_ids"]]
        for rep in reps
    ]
    # Include only clusters with at least one review case for resampling.
    cluster_categories = [items for items in cluster_categories if items]
    n_clusters = len(cluster_categories)
    rng = np.random.default_rng(seed)
    count_samples: dict[str, list[int]] = {
        category: [] for category in categories
    }
    proportion_samples: dict[str, list[float]] = {
        category: [] for category in categories
    }
    resolved_no_support_samples: list[float] = []
    unresolved_samples: list[float] = []
    for _ in range(int(replicates)):
        picks = rng.integers(0, n_clusters, size=n_clusters)
        sampled_categories: list[str] = []
        for pick in picks:
            sampled_categories.extend(cluster_categories[int(pick)])
        total = len(sampled_categories)
        counts = Counter(sampled_categories)
        for category in categories:
            count = int(counts.get(category, 0))
            count_samples[category].append(count)
            proportion_samples[category].append(
                count / total if total else 0.0
            )
        resolved = (
            counts.get("EVALUATED_NO_SUPPORTED_OVERLAP", 0)
            + counts.get("NONCONTACT_CHAIN_ONLY", 0)
        )
        resolved_no_support_samples.append(resolved / total if total else 0.0)
        unresolved_samples.append(
            counts.get("UNRESOLVED", 0) / total if total else 0.0
        )
    observed_labels = [row["case_call"] for row in case_rows]
    observed_counts = Counter(observed_labels)
    result_categories: dict[str, Any] = {}
    for category in categories:
        count_array = np.asarray(count_samples[category], dtype=float)
        prop_array = np.asarray(proportion_samples[category], dtype=float)
        result_categories[category] = {
            "observed_count": int(observed_counts.get(category, 0)),
            "observed_proportion": (
                observed_counts.get(category, 0) / len(observed_labels)
                if observed_labels
                else 0.0
            ),
            "count_percentile_2.5": float(np.percentile(count_array, 2.5)),
            "count_percentile_97.5": float(np.percentile(count_array, 97.5)),
            "proportion_percentile_2.5": float(np.percentile(prop_array, 2.5)),
            "proportion_percentile_97.5": float(np.percentile(prop_array, 97.5)),
        }
    result_categories["RESOLVED_NO_SUPPORTED_DERIVED"] = {
        "definition": "EVALUATED_NO_SUPPORTED_OVERLAP + NONCONTACT_CHAIN_ONLY",
        "observed_count": int(
            observed_counts.get("EVALUATED_NO_SUPPORTED_OVERLAP", 0)
            + observed_counts.get("NONCONTACT_CHAIN_ONLY", 0)
        ),
        "observed_proportion": float(
            (
                observed_counts.get("EVALUATED_NO_SUPPORTED_OVERLAP", 0)
                + observed_counts.get("NONCONTACT_CHAIN_ONLY", 0)
            )
            / len(observed_labels)
            if observed_labels
            else 0.0
        ),
        "proportion_percentile_2.5": float(
            np.percentile(resolved_no_support_samples, 2.5)
        ),
        "proportion_percentile_97.5": float(
            np.percentile(resolved_no_support_samples, 97.5)
        ),
    }
    return {
        "seed": int(seed),
        "replicates": int(replicates),
        "resampling_unit": "primary_cluster_representative_from_stage2_4_partition",
        "n_affected_clusters": n_clusters,
        "n_review_cases": len(observed_labels),
        "rng": "numpy.random.default_rng",
        "categories": result_categories,
        "note": "descriptive cluster bootstrap only; no causal or population FDR claim",
    }


def derive_case_call_from_hit_calls(calls: list[str]) -> str:
    counts = Counter(calls)
    if counts["SUPPORTED_DOMAIN_POCKET_OVERLAP"] > 0:
        return "SUPPORTED_OVERLAP"
    if (
        counts["PARTIAL_DOMAIN_POCKET_OVERLAP"]
        + counts["INDETERMINATE_WEAK_DOMAIN_POCKET"]
        > 0
    ):
        return "INDETERMINATE_OVERLAP"
    if counts["UNRESOLVED_DATA"] > 0:
        return "UNRESOLVED"
    if calls and all(call == "NONCONTACT_CANDIDATE_CHAIN" for call in calls):
        return "NONCONTACT_CHAIN_ONLY"
    return "EVALUATED_NO_SUPPORTED_OVERLAP"


def aggregate_hit_calls_by_case(
    hit_contexts: list[dict[str, Any]], calls: list[str]
) -> dict[str, str]:
    by_case: dict[str, list[str]] = defaultdict(list)
    for context, call in zip(hit_contexts, calls):
        by_case[context["pdb_id"]].append(call)
    return {
        pdb_id: derive_case_call_from_hit_calls(case_calls)
        for pdb_id, case_calls in by_case.items()
    }


def control_call_summary(contexts: list[dict[str, Any]], calls: list[str]) -> dict[str, Any]:
    groups: dict[str, Any] = {}
    for group in (
        "positive_homolog",
        "nonhomolog_negative",
        "domain_matched_pocket_discordant_negative",
    ):
        indices = [
            index
            for index, context in enumerate(contexts)
            if context.get("group") == group
        ]
        if not indices:
            continue
        group_calls = [calls[index] for index in indices]
        groups[group] = {
            "n": len(indices),
            "call_counts": dict(Counter(group_calls)),
            "expected_matches": int(
                sum(
                    1
                    for index in indices
                    if calls[index]
                    == contexts[index].get("expected_primary_call")
                )
            ),
        }
    return groups


def sensitivity_call_counts_by_case(
    hit_contexts: list[dict[str, Any]],
    calls: list[str],
    primary_case_calls: dict[str, str],
) -> dict[str, Any]:
    new_case_calls = aggregate_hit_calls_by_case(hit_contexts, calls)
    changed_cases = sorted(
        pdb_id
        for pdb_id in primary_case_calls
        if new_case_calls.get(pdb_id) != primary_case_calls[pdb_id]
    )
    changed_hits = int(
        sum(
            1
            for context, call in zip(hit_contexts, calls)
            if call != context.get("call")
        )
    )
    return {
        "hit_call_counts": dict(Counter(calls)),
        "case_call_counts": dict(Counter(new_case_calls.values())),
        "n_changed_hit_calls": changed_hits,
        "n_changed_case_calls": len(changed_cases),
        "changed_case_pdb_ids": changed_cases,
    }


def compute_sensitivity_analysis(
    pre_reg: dict[str, Any],
    hit_contexts: list[dict[str, Any]],
    control_contexts: list[dict[str, Any]],
    primary_case_calls: dict[str, str],
) -> dict[str, Any]:
    sensitivity = pre_reg["pre_registered_sensitivity_analysis"]
    radii = [float(value) for value in sensitivity["radius_sensitivity_angstrom"]]
    overlap_thresholds = [
        float(value) for value in sensitivity["pocket_overlap_thresholds"]
    ]
    contact_cutoffs = [
        float(value) for value in sensitivity["contact_cutoff_sensitivity_angstrom"]
    ]
    rmsd_thresholds = [
        float(value) for value in sensitivity["ca_rmsd_sensitivity_angstrom"]
    ]
    domain_fractions = [0.50, 0.70]
    domain_min_pairs = [30, 40, 50]
    result: dict[str, Any] = {
        "note": (
            "Secondary pre-registered sensitivity diagnostics only; primary calls, "
            "Stage 2.4 partition, and frozen evidence remain authoritative."
        ),
        "primary_hit_calls": [context.get("call") for context in hit_contexts],
    }
    primary_hit_calls = [str(context.get("call")) for context in hit_contexts]
    primary_control_calls = [str(context.get("call")) for context in control_contexts]

    def sensitivity_valid(context: dict[str, Any]) -> bool:
        return bool(
            context.get("q_selection", {}).get("ok")
            and context.get("r_selection", {}).get("ok")
            and context.get("transform") is not None
            and context.get("domain_metrics")
        )

    radius_results: dict[str, Any] = {}
    for radius in radii:
        calls: list[str] = []
        for context in hit_contexts:
            if not sensitivity_valid(context):
                calls.append(str(context.get("call")))
                continue
            overlap = (context.get("overlap_by_radius") or {}).get(radius) or {}
            primary_overlap = overlap.get("primary_pocket_overlap")
            if context.get("call") == "NONCONTACT_CANDIDATE_CHAIN":
                calls.append("NONCONTACT_CANDIDATE_CHAIN")
                continue
            if primary_overlap is None:
                calls.append("UNRESOLVED_DATA")
                continue
            calls.append(
                classify_hit(
                    bool(context["domain_metrics"]["domain_structurally_supported"]),
                    float(primary_overlap),
                    query_contacts=len(context.get("q_contact_indices") or []),
                )
            )
        radius_results[f"{radius:.1f}"] = sensitivity_call_counts_by_case(
            hit_contexts, calls, primary_case_calls
        )
        radius_results[f"{radius:.1f}"]["is_primary_radius"] = bool(
            abs(radius - POCKET_RADIUS) < 1e-9
        )
    result["radius_sensitivity"] = radius_results

    overlap_results: dict[str, Any] = {}
    for threshold in overlap_thresholds:
        calls = []
        for context in hit_contexts:
            if not sensitivity_valid(context):
                calls.append(str(context.get("call")))
                continue
            if context.get("call") == "NONCONTACT_CANDIDATE_CHAIN":
                calls.append("NONCONTACT_CANDIDATE_CHAIN")
                continue
            overlap_value = context.get("primary_pocket_overlap")
            if overlap_value is None:
                calls.append("UNRESOLVED_DATA")
                continue
            calls.append(
                classify_hit(
                    bool(context["domain_metrics"]["domain_structurally_supported"]),
                    float(overlap_value),
                    query_contacts=len(context.get("q_contact_indices") or []),
                    supported_threshold=threshold,
                    partial_threshold=OVERLAP_PARTIAL,
                )
            )
        overlap_results[f"{threshold:.2f}"] = sensitivity_call_counts_by_case(
            hit_contexts, calls, primary_case_calls
        )
    result["pocket_overlap_threshold_sensitivity"] = {
        "supported_thresholds": overlap_thresholds,
        "partial_lower_threshold_fixed": OVERLAP_PARTIAL,
        "by_threshold": overlap_results,
    }

    contact_cutoff_results: dict[str, Any] = {}
    for cutoff in contact_cutoffs:
        calls = []
        for context in hit_contexts:
            if not sensitivity_valid(context):
                calls.append(str(context.get("call")))
                continue
            q_side = context["q_selection"]
            r_side = context["r_selection"]
            q_chain: PolymerChain = context["q_chain"]
            r_chain: PolymerChain = context["r_chain"]
            q_indices = contact_indices(q_side["distances"], cutoff)
            r_indices = contact_indices(r_side["distances"], cutoff)
            if len(q_indices) == 0:
                calls.append("NONCONTACT_CANDIDATE_CHAIN")
                continue
            q_coords = pocket_coords_for_indices(q_chain, q_indices)
            r_coords = pocket_coords_for_indices(r_chain, r_indices)
            if len(q_coords) == 0 or len(r_coords) == 0:
                calls.append("UNRESOLVED_DATA")
                continue
            overlap = pocket_overlap_at_radii(
                q_coords, r_coords, context["transform"], radii=[POCKET_RADIUS]
            )[POCKET_RADIUS]
            calls.append(
                classify_hit(
                    bool(context["domain_metrics"]["domain_structurally_supported"]),
                    float(overlap["primary_pocket_overlap"]),
                    query_contacts=len(q_indices),
                )
            )
        contact_cutoff_results[f"{cutoff:.1f}"] = sensitivity_call_counts_by_case(
            hit_contexts, calls, primary_case_calls
        )
    result["contact_cutoff_sensitivity"] = contact_cutoff_results

    rmsd_results: dict[str, Any] = {}
    for max_rmsd in rmsd_thresholds:
        calls = []
        for context in hit_contexts:
            if not sensitivity_valid(context):
                calls.append(str(context.get("call")))
                continue
            if context.get("call") == "NONCONTACT_CANDIDATE_CHAIN":
                calls.append("NONCONTACT_CANDIDATE_CHAIN")
                continue
            metrics = context["domain_metrics"]
            supported = bool(
                metrics["n_resolved_ca_pairs"] >= MIN_RESOLVED_PAIRS
                and metrics["alignment_fraction_resolved"]
                >= MIN_ALIGNMENT_FRACTION
                and metrics["ca_rmsd_angstrom"] is not None
                and metrics["ca_rmsd_angstrom"] <= max_rmsd
                and metrics["fraction_of_resolved_ca_pairs_within_5A"]
                is not None
                and metrics["fraction_of_resolved_ca_pairs_within_5A"]
                >= MIN_CA_WITHIN5_FRACTION
            )
            calls.append(
                classify_hit(
                    supported,
                    float(context["primary_pocket_overlap"]),
                    query_contacts=len(context.get("q_contact_indices") or []),
                )
            )
        rmsd_results[f"{max_rmsd:.1f}"] = sensitivity_call_counts_by_case(
            hit_contexts, calls, primary_case_calls
        )
    result["ca_rmsd_sensitivity"] = rmsd_results

    domain_rule_results: dict[str, Any] = {}
    for min_pairs in domain_min_pairs:
        for min_fraction in domain_fractions:
            key = f"min_pairs_{min_pairs}_min_fraction_{min_fraction:.2f}"
            calls = []
            for context in hit_contexts:
                if not sensitivity_valid(context):
                    calls.append(str(context.get("call")))
                    continue
                if context.get("call") == "NONCONTACT_CANDIDATE_CHAIN":
                    calls.append("NONCONTACT_CANDIDATE_CHAIN")
                    continue
                metrics = context["domain_metrics"]
                supported = bool(
                    metrics["n_resolved_ca_pairs"] >= min_pairs
                    and metrics["alignment_fraction_resolved"] >= min_fraction
                    and metrics["ca_rmsd_angstrom"] is not None
                    and metrics["ca_rmsd_angstrom"] <= MAX_CA_RMSD
                    and metrics["fraction_of_resolved_ca_pairs_within_5A"]
                    is not None
                    and metrics["fraction_of_resolved_ca_pairs_within_5A"]
                    >= MIN_CA_WITHIN5_FRACTION
                )
                calls.append(
                    classify_hit(
                        supported,
                        float(context["primary_pocket_overlap"]),
                        query_contacts=len(context.get("q_contact_indices") or []),
                    )
                )
            domain_rule_results[key] = sensitivity_call_counts_by_case(
                hit_contexts, calls, primary_case_calls
            )
    result["domain_rule_sensitivity"] = domain_rule_results

    def secondary_ligand_eval(
        contexts: list[dict[str, Any]], primary_calls: list[str] | None
    ) -> dict[str, Any]:
        calls: list[str] = []
        evaluated = 0
        changed_indices: list[int] = []
        for index, context in enumerate(contexts):
            base_call = str(context.get("call"))
            r_side = context.get("r_selection") or {}
            if (
                not sensitivity_valid(context)
                or not r_side.get("ok")
                or len(r_side.get("ranked_ligands", [])) < 2
                or base_call in ("UNRESOLVED_DATA", "NONCONTACT_CANDIDATE_CHAIN")
                or context.get("q_chain") is None
                or context.get("r_chain") is None
            ):
                calls.append(base_call)
                continue
            evaluated += 1
            second = r_side["ranked_ligands"][1]
            r_coords = second["pocket_coords"]
            overlap = pocket_overlap_at_radii(
                context["q_pocket_coords"],
                r_coords,
                context["transform"],
                radii=[POCKET_RADIUS],
            )[POCKET_RADIUS]
            new_call = classify_hit(
                bool(context["domain_metrics"]["domain_structurally_supported"]),
                float(overlap["primary_pocket_overlap"]),
                query_contacts=len(context.get("q_contact_indices") or []),
            )
            calls.append(new_call)
            if new_call != base_call:
                changed_indices.append(index)
        result_dict: dict[str, Any] = {
            "n_contexts_with_second_ranked_eligible_ligand_evaluated": evaluated,
            "n_contexts_changed_call": len(changed_indices),
            "changed_call_counts": dict(
                Counter(calls[index] for index in changed_indices)
            ),
            "call_counts": dict(Counter(calls)),
        }
        if primary_calls is not None:
            result_dict["primary_call_counts"] = dict(Counter(primary_calls))
        return result_dict

    result["secondary_ligand_prior_hits"] = secondary_ligand_eval(
        hit_contexts, primary_hit_calls
    )
    result["secondary_ligand_controls"] = secondary_ligand_eval(
        control_contexts, primary_control_calls
    )
    result["secondary_ligand_prior_hits"]["n_note"] = (
        "second-ranked eligible ligand on the fixed primary prior chain; "
        "candidate ligand is never substituted"
    )
    return result


EXPECTED_CASE_HIT_INSTANCES = 431


def summarize_hit_context_diagnostics(
    review_ids: set[str], hit_contexts: list[dict[str, Any]], frozen_hits: list[dict[str, Any]]
) -> dict[str, Any]:
    reasons = Counter(
        str(context.get("unresolved_reason") or "resolved")
        for context in hit_contexts
    )
    unresolved_reasons = Counter(
        str(context.get("unresolved_reason") or "unspecified_unresolved")
        for context in hit_contexts
        if context.get("call") == "UNRESOLVED_DATA"
    )
    overlaps = [
        float(context["primary_pocket_overlap"])
        for context in hit_contexts
        if safe_float(context.get("primary_pocket_overlap")) is not None
    ]
    case_ids = {context.get("pdb_id") for context in hit_contexts}
    q_selection_resolved = sum(
        bool(context.get("q_selection", {}).get("ok"))
        for context in hit_contexts
    )
    r_selection_resolved = sum(
        bool(context.get("r_selection", {}).get("ok"))
        for context in hit_contexts
    )
    domain_metrics_present = sum(
        context.get("domain_metrics") is not None for context in hit_contexts
    )
    domain_supported = sum(
        bool((context.get("domain_metrics") or {}).get("domain_structurally_supported"))
        for context in hit_contexts
    )
    transform_present = sum(
        context.get("transform") is not None for context in hit_contexts
    )
    return {
        "n_hit_instances": len(hit_contexts),
        "n_review_cases_covered": len(case_ids & review_ids),
        "n_unique_frozen_rows": len(
            {int(context["frozen_row_index"]) for context in hit_contexts}
        ),
        "n_frozen_rows": len(frozen_hits),
        "n_unique_query_hashes": len(
            {context.get("query_hash") for context in hit_contexts}
        ),
        "n_unique_reference_hashes": len(
            {context.get("reference_hash") for context in hit_contexts}
        ),
        "n_unique_prior_pdbs": len(
            {context.get("prior_pdb_id") for context in hit_contexts}
        ),
        "n_query_selection_resolved": int(q_selection_resolved),
        "n_reference_selection_resolved": int(r_selection_resolved),
        "n_domain_metrics_present": int(domain_metrics_present),
        "n_domain_structurally_supported": int(domain_supported),
        "n_transform_present": int(transform_present),
        "n_primary_overlap_present": len(overlaps),
        "min_primary_pocket_overlap": min(overlaps) if overlaps else None,
        "max_primary_pocket_overlap": max(overlaps) if overlaps else None,
        "n_noncontact_candidate_chain_hits": sum(
            context.get("call") == "NONCONTACT_CANDIDATE_CHAIN"
            for context in hit_contexts
        ),
        "n_unresolved_hit_instances": sum(
            context.get("call") == "UNRESOLVED_DATA"
            for context in hit_contexts
        ),
        "unresolved_reason_counts": dict(sorted(unresolved_reasons.items())),
        "outcome_reason_counts": dict(sorted(reasons.items())),
    }


def format_ratio_entry(entry: dict[str, Any]) -> str:
    count = int(entry.get("count", 0))
    denominator = int(entry.get("denominator", 0))
    interval = entry.get("interval_95") or {}
    if denominator <= 0:
        return f"{count}/{denominator} (NA)"
    proportion = 100.0 * count / denominator
    lower = interval.get("lower_95")
    upper = interval.get("upper_95")
    if lower is None or upper is None:
        return f"{count}/{denominator} ({proportion:.1f}%)"
    return (
        f"{count}/{denominator} ({proportion:.1f}%, 95% CP "
        f"{100.0 * float(lower):.1f}-{100.0 * float(upper):.1f}%)"
    )


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)


def build_korean_report(
    summary: dict[str, Any], summary_sha: str
) -> str:
    """Render an explicit Korean evidence report from the computed summary."""
    diag = summary["hit_context_diagnostics"]
    hit_stats = summary["primary_hit_statistics"]
    case_stats = summary["primary_case_statistics"]
    controls = summary["control_panel"]
    cluster = summary["cluster_impact"]
    claims = summary["claim_labels"]
    lines: list[str] = []
    add = lines.append
    add("# Stage 2.5 W2 — 97개 경계 사례 독립 도메인·포켓 감사 보고서")
    add("")
    add(f"- schema: `{summary['schema_id']}`")
    add(f"- 실행 상태: `{summary['audit_execution_status']}`")
    add("- 비봉인 감사: `true` (학습·봉인·도킹·추론·네트워크 변경 없음)")
    add(f"- pre-registration SHA-256: `{summary['pre_registration']['pre_registration_sha256']}`")
    add(f"- amendment 1 SHA-256: `{summary['pre_registration']['amendment_1_sha256']}`")
    add(f"- protocol v2.2 SHA-256: `{summary['pre_registration']['protocol_sha256']}`")
    add(f"- summary SHA-256: `{summary_sha}`")
    add("")
    add("## 1. 범위와 정직한 주장 경계")
    add("")
    add(
        "이 감사는 Stage 2.4 `domain_review_97.tsv`의 97개 경계 PDB 구조를 "
        "대상으로 한다. 이는 573개 전체 재생 사례나 전체 all-pairs 글로벌 "
        "상동성 완전성 주장이 아니며, frozen W3 `global_span_search.tsv`의 "
        "312개 `domain30` hit row(65 unique query hash, 266 reference sequence) "
        "밖의 참조 서열을 새로 탐색하지 않았다. 97개는 모집단 무작위 표본이 "
        "아니므로 전역 FDR을 추정하지 않는다."
    )
    add("")
    add(
        "각 사례는 사전등록된 실제 좌표 기반 규칙으로 평가했다: "
        "후보(CIF)와 prior(CIF) 양쪽에서 실제 리간드/체인을 식별하고, "
        "a) 정렬 도메인 구조 지지(`Kabsch`, 40개 이상 resolved CA, "
        "alignment fraction>=0.50, CA RMSD<=4.0 A, 5 A 내 비율>=0.60), "
        "b) 5 A 접촉 잔기 지표, c) 3.0 A 포켓 중첩(`min(q->r, r->q)` "
        "heavy-atom fraction; >=0.50 supported, 0.20-<0.50 partial)을 "
        "서로 분리해 보고한다. 충분한 실제 증거가 없으면 `UNRESOLVED_DATA`/"
        "`UNKNOWN`으로 남기며 서열 대체나 좌표 추론으로 채우지 않았다."
    )
    add("")
    add("명시적 claim labels:")
    for claim in claims:
        add(f"- `{claim}`")
    add("")
    add("## 2. 데이터·검증 불변량")
    add("")
    fs = summary["frozen_scope_verification"]
    add(f"- review cases: {fs['n_review_cases']} (expected {fs['expected_review_cases']})")
    add(f"- frozen domain30 hit rows: {fs['n_frozen_hit_rows']} (expected {fs['expected_frozen_hit_rows']})")
    add(f"- unique query hashes: {fs['n_unique_query_hashes']} (expected {fs['expected_unique_query_hashes']})")
    add(f"- unique reference sequences: {fs['n_unique_reference_hashes']} (expected {fs['expected_unique_reference_sequences']})")
    add(f"- reference target universe: {fs['n_reference_target_universe']} (expected {fs['expected_reference_target_universe']})")
    add(f"- affected primary clusters: {fs['n_affected_primary_clusters']} (expected {fs['expected_affected_primary_clusters']})")
    add(f"- primary clusters losing all members: {fs['n_losing_all_members_clusters']} (expected {fs['expected_losing_all_members_clusters']})")
    add(
        f"- case×owned-query hit instances: {diag['n_hit_instances']} "
        f"(expected {EXPECTED_CASE_HIT_INSTANCES}); "
        f"frozen row coverage {diag['n_unique_frozen_rows']}/{diag['n_frozen_rows']}; "
        f"cases covered {diag['n_review_cases_covered']}/97"
    )
    add(
        f"- MMseqs2 binary: `{summary['mmseqs']['binary_path']}` "
        f"(SHA-256 `{summary['mmseqs']['binary_sha256']}`, threads={summary['mmseqs']['threads']})"
    )
    add(
        f"- MMseqs2 rerun: query_count={summary['mmseqs']['rerun']['query_count']}, "
        f"target_count={summary['mmseqs']['rerun']['target_count']}, "
        f"frozen_pair_count={summary['mmseqs']['rerun']['frozen_pair_count']}, "
        f"matched={summary['mmseqs']['rerun']['matched_frozen_rows']}, "
        f"missing={summary['mmseqs']['rerun']['missing_pairs']}, "
        f"mismatch={summary['mmseqs']['rerun']['mismatch_pairs']}"
    )
    add("")
    add("## 3. 1차 결과 — hit row 및 97 사례")
    add("")
    add(
        "사전등록한 1차 판정 규칙(임계값 변경·조정 없음)으로 계산한 결과다. "
        "아래 비율의 괄호는 two-sided 95% Clopper-Pearson exact 구간이다."
    )
    add("")
    add("### 3.1 Hit-instance 수준 (분모 = " + str(hit_stats["n_hit_rows"]) + ")")
    add("")
    add("| Call | Count / denominator |")
    add("|---|---|")
    for call in CALLS:
        entry = hit_stats["by_call"]["categories"].get(call)
        if entry:
            add(f"| `{call}` | {format_ratio_entry(entry)} |")
    add("")
    add(
        f"- 해석 가능한 overlap 보유 hit: "
        f"{diag['n_primary_overlap_present']}/{diag['n_hit_instances']} "
        "(range "
        + (
            "NA"
            if diag.get("min_primary_pocket_overlap") is None
            else f"{float(diag['min_primary_pocket_overlap']):.3f} .. "
            f"{float(diag['max_primary_pocket_overlap']):.3f}"
        )
        + ")"
    )
    add(
        f"- 도메인 구조 지지 hit: {diag['n_domain_structurally_supported']}; "
        f"transform 보유: {diag['n_transform_present']}; "
        f"비접촉 후보 체인 hit: {diag['n_noncontact_candidate_chain_hits']}; "
        f"미해결 hit: {diag['n_unresolved_hit_instances']}"
    )
    if diag["unresolved_reason_counts"]:
        add(
            "- 미해결 사유 분포: "
            + "; ".join(
                f"`{reason}`={count}"
                for reason, count in diag["unresolved_reason_counts"].items()
            )
        )
    else:
        add("- 미해결 hit 사유: 없음 (`UNRESOLVED_DATA` 0건)")
    add("")
    add("### 3.2 97 사례 수준 (사전등록 우선순위 규칙)")
    add("")
    add("| Case call | Count / denominator |")
    add("|---|---|")
    for category in (
        "SUPPORTED_OVERLAP",
        "INDETERMINATE_OVERLAP",
        "UNRESOLVED",
        "NONCONTACT_CHAIN_ONLY",
        "EVALUATED_NO_SUPPORTED_OVERLAP",
    ):
        entry = case_stats["categories"].get(category)
        if entry:
            add(f"| `{category}` | {format_ratio_entry(entry)} |")
    derived = case_stats.get("resolved_no_supported_derived") or {}
    if derived:
        add(
            "| `RESOLVED_NO_SUPPORTED_DERIVED` | "
            f"{derived['count']}/{derived['denominator']} "
            f"(95% CP {100.0 * derived['interval_95']['lower_95']:.1f}-"
            f"{100.0 * derived['interval_95']['upper_95']:.1f}%) |"
        )
    add("")
    add(
        f"- `UNRESOLVED` 사례 수: {case_stats['raw_counts']['UNRESOLVED']}/97; "
        f"`INDETERMINATE_OVERLAP` 사례 수: {case_stats['raw_counts']['INDETERMINATE_OVERLAP']}/97"
    )
    add("- 사례별 모든 구성요소·최선/최악 포켓 중첩·접촉 회수·클러스터 흔적은 `pocket_cases.tsv`에 보존했다.")
    add("")
    add("## 4. 클러스터 영향 및 기술적 bootstrap")
    add("")
    add(
        f"- 영향받는 primary cluster: {cluster['n_affected_primary_clusters']} "
        f"(그중 전 구성원 소실: {cluster['n_losing_all_members_clusters']})"
    )
    add(
        f"- cluster 단위에서 supported 사례 보유 cluster: {cluster['n_clusters_with_any_supported_case']}; "
        f"no-supported-resolved만 있는 cluster: {cluster['n_clusters_all_resolved_no_supported']}"
    )
    add(
        f"- seed={cluster['bootstrap']['seed']}, replicates={cluster['bootstrap']['replicates']}, "
        "resampling unit=97 사례가 속한 53개 primary cluster (cluster bootstrap, 기술적 구간)."
    )
    add("")
    add("| Cluster bootstrap category | 관찰 count/비율 | 비율 2.5–97.5 percentile |")
    add("|---|---|---|")
    for category, entry in cluster["bootstrap"]["categories"].items():
        observed = entry.get("observed_count")
        observed_prop = entry.get("observed_proportion")
        prop_lo = entry.get("proportion_percentile_2.5")
        prop_hi = entry.get("proportion_percentile_97.5")
        if observed is None:
            continue
        add(
            f"| `{category}` | {observed}/97 "
            f"({100.0 * float(observed_prop):.1f}%) | "
            f"{100.0 * float(prop_lo):.1f}–{100.0 * float(prop_hi):.1f}% |"
        )
    add("")
    add(
        "bootstrap 구간은 사전등록된 97 경계 사례·53 cluster의 기술적 불확실성만 "
        "나타내며, 인과 효과나 모집단 FDR이 아니다."
    )
    add("")
    add("## 5. 사전등록 실제 통제 패널 (97 사례와 분리)")
    add("")
    add(
        f"- 통제 pair: {controls['control_pair_count']}개; 통제 PDB: {controls['control_pdb_count']}개; "
        "97 사례·mapped prior ID와 disjoint 사전등록: "
        f"disjoint_from_97={controls['pre_registered_control_pdbs_disjointness']['all_control_pdbs_disjoint_from_97']}, "
        f"disjoint_from_mapped_prior_ids="
        f"{controls['pre_registered_control_pdbs_disjointness']['all_control_pdbs_disjoint_from_mapped_prior_ids']}"
    )
    add(
        f"- gate 통과: {controls['n_gate_pass']}/{controls['control_pair_count']}; "
        f"panel gate pass = `{controls['panel_gate_pass']}`"
    )
    add("")
    for group, group_info in controls["by_group"].items():
        interval = group_info.get("gate_pass_interval") or {}
        add(
            f"- `{group}`: gate pass {group_info['successes']}/{group_info['n']} "
            f"(95% CP {100.0 * interval.get('lower_95', 0.0):.1f}-"
            f"{100.0 * interval.get('upper_95', 0.0):.1f}%); "
            f"expected exact match {group_info['expected_matches']}/{group_info['n']}; "
            "observed calls="
            + ", ".join(
                f"{key}={value}"
                for key, value in group_info["call_counts"].items()
            )
        )
    add("")
    add("| Pair | Group | query -> reference | expected | observed | expected_match | gate_pass | query chain/lig | ref chain/lig | contacts q/r | CA RMSD | overlap |")
    add("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for row in summary["control_rows"]:
        q_lig = (
            f"{row.get('query_ligand_ccd')}:{row.get('query_ligand_auth_chain')}/"
            f"{row.get('query_ligand_label_asym_id')}:{row.get('query_ligand_seqid')}"
        )
        r_lig = (
            f"{row.get('reference_ligand_ccd')}:{row.get('reference_ligand_auth_chain')}/"
            f"{row.get('reference_ligand_label_asym_id')}:{row.get('reference_ligand_seqid')}"
        )
        ca_rmsd = row.get("ca_rmsd_angstrom")
        overlap = row.get("primary_pocket_overlap")
        add(
            f"| `{row['pair_id']}` | `{row['group']}` | "
            f"{row['query_pdb']} -> {row['reference_pdb']} | "
            f"`{row['expected_primary_call']}` | `{row['observed_call']}` | "
            f"{row['expected_match']} | {row['gate_pass']} | "
            f"{row.get('query_selected_chain')}/{q_lig} | "
            f"{row.get('reference_selected_chain')}/{r_lig} | "
            f"{row.get('query_contact_residues')}/{row.get('reference_contact_residues')} | "
            f"{'NA' if ca_rmsd is None else f'{float(ca_rmsd):.3f}'} | "
            f"{'NA' if overlap is None else f'{float(overlap):.3f}'} |"
        )
    add("")
    if controls["panel_gate_pass"]:
        add("사전등록 통제 패널은 통과했다. 다만 작은 통제 수(positive 6, nonhomolog 6, HSA 1)는 일반화 한계가 있다.")
    else:
        add(
            "주의: 사전등록 통제 패널이 일부 실패했다. 사전등록 실패 정책에 따라 "
            "실패를 그대로 보고하며, 임계값을 튜닝해 통과시키지 않았다. "
            "따라서 1차 판정의 해석에는 명시적 자격 제한이 붙는다."
        )
    add("")
    add("## 6. 사전등록 민감도 분석 (2차 진단, 1차 판정 대체 없음)")
    add("")
    add(
        "모든 민감도 결과는 2차 진단이며 Stage 2.4 분할·1차 판정을 대체하지 않는다. "
        "세부 수치는 `pocket_audit_summary.json`의 `sensitivity_analysis`에 보존했다."
    )
    add("")
    add("| Analysis key | changed hit calls / changed case calls |")
    add("|---|---|")
    for key, entry in summary["sensitivity_compact"].items():
        add(
            f"| `{key}` | "
            f"{entry.get('n_changed_hit_calls', 'NA')} / "
            f"{entry.get('n_changed_case_calls', 'NA')} |"
        )
    add("")
    add("## 7. 미해결·한계·재현 정보")
    add("")
    add(
        "도메인 정렬 hit은 312개 frozen row에서 모두 재실행 검증되었지만, "
        "이는 frozen W3 검색 결과에 조건부이며 전체 possible query-target 쌍에 "
        "대한 all-pairs completeness 보장이 아니다. 실제 좌표/체인/리간드가 "
        "부족하거나 사전등록 선택·정렬 검증에 실패한 경우에는 `UNRESOLVED_DATA`/"
        "`UNKNOWN`으로 남겼다. `NO_SUPPORTED`는 생물학적 비상동성, 모든 가능한 "
        "결합 방식의 부재, 도킹 성공/실패, 또는 denominator 전체 확정을 의미하지 않는다."
    )
    add("")
    add("- 출력 파일:")
    for filename, digest in summary["output_hashes"].items():
        add(f"  - `{filename}` SHA-256 `{digest}`")
    add(f"  - `pocket_audit_summary.json` SHA-256 `{summary_sha}`")
    add(f"- 재현 명령: `python3 benchmarks/docking_search_v2/{Path(summary['reproducibility']['module']).name}`")
    add(f"- pre-registration SHA-256: `{summary['pre_registration']['pre_registration_sha256']}`")
    add(f"- pre-registration amendment 1 SHA-256: `{summary['pre_registration']['amendment_1_sha256']}`")
    add(f"- protocol SHA-256: `{summary['pre_registration']['protocol_sha256']}`")
    guard = summary["non_sealing_guard"]
    add(
        f"- 비봉인 guard: vault_sealed={guard['vault_sealed']}, "
        f"STAGE2_TRAINING_AUTHORIZED={guard['STAGE2_TRAINING_AUTHORIZED']}, "
        f"G4_STATUS={guard['G4_STATUS']}, G6_STATUS={guard['G6_STATUS']}, "
        f"locked_v1_exists={guard['locked_v1_exists']}, "
        f"claim_flags_all_false={all(not value for value in guard['claim_flags'].values())}"
    )
    add("")
    return "\n".join(lines) + "\n"


def build_sensitivity_compact(sensitivity: dict[str, Any]) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    for radius, entry in sensitivity.get("radius_sensitivity", {}).items():
        compact[f"radius_{radius}"] = {
            "n_changed_hit_calls": entry.get("n_changed_hit_calls"),
            "n_changed_case_calls": entry.get("n_changed_case_calls"),
        }
    for threshold, entry in sensitivity.get(
        "pocket_overlap_threshold_sensitivity", {}
    ).get("by_threshold", {}).items():
        compact[f"overlap_threshold_{threshold}"] = {
            "n_changed_hit_calls": entry.get("n_changed_hit_calls"),
            "n_changed_case_calls": entry.get("n_changed_case_calls"),
        }
    for cutoff, entry in sensitivity.get("contact_cutoff_sensitivity", {}).items():
        compact[f"contact_cutoff_{cutoff}"] = {
            "n_changed_hit_calls": entry.get("n_changed_hit_calls"),
            "n_changed_case_calls": entry.get("n_changed_case_calls"),
        }
    for rmsd, entry in sensitivity.get("ca_rmsd_sensitivity", {}).items():
        compact[f"ca_rmsd_{rmsd}"] = {
            "n_changed_hit_calls": entry.get("n_changed_hit_calls"),
            "n_changed_case_calls": entry.get("n_changed_case_calls"),
        }
    for key, entry in sensitivity.get("domain_rule_sensitivity", {}).items():
        compact[f"domain_{key}"] = {
            "n_changed_hit_calls": entry.get("n_changed_hit_calls"),
            "n_changed_case_calls": entry.get("n_changed_case_calls"),
        }
    secondary_hits = sensitivity.get("secondary_ligand_prior_hits", {})
    compact["secondary_ligand_prior_hits"] = {
        "n_changed_hit_calls": secondary_hits.get("n_contexts_changed_call"),
        "n_changed_case_calls": "NA",
    }
    secondary_controls = sensitivity.get("secondary_ligand_controls", {})
    compact["secondary_ligand_controls"] = {
        "n_changed_hit_calls": secondary_controls.get("n_contexts_changed_call"),
        "n_changed_case_calls": "NA",
    }
    return compact


def run_stage25_audit(
    workdir: Path = CACHE_ROOT, output_dir: Path = EVIDENCE_DIR
) -> dict[str, Any]:
    pre_reg = verify_pre_registration()
    guard = non_sealing_guard()
    if not MMSEQS_BIN.exists():
        raise AuditError(f"pinned MMseqs2 binary missing: {MMSEQS_BIN}")
    if sha256_file(MMSEQS_BIN) != MMSEQS_SHA:
        raise AuditError("pinned MMseqs2 binary hash mismatch")
    workdir.mkdir(parents=True, exist_ok=True)
    fixture = load_stage25_fixture(pre_reg)
    frozen_hits = load_frozen_hits(pre_reg, fixture)
    prior_mapping = recompute_prior_mapping(pre_reg, frozen_hits, fixture)
    frozen_by_query: dict[str, int] = Counter(
        row["query_hash"] for row in frozen_hits
    )
    expected_instances = sum(
        frozen_by_query.get(query_hash, 0)
        for pdb_id in sorted(fixture["review_ids"])
        for query_hash in fixture["owned_by_pdb"][pdb_id]
    )
    if expected_instances != EXPECTED_CASE_HIT_INSTANCES:
        raise AuditError(
            f"unexpected expected case×hit instance count: {expected_instances} "
            f"!= {EXPECTED_CASE_HIT_INSTANCES}"
        )
    rerun = run_hit_mmseqs_reruns(pre_reg, fixture, frozen_hits, workdir)
    hit_eval = evaluate_hit_instances(
        pre_reg,
        fixture,
        frozen_hits,
        prior_mapping,
        rerun,
        workdir,
        {},
    )
    hit_contexts = hit_eval["contexts"]
    if len(hit_contexts) != EXPECTED_CASE_HIT_INSTANCES:
        raise AuditError(
            f"unexpected evaluated hit instances: {len(hit_contexts)}"
        )
    controls = evaluate_controls(
        pre_reg, {}, workdir / "control_mmseqs_reruns"
    )
    control_contexts = controls["contexts"]
    hit_rows = [hit_context_to_row(context) for context in hit_contexts]
    case_rows = aggregate_case_rows(fixture, hit_contexts)
    cluster_rows = build_cluster_rows(fixture, case_rows)
    if len(case_rows) != 97:
        raise AuditError(f"expected 97 case rows, got {len(case_rows)}")
    if len(cluster_rows) != int(
        pre_reg["frozen_scope"]["expected_review_primary_clusters_affected"]
    ):
        raise AuditError("affected cluster row count mismatch")
    losing_cluster_count = sum(
        int(row["primary_cluster_loses_all_members"]) for row in cluster_rows
    )
    if losing_cluster_count != int(
        pre_reg["frozen_scope"][
            "expected_review_primary_clusters_losing_all_members"
        ]
    ):
        raise AuditError("losing-all-members cluster count mismatch")
    primary_hit_statistics = compute_hit_statistics(hit_rows)
    primary_case_statistics = compute_case_statistics(case_rows)
    bootstrap = bootstrap_cluster_statistics(
        fixture,
        case_rows,
        replicates=int(
            pre_reg["statistics"]["cluster_bootstrap"]["replicates"]
        ),
        seed=int(pre_reg["statistics"]["cluster_bootstrap"]["seed"]),
    )
    sensitivity = compute_sensitivity_analysis(
        pre_reg,
        hit_contexts,
        control_contexts,
        {row["pdb_id"]: row["case_call"] for row in case_rows},
    )
    diagnostics = summarize_hit_context_diagnostics(
        fixture["review_ids"], hit_contexts, frozen_hits
    )
    cluster_impact = {
        "n_affected_primary_clusters": len(cluster_rows),
        "n_losing_all_members_clusters": losing_cluster_count,
        "n_clusters_with_any_supported_case": sum(
            bool(row["any_supported_case"]) for row in cluster_rows
        ),
        "n_clusters_all_resolved_no_supported": sum(
            bool(row["all_cases_resolved_no_supported"]) for row in cluster_rows
        ),
        "n_clusters_with_any_unresolved_case": sum(
            bool(row["any_unresolved_case"]) for row in cluster_rows
        ),
        "bootstrap": bootstrap,
        "cluster_rows_tsv": "pocket_clusters.tsv",
    }
    control_summary = {
        "pre_registered_control_pdbs_disjointness": controls[
            "pre_registered_control_pdbs_disjointness"
        ],
        "control_pair_count": controls["control_pair_count"],
        "control_pdb_count": controls["control_pdb_count"],
        "n_gate_pass": controls["n_gate_pass"],
        "panel_gate_pass": controls["panel_gate_pass"],
        "validation_gate": controls["validation_gate"],
        "by_group": controls["by_group"],
    }
    frozen_scope_verification = {
        "n_review_cases": len(fixture["review_rows"]),
        "expected_review_cases": int(
            pre_reg["frozen_scope"]["expected_review_rows"]
        ),
        "n_frozen_hit_rows": len(frozen_hits),
        "expected_frozen_hit_rows": int(
            pre_reg["frozen_scope"]["expected_domain_hit_rows"]
        ),
        "n_unique_query_hashes": len(
            {row["query_hash"] for row in frozen_hits}
        ),
        "expected_unique_query_hashes": int(
            pre_reg["frozen_scope"]["expected_unique_query_hashes"]
        ),
        "n_unique_reference_hashes": len(
            {row["target_hash"] for row in frozen_hits}
        ),
        "expected_unique_reference_sequences": int(
            pre_reg["frozen_scope"]["expected_unique_reference_sequences"]
        ),
        "n_reference_target_universe": len(fixture["target_sequences"]),
        "expected_reference_target_universe": int(
            pre_reg["frozen_scope"]["expected_reference_target_universe"]
        ),
        "n_owned_query_hashes": len(fixture["all_owned_hashes"]),
        "n_affected_primary_clusters": len(cluster_rows),
        "expected_affected_primary_clusters": int(
            pre_reg["frozen_scope"][
                "expected_review_primary_clusters_affected"
            ]
        ),
        "n_losing_all_members_clusters": losing_cluster_count,
        "expected_losing_all_members_clusters": int(
            pre_reg["frozen_scope"][
                "expected_review_primary_clusters_losing_all_members"
            ]
        ),
        "n_mapped_reference_sequences": len(
            prior_mapping["ref_to_prior_ids"]
        ),
        "n_unique_lexfirst_prior_pdbs": len(prior_mapping["unique_lexfirst"]),
        "prior_selection_plan_sha256": prior_mapping["plan_sha256"],
        "prior_cif_provenance_sha256": prior_mapping["provenance_sha256"],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    output_hashes: dict[str, str] = {}
    for filename, rows, fieldnames in (
        ("pocket_hits.tsv", hit_rows, list(HIT_ROW_FIELDS)),
        ("pocket_cases.tsv", case_rows, list(case_rows[0].keys())),
        ("pocket_controls.tsv", controls["rows"], list(controls["rows"][0].keys())),
        ("pocket_clusters.tsv", cluster_rows, list(cluster_rows[0].keys())),
    ):
        path = output_dir / filename
        write_tsv(path, rows, fieldnames)
        output_hashes[filename] = sha256_file(path)
    summary: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "generated_at_utc": utc_now(),
        "audit_execution_status": "COMPLETE",
        "pre_registration": {
            "pre_registration_path": str(PRE_REG_PATH),
            "pre_registration_sha256": EXPECTED_PRE_REG_SHA,
            "amendment_1_path": str(AMENDMENT_PATH),
            "amendment_1_sha256": EXPECTED_AMENDMENT_SHA,
            "protocol_path": str(PROTOCOL_PATH),
            "protocol_sha256": EXPECTED_PROTOCOL_SHA,
            "preregistered_before_borderline_structural_pocket_metrics": bool(
                pre_reg.get("preregistered_before_borderline_structural_pocket_metrics")
            ),
        },
        "scope": pre_reg["scope_and_claim_boundaries"],
        "claim_labels": [
            "conditional_on_frozen_W3_domain30_hits",
            "conditional_on_preregistered_actual_coordinate_structural_pocket_rules",
            "not_all_pairs_global_pairwise_search_completeness",
            "not_biological_nonhomology_certification",
            "not_denominator_wide_fdr_or_docking_prediction",
            "research_audit_only_non_sealing_stage2_training_unauthorized",
        ],
        "frozen_scope_verification": frozen_scope_verification,
        "hit_context_diagnostics": diagnostics,
        "primary_hit_statistics": primary_hit_statistics,
        "primary_case_statistics": primary_case_statistics,
        "control_panel": control_summary,
        "control_rows": controls["rows"],
        "cluster_impact": cluster_impact,
        "case_results": case_rows,
        "cluster_results": cluster_rows,
        "sensitivity_analysis": sensitivity,
        "sensitivity_compact": build_sensitivity_compact(sensitivity),
        "mmseqs": {
            "binary_path": str(MMSEQS_BIN),
            "binary_sha256": MMSEQS_SHA,
            "threads": MMSEQS_THREADS,
            "rerun": {key: value for key, value in rerun["meta"].items()},
        },
        "reproducibility": {
            "module": str(Path(__file__).resolve()),
            "module_sha256": sha256_file(__file__),
            "command": f"python3 benchmarks/docking_search_v2/{Path(__file__).name}",
            "output_directory": str(output_dir),
            "large_cache_workdir": str(workdir),
        },
        "output_hashes": output_hashes,
        "non_sealing_guard": guard,
        "limitations": [
            "Conditional on frozen W3 domain30 hit set (312 rows), not an all-pairs global pairwise completeness audit.",
            "97 domain_review cases are a boundary-selected set, not a random population sample; no population FDR.",
            "Small pre-registered control panel (6 positive, 6 nonhomolog negative, 1 HSA discordant) limits generalization.",
            "NO_SUPPORTED is not proof of biological non-homology or absence of alternate binding modes.",
            "Actual coordinates and preregistered chain/ligand objective selection define the conditional evidence; missing/unresolved components remain UNRESOLVED_DATA/UNKNOWN.",
            "No sealing, training, model inference, docking, affinity prediction, network cache mutation, or historical evidence modification.",
        ],
    }
    summary_path = output_dir / "pocket_audit_summary.json"
    write_json(summary_path, summary)
    if summary_path.stat().st_size >= 2 * 1024 * 1024:
        raise AuditError(
            f"committed summary JSON exceeds 2 MiB: {summary_path.stat().st_size}"
        )
    summary_sha = sha256_file(summary_path)
    report_text = build_korean_report(summary, summary_sha)
    write_text_atomic(output_dir / "REPORT.ko.md", report_text)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Stage 2.5 W2 independent actual-coordinate structural/pocket audit "
            "for the 97 frozen domain_review_97 cases"
        )
    )
    parser.add_argument(
        "--workdir",
        type=Path,
        default=CACHE_ROOT,
        help="writable cache/work directory for MMseqs2 reruns",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=EVIDENCE_DIR,
        help="owned committed evidence output directory",
    )
    args = parser.parse_args(argv)
    summary = run_stage25_audit(args.workdir, args.output_dir)
    print(
        json.dumps(
            {
                "schema_id": summary["schema_id"],
                "audit_execution_status": summary["audit_execution_status"],
                "n_hit_instances": summary["hit_context_diagnostics"]["n_hit_instances"],
                "n_cases": summary["frozen_scope_verification"]["n_review_cases"],
                "n_unresolved_hits": summary["hit_context_diagnostics"][
                    "n_unresolved_hit_instances"
                ],
                "primary_case_counts": summary["primary_case_statistics"]["raw_counts"],
                "control_panel_gate_pass": summary["control_panel"]["panel_gate_pass"],
                "output_dir": str(args.output_dir),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
