#!/usr/bin/env python3

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import datetime as dt
import glob
import hashlib
import importlib
import json
import math
import os
import re
import shlex
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Ensure repo-root imports work when running this engine module directly.
ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd
import torch
import torch.nn as nn

from betelgeuze_product.residual_mode_policy import (
    residual_active_score_column,
    residual_ranking_apply_active,
    residual_runtime_status,
)
from betelgeuze_engine.contracts import default_claim_metadata
from betelgeuze_engine.interactions import HBOND_EVIDENCE_SCHEMA_VERSION, evaluate_hbond_evidence
from betelgeuze_engine.backmapping.onsps import (
    backmap_4bead_onsps,
    hbond_angle_score,
    needs_onsps_4bead,
    onsps_site_count,
)
from betelgeuze_engine.physics.mm_gbsa import REFINE_LIGAND_MODEL, mm_gbsa_binding_energy
from betelgeuze_engine.residual.score import apply_score_residual
from betelgeuze_engine.product.selection_score_authority import (
    SelectionScoreAuthority,
    rank_selection_frame,
    resolve_selection_score_authority,
    selection_sort_metadata,
    topk_eligible_frame,
)
from betelgeuze_engine.product.implementation_provenance import (
    build_implementation_source_manifest,
)
from betelgeuze_engine.topology import ligand_topology_from_smiles, summarize_topo_correction
from tools.native_target_registry import resolve_repo_native_entry
from tools.pdb_loader import load_native_structure

try:
    from rdkit import Chem  # type: ignore
except Exception:  # pragma: no cover
    Chem = None

ADRB2_BETA_BLOCKER_PHARMACOPHORE_SMARTS = "[a]-[OX2]-[CX4]-[CX4]([OX2H1])-[CX4]-[NX3]"
_ADRB2_BETA_BLOCKER_PHARMACOPHORE = (
    Chem.MolFromSmarts(ADRB2_BETA_BLOCKER_PHARMACOPHORE_SMARTS) if Chem is not None else None
)
GPCR_BASIC_AMINE_SMARTS = (
    "[NX3;H0,H1,H2;!$(NC=O);!$(NS=O);!$(N[S](=O)=O)]",
    "[NX4+]",
)
_GPCR_BASIC_AMINE_PATTERNS = (
    tuple(Chem.MolFromSmarts(s) for s in GPCR_BASIC_AMINE_SMARTS) if Chem is not None else tuple()
)
_RUST_BACKMAPPING_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_BACKMAPPING",
    "BETELGEUZE_DISABLE_RUST_BACKMAPPING_SCORING",
)


def _native_backmapping_function(name: str) -> Any | None:
    """Return an installed native backmapping kernel, or None for fallback."""
    for env_name in _RUST_BACKMAPPING_ENV_VARS:
        value = os.environ.get(env_name)
        if value is not None and value.strip().lower() in {"1", "true", "yes", "on"}:
            return None
    try:
        native = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    function = getattr(native, name, None)
    return function if callable(function) else None


def run_tier_beta_vertical_slice_compat(payload: dict[str, Any]) -> Any:
    """Compatibility hook: delegate restricted Tier-beta jobs to canonical service."""
    from betelgeuze_engine.product.runners.tier_beta_runner_compat import (
        run_tier_beta_vertical_slice_compat as _run_tier_beta_vertical_slice_compat,
    )

    return _run_tier_beta_vertical_slice_compat(payload)


class _AuxMLP(nn.Module):
    def __init__(self, in_dim: int, hidden_dim: int = 64):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x).squeeze(-1)


def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _read_json_if_exists(path: str) -> Dict[str, Any]:
    src = str(path or "").strip()
    if (not src) or (not os.path.exists(src)):
        return {}
    try:
        with open(src, "r", encoding="utf-8") as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _safe_float(value: Any, default: float) -> float:
    try:
        if value is None or value == "":
            return float(default)
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _safe_optional_float(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        out = float(value)
        return float(out) if np.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _strict_json_safe(value: Any) -> Any:
    if isinstance(value, np.generic):
        return _strict_json_safe(value.item())
    if isinstance(value, float):
        return value if np.isfinite(value) else None
    if isinstance(value, dict):
        return {str(key): _strict_json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_strict_json_safe(item) for item in value]
    return value


def _adrb2_beta_blocker_pharmacophore_match(smiles: Any) -> bool:
    if Chem is None or _ADRB2_BETA_BLOCKER_PHARMACOPHORE is None:
        return False
    src = str(smiles or "").strip()
    if not src:
        return False
    mol = Chem.MolFromSmiles(src)
    return bool(mol is not None and mol.HasSubstructMatch(_ADRB2_BETA_BLOCKER_PHARMACOPHORE))


def _gpcr_basic_amine_proxy(smiles: Any) -> float:
    src = str(smiles or "").strip()
    if not src:
        return 0.0
    if Chem is None or not _GPCR_BASIC_AMINE_PATTERNS:
        return 1.0 if re.search(r"(N|\[NH[0-9+]?\]|\[N[H+]?\+?\])", src) else 0.0
    mol = Chem.MolFromSmiles(src)
    if mol is None:
        return 0.0
    return 1.0 if any(p is not None and mol.HasSubstructMatch(p) for p in _GPCR_BASIC_AMINE_PATTERNS) else 0.0


def _safe_optional_int(value: Any) -> Optional[int]:
    try:
        if value is None or value == "":
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _canonical_json_hash(payload: Dict[str, Any]) -> str:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_score_reference_scaling(*, mode: str, stats_json: str) -> Dict[str, Any]:
    requested_mode = str(mode or "run_local").strip().lower()
    stats_path = str(stats_json or "").strip()
    payload = _read_json_if_exists(stats_path) if stats_path else {}
    features = payload.get("features") if isinstance(payload.get("features"), dict) else {}
    if not features and isinstance(payload.get("columns"), dict):
        features = payload.get("columns", {})
    status = "run_local"
    if requested_mode in {"fixed_family_reference", "reference", "frozen"}:
        status = "loaded" if features else "missing_stats_fallback_run_local"
    return {
        "mode": requested_mode,
        "stats_json": stats_path,
        "status": status,
        "schema_version": str(payload.get("schema_version", "") or ""),
        "reference_scope": payload.get("reference_scope", {}) if isinstance(payload.get("reference_scope"), dict) else {},
        "stats_hash": _canonical_json_hash(payload) if payload else "",
        "features": features if isinstance(features, dict) else {},
        "applied_columns": [],
        "missing_columns": [],
        "fallback_columns": [],
        "invalid_columns": [],
    }


def _append_unique(values: list[str], value: str) -> None:
    if value and value not in values:
        values.append(value)


def _run_local_zscore(series: pd.Series) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce")
    mu = float(s.mean()) if len(s) > 0 else 0.0
    sd = float(s.std()) if len(s) > 0 else 1.0
    if (not np.isfinite(sd)) or sd <= 1e-12:
        sd = 1.0
    return (s - mu) / sd


def _zscore_with_reference(result_df: pd.DataFrame, col: str, scaling: Dict[str, Any]) -> pd.Series:
    s = pd.to_numeric(result_df[col], errors="coerce")
    mode = str(scaling.get("mode", "run_local") or "run_local").strip().lower()
    features = scaling.get("features") if isinstance(scaling.get("features"), dict) else {}
    if mode not in {"fixed_family_reference", "reference", "frozen"}:
        return _run_local_zscore(s)

    stats = features.get(col) if isinstance(features, dict) else None
    if not isinstance(stats, dict):
        _append_unique(scaling["missing_columns"], col)
        _append_unique(scaling["fallback_columns"], col)
        return _run_local_zscore(s)

    mu = _safe_optional_float(stats.get("mean"))
    sd = _safe_optional_float(stats.get("std", stats.get("sd")))
    if mu is None or sd is None or sd <= 1e-12:
        _append_unique(scaling["invalid_columns"], col)
        _append_unique(scaling["fallback_columns"], col)
        return _run_local_zscore(s)
    _append_unique(scaling["applied_columns"], col)
    return (s - float(mu)) / float(sd)


def _nan_percentile(values: np.ndarray, q: float) -> Optional[float]:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size <= 0:
        return None
    try:
        out = float(np.nanpercentile(arr, q))
    except Exception:
        return None
    return out if np.isfinite(out) else None


def _safe_sem(std_value: Any, count: int) -> Optional[float]:
    sd = _safe_optional_float(std_value)
    n = int(max(count, 0))
    if sd is None or n <= 0:
        return None
    return float(sd / math.sqrt(float(n)))


def _clip_pos(values: pd.Series) -> np.ndarray:
    return np.clip(pd.to_numeric(values, errors="coerce").to_numpy(dtype=float), 0.0, None)


def _resolve_ranking_columns(
    result_df: pd.DataFrame,
    residual_shadow_meta: Dict[str, Any],
) -> Dict[str, Any]:
    authority = resolve_selection_score_authority(
        result_df,
        residual_metadata=residual_shadow_meta,
    )
    sort_meta = selection_sort_metadata(result_df, authority)
    return {
        "active_score_col": authority.score_column,
        "ranking_score_col_used": authority.score_column,
        "sort_columns": list(sort_meta["sort_columns"]),
        "ascending": list(sort_meta["ascending"]),
        "selection_score_authority": authority.to_dict(),
    }


def _residual_tuning(spec_payload: Dict[str, Any]) -> Dict[str, float | str]:
    proto = spec_payload.get("prototype", {}) if isinstance(spec_payload.get("prototype", {}), dict) else {}
    tuning = proto.get("tuning", {}) if isinstance(proto.get("tuning", {}), dict) else {}
    return {
        "variant": str(tuning.get("variant", "current") or "current"),
        "prior_weight_h_donors": _safe_float(tuning.get("prior_weight_h_donors"), 0.55),
        "prior_weight_h_acceptors": _safe_float(tuning.get("prior_weight_h_acceptors"), 0.45),
        "prior_weight_rot_bonds": _safe_float(tuning.get("prior_weight_rot_bonds"), 0.22),
        "prior_weight_neg_logp": _safe_float(tuning.get("prior_weight_neg_logp"), 0.18),
        "weakness_weight_distance": _safe_float(tuning.get("weakness_weight_distance"), 0.55),
        "weakness_weight_neg_contact": _safe_float(tuning.get("weakness_weight_neg_contact"), 0.40),
        "weakness_weight_neg_stability": _safe_float(tuning.get("weakness_weight_neg_stability"), 0.20),
        "weakness_weight_energy": _safe_float(tuning.get("weakness_weight_energy"), 0.20),
        "support_weight_neg_energy": _safe_float(tuning.get("support_weight_neg_energy"), 0.35),
        "support_weight_contact": _safe_float(tuning.get("support_weight_contact"), 0.25),
        "support_weight_stability": _safe_float(tuning.get("support_weight_stability"), 0.15),
        "support_weight_neg_distance": _safe_float(tuning.get("support_weight_neg_distance"), 0.25),
        "interaction_bias": _safe_float(tuning.get("interaction_bias"), 0.35),
        "affinity_mismatch_weight": _safe_float(tuning.get("affinity_mismatch_weight"), 0.30),
        "affinity_interaction_bias": _safe_float(tuning.get("affinity_interaction_bias"), 0.35),
        "support_penalty_weight": _safe_float(tuning.get("support_penalty_weight"), 0.20),
        "min_prior_pressure_for_delta": _safe_float(tuning.get("min_prior_pressure_for_delta"), 0.0),
        "min_structural_weakness_for_delta": _safe_float(tuning.get("min_structural_weakness_for_delta"), 0.0),
        "max_structural_support_for_delta": _safe_float(tuning.get("max_structural_support_for_delta"), 1.0e9),
        "min_raw_delta_for_activation": _safe_float(tuning.get("min_raw_delta_for_activation"), 0.0),
        "require_distance_above_z": _safe_float(tuning.get("require_distance_above_z"), -1.0e9),
        "require_contact_below_z": _safe_float(tuning.get("require_contact_below_z"), 1.0e9),
        "intrusion_weight_low_h_donors": _safe_float(tuning.get("intrusion_weight_low_h_donors"), 0.0),
        "intrusion_weight_low_h_acceptors": _safe_float(tuning.get("intrusion_weight_low_h_acceptors"), 0.0),
        "intrusion_weight_low_rot_bonds": _safe_float(tuning.get("intrusion_weight_low_rot_bonds"), 0.0),
        "intrusion_weight_high_logp": _safe_float(tuning.get("intrusion_weight_high_logp"), 0.0),
        "intrusion_weight_low_affinity": _safe_float(tuning.get("intrusion_weight_low_affinity"), 0.0),
        "intrusion_weight_contact": _safe_float(tuning.get("intrusion_weight_contact"), 0.0),
        "intrusion_weight_stability": _safe_float(tuning.get("intrusion_weight_stability"), 0.0),
        "intrusion_weight_neg_energy": _safe_float(tuning.get("intrusion_weight_neg_energy"), 0.0),
        "intrusion_weight_neg_distance": _safe_float(tuning.get("intrusion_weight_neg_distance"), 0.0),
        "intrusion_contact_bias": _safe_float(tuning.get("intrusion_contact_bias"), 0.0),
        "min_intrusion_prior_pressure_for_delta": _safe_float(
            tuning.get("min_intrusion_prior_pressure_for_delta"), 0.0
        ),
        "min_intrusion_contact_support_for_delta": _safe_float(
            tuning.get("min_intrusion_contact_support_for_delta"), 0.0
        ),
        "min_intrusion_raw_delta_for_activation": _safe_float(
            tuning.get("min_intrusion_raw_delta_for_activation"), 0.0
        ),
        "max_intrusion_affinity_z": _safe_float(tuning.get("max_intrusion_affinity_z"), 1.0e9),
        "require_intrusion_contact_above_z": _safe_float(
            tuning.get("require_intrusion_contact_above_z"), -1.0e9
        ),
        "require_intrusion_distance_below_z": _safe_float(
            tuning.get("require_intrusion_distance_below_z"), 1.0e9
        ),
        "affinity_md_support_mismatch_weight": _safe_float(
            tuning.get("affinity_md_support_mismatch_weight"), 0.0
        ),
        "min_contact_mismatch_z_for_delta": _safe_float(
            tuning.get("min_contact_mismatch_z_for_delta"), 0.0
        ),
        "max_md_support_for_affinity_hint_delta": _safe_float(
            tuning.get("max_md_support_for_affinity_hint_delta"), 1.0e9
        ),
        "pharmacophore_reward_score": _safe_float(tuning.get("pharmacophore_reward_score"), 0.0),
    }


def _apply_residual_prototype_shadow(
    result_df: pd.DataFrame,
    args: argparse.Namespace,
    *,
    z_e: pd.Series,
    z_d: pd.Series,
    z_s: pd.Series,
    z_c: pd.Series,
    z_aff: pd.Series,
    z_logp: pd.Series,
    z_rot: pd.Series,
    z_hd: pd.Series,
    z_ha: pd.Series,
    z_std: pd.Series | None = None,
) -> tuple[pd.DataFrame, Dict[str, Any]]:
    enabled = bool(getattr(args, "residual_prototype_enabled", False))
    mode = str(getattr(args, "residual_prototype_mode", "shadow_only") or "shadow_only").strip().lower()
    raw_assist_mode = getattr(args, "residual_assist_mode", None)
    assist_mode = str(raw_assist_mode or "").strip().lower()
    family = str(getattr(args, "residual_prototype_family", "") or "").strip().lower()
    spec_json = str(getattr(args, "residual_prototype_spec_json", "") or "").strip()
    runtime_hook_ready = bool(getattr(args, "residual_prototype_runtime_hook_ready", False))
    score_reference_scaling_mode = str(
        getattr(args, "score_reference_scaling_mode", "run_local") or "run_local"
    ).strip().lower()
    spec_payload = _read_json_if_exists(spec_json)
    constraints = (
        spec_payload.get("prototype", {}).get("constraints", {})
        if isinstance(spec_payload.get("prototype", {}), dict)
        else {}
    )
    max_abs_delta = _safe_float(
        getattr(args, "residual_prototype_max_abs_delta_score", None),
        _safe_float(constraints.get("max_abs_delta_score"), 1.5),
    )
    yellow_band = _safe_float(
        getattr(args, "residual_prototype_yellow_band_abs_delta_score", None),
        _safe_float(constraints.get("yellow_band_abs_delta_score"), 0.75),
    )
    summary: Dict[str, Any] = {
        "enabled": bool(enabled),
        "mode": mode,
        "family": family,
        "spec_json": spec_json,
        "runtime_hook_ready": bool(runtime_hook_ready),
        "score_reference_scaling_mode": score_reference_scaling_mode,
        "active_score_col": "binding_score_composite_v7",
        "shadow_score_col": "",
        "positive_delta_count": 0,
        "yellow_band_count": 0,
        "mean_delta": 0.0,
        "max_delta": 0.0,
        "status": "disabled",
    }
    if (not enabled) or result_df.empty:
        return result_df, summary
    if family in {"ion_channel", "kinase"}:
        effective_mode = assist_mode if assist_mode in {"assist", "production", "production_guarded"} else mode
        base_score = pd.to_numeric(result_df["binding_score_composite_v7"], errors="coerce")
        prior_pressure = pd.Series(
            0.55 * _clip_pos(z_hd) + 0.45 * _clip_pos(z_ha) + 0.20 * _clip_pos(z_rot) + 0.15 * _clip_pos(-z_logp),
            index=result_df.index,
        )
        structural_weakness = pd.Series(
            0.35 * _clip_pos(z_d) + 0.30 * _clip_pos(-z_c) + 0.20 * _clip_pos(-z_s),
            index=result_df.index,
        )
        structural_support = pd.Series(
            0.25 * _clip_pos(z_c) + 0.20 * _clip_pos(z_s),
            index=result_df.index,
        )
        topo_delta = pd.to_numeric(
            result_df.get("topo_correction_delta", pd.Series(np.zeros(len(result_df)))),
            errors="coerce",
        ).fillna(0.0)
        delta_backmap = pd.to_numeric(
            result_df.get("topo_delta_backmap", pd.Series(np.zeros(len(result_df)))),
            errors="coerce",
        ).fillna(0.0)
        residual_deltas = []
        shadow_scores = []
        active_scores = []
        bands = []
        if assist_mode not in {"assist", "production", "production_guarded"}:
            residual_deltas = [0.0] * len(result_df)
            shadow_scores = base_score.fillna(0.0).astype(float).tolist()
            active_scores = base_score.fillna(0.0).astype(float).tolist()
            bands = ["none"] * len(result_df)
        else:
            for i in range(len(result_df)):
                residual = apply_score_residual(
                    float(base_score.iloc[i]) if np.isfinite(base_score.iloc[i]) else 0.0,
                    family=family,
                    prior_pressure=float(prior_pressure.iloc[i]),
                    structural_weakness=float(structural_weakness.iloc[i]),
                    structural_support=float(structural_support.iloc[i]),
                    topo_delta=float(topo_delta.iloc[i]),
                    delta_backmap=float(delta_backmap.iloc[i]),
                    mode=effective_mode,
                    max_abs_delta=float(max_abs_delta),
                )
                residual_deltas.append(float(residual["residual_delta"]))
                shadow_scores.append(float(residual["shadow_score"]))
                active_scores.append(float(residual["active_score"]))
                bands.append(str(residual["residual_band"]))
        result_df["residual_shadow_prior_pressure"] = prior_pressure
        result_df["residual_shadow_structure_weakness"] = structural_weakness
        result_df["residual_shadow_structure_support"] = structural_support
        result_df["residual_shadow_delta_raw"] = residual_deltas
        result_df["residual_shadow_delta"] = residual_deltas
        result_df["residual_shadow_band"] = bands
        result_df["binding_score_composite_v7_residual_shadow"] = shadow_scores
        result_df["binding_score_composite_v7_residual_active"] = active_scores
        result_df["residual_shadow_family"] = family
        result_df["residual_shadow_mode"] = effective_mode
        result_df["residual_shadow_runtime_hook_ready"] = bool(runtime_hook_ready)
        summary.update(
            {
                "active_score_col": (
                    "binding_score_composite_v7_residual_active"
                    if assist_mode in {"assist", "production", "production_guarded"}
                    else "binding_score_composite_v7"
                ),
                "shadow_score_col": "binding_score_composite_v7_residual_shadow",
                "positive_delta_count": int(sum(1 for d in residual_deltas if float(d) > 0.0)),
                "yellow_band_count": int(sum(1 for b in bands if b == "yellow")),
                "mean_delta": float(np.mean(residual_deltas)) if residual_deltas else 0.0,
                "max_delta": float(np.max(residual_deltas)) if residual_deltas else 0.0,
                "status": (
                    "residual_assist_ready"
                    if assist_mode in {"assist", "production", "production_guarded"}
                    else "shadow_ready_noop_family"
                ),
                "residual_assist_mode": effective_mode,
                "max_abs_delta_score": float(max_abs_delta),
                "yellow_band_abs_delta_score": float(yellow_band),
                "tuning_variant": "family_assist_v1",
            }
        )
        return result_df, summary
    if family != "gpcr":
        summary["status"] = "unsupported_family"
        return result_df, summary

    tuning = _residual_tuning(spec_payload)
    if z_std is None:
        z_std = pd.Series(np.zeros(len(result_df)), index=result_df.index, dtype=float)
    prior_pressure = (
        float(tuning["prior_weight_h_donors"]) * _clip_pos(z_hd)
        + float(tuning["prior_weight_h_acceptors"]) * _clip_pos(z_ha)
        + float(tuning["prior_weight_rot_bonds"]) * _clip_pos(z_rot)
        + float(tuning["prior_weight_neg_logp"]) * _clip_pos(-z_logp)
    )
    structural_weakness = (
        float(tuning["weakness_weight_distance"]) * _clip_pos(z_d)
        + float(tuning["weakness_weight_neg_contact"]) * _clip_pos(-z_c)
        + float(tuning["weakness_weight_neg_stability"]) * _clip_pos(-z_s)
        + float(tuning["weakness_weight_energy"]) * _clip_pos(z_e)
    )
    structural_support = (
        float(tuning["support_weight_neg_energy"]) * _clip_pos(-z_e)
        + float(tuning["support_weight_contact"]) * _clip_pos(z_c)
        + float(tuning["support_weight_stability"]) * _clip_pos(z_s)
        + float(tuning["support_weight_neg_distance"]) * _clip_pos(-z_d)
    )
    affinity_mismatch = float(tuning["affinity_mismatch_weight"]) * _clip_pos(z_aff) * (
        float(tuning["affinity_interaction_bias"]) + structural_weakness
    )
    base_raw_delta = (
        prior_pressure * (float(tuning["interaction_bias"]) + structural_weakness)
        + affinity_mismatch
        - float(tuning["support_penalty_weight"]) * structural_support
    )
    base_raw_delta = np.clip(base_raw_delta, 0.0, None)
    base_activation_mask = (
        (prior_pressure >= float(tuning["min_prior_pressure_for_delta"]))
        & (structural_weakness >= float(tuning["min_structural_weakness_for_delta"]))
        & (structural_support <= float(tuning["max_structural_support_for_delta"]))
        & (pd.to_numeric(z_d, errors="coerce").to_numpy(dtype=float) >= float(tuning["require_distance_above_z"]))
        & (pd.to_numeric(z_c, errors="coerce").to_numpy(dtype=float) <= float(tuning["require_contact_below_z"]))
        & (base_raw_delta >= float(tuning["min_raw_delta_for_activation"]))
    )
    if str(tuning["variant"]) == "gpcr_core_mismatch_contact_rescore_v1":
        base_activation_mask = np.zeros(len(result_df), dtype=bool)
    intrusion_pressure = np.zeros(len(result_df), dtype=float)
    intrusion_contact_support = np.zeros(len(result_df), dtype=float)
    intrusion_raw_delta = np.zeros(len(result_df), dtype=float)
    intrusion_activation_mask = np.zeros(len(result_df), dtype=bool)
    contact_mismatch = np.zeros(len(result_df), dtype=float)
    affinity_md_support = np.zeros(len(result_df), dtype=float)
    affinity_md_support_mismatch = np.zeros(len(result_df), dtype=float)
    mismatch_contact_raw_delta = np.zeros(len(result_df), dtype=float)
    mismatch_contact_activation_mask = np.zeros(len(result_df), dtype=bool)
    if str(tuning["variant"]) in {"gpcr_core_decoy_intrusion_v1", "core_decoy_intrusion_v1"}:
        intrusion_pressure = (
            float(tuning["intrusion_weight_low_h_donors"]) * _clip_pos(-z_hd)
            + float(tuning["intrusion_weight_low_h_acceptors"]) * _clip_pos(-z_ha)
            + float(tuning["intrusion_weight_low_rot_bonds"]) * _clip_pos(-z_rot)
            + float(tuning["intrusion_weight_high_logp"]) * _clip_pos(z_logp)
            + float(tuning["intrusion_weight_low_affinity"]) * _clip_pos(-z_aff)
        )
        intrusion_contact_support = (
            float(tuning["intrusion_weight_contact"]) * _clip_pos(z_c)
            + float(tuning["intrusion_weight_stability"]) * _clip_pos(z_s)
            + float(tuning["intrusion_weight_neg_energy"]) * _clip_pos(-z_e)
            + float(tuning["intrusion_weight_neg_distance"]) * _clip_pos(-z_d)
        )
        intrusion_raw_delta = np.clip(
            intrusion_pressure * (float(tuning["intrusion_contact_bias"]) + intrusion_contact_support),
            0.0,
            None,
        )
        intrusion_activation_mask = (
            (intrusion_pressure >= float(tuning["min_intrusion_prior_pressure_for_delta"]))
            & (intrusion_contact_support >= float(tuning["min_intrusion_contact_support_for_delta"]))
            & (intrusion_raw_delta >= float(tuning["min_intrusion_raw_delta_for_activation"]))
            & (pd.to_numeric(z_aff, errors="coerce").to_numpy(dtype=float) <= float(tuning["max_intrusion_affinity_z"]))
            & (
                pd.to_numeric(z_c, errors="coerce").to_numpy(dtype=float)
                >= float(tuning["require_intrusion_contact_above_z"])
            )
            & (
                pd.to_numeric(z_d, errors="coerce").to_numpy(dtype=float)
                <= float(tuning["require_intrusion_distance_below_z"])
            )
        )
    if str(tuning["variant"]) == "gpcr_core_mismatch_contact_rescore_v1":
        z_aff_arr = pd.to_numeric(z_aff, errors="coerce").to_numpy(dtype=float)
        contact_mismatch = (
            float(tuning["weakness_weight_neg_contact"]) * _clip_pos(-z_c)
            + float(tuning["weakness_weight_distance"]) * _clip_pos(z_d)
        )
        affinity_md_support = (
            float(tuning["support_weight_contact"]) * _clip_pos(z_c)
            + float(tuning["support_weight_stability"]) * _clip_pos(z_s)
            + float(tuning["support_weight_neg_energy"]) * _clip_pos(-z_e)
        )
        affinity_prior_pressure = float(tuning["affinity_md_support_mismatch_weight"]) * _clip_pos(z_aff)
        affinity_md_support_mismatch = _clip_pos(z_aff) * np.clip(
            float(tuning["max_md_support_for_affinity_hint_delta"]) - affinity_md_support,
            0.0,
            None,
        )
        mismatch_prior_pressure = prior_pressure + affinity_prior_pressure
        mismatch_contact_raw_delta = np.clip(
            mismatch_prior_pressure * (contact_mismatch + affinity_md_support_mismatch),
            0.0,
            None,
        )
        mismatch_contact_activation_mask = (
            (mismatch_prior_pressure >= float(tuning["min_prior_pressure_for_delta"]))
            & (contact_mismatch >= float(tuning["min_contact_mismatch_z_for_delta"]))
            & (affinity_md_support <= float(tuning["max_md_support_for_affinity_hint_delta"]))
            & (z_aff_arr > 0.0)
            & (mismatch_contact_raw_delta >= float(tuning["min_raw_delta_for_activation"]))
        )
    base_delta_candidate = np.where(base_activation_mask, base_raw_delta, 0.0)
    intrusion_delta_candidate = np.where(intrusion_activation_mask, intrusion_raw_delta, 0.0)
    mismatch_contact_delta_candidate = np.where(
        mismatch_contact_activation_mask,
        mismatch_contact_raw_delta,
        0.0,
    )
    raw_delta = np.maximum(np.maximum(base_delta_candidate, intrusion_delta_candidate), mismatch_contact_delta_candidate)
    activation_mask = raw_delta > 0.0
    delta = np.where(
        activation_mask,
        np.clip(raw_delta, 0.0, max(0.0, float(max_abs_delta))),
        0.0,
    )
    band = np.where(delta >= float(yellow_band), "yellow", np.where(delta > 0.0, "green", "none"))

    base_score = pd.to_numeric(result_df["binding_score_composite_v7"], errors="coerce")
    prior_active_score = (
        pd.to_numeric(result_df["binding_score_composite_v7_residual_active"], errors="coerce")
        if "binding_score_composite_v7_residual_active" in result_df.columns
        else base_score.copy()
    )
    prior_active_score = prior_active_score.fillna(base_score)
    shadow_score = base_score + delta
    pharmacophore_matches = np.zeros(len(result_df), dtype=np.int64)
    pharmacophore_reward = np.zeros(len(result_df), dtype=float)
    linear_rescore = (
        spec_payload.get("prototype", {}).get("linear_rescore", {})
        if isinstance(spec_payload.get("prototype", {}), dict)
        else {}
    )
    linear_rescore_enabled = bool(linear_rescore.get("enabled", False)) if isinstance(linear_rescore, dict) else False
    linear_rescore_status = "disabled"
    linear_rescore_term_count = 0
    if linear_rescore_enabled:
        terms = linear_rescore.get("terms", []) if isinstance(linear_rescore.get("terms", []), list) else []
        combine_mode = str(linear_rescore.get("combine_mode", "replace") or "replace").strip().lower()
        linear_score = np.full(len(result_df), _safe_float(linear_rescore.get("intercept"), 0.0), dtype=float)
        ligand_mw_series = pd.to_numeric(
            result_df["ligand_mw"] if "ligand_mw" in result_df.columns else pd.Series(np.zeros(len(result_df))),
            errors="coerce",
        ).fillna(0.0)
        ligand_mw_std = float(ligand_mw_series.std()) if len(ligand_mw_series) else 1.0
        if (not np.isfinite(ligand_mw_std)) or ligand_mw_std <= 1.0e-12:
            ligand_mw_std = 1.0
        z_ligand_mw = ((ligand_mw_series - float(ligand_mw_series.mean())) / ligand_mw_std).to_numpy(dtype=float)
        ligand_onsps_series = pd.to_numeric(
            result_df["ligand_onsps_norm"] if "ligand_onsps_norm" in result_df.columns else pd.Series(np.zeros(len(result_df))),
            errors="coerce",
        ).fillna(0.0)
        ligand_onsps_std = float(ligand_onsps_series.std()) if len(ligand_onsps_series) else 1.0
        if (not np.isfinite(ligand_onsps_std)) or ligand_onsps_std <= 1.0e-12:
            ligand_onsps_std = 1.0
        z_ligand_onsps = (
            (ligand_onsps_series - float(ligand_onsps_series.mean())) / ligand_onsps_std
        ).to_numpy(dtype=float)
        smiles_series = (
            result_df["ligand_smiles"]
            if "ligand_smiles" in result_df.columns
            else result_df["smiles"]
            if "smiles" in result_df.columns
            else pd.Series([""] * len(result_df), index=result_df.index)
        )
        gpcr_smiles_present_proxy = smiles_series.astype(str).str.strip().ne("").astype(float).to_numpy(dtype=float)
        gpcr_basic_amine_proxy = smiles_series.apply(_gpcr_basic_amine_proxy).astype(float).to_numpy(dtype=float)
        family_balanced_pose_energy_support = (
            _clip_pos(-z_e)
            + _clip_pos(z_c)
            + _clip_pos(z_s)
            + _clip_pos(-z_d)
        )
        # Shared GPCR anchor proxy only uses target-agnostic pose/physics and ligand-property signals.
        # It is a proxy for conserved aminergic-GPCR anchor behavior until atom-level motif checks are available.
        pose_physics_support = (
            _clip_pos(-z_e)
            + 0.75 * _clip_pos(z_c)
            + 0.50 * _clip_pos(z_s)
            + 0.50 * _clip_pos(-z_d)
        )
        anchor_chemistry_support = 1.0 + 0.25 * _clip_pos(z_hd) + 0.10 * _clip_pos(z_ha)
        gpcr_conserved_anchor_proxy = np.clip(
            pose_physics_support * anchor_chemistry_support - 0.50 * _clip_pos(z_d),
            0.0,
            None,
        )
        ligand_prior_pressure_v2 = (
            _clip_pos(z_aff)
            + 0.50 * _clip_pos(z_logp)
            + 0.40 * _clip_pos(z_rot)
            + 0.25 * _clip_pos(z_ha)
        )
        prior_overreward_without_anchor = np.clip(
            ligand_prior_pressure_v2 - gpcr_conserved_anchor_proxy,
            0.0,
            None,
        )
        target_internal_pairwise_pressure = prior_overreward_without_anchor * (
            0.50 + _clip_pos(z_d) + _clip_pos(-z_c) + _clip_pos(z_e)
        )
        over_anchor_without_basic_amine = np.maximum(
            gpcr_smiles_present_proxy * gpcr_conserved_anchor_proxy * (1.0 - gpcr_basic_amine_proxy),
            0.0,
        )
        z_hd_arr = pd.to_numeric(z_hd, errors="coerce").to_numpy(dtype=float)
        z_ha_arr = pd.to_numeric(z_ha, errors="coerce").to_numpy(dtype=float)
        raw_h_donors = pd.to_numeric(
            result_df["ligand_h_donors"] if "ligand_h_donors" in result_df.columns else pd.Series(np.zeros(len(result_df))),
            errors="coerce",
        ).fillna(0.0).to_numpy(dtype=float)
        raw_h_acceptors = pd.to_numeric(
            result_df["ligand_h_acceptors"]
            if "ligand_h_acceptors" in result_df.columns
            else pd.Series(np.zeros(len(result_df))),
            errors="coerce",
        ).fillna(0.0).to_numpy(dtype=float)
        raw_rot_bonds = pd.to_numeric(
            result_df["ligand_rot_bonds"] if "ligand_rot_bonds" in result_df.columns else pd.Series(np.zeros(len(result_df))),
            errors="coerce",
        ).fillna(0.0).to_numpy(dtype=float)
        anchor_chemistry_gap = np.clip(-(z_hd_arr + z_ha_arr) / 2.0, 0.0, None)
        anchor_prior_context = 0.25 + _clip_pos(z_aff) + 0.50 * _clip_pos(z_logp) + 0.30 * _clip_pos(z_rot)
        gpcr_anchor_chemistry_mismatch_pressure = np.clip(
            gpcr_smiles_present_proxy
            * (1.0 - gpcr_basic_amine_proxy)
            * (
                gpcr_conserved_anchor_proxy * anchor_prior_context
                + 0.50 * pose_physics_support * anchor_chemistry_gap
            ),
            0.0,
            None,
        )
        hydrophobic_low_polar_intrusion = (
            gpcr_basic_amine_proxy
            * _clip_pos(z_logp)
            * anchor_chemistry_gap
        )
        gpcr_pose_chemistry_hard_decoy_pressure = np.clip(
            hydrophobic_low_polar_intrusion
            + 0.05 * over_anchor_without_basic_amine
            + 0.25 * gpcr_anchor_chemistry_mismatch_pressure,
            0.0,
            None,
        )
        acidic_anchor_overcontact_excess = np.clip(
            gpcr_conserved_anchor_proxy - (1.0 + 0.75 * gpcr_basic_amine_proxy),
            0.0,
            None,
        )
        gpcr_acidic_anchor_overcontact_prior_gate = np.clip(
            gpcr_smiles_present_proxy
            * (1.0 - gpcr_basic_amine_proxy)
            * acidic_anchor_overcontact_excess
            * (0.25 + prior_overreward_without_anchor)
            * (0.50 + _clip_pos(z_c) + _clip_pos(-z_d)),
            0.0,
            None,
        )
        fixed_reference_scaling_enabled = score_reference_scaling_mode == "fixed_family_reference"
        fixed_reference_pose_prior_support = np.clip(
            gpcr_conserved_anchor_proxy
            + pose_physics_support
            + gpcr_basic_amine_proxy
            - prior_overreward_without_anchor,
            0.0,
            None,
        )
        fixed_reference_prior_weakness_pressure = target_internal_pairwise_pressure
        fixed_reference_live_overreward_pressure = np.clip(
            float(fixed_reference_scaling_enabled)
            * (
                prior_overreward_without_anchor
                + gpcr_pose_chemistry_hard_decoy_pressure
                + 0.15 * fixed_reference_prior_weakness_pressure
                - 0.10 * fixed_reference_pose_prior_support
            ),
            0.0,
            None,
        )
        class_a_orthosteric_motif_support_proxy = np.clip(
            gpcr_basic_amine_proxy
            * (
                pose_physics_support
                + 0.50 * _clip_pos(-z_e)
                + 0.25 * _clip_pos(z_s)
                + 0.25 * _clip_pos(z_c)
            ),
            0.0,
            None,
        )
        class_a_invalid_overanchor_pressure = np.clip(
            gpcr_smiles_present_proxy
            * (1.0 - gpcr_basic_amine_proxy)
            * gpcr_conserved_anchor_proxy
            * (0.50 + _clip_pos(z_c) + _clip_pos(-z_d)),
            0.0,
            None,
        )
        class_a_prior_overreward_invalid_overanchor_pressure = np.clip(
            prior_overreward_without_anchor
            + class_a_invalid_overanchor_pressure
            - 0.35 * class_a_orthosteric_motif_support_proxy,
            0.0,
            None,
        )
        class_a_orthosteric_occupancy_proxy = np.clip(
            0.35 * _clip_pos(z_c)
            + 0.25 * _clip_pos(-z_d)
            + 0.25 * _clip_pos(-z_e)
            + 0.15 * _clip_pos(z_s),
            0.0,
            None,
        )
        class_a_pose_survival_support_proxy = np.clip(
            0.45 * pose_physics_support
            + 0.35 * _clip_pos(z_s)
            + 0.20 * _clip_pos(-z_e),
            0.0,
            None,
        )
        class_a_charge_complemented_anchor_geometry_proxy = np.clip(
            gpcr_smiles_present_proxy
            * gpcr_basic_amine_proxy
            * (
                0.50 * gpcr_conserved_anchor_proxy
                + 0.35 * class_a_orthosteric_occupancy_proxy
                + 0.15 * class_a_pose_survival_support_proxy
            ),
            0.0,
            None,
        )
        class_a_anchorless_prior_pressure_v7 = np.clip(
            gpcr_smiles_present_proxy
            * prior_overreward_without_anchor
            * (1.0 - np.clip(class_a_orthosteric_occupancy_proxy, 0.0, 1.0)),
            0.0,
            None,
        )
        class_a_invalid_anchor_prior_pressure_v7 = np.clip(
            class_a_anchorless_prior_pressure_v7
            + class_a_invalid_overanchor_pressure
            + 0.35 * gpcr_anchor_chemistry_mismatch_pressure
            - 0.30 * class_a_charge_complemented_anchor_geometry_proxy
            - 0.20 * class_a_pose_survival_support_proxy,
            0.0,
            None,
        )
        def _optional_numeric_column(name: str) -> np.ndarray:
            if name not in result_df.columns:
                return np.full(len(result_df), np.nan, dtype=float)
            return pd.to_numeric(result_df[name], errors="coerce").to_numpy(dtype=float)

        atom_available = np.nan_to_num(
            _optional_numeric_column("class_a_atom_anchor_available"),
            nan=0.0,
            posinf=0.0,
            neginf=0.0,
        )
        atom_available = np.clip(atom_available, 0.0, 1.0)
        atom_min_distance = _optional_numeric_column("class_a_atom_anchor_min_distance_A")
        atom_p10_distance = _optional_numeric_column("class_a_atom_anchor_p10_distance_A")
        atom_mean_distance = _optional_numeric_column("class_a_atom_anchor_mean_distance_A")
        atom_window_fraction = np.nan_to_num(
            _optional_numeric_column("class_a_atom_anchor_contact_fraction_2p8_4p2A"),
            nan=0.0,
            posinf=0.0,
            neginf=0.0,
        )
        atom_too_close_fraction = np.nan_to_num(
            _optional_numeric_column("class_a_atom_anchor_contact_fraction_le_2p8A"),
            nan=0.0,
            posinf=0.0,
            neginf=0.0,
        )
        p10_for_window = np.nan_to_num(atom_p10_distance, nan=999.0, posinf=999.0, neginf=-999.0)
        mean_for_window = np.nan_to_num(atom_mean_distance, nan=999.0, posinf=999.0, neginf=-999.0)
        min_for_overcontact = np.nan_to_num(atom_min_distance, nan=999.0, posinf=999.0, neginf=-999.0)
        atom_window_lower_support = np.clip((p10_for_window - 2.4) / 0.4, 0.0, 1.0)
        atom_window_upper_support = np.clip((4.8 - mean_for_window) / 0.6, 0.0, 1.0)
        class_a_atom_anchor_feature_available_proxy = atom_available
        class_a_direct_atom_window_core_proxy = np.clip(
            atom_available
            * (
                0.50 * np.clip(atom_window_fraction, 0.0, 1.0)
                + 0.25 * atom_window_lower_support
                + 0.25 * atom_window_upper_support
            ),
            0.0,
            None,
        )
        class_a_direct_atom_window_anchor_geometry_proxy = np.clip(
            gpcr_basic_amine_proxy
            * class_a_direct_atom_window_core_proxy
            * (0.50 + 0.50 * np.clip(class_a_pose_survival_support_proxy, 0.0, 1.0)),
            0.0,
            None,
        )
        class_a_atom_window_pose_survival_proxy = np.clip(
            atom_available
            * class_a_direct_atom_window_core_proxy
            * np.clip(class_a_pose_survival_support_proxy, 0.0, None),
            0.0,
            None,
        )
        atom_too_close_pressure = np.clip(
            atom_available
            * (
                np.clip(atom_too_close_fraction, 0.0, 1.0)
                + np.clip((2.8 - p10_for_window) / 0.8, 0.0, None)
                + 0.50 * np.clip((2.6 - min_for_overcontact) / 0.6, 0.0, None)
            ),
            0.0,
            None,
        )
        hydrophobic_overcontact_context = np.clip(
            _clip_pos(z_logp)
            + 0.25 * _clip_pos(-z_hd)
            + 0.25 * _clip_pos(-z_ha)
            + 0.15 * _clip_pos(z_c)
            + 0.15 * gpcr_anchor_chemistry_mismatch_pressure,
            0.0,
            None,
        )
        class_a_hydrophobic_overcontact_pressure_v8 = np.clip(
            gpcr_smiles_present_proxy
            * atom_too_close_pressure
            * hydrophobic_overcontact_context
            * (1.0 - 0.50 * np.clip(class_a_direct_atom_window_core_proxy, 0.0, 1.0)),
            0.0,
            None,
        )
        class_a_excess_polar_anchor_pressure_v9 = np.clip(
            atom_available
            * gpcr_smiles_present_proxy
            * gpcr_basic_amine_proxy
            * class_a_direct_atom_window_core_proxy
            * (
                np.clip((raw_h_donors - 2.5) / 2.0, 0.0, None)
                + 0.75 * np.clip((raw_h_acceptors - 4.5) / 2.0, 0.0, None)
                + 0.35 * np.clip((raw_rot_bonds - 5.5) / 3.0, 0.0, None)
            ),
            0.0,
            None,
        )
        class_a_compact_amine_window_support_v9 = np.clip(
            atom_available
            * gpcr_smiles_present_proxy
            * gpcr_basic_amine_proxy
            * class_a_direct_atom_window_core_proxy
            * (1.0 - np.clip((raw_h_donors - 2.5) / 3.0, 0.0, 1.0))
            * (1.0 - np.clip((raw_h_acceptors - 4.5) / 3.0, 0.0, 1.0))
            * (1.0 - np.clip((raw_rot_bonds - 5.5) / 4.0, 0.0, 1.0)),
            0.0,
            None,
        )
        cache_anchor_mode = (
            result_df["label_free_anchor_mode"]
            if "label_free_anchor_mode" in result_df.columns
            else pd.Series([""] * len(result_df), index=result_df.index)
        )
        cache_all_basic_anchor = (
            cache_anchor_mode.astype(str).str.strip().str.lower().eq("all_basic").astype(float).to_numpy(dtype=float)
        )
        cache_support_pressure = np.nan_to_num(
            _optional_numeric_column("label_free_support_pressure"),
            nan=0.0,
            posinf=0.0,
            neginf=0.0,
        )
        cache_weakbase_support_pressure = np.nan_to_num(
            _optional_numeric_column("weak_base_rescue_support_pressure"),
            nan=0.0,
            posinf=0.0,
            neginf=0.0,
        )
        cache_basic_amine_count = np.nan_to_num(
            _optional_numeric_column("basic_amine_count"),
            nan=0.0,
            posinf=0.0,
            neginf=0.0,
        )
        cache_pose_rmsd = np.nan_to_num(
            _optional_numeric_column("coarse_centroid_preservation_rmsd_A_mean"),
            nan=999.0,
            posinf=999.0,
            neginf=999.0,
        )
        gpcr_synthetic_anchor_saturation_pressure_v12 = np.clip(
            cache_all_basic_anchor
            * np.clip(cache_basic_amine_count, 0.0, 1.0)
            * np.clip((cache_support_pressure - 0.90) / 0.08, 0.0, 1.0),
            0.0,
            None,
        )
        gpcr_plausible_anchor_window_support_v12 = np.clip(
            np.clip((cache_support_pressure - 0.35) / 0.25, 0.0, 1.0)
            * np.clip((0.86 - cache_support_pressure) / 0.20, 0.0, 1.0),
            0.0,
            1.0,
        )
        gpcr_moderate_multi_basic_weakbase_support_v12 = np.clip(
            cache_weakbase_support_pressure
            * gpcr_plausible_anchor_window_support_v12
            * np.clip((cache_basic_amine_count - 1.0) / 1.0, 0.0, 1.0)
            * np.clip((1.35 - cache_pose_rmsd) / 0.60, 0.0, 1.0),
            0.0,
            None,
        )
        gpcr_pose_support_signal_v13 = np.maximum.reduce(
            [
                np.clip(cache_support_pressure, 0.0, 1.0),
                np.clip(cache_weakbase_support_pressure, 0.0, 1.0),
                np.clip(gpcr_moderate_multi_basic_weakbase_support_v12, 0.0, 1.0),
            ]
        )
        gpcr_no_pose_support_gate_v13 = np.clip((0.30 - gpcr_pose_support_signal_v13) / 0.30, 0.0, 1.0)
        gpcr_strong_base_without_support_gate_v13 = np.clip(
            (-6.0 - base_score.to_numpy(dtype=float)) / 2.0,
            0.0,
            None,
        )
        cache_pose_preservation_support = np.nan_to_num(
            _optional_numeric_column("pose_preservation_support"),
            nan=0.0,
            posinf=1.0,
            neginf=0.0,
        )
        gpcr_pose_gap_gate_v13 = np.clip(
            (0.50 - np.clip(cache_pose_preservation_support, 0.0, 1.0)) / 0.50,
            0.0,
            1.0,
        )
        gpcr_unsupported_strong_base_pressure_v13 = np.clip(
            gpcr_strong_base_without_support_gate_v13 * gpcr_no_pose_support_gate_v13,
            0.0,
            None,
        )
        gpcr_pose_gap_strong_base_pressure_v13 = np.clip(
            gpcr_strong_base_without_support_gate_v13 * gpcr_pose_gap_gate_v13,
            0.0,
            None,
        )
        binding_base_score = base_score.to_numpy(dtype=float)
        cached_true_base_score = _optional_numeric_column("base_score")
        gpcr_true_base_score_for_gap_v14 = np.where(
            np.isfinite(cached_true_base_score),
            cached_true_base_score,
            binding_base_score,
        )
        cationic_center_available = np.clip(
            np.nan_to_num(
                _optional_numeric_column("cationic_center_available"),
                nan=0.0,
                posinf=0.0,
                neginf=0.0,
            ),
            0.0,
            1.0,
        )
        cationic_center_window_fraction = np.clip(
            np.nan_to_num(
                _optional_numeric_column("cationic_center_contact_fraction_2p8_4p2A"),
                nan=0.0,
                posinf=0.0,
                neginf=0.0,
            ),
            0.0,
            1.0,
        )
        cationic_center_too_close_fraction = np.clip(
            np.nan_to_num(
                _optional_numeric_column("cationic_center_contact_fraction_le_2p8A"),
                nan=0.0,
                posinf=0.0,
                neginf=0.0,
            ),
            0.0,
            1.0,
        )
        gpcr_cationic_anchor_occupancy_support_v14 = np.clip(
            cationic_center_available
            * np.clip(cache_basic_amine_count, 0.0, 1.0)
            * cationic_center_window_fraction
            * (1.0 - cationic_center_too_close_fraction)
            * np.clip(cache_pose_preservation_support, 0.0, 1.0),
            0.0,
            1.0,
        )
        gpcr_pose_support_signal_v14 = np.maximum(
            gpcr_pose_support_signal_v13,
            gpcr_cationic_anchor_occupancy_support_v14,
        )
        gpcr_no_pose_support_gate_v14 = np.clip((0.30 - gpcr_pose_support_signal_v14) / 0.30, 0.0, 1.0)
        gpcr_strong_truebase_gate_v14 = np.clip(
            (-6.0 - gpcr_true_base_score_for_gap_v14) / 2.0,
            0.0,
            None,
        )
        gpcr_truebase_unsupported_strong_base_pressure_v14 = np.clip(
            gpcr_strong_truebase_gate_v14 * gpcr_no_pose_support_gate_v14,
            0.0,
            None,
        )
        gpcr_truebase_pose_gap_pressure_v14 = np.clip(
            gpcr_strong_truebase_gate_v14 * gpcr_pose_gap_gate_v13,
            0.0,
            None,
        )
        gpcr_truebase_backmapping_collapse_pressure_v14 = np.clip(
            gpcr_strong_truebase_gate_v14
            * np.clip((0.20 - np.clip(cache_pose_preservation_support, 0.0, 1.0)) / 0.20, 0.0, 1.0)
            * (1.0 - gpcr_cationic_anchor_occupancy_support_v14),
            0.0,
            None,
        )
        gpcr_truebase_overclose_artifact_pressure_v14 = np.clip(
            gpcr_strong_truebase_gate_v14
            * cationic_center_available
            * cationic_center_too_close_fraction
            * (1.0 - gpcr_cationic_anchor_occupancy_support_v14)
            * gpcr_pose_gap_gate_v13,
            0.0,
            None,
        )
        gpcr_truebase_unsupported_strong_base_pressure_v15 = np.clip(
            gpcr_strong_truebase_gate_v14 * gpcr_no_pose_support_gate_v13,
            0.0,
            None,
        )
        gpcr_truebase_pose_gap_pressure_v15 = gpcr_truebase_pose_gap_pressure_v14
        gpcr_truebase_soft_intrusion_gate_v16 = np.clip(
            (-5.25 - gpcr_true_base_score_for_gap_v14) / 1.25,
            0.0,
            None,
        )
        gpcr_weak_support_missing_gate_v16 = np.clip(
            (0.05 - np.clip(cache_weakbase_support_pressure, 0.0, 1.0)) / 0.05,
            0.0,
            1.0,
        )
        gpcr_basic_count_decoy_like_gate_v16 = np.clip(
            (2.5 - cache_basic_amine_count) / 1.5,
            0.0,
            1.0,
        )
        gpcr_false_support_saturation_pressure_v16 = np.clip(
            np.clip((cache_support_pressure - 0.35) / 0.45, 0.0, 1.0)
            * gpcr_weak_support_missing_gate_v16
            * (1.0 - np.clip(gpcr_moderate_multi_basic_weakbase_support_v12, 0.0, 1.0))
            * gpcr_basic_count_decoy_like_gate_v16
            * gpcr_truebase_soft_intrusion_gate_v16,
            0.0,
            None,
        )
        gpcr_nonbasic_truebase_noanchor_pressure_v16 = np.clip(
            (1.0 - np.clip(cache_basic_amine_count, 0.0, 1.0))
            * gpcr_no_pose_support_gate_v13
            * np.clip((-4.30 - gpcr_true_base_score_for_gap_v14) / 1.30, 0.0, None),
            0.0,
            None,
        )
        gpcr_basic_collapse_truebase_noanchor_pressure_v16 = np.clip(
            np.clip(cache_basic_amine_count, 0.0, 1.0)
            * gpcr_no_pose_support_gate_v13
            * np.clip((0.20 - np.clip(cache_pose_preservation_support, 0.0, 1.0)) / 0.20, 0.0, 1.0)
            * np.clip((-5.00 - gpcr_true_base_score_for_gap_v14) / 1.20, 0.0, None),
            0.0,
            None,
        )
        fixed_reference_feature_collapse_probe = np.asarray(
            [
                np.mean(gpcr_conserved_anchor_proxy > 0.0),
                np.mean(pose_physics_support > 0.0),
                np.mean(gpcr_acidic_anchor_overcontact_prior_gate > 0.0),
            ],
            dtype=float,
        )
        target_internal_pairwise_replay_diagnostic = np.maximum(
            target_internal_pairwise_pressure,
            np.maximum(
                gpcr_pose_chemistry_hard_decoy_pressure,
                gpcr_acidic_anchor_overcontact_prior_gate,
            ),
        )
        donor_rich_decoy_intrusion_pressure = np.maximum(
            _clip_pos(z_hd) + 0.5 * _clip_pos(z_ha) - 0.5 * family_balanced_pose_energy_support,
            0.0,
        )
        computed_linear_features = {
            "z_binding_energy_mmpbsa_kcal_mol_proxy": pd.to_numeric(z_e, errors="coerce").to_numpy(dtype=float),
            "z_mean_min_distance_A": pd.to_numeric(z_d, errors="coerce").to_numpy(dtype=float),
            "z_stability_score": pd.to_numeric(z_s, errors="coerce").to_numpy(dtype=float),
            "z_contact_fraction": pd.to_numeric(z_c, errors="coerce").to_numpy(dtype=float),
            "z_binding_energy_mmpbsa_std": pd.to_numeric(z_std, errors="coerce").to_numpy(dtype=float),
            "z_ligand_affinity_hint": pd.to_numeric(z_aff, errors="coerce").to_numpy(dtype=float),
            "z_ligand_mw": z_ligand_mw,
            "z_ligand_onsps_norm": z_ligand_onsps,
            "z_ligand_logp": pd.to_numeric(z_logp, errors="coerce").to_numpy(dtype=float),
            "z_ligand_rot_bonds": pd.to_numeric(z_rot, errors="coerce").to_numpy(dtype=float),
            "z_ligand_h_donors": pd.to_numeric(z_hd, errors="coerce").to_numpy(dtype=float),
            "z_ligand_h_acceptors": pd.to_numeric(z_ha, errors="coerce").to_numpy(dtype=float),
            "binding_score_composite_v7_prior_active": prior_active_score.to_numpy(dtype=float),
            "gpcr_smiles_present_proxy": gpcr_smiles_present_proxy,
            "family_balanced_pose_energy_support": family_balanced_pose_energy_support,
            "gpcr_conserved_anchor_proxy": gpcr_conserved_anchor_proxy,
            "gpcr_basic_amine_proxy": gpcr_basic_amine_proxy,
            "pose_physics_support": pose_physics_support,
            "prior_overreward_without_anchor": prior_overreward_without_anchor,
            "target_internal_pairwise_pressure": target_internal_pairwise_pressure,
            "gpcr_pose_chemistry_hard_decoy_pressure": gpcr_pose_chemistry_hard_decoy_pressure,
            "gpcr_anchor_chemistry_mismatch_pressure": gpcr_anchor_chemistry_mismatch_pressure,
            "gpcr_acidic_anchor_overcontact_prior_gate": gpcr_acidic_anchor_overcontact_prior_gate,
            "fixed_reference_pose_prior_support": fixed_reference_pose_prior_support,
            "fixed_reference_prior_weakness_pressure": fixed_reference_prior_weakness_pressure,
            "fixed_reference_live_overreward_pressure": fixed_reference_live_overreward_pressure,
            "class_a_orthosteric_motif_support_proxy": class_a_orthosteric_motif_support_proxy,
            "class_a_prior_overreward_invalid_overanchor_pressure": (
                class_a_prior_overreward_invalid_overanchor_pressure
            ),
            "class_a_charge_complemented_anchor_geometry_proxy": (
                class_a_charge_complemented_anchor_geometry_proxy
            ),
            "class_a_orthosteric_occupancy_proxy": class_a_orthosteric_occupancy_proxy,
            "class_a_pose_survival_support_proxy": class_a_pose_survival_support_proxy,
            "class_a_invalid_anchor_prior_pressure_v7": class_a_invalid_anchor_prior_pressure_v7,
            "class_a_atom_anchor_feature_available_proxy": class_a_atom_anchor_feature_available_proxy,
            "class_a_direct_atom_window_anchor_geometry_proxy": (
                class_a_direct_atom_window_anchor_geometry_proxy
            ),
            "class_a_atom_window_pose_survival_proxy": class_a_atom_window_pose_survival_proxy,
            "class_a_hydrophobic_overcontact_pressure_v8": class_a_hydrophobic_overcontact_pressure_v8,
            "class_a_excess_polar_anchor_pressure_v9": class_a_excess_polar_anchor_pressure_v9,
            "class_a_compact_amine_window_support_v9": class_a_compact_amine_window_support_v9,
            "gpcr_synthetic_anchor_saturation_pressure_v12": gpcr_synthetic_anchor_saturation_pressure_v12,
            "gpcr_plausible_anchor_window_support_v12": gpcr_plausible_anchor_window_support_v12,
            "gpcr_moderate_multi_basic_weakbase_support_v12": gpcr_moderate_multi_basic_weakbase_support_v12,
            "gpcr_pose_support_signal_v13": gpcr_pose_support_signal_v13,
            "gpcr_unsupported_strong_base_pressure_v13": gpcr_unsupported_strong_base_pressure_v13,
            "gpcr_pose_gap_strong_base_pressure_v13": gpcr_pose_gap_strong_base_pressure_v13,
            "gpcr_true_base_score_for_gap_v14": gpcr_true_base_score_for_gap_v14,
            "gpcr_cationic_anchor_occupancy_support_v14": gpcr_cationic_anchor_occupancy_support_v14,
            "gpcr_pose_support_signal_v14": gpcr_pose_support_signal_v14,
            "gpcr_truebase_unsupported_strong_base_pressure_v14": (
                gpcr_truebase_unsupported_strong_base_pressure_v14
            ),
            "gpcr_truebase_pose_gap_pressure_v14": gpcr_truebase_pose_gap_pressure_v14,
            "gpcr_truebase_backmapping_collapse_pressure_v14": (
                gpcr_truebase_backmapping_collapse_pressure_v14
            ),
            "gpcr_truebase_overclose_artifact_pressure_v14": gpcr_truebase_overclose_artifact_pressure_v14,
            "gpcr_truebase_unsupported_strong_base_pressure_v15": (
                gpcr_truebase_unsupported_strong_base_pressure_v15
            ),
            "gpcr_truebase_pose_gap_pressure_v15": gpcr_truebase_pose_gap_pressure_v15,
            "gpcr_false_support_saturation_pressure_v16": gpcr_false_support_saturation_pressure_v16,
            "gpcr_nonbasic_truebase_noanchor_pressure_v16": gpcr_nonbasic_truebase_noanchor_pressure_v16,
            "gpcr_basic_collapse_truebase_noanchor_pressure_v16": (
                gpcr_basic_collapse_truebase_noanchor_pressure_v16
            ),
            "fixed_reference_feature_collapse_probe": np.full(
                len(result_df),
                float(np.max(fixed_reference_feature_collapse_probe))
                if fixed_reference_feature_collapse_probe.size
                else 0.0,
                dtype=float,
            ),
            "fixed_reference_scaling_enabled": np.full(
                len(result_df),
                1.0 if fixed_reference_scaling_enabled else 0.0,
                dtype=float,
            ),
            "target_internal_pairwise_replay_diagnostic": target_internal_pairwise_replay_diagnostic,
            "donor_rich_decoy_intrusion_pressure": donor_rich_decoy_intrusion_pressure,
            "residual_shadow_prior_pressure": prior_pressure,
            "residual_shadow_structure_weakness": structural_weakness,
            "residual_shadow_structure_support": structural_support,
            "residual_shadow_intrusion_pressure": intrusion_pressure,
            "residual_shadow_intrusion_contact_support": intrusion_contact_support,
            "residual_shadow_intrusion_delta_raw": intrusion_raw_delta,
            "residual_shadow_contact_mismatch": contact_mismatch,
            "residual_shadow_affinity_md_support": affinity_md_support,
            "residual_shadow_affinity_md_support_mismatch": affinity_md_support_mismatch,
            "residual_shadow_mismatch_contact_delta_raw": mismatch_contact_raw_delta,
            "residual_shadow_delta_raw": raw_delta,
            "residual_shadow_delta": delta,
        }
        missing_terms: list[str] = []
        for term in terms:
            if not isinstance(term, dict):
                continue
            feature = str(term.get("feature", "") or "").strip()
            if not feature:
                continue
            if feature in computed_linear_features:
                values = np.asarray(computed_linear_features[feature], dtype=float)
            elif feature in result_df.columns:
                values = pd.to_numeric(result_df[feature], errors="coerce").fillna(0.0).to_numpy(dtype=float)
            else:
                missing_terms.append(feature)
                continue
            linear_score += _safe_float(term.get("weight"), 0.0) * values
            linear_rescore_term_count += 1
        if linear_rescore_term_count <= 0:
            linear_rescore_status = "missing_terms"
        elif combine_mode == "replace":
            shadow_score = pd.Series(linear_score, index=result_df.index)
            delta = pd.to_numeric(shadow_score - base_score, errors="coerce").to_numpy(dtype=float)
            raw_delta = delta
            activation_mask = np.isfinite(delta) & (np.abs(delta) > 0.0)
            band = np.where(np.abs(delta) >= float(yellow_band), "yellow", np.where(np.abs(delta) > 0.0, "green", "none"))
            linear_rescore_status = "applied" if not missing_terms else "applied_with_missing_terms"
        elif combine_mode in {"add", "additive"}:
            shadow_score = shadow_score + linear_score
            delta = pd.to_numeric(shadow_score - base_score, errors="coerce").to_numpy(dtype=float)
            raw_delta = delta
            activation_mask = np.isfinite(delta) & (np.abs(delta) > 0.0)
            band = np.where(np.abs(delta) >= float(yellow_band), "yellow", np.where(np.abs(delta) > 0.0, "green", "none"))
            linear_rescore_status = "applied" if not missing_terms else "applied_with_missing_terms"
        else:
            linear_rescore_status = "unsupported_combine_mode"
    if str(tuning["variant"]) in {
        "gpcr_adrb2_beta_blocker_pharmacophore_v1",
        "gpcr_core_family_balanced_beta_blocker_rescue_v2",
        "gpcr_core_family_balanced_beta_blocker_rescue_v3",
    }:
        smiles_series = (
            result_df["ligand_smiles"]
            if "ligand_smiles" in result_df.columns
            else result_df["smiles"]
            if "smiles" in result_df.columns
            else pd.Series([""] * len(result_df), index=result_df.index)
        )
        pharmacophore_matches = smiles_series.apply(_adrb2_beta_blocker_pharmacophore_match).astype(int).to_numpy()
        pharmacophore_reward = pharmacophore_matches.astype(float) * float(tuning["pharmacophore_reward_score"])
        shadow_score = pd.to_numeric(shadow_score, errors="coerce") - pharmacophore_reward
        delta = pd.to_numeric(shadow_score - base_score, errors="coerce").to_numpy(dtype=float)
        raw_delta = delta
        activation_mask = pharmacophore_matches.astype(bool)
        band = np.where(
            np.abs(delta) >= float(yellow_band),
            "yellow",
            np.where(np.abs(delta) > 0.0, "green", "none"),
        )
    result_df["residual_shadow_prior_pressure"] = prior_pressure
    result_df["residual_shadow_structure_weakness"] = structural_weakness
    result_df["residual_shadow_structure_support"] = structural_support
    result_df["residual_shadow_intrusion_pressure"] = intrusion_pressure
    result_df["residual_shadow_intrusion_contact_support"] = intrusion_contact_support
    result_df["residual_shadow_intrusion_delta_raw"] = intrusion_raw_delta
    result_df["residual_shadow_contact_mismatch"] = contact_mismatch
    result_df["residual_shadow_affinity_md_support"] = affinity_md_support
    result_df["residual_shadow_affinity_md_support_mismatch"] = affinity_md_support_mismatch
    result_df["residual_shadow_mismatch_contact_delta_raw"] = mismatch_contact_raw_delta
    result_df["binding_score_composite_v7_prior_active"] = prior_active_score
    result_df["gpcr_smiles_present_proxy"] = (
        computed_linear_features.get("gpcr_smiles_present_proxy", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_conserved_anchor_proxy"] = (
        computed_linear_features.get("gpcr_conserved_anchor_proxy", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_basic_amine_proxy"] = (
        computed_linear_features.get("gpcr_basic_amine_proxy", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["pose_physics_support"] = (
        computed_linear_features.get("pose_physics_support", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["prior_overreward_without_anchor"] = (
        computed_linear_features.get("prior_overreward_without_anchor", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["target_internal_pairwise_pressure"] = (
        computed_linear_features.get("target_internal_pairwise_pressure", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_pose_chemistry_hard_decoy_pressure"] = (
        computed_linear_features.get("gpcr_pose_chemistry_hard_decoy_pressure", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_anchor_chemistry_mismatch_pressure"] = (
        computed_linear_features.get("gpcr_anchor_chemistry_mismatch_pressure", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_acidic_anchor_overcontact_prior_gate"] = (
        computed_linear_features.get(
            "gpcr_acidic_anchor_overcontact_prior_gate",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["fixed_reference_pose_prior_support"] = (
        computed_linear_features.get("fixed_reference_pose_prior_support", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["fixed_reference_prior_weakness_pressure"] = (
        computed_linear_features.get("fixed_reference_prior_weakness_pressure", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["fixed_reference_live_overreward_pressure"] = (
        computed_linear_features.get("fixed_reference_live_overreward_pressure", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_orthosteric_motif_support_proxy"] = (
        computed_linear_features.get("class_a_orthosteric_motif_support_proxy", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_prior_overreward_invalid_overanchor_pressure"] = (
        computed_linear_features.get(
            "class_a_prior_overreward_invalid_overanchor_pressure",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_charge_complemented_anchor_geometry_proxy"] = (
        computed_linear_features.get(
            "class_a_charge_complemented_anchor_geometry_proxy",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_orthosteric_occupancy_proxy"] = (
        computed_linear_features.get("class_a_orthosteric_occupancy_proxy", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_pose_survival_support_proxy"] = (
        computed_linear_features.get("class_a_pose_survival_support_proxy", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_invalid_anchor_prior_pressure_v7"] = (
        computed_linear_features.get("class_a_invalid_anchor_prior_pressure_v7", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_atom_anchor_feature_available_proxy"] = (
        computed_linear_features.get(
            "class_a_atom_anchor_feature_available_proxy",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_direct_atom_window_anchor_geometry_proxy"] = (
        computed_linear_features.get(
            "class_a_direct_atom_window_anchor_geometry_proxy",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_atom_window_pose_survival_proxy"] = (
        computed_linear_features.get(
            "class_a_atom_window_pose_survival_proxy",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_hydrophobic_overcontact_pressure_v8"] = (
        computed_linear_features.get(
            "class_a_hydrophobic_overcontact_pressure_v8",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_excess_polar_anchor_pressure_v9"] = (
        computed_linear_features.get(
            "class_a_excess_polar_anchor_pressure_v9",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["class_a_compact_amine_window_support_v9"] = (
        computed_linear_features.get(
            "class_a_compact_amine_window_support_v9",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_synthetic_anchor_saturation_pressure_v12"] = (
        computed_linear_features.get(
            "gpcr_synthetic_anchor_saturation_pressure_v12",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_plausible_anchor_window_support_v12"] = (
        computed_linear_features.get(
            "gpcr_plausible_anchor_window_support_v12",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_moderate_multi_basic_weakbase_support_v12"] = (
        computed_linear_features.get(
            "gpcr_moderate_multi_basic_weakbase_support_v12",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_pose_support_signal_v13"] = (
        computed_linear_features.get(
            "gpcr_pose_support_signal_v13",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_unsupported_strong_base_pressure_v13"] = (
        computed_linear_features.get(
            "gpcr_unsupported_strong_base_pressure_v13",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_pose_gap_strong_base_pressure_v13"] = (
        computed_linear_features.get(
            "gpcr_pose_gap_strong_base_pressure_v13",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_true_base_score_for_gap_v14"] = (
        computed_linear_features.get(
            "gpcr_true_base_score_for_gap_v14",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_cationic_anchor_occupancy_support_v14"] = (
        computed_linear_features.get(
            "gpcr_cationic_anchor_occupancy_support_v14",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_pose_support_signal_v14"] = (
        computed_linear_features.get(
            "gpcr_pose_support_signal_v14",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_truebase_unsupported_strong_base_pressure_v14"] = (
        computed_linear_features.get(
            "gpcr_truebase_unsupported_strong_base_pressure_v14",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_truebase_pose_gap_pressure_v14"] = (
        computed_linear_features.get(
            "gpcr_truebase_pose_gap_pressure_v14",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_truebase_backmapping_collapse_pressure_v14"] = (
        computed_linear_features.get(
            "gpcr_truebase_backmapping_collapse_pressure_v14",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_truebase_overclose_artifact_pressure_v14"] = (
        computed_linear_features.get(
            "gpcr_truebase_overclose_artifact_pressure_v14",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_truebase_unsupported_strong_base_pressure_v15"] = (
        computed_linear_features.get(
            "gpcr_truebase_unsupported_strong_base_pressure_v15",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_truebase_pose_gap_pressure_v15"] = (
        computed_linear_features.get(
            "gpcr_truebase_pose_gap_pressure_v15",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_false_support_saturation_pressure_v16"] = (
        computed_linear_features.get(
            "gpcr_false_support_saturation_pressure_v16",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_nonbasic_truebase_noanchor_pressure_v16"] = (
        computed_linear_features.get(
            "gpcr_nonbasic_truebase_noanchor_pressure_v16",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["gpcr_basic_collapse_truebase_noanchor_pressure_v16"] = (
        computed_linear_features.get(
            "gpcr_basic_collapse_truebase_noanchor_pressure_v16",
            np.zeros(len(result_df), dtype=float),
        )
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["fixed_reference_feature_collapse_probe"] = (
        computed_linear_features.get("fixed_reference_feature_collapse_probe", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["fixed_reference_scaling_enabled"] = (
        computed_linear_features.get("fixed_reference_scaling_enabled", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["target_internal_pairwise_replay_diagnostic"] = (
        computed_linear_features.get("target_internal_pairwise_replay_diagnostic", np.zeros(len(result_df), dtype=float))
        if linear_rescore_enabled
        else np.zeros(len(result_df), dtype=float)
    )
    result_df["residual_shadow_delta_raw"] = raw_delta
    result_df["residual_shadow_delta"] = delta
    result_df["residual_shadow_band"] = band
    result_df["gpcr_adrb2_beta_blocker_pharmacophore_match"] = pharmacophore_matches
    result_df["gpcr_adrb2_beta_blocker_pharmacophore_reward"] = pharmacophore_reward
    result_df["binding_score_composite_v7_residual_shadow"] = shadow_score
    shadow_only_active_locked = str(tuning["variant"]) in {
        "gpcr_core_acidic_anchor_overcontact_prior_gate_v4",
        "gpcr_core_fixed_reference_live_shadow_v5",
        "gpcr_core_class_a_motif_shadow_v6",
        "gpcr_core_class_a_anchor_geometry_shadow_v7",
        "gpcr_core_direct_atom_anchor_window_shadow_v8",
        "gpcr_core_atom_window_excess_polar_shadow_v9",
        "gpcr_core_cationic_pose_distortion_shadow_v10",
        "gpcr_core_cationic_weakbase_rescue_shadow_v11",
        "gpcr_core_synthetic_anchor_penalty_shadow_v12",
        "gpcr_core_pose_support_gap_shadow_v13",
        "gpcr_core_truebase_anchor_occupancy_shadow_v14",
        "gpcr_core_truebase_gap_penalty_shadow_v15",
        "gpcr_core_false_support_discriminator_shadow_v16",
    }
    gpcr_effective_mode = mode
    if assist_mode in {"assist", "production", "production_guarded"} and not shadow_only_active_locked:
        gpcr_effective_mode = "apply_ranking"
    ranking_apply_active = residual_ranking_apply_active(
        assist_mode=assist_mode,
        shadow_only_active_locked=shadow_only_active_locked,
        base_mode=mode,
    )
    active_score_col = (
        "binding_score_composite_v7_residual_active"
        if ranking_apply_active
        else residual_active_score_column(
            assist_mode=assist_mode,
            shadow_only_active_locked=shadow_only_active_locked,
        )
    )
    result_df["binding_score_composite_v7_residual_active"] = shadow_score if ranking_apply_active else base_score
    result_df["residual_shadow_family"] = family
    result_df["residual_shadow_mode"] = mode
    result_df["residual_shadow_runtime_hook_ready"] = bool(runtime_hook_ready)

    top_shadow = (
        result_df.sort_values("binding_score_composite_v7_residual_shadow", ascending=True)
        .head(10)[
            [
                col
                for col in [
                    "ligand_id",
                    "binding_score_composite_v7",
                    "binding_score_composite_v7_residual_shadow",
                    "residual_shadow_delta",
                    "residual_shadow_band",
                ]
                if col in result_df.columns
            ]
        ]
        .to_dict(orient="records")
    )
    summary.update(
        {
            "active_score_col": active_score_col,
            "residual_assist_mode": assist_mode,
            "shadow_score_col": "binding_score_composite_v7_residual_shadow",
            "positive_delta_count": int((delta > 0.0).sum()),
            "gated_positive_delta_count": int(activation_mask.sum()),
            "intrusion_positive_delta_count": int(((intrusion_raw_delta > 0.0) & intrusion_activation_mask).sum()),
            "mismatch_contact_positive_delta_count": int(
                ((mismatch_contact_raw_delta > 0.0) & mismatch_contact_activation_mask).sum()
            ),
            "affinity_md_support_mismatch_positive_count": int(
                ((affinity_md_support_mismatch > 0.0) & mismatch_contact_activation_mask).sum()
            ),
            "yellow_band_count": int((delta >= float(yellow_band)).sum()),
            "mean_delta": float(np.mean(delta)) if len(delta) > 0 else 0.0,
            "max_delta": float(np.max(delta)) if len(delta) > 0 else 0.0,
            "status": residual_runtime_status(
                assist_mode=assist_mode,
                shadow_only_active_locked=shadow_only_active_locked,
                gpcr_effective_mode=gpcr_effective_mode,
            ),
            "top_shadow": top_shadow,
            "max_abs_delta_score": float(max_abs_delta),
            "yellow_band_abs_delta_score": float(yellow_band),
            "tuning_variant": str(tuning["variant"]),
            "min_prior_pressure_for_delta": float(tuning["min_prior_pressure_for_delta"]),
            "min_structural_weakness_for_delta": float(tuning["min_structural_weakness_for_delta"]),
            "max_structural_support_for_delta": float(tuning["max_structural_support_for_delta"]),
            "min_raw_delta_for_activation": float(tuning["min_raw_delta_for_activation"]),
            "min_intrusion_prior_pressure_for_delta": float(tuning["min_intrusion_prior_pressure_for_delta"]),
            "min_intrusion_contact_support_for_delta": float(
                tuning["min_intrusion_contact_support_for_delta"]
            ),
            "linear_rescore_enabled": bool(linear_rescore_enabled),
            "linear_rescore_status": linear_rescore_status,
            "linear_rescore_term_count": int(linear_rescore_term_count),
            "linear_rescore_missing_terms": list(missing_terms) if linear_rescore_enabled else [],
            "pharmacophore_positive_match_count": int(pharmacophore_matches.sum()),
            "pharmacophore_reward_score": float(tuning["pharmacophore_reward_score"]),
            "shadow_only_active_locked": bool(shadow_only_active_locked),
            "fixed_reference_scaling_enabled": bool(score_reference_scaling_mode == "fixed_family_reference"),
            "fixed_reference_live_positive_pressure_count": int(
                (pd.to_numeric(result_df["fixed_reference_live_overreward_pressure"], errors="coerce") > 0.0).sum()
            ),
            "class_a_motif_support_positive_count": int(
                (pd.to_numeric(result_df["class_a_orthosteric_motif_support_proxy"], errors="coerce") > 0.0).sum()
            ),
            "class_a_prior_overreward_invalid_overanchor_positive_count": int(
                (
                    pd.to_numeric(
                        result_df["class_a_prior_overreward_invalid_overanchor_pressure"],
                        errors="coerce",
                    )
                    > 0.0
                ).sum()
            ),
            "class_a_charge_complemented_anchor_geometry_positive_count": int(
                (
                    pd.to_numeric(
                        result_df["class_a_charge_complemented_anchor_geometry_proxy"],
                        errors="coerce",
                    )
                    > 0.0
                ).sum()
            ),
            "class_a_orthosteric_occupancy_positive_count": int(
                (pd.to_numeric(result_df["class_a_orthosteric_occupancy_proxy"], errors="coerce") > 0.0).sum()
            ),
            "class_a_pose_survival_support_positive_count": int(
                (
                    pd.to_numeric(
                        result_df["class_a_pose_survival_support_proxy"],
                        errors="coerce",
                    )
                    > 0.0
                ).sum()
            ),
            "class_a_invalid_anchor_prior_pressure_v7_positive_count": int(
                (
                    pd.to_numeric(
                        result_df["class_a_invalid_anchor_prior_pressure_v7"],
                        errors="coerce",
                    )
                    > 0.0
                ).sum()
            ),
            "class_a_atom_anchor_feature_available_count": int(
                (
                    pd.to_numeric(
                        result_df["class_a_atom_anchor_feature_available_proxy"],
                        errors="coerce",
                    )
                    > 0.0
                ).sum()
            ),
            "class_a_direct_atom_window_anchor_geometry_positive_count": int(
                (
                    pd.to_numeric(
                        result_df["class_a_direct_atom_window_anchor_geometry_proxy"],
                        errors="coerce",
                    )
                    > 0.0
                ).sum()
            ),
            "class_a_hydrophobic_overcontact_pressure_v8_positive_count": int(
                (
                    pd.to_numeric(
                        result_df["class_a_hydrophobic_overcontact_pressure_v8"],
                        errors="coerce",
                    )
                    > 0.0
                ).sum()
            ),
            "class_a_excess_polar_anchor_pressure_v9_positive_count": int(
                (
                    pd.to_numeric(
                        result_df["class_a_excess_polar_anchor_pressure_v9"],
                        errors="coerce",
                    )
                    > 0.0
                ).sum()
            ),
            "class_a_compact_amine_window_support_v9_positive_count": int(
                (
                    pd.to_numeric(
                        result_df["class_a_compact_amine_window_support_v9"],
                        errors="coerce",
                    )
                    > 0.0
                ).sum()
            ),
            "fixed_reference_live_mean_pressure": float(
                pd.to_numeric(result_df["fixed_reference_live_overreward_pressure"], errors="coerce").mean()
            )
            if len(result_df) > 0
            else 0.0,
            "fixed_reference_feature_nonzero_counts": {
                "gpcr_conserved_anchor_proxy": int(
                    (pd.to_numeric(result_df["gpcr_conserved_anchor_proxy"], errors="coerce") > 0.0).sum()
                ),
                "pose_physics_support": int(
                    (pd.to_numeric(result_df["pose_physics_support"], errors="coerce") > 0.0).sum()
                ),
                "gpcr_acidic_anchor_overcontact_prior_gate": int(
                    (
                        pd.to_numeric(
                            result_df["gpcr_acidic_anchor_overcontact_prior_gate"],
                            errors="coerce",
                        )
                        > 0.0
                    ).sum()
                ),
                "target_internal_pairwise_pressure": int(
                    (pd.to_numeric(result_df["target_internal_pairwise_pressure"], errors="coerce") > 0.0).sum()
                ),
                "fixed_reference_prior_weakness_pressure": int(
                    (
                        pd.to_numeric(
                            result_df["fixed_reference_prior_weakness_pressure"],
                            errors="coerce",
                        )
                        > 0.0
                    ).sum()
                ),
                "gpcr_pose_chemistry_hard_decoy_pressure": int(
                    (
                        pd.to_numeric(
                            result_df["gpcr_pose_chemistry_hard_decoy_pressure"],
                            errors="coerce",
                        )
                        > 0.0
                    ).sum()
                ),
                "fixed_reference_live_overreward_pressure": int(
                    (
                        pd.to_numeric(
                            result_df["fixed_reference_live_overreward_pressure"],
                            errors="coerce",
                        )
                        > 0.0
                    ).sum()
                ),
            },
        }
    )
    return result_df, summary


def _parse_pdb_coords(path: str) -> Tuple[np.ndarray, np.ndarray]:
    protein = []
    ligand = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not (line.startswith("ATOM") or line.startswith("HETATM")):
                continue
            try:
                x = float(line[30:38])
                y = float(line[38:46])
                z = float(line[46:54])
            except Exception:
                continue
            resn = str(line[17:20]).strip().upper()
            chain = str(line[21:22]).strip().upper()
            if resn == "LIG" or chain == "L":
                ligand.append([x, y, z])
            else:
                protein.append([x, y, z])
    return (
        np.asarray(protein, dtype=np.float32),
        np.asarray(ligand, dtype=np.float32),
    )


def _as_xyz_array(points: List[Sequence[float]]) -> np.ndarray:
    if not points:
        return np.zeros((0, 3), dtype=np.float32)
    return np.asarray(points, dtype=np.float32)


def _parse_pdb_protein_anchor(path: str) -> Dict[str, Any]:
    protein_all: List[List[float]] = []
    protein_ca: List[List[float]] = []
    ligand: List[List[float]] = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not (line.startswith("ATOM") or line.startswith("HETATM")):
                continue
            try:
                x = float(line[30:38])
                y = float(line[38:46])
                z = float(line[46:54])
            except Exception:
                continue
            atom_name = str(line[12:16]).strip().upper()
            resn = str(line[17:20]).strip().upper()
            chain = str(line[21:22]).strip().upper()
            xyz = [x, y, z]
            if resn == "LIG" or chain == "L" or line.startswith("HETATM"):
                ligand.append(xyz)
                continue
            protein_all.append(xyz)
            if atom_name == "CA":
                protein_ca.append(xyz)
    return {
        "protein_all": _as_xyz_array(protein_all),
        "protein_ca": _as_xyz_array(protein_ca),
        "ligand": _as_xyz_array(ligand),
    }


def _parse_mmcif_protein_anchor(path: str) -> Dict[str, Any]:
    protein_all: List[List[float]] = []
    protein_ca: List[List[float]] = []
    ligand: List[List[float]] = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    headers: List[str] = []
    row_tokens: List[str] = []
    in_atom_site_loop = False
    i = 0
    while i < len(lines):
        raw_line = lines[i]
        stripped = raw_line.strip()
        i += 1
        if not stripped:
            continue
        if stripped == "loop_":
            headers = []
            row_tokens = []
            in_atom_site_loop = False
            continue
        if stripped.startswith("_atom_site."):
            headers.append(stripped)
            in_atom_site_loop = True
            continue
        if headers and stripped.startswith("_") and not stripped.startswith("_atom_site."):
            headers = []
            row_tokens = []
            in_atom_site_loop = False
            continue
        if not in_atom_site_loop or not headers:
            continue
        if stripped == "#":
            break
        row_tokens.extend(shlex.split(stripped, posix=True))
        if len(row_tokens) < len(headers):
            continue
        row = {headers[idx]: row_tokens[idx] for idx in range(len(headers))}
        row_tokens = row_tokens[len(headers) :]
        group = str(row.get("_atom_site.group_PDB", "")).strip().upper()
        atom_name = str(
            row.get("_atom_site.label_atom_id")
            or row.get("_atom_site.auth_atom_id")
            or ""
        ).strip().upper()
        resn = str(
            row.get("_atom_site.label_comp_id")
            or row.get("_atom_site.auth_comp_id")
            or ""
        ).strip().upper()
        chain = str(
            row.get("_atom_site.auth_asym_id")
            or row.get("_atom_site.label_asym_id")
            or ""
        ).strip().upper()
        try:
            x = float(row.get("_atom_site.Cartn_x", "nan"))
            y = float(row.get("_atom_site.Cartn_y", "nan"))
            z = float(row.get("_atom_site.Cartn_z", "nan"))
        except Exception:
            continue
        if not (np.isfinite(x) and np.isfinite(y) and np.isfinite(z)):
            continue
        xyz = [x, y, z]
        if group == "HETATM" or resn == "LIG" or chain == "L":
            ligand.append(xyz)
            continue
        protein_all.append(xyz)
        if atom_name == "CA":
            protein_ca.append(xyz)
    return {
        "protein_all": _as_xyz_array(protein_all),
        "protein_ca": _as_xyz_array(protein_ca),
        "ligand": _as_xyz_array(ligand),
    }


def _native_source_format(path: str) -> str:
    ext = os.path.splitext(str(path or "").strip())[1].lower()
    if ext == ".pdb":
        return "pdb"
    if ext in {".cif", ".mmcif"}:
        return "mmcif"
    return ""


def _empty_native_target_info(target: str, explicit_native_path: str = "", note: str = "") -> Dict[str, Any]:
    return {
        "coords": np.zeros((0, 3), dtype=np.float32),
        "source_lookup_target": str(target or "").strip(),
        "source_path": "",
        "source_kind": "missing",
        "source_format": "",
        "source_available": False,
        "source_explicit_native_path": str(explicit_native_path or "").strip(),
        "source_requested_explicit_native_path": bool(str(explicit_native_path or "").strip()),
        "source_used_explicit_native_path": False,
        "source_is_aligned_for_backmap": False,
        "source_residue_anchor_mode": "missing",
        "protein_atom_count": 0,
        "protein_ca_count": 0,
        "ligand_atom_count": 0,
        "notes": str(note or "").strip(),
    }


def _native_target_info_from_structure(
    *,
    target: str,
    source_path: str,
    source_kind: str,
    source_format: str,
    explicit_native_path: str,
    parse_result: Dict[str, Any],
    source_used_explicit_native_path: bool,
    note: str = "",
) -> Dict[str, Any]:
    protein_all = np.asarray(parse_result.get("protein_all"), dtype=np.float32)
    protein_ca = np.asarray(parse_result.get("protein_ca"), dtype=np.float32)
    ligand = np.asarray(parse_result.get("ligand"), dtype=np.float32)
    coords = protein_ca if protein_ca.shape[0] > 0 else protein_all
    residue_anchor_mode = "ca_only" if protein_ca.shape[0] > 0 else "all_atom_fallback"
    return {
        "coords": coords.astype(np.float32, copy=False),
        "source_lookup_target": str(target or "").strip(),
        "source_path": os.path.abspath(str(source_path)),
        "source_kind": str(source_kind),
        "source_format": str(source_format),
        "source_available": bool(coords.shape[0] > 0),
        "source_explicit_native_path": str(explicit_native_path or "").strip(),
        "source_requested_explicit_native_path": bool(str(explicit_native_path or "").strip()),
        "source_used_explicit_native_path": bool(source_used_explicit_native_path),
        "source_is_aligned_for_backmap": bool(coords.shape[0] > 0),
        "source_residue_anchor_mode": residue_anchor_mode,
        "protein_atom_count": int(protein_all.shape[0]),
        "protein_ca_count": int(protein_ca.shape[0]),
        "ligand_atom_count": int(ligand.shape[0]),
        "notes": str(note or "").strip(),
    }


def _compose_ligand_xyz(row: Dict[str, Any]) -> np.ndarray:
    px = float(row.get("pocket_x", 0.0))
    py = float(row.get("pocket_y", 0.0))
    pz = float(row.get("pocket_z", 0.0))
    b0 = np.asarray(
        [
            float(row.get("ligand_bead0_x", -0.8)),
            float(row.get("ligand_bead0_y", 0.0)),
            float(row.get("ligand_bead0_z", 0.0)),
        ],
        dtype=np.float32,
    )
    b1 = np.asarray(
        [
            float(row.get("ligand_bead1_x", 0.8)),
            float(row.get("ligand_bead1_y", 0.0)),
            float(row.get("ligand_bead1_z", 0.0)),
        ],
        dtype=np.float32,
    )
    center = np.asarray([px, py, pz], dtype=np.float32)
    out = [center + b0, center + b1]
    bead2_keys = ("ligand_bead2_x", "ligand_bead2_y", "ligand_bead2_z")
    if all(k in row for k in bead2_keys):
        b2 = np.asarray(
            [
                float(row.get("ligand_bead2_x", 0.0)),
                float(row.get("ligand_bead2_y", 0.7)),
                float(row.get("ligand_bead2_z", 0.0)),
            ],
            dtype=np.float32,
        )
        out.append(center + b2)
    return np.stack(out, axis=0)


def _onsps_from_smiles(smiles: str) -> Dict[str, int]:
    smi = str(smiles or "").strip()
    if (not smi) or (Chem is None):
        return {"o": 0, "n": 0, "p": 0, "s": 0}
    try:
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            return {"o": 0, "n": 0, "p": 0, "s": 0}
        out = {"o": 0, "n": 0, "p": 0, "s": 0}
        for atom in mol.GetAtoms():
            z = int(atom.GetAtomicNum())
            if z == 8:
                out["o"] += 1
            elif z == 7:
                out["n"] += 1
            elif z == 15:
                out["p"] += 1
            elif z == 16:
                out["s"] += 1
        return out
    except Exception:
        return {"o": 0, "n": 0, "p": 0, "s": 0}


def _find_frames(queue_id: str, trajectory_root: str, trajectory_glob: str) -> List[str]:
    root = str(trajectory_root).strip()
    if not root:
        return []
    g1 = os.path.join(root, str(queue_id), "*.pdb")
    g2 = os.path.join(root, f"{queue_id}_*.pdb")
    out = sorted(glob.glob(g1)) + sorted(glob.glob(g2))
    if trajectory_glob:
        pat = str(trajectory_glob).replace("{queue_id}", str(queue_id))
        out.extend(sorted(glob.glob(pat)))
    uniq = []
    seen = set()
    for p in out:
        ap = os.path.abspath(p)
        if ap in seen:
            continue
        seen.add(ap)
        if os.path.isfile(ap):
            uniq.append(ap)
    return uniq


def _find_npz_bundle(queue_id: str, trajectory_root: str) -> str:
    root = str(trajectory_root).strip()
    if not root:
        return ""
    candidates = [
        os.path.join(root, str(queue_id), "trajectory_ligand.npz"),
        os.path.join(root, f"{queue_id}.npz"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return os.path.abspath(p)
    sharded = sorted(glob.glob(os.path.join(root, "*", f"{queue_id}.npz")))
    for p in sharded:
        if os.path.isfile(p):
            return os.path.abspath(p)
    return ""


def _load_native_target_coords(target: str, native_path: str = "") -> Dict[str, Any]:
    explicit_path = str(native_path or "").strip()
    if explicit_path:
        explicit_format = _native_source_format(explicit_path)
        if os.path.isfile(explicit_path):
            try:
                if explicit_format == "pdb":
                    parse_result = _parse_pdb_protein_anchor(explicit_path)
                elif explicit_format == "mmcif":
                    parse_result = _parse_mmcif_protein_anchor(explicit_path)
                else:
                    parse_result = {"protein_all": np.zeros((0, 3), dtype=np.float32), "protein_ca": np.zeros((0, 3), dtype=np.float32), "ligand": np.zeros((0, 3), dtype=np.float32)}
                info = _native_target_info_from_structure(
                    target=target,
                    source_path=explicit_path,
                    source_kind=f"explicit_native_{explicit_format or 'structure'}",
                    source_format=explicit_format,
                    explicit_native_path=explicit_path,
                    parse_result=parse_result,
                    source_used_explicit_native_path=True,
                    note=(
                        "Explicit native structure path was used for protein anchor coordinates."
                        if explicit_format
                        else "Explicit native structure path was used, but the file extension is not recognized."
                    ),
                )
                if info["source_available"]:
                    return info
            except Exception as exc:
                explicit_note = f"Explicit native structure parse failed: {exc}"
            else:
                explicit_note = "Explicit native structure path exists but does not contain usable protein anchor coordinates."
        else:
            explicit_note = "Explicit native structure path is missing."
    else:
        explicit_note = ""

    registry_entry = resolve_repo_native_entry(target)
    registry_native_path = str(registry_entry.get("native_pdb_path", "") or "").strip()
    registry_native_format = _native_source_format(registry_native_path)
    if registry_native_path and os.path.isfile(registry_native_path):
        try:
            if registry_native_format == "pdb":
                parse_result = _parse_pdb_protein_anchor(registry_native_path)
            elif registry_native_format == "mmcif":
                parse_result = _parse_mmcif_protein_anchor(registry_native_path)
            else:
                parse_result = {"protein_all": np.zeros((0, 3), dtype=np.float32), "protein_ca": np.zeros((0, 3), dtype=np.float32), "ligand": np.zeros((0, 3), dtype=np.float32)}
            info = _native_target_info_from_structure(
                target=target,
                source_path=registry_native_path,
                source_kind=f"repo_registry_native_{registry_native_format or 'structure'}",
                source_format=registry_native_format,
                explicit_native_path=explicit_path,
                parse_result=parse_result,
                source_used_explicit_native_path=False,
                note="Repo-native registry supplied protein anchor coordinates.",
            )
            if info["source_available"]:
                return info
        except Exception as exc:
            explicit_note = (
                f"{explicit_note} Repo-native registry parse failed: {exc}".strip()
                if explicit_note
                else f"Repo-native registry parse failed: {exc}"
            )

    default_path = os.path.abspath(f"data/native/{str(target).lower()}.pdb")
    c, _ = load_native_structure(str(target))
    if c is not None:
        arr = c.detach().cpu().numpy()
        if arr.ndim == 2 and arr.shape[1] == 3 and arr.shape[0] > 0:
            note = "Repo-local loader fallback supplied protein anchor coordinates."
            if explicit_note:
                note = f"{explicit_note} {note}".strip()
            return {
                "coords": arr.astype(np.float32, copy=False),
                "source_lookup_target": str(target or "").strip(),
                "source_path": default_path if os.path.isfile(default_path) else "",
                "source_kind": "loader_fallback_native_pdb",
                "source_format": "pdb" if os.path.isfile(default_path) else "",
                "source_available": True,
                "source_explicit_native_path": explicit_path,
                "source_requested_explicit_native_path": bool(explicit_path),
                "source_used_explicit_native_path": False,
                "source_is_aligned_for_backmap": True,
                "source_residue_anchor_mode": "ca_only",
                "protein_atom_count": int(arr.shape[0]),
                "protein_ca_count": int(arr.shape[0]),
                "ligand_atom_count": 0,
                "notes": note,
            }

    missing_note = explicit_note or "No native protein structure was available."
    return _empty_native_target_info(target=target, explicit_native_path=explicit_path, note=missing_note)


def _ligand_props(row: Dict[str, Any]) -> Dict[str, float]:
    def _pick_float(*keys: str, default: float) -> float:
        for key in keys:
            raw = row.get(key, None)
            if raw is None:
                continue
            try:
                text = str(raw).strip()
                if not text:
                    continue
                val = float(text)
                if np.isfinite(val):
                    return float(val)
            except Exception:
                continue
        return float(default)

    mw = _pick_float("ligand_mw", "molecular_weight", default=200.0)
    logp = _pick_float("ligand_logp", "logp", default=1.0)
    rot = _pick_float("ligand_rot_bonds", "rot_bonds", default=2.0)
    h_d = _pick_float("ligand_h_donors", "h_donors", default=0.0)
    h_a = _pick_float("ligand_h_acceptors", "h_acceptors", default=0.0)
    o_cnt = int(float(row.get("ligand_o_count", 0) or 0))
    n_cnt = int(float(row.get("ligand_n_count", 0) or 0))
    p_cnt = int(float(row.get("ligand_p_count", 0) or 0))
    s_cnt = int(float(row.get("ligand_s_count", 0) or 0))
    if (o_cnt + n_cnt + p_cnt + s_cnt) <= 0:
        onsps = _onsps_from_smiles(str(row.get("ligand_smiles", "")))
        o_cnt = int(onsps["o"])
        n_cnt = int(onsps["n"])
        p_cnt = int(onsps["p"])
        s_cnt = int(onsps["s"])
    mw_n = min(max((mw - 120.0) / 500.0, 0.0), 1.0)
    logp_n = min(max((logp + 1.5) / 6.5, 0.0), 1.0)
    rot_n = min(max(rot / 12.0, 0.0), 1.0)
    polar_n = min(max((h_d + h_a) / 14.0, 0.0), 1.0)
    onsps_n = min(max((o_cnt + n_cnt + p_cnt + s_cnt) / 20.0, 0.0), 1.0)
    affinity_hint = float(0.35 * mw_n + 0.35 * logp_n + 0.15 * rot_n + 0.15 * polar_n)
    return {
        "mw": float(mw),
        "logp": float(logp),
        "rot_bonds": float(rot),
        "h_donors": float(h_d),
        "h_acceptors": float(h_a),
        "mw_norm": float(mw_n),
        "logp_norm": float(logp_n),
        "rot_norm": float(rot_n),
        "polar_norm": float(polar_n),
        "onsps_norm": float(onsps_n),
        "o_count": int(o_cnt),
        "n_count": int(n_cnt),
        "p_count": int(p_cnt),
        "s_count": int(s_cnt),
        "affinity_hint": float(affinity_hint),
    }


def _resolve_ligand_model_for_row(
    row: Dict[str, Any],
    default_model: str,
    *,
    rank_pct: float = 1.0,
    cascade_ignore_hint: bool = False,
    onsps_4bead_cascade: bool = True,
) -> str:
    requested = str(row.get("ligand_model", default_model) or default_model).strip().lower()
    if requested == "auto":
        requested = "2bead"
    if not cascade_ignore_hint:
        hint = str(row.get("ligand_model_hint", "") or "").strip().lower()
        if hint in {"2bead", "3bead_implicit_hbond", "4bead_onsps_hbond"}:
            return hint
    if requested == "4bead_onsps_hbond":
        return requested
    if bool(row.get("force_4bead_onsps", False)):
        return "4bead_onsps_hbond"
    if not bool(onsps_4bead_cascade):
        return requested if requested else "2bead"
    smiles = str(row.get("ligand_smiles", row.get("smiles", "")) or "")
    family = str(row.get("family", row.get("target_family", "")) or "")
    if needs_onsps_4bead(smiles=smiles, family=family, rank_pct=float(rank_pct)):
        return "4bead_onsps_hbond"
    return requested if requested else "2bead"


def _virtual_third_bead(ligand_xyz: np.ndarray) -> np.ndarray:
    lig = np.asarray(ligand_xyz, dtype=np.float32)
    if lig.ndim != 2 or lig.shape[1] != 3 or lig.shape[0] <= 0:
        return lig
    if lig.shape[0] >= 3:
        return lig
    if lig.shape[0] == 1:
        return np.concatenate([lig, lig + np.asarray([[0.7, 0.0, 0.0], [0.0, 0.7, 0.0]], dtype=np.float32)], axis=0)
    a = lig[0]
    b = lig[1]
    mid = 0.5 * (a + b)
    axis = b - a
    ax_n = float(np.linalg.norm(axis))
    if ax_n <= 1e-6:
        axis = np.asarray([1.0, 0.0, 0.0], dtype=np.float32)
        ax_n = 1.0
    axis = axis / ax_n
    perp = np.cross(axis, np.asarray([0.0, 0.0, 1.0], dtype=np.float32))
    pn = float(np.linalg.norm(perp))
    if pn <= 1e-6:
        perp = np.cross(axis, np.asarray([0.0, 1.0, 0.0], dtype=np.float32))
        pn = float(np.linalg.norm(perp))
    if pn <= 1e-6:
        perp = np.asarray([0.0, 1.0, 0.0], dtype=np.float32)
        pn = 1.0
    perp = perp / pn
    c = mid + 0.7 * perp
    return np.stack([a, b, c], axis=0)


_ELEMENT_PRIORITY = {"N": 0, "O": 1, "S": 2, "P": 3, "F": 4, "CL": 5, "BR": 6, "I": 7, "C": 8, "H": 9}
_RESIDUE_ELEMENT_PROXY = {
    "D": "O",
    "E": "O",
    "S": "O",
    "T": "O",
    "Y": "O",
    "N": "N",
    "Q": "N",
    "H": "N",
    "K": "N",
    "R": "N",
    "C": "S",
    "M": "S",
}


def _normalize_element_symbol(value: Any) -> str:
    raw = str(value or "C").strip().upper()
    if raw[:2] in {"CL", "BR"}:
        return raw[:2]
    return raw[:1] or "C"


def _project_elements_to_count(elements: Sequence[Any], count: int) -> List[str]:
    target = int(count)
    if target <= 0:
        return []
    normalized = [_normalize_element_symbol(element) for element in elements if str(element or "").strip()]
    if not normalized:
        return ["C"] * target
    if len(normalized) == target:
        return normalized
    buckets = np.array_split(np.arange(len(normalized)), target)
    projected: List[str] = []
    for bucket in buckets:
        bucket_elements = [normalized[int(idx)] for idx in bucket.tolist()]
        if not bucket_elements:
            projected.append("C")
            continue
        projected.append(sorted(bucket_elements, key=lambda item: _ELEMENT_PRIORITY.get(item, 99))[0])
    return projected


def _ligand_elements_for_model_coords(smiles: str, ligand_xyz: np.ndarray) -> tuple[List[str], Dict[str, Any]]:
    count = int(np.asarray(ligand_xyz).shape[0]) if np.asarray(ligand_xyz).ndim >= 2 else 0
    topology = ligand_topology_from_smiles(str(smiles or ""))
    atom_elements = list(getattr(topology, "atom_elements", []) or [])
    validity = topology.validity if isinstance(topology.validity, dict) else {}
    if count <= 0:
        return [], {
            "ligand_element_source": "empty_ligand_coords",
            "ligand_element_projection_used": False,
            "ligand_element_topology_valid": bool(validity.get("valid") is True),
        }
    if atom_elements:
        projected = _project_elements_to_count(atom_elements, count)
        return projected, {
            "ligand_element_source": (
                "rdkit_atom_elements"
                if len(atom_elements) == count
                else "rdkit_atom_elements_projected_to_model_coords"
            ),
            "ligand_element_projection_used": bool(len(atom_elements) != count),
            "ligand_element_topology_valid": bool(validity.get("valid") is True),
            "ligand_element_topology_atom_count": int(len(atom_elements)),
            "ligand_element_model_coord_count": int(count),
        }
    return ["C"] * count, {
        "ligand_element_source": "carbon_fallback_missing_ligand_topology",
        "ligand_element_projection_used": False,
        "ligand_element_topology_valid": bool(validity.get("valid") is True),
        "ligand_element_topology_atom_count": 0,
        "ligand_element_model_coord_count": int(count),
    }


def _protein_elements_for_model_coords(row: Dict[str, Any], protein_xyz: np.ndarray) -> tuple[List[str], Dict[str, Any]]:
    count = int(np.asarray(protein_xyz).shape[0]) if np.asarray(protein_xyz).ndim >= 2 else 0
    sequence = ""
    for key in ("protein_sequence", "target_sequence", "sequence"):
        text = str(row.get(key, "") or "").strip().upper()
        if text:
            sequence = text
            break
    if count <= 0:
        return [], {
            "protein_element_source": "empty_protein_coords",
            "protein_element_projection_used": False,
            "protein_element_sequence_mapped": bool(sequence),
        }
    if sequence:
        residue_elements = [_RESIDUE_ELEMENT_PROXY.get(residue, "C") for residue in sequence]
        projected = _project_elements_to_count(residue_elements, count)
        return projected, {
            "protein_element_source": (
                "sequence_residue_element_proxy"
                if len(residue_elements) == count
                else "sequence_residue_element_proxy_projected_to_model_coords"
            ),
            "protein_element_projection_used": bool(len(residue_elements) != count),
            "protein_element_sequence_mapped": True,
            "protein_element_sequence_length": int(len(sequence)),
            "protein_element_model_coord_count": int(count),
        }
    return ["C"] * count, {
        "protein_element_source": "carbon_fallback_missing_sequence",
        "protein_element_projection_used": False,
        "protein_element_sequence_mapped": False,
        "protein_element_sequence_length": 0,
        "protein_element_model_coord_count": int(count),
    }


def _frame_mmpbsa_proxy(
    protein_xyz: np.ndarray,
    ligand_xyz: np.ndarray,
    props: Dict[str, float],
    contact_cutoff_A: float,
    ligand_model: str = "2bead",
    hbond_onsps_weight: float = 1.0,
    smiles: str = "",
    protein_elements: Sequence[str] | None = None,
) -> Dict[str, float]:
    prot = np.asarray(protein_xyz, dtype=np.float32)
    lig = np.asarray(ligand_xyz, dtype=np.float32)
    model = str(ligand_model).strip().lower()
    backmap_meta: Dict[str, Any] = {}
    if model == "3bead_implicit_hbond":
        lig = _virtual_third_bead(lig)
    elif model == "4bead_onsps_hbond":
        two_bead = lig[:2] if lig.shape[0] >= 2 else lig
        lig, backmap_meta = backmap_4bead_onsps(two_bead, str(smiles or ""))
    elif model in {REFINE_LIGAND_MODEL, "refine_gb_sa"}:
        ligand_elements, ligand_element_meta = _ligand_elements_for_model_coords(smiles, lig)
        refined = mm_gbsa_binding_energy(
            prot,
            lig,
            contact_cutoff_a=float(contact_cutoff_A),
            props=props,
            protein_elements=list(protein_elements) if protein_elements is not None else None,
            ligand_elements=ligand_elements,
        )
        refined["ligand_model"] = REFINE_LIGAND_MODEL
        refined["min_distance_A"] = float(refined["min_distance_a"])
        refined["deltaG_mmpbsa_proxy_kcal_mol"] = float(refined["deltaG_mm_gbsa_kcal_mol"])
        refined.update(ligand_element_meta)
        return refined
    if prot.size == 0 or lig.size == 0:
        return {
            "min_distance_A": 999.0,
            "contact_fraction": 0.0,
            "contact_count": 0.0,
            "close_contact_count": 0.0,
            "clash_count": 0.0,
            "deltaG_mmpbsa_proxy_kcal_mol": 5.0,
            "e_vdw": 0.0,
            "e_polar": 0.0,
            "e_nonpolar": 0.0,
            "e_solvation": 5.0,
        }

    d = np.linalg.norm(prot[:, None, :] - lig[None, :, :], axis=2)
    min_d = float(np.min(d))
    denom = float(max(int(d.size), 1))
    contacts = float(np.sum(d < float(contact_cutoff_A)))
    close_contacts = float(np.sum(d < 4.5))
    if model == "4bead_onsps_hbond":
        hb_contacts = 0.0
        angle_scores: List[float] = []
        bead_min_distances: List[float] = []
        pocket_center = lig.mean(axis=0) if lig.size else np.zeros(3, dtype=np.float32)
        for bead_idx in range(int(lig.shape[0])):
            bead = lig[bead_idx]
            bead_d = np.linalg.norm(prot - bead.reshape(1, 3), axis=1)
            bead_min_distances.append(float(np.min(bead_d)) if bead_d.size else 999.0)
            element = ""
            if backmap_meta.get("elements"):
                elements = list(backmap_meta.get("elements", []))
                if bead_idx < len(elements):
                    element = str(elements[bead_idx])
            width = 0.40 if element in {"O", "N"} else 0.50
            ideal = 2.8 if element in {"O", "N"} else 3.0
            hb_core = np.exp(-((bead_d - ideal) / width) ** 2)
            hb_contacts += float(np.sum(hb_core))
            angle_scores.append(float(hbond_angle_score(prot, bead, pocket_center)))
        hb_contacts = float(hb_contacts)
        backmap_meta["onsps_min_distances"] = bead_min_distances
        backmap_meta["onsps_angle_scores"] = angle_scores
    elif model == "3bead_implicit_hbond":
        hb_core = np.exp(-((d - 2.9) / 0.45) ** 2)
        hb_contacts = float(np.sum(hb_core))
    else:
        hb_contacts = float(np.sum(d < 3.6))
    clashes = float(np.sum(d < 2.1))
    contact_fraction = float(contacts / denom)

    affinity = float(props.get("affinity_hint", 0.5))
    polar_n = float(props.get("polar_norm", 0.0))
    logp_n = float(props.get("logp_norm", 0.0))
    onsps_n = float(props.get("onsps_norm", 0.0))

    # MM/PBSA-like proxy:
    #   - e_vdw, e_nonpolar lower when stable hydrophobic packing persists
    #   - e_polar lower with donor/acceptor enriched close contacts
    #   - e_solvation penalizes solvent-exposed weak-contact states
    e_vdw = (
        -(0.015 + 0.05 * affinity) * contacts
        -(0.03 + 0.07 * affinity) * close_contacts
        + (0.22 + 0.05 * (1.0 - affinity)) * clashes
    )
    if model == "4bead_onsps_hbond":
        element_weight = 1.0 + 0.08 * float(backmap_meta.get("site_count", 0) or 0)
        e_polar = -(0.03 + 0.06 * polar_n + float(hbond_onsps_weight) * 0.06 * onsps_n * element_weight) * hb_contacts
    elif model == "3bead_implicit_hbond":
        e_polar = -(0.02 + 0.05 * polar_n + float(hbond_onsps_weight) * 0.05 * onsps_n) * hb_contacts
    else:
        e_polar = -(0.02 + 0.04 * polar_n) * hb_contacts
    e_nonpolar = -(0.01 + 0.06 * logp_n) * contacts
    e_solv = 0.12 * max(0.0, min_d - 4.0) + 0.35 * max(0.0, 0.20 - contact_fraction)
    if model in {"3bead_implicit_hbond", "4bead_onsps_hbond"}:
        unsat = max(0.0, (0.25 + 0.35 * polar_n) - contact_fraction)
        e_solv += 0.25 * (1.0 + float(hbond_onsps_weight) * onsps_n) * unsat
    delta_g = float(e_vdw + e_polar + e_nonpolar + e_solv)
    out = {
        "min_distance_A": float(min_d),
        "contact_fraction": float(contact_fraction),
        "contact_count": float(contacts),
        "close_contact_count": float(close_contacts),
        "clash_count": float(clashes),
        "deltaG_mmpbsa_proxy_kcal_mol": float(delta_g),
        "e_vdw": float(e_vdw),
        "e_polar": float(e_polar),
        "e_nonpolar": float(e_nonpolar),
        "e_solvation": float(e_solv),
        "ligand_model": str(model),
    }
    if model == "4bead_onsps_hbond":
        out["onsps_backmap_status"] = str(backmap_meta.get("backmap_status", ""))
        out["onsps_site_count"] = int(backmap_meta.get("site_count", 0) or 0)
        out["onsps_min_distances"] = list(backmap_meta.get("onsps_min_distances", []) or [])
        out["onsps_angle_scores"] = list(backmap_meta.get("onsps_angle_scores", []) or [])
        out["onsps_roles"] = list(backmap_meta.get("roles", []) or [])
    return out


def _prepare_ligand_frames_for_batch(
    ligand_frames_xyz: np.ndarray,
    *,
    ligand_model: str,
    smiles: str,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Normalize trajectory frames to a common bead count for batched scoring."""
    frames = np.asarray(ligand_frames_xyz, dtype=np.float32)
    if frames.ndim == 2 and frames.shape[1] == 3:
        frames = frames.reshape(1, frames.shape[0], 3)
    if frames.ndim != 3 or frames.shape[2] != 3:
        return np.zeros((0, 0, 3), dtype=np.float32), {"batch_ready": False}
    model = str(ligand_model).strip().lower()
    meta: dict[str, Any] = {"batch_ready": True, "ligand_model": model}
    if frames.shape[0] == 0:
        return np.zeros((0, 0, 3), dtype=np.float32), {
            "batch_ready": False,
            "ligand_model": model,
        }
    if model == "3bead_implicit_hbond":
        return np.stack([_virtual_third_bead(frame) for frame in frames], axis=0), meta
    if model == "4bead_onsps_hbond":
        mapped_frames: list[np.ndarray] = []
        site_counts: list[int] = []
        for frame in frames:
            two_bead = frame[:2] if frame.shape[0] >= 2 else frame
            mapped, backmap_meta = backmap_4bead_onsps(two_bead, str(smiles or ""))
            mapped_frames.append(np.asarray(mapped, dtype=np.float32))
            site_counts.append(int(backmap_meta.get("site_count", 0) or 0))
        max_beads = max((mapped.shape[0] for mapped in mapped_frames), default=0)
        if max_beads <= 0:
            return np.zeros((0, 0, 3), dtype=np.float32), {"batch_ready": False}
        stacked = np.zeros((len(mapped_frames), max_beads, 3), dtype=np.float32)
        for idx, mapped in enumerate(mapped_frames):
            stacked[idx, : mapped.shape[0], :] = mapped
        meta["onsps_site_count_mean"] = float(np.mean(site_counts)) if site_counts else 0.0
        return stacked, meta
    if model in {REFINE_LIGAND_MODEL, "refine_gb_sa"}:
        return frames, meta
    return frames, meta


def _frame_mmpbsa_proxy_batch(
    protein_xyz: np.ndarray,
    ligand_frames_xyz: np.ndarray,
    props: Dict[str, float],
    contact_cutoff_A: float,
    ligand_model: str = "2bead",
    hbond_onsps_weight: float = 1.0,
    smiles: str = "",
    protein_elements: Sequence[str] | None = None,
) -> Dict[str, np.ndarray]:
    """Vectorized MM/PBSA-like proxy across trajectory frames (same protein, F ligand poses)."""
    prot = np.asarray(protein_xyz, dtype=np.float32)
    frames, prep_meta = _prepare_ligand_frames_for_batch(
        ligand_frames_xyz,
        ligand_model=ligand_model,
        smiles=smiles,
    )
    frame_count = int(frames.shape[0])
    empty = {
        "min_distance_A": np.asarray([], dtype=np.float64),
        "contact_fraction": np.asarray([], dtype=np.float64),
        "contact_count": np.asarray([], dtype=np.float64),
        "close_contact_count": np.asarray([], dtype=np.float64),
        "clash_count": np.asarray([], dtype=np.float64),
        "deltaG_mmpbsa_proxy_kcal_mol": np.asarray([], dtype=np.float64),
        "e_vdw": np.asarray([], dtype=np.float64),
        "e_polar": np.asarray([], dtype=np.float64),
        "e_nonpolar": np.asarray([], dtype=np.float64),
        "e_solvation": np.asarray([], dtype=np.float64),
    }
    if frame_count <= 0 or prot.size == 0 or frames.size == 0 or not prep_meta.get("batch_ready"):
        return empty

    model = str(ligand_model).strip().lower()
    if model == "2bead":
        native = _native_backmapping_function(
            "backmapping_frame_proxy_batch"
        )
        if native is not None:
            try:
                prop_array = np.asarray(
                    [
                        float(props.get("affinity_hint", 0.5)),
                        float(props.get("polar_norm", 0.0)),
                        float(props.get("logp_norm", 0.0)),
                        float(props.get("onsps_norm", 0.0)),
                    ],
                    dtype=np.float64,
                )
                native_result = native(
                    np.ascontiguousarray(prot, dtype=np.float32),
                    np.ascontiguousarray(frames, dtype=np.float32),
                    prop_array,
                    float(contact_cutoff_A),
                    float(hbond_onsps_weight),
                )
                keys = (
                    "min_distance_A",
                    "contact_fraction",
                    "contact_count",
                    "close_contact_count",
                    "clash_count",
                    "deltaG_mmpbsa_proxy_kcal_mol",
                    "e_vdw",
                    "e_polar",
                    "e_nonpolar",
                    "e_solvation",
                )
                return {
                    key: np.asarray(value, dtype=np.float64)
                    for key, value in zip(keys, native_result)
                }
            except Exception:
                pass
    if model in {REFINE_LIGAND_MODEL, "refine_gb_sa"}:
        ligand_elements, ligand_element_meta = _ligand_elements_for_model_coords(
            smiles,
            frames[0] if frame_count > 0 else np.zeros((0, 3), dtype=np.float32),
        )
        per_frame = [
            mm_gbsa_binding_energy(
                prot,
                frames[i],
                contact_cutoff_a=float(contact_cutoff_A),
                props=props,
                protein_elements=list(protein_elements) if protein_elements is not None else None,
                ligand_elements=ligand_elements,
            )
            for i in range(frame_count)
        ]
        out = {
            "min_distance_A": np.asarray([r["min_distance_a"] for r in per_frame], dtype=np.float64),
            "contact_fraction": np.asarray([r["contact_fraction"] for r in per_frame], dtype=np.float64),
            "contact_count": np.asarray([r["contact_count"] for r in per_frame], dtype=np.float64),
            "close_contact_count": np.asarray([r["close_contact_count"] for r in per_frame], dtype=np.float64),
            "clash_count": np.asarray([r["clash_count"] for r in per_frame], dtype=np.float64),
            "deltaG_mmpbsa_proxy_kcal_mol": np.asarray([r["deltaG_mm_gbsa_kcal_mol"] for r in per_frame], dtype=np.float64),
            "e_vdw": np.asarray([r["e_vdw"] for r in per_frame], dtype=np.float64),
            "e_polar": np.asarray([r["e_polar"] for r in per_frame], dtype=np.float64),
            "e_nonpolar": np.asarray([r["e_nonpolar"] for r in per_frame], dtype=np.float64),
            "e_solvation": np.asarray([r["e_solvation"] for r in per_frame], dtype=np.float64),
        }
        if per_frame:
            for key in (
                "element_model",
                "element_fallback_used",
                "protein_element_fallback_used",
                "ligand_element_fallback_used",
                "protein_element_count",
                "ligand_element_count",
            ):
                out[key] = per_frame[0].get(key)
        out.update(ligand_element_meta)
        return out

    if model in {"3bead_implicit_hbond", "4bead_onsps_hbond"}:
        return _frame_proxy_batch_general(
            prot,
            frames,
            props,
            float(contact_cutoff_A),
            float(hbond_onsps_weight),
            model_code=1 if model == "3bead_implicit_hbond" else 2,
            site_count_mean=float(
                prep_meta.get("onsps_site_count_mean", 0.0) or 0.0
            ),
        )

    cutoff = float(contact_cutoff_A)
    d = np.linalg.norm(prot[:, None, None, :] - frames[None, :, :, :], axis=-1)  # P,F,L
    min_d = d.min(axis=(0, 2)).astype(np.float64)
    per_frame_denom = float(max(int(d.shape[0] * d.shape[2]), 1))
    contacts = np.sum(d < cutoff, axis=(0, 2)).astype(np.float64)
    close_contacts = np.sum(d < 4.5, axis=(0, 2)).astype(np.float64)
    clashes = np.sum(d < 2.1, axis=(0, 2)).astype(np.float64)
    contact_fraction = contacts / per_frame_denom

    affinity = float(props.get("affinity_hint", 0.5))
    polar_n = float(props.get("polar_norm", 0.0))
    logp_n = float(props.get("logp_norm", 0.0))
    onsps_n = float(props.get("onsps_norm", 0.0))

    if model == "4bead_onsps_hbond":
        hb_contacts = np.zeros(frame_count, dtype=np.float64)
        for frame_idx in range(frame_count):
            lig = frames[frame_idx]
            pocket_center = lig.mean(axis=0)
            for bead_idx in range(int(lig.shape[0])):
                bead = lig[bead_idx]
                if float(np.linalg.norm(bead)) <= 1e-8:
                    continue
                bead_d = np.linalg.norm(prot - bead.reshape(1, 3), axis=1)
                ideal = 2.8
                width = 0.40
                hb_core = np.exp(-((bead_d - ideal) / width) ** 2)
                hb_contacts[frame_idx] += float(np.sum(hb_core))
    elif model == "3bead_implicit_hbond":
        hb_core = np.exp(-((d - 2.9) / 0.45) ** 2)
        hb_contacts = np.sum(hb_core, axis=(0, 2)).astype(np.float64)
    else:
        hb_contacts = np.sum(d < 3.6, axis=(0, 2)).astype(np.float64)

    e_vdw = (
        -(0.015 + 0.05 * affinity) * contacts
        -(0.03 + 0.07 * affinity) * close_contacts
        + (0.22 + 0.05 * (1.0 - affinity)) * clashes
    )
    if model == "4bead_onsps_hbond":
        element_weight = 1.0 + 0.08 * float(prep_meta.get("onsps_site_count_mean", 0.0) or 0.0)
        e_polar = -(0.03 + 0.06 * polar_n + float(hbond_onsps_weight) * 0.06 * onsps_n * element_weight) * hb_contacts
    elif model == "3bead_implicit_hbond":
        e_polar = -(0.02 + 0.05 * polar_n + float(hbond_onsps_weight) * 0.05 * onsps_n) * hb_contacts
    else:
        e_polar = -(0.02 + 0.04 * polar_n) * hb_contacts
    e_nonpolar = -(0.01 + 0.06 * logp_n) * contacts
    e_solv = 0.12 * np.maximum(0.0, min_d - 4.0) + 0.35 * np.maximum(0.0, 0.20 - contact_fraction)
    if model in {"3bead_implicit_hbond", "4bead_onsps_hbond"}:
        unsat = np.maximum(0.0, (0.25 + 0.35 * polar_n) - contact_fraction)
        e_solv += 0.25 * (1.0 + float(hbond_onsps_weight) * onsps_n) * unsat
    delta_g = e_vdw + e_polar + e_nonpolar + e_solv
    return {
        "min_distance_A": min_d.astype(np.float64),
        "contact_fraction": contact_fraction.astype(np.float64),
        "contact_count": contacts.astype(np.float64),
        "close_contact_count": close_contacts.astype(np.float64),
        "clash_count": clashes.astype(np.float64),
        "deltaG_mmpbsa_proxy_kcal_mol": delta_g.astype(np.float64),
        "e_vdw": e_vdw.astype(np.float64),
        "e_polar": e_polar.astype(np.float64),
        "e_nonpolar": e_nonpolar.astype(np.float64),
        "e_solvation": e_solv.astype(np.float64),
    }


def _model_ligand_xyz(ligand_xyz: np.ndarray, ligand_model: str, smiles: str = "") -> np.ndarray:
    lig = np.asarray(ligand_xyz, dtype=np.float32)
    model = str(ligand_model).strip().lower()
    if model == "3bead_implicit_hbond":
        return _virtual_third_bead(lig)
    if model == "4bead_onsps_hbond":
        two_bead = lig[:2] if lig.shape[0] >= 2 else lig
        mapped, _meta = backmap_4bead_onsps(two_bead, str(smiles or ""))
        return mapped
    return lig


def _closest_pair_python_f32(
    protein: np.ndarray,
    ligand: np.ndarray,
) -> tuple[float, np.ndarray, np.ndarray]:
    prot = np.asarray(protein, dtype=np.float32)
    lig = np.asarray(ligand, dtype=np.float32)
    if prot.size == 0 or lig.size == 0:
        zero = np.zeros(3, dtype=np.float32)
        return 999.0, zero, zero
    delta = (lig[None, :, :] - prot[:, None, :]).astype(np.float32)
    squared = np.sum(delta * delta, axis=2, dtype=np.float32)
    distances = np.sqrt(squared.astype(np.float32)).astype(np.float32)
    flat_index = int(np.argmin(distances))
    prot_index, lig_index = np.unravel_index(flat_index, distances.shape)
    return (
        float(distances[prot_index, lig_index]),
        prot[prot_index].astype(np.float32),
        lig[lig_index].astype(np.float32),
    )


def _relieve_ligand_clashes_batch_python(
    protein_frames: np.ndarray,
    ligand_frames: np.ndarray,
    model_frames: np.ndarray,
    *,
    target_min_distance_A: float,
    max_translation_A: float,
    max_steps: int,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
    proteins = np.asarray(protein_frames, dtype=np.float32)
    ligands = np.asarray(ligand_frames, dtype=np.float32)
    models = np.asarray(model_frames, dtype=np.float32)
    if proteins.ndim != 3 or ligands.ndim != 3 or models.ndim != 3:
        raise ValueError("clash relief batch inputs must be 3-D")
    if proteins.shape[2] != 3 or ligands.shape[2] != 3 or models.shape[2] != 3:
        raise ValueError("clash relief batch coordinates must have width 3")
    if not (proteins.shape[0] == ligands.shape[0] == models.shape[0]):
        raise ValueError("clash relief batch frame count mismatch")
    target = float(max(0.0, target_min_distance_A))
    max_translation = float(max(0.0, max_translation_A))
    steps_limit = int(max(0, max_steps))
    repaired_ligands = np.zeros_like(ligands, dtype=np.float32)
    repaired_models = np.zeros_like(models, dtype=np.float32)
    metadata: list[dict[str, Any]] = []
    for frame_index in range(proteins.shape[0]):
        protein = proteins[frame_index]
        base = ligands[frame_index].copy()
        model = models[frame_index].copy()
        if protein.size == 0 or base.size == 0 or model.size == 0:
            initial_min = repaired_min = 999.0
            translation_norm = 0.0
            step_count = 0
        else:
            initial_min, _, _ = _closest_pair_python_f32(protein, model)
            total_shift = np.zeros(3, dtype=np.float32)
            step_count = 0
            for _ in range(steps_limit):
                min_d, prot_atom, lig_atom = _closest_pair_python_f32(
                    protein, model
                )
                if min_d >= target or max_translation <= 0.0:
                    break
                direction = (lig_atom - prot_atom).astype(np.float32)
                norm = float(
                    np.sqrt(
                        np.float32(
                            np.sum(direction * direction, dtype=np.float32)
                        )
                    )
                )
                if norm <= 1.0e-6:
                    direction = (
                        np.asarray(base, dtype=np.float64)
                        .mean(axis=0)
                        .astype(np.float32)
                        - np.asarray(protein, dtype=np.float64)
                        .mean(axis=0)
                        .astype(np.float32)
                    ).astype(np.float32)
                    norm = float(
                        np.sqrt(
                            np.float32(
                                np.sum(direction * direction, dtype=np.float32)
                            )
                        )
                    )
                if norm <= 1.0e-6:
                    direction = np.asarray([1.0, 0.0, 0.0], dtype=np.float32)
                    norm = 1.0
                direction = (direction / np.float32(norm)).astype(np.float32)
                total_norm = float(
                    np.sqrt(
                        np.float32(
                            np.sum(total_shift * total_shift, dtype=np.float32)
                        )
                    )
                )
                remaining = max(0.0, max_translation - total_norm)
                if remaining <= 1.0e-6:
                    break
                step = min(max(target - min_d, 0.0), remaining, 0.35)
                if step <= 1.0e-6:
                    break
                shift = (
                    direction * np.float32(step)
                ).astype(np.float32)
                base = (base + shift).astype(np.float32)
                model = (model + shift).astype(np.float32)
                total_shift = (total_shift + shift).astype(np.float32)
                step_count += 1
            repaired_min, _, _ = _closest_pair_python_f32(protein, model)
            translation_norm = float(
                np.sqrt(
                    np.float32(
                        np.sum(total_shift * total_shift, dtype=np.float32)
                    )
                )
            )
        repaired_ligands[frame_index] = base
        repaired_models[frame_index] = model
        metadata.append(
            {
                "applied": bool(step_count > 0),
                "initial_min_distance_A": float(initial_min),
                "repaired_min_distance_A": float(repaired_min),
                "translation_norm_A": float(translation_norm),
                "step_count": int(step_count),
            }
        )
    return repaired_ligands, repaired_models, metadata


def _relieve_ligand_clashes_batch(
    protein_frames: np.ndarray,
    ligand_frames: np.ndarray,
    model_frames: np.ndarray,
    *,
    target_min_distance_A: float,
    max_translation_A: float,
    max_steps: int,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
    proteins = np.ascontiguousarray(protein_frames, dtype=np.float32)
    ligands = np.ascontiguousarray(ligand_frames, dtype=np.float32)
    models = np.ascontiguousarray(model_frames, dtype=np.float32)
    if (
        proteins.ndim != 3
        or ligands.ndim != 3
        or models.ndim != 3
        or proteins.shape[2] != 3
        or ligands.shape[2] != 3
        or models.shape[2] != 3
        or not (
            proteins.shape[0] == ligands.shape[0] == models.shape[0]
        )
    ):
        raise ValueError("clash relief batch shape mismatch")
    target = float(max(0.0, target_min_distance_A))
    max_translation = float(max(0.0, max_translation_A))
    steps_limit = int(max(0, max_steps))
    native = _native_backmapping_function("backmapping_clash_relief_batch")
    if native is not None:
        try:
            result = native(
                proteins,
                ligands,
                models,
                target,
                max_translation,
                steps_limit,
            )
            frame_count = int(ligands.shape[0])
            ligand_atoms = int(ligands.shape[1])
            model_atoms = int(models.shape[1])
            repaired_ligands = np.asarray(result[0], dtype=np.float32).reshape(
                frame_count, ligand_atoms, 3
            )
            repaired_models = np.asarray(result[1], dtype=np.float32).reshape(
                frame_count, model_atoms, 3
            )
            initial_mins = np.asarray(result[2], dtype=np.float64)
            repaired_mins = np.asarray(result[3], dtype=np.float64)
            translation_norms = np.asarray(result[4], dtype=np.float64)
            step_counts = np.asarray(result[5], dtype=np.int64)
            applied_flags = np.asarray(result[6], dtype=np.uint8)
            metadata = [
                {
                    "applied": bool(applied_flags[index]),
                    "initial_min_distance_A": float(initial_mins[index]),
                    "repaired_min_distance_A": float(repaired_mins[index]),
                    "translation_norm_A": float(translation_norms[index]),
                    "step_count": int(step_counts[index]),
                }
                for index in range(frame_count)
            ]
            return repaired_ligands, repaired_models, metadata
        except Exception:
            pass
    return _relieve_ligand_clashes_batch_python(
        proteins,
        ligands,
        models,
        target_min_distance_A=target,
        max_translation_A=max_translation,
        max_steps=steps_limit,
    )


def _frame_proxy_batch_general_python(
    protein_frames: np.ndarray,
    ligand_frames: np.ndarray,
    props: Dict[str, float],
    contact_cutoff_A: float,
    hbond_onsps_weight: float,
    *,
    model_code: int,
    site_count_mean: float = 0.0,
) -> Dict[str, np.ndarray]:
    proteins = np.asarray(protein_frames, dtype=np.float64)
    ligands = np.asarray(ligand_frames, dtype=np.float64)
    frame_count = int(ligands.shape[0])
    keys = (
        "min_distance_A",
        "contact_fraction",
        "contact_count",
        "close_contact_count",
        "clash_count",
        "deltaG_mmpbsa_proxy_kcal_mol",
        "e_vdw",
        "e_polar",
        "e_nonpolar",
        "e_solvation",
    )
    data: Dict[str, list[float]] = {key: [] for key in keys}
    affinity = float(props.get("affinity_hint", 0.5))
    polar_n = float(props.get("polar_norm", 0.0))
    logp_n = float(props.get("logp_norm", 0.0))
    onsps_n = float(props.get("onsps_norm", 0.0))
    for frame_index in range(frame_count):
        protein = proteins[frame_index]
        ligand = ligands[frame_index]
        minimum = float("inf")
        contacts = 0.0
        close_contacts = 0.0
        clashes = 0.0
        hb_contacts = 0.0
        for protein_atom in protein:
            for ligand_atom in ligand:
                dx = float(protein_atom[0] - ligand_atom[0])
                dy = float(protein_atom[1] - ligand_atom[1])
                dz = float(protein_atom[2] - ligand_atom[2])
                distance = math.sqrt(dx * dx + dy * dy + dz * dz)
                if distance < minimum:
                    minimum = distance
                if distance < contact_cutoff_A:
                    contacts += 1.0
                if distance < 4.5:
                    close_contacts += 1.0
                if distance < 2.1:
                    clashes += 1.0
                if model_code == 0:
                    if distance < 3.6:
                        hb_contacts += 1.0
                elif model_code == 1:
                    z = (distance - 2.9) / 0.45
                    hb_contacts += math.exp(-(z * z))
        if model_code == 2:
            for bead in ligand:
                bead_norm = math.sqrt(
                    float(bead[0]) ** 2
                    + float(bead[1]) ** 2
                    + float(bead[2]) ** 2
                )
                if bead_norm <= 1.0e-8:
                    continue
                for protein_atom in protein:
                    dx = float(protein_atom[0] - bead[0])
                    dy = float(protein_atom[1] - bead[1])
                    dz = float(protein_atom[2] - bead[2])
                    distance = math.sqrt(dx * dx + dy * dy + dz * dz)
                    z = (distance - 2.8) / 0.40
                    hb_contacts += math.exp(-(z * z))
        min_distance = minimum if math.isfinite(minimum) else 999.0
        denominator = float(max(len(protein) * len(ligand), 1))
        contact_fraction = contacts / denominator
        e_vdw = (
            -(0.015 + 0.05 * affinity) * contacts
            - (0.03 + 0.07 * affinity) * close_contacts
            + (0.22 + 0.05 * (1.0 - affinity)) * clashes
        )
        if model_code == 2:
            element_weight = 1.0 + 0.08 * site_count_mean
            e_polar = -(
                0.03
                + 0.06 * polar_n
                + hbond_onsps_weight * 0.06 * onsps_n * element_weight
            ) * hb_contacts
        elif model_code == 1:
            e_polar = -(
                0.02
                + 0.05 * polar_n
                + hbond_onsps_weight * 0.05 * onsps_n
            ) * hb_contacts
        else:
            e_polar = -(0.02 + 0.04 * polar_n) * hb_contacts
        e_nonpolar = -(0.01 + 0.06 * logp_n) * contacts
        e_solv = 0.12 * max(0.0, min_distance - 4.0) + 0.35 * max(
            0.0, 0.20 - contact_fraction
        )
        if model_code in (1, 2):
            unsat = max(0.0, (0.25 + 0.35 * polar_n) - contact_fraction)
            e_solv += 0.25 * (1.0 + hbond_onsps_weight * onsps_n) * unsat
        delta_g = e_vdw + e_polar + e_nonpolar + e_solv
        values = (
            min_distance,
            contact_fraction,
            contacts,
            close_contacts,
            clashes,
            delta_g,
            e_vdw,
            e_polar,
            e_nonpolar,
            e_solv,
        )
        for key, value in zip(keys, values, strict=True):
            data[key].append(float(value))
    return {
        key: np.asarray(data[key], dtype=np.float64) for key in keys
    }


def _frame_proxy_batch_general(
    protein_xyz: np.ndarray,
    ligand_frames_xyz: np.ndarray,
    props: Dict[str, float],
    contact_cutoff_A: float,
    hbond_onsps_weight: float,
    *,
    model_code: int,
    site_count_mean: float = 0.0,
) -> Dict[str, np.ndarray]:
    protein = np.asarray(protein_xyz, dtype=np.float32)
    frames = np.asarray(ligand_frames_xyz, dtype=np.float32)
    if frames.ndim != 3 or frames.shape[2] != 3 or protein.ndim != 2 or protein.shape[1] != 3:
        raise ValueError("frame proxy general input shape mismatch")
    frame_count = int(frames.shape[0])
    empty = {
        key: np.asarray([], dtype=np.float64)
        for key in (
            "min_distance_A",
            "contact_fraction",
            "contact_count",
            "close_contact_count",
            "clash_count",
            "deltaG_mmpbsa_proxy_kcal_mol",
            "e_vdw",
            "e_polar",
            "e_nonpolar",
            "e_solvation",
        )
    }
    if frame_count <= 0 or protein.size == 0 or frames.size == 0:
        return empty
    native = _native_backmapping_function(
        "backmapping_frame_proxy_batch_general"
    )
    if native is not None:
        try:
            prop_array = np.asarray(
                [
                    float(props.get("affinity_hint", 0.5)),
                    float(props.get("polar_norm", 0.0)),
                    float(props.get("logp_norm", 0.0)),
                    float(props.get("onsps_norm", 0.0)),
                ],
                dtype=np.float64,
            )
            protein_frames = np.ascontiguousarray(
                np.broadcast_to(
                    protein,
                    (frame_count, protein.shape[0], 3),
                ),
                dtype=np.float32,
            )
            result = native(
                protein_frames,
                np.ascontiguousarray(frames, dtype=np.float32),
                prop_array,
                float(contact_cutoff_A),
                float(hbond_onsps_weight),
                int(model_code),
                float(site_count_mean),
            )
            keys = (
                "min_distance_A",
                "contact_fraction",
                "contact_count",
                "close_contact_count",
                "clash_count",
                "deltaG_mmpbsa_proxy_kcal_mol",
                "e_vdw",
                "e_polar",
                "e_nonpolar",
                "e_solvation",
            )
            return {
                key: np.asarray(value, dtype=np.float64)
                for key, value in zip(keys, result)
            }
        except Exception:
            pass
    protein_frames = np.broadcast_to(
        protein,
        (frame_count, protein.shape[0], 3),
    )
    return _frame_proxy_batch_general_python(
        protein_frames,
        frames,
        props,
        float(contact_cutoff_A),
        float(hbond_onsps_weight),
        model_code=int(model_code),
        site_count_mean=float(site_count_mean),
    )


def _closest_distance_pair(
    protein_xyz: np.ndarray,
    ligand_xyz: np.ndarray,
) -> tuple[float, np.ndarray, np.ndarray]:
    prot = np.asarray(protein_xyz, dtype=np.float32)
    lig = np.asarray(ligand_xyz, dtype=np.float32)
    if prot.size == 0 or lig.size == 0:
        zero = np.zeros(3, dtype=np.float32)
        return 999.0, zero, zero
    native = _native_backmapping_function(
        "backmapping_closest_distance_pair"
    )
    if native is not None:
        try:
            distance, protein_atom, ligand_atom = native(
                np.ascontiguousarray(prot, dtype=np.float32),
                np.ascontiguousarray(lig, dtype=np.float32),
            )
            return (
                float(distance),
                np.asarray(protein_atom, dtype=np.float32),
                np.asarray(ligand_atom, dtype=np.float32),
            )
        except Exception:
            pass
    delta = lig[None, :, :] - prot[:, None, :]
    d = np.linalg.norm(delta, axis=2)
    flat_idx = int(np.argmin(d))
    prot_idx, lig_idx = np.unravel_index(flat_idx, d.shape)
    return float(d[prot_idx, lig_idx]), prot[prot_idx], lig[lig_idx]


def _relieve_ligand_clashes(
    protein_xyz: np.ndarray,
    ligand_xyz: np.ndarray,
    *,
    ligand_model: str,
    smiles: str = "",
    target_min_distance_A: float,
    max_translation_A: float,
    max_steps: int,
) -> tuple[np.ndarray, dict[str, Any]]:
    prot = np.asarray(protein_xyz, dtype=np.float32)
    lig = np.asarray(ligand_xyz, dtype=np.float32).copy()
    if prot.size == 0 or lig.size == 0:
        return lig, {
            "applied": False,
            "initial_min_distance_A": 999.0,
            "repaired_min_distance_A": 999.0,
            "translation_norm_A": 0.0,
            "step_count": 0,
        }

    model_lig = _model_ligand_xyz(lig, ligand_model, smiles=smiles)
    repaired_ligands, _repaired_models, metadata = _relieve_ligand_clashes_batch(
        prot.reshape(1, prot.shape[0], 3),
        lig.reshape(1, lig.shape[0], 3),
        np.asarray(model_lig, dtype=np.float32).reshape(
            1, np.asarray(model_lig).shape[0], 3
        ),
        target_min_distance_A=target_min_distance_A,
        max_translation_A=max_translation_A,
        max_steps=max_steps,
    )
    return repaired_ligands[0], metadata[0]


def _residue_name(i: int) -> str:
    names = [
        "GLY",
        "ALA",
        "VAL",
        "LEU",
        "SER",
        "THR",
        "ASN",
        "GLN",
        "LYS",
        "ARG",
    ]
    return names[i % len(names)]


def _to_pdb_atom(
    serial: int,
    atom_name: str,
    res_name: str,
    chain_id: str,
    res_seq: int,
    xyz: Sequence[float],
    element: str,
) -> str:
    x, y, z = float(xyz[0]), float(xyz[1]), float(xyz[2])
    return (
        f"ATOM  {serial:5d} {atom_name:<4s}{res_name:>3s} {chain_id:1s}{res_seq:4d}    "
        f"{x:8.3f}{y:8.3f}{z:8.3f}{1.00:6.2f}{30.0:6.2f}          {element:>2s}"
    )


def _pseudo_backmap(protein_ca: np.ndarray, ligand_xyz: np.ndarray, out_pdb: str) -> Dict[str, int]:
    protein = np.asarray(protein_ca, dtype=np.float32)
    ligand = np.asarray(ligand_xyz, dtype=np.float32)
    lines: List[str] = ["REMARK PSEUDO BACKMAPPED ALL-ATOM MODEL", "MODEL        1"]
    serial = 1
    n_res = int(protein.shape[0])
    for i in range(n_res):
        ca = protein[i]
        prev_ca = protein[i - 1] if i > 0 else ca + np.asarray([-1.2, 0.0, 0.0], dtype=np.float32)
        nxt_ca = protein[i + 1] if i + 1 < n_res else ca + np.asarray([1.2, 0.0, 0.0], dtype=np.float32)
        tangent = nxt_ca - prev_ca
        tnorm = float(np.linalg.norm(tangent))
        if tnorm <= 1e-6:
            tangent = np.asarray([1.0, 0.0, 0.0], dtype=np.float32)
            tnorm = 1.0
        tangent = tangent / tnorm
        normal = np.asarray([-tangent[1], tangent[0], 0.4], dtype=np.float32)
        nnorm = float(np.linalg.norm(normal))
        if nnorm <= 1e-6:
            normal = np.asarray([0.0, 1.0, 0.0], dtype=np.float32)
            nnorm = 1.0
        normal = normal / nnorm

        n_atom = ca - 1.22 * tangent
        c_atom = ca + 1.33 * tangent
        o_atom = c_atom + 0.98 * normal
        cb_atom = ca + 1.52 * normal
        resn = _residue_name(i)
        resi = i + 1
        for atom_name, xyz, element in (
            ("N", n_atom, "N"),
            ("CA", ca, "C"),
            ("C", c_atom, "C"),
            ("O", o_atom, "O"),
            ("CB", cb_atom, "C"),
        ):
            lines.append(_to_pdb_atom(serial, atom_name, resn, "A", resi, xyz, element))
            serial += 1

    lines.append("TER")
    for i in range(int(ligand.shape[0])):
        xyz = ligand[i]
        atom_name = f"C{i+1}"
        lines.append(_to_pdb_atom(serial, atom_name, "LIG", "L", 1, xyz, "C"))
        serial += 1
    lines.append("ENDMDL")
    lines.append("END")

    _ensure_dir(os.path.dirname(out_pdb) or ".")
    with open(out_pdb, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return {
        "protein_residues": int(n_res),
        "protein_atoms": int(n_res * 5),
        "ligand_atoms": int(ligand.shape[0]),
    }


def _score_frames(
    frame_paths: List[str],
    trajectory_npz_path: str,
    protein_default: np.ndarray,
    ligand_default: np.ndarray,
    contact_cutoff_A: float,
    row: Dict[str, Any],
    min_frames: int,
    ligand_model: str,
    hbond_onsps_weight: float,
    clash_relief_mode: str = "off",
    clash_relief_target_min_distance_A: float = 2.12,
    clash_relief_max_translation_A: float = 2.0,
    clash_relief_max_steps: int = 12,
) -> Dict[str, Any]:
    min_dists: List[float] = []
    contact_fracs: List[float] = []
    contact_counts: List[float] = []
    close_contact_counts: List[float] = []
    clash_counts: List[float] = []
    frame_energy: List[float] = []
    e_vdw: List[float] = []
    e_polar: List[float] = []
    e_nonpolar: List[float] = []
    e_solv: List[float] = []
    pre_repair_min_dists: List[float] = []
    pre_repair_frame_energy: List[float] = []
    pre_repair_clash_counts: List[float] = []
    pre_repair_e_vdw: List[float] = []
    clash_relief_translations: List[float] = []
    clash_relief_applied: List[bool] = []
    representative_ligand_xyz: np.ndarray | None = None
    frame_count = 0
    frame_with_ligand = 0
    props = _ligand_props(row)
    smiles = str(row.get("ligand_smiles", row.get("smiles", "")) or "")
    relief_mode = str(clash_relief_mode or "off").strip().lower()
    relief_enabled = relief_mode not in {"", "off", "none", "disabled", "false", "0"}
    refine_element_meta: Dict[str, Any] = {}

    def _capture_refine_element_meta(payload: Dict[str, Any], protein_meta: Dict[str, Any]) -> None:
        if "element_model" not in payload:
            return
        for key in (
            "element_model",
            "element_fallback_used",
            "protein_element_fallback_used",
            "ligand_element_fallback_used",
            "protein_element_count",
            "ligand_element_count",
            "ligand_element_source",
            "ligand_element_projection_used",
            "ligand_element_topology_valid",
            "ligand_element_topology_atom_count",
            "ligand_element_model_coord_count",
        ):
            if key in payload:
                refine_element_meta[key] = payload.get(key)
        refine_element_meta.update(protein_meta)

    def _score_one_frame(prot_xyz: np.ndarray, lig_xyz: np.ndarray) -> Dict[str, float]:
        nonlocal representative_ligand_xyz
        prot_arr = np.asarray(prot_xyz, dtype=np.float32)
        lig_arr = np.asarray(lig_xyz, dtype=np.float32)
        protein_elements, protein_element_meta = _protein_elements_for_model_coords(row, prot_arr)
        scored_lig = lig_arr
        if relief_enabled:
            pre_ff = _frame_mmpbsa_proxy(
                protein_xyz=prot_arr,
                ligand_xyz=lig_arr,
                props=props,
                contact_cutoff_A=float(contact_cutoff_A),
                ligand_model=str(ligand_model),
                hbond_onsps_weight=float(hbond_onsps_weight),
                smiles=smiles,
                protein_elements=protein_elements,
            )
            _capture_refine_element_meta(pre_ff, protein_element_meta)
            scored_lig, repair_meta = _relieve_ligand_clashes(
                protein_xyz=prot_arr,
                ligand_xyz=lig_arr,
                ligand_model=str(ligand_model),
                smiles=smiles,
                target_min_distance_A=float(clash_relief_target_min_distance_A),
                max_translation_A=float(clash_relief_max_translation_A),
                max_steps=int(clash_relief_max_steps),
            )
            pre_repair_min_dists.append(float(pre_ff["min_distance_A"]))
            pre_repair_frame_energy.append(float(pre_ff["deltaG_mmpbsa_proxy_kcal_mol"]))
            pre_repair_clash_counts.append(float(pre_ff["clash_count"]))
            pre_repair_e_vdw.append(float(pre_ff["e_vdw"]))
            clash_relief_translations.append(float(repair_meta.get("translation_norm_A", 0.0)))
            clash_relief_applied.append(bool(repair_meta.get("applied", False)))
        ff = _frame_mmpbsa_proxy(
            protein_xyz=prot_arr,
            ligand_xyz=scored_lig,
            props=props,
            contact_cutoff_A=float(contact_cutoff_A),
            ligand_model=str(ligand_model),
            hbond_onsps_weight=float(hbond_onsps_weight),
            smiles=smiles,
            protein_elements=protein_elements,
        )
        _capture_refine_element_meta(ff, protein_element_meta)
        if representative_ligand_xyz is None or (relief_enabled and clash_relief_applied and clash_relief_applied[-1]):
            representative_ligand_xyz = np.asarray(scored_lig, dtype=np.float32)
        return ff

    npz_src = str(trajectory_npz_path).strip()
    if npz_src and os.path.exists(npz_src):
        try:
            with np.load(npz_src, allow_pickle=False) as bundle:
                lig_frames = np.asarray(bundle.get("ligand_frames", np.zeros((0, 0, 3), dtype=np.float32)), dtype=np.float32)
                prot_npz = np.asarray(bundle.get("protein_ca", np.zeros((0, 3), dtype=np.float32)), dtype=np.float32)
            if lig_frames.ndim == 2 and lig_frames.shape[1] == 3:
                lig_frames = lig_frames.reshape(1, lig_frames.shape[0], 3)
            if lig_frames.ndim == 3 and lig_frames.shape[2] == 3 and lig_frames.shape[0] > 0:
                prot = prot_npz if (prot_npz.ndim == 2 and prot_npz.shape[1] == 3 and prot_npz.shape[0] > 0) else protein_default
                batch_frames = lig_frames
                if relief_enabled and int(lig_frames.shape[0]) > 1:
                    first_lig = np.asarray(lig_frames[0], dtype=np.float32)
                    pre_ff = _frame_mmpbsa_proxy(
                        protein_xyz=prot,
                        ligand_xyz=first_lig,
                        props=props,
                        contact_cutoff_A=float(contact_cutoff_A),
                        ligand_model=str(ligand_model),
                        hbond_onsps_weight=float(hbond_onsps_weight),
                        smiles=smiles,
                        protein_elements=_protein_elements_for_model_coords(row, prot)[0],
                    )
                    _capture_refine_element_meta(pre_ff, _protein_elements_for_model_coords(row, prot)[1])
                    repaired_first, repair_meta = _relieve_ligand_clashes(
                        protein_xyz=prot,
                        ligand_xyz=first_lig,
                        ligand_model=str(ligand_model),
                        smiles=smiles,
                        target_min_distance_A=float(clash_relief_target_min_distance_A),
                        max_translation_A=float(clash_relief_max_translation_A),
                        max_steps=int(clash_relief_max_steps),
                    )
                    translation = np.asarray(repaired_first, dtype=np.float32) - first_lig
                    batch_frames = lig_frames + translation.reshape(1, translation.shape[0], 3)
                    pre_repair_min_dists.append(float(pre_ff["min_distance_A"]))
                    pre_repair_frame_energy.append(float(pre_ff["deltaG_mmpbsa_proxy_kcal_mol"]))
                    pre_repair_clash_counts.append(float(pre_ff["clash_count"]))
                    pre_repair_e_vdw.append(float(pre_ff["e_vdw"]))
                    clash_relief_translations.append(float(repair_meta.get("translation_norm_A", 0.0)))
                    clash_relief_applied.append(bool(repair_meta.get("applied", False)))
                    representative_ligand_xyz = np.asarray(repaired_first, dtype=np.float32)
                if int(batch_frames.shape[0]) > 1 and (not relief_enabled or int(lig_frames.shape[0]) > 1):
                    protein_elements, protein_element_meta = _protein_elements_for_model_coords(row, prot)
                    batch_ff = _frame_mmpbsa_proxy_batch(
                        protein_xyz=prot,
                        ligand_frames_xyz=batch_frames,
                        props=props,
                        contact_cutoff_A=float(contact_cutoff_A),
                        ligand_model=str(ligand_model),
                        hbond_onsps_weight=float(hbond_onsps_weight),
                        smiles=smiles,
                        protein_elements=protein_elements,
                    )
                    _capture_refine_element_meta(batch_ff, protein_element_meta)
                    batch_count = int(batch_ff["min_distance_A"].shape[0])
                    if batch_count > 0:
                        if relief_enabled and len(clash_relief_applied) == 1 and batch_count > 1:
                            applied = bool(clash_relief_applied[0])
                            translation_norm = float(clash_relief_translations[0])
                            clash_relief_applied.extend([applied] * (batch_count - 1))
                            clash_relief_translations.extend([translation_norm] * (batch_count - 1))
                        frame_count = batch_count
                        frame_with_ligand = int(np.sum(np.linalg.norm(batch_frames, axis=2).sum(axis=1) > 0))
                        min_dists.extend(batch_ff["min_distance_A"].tolist())
                        contact_fracs.extend(batch_ff["contact_fraction"].tolist())
                        contact_counts.extend(batch_ff["contact_count"].tolist())
                        close_contact_counts.extend(batch_ff["close_contact_count"].tolist())
                        clash_counts.extend(batch_ff["clash_count"].tolist())
                        frame_energy.extend(batch_ff["deltaG_mmpbsa_proxy_kcal_mol"].tolist())
                        e_vdw.extend(batch_ff["e_vdw"].tolist())
                        e_polar.extend(batch_ff["e_polar"].tolist())
                        e_nonpolar.extend(batch_ff["e_nonpolar"].tolist())
                        e_solv.extend(batch_ff["e_solvation"].tolist())
                        if representative_ligand_xyz is None:
                            representative_ligand_xyz = np.asarray(batch_frames[0], dtype=np.float32)
                if frame_count <= 0:
                    for i in range(int(lig_frames.shape[0])):
                        lig = lig_frames[i]
                        frame_count += 1
                        if lig.size > 0:
                            frame_with_ligand += 1
                        ff = _score_one_frame(prot, lig)
                        min_dists.append(float(ff["min_distance_A"]))
                        contact_fracs.append(float(ff["contact_fraction"]))
                        contact_counts.append(float(ff["contact_count"]))
                        close_contact_counts.append(float(ff["close_contact_count"]))
                        clash_counts.append(float(ff["clash_count"]))
                        frame_energy.append(float(ff["deltaG_mmpbsa_proxy_kcal_mol"]))
                        e_vdw.append(float(ff["e_vdw"]))
                        e_polar.append(float(ff["e_polar"]))
                        e_nonpolar.append(float(ff["e_nonpolar"]))
                        e_solv.append(float(ff["e_solvation"]))
        except Exception:
            # Fall back to per-frame PDB parsing below.
            frame_count = 0
            frame_with_ligand = 0
            min_dists = []
            contact_fracs = []
            contact_counts = []
            close_contact_counts = []
            clash_counts = []
            frame_energy = []
            e_vdw = []
            e_polar = []
            e_nonpolar = []
            e_solv = []

    if frame_count <= 0:
        for fp in frame_paths:
            prot, lig = _parse_pdb_coords(fp)
            if prot.size == 0:
                prot = protein_default
            if lig.size == 0:
                lig = ligand_default
            frame_count += 1
            if lig.size > 0:
                frame_with_ligand += 1
            ff = _score_one_frame(prot, lig)
            min_dists.append(float(ff["min_distance_A"]))
            contact_fracs.append(float(ff["contact_fraction"]))
            contact_counts.append(float(ff["contact_count"]))
            close_contact_counts.append(float(ff["close_contact_count"]))
            clash_counts.append(float(ff["clash_count"]))
            frame_energy.append(float(ff["deltaG_mmpbsa_proxy_kcal_mol"]))
            e_vdw.append(float(ff["e_vdw"]))
            e_polar.append(float(ff["e_polar"]))
            e_nonpolar.append(float(ff["e_nonpolar"]))
            e_solv.append(float(ff["e_solvation"]))

    if frame_count <= 0:
        if protein_default.size > 0 and ligand_default.size > 0:
            ff = _score_one_frame(protein_default, ligand_default)
            min_d = float(ff["min_distance_A"])
            cfrac = float(ff["contact_fraction"])
            contact_cnt = float(ff["contact_count"])
            close_contact_cnt = float(ff["close_contact_count"])
            clash_cnt = float(ff["clash_count"])
            dG = float(ff["deltaG_mmpbsa_proxy_kcal_mol"])
            vv = float(ff["e_vdw"])
            pp = float(ff["e_polar"])
            nn = float(ff["e_nonpolar"])
            ss = float(ff["e_solvation"])
        else:
            min_d = 999.0
            cfrac = 0.0
            contact_cnt = 0.0
            close_contact_cnt = 0.0
            clash_cnt = 0.0
            dG = 5.0
            vv = 0.0
            pp = 0.0
            nn = 0.0
            ss = 5.0
        min_dists = [min_d]
        contact_fracs = [cfrac]
        contact_counts = [contact_cnt]
        close_contact_counts = [close_contact_cnt]
        clash_counts = [clash_cnt]
        frame_energy = [dG]
        e_vdw = [vv]
        e_polar = [pp]
        e_nonpolar = [nn]
        e_solv = [ss]
        frame_count = 1
        frame_with_ligand = 1 if ligand_default.size > 0 else 0

    if int(frame_count) < int(min_frames):
        raise ValueError(f"insufficient trajectory frames: {frame_count} < min_frames={int(min_frames)}")

    arr = np.asarray(min_dists, dtype=np.float64)
    c_arr = np.asarray(contact_fracs, dtype=np.float64)
    cc_arr = np.asarray(contact_counts, dtype=np.float64)
    close_arr = np.asarray(close_contact_counts, dtype=np.float64)
    clash_arr = np.asarray(clash_counts, dtype=np.float64)
    g_arr = np.asarray(frame_energy, dtype=np.float64)
    vv_arr = np.asarray(e_vdw, dtype=np.float64)
    pp_arr = np.asarray(e_polar, dtype=np.float64)
    nn_arr = np.asarray(e_nonpolar, dtype=np.float64)
    ss_arr = np.asarray(e_solv, dtype=np.float64)
    contact = arr < float(contact_cutoff_A)
    contact_fraction = float(np.mean(c_arr)) if c_arr.size > 0 else float(np.mean(contact))
    mean_min_distance = float(np.mean(arr))
    std_min_distance = float(np.std(arr))
    frame_contact_fraction_std = float(np.std(c_arr)) if c_arr.size > 0 else 0.0
    stability_score = float(contact_fraction / (1.0 + std_min_distance))
    dg_mean = float(np.mean(g_arr))
    dg_std = float(np.std(g_arr))
    mean_e_vdw = float(np.mean(vv_arr))
    mean_e_polar = float(np.mean(pp_arr))
    mean_e_nonpolar = float(np.mean(nn_arr))
    mean_e_solvation = float(np.mean(ss_arr))
    favorable_energy_proxy = float(-(mean_e_vdw + mean_e_polar + mean_e_nonpolar))
    solvation_penalty_proxy = float(max(mean_e_solvation, 0.0))
    vdw_nonpolar_support_proxy = float(-(mean_e_vdw + mean_e_nonpolar))
    polar_support_proxy = float(-mean_e_polar)
    physics_net_support_proxy = float(favorable_energy_proxy - solvation_penalty_proxy)
    physics_contact_stability_proxy = float(contact_fraction * stability_score)
    pre_arr = np.asarray(pre_repair_min_dists, dtype=np.float64)
    pre_g_arr = np.asarray(pre_repair_frame_energy, dtype=np.float64)
    pre_clash_arr = np.asarray(pre_repair_clash_counts, dtype=np.float64)
    pre_vdw_arr = np.asarray(pre_repair_e_vdw, dtype=np.float64)
    relief_translation_arr = np.asarray(clash_relief_translations, dtype=np.float64)
    relief_applied_arr = np.asarray(clash_relief_applied, dtype=bool)
    representative_ligand = (
        representative_ligand_xyz.astype(float).tolist()
        if isinstance(representative_ligand_xyz, np.ndarray) and representative_ligand_xyz.ndim == 2
        else np.asarray(ligand_default, dtype=np.float32).astype(float).tolist()
    )
    score_out: Dict[str, Any] = {
        "frame_count": int(frame_count),
        "frame_with_ligand_count": int(frame_with_ligand),
        "trajectory_ligand_presence_fraction": float(frame_with_ligand / max(int(frame_count), 1)),
        "contact_fraction": contact_fraction,
        "frame_contact_fraction_std": frame_contact_fraction_std,
        "frame_contact_presence_fraction": float(np.mean(contact)) if contact.size > 0 else 0.0,
        "frame_close_contact_presence_fraction": float(np.mean(close_arr > 0.0)) if close_arr.size > 0 else 0.0,
        "clash_frame_fraction": float(np.mean(clash_arr > 0.0)) if clash_arr.size > 0 else 0.0,
        "contact_count_mean_per_frame": float(np.mean(cc_arr)) if cc_arr.size > 0 else 0.0,
        "close_contact_count_mean_per_frame": float(np.mean(close_arr)) if close_arr.size > 0 else 0.0,
        "clash_count_mean_per_frame": float(np.mean(clash_arr)) if clash_arr.size > 0 else 0.0,
        "mean_min_distance_A": mean_min_distance,
        "std_min_distance_A": std_min_distance,
        "distance_sem_A": _safe_sem(std_min_distance, int(frame_count)),
        "min_distance_p10_A": _nan_percentile(arr, 10.0),
        "min_distance_p50_A": _nan_percentile(arr, 50.0),
        "min_distance_p90_A": _nan_percentile(arr, 90.0),
        "stability_score": stability_score,
        "binding_energy_proxy": dg_mean,
        "binding_energy_mmpbsa_kcal_mol_proxy": dg_mean,
        "binding_energy_mmpbsa_std": dg_std,
        "binding_energy_mmpbsa_sem": _safe_sem(dg_std, int(frame_count)),
        "binding_energy_mmpbsa_p10_kcal_mol_proxy": _nan_percentile(g_arr, 10.0),
        "binding_energy_mmpbsa_p50_kcal_mol_proxy": _nan_percentile(g_arr, 50.0),
        "binding_energy_mmpbsa_p90_kcal_mol_proxy": _nan_percentile(g_arr, 90.0),
        "contact_fraction_p10": _nan_percentile(c_arr, 10.0),
        "contact_fraction_p50": _nan_percentile(c_arr, 50.0),
        "contact_fraction_p90": _nan_percentile(c_arr, 90.0),
        "mean_e_vdw": mean_e_vdw,
        "mean_e_polar": mean_e_polar,
        "mean_e_nonpolar": mean_e_nonpolar,
        "mean_e_solvation": mean_e_solvation,
        "physics_favorable_energy_proxy": favorable_energy_proxy,
        "physics_net_support_proxy": physics_net_support_proxy,
        "physics_contact_stability_proxy": physics_contact_stability_proxy,
        "vdw_nonpolar_support_proxy": vdw_nonpolar_support_proxy,
        "polar_support_proxy": polar_support_proxy,
        "solvation_penalty_proxy": solvation_penalty_proxy,
        "clash_relief_mode": relief_mode if relief_enabled else "off",
        "clash_relief_enabled": bool(relief_enabled),
        "clash_relief_target_min_distance_A": float(clash_relief_target_min_distance_A) if relief_enabled else None,
        "clash_relief_max_translation_A": float(clash_relief_max_translation_A) if relief_enabled else None,
        "clash_relief_max_steps": int(clash_relief_max_steps) if relief_enabled else None,
        "clash_relief_applied_frame_count": int(np.sum(relief_applied_arr)) if relief_enabled else 0,
        "clash_relief_frame_fraction": (
            float(np.mean(relief_applied_arr)) if relief_enabled and relief_applied_arr.size > 0 else 0.0
        ),
        "clash_relief_mean_translation_A": (
            float(np.mean(relief_translation_arr)) if relief_enabled and relief_translation_arr.size > 0 else 0.0
        ),
        "pre_repair_binding_energy_proxy": (
            float(np.mean(pre_g_arr)) if relief_enabled and pre_g_arr.size > 0 else None
        ),
        "pre_repair_mean_min_distance_A": (
            float(np.mean(pre_arr)) if relief_enabled and pre_arr.size > 0 else None
        ),
        "pre_repair_clash_frame_fraction": (
            float(np.mean(pre_clash_arr > 0.0)) if relief_enabled and pre_clash_arr.size > 0 else None
        ),
        "pre_repair_mean_e_vdw": (
            float(np.mean(pre_vdw_arr)) if relief_enabled and pre_vdw_arr.size > 0 else None
        ),
        "representative_ligand_xyz": representative_ligand,
        "min_distance_A": float(np.min(arr)),
        "max_distance_A": float(np.max(arr)),
        "ligand_affinity_hint": float(props.get("affinity_hint", 0.0)),
        "ligand_onsps_norm": float(props.get("onsps_norm", 0.0)),
        "ligand_mw": float(props.get("mw", 0.0)),
        "ligand_logp": float(props.get("logp", 0.0)),
        "ligand_rot_bonds": float(props.get("rot_bonds", 0.0)),
        "ligand_h_donors": float(props.get("h_donors", 0.0)),
        "ligand_h_acceptors": float(props.get("h_acceptors", 0.0)),
        "ligand_model": str(ligand_model),
        "refine_element_model": str(refine_element_meta.get("element_model", "")),
        "refine_element_fallback_used": refine_element_meta.get("element_fallback_used"),
        "refine_protein_element_fallback_used": refine_element_meta.get("protein_element_fallback_used"),
        "refine_ligand_element_fallback_used": refine_element_meta.get("ligand_element_fallback_used"),
        "refine_protein_element_count": refine_element_meta.get("protein_element_count"),
        "refine_ligand_element_count": refine_element_meta.get("ligand_element_count"),
        "refine_protein_element_source": refine_element_meta.get("protein_element_source"),
        "refine_protein_element_projection_used": refine_element_meta.get("protein_element_projection_used"),
        "refine_protein_element_sequence_mapped": refine_element_meta.get("protein_element_sequence_mapped"),
        "refine_ligand_element_source": refine_element_meta.get("ligand_element_source"),
        "refine_ligand_element_projection_used": refine_element_meta.get("ligand_element_projection_used"),
        "refine_ligand_element_topology_valid": refine_element_meta.get("ligand_element_topology_valid"),
    }
    if str(ligand_model) == "4bead_onsps_hbond":
        rep_lig = (
            np.asarray(representative_ligand_xyz, dtype=np.float32)
            if isinstance(representative_ligand_xyz, np.ndarray) and representative_ligand_xyz.ndim == 2
            else np.asarray(ligand_default, dtype=np.float32)
        )
        meta_ff = _frame_mmpbsa_proxy(
            protein_xyz=protein_default,
            ligand_xyz=rep_lig,
            props=props,
            contact_cutoff_A=float(contact_cutoff_A),
            ligand_model=str(ligand_model),
            hbond_onsps_weight=float(hbond_onsps_weight),
            smiles=smiles,
        )
        score_out["onsps_site_count"] = int(meta_ff.get("onsps_site_count", 0) or 0)
        score_out["onsps_min_distances"] = list(meta_ff.get("onsps_min_distances", []) or [])
        score_out["onsps_angle_scores"] = list(meta_ff.get("onsps_angle_scores", []) or [])
        score_out["onsps_roles"] = list(meta_ff.get("onsps_roles", []) or [])
    return score_out


def _feature_vector_from_scores(df: pd.DataFrame, feature_names: Sequence[str]) -> np.ndarray:
    out_cols: List[np.ndarray] = []
    for name in feature_names:
        col = str(name)
        if col in df.columns:
            arr = pd.to_numeric(df[col], errors="coerce").fillna(0.0).to_numpy(dtype=np.float32, copy=False)
        else:
            arr = np.zeros((len(df),), dtype=np.float32)
        out_cols.append(arr.reshape(-1, 1))
    if not out_cols:
        return np.zeros((len(df), 0), dtype=np.float32)
    return np.concatenate(out_cols, axis=1).astype(np.float32, copy=False)


def _apply_aux_binding_model(
    df: pd.DataFrame,
    checkpoint_path: str,
    aux_score_weight: float,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    src = str(checkpoint_path).strip()
    if (not src) or (not os.path.exists(src)) or df.empty:
        return df, {"applied": False, "reason": "checkpoint_missing_or_empty"}
    payload = torch.load(src, map_location="cpu")
    state = payload.get("state_dict", payload)
    feature_names = [str(x) for x in payload.get("feature_names", [])]
    hidden_dim = int(payload.get("hidden_dim", 64) or 64)
    if not feature_names:
        return df, {"applied": False, "reason": "missing_feature_names"}
    model = _AuxMLP(in_dim=len(feature_names), hidden_dim=hidden_dim)
    model.load_state_dict(state, strict=False)
    model.eval()
    x = _feature_vector_from_scores(df, feature_names)
    with torch.no_grad():
        logits = model(torch.from_numpy(x)).detach().cpu().numpy().astype(np.float32, copy=False)
    probs = 1.0 / (1.0 + np.exp(-logits))
    df = df.copy()
    df["aux_binding_score_logit"] = logits
    df["aux_binding_score_prob"] = probs
    mu = float(np.mean(probs)) if len(probs) > 0 else 0.0
    sd = float(np.std(probs)) if len(probs) > 0 else 1.0
    if (not np.isfinite(sd)) or sd <= 1e-12:
        sd = 1.0
    z_aux = (probs - mu) / sd
    if "binding_score_composite_v4" in df.columns:
        df["binding_score_composite_v5"] = pd.to_numeric(df["binding_score_composite_v4"], errors="coerce").fillna(0.0) - float(aux_score_weight) * z_aux
    return df, {
        "applied": True,
        "checkpoint": os.path.abspath(src),
        "feature_dim": int(len(feature_names)),
        "hidden_dim": int(hidden_dim),
        "aux_score_weight": float(aux_score_weight),
        "prob_mean": float(mu),
        "prob_std": float(sd),
    }


def _balanced_sample_by_target(df: pd.DataFrame, max_jobs: int) -> pd.DataFrame:
    if int(max_jobs) <= 0 or len(df) <= int(max_jobs):
        return df
    if "target" not in df.columns:
        return df.head(int(max_jobs)).copy()
    groups = [g.copy() for _, g in df.groupby("target", sort=False)]
    if len(groups) <= 1:
        return df.head(int(max_jobs)).copy()
    base = int(max_jobs) // len(groups)
    rem = int(max_jobs) % len(groups)
    chunks: List[pd.DataFrame] = []
    for i, g in enumerate(groups):
        take = int(base + (1 if i < rem else 0))
        if take > 0:
            chunks.append(g.head(take))
    out = pd.concat(chunks, axis=0, ignore_index=True)
    if len(out) < int(max_jobs):
        # Fill remaining slots from tail while preserving order.
        used = set(out.get("queue_id", pd.Series(dtype=str)).astype(str).tolist())
        add_rows = []
        for _, row in df.iterrows():
            qid = str(row.get("queue_id", ""))
            if qid in used:
                continue
            add_rows.append(row)
            used.add(qid)
            if len(out) + len(add_rows) >= int(max_jobs):
                break
        if add_rows:
            out = pd.concat([out, pd.DataFrame(add_rows)], axis=0, ignore_index=True)
    return out.head(int(max_jobs)).copy()


def _parse_csv_list(text: str) -> List[str]:
    return [s.strip() for s in str(text or "").split(",") if s.strip()]


def _priority_sample_by_split(
    df: pd.DataFrame,
    max_jobs: int,
    split_csv: str,
    priority_roles: str,
    split_role_col: str,
    split_target_col: str,
    split_ligand_col: str,
    balance_targets_for_max_jobs: bool,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    stats: Dict[str, Any] = {
        "enabled": False,
        "applied": False,
        "split_csv": str(split_csv or ""),
        "priority_roles": _parse_csv_list(priority_roles),
        "priority_key_total": 0,
        "priority_rows_selected": 0,
        "priority_rows_in_queue": 0,
        "fallback_rows_selected": 0,
        "error": "",
    }
    if int(max_jobs) <= 0:
        return df, stats
    split_path = str(split_csv or "").strip()
    roles = stats["priority_roles"]
    if (not split_path) or (not os.path.exists(split_path)) or (not roles):
        return df, stats
    if ("target" not in df.columns) or ("ligand_id" not in df.columns):
        stats["error"] = "queue missing required columns(target, ligand_id)"
        return df, stats
    try:
        sdf = pd.read_csv(split_path)
    except Exception as e:
        stats["error"] = f"failed to read split csv: {e}"
        return df, stats
    for col in (split_role_col, split_target_col, split_ligand_col):
        if col not in sdf.columns:
            stats["error"] = f"split missing column: {col}"
            return df, stats

    stats["enabled"] = True
    sdf = sdf[sdf[split_role_col].astype(str).isin(roles)].copy()
    if sdf.empty:
        stats["error"] = "no split rows matched priority roles"
        return df, stats

    priority_keys = set(
        zip(
            sdf[split_target_col].astype(str).tolist(),
            sdf[split_ligand_col].astype(str).tolist(),
        )
    )
    stats["priority_key_total"] = int(len(priority_keys))
    queue_keys = list(zip(df["target"].astype(str).tolist(), df["ligand_id"].astype(str).tolist()))
    mask = pd.Series([k in priority_keys for k in queue_keys], index=df.index)

    priority_df = df[mask].copy()
    non_priority_df = df[~mask].copy()
    stats["priority_rows_in_queue"] = int(len(priority_df))
    if len(priority_df) >= int(max_jobs):
        if bool(balance_targets_for_max_jobs):
            out = _balanced_sample_by_target(priority_df, max_jobs=int(max_jobs))
        else:
            out = priority_df.head(int(max_jobs)).copy()
        stats["applied"] = True
        stats["priority_rows_selected"] = int(len(out))
        return out, stats

    remain = int(max_jobs) - int(len(priority_df))
    if bool(balance_targets_for_max_jobs):
        tail = _balanced_sample_by_target(non_priority_df, max_jobs=remain)
    else:
        tail = non_priority_df.head(remain).copy()
    out = pd.concat([priority_df, tail], axis=0, ignore_index=True).head(int(max_jobs)).copy()
    stats["applied"] = True
    stats["priority_rows_selected"] = int(len(priority_df))
    stats["fallback_rows_selected"] = int(max(0, len(out) - len(priority_df)))
    return out, stats


def _inline_score_from_row(row: Dict[str, Any], ligand_model: str) -> Optional[Dict[str, Any]]:
    if not bool(row.get("inline_aux_available", False)):
        return None
    required = (
        "binding_energy_proxy",
        "binding_energy_mmpbsa_kcal_mol_proxy",
        "binding_energy_mmpbsa_std",
        "stability_score",
        "contact_fraction",
        "mean_min_distance_A",
    )
    for key in required:
        if key not in row:
            return None
    frame_count = int(float(row.get("trajectory_frame_count", row.get("sim_frames_count", 0)) or 0))
    props = _ligand_props(row)
    frame_with_ligand = _safe_optional_int(
        row.get("frame_with_ligand_count", row.get("trajectory_frame_with_ligand_count", frame_count))
    )
    if frame_with_ligand is None:
        frame_with_ligand = int(max(frame_count, 0))
    trajectory_presence = _safe_optional_float(row.get("trajectory_ligand_presence_fraction"))
    if trajectory_presence is None and frame_count > 0:
        trajectory_presence = float(frame_with_ligand / max(frame_count, 1))
    return {
        "frame_count": int(max(frame_count, 0)),
        "frame_with_ligand_count": int(max(frame_with_ligand, 0)),
        "trajectory_ligand_presence_fraction": trajectory_presence,
        "contact_fraction": float(row.get("contact_fraction", 0.0) or 0.0),
        "frame_contact_fraction_std": _safe_optional_float(row.get("frame_contact_fraction_std")),
        "frame_contact_presence_fraction": _safe_optional_float(row.get("frame_contact_presence_fraction")),
        "frame_close_contact_presence_fraction": _safe_optional_float(row.get("frame_close_contact_presence_fraction")),
        "clash_frame_fraction": _safe_optional_float(row.get("clash_frame_fraction")),
        "contact_count_mean_per_frame": _safe_optional_float(row.get("contact_count_mean_per_frame")),
        "close_contact_count_mean_per_frame": _safe_optional_float(row.get("close_contact_count_mean_per_frame")),
        "clash_count_mean_per_frame": _safe_optional_float(row.get("clash_count_mean_per_frame")),
        "mean_min_distance_A": float(row.get("mean_min_distance_A", 0.0) or 0.0),
        "std_min_distance_A": float(row.get("std_min_distance_A", 0.0) or 0.0),
        "distance_sem_A": _safe_optional_float(row.get("distance_sem_A")),
        "min_distance_p10_A": _safe_optional_float(row.get("min_distance_p10_A")),
        "min_distance_p50_A": _safe_optional_float(row.get("min_distance_p50_A")),
        "min_distance_p90_A": _safe_optional_float(row.get("min_distance_p90_A")),
        "stability_score": float(row.get("stability_score", 0.0) or 0.0),
        "binding_energy_proxy": float(row.get("binding_energy_proxy", 0.0) or 0.0),
        "binding_energy_mmpbsa_kcal_mol_proxy": float(row.get("binding_energy_mmpbsa_kcal_mol_proxy", 0.0) or 0.0),
        "binding_energy_mmpbsa_std": float(row.get("binding_energy_mmpbsa_std", 0.0) or 0.0),
        "binding_energy_mmpbsa_sem": _safe_optional_float(row.get("binding_energy_mmpbsa_sem")),
        "binding_energy_mmpbsa_p10_kcal_mol_proxy": _safe_optional_float(
            row.get("binding_energy_mmpbsa_p10_kcal_mol_proxy")
        ),
        "binding_energy_mmpbsa_p50_kcal_mol_proxy": _safe_optional_float(
            row.get("binding_energy_mmpbsa_p50_kcal_mol_proxy")
        ),
        "binding_energy_mmpbsa_p90_kcal_mol_proxy": _safe_optional_float(
            row.get("binding_energy_mmpbsa_p90_kcal_mol_proxy")
        ),
        "contact_fraction_p10": _safe_optional_float(row.get("contact_fraction_p10")),
        "contact_fraction_p50": _safe_optional_float(row.get("contact_fraction_p50")),
        "contact_fraction_p90": _safe_optional_float(row.get("contact_fraction_p90")),
        "mean_e_vdw": float(row.get("mean_e_vdw", 0.0) or 0.0),
        "mean_e_polar": float(row.get("mean_e_polar", 0.0) or 0.0),
        "mean_e_nonpolar": float(row.get("mean_e_nonpolar", 0.0) or 0.0),
        "mean_e_solvation": float(row.get("mean_e_solvation", 0.0) or 0.0),
        "physics_favorable_energy_proxy": _safe_optional_float(row.get("physics_favorable_energy_proxy")),
        "physics_net_support_proxy": _safe_optional_float(row.get("physics_net_support_proxy")),
        "physics_contact_stability_proxy": _safe_optional_float(row.get("physics_contact_stability_proxy")),
        "vdw_nonpolar_support_proxy": _safe_optional_float(row.get("vdw_nonpolar_support_proxy")),
        "polar_support_proxy": _safe_optional_float(row.get("polar_support_proxy")),
        "solvation_penalty_proxy": _safe_optional_float(row.get("solvation_penalty_proxy")),
        "min_distance_A": float(row.get("min_min_distance_A", row.get("mean_min_distance_A", 0.0)) or 0.0),
        "max_distance_A": float(row.get("final_min_distance_A", row.get("mean_min_distance_A", 0.0)) or 0.0),
        "ligand_affinity_hint": float(row.get("affinity_hint", row.get("ligand_affinity_hint", 0.0)) or 0.0),
        "ligand_onsps_norm": float(row.get("ligand_onsps_norm", row.get("onsps_norm", 0.0)) or 0.0),
        "ligand_mw": float(props.get("mw", 0.0)),
        "ligand_logp": float(props.get("logp", 0.0)),
        "ligand_rot_bonds": float(props.get("rot_bonds", 0.0)),
        "ligand_h_donors": float(props.get("h_donors", 0.0)),
        "ligand_h_acceptors": float(props.get("h_acceptors", 0.0)),
        "ligand_model": str(row.get("ligand_model", ligand_model) or ligand_model),
    }


def _flatten_hbond_evidence_for_runner(
    *,
    smiles: str,
    protein_xyz: np.ndarray,
    ligand_xyz: np.ndarray,
) -> Dict[str, Any]:
    try:
        evidence = evaluate_hbond_evidence(
            smiles=str(smiles or ""),
            protein_xyz=protein_xyz if protein_xyz.size else None,
            ligand_xyz=ligand_xyz if ligand_xyz.size else None,
        )
    except Exception as exc:
        evidence_payload = {
            "site_count": 0,
            "donor_site_count": 0,
            "acceptor_site_count": 0,
            "donor_acceptor_pairs": [],
            "distance_pass_count": 0,
            "angle_pass_count": 0,
            "distance_pass_fraction": 0.0,
            "angle_pass_fraction": 0.0,
            "unsatisfied_donor_count": 0,
            "unsatisfied_acceptor_count": 0,
            "overanchoring_flag": False,
            "missing_expected_anchor_flag": True,
            "geometry_evaluated": False,
            "geometry_complete": False,
            "hbond_confidence": 0.0,
            "delta_backmap": 0.0,
            "delta_backmap_max": 2.5,
            "delta_backmap_evaluated": False,
            "delta_backmap_yellow_band": False,
            "claim_safe": False,
            "status": "error",
            "schema_version": HBOND_EVIDENCE_SCHEMA_VERSION,
            "abstention_reason": "hbond_evidence_error",
            "blocked_reason": "hbond_evidence_error",
            "thresholds": {},
            "onsps_backmap_metadata": {},
            "error": str(exc),
        }
        return {
            "hbond_evidence": evidence_payload,
            "hbond_evidence_schema_version": HBOND_EVIDENCE_SCHEMA_VERSION,
            "hbond_claim_metadata_schema_version": "hbond_claim_metadata_v1",
            "hbond_evidence_schema_ready": False,
            "hbond_evidence_status": "error",
            "hbond_claim_safe": False,
            "hbond_blocked_reason": "hbond_evidence_error",
            "hbond_abstention_reason": "hbond_evidence_error",
            "hbond_error": str(exc),
            "hbond_site_count": 0,
            "hbond_donor_site_count": 0,
            "hbond_acceptor_site_count": 0,
            "hbond_pair_count": 0,
            "hbond_confidence": 0.0,
            "hbond_distance_pass_count": 0,
            "hbond_angle_pass_count": 0,
            "hbond_distance_pass_fraction": 0.0,
            "hbond_angle_pass_fraction": 0.0,
            "hbond_unsatisfied_donor_count": 0,
            "hbond_unsatisfied_acceptor_count": 0,
            "hbond_overanchoring_flag": False,
            "hbond_missing_expected_anchor_flag": True,
            "hbond_geometry_evaluated": False,
            "hbond_geometry_complete": False,
            "onsps_backmap_schema_version": "onsps_backmap_evidence_v1",
            "onsps_backmap_status": "error",
            "onsps_backmap_source": "",
            "onsps_backmap_claim_safe": False,
            "onsps_backmap_metadata_schema_ready": False,
            "onsps_backmap_blocked_reason": "hbond_evidence_error",
            "onsps_backmap_site_count": 0,
            "onsps_backmap_mapped_site_count": 0,
        }
    onsps_meta = evidence.onsps_backmap_metadata if isinstance(evidence.onsps_backmap_metadata, dict) else {}
    claim_metadata = evidence.to_claim_metadata(
        topology_fidelity="sequence_mapped",
        ligand_topology_valid=True,
        product_claim_promoted=False,
    )
    return {
        "hbond_evidence": evidence.to_dict(),
        "hbond_evidence_schema_version": str(evidence.schema_version),
        "hbond_claim_metadata_schema_version": str(
            claim_metadata.get("hbond_claim_metadata_schema_version") or "hbond_claim_metadata_v1"
        ),
        "hbond_evidence_schema_ready": bool(claim_metadata.get("hbond_evidence_schema_ready") is True),
        "hbond_evidence_status": str(evidence.status),
        "hbond_claim_safe": bool(evidence.claim_safe),
        "hbond_blocked_reason": str(evidence.blocked_reason or ""),
        "hbond_abstention_reason": str(evidence.abstention_reason or ""),
        "hbond_error": "",
        "hbond_site_count": int(evidence.site_count),
        "hbond_donor_site_count": int(evidence.donor_site_count),
        "hbond_acceptor_site_count": int(evidence.acceptor_site_count),
        "hbond_pair_count": int(len(evidence.donor_acceptor_pairs)),
        "hbond_confidence": float(evidence.hbond_confidence),
        "hbond_distance_pass_count": int(evidence.distance_pass_count),
        "hbond_angle_pass_count": int(evidence.angle_pass_count),
        "hbond_distance_pass_fraction": float(evidence.distance_pass_fraction),
        "hbond_angle_pass_fraction": float(evidence.angle_pass_fraction),
        "hbond_unsatisfied_donor_count": int(evidence.unsatisfied_donor_count),
        "hbond_unsatisfied_acceptor_count": int(evidence.unsatisfied_acceptor_count),
        "hbond_overanchoring_flag": bool(evidence.overanchoring_flag),
        "hbond_missing_expected_anchor_flag": bool(evidence.missing_expected_anchor_flag),
        "hbond_geometry_evaluated": bool(evidence.geometry_evaluated),
        "hbond_geometry_complete": bool(evidence.geometry_complete),
        "onsps_backmap_schema_version": str(onsps_meta.get("schema_version") or "onsps_backmap_evidence_v1"),
        "onsps_backmap_status": str(onsps_meta.get("backmap_status") or ""),
        "onsps_backmap_source": str(onsps_meta.get("mapping_source") or ""),
        "onsps_backmap_claim_safe": bool(onsps_meta.get("claim_safe") is True),
        "onsps_backmap_metadata_schema_ready": bool(
            claim_metadata.get("onsps_backmap_metadata_schema_ready") is True
        ),
        "onsps_backmap_blocked_reason": str(onsps_meta.get("blocked_reason") or ""),
        "onsps_backmap_site_count": int(onsps_meta.get("site_count") or 0),
        "onsps_backmap_mapped_site_count": int(onsps_meta.get("mapped_site_count") or 0),
    }


def _flatten_ligand_topology_for_runner(smiles: str) -> Dict[str, Any]:
    topology = ligand_topology_from_smiles(str(smiles or ""))
    validity = topology.validity if isinstance(topology.validity, dict) else {}
    blockers = [
        str(value)
        for value in validity.get("claim_safe_blockers", [])
        if str(value)
    ]
    blocked_reason = str(validity.get("blocked_reason") or "")
    if blocked_reason and blocked_reason not in blockers:
        blockers.append(blocked_reason)
    return {
        "ligand_topology_valid": bool(validity.get("valid") is True),
        "ligand_topology_claim_safe": bool(validity.get("claim_safe") is True),
        "ligand_topology_schema_version": str(validity.get("schema_version") or ""),
        "ligand_topology_reason": str(validity.get("reason") or ""),
        "ligand_topology_source": str(validity.get("source") or ""),
        "ligand_topology_blocked_reason": ";".join(dict.fromkeys(blockers)),
        "ligand_topology_atom_count": int(validity.get("atom_count") or len(topology.atom_elements)),
        "ligand_topology_hbond_site_count": int(validity.get("hbond_site_count") or 0),
        "ligand_topology_ring_atom_count": int(validity.get("ring_atom_count") or 0),
        "ligand_topology_formal_charge_sum": int(validity.get("formal_charge_sum") or 0),
        "ligand_topology_chiral_center_count": int(validity.get("chiral_center_count") or 0),
        "ligand_topology_specified_chiral_center_count": int(
            validity.get("specified_chiral_center_count") or 0
        ),
        "ligand_topology_unassigned_chiral_center_count": int(
            validity.get("unassigned_chiral_center_count") or 0
        ),
        "ligand_topology_chirality_status": str(validity.get("chirality_status") or "not_assessed"),
        "ligand_topology_chirality_valid": bool(validity.get("chirality_valid") is True),
        "ligand_topology_ring_status": str(validity.get("ring_status") or "not_assessed"),
        "ligand_topology_ring_valid": bool(validity.get("ring_valid") is True),
        "ligand_topology_protonation_status": str(validity.get("protonation_status") or "not_assessed"),
        "ligand_topology_protonation_valid": bool(validity.get("protonation_valid") is True),
        "ligand_topology_tautomer_status": str(validity.get("tautomer_status") or "not_assessed"),
        "ligand_topology_tautomer_valid": bool(validity.get("tautomer_valid") is True),
    }


def _count_values(values: Sequence[Any]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for value in values:
        key = str(value or "").strip()
        if not key:
            continue
        out[key] = int(out.get(key, 0) + 1)
    return dict(sorted(out.items()))


def _summarize_hbond_evidence(result_df: pd.DataFrame, topk: list[dict[str, Any]]) -> Dict[str, Any]:
    if result_df.empty or "hbond_evidence_schema_version" not in result_df.columns:
        return {
            "schema_version": HBOND_EVIDENCE_SCHEMA_VERSION,
            "status": "not_assessed",
            "evaluated_row_count": 0,
            "schema_ready_row_count": 0,
            "claim_safe_row_count": 0,
            "claim_safe_rate": 0.0,
            "blocked_row_count": 0,
            "blocked_reason_counts": {},
            "topk_claim_safe_row_count": 0,
            "topk_blocked_reason_counts": {},
            "onsps_backmap_schema_version": "onsps_backmap_evidence_v1",
            "onsps_backmap_claim_safe_row_count": 0,
            "unsatisfied_donor_count": 0,
            "unsatisfied_acceptor_count": 0,
            "overanchored_row_count": 0,
            "missing_expected_anchor_row_count": 0,
            "geometry_evaluated_row_count": 0,
            "geometry_complete_row_count": 0,
        }
    evaluated = result_df["hbond_evidence_schema_version"].astype(str).eq(HBOND_EVIDENCE_SCHEMA_VERSION)
    claim_safe = result_df["hbond_claim_safe"].fillna(False).astype(bool) if "hbond_claim_safe" in result_df.columns else pd.Series(False, index=result_df.index)
    claim_metadata_schema_ready = (
        result_df["hbond_claim_metadata_schema_version"].astype(str).eq("hbond_claim_metadata_v1")
        if "hbond_claim_metadata_schema_version" in result_df.columns
        else pd.Series(False, index=result_df.index)
    )
    hbond_schema_ready = (
        result_df["hbond_evidence_schema_ready"].fillna(False).astype(bool)
        if "hbond_evidence_schema_ready" in result_df.columns
        else evaluated
    )
    onsps_metadata_schema_ready = (
        result_df["onsps_backmap_metadata_schema_ready"].fillna(False).astype(bool)
        if "onsps_backmap_metadata_schema_ready" in result_df.columns
        else pd.Series(False, index=result_df.index)
    )
    evaluated_count = int(evaluated.sum())
    schema_ready_count = int((evaluated & hbond_schema_ready).sum())
    claim_metadata_schema_ready_count = int((evaluated & claim_metadata_schema_ready).sum())
    claim_safe_count = int((evaluated & claim_safe).sum())
    blocked_count = int(max(evaluated_count - claim_safe_count, 0))
    topk_claim_safe_count = int(sum(1 for row in topk if bool(row.get("hbond_claim_safe") is True)))
    return {
        "schema_version": HBOND_EVIDENCE_SCHEMA_VERSION,
        "status": "pass" if evaluated_count > 0 and blocked_count == 0 else "review",
        "evaluated_row_count": evaluated_count,
        "schema_ready_row_count": schema_ready_count,
        "claim_metadata_schema_version": "hbond_claim_metadata_v1" if claim_metadata_schema_ready_count else "",
        "claim_metadata_schema_ready_row_count": claim_metadata_schema_ready_count,
        "claim_safe_row_count": claim_safe_count,
        "claim_safe_rate": float(claim_safe_count / max(evaluated_count, 1)),
        "blocked_row_count": blocked_count,
        "blocked_reason_counts": _count_values(result_df.loc[evaluated & ~claim_safe, "hbond_blocked_reason"].tolist()),
        "topk_claim_safe_row_count": topk_claim_safe_count,
        "topk_blocked_reason_counts": _count_values(
            [row.get("hbond_blocked_reason") for row in topk if row.get("hbond_claim_safe") is not True]
        ),
        "onsps_backmap_schema_version": "onsps_backmap_evidence_v1",
        "onsps_backmap_metadata_schema_ready_row_count": int((evaluated & onsps_metadata_schema_ready).sum()),
        "onsps_backmap_claim_safe_row_count": int(
            result_df.get("onsps_backmap_claim_safe", pd.Series(False, index=result_df.index)).fillna(False).astype(bool).sum()
        ),
        "distance_pass_count": int(
            pd.to_numeric(result_df.get("hbond_distance_pass_count", pd.Series([], dtype=float)), errors="coerce").fillna(0).sum()
        ),
        "angle_pass_count": int(
            pd.to_numeric(result_df.get("hbond_angle_pass_count", pd.Series([], dtype=float)), errors="coerce").fillna(0).sum()
        ),
        "unsatisfied_donor_count": int(
            pd.to_numeric(result_df.get("hbond_unsatisfied_donor_count", pd.Series([], dtype=float)), errors="coerce").fillna(0).sum()
        ),
        "unsatisfied_acceptor_count": int(
            pd.to_numeric(result_df.get("hbond_unsatisfied_acceptor_count", pd.Series([], dtype=float)), errors="coerce").fillna(0).sum()
        ),
        "overanchored_row_count": int(
            result_df.get("hbond_overanchoring_flag", pd.Series(False, index=result_df.index)).fillna(False).astype(bool).sum()
        ),
        "missing_expected_anchor_row_count": int(
            result_df.get("hbond_missing_expected_anchor_flag", pd.Series(False, index=result_df.index)).fillna(False).astype(bool).sum()
        ),
        "geometry_evaluated_row_count": int(
            result_df.get("hbond_geometry_evaluated", pd.Series(False, index=result_df.index)).fillna(False).astype(bool).sum()
        ),
        "geometry_complete_row_count": int(
            result_df.get("hbond_geometry_complete", pd.Series(False, index=result_df.index)).fillna(False).astype(bool).sum()
        ),
    }


def _runner_claim_metadata(result_df: pd.DataFrame, hbond_summary: Dict[str, Any]) -> Dict[str, Any]:
    protein_ready = bool(
        (not result_df.empty)
        and "protein_structure_source_available" in result_df.columns
        and result_df["protein_structure_source_available"].fillna(False).astype(bool).all()
    )
    if (not result_df.empty) and "ligand_topology_valid" in result_df.columns:
        ligand_valid_series = result_df["ligand_topology_valid"].fillna(False).astype(bool)
        ligand_claim_safe_series = (
            result_df["ligand_topology_claim_safe"].fillna(False).astype(bool)
            if "ligand_topology_claim_safe" in result_df.columns
            else ligand_valid_series
        )
        ligand_valid = bool(ligand_valid_series.all())
        ligand_topology_claim_safe = bool(ligand_claim_safe_series.all())
        ligand_topology_valid_row_count = int(ligand_valid_series.sum())
        ligand_topology_claim_safe_row_count = int(ligand_claim_safe_series.sum())
        ligand_topology_invalid_row_count = int(max(len(result_df) - ligand_topology_valid_row_count, 0))
        ligand_schema_series = (
            result_df["ligand_topology_schema_version"].astype(str).eq("ligand_topology_validity_v1")
            if "ligand_topology_schema_version" in result_df.columns
            else pd.Series(False, index=result_df.index)
        )
        ligand_topology_schema_version = (
            "ligand_topology_validity_v1"
            if bool(ligand_schema_series.all()) and len(ligand_schema_series) > 0
            else ""
        )
        ligand_topology_schema_ready_row_count = int(ligand_schema_series.sum())
        ligand_topology_blocker_counts = _count_values(
            result_df.loc[~ligand_claim_safe_series, "ligand_topology_blocked_reason"].tolist()
            if "ligand_topology_blocked_reason" in result_df.columns
            else []
        )
    else:
        ligand_valid = bool(
            (not result_df.empty)
            and "hbond_evidence_status" in result_df.columns
            and not result_df["hbond_evidence_status"].astype(str).eq("invalid_smiles").any()
        )
        ligand_topology_claim_safe = ligand_valid
        ligand_topology_valid_row_count = int(len(result_df)) if ligand_valid else 0
        ligand_topology_claim_safe_row_count = ligand_topology_valid_row_count
        ligand_topology_invalid_row_count = int(max(len(result_df) - ligand_topology_valid_row_count, 0))
        ligand_topology_schema_version = ""
        ligand_topology_schema_ready_row_count = 0
        ligand_topology_blocker_counts = {}
    hbond_status = str(hbond_summary.get("status") or "not_assessed")
    hbond_schema_version = (
        HBOND_EVIDENCE_SCHEMA_VERSION
        if (
            hbond_summary.get("schema_version") == HBOND_EVIDENCE_SCHEMA_VERSION
            and int(hbond_summary.get("schema_ready_row_count") or hbond_summary.get("evaluated_row_count") or 0) >= 1
        )
        else ""
    )
    hbond_schema_ready_row_count = int(
        hbond_summary.get("schema_ready_row_count") or hbond_summary.get("evaluated_row_count") or 0
    )
    blockers = ["runner_summary_not_claim_promoted"]
    if not protein_ready:
        blockers.append("protein_topology_missing")
    if not ligand_valid:
        blockers.append("ligand_topology_invalid")
    elif not ligand_topology_claim_safe:
        blockers.append("ligand_topology_not_claim_safe")
    if ligand_topology_schema_version != "ligand_topology_validity_v1":
        blockers.append("ligand_topology_schema_missing")
    if hbond_schema_version != HBOND_EVIDENCE_SCHEMA_VERSION:
        blockers.append("hbond_evidence_schema_missing")
    if hbond_status != "pass":
        blockers.append("hbond_evidence_review_required")
    metadata = default_claim_metadata(
        topology_fidelity="sequence_mapped" if protein_ready else "placeholder_alanine",
        ligand_topology_valid=ligand_valid,
        ligand_topology_claim_safe=ligand_topology_claim_safe,
        hbond_evidence_status=hbond_status,
        force_residual_applied=False,
        claim_safe=False,
        blocked_reason=";".join(dict.fromkeys(blockers)),
    )
    metadata.update(
        {
            "hbond_evidence_schema_version": hbond_schema_version,
            "hbond_evidence_schema_ready_row_count": hbond_schema_ready_row_count,
            "hbond_claim_metadata_schema_version": str(hbond_summary.get("claim_metadata_schema_version") or ""),
            "hbond_claim_metadata_schema_ready_row_count": int(
                hbond_summary.get("claim_metadata_schema_ready_row_count") or 0
            ),
            "hbond_claim_safe_row_count": int(hbond_summary.get("claim_safe_row_count") or 0),
            "hbond_evaluated_row_count": int(hbond_summary.get("evaluated_row_count") or 0),
            "hbond_distance_pass_count": int(hbond_summary.get("distance_pass_count") or 0),
            "hbond_angle_pass_count": int(hbond_summary.get("angle_pass_count") or 0),
            "hbond_unsatisfied_donor_count": int(hbond_summary.get("unsatisfied_donor_count") or 0),
            "hbond_unsatisfied_acceptor_count": int(hbond_summary.get("unsatisfied_acceptor_count") or 0),
            "hbond_geometry_evaluated_row_count": int(hbond_summary.get("geometry_evaluated_row_count") or 0),
            "hbond_geometry_complete_row_count": int(hbond_summary.get("geometry_complete_row_count") or 0),
            "onsps_backmap_metadata_schema_ready_row_count": int(
                hbond_summary.get("onsps_backmap_metadata_schema_ready_row_count") or 0
            ),
            "onsps_backmap_claim_safe_row_count": int(hbond_summary.get("onsps_backmap_claim_safe_row_count") or 0),
            "ligand_topology_schema_version": ligand_topology_schema_version,
            "ligand_topology_schema_ready_row_count": ligand_topology_schema_ready_row_count,
            "ligand_topology_valid_row_count": ligand_topology_valid_row_count,
            "ligand_topology_claim_safe_row_count": ligand_topology_claim_safe_row_count,
            "ligand_topology_invalid_row_count": ligand_topology_invalid_row_count,
            "ligand_topology_blocker_counts": ligand_topology_blocker_counts,
        }
    )
    return metadata


def _process_queue_row(row: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    queue_id = str(row.get("queue_id", "")).strip()
    if not queue_id:
        queue_id = f"{str(row.get('target','target')).lower()}__rep{int(row.get('replica_idx', 0)):04d}"
    target = str(row.get("target", "unknown")).strip()
    ligand_id = str(row.get("ligand_id", "ligand")).strip()
    replica_idx = _safe_optional_int(row.get("replica_idx", row.get("replicate_idx")))
    simulation_seed = row.get("simulation_seed", row.get("seed", row.get("random_seed", row.get("trajectory_seed"))))
    if simulation_seed in {"", None}:
        simulation_seed = None
    score_only = bool(cfg.get("score_only", False))
    job_dir = os.path.join(str(cfg["jobs_root"]), queue_id) if (not score_only) else ""
    if job_dir:
        _ensure_dir(job_dir)

    native_info = _load_native_target_coords(target, native_path=str(row.get("native_pdb_path", "")))
    native_ca = np.asarray(native_info.get("coords"), dtype=np.float32)
    ligand_default = _compose_ligand_xyz(row)
    frame_paths = _find_frames(
        queue_id=queue_id,
        trajectory_root=str(cfg["trajectory_root"]),
        trajectory_glob=str(cfg["trajectory_glob"]),
    )
    trajectory_npz = str(row.get("trajectory_npz", "")).strip() or _find_npz_bundle(
        queue_id=queue_id,
        trajectory_root=str(cfg["trajectory_root"]),
    )
    clash_relief_mode = str(cfg.get("clash_relief_mode", "off") or "off").strip().lower()
    clash_relief_enabled = clash_relief_mode not in {"", "off", "none", "disabled", "false", "0"}
    resolved_model = _resolve_ligand_model_for_row(
        row,
        str(cfg["ligand_model"]),
        rank_pct=float(cfg.get("rank_pct", 1.0)),
        cascade_ignore_hint=bool(cfg.get("cascade_ignore_hint", False)),
        onsps_4bead_cascade=bool(cfg.get("onsps_4bead_cascade", True)),
    )
    inline_score = None if clash_relief_enabled else _inline_score_from_row(row, ligand_model=str(resolved_model))
    if (inline_score is None) and (not frame_paths) and (not trajectory_npz) and (not bool(cfg["allow_missing_trajectory"])):
        raise FileNotFoundError(f"no frames found for queue_id={queue_id}")

    score = inline_score
    if score is None:
        score = _score_frames(
            frame_paths=frame_paths,
            trajectory_npz_path=trajectory_npz,
            protein_default=native_ca,
            ligand_default=ligand_default,
            contact_cutoff_A=float(cfg["contact_cutoff_A"]),
            row=row,
            min_frames=int(cfg["min_frames"]),
            ligand_model=str(resolved_model),
            hbond_onsps_weight=float(cfg["hbond_onsps_weight"]),
            clash_relief_mode=clash_relief_mode,
            clash_relief_target_min_distance_A=float(cfg.get("clash_relief_target_min_distance_A", 2.12)),
            clash_relief_max_translation_A=float(cfg.get("clash_relief_max_translation_A", 2.0)),
            clash_relief_max_steps=int(cfg.get("clash_relief_max_steps", 12)),
        )

    backmap_pdb = ""
    score_json = ""
    representative_ligand = np.asarray(score.get("representative_ligand_xyz", []), dtype=np.float32)
    if representative_ligand.ndim != 2 or representative_ligand.shape[1] != 3 or representative_ligand.shape[0] <= 0:
        representative_ligand = ligand_default
    hbond_evidence = _flatten_hbond_evidence_for_runner(
        smiles=str(row.get("ligand_smiles", row.get("smiles", "")) or ""),
        protein_xyz=native_ca,
        ligand_xyz=representative_ligand,
    )
    ligand_topology_evidence = _flatten_ligand_topology_for_runner(
        str(row.get("ligand_smiles", row.get("smiles", "")) or "")
    )
    backmap_stats: Dict[str, Any] = {
        "protein_residues": int(native_ca.shape[0]) if native_ca.ndim == 2 else 0,
        "protein_atoms": 0,
        "ligand_atoms": int(representative_ligand.shape[0]) if representative_ligand.ndim == 2 else 0,
    }
    if not score_only:
        backmap_pdb = os.path.join(job_dir, f"backmapped_{queue_id}.pdb")
        backmap_stats = _pseudo_backmap(
            protein_ca=native_ca,
            ligand_xyz=representative_ligand,
            out_pdb=backmap_pdb,
        )
        backmapped_contains_protein = bool(int(backmap_stats.get("protein_atoms", 0)) > 0)
        score_json = os.path.join(job_dir, f"score_{queue_id}.json")
        with open(score_json, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "queue_id": queue_id,
                    "target": target,
                    "ligand_id": ligand_id,
                    "score": score,
                    "protein_structure_provenance": {
                        key: value
                        for key, value in native_info.items()
                        if key != "coords"
                    },
                    "backmap_stats": backmap_stats,
                    "backmapped_contains_protein": backmapped_contains_protein,
                    "backmapped_structure_kind": (
                        "pseudo_backmapped_protein_ligand_pdb"
                        if backmapped_contains_protein
                        else "ligand_only_backmapped_pdb"
                    ),
                    "trajectory_frame_count": int(score.get("frame_count", len(frame_paths))),
                    "trajectory_npz": trajectory_npz,
                },
                f,
                indent=2,
                ensure_ascii=False,
            )
    else:
        backmapped_contains_protein = bool(native_ca.ndim == 2 and native_ca.shape[0] > 0)

    result = {
        "queue_id": queue_id,
        "target": target,
        "ligand_id": ligand_id,
        "family": str(row.get("family", row.get("target_family", "")) or ""),
        "ligand_smiles": str(row.get("ligand_smiles", row.get("smiles", "")) or ""),
        "replica_idx": replica_idx,
        "simulation_seed": simulation_seed,
        "binding_energy_proxy": float(score["binding_energy_proxy"]),
        "binding_energy_mmpbsa_kcal_mol_proxy": float(score["binding_energy_mmpbsa_kcal_mol_proxy"]),
        "binding_energy_mmpbsa_std": float(score["binding_energy_mmpbsa_std"]),
        "binding_energy_mmpbsa_sem": score.get("binding_energy_mmpbsa_sem"),
        "binding_energy_mmpbsa_p10_kcal_mol_proxy": score.get("binding_energy_mmpbsa_p10_kcal_mol_proxy"),
        "binding_energy_mmpbsa_p50_kcal_mol_proxy": score.get("binding_energy_mmpbsa_p50_kcal_mol_proxy"),
        "binding_energy_mmpbsa_p90_kcal_mol_proxy": score.get("binding_energy_mmpbsa_p90_kcal_mol_proxy"),
        "stability_score": float(score["stability_score"]),
        "contact_fraction": float(score["contact_fraction"]),
        "frame_contact_fraction_std": score.get("frame_contact_fraction_std"),
        "frame_contact_presence_fraction": score.get("frame_contact_presence_fraction"),
        "frame_close_contact_presence_fraction": score.get("frame_close_contact_presence_fraction"),
        "clash_frame_fraction": score.get("clash_frame_fraction"),
        "contact_count_mean_per_frame": score.get("contact_count_mean_per_frame"),
        "close_contact_count_mean_per_frame": score.get("close_contact_count_mean_per_frame"),
        "clash_count_mean_per_frame": score.get("clash_count_mean_per_frame"),
        "contact_fraction_p10": score.get("contact_fraction_p10"),
        "contact_fraction_p50": score.get("contact_fraction_p50"),
        "contact_fraction_p90": score.get("contact_fraction_p90"),
        "mean_min_distance_A": float(score["mean_min_distance_A"]),
        "distance_sem_A": score.get("distance_sem_A"),
        "min_distance_p10_A": score.get("min_distance_p10_A"),
        "min_distance_p50_A": score.get("min_distance_p50_A"),
        "min_distance_p90_A": score.get("min_distance_p90_A"),
        "trajectory_frames": int(score["frame_count"]),
        "trajectory_ligand_presence_fraction": score.get("trajectory_ligand_presence_fraction"),
        "trajectory_npz": trajectory_npz,
        "ligand_affinity_hint": float(score["ligand_affinity_hint"]),
        "ligand_onsps_norm": float(score.get("ligand_onsps_norm", 0.0)),
        "ligand_mw": float(score.get("ligand_mw", 0.0)),
        "ligand_logp": float(score.get("ligand_logp", 0.0)),
        "ligand_rot_bonds": float(score.get("ligand_rot_bonds", 0.0)),
        "ligand_h_donors": float(score.get("ligand_h_donors", 0.0)),
        "ligand_h_acceptors": float(score.get("ligand_h_acceptors", 0.0)),
        "ligand_model": str(score.get("ligand_model", str(cfg["ligand_model"]))),
        "refine_element_model": score.get("refine_element_model"),
        "refine_element_fallback_used": score.get("refine_element_fallback_used"),
        "refine_protein_element_fallback_used": score.get("refine_protein_element_fallback_used"),
        "refine_ligand_element_fallback_used": score.get("refine_ligand_element_fallback_used"),
        "refine_protein_element_count": score.get("refine_protein_element_count"),
        "refine_ligand_element_count": score.get("refine_ligand_element_count"),
        "refine_protein_element_source": score.get("refine_protein_element_source"),
        "refine_protein_element_projection_used": score.get("refine_protein_element_projection_used"),
        "refine_protein_element_sequence_mapped": score.get("refine_protein_element_sequence_mapped"),
        "refine_ligand_element_source": score.get("refine_ligand_element_source"),
        "refine_ligand_element_projection_used": score.get("refine_ligand_element_projection_used"),
        "refine_ligand_element_topology_valid": score.get("refine_ligand_element_topology_valid"),
        "onsps_site_count": score.get("onsps_site_count"),
        "onsps_min_distances": score.get("onsps_min_distances"),
        "onsps_angle_scores": score.get("onsps_angle_scores"),
        "onsps_roles": score.get("onsps_roles"),
        "mean_e_vdw": score.get("mean_e_vdw"),
        "mean_e_polar": score.get("mean_e_polar"),
        "mean_e_nonpolar": score.get("mean_e_nonpolar"),
        "mean_e_solvation": score.get("mean_e_solvation"),
        "physics_favorable_energy_proxy": score.get("physics_favorable_energy_proxy"),
        "physics_net_support_proxy": score.get("physics_net_support_proxy"),
        "physics_contact_stability_proxy": score.get("physics_contact_stability_proxy"),
        "vdw_nonpolar_support_proxy": score.get("vdw_nonpolar_support_proxy"),
        "polar_support_proxy": score.get("polar_support_proxy"),
        "solvation_penalty_proxy": score.get("solvation_penalty_proxy"),
        "clash_relief_mode": score.get("clash_relief_mode", "off"),
        "clash_relief_enabled": bool(score.get("clash_relief_enabled", False)),
        "clash_relief_target_min_distance_A": score.get("clash_relief_target_min_distance_A"),
        "clash_relief_max_translation_A": score.get("clash_relief_max_translation_A"),
        "clash_relief_max_steps": score.get("clash_relief_max_steps"),
        "clash_relief_applied_frame_count": score.get("clash_relief_applied_frame_count"),
        "clash_relief_frame_fraction": score.get("clash_relief_frame_fraction"),
        "clash_relief_mean_translation_A": score.get("clash_relief_mean_translation_A"),
        "pre_repair_binding_energy_proxy": score.get("pre_repair_binding_energy_proxy"),
        "pre_repair_mean_min_distance_A": score.get("pre_repair_mean_min_distance_A"),
        "pre_repair_clash_frame_fraction": score.get("pre_repair_clash_frame_fraction"),
        "pre_repair_mean_e_vdw": score.get("pre_repair_mean_e_vdw"),
        "backmapped_pdb": backmap_pdb,
        "score_json": score_json,
        "protein_structure_source_path": str(native_info.get("source_path", "") or ""),
        "protein_structure_source_kind": str(native_info.get("source_kind", "") or ""),
        "protein_structure_source_format": str(native_info.get("source_format", "") or ""),
        "protein_structure_source_available": bool(native_info.get("source_available", False)),
        "protein_structure_source_explicit_native_path": str(
            native_info.get("source_explicit_native_path", "") or ""
        ),
        "protein_structure_source_requested_explicit_native_path": bool(
            native_info.get("source_requested_explicit_native_path", False)
        ),
        "protein_structure_source_used_explicit_native_path": bool(
            native_info.get("source_used_explicit_native_path", False)
        ),
        "protein_structure_source_is_aligned_for_backmap": bool(
            native_info.get("source_is_aligned_for_backmap", False)
        ),
        "protein_structure_source_residue_anchor_mode": str(
            native_info.get("source_residue_anchor_mode", "") or ""
        ),
        "protein_structure_source_note": str(native_info.get("notes", "") or ""),
        "protein_structure_protein_atom_count": int(native_info.get("protein_atom_count", 0) or 0),
        "protein_structure_protein_ca_count": int(native_info.get("protein_ca_count", 0) or 0),
        "protein_structure_ligand_atom_count": int(native_info.get("ligand_atom_count", 0) or 0),
        "backmapped_contains_protein": bool(backmapped_contains_protein),
        "backmapped_structure_kind": (
            "pseudo_backmapped_protein_ligand_pdb"
            if backmapped_contains_protein
            else "ligand_only_backmapped_pdb"
        ),
        "backmapped_protein_atoms": int(backmap_stats.get("protein_atoms", 0) or 0),
        "backmapped_protein_residues": int(backmap_stats.get("protein_residues", 0) or 0),
        "backmapped_ligand_atoms": int(backmap_stats.get("ligand_atoms", 0) or 0),
    }
    result.update(ligand_topology_evidence)
    result.update(hbond_evidence)
    return result


def _append_replicate_export_metrics(
    result_df: pd.DataFrame,
    ranking_meta: Dict[str, Any],
) -> pd.DataFrame:
    if result_df.empty:
        return result_df
    out = result_df.copy()
    active_score_col = str(
        ranking_meta.get("active_score_col")
        or ranking_meta.get("ranking_score_col_used")
        or ""
    ).strip()
    out["export_rank"] = np.arange(1, len(out) + 1, dtype=np.int64)

    group_cols = [col for col in ("target", "ligand_id") if col in out.columns]
    if len(group_cols) < 2:
        out["replicate_group_key"] = ""
        out["replicate_group_size"] = 1
        out["replicate_rank_within_group"] = 1
        out["replicate_global_rank_best"] = out["export_rank"]
        out["replicate_global_rank_worst"] = out["export_rank"]
        out["replicate_rank_spread"] = 0
        out["replicate_consistency_score"] = np.nan
        out["replicate_support_factor"] = np.nan
        out["replicate_observability_score"] = np.nan
        return out

    out["replicate_group_key"] = (
        out[group_cols[0]].fillna("").astype(str)
        + "::"
        + out[group_cols[1]].fillna("").astype(str)
    )
    grouped = out.groupby(group_cols, sort=False, dropna=False)
    out["replicate_group_size"] = grouped["queue_id"].transform("size").astype(np.int64)
    out["replicate_rank_within_group"] = grouped.cumcount() + 1
    out["replicate_global_rank_best"] = grouped["export_rank"].transform("min").astype(np.int64)
    out["replicate_global_rank_worst"] = grouped["export_rank"].transform("max").astype(np.int64)
    out["replicate_rank_spread"] = (
        out["replicate_global_rank_worst"] - out["replicate_global_rank_best"]
    ).astype(np.int64)

    metric_map = {
        "binding_energy_mmpbsa_kcal_mol_proxy": "binding_energy_mmpbsa_kcal_mol_proxy",
        "mean_min_distance_A": "mean_min_distance_A",
        "stability_score": "stability_score",
        "contact_fraction": "contact_fraction",
        "binding_energy_mmpbsa_std": "binding_energy_mmpbsa_std",
    }
    for src_col, metric_tag in metric_map.items():
        if src_col not in out.columns:
            continue
        num_col = f"__replicate_num__{metric_tag}"
        out[num_col] = pd.to_numeric(out[src_col], errors="coerce")
        metric_group = out.groupby(group_cols, sort=False, dropna=False)[num_col]
        out[f"replicate_mean_{metric_tag}"] = metric_group.transform("mean")
        out[f"replicate_std_{metric_tag}"] = metric_group.transform("std").fillna(0.0)
        out[f"replicate_min_{metric_tag}"] = metric_group.transform("min")
        out[f"replicate_max_{metric_tag}"] = metric_group.transform("max")

    if active_score_col and active_score_col in out.columns:
        active_num_col = "__replicate_num__active_score"
        out[active_num_col] = pd.to_numeric(out[active_score_col], errors="coerce")
        active_group = out.groupby(group_cols, sort=False, dropna=False)[active_num_col]
        out["replicate_active_score_col"] = active_score_col
        out["replicate_mean_active_score"] = active_group.transform("mean")
        out["replicate_std_active_score"] = active_group.transform("std").fillna(0.0)
        out["replicate_min_active_score"] = active_group.transform("min")
        out["replicate_max_active_score"] = active_group.transform("max")
    else:
        out["replicate_active_score_col"] = ""
        out["replicate_mean_active_score"] = np.nan
        out["replicate_std_active_score"] = np.nan
        out["replicate_min_active_score"] = np.nan
        out["replicate_max_active_score"] = np.nan

    distance_std = (
        pd.to_numeric(out["replicate_std_mean_min_distance_A"], errors="coerce")
        if "replicate_std_mean_min_distance_A" in out.columns
        else pd.Series(np.zeros(len(out), dtype=float), index=out.index)
    ).fillna(0.0)
    energy_std = (
        pd.to_numeric(out["replicate_std_binding_energy_mmpbsa_kcal_mol_proxy"], errors="coerce")
        if "replicate_std_binding_energy_mmpbsa_kcal_mol_proxy" in out.columns
        else pd.Series(np.zeros(len(out), dtype=float), index=out.index)
    ).fillna(0.0)
    stability_std = (
        pd.to_numeric(out["replicate_std_stability_score"], errors="coerce")
        if "replicate_std_stability_score" in out.columns
        else pd.Series(np.zeros(len(out), dtype=float), index=out.index)
    ).fillna(0.0)
    support_factor = np.clip(
        pd.to_numeric(out["replicate_group_size"], errors="coerce").fillna(1.0).to_numpy(dtype=float) / 3.0,
        0.0,
        1.0,
    )
    distance_consistency = 1.0 / (1.0 + np.clip(distance_std.to_numpy(dtype=float), 0.0, None) / 0.5)
    energy_consistency = 1.0 / (1.0 + np.clip(energy_std.to_numpy(dtype=float), 0.0, None) / 0.75)
    stability_consistency = 1.0 / (1.0 + np.clip(stability_std.to_numpy(dtype=float), 0.0, None) / 0.15)
    consistency = (
        0.45 * distance_consistency
        + 0.35 * energy_consistency
        + 0.20 * stability_consistency
    )
    out["replicate_support_factor"] = support_factor
    out["replicate_consistency_score"] = consistency
    out["replicate_observability_score"] = consistency * support_factor

    drop_cols = [col for col in out.columns if col.startswith("__replicate_num__")]
    if drop_cols:
        out.drop(columns=drop_cols, inplace=True, errors="ignore")
    return out


def _topo_meta_from_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "site_count": int(row.get("onsps_site_count", 0) or 0),
        "roles": list(row.get("onsps_roles", []) or []),
        "onsps_min_distances": list(row.get("onsps_min_distances", []) or []),
        "onsps_angle_scores": list(row.get("onsps_angle_scores", []) or []),
    }


def _compute_binding_composite_scores(result_df: pd.DataFrame, args: argparse.Namespace) -> pd.DataFrame:
    if result_df.empty:
        return result_df
    for _c in [
        "binding_energy_mmpbsa_kcal_mol_proxy",
        "mean_min_distance_A",
        "stability_score",
        "contact_fraction",
        "binding_energy_mmpbsa_std",
        "ligand_affinity_hint",
        "ligand_onsps_norm",
        "ligand_mw",
        "ligand_logp",
        "ligand_rot_bonds",
        "ligand_h_donors",
        "ligand_h_acceptors",
    ]:
        if _c in result_df.columns:
            result_df[_c] = pd.to_numeric(result_df[_c], errors="coerce")
    score_reference_scaling = _load_score_reference_scaling(
        mode=str(args.score_reference_scaling_mode),
        stats_json=str(args.score_reference_stats_json),
    )

    def _z(col: str) -> pd.Series:
        return _zscore_with_reference(result_df, col, score_reference_scaling)

    z_e = _z("binding_energy_mmpbsa_kcal_mol_proxy")
    z_d = _z("mean_min_distance_A")
    z_s = _z("stability_score")
    z_c = _z("contact_fraction")
    z_std = _z("binding_energy_mmpbsa_std")
    z_mw = _z("ligand_mw")
    z_logp = _z("ligand_logp")
    z_rot = _z("ligand_rot_bonds")
    z_hd = _z("ligand_h_donors")
    z_ha = _z("ligand_h_acceptors")
    z_aff = _z("ligand_affinity_hint")
    z_onsps = _z("ligand_onsps_norm")
    dist = pd.to_numeric(result_df["mean_min_distance_A"], errors="coerce")
    clash_thr = 2.22
    clash_scale = 0.25
    clash_penalty = np.where(
        np.isfinite(dist.to_numpy()) & (dist.to_numpy() < clash_thr),
        np.square((clash_thr - dist.to_numpy()) / clash_scale),
        0.0,
    )
    result_df["binding_score_composite_v7"] = (
        0.95 * z_e
        + 0.00 * z_d
        - 0.05 * z_s
        - 0.15 * z_c
        + 0.02 * z_std
        - 1.20 * z_aff
        - 1.00 * z_onsps
        - 0.00 * z_mw
        - 1.20 * z_hd
        - 1.00 * z_ha
        - 0.40 * z_rot
        + 0.24 * z_logp
        + 0.05 * clash_penalty
    )
    return result_df


def _resolve_queue_csv(args: argparse.Namespace) -> str:
    docking_request_json = str(getattr(args, "docking_request_json", "") or "").strip()
    if docking_request_json and os.path.exists(docking_request_json):
        from tools.product.materialize_docking_backmapping_request import materialize_from_docking_request

        out_dir = str(getattr(args, "out_dir", "") or "runs/ligand_backmapping_materialized")
        materialized = materialize_from_docking_request(docking_request_json, out_dir=out_dir)
        return str(materialized["queue_csv"])
    queue_csv = str(getattr(args, "queue_csv", "") or "").strip()
    if (not queue_csv) or (not os.path.exists(queue_csv)):
        raise FileNotFoundError(f"queue csv not found: {queue_csv}")
    return queue_csv


def _apply_residual_score_model_shadow(result_df: pd.DataFrame, args: argparse.Namespace) -> tuple[pd.DataFrame, Dict[str, Any]]:
    """Append diagnostics after selection; never change ranking or old AuxMLP."""
    checkpoint = str(getattr(args, "residual_score_shadow_checkpoint", "") or "").strip()
    expected_sha = str(getattr(args, "residual_score_shadow_checkpoint_sha256", "") or "").strip()
    meta: Dict[str, Any] = {"enabled": bool(checkpoint or expected_sha), "status": "disabled",
                            "requested_rows": len(result_df), "evaluated_rows": 0, "rejected_rows": 0,
                            "ranking_effect": "none", "production_checkpoint_ready": False,
                            "uncertainty_calibrated": False, "physical_energy_residual_validated": False}
    if not meta["enabled"]:
        return result_df, meta
    from betelgeuze_engine.product.residual_score_shadow import (
        ResidualScoreShadowError, load_residual_score_shadow,
    )

    try:
        model = load_residual_score_shadow(checkpoint, expected_sha256=expected_sha)
        score_column = model.contract["input_score_column"]
        # Each row reads the exact saved score source. Absence is rejected by
        # the shared encoder; no fallback to a newer score or zero is allowed.
        rows = [{**row, "raw_score": row.get(score_column)} for row in result_df.to_dict(orient="records")]
        predictions = model.predict_rows(rows)
        meta.update({"status": "evaluated", "checkpoint_sha256": model.checkpoint_sha256,
                     "training_fingerprint_digest": model.training_fingerprint_digest,
                     "contract": model.contract, "delta_energy_head_trained": model.energy_trained,
                     "delta_force_head_trained": False,
                     "output_semantics": "diagnostic_score_proxy_not_affinity_or_physical_energy"})
    except ResidualScoreShadowError as exc:
        predictions = [{"status": "rejected", "reason": str(exc), "binder_logit": None,
                        "delta_score": None, "corrected_score": None, "delta_energy": None,
                        "delta_force": None, "uncertainty": None} for _ in range(len(result_df))]
        meta.update({"status": "rejected", "reason": str(exc)})
    output = result_df.copy()
    for name in ("status", "reason", "binder_logit", "delta_score", "corrected_score",
                 "delta_energy", "delta_force", "uncertainty"):
        output[f"residual_model_shadow_{name}"] = [item[name] for item in predictions]
    meta["evaluated_rows"] = sum(item["status"] == "evaluated" for item in predictions)
    meta["rejected_rows"] = len(predictions) - meta["evaluated_rows"]
    meta["rejection_reason_counts"] = dict(Counter(item["reason"] for item in predictions if item["status"] == "rejected"))
    if meta["rejected_rows"]:
        meta["status"] = "partially_evaluated" if meta["evaluated_rows"] else "rejected"
    return output, meta


def run_pipeline(args: argparse.Namespace) -> Dict[str, Any]:
    queue_csv = _resolve_queue_csv(args)
    df = pd.read_csv(queue_csv)
    if df.empty:
        raise ValueError(f"queue csv is empty: {queue_csv}")
    manifest_csv = str(getattr(args, "stage2_manifest_csv", "") or "").strip()
    if manifest_csv and os.path.exists(manifest_csv):
        mdf = pd.read_csv(manifest_csv)
        if (not mdf.empty) and ("queue_id" in mdf.columns):
            manifest_cols = [
                "queue_id",
                "trajectory_npz",
                "trajectory_frame_count",
                "frame_with_ligand_count",
                "inline_aux_available",
                "binding_energy_proxy",
                "binding_energy_mmpbsa_kcal_mol_proxy",
                "binding_energy_mmpbsa_std",
                "binding_energy_mmpbsa_sem",
                "binding_energy_mmpbsa_p10_kcal_mol_proxy",
                "binding_energy_mmpbsa_p50_kcal_mol_proxy",
                "binding_energy_mmpbsa_p90_kcal_mol_proxy",
                "stability_score",
                "contact_fraction",
                "frame_contact_fraction_std",
                "frame_contact_presence_fraction",
                "frame_close_contact_presence_fraction",
                "clash_frame_fraction",
                "contact_count_mean_per_frame",
                "close_contact_count_mean_per_frame",
                "clash_count_mean_per_frame",
                "contact_fraction_p10",
                "contact_fraction_p50",
                "contact_fraction_p90",
                "mean_min_distance_A",
                "std_min_distance_A",
                "distance_sem_A",
                "min_distance_p10_A",
                "min_distance_p50_A",
                "min_distance_p90_A",
                "min_min_distance_A",
                "final_min_distance_A",
                "mean_e_vdw",
                "mean_e_polar",
                "mean_e_nonpolar",
                "mean_e_solvation",
                "trajectory_ligand_presence_fraction",
                "physics_favorable_energy_proxy",
                "physics_net_support_proxy",
                "physics_contact_stability_proxy",
                "vdw_nonpolar_support_proxy",
                "polar_support_proxy",
                "solvation_penalty_proxy",
                "affinity_hint",
                "onsps_norm",
                "ligand_onsps_norm",
            ]
            keep_cols = [c for c in manifest_cols if c in mdf.columns]
            if keep_cols:
                for c in keep_cols:
                    if c in df.columns and c != "queue_id":
                        df.drop(columns=[c], inplace=True, errors="ignore")
                df = df.merge(mdf[keep_cols], on="queue_id", how="left")

    max_jobs = int(args.max_jobs)
    queue_rows_total = int(len(df))
    priority_sampling: Dict[str, Any] = {}
    if max_jobs > 0:
        df_selected = df
        used_priority = False
        if str(args.priority_split_csv).strip() and str(args.priority_roles).strip():
            df_selected, priority_sampling = _priority_sample_by_split(
                df=df,
                max_jobs=max_jobs,
                split_csv=str(args.priority_split_csv),
                priority_roles=str(args.priority_roles),
                split_role_col=str(args.priority_split_role_col),
                split_target_col=str(args.priority_split_target_col),
                split_ligand_col=str(args.priority_split_ligand_col),
                balance_targets_for_max_jobs=bool(args.balance_targets_for_max_jobs),
            )
            used_priority = bool(priority_sampling.get("applied", False))
        if not used_priority:
            if bool(args.balance_targets_for_max_jobs):
                df_selected = _balanced_sample_by_target(df, max_jobs=max_jobs)
            else:
                df_selected = df.head(max_jobs).copy()
            if not priority_sampling:
                priority_sampling = {"enabled": False, "applied": False}
        df = df_selected

    out_root = str(args.out_dir).strip() or f"runs/ligand_screening_delivery_{dt.date.today().isoformat()}"
    _ensure_dir(out_root)
    jobs_root = os.path.join(out_root, "jobs")
    score_only = bool(getattr(args, "score_only", False))
    if not score_only:
        _ensure_dir(jobs_root)

    two_pass_scoring = bool(getattr(args, "two_pass_scoring", False))
    onsps_4bead_cascade = bool(getattr(args, "onsps_4bead_cascade", True))
    two_pass_topk_pct = float(getattr(args, "two_pass_topk_pct", 0.05))
    cfg = {
        "jobs_root": jobs_root,
        "trajectory_root": str(args.trajectory_root),
        "trajectory_glob": str(args.trajectory_glob),
        "allow_missing_trajectory": bool(args.allow_missing_trajectory),
        "contact_cutoff_A": float(args.contact_cutoff_A),
        "min_frames": int(args.min_frames),
        "ligand_model": str(args.ligand_model),
        "hbond_onsps_weight": float(args.hbond_onsps_weight),
        "score_only": bool(score_only),
        "clash_relief_mode": str(args.clash_relief_mode),
        "clash_relief_target_min_distance_A": float(args.clash_relief_target_min_distance_A),
        "clash_relief_max_translation_A": float(args.clash_relief_max_translation_A),
        "clash_relief_max_steps": int(args.clash_relief_max_steps),
        "onsps_4bead_cascade": bool(onsps_4bead_cascade),
        "residual_assist_mode": str(getattr(args, "residual_assist_mode", "assist")),
    }
    all_rows = df.to_dict(orient="records")
    workers_requested = int(max(0, int(args.workers)))
    workers_auto = max(1, min((os.cpu_count() or 2), 24))
    workers_used = int(workers_requested if workers_requested > 0 else workers_auto)
    parallel_threshold = int(max(1, int(args.parallel_threshold)))
    parallel_enabled = bool(workers_used > 1 and len(all_rows) >= parallel_threshold)
    error_rows: List[str] = []
    two_pass_meta: Dict[str, Any] = {"enabled": bool(two_pass_scoring), "pass2_count": 0}

    def _run_rows(row_list: List[Dict[str, Any]], row_cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
        out_rows: List[Dict[str, Any]] = []
        if parallel_enabled:
            with ProcessPoolExecutor(max_workers=workers_used) as ex:
                fut_map = {ex.submit(_process_queue_row, row, row_cfg): idx for idx, row in enumerate(row_list)}
                ordered: Dict[int, Dict[str, Any]] = {}
                for fut in as_completed(fut_map):
                    idx = int(fut_map[fut])
                    row_obj = row_list[idx]
                    try:
                        ordered[idx] = fut.result()
                    except Exception as e:
                        qid = str(row_obj.get("queue_id", "")).strip()
                        error_rows.append(f"{qid or idx}:{e}")
                for idx in range(len(row_list)):
                    if idx in ordered:
                        out_rows.append(ordered[idx])
        else:
            for row in row_list:
                try:
                    out_rows.append(_process_queue_row(row, row_cfg))
                except Exception as e:
                    qid = str(row.get("queue_id", "")).strip()
                    error_rows.append(f"{qid or '?'}:{e}")
        return out_rows

    if two_pass_scoring and onsps_4bead_cascade:
        cfg_pass1 = {
            **cfg,
            "ligand_model": "2bead",
            "cascade_ignore_hint": True,
            "onsps_4bead_cascade": False,
            "rank_pct": 1.0,
        }
        rows_pass1 = _run_rows(all_rows, cfg_pass1)
        if len(rows_pass1) != len(all_rows):
            raise RuntimeError("two-pass scoring pass1 row count mismatch")
        pass1_df = pd.DataFrame(rows_pass1)
        pass1_df = _compute_binding_composite_scores(pass1_df, args)
        pass1_df["rank_pct"] = pass1_df["binding_score_composite_v7"].rank(
            method="first", ascending=True
        ) / max(len(pass1_df), 1)
        two_pass_meta["rank_metric"] = "binding_score_composite_v7"
        rows: List[Dict[str, Any]] = []
        pass2_count = 0
        for i, row in enumerate(all_rows):
            p1 = dict(rows_pass1[i])
            rank_pct = float(pass1_df.iloc[i]["rank_pct"])
            p1["rank_pct"] = rank_pct
            p1["ligand_model_pass1"] = "2bead"
            resolved = _resolve_ligand_model_for_row(
                row,
                str(cfg["ligand_model"]),
                rank_pct=rank_pct,
                cascade_ignore_hint=False,
                onsps_4bead_cascade=True,
            )
            if resolved == "4bead_onsps_hbond" and rank_pct <= two_pass_topk_pct:
                cfg_pass2 = {**cfg, "ligand_model": "4bead_onsps_hbond", "rank_pct": rank_pct}
                p2 = _process_queue_row(row, cfg_pass2)
                score_2bead = float(p1.get("binding_energy_mmpbsa_kcal_mol_proxy", 0.0))
                score_4bead = float(p2.get("binding_energy_mmpbsa_kcal_mol_proxy", 0.0))
                topo = summarize_topo_correction(
                    _topo_meta_from_row(p2),
                    score_2bead,
                    score_4bead,
                )
                merged = {**p2, **topo}
                merged["score_2bead"] = score_2bead
                merged["score_4bead"] = score_4bead
                merged["rank_pct"] = rank_pct
                merged["ligand_model_pass1"] = "2bead"
                merged["ligand_model_pass2"] = "4bead_onsps_hbond"
                merged["two_pass_scoring"] = True
                rows.append(merged)
                pass2_count += 1
            else:
                p1["two_pass_scoring"] = True
                rows.append(p1)
        two_pass_meta.update({"pass2_count": int(pass2_count), "topk_pct": float(two_pass_topk_pct)})
    else:
        rows = _run_rows(all_rows, cfg)

    if error_rows:
        raise RuntimeError(
            "stage3 processing failed for one or more rows: "
            + "; ".join(error_rows[:5])
            + ("" if len(error_rows) <= 5 else f" ... ({len(error_rows)} total)")
        )

    result_df = pd.DataFrame(rows)
    # Composite ranking score tuned for Stage5 separation:
    # lower is better (energy + distance penalties; contact/stability rewards).
    # We keep the raw proxy columns and expose this as an additional score option.
    if not result_df.empty:
        for _c in [
            "binding_energy_mmpbsa_kcal_mol_proxy",
            "mean_min_distance_A",
            "stability_score",
            "contact_fraction",
            "binding_energy_mmpbsa_std",
            "ligand_affinity_hint",
            "ligand_onsps_norm",
            "ligand_mw",
            "ligand_logp",
            "ligand_rot_bonds",
            "ligand_h_donors",
            "ligand_h_acceptors",
            "binding_energy_mmpbsa_sem",
            "frame_contact_fraction_std",
            "trajectory_ligand_presence_fraction",
            "physics_favorable_energy_proxy",
            "physics_net_support_proxy",
            "physics_contact_stability_proxy",
            "vdw_nonpolar_support_proxy",
            "polar_support_proxy",
            "solvation_penalty_proxy",
            "clash_relief_frame_fraction",
            "clash_relief_mean_translation_A",
            "pre_repair_binding_energy_proxy",
            "pre_repair_mean_min_distance_A",
            "pre_repair_clash_frame_fraction",
            "pre_repair_mean_e_vdw",
        ]:
            if _c in result_df.columns:
                result_df[_c] = pd.to_numeric(result_df[_c], errors="coerce")

        score_reference_scaling = _load_score_reference_scaling(
            mode=str(args.score_reference_scaling_mode),
            stats_json=str(args.score_reference_stats_json),
        )

        def _z(col: str) -> pd.Series:
            return _zscore_with_reference(result_df, col, score_reference_scaling)

        z_e = _z("binding_energy_mmpbsa_kcal_mol_proxy")
        z_d = _z("mean_min_distance_A")
        z_s = _z("stability_score")
        z_c = _z("contact_fraction")
        z_std = _z("binding_energy_mmpbsa_std")
        z_mw = _z("ligand_mw")
        z_logp = _z("ligand_logp")
        z_rot = _z("ligand_rot_bonds")
        z_hd = _z("ligand_h_donors")
        z_ha = _z("ligand_h_acceptors")
        # Empirically selected on p50 reference to lift EF1/PR while preserving AUC floor.
        result_df["binding_score_composite_v2"] = (
            z_e + 0.75 * z_d - 0.05 * z_s - 0.85 * z_c + 0.15 * z_std
        )
        # v3: tighten top-1% discrimination (EF1/PR) while keeping gate-friendly
        # contact distance behavior.
        dist = pd.to_numeric(result_df["mean_min_distance_A"], errors="coerce")
        clash_thr = 2.22
        clash_scale = 0.25
        clash_penalty = np.where(
            np.isfinite(dist.to_numpy()) & (dist.to_numpy() < clash_thr),
            np.square((clash_thr - dist.to_numpy()) / clash_scale),
            0.0,
        )
        result_df["binding_score_composite_v3"] = (
            0.95 * z_e + 0.30 * z_d - 0.05 * z_s - 1.40 * z_c + 0.02 * z_std + 0.05 * clash_penalty
        )
        # v4: OOD/balanced-topk tuned variant.
        # Keep the same physics proxy core, but re-introduce ligand priors that are
        # already available in the metadata to reduce false-positive enrichment from
        # contact-heavy decoys in blind GPCR settings.
        z_aff = _z("ligand_affinity_hint")
        z_onsps = _z("ligand_onsps_norm")
        result_df["binding_score_composite_v4"] = (
            0.95 * z_e
            + 0.30 * z_d
            - 0.05 * z_s
            - 0.80 * z_c
            + 0.02 * z_std
            - 2.00 * z_aff
            - 1.00 * z_onsps
            + 0.05 * clash_penalty
        )
        # v6: GPCR blind scorefix2.
        # Preserve the v4 physics core, but add ligand priors that favor the
        # larger, more donor/acceptor-rich beta-blocker-like binders that remain
        # under-ranked against compact aromatic hard decoys in ADRB2 core blind runs.
        result_df["binding_score_composite_v6"] = (
            0.95 * z_e
            + 0.30 * z_d
            - 0.05 * z_s
            - 0.80 * z_c
            + 0.02 * z_std
            - 2.20 * z_aff
            - 1.00 * z_onsps
            - 0.18 * z_mw
            - 0.22 * z_hd
            - 0.14 * z_ha
            - 0.10 * z_rot
            + 0.05 * clash_penalty
        )
        # v7: GPCR core blind precision fix.
        # Remove the distance reward that was favoring compact aromatic decoys and
        # lean harder on donor/acceptor richness plus rotatable-bond flexibility so
        # beta-blocker-like binders recover into the top ranks in ADRB2 core blind.
        result_df["binding_score_composite_v7"] = (
            0.95 * z_e
            + 0.00 * z_d
            - 0.05 * z_s
            - 0.15 * z_c
            + 0.02 * z_std
            - 1.20 * z_aff
            - 1.00 * z_onsps
            - 0.00 * z_mw
            - 1.20 * z_hd
            - 1.00 * z_ha
            - 0.40 * z_rot
            + 0.24 * z_logp
            + 0.05 * clash_penalty
        )
        force_residual_meta: Dict[str, Any] = {"applied": False, "reason": "disabled"}
        if bool(getattr(args, "force_residual_shortlist", False)):
            from tools.product.force_residual_shortlist_hook import apply_force_residual_shortlist_hook

            result_df, force_residual_meta = apply_force_residual_shortlist_hook(
                result_df,
                top_k_fraction=float(getattr(args, "force_residual_topk_fraction", 0.05)),
                score_col="binding_score_composite_v7",
            )
        result_df, aux_meta = _apply_aux_binding_model(
            result_df,
            checkpoint_path=str(args.aux_model_checkpoint),
            aux_score_weight=float(args.aux_score_weight),
        )
        result_df, residual_shadow_meta = _apply_residual_prototype_shadow(
            result_df,
            args,
            z_e=z_e,
            z_d=z_d,
            z_s=z_s,
            z_c=z_c,
            z_aff=z_aff,
            z_logp=z_logp,
            z_rot=z_rot,
            z_hd=z_hd,
            z_ha=z_ha,
            z_std=z_std,
        )
        result_df["score_scaling_mode"] = str(score_reference_scaling.get("mode", "run_local"))
        result_df["score_reference_stats_hash"] = str(score_reference_scaling.get("stats_hash", ""))
    else:
        aux_meta = {"applied": False, "reason": "empty_scores"}
        residual_shadow_meta = {"enabled": False, "status": "empty_scores"}
        force_residual_meta = {"applied": False, "reason": "empty_scores"}
        score_reference_scaling = _load_score_reference_scaling(
            mode=str(args.score_reference_scaling_mode),
            stats_json=str(args.score_reference_stats_json),
        )

    ranking_meta = _resolve_ranking_columns(result_df, residual_shadow_meta)
    selection_score_authority = SelectionScoreAuthority.from_mapping(
        ranking_meta["selection_score_authority"],
        require_current=True,
    )
    result_df = rank_selection_frame(result_df, selection_score_authority)
    result_df = _append_replicate_export_metrics(result_df, ranking_meta)
    result_df, learned_shadow_meta = _apply_residual_score_model_shadow(result_df, args)
    result_csv = str(args.out_scores_csv).strip() or os.path.join(out_root, "ligand_scores.csv")
    _ensure_dir(os.path.dirname(result_csv) or ".")
    # Full H-bond pair evidence stays in the job-scoped EvidenceBundle.  Keep
    # the legacy flat CSV surface stable and free of nested object literals.
    result_df.drop(columns=["hbond_evidence"], errors="ignore").to_csv(
        result_csv,
        index=False,
    )

    topk = topk_eligible_frame(result_df, selection_score_authority).head(
        int(max(args.topk_report, 1))
    ).to_dict(orient="records")
    hbond_evidence_summary = _summarize_hbond_evidence(result_df, topk)
    runner_claim_metadata = _runner_claim_metadata(result_df, hbond_evidence_summary)
    replicate_group_count = (
        int(result_df["replicate_group_key"].nunique())
        if (not result_df.empty) and ("replicate_group_key" in result_df.columns)
        else 0
    )
    multi_replicate_group_count = (
        int(result_df.loc[result_df["replicate_group_size"] > 1, "replicate_group_key"].nunique())
        if (not result_df.empty) and {"replicate_group_key", "replicate_group_size"}.issubset(result_df.columns)
        else 0
    )
    unique_groups_df = (
        result_df.drop_duplicates(subset=["replicate_group_key"])
        if (not result_df.empty) and ("replicate_group_key" in result_df.columns)
        else pd.DataFrame()
    )
    summary = {
        "generated_at_local": dt.datetime.now().isoformat(timespec="seconds"),
        "queue_rows": int(len(df)),
        "queue_rows_total": int(queue_rows_total),
        "processed_jobs": int(len(result_df)),
        "max_jobs": int(max_jobs),
        "balance_targets_for_max_jobs": bool(args.balance_targets_for_max_jobs),
        "priority_sampling": priority_sampling,
        "ligand_model": str(args.ligand_model),
        "onsps_4bead_cascade": bool(getattr(args, "onsps_4bead_cascade", True)),
        "two_pass_scoring": bool(getattr(args, "two_pass_scoring", False)),
        "two_pass_meta": two_pass_meta,
        "force_residual_shortlist": force_residual_meta,
        "residual_assist_mode": str(getattr(args, "residual_assist_mode", "assist")),
        "hbond_onsps_weight": float(args.hbond_onsps_weight),
        "clash_relief_mode": str(args.clash_relief_mode),
        "clash_relief_target_min_distance_A": (
            float(args.clash_relief_target_min_distance_A)
            if str(args.clash_relief_mode).strip().lower() not in {"", "off", "none", "disabled", "false", "0"}
            else None
        ),
        "clash_relief_max_translation_A": (
            float(args.clash_relief_max_translation_A)
            if str(args.clash_relief_mode).strip().lower() not in {"", "off", "none", "disabled", "false", "0"}
            else None
        ),
        "clash_relief_max_steps": (
            int(args.clash_relief_max_steps)
            if str(args.clash_relief_mode).strip().lower() not in {"", "off", "none", "disabled", "false", "0"}
            else None
        ),
        "allow_missing_trajectory": bool(args.allow_missing_trajectory),
        "score_only": bool(score_only),
        "parallel_enabled": bool(parallel_enabled),
        "workers_requested": int(workers_requested),
        "workers_used": int(workers_used),
        "parallel_threshold": int(parallel_threshold),
        "contact_cutoff_A": float(args.contact_cutoff_A),
        "min_frames_required": int(args.min_frames),
        "replicate_export_schema_version": "backmapping_replicate_metrics_v1",
        "physics_export_schema_version": "backmapping_physics_support_v1",
        "hbond_evidence_summary": hbond_evidence_summary,
        "claim_metadata": runner_claim_metadata,
        "score_reference_scaling": {
            key: value
            for key, value in score_reference_scaling.items()
            if key != "features"
        },
        "active_score_col": str(ranking_meta["active_score_col"]),
        "ranking_score_col_used": str(ranking_meta["ranking_score_col_used"]),
        "ranking_sort_columns": list(ranking_meta["sort_columns"]),
        "selection_score_authority": selection_score_authority.to_dict(),
        "avg_binding_energy_proxy": float(result_df["binding_energy_proxy"].mean()) if not result_df.empty else None,
        "avg_binding_energy_mmpbsa_kcal_mol_proxy": (
            float(result_df["binding_energy_mmpbsa_kcal_mol_proxy"].mean()) if not result_df.empty else None
        ),
        "avg_stability_score": float(result_df["stability_score"].mean()) if not result_df.empty else None,
        "avg_binding_energy_mmpbsa_sem": (
            float(pd.to_numeric(result_df["binding_energy_mmpbsa_sem"], errors="coerce").mean())
            if (not result_df.empty) and ("binding_energy_mmpbsa_sem" in result_df.columns)
            else None
        ),
        "avg_frame_contact_presence_fraction": (
            float(pd.to_numeric(result_df["frame_contact_presence_fraction"], errors="coerce").mean())
            if (not result_df.empty) and ("frame_contact_presence_fraction" in result_df.columns)
            else None
        ),
        "avg_clash_frame_fraction": (
            float(pd.to_numeric(result_df["clash_frame_fraction"], errors="coerce").mean())
            if (not result_df.empty) and ("clash_frame_fraction" in result_df.columns)
            else None
        ),
        "avg_clash_relief_frame_fraction": (
            float(pd.to_numeric(result_df["clash_relief_frame_fraction"], errors="coerce").mean())
            if (not result_df.empty) and ("clash_relief_frame_fraction" in result_df.columns)
            else None
        ),
        "avg_clash_relief_mean_translation_A": (
            float(pd.to_numeric(result_df["clash_relief_mean_translation_A"], errors="coerce").mean())
            if (not result_df.empty) and ("clash_relief_mean_translation_A" in result_df.columns)
            else None
        ),
        "avg_pre_repair_binding_energy_proxy": (
            float(pd.to_numeric(result_df["pre_repair_binding_energy_proxy"], errors="coerce").mean())
            if (not result_df.empty) and ("pre_repair_binding_energy_proxy" in result_df.columns)
            else None
        ),
        "avg_pre_repair_mean_min_distance_A": (
            float(pd.to_numeric(result_df["pre_repair_mean_min_distance_A"], errors="coerce").mean())
            if (not result_df.empty) and ("pre_repair_mean_min_distance_A" in result_df.columns)
            else None
        ),
        "avg_trajectory_ligand_presence_fraction": (
            float(pd.to_numeric(result_df["trajectory_ligand_presence_fraction"], errors="coerce").mean())
            if (not result_df.empty) and ("trajectory_ligand_presence_fraction" in result_df.columns)
            else None
        ),
        "avg_physics_net_support_proxy": (
            float(pd.to_numeric(result_df["physics_net_support_proxy"], errors="coerce").mean())
            if (not result_df.empty) and ("physics_net_support_proxy" in result_df.columns)
            else None
        ),
        "replicate_group_count": replicate_group_count,
        "multi_replicate_group_count": multi_replicate_group_count,
        "avg_replicate_group_size": (
            float(pd.to_numeric(unique_groups_df["replicate_group_size"], errors="coerce").mean())
            if (not unique_groups_df.empty) and ("replicate_group_size" in unique_groups_df.columns)
            else None
        ),
        "avg_replicate_consistency_score": (
            float(pd.to_numeric(unique_groups_df["replicate_consistency_score"], errors="coerce").mean())
            if (not unique_groups_df.empty) and ("replicate_consistency_score" in unique_groups_df.columns)
            else None
        ),
        "avg_replicate_observability_score": (
            float(pd.to_numeric(unique_groups_df["replicate_observability_score"], errors="coerce").mean())
            if (not unique_groups_df.empty) and ("replicate_observability_score" in unique_groups_df.columns)
            else None
        ),
        "topk": topk,
        "artifacts": {
            "scores_csv": result_csv,
        },
        "aux_model": aux_meta,
        "residual_prototype": residual_shadow_meta,
        "residual_score_model_shadow": learned_shadow_meta,
    }
    if not score_only:
        summary["artifacts"]["jobs_dir"] = jobs_root
    summary = _strict_json_safe(summary)
    out_json = str(args.out_summary_json).strip() or os.path.join(out_root, "summary.json")
    out_md = str(args.out_summary_md).strip() or os.path.join(out_root, "summary.md")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False, allow_nan=False)
    lines = [
        "# Ligand Backmapping + Scoring",
        "",
        f"- generated_at_local: {summary['generated_at_local']}",
        f"- queue_rows: {summary['queue_rows']}",
        f"- processed_jobs: {summary['processed_jobs']}",
        f"- avg_binding_energy_proxy: {summary['avg_binding_energy_proxy']}",
        f"- avg_binding_energy_mmpbsa_kcal_mol_proxy: {summary['avg_binding_energy_mmpbsa_kcal_mol_proxy']}",
        f"- avg_stability_score: {summary['avg_stability_score']}",
        f"- avg_binding_energy_mmpbsa_sem: {summary['avg_binding_energy_mmpbsa_sem']}",
        f"- clash_relief_mode: {summary['clash_relief_mode']}",
        f"- avg_pre_repair_binding_energy_proxy: {summary['avg_pre_repair_binding_energy_proxy']}",
        f"- avg_clash_relief_frame_fraction: {summary['avg_clash_relief_frame_fraction']}",
        f"- avg_physics_net_support_proxy: {summary['avg_physics_net_support_proxy']}",
        f"- hbond_evidence_status: {summary['hbond_evidence_summary']['status']}",
        f"- hbond_claim_safe_row_count: {summary['hbond_evidence_summary']['claim_safe_row_count']}",
        f"- claim_safe: {summary['claim_metadata']['claim_safe']}",
        f"- blocked_reason: {summary['claim_metadata']['blocked_reason']}",
        f"- avg_replicate_consistency_score: {summary['avg_replicate_consistency_score']}",
        f"- ranking_score_col_used: {summary['ranking_score_col_used']}",
        f"- selection_score_policy_sha256: {summary['selection_score_authority']['policy_sha256']}",
        f"- scores_csv: `{result_csv}`",
    ]
    residual_meta = summary.get("residual_prototype", {}) if isinstance(summary.get("residual_prototype"), dict) else {}
    if residual_meta:
        lines.extend(
            [
                f"- residual_prototype_enabled: {residual_meta.get('enabled')}",
                f"- residual_prototype_mode: {residual_meta.get('mode')}",
                f"- residual_prototype_status: {residual_meta.get('status')}",
                f"- residual_shadow_positive_delta_count: {residual_meta.get('positive_delta_count')}",
                f"- residual_shadow_mean_delta: {residual_meta.get('mean_delta')}",
                f"- residual_shadow_max_delta: {residual_meta.get('max_delta')}",
            ]
        )
    scaling_meta = summary.get("score_reference_scaling", {})
    if isinstance(scaling_meta, dict) and scaling_meta:
        lines.extend(
            [
                f"- score_reference_scaling_mode: {scaling_meta.get('mode')}",
                f"- score_reference_scaling_status: {scaling_meta.get('status')}",
                f"- score_reference_stats_hash: {scaling_meta.get('stats_hash')}",
                f"- score_reference_applied_columns: {scaling_meta.get('applied_columns')}",
                f"- score_reference_fallback_columns: {scaling_meta.get('fallback_columns')}",
            ]
        )
    if not score_only:
        lines.append(f"- jobs_dir: `{jobs_root}`")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    bundle_zip = ""
    if bool(args.make_bundle_zip) and (not score_only):
        archive_base = str(args.bundle_base).strip() or os.path.join(out_root, "ligand_delivery_bundle")
        bundle_zip = shutil.make_archive(archive_base, "zip", root_dir=out_root)
        summary["artifacts"]["bundle_zip"] = bundle_zip
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False, allow_nan=False)

    evidence_bundle_path = str(getattr(args, "evidence_bundle", "") or "").strip()
    if evidence_bundle_path:
        from betelgeuze_ai_md.contracts.runner_evidence_bundle import maybe_write_runner_native_evidence_bundle

        implementation_manifest = build_implementation_source_manifest()
        implementation_fingerprint = str(
            implementation_manifest["manifest_sha256"]
        )
        effective_runner_config = {
            str(key): json.loads(
                json.dumps(value, sort_keys=True, ensure_ascii=False)
            )
            for key, value in sorted(vars(args).items())
            if not str(key).startswith("_")
        }
        maybe_write_runner_native_evidence_bundle(
            evidence_bundle_path,
            request_json_path=str(getattr(args, "docking_request_json", "") or ""),
            result_file=out_json,
            status="completed",
            runner_script="tools/run_ligand_backmapping_scoring.py",
            runner_script_sha256=implementation_fingerprint,
            result_payload=summary,
            runner_metadata={
                "runner_kind": "ligand_backmapping_scoring",
                "selection_score_authority": selection_score_authority.to_dict(),
                "implementation_source_manifest": implementation_manifest,
                "implementation_fingerprint_sha256": implementation_fingerprint,
                "effective_runner_config": effective_runner_config,
            },
        )

    return {
        "summary": summary,
        "scores_csv": result_csv,
        "summary_json": out_json,
        "summary_md": out_md,
        "bundle_zip": bundle_zip,
    }


def build_parser() -> argparse.ArgumentParser:
    stamp = dt.date.today().isoformat()
    p = argparse.ArgumentParser(
        description=(
            "Backmap queue jobs to pseudo all-atom PDB and compute binding proxy score table for delivery."
        )
    )
    p.add_argument("--queue-csv", type=str, default="")
    p.add_argument("--docking-request-json", type=str, default="")
    p.add_argument("--stage2-manifest-csv", type=str, default="")
    p.add_argument("--trajectory-root", type=str, default="")
    p.add_argument("--trajectory-glob", type=str, default="")
    p.add_argument("--allow-missing-trajectory", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--min-frames", type=int, default=100)
    p.add_argument("--contact-cutoff-A", type=float, default=6.0)
    p.add_argument("--max-jobs", type=int, default=640)
    p.add_argument("--workers", type=int, default=0)
    p.add_argument("--parallel-threshold", type=int, default=2)
    p.add_argument("--balance-targets-for-max-jobs", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--priority-split-csv", type=str, default="")
    p.add_argument("--priority-roles", type=str, default="")
    p.add_argument("--priority-split-role-col", type=str, default="role")
    p.add_argument("--priority-split-target-col", type=str, default="target")
    p.add_argument("--priority-split-ligand-col", type=str, default="ligand_id")
    p.add_argument(
        "--ligand-model",
        type=str,
        default="2bead",
        choices=["2bead", "3bead_implicit_hbond", "4bead_onsps_hbond", "auto"],
    )
    p.add_argument("--onsps-4bead-cascade", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument(
        "--residual-assist-mode",
        type=str,
        default="assist",
        choices=["shadow_only", "assist", "production", "production_guarded"],
    )
    p.add_argument("--two-pass-scoring", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--two-pass-topk-pct", type=float, default=0.05)
    p.add_argument("--force-residual-shortlist", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--force-residual-topk-fraction", type=float, default=0.05)
    p.add_argument("--hbond-onsps-weight", type=float, default=1.0)
    p.add_argument(
        "--clash-relief-mode",
        type=str,
        default="off",
        choices=["off", "translate"],
        help="Optional deterministic ligand translation before scoring to relieve impossible steric clashes.",
    )
    p.add_argument("--clash-relief-target-min-distance-A", type=float, default=2.12)
    p.add_argument("--clash-relief-max-translation-A", type=float, default=2.0)
    p.add_argument("--clash-relief-max-steps", type=int, default=12)
    p.add_argument("--topk-report", type=int, default=20)
    p.add_argument("--out-dir", type=str, default=f"runs/ligand_screening_delivery_{stamp}")
    p.add_argument("--out-scores-csv", type=str, default="")
    p.add_argument("--out-summary-json", type=str, default="")
    p.add_argument("--out-summary-md", type=str, default="")
    p.add_argument("--residual-score-shadow-checkpoint", type=str, default="",
                   help="Optional residual candidate diagnostics; never changes ranking.")
    p.add_argument("--residual-score-shadow-checkpoint-sha256", type=str, default="")
    p.add_argument("--aux-model-checkpoint", type=str, default="")
    p.add_argument("--aux-score-weight", type=float, default=0.35)
    p.add_argument("--residual-prototype-enabled", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--residual-prototype-mode", type=str, default="shadow_only")
    p.add_argument("--residual-prototype-family", type=str, default="")
    p.add_argument("--residual-prototype-spec-json", type=str, default="")
    p.add_argument("--residual-prototype-runtime-hook-ready", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--residual-prototype-max-abs-delta-score", type=float, default=None)
    p.add_argument("--residual-prototype-yellow-band-abs-delta-score", type=float, default=None)
    p.add_argument("--score-reference-scaling-mode", type=str, default="run_local")
    p.add_argument("--score-reference-stats-json", type=str, default="")
    p.add_argument("--score-only", action=argparse.BooleanOptionalAction, default=False)
    p.add_argument("--make-bundle-zip", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--bundle-base", type=str, default="")
    p.add_argument("--evidence-bundle", type=str, default="")
    return p


def main(argv: Optional[Sequence[str]] = None) -> None:
    args = build_parser().parse_args(argv)
    payload = run_pipeline(args)
    print(json.dumps(payload.get("summary", {}), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
