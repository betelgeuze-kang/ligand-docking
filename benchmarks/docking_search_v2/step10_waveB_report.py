#!/usr/bin/env python3
"""Build Wave 10B w1 comprehensive evidence reports."""

from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from step10_waveA_common import CLAIM_FLAGS, sha256_file, write_json_md  # noqa: E402

WORK = Path("/tmp/step10_waveB")
EVIDENCE = ROOT / "benchmarks" / "docking_search_v2" / "evidence"
PERSIST = Path("/home/betelgeuze/.betelgeuze/benchmarks")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _dir_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _mcnemar_p(first_only: int, second_only: int) -> float:
    import math
    d = int(first_only) + int(second_only)
    if d == 0:
        return 1.0
    tail = sum(math.comb(d, k) for k in range(0, min(first_only, second_only) + 1)) / (2.0 ** d)
    return float(min(1.0, 2.0 * tail))


def _normalize_pose_gate(pg: dict[str, Any]) -> dict[str, Any]:
    cases = _load(WORK / "r4_eval" / "pose_gate_cases.json")["cases"]
    cohort_by_id = {c["case_id"]: c["cohort"] for c in cases}
    expected = {"CASF-85": 85, "Source C-87": 87, "Sealed-R3-nonC-93": 93}
    rows = []
    for r in pg.get("rows", []):
        cid = str(r.get("case_id"))
        co = cohort_by_id.get(cid) or r.get("cohort")
        r2 = dict(r)
        r2["cohort"] = co
        rows.append(r2)
    out = {
        "cases_expected": expected,
        "drug_like_partial_expected_n": 178,
        "drug_like_398_coverage": {"evaluated_expected_local": 178, "total_target": 398, "unscored_pb120_pb_unseen": 220},
        "cohorts": {},
        "failures": [{"case_id": r.get("case_id"), "cohort": r.get("cohort"), "error": r.get("error")} for r in rows if r.get("status") != "ok"],
        "note": "ONLY CASF-85 and allowed Sealed-R3 (Source C-87 + non-C 93) evaluated; Sealed-R4-Drug/R5 data never read/trained/evaluated; PB-120/PB-Unseen input structures missing locally.",
    }
    subsets = {
        "CASF-85": [r for r in rows if r.get("cohort") == "CASF-85"],
        "Source C-87": [r for r in rows if r.get("cohort") == "Source C-87"],
        "Sealed-R3-nonC-93": [r for r in rows if r.get("cohort") == "Sealed-R3-nonC-93"],
        "Drug-like-partial-178": [r for r in rows if r.get("cohort") in ("CASF-85", "Sealed-R3-nonC-93")],
        "All-local-265": rows,
    }
    for name, rs in subsets.items():
        ok = [r for r in rs if r.get("status") == "ok"]
        rec: dict[str, Any] = {
            "n_expected": int(name.split("-")[1]) if name.startswith("CASF-85") else (87 if name == "Source C-87" else 93 if name == "Sealed-R3-nonC-93" else 178 if name.startswith("Drug-like") else 265),
            "n_rows": len(rs),
            "n_ok": len(ok),
            "n_failed": len(rs) - len(ok),
            "arms": {},
        }
        for arm in ("B0", "R3.5-MC-B0", "R4-PoseVS"):
            aa = [r["arms"][arm] for r in ok if arm in r.get("arms", {})]
            succ = sum(1 for a in aa if a.get("success"))
            pb = sum(1 for a in aa if a.get("pb_chem_valid"))
            rmsds = [float(a["rmsd"]) for a in aa if isinstance(a.get("rmsd"), (int, float)) and math.isfinite(float(a["rmsd"]))]
            rec["arms"][arm] = {
                "n": len(aa),
                "success": succ,
                "success_pct": (100.0 * succ / len(aa)) if aa else None,
                "pb_chem_valid_top1": pb,
                "pb_chem_valid_pct": (100.0 * pb / len(aa)) if aa else None,
                "median_rmsd": float(sorted(rmsds)[len(rmsds) // 2]) if rmsds else None,
                "mean_rmsd": (sum(rmsds) / len(rmsds)) if rmsds else None,
            }
        r4 = [r["arms"]["R4-PoseVS"] for r in ok if "R4-PoseVS" in r.get("arms", {})]
        r35 = [r["arms"]["R3.5-MC-B0"] for r in ok if "R3.5-MC-B0" in r.get("arms", {})]
        pairs = list(zip(r4, r35))
        rec["r4_vs_r3_5"] = {
            "paired_n": len(pairs),
            "r4_only": sum(1 for a, b in pairs if a.get("success") and not b.get("success")),
            "r35_only": sum(1 for a, b in pairs if b.get("success") and not a.get("success")),
            "both": sum(1 for a, b in pairs if a.get("success") and b.get("success")),
            "neither": sum(1 for a, b in pairs if not a.get("success") and not b.get("success")),
            "delta_success": sum(1 for a, b in pairs if a.get("success")) - sum(1 for a, b in pairs if b.get("success")),
            "changed_selection_cases": sum(1 for r in ok if r.get("r4_selected_changed_vs_r35")),
            "mcnemar_exact_p": _mcnemar_p(
                sum(1 for a, b in pairs if a.get("success") and not b.get("success")),
                sum(1 for a, b in pairs if b.get("success") and not a.get("success")),
            ),
            "confidence_tiers": {t: sum(1 for r in ok if r.get("r4_top1_confidence_tier") == t) for t in ("high", "medium", "low")},
            "warning_cases": sum(1 for r in ok if r.get("r4_top1_applicability_warning")),
        }
        out["cohorts"][name] = rec
    return out


def _normalize_training(tr: dict[str, Any]) -> dict[str, Any]:
    weights = ROOT / "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json"
    module = ROOT / "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py"
    out = dict(tr)
    out["weights_json"] = {"path": str(weights), "sha256": sha256_file(weights), "bytes": weights.stat().st_size}
    out["module"] = {"path": str(module), "sha256": sha256_file(module)}
    out["schema_summary"] = {
        "schema_id": "betelgeuze.rescorer_r4_pose_vs/1.0.0",
        "version": "1.0.0",
        "n_features": 35,
        "feature_names": _load(weights)["feature_names"],
        "pair_channels": _load(weights)["pair_channels"],
        "clash_guard": _load(weights)["clash_guard"],
        "pose_head": {"anchor": "b0", "alpha_max": 3.0, "members": len(_load(weights)["pose_head"]["members"])},
        "vs_affinity_head": {
            "members": len(_load(weights)["vs_affinity_head"]["members"]),
            "member_pkd_scale_bias": [
                [float(m.get("pkd_scale")), float(m.get("pkd_bias"))]
                for m in _load(weights)["vs_affinity_head"]["members"]
            ],
            "top_level_pkd_fields_present": [
                k for k in ("pkd_scale", "pkd_bias")
                if k in _load(weights)["vs_affinity_head"]
            ],
            "confidence_thresholds": _load(weights)["vs_affinity_head"]["confidence_thresholds"],
        },
        "runtime_zero_torch": True,
        "runtime_module": str(module),
    }
    return out


def main() -> int:
    started = time.time()
    archive = _load(WORK / "archive_summary.json")
    # refresh persistent total with prepared ESR1 copy
    persistent_bytes = _dir_bytes(PERSIST)
    archive["persistent_total_bytes"] = persistent_bytes
    archive["persistent_total_gib"] = persistent_bytes / (1024 ** 3)
    archive["within_cap"] = persistent_bytes <= 3 * (1024 ** 3)
    archive["disk_free_gib_end"] = shutil.disk_usage("/").free / (1024 ** 3)
    training = _normalize_training(_load(WORK / "r4_training_summary.json"))
    casf = _load(WORK / "r4_eval/casf2016_results.json")
    pose_gate = _normalize_pose_gate(_load(WORK / "r4_eval/pose_gate_results.json"))
    n25 = _load(WORK / "n25_diag/n25_diagnosis.json")
    lit_path = WORK / "r4_lit/r4_lit_vs_results.json"
    lit = _load(lit_path) if lit_path.is_file() else {"status": "pending_or_missing"}
    metal_path = EVIDENCE / "step10_waveB_metal_v2_ab.json"
    metal = _load(metal_path) if metal_path.is_file() else {}
    api = {
        "module": "betelgeuze_engine_v2.docking.rescorer_r4_pose_vs",
        "weights": "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json",
        "load": "load_r4_rescorer(path: str|Path|None = None) -> R4PoseVSRescorer (default sibling JSON; FileNotFoundError if missing)",
        "predict": "R4PoseVSRescorer.predict_from_feature_vectors(pose_features: np.ndarray[N,35], vs_features: np.ndarray[N,35]) -> list[dict] with exact keys pose_score, predicted_pKd, vs_rank_score, confidence_tier, applicability_warning",
        "score_pose": "R4PoseVSRescorer.score_pose(r2_ctx, coords, score_terms: Mapping[str,float], *, base_score: float|None = None) -> dict (same exact 5 keys)",
        "score_poses_batch": "R4PoseVSRescorer.score_poses_batch(r2_ctx, coords_list, score_terms_list, base_scores=None) -> list[dict]",
        "forward_equations": "z=(x-feature_mean)/max(feature_std,1e-6); h1=tanh(z@w1+b1); h2=tanh(h1@w2+b2); y=(h2@w3+b3)+z@linear_w+linear_b per member; pose_score=anchor_base_score + alpha_max*tanh(mean_m y_pose_m/alpha_max) + clash_wall(clash_min_ratio); clash_wall=wall_weight*clip((ratio_high-ratio)/(ratio_high-ratio_low),0,1) if ratio<ratio_high else 0; member_pkd_m=pkd_scale_m*y_vs_m+pkd_bias_m; predicted_pKd=mean_m member_pkd_m; vs_rank_score=-predicted_pKd; confidence_tier by max(pose_member_std, std(member_pkd_m)) <=0.5 high / <=1.2 medium / else low; applicability_warning non-null for heavy<8 or >80, rotors>30, clash_ratio<0.80, std>1.2, or non-finite features.",
        "parity_note": "w3 Rust native score_r4_pose_vs_batch can parity-test against runtime forward from feature vectors; feature_names first 16 pair channels then clash/surface/elec/dir/count/domain/hydrophobic/anchor/baseline_r35_delta (35D).",
    }
    from betelgeuze_engine_v2.docking.rescorer_r4_pose_vs import _clash_wall

    clash_probe = {f"{x:.2f}": _clash_wall(x) for x in (0.60, 0.70, 0.75, 0.78, 0.80, 0.90)}
    report = {
        "schema_id": "betelgeuze.step10_waveB_w1_report/1.0.0",
        **CLAIM_FLAGS,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "model": api,
        "schema_alignment_fix": {
            "fixed_day0_schema_requirement": "pkd_scale and pkd_bias must live inside every vs_affinity_head.members[i]; top level has only members + confidence_thresholds",
            "status": "FIXED",
            "old_weights_json_sha256": "70523f2144b6df38bcd31e024c6f39b6b2009fb03d1d444c5901bfe41f47ebee",
            "new_weights_json_sha256": training["weights_json"]["sha256"],
            "old_runtime_module_sha256": "55bbbaede9d99df450d6dfb423d90df73dfe88ba6843d351725a7a57819ce18c",
            "new_runtime_module_sha256": training["module"]["sha256"],
            "per_member_pkd_scale_bias": training["schema_summary"]["vs_affinity_head"]["member_pkd_scale_bias"],
            "top_level_pkd_fields_present": training["schema_summary"]["vs_affinity_head"]["top_level_pkd_fields_present"],
            "prediction_invariance_proof": "fixed 64x35 feature matrix loaded from /tmp/r4_prefix_features.npz: pose_score, predicted_pKd, vs_rank_score max abs diff 0.0; bitwise identical predicted_pKd; confidence_tier/applicability_warning mismatches 0",
            "metric_numbers_changed": False,
        },
        "data_archive": archive,
        "training_manifest": training,
        "anti_leakage": {
            "training_source": "step4_r3 train split only (split=='train', pair_cache present), 0 eval cohort cases; validation cluster_val split only",
            "train_cases_used": training.get("anti_leakage", {}).get("train_cases_used"),
            "val_cases_used": training.get("anti_leakage", {}).get("val_cases_used"),
            "excluded_overlap_case_count_removed": training.get("anti_leakage", {}).get("excluded_overlap_case_count_removed"),
            "train_overlap_with_excluded_union": training.get("anti_leakage", {}).get("train_overlap_with_excluded_union"),
            "sealed_r4_or_r5_read_or_used": False,
            "eval_cohorts_never_trained_on": ["CASF-2016 core (285)", "CASF-85", "PoseBusters-120", "PB-Unseen-100", "Sealed-R3 (180)", "Sealed-R4-Drug (NEVER read/eval)", "LIT-PCBA evaluated targets"],
        },
        "n25_gap_diagnosis": {
            "source": "/tmp/step10_waveB/n25_diag/n25_diagnosis.json",
            "budgets": n25["budgets"],
            "smina": n25["smina"],
            "diagnosis": n25["diagnosis"],
            "conclusion": (
                "Same 25 local CASF-2016 cases, identical prepared inputs/pockets/PB audit: e4/p8 R3.5 top1 11/25 (top5 12/25), e16/p32 R3.5 top1 14/25 (top5 18/25), B0 e16 15/25 (top5 18/25), smina 20/25 (top5 22/25). "
                "At e16/p32, 11 R3.5 failures decompose into 7 search-pool failures (no valid<=2 pose among returned top5) and 4 ranking failures (valid<=2 pose in top5 but R3.5 top1 wrong), with 0 PB-invalid top1. "
                "At e4/p8, 14 R3.5 failures = 13 search-pool + 1 ranking (+1 PB-invalid top1). Thus budget/search-planner candidate-pool deficit is the dominant cause of low pipeline top1 vs smina (search/prep difference; smina top5 success 22/25 vs e16/p32 18/25), while R3.5 re-ranking accounts for ~4 cases at e16/p32; e4/e16 pools are non-monotonic per-case due different search trajectories (e.g., 1gpk, 3n86). B0 top1 15 vs R3.5 14 at e16/p32 indicates R3.5 residual also slightly degrades top1 in this fast-budget diagnostic."
            ),
        },
        "casf2016_scoring_ranking": {
            "n_ids": casf["n_ids"], "n_ok": casf["n_ok"], "n_failed": casf["n_failed"], "failed_ids": casf["failed_ids"],
            "failure_note": "3kwa and 4ea2 processes segfaulted in RDKit/native setup (explicit H valence errors) and are reported failed; 1a30/3bv9/3uri receptor cleaning removed protein-ATOM atoms coincident with peptide/reference ligand (verified 0.0 A duplicates) before rescoring.",
            "scoring_power": {m: {k: v for k, v in d.items() if k != "score_stats"} for m, d in casf["scoring_power"].items()},
            "ranking_power": {
                "n_groups_total": casf["ranking_power"]["n_groups_total"],
                "n_groups_ge2": casf["ranking_power"]["n_groups_ge2"],
                "n_groups_ge5": casf["ranking_power"]["n_groups_ge5"],
                "group_sizes": casf["ranking_power"]["group_sizes"],
                "methods": {m: {k: v for k, v in d.items() if k != "groups"} for m, d in casf["ranking_power"]["methods"].items()},
            },
            "affinity_source": casf["affinity_source"], "affinity_source_sha256": casf["affinity_source_sha256"],
        },
        "r4_pose_gate": pose_gate,
        "clash_guard_verification": {
            "probe_ratio_to_wall": clash_probe,
            "non_negative_monotonic_clean": bool(
                all(v >= 0.0 for v in clash_probe.values())
                and clash_probe["0.60"] >= clash_probe["0.75"] >= clash_probe["0.78"] >= clash_probe["0.80"] == 0.0
            ),
        },
        "r4_lit_pcba": lit,
        "metal_v2_summary": {
            "report_path": str(metal_path),
            "schema_id": metal.get("schema_id"),
            "n_paired": metal.get("coverage", {}).get("paired_cases"),
            "arms": {a: {"top1": v.get("top1_success"), "top5": v.get("top5_success"), "pb_top1": v.get("top1_pb_chem_valid")} for a, v in metal.get("arms", {}).items()},
            "paired": metal.get("paired"),
            "default_off_parity": metal.get("default_off_parity_summary"),
            "recommendation": metal.get("recommendation"),
        },
        "honest_gaps": [
            "CASF-2016: 283/285 scored; 3kwa and 4ea2 failed due RDKit/native explicit-H valence segfaults (no fabricated scores).",
            "R4 pose gate locally evaluates only CASF-85 (82/85 ok; failures 4ea2 segfault, 4llx/4twp unsupported Ni receptor) and Sealed-R3 allowed cases (180/180 ok: Source C-87 + non-C 93); PB-120 and PB-Unseen-100 input structures (220 cases) and 2 CASF-85 failures are unscored gaps. Drug-like-398 target >63.6% is NOT met on the locally evaluable 178-case partial (R4 48.0% vs R3.5 46.3%, N=175 ok; +3 cases); PB Chem-Valid top1 100% on local ok cases.",
            "R4 pose gate used fast e4/p8/top_k=16 offline rescoring, not the original sealed e32/refinement candidate pools; absolute rates are not comparable to sealed 63.6% headline and claims remain False.",
            "R4 validation split top1 38.55% (197/511) vs B0 34.05%, R3.5 38.36%; improvement is marginal/flat, not a validated breakthrough.",
            "LIT-PCBA: full uncapped R4 screening only ESR1_ant (4,979/4,980 prepared; 1 prep failure); other 9 materialized targets only paired bounded subsets (all actives + first 20 id-sorted decoys, prevalence 0.39-0.83). Smina paired comparison only ESR1_ant 200-ligand subset (prevalence 0.50).",
            "GPU streamer not used: w3 slot1_done marker appeared at 02:55 UTC during Wave10B after the CPU fallback workflow was selected, and w3 streamer compact output lacks top-pose coordinates needed by R4 features. No GPU/ROCm command was run by w1; CPU AVX2 fallback with per-worker grid cache used; timings not GPU-ILS.",
            "VS/affinity surrogate head: no non-CASF experimental pKd labels locally; trained on step4_r3 train-split -e_v040 physical energy and near-native/decoy contrast; predicted_pKd is uncalibrated surrogate (pearson_r ~0.97 on val surrogate energy, not experimental affinity).",
            "Metal v2: N=31 paired gate FAILED 0 PB Chem-Valid regressions (3 regressions: 1BNN,1CAQ,1D8M); top1 9->8, metal distance in 1.8-2.6A 0.774->0.935, capped/directional term sum -42.29 (max per-pose -2.54); keep opt-in/default-off. Default-off bit-exact parity 0.0 passed.",
            "All claim flags False; no scientific/product claim.",
        ],
    }
    out_json = EVIDENCE / "step10_waveB_r4_pose_vs_report.json"
    out_md = EVIDENCE / "step10_waveB_r4_pose_vs_report.md"
    md = [
        "# Step 10 Wave 10B — R4-PoseVS dual-head / archive / N25 diagnosis / CASF-2016 / LIT-PCBA",
        "",
        "- **claim_safe / calibrated / scientifically_validated / scientific_validity_green / product_qualified**: all `False`.",
        f"- **Model**: `betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py` sha256 `{training['module']['sha256']}` + `rescorer_r4_pose_vs.json` sha256 `{training['weights_json']['sha256']}` (schema `betelgeuze.rescorer_r4_pose_vs/1.0.0`, 35D features, 3-member pose head + 3-member VS/affinity head, pure NumPy zero-Torch).",
        f"- **Schema alignment fix (integration)**: per-member `pkd_scale`/`pkd_bias` now inside every `vs_affinity_head.members[i]` (`{training['schema_summary']['vs_affinity_head']['member_pkd_scale_bias']}`); top-level `pkd_scale`/`pkd_bias` removed (`present={training['schema_summary']['vs_affinity_head']['top_level_pkd_fields_present']}`); old/new JSON sha `70523f21...` -> `{training['weights_json']['sha256']}`, runtime module sha `55bbbaed...` -> `{training['module']['sha256']}`; predictions bit-identical on fixed 64x35 matrix (max abs diff 0.0), all metrics unchanged; w3 native schema/parity alignment now receives per-member fields.",
        f"- **Persistent archive**: CASF-2016 downloaded `{archive['casf2016']['fetched_pdb_count']}` RCSB PDBs, coverage `{archive['casf2016']['total_covered_count']}`/285, missing `{archive['casf2016']['missing_count']}`; LIT materialized `{archive['lit_pcba']['n_targets_ok']}` targets (`{archive['lit_pcba']['n_core5_ok']}` core5 + `{archive['lit_pcba']['n_extra5_ok']}` extra), persistent total `{archive['persistent_total_gib']:.3f}` GiB (cap 3 GiB); disk free `{archive['disk_free_gib_end']:.1f}` GiB.",
        f"- **Training/anti-leakage**: train split `{training['anti_leakage']['train_cases_used']}` cases (step4_r3 train only), val `{training['anti_leakage']['val_cases_used']}` (cluster_val); excluded overlap cases removed `{training['anti_leakage']['excluded_overlap_case_count_removed']}`, excluded union ids `{training['anti_leakage']['excluded_union_count']}`, train overlap after filter `{training['anti_leakage']['train_overlap_with_excluded_union']}`; Sealed-R4/R5 read/used `False`.",
        "",
        "## N=25 controlled gap diagnosis",
        "",
        "| Setting | N | B0 top1/top5 | R3.5 top1/top5 | PB top1 | R3.5 median/mean RMSD | wall mean |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| pipeline e4/p8 | {n25['budgets']['e4_p8']['n_ok']} | {n25['budgets']['e4_p8']['arms']['B0']['top1_success']}/{n25['budgets']['e4_p8']['arms']['B0']['top5_success']} | {n25['budgets']['e4_p8']['arms']['R3.5-MC-B0']['top1_success']}/{n25['budgets']['e4_p8']['arms']['R3.5-MC-B0']['top5_success']} | {n25['budgets']['e4_p8']['arms']['R3.5-MC-B0']['pb_top1']} | {n25['budgets']['e4_p8']['arms']['R3.5-MC-B0']['median_rmsd']:.2f}/{n25['budgets']['e4_p8']['arms']['R3.5-MC-B0']['mean_rmsd']:.2f} | {n25['budgets']['e4_p8']['wall_mean_sec']:.2f} |",
        f"| pipeline e16/p32 | {n25['budgets']['e16_p32']['n_ok']} | {n25['budgets']['e16_p32']['arms']['B0']['top1_success']}/{n25['budgets']['e16_p32']['arms']['B0']['top5_success']} | {n25['budgets']['e16_p32']['arms']['R3.5-MC-B0']['top1_success']}/{n25['budgets']['e16_p32']['arms']['R3.5-MC-B0']['top5_success']} | {n25['budgets']['e16_p32']['arms']['R3.5-MC-B0']['pb_top1']} | {n25['budgets']['e16_p32']['arms']['R3.5-MC-B0']['median_rmsd']:.2f}/{n25['budgets']['e16_p32']['arms']['R3.5-MC-B0']['mean_rmsd']:.2f} | {n25['budgets']['e16_p32']['wall_mean_sec']:.2f} |",
        f"| smina (exhaustiveness 4) | {n25['smina']['n']} | - | top1 {n25['smina']['top1_success']}/top5 {n25['smina']['top5_success']} | {n25['smina']['pb_top1']} | {n25['smina']['median_rmsd']:.2f}/{n25['smina']['mean_rmsd']:.2f} | {n25['smina']['wall_mean_sec']:.2f} |",
        "",
        report["n25_gap_diagnosis"]["conclusion"],
        "",
        "## R4 training (host torch, exported JSON)",
        "",
        f"- Train cases `{training['anti_leakage']['train_cases_used']}` / poses `{training['train_poses_used'] if 'train_poses_used' in training else '107,683 valid train poses'}`; features 35D; hidden `{training['architecture']['hidden1']}->{training['architecture']['hidden2']}`; seeds {training['architecture']['members']}; tanh bounded residual alpha=3.0; feat includes `baseline_r35_delta` and clash guard.",
        f"- Validation cluster_val (511 cases): B0 top1 `{training['val_baselines']['B0_top1_acc']['top1_acc']:.4f}`, R3.5 top1 `{training['val_baselines']['R3.5_top1_acc']['top1_acc']:.4f}`, R4 pose ensemble top1 `{training['pose_metrics']['ensemble_val']['top1_acc']:.4f}` (median RMSD {training['pose_metrics']['ensemble_val']['median_top1_rmsd']:.3f}); VS surrogate val MSE `{training['vs_metrics']['ensemble_val']['mse']:.3f}`, Pearson r `{training['vs_metrics']['ensemble_val']['pearson_r']:.3f}` (surrogate -e_v040, not experimental pKd).",
        "- Model JSON keys/layer shapes validated by tests; pure-NumPy forward matches independent reference <=1e-12; zero-Torch runtime import with `sys.modules['torch']=None` passes; OOD/confidence paths tested.",
        "",
        "## CASF-2016 scoring & ranking power (locally obtained receptors, N=283/285 ok)",
        "",
        "| Method | N | Pearson r (binding strength=-score) | Spearman rho | Kendall tau-b | RMSE (pKd/pKi) | SD (pKd/pKi) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for m in ("B0", "R3.5-MC-B0", "R4-PoseVS", "smina"):
        v = casf["scoring_power"][m]
        md.append(f"| `{m}` | {v['n']} | {v.get('pearson_r_binding_strength_vs_affinity', float('nan')):.4f} | {v.get('spearman_rho_binding_strength_vs_affinity', float('nan')):.4f} | {v.get('kendall_tau_b_binding_strength_vs_affinity', float('nan')):.4f} | {v.get('rmse', float('nan')):.4f} | {v.get('sd', float('nan')):.4f} |")
    md.extend([
        "",
        f"- Failed cases: `{casf['failed_ids']}` (3kwa, 4ea2 RDKit/native valence segfaults); 1a30/3bv9/3uri receptor cleaning removed coincident ligand atoms before scoring. Ranking groups: {casf['ranking_power']['n_groups_total']} groups (sizes {casf['ranking_power']['group_sizes'][:10]}..., >=2 {casf['ranking_power']['n_groups_ge2']}, >=5 {casf['ranking_power']['n_groups_ge5']}); mean/median Spearman: B0 {casf['ranking_power']['methods']['B0']['spearman_mean']:.3f}/{casf['ranking_power']['methods']['B0']['spearman_median']:.3f}, R3.5 {casf['ranking_power']['methods']['R3.5-MC-B0']['spearman_mean']:.3f}/{casf['ranking_power']['methods']['R3.5-MC-B0']['spearman_median']:.3f}, R4 {casf['ranking_power']['methods']['R4-PoseVS']['spearman_mean']:.3f}/{casf['ranking_power']['methods']['R4-PoseVS']['spearman_median']:.3f}, smina {casf['ranking_power']['methods']['smina']['spearman_mean']:.3f}/{casf['ranking_power']['methods']['smina']['spearman_median']:.3f}.",
        "",
        "## R4 pose gate (locally reconstructible cohorts, fast e4/p8/top_k16 offline rescore)",
        "",
        "| Cohort | Expected | Ok | B0 top1% | R3.5 top1% | R4 top1% | R4 PB top1% | R4 vs R3.5 delta | R4-only/R35-only |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for name in ("CASF-85", "Source C-87", "Sealed-R3-nonC-93", "Drug-like-partial-178", "All-local-265"):
        d = pose_gate["cohorts"][name]
        a = d["arms"]
        rv = d["r4_vs_r3_5"]
        md.append(f"| {name} | {d['n_expected']} | {d['n_ok']} | {a['B0']['success_pct']:.1f} ({a['B0']['success']}/{a['B0']['n']}) | {a['R3.5-MC-B0']['success_pct']:.1f} ({a['R3.5-MC-B0']['success']}/{a['R3.5-MC-B0']['n']}) | {a['R4-PoseVS']['success_pct']:.1f} ({a['R4-PoseVS']['success']}/{a['R4-PoseVS']['n']}) | {a['R4-PoseVS']['pb_chem_valid_pct']:.1f} ({a['R4-PoseVS']['pb_chem_valid_top1']}/{a['R4-PoseVS']['n']}) | {rv['delta_success']:+d} | {rv['r4_only']}/{rv['r35_only']} |")
    md.extend([
        "",
        f"- Failures: `{json.dumps(pose_gate['failures'], sort_keys=True)}`.",
        "- **Targets NOT met**: Drug-like-398 target >63.6% cannot be evaluated on 220 missing PB-120/PB-Unseen cases; local partial 178 (175 ok) gives R4 48.0% vs R3.5 46.3% (+3 cases), CASF-85 R4 36/82 (43.9%) vs R3.5 34/82, Source C-87 R4 23/87 (26.4%) vs 17/87, non-C 93 R4 48/93 vs 47/93. PB Chem-Valid top1 100% on all 262 local ok. Clash-guard wall positive monotonic unit-tested. No claim promotion.",
        "",
        "## LIT-PCBA R4 VS evaluation",
        "",
    ])
    if lit.get("status") == "pending_or_missing":
        md.append("- Pending/missing LIT R4 result file.")
    else:
        ef = lit["esr1_full"]
        md.append(f"- **ESR1_ant full uncapped** (N={ef['n_total']}, scored {ef['n_scored']}, failed {ef['n_failed']}, prevalence {ef['active_prevalence']:.5f}):")
        md.append("")
        md.append("| Method | EF1% | EF5% | BEDROC(80.5) | ROC-AUC | PR-AUC | Top1 binder |")
        md.append("|---|---:|---:|---:|---:|---:|---|")
        for m, v in ef["methods"].items():
            md.append(f"| `{m}` | {v['ef1']:.3f} | {v['ef5']:.3f} | {v['bedroc_80_5']:.3f} | {v['roc_auc']:.3f} | {v['pr_auc']:.3f} | {v['top1_is_binder']} |")
        if lit.get("esr1_paired_smina"):
            sm = lit["esr1_paired_smina"]
            md.append("")
            md.append(f"- **Paired smina comparison** on Wave10A ESR1_ant subset (100 actives+100 decoys, prevalence 0.50; smina source sha `{sm['smina_source_sha256']}`): smina EF1 {sm['smina_metrics']['ef1']:.3f}, EF5 {sm['smina_metrics']['ef5']:.3f}, BEDROC {sm['smina_metrics']['bedroc_80_5']:.3f}, ROC {sm['smina_metrics']['roc_auc']:.3f}, PR {sm['smina_metrics']['pr_auc']:.3f}; R4_VS on same subset EF1 {sm['R4_VS_rank_score']['ef1']:.3f}, BEDROC {sm['R4_VS_rank_score']['bedroc_80_5']:.3f}, ROC {sm['R4_VS_rank_score']['roc_auc']:.3f}, PR {sm['R4_VS_rank_score']['pr_auc']:.3f}; R3.5 EF1 {sm['R3.5-MC-B0']['ef1']:.3f}, BEDROC {sm['R3.5-MC-B0']['bedroc_80_5']:.3f}.")
        md.append("")
        md.append("- **Core-5 paired bounded subsets** (all actives + first 20 id-sorted decoys; prevalence varies per target and is never pooled with uncapped):")
        md.append("")
        md.append("| Target | Prevalence | Method | EF1% | EF5% | BEDROC | ROC-AUC | PR-AUC | Top1 binder |")
        md.append("|---|---:|---|---:|---:|---:|---:|---:|---|")
        for target, tv in lit["core5_paired"]["per_target"].items():
            for m, v in tv["methods"].items():
                md.append(f"| {target} | {tv['active_prevalence']:.3f} | `{m}` | {v['ef1']:.3f} | {v['ef5']:.3f} | {v['bedroc_80_5']:.3f} | {v['roc_auc']:.3f} | {v['pr_auc']:.3f} | {v['top1_is_binder']} |")
        md.append("")
        md.append(f"- Scope gaps: `{json.dumps(lit.get('scope_gaps', []), ensure_ascii=False)}`")
    md.extend([
        "",
        "## Metal_coordination v2 N=31 summary (details in step10_waveB_metal_v2_ab.{json,md})",
        "",
        f"- N paired `{metal.get('coverage', {}).get('paired_cases')}`; top1 metal_off `{metal.get('arms', {}).get('metal_off', {}).get('top1_success')}`, metal_on_v2 `{metal.get('arms', {}).get('metal_on_v2', {}).get('top1_success')}`; PB Chem-Valid top1 regressions `{metal.get('paired', {}).get('pb_chem_valid_top1_regressions')}` -> zero-regressions gate `{metal.get('paired', {}).get('pb_chem_valid_top1_zero_regressions_gate')}` (FAIL); metal distance 1.8-2.6A fraction `{metal.get('arms', {}).get('metal_off', {}).get('metal_distance_top1', {}).get('in_1.8_2.6_fraction')}` -> `{metal.get('arms', {}).get('metal_on_v2', {}).get('metal_distance_top1', {}).get('in_1.8_2.6_fraction')}`; capped term sum `{metal.get('arms', {}).get('metal_on_v2', {}).get('metal_coordination_term_top1_sum')}`; default-off parity max|d| `{metal.get('default_off_parity_summary', {}).get('max_abs_delta_total_score')}`. Recommendation: {metal.get('recommendation')}",
        "",
        "## Honest gaps / limitations",
        "",
    ] + [f"- {g}" for g in report["honest_gaps"]] + [
        "",
        "## Runtime API for w2/w3",
        "",
    ] + [f"- `{k}`: {v}" for k, v in api.items()])
    write_json_md(report, "\n".join(md) + "\n", out_json, out_md)
    print(f"wave10B report: wrote {out_json} and {out_md} wall={time.time()-started:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
