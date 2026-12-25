"""Wave 10A W3: deterministic VS batch streamer checkpoint/resume/VRAM guard tests."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import hip_ils_provider as provider  # noqa: E402
from betelgeuze_engine_v2.docking import vs_batch_streamer as streamer  # noqa: E402


class _FakePrepared(list):
    pass


def _install_fake_provider(monkeypatch, *, workgroups_per_case=4):
    calls = []

    def fake_prepare(cases, **kwargs):
        calls.append(len(cases))
        return _FakePrepared(cases)

    def fake_execute(prepared, grid=None, use_grid_cache=False, polish=True):
        results = []
        for idx, case in enumerate(prepared):
            score = -1.0 - float(int(str(case["case_id"]).split("_")[-1]))
            coords = np.full((2, 3), score, dtype=np.float64)
            results.append(
                {
                    "poses": [
                        {
                            "total_score": score,
                            "grid_energy": 0.0,
                            "translation": [1.0, 2.0, 3.0],
                            "quaternion": [1.0, 0.0, 0.0, 0.0],
                            "torsions": [],
                            "coordinates": coords,
                            "score_terms": {"total_score": score, "gauss1": 0.5},
                        }
                    ]
                }
            )
        return {
            "results": results,
            "summary": {
                "total_mc_evals": len(prepared) * 7,
                "total_workgroups": len(prepared) * int(workgroups_per_case),
                "pack_factor": 1,
                "grid_build_ms": 0.1,
                "search_kernel_ms": 0.2,
                "total_cpu_polish_ms": 0.05,
                "grid_bytes": 1024,
            },
        }

    monkeypatch.setattr(provider, "prepare_hip_ils_batch", fake_prepare)
    monkeypatch.setattr(provider, "execute_prepared_hip_ils", fake_execute)
    return calls


def test_streamer_resume_hash_equivalence_and_partial_line_recovery(tmp_path, monkeypatch):
    _install_fake_provider(monkeypatch)
    cases = [{"case_id": f"lig_{i}"} for i in range(7)]
    common = dict(
        batch_size=2,
        exhaustiveness=4,
        mc_steps=0,
        n_polish=1,
        resume=True,
        vram_probe_hook=lambda: 1.0,
        thread_count=1,
    )
    full = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "full.jsonl",
        output_jsonl=tmp_path / "full_out.jsonl",
        **common,
    )
    assert full["completed"] is True and full["n_completed"] == 7
    assert full["effective_batch_size"] == 2
    assert full["total_batches"] == 4
    # Partial run with max_new_batches, then append a torn JSON line and resume.
    partial = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "resume.jsonl",
        output_jsonl=tmp_path / "resume_out.jsonl",
        max_new_batches=2,
        **common,
    )
    assert partial["completed"] is False and partial["n_completed"] == 4
    with (tmp_path / "resume.jsonl").open("a", encoding="utf-8") as handle:
        handle.write('{"type":"batch","batch_index":2,"case_ids":["torn"')
    resumed = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "resume.jsonl",
        output_jsonl=tmp_path / "resume_out.jsonl",
        **common,
    )
    assert resumed["completed"] is True
    assert resumed["results_sha256"] == full["results_sha256"]
    assert resumed["results"] == full["results"]
    assert (tmp_path / "resume_out.jsonl").read_bytes() == (tmp_path / "full_out.jsonl").read_bytes()
    # Second resume recomputes nothing and remains identical.
    again = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "resume.jsonl",
        output_jsonl=tmp_path / "resume_out.jsonl",
        **common,
    )
    assert again["results_sha256"] == full["results_sha256"]


def test_streamer_vram_guard_workgroup_cap_and_signature_mismatch(tmp_path, monkeypatch):
    _install_fake_provider(monkeypatch)
    cases = [{"case_id": f"lig_{i}"} for i in range(5)]
    with pytest.raises(streamer.VramCapExceeded):
        streamer.stream_vs_batch(
            cases, batch_size=2, exhaustiveness=4, n_polish=1,
            checkpoint_path=tmp_path / "vram.jsonl",
            vram_probe_hook=lambda: 13.5,
        )
    seq = iter([1.0, 13.5])
    with pytest.raises(streamer.VramCapExceeded):
        streamer.stream_vs_batch(
            cases[:2], batch_size=2, exhaustiveness=4, n_polish=1,
            checkpoint_path=tmp_path / "vram2.jsonl",
            vram_probe_hook=lambda: next(seq),
        )
    with pytest.raises(ValueError):
        streamer.stream_vs_batch(
            cases[:2], batch_size=2, exhaustiveness=4, n_polish=1,
            max_workgroups_per_wave=5000, checkpoint_path=tmp_path / "cap.jsonl",
            vram_probe_hook=lambda: 1.0,
        )
    # Signature mismatch refuses resume.
    ckpt = tmp_path / "sig.jsonl"
    streamer.stream_vs_batch(
        cases[:1], batch_size=1, exhaustiveness=4, n_polish=1,
        checkpoint_path=ckpt, resume=True, vram_probe_hook=lambda: 1.0,
    )
    with pytest.raises(ValueError):
        streamer.stream_vs_batch(
            cases[:1], batch_size=1, exhaustiveness=2, n_polish=1,
            checkpoint_path=ckpt, resume=True, vram_probe_hook=lambda: 1.0,
        )
    # Workgroup estimate keeps batch <=4096 WG/wave when batch_size larger than safe.
    calls = _install_fake_provider(monkeypatch, workgroups_per_case=18)
    res = streamer.stream_vs_batch(
        [{"case_id": f"wg_{i}"} for i in range(260)],
        batch_size=256, exhaustiveness=16, n_polish=1,
        checkpoint_path=tmp_path / "wg.jsonl", resume=True,
        vram_probe_hook=lambda: 1.0,
    )
    assert res["effective_batch_size"] <= 4096 // 18
    assert len(calls) == res["total_batches"]


def _fixture_cases(count=4):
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
        [str(atom.element) for atom in lig.atoms],
    )
    rec_p, lig_p, _ = dp.prepare_scoring_systems(rec, lig, pocket=pdef)
    topo = detect_nested_rotatable_bonds(lig_p)
    sess = ScorerV2Session(
        rec_p, lig_p, pdef["center"], pdef["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    ref = np.ascontiguousarray(lig_p.coordinates_np[0], dtype=np.float64)
    return [
        {
            "case_id": f"fx_{i}",
            "scorer_v2_session": sess,
            "ref_coords": ref.copy(),
            "heavy_mask": list(topo.heavy_mask),
            "bonds": list(topo.bonds),
            "rotatable_bonds": list(topo.rotatable_bonds),
        }
        for i in range(count)
    ]


@pytest.mark.skipif(
    not provider.is_available(),
    reason="HIP gfx1030 provider unavailable (fail-closed; no CPU fallback)",
)
def test_streamer_real_gpu_resume_hash_equivalence(tmp_path):
    cases = _fixture_cases(4)
    settings = dict(
        batch_size=2,
        exhaustiveness=1,
        mc_steps=1,
        n_polish=1,
        master_seed=7,
        thread_count=1,
        grid_spacing=0.6,
        grid_margin=2.0,
        grid_precision="f32",
        resume=True,
    )
    full = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "gpu_full.jsonl",
        output_jsonl=tmp_path / "gpu_full.jsonl.out",
        **settings,
    )
    assert full["completed"] is True and full["n_completed"] == 4
    assert full["results_sha256"]
    partial = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "gpu_resume.jsonl",
        output_jsonl=tmp_path / "gpu_resume.jsonl.out",
        max_new_batches=1,
        **settings,
    )
    assert partial["completed"] is False and partial["n_completed"] == 2
    resumed = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "gpu_resume.jsonl",
        output_jsonl=tmp_path / "gpu_resume.jsonl.out",
        **settings,
    )
    assert resumed["completed"] is True
    assert resumed["results_sha256"] == full["results_sha256"]
    assert (
        (tmp_path / "gpu_resume.jsonl.out").read_bytes()
        == (tmp_path / "gpu_full.jsonl.out").read_bytes()
    )
    summary = json.loads((tmp_path / "gpu_full.jsonl").read_text().splitlines()[0])
    assert summary["claim_safe"] is False
