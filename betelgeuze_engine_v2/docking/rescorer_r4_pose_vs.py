"""R4-PoseVS dual-head Zero-Torch pose / VS-affinity rescorer (pure NumPy runtime).

Schema: ``betelgeuze.rescorer_r4_pose_vs/1.0.0`` (weights JSON sibling
``rescorer_r4_pose_vs.json``).

Deterministic forward pass (w3 Rust native parity contract):
  Let x be a 1-D feature vector of length D matching ``feature_names``.
  For each ensemble member m:
    z = (x - feature_mean[m]) / max(feature_std[m], 1e-6)
    h1 = tanh(z @ w1[m] + b1[m])
    h2 = tanh(h1 @ w2[m] + b2[m])
    y[m] = (h2 @ w3[m] + b3[m])[0] + (z @ linear_w[m] + linear_b[m])
  Ensemble means:
    raw_pose = mean_m y_pose[m]
    member_pkd[m] = pkd_scale[m] * y_vs[m] + pkd_bias[m]
    predicted_pKd = mean_m member_pkd[m]
  Clash guard (feature index of ``clash_min_distance_ratio``):
    if ratio < 0.80:
        wall = wall_weight * clip((0.80 - ratio) / (0.80 - 0.75), 0, 1)
    else:
        wall = 0
  Outputs:
    pose_score = anchor_base_score + alpha_max * tanh(raw_pose / alpha_max) + wall
    predicted_pKd = mean_m member_pkd[m]
    vs_rank_score = -predicted_pKd
    member_pkd_std = population std of member_pkd[m]
    pose_member_std = population std of y_pose[m]
    confidence_tier = "high" if max(member_pkd_std, pose_member_std) <= 0.5
      else "medium" if <= 1.2 else "low"
    applicability_warning = non-None string when out-of-domain (heavy atoms <8 or
      >80, rotatable bonds >30, clash ratio <0.80, or max(vs/pk pose member std)
      > 1.2), otherwise None.

Feature extraction (Python helper; also documented in docstrings):
  * 16 pair distance RBF channels over receptor-ligand heavy-atom pairs:
    ch_k = sum_j fc(r_j) * exp(-0.5*((r_j - c_k)/sigma)^2) / max(n_heavy, 1)
    with fc(r) = 0.5*(1+cos(pi*r/r_cutoff)) for r < r_cutoff else 0.
    Existing R3 pair geometry provides pairs with r <= 6.0 A; the fixed
    pair_channels.r_cutoff is 6.5 A.
  * clash_min_distance_ratio = min_j clip(r_j / (r_j - s_j), 0, 2) over pairs
    with vdw_sum = r_j - s_j > 0.1 (2.0 if no pair).
  * surface_min / surface_mean = clip(min/mean(s_j), -2, 5).
  * elec_clipped_per_heavy = clip(sum_j clip(elec_j,-10,10) / max(n_heavy,1), -10, 10).
  * dir_cos_mean_0..4 = clip(mean_j dirs[j,k], -1, 1) (0 if no pairs).
  * pair_count_per_heavy = n_pairs / max(n_heavy, 1).
  * lig_heavy_atoms, lig_rotatable_bonds, fragment_le15, high_rotor_ge8.
  * lig/rec_hydrophobic_aromatic_pair_fraction = fraction of pairs whose
    ligand/receptor type is in {C_hyd(0), C_arom(2), S(10), Halogen(12)}.
  * dir_abs_per_heavy = sum_j mean_k |dirs[j,k]| / max(n_heavy, 1).
  * anchor_base_score = supplied base score (B0/anchor; total_score fallback).
  * baseline_r35_delta = existing pure-NumPy R3.5 pair-pose bounded residual
    evaluated on the same pair geometry (baseline feature for residual
    refinement; all 35 entries are standardized by per-member feature_mean/std).

``predicted_pKd`` is an uncalibrated surrogate head trained on local non-CASF
train-split docking/pose energy targets; all claim flags are False and it must
not be interpreted as experimental affinity.  Zero-Torch runtime.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct
from typing import Any, Mapping, Sequence

import numpy as np

SCHEMA_ID = "betelgeuze.rescorer_r4_pose_vs/1.0.0"
VERSION = "1.0.0"
DEFAULT_R4_MODEL_PATH: Path = Path(__file__).with_name("rescorer_r4_pose_vs.json")
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

PAIR_N_CHANNELS = 16
PAIR_CENTERS = np.linspace(1.5, 6.5, PAIR_N_CHANNELS, dtype=np.float64).tolist()
PAIR_SIGMA = 0.5
PAIR_R_CUTOFF = 6.5
CLASH_RATIO_LOW = 0.75
CLASH_RATIO_HIGH = 0.80
CLASH_WALL_WEIGHT = 1.0
ALPHA_MAX = 3.0
CONF_HIGH_MAX_STD = 0.5
CONF_MEDIUM_MAX_STD = 1.2
_HYDROPHOBIC_AROMATIC_TYPES = frozenset({0, 2, 10, 12})

FEATURE_NAMES: tuple[str, ...] = tuple(
    [f"pair_rbf_{i:02d}" for i in range(PAIR_N_CHANNELS)]
    + [
        "clash_min_distance_ratio",
        "surface_min",
        "surface_mean",
        "elec_clipped_per_heavy",
    ]
    + [f"dir_cos_mean_{i}" for i in range(5)]
    + [
        "pair_count_per_heavy",
        "lig_heavy_atoms",
        "lig_rotatable_bonds",
        "fragment_le15",
        "high_rotor_ge8",
        "lig_hydrophobic_aromatic_pair_fraction",
        "rec_hydrophobic_aromatic_pair_fraction",
        "dir_abs_per_heavy",
        "anchor_base_score",
        "baseline_r35_delta",
    ]
)
FEATURE_INDEX: Mapping[str, int] = {name: i for i, name in enumerate(FEATURE_NAMES)}
N_FEATURES = len(FEATURE_NAMES)
ANCHOR_INDEX = FEATURE_INDEX["anchor_base_score"]
CLASH_INDEX = FEATURE_INDEX["clash_min_distance_ratio"]
BASELINE_R35_INDEX = FEATURE_INDEX["baseline_r35_delta"]
HEAVY_INDEX = FEATURE_INDEX["lig_heavy_atoms"]
ROTOR_INDEX = FEATURE_INDEX["lig_rotatable_bonds"]


def _clip(value: float, low: float, high: float) -> float:
    return float(max(low, min(high, value)))


def _r4_feature_vector_sha256(features: np.ndarray) -> str:
    """Canonical SHA-256 of a 35-d feature vector (little-endian float64)."""
    vector = np.asarray(features, dtype=np.float64).reshape(-1)
    if vector.shape != (N_FEATURES,):
        raise ValueError(
            f"expected {N_FEATURES} feature values for sha256, got {vector.shape}"
        )
    payload = struct.pack(
        "<" + ("d" * N_FEATURES), *[float(v) for v in vector]
    )
    return hashlib.sha256(payload).hexdigest()


def pair_feature_vector_from_arrays(
    r: np.ndarray,
    s: np.ndarray,
    elec: np.ndarray,
    dirs: np.ndarray,
    lig_type: np.ndarray,
    rec_type: np.ndarray,
    *,
    n_heavy: int,
    rotatable_bonds: int,
    anchor_base_score: float,
    baseline_r35_delta: float = 0.0,
    r_centers: Sequence[float] = PAIR_CENTERS,
    sigma: float = PAIR_SIGMA,
    r_cutoff: float = PAIR_R_CUTOFF,
) -> np.ndarray:
    """Deterministic 34-D feature vector from pair geometry arrays."""
    r_arr = np.asarray(r, dtype=np.float64).reshape(-1)
    s_arr = np.asarray(s, dtype=np.float64).reshape(-1)
    elec_arr = np.asarray(elec, dtype=np.float64).reshape(-1)
    dirs_arr = np.asarray(dirs, dtype=np.float64)
    if dirs_arr.ndim != 2 or dirs_arr.shape[1] != 5:
        dirs_arr = dirs_arr.reshape(-1, 5) if dirs_arr.size else np.zeros((0, 5))
    lig_t = np.asarray(lig_type, dtype=np.int64).reshape(-1)
    rec_t = np.asarray(rec_type, dtype=np.int64).reshape(-1)
    m = int(r_arr.shape[0])
    n = float(max(int(n_heavy), 1))
    centers = np.asarray(r_centers, dtype=np.float64)
    if centers.shape != (PAIR_N_CHANNELS,):
        raise ValueError("r_centers must have exactly 16 entries")
    if m:
        inside = r_arr < float(r_cutoff)
        fc = np.where(
            inside,
            0.5 * (1.0 + np.cos(np.pi * np.minimum(r_arr, float(r_cutoff)) / float(r_cutoff))),
            0.0,
        )
        d = (r_arr[:, None] - centers[None, :]) / float(sigma)
        channels = (np.exp(-0.5 * d * d) * fc[:, None]).sum(axis=0) / n
        vdw = r_arr - s_arr
        ratio_mask = vdw > 0.1
        if np.any(ratio_mask):
            clash_ratio = float(
                np.min(np.clip(r_arr[ratio_mask] / vdw[ratio_mask], 0.0, 2.0))
            )
        else:
            clash_ratio = 2.0
        surface_min = _clip(float(np.min(s_arr)), -2.0, 5.0)
        surface_mean = _clip(float(np.mean(s_arr)), -2.0, 5.0)
        elec_sum = _clip(
            float(np.sum(np.clip(elec_arr, -10.0, 10.0)) / n), -10.0, 10.0
        )
        dir_means = [
            _clip(float(np.mean(dirs_arr[:, k])), -1.0, 1.0) for k in range(5)
        ]
        pair_count = float(m) / n
        lig_hyd = float(
            np.mean([1.0 if int(t) in _HYDROPHOBIC_AROMATIC_TYPES else 0.0 for t in lig_t])
        )
        rec_hyd = float(
            np.mean([1.0 if int(t) in _HYDROPHOBIC_AROMATIC_TYPES else 0.0 for t in rec_t])
        )
        dir_abs = float(np.sum(np.mean(np.abs(dirs_arr), axis=1)) / n)
    else:
        channels = np.zeros(PAIR_N_CHANNELS, dtype=np.float64)
        clash_ratio = 2.0
        surface_min = 0.0
        surface_mean = 0.0
        elec_sum = 0.0
        dir_means = [0.0] * 5
        pair_count = 0.0
        lig_hyd = 0.0
        rec_hyd = 0.0
        dir_abs = 0.0
    vector = np.concatenate(
        [
            np.asarray(channels, dtype=np.float64),
            np.asarray(
                [
                    clash_ratio,
                    surface_min,
                    surface_mean,
                    elec_sum,
                    *dir_means,
                    pair_count,
                    float(int(n_heavy)),
                    float(int(rotatable_bonds)),
                    1.0 if int(n_heavy) <= 15 else 0.0,
                    1.0 if int(rotatable_bonds) >= 8 else 0.0,
                    lig_hyd,
                    rec_hyd,
                    dir_abs,
                    float(anchor_base_score),
                    float(baseline_r35_delta),
                ],
                dtype=np.float64,
            ),
        ]
    )
    if vector.shape != (N_FEATURES,):
        raise ValueError(f"unexpected feature vector shape {vector.shape}")
    return np.nan_to_num(
        vector, nan=0.0, posinf=0.0, neginf=0.0
    )


def _clash_wall(
    ratio: float,
    *,
    ratio_low: float = CLASH_RATIO_LOW,
    ratio_high: float = CLASH_RATIO_HIGH,
    wall_weight: float = CLASH_WALL_WEIGHT,
) -> float:
    if not math.isfinite(float(ratio)):
        return 0.0
    r = float(ratio)
    if r >= float(ratio_high):
        return 0.0
    frac = (float(ratio_high) - r) / max(1.0e-12, float(ratio_high) - float(ratio_low))
    return float(float(wall_weight) * _clip(frac, 0.0, 1.0))


@dataclass(frozen=True)
class _Member:
    seed: int
    feature_mean: np.ndarray
    feature_std: np.ndarray
    w1: np.ndarray
    b1: np.ndarray
    w2: np.ndarray
    b2: np.ndarray
    w3: np.ndarray
    b3: np.ndarray
    linear_w: np.ndarray
    linear_b: float
    pkd_scale: float = 1.0
    pkd_bias: float = 0.0

    @classmethod
    def from_payload(
        cls,
        payload: Mapping[str, Any],
        *,
        require_pkd: bool = False,
    ) -> "_Member":
        mlp = payload["mlp"]
        if require_pkd:
            for key in ("pkd_scale", "pkd_bias"):
                if key not in payload:
                    raise ValueError(f"vs_affinity_head member missing {key}")
            pkd_scale = float(payload["pkd_scale"])
            pkd_bias = float(payload["pkd_bias"])
            if not math.isfinite(pkd_scale) or not math.isfinite(pkd_bias):
                raise ValueError("non-finite vs member pkd_scale/pkd_bias")
        else:
            pkd_scale = 1.0
            pkd_bias = 0.0
        return cls(
            seed=int(payload.get("seed", 0)),
            feature_mean=np.asarray(payload["feature_mean"], dtype=np.float64),
            feature_std=np.maximum(
                np.asarray(payload["feature_std"], dtype=np.float64), 1.0e-6
            ),
            w1=np.asarray(mlp["w1"], dtype=np.float64),
            b1=np.asarray(mlp["b1"], dtype=np.float64),
            w2=np.asarray(mlp["w2"], dtype=np.float64),
            b2=np.asarray(mlp["b2"], dtype=np.float64),
            w3=np.asarray(mlp["w3"], dtype=np.float64),
            b3=np.asarray(mlp["b3"], dtype=np.float64),
            linear_w=np.asarray(payload["linear_w"], dtype=np.float64),
            linear_b=float(payload["linear_b"]),
            pkd_scale=pkd_scale,
            pkd_bias=pkd_bias,
        )

    def forward(self, x: np.ndarray) -> np.ndarray:
        x_arr = np.asarray(x, dtype=np.float64)
        if x_arr.ndim == 1:
            x_arr = x_arr[None, :]
        if x_arr.shape[1] != N_FEATURES:
            raise ValueError(f"expected {N_FEATURES} features, got {x_arr.shape[1]}")
        z = (x_arr - self.feature_mean[None, :]) / self.feature_std[None, :]
        h1 = np.tanh(z @ self.w1 + self.b1[None, :])
        h2 = np.tanh(h1 @ self.w2 + self.b2[None, :])
        out = (h2 @ self.w3).reshape(-1)
        b3 = float(self.b3.reshape(-1)[0]) if self.b3.size else 0.0
        return out + b3 + (z @ self.linear_w) + float(self.linear_b)


class R4PoseVSRescorer:
    """Pure-NumPy dual-head R4-PoseVS rescorer."""

    def __init__(self, payload: Mapping[str, Any]) -> None:
        if payload.get("schema_id") != SCHEMA_ID:
            raise ValueError(f"unexpected schema_id: {payload.get('schema_id')!r}")
        if str(payload.get("version")) != VERSION:
            raise ValueError(f"unexpected version: {payload.get('version')!r}")
        self.payload = dict(payload)
        self.feature_names = tuple(payload["feature_names"])
        if self.feature_names != FEATURE_NAMES:
            raise ValueError("feature_names do not match frozen R4 feature contract")
        pc = payload["pair_channels"]
        if int(pc["n_channels"]) != PAIR_N_CHANNELS:
            raise ValueError("pair_channels.n_channels must be 16")
        centers = np.asarray(pc["r_centers"], dtype=np.float64)
        if centers.shape != (PAIR_N_CHANNELS,):
            raise ValueError("pair_channels.r_centers must have 16 entries")
        self.pair_centers = centers.tolist()
        self.pair_sigma = float(pc["sigma"])
        self.pair_r_cutoff = float(pc["r_cutoff"])
        cg = payload["clash_guard"]
        self.clash_low = float(cg["ratio_low"])
        self.clash_high = float(cg["ratio_high"])
        self.clash_wall_weight = float(cg["wall_weight"])
        ph = payload["pose_head"]
        self.anchor = str(ph.get("anchor", "b0"))
        if self.anchor != "b0":
            raise ValueError("pose_head.anchor must be 'b0'")
        self.alpha_max = float(ph["alpha_max"])
        self.pose_members = [
            _Member.from_payload(m, require_pkd=False) for m in ph["members"]
        ]
        if len(self.pose_members) < 3:
            raise ValueError("pose_head requires >=3 ensemble members")
        vh = payload["vs_affinity_head"]
        self.vs_members = [
            _Member.from_payload(m, require_pkd=True) for m in vh["members"]
        ]
        if len(self.vs_members) < 3:
            raise ValueError("vs_affinity_head requires >=3 ensemble members")
        ct = vh.get("confidence_thresholds", payload.get("confidence_thresholds", {}))
        self.high_max_std = float(ct.get("high_max_std", CONF_HIGH_MAX_STD))
        self.medium_max_std = float(ct.get("medium_max_std", CONF_MEDIUM_MAX_STD))
        self._validate_weights()

    def _validate_weights(self) -> None:
        for group in (self.pose_members, self.vs_members):
            for m in group:
                if m.w1.shape[0] != N_FEATURES:
                    raise ValueError("w1 input dimension mismatch")
                if m.b1.shape[0] != m.w1.shape[1]:
                    raise ValueError("b1 dimension mismatch")
                if m.w2.shape != (m.w1.shape[1], m.b2.shape[0]):
                    raise ValueError("w2 shape mismatch")
                if m.b2.shape[0] != m.w2.shape[1]:
                    raise ValueError("b2 dimension mismatch")
                if m.w3.reshape(-1).shape[0] != m.w2.shape[1]:
                    raise ValueError("w3 dimension mismatch")
                if m.feature_mean.shape != (N_FEATURES,) or m.feature_std.shape != (N_FEATURES,):
                    raise ValueError("feature mean/std dimension mismatch")
                if m.linear_w.shape != (N_FEATURES,):
                    raise ValueError("linear_w dimension mismatch")

    @classmethod
    def from_json(cls, path: str | Path | None = None) -> "R4PoseVSRescorer":
        target = Path(path) if path is not None else DEFAULT_R4_MODEL_PATH
        if not target.is_file():
            raise FileNotFoundError(f"R4-PoseVS weights JSON not found: {target}")
        payload = json.loads(target.read_text(encoding="utf-8"))
        return cls(payload)

    def _pose_outputs_full(
        self, features: np.ndarray
    ) -> tuple[
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
    ]:
        x = np.asarray(features, dtype=np.float64)
        if x.ndim == 1:
            x = x[None, :]
        member_raw = np.stack([m.forward(x) for m in self.pose_members], axis=0)
        raw_mean = member_raw.mean(axis=0)
        bounded = self.alpha_max * np.tanh(raw_mean / max(1.0e-12, self.alpha_max))
        anchor = x[:, ANCHOR_INDEX]
        ratios = x[:, CLASH_INDEX]
        wall = np.asarray(
            [
                _clash_wall(
                    float(r),
                    ratio_low=self.clash_low,
                    ratio_high=self.clash_high,
                    wall_weight=self.clash_wall_weight,
                )
                for r in ratios
            ],
            dtype=np.float64,
        )
        pose_score = anchor + bounded + wall
        return (
            pose_score,
            member_raw.std(axis=0),
            wall,
            raw_mean,
            bounded,
            anchor,
            ratios,
        )

    def _pose_outputs(
        self, features: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        pose_score, pose_std, wall, *_rest = self._pose_outputs_full(features)
        return pose_score, pose_std, wall

    def _vs_outputs(self, features: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        x = np.asarray(features, dtype=np.float64)
        if x.ndim == 1:
            x = x[None, :]
        member_raw = np.stack([m.forward(x) for m in self.vs_members], axis=0)
        member_pkd = np.stack(
            [
                m.pkd_scale * member_raw[idx] + m.pkd_bias
                for idx, m in enumerate(self.vs_members)
            ],
            axis=0,
        )
        predicted_pkd = member_pkd.mean(axis=0)
        return predicted_pkd, member_pkd.std(axis=0)

    def predict_from_feature_vectors(
        self,
        pose_features: np.ndarray,
        vs_features: np.ndarray,
        *,
        include_internal_components: bool = False,
    ) -> list[dict[str, Any]]:
        if not isinstance(include_internal_components, bool):
            raise ValueError("include_internal_components must be a bool")
        pf = np.asarray(pose_features, dtype=np.float64)
        vf = np.asarray(vs_features, dtype=np.float64)
        if pf.ndim == 1:
            pf = pf[None, :]
        if vf.ndim == 1:
            vf = vf[None, :]
        if pf.ndim != 2 or pf.shape[1] != N_FEATURES:
            raise ValueError(f"pose_features must be [N,{N_FEATURES}]")
        if vf.ndim != 2 or vf.shape[1] != N_FEATURES:
            raise ValueError(f"vs_features must be [N,{N_FEATURES}]")
        n = pf.shape[0]
        if vf.shape[0] != n:
            raise ValueError("pose_features and vs_features must have equal N")
        if include_internal_components:
            (
                pose_score,
                pose_std,
                wall,
                raw_mean,
                bounded,
                anchor,
                ratios,
            ) = self._pose_outputs_full(pf)
        else:
            pose_score, pose_std, _wall = self._pose_outputs(pf)
        predicted_pkd, vs_std = self._vs_outputs(vf)
        out: list[dict[str, Any]] = []
        for i in range(n):
            # OOD / disagreement warning (single deterministic policy)
            reasons: list[str] = []
            heavy = float(vf[i, HEAVY_INDEX])
            rotors = float(vf[i, ROTOR_INDEX])
            ratio = float(vf[i, CLASH_INDEX])
            if heavy < 8.0 or heavy > 80.0:
                reasons.append(f"extreme_heavy_atoms={heavy:g}")
            if rotors > 30.0:
                reasons.append(f"extreme_rotatable_bonds={rotors:g}")
            if ratio < self.clash_high:
                reasons.append(f"clash_min_ratio={ratio:.4f}<{self.clash_high:g}")
            disagreement = float(max(vs_std[i], pose_std[i]))
            if disagreement > self.medium_max_std:
                reasons.append(f"ensemble_std={disagreement:.4f}>{self.medium_max_std:g}")
            if not np.all(np.isfinite(vf[i])) or not np.all(np.isfinite(pf[i])):
                reasons.append("non_finite_feature")
            if disagreement <= self.high_max_std:
                tier = "high"
            elif disagreement <= self.medium_max_std:
                tier = "medium"
            else:
                tier = "low"
            entry: dict[str, Any] = {
                "pose_score": float(pose_score[i]),
                "predicted_pKd": float(predicted_pkd[i]),
                "vs_rank_score": float(-predicted_pkd[i]),
                "confidence_tier": tier,
                "applicability_warning": (
                    "out_of_domain:" + ",".join(reasons) if reasons else None
                ),
            }
            if include_internal_components:
                entry.update(
                    {
                        "raw_pose": float(raw_mean[i]),
                        "bounded": float(bounded[i]),
                        "wall": float(wall[i]),
                        "clash_min_distance_ratio": float(ratios[i]),
                        "anchor_base_score": float(anchor[i]),
                        "baseline_r35_delta": float(pf[i, BASELINE_R35_INDEX]),
                        "r4_feature_vector_sha256": _r4_feature_vector_sha256(
                            pf[i]
                        ),
                        "pose_member_std": float(pose_std[i]),
                        "vs_member_std": float(vs_std[i]),
                    }
                )
            out.append(entry)
        return out

    def score_pose(
        self,
        r2_ctx: Any,
        coords: Any,
        score_terms: Mapping[str, Any],
        *,
        base_score: float | None = None,
        include_internal_components: bool = False,
    ) -> dict[str, Any]:
        """High-level production hook for one candidate pose."""
        features = extract_pose_feature_vectors(
            r2_ctx,
            [np.asarray(coords, dtype=np.float64)],
            base_scores=[
                float(
                    base_score
                    if base_score is not None
                    else float(score_terms.get("total_score", 0.0) or 0.0)
                )
            ],
            scorer=self,
        )
        return self.predict_from_feature_vectors(
            features,
            features,
            include_internal_components=include_internal_components,
        )[0]

    def score_poses_batch(
        self,
        r2_ctx: Any,
        coords_list: Sequence[Any],
        score_terms_list: Sequence[Mapping[str, Any]],
        base_scores: Sequence[float] | None = None,
        *,
        include_internal_components: bool = False,
    ) -> list[dict[str, Any]]:
        if len(coords_list) != len(score_terms_list):
            raise ValueError("coords_list and score_terms_list length mismatch")
        if base_scores is None:
            bases = [
                float(dict(terms).get("total_score", 0.0) or 0.0)
                for terms in score_terms_list
            ]
        else:
            if len(base_scores) != len(coords_list):
                raise ValueError("base_scores length mismatch")
            bases = [float(v) for v in base_scores]
        features = extract_pose_feature_vectors(
            r2_ctx,
            [np.asarray(c, dtype=np.float64) for c in coords_list],
            base_scores=bases,
            scorer=self,
        )
        return self.predict_from_feature_vectors(
            features,
            features,
            include_internal_components=include_internal_components,
        )


def _runtime_rotatable_bonds(r2_ctx: Any, *, override: int | None = None) -> int:
    if override is not None:
        return int(override)
    template = getattr(r2_ctx, "rdkit_template", None)
    if template is not None:
        try:
            from rdkit.Chem import rdMolDescriptors

            return int(rdMolDescriptors.CalcNumRotatableBonds(template))
        except Exception:
            pass
    # lightweight graph fallback: count non-ring heavy single bonds
    try:
        ligand = r2_ctx.ligand
        heavy = set(int(i) for i in r2_ctx.lig_heavy_indices)
        adj: dict[int, list[int]] = {i: [] for i in heavy}
        for bond in ligand.bonds:
            i, j = int(bond.atom_i), int(bond.atom_j)
            if i in heavy and j in heavy:
                adj[i].append(j)
                adj[j].append(i)
        # count bonds not in a cycle via simple edge removal bridge test
        edges = [(i, j) for i in sorted(heavy) for j in adj[i] if i < j]
        if not edges:
            return 0
        count = 0
        for a, b in edges:
            # BFS from a without edge (a,b)
            seen = {a}
            stack = [a]
            while stack:
                cur = stack.pop()
                if cur == b:
                    break
                for nb in adj[cur]:
                    if (cur == a and nb == b) or (cur == b and nb == a):
                        continue
                    if nb not in seen:
                        seen.add(nb)
                        stack.append(nb)
            if b not in seen:
                # also require both endpoints degree >1
                if len(adj[a]) > 1 and len(adj[b]) > 1:
                    count += 1
        return count
    except Exception:
        return 0


def extract_pose_feature_vectors(
    r2_ctx: Any,
    coords_list: Sequence[np.ndarray],
    *,
    base_scores: Sequence[float],
    rotatable_bonds: int | None = None,
    scorer: R4PoseVSRescorer | None = None,
) -> np.ndarray:
    """Extract R4 feature vectors for candidate poses of one complex."""
    from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
        build_pair_context,
        extract_pair_geometry,
    )

    if len(coords_list) != len(base_scores):
        raise ValueError("coords_list and base_scores length mismatch")
    if not coords_list:
        return np.zeros((0, N_FEATURES), dtype=np.float64)
    pctx = build_pair_context(r2_ctx)
    n_heavy = int(getattr(r2_ctx, "n_lig_heavy", 0))
    rotors = _runtime_rotatable_bonds(r2_ctx, override=rotatable_bonds)
    centers = scorer.pair_centers if scorer is not None else PAIR_CENTERS
    sigma = scorer.pair_sigma if scorer is not None else PAIR_SIGMA
    r_cutoff = scorer.pair_r_cutoff if scorer is not None else PAIR_R_CUTOFF
    geoms = []
    for coords in coords_list:
        geoms.append(
            extract_pair_geometry(r2_ctx, pctx, np.asarray(coords, dtype=np.float64))
        )
    # Baseline R3.5 delta feature (existing pure-NumPy R3.5 scalar model).
    from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
        load_rescorer_r3_model,
    )

    r35_model = load_rescorer_r3_model("r35")
    r35_deltas = (
        np.asarray(r35_model.predict_geometry(geoms), dtype=np.float64).reshape(-1)
        if r35_model is not None
        else np.zeros(len(geoms), dtype=np.float64)
    )
    rows = []
    for geom, base, r35_delta in zip(geoms, base_scores, r35_deltas.tolist()):
        rows.append(
            pair_feature_vector_from_arrays(
                geom["r"],
                geom["s"],
                geom["elec"],
                geom["dirs"],
                geom["lig_type"],
                geom["rec_type"],
                n_heavy=n_heavy,
                rotatable_bonds=rotors,
                anchor_base_score=float(base),
                baseline_r35_delta=float(r35_delta),
                r_centers=centers,
                sigma=sigma,
                r_cutoff=r_cutoff,
            )
        )
    return np.ascontiguousarray(np.stack(rows, axis=0), dtype=np.float64)


def load_r4_rescorer(path: str | Path | None = None) -> R4PoseVSRescorer:
    """Load the R4-PoseVS pure-NumPy rescorer from its JSON weights file."""
    return R4PoseVSRescorer.from_json(path)


__all__ = [
    "SCHEMA_ID",
    "VERSION",
    "CLAIM_FLAGS",
    "FEATURE_NAMES",
    "N_FEATURES",
    "DEFAULT_R4_MODEL_PATH",
    "R4PoseVSRescorer",
    "load_r4_rescorer",
    "pair_feature_vector_from_arrays",
    "extract_pose_feature_vectors",
]
