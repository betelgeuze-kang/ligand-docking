"""Wave 10C Phase A: bounded real-GPU Checkpoint v2 + store_top_pose_coords test."""

from __future__ import annotations
from pathlib import Path
import sys
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from betelgeuze_engine_v2.docking import hip_ils_provider as provider  # noqa: E402
from betelgeuze_engine_v2.docking import vs_batch_streamer as st  # noqa: E402


def _cases(count=4):
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
    from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

    rec = dp._load_structure(
        ROOT / "tests/fixtures/step9_w2/1crn_protein.pdb", "receptor", backend="numpy"
    )
    lig = dp._load_structure(
        ROOT / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf",
        "ligand",
        backend="numpy",
    )
    pocket = {
        "center": [float(v) for v in np.mean(lig.coordinates_np[0], axis=0)],
        "size": [16.0, 16.0, 16.0],
    }
    pdef = dp._parse_pocket(
        pocket,
        np.asarray(lig.coordinates_np[0], dtype=np.float64),
        [str(a.element) for a in lig.atoms],
    )
    rec_p, lig_p, _ = dp.prepare_scoring_systems(rec, lig, pocket=pdef)
    topo = detect_nested_rotatable_bonds(lig_p)
    sess = ScorerV2Session(
        rec_p,
        lig_p,
        pdef["center"],
        pdef["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    ref = np.ascontiguousarray(lig_p.coordinates_np[0], dtype=np.float64)
    return [
        {
            "case_id": f"bounded_{i}",
            "scorer_v2_session": sess,
            "ref_coords": ref.copy(),
            "heavy_mask": list(topo.heavy_mask),
            "bonds": list(topo.bonds),
            "rotatable_bonds": list(topo.rotatable_bonds),
        }
        for i in range(count)
    ], pocket


@pytest.mark.skipif(
    not provider.is_available(), reason="HIP gfx1030 provider unavailable"
)
def test_checkpoint_v2_gpu_bounded_top_coords_resume(tmp_path):
    cases, pocket = _cases(4)
    kw = dict(
        batch_size=2,
        exhaustiveness=1,
        mc_steps=1,
        n_polish=1,
        master_seed=7,
        thread_count=1,
        grid_spacing=0.6,
        grid_margin=2.0,
        grid_precision="f32",
        resume=False,
        pocket=pocket,
        store_top_pose_coords=True,
        vram_probe_hook=lambda: 1.0,
    )
    full = st.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "full.jsonl",
        output_jsonl=tmp_path / "full.out",
        **kw,
    )
    assert (
        full["completed"] is True
        and full["n_completed"] == 4
        and full["total_batches"] == 2
    )
    assert full["header"]["store_top_pose_coords"] is True
    assert all(
        "coordinates" in r["top_k"][0]
        and np.isfinite(np.asarray(r["top_k"][0]["coordinates"])).all()
        for r in full["results"]
    )
    part = st.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "part.jsonl",
        output_jsonl=tmp_path / "part.out",
        max_new_batches=1,
        **kw,
    )
    assert part["completed"] is False and part["batches_executed_this_call"] == 1
    resumed = st.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "part.jsonl",
        output_jsonl=tmp_path / "part.out",
        **{**kw, "resume": True},
    )
    assert (
        resumed["completed"] is True
        and resumed["results_sha256"] == full["results_sha256"]
    )
    assert (tmp_path / "part.out").read_bytes() == (tmp_path / "full.out").read_bytes()
