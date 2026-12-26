"""Deterministic chunked GPU-ILS batch streamer for large virtual screening (Wave 10A).

Public API (for w1 LIT-PCBA VS and general use):

``stream_vs_batch(cases, *, batch_size=128, exhaustiveness=4, mc_steps=0,
                  n_polish=8, checkpoint_path=..., resume=True, ...) -> dict``

``run_streaming_vs(...)`` is an alias with the same signature.

``cases`` is a sequence of prepared case mappings compatible with
``hip_ils_provider.prepare_hip_ils_batch`` (required keys: ``case_id``,
``scorer_v2_session``, ``ref_coords``, ``heavy_mask``, ``bonds``,
``rotatable_bonds``; optional ``scorer_ctx``/other prepare kwargs).  The streamer
chunks fixed contiguous case slices, runs each slice through the deterministic
HIP-ILS provider (GPU slot exclusive; <= ``max_workgroups_per_wave`` workgroups
per launch), writes one durable JSONL checkpoint line per completed batch, and
supports exact resume after interruption.  Results are bit-identical between an
uninterrupted run and an interrupted->resumed run.

Design guarantees:
* deterministic fixed-order contiguous batch partitions (input order preserved);
* JSONL checkpoint with header signature; incomplete trailing lines are ignored
  on resume; completed batches are loaded without re-running them;
* VRAM cap guard: ``rocm-smi`` is called ONLY as a separate pre/post-batch probe
  hook (never polled during timed GPU execution), preserving kernel timing;
* deterministic result extraction/hash shipped in checkpoint and summary;
* optional ``progress_callback`` and ``result_callback`` hooks;
* zero torch import; all claim flags False.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Callable, Mapping, Sequence

STREAMER_SCHEMA_ID = "betelgeuze.engine_v2_vs_batch_streamer/1.0.0"
DEFAULT_VRAM_CAP_GIB = 12.8
DEFAULT_MAX_WORKGROUPS_PER_WAVE = 4096
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
}


class VramCapExceeded(RuntimeError):
    """Raised when observed/projected VRAM exceeds the configured cap."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _array_sha256(values: Any) -> str:
    import numpy as np

    arr = np.ascontiguousarray(np.asarray(values, dtype=np.float64))
    return hashlib.sha256(arr.tobytes()).hexdigest()


def _query_rocm_vram_gib() -> float | None:
    """One-shot rocm-smi VRAM probe (never called during timed GPU batches)."""
    try:
        proc = subprocess.run(
            ["rocm-smi", "--showmeminfo", "vram"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        return None
    text = proc.stdout or ""
    for line in text.splitlines():
        if "VRAM Total Used Memory" in line or "Used Memory" in line:
            parts = line.replace("|", " ").replace(":", " ").split()
            # rocm-smi row ends with value in bytes; pick last numeric token.
            nums = []
            for token in parts:
                cleaned = token.replace(",", "")
                try:
                    nums.append(float(cleaned))
                except ValueError:
                    continue
            if nums:
                value = nums[-1]
                if value > 1.0e6:  # bytes
                    return float(value) / (1024.0 ** 3)
                return float(value)
    return None


def _compact_pose(pose: Mapping[str, Any]) -> dict[str, Any]:
    terms = pose.get("score_terms", {}) or {}
    compact_terms: dict[str, float] = {}
    for key in sorted(terms):
        val = terms[key]
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            compact_terms[str(key)] = float(val)
    coords = pose.get("coordinates")
    compact: dict[str, Any] = {
        "total_score": float(pose.get("total_score", 0.0)),
        "grid_energy": float(pose.get("grid_energy", 0.0)),
        "translation": [float(v) for v in pose.get("translation", [])],
        "quaternion": [float(v) for v in pose.get("quaternion", [])],
        "torsions": [float(v) for v in pose.get("torsions", [])],
        "coordinates_sha256": _array_sha256(coords) if coords is not None else None,
        "score_terms": compact_terms,
    }
    return compact


def _compact_case_result(
    case_id: str,
    provider_out: Mapping[str, Any],
    *,
    store_top_k: int = 1,
) -> dict[str, Any]:
    results = provider_out.get("results", []) or []
    res = results[0] if results else {}
    poses = res.get("poses", []) or []
    k = max(1, int(store_top_k))
    compact_poses = [_compact_pose(p) for p in poses[:k]]
    record = {
        "case_id": str(case_id),
        "status": "ok" if res else "empty",
        "n_poses": len(poses),
        "top_k": compact_poses,
        "summary": {
            "total_mc_evals": int(provider_out.get("summary", {}).get("total_mc_evals", 0)),
            "total_workgroups": int(provider_out.get("summary", {}).get("total_workgroups", 0)),
            "pack_factor": int(provider_out.get("summary", {}).get("pack_factor", 1)),
        },
        "result_sha256": _sha256_text(_canonical_json({"case_id": str(case_id), "poses": compact_poses})),
    }
    return record


def _read_checkpoint(path: Path) -> tuple[dict[str, Any] | None, dict[int, dict[str, Any]], int]:
    """Read header and valid completed batch lines; drop incomplete trailing line."""
    if not path.is_file():
        return None, {}, 0
    header = None
    batches: dict[int, dict[str, Any]] = {}
    invalid_lines = 0
    with path.open("r", encoding="utf-8") as handle:
        for line_no, raw in enumerate(handle, start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                invalid_lines += 1
                continue
            if line_no == 1 and obj.get("type") == "header":
                header = obj
            elif obj.get("type") == "batch" and isinstance(obj.get("batch_index"), int):
                batches[int(obj["batch_index"])] = obj
            else:
                invalid_lines += 1
    return header, batches, invalid_lines


def _append_jsonl(path: Path, obj: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _rewrite_checkpoint(path: Path, header: Mapping[str, Any], batches: Mapping[int, Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(dict(header), sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n")
        for idx in sorted(batches):
            handle.write(json.dumps(dict(batches[idx]), sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _batch_plan(n_cases: int, batch_size: int) -> list[tuple[int, int]]:
    plan = []
    start = 0
    while start < n_cases:
        end = min(n_cases, start + max(1, int(batch_size)))
        plan.append((start, end))
        start = end
    return plan


def _max_batch_workgroups(exhaustiveness: int) -> int:
    # Provider reports ~exhaustiveness + 2 workgroups per ligand (incl. polish
    # subgroup/aux work).  Keep conservative bound below 4096 WG per wave.
    return max(1, int(exhaustiveness) + 2)


def stream_vs_batch(
    cases: Sequence[Mapping[str, Any]],
    *,
    batch_size: int = 128,
    exhaustiveness: int = 4,
    mc_steps: int = 0,
    n_polish: int = 8,
    cluster_rmsd: float = 1.0,
    master_seed: int = 7,
    grid_spacing: float = 0.30,
    grid_margin: float = 3.0,
    grid_precision: str = "f32",
    thread_count: int = 4,
    checkpoint_path: str | os.PathLike[str] | None = None,
    resume: bool = True,
    max_workgroups_per_wave: int = DEFAULT_MAX_WORKGROUPS_PER_WAVE,
    vram_cap_gib: float = DEFAULT_VRAM_CAP_GIB,
    vram_probe_hook: Callable[[], float | None] | None = None,
    progress_callback: Callable[[Mapping[str, Any]], None] | None = None,
    result_callback: Callable[[str, Mapping[str, Any]], None] | None = None,
    output_jsonl: str | os.PathLike[str] | None = None,
    max_new_batches: int | None = None,
    store_top_k: int = 1,
    async_overlap: bool = False,
) -> dict[str, Any]:
    """Run deterministic chunked GPU-ILS virtual screening with checkpoint/resume.

    ``cases`` must be prepared case mappings compatible with
    ``hip_ils_provider.prepare_hip_ils_batch``.  Each contiguous chunk is run
    with the same deterministic provider settings; complete batch results are
    checkpointed to JSONL and never recomputed on resume.  ``rocm-smi`` VRAM
    probing happens only around (not during) timed GPU execution through
    ``vram_probe_hook`` or the default one-shot probe; VRAM cap violations raise
    :class:`VramCapExceeded` fail-closed.
    """
    if not isinstance(cases, (list, tuple)):
        cases = list(cases)
    case_list = list(cases)
    if not case_list:
        raise ValueError("cases must be non-empty")
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")
    if vram_cap_gib <= 0.0:
        raise ValueError("vram_cap_gib must be positive")
    if max_workgroups_per_wave < 1 or max_workgroups_per_wave > DEFAULT_MAX_WORKGROUPS_PER_WAVE:
        raise ValueError("max_workgroups_per_wave must be in [1, 4096]")
    est_wg = _max_batch_workgroups(int(exhaustiveness))
    max_cases_for_wg = max(1, int(max_workgroups_per_wave) // est_wg)
    effective_batch_size = min(int(batch_size), max_cases_for_wg)
    case_ids = [str(case.get("case_id", f"case_{i}")) for i, case in enumerate(case_list)]
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("case_id values must be unique for deterministic checkpointing")
    output_path = Path(output_jsonl) if output_jsonl is not None else None
    checkpoint = Path(checkpoint_path) if checkpoint_path is not None else None
    signature_payload = {
        "schema_id": STREAMER_SCHEMA_ID,
        "case_ids_sha256": _sha256_text(_canonical_json(case_ids)),
        "n_cases": len(case_ids),
        "effective_batch_size": effective_batch_size,
        "requested_batch_size": int(batch_size),
        "exhaustiveness": int(exhaustiveness),
        "mc_steps": int(mc_steps),
        "n_polish": int(n_polish),
        "cluster_rmsd": float(cluster_rmsd),
        "master_seed": int(master_seed),
        "grid_spacing": float(grid_spacing),
        "grid_margin": float(grid_margin),
        "grid_precision": str(grid_precision),
        "thread_count": int(thread_count),
        "max_workgroups_per_wave": int(max_workgroups_per_wave),
        "store_top_k": int(store_top_k),
        "async_overlap": bool(async_overlap),
    }
    signature_sha = _sha256_text(_canonical_json(signature_payload))
    header = {
        "type": "header",
        "schema_id": STREAMER_SCHEMA_ID,
        "signature": signature_payload,
        "signature_sha256": signature_sha,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }
    case_id_to_index = {cid: i for i, cid in enumerate(case_ids)}
    completed_batches: dict[int, dict[str, Any]] = {}
    if checkpoint is not None:
        if resume and checkpoint.is_file():
            old_header, old_batches, invalid_lines = _read_checkpoint(checkpoint)
            if old_header is None or old_header.get("signature_sha256") != signature_sha:
                raise ValueError("checkpoint signature mismatch; refusing resume with different cases/settings")
            completed_batches = old_batches
            try:
                ends_with_newline = checkpoint.read_bytes().endswith(b"\n")
            except OSError:
                ends_with_newline = False
            if invalid_lines > 0 or not ends_with_newline:
                _rewrite_checkpoint(checkpoint, old_header, old_batches)
        elif not resume and checkpoint.is_file():
            checkpoint.unlink()
        if not checkpoint.is_file():
            _append_jsonl(checkpoint, header)
    if output_path is not None and not resume and output_path.is_file():
        output_path.unlink()

    plan = _batch_plan(len(case_list), effective_batch_size)
    total_batches = len(plan)
    # Import provider lazily (keeps module import torch-free and lightweight).
    from betelgeuze_engine_v2.docking import hip_ils_provider as provider

    results_by_index: dict[int, dict[str, Any]] = {}
    executed_this_call = 0
    async_executor = None
    async_pending = None
    async_missing = []
    if async_overlap:
        from concurrent.futures import ThreadPoolExecutor
        async_missing = [bi for bi in range(total_batches) if bi not in completed_batches]
        if max_new_batches is not None:
            async_missing = async_missing[: int(max_new_batches)]
        async_executor = ThreadPoolExecutor(max_workers=1)
        async_queue = list(async_missing)

        def _search_batch(bi: int) -> tuple[int, Any, dict[str, Any]]:
            s0, e0 = plan[bi]
            prepared_local = provider.prepare_hip_ils_batch(
                case_list[s0:e0],
                exhaustiveness=int(exhaustiveness), mc_steps=int(mc_steps),
                n_polish=int(n_polish), cluster_rmsd=float(cluster_rmsd),
                master_seed=int(master_seed), thread_count=int(thread_count),
                grid_spacing=float(grid_spacing), grid_margin=float(grid_margin),
                grid_precision=str(grid_precision),
            )
            state_local = provider.search_prepared_hip_ils(
                prepared_local, grid=None, use_grid_cache=False
            )
            return bi, prepared_local, state_local
    for batch_index in range(total_batches):
        start, end = plan[batch_index]
        if batch_index in completed_batches:
            entry = completed_batches[batch_index]
            if entry.get("case_ids") != case_ids[start:end]:
                raise ValueError(f"checkpoint batch {batch_index} case_ids mismatch")
            for rec in entry.get("results", []):
                results_by_index[case_id_to_index[rec["case_id"]]] = rec
            continue
        if (not async_overlap) and max_new_batches is not None and executed_this_call >= int(max_new_batches):
            continue
        if async_overlap:
            if not async_queue:
                continue
            bi_cur = async_queue.pop(0)
            if bi_cur != batch_index:
                # process out-of-order async queue entry only when its index arrives
                # (queue holds missing batches in ascending order)
                continue
            if async_pending is None:
                _bi0, prepared_cur, state_cur = _search_batch(batch_index)
            else:
                _bi0, prepared_cur, state_cur = async_pending
                async_pending = None
            probe = vram_probe_hook or _query_rocm_vram_gib
            vram_before = probe()
            if vram_before is not None and float(vram_before) > float(vram_cap_gib):
                raise VramCapExceeded(
                    f"VRAM before batch {batch_index} {vram_before:.3f} GiB > cap {vram_cap_gib:.3f} GiB"
                )
            next_pending = None
            if async_queue:
                next_pending = async_executor.submit(_search_batch, async_queue[0])
            t0 = time.perf_counter()
            provider_out = provider.finalize_prepared_hip_ils(prepared_cur, state_cur, polish=True)
            elapsed = time.perf_counter() - t0
            elapsed += float(state_cur.get("search_call_ms", 0.0)) / 1000.0
            if next_pending is not None:
                async_pending = next_pending.result()
            vram_after = probe()
            observed_peak = max(
                [v for v in (vram_before, vram_after) if v is not None], default=None
            )
            if observed_peak is not None and float(observed_peak) > float(vram_cap_gib):
                raise VramCapExceeded(
                    f"VRAM peak after batch {batch_index} {observed_peak:.3f} GiB > cap {vram_cap_gib:.3f} GiB"
                )
            summary = provider_out.get("summary", {})
            wave_wg = int(summary.get("total_workgroups", 0))
            if wave_wg > int(max_workgroups_per_wave):
                raise ValueError(
                    f"provider wave workgroups {wave_wg} exceed cap {max_workgroups_per_wave}"
                )
            records = []
            for local_i, case_id in enumerate(case_ids[start:end]):
                rec = _compact_case_result(
                    case_id,
                    {"results": [provider_out["results"][local_i]], "summary": summary},
                    store_top_k=int(store_top_k),
                )
                records.append(rec)
                results_by_index[start + local_i] = rec
                if result_callback is not None:
                    result_callback(case_id, rec)
            entry = {
                "type": "batch",
                "batch_index": batch_index,
                "case_start": start,
                "case_end": end,
                "case_ids": case_ids[start:end],
                "results": records,
                "result_sha256": _sha256_text(_canonical_json(records)),
                "execution_ms": float(elapsed * 1000.0),
                "vram_before_gib": vram_before,
                "vram_after_gib": vram_after,
                "provider_summary": {
                    "total_mc_evals": int(summary.get("total_mc_evals", 0)),
                    "total_workgroups": wave_wg,
                    "pack_factor": int(summary.get("pack_factor", 1)),
                    "grid_build_ms": float(summary.get("grid_build_ms", 0.0)),
                    "search_kernel_ms": float(summary.get("search_kernel_ms", 0.0)),
                    "cpu_polish_ms": float(summary.get("total_cpu_polish_ms", 0.0)),
                    "grid_bytes": int(summary.get("grid_bytes", 0)),
                },
                "async_overlapped": True,
            }
            completed_batches[batch_index] = entry
            executed_this_call += 1
            if checkpoint is not None:
                _append_jsonl(checkpoint, entry)
            if progress_callback is not None:
                progress_callback(
                    {
                        "batch_index": batch_index,
                        "total_batches": total_batches,
                        "cases_done": end,
                        "n_cases": len(case_list),
                        "execution_ms": entry["execution_ms"],
                        "wave_workgroups": wave_wg,
                        "vram_after_gib": vram_after,
                    }
                )
            continue
        batch_cases = case_list[start:end]
        prepared = provider.prepare_hip_ils_batch(
            batch_cases,
            exhaustiveness=int(exhaustiveness),
            mc_steps=int(mc_steps),
            n_polish=int(n_polish),
            cluster_rmsd=float(cluster_rmsd),
            master_seed=int(master_seed),
            thread_count=int(thread_count),
            grid_spacing=float(grid_spacing),
            grid_margin=float(grid_margin),
            grid_precision=str(grid_precision),
        )
        probe = vram_probe_hook or _query_rocm_vram_gib
        vram_before = probe()
        if vram_before is not None and float(vram_before) > float(vram_cap_gib):
            raise VramCapExceeded(
                f"VRAM before batch {batch_index} {vram_before:.3f} GiB > cap {vram_cap_gib:.3f} GiB"
            )
        t0 = time.perf_counter()
        provider_out = provider.execute_prepared_hip_ils(
            prepared, grid=None, use_grid_cache=False, polish=True
        )
        elapsed = time.perf_counter() - t0
        vram_after = probe()
        observed_peak = max(
            [v for v in (vram_before, vram_after) if v is not None], default=None
        )
        if observed_peak is not None and float(observed_peak) > float(vram_cap_gib):
            raise VramCapExceeded(
                f"VRAM peak after batch {batch_index} {observed_peak:.3f} GiB > cap {vram_cap_gib:.3f} GiB"
            )
        summary = provider_out.get("summary", {})
        wave_wg = int(summary.get("total_workgroups", 0))
        if wave_wg > int(max_workgroups_per_wave):
            raise ValueError(
                f"provider wave workgroups {wave_wg} exceed cap {max_workgroups_per_wave}"
            )
        records = []
        for local_i, case_id in enumerate(case_ids[start:end]):
            rec = _compact_case_result(
                case_id,
                {"results": [provider_out["results"][local_i]], "summary": summary},
                store_top_k=int(store_top_k),
            )
            records.append(rec)
            results_by_index[start + local_i] = rec
            if result_callback is not None:
                result_callback(case_id, rec)
        entry = {
            "type": "batch",
            "batch_index": batch_index,
            "case_start": start,
            "case_end": end,
            "case_ids": case_ids[start:end],
            "results": records,
            "result_sha256": _sha256_text(_canonical_json(records)),
            "execution_ms": float(elapsed * 1000.0),
            "vram_before_gib": vram_before,
            "vram_after_gib": vram_after,
            "provider_summary": {
                "total_mc_evals": int(summary.get("total_mc_evals", 0)),
                "total_workgroups": wave_wg,
                "pack_factor": int(summary.get("pack_factor", 1)),
                "grid_build_ms": float(summary.get("grid_build_ms", 0.0)),
                "search_kernel_ms": float(summary.get("search_kernel_ms", 0.0)),
                "cpu_polish_ms": float(summary.get("total_cpu_polish_ms", 0.0)),
                "grid_bytes": int(summary.get("grid_bytes", 0)),
            },
        }
        completed_batches[batch_index] = entry
        executed_this_call += 1
        if checkpoint is not None:
            _append_jsonl(checkpoint, entry)
        if progress_callback is not None:
            progress_callback(
                {
                    "batch_index": batch_index,
                    "total_batches": total_batches,
                    "cases_done": end,
                    "n_cases": len(case_list),
                    "execution_ms": entry["execution_ms"],
                    "wave_workgroups": wave_wg,
                    "vram_after_gib": vram_after,
                }
            )
    if async_executor is not None:
        async_executor.shutdown(wait=True)
    ordered_results = [results_by_index[i] for i in sorted(results_by_index)]
    batch_entries = [completed_batches[i] for i in sorted(completed_batches)]
    execution_ms_total = float(sum(float(b.get("execution_ms", 0.0)) for b in batch_entries))
    vram_values = [
        float(v)
        for b in batch_entries
        for v in (b.get("vram_before_gib"), b.get("vram_after_gib"))
        if v is not None
    ]
    max_wave_wg = max(
        (int(b.get("provider_summary", {}).get("total_workgroups", 0)) for b in batch_entries),
        default=0,
    )
    total_mc_evals = sum(
        int(b.get("provider_summary", {}).get("total_mc_evals", 0)) for b in batch_entries
    )
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = output_path.with_suffix(output_path.suffix + ".tmp")
        with tmp_out.open("w", encoding="utf-8") as handle:
            for rec in ordered_results:
                handle.write(json.dumps(rec, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_out, output_path)
    complete = len(ordered_results) == len(case_list)
    results_hash = _sha256_text(_canonical_json(ordered_results))
    checkpoint_sha = (
        _sha256_file(checkpoint)
        if checkpoint is not None and checkpoint.is_file()
        else None
    )
    return {
        "schema_id": STREAMER_SCHEMA_ID,
        "completed": bool(complete),
        "n_cases": len(case_list),
        "n_completed": len(ordered_results),
        "total_batches": total_batches,
        "batches_completed": len(batch_entries),
        "batches_executed_this_call": int(executed_this_call),
        "effective_batch_size": effective_batch_size,
        "total_mc_evals": int(total_mc_evals),
        "total_batch_execution_ms": float(execution_ms_total),
        "max_wave_workgroups": int(max_wave_wg),
        "max_observed_vram_gib": float(max(vram_values)) if vram_values else None,
        "signature_sha256": signature_sha,
        "checkpoint_path": str(checkpoint) if checkpoint is not None else None,
        "checkpoint_sha256": checkpoint_sha,
        "output_jsonl": str(output_path) if output_path is not None else None,
        "results": ordered_results,
        "results_sha256": results_hash,
        "max_workgroups_per_wave": int(max_workgroups_per_wave),
        "vram_cap_gib": float(vram_cap_gib),
        "claim_flags": dict(CLAIM_FLAGS),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }


def run_streaming_vs(cases: Sequence[Mapping[str, Any]], **kwargs: Any) -> dict[str, Any]:
    """Alias for :func:`stream_vs_batch` (same signature/behavior)."""
    return stream_vs_batch(cases, **kwargs)


__all__ = [
    "STREAMER_SCHEMA_ID",
    "VramCapExceeded",
    "stream_vs_batch",
    "run_streaming_vs",
]
