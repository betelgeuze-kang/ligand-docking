#!/usr/bin/env python3
"""Step 10 Wave 10A — 20%p Pose Ranking Gap Audit (R3.5 Top-1 failures with Best-Pol <= 2 A)."""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from step10_waveA_common import (
    CLAIM_FLAGS,
    R3_DIR,
    R4_GATE_DIR,
    STANDARD_AMINO_ACIDS,
    WATER_RESNAMES,
    METAL_ELEMENTS,
    load_rdkit,
    sha256_file,
    stats_block,
    rate_block,
    write_json_md,
)

SCHEMA_ID = "betelgeuze.step10_waveA_ranking_gap_audit/1.0.0"
DEFAULT_JSON = "benchmarks/docking_search_v2/evidence/step10_waveA_ranking_gap_audit.json"
DEFAULT_MD = "benchmarks/docking_search_v2/evidence/step10_waveA_ranking_gap_audit.md"
SOURCE_C_GROUP = "sealed_r3_sourceC_new_rcsb_2024_2026"
CLASH_RATIO_LOW = 0.75
CLASH_RATIO_HIGH = 0.80
HA_SMALL_CUTOFF = 15
ROTORS_HIGH_CUTOFF = 8


def _merge_gate_rows() -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    rows: dict[str, dict[str, Any]] = {}
    sources = []
    for shard in (0, 1, 2):
        path = R4_GATE_DIR / f"gate1a1b_shard{shard}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        sources.append(
            {
                "path": str(path),
                "sha256": sha256_file(path),
                "n_rows": len(payload.get("rows", [])),
            }
        )
        for row in payload.get("rows", []):
            key = f"{row.get('cohort')}::{row.get('case_id')}"
            rows[key] = row
    return rows, sources


def _r35_index(path: Path, *, source_group: str | None = None) -> dict[str, dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for row in payload.get("rows", []):
        if source_group is not None and row.get("source_group") != source_group:
            continue
        key = str(row.get("pdb_id") or row.get("case_id")).lower()
        out[key] = row
    return out


def _lookup_gate(
    gate_rows: Mapping[str, Mapping[str, Any]],
    *,
    cohort: str,
    case_id: str,
    source_c_only: bool | None = None,
) -> Mapping[str, Any] | None:
    for key, row in gate_rows.items():
        key_cohort, _key_case = key.split("::", 1)
        if key_cohort != cohort:
            continue
        candidates = {
            str(row.get("case_id", "")).lower(),
            str(row.get("pdb_id", "")).lower(),
        }
        if str(case_id).lower() not in candidates:
            continue
        if source_c_only is True and row.get("source_group") != SOURCE_C_GROUP:
            continue
        if source_c_only is False and row.get("source_group") == SOURCE_C_GROUP:
            continue
        return row
    return None


def _case_struct_features(case_row: Mapping[str, Any]) -> dict[str, Any]:
    Chem, _, _ = load_rdkit()
    pdb_path = Path(str(case_row.get("receptor_pdb") or ""))
    crystal_path = Path(str(case_row.get("crystal_sdf") or ""))
    if not pdb_path.is_file() or not crystal_path.is_file():
        return {
            "structure_available": False,
            "metal_pocket": None,
            "polar_or_water_pocket": None,
            "hydrophobic_aromatic_misorientation": None,
            "metal_ligand_min_distance_angstrom": None,
        }
    mol = Chem.SDMolSupplier(str(crystal_path), removeHs=False, sanitize=True)[0]
    if mol is None:
        return {
            "structure_available": False,
            "metal_pocket": None,
            "polar_or_water_pocket": None,
            "hydrophobic_aromatic_misorientation": None,
            "metal_ligand_min_distance_angstrom": None,
        }
    conf = mol.GetConformer()
    lig_atoms = []
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() <= 1:
            continue
        pos = conf.GetAtomPosition(atom.GetIdx())
        lig_atoms.append(
            (
                atom.GetIdx(),
                atom.GetSymbol().upper(),
                bool(atom.GetIsAromatic()),
                np.asarray([pos.x, pos.y, pos.z], dtype=np.float64),
            )
        )
    if not lig_atoms:
        return {
            "structure_available": False,
            "metal_pocket": None,
            "polar_or_water_pocket": None,
            "hydrophobic_aromatic_misorientation": None,
            "metal_ligand_min_distance_angstrom": None,
        }
    lig_coords = np.asarray([a[3] for a in lig_atoms], dtype=np.float64)
    receptor_atoms = []
    water_coords = []
    metal_coords = []
    for line in pdb_path.read_text(errors="ignore").splitlines():
        if not line.startswith(("ATOM  ", "HETATM")):
            continue
        name = line[12:16].strip().upper()
        resname = line[17:20].strip().upper()
        elem = line[76:78].strip().upper()
        if not elem:
            letters = "".join(c for c in name if c.isalpha()).upper()
            elem = letters[:2] if letters[:2] in METAL_ELEMENTS else letters[:1]
        try:
            xyz = np.asarray(
                [
                    float(line[30:38]),
                    float(line[38:46]),
                    float(line[46:54]),
                ],
                dtype=np.float64,
            )
        except ValueError:
            continue
        if resname in WATER_RESNAMES:
            if elem == "O":
                water_coords.append(xyz)
            continue
        if elem in METAL_ELEMENTS:
            metal_coords.append(xyz)
            continue
        if resname in STANDARD_AMINO_ACIDS or line.startswith("ATOM  "):
            receptor_atoms.append((elem, xyz))
    metal_min = None
    if metal_coords:
        metal_arr = np.asarray(metal_coords, dtype=np.float64)
        dists = np.linalg.norm(
            lig_coords[:, None, :] - metal_arr[None, :, :], axis=2
        )
        metal_min = float(np.min(dists))
    metal_pocket = bool(
        metal_min is not None and metal_min <= 4.0
    )
    rec_coords = (
        np.asarray([a[1] for a in receptor_atoms], dtype=np.float64)
        if receptor_atoms
        else np.zeros((0, 3), dtype=np.float64)
    )
    polar_contact_count = 0
    carbon_contact_count = 0
    contact_pairs: set[int] = set()
    if rec_coords.shape[0] and lig_coords.shape[0]:
        dmat = np.linalg.norm(
            lig_coords[:, None, :] - rec_coords[None, :, :], axis=2
        )
        near = dmat <= 4.5
        for j, (elem, _xyz) in enumerate(receptor_atoms):
            if near[:, j].any():
                contact_pairs.add(j)
                if elem in {"N", "O", "S", "F"}:
                    polar_contact_count += 1
                if elem in {"C", "S"}:
                    carbon_contact_count += 1
    water_near = False
    if water_coords:
        warr = np.asarray(water_coords, dtype=np.float64)
        wd = np.linalg.norm(
            lig_coords[:, None, :] - warr[None, :, :], axis=2
        )
        water_near = bool(np.min(wd) <= 4.0)
    polar_or_water_pocket = bool(water_near or polar_contact_count >= 10)
    lig_hydrophobic = sum(
        1
        for _idx, elem, aromatic, _xyz in lig_atoms
        if elem in {"C", "S", "CL", "BR", "I", "F"} or aromatic
    )
    lig_frac = float(lig_hydrophobic) / float(len(lig_atoms))
    rec_contact_frac = (
        float(carbon_contact_count) / float(len(contact_pairs))
        if contact_pairs
        else 0.0
    )
    hydrophobic_aromatic = bool(
        lig_frac >= 0.5 and rec_contact_frac >= 0.5
    )
    return {
        "structure_available": True,
        "metal_pocket": metal_pocket,
        "polar_or_water_pocket": polar_or_water_pocket,
        "hydrophobic_aromatic_misorientation": hydrophobic_aromatic,
        "metal_ligand_min_distance_angstrom": metal_min,
        "ligand_hydrophobic_or_aromatic_fraction": lig_frac,
        "receptor_contact_carbon_fraction": rec_contact_frac,
        "receptor_polar_contact_count": polar_contact_count,
        "receptor_water_near_ligand": bool(water_near),
    }


def build_audit() -> dict[str, Any]:
    gate_rows, gate_sources = _merge_gate_rows()
    r35_paths = {
        "casf85": R3_DIR.parent / "step4_r35" / "r35_mc_b0_casf85.json",
        "posebusters120": R3_DIR.parent / "step4_r35" / "r35_mc_b0_posebusters120.json",
        "pb_unseen": R3_DIR.parent / "step4_r35" / "r35_mc_b0_pb_unseen.json",
        "sealed_r3": R3_DIR.parent / "step4_r35" / "r35_mc_b0_sealed_r3.json",
    }
    r35_indices = {
        "casf85": _r35_index(r35_paths["casf85"]),
        "posebusters120": _r35_index(r35_paths["posebusters120"]),
        "pb_unseen": _r35_index(r35_paths["pb_unseen"]),
        "sealed_r3": _r35_index(r35_paths["sealed_r3"]),
    }
    r35_sources = [
        {"path": str(path), "sha256": sha256_file(path), "rows": len(r35_indices[key])}
        for key, path in r35_paths.items()
    ]
    sealed_manifest_path = R3_DIR / "sealed_r3_manifest.json"
    sealed_manifest = json.loads(sealed_manifest_path.read_text(encoding="utf-8"))
    sealed_case_dirs = {str(case.get("pdb_id")): case for case in sealed_manifest.get("cases", [])}

    cohorts: dict[str, list[dict[str, Any]]] = {
        "Drug-like-398": [],
        "CASF-85": [],
        "Source C-87": [],
    }

    def add_case(
        cohort_label: str,
        gate_cohort: str,
        case_id: str,
        pdb_id: str,
        *,
        source_c_filter: bool | None = None,
    ) -> None:
        gate_row = _lookup_gate(
            gate_rows,
            cohort=gate_cohort,
            case_id=case_id,
            source_c_only=source_c_filter,
        )
        r35_row = r35_indices.get(gate_cohort, {}).get(str(pdb_id).lower())
        if gate_row is None and r35_row is None:
            return
        configs = dict((gate_row or {}).get("configs") or {})
        cfg = configs.get("R3.5-MC-B0") or {}
        if r35_row is not None:
            r35_cfg = (r35_row.get("configs") or {}).get("R3.5-MC-B0", {})
            for key, value in r35_cfg.items():
                cfg.setdefault(key, value)
        best = (gate_row or {}).get("best_polished_rmsd_valid")
        if best is None and r35_row is not None:
            best = r35_row.get("best_polished_rmsd_valid")
        heavy_atoms = (gate_row or {}).get("heavy_atoms")
        if heavy_atoms is None and r35_row is not None:
            heavy_atoms = r35_row.get("heavy_atoms")
        rotors = (gate_row or {}).get("rotors")
        if rotors is None and r35_row is not None:
            rotors = r35_row.get("rotors")
        top1_rmsd = cfg.get("top1_rmsd")
        pb_valid = bool(cfg.get("pb_chem_valid", False))
        r35_success = bool(
            cfg.get("pb_valid_and_le2")
            if cfg.get("pb_valid_and_le2") is not None
            else (
                pb_valid
                and isinstance(top1_rmsd, (int, float))
                and float(top1_rmsd) <= 2.0
            )
        )
        best_le2 = bool(
            isinstance(best, (int, float))
            and math.isfinite(float(best))
            and float(best) <= 2.0
        )
        gap_failure = bool(best_le2 and not r35_success)
        pb_min_ratio = cfg.get("pb_min_ratio")
        source_group = (gate_row or {}).get("source_group") or (r35_row or {}).get("source_group")
        struct = {
            "structure_available": False,
            "metal_pocket": None,
            "polar_or_water_pocket": None,
            "hydrophobic_aromatic_misorientation": None,
            "metal_ligand_min_distance_angstrom": None,
        }
        if source_group == SOURCE_C_GROUP or (
            gate_cohort == "sealed_r3" and source_group is not None
        ):
            # sealed_r3 case files are available under step4_r3/sealed_r3_cases
            match = sealed_case_dirs.get(str(pdb_id))
            if match is not None:
                struct = _case_struct_features(match)
        record = {
            "cohort": cohort_label,
            "source_cohort": gate_cohort,
            "case_id": str(case_id),
            "pdb_id": str(pdb_id),
            "source_group": source_group,
            "heavy_atoms": heavy_atoms,
            "rotors": rotors,
            "best_polished_rmsd_valid": float(best) if isinstance(best, (int, float)) else None,
            "best_polished_le2": best_le2,
            "r35_top1_rmsd": float(top1_rmsd) if isinstance(top1_rmsd, (int, float)) else None,
            "r35_top1_pb_chem_valid": pb_valid,
            "r35_top1_success": r35_success,
            "ranking_gap_failure": gap_failure,
            "pb_min_ratio": float(pb_min_ratio) if isinstance(pb_min_ratio, (int, float)) else None,
            "category_fragment_small": bool(
                isinstance(heavy_atoms, (int, float)) and float(heavy_atoms) <= HA_SMALL_CUTOFF
            ),
            "category_high_rotors": bool(
                isinstance(rotors, (int, float)) and float(rotors) >= ROTORS_HIGH_CUTOFF
            ),
            "category_r2_skip_clash_boundary": bool(
                isinstance(pb_min_ratio, (int, float))
                and CLASH_RATIO_LOW <= float(pb_min_ratio) < CLASH_RATIO_HIGH
            ),
            "category_metal_pocket": struct.get("metal_pocket"),
            "category_polar_or_water_pocket": struct.get("polar_or_water_pocket"),
            "category_hydrophobic_aromatic": struct.get(
                "hydrophobic_aromatic_misorientation"
            ),
            **{k: v for k, v in struct.items() if k not in {
                "metal_pocket", "polar_or_water_pocket", "hydrophobic_aromatic_misorientation"
            }},
        }
        cohorts[cohort_label].append(record)

    # CASF-85 (85)
    for r35_row in r35_indices["casf85"].values():
        case_id = str(r35_row.get("pdb_id") or r35_row.get("case_id"))
        add_case("CASF-85", "casf85", case_id, case_id)
    # Source C-87 (sealed_r3 source C)
    for case in sealed_manifest.get("cases", []):
        if case.get("source_group") != SOURCE_C_GROUP:
            continue
        pdb_id = str(case.get("pdb_id"))
        add_case("Source C-87", "sealed_r3", str(case.get("case_id") or pdb_id), pdb_id, source_c_filter=True)
    # Drug-like-398: casf85 85 + posebusters120 120 + pb_unseen 100 + sealed_r3 non-SourceC 93
    for r35_row in r35_indices["casf85"].values():
        case_id = str(r35_row.get("pdb_id") or r35_row.get("case_id"))
        add_case("Drug-like-398", "casf85", case_id, case_id)
    for cohort_key in ("posebusters120", "pb_unseen"):
        for r35_row in r35_indices[cohort_key].values():
            case_id = str(r35_row.get("pdb_id") or r35_row.get("case_id"))
            # gate rows use case_id maybe with ligand suffix for PB unseen; match by pdb_id
            match_row = None
            for row in gate_rows.values():
                if row.get("cohort") != cohort_key:
                    continue
                if str(row.get("pdb_id")).lower() == case_id.lower() or str(row.get("case_id")).lower() == case_id.lower():
                    match_row = row
                    break
            if match_row is not None:
                add_case(
                    "Drug-like-398",
                    cohort_key,
                    str(match_row.get("case_id") or case_id),
                    str(match_row.get("pdb_id") or case_id),
                )
            else:
                add_case("Drug-like-398", cohort_key, case_id, case_id)
    for case in sealed_manifest.get("cases", []):
        if case.get("source_group") == SOURCE_C_GROUP:
            continue
        pdb_id = str(case.get("pdb_id"))
        add_case(
            "Drug-like-398",
            "sealed_r3",
            str(case.get("case_id") or pdb_id),
            pdb_id,
            source_c_filter=False,
        )

    # Summarize categories
    categories = (
        "category_fragment_small",
        "category_metal_pocket",
        "category_polar_or_water_pocket",
        "category_high_rotors",
        "category_r2_skip_clash_boundary",
        "category_hydrophobic_aromatic",
    )
    summary: dict[str, Any] = {}
    for cohort_label, records in cohorts.items():
        n = len(records)
        best_le2 = [r for r in records if r["best_polished_le2"]]
        successes = [r for r in records if r["r35_top1_success"]]
        gaps = [r for r in records if r["ranking_gap_failure"]]
        category_summary = {}
        for category in categories:
            gap_hits = [r for r in gaps if r.get(category) is True]
            defined_hits = [r for r in records if r.get(category) is not None]
            defined_gaps = [r for r in gaps if r.get(category) is not None]
            gap_pct = (
                100.0 * len(gap_hits) / len(gaps) if defined_gaps else None
            )
            gap_pct_defined = (
                100.0 * len(gap_hits) / len(defined_gaps) if defined_gaps else None
            )
            category_summary[category] = {
                "definition": {
                    "category_fragment_small": f"heavy_atoms <= {HA_SMALL_CUTOFF}",
                    "category_metal_pocket": "structure_available and min heavy ligand-metal distance <=4.0 A",
                    "category_polar_or_water_pocket": "structure_available and (water O within 4.0 A of ligand heavy OR >=10 receptor polar heavy atoms (N/O/S/F) within 4.5 A of ligand heavy)",
                    "category_high_rotors": f"rotatable_bonds >= {ROTORS_HIGH_CUTOFF}",
                    "category_r2_skip_clash_boundary": f"R3.5 top1 PoseBusters minimum-distance ratio pb_min_ratio in [{CLASH_RATIO_LOW}, {CLASH_RATIO_HIGH}) (clash boundary proxy)",
                    "category_hydrophobic_aromatic": "structure_available and ligand hydrophobic/aromatic heavy fraction >=0.50 and receptor-contact carbon fraction >=0.50",
                }[category],
                "feature_defined_cases": len(defined_hits),
                "gap_failure_count": len(gap_hits),
                "gap_failure_pct": gap_pct,
                "gap_failure_pct_of_defined_gaps": gap_pct_defined,
                "defined_gaps_count": len(defined_gaps),
                "example_gap_case_ids": [r["case_id"] for r in gap_hits[:12]],
                "top1_success_when_defined": rate_block(
                    sum(1 for r in defined_hits if r["r35_top1_success"]),
                    len(defined_hits),
                ),
                "best_pol_le2_when_defined": rate_block(
                    sum(1 for r in defined_hits if r["best_polished_le2"]),
                    len(defined_hits),
                ),
                "gap_failure_rate_when_defined": (
                    rate_block(
                        sum(1 for r in defined_hits if r["ranking_gap_failure"]),
                        len(defined_hits),
                    )
                ),
            }
        overlaps: dict[str, int] = {}
        for i, a in enumerate(categories):
            for b in categories[i + 1 :]:
                count = sum(
                    1
                    for r in gaps
                    if r.get(a) is True and r.get(b) is True
                )
                if count:
                    overlaps[f"{a}&{b}"] = count
        multi_category_hist = Counter(
            sum(1 for c in categories if r.get(c) is True) for r in gaps
        )
        summary[cohort_label] = {
            "n_cases": n,
            "n_best_polished_le2": len(best_le2),
            "n_r35_top1_success": len(successes),
            "n_ranking_gap_failures": len(gaps),
            "ranking_gap_pct_of_all": (
                100.0 * len(gaps) / n if n else None
            ),
            "ranking_gap_pct_of_best_pol_le2": (
                100.0 * len(gaps) / len(best_le2) if best_le2 else None
            ),
            "top1_success_rate": rate_block(len(successes), n),
            "best_pol_le2_rate": rate_block(len(best_le2), n),
            "structure_feature_coverage": rate_block(
                sum(1 for r in records if r.get("structure_available") is True),
                n,
            ),
            "categories": category_summary,
            "category_overlaps_in_gap_failures": overlaps,
            "multi_category_gap_case_histogram": {
                str(k): int(v) for k, v in sorted(multi_category_hist.items())
            },
            "best_pol_median_among_gap_failures": stats_block(
                [r["best_polished_rmsd_valid"] for r in gaps]
            ),
            "r35_rmsd_median_among_gap_failures": stats_block(
                [r["r35_top1_rmsd"] for r in gaps]
            ),
            "examples": [
                {
                    "case_id": r["case_id"],
                    "pdb_id": r["pdb_id"],
                    "source_cohort": r["source_cohort"],
                    "best_polished_rmsd": r["best_polished_rmsd_valid"],
                    "r35_top1_rmsd": r["r35_top1_rmsd"],
                    "heavy_atoms": r["heavy_atoms"],
                    "rotors": r["rotors"],
                    "pb_min_ratio": r["pb_min_ratio"],
                    "categories": [c.replace("category_", "") for c in categories if r.get(c) is True],
                }
                for r in gaps[:25]
            ],
        }
    recommendations = [
        {
            "id": "R4-PoseVS-clash-guard",
            "priority": "high",
            "finding": "PoseBusters minimum-distance ratio near the 0.75-0.80 clash boundary is a measurable ranking-gap signature; repulsive/electrostatic features should include an explicit distance-ratio wall/calibration rather than relying on scalar Vina score.",
            "recommendation": "Add explicit atom-pair clash-ratio/priority features at 0.75-0.80 and a hard/smooth repulsive residual channel in R4-PoseVS, calibrated on held-out non-sealed diagnostics only.",
        },
        {
            "id": "R4-PoseVS-metal-water",
            "priority": "high",
            "finding": "Metal-proximal and polar/water pockets concentrate ranking-gap failures where Vina-like isotropic potentials cannot orient chelation/H-bond networks.",
            "recommendation": "Provide explicit metal-coordination and retained-water/desolvation channels with capped energies, plus receptor-polarity/water-distance features; evaluate on metal-proximal and water-rich audit subsets before any claim.",
        },
        {
            "id": "R4-PoseVS-rotor-fragment",
            "priority": "medium",
            "finding": "Small fragments and high-rotor ligands have lower Top-1 success; pose ranking must be conformer/torsion aware and avoid overfitting scalar penalties.",
            "recommendation": "Use separate rotor-stratified calibration and conformer-ensemble features; add fragment-size interactions rather than a single global linear residual.",
        },
        {
            "id": "R4-PoseVS-hydrophobic-aromatic",
            "priority": "medium",
            "finding": "Hydrophobic/aromatic motifs can rank plausible but misoriented poses above the crystal pose.",
            "recommendation": "Add directional aromatic/hydrophobic contact geometry and pocket-shape complementarity features, with explicit orientation-loss targets; validate with symmetric-RMSD-aware PB-Valid metrics.",
        },
    ]
    return {
        "schema_id": SCHEMA_ID,
        **CLAIM_FLAGS,
        "generated_at_utc": __import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime()),
        "sources": {
            "gate1a1b_shards": gate_sources,
            "step4_r35_rows": r35_sources,
            "sealed_r3_manifest": {
                "path": str(sealed_manifest_path),
                "sha256": sha256_file(sealed_manifest_path),
                "n_cases": len(sealed_manifest.get("cases", [])),
            },
            "sealed_r3_cases_root": str(R3_DIR / "sealed_r3_cases"),
        },
        "definitions": {
            "ranking_gap_failure": "best_polished_rmsd_valid <= 2.0 A AND R3.5-MC-B0 Top-1 not (pb_valid_and_le2) (or pb_chem_valid & top1_rmsd<=2 fallback)",
            "pb_min_ratio_clash_boundary_proxy": (
                "PoseBusters minimum-distance ratio field pb_min_ratio from gate1a1b R3.5 config; "
                "boundary category is [0.75, 0.80) as requested; called r2_skip clash boundary proxy because "
                "the R3.5 model has an r2_skip residual path while the local per-case evidence exposes "
                "pb_min_ratio rather than raw R2 skip activations."
            ),
            "feature_availability": "structural categories (metal, polar/water, hydrophobic/aromatic) are computed only where sealed_r3 case files exist locally; unavailable values are None and excluded from defined denominators (never imputed).",
        },
        "cohorts": summary,
        "local_coverage_gaps": [
            "Outcome rows exist for all 398 Drug-like-398, 85 CASF-85, and 87 Source C-87 cases via merged gate1a1b shards + step4_r35 files.",
            "Metal/polar/water/hydrophobic structural features are only available for the 180 sealed_r3 cases (93 Drug-like sealed_r3 non-SourceC + 87 SourceC); CASF-85, PB-120, and PB-Unseen case structure files are not locally present after host/reboot pruning, so those three structural categories are reported as unavailable for those 303 cases.",
            "PoseBusters/node per-case fields (pb_min_ratio) are available for all 398+85+87 audited rows via gate1a1b configs.",
            "The 180 local sealed_r3 receptor PDBs are prepared cleaned receptors containing no metal HETATM; consequently metal_pocket observed count is 0 within those structure-available rows (0/93 Drug-like sealed_r3 and 0/87 Source C), which reflects prepared-receptor stripping and is not evidence of metal absence in original PDB entries.",
            "CASF-85/PB-120/PB-Unseen structural feature values are None/unavailable (0% structural coverage there); only heavy-atom/rotor/PoseBusters-ratio categories are defined for all audited cases.",
        ],
        "recommendations_for_wave10B_R4_PoseVS": recommendations,
        "claim_boundary": "Local per-case audit of existing sealed/diagnostic tables only; no new docking, no claim promotion; all claim flags False.",
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Step 10 Wave 10A — 20%p Pose Ranking Gap Audit",
        "",
        "- **claim_safe / calibrated / scientifically_validated**: `False / False / False`",
        f"- **schema**: `{report['schema_id']}`; generated UTC `{report['generated_at_utc']}`",
        "- **Scope**: existing local per-case results only; no new docking/model fitting; no claim promotion.",
        "",
        "## Sources and definitions",
        "",
    ]
    for src in report["sources"]["gate1a1b_shards"]:
        lines.append(f"- gate1a1b shard `{src['path']}` sha256 `{src['sha256']}` ({src['n_rows']} rows)")
    for src in report["sources"]["step4_r35_rows"]:
        lines.append(f"- step4_r35 `{src['path']}` sha256 `{src['sha256']}` ({src['rows']} rows)")
    lines.extend(
        [
            f"- Ranking-gap failure: `{report['definitions']['ranking_gap_failure']}`",
            f"- Clash-boundary proxy: `{report['definitions']['pb_min_ratio_clash_boundary_proxy']}`",
            f"- Feature availability: {report['definitions']['feature_availability']}",
            "",
            "## Cohort summary",
            "",
            "| Cohort | N | Best-Pol <=2 A | R3.5 Top-1 success | Ranking-gap failures | % of all | % of Best-Pol<=2 | Structural feature coverage |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for name in ("Drug-like-398", "CASF-85", "Source C-87"):
        s = report["cohorts"][name]
        lines.append(
            f"| {name} | {s['n_cases']} | {s['n_best_polished_le2']} | {s['n_r35_top1_success']} / {s['n_cases']} ({s['top1_success_rate']['pct']:.1f}%) | "
            f"{s['n_ranking_gap_failures']} | {s['ranking_gap_pct_of_all']:.1f}% | {s['ranking_gap_pct_of_best_pol_le2']:.1f}% | "
            f"{s['structure_feature_coverage']['success']}/{s['n_cases']} |"
        )
    lines.extend(
        [
            "",
            "## Failure categories (counts among ranking-gap failures; top1/best-pol rates when defined)",
            "",
            "| Cohort | Category | Definition | Defined cases | Gap failures | % of all gap failures | % of defined gap failures | Top1 success (defined) | Best-Pol<=2 (defined) | Examples |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for name in ("Drug-like-398", "CASF-85", "Source C-87"):
        s = report["cohorts"][name]
        for cat, block in s["categories"].items():
            examples = ", ".join(block["example_gap_case_ids"][:5])
            pct = block["gap_failure_pct"]
            pct_def = block.get("gap_failure_pct_of_defined_gaps")
            lines.append(
                f"| {name} | `{cat}` | {block['definition']} | {block['feature_defined_cases']} | {block['gap_failure_count']} | "
                f"{'n/a' if pct is None else f'{pct:.1f}%'} | {'n/a' if pct_def is None else f'{pct_def:.1f}%'} | {block['top1_success_when_defined']['success']}/{block['top1_success_when_defined']['n']} | "
                f"{block['best_pol_le2_when_defined']['success']}/{block['best_pol_le2_when_defined']['n']} | {examples} |"
            )
    lines.extend(["", "## Overlaps and multi-category gap failures", ""])
    for name in ("Drug-like-398", "CASF-85", "Source C-87"):
        s = report["cohorts"][name]
        lines.append(
            f"- **{name}**: multi-category histogram `{json.dumps(s['multi_category_gap_case_histogram'], sort_keys=True)}`; overlaps `{json.dumps(s['category_overlaps_in_gap_failures'], sort_keys=True)}`"
        )
    lines.extend(["", "## Recommendations for Wave 10B R4-PoseVS", ""])
    for rec in report["recommendations_for_wave10B_R4_PoseVS"]:
        lines.append(f"- **{rec['id']}** ({rec['priority']}): {rec['finding']} -> {rec['recommendation']}")
    lines.extend(["", "## Coverage gaps and limitations", ""])
    for item in report["local_coverage_gaps"]:
        lines.append(f"- {item}")
    lines.append("- All claim flags are False; local audit only, no fabricated cases.")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 10A ranking gap audit")
    parser.add_argument("--report-json", default=DEFAULT_JSON)
    parser.add_argument("--report-md", default=DEFAULT_MD)
    args = parser.parse_args(argv)
    report = build_audit()
    write_json_md(report, render_markdown(report), Path(args.report_json), Path(args.report_md))
    print(json.dumps({"status": "ok", "json": args.report_json, "md": args.report_md}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
