"""Step 9 Wave A Turn 2: CPU benchmark evidence + ADR-0002 contract checks."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "benchmarks/docking_search_v2/evidence/step9_waveA_cpu_kernel_speedup.json"
BENCH_SCRIPT = ROOT / "benchmarks/docking_search_v2/wave9_cpu_kernel_bench.py"
ADR = ROOT / "docs/adr/ADR-0002-gpu-resident-ils-rocm.md"


def test_evidence_separates_fast_screening_and_flagship_workloads():
    doc = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    assert doc["schema_id"] == "betelgeuze.step9_waveA_cpu_kernel_speedup/1.0.0"
    for key in ("claim_boundary", "host", "builds", "parity_f64", "f32_search_quality", "speed", "summary"):
        assert key in doc
    assert doc["claim_boundary"]["claim_safe"] is False
    assert doc["summary"].keys() >= {"fast_screening_mc30", "flagship_e16_p32"}
    fast = doc["summary"]["fast_screening_mc30"]
    flagship = doc["summary"]["flagship_e16_p32"]
    # Preserved old screening numbers remain attributed to fast_screening_mc30.
    preserved_10 = fast["single_10_case_preserved"]["speedup"]
    preserved_batch = fast["batch_50_preserved"]["speedup"]
    assert math.isclose(
        preserved_10["optimized_portable"]["speedup_baseline_ms_over_optimized_ms"],
        1.2972117,
        rel_tol=1e-5,
    )
    assert abs(preserved_batch["optimized_portable"]["speedup_baseline_ms_over_optimized_ms"] - 5.2069) < 0.01
    assert abs(preserved_batch["optimized_avx2"]["speedup_baseline_ms_over_optimized_ms"] - 5.6652) < 0.01
    phase_old = fast["single_10_case_preserved"]["phase_decomposition_preserved"]
    assert phase_old["baseline"]["wall_share_pct"]["grid_build"] > 65.0
    assert phase_old["phase_speedup"]["portable"]["ils"] < 1.1
    assert phase_old["phase_speedup"]["avx2"]["ils"] > 1.15
    # Flagship measured totals/phase shares/speedups are present and arithmetic-invariant.
    assert flagship["label"] == "flagship_e16_p32"
    assert flagship["settings"]["exhaustiveness"] == 16
    assert flagship["settings"]["mc_steps"] == 0
    assert flagship["settings"]["n_polish"] == 32
    assert flagship["settings"]["thread_count"] == 4
    for section in ("single_10_case", "batch"):
        for variant in ("portable", "avx2"):
            overall = flagship[section]["overall_speedup"][variant]
            assert math.isclose(
                overall["speedup_baseline_ms_over_optimized_ms"],
                overall["baseline_ms"] / overall["optimized_ms"],
                rel_tol=1e-12,
            )
            for phase in ("grid_build", "ils", "polish"):
                p = flagship[section]["phase_speedup"][variant][phase]
                assert math.isclose(
                    p["speedup_baseline_ms_over_optimized_ms"],
                    p["baseline_ms"] / p["optimized_ms"],
                    rel_tol=1e-12,
                )
    base_single = flagship["variants"]["baseline"]["single_10_case"]
    assert base_single["wall_share_pct"]["ils"] > 85.0
    assert base_single["wall_share_pct"]["grid_build"] < 10.0
    base_batch = flagship["variants"]["baseline"]["batch"]
    assert base_batch["n_ligands"] == 20
    assert base_batch["wall_share_pct"]["ils"] > 75.0
    assert flagship["top1_non_regression"]["portable_non_regression"] is True
    assert flagship["top1_non_regression"]["avx2_non_regression"] is True
    assert flagship["top1_non_regression"]["all_variants_deterministic_across_repeats"] is True
    assert flagship["top1_exact_polish_parity_at_f32_selected_poses"]["pass_le_1e_12"] is True
    assert BENCH_SCRIPT.is_file()
    for token in ("NativeReceptorGridCache", "flagship_e16_p32", "fast_screening_mc30", "merge_evidence"):
        assert token in BENCH_SCRIPT.read_text(encoding="utf-8")


def test_adr0002_batch_primary_abi_torsion_soa_and_rec_flag_consensus():
    text = ADR.read_text(encoding="utf-8")
    # Batch-primary ABI + occupancy math + constants.
    assert "bg_hip_ils_search_batch" in text
    assert "gridDim.x = num_ligands * exhaustiveness" in text
    assert "200" in text and "3,200" in text
    assert "20% CU" in text or "20% occupancy" in text
    assert "BG_HIP_ILS_MAX_WALKERS 256u" in text
    assert "BG_HIP_ILS_MAX_WALKERS_PER_LIGAND 256u" in text
    assert "BG_HIP_ILS_MAX_BATCH_WORKGROUPS 4096u" in text
    # Single-ligand wrapper is explicitly num_ligands=1 and documented 20% occupancy.
    assert re.search(r"single-ligand `bg_hip_ils_search`.*num_ligands=?1", text, re.IGNORECASE)
    # Required ligand SoA fields + flattened TorsionTree + CPU FastInternalTable + heterogeneous batch scheduling.
    for field in (
        "bg_hip_ils_ligand_soa_v1",
        "lig_heavy_vdw",
        "lig_type_of_heavy",
        "internal_pair_i",
        "internal_pair_j",
        "internal_pair_table_base",
        "internal_table_e",
        "internal_table_de_dr",
        "internal_table_n_bins",
        "internal_table_inv_dr",
        "internal_table_r_cut_sq",
        "pair_14_i",
        "pair_14_j",
        "pair_14_r_core",
        "total_workgroups",
        "per_ligand_exhaustiveness",
        "per_ligand_mc_steps",
        "walker_ligand_id",
        "walker_local_id",
        "node_parent",
        "node_axis_atom_a",
        "node_axis_atom_b",
        "node_atom_offsets",
        "node_atom_indices",
        "node_dfs_order",
        "heavy_coords_init",
        "atom_to_node",
        "num_rotatable_bonds",
        "ligand_offsets",
    ):
        assert field in text, field
    # #5A receptor flag bitmap consensus bits 0..4.
    assert "0x01" in text and "0x02" in text and "0x04" in text
    assert "0x08" in text and "BG_HIP_REC_FLAG_METAL" in text and "is_metal" in text
    assert "0x10" in text and "BG_HIP_REC_FLAG_BINDING_WATER" in text and "is_binding_water" in text
    assert "#5A" in text
    # No stale raw topology edge-list C ABI fields / stale incomplete internal pair fields / uniform-only exhaustiveness.
    assert re.search(r"const uint32_t\*\s+bonds\b", text) is None
    assert re.search(r"(^|[^_\w])rotatable_bonds\b", text, re.MULTILINE) is None
    assert "internal_pair_vdw_sum" not in text
    assert "pair_14_scale" not in text
    assert "uint32_t exhaustiveness;" not in text
    assert "gridDim.x = exhaustiveness" not in text
    assert "MAX_WALKERS 64u" not in text
    assert "TorsionTree::build" not in text
