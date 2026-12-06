"""Offline final-scoring policies for the ScoreRep diagnostic.

This module does not touch the evaluator, pose generation, refinement, or the
native engine. It consumes the O1 pre-cluster ledger and reproduces the final
sort -> RMSD clustering -> Top-K contract.
"""
from __future__ import annotations
import math
from collections.abc import Callable, Mapping, Sequence

SCORING_POLICY_VERSION = "betelgeuze.scoring_policy/1.0.0"
SCOREREP_REPULSION_COEFFICIENT = 0.5
SCOREREP_SAT_TAU_KCAL_PER_MOL = 150.0


def score_legacy(row: Mapping[str, object]) -> float:
    energy = row.get("energy_kcal_per_mol")
    if energy is None:
        raise ValueError("candidate has no accepted energy")
    value = float(energy)
    if not math.isfinite(value):
        raise ValueError("candidate energy is non-finite")
    return value


def score_rep(row: Mapping[str, object], coefficient: float = SCOREREP_REPULSION_COEFFICIENT) -> float:
    terms = row.get("energy_terms")
    if not isinstance(terms, Mapping):
        raise ValueError("candidate has no energy_terms")
    try:
        rep = float(terms["lj_repulsion"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("candidate has no finite lj_repulsion") from exc
    if not math.isfinite(rep):
        raise ValueError("candidate lj_repulsion is non-finite")
    return score_legacy(row) + coefficient * rep


def _rmsd(a: Sequence[Sequence[float]], b: Sequence[Sequence[float]]) -> float:
    if len(a) != len(b) or not a:
        raise ValueError("coordinate shapes differ")
    total = 0.0
    for left, right in zip(a, b):
        if len(left) != 3 or len(right) != 3:
            raise ValueError("coordinate row must have three components")
        total += sum((float(left[i]) - float(right[i])) ** 2 for i in range(3))
    return math.sqrt(total / len(a))



def score_rep_sat(row: Mapping[str, object]) -> float:
    """ScoreRepSat: E_total - E_rep + tau*log1p(E_rep/tau), tau=150."""
    import math as _math

    energy = row.get("energy_kcal_per_mol")
    terms = row.get("energy_terms")
    if not isinstance(terms, Mapping):
        raise ValueError("energy_terms are required for ScoreRepSat")
    rep = float(terms["lj_repulsion"])
    if not _math.isfinite(rep) or rep < 0.0:
        raise ValueError("invalid LJ repulsion")
    tau = SCOREREP_SAT_TAU_KCAL_PER_MOL
    transformed = tau * _math.log1p(rep / tau)
    base = float(terms["shape"]) - float(terms["lj_attraction"]) + float(terms["coulomb"])
    if energy is not None and _math.isfinite(float(energy)):
        if abs((base + rep) - float(energy)) > 1e-6 * (1.0 + abs(float(energy))):
            raise ValueError("energy term sum is inconsistent with total energy")
    score = base + transformed
    if not _math.isfinite(score):
        raise ValueError("non-finite ScoreRepSat")
    return score

def select_physically_valid(rows: Sequence[Mapping[str, object]]) -> list[Mapping[str, object]]:
    eligible = []
    for row in rows:
        value = row.get("physically_valid")
        if value is True:
            eligible.append(row)
        elif value is False:
            continue
        else:
            raise ValueError("physically_valid is required for ranking")
    return eligible


def rank_candidates(
    rows: Sequence[Mapping[str, object]],
    score: Callable[[Mapping[str, object]], float],
    *,
    cluster_rmsd_angstrom: float,
    top_k: int,
    require_physically_valid: bool = True,
) -> dict[str, object]:
    if require_physically_valid:
        rows = select_physically_valid(rows)
    scored = []
    for row in rows:
        energy = row.get("energy_kcal_per_mol")
        if energy is None:
            continue
        scored.append((score(row), int(row["slot_index"]), row))
    scored.sort(key=lambda item: (item[0], item[1]))
    representatives: list[dict[str, object]] = []
    members: list[dict[str, object]] = []
    for value, slot_index, row in scored:
        raw_coordinates = row.get("coordinates_angstrom")
        if isinstance(raw_coordinates, (str, bytes)) or raw_coordinates is None:
            raise ValueError("candidate coordinates are invalid")
        coordinates = [[float(c) for c in atom] for atom in raw_coordinates]
        best = None
        best_rmsd = float("inf")
        for rep in representatives:
            distance = _rmsd(coordinates, rep["row"]["coordinates_angstrom"])
            if distance < best_rmsd:
                best, best_rmsd = rep, distance
        if best is not None and best_rmsd < cluster_rmsd_angstrom:
            best["members"].append(slot_index)
            members.append({"slot_index": slot_index, "representative_slot_index": best["row"]["slot_index"], "rmsd": best_rmsd, "score": value})
        else:
            representatives.append({"row": row, "score": value, "members": []})
    selected = representatives[:top_k]
    return {
        "eligible_count": len(rows),
        "policy_version": SCORING_POLICY_VERSION,
        "representatives": [{"slot_index": int(r["row"]["slot_index"]), "score": r["score"], "member_slots": r["members"]} for r in representatives],
        "top_k": [int(r["row"]["slot_index"]) for r in selected],
        "members": members,
        "scored_count": len(scored),
    }
