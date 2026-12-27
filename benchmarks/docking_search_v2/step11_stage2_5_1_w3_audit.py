#!/usr/bin/env python3
"""Stage 2.5.1 W3 — hardened central-approval verifier and 293-candidate structure audit.

This worker has two separate jobs:

1. P0: independently re-verify W2's committed control/pocket evidence and require
   a central-approval bundle anchored by an externally trusted digest, target-set
   digest, protocol digest, W2 bundle digest, controls PASS, and one-time use.
   The worker never issues an approval and never clears G4/G6/sealing/training.
2. P1: acquire all 293 official public RCSB mmCIF coordinate files, verify their
   SHA-256 provenance, and apply the frozen Stage 2.2 crystallography +
   PoseBusters 0.3.1 procedure to all 293 candidates with failures retained in
   the denominator. 4HP7 remains a separate UNKNOWN_NO_POLYMER_SEQUENCE row.

No torch, training, inference, docking, vault/ledger mutation, merge or push is
performed. Evidence is non-sealing; all claim flags remain false.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import importlib
import importlib.util
import io
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parents[1]
_EVIDENCE_DIR = _MODULE_DIR / "evidence" / "step11_stage2_5_2" / "w3"
_PRIOR_STRUCTURE_EVIDENCE_DIR = (
    _MODULE_DIR / "evidence" / "step11_stage2_5_1" / "w3"
)
_W3_252_MODULE_PATH = _MODULE_DIR / "step11_stage2_5_2_w3_audit.py"
_DEFAULT_WORK_ROOT = (
    Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5_1" / "w3"
)
_PRIOR_W3_DIR = _MODULE_DIR / "evidence" / "step11_stage2_5" / "w3"
_PRIOR_W3_EVIDENCE = _PRIOR_W3_DIR / "early_candidates_audit.json"
_PRIOR_W3_JSON_SHA256 = (
    "50fbc5a42a0cf003f9058fb9de8f7b77ee36e4e451331ae259474b80fbff576f"
)
_PRIOR_W3_ROSTER = _PRIOR_W3_DIR / "early_candidates_293.tsv"
_PRIOR_W3_ROSTER_SHA256 = (
    "addfaef0d4ae6cd4dff703c5cbe0a5a5c1656b51b90a614900a0077d6575d3d2"
)
_PRIOR_W3_COMMIT = "531b2ee0edcad93f9cf29a9e057d80ce312881c6"
_BASE_COMMIT = "e93e1b2a2"
_PROTOCOL_V2_2_SHA256 = (
    "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"
)
_ROSTER_293_SHA256 = (
    "5336777060977cbfda4b734f27ba25cfec97fa0d0f08174b1842df88cbbc7cfd"
)
_W2_COMMIT = "81cc4916417178b130b46ca5f477165614ab0311"
_W2_REQUIRED_FILES = (
    "pocket_audit_summary.json",
    "pocket_controls.tsv",
    "pocket_cases.tsv",
    "pocket_hits.tsv",
    "pocket_clusters.tsv",
    "pre_registration.json",
    "pre_registration_amendment_1.json",
)
_W2_EXPECTED_HASHES = {
    "pocket_audit_summary.json": (
        "e808be561bbc96f6391fa0c36a3f002cde679fdc8d51523ff98d2437ffc813f6"
    ),
    "pocket_controls.tsv": (
        "edf250ea4f4a8d9d1b9fdfc9a6ffbbc58cdf8788366896df52ac4ff026851fbd"
    ),
    "pocket_cases.tsv": (
        "e6a193cdb84198ef85a922b1f5c2af37bc56f62525125ab5266e7e55e7f94e9d"
    ),
    "pocket_hits.tsv": (
        "332b401f443ddb0746432ab11471206c201dce5596f104fcdad705c680600b8d"
    ),
    "pocket_clusters.tsv": (
        "de42396b83798ebb88eca8afd257ace6130a9ab97f4e010a930000df87a8046d"
    ),
    "pre_registration.json": (
        "1bb2522cb31b19c8dfcb88a3fd22c00af16019f645a9003442cd77d4418b1824"
    ),
    "pre_registration_amendment_1.json": (
        "b42f5be169ae4392926aa78bcdc0847c89869f9c129de7b34b664250eb597c53"
    ),
}
_RCSB_URL_TEMPLATE = "https://files.rcsb.org/download/{pdb_id}.cif.gz"
_HTTP_HEADERS = {
    "Accept": "application/gzip,application/octet-stream;q=0.9,*/*;q=0.1",
    "User-Agent": "belgeuze-step11-stage2-5-1-w3/1.0 (public RCSB mmCIF retrieval)",
}
_MAX_CPU_WORKERS = 4
_MAX_HTTP_WORKERS = 2

# Policy that binds the production verifier to the pre-reviewed W2 commit.  Unit
# tests may pass a synthetic Policy object to exercise the positive path; the
# production entry point uses DEFAULT_POLICY and never accepts caller policy.
DEFAULT_POLICY: dict[str, Any] = {
    "protocol_sha256": _PROTOCOL_V2_2_SHA256,
    "target_set_sha256": _ROSTER_293_SHA256,
    "w2_commit": _W2_COMMIT,
    "w2_expected_hashes": dict(_W2_EXPECTED_HASHES),
    "controls_total": 13,
    "controls_passed": 11,
    "controls_failed_ids": ["P_02", "P_03"],
    "panel_gate_pass": False,
    "cases_total": 97,
    "hits_total": 431,
    "frozen_rows_total": 312,
    "affected_clusters": 53,
    "losing_clusters": 49,
    "supported_clusters": 4,
    "hit_calls": {
        "DOMAIN_ALIGNED_NO_POCKET_OVERLAP": 38,
        "INDETERMINATE_WEAK_DOMAIN_POCKET": 2,
        "NONCONTACT_CANDIDATE_CHAIN": 1,
        "NO_DOMAIN_HIT": 0,
        "PARTIAL_DOMAIN_POCKET_OVERLAP": 9,
        "SUPPORTED_DOMAIN_POCKET_OVERLAP": 16,
        "UNRESOLVED_DATA": 210,
        "WEAK_DOMAIN_NO_POCKET_SUPPORT": 155,
    },
    "case_calls": {
        "EVALUATED_NO_SUPPORTED_OVERLAP": 32,
        "INDETERMINATE_OVERLAP": 5,
        "NONCONTACT_CHAIN_ONLY": 0,
        "SUPPORTED_OVERLAP": 7,
        "UNRESOLVED": 53,
    },
    "require_controls_pass_for_authorization": True,
    "require_central_anchor": True,
}


class ApprovalGateError(RuntimeError):
    """Fail-closed error for any missing/tampered/replayed approval evidence."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _seal(condition: bool, message: str) -> None:
    if not condition:
        raise ApprovalGateError(message)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    target = Path(path)
    require(target.is_file(), f"required file missing: {target}")
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json_text(payload: Any) -> str:
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def read_json(path: str | Path) -> Any:
    target = Path(path)
    require(target.is_file(), f"required JSON missing: {target}")
    with target.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_text_atomic(path: str | Path, text: str) -> str:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + f".tmp.{os.getpid()}")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, target)
    return sha256_file(target)


def write_json_atomic(path: str | Path, payload: Any) -> str:
    return write_text_atomic(
        path,
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
    )


def sync_mkdir(path: str | Path) -> None:
    Path(path).mkdir(parents=True, exist_ok=True)


def canonical_ids_digest(ids: Sequence[str]) -> str:
    return sha256_text("\n".join(sorted(ids)) + "\n")


def _canonical_pdb(value: Any) -> str:
    return str(value or "").strip().upper()


def _gzip_valid(payload: bytes) -> bool:
    try:
        decompressed = gzip.decompress(payload)
        return bool(decompressed)
    except Exception:
        return False


def _read_tsv_text(path: Path) -> list[dict[str, str]]:
    text = path.read_text(encoding="utf-8")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    require(reader.fieldnames is not None, f"empty TSV header: {path}")
    return [dict(row) for row in reader]


def _counts_by_key(rows: Sequence[Mapping[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        value = str(row.get(key, ""))
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items()))


def _int_value(value: Any) -> int:
    return int(str(value).strip())


def _float_value(value: Any) -> float:
    return float(str(value).strip())


# ---------------------------------------------------------------------------
# P0: trusted W2 evidence loading and independent recomputation
# ---------------------------------------------------------------------------


def _extract_w2_file_from_git(
    filename: str,
    *,
    commit: str = _W2_COMMIT,
    cache_dir: str | Path | None = None,
) -> bytes:
    rel = (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/" + filename
    )
    try:
        return subprocess.check_output(
            ["git", "show", f"{commit}:{rel}"],
            cwd=str(_REPO_ROOT),
            stderr=subprocess.PIPE,
        )
    except Exception as exc:
        raise ApprovalGateError(
            f"W2 evidence missing from git commit {commit}: {rel} ({type(exc).__name__})"
        ) from exc


def load_w2_evidence(
    w2_evidence_dir: str | Path | None = None,
    *,
    commit: str = _W2_COMMIT,
    git_cache_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Load W2's evidence as raw bytes and parsed rows.

    When `w2_evidence_dir` is supplied it is treated as an untrusted candidate
    directory: file hashes are checked later by `audit_w2_evidence`. With no
    directory, files are materialized read-only from the pinned W2 git commit.
    """

    files: dict[str, dict[str, Any]] = {}
    if w2_evidence_dir is not None:
        root = Path(w2_evidence_dir)
        source = f"local_dir:{root}"
        source_kind = "local_dir"
        source_commit = None
        for filename in _W2_REQUIRED_FILES:
            path = root / filename
            _seal(path.is_file(), f"W2 evidence file missing: {path}")
            payload = path.read_bytes()
            files[filename] = {
                "path": str(path),
                "sha256": sha256_bytes(payload),
                "bytes": len(payload),
                "payload": payload,
            }
    else:
        source = f"git:{commit}"
        source_kind = "git_object"
        source_commit = commit
        cache = Path(git_cache_dir) if git_cache_dir is not None else None
        if cache is not None:
            cache.mkdir(parents=True, exist_ok=True)
        for filename in _W2_REQUIRED_FILES:
            payload = _extract_w2_file_from_git(
                filename, commit=commit, cache_dir=cache
            )
            file_path = cache / filename if cache is not None else None
            if file_path is not None:
                if file_path.is_file() and file_path.read_bytes() == payload:
                    pass
                else:
                    temp = file_path.with_name(
                        file_path.name + f".tmp.{os.getpid()}"
                    )
                    temp.write_bytes(payload)
                    os.replace(temp, file_path)
            files[filename] = {
                "path": str(file_path) if file_path is not None else f"{source}:{filename}",
                "sha256": sha256_bytes(payload),
                "bytes": len(payload),
                "payload": payload,
            }

    summary = json.loads(files["pocket_audit_summary.json"]["payload"])
    controls = _parse_tsv_payload(files["pocket_controls.tsv"]["payload"])
    cases = _parse_tsv_payload(files["pocket_cases.tsv"]["payload"])
    hits = _parse_tsv_payload(files["pocket_hits.tsv"]["payload"])
    clusters = _parse_tsv_payload(files["pocket_clusters.tsv"]["payload"])
    bundle_material = "\n".join(
        f"{name}\t{files[name]['sha256']}" for name in sorted(files)
    ) + "\n"
    bundle_sha256 = sha256_text(bundle_material)
    return {
        "source": source,
        "source_kind": source_kind,
        "source_commit": source_commit,
        "files": files,
        "summary": summary,
        "controls": controls,
        "cases": cases,
        "hits": hits,
        "clusters": clusters,
        "bundle_sha256": bundle_sha256,
    }


def _parse_tsv_payload(payload: bytes) -> list[dict[str, str]]:
    text = payload.decode("utf-8")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    require(reader.fieldnames is not None, "empty TSV payload")
    return [dict(row) for row in reader]


def _hit_call_from_metrics(row: Mapping[str, Any]) -> str:
    """Recompute the W2 hit call from its frozen metrics (central verify rules)."""

    unresolved = str(row.get("unresolved_reason", "NA")).strip()
    if unresolved not in ("", "NA", "None"):
        return "UNRESOLVED_DATA"
    q_contacts = _int_value(row.get("q_contact_count", 0))
    if q_contacts <= 0:
        return "NONCONTACT_CANDIDATE_CHAIN"
    n_pairs = _int_value(row.get("n_resolved_ca_pairs", 0))
    align_frac = _float_value(row.get("alignment_fraction_resolved", 0.0))
    ca_rmsd = _float_value(row.get("ca_rmsd_angstrom", 999.0))
    within = _float_value(
        row.get("fraction_of_resolved_ca_pairs_within_5A", 0.0)
    )
    overlap = min(
        _float_value(row.get("overlap_3.0_primary_q_to_r", 0.0)),
        _float_value(row.get("overlap_3.0_primary_r_to_q", 0.0)),
    )
    domain_supported = (
        n_pairs >= 40
        and align_frac >= 0.5
        and ca_rmsd <= 4.0
        and within >= 0.6
    )
    if not domain_supported:
        if overlap >= 0.5:
            return "INDETERMINATE_WEAK_DOMAIN_POCKET"
        return "WEAK_DOMAIN_NO_POCKET_SUPPORT"
    if overlap >= 0.5:
        return "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    if overlap >= 0.2:
        return "PARTIAL_DOMAIN_POCKET_OVERLAP"
    return "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"


def _case_call_from_hits(calls: Sequence[str]) -> str:
    call_set = set(calls)
    if "SUPPORTED_DOMAIN_POCKET_OVERLAP" in call_set:
        return "SUPPORTED_OVERLAP"
    if call_set & {
        "PARTIAL_DOMAIN_POCKET_OVERLAP",
        "INDETERMINATE_WEAK_DOMAIN_POCKET",
    }:
        return "INDETERMINATE_OVERLAP"
    if "UNRESOLVED_DATA" in call_set:
        return "UNRESOLVED"
    if call_set == {"NONCONTACT_CANDIDATE_CHAIN"}:
        return "NONCONTACT_CHAIN_ONLY"
    return "EVALUATED_NO_SUPPORTED_OVERLAP"


def _verify_control_rows(
    controls: Sequence[Mapping[str, str]],
    summary: Mapping[str, Any],
    policy: Mapping[str, Any],
) -> dict[str, Any]:
    _seal(len(controls) > 0, "W2 control rows are empty")
    pair_ids = [str(row.get("pair_id", "")).strip() for row in controls]
    _seal(all(pair_ids), "W2 control row has empty pair_id")
    _seal(
        len(set(pair_ids)) == len(pair_ids),
        "W2 control row pair_id values are duplicated",
    )
    recomputed: list[dict[str, Any]] = []
    for row in controls:
        expected = str(row.get("expected_primary_call", "")).strip()
        observed = str(row.get("observed_call", "")).strip()
        _seal(bool(expected) and bool(observed), "W2 control call missing")
        recomputed_observed = _control_call_from_metrics(row)
        _seal(
            recomputed_observed == observed,
            f"W2 control observed_call contradicts metrics: {row.get('pair_id')}",
        )
        match = int(expected == observed)
        stored_match = str(row.get("expected_match", "")).strip()
        stored_gate = str(row.get("gate_pass", "")).strip()
        _seal(
            stored_match == str(match),
            f"W2 control expected_match tampered: {row.get('pair_id')}",
        )
        _seal(
            stored_gate == str(match),
            f"W2 control gate_pass does not match recomputation: {row.get('pair_id')}",
        )
        recomputed.append(
            {
                "pair_id": row["pair_id"],
                "group": str(row.get("group", "")).strip(),
                "query_pdb": str(row.get("query_pdb", "")).strip(),
                "reference_pdb": str(row.get("reference_pdb", "")).strip(),
                "expected_primary_call": expected,
                "observed_call": observed,
                "recomputed_observed_call": recomputed_observed,
                "expected_match": match,
                "gate_pass": match,
                "primary_pocket_overlap": row.get(
                    "primary_pocket_overlap", ""
                ),
                "ca_rmsd_angstrom": row.get("ca_rmsd_angstrom", ""),
                "unresolved_reason": row.get("unresolved_reason", ""),
            }
        )
    failures = [r for r in recomputed if r["gate_pass"] == 0]
    n_pass = sum(r["gate_pass"] for r in recomputed)
    n_total = len(recomputed)
    panel_gate_pass = n_pass == n_total
    _seal(
        n_total == int(policy["controls_total"]),
        f"W2 control denominator mismatch: {n_total}",
    )
    _seal(
        n_pass == int(policy["controls_passed"]),
        f"W2 control pass-count mismatch: {n_pass}",
    )
    _seal(
        sorted(r["pair_id"] for r in failures)
        == sorted(policy["controls_failed_ids"]),
        "W2 control failure set mismatch",
    )
    _seal(
        panel_gate_pass == bool(policy["panel_gate_pass"]),
        "W2 control panel gate status mismatch",
    )
    panel = summary.get("control_panel")
    _seal(isinstance(panel, Mapping), "W2 summary missing control_panel")
    _seal(
        int(panel.get("control_pair_count", -1)) == n_total,
        "W2 control_panel count mismatch",
    )
    _seal(
        int(panel.get("n_gate_pass", -1)) == n_pass,
        "W2 control_panel n_gate_pass mismatch",
    )
    _seal(
        panel.get("panel_gate_pass") is panel_gate_pass,
        "W2 control_panel panel_gate_pass mismatch",
    )
    # Recompute group-level outcomes and cross-check summary.
    group_stats: dict[str, dict[str, Any]] = {}
    for row in recomputed:
        group = row["group"]
        if not group:
            continue
        bucket = group_stats.setdefault(
            group,
            {"n": 0, "successes": 0, "call_counts": {}},
        )
        bucket["n"] += 1
        bucket["successes"] += row["gate_pass"]
        bucket["call_counts"][row["observed_call"]] = (
            bucket["call_counts"].get(row["observed_call"], 0) + 1
        )
    summary_groups = panel.get("by_group")
    _seal(
        isinstance(summary_groups, Mapping),
        "W2 control_panel by_group missing",
    )
    for group, bucket in group_stats.items():
        stored = summary_groups.get(group)
        _seal(isinstance(stored, Mapping), f"W2 control group missing: {group}")
        _seal(
            int(stored.get("n", -1)) == bucket["n"],
            f"W2 control group n mismatch: {group}",
        )
        _seal(
            int(stored.get("successes", -1)) == bucket["successes"],
            f"W2 control group successes mismatch: {group}",
        )
        _seal(
            dict(sorted(stored.get("call_counts", {}).items()))
            == dict(sorted(bucket["call_counts"].items())),
            f"W2 control group call_counts mismatch: {group}",
        )
    # Cross-check summary control_rows against TSV rows where present.
    summary_rows = summary.get("control_rows")
    if isinstance(summary_rows, list):
        _seal(
            len(summary_rows) == n_total,
            "W2 summary control_rows count mismatch",
        )
        by_pair = {str(r.get("pair_id")): r for r in summary_rows}
        for row in controls:
            stored = by_pair.get(row["pair_id"])
            _seal(
                isinstance(stored, Mapping),
                f"W2 summary control row missing: {row['pair_id']}",
            )
            stored_gate_raw = stored.get("gate_pass")
            stored_gate_bool = (
                stored_gate_raw is True
                or str(stored_gate_raw).strip().lower() in ("1", "true")
            )
            _seal(
                str(stored.get("observed_call", "")).strip()
                == str(row.get("observed_call", "")).strip()
                and str(stored.get("expected_primary_call", "")).strip()
                == str(row.get("expected_primary_call", "")).strip()
                and stored_gate_bool
                == (str(row.get("gate_pass", "")).strip() == "1"),
                f"W2 summary/TSV control row mismatch: {row['pair_id']}",
            )
    return {
        "n_total": n_total,
        "n_pass": n_pass,
        "panel_gate_pass": panel_gate_pass,
        "failures": failures,
        "failure_ids": sorted(r["pair_id"] for r in failures),
        "by_group": group_stats,
        "rows": recomputed,
    }


def _control_call_from_metrics(row: Mapping[str, Any]) -> str:
    """Independently recompute a W2 control call from stored TSV metrics."""

    def optional_float(key: str) -> float | None:
        raw = str(row.get(key, "")).strip()
        if raw in ("", "NA", "None", "nan", "NaN"):
            return None
        try:
            value = float(raw)
        except ValueError:
            return None
        return value if math.isfinite(value) else None

    n_resolved = optional_float("n_resolved_ca_pairs")
    alignment = optional_float("alignment_fraction_resolved")
    rmsd = optional_float("ca_rmsd_angstrom")
    within_key = (
        "fraction_ca_within_5a"
        if row.get("fraction_ca_within_5a") is not None
        else "fraction_of_resolved_ca_pairs_within_5A"
    )
    within_5a = optional_float(within_key)
    overlap = optional_float("primary_pocket_overlap")
    if None in (n_resolved, alignment, rmsd, within_5a, overlap):
        _seal(
            str(row.get("observed_call", "")).strip() == "NO_DOMAIN_HIT",
            f"W2 control metrics missing without NO_DOMAIN_HIT: {row.get('pair_id')}",
        )
        return "NO_DOMAIN_HIT"
    domain_supported = (
        n_resolved >= 40
        and alignment >= 0.5
        and rmsd <= 4.0
        and within_5a >= 0.6
    )
    if domain_supported:
        if overlap >= 0.5:
            call = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        elif overlap >= 0.2:
            call = "PARTIAL_DOMAIN_POCKET_OVERLAP"
        else:
            call = "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    else:
        call = (
            "INDETERMINATE_WEAK_DOMAIN_POCKET"
            if overlap >= 0.5
            else "WEAK_DOMAIN_NO_POCKET_SUPPORT"
        )
    stored_domain_flag = str(row.get("domain_structurally_supported", "")).strip()
    if stored_domain_flag not in ("", "NA"):
        _seal(
            stored_domain_flag in ("1", "0")
            and (stored_domain_flag == "1") == domain_supported,
            f"W2 control domain_structurally_supported mismatch: {row.get('pair_id')}",
        )
    return call


def _verify_pocket_rows(
    cases: Sequence[Mapping[str, str]],
    hits: Sequence[Mapping[str, str]],
    clusters: Sequence[Mapping[str, str]],
    summary: Mapping[str, Any],
    policy: Mapping[str, Any],
) -> dict[str, Any]:
    _seal(len(cases) > 0, "W2 cases TSV is empty")
    _seal(len(hits) > 0, "W2 hits TSV is empty")
    case_ids = [str(row.get("pdb_id", "")).strip() for row in cases]
    _seal(len(case_ids) == len(set(case_ids)), "W2 case pdb_id duplicated")
    hit_keys = [
        (
            str(row.get("pdb_id", "")).strip(),
            str(row.get("frozen_row_index", "")).strip(),
        )
        for row in hits
    ]
    _seal(len(hit_keys) == len(set(hit_keys)), "W2 hit key duplicated")
    frozen_rows = {
        str(row.get("frozen_row_index", "")).strip() for row in hits
    }
    _seal(len(frozen_rows) > 0, "W2 frozen row set empty")

    recomputed_hit_calls: list[str] = []
    hit_call_counts: dict[str, int] = {}
    for row in hits:
        stored_call = str(row.get("call", "")).strip()
        recomputed_call = _hit_call_from_metrics(row)
        # The frozen W2 logic treats a case with no domain hit specially; its
        # call is encoded directly in metrics, but never trust the TSV label.
        _seal(
            stored_call == recomputed_call,
            (
                f"W2 hit call tampered at {row.get('pdb_id')}:"
                f"{row.get('frozen_row_index')} stored={stored_call} "
                f"recomputed={recomputed_call}"
            ),
        )
        recomputed_hit_calls.append(recomputed_call)
        hit_call_counts[recomputed_call] = (
            hit_call_counts.get(recomputed_call, 0) + 1
        )
    expected_hit_calls = dict(policy["hit_calls"])
    for key in sorted(set(expected_hit_calls) | set(hit_call_counts)):
        _seal(
            int(expected_hit_calls.get(key, 0))
            == int(hit_call_counts.get(key, 0)),
            f"W2 recomputed hit call count mismatch for {key}",
        )
    _seal(
        len(hits) == int(policy["hits_total"]),
        f"W2 hit total mismatch: {len(hits)}",
    )
    _seal(
        len(frozen_rows) == int(policy["frozen_rows_total"]),
        f"W2 frozen row total mismatch: {len(frozen_rows)}",
    )
    # Recompute case calls and counts from hits.
    hits_by_case: dict[str, list[Mapping[str, str]]] = {}
    for row in hits:
        hits_by_case.setdefault(str(row["pdb_id"]).strip(), []).append(row)
    recomputed_cases: dict[str, dict[str, Any]] = {}
    for row in cases:
        pdb_id = str(row["pdb_id"]).strip()
        case_hits = hits_by_case.get(pdb_id, [])
        calls = [str(h.get("call", "")).strip() for h in case_hits]
        recomputed_call = _case_call_from_hits(calls)
        stored_call = str(row.get("case_call", "")).strip()
        _seal(
            stored_call == recomputed_call,
            f"W2 case call tampered at {pdb_id}: {stored_call} != {recomputed_call}",
        )
        _seal(
            _int_value(row.get("n_hit_instances", 0)) == len(case_hits),
            f"W2 case hit count tampered at {pdb_id}",
        )
        recomputed_cases[pdb_id] = {
            "pdb_id": pdb_id,
            "case_call": recomputed_call,
            "n_hit_instances": len(case_hits),
            "primary_representative": str(
                row.get("primary_representative", "")
            ).strip(),
            "primary_cluster_loses_all_members": _int_value(
                row.get("primary_cluster_loses_all_members", 0)
            ),
            "calls": calls,
        }
    case_call_counts: dict[str, int] = {}
    for item in recomputed_cases.values():
        call = item["case_call"]
        case_call_counts[call] = case_call_counts.get(call, 0) + 1
    expected_case_calls = dict(policy["case_calls"])
    for key in sorted(set(expected_case_calls) | set(case_call_counts)):
        _seal(
            int(expected_case_calls.get(key, 0))
            == int(case_call_counts.get(key, 0)),
            f"W2 recomputed case call count mismatch for {key}",
        )
    _seal(
        len(cases) == int(policy["cases_total"]),
        f"W2 case total mismatch: {len(cases)}",
    )
    # Recompute case-level password fields in summary if present.
    hit_stats = summary.get("primary_hit_statistics", {})
    case_stats = summary.get("primary_case_statistics", {})
    _seal(isinstance(hit_stats, Mapping), "W2 summary primary_hit_statistics missing")
    _seal(isinstance(case_stats, Mapping), "W2 summary primary_case_statistics missing")
    summary_hit_raw = hit_stats.get("raw_counts")
    if summary_hit_raw is not None:
        _seal(
            dict(sorted((str(k), int(v)) for k, v in summary_hit_raw.items()))
            == dict(sorted((str(k), int(v)) for k, v in hit_call_counts.items())),
            "W2 summary hit raw_counts mismatch",
        )
    summary_case_raw = case_stats.get("raw_counts")
    if summary_case_raw is not None:
        keys = set(map(str, summary_case_raw)) | set(case_call_counts)
        _seal(
            all(
                int(summary_case_raw.get(key, 0))
                == int(case_call_counts.get(key, 0))
                for key in keys
            ),
            "W2 summary case raw_counts mismatch",
        )
    # Cluster-impact accounting: recompute from cases/TSV rows.
    # Every review case belongs to an affected primary cluster (W2's 53
    # affected clusters are the complete set of primary clusters in the
    # 97-case review scope), not only clusters with a supported call.
    affected_pdbs = sorted(recomputed_cases)
    losing_pdbs = sorted(
        pdb_id
        for pdb_id, item in recomputed_cases.items()
        if item["primary_cluster_loses_all_members"] == 1
    )
    supported_pdbs = sorted(
        pdb_id
        for pdb_id, item in recomputed_cases.items()
        if item["case_call"] == "SUPPORTED_OVERLAP"
    )
    affected_reps = {
        str(recomputed_cases[pdb_id]["primary_representative"]).strip()
        for pdb_id in affected_pdbs
    }
    losing_reps = {
        str(recomputed_cases[pdb_id]["primary_representative"]).strip()
        for pdb_id in losing_pdbs
    }
    supported_reps = {
        str(recomputed_cases[pdb_id]["primary_representative"]).strip()
        for pdb_id in supported_pdbs
    }
    cluster_impact = summary.get("cluster_impact", {})
    _seal(isinstance(cluster_impact, Mapping), "W2 summary cluster_impact missing")
    _seal(
        len(affected_reps) == int(policy["affected_clusters"]),
        f"W2 affected cluster count mismatch: {len(affected_reps)}",
    )
    _seal(
        len(losing_reps) == int(policy["losing_clusters"]),
        f"W2 losing cluster count mismatch: {len(losing_reps)}",
    )
    _seal(
        len(supported_reps) == int(policy["supported_clusters"]),
        f"W2 supported cluster count mismatch: {len(supported_reps)}",
    )
    for key, expected in (
        ("n_affected_primary_clusters", int(policy["affected_clusters"])),
        ("n_losing_all_members_clusters", int(policy["losing_clusters"])),
        ("n_clusters_with_any_supported_case", int(policy["supported_clusters"])),
    ):
        _seal(
            int(cluster_impact.get(key, -1)) == expected,
            f"W2 summary cluster_impact {key} mismatch",
        )
    # Verify cluster TSV, if present, against recomputed clusters.
    if clusters:
        cluster_reps = {
            str(row.get("primary_representative", "")).strip()
            for row in clusters
        }
        _seal(
            len(cluster_reps) == len(clusters),
            "W2 cluster primary_representative duplicated",
        )
        _seal(
            cluster_reps == affected_reps,
            "W2 cluster TSV membership does not match recomputed affected cluster set",
        )
        cases_by_rep: dict[str, list[dict[str, Any]]] = {}
        for item in recomputed_cases.values():
            cases_by_rep.setdefault(item["primary_representative"], []).append(item)
        stored_losing = 0
        stored_supported = 0
        for row in clusters:
            rep = str(row.get("primary_representative", "")).strip()
            rep_cases = cases_by_rep.get(rep, [])
            member_ids = sorted(str(x["pdb_id"]) for x in rep_cases)
            call_counts = {
                key: sum(1 for x in rep_cases if x["case_call"] == key)
                for key in (
                    "SUPPORTED_OVERLAP",
                    "INDETERMINATE_OVERLAP",
                    "UNRESOLVED",
                    "NONCONTACT_CHAIN_ONLY",
                    "EVALUATED_NO_SUPPORTED_OVERLAP",
                )
            }
            _seal(
                _int_value(row.get("n_review_members", -1)) == len(member_ids)
                and str(row.get("review_member_pdb_ids", "")).strip()
                == ",".join(member_ids),
                f"W2 cluster review members mismatch: {rep}",
            )
            _seal(
                _int_value(row.get("n_primary_cluster_members", 0)) >= len(member_ids) > 0,
                f"W2 cluster primary member count mismatch: {rep}",
            )
            for field, call in (
                ("n_supported_cases", "SUPPORTED_OVERLAP"),
                ("n_indeterminate_cases", "INDETERMINATE_OVERLAP"),
                ("n_unresolved_cases", "UNRESOLVED"),
                ("n_noncontact_only_cases", "NONCONTACT_CHAIN_ONLY"),
                ("n_evaluated_no_supported_cases", "EVALUATED_NO_SUPPORTED_OVERLAP"),
            ):
                _seal(
                    _int_value(row.get(field, -1)) == call_counts[call],
                    f"W2 cluster {field} mismatch: {rep}",
                )
            _seal(
                _int_value(row.get("any_supported_case", -1))
                == int(call_counts["SUPPORTED_OVERLAP"] > 0)
                and _int_value(row.get("any_indeterminate_case", -1))
                == int(call_counts["INDETERMINATE_OVERLAP"] > 0)
                and _int_value(row.get("any_unresolved_case", -1))
                == int(call_counts["UNRESOLVED"] > 0)
                and _int_value(row.get("any_evaluated_no_supported_case", -1))
                == int(call_counts["EVALUATED_NO_SUPPORTED_OVERLAP"] > 0),
                f"W2 cluster any_* flags mismatch: {rep}",
            )
            _seal(
                _int_value(row.get("all_cases_noncontact_only", -1))
                == int(
                    call_counts["NONCONTACT_CHAIN_ONLY"] == len(member_ids) > 0
                ),
                f"W2 cluster all_cases_noncontact_only mismatch: {rep}",
            )
            _seal(
                _int_value(row.get("all_cases_resolved_no_supported", -1))
                == int(
                    call_counts["SUPPORTED_OVERLAP"] == 0
                    and call_counts["INDETERMINATE_OVERLAP"] == 0
                    and call_counts["UNRESOLVED"] == 0
                    and len(member_ids) > 0
                ),
                f"W2 cluster all_cases_resolved_no_supported mismatch: {rep}",
            )
            stored_losing += _int_value(row.get("primary_cluster_loses_all_members", 0))
            stored_supported += _int_value(row.get("any_supported_case", 0))
        _seal(
            stored_losing == len(losing_reps),
            "W2 cluster TSV losing-all-members count mismatch",
        )
        _seal(
            stored_supported == len(supported_reps),
            "W2 cluster TSV supported-cluster count mismatch",
        )
    output_hashes = summary.get("output_hashes")
    if isinstance(output_hashes, Mapping):
        for name in (
            "pocket_controls.tsv",
            "pocket_cases.tsv",
            "pocket_hits.tsv",
            "pocket_clusters.tsv",
        ):
            _seal(
                name in output_hashes,
                f"W2 summary output_hashes missing {name}",
            )
    return {
        "hits_total": len(hits),
        "frozen_rows_total": len(frozen_rows),
        "cases_total": len(cases),
        "hit_call_counts": dict(sorted(hit_call_counts.items())),
        "case_call_counts": dict(sorted(case_call_counts.items())),
        "affected_clusters": len(affected_reps),
        "losing_clusters": len(losing_reps),
        "supported_clusters": len(supported_reps),
        "affected_cluster_reps": sorted(affected_reps),
        "losing_cluster_reps": sorted(losing_reps),
        "supported_cluster_reps": sorted(supported_reps),
        "recomputed_case_calls": recomputed_cases,
    }


def audit_w2_evidence(
    bundle: Mapping[str, Any],
    policy: Mapping[str, Any] = DEFAULT_POLICY,
) -> dict[str, Any]:
    """Verify file hashes, W2 identity and recompute controls/pockets."""

    files = bundle.get("files")
    _seal(isinstance(files, Mapping), "W2 bundle files missing")
    expected_hashes = policy.get("w2_expected_hashes") or {}
    for filename in _W2_REQUIRED_FILES:
        item = files.get(filename)
        if not isinstance(item, Mapping):
            # Policy may omit optional pre-registration files in synthetic
            # tests; core five are always required.
            if filename in (
                "pocket_audit_summary.json",
                "pocket_controls.tsv",
                "pocket_cases.tsv",
                "pocket_hits.tsv",
                "pocket_clusters.tsv",
            ):
                raise ApprovalGateError(f"W2 required file missing in bundle: {filename}")
            continue
        if filename in expected_hashes:
            _seal(
                item.get("sha256") == expected_hashes[filename],
                f"W2 file SHA-256 tampered: {filename}",
            )
    if policy.get("w2_commit"):
        _seal(
            bundle.get("source_kind") == "git_object"
            and bundle.get("source_commit") == policy["w2_commit"],
            "W2 evidence is not from the trusted git commit",
        )
    summary = bundle.get("summary")
    _seal(isinstance(summary, Mapping), "W2 summary missing")
    controls = bundle.get("controls")
    cases = bundle.get("cases")
    hits = bundle.get("hits")
    clusters = bundle.get("clusters")
    _seal(isinstance(controls, list), "W2 controls rows missing")
    _seal(isinstance(cases, list), "W2 cases rows missing")
    _seal(isinstance(hits, list), "W2 hits rows missing")
    _seal(isinstance(clusters, list), "W2 clusters rows missing")
    # Summary output_hashes must agree with the actual TSV file bytes.
    output_hashes = summary.get("output_hashes")
    _seal(isinstance(output_hashes, Mapping), "W2 summary output_hashes missing")
    for name in (
        "pocket_controls.tsv",
        "pocket_cases.tsv",
        "pocket_hits.tsv",
        "pocket_clusters.tsv",
    ):
        item = files.get(name)
        _seal(isinstance(item, Mapping), f"W2 TSV missing from bundle: {name}")
        _seal(
            output_hashes.get(name) == item.get("sha256"),
            f"W2 summary output_hashes mismatch for {name}",
        )
    pre_reg = summary.get("pre_registration")
    _seal(isinstance(pre_reg, Mapping), "W2 summary pre_registration missing")
    _seal(
        pre_reg.get("protocol_sha256") == policy["protocol_sha256"],
        "W2 pre_registration protocol SHA-256 mismatch",
    )
    prereg_files = files.get("pre_registration.json")
    if isinstance(prereg_files, Mapping):
        prereg_payload = json.loads(prereg_files["payload"])
        _seal(
            prereg_payload.get("protocol", {}).get("sha256")
            == policy["protocol_sha256"],
            "W2 pre_registration.json protocol SHA-256 mismatch",
        )
        amend_files = files.get("pre_registration_amendment_1.json")
        if isinstance(amend_files, Mapping):
            amend_payload = json.loads(amend_files["payload"])
            _seal(
                amend_payload.get("original_pre_registration_sha256")
                == prereg_files.get("sha256"),
                "W2 pre_registration amendment original hash mismatch",
            )
    control_result = _verify_control_rows(controls, summary, policy)
    pocket_result = _verify_pocket_rows(cases, hits, clusters, summary, policy)
    controls_pass = bool(control_result["panel_gate_pass"])
    _seal(
        controls_pass == bool(policy.get("panel_gate_pass")),
        "recomputed controls_pass contradicts policy",
    )
    # If controls are required to pass for authorization, this is a normal
    # gate failure, recorded honestly rather than hidden or tuned away.
    return {
        "w2_source": bundle.get("source"),
        "w2_commit": bundle.get("source_commit"),
        "w2_bundle_sha256": bundle.get("bundle_sha256"),
        "file_hashes": {
            name: files[name]["sha256"]
            for name in sorted(files)
            if isinstance(files.get(name), Mapping)
        },
        "summary_protocol_sha256": pre_reg.get("protocol_sha256"),
        "controls": control_result,
        "pockets": pocket_result,
        "controls_pass": controls_pass,
        "pocket_verification_pass": True,
        "schema_valid": True,
        "failure_reason": (
            None
            if controls_pass
            else "W2_CONTROLS_FAILED_P_02_P_03"
        ),
    }


def _valid_iso8601_utc(value: Any) -> bool:
    text = str(value or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", text):
        return False
    try:
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
        return True
    except ValueError:
        return False


def verify_central_approval_bundle(
    target_ids: Sequence[str],
    w2_bundle: Mapping[str, Any],
    *,
    policy: Mapping[str, Any] = DEFAULT_POLICY,
    central_approval_path: str | Path | None = None,
    trusted_central_approval_sha256: str | None = None,
    ledger_path: str | Path | None = None,
    consume_approval: bool = False,
) -> dict[str, Any]:
    """Fail-closed central approval verifier.

    Raises ApprovalGateError (a RuntimeError) for missing/booleans-only/tampered/
    mismatched/replayed central evidence or failed W2 controls. Returns a
    structured positive audit result only when every cross-check succeeds.
    """

    ids = [_canonical_pdb(item) for item in target_ids]
    _seal(len(ids) > 0, "central approval target set is empty")
    _seal(all(ids), "central approval target set has empty ID")
    _seal(len(ids) == len(set(ids)), "central approval target set has duplicates")
    target_digest = canonical_ids_digest(ids)
    _seal(
        target_digest == policy["target_set_sha256"],
        "target set digest does not match trusted target_set_sha256",
    )
    w2_result = audit_w2_evidence(w2_bundle, policy)
    if policy.get("require_controls_pass_for_authorization", True):
        _seal(
            w2_result["controls_pass"] is True,
            "central approval blocked: W2 controls did not pass",
        )
    _seal(
        central_approval_path is not None,
        "central approval evidence is absent (booleans-only cannot substitute)",
    )
    approval_file = Path(central_approval_path)
    _seal(approval_file.is_file(), "central approval evidence file missing")
    raw = approval_file.read_bytes()
    actual_approval_sha = sha256_bytes(raw)
    if policy.get("require_central_anchor", True):
        _seal(
            bool(trusted_central_approval_sha256)
            and trusted_central_approval_sha256
            == actual_approval_sha,
            "central approval trusted SHA-256 anchor missing or mismatched",
        )
    try:
        approval = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ApprovalGateError("central approval evidence is not valid JSON") from exc
    _seal(isinstance(approval, dict), "central approval evidence must be a JSON object")
    _seal(
        approval.get("schema_id")
        == "betelgeuze.step11_stage2_5_1.w3_central_approval/1.0.0",
        "central approval schema_id mismatch",
    )
    _seal(
        approval.get("approval_source")
        == "CENTRAL_INDEPENDENT_REVIEW",
        "central approval_source must be CENTRAL_INDEPENDENT_REVIEW",
    )
    _seal(
        approval.get("protocol_sha256") == policy["protocol_sha256"],
        "central approval protocol SHA-256 mismatch",
    )
    _seal(
        approval.get("target_set_sha256") == target_digest,
        "central approval target-set SHA-256 mismatch",
    )
    _seal(
        approval.get("w2_evidence_bundle_sha256") == w2_bundle.get("bundle_sha256"),
        "central approval W2 bundle SHA-256 mismatch",
    )
    _seal(
        approval.get("w2_commit") == bundle_commit_expectation(w2_bundle, policy),
        "central approval W2 commit mismatch",
    )
    for key in (
        "controls_pass",
        "pocket_verification_pass",
        "central_approval_received",
        "new_criterion_application_authorized",
    ):
        _seal(
            approval.get(key) is True,
            f"central approval field is not true: {key}",
        )
    _seal(
        approval.get("non_sealing") is True
        and approval.get("training_authorized") is False
        and approval.get("sealing_authorized") is False,
        "central approval must be non-sealing and never authorize training/sealing",
    )
    _seal(
        approval.get("approval_id")
        and isinstance(approval.get("approval_id"), str)
        and approval.get("nonce")
        and isinstance(approval.get("nonce"), str),
        "central approval must carry nonempty approval_id and nonce",
    )
    _seal(
        _valid_iso8601_utc(approval.get("issued_at_utc")),
        "central approval issued_at_utc is invalid",
    )
    _seal(
        str(approval.get("scope", "")).strip() != "",
        "central approval scope is empty",
    )
    # One-time-use ledger: approval_id and nonce cannot be replayed.
    approval_id = str(approval["approval_id"])
    nonce = str(approval["nonce"])
    if ledger_path is not None:
        ledger_file = Path(ledger_path)
        entries: list[dict[str, Any]] = []
        if ledger_file.is_file():
            loaded = read_json(ledger_file)
            _seal(isinstance(loaded, list), "approval ledger must be a JSON list")
            entries = list(loaded)
        for entry in entries:
            _seal(
                isinstance(entry, Mapping),
                "approval ledger entry is not an object",
            )
            _seal(
                entry.get("approval_id") != approval_id
                and entry.get("nonce") != nonce,
                "central approval replay detected in ledger",
            )
        if consume_approval:
            entries.append(
                {
                    "approval_id": approval_id,
                    "nonce": nonce,
                    "consumed_at_utc": utc_now(),
                    "central_approval_sha256": actual_approval_sha,
                    "target_set_sha256": target_digest,
                    "protocol_sha256": policy["protocol_sha256"],
                }
            )
            write_json_atomic(ledger_file, entries)
    elif consume_approval:
        raise ApprovalGateError("consume_approval requires a ledger_path")
    return {
        "status": "READY_FOR_CENTRAL_APPROVED_NEW_CRITERION_APPLICATION",
        "new_criterion_application_authorized": True,
        "central_approval_received": True,
        "central_approval_sha256": actual_approval_sha,
        "central_approval_trusted_anchor_match": True,
        "approval_id": approval_id,
        "nonce": nonce,
        "target_set_sha256": target_digest,
        "protocol_sha256": policy["protocol_sha256"],
        "w2_bundle_sha256": w2_bundle.get("bundle_sha256"),
        "w2_controls": {
            "n_total": w2_result["controls"]["n_total"],
            "n_pass": w2_result["controls"]["n_pass"],
            "failures": w2_result["controls"]["failure_ids"],
        },
        "w2_pockets": {
            "cases_total": w2_result["pockets"]["cases_total"],
            "hits_total": w2_result["pockets"]["hits_total"],
            "affected_clusters": w2_result["pockets"]["affected_clusters"],
            "losing_clusters": w2_result["pockets"]["losing_clusters"],
        },
        "non_sealing": True,
        "training_authorized": False,
        "sealing_authorized": False,
        "consumed_in_ledger": bool(ledger_path is not None and consume_approval),
    }


def bundle_commit_expectation(
    w2_bundle: Mapping[str, Any], policy: Mapping[str, Any]
) -> Any:
    return policy.get("w2_commit") if policy.get("w2_commit") else w2_bundle.get("source_commit")


def evaluate_central_approval_gate(
    target_ids: Sequence[str],
    w2_bundle: Mapping[str, Any],
    *,
    policy: Mapping[str, Any] = DEFAULT_POLICY,
    central_approval_path: str | Path | None = None,
    trusted_central_approval_sha256: str | None = None,
    ledger_path: str | Path | None = None,
) -> dict[str, Any]:
    """Non-raising reporting wrapper for the production audit."""

    try:
        result = verify_central_approval_bundle(
            target_ids,
            w2_bundle,
            policy=policy,
            central_approval_path=central_approval_path,
            trusted_central_approval_sha256=trusted_central_approval_sha256,
            ledger_path=ledger_path,
            consume_approval=False,
        )
        return {
            "status": result["status"],
            "new_criterion_application_authorized": True,
            "central_approval_received": True,
            "central_approval_verified": result,
            "blocked_reason": None,
        }
    except ApprovalGateError as exc:
        return {
            "status": "BLOCKED_CENTRAL_APPROVAL_OR_W2_CONTROLS_GATE",
            "new_criterion_application_authorized": False,
            "central_approval_received": False,
            "central_approval_verified": None,
            "blocked_reason": str(exc),
        }


# ---------------------------------------------------------------------------
# P1: prior inputs, 293 official mmCIF acquisition and frozen structural/PB
# ---------------------------------------------------------------------------


_LOADED_MODULES: dict[str, Any] = {}


def _load_module(path: str | Path, name: str) -> Any:
    if name in _LOADED_MODULES:
        return _LOADED_MODULES[name]
    target = Path(path)
    require(target.is_file(), f"module missing: {target}")
    spec = importlib.util.spec_from_file_location(name, target)
    require(spec is not None and spec.loader is not None, f"cannot load module: {target}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    _LOADED_MODULES[name] = module
    return module


def _prior_w3_module() -> Any:
    return _load_module(
        _MODULE_DIR / "step11_stage2_5_w3_early_candidates.py",
        "step11_stage2_5_1_prior_w3_lib",
    )


def _verify_prior_inputs() -> dict[str, Any]:
    require(_PRIOR_W3_EVIDENCE.is_file(), f"prior W3 evidence missing: {_PRIOR_W3_EVIDENCE}")
    require(_PRIOR_W3_ROSTER.is_file(), f"prior W3 roster missing: {_PRIOR_W3_ROSTER}")
    require(
        sha256_file(_PRIOR_W3_EVIDENCE) == _PRIOR_W3_JSON_SHA256,
        "prior W3 evidence SHA-256 changed",
    )
    require(
        sha256_file(_PRIOR_W3_ROSTER) == _PRIOR_W3_ROSTER_SHA256,
        "prior W3 roster SHA-256 changed",
    )
    evidence = read_json(_PRIOR_W3_EVIDENCE)
    require(
        evidence.get("protocol_reference", {}).get("protocol_v2_2_sha256")
        == _PROTOCOL_V2_2_SHA256,
        "prior W3 protocol SHA mismatch",
    )
    require(
        evidence.get("roster", {}).get("roster_sha256") == _ROSTER_293_SHA256,
        "prior W3 roster digest mismatch",
    )
    roster = _read_roster_tsv(_PRIOR_W3_ROSTER)
    ids = [row["pdb_id"] for row in roster]
    require(len(ids) == 293 and len(set(ids)) == 293, "prior roster TSV is not 293 unique IDs")
    require(canonical_ids_digest(ids) == _ROSTER_293_SHA256, "roster TSV canonical digest mismatch")
    return {"evidence": evidence, "roster_rows": roster, "roster_ids": ids}


def _read_roster_tsv(path: Path) -> list[dict[str, str]]:
    rows = _read_tsv_text(path)
    require(len(rows) == 293, f"expected 293 roster rows, got {len(rows)}")
    for row in rows:
        require(
            _canonical_pdb(row.get("pdb_id")) == str(row.get("pdb_id", "")).strip(),
            "non-canonical roster PDB id",
        )
    return rows


def _w3_252_module() -> Any:
    require(
        _W3_252_MODULE_PATH.is_file(),
        f"Stage 2.5.2 W3 helper module missing: {_W3_252_MODULE_PATH}",
    )
    return _load_module(_W3_252_MODULE_PATH, "step11_stage2_5_2_w3_audit")


def _strict_flag_value(value: Any, label: str) -> bool:
    """Require an explicit boolean (or exact TSV true/false spelling).

    Missing values, None, numeric 0/1, empty strings and arbitrary truthy
    values are rejected.  This is deliberately stricter than bool(value) so a
    missing diagnostic flag can never silently pass the prior_clear filter.
    """

    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "false":
            return False
        if lowered == "true":
            return True
    raise ApprovalGateError(f"missing/malformed explicit flag: {label}")


def _prior_clear_flags(
    prior_row: Mapping[str, Any], roster_row: Mapping[str, Any], pdb_id: str
) -> dict[str, bool]:
    keys = (
        "diagnostic_sequence_exclusion",
        "diagnostic_short_hold",
        "diagnostic_ligand_exclusion",
    )
    flags: dict[str, bool] = {}
    for key in keys:
        prior_value = _strict_flag_value(
            prior_row.get(key), f"prior_evidence:{pdb_id}:{key}"
        )
        roster_value = _strict_flag_value(
            roster_row.get(key), f"prior_roster_tsv:{pdb_id}:{key}"
        )
        if prior_value is not roster_value:
            raise ApprovalGateError(
                f"prior flag source mismatch for {pdb_id}:{key} "
                f"(evidence={prior_value}, roster_tsv={roster_value})"
            )
        flags[key] = prior_value
    return flags


def _validate_prior_clear_ledger(
    prior_evidence: Mapping[str, Any], roster_rows: Sequence[Mapping[str, Any]]
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, bool]]]:
    """Validate 293-ID ledger and exact 3-flag prior_clear inputs."""

    roster_ids = [str(row.get("pdb_id", "")) for row in roster_rows]
    if len(roster_ids) != 293 or len(set(roster_ids)) != 293:
        raise ApprovalGateError("prior roster ledger is not 293 unique IDs")
    roster_by_id = {str(row["pdb_id"]): row for row in roster_rows}
    raw_candidates = prior_evidence.get("candidate_results")
    if not isinstance(raw_candidates, list) or len(raw_candidates) != 293:
        raise ApprovalGateError(
            "prior evidence candidate_results ledger is missing or not 293 rows"
        )
    candidate_ids = [str(row.get("pdb_id", "")) for row in raw_candidates]
    if len(set(candidate_ids)) != 293 or len(candidate_ids) != 293:
        raise ApprovalGateError(
            "prior evidence candidate_results contains duplicate or missing IDs"
        )
    if set(candidate_ids) != set(roster_ids):
        raise ApprovalGateError(
            "prior evidence candidate_results IDs do not match the 293 roster ledger"
        )
    rows_by_id: dict[str, dict[str, Any]] = {}
    flags_by_id: dict[str, dict[str, bool]] = {}
    for raw in raw_candidates:
        pdb_id = str(raw.get("pdb_id", ""))
        if pdb_id not in roster_by_id or pdb_id in rows_by_id:
            raise ApprovalGateError(f"prior ledger duplicate/unknown ID: {pdb_id}")
        rows_by_id[pdb_id] = dict(raw)
        flags_by_id[pdb_id] = _prior_clear_flags(raw, roster_by_id[pdb_id], pdb_id)
    if set(rows_by_id) != set(roster_ids):
        raise ApprovalGateError("prior ledger IDs do not match the roster set")
    return rows_by_id, flags_by_id


def _context_for_p1() -> tuple[Any, dict[str, Any], dict[str, dict[str, Any]]]:
    prior = _prior_w3_module()
    paths = prior.EnginePaths()
    prior.verify_inputs(paths)
    context = prior._load_candidate_universe(paths)
    entries = prior._entries_by_pdb(context["metadata"])
    roster = list(context["roster"])
    require(len(roster) == 293 and len(set(roster)) == 293, "context roster not 293")
    require(canonical_ids_digest(roster) == _ROSTER_293_SHA256, "context roster digest mismatch")
    return prior, context, entries


def _download_coordinate(
    pdb_id: str,
    *,
    cif_dir: Path,
    manifest_entries: Mapping[str, Any] | None = None,
    attempts_limit: int = 4,
    timeout_sec: int = 90,
    delay_after_sec: float = 0.25,
) -> dict[str, Any]:
    """Download one public RCSB candidate mmCIF and verify gzip + SHA-256."""

    import requests  # local import keeps module import zero-network

    pdb_id = _canonical_pdb(pdb_id)
    url = _RCSB_URL_TEMPLATE.format(pdb_id=pdb_id)
    target = cif_dir / f"{pdb_id}.cif.gz"
    prior = dict((manifest_entries or {}).get(pdb_id) or {})
    if target.is_file() and prior.get("sha256_gz"):
        payload = target.read_bytes()
        if _gzip_valid(payload) and sha256_bytes(payload) == prior["sha256_gz"]:
            reused = dict(prior)
            reused.update(
                {
                    "pdb_id": pdb_id,
                    "status": "cached_verified",
                    "cache_path": str(target),
                    "reused": True,
                    "downloaded": False,
                    "error": None,
                }
            )
            return reused
    last_error = None
    last_status: int | None = None
    attempts = 0
    t0 = time.time()
    for attempt in range(1, attempts_limit + 1):
        attempts = attempt
        try:
            response = requests.get(
                url,
                headers=_HTTP_HEADERS,
                timeout=timeout_sec,
                stream=True,
            )
            last_status = int(response.status_code)
            if last_status == 200:
                content = response.content
                if not _gzip_valid(content):
                    raise RuntimeError("gzip_integrity_verification_failed")
                digest = sha256_bytes(content)
                decompressed = gzip.decompress(content)
                temp = target.with_name(target.name + f".tmp.{os.getpid()}.{threading.get_ident()}")
                temp.write_bytes(content)
                os.replace(temp, target)
                time.sleep(delay_after_sec)
                return {
                    "pdb_id": pdb_id,
                    "url": url,
                    "status": "downloaded",
                    "cache_path": str(target),
                    "sha256_gz": digest,
                    "sha256_cif": sha256_bytes(decompressed),
                    "bytes_gz": len(content),
                    "bytes_cif": len(decompressed),
                    "http_status": last_status,
                    "attempts": attempts,
                    "reused": False,
                    "downloaded": True,
                    "etag": response.headers.get("ETag"),
                    "last_modified": response.headers.get("Last-Modified"),
                    "content_type": response.headers.get("Content-Type"),
                    "fetched_at_utc": utc_now(),
                    "elapsed_sec": round(time.time() - t0, 3),
                    "error": None,
                }
            last_error = f"HTTP_{last_status}"
            if last_status in (400, 401, 403, 404, 410):
                break
        except Exception as exc:
            last_error = f"{type(exc).__name__}:{str(exc)[:220]}"
        if attempt < attempts_limit:
            time.sleep(min(20.0, 0.8 * (2 ** (attempt - 1))))
    return {
        "pdb_id": pdb_id,
        "url": url,
        "status": "download_failed",
        "cache_path": str(target),
        "sha256_gz": None,
        "sha256_cif": None,
        "bytes_gz": 0,
        "bytes_cif": 0,
        "http_status": last_status,
        "attempts": attempts,
        "reused": False,
        "downloaded": False,
        "fetched_at_utc": utc_now(),
        "elapsed_sec": round(time.time() - t0, 3),
        "error": last_error or "unknown_download_error",
    }


def download_candidates(
    roster_rows: Sequence[Mapping[str, str]],
    *,
    work_root: Path,
    http_workers: int = _MAX_HTTP_WORKERS,
) -> dict[str, Any]:
    """Acquire all 293 official public mmCIF files with provenance ledger."""

    http_workers = max(1, min(int(http_workers), _MAX_HTTP_WORKERS))
    cif_dir = work_root / "mmcif"
    cif_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = work_root / "download_manifest.json"
    old_manifest = (
        read_json(manifest_path) if manifest_path.is_file() else {"files": {}}
    )
    manifest_entries = old_manifest.get("files", {})
    lock = threading.Lock()
    results: dict[str, dict[str, Any]] = {}
    started = utc_now()
    with ThreadPoolExecutor(max_workers=http_workers) as pool:
        futures = {
            pool.submit(
                _download_coordinate,
                row["pdb_id"],
                cif_dir=cif_dir,
                manifest_entries=manifest_entries,
            ): row["pdb_id"]
            for row in roster_rows
        }
        for future in as_completed(futures):
            pdb_id = futures[future]
            try:
                entry = future.result()
            except Exception as exc:
                entry = {
                    "pdb_id": pdb_id,
                    "url": _RCSB_URL_TEMPLATE.format(pdb_id=pdb_id),
                    "status": "download_failed",
                    "cache_path": str(cif_dir / f"{pdb_id}.cif.gz"),
                    "sha256_gz": None,
                    "bytes_gz": 0,
                    "attempts": 0,
                    "http_status": None,
                    "error": f"{type(exc).__name__}:{str(exc)[:220]}",
                }
            with lock:
                results[pdb_id] = entry
                manifest_entries[pdb_id] = entry
                write_json_atomic(
                    manifest_path,
                    {
                        "schema_id": "betelgeuze.step11_stage2_5_1.w3_download_manifest/1.0.0",
                        "source": "RCSB PDB public HTTPS",
                        "url_template": _RCSB_URL_TEMPLATE,
                        "started_at_utc": started,
                        "updated_at_utc": utc_now(),
                        "n_candidates": len(roster_rows),
                        "files": dict(sorted(manifest_entries.items())),
                    },
                )
    present = [r for r in results.values() if r.get("status") in ("downloaded", "cached_verified")]
    failed = [r for r in results.values() if r.get("status") == "download_failed"]
    all_rows = []
    for row in roster_rows:
        pid = row["pdb_id"]
        entry = results.get(pid) or manifest_entries.get(pid) or {}
        if entry.get("status") not in ("downloaded", "cached_verified") or not entry.get("sha256_gz"):
            failed.append(entry)
        all_rows.append(entry)
    return {
        "manifest_path": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "cif_dir": str(cif_dir),
        "started_at_utc": started,
        "completed_at_utc": utc_now(),
        "http_workers": http_workers,
        "n_requested": len(roster_rows),
        "n_present": len(present),
        "n_failed": len(failed),
        "total_bytes_gz": sum(int(r.get("bytes_gz") or 0) for r in present),
        "files": {row["pdb_id"]: results[row["pdb_id"]] for row in roster_rows},
        "source": "RCSB PDB public HTTPS",
        "url_template": _RCSB_URL_TEMPLATE,
        "rate_limit_note": "at most 2 HTTP workers with a 0.25s inter-response delay; retries with exponential backoff; no private upload",
    }


def _structural_pb_worker(item: Mapping[str, Any]) -> dict[str, Any]:
    """Worker process: SHA verify coordinate, frozen crystallography, then PB."""

    pdb_id = str(item["pdb_id"])
    cif_path = Path(str(item["cif_path"]))
    out: dict[str, Any] = {
        "pdb_id": pdb_id,
        "crystallography": None,
        "posebusters": None,
        "coordinate_integrity_ok": False,
    }
    try:
        # Prevent any accidental torch import in the validation worker.
        sys.modules["torch"] = None  # type: ignore[assignment]
        if not cif_path.is_file():
            raise RuntimeError("coordinate_file_missing")
        digest = sha256_file(cif_path)
        if digest != str(item.get("sha256_gz")):
            raise RuntimeError("coordinate_sha256_mismatch")
        out["coordinate_integrity_ok"] = True
        sys.path.insert(0, str(_MODULE_DIR))
        spb = importlib.import_module("step11_stage2_2_structural_pb_audit")
        spb._worker_env()
        crys = spb._crystallography_task((pdb_id, str(item["ccd"]), str(cif_path)))[
            "crystallography"
        ]
        out["crystallography"] = crys
        if crys.get("status") == "pass":
            tmp_dir = Path(str(item["tmp_dir"]))
            tmp_dir.mkdir(parents=True, exist_ok=True)
            pb = spb._posebusters_task(
                (
                    pdb_id,
                    str(item["ccd"]),
                    dict(item["ligand"]),
                    item.get("resolution"),
                    item.get("r_free"),
                    item.get("initial_release_date"),
                    str(Path(str(item["cif_path"])).parent),
                    str(tmp_dir),
                )
            )["posebusters"]
            out["posebusters"] = pb
        return out
    except Exception as exc:
        out["worker_error"] = f"{type(exc).__name__}:{str(exc)[:220]}"
        out["crystallography"] = {
            "pdb_id": pdb_id,
            "status": "reject",
            "reason": f"worker_error:{type(exc).__name__}:{str(exc)[:120]}",
        }
        return out


def _extract_ligand_payload(entry: Mapping[str, Any], pdb_id: str) -> dict[str, Any]:
    chosen = entry.get("chosen_ligand") or {}
    require(isinstance(chosen, Mapping), f"chosen_ligand missing: {pdb_id}")
    ccd = str(chosen.get("ccd") or "").strip()
    require(bool(ccd), f"chosen ligand CCD missing: {pdb_id}")
    require(
        bool(str(chosen.get("smiles") or "").strip()),
        f"chosen ligand SMILES missing: {pdb_id}",
    )
    return dict(chosen)


def _run_structural_pb(
    roster_rows: Sequence[Mapping[str, str]],
    entries: Mapping[str, Mapping[str, Any]],
    download: Mapping[str, Any],
    *,
    work_root: Path,
    workers: int = _MAX_CPU_WORKERS,
    force: bool = False,
) -> dict[str, str]:
    workers = max(1, min(int(workers), _MAX_CPU_WORKERS))
    checkpoint_path = work_root / "structural_checkpoint.json"
    checkpoint = (
        read_json(checkpoint_path)
        if checkpoint_path.is_file() and not force
        else {}
    )
    if not isinstance(checkpoint, dict):
        checkpoint = {}
    tmp_root = work_root / "pb_tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    results: dict[str, dict[str, Any]] = dict(checkpoint)
    for row in roster_rows:
        pdb_id = row["pdb_id"]
        entry = entries[pdb_id]
        ligand = _extract_ligand_payload(entry, pdb_id)
        coord = download["files"].get(pdb_id, {})
        expected_sha = coord.get("sha256_gz")
        cached = checkpoint.get(pdb_id)
        if (
            not force
            and isinstance(cached, Mapping)
            and cached.get("coordinate_sha256_gz") == expected_sha
            and cached.get("coordinate_integrity_ok") is True
            and cached.get("pb_complete") is True
        ):
            continue
        item = {
            "pdb_id": pdb_id,
            "cif_path": str(Path(download["cif_dir"]) / f"{pdb_id}.cif.gz"),
            "sha256_gz": expected_sha,
            "ccd": ligand["ccd"],
            "ligand": ligand,
            "resolution": entry.get("resolution"),
            "r_free": entry.get("r_free"),
            "initial_release_date": entry.get("initial_release_date"),
            "tmp_dir": str(tmp_root / pdb_id),
        }
        if expected_sha is None or not Path(item["cif_path"]).is_file():
            results[pdb_id] = {
                "pdb_id": pdb_id,
                "coordinate_integrity_ok": False,
                "coordinate_sha256_gz": expected_sha,
                "coordinate_status": "missing",
                "crystallography": {
                    "pdb_id": pdb_id,
                    "status": "not_evaluated",
                    "reason": "coordinate_missing_download_failed",
                },
                "posebusters": {
                    "pdb_id": pdb_id,
                    "status": "not_run",
                    "reason": "coordinate_missing",
                },
                "pb_complete": True,
            }
        else:
            items.append(item)
    if items:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_structural_pb_worker, item): item["pdb_id"] for item in items}
            for future in as_completed(futures):
                pdb_id = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    result = {
                        "pdb_id": pdb_id,
                        "coordinate_integrity_ok": False,
                        "crystallography": {
                            "pdb_id": pdb_id,
                            "status": "reject",
                            "reason": f"process_error:{type(exc).__name__}:{str(exc)[:120]}",
                        },
                        "posebusters": None,
                        "worker_error": f"{type(exc).__name__}:{str(exc)[:220]}",
                    }
                result["coordinate_sha256_gz"] = download["files"].get(pdb_id, {}).get("sha256_gz")
                result["pb_complete"] = True
                results[pdb_id] = result
                write_json_atomic(checkpoint_path, results)
    # Mark missing-coordinate rows as complete in checkpoint too.
    write_json_atomic(checkpoint_path, results)
    return results


def _clusters_from_hashes(
    struct_hashes: Mapping[str, Sequence[str]],
    seq_parent: Mapping[str, str],
) -> dict[str, list[str]]:
    structures = sorted(struct_hashes)
    parent = {s: s for s in structures}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    groups: dict[str, list[str]] = {}
    for sid in structures:
        for digest in set(struct_hashes[sid]):
            root = seq_parent.get(digest, digest)
            groups.setdefault(root, []).append(sid)
    for members in groups.values():
        unique = sorted(set(members))
        for other in unique[1:]:
            union(unique[0], other)
    out: dict[str, list[str]] = {}
    for sid in structures:
        out.setdefault(find(sid), []).append(sid)
    return out


def _post_structural_cluster_sensitivity(
    context: Mapping[str, Any],
    entries: Mapping[str, Mapping[str, Any]],
    structural_pass_ids: Sequence[str],
) -> dict[str, Any]:
    """Read-only post-structural sequence-cluster sensitivity (not official K)."""

    prior = _prior_w3_module()
    w = prior._w3_module()
    paths = prior.EnginePaths()
    cache_dir = paths.mmseqs_cache / "preliminary_573_293"
    tsv = cache_dir / "self_span_search.tsv"
    meta_path = cache_dir / "self_span_search.meta.json"
    if not tsv.is_file() or not meta_path.is_file():
        return {
            "status": "SKIPPED_CACHE_MISSING",
            "reason": "prior preliminary_573_293 self_span_search cache is absent",
            "official_K_changed": False,
        }
    try:
        meta = read_json(meta_path)
        if meta.get("output_sha256") != sha256_file(tsv):
            return {
                "status": "SKIPPED_CACHE_HASH_MISMATCH",
                "reason": "prior self-span search digest does not match meta",
                "official_K_changed": False,
            }
        baseline_sequences = prior._load_baseline_sequences(context)
        pb_pass_ids = set(context["pb_pass_ids"])
        baseline_manifest = {e["pdb_id"]: e for e in context["manifest"]["entries"]}
        baseline_struct: dict[str, list[str]] = {}
        early_struct: dict[str, list[str]] = {}
        seq_text: dict[str, str] = {}
        for pid in sorted(pb_pass_ids):
            hashes = []
            for seq_id in baseline_manifest[pid]["sequences"]:
                seq = baseline_sequences[seq_id].upper()
                digest = w.sequence_sha256(seq)
                seq_text[digest] = seq
                hashes.append(digest)
            baseline_struct[pid] = hashes
        for pid in context["roster"]:
            hashes = []
            for raw in entries[pid]["polymer_sequences"]:
                seq = raw.upper()
                digest = w.sequence_sha256(seq)
                seq_text[digest] = seq
                hashes.append(digest)
            early_struct[pid] = hashes
        nodes = sorted(seq_text)
        parent = {n: n for n in nodes}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        hits = w.parse_span_output(tsv)
        edges = 0
        for hit in hits:
            q, t = str(hit.get("query")), str(hit.get("target"))
            if q not in parent or t not in parent or q == t:
                continue
            if w.evaluate_span_hit(hit)[w.RULE_SPAN_B]:
                union(q, t)
                edges += 1
        seq_parent = {n: find(n) for n in nodes}
        pass_set = sorted(set(structural_pass_ids) & set(early_struct))
        baseline_clusters = _clusters_from_hashes(baseline_struct, seq_parent)
        subset_struct = dict(baseline_struct)
        subset_struct.update({pid: early_struct[pid] for pid in pass_set})
        subset_clusters = _clusters_from_hashes(subset_struct, seq_parent)
        baseline_cluster_of = {
            pid: root for root, members in baseline_clusters.items() for pid in members
        }
        subset_cluster_of = {
            pid: root for root, members in subset_clusters.items() for pid in members
        }
        joined = sorted(
            pid
            for pid in pass_set
            if set(subset_clusters[subset_cluster_of[pid]]) & pb_pass_ids
        )
        new_only = sorted(set(pass_set) - set(joined))
        affected_roots = {
            baseline_cluster_of[pid]
            for pid in pb_pass_ids
            if subset_cluster_of[pid] in {subset_cluster_of[e] for e in joined}
        }
        return {
            "status": "COMPUTED_DIAGNOSTIC_ONLY",
            "method": "read-only frozen Span B self-span graph with prior 573 baseline plus only structural+PB-pass early candidates; no binding-chain attribution, reference exclusion or official eligibility applied",
            "self_span_search_tsv_sha256": sha256_file(tsv),
            "span_b_edges": edges,
            "baseline_573_structure_clusters": len(baseline_clusters),
            "structural_pass_early_count": len(pass_set),
            "combined_573_plus_structural_pass_early_clusters": len(subset_clusters),
            "net_cluster_delta_vs_baseline_573": len(subset_clusters) - len(baseline_clusters),
            "baseline_clusters_absorbing_structural_pass_early": len(affected_roots),
            "structural_pass_early_joining_baseline_clusters": len(joined),
            "structural_pass_early_in_new_only_clusters": len(new_only),
            "official_K_changed": False,
            "official_primary_K_remains": 101,
            "caveat": "Diagnostic only; the prior 197->303 sequence-only preliminary cluster impact is kept separate and unchanged; no official K or new eligibility is established.",
        }
    except Exception as exc:
        return {
            "status": "SKIPPED_ERROR",
            "reason": f"{type(exc).__name__}:{str(exc)[:220]}",
            "official_K_changed": False,
        }


def _compact_span_sensitivity(span: Mapping[str, Any]) -> dict[str, Any]:
    """Keep scalar scenario accounting in git evidence; full rows stay private."""

    scenarios: dict[str, Any] = {}
    for name, scenario in (span.get("scenarios") or {}).items():
        if not isinstance(scenario, Mapping):
            continue
        scenarios[name] = {
            "baseline_structures": scenario.get("baseline_structures"),
            "early_structures_added": scenario.get("early_structures_added"),
            "structure_count": scenario.get("structure_count"),
            "selected_sequence_count": scenario.get("selected_sequence_count"),
            "cluster_count": scenario.get("cluster_count"),
            "delta_vs_baseline_573": scenario.get("delta_vs_baseline_573"),
            "new_only_cluster_count": scenario.get("new_only_cluster_count"),
            "new_only_early_member_count": scenario.get(
                "new_only_early_member_count"
            ),
            "early_added_pdb_ids": scenario.get("early_added_pdb_ids", []),
            "official_K_changed": scenario.get("official_K_changed"),
            "new_criterion_applied": scenario.get("new_criterion_applied"),
        }
    return {
        "method": span.get("method"),
        "span_b_edge_count": span.get("span_b_edge_count"),
        "official_K_changed": span.get("official_K_changed"),
        "official_primary_K_remains": span.get("official_primary_K_remains"),
        "new_criterion_applied": span.get("new_criterion_applied"),
        "regression_comparison": span.get("regression_comparison"),
        "scenarios": scenarios,
        "full_rows_location": "private_detail.corrected_span_b_sensitivity_full",
    }


def _status_from_worker(
    coord: Mapping[str, Any],
    worker: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if coord.get("status") not in ("downloaded", "cached_verified") or not coord.get("sha256_gz"):
        return {
            "coordinate_status": "missing",
            "crystallography_status": "not_evaluated",
            "crystallography_reason": "coordinate_missing_download_failed",
            "posebusters_status": "not_run",
            "posebusters_reason": "coordinate_missing",
            "structural_pb_pass": False,
            "final_status": "UNKNOWN_MISSING_COORDINATE",
        }
    if not isinstance(worker, Mapping):
        return {
            "coordinate_status": "present",
            "crystallography_status": "reject",
            "crystallography_reason": "worker_result_missing",
            "posebusters_status": "not_run",
            "posebusters_reason": "crystallography_failed",
            "structural_pb_pass": False,
            "final_status": "REJECT_STRUCTURAL_PB",
        }
    crys = worker.get("crystallography") or {}
    pb = worker.get("posebusters") or {}
    crys_status = str(crys.get("status") or "missing")
    crys_reason = crys.get("reason")
    if crys_status == "pass":
        pb_status = str(pb.get("status") or "missing") if isinstance(pb, Mapping) else "missing"
        pb_reason = pb.get("reason") if isinstance(pb, Mapping) else "posebusters_result_missing"
    else:
        pb_status = "not_run"
        pb_reason = "crystallography_not_pass"
    final_pass = crys_status == "pass" and pb_status == "pass"
    return {
        "coordinate_status": "present",
        "crystallography_status": crys_status,
        "crystallography_reason": crys_reason,
        "posebusters_status": pb_status,
        "posebusters_reason": pb_reason,
        "structural_pb_pass": final_pass,
        "final_status": "PASS_STRUCTURAL_PB" if final_pass else "REJECT_STRUCTURAL_PB",
    }


def build_evidence(
    *,
    workers: int = _MAX_CPU_WORKERS,
    http_workers: int = _MAX_HTTP_WORKERS,
    w2_evidence_dir: str | Path | None = None,
    central_approval_path: str | Path | None = None,
    trusted_central_approval_sha256: str | None = None,
    ledger_path: str | Path | None = None,
    work_root: str | Path = _DEFAULT_WORK_ROOT,
    evidence_dir: str | Path = _EVIDENCE_DIR,
    force_structure: bool = False,
    p0_only: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    workers = max(1, min(int(workers), _MAX_CPU_WORKERS))
    http_workers = max(1, min(int(http_workers), _MAX_HTTP_WORKERS))
    work_dir = Path(work_root)
    out_dir = Path(evidence_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    prior_inputs = _verify_prior_inputs()
    roster_rows = prior_inputs["roster_rows"]
    roster_ids = prior_inputs["roster_ids"]
    prior_evidence = prior_inputs["evidence"]

    # ---- P0: central approval gate -------------------------------------
    w2_bundle = load_w2_evidence(
        w2_evidence_dir,
        git_cache_dir=work_dir / "w2_git_evidence",
    )
    w2_audit = audit_w2_evidence(w2_bundle, DEFAULT_POLICY)
    w3_252 = _w3_252_module()
    try:
        old_bundle_252, followup_bundle_252, prior_plan_252 = (
            w3_252.load_w2_dual_bundles()
        )
        w2_dual_audit = w3_252.verify_w2_dual(
            old_bundle_252, followup_bundle_252, prior_plan_252
        )
        hardened_approval_gate = w3_252.evaluate_central_approval_gate(
            w2_dual_audit
        )
    except Exception as exc:
        raise ApprovalGateError(
            f"dual W2 verification failed closed: {type(exc).__name__}: {exc}"
        ) from exc
    if w2_dual_audit.get("pocket_integrity_pass") is not True:
        raise ApprovalGateError("dual W2 pocket integrity verification failed")
    followup_controls = w2_dual_audit["followup"]["new_controls"]
    old_controls_dual = w2_dual_audit["old"]["controls"]
    approval_gate = evaluate_central_approval_gate(
        roster_ids,
        w2_bundle,
        policy=DEFAULT_POLICY,
        central_approval_path=central_approval_path,
        trusted_central_approval_sha256=trusted_central_approval_sha256,
        ledger_path=ledger_path,
    )
    central_approval_evidence_present = bool(
        central_approval_path and Path(central_approval_path).is_file()
    )
    w2_gate = {
        "status": "BLOCKED_CONTROLS_FAILED_AND_NO_TRUSTED_CENTRAL_APPROVAL"
        if not approval_gate["new_criterion_application_authorized"]
        else approval_gate["status"],
        "new_criterion_application_authorized": bool(
            approval_gate["new_criterion_application_authorized"]
        ),
        "central_approval_received": bool(approval_gate["central_approval_received"]),
        "central_approval_evidence_present": central_approval_evidence_present,
        "trusted_central_approval_anchor_received": bool(
            trusted_central_approval_sha256
        ),
        "central_approval_evidence_sha256": (
            sha256_file(central_approval_path)
            if central_approval_evidence_present
            else None
        ),
        "controls_pass": bool(w2_audit["controls_pass"]),
        "controls_recomputed": {
            "n_total": w2_audit["controls"]["n_total"],
            "n_pass": w2_audit["controls"]["n_pass"],
            "panel_gate_pass": w2_audit["controls"]["panel_gate_pass"],
            "failure_ids": w2_audit["controls"]["failure_ids"],
            "failures": w2_audit["controls"]["failures"],
            "by_group": w2_audit["controls"]["by_group"],
        },
        "old_w2_controls_recomputed": {
            "commit": w2_dual_audit["old"]["source_commit"],
            "n_total": old_controls_dual["n_total"],
            "n_pass": old_controls_dual["n_pass"],
            "panel_gate_pass": old_controls_dual["panel_gate_pass"],
            "failure_ids": old_controls_dual["failure_ids"],
            "failures": old_controls_dual["failures"],
            "by_group": old_controls_dual["by_group"],
        },
        "followup_w2_controls_recomputed": {
            "commit": w2_dual_audit["followup"]["source_commit"],
            "n_total": followup_controls["n_total"],
            "n_pass": followup_controls["n_pass"],
            "panel_gate_pass": followup_controls["panel_gate_pass"],
            "failure_ids": followup_controls["failure_ids"],
            "failures": followup_controls["failures"],
            "by_group": followup_controls["by_group"],
        },
        "dual_w2_verification": {
            "schema_id": w2_dual_audit["schema_id"],
            "old_w2_commit": w2_dual_audit["old"]["source_commit"],
            "followup_w2_commit": w2_dual_audit["followup"]["source_commit"],
            "old_bundle_sha256": w2_dual_audit["old"]["bundle_sha256"],
            "followup_bundle_sha256": w2_dual_audit["followup"]["bundle_sha256"],
            "old_controls_pass": w2_dual_audit["old_controls_pass"],
            "followup_controls_pass": w2_dual_audit["followup_controls_pass"],
            "all_controls_pass": w2_dual_audit["all_controls_pass"],
            "pocket_integrity_pass": w2_dual_audit["pocket_integrity_pass"],
            "old_w2_commit_verified": w2_dual_audit["w2_old_commit_verified"],
            "followup_w2_commit_verified": w2_dual_audit[
                "w2_followup_commit_verified"
            ],
            "old_counts": {
                "n_cases": w2_dual_audit["old"]["n_cases"],
                "n_hits": w2_dual_audit["old"]["n_hits"],
                "n_clusters": w2_dual_audit["old"]["n_clusters"],
                "affected": w2_dual_audit["old"]["affected"],
                "losing_all_members": w2_dual_audit["old"][
                    "losing_all_members"
                ],
            },
            "followup_counts": {
                "n_alt_hits": w2_dual_audit["followup"]["n_alt_hits"],
                "n_alt_pdbs": w2_dual_audit["followup"]["n_alt_pdbs"],
                "n_alt_ref_rows": w2_dual_audit["followup"]["n_alt_ref_rows"],
                "n_updated_cases": w2_dual_audit["followup"]["n_updated_cases"],
                "n_updated_hits": w2_dual_audit["followup"]["n_updated_hits"],
                "n_updated_clusters": w2_dual_audit["followup"]["n_updated_clusters"],
                "updated_case_calls": w2_dual_audit["followup"][
                    "updated_case_calls"
                ],
            },
            "hardened_approval_gate": hardened_approval_gate,
            "verifier_contract": {
                "old_schema_family": "wall_clock_period_pocket_audit",
                "followup_schema_family": "alternative_hit_results_v1",
                "both_commits_pinned_by_git_sha": True,
                "new_controls_required_in_addition_to_old": True,
                "old_plan_sha256_verified": True,
                "booleans_only_insufficient": True,
                "local_control_positions_required": True,
            },
        },
        "pocket_verification_complete": True,
        "pocket_verification_consistency_verified": bool(
            w2_audit["pocket_verification_pass"]
        ),
        "pockets_recomputed": {
            key: value
            for key, value in w2_audit["pockets"].items()
            if key != "recomputed_case_calls"
        },
        "w2_source": w2_bundle["source"],
        "w2_commit": w2_bundle["source_commit"],
        "w2_old_commit": w2_dual_audit["old"]["source_commit"],
        "w2_followup_commit": w2_dual_audit["followup"]["source_commit"],
        "w2_bundle_sha256": w2_bundle["bundle_sha256"],
        "w2_dual_bundle_sha256": {
            "old": w2_dual_audit["old"]["bundle_sha256"],
            "followup": w2_dual_audit["followup"]["bundle_sha256"],
        },
        "w2_file_hashes": w2_audit["file_hashes"],
        "verifier_contract": {
            "trusted_protocol_sha256": DEFAULT_POLICY["protocol_sha256"],
            "trusted_target_set_sha256": DEFAULT_POLICY["target_set_sha256"],
            "trusted_w2_commit": DEFAULT_POLICY["w2_commit"],
            "trusted_w2_file_hashes": DEFAULT_POLICY["w2_expected_hashes"],
            "trusted_central_anchor_required": True,
            "fresh_recomputation_from_raw_tsv": True,
            "booleans_only_rejected": True,
            "missing_evidence_rejected": True,
            "hash_or_target_or_protocol_mismatch_rejected": True,
            "replay_ledger_checked": True,
            "non_sealing": True,
        },
        "blocked_reason": approval_gate["blocked_reason"],
        "approval_verification": approval_gate,
    }

    base_guards = {
        "locked_v1_exists": (Path.home() / ".betelgeuze/sealed_r5_vault/locked_v1").exists(),
        "vault_sealed": False,
        "STAGE2_TRAINING_AUTHORIZED": False,
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "claim_flags": {
            "new_pose_performance_claim": False,
            "new_affinity_claim": False,
            "new_selectivity_claim": False,
            "new_success_claim": False,
            "new_eligibility_claim": False,
        },
        "zero_training": True,
        "zero_inference": True,
        "zero_docking": True,
        "zero_model_execution": True,
        "public_data_read_only": True,
        "private_uploaded": False,
        "other_workers_called": False,
        "merge_or_push_performed": False,
    }
    evidence: dict[str, Any] = {
        "schema_id": "betelgeuze.step11_stage2_5_2.w3_central_and_structure_audit/1.0.0",
        "generated_at_utc": utc_now(),
        "base_commit": _BASE_COMMIT,
        "branch": "codex/step11-s25-w3-early",
        "prior_w3_commit": _PRIOR_W3_COMMIT,
        "prior_w3_evidence": {
            "path": str(_PRIOR_W3_EVIDENCE),
            "sha256": _PRIOR_W3_JSON_SHA256,
            "roster_tsv_path": str(_PRIOR_W3_ROSTER),
            "roster_tsv_sha256": _PRIOR_W3_ROSTER_SHA256,
            "roster_sha256": _ROSTER_293_SHA256,
            "roster_count": 293,
            "roster_digest_verified": True,
        },
        "protocol_reference": {
            "protocol_v2_2_sha256": _PROTOCOL_V2_2_SHA256,
            "protocol_v2_2_path": "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md",
            "preserved_frozen": True,
        },
        "non_sealing_guards": base_guards,
        "w2_controls_and_pockets_gate": w2_gate,
        "central_approval_status": {
            "status": w2_gate["status"],
            "central_approval_received": False,
            "new_criterion_application_authorized": False,
            "worker_issued_approval": False,
            "existing_final_K_remains_101": True,
            "new_pocket_criterion_applied": False,
            "reason": (
                "W2 controls failed 11/13 (P_02, P_03) and no trusted central "
                "approval evidence+anchor exists; all new criteria remain blocked."
            ),
        },
    }
    if p0_only:
        evidence["status"] = "P0_ONLY_BLOCKED_CONTROLS_FAILED"
        evidence["label"] = "P0 central verifier self-check only; 293 structure audit not requested in this mode."
        detail = {"p0_only": True, "w2_audit": w2_audit}
        return evidence, detail

    # ---- P1: frozen 293 candidate structure inspection -----------------
    prior_mod, context, entries = _context_for_p1()
    entries_by_id = {pid: entries[pid] for pid in roster_ids}
    require(
        set(entries_by_id) == set(roster_ids),
        "metadata entries do not cover the 293 roster",
    )
    unknown_4hp7 = prior_mod.verify_4hp7_unknown(context)
    unknown_4hp7["separate_unknown_row"] = True
    unknown_4hp7["included_in_293_denominator"] = False
    unknown_4hp7["coordinate_download_attempted"] = False
    unknown_4hp7["structural_validation_status"] = "UNKNOWN_NO_POLYMER_SEQUENCE"
    unknown_4hp7["not_promoted_to_structural_cohort"] = True

    download = download_candidates(
        roster_rows,
        work_root=work_dir,
        http_workers=http_workers,
    )
    require(
        download["n_requested"] == 293,
        "coordinate download denominator is not 293",
    )
    structural_results = _run_structural_pb(
        roster_rows,
        entries_by_id,
        download,
        work_root=work_dir,
        workers=workers,
        force=force_structure,
    )
    prior_by_id, prior_clear_flags_by_id = _validate_prior_clear_ledger(
        prior_evidence, roster_rows
    )
    candidate_rows: list[dict[str, Any]] = []
    for row in sorted(
        roster_rows, key=lambda r: (int(r.get("year", 0)), r["pdb_id"])
    ):
        pdb_id = row["pdb_id"]
        entry = entries_by_id[pdb_id]
        chosen = entry.get("chosen_ligand") or {}
        coord = download["files"][pdb_id]
        worker = structural_results.get(pdb_id, {})
        status = _status_from_worker(coord, worker)
        flags = prior_clear_flags_by_id[pdb_id]
        prior_sequence_clear = not flags["diagnostic_sequence_exclusion"]
        prior_short_hold = flags["diagnostic_short_hold"]
        prior_ligand_clear = not flags["diagnostic_ligand_exclusion"]
        prior_clear = (
            prior_sequence_clear and not prior_short_hold and prior_ligand_clear
        )
        legacy_reported_clear = prior_sequence_clear and prior_ligand_clear
        compact = {
            "pdb_id": pdb_id,
            "year": int(row.get("year", entry.get("year", 0))),
            "chosen_ligand_ccd": chosen.get("ccd"),
            "resolution": entry.get("resolution"),
            "r_free": entry.get("r_free"),
            "initial_release_date": entry.get("initial_release_date"),
            "coordinate_status": status["coordinate_status"],
            "coordinate_sha256_gz": coord.get("sha256_gz"),
            "coordinate_bytes_gz": coord.get("bytes_gz"),
            "download_http_status": coord.get("http_status"),
            "download_attempts": coord.get("attempts"),
            "crystallography_status": status["crystallography_status"],
            "crystallography_reason": status["crystallography_reason"],
            "posebusters_status": status["posebusters_status"],
            "posebusters_reason": status["posebusters_reason"],
            "structural_pb_pass": status["structural_pb_pass"],
            "final_status": status["final_status"],
            "diagnostic_sequence_exclusion": flags[
                "diagnostic_sequence_exclusion"
            ],
            "diagnostic_short_hold": prior_short_hold,
            "diagnostic_ligand_exclusion": flags[
                "diagnostic_ligand_exclusion"
            ],
            "prior_sequence_clear": prior_sequence_clear,
            "prior_ligand_clear": prior_ligand_clear,
            "prior_short_hold": prior_short_hold,
            "prior_clear_198": prior_clear,
            "prior_clear_198_corrected": prior_clear,
            "prior_clear_198_legacy_reported": legacy_reported_clear,
        }
        candidate_rows.append(compact)

    structural_pass_ids = [
        r["pdb_id"] for r in candidate_rows if r["structural_pb_pass"] is True
    ]
    reported_clear_ids = sorted(
        r["pdb_id"] for r in candidate_rows if r["prior_clear_198_legacy_reported"]
    )
    corrected_clear_ids = sorted(
        r["pdb_id"] for r in candidate_rows if r["prior_clear_198_corrected"]
    )
    reported_clear_pb_pass_ids = sorted(
        r["pdb_id"]
        for r in candidate_rows
        if r["prior_clear_198_legacy_reported"] and r["structural_pb_pass"]
    )
    corrected_clear_pb_pass_ids = sorted(
        r["pdb_id"]
        for r in candidate_rows
        if r["prior_clear_198_corrected"] and r["structural_pb_pass"]
    )
    wrongly_included_ids = sorted(
        set(reported_clear_ids) - set(corrected_clear_ids)
    )
    wrongly_included_pb_pass_ids = sorted(
        set(wrongly_included_ids) & set(structural_pass_ids)
    )
    w3_252_context = w3_252.load_w3_correction_context()
    w3_252_span = w3_252.build_span_b_sensitivity(w3_252_context)
    expected_correction_counts = w3_252_context["counts"]
    computed_correction_counts = {
        "roster_total": len(candidate_rows),
        "reported_sequence_clear": sum(
            1 for r in candidate_rows if r["prior_sequence_clear"]
        ),
        "corrected_sequence_clear": sum(
            1
            for r in candidate_rows
            if not r["diagnostic_sequence_exclusion"]
            and not r["diagnostic_short_hold"]
            and not r["diagnostic_ligand_exclusion"]
        ),
        "reported_ligand_clear": sum(
            1 for r in candidate_rows if r["prior_ligand_clear"]
        ),
        "legacy_reported_clear_219": len(reported_clear_ids),
        "corrected_clear_198": len(corrected_clear_ids),
        "structural_pb_pass": len(structural_pass_ids),
        "legacy_reported_clear_and_pb_pass_51": len(reported_clear_pb_pass_ids),
        "corrected_clear_and_pb_pass_37": len(corrected_clear_pb_pass_ids),
        "wrongly_included_21": len(wrongly_included_ids),
        "wrongly_included_and_pb_pass_14": len(wrongly_included_pb_pass_ids),
    }
    for key in (
        "legacy_reported_clear_219",
        "corrected_clear_198",
        "legacy_reported_clear_and_pb_pass_51",
        "corrected_clear_and_pb_pass_37",
        "wrongly_included_21",
        "wrongly_included_and_pb_pass_14",
    ):
        counterpart = {
            "legacy_reported_clear_219": "reported_clear_198_field",
            "corrected_clear_198": "corrected_clear_198",
            "legacy_reported_clear_and_pb_pass_51": (
                "reported_clear_and_pb_pass_51"
            ),
            "corrected_clear_and_pb_pass_37": "corrected_clear_and_pb_pass_37",
            "wrongly_included_21": "wrongly_included_21",
            "wrongly_included_and_pb_pass_14": (
                "wrongly_included_and_pb_pass_14"
            ),
        }[key]
        if computed_correction_counts[key] != int(
            expected_correction_counts[counterpart]
        ):
            raise ApprovalGateError(
                f"independent prior_clear count mismatch for {key}: "
                f"old={computed_correction_counts[key]} "
                f"new={expected_correction_counts[counterpart]}"
            )
    if wrongly_included_ids != sorted(w3_252_context["wrongly_included_ids"]):
        raise ApprovalGateError(
            "independent prior_clear wrongly-included IDs disagree with 2.5.2 audit"
        )
    if wrongly_included_pb_pass_ids != sorted(
        w3_252_context["wrongly_included_and_pb_pass_ids"]
    ):
        raise ApprovalGateError(
            "independent prior_clear wrongly-included PB-pass IDs disagree"
        )
    crystal_pass_count = sum(
        1 for r in candidate_rows if r["crystallography_status"] == "pass"
    )
    pb_pass_count = sum(
        1 for r in candidate_rows if r["posebusters_status"] == "pass"
    )
    row_status_counts = _counts_by_key(candidate_rows, "final_status")
    crystal_counts = _counts_by_key(candidate_rows, "crystallography_status")
    pb_counts = _counts_by_key(candidate_rows, "posebusters_status")
    crys_reason_counts: dict[str, int] = {}
    for r in candidate_rows:
        if r["crystallography_status"] != "pass":
            reason = str(r["crystallography_reason"] or "unknown")
            crys_reason_counts[reason] = crys_reason_counts.get(reason, 0) + 1
    pb_reason_counts: dict[str, int] = {}
    for r in candidate_rows:
        if r["posebusters_status"] not in ("pass",):
            reason = str(r["posebusters_reason"] or "unknown")
            pb_reason_counts[reason] = pb_reason_counts.get(reason, 0) + 1
    post_cluster = _post_structural_cluster_sensitivity(
        context, entries_by_id, structural_pass_ids
    )
    prior_prelim = prior_evidence.get("preliminary_cluster_impact", {})
    post_structural = {
        "prior_preliminary_sequence_only": {
            "baseline_573_structure_clusters": prior_prelim.get(
                "baseline_573_structure_clusters", 197
            ),
            "combined_573_plus_293_structure_clusters": prior_prelim.get(
                "combined_573_plus_293_structure_clusters", 303
            ),
            "net_cluster_delta_vs_baseline_573": prior_prelim.get(
                "net_cluster_delta_vs_baseline_573", 106
            ),
            "status": "PRIOR_SEQUENCE_ONLY_PRELIMINARY_UNCHANGED",
        },
        "actual_structural_pb_validation": {
            "denominator": 293,
            "coordinate_present": download["n_present"],
            "coordinate_missing": download["n_failed"],
            "crystallography_pass": crystal_pass_count,
            "posebusters_pass": pb_pass_count,
            "structural_pb_pass": len(structural_pass_ids),
            "structural_pb_fail_or_unknown": 293 - len(structural_pass_ids),
            "prior_clear_198_structural_pb_pass": sum(
                1
                for r in candidate_rows
                if r["prior_clear_198"] and r["structural_pb_pass"]
            ),
            "corrected_clear_198_structural_pb_pass": len(
                corrected_clear_pb_pass_ids
            ),
            "all_293_denominator_preserved": True,
        },
        "prior_clear_correction": {
            "legacy_reported_clear_count_219": len(reported_clear_ids),
            "corrected_clear_count_198": len(corrected_clear_ids),
            "removed_wrongly_included_count_21": len(wrongly_included_ids),
            "removed_wrongly_included_ids": wrongly_included_ids,
            "removed_wrongly_included_structural_pb_pass_count_14": len(
                wrongly_included_pb_pass_ids
            ),
            "removed_wrongly_included_structural_pb_pass_ids": (
                wrongly_included_pb_pass_ids
            ),
            "legacy_reported_clear_and_structural_pb_pass_count_51": len(
                reported_clear_pb_pass_ids
            ),
            "corrected_clear_and_structural_pb_pass_count_37": len(
                corrected_clear_pb_pass_ids
            ),
            "prior_clear_rule": (
                "diagnostic_sequence_exclusion is False AND "
                "diagnostic_short_hold is False AND "
                "diagnostic_ligand_exclusion is False; all three flags must be "
                "explicit booleans in both prior evidence and roster TSV"
            ),
            "counts": computed_correction_counts,
        },
        "post_structural_sequence_cluster_sensitivity": post_cluster,
        "corrected_span_b_sensitivity": _compact_span_sensitivity(w3_252_span),
        "official_K_changed": False,
        "official_primary_K_remains": 101,
        "final_new_eligible_count": None,
        "new_pocket_criterion_applied": False,
        "note": (
            "The prior 197->303 figure is a sequence-only preliminary cluster "
            "impact and is kept separate. The structural/PB validation denominator "
            "is all 293 (including failures). No new official K, eligibility or "
            "pocket criterion is finalized."
        ),
    }
    r41_blockers = [
        {
            "id": "CENTRAL_APPROVAL_AND_W2_CONTROLS_GATE",
            "status": "BLOCKED",
            "detail": (
                "W2 controls recomputed 11/13 with failures P_02 and P_03; "
                "pockets are internally verified but controls fail; no trusted "
                "central approval evidence+anchor exists; booleans-only, missing, "
                "mismatched, tampered and replayed approval inputs are rejected."
            ),
        },
        {
            "id": "NEW_CANDIDATE_POCKET_VERIFICATION",
            "status": "BLOCKED_CONTROLS_FAILED",
            "detail": (
                "W2 pocket audit 97 cases / 431 hits recomputed: 7 supported cases, "
                "53 unresolved, 53 affected primary clusters, 49 losing all members "
                "(88 cases); controls fail so pocket verification cannot authorize "
                "new criteria."
            ),
        },
        {
            "id": "G4_TIER_A_BINDING_SITE_3D",
            "status": "PARTIAL_3D_SITE_UNVERIFIED_FOR_NEW_CRITERIA",
            "detail": (
                f"All 293 public mmCIF attempted ({download['n_present']} present, "
                f"{download['n_failed']} missing); frozen crystallography/PB pass="
                f"{len(structural_pass_ids)}/293; new candidate pocket criterion is "
                "not approved, and the prior 116/123 candidate contact sets remain "
                "PARTIAL_3D_SITE_UNVERIFIED."
            ),
        },
        {
            "id": "G4_INDEPENDENT_EVAL_N",
            "status": "BLOCKED",
            "detail": "independent_eval N max 4 < 200 required; Stage 1.4 CCBy projection remains short.",
        },
        {
            "id": "G6_LOCK1_AND_VAULT",
            "status": "BLOCKED",
            "detail": (
                "Lock-1 K=101 < target 150; locked_v1 absent; vault_sealed=false; "
                "STAGE2_TRAINING_AUTHORIZED=false."
            ),
        },
        {
            "id": "STAGE2_TRAINING_AND_SEALING",
            "status": "BLOCKED",
            "detail": (
                "No sealing, training, inference, docking or model execution was "
                "performed or authorized by this worker; all claim flags remain false."
            ),
        },
    ]
    r41_readiness = {
        "status": "BLOCKED",
        "r41_entry_ready": False,
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "blockers": r41_blockers,
    }
    evidence.update(
        {
            "status": (
                "BLOCKED_CENTRAL_APPROVAL_AND_CONTROLS_FAILED_WITH_STRUCTURAL_AUDIT"
                if len(structural_pass_ids) < 293 or download["n_failed"] > 0
                else "BLOCKED_CENTRAL_APPROVAL_AND_CONTROLS_FAILED"
            ),
            "label": (
                "W2 old controls failed 11/13 (P_02,P_03) and followup controls "
                "failed 8/9 (N_10); central approval absent; 293 structural/PB "
                "audit preserved with corrected 219->198 and 51->37 counts; no "
                "new eligibility/K applied."
            ),
            "p0_central_verifier": {
                "status": w2_gate["status"],
                "controls_passed": False,
                "controls_failed_ids": w2_audit["controls"]["failure_ids"],
                "old_w2_controls_passed": bool(
                    w2_dual_audit["old_controls_pass"]
                ),
                "old_w2_control_failure_ids": old_controls_dual["failure_ids"],
                "followup_w2_controls_passed": bool(
                    w2_dual_audit["followup_controls_pass"]
                ),
                "followup_w2_control_failure_ids": followup_controls[
                    "failure_ids"
                ],
                "dual_w2_commits_verified": bool(
                    w2_dual_audit["w2_old_commit_verified"]
                    and w2_dual_audit["w2_followup_commit_verified"]
                ),
                "hardened_approval_status": hardened_approval_gate["status"],
                "booleans_only_insufficient": bool(
                    hardened_approval_gate["booleans_only_insufficient"]
                ),
                "pockets_internally_verified": True,
                "central_approval_received": False,
                "new_criterion_application_authorized": False,
                "synthetic_positive_test_required": True,
                "production_policy_hardcoded": True,
            },
            "four_hp7_unknown": unknown_4hp7,
            "coordinate_acquisition": {
                "source": download["source"],
                "url_template": download["url_template"],
                "manifest_path": download["manifest_path"],
                "manifest_sha256": download["manifest_sha256"],
                "cache_dir": download["cif_dir"],
                "started_at_utc": download["started_at_utc"],
                "completed_at_utc": download["completed_at_utc"],
                "http_workers": download["http_workers"],
                "n_requested": download["n_requested"],
                "n_present": download["n_present"],
                "n_failed": download["n_failed"],
                "total_bytes_gz": download["total_bytes_gz"],
                "rate_limit_note": download["rate_limit_note"],
                "private_cache_preserved": True,
                "originals_not_in_git": True,
            },
            "structural_pb_audit": {
                "coordinate_present_count": download["n_present"],
                "coordinate_missing_or_failed_count": download["n_failed"],
                "denominator": 293,
                "all_293_accounted": True,
                "crystallography_pass_count": crystal_pass_count,
                "crystallography_status_counts": crystal_counts,
                "crystallography_reject_reason_counts": dict(sorted(crys_reason_counts.items())),
                "posebusters_pass_count": pb_pass_count,
                "posebusters_status_counts": pb_counts,
                "posebusters_not_run_or_reject_reason_counts": dict(sorted(pb_reason_counts.items())),
                "structural_pb_pass_count": len(structural_pass_ids),
                "structural_pb_pass_fraction": len(structural_pass_ids) / 293,
                "final_status_counts": row_status_counts,
                "candidate_rows": candidate_rows,
                "frozen_procedure": {
                    "module": "benchmarks/docking_search_v2/step11_stage2_2_structural_pb_audit.py",
                    "crystallography": "step11_stage1_4_g6_diversity_audit._structural_check_cif + _extended_crystallography_checks",
                    "posebusters": "step11_g6_sealed_r5_pipeline.posebusters_check_one_candidate (PoseBusters 0.3.1; representative_chain=None; representative_seqid=None; run_posebusters=True)",
                    "no_new_pocket_criterion": True,
                },
            },
            "post_structural_diagnostic": post_structural,
            "prior_clear_correction": post_structural["prior_clear_correction"],
            "corrected_span_b_sensitivity": _compact_span_sensitivity(
                w3_252_span
            ),
            "r41_readiness": r41_readiness,
            "limitations": [
                "W2 old controls failed 11/13 (P_02, P_03) and followup controls failed 8/9 (N_10); both pinned commits were independently recomputed and no central approval was issued or verified; new criteria remain blocked.",
                "Prior clear corrected from 219 to 198 (21 removed, 14 structural/PB-pass) and intersection 51->37; 4HP7 remains outside the 293 denominator; 87 crystallography / 82 structural+PB pass / 5 PB rejects are preserved.",
                "All 293 early candidates are retained in the structural audit denominator, including coordinate download failures and PoseBusters/crystallography rejects.",
                "4HP7 remains a separate UNKNOWN_NO_POLYMER_SEQUENCE row outside the definable 293 and was not promoted.",
                "Prior 197->303 is a sequence-only preliminary cluster impact; post-structural cluster sensitivity is diagnostic and is not an official K.",
                "No new pocket criterion or official K=101 replacement was applied; all claim flags remain false.",
                "Frozen PoseBusters/crystallography checks establish technical crystal self-check status only; they cannot establish independent pose or affinity performance.",
                "Structural audit outcomes require central review before any R4.1 entry decision; the worker did not issue approval.",
            ],
        }
    )
    require(
        len(candidate_rows) == 293,
        "candidate rows denominator is not 293",
    )
    require(
        sum(
            1
            for r in candidate_rows
            if r["final_status"] in ("PASS_STRUCTURAL_PB", "REJECT_STRUCTURAL_PB", "UNKNOWN_MISSING_COORDINATE")
        )
        == 293,
        "structural final status accounting is not 293",
    )
    detail = {
        "schema_id": "betelgeuze.step11_stage2_5_2.w3_detail/1.0.0",
        "generated_at_utc": evidence["generated_at_utc"],
        "prior_w3_evidence": prior_inputs["evidence"],
        "download": download,
        "structural_results": structural_results,
        "w2_audit": w2_audit,
        "corrected_span_b_sensitivity_full": w3_252_span,
        "candidate_rows": candidate_rows,
    }
    return evidence, detail


def render_markdown(evidence: Mapping[str, Any]) -> str:
    w2 = evidence["w2_controls_and_pockets_gate"]
    struct = evidence.get("structural_pb_audit", {})
    acq = evidence.get("coordinate_acquisition", {})
    post = evidence.get("post_structural_diagnostic", {})
    unknown = evidence.get("four_hp7_unknown", {})
    guards = evidence["non_sealing_guards"]
    lines = [
        "# Stage 2.5.2 W3 — P0 Corrections (219→198, 51→37), Dual-W2 Gate and 293-Candidate Structure Audit",
        "",
        f"- **Status:** `{evidence['status']}` — {evidence['label']}",
        f"- **Base protocol commit:** `{evidence['base_commit']}`; prior W3 commit `{evidence['prior_w3_commit']}`",
        f"- **Protocol v2.2 SHA-256:** `{evidence['protocol_reference']['protocol_v2_2_sha256']}` (preserved)",
        f"- **Guard:** `locked_v1_exists={guards['locked_v1_exists']}`, `vault_sealed=false`, `STAGE2_TRAINING_AUTHORIZED=false`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`; all claim flags false",
        f"- **Central approval:** received `{w2['central_approval_received']}`; new criterion application authorized `{w2['new_criterion_application_authorized']}`; worker issued approval `False`",
        "",
        "## 1. P0 — Central-Approval Verifier Hardening",
        "",
        f"- W2 evidence source: `{w2['w2_source']}`; bundle SHA-256 `{w2['w2_bundle_sha256']}`",
        f"- Recomputed W2 controls: **{w2['controls_recomputed']['n_pass']}/{w2['controls_recomputed']['n_total']}**; panel gate `{w2['controls_recomputed']['panel_gate_pass']}`; failures `{','.join(w2['controls_recomputed']['failure_ids'])}`",
        f"- Recomputed W2 followup controls: **{w2['followup_w2_controls_recomputed']['n_pass']}/{w2['followup_w2_controls_recomputed']['n_total']}**; failures `{','.join(w2['followup_w2_controls_recomputed']['failure_ids'])}`",
        f"- Dual W2 commits: old `{w2['w2_old_commit']}` (11/13) and followup `{w2['w2_followup_commit']}` (8/9) both recomputed from raw TSVs; hardened approval gate `{w2['dual_w2_verification']['hardened_approval_gate']['status']}`",
        f"- Recomputed W2 pockets: {w2['pockets_recomputed']['hits_total']} hit instances / {w2['pockets_recomputed']['cases_total']} cases; affected clusters {w2['pockets_recomputed']['affected_clusters']}, losing all {w2['pockets_recomputed']['losing_clusters']}, supported clusters {w2['pockets_recomputed']['supported_clusters']}",
        "- Verifier rejects missing evidence, booleans-only receipts, hash/protocol/target-set/W2-bundle mismatches, tampered control/pocket rows, missing trusted central anchor, and replayed approval IDs/nonces.",
        f"- Blocked reason: {w2['blocked_reason']}",
        "- Prior-clear correction: legacy reported 219 → corrected 198; 21 removed (14 structural/PB pass); legacy intersection 51 → corrected 37; 4HP7 remains separate UNKNOWN; crystallography pass 87, structural/PB pass 82, PB rejects 5",
        "- Corrected Span B diagnostic scenarios (official K=101 unchanged): "
        + ", ".join(
            f"{name}={scenario.get('cluster_count')} (new_only={scenario.get('new_only_cluster_count')})"
            for name, scenario in (
                post.get("corrected_span_b_sensitivity", {}).get("scenarios", {})
            ).items()
        ),
        "",
        "### W2 control failures",
        "",
        "| Pair | Group | Expected call | Observed call | Gate |",
        "|---|---|---|---|---:|",
    ]
    for row in w2["controls_recomputed"]["failures"]:
        lines.append(
            f"| {row['pair_id']} | {row['group']} | {row['expected_primary_call']} | {row['observed_call']} | {row['gate_pass']} |"
        )
    lines += [
        "",
        "## 2. P1 — All-293 Official Public mmCIF Structure Audit",
        "",
        f"- Official source `{acq['source']}` (`{acq['url_template']}`); requested **{acq['n_requested']}**, present **{acq['n_present']}**, failed/missing **{acq['n_failed']}**; cache `{acq['cache_dir']}` (private, not committed)",
        f"- Frozen procedure: crystallography pass **{struct.get('crystallography_pass_count', 0)}/293**; PoseBusters pass **{struct.get('posebusters_pass_count', 0)}/293**; combined structural+PB pass **{struct.get('structural_pb_pass_count', 0)}/293**",
        f"- Final statuses: `{json.dumps(struct.get('final_status_counts', {}), sort_keys=True)}`",
        f"- Crystallography reject reasons: `{json.dumps(struct.get('crystallography_reject_reason_counts', {}), sort_keys=True)}`",
        f"- PoseBusters not-run/reject reasons: `{json.dumps(struct.get('posebusters_not_run_or_reject_reason_counts', {}), sort_keys=True)}`",
        f"- **4HP7:** `{unknown.get('status')}`; in 293 roster `{unknown.get('included_in_293_roster')}`; not promoted; coordinate download attempted `{unknown.get('coordinate_download_attempted')}`",
        "",
        "## 3. Preliminary Sequence Impact vs Actual Structural Validation",
        "",
        f"- Prior sequence-only preliminary cluster impact (kept separate): 573 baseline = **{post['prior_preliminary_sequence_only']['baseline_573_structure_clusters']}**, 573+293 = **{post['prior_preliminary_sequence_only']['combined_573_plus_293_structure_clusters']}** clusters",
        f"- Actual structural+PB validation: **{post['actual_structural_pb_validation']['structural_pb_pass']}/{post['actual_structural_pb_validation']['denominator']}** pass; prior clear-198 structural+PB pass **{post['actual_structural_pb_validation']['prior_clear_198_structural_pb_pass']}**",
        f"- Post-structural sequence-cluster sensitivity: `{post['post_structural_sequence_cluster_sensitivity'].get('status')}`; combined clusters `{post['post_structural_sequence_cluster_sensitivity'].get('combined_573_plus_structural_pass_early_clusters')}` (diagnostic only; not official K)",
        "- **Official primary K remains 101; final new eligible count is null; no new pocket criterion applied.**",
        "",
        "## 4. R4.1 Readiness and Blockers",
        "",
        "| Blocker | Status | Detail |",
        "|---|---|---|",
    ]
    for blocker in evidence["r41_readiness"]["blockers"]:
        lines.append(
            f"| {blocker['id']} | {blocker['status']} | {blocker['detail']} |"
        )
    lines += [
        "",
        "## 5. Limitations and Non-Sealing Statement",
        "",
    ]
    for item in evidence["limitations"]:
        lines.append(f"- {item}")
    lines += [
        "",
        "No real central approval was issued. No sealing, training, inference, docking, GPU or model execution was performed. All evidence is non-sealing and requires independent central review.",
        "",
    ]
    return "\n".join(lines)


def _clean_tsv(value: Any) -> str:
    text = "" if value is None else str(value)
    return text.replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()


def write_candidate_tsv(path: Path, evidence: Mapping[str, Any], detail: Mapping[str, Any]) -> str:
    rows = detail.get("candidate_rows") or evidence.get("structural_pb_audit", {}).get("candidate_rows", [])
    download_files = detail.get("download", {}).get("files", {})
    structural_results = detail.get("structural_results", {})
    columns = [
        "pdb_id",
        "year",
        "chosen_ligand_ccd",
        "resolution",
        "r_free",
        "initial_release_date",
        "coordinate_status",
        "coordinate_url",
        "coordinate_http_status",
        "download_attempts",
        "coordinate_sha256_gz",
        "coordinate_bytes_gz",
        "coordinate_error",
        "crystallography_status",
        "crystallography_reason",
        "ligand_heavy_atoms",
        "ligand_residue_found",
        "receptor_heavy_atoms",
        "receptor_nonfinite_heavy_atoms",
        "ccd_inventory_status",
        "posebusters_status",
        "posebusters_reason",
        "posebusters_dock_all_pass",
        "posebusters_redock_all_pass",
        "structural_pb_pass",
        "final_status",
        "diagnostic_sequence_exclusion",
        "diagnostic_short_hold",
        "diagnostic_ligand_exclusion",
        "prior_sequence_clear",
        "prior_ligand_clear",
        "prior_clear_198",
        "prior_clear_198_corrected",
        "prior_clear_198_legacy_reported",
        "prior_clear_correction_applied",
        "provenance",
        "limitation",
    ]
    buff = ["\t".join(columns)]
    for row in sorted(rows, key=lambda r: (int(r.get("year", 0)), r["pdb_id"])):
        pid = row["pdb_id"]
        coord = download_files.get(pid, {})
        worker = structural_results.get(pid, {})
        crys = worker.get("crystallography") or {}
        pb = worker.get("posebusters") or {}
        values = [
            pid,
            row.get("year"),
            row.get("chosen_ligand_ccd"),
            row.get("resolution"),
            row.get("r_free"),
            row.get("initial_release_date"),
            row.get("coordinate_status"),
            coord.get("url"),
            coord.get("http_status"),
            coord.get("attempts"),
            coord.get("sha256_gz"),
            coord.get("bytes_gz"),
            coord.get("error"),
            row.get("crystallography_status"),
            row.get("crystallography_reason"),
            crys.get("heavy_atoms"),
            crys.get("ligand_residue_found"),
            crys.get("receptor_heavy_atoms"),
            crys.get("receptor_nonfinite_heavy_atoms"),
            crys.get("ccd_inventory_status"),
            row.get("posebusters_status"),
            row.get("posebusters_reason"),
            (pb.get("dock") or {}).get("all_pass") if isinstance(pb.get("dock"), Mapping) else None,
            (pb.get("redock") or {}).get("all_pass") if isinstance(pb.get("redock"), Mapping) else None,
            row.get("structural_pb_pass"),
            row.get("final_status"),
            row.get("diagnostic_sequence_exclusion"),
            row.get("diagnostic_short_hold"),
            row.get("diagnostic_ligand_exclusion"),
            row.get("prior_sequence_clear"),
            row.get("prior_ligand_clear"),
            row.get("prior_clear_198"),
            row.get("prior_clear_198_corrected"),
            row.get("prior_clear_198_legacy_reported"),
            True,
            f"RCSB public https; cache={coord.get('cache_path')}; fetched={coord.get('fetched_at_utc')}; frozen procedure SHA-bound via prior W3 evidence",
            "Technical crystal/PB self-check only; no new pocket criterion, no official K, no independent pose/affinity claim.",
        ]
        buff.append("\t".join(_clean_tsv(v) for v in values))
    return write_text_atomic(path, "\n".join(buff) + "\n")


def write_correction_diff_tsv(
    path: Path, evidence: Mapping[str, Any]
) -> str:
    """Write only the 21 rows removed by the corrected prior_clear rule."""

    correction = evidence.get("prior_clear_correction") or {}
    removed = set(correction.get("removed_wrongly_included_ids") or [])
    rows = [
        row
        for row in evidence.get("structural_pb_audit", {}).get("candidate_rows", [])
        if row.get("pdb_id") in removed
    ]
    columns = [
        "pdb_id",
        "year",
        "diagnostic_sequence_exclusion",
        "diagnostic_short_hold",
        "diagnostic_ligand_exclusion",
        "prior_clear_198_legacy_reported",
        "prior_clear_198_corrected",
        "structural_pb_pass",
        "final_status",
        "removed_from_legacy_reported_clear_219",
        "removed_from_legacy_intersection_51",
    ]
    buff = ["\t".join(columns)]
    for row in sorted(rows, key=lambda r: (int(r.get("year", 0)), r["pdb_id"])):
        values = [
            row.get("pdb_id"),
            row.get("year"),
            row.get("diagnostic_sequence_exclusion"),
            row.get("diagnostic_short_hold"),
            row.get("diagnostic_ligand_exclusion"),
            True,
            False,
            row.get("structural_pb_pass"),
            row.get("final_status"),
            True,
            row.get("structural_pb_pass"),
        ]
        buff.append("\t".join(_clean_tsv(v) for v in values))
    return write_text_atomic(path, "\n".join(buff) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=_MAX_CPU_WORKERS)
    parser.add_argument("--http-workers", type=int, default=_MAX_HTTP_WORKERS)
    parser.add_argument("--work-root", default=str(_DEFAULT_WORK_ROOT))
    parser.add_argument("--evidence-dir", default=str(_EVIDENCE_DIR))
    parser.add_argument("--w2-evidence-dir", default=None)
    parser.add_argument("--central-approval", default=None)
    parser.add_argument("--central-approval-sha256", default=None)
    parser.add_argument("--ledger-path", default=None)
    parser.add_argument("--force-structure", action="store_true")
    parser.add_argument("--p0-only", action="store_true")
    args = parser.parse_args(argv)
    if args.workers > _MAX_CPU_WORKERS:
        raise SystemExit("workers must be <= 4 (CPU constraint)")
    if args.http_workers > _MAX_HTTP_WORKERS:
        raise SystemExit("http-workers must be <= 2 (polite RCSB rate limit)")
    require(
        "torch" not in sys.modules or sys.modules.get("torch") is None,
        "torch must not be loaded/executed in the W3 audit",
    )
    evidence, detail = build_evidence(
        workers=args.workers,
        http_workers=args.http_workers,
        w2_evidence_dir=args.w2_evidence_dir,
        central_approval_path=args.central_approval,
        trusted_central_approval_sha256=args.central_approval_sha256,
        ledger_path=args.ledger_path,
        work_root=Path(args.work_root),
        evidence_dir=Path(args.evidence_dir),
        force_structure=args.force_structure,
        p0_only=args.p0_only,
    )
    work_dir = Path(args.work_root)
    out_dir = Path(args.evidence_dir)
    evidence_json = out_dir / "central_and_structure_audit.json"
    evidence_md = out_dir / "central_and_structure_audit.md"
    tsv_path = out_dir / "early_candidates_293_structure.tsv"
    detail_path = work_dir / "central_and_structure_detail.json"
    if not args.p0_only:
        tsv_sha = write_candidate_tsv(tsv_path, evidence, detail)
        evidence["structural_pb_audit"]["candidate_tsv_path"] = str(
            tsv_path.relative_to(_REPO_ROOT)
            if tsv_path.is_relative_to(_REPO_ROOT)
            else tsv_path
        )
        evidence["structural_pb_audit"]["candidate_tsv_sha256"] = tsv_sha
        evidence["structural_pb_audit"]["candidate_tsv_rows"] = 293
        diff_path = out_dir / "prior_clear_correction_diff.tsv"
        diff_sha = write_correction_diff_tsv(diff_path, evidence)
        evidence["prior_clear_correction"]["diff_tsv_path"] = str(
            diff_path.relative_to(_REPO_ROOT)
            if diff_path.is_relative_to(_REPO_ROOT)
            else diff_path
        )
        evidence["prior_clear_correction"]["diff_tsv_sha256"] = diff_sha
        evidence["prior_clear_correction"]["diff_tsv_rows"] = 21
    json_sha = write_json_atomic(evidence_json, evidence)
    if args.p0_only:
        p0_md = "\n".join(
            [
                "# Stage 2.5.1 W3 — P0-only verifier run",
                "",
                f"- Status: `{evidence['status']}`",
                f"- W2 source: `{evidence['w2_controls_and_pockets_gate']['w2_source']}`",
                f"- Controls recomputed: {evidence['w2_controls_and_pockets_gate']['controls_recomputed']['n_pass']}/13 passed",
                f"- Blocked: {evidence['w2_controls_and_pockets_gate']['blocked_reason']}",
                "",
            ]
        )
        md_sha = write_text_atomic(evidence_md, p0_md)
    else:
        md_sha = write_text_atomic(evidence_md, render_markdown(evidence))
    detail_sha = write_json_atomic(detail_path, detail)
    manifest = {
        "schema_id": "betelgeuze.step11_stage2_5_2.w3_run_manifest/1.0.0",
        "generated_at_utc": utc_now(),
        "evidence_json": str(evidence_json),
        "evidence_json_sha256": json_sha,
        "evidence_md": str(evidence_md),
        "evidence_md_sha256": md_sha,
        "candidate_tsv": str(tsv_path) if not args.p0_only else None,
        "candidate_tsv_sha256": (
            evidence.get("structural_pb_audit", {}).get("candidate_tsv_sha256")
            if not args.p0_only
            else None
        ),
        "prior_clear_diff_tsv": (
            evidence.get("prior_clear_correction", {}).get("diff_tsv_path")
            if not args.p0_only
            else None
        ),
        "prior_clear_diff_tsv_sha256": (
            evidence.get("prior_clear_correction", {}).get("diff_tsv_sha256")
            if not args.p0_only
            else None
        ),
        "private_detail": str(detail_path),
        "private_detail_sha256": detail_sha,
        "private_work_root": str(work_dir),
        "status": evidence["status"],
        "central_approval_received": False,
        "new_criterion_application_authorized": False,
        "official_primary_K_remains": 101,
        "new_pocket_criterion_applied": False,
        "non_sealing": True,
        "zero_torch": True,
        "zero_docking_training_inference": True,
        "merge_or_push_performed": False,
    }
    write_json_atomic(work_dir / "run_manifest.json", manifest)
    print(
        json.dumps(
            {
                "status": evidence["status"],
                "evidence_json": str(evidence_json),
                "evidence_json_sha256": json_sha,
                "evidence_md_sha256": md_sha,
                "candidate_tsv_sha256": manifest["candidate_tsv_sha256"],
                "private_detail_sha256": detail_sha,
                "controls_recomputed": evidence["w2_controls_and_pockets_gate"]["controls_recomputed"],
                "structural_pb_pass_count": evidence.get("structural_pb_audit", {}).get("structural_pb_pass_count"),
                "coordinate_present": evidence.get("coordinate_acquisition", {}).get("n_present"),
                "coordinate_failed": evidence.get("coordinate_acquisition", {}).get("n_failed"),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
