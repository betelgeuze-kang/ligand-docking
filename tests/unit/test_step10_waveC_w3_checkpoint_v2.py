"""Wave 10C Phase A: Checkpoint v2 negative matrix, helpers, top coords, R4, async gate."""

from __future__ import annotations
import json
from pathlib import Path
import sys
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from betelgeuze_engine_v2.docking import vs_batch_streamer as st  # noqa: E402

R4_JSON = ROOT / "betelgeuze_engine_v2" / "docking" / "rescorer_r4_pose_vs.json"


def _install_fake(monkeypatch, *, coords=True, features=False):
    calls = []

    def fake_prepare(cases, **kwargs):
        return list(cases)

    def fake_search(prepared, grid=None, use_grid_cache=False, single_wrapper=False):
        return {
            "grid": None,
            "grid_owned": False,
            "grid_cache_hit": False,
            "grid_build_ms": 0.1,
            "raw": {},
            "stats": {
                "total_workgroups": len(prepared),
                "total_mc_evals": len(prepared) * 3,
                "search_kernel_ms": 0.1,
                "merge_ms": 0.0,
                "h2d_ms": 0.0,
                "d2h_ms": 0.0,
                "host_compaction_ms": 0.0,
                "launch_count": 1,
                "pack_factor": 1,
            },
            "search_call_ms": 0.2,
        }

    def _result(prepared):
        results = []
        for idx, case in enumerate(prepared):
            score = -1.0 - int(str(case["case_id"]).split("_")[-1])
            pose = {
                "index": 0,
                "total_score": score,
                "grid_energy": 0.0,
                "translation": [1.0, 2.0, 3.0],
                "quaternion": [1.0, 0.0, 0.0, 0.0],
                "torsions": [],
                "worker_id": 0,
                "step_id": 0,
                "polish_evals": 1,
                "score_terms": {"total_score": score, "gauss1": 0.5},
            }
            if coords:
                pose["coordinates"] = np.array(
                    [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], dtype=np.float64
                )
            if features:
                pose["pose_features"] = [0.01 * i for i in range(35)]
                pose["vs_features"] = [0.01 * i for i in range(35)]
            results.append({"poses": [pose]})
        return {
            "results": results,
            "summary": {
                "total_mc_evals": len(prepared) * 3,
                "total_workgroups": len(prepared),
                "pack_factor": 1,
                "grid_build_ms": 0.1,
                "search_kernel_ms": 0.1,
                "total_cpu_polish_ms": 0.05,
                "grid_bytes": 8,
            },
        }

    def fake_execute(prepared, grid=None, use_grid_cache=False, polish=True):
        calls.append(len(prepared))
        return _result(prepared)

    def fake_finalize(prepared, state, polish=True):
        return _result(prepared)

    monkeypatch.setattr(st, "_require_provider", fake_prepare, raising=False)
    import betelgeuze_engine_v2.docking.hip_ils_provider as provider

    monkeypatch.setattr(provider, "prepare_hip_ils_batch", fake_prepare)
    monkeypatch.setattr(provider, "execute_prepared_hip_ils", fake_execute)
    monkeypatch.setattr(provider, "search_prepared_hip_ils", fake_search)
    monkeypatch.setattr(provider, "finalize_prepared_hip_ils", fake_finalize)
    return calls


def _cases(n, *, ligand_base=0.0):
    return [
        {
            "case_id": f"lig_{i}",
            "ref_coords": np.full((2, 3), ligand_base + i, dtype=np.float64),
        }
        for i in range(n)
    ]


def _kw(**over):
    kw = dict(
        batch_size=2,
        exhaustiveness=4,
        mc_steps=0,
        n_polish=1,
        resume=True,
        vram_probe_hook=lambda: 1.0,
        thread_count=1,
        receptor_sha256="a" * 64,
        pocket={"center": [0.0, 0.0, 0.0], "size": [10.0, 10.0, 10.0]},
        engine_build_sha256="e" * 64,
    )
    kw.update(over)
    return kw


def test_checkpoint_helpers_and_legacy_rejection(tmp_path, monkeypatch):
    _install_fake(monkeypatch)
    assert st.CHECKPOINT_FORMAT_VERSION == "2.0.0"
    assert st.CHECKPOINT_SCHEMA_ID == "betelgeuze.vs_streaming_checkpoint/2.0.0"
    p = {"center": [0, 0, 0], "size": [12, 12, 12]}
    import hashlib

    expect = hashlib.sha256(
        b'{"center":[0.0,0.0,0.0],"size":[12.0,12.0,12.0]}'
    ).hexdigest()
    assert st.canonical_pocket_sha256(p) == expect
    pairs = [("a", "b" * 64), ("c", "d" * 64)]
    assert (
        st.ligand_manifest_sha256(pairs)
        == hashlib.sha256(
            b'[["a","' + b"b" * 64 + b'"],["c","' + b"d" * 64 + b'"]]'
        ).hexdigest()
    )
    assert st.ligand_manifest_sha256(
        [{"case_id": "a"}, {"case_id": "b"}]
    ) == st.ligand_manifest_sha256([{"case_id": "a"}, {"case_id": "b"}])
    assert len(st.compute_engine_build_sha256()) == 64
    assert st.compute_engine_build_sha256() == st.compute_engine_build_sha256()
    ckpt = tmp_path / "v1.jsonl"
    ckpt.write_text(
        json.dumps(
            {
                "type": "header",
                "schema_id": st.STREAMER_SCHEMA_ID,
                "signature_sha256": "x",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(st.CheckpointError) as ei:
        st.stream_vs_batch(_cases(2), checkpoint_path=ckpt, **_kw())
    assert ei.value.error_code == "checkpoint_version_mismatch" and str(
        ei.value
    ).startswith("checkpoint_version_mismatch:")
    ckpt.write_text(
        json.dumps(
            {
                "type": "header",
                "schema_id": st.CHECKPOINT_SCHEMA_ID,
                "checkpoint_format_version": "1.0.0",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(st.CheckpointError) as ei2:
        st.stream_vs_batch(_cases(2), checkpoint_path=ckpt, **_kw())
    assert ei2.value.error_code == "checkpoint_version_mismatch"


def test_same_case_ids_different_receptor_or_ligand_rejected(tmp_path, monkeypatch):
    _install_fake(monkeypatch)
    ck = tmp_path / "cp.jsonl"
    st.stream_vs_batch(
        _cases(2),
        checkpoint_path=ck,
        **_kw(engine_build_sha256="controlled-build-id-v1"),
    )
    with pytest.raises(st.CheckpointError) as e1:
        st.stream_vs_batch(
            _cases(2), checkpoint_path=ck, **_kw(receptor_sha256="b" * 64)
        )
    assert e1.value.error_code == "checkpoint_signature_mismatch"
    with pytest.raises(st.CheckpointError) as e1b:
        st.stream_vs_batch(
            _cases(2),
            checkpoint_path=ck,
            **_kw(engine_build_sha256="controlled-build-id-v2"),
        )
    assert e1b.value.error_code == "checkpoint_signature_mismatch"
    mut = _cases(2)
    mut[1]["ref_coords"] = np.full((2, 3), 99.0)
    with pytest.raises(st.CheckpointError) as e2:
        st.stream_vs_batch(mut, checkpoint_path=ck, **_kw())
    assert e2.value.error_code == "checkpoint_signature_mismatch"


def test_different_r4_weights_and_engine_build_rejected(tmp_path, monkeypatch):
    _install_fake(monkeypatch, features=True)
    monkeypatch.setattr(
        st,
        "_compute_r4_for_pose",
        lambda case, pose, wp, cache: {
            "pose_score": -5.0,
            "predicted_pKd": 5.0,
            "vs_rank_score": -5.0,
            "confidence_tier": "high",
            "applicability_warning": None,
        },
    )
    wpath = tmp_path / "w1.json"
    wpath.write_bytes(R4_JSON.read_bytes())
    ck = tmp_path / "cp.jsonl"
    st.stream_vs_batch(
        _cases(2), checkpoint_path=ck, **_kw(rescorer_r4_weights_path=str(wpath))
    )
    wpath2 = tmp_path / "w2.json"
    wpath2.write_bytes(R4_JSON.read_bytes() + b"\n")
    with pytest.raises(st.CheckpointError) as e1:
        st.stream_vs_batch(
            _cases(2), checkpoint_path=ck, **_kw(rescorer_r4_weights_path=str(wpath2))
        )
    assert e1.value.error_code == "checkpoint_signature_mismatch"
    with pytest.raises(st.CheckpointError) as e2:
        st.stream_vs_batch(
            _cases(2),
            checkpoint_path=ck,
            **_kw(rescorer_r4_weights_path=str(wpath), engine_build_sha256="f" * 64),
        )
    assert e2.value.error_code == "checkpoint_signature_mismatch"
    # missing/bad weights fail closed
    with pytest.raises((st.RescorerR4Error, ValueError)):
        st.stream_vs_batch(
            _cases(2), rescorer_r4_weights_path=str(tmp_path / "missing.json"), **_kw()
        )
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises((st.RescorerR4Error, ValueError)):
        st.stream_vs_batch(_cases(2), rescorer_r4_weights_path=str(bad), **_kw())


def test_trailing_incomplete_fragment_recovery_bit_identical(tmp_path, monkeypatch):
    _install_fake(monkeypatch)
    fresh = tmp_path / "full.jsonl"
    rout = tmp_path / "full.out"
    full = st.stream_vs_batch(
        _cases(6),
        checkpoint_path=fresh,
        output_jsonl=rout,
        **_kw(batch_size=2, resume=False),
    )
    ck = tmp_path / "part.jsonl"
    pout = tmp_path / "part.out"
    part = st.stream_vs_batch(
        _cases(6),
        checkpoint_path=ck,
        output_jsonl=pout,
        max_new_batches=2,
        **_kw(batch_size=2, resume=False),
    )
    assert part["completed"] is False and part["n_completed"] == 4
    with ck.open("a", encoding="utf-8") as h:
        h.write('{"type":"batch","batch_index":2,"case_ids":["torn"')
    resumed = st.stream_vs_batch(
        _cases(6), checkpoint_path=ck, output_jsonl=pout, **_kw(batch_size=2)
    )
    assert (
        resumed["completed"] is True
        and resumed["results_sha256"] == full["results_sha256"]
    )
    assert pout.read_bytes() == rout.read_bytes()
    lines = ck.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 + 3
    for line in lines[1:]:
        json.loads(line)


def test_mid_file_corrupted_and_duplicate_and_missing_coords(tmp_path, monkeypatch):
    _install_fake(monkeypatch)
    ck = tmp_path / "cp.jsonl"
    out = tmp_path / "out.jsonl"
    st.stream_vs_batch(
        _cases(4), checkpoint_path=ck, output_jsonl=out, **_kw(batch_size=2)
    )
    lines = ck.read_text(encoding="utf-8").splitlines()
    # mid-file corrupt line with newline
    bad = tmp_path / "bad.jsonl"
    bad.write_text(
        "\n".join(lines[:1] + ['{"type":"batch","batch_index":1'] + lines[1:]) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(st.CheckpointError) as e1:
        st.stream_vs_batch(
            _cases(4), checkpoint_path=bad, output_jsonl=out, **_kw(batch_size=2)
        )
    assert e1.value.error_code == "checkpoint_corrupted"
    # duplicate batch_index
    dup = tmp_path / "dup.jsonl"
    dup.write_text("\n".join([lines[0], lines[1], lines[1]]) + "\n", encoding="utf-8")
    with pytest.raises(st.CheckpointError) as e2:
        st.stream_vs_batch(
            _cases(4), checkpoint_path=dup, output_jsonl=out, **_kw(batch_size=2)
        )
    assert e2.value.error_code == "checkpoint_duplicate_batch"
    # invalid result_sha256
    obj = json.loads(lines[1])
    obj["result_sha256"] = "0" * 64
    sha = tmp_path / "sha.jsonl"
    sha.write_text(
        json.dumps(json.loads(lines[0])) + "\n" + json.dumps(obj) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(st.CheckpointError) as e3:
        st.stream_vs_batch(
            _cases(4), checkpoint_path=sha, output_jsonl=out, **_kw(batch_size=2)
        )
    assert e3.value.error_code == "checkpoint_corrupted"


def test_store_top_pose_coords_and_fail_closed(tmp_path, monkeypatch):
    _install_fake(monkeypatch)
    ck = tmp_path / "coords.jsonl"
    res = st.stream_vs_batch(
        _cases(2), checkpoint_path=ck, store_top_pose_coords=True, **_kw()
    )
    assert res["header"]["store_top_pose_coords"] is True
    lines = ck.read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    batch = json.loads(lines[1])
    pose = batch["results"][0]["top_k"][0]
    assert "coordinates" in pose and pose["coordinates"] == [
        [1.0, 2.0, 3.0],
        [4.0, 5.0, 6.0],
    ]
    assert "b0" in pose and pose["score_terms"]["total_score"] == pose["total_score"]
    # resume succeeds with stored coords
    st.stream_vs_batch(
        _cases(2), checkpoint_path=ck, store_top_pose_coords=True, **_kw()
    )
    # remove coords and recompute result hash -> checkpoint_corrupted
    pose.pop("coordinates")
    batch["results"][0]["result_sha256"] = st._sha256_text(
        st._canonical_json(batch["results"])
    )
    batch["result_sha256"] = st._sha256_text(st._canonical_json(batch["results"]))
    broken = tmp_path / "broken_coords.jsonl"
    broken.write_text(
        json.dumps(header) + "\n" + json.dumps(batch) + "\n", encoding="utf-8"
    )
    with pytest.raises(st.CheckpointError) as e:
        st.stream_vs_batch(
            _cases(2), checkpoint_path=broken, store_top_pose_coords=True, **_kw()
        )
    assert e.value.error_code == "checkpoint_corrupted"
    # writer fails closed when provider omits coords and flag True
    _install_fake(monkeypatch, coords=False)
    with pytest.raises(st.CheckpointError) as e2:
        st.stream_vs_batch(
            _cases(2),
            checkpoint_path=tmp_path / "nocoords.jsonl",
            store_top_pose_coords=True,
            **_kw(),
        )
    assert e2.value.error_code == "checkpoint_corrupted"


def test_r4_direct_native_compact_and_async_autodisable(tmp_path, monkeypatch):
    _install_fake(monkeypatch, features=True)
    ck = tmp_path / "r4.jsonl"
    res = st.stream_vs_batch(
        _cases(2), checkpoint_path=ck, rescorer_r4_weights_path=str(R4_JSON), **_kw()
    )
    assert res["rescorer_r4"]["enabled"] is True
    assert (
        res["rescorer_r4"]["feature_schema_version"]
        == "betelgeuze.rescorer_r4_pose_vs/1.0.0"
    )
    assert res["header"]["rescorer_weights_sha256"] == st._sha256_file(R4_JSON)
    pose = res["results"][0]["top_k"][0]
    assert set(pose["rescorer_r4"]) == {
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
    }
    # async auto-disable below 128 and effective above 128
    _install_fake(monkeypatch)
    r_small = st.stream_vs_batch(
        _cases(4),
        checkpoint_path=tmp_path / "small.jsonl",
        async_overlap=True,
        **_kw(batch_size=2),
    )
    assert (
        r_small["async_overlap_requested"] is True
        and r_small["async_overlap_effective"] is False
    )
    cases = _cases(256)
    seq = st.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "seq.jsonl",
        async_overlap=False,
        **_kw(batch_size=128, output_jsonl=tmp_path / "seq.out"),
    )
    asy = st.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "asy.jsonl",
        async_overlap=True,
        **_kw(batch_size=128, output_jsonl=tmp_path / "asy.out"),
    )
    assert asy["async_overlap_effective"] is True
    assert asy["results_sha256"] == seq["results_sha256"]
    assert (tmp_path / "asy.out").read_bytes() == (tmp_path / "seq.out").read_bytes()
