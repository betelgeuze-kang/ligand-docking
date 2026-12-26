"""Wave 10B async GPU/CPU overlap determinism and provider split tests."""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import hip_ils_provider as provider  # noqa: E402
from betelgeuze_engine_v2.docking import vs_batch_streamer as streamer  # noqa: E402


class _P(list):
    pass


def _install_fake_split(monkeypatch):
    def fake_prepare(cases, **kwargs):
        return _P(cases)

    def fake_search(prepared, grid=None, use_grid_cache=False, single_wrapper=False):
        return {
            "raw": {"n": len(prepared)},
            "stats": {"total_workgroups": len(prepared)},
            "grid_build_ms": 0.1,
            "grid_cache_hit": False,
            "grid_owned": False,
            "search_call_ms": 0.2,
            "grid": type(
                "G", (), {"metadata": {"dims": [1, 1, 1]}, "n_lt": 1, "grid_bytes": 8}
            )(),
        }

    def fake_finalize(prepared, state, polish=True):
        results = []
        for case in prepared:
            idx = int(str(case["case_id"]).split("_")[-1])
            score = -1.0 - idx
            results.append(
                {
                    "poses": [
                        {
                            "total_score": score,
                            "grid_energy": 0.0,
                            "translation": [1.0, 2.0, 3.0],
                            "quaternion": [1.0, 0.0, 0.0, 0.0],
                            "torsions": [],
                            "coordinates": np.full((2, 3), score),
                            "score_terms": {"total_score": score},
                        }
                    ]
                }
            )
        return {
            "results": results,
            "summary": {
                "total_mc_evals": len(prepared) * 5,
                "total_workgroups": len(prepared),
                "pack_factor": 1,
                "grid_build_ms": 0.1,
                "search_kernel_ms": 0.1,
                "total_cpu_polish_ms": 0.05,
                "grid_bytes": 8,
            },
        }

    monkeypatch.setattr(provider, "prepare_hip_ils_batch", fake_prepare)
    monkeypatch.setattr(provider, "search_prepared_hip_ils", fake_search)
    monkeypatch.setattr(provider, "finalize_prepared_hip_ils", fake_finalize)

    def fake_execute(prepared, grid=None, use_grid_cache=False, polish=True):
        return fake_finalize(prepared, fake_search(prepared), polish=polish)

    monkeypatch.setattr(provider, "execute_prepared_hip_ils", fake_execute)


def test_async_overlap_bit_identical_to_sequential(tmp_path, monkeypatch):
    _install_fake_split(monkeypatch)
    cases = [{"case_id": f"lig_{i}"} for i in range(7)]
    common = dict(
        batch_size=2,
        exhaustiveness=4,
        mc_steps=0,
        n_polish=1,
        resume=False,
        vram_probe_hook=lambda: 1.0,
        thread_count=1,
    )
    seq = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "seq.jsonl",
        output_jsonl=tmp_path / "seq.out",
        async_overlap=False,
        **common,
    )
    asy = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "asy.jsonl",
        output_jsonl=tmp_path / "asy.out",
        async_overlap=True,
        **common,
    )
    assert asy["completed"] is True and seq["completed"] is True
    assert asy["results_sha256"] == seq["results_sha256"]
    assert asy["results"] == seq["results"]
    assert (tmp_path / "asy.out").read_bytes() == (tmp_path / "seq.out").read_bytes()
    # VRAM guard still fail-closed in async mode.
    with pytest.raises(streamer.VramCapExceeded):
        streamer.stream_vs_batch(
            cases[:2],
            checkpoint_path=tmp_path / "v.jsonl",
            output_jsonl=tmp_path / "v.out",
            async_overlap=True,
            **{**common, "vram_probe_hook": lambda: 13.0},
        )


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
            "case_id": f"async_{i}",
            "scorer_v2_session": sess,
            "ref_coords": ref.copy(),
            "heavy_mask": list(topo.heavy_mask),
            "bonds": list(topo.bonds),
            "rotatable_bonds": list(topo.rotatable_bonds),
        }
        for i in range(count)
    ]


@pytest.mark.skipif(
    not provider.is_available(), reason="HIP gfx1030 provider unavailable"
)
def test_async_overlap_real_gpu_bit_identical(tmp_path):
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
        resume=False,
    )
    seq = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "seq.jsonl",
        output_jsonl=tmp_path / "seq.out",
        async_overlap=False,
        **settings,
    )
    asy = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "asy.jsonl",
        output_jsonl=tmp_path / "asy.out",
        async_overlap=True,
        **settings,
    )
    assert asy["results_sha256"] == seq["results_sha256"]
    assert (tmp_path / "asy.out").read_bytes() == (tmp_path / "seq.out").read_bytes()
