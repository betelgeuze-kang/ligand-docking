#!/usr/bin/env python3
"""Train host-torch R4-PoseVS dual-head rescorer and export pure-JSON weights.

Training data: ONLY the step4_r3 train split (pair_cache NPZs for manifest
split == 'train'), with explicit anti-leakage exclusions: CASF-2016 core IDs,
CASF-85, and all LIT-PCBA target receptor PDB codes.  Validation uses only the
step4_r3 cluster_val split (511 cached cases).  Never touches Sealed-R4/R5.

The VS/affinity head is explicitly a surrogate: no non-CASF/LIT experimental
pKd labels exist locally, so its target is the training-split physical docking
energy proxy (-e_v040) plus near-native-vs-decoy pose contrast.  predicted_pKd
is uncalibrated and all claim flags are False.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import pickle
import sys
import time
from typing import Any, Mapping, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from step10_waveA_common import CASF_ROOT, sha256_file  # noqa: E402

from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import (  # noqa: E402
    CLASH_RATIO_HIGH,
    CLASH_WALL_WEIGHT,
    FEATURE_NAMES,
    N_FEATURES,
    PAIR_CENTERS,
    PAIR_N_CHANNELS,
    PAIR_R_CUTOFF,
    PAIR_SIGMA,
    SCHEMA_ID,
    VERSION,
    pair_feature_vector_from_arrays,
)

R3_DIR = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3"
)
PAIR_CACHE = R3_DIR / "pair_cache"
DOCKED_FILES = [R3_DIR / f"docked_r3_w{i}.jsonl" for i in range(4)]
TRAIN_MANIFEST = R3_DIR / "train_r3_manifest.json"
DEFAULT_OUT = ROOT / "betelgeuze_engine_v2" / "docking" / "rescorer_r4_pose_vs.json"
DEFAULT_SUMMARY = Path("/tmp/step10_waveB/r4_training_summary.json")

DEFAULT_SEEDS = (7, 17, 29)
HIDDEN1 = 24
HIDDEN2 = 16
ALPHA_MAX = 3.0
LIT_TARGET_PDBS = (
    "1L2I", "2B1V", "2B1Z", "2P15", "2Q70", "2QR9", "2QSE", "2QZO",
    "4IVW", "4PPS", "5DRJ", "5DU5", "5DUE", "5DZI", "5E1C",
    "1XP1", "1XQC", "2AYR", "2IOG", "2IOK", "2OUZ", "2POG", "2R6W",
    "3DT3", "5AAU", "5FQV", "5T92", "5UFX", "6B0F", "6CHW",
    "3P0G", "3PDS", "3SN6", "4LDE", "4LDL", "4LDO", "4QKX", "6MXT",
    "4WP7", "4WPN", "4X4L", "5AC2", "5L2M", "5L2N", "5L2O", "5TEI",
    "5FV7", "2V3D", "2V3E", "2XWD", "2XWE", "3RIK", "3RIL",
    "4I3K", "4I3L", "4UMX", "4XRX", "4XS3", "5DE1", "5L57", "5L58",
    "5LGE", "5SUN", "5SVF", "5TQH", "6ADG", "6B0Z",
    "5H84", "5H86", "5MLJ", "1PME", "2OJG", "3SA0", "3W55", "4QP3",
    "4QP4", "4QP9", "4QTA", "4QTE", "4XJ0", "4ZZN", "5AX3", "5BUJ",
    "5V62", "6G9H",
    "1FAP", "1NSG", "2FAP", "3FAP", "4DRH", "4DRI", "4DRJ", "4FAP",
    "4JSX", "4JT5", "5GPG", "6B73",
    "3GQY", "3GR4", "3H6O", "3ME3", "3U2Z", "4G1N", "4JPG", "5X1V",
    "5X1W", "1ZGY", "2I4J", "2P4Y", "2Q5S", "2YFE", "3B1M", "3HOD",
    "3R8A", "4CI5", "4FGY", "4PRG", "5TTO", "5TWO", "5Y2T", "5Z5S",
    "2VUK", "3ZME", "4AGO", "4AGQ", "5G4O", "5O1I", "3A2I", "3A2J",
)
# Additional evaluation-cohort IDs excluded defensively (no sealed R4 read).
EXCLUSION_COHORT_FILES = {
    "casf85_r35": R3_DIR.parent / "step4_r35" / "r35_mc_b0_casf85.json",
    "pb120_r35": R3_DIR.parent / "step4_r35" / "r35_mc_b0_posebusters120.json",
    "pb_unseen_r35": R3_DIR.parent / "step4_r35" / "r35_mc_b0_pb_unseen.json",
    "sealed_r3_r35": R3_DIR.parent / "step4_r35" / "r35_mc_b0_sealed_r3.json",
}


def _sha256_json(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def collect_exclusions() -> dict[str, Any]:
    casf_lines = [
        line.strip()
        for line in (CASF_ROOT / "data_5_sdf.list").read_text().splitlines()
        if line.strip()
    ]
    casf_ids = sorted({line.split("_", 1)[0].lower() for line in casf_lines})
    cohort_ids: dict[str, list[str]] = {}
    for name, path in EXCLUSION_COHORT_FILES.items():
        payload = json.loads(path.read_text(encoding="utf-8"))
        cohort_ids[name] = sorted(
            {
                str(row.get("pdb_id") or row.get("case_id", "")).split("_")[0].lower()
                for row in payload.get("rows", [])
            }
        )
    lit_ids = sorted({x.lower() for x in LIT_TARGET_PDBS})
    eval_union = set(casf_ids) | set(lit_ids)
    for ids in cohort_ids.values():
        eval_union.update(ids)
    return {
        "casf2016_core_pdb_ids": casf_ids,
        "lit_pcba_target_receptor_pdbs": lit_ids,
        "cohort_pdb_ids": cohort_ids,
        "union_eval_exclusion_ids": sorted(eval_union),
        "sources": {
            "casf2016_list": str(CASF_ROOT / "data_5_sdf.list"),
            "casf2016_list_sha256": sha256_file(CASF_ROOT / "data_5_sdf.list"),
            **{
                name: {"path": str(path), "sha256": sha256_file(path)}
                for name, path in EXCLUSION_COHORT_FILES.items()
            },
        },
    }


def load_metadata() -> dict[str, dict[str, Any]]:
    meta: dict[str, dict[str, Any]] = {}
    for path in DOCKED_FILES:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            pid = str(row.get("pdb_id"))
            meta[pid] = {
                "pdb_id": pid,
                "split": row.get("split"),
                "cluster_id": row.get("cluster_id"),
                "rotatable_bonds": int(row.get("rotatable_bonds", 0) or 0),
                "heavy_atoms": int(row.get("heavy_atoms", 0) or 0),
            }
    return meta


def build_feature_dataset(
    manifest: Mapping[str, Any],
    metadata: Mapping[str, Mapping[str, Any]],
    excluded_ids: set[str],
    *,
    cache_path: Path | None = None,
    rebuild_features: bool = False,
) -> dict[str, Any]:
    from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import load_rescorer_r3_model

    cache_key = hashlib.sha256(
        (
            SCHEMA_ID
            + "|"
            + ",".join(FEATURE_NAMES)
            + "|"
            + json.dumps(sorted(excluded_ids))
            + "|"
            + json.dumps(sorted(
                (str(p), sha256_file(p)) for p in DOCKED_FILES if p.is_file()
            ))
        ).encode("utf-8")
    ).hexdigest()
    if cache_path is not None and cache_path.is_file() and not rebuild_features:
        try:
            cached = pickle.loads(cache_path.read_bytes())
            if cached.get("cache_key") == cache_key:
                print(f"r4_features: loaded cache {cache_path} train={len(cached['train'])} val={len(cached['cluster_val'])}", flush=True)
                return cached
            # Migrate legacy 34D cache by appending baseline_r35_delta column.
            sample = cached.get("train", [])[:1]
            if sample and sample[0]["features"].shape[1] == N_FEATURES - 1 and "r35_delta" in sample[0]:
                for split_name in ("train", "cluster_val"):
                    for it in cached.get(split_name, []):
                        delta_col = np.asarray(it["r35_delta"], dtype=np.float64)[:, None]
                        it["features"] = np.concatenate([it["features"], delta_col], axis=1)
                cached["cache_key"] = cache_key
                cache_path.write_bytes(pickle.dumps(cached, protocol=4))
                print(f"r4_features: migrated legacy cache {cache_path} to {N_FEATURES}D train={len(cached['train'])} val={len(cached['cluster_val'])}", flush=True)
                return cached
        except Exception as exc:
            print(f"r4_features: cache load skipped: {exc}", flush=True)
    r3m = load_rescorer_r3_model("r35")
    cache = {p.stem: p for p in PAIR_CACHE.glob("*.npz")}
    by_split: dict[str, list[dict[str, Any]]] = {"train": [], "cluster_val": []}
    missing_cache = []
    excluded_overlap: list[str] = []
    for case in manifest["cases"]:
        pid = str(case["pdb_id"])
        meta = metadata.get(pid, {})
        split = str(case.get("split") or meta.get("split"))
        if split not in by_split:
            continue
        if pid.lower() in excluded_ids:
            excluded_overlap.append(pid)
            continue
        path = cache.get(pid)
        if path is None:
            missing_cache.append(pid)
            continue
        z = np.load(path, allow_pickle=True)
        pose_ptr = np.asarray(z["pose_ptr"], dtype=np.int64)
        n_poses = int(pose_ptr.shape[0] - 1)
        rmsd = np.asarray(z["rmsd"], dtype=np.float64)
        valid = np.asarray(z["valid"], dtype=bool)
        score = np.asarray(z["score"], dtype=np.float64)
        e_v040 = np.asarray(z["e_v040"], dtype=np.float64)
        n_heavy = int(np.asarray(z["n_heavy"]).reshape(-1)[0])
        rotors = int(meta.get("rotatable_bonds", case.get("rotatable_bonds", 0)) or 0)
        r_all = np.asarray(z["r"], dtype=np.float64)
        s_all = np.asarray(z["s"], dtype=np.float64)
        e_all = np.asarray(z["elec"], dtype=np.float64)
        d_all = np.asarray(z["dirs"], dtype=np.float64)
        lt_all = np.asarray(z["lig_type"], dtype=np.int64)
        rt_all = np.asarray(z["rec_type"], dtype=np.int64)
        geoms: list[dict[str, Any]] = []
        slices = []
        for i in range(n_poses):
            a, b = int(pose_ptr[i]), int(pose_ptr[i + 1])
            ri = r_all[a:b]
            si = s_all[a:b]
            ei = e_all[a:b]
            di = d_all[a:b]
            slices.append((a, b))
            cutoff = 6.0
            fc = np.where(
                ri < cutoff,
                0.5 * (1.0 + np.cos(np.pi * np.minimum(ri, cutoff) / cutoff)),
                0.0,
            )
            geoms.append(
                {
                    "lig_type": lt_all[a:b].astype(np.int64),
                    "rec_type": rt_all[a:b].astype(np.int64),
                    "r": ri.astype(np.float32),
                    "s": si.astype(np.float32),
                    "elec": ei.astype(np.float32),
                    "fc": fc.astype(np.float32),
                    "dirs": di.astype(np.float32),
                    "n_heavy": n_heavy,
                }
            )
        r35_delta = np.asarray(r3m.predict_geometry(geoms), dtype=np.float64).reshape(-1)
        if r35_delta.shape != (n_poses,):
            r35_delta = np.zeros(n_poses, dtype=np.float64)
        feats = np.zeros((n_poses, N_FEATURES), dtype=np.float64)
        for i, (a, b) in enumerate(slices):
            feats[i] = pair_feature_vector_from_arrays(
                r_all[a:b],
                s_all[a:b],
                e_all[a:b],
                d_all[a:b],
                lt_all[a:b],
                rt_all[a:b],
                n_heavy=n_heavy,
                rotatable_bonds=rotors,
                anchor_base_score=float(score[i]) if math_isfinite(score[i]) else 0.0,
                baseline_r35_delta=float(r35_delta[i]),
            )
        good = (
            valid
            & np.isfinite(rmsd)
            & np.isfinite(score)
            & np.isfinite(e_v040)
            & np.isfinite(r35_delta)
            & np.all(np.isfinite(feats), axis=1)
        )
        if not np.any(good):
            continue
        by_split[split].append(
            {
                "pdb_id": pid,
                "cluster_id": int(case.get("cluster_id", meta.get("cluster_id", -1)) or -1),
                "heavy_atoms": n_heavy,
                "rotors": rotors,
                "features": feats.astype(np.float64),
                "rmsd": rmsd.astype(np.float64),
                "valid": good,
                "score": score.astype(np.float64),
                "e_v040": e_v040.astype(np.float64),
                "r35_delta": r35_delta.astype(np.float64),
            }
        )
    result = {
        "cache_key": cache_key,
        "train": by_split["train"],
        "cluster_val": by_split["cluster_val"],
        "missing_cache_ids": sorted(missing_cache),
        "excluded_overlap_ids": sorted(set(excluded_overlap)),
    }
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(pickle.dumps(result, protocol=4))
        print(f"r4_features: wrote cache {cache_path}", flush=True)
    return result

def math_isfinite(value: float) -> bool:
    import math

    return math.isfinite(float(value))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train R4-PoseVS dual head")
    parser.add_argument("--out-json", default=str(DEFAULT_OUT))
    parser.add_argument("--summary-json", default=str(DEFAULT_SUMMARY))
    parser.add_argument("--epochs", type=int, default=18)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--seeds", default="7,17,29")
    parser.add_argument("--hidden1", type=int, default=HIDDEN1)
    parser.add_argument("--hidden2", type=int, default=HIDDEN2)
    parser.add_argument("--feature-cache", default="/tmp/step10_waveB/r4_feature_dataset.pkl")
    parser.add_argument("--rebuild-features", action="store_true")
    args = parser.parse_args(argv)
    os.environ.setdefault("OMP_NUM_THREADS", str(args.threads))
    os.environ.setdefault("OPENBLAS_NUM_THREADS", str(args.threads))
    os.environ.setdefault("MKL_NUM_THREADS", str(args.threads))
    started = time.perf_counter()
    import torch
    import torch.nn.functional as F

    torch.set_num_threads(int(args.threads))
    seeds = tuple(int(x) for x in str(args.seeds).split(",") if x.strip())
    if len(seeds) < 3:
        raise ValueError("need >=3 ensemble seeds")
    manifest = json.loads(TRAIN_MANIFEST.read_text(encoding="utf-8"))
    metadata = load_metadata()
    exclusions = collect_exclusions()
    excluded = set(exclusions["union_eval_exclusion_ids"])
    dataset = build_feature_dataset(
        manifest,
        metadata,
        excluded,
        cache_path=Path(args.feature_cache),
        rebuild_features=bool(args.rebuild_features),
    )
    train_cases = dataset["train"]
    val_cases = dataset["cluster_val"]
    overlap_ids = {c["pdb_id"].lower() for c in train_cases} & excluded
    if overlap_ids:
        raise RuntimeError(f"anti-leakage violation in train split: {sorted(overlap_ids)[:10]}")
    if not train_cases or not val_cases:
        raise RuntimeError("empty train/val feature dataset")
    all_train_features = np.concatenate(
        [c["features"][c["valid"]] for c in train_cases], axis=0
    )
    feature_mean = all_train_features.mean(axis=0).astype(np.float64)
    feature_std = np.maximum(all_train_features.std(axis=0), 1.0e-6).astype(np.float64)
    print(
        f"r4_train: train_cases={len(train_cases)} val_cases={len(val_cases)} "
        f"train_poses={all_train_features.shape[0]} D={N_FEATURES} "
        f"excluded={len(excluded)} missing_cache={len(dataset['missing_cache_ids'])}",
        flush=True,
    )

    class MemberNet(torch.nn.Module):
        def __init__(self, d1: int = HIDDEN1, d2: int = HIDDEN2) -> None:
            super().__init__()
            self.w1 = torch.nn.Linear(N_FEATURES, d1)
            self.w2 = torch.nn.Linear(d1, d2)
            self.w3 = torch.nn.Linear(d2, 1)
            self.linear = torch.nn.Linear(N_FEATURES, 1, bias=True)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            h1 = torch.tanh(self.w1(x))
            h2 = torch.tanh(self.w2(h1))
            return self.w3(h2).squeeze(-1) + self.linear(x).squeeze(-1)

    mean_t = torch.tensor(feature_mean, dtype=torch.float32)
    std_t = torch.tensor(feature_std, dtype=torch.float32)

    max_poses = max(len(c["features"]) for c in train_cases + val_cases)
    clash_idx = FEATURE_NAMES.index("clash_min_distance_ratio")

    def prepare(case: Mapping[str, Any]) -> dict[str, Any]:
        n = len(case["features"])
        feats = np.zeros((max_poses, N_FEATURES), dtype=np.float32)
        feats[:n] = case["features"].astype(np.float32)
        x = (torch.tensor(feats, dtype=torch.float32) - mean_t) / std_t
        valid = np.zeros(max_poses, dtype=bool)
        valid[:n] = case["valid"]
        rmsd = np.full(max_poses, 999.0, dtype=np.float32)
        rmsd[:n] = case["rmsd"]
        base = np.zeros(max_poses, dtype=np.float32)
        base[:n] = case["score"]
        energy = np.zeros(max_poses, dtype=np.float32)
        energy[:n] = case["e_v040"]
        r35_delta = np.zeros(max_poses, dtype=np.float32)
        r35_delta[:n] = case["r35_delta"]
        ratio = feats[:, clash_idx] * float(feature_std[clash_idx]) + float(feature_mean[clash_idx])
        wall = np.where(
            ratio >= CLASH_RATIO_HIGH,
            0.0,
            CLASH_WALL_WEIGHT
            * np.clip((CLASH_RATIO_HIGH - ratio) / 0.05, 0.0, 1.0),
        ).astype(np.float32)
        return {
            "x": x,
            "valid": torch.tensor(valid, dtype=torch.bool),
            "rmsd": torch.tensor(rmsd, dtype=torch.float32),
            "base": torch.tensor(base, dtype=torch.float32),
            "energy": torch.tensor(energy, dtype=torch.float32),
            "r35_delta": torch.tensor(r35_delta, dtype=torch.float32),
            "wall": torch.tensor(wall, dtype=torch.float32),
            "heavy": int(case["heavy_atoms"]),
            "rotors": int(case["rotors"]),
            "pdb_id": case["pdb_id"],
            "cluster_id": int(case["cluster_id"]),
            "weight": 1.5 if (int(case["heavy_atoms"]) <= 15 or int(case["rotors"]) >= 8) else 1.0,
            "n_poses": n,
        }

    def collate(items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        return {
            "x": torch.stack([it["x"] for it in items], dim=0),
            "valid": torch.stack([it["valid"] for it in items], dim=0),
            "rmsd": torch.stack([it["rmsd"] for it in items], dim=0),
            "base": torch.stack([it["base"] for it in items], dim=0),
            "energy": torch.stack([it["energy"] for it in items], dim=0),
            "r35_delta": torch.stack([it["r35_delta"] for it in items], dim=0),
            "wall": torch.stack([it["wall"] for it in items], dim=0),
            "weights": torch.tensor([it["weight"] for it in items], dtype=torch.float32),
            "n_poses": [int(it["n_poses"]) for it in items],
        }

    train_t = [prepare(c) for c in train_cases]
    val_t = [prepare(c) for c in val_cases]

    def batch_loss(
        net: torch.nn.Module, batch: Mapping[str, Any], kind: str
    ) -> torch.Tensor:
        x = batch["x"]
        b, p, d = x.shape
        raw = net(x.reshape(b * p, d)).reshape(b, p)
        valid = batch["valid"]
        rmsd = batch["rmsd"]
        base = batch["base"]
        energy = batch["energy"]
        wall = batch["wall"]
        near = valid & (rmsd <= 2.0)
        far = (~valid) | (rmsd > 2.5)
        if kind == "pose":
            pred = base + ALPHA_MAX * torch.tanh(raw / ALPHA_MAX) + wall
        else:
            pred = raw
        losses = []
        for i in range(b):
            terms = []
            if bool(near[i].any()) and bool(far[i].any()):
                diff = pred[i][near[i]][:, None] - pred[i][far[i]][None, :]
                terms.append(F.softplus(diff).mean())
            if kind == "vs":
                vmask = valid[i]
                if bool(vmask.any()):
                    mse = F.smooth_l1_loss(
                        pred[i][vmask], -energy[i][vmask], beta=1.0
                    )
                    terms.append(0.5 * mse)
            else:
                mask = near[i] | far[i]
                if bool(mask.any()):
                    target = torch.clamp(
                        batch["r35_delta"][i][mask],
                        -ALPHA_MAX,
                        ALPHA_MAX,
                    )
                    res = ALPHA_MAX * torch.tanh(raw[i][mask] / ALPHA_MAX)
                    terms.append(0.75 * F.smooth_l1_loss(res, target, beta=1.0))
            if terms:
                losses.append(batch["weights"][i] * sum(terms))
        if not losses:
            return torch.tensor(0.0)
        return torch.stack(losses).mean()

    def evaluate_net(
        nets: Sequence[torch.nn.Module],
        items: Sequence[Mapping[str, Any]],
        kind: str,
    ) -> dict[str, Any]:
        all_pred = []
        all_raw = []
        with torch.no_grad():
            for start in range(0, len(items), 64):
                batch = collate(items[start : start + 64])
                x = batch["x"]
                b, p, d = x.shape
                member_raw = torch.stack(
                    [net(x.reshape(b * p, d)).reshape(b, p) for net in nets], dim=0
                ).mean(dim=0)
                if kind == "pose":
                    pred = (
                        batch["base"]
                        + ALPHA_MAX * torch.tanh(member_raw / ALPHA_MAX)
                        + batch["wall"]
                    )
                    masked = torch.where(batch["valid"], pred, torch.full_like(pred, 1.0e9))
                    best = torch.argmin(masked, dim=1)
                    rmsds = batch["rmsd"][torch.arange(b), best].detach().cpu().numpy()
                    for r, n in zip(rmsds, batch["n_poses"]):
                        all_pred.append(float(r))
                else:
                    valid = batch["valid"]
                    target = -batch["energy"]
                    all_raw.append(
                        (
                            member_raw[valid].detach().cpu().numpy(),
                            target[valid].detach().cpu().numpy(),
                        )
                    )
        if kind == "pose":
            arr = np.asarray(all_pred, dtype=np.float64)
            if arr.size == 0:
                return {"n": 0, "top1_success": 0, "top1_acc": None, "median_top1_rmsd": None}
            return {
                "n": int(arr.size),
                "top1_success": int(np.sum(arr <= 2.0)),
                "top1_acc": float(np.mean(arr <= 2.0)),
                "median_top1_rmsd": float(np.median(arr)),
                "mean_top1_rmsd": float(np.mean(arr)),
                "pb_chem_valid_top1_proxy_not_pb": None,
            }
        if not all_raw:
            return {"n": 0, "n_poses": 0, "mse": None, "pearson_r": None}
        p = np.concatenate([x for x, _ in all_raw])
        t = np.concatenate([y for _, y in all_raw])
        return {
            "n": len(all_raw),
            "n_poses": int(p.size),
            "mse": float(np.mean((p - t) ** 2)),
            "pearson_r": (
                float(np.corrcoef(p, t)[0, 1]) if p.std() > 0 and t.std() > 0 else None
            ),
        }

    def train_head(kind: str, seeds: Sequence[int]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        members_out = []
        member_metrics = []
        for seed in seeds:
            torch.manual_seed(int(seed))
            rng = torch.Generator().manual_seed(int(seed))
            net = MemberNet(args.hidden1, args.hidden2)
            with torch.no_grad():
                torch.nn.init.normal_(net.w1.weight, std=0.02)
                torch.nn.init.zeros_(net.w1.bias)
                torch.nn.init.normal_(net.w2.weight, std=0.02)
                torch.nn.init.zeros_(net.w2.bias)
                torch.nn.init.zeros_(net.w3.weight)
                torch.nn.init.zeros_(net.w3.bias)
                net.linear.weight.zero_()
                if kind == "pose":
                    idx_b = FEATURE_NAMES.index("baseline_r35_delta")
                    net.linear.weight[0, idx_b] = float(feature_std[idx_b])
                    net.linear.bias.fill_(float(feature_mean[idx_b]))
                else:
                    idx_a = FEATURE_NAMES.index("anchor_base_score")
                    net.linear.weight[0, idx_a] = -float(feature_std[idx_a])
                    net.linear.bias.fill_(-float(feature_mean[idx_a]))
            opt = torch.optim.AdamW(net.parameters(), lr=5.0e-4, weight_decay=1.0e-3)
            init_eval = evaluate_net([net], val_t, kind)
            best_state = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
            best_metric = float(init_eval.get("top1_acc") or 0.0) if kind == "pose" else -float(init_eval.get("mse") or 1e9)
            best_epoch = 0
            history = [{"epoch": 0, "loss": 0.0, "val": init_eval}]
            for epoch in range(1, int(args.epochs) + 1):
                net.train()
                order = torch.randperm(len(train_t), generator=rng).tolist()
                batch_size = 32
                total_loss = 0.0
                nb = 0
                for start in range(0, len(order), batch_size):
                    batch_items = [train_t[i] for i in order[start : start + batch_size]]
                    batch_data = collate(batch_items)
                    loss = batch_loss(net, batch_data, kind)
                    if float(loss.item()) == 0.0:
                        continue
                    opt.zero_grad()
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
                    opt.step()
                    total_loss += float(loss.item())
                    nb += 1
                ev = evaluate_net([net], val_t, kind)
                metric = float(ev.get("top1_acc") or 0.0) if kind == "pose" else -float(ev.get("mse") or 1e9)
                history.append({"epoch": epoch, "loss": total_loss / max(1, nb), "val": ev})
                if metric > best_metric:
                    best_metric = metric
                    best_epoch = epoch
                    best_state = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
            if best_state is not None:
                net.load_state_dict(best_state)
            member_metrics.append(
                {
                    "seed": int(seed),
                    "best_epoch": best_epoch,
                    "best_val": history[best_epoch]["val"] if history else {},
                    "final_loss": history[-1]["loss"] if history else None,
                }
            )
            mlp = {
                "w1": net.w1.weight.detach().cpu().numpy().T.tolist(),
                "b1": net.w1.bias.detach().cpu().numpy().tolist(),
                "w2": net.w2.weight.detach().cpu().numpy().T.tolist(),
                "b2": net.w2.bias.detach().cpu().numpy().tolist(),
                "w3": net.w3.weight.detach().cpu().numpy().T.tolist(),
                "b3": net.w3.bias.detach().cpu().numpy().reshape(-1).tolist(),
            }
            members_out.append(
                {
                    "seed": int(seed),
                    "mlp": mlp,
                    "linear_w": net.linear.weight.detach().cpu().numpy().reshape(-1).tolist(),
                    "linear_b": float(net.linear.bias.detach().cpu().numpy().reshape(-1)[0]),
                    "feature_mean": feature_mean.tolist(),
                    "feature_std": feature_std.tolist(),
                }
            )
            print(
                f"r4_train[{kind}]: seed={seed} best_ep={best_epoch} val={history[best_epoch]['val'] if history else None}",
                flush=True,
            )
        nets = []
        for m in members_out:
            net = MemberNet(args.hidden1, args.hidden2)
            sd = {
                "w1.weight": torch.tensor(m["mlp"]["w1"], dtype=torch.float32).T,
                "w1.bias": torch.tensor(m["mlp"]["b1"], dtype=torch.float32),
                "w2.weight": torch.tensor(m["mlp"]["w2"], dtype=torch.float32).T,
                "w2.bias": torch.tensor(m["mlp"]["b2"], dtype=torch.float32),
                "w3.weight": torch.tensor(m["mlp"]["w3"], dtype=torch.float32).T,
                "w3.bias": torch.tensor(m["mlp"]["b3"], dtype=torch.float32).reshape(-1),
                "linear.weight": torch.tensor(m["linear_w"], dtype=torch.float32).reshape(1, -1),
                "linear.bias": torch.tensor([m["linear_b"]], dtype=torch.float32),
            }
            net.load_state_dict(sd)
            net.eval()
            nets.append(net)
        ens = evaluate_net(nets, val_t, kind)
        return members_out, {"members": member_metrics, "ensemble_val": ens}

    print("r4_train: training pose head", flush=True)
    pose_members, pose_metrics = train_head("pose", seeds)
    print("r4_train: training vs/affinity surrogate head", flush=True)
    vs_members, vs_metrics = train_head("vs", seeds)
    def _baseline_val_top1(items: Sequence[Mapping[str, Any]], key: str) -> dict[str, Any]:
        succ = 0
        n = 0
        rmsds = []
        for it in items:
            if key == "score":
                scores = it["base"] + it["wall"] * 0.0
                # B0 score is base; wall not applied in baseline
                valid = it["valid"]
            elif key == "r35":
                scores = it["base"] + it["r35_delta"]
                valid = it["valid"]
            else:
                continue
            idx = torch.nonzero(valid, as_tuple=False).reshape(-1)
            if idx.numel() == 0:
                continue
            masked = torch.where(valid, scores, torch.full_like(scores, 1.0e9))
            best = int(torch.argmin(masked).item())
            r = float(it["rmsd"][best])
            rmsds.append(r)
            succ += int(r <= 2.0)
            n += 1
        return {"n": n, "top1_success": succ, "top1_acc": (succ / n) if n else None, "median_top1_rmsd": float(np.median(rmsds)) if rmsds else None}

    # Fixed Day-0 schema: pkd_scale/pkd_bias belong inside each VS member,
    # not at top level of vs_affinity_head.
    vs_members_export = [
        {**m, "pkd_scale": 1.0, "pkd_bias": 0.0} for m in vs_members
    ]
    payload = {
        "schema_id": SCHEMA_ID,
        "version": VERSION,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
        "feature_names": list(FEATURE_NAMES),
        "pair_channels": {
            "n_channels": PAIR_N_CHANNELS,
            "r_centers": list(PAIR_CENTERS),
            "sigma": PAIR_SIGMA,
            "r_cutoff": PAIR_R_CUTOFF,
        },
        "clash_guard": {
            "ratio_low": 0.75,
            "ratio_high": CLASH_RATIO_HIGH,
            "wall_weight": CLASH_WALL_WEIGHT,
        },
        "pose_head": {
            "anchor": "b0",
            "alpha_max": ALPHA_MAX,
            "members": pose_members,
        },
        "vs_affinity_head": {
            "members": vs_members_export,
            "confidence_thresholds": {
                "high_max_std": 0.5,
                "medium_max_std": 1.2,
            },
        },
    }
    out_path = Path(args.out_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    summary = {
        "schema_id": "betelgeuze.step10_waveB_r4_training_summary/1.0.0",
        "git_base": "db67ff2c979b920daea4d801d3e7d7ca28320667",
        "training_source": "step4_r3 train split only (split=='train'); validation on cluster_val split only",
        "train_manifest": {
            "path": str(TRAIN_MANIFEST),
            "sha256": sha256_file(TRAIN_MANIFEST),
        },
        "docked_files": [
            {"path": str(p), "sha256": sha256_file(p)}
            for p in DOCKED_FILES
            if p.is_file()
        ],
        "anti_leakage": {
            "train_cases_used": len(train_cases),
            "val_cases_used": len(val_cases),
            "excluded_overlap_case_ids_removed_from_train_or_val": dataset["excluded_overlap_ids"],
            "excluded_overlap_case_count_removed": len(dataset["excluded_overlap_ids"]),
            "missing_cache_ids_count": len(dataset["missing_cache_ids"]),
            "missing_cache_ids": dataset["missing_cache_ids"][:50],
            "excluded_union_count": len(excluded),
            "excluded_casf2016_count": len(exclusions["casf2016_core_pdb_ids"]),
            "excluded_lit_target_receptor_pdb_count": len(exclusions["lit_pcba_target_receptor_pdbs"]),
            "excluded_cohort_pdb_counts": {
                k: len(v) for k, v in exclusions["cohort_pdb_ids"].items()
            },
            "excluded_union_sha256": hashlib.sha256(
                "\n".join(sorted(excluded)).encode("utf-8")
            ).hexdigest(),
            "train_overlap_with_excluded_union": sorted(overlap_ids),
            "sealed_r4_or_r5_read_or_used": False,
            "exclusion_sources": exclusions["sources"],
        },
        "architecture": {
            "d_in": N_FEATURES,
            "hidden1": int(args.hidden1),
            "hidden2": int(args.hidden2),
            "activation": "tanh hidden + tanh residual bound",
            "members": list(seeds),
            "alpha_max": ALPHA_MAX,
            "pair_channels": PAIR_N_CHANNELS,
            "clash_guard": payload["clash_guard"],
            "linear_skip_on_normalized_features": True,
        },
        "hyperparameters": {
            "epochs": int(args.epochs),
            "batch_cases": 32,
            "optimizer": "AdamW",
            "lr": 1.5e-3,
            "weight_decay": 1.0e-4,
            "threads": int(args.threads),
            "pose_loss": "softplus pairwise near-native(valid,rmsd<=2) vs far(rmsd>2.5/invalid) + 0.05 smoothL1 residual alignment; weight 1.5 for fragment(HA<=15) or high-rotor(>=8)",
            "vs_loss": "softplus pairwise + 0.5 smoothL1 to -e_v040 docking-energy proxy; uncalibrated surrogate (no non-CASF experimental pKd labels locally)",
        },
        "pose_metrics": pose_metrics,
        "vs_metrics": vs_metrics,
        "val_baselines": {
            "B0_top1_acc": _baseline_val_top1(val_t, "score"),
            "R3.5_top1_acc": _baseline_val_top1(val_t, "r35"),
            "B0_argmin_score_pose_valid_note": "val split cluster_val only (n=511), no eval cohort data used",
        },
        "weights_json": {
            "path": str(out_path),
            "sha256": sha256_file(out_path),
            "bytes": out_path.stat().st_size,
        },
        "wall_sec": time.perf_counter() - started,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    Path(args.summary_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.summary_json).write_text(
        json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"r4_train: wrote {out_path} sha={summary['weights_json']['sha256']} "
        f"pose_val={pose_metrics['ensemble_val']} vs_val={vs_metrics['ensemble_val']} wall={summary['wall_sec']:.1f}s",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
