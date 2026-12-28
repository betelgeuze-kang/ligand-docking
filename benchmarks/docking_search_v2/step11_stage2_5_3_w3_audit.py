#!/usr/bin/env python3
"""Stage 2.5.3 W3 — three-panel W2 control ledger and central approval verifier.

This module independently reconstructs the 31 W2 control rows (old13,
followup9, fresh9) from pinned git objects, recomputes calls and gate
outcomes from raw structural metrics, and verifies the W3 invariants
(293 roster, 219->198, 51->37, 82 structural PB passes, 212 selected-only
clusters).  It never issues an official approval and is fully non-sealing.

No network, no torch, no docking, no training.  All inputs are read from
pinned git blobs or verified local files; every mutation, missing panel,
hash mismatch, ID swap, duplicate, denominator shrink, failure deletion,
mixed-version input, booleans-only approval or reused approval fails closed.
"""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import importlib.util
import io
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

MODULE_DIR = Path(__file__).resolve().parent
REPO_ROOT = MODULE_DIR.parent.parent
WORKTREES_ROOT = REPO_ROOT.parent
DEFAULT_W2_REPO = REPO_ROOT if (REPO_ROOT / ".git").exists() else WORKTREES_ROOT / "step6-wave1-w2"
DEFAULT_EVIDENCE_DIR = MODULE_DIR / "evidence" / "step11_stage2_5_3" / "w3"
DEFAULT_PRIVATE_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_3/w3")

PROTOCOL_PATH = REPO_ROOT / "docs" / "protocols" / "SEALED_R5_PROTOCOL_V2_2.md"
PROTOCOL_SHA256 = "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"
OFFICIAL_K = 101

# Pinned full W2 commit IDs (never abbreviations).
W2_OLD_COMMIT = "81cc4916417178b130b46ca5f477165614ab0311"
W2_FOLLOWUP_COMMIT = "7d2fb5d5c523ad05541b47c8eed2f1055a27a7da"
W2_FRESH_COMMIT = "75adb14861358ccccf818e8a825c717755914220"
W2_FRESH_PREREG_COMMIT = "c955b38a12526c3ca400ec33a6bc7ce00110d3c2"

SEARCH_SCOPE = "mmseqs2_prescreened_candidates_not_exhaustive_all_pairs"
OFFICIAL_K_PRESERVED = 101

EV_OLD = "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2"
EV_FOLLOW = "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2"
EV_FRESH = "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2"
EV_W3_252 = "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w3"

PANEL_FILES = {
    "old_pre_registration": {
        "commit": W2_OLD_COMMIT,
        "path": f"{EV_OLD}/pre_registration.json",
        "expected_sha256": "1bb2522cb31b19c8dfcb88a3fd22c00af16019f645a9003442cd77d4418b1824",
    },
    "old_raw_results": {
        "commit": W2_OLD_COMMIT,
        "path": f"{EV_OLD}/pocket_controls.tsv",
        "expected_sha256": "edf250ea4f4a8d9d1b9fdfc9a6ffbbc58cdf8788366896df52ac4ff026851fbd",
    },
    "followup_pre_registration": {
        "commit": W2_FOLLOWUP_COMMIT,
        "path": f"{EV_FOLLOW}/pre_registration.json",
        "expected_sha256": "e64afc52ad014388fc36f6aec3d406e924c11466ddb31c4cdf4d2e8ee4ac98d1",
    },
    "followup_raw_results": {
        "commit": W2_FOLLOWUP_COMMIT,
        "path": f"{EV_FOLLOW}/new_control_results.tsv",
        "expected_sha256": "dc72e483c6bf26d73ff3c76bbc316341b0d054c1eb41a771bf31381717e4c9ff",
    },
    "fresh_pre_registration": {
        "commit": W2_FRESH_COMMIT,
        "path": f"{EV_FRESH}/pre_registration.json",
        "expected_sha256": "b9f900e50c9ded9759907ab344a1679689960975719b6ceea9fb4b11f4ec3460",
    },
    "fresh_pre_registration_at_prereg_commit": {
        "commit": W2_FRESH_PREREG_COMMIT,
        "path": f"{EV_FRESH}/pre_registration.json",
        "expected_sha256": "b9f900e50c9ded9759907ab344a1679689960975719b6ceea9fb4b11f4ec3460",
    },
    "fresh_raw_results": {
        "commit": W2_FRESH_COMMIT,
        "path": f"{EV_FRESH}/new_control_results.tsv",
        "expected_sha256": "3543f2fb13b0cf3d3171451599024c2b40857862722154327c12d555eece8ac8",
    },
    "control_registry": {
        "commit": W2_FRESH_COMMIT,
        "path": f"{EV_FRESH}/control_registry.tsv",
        "expected_sha256": "71fa1201e148c544c1787185103a79d7ca7768efa33ed7ff445e2ce86f8400a7",
    },
    "control_panel_denominators": {
        "commit": W2_FRESH_COMMIT,
        "path": f"{EV_FRESH}/control_panel_denominators.json",
        "expected_sha256": "4f369dd13a50260efde33073ac54bbc43390ca38dd639386ee78f3caed97268b",
    },
    "sha256_manifest": {
        "commit": W2_FRESH_COMMIT,
        "path": f"{EV_FRESH}/sha256_manifest.json",
        "expected_sha256": "ff509d1386a67d6bb60b6590172979acf1ace1737d690270b8c232df3d91cb70",
    },
    "fresh_control_summary": {
        "commit": W2_FRESH_COMMIT,
        "path": f"{EV_FRESH}/new_control_summary.json",
        "expected_sha256": "60e1d7c3c1ca54b5665751b5c39a30363a1a169e6cca419a04eff84a8ee9599f",
    },
    "fresh_pocket_summary": {
        "commit": W2_FRESH_COMMIT,
        "path": f"{EV_FRESH}/pocket_audit_summary.json",
        "expected_sha256": "9dbe4c0f4b4d597b0df9bb19cd558d802896ba020a5ea871576f10fce89a6a75",
    },
    "followup_updated_cases": {
        "commit": W2_FOLLOWUP_COMMIT,
        "path": f"{EV_FOLLOW}/updated_case_results.tsv",
        "expected_sha256": "46c68f595b7df95e9f76db9df87c62e9b1717fb528d461e1ead5dad7e585fbe5",
    },
    "followup_updated_clusters": {
        "commit": W2_FOLLOWUP_COMMIT,
        "path": f"{EV_FOLLOW}/updated_cluster_results.tsv",
        "expected_sha256": "ff5b90623c6bfe991b245b5e2615d4915090b811d15edb680c7b539d08d324a0",
    },
    "followup_updated_hits": {
        "commit": W2_FOLLOWUP_COMMIT,
        "path": f"{EV_FOLLOW}/updated_hit_calls.tsv",
        "expected_sha256": "106c452f4a8460a153a228fd4ee3d9b0d05d002c636ee5926a0a7c920e70962d",
    },
    "followup_alternative_hits": {
        "commit": W2_FOLLOWUP_COMMIT,
        "path": f"{EV_FOLLOW}/alternative_hit_results.tsv",
        "expected_sha256": "54746f3c60a45f5768b1432e4635ec2c261246a97a07e2708036703144962adc",
    },
}

W3_252_FILES = {
    "w3_audit.json": "4b81e2a3c5466ea70e0d1f6a5dfe3f8c3005ccb3823c242e946fce4b861559f6",
    "central_and_structure_audit.json": "5ed84b55984a8d547e3cd078b4a5c15443e46d957235136365c80e23dc5e6a5a",
    "early_candidates_293_corrected.tsv": "e73ef8f9095eda47215dfb3217689fe70a557e29fb35f7ce384326f7f4b4709f",
    "early_candidates_293_structure.tsv": "d34b8f430f1a10683c1f9839112ec19a30a0a20db29e92ca5f3b648fe94226e8",
    "span_b_selected_only_scenarios.tsv": "b8cf2edb209b74954a1710a89c1b143ce772cb9279e355c6a9ab38a059232062",
    "prior_clear_correction_diff.tsv": "8af4dad92ec68edd77e36f6fcffdf8049618af3c34a0672557038082328bb144",
}

EXPECTED_PANEL_IDS = {
    "stage2_5_old13": [
        "P_01", "P_02", "P_03", "P_04", "P_05", "P_06",
        "N_01", "N_02", "N_03", "N_04", "N_05", "N_06", "N_07",
    ],
    "stage2_5_1_new9": [
        "P_07", "P_08", "P_09", "P_10", "P_11", "N_08", "N_09", "N_10", "N_11",
    ],
    "stage2_5_2_fresh9": [
        "P_12", "P_13", "P_14", "P_15", "N_12", "N_13", "N_14", "N_15", "N_16",
    ],
}
EXPECTED_FAILURES = {
    "stage2_5_old13": ["P_02", "P_03"],
    "stage2_5_1_new9": ["N_10"],
    "stage2_5_2_fresh9": ["N_15"],
    "combined_old13_new9": ["P_02", "P_03", "N_10"],
    "combined_all_31": ["P_02", "P_03", "N_10", "N_15"],
}
EXPECTED_PASS_COUNTS = {
    "stage2_5_old13": (13, 11, 2, 24),
    "stage2_5_1_new9": (9, 8, 1, 18),
    "stage2_5_2_fresh9": (9, 8, 1, 18),
}
GROUP_EXPECTED = {
    "positive_homolog": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "nonhomolog_negative": "NO_DOMAIN_HIT",
    "domain_matched_pocket_discordant_negative": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
}
NONHOMOLOG_OLD_SAFE_CALLS = {
    "NO_DOMAIN_HIT",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "NONCONTACT_CANDIDATE_CHAIN",
}
REMOVED_14 = [
    "3AJK", "3U05", "3U08", "3U0U", "4AGZ", "4AH0", "4AH1",
    "4BE2", "4FXM", "4IJ0", "4ITD", "4NCW", "4O5W", "4O5X",
]
THRESHOLDS = {
    "ca_rmsd_angstrom_max": 4.0,
    "alignment_fraction_resolved_min": 0.5,
    "n_resolved_ca_pairs_min": 40,
    "fraction_within_5A_min": 0.6,
    "pocket_overlap_supported": 0.5,
    "pocket_overlap_partial": 0.2,
}
class AuditError(RuntimeError):
    """Fail-closed error for any missing, malformed, inconsistent or tampered input."""


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_sha256(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    p = Path(path)
    if not p.is_file():
        raise AuditError(f"required file missing: {p}")
    return sha256_bytes(p.read_bytes())


def _display_path(path: str | Path) -> str:
    p = Path(path).resolve()
    try:
        return str(p.relative_to(REPO_ROOT.resolve()))
    except ValueError:
        return str(p)


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise AuditError(msg)


def _git(repo: str | Path, args: Sequence[str]) -> bytes:
    repo_p = Path(repo)
    _require(repo_p.is_dir(), f"git repository missing: {repo_p}")
    try:
        return subprocess.check_output(
            ["git", "-C", str(repo_p), *args],
            stderr=subprocess.PIPE,
            timeout=120,
        )
    except Exception as exc:  # noqa: BLE001 - fail closed with exact context
        raise AuditError(f"git {' '.join(args)} failed: {exc}") from exc


def _require_full_commit(repo: str | Path, commit: str) -> None:
    _require(
        isinstance(commit, str) and len(commit) == 40 and all(c in "0123456789abcdef" for c in commit),
        f"not a full 40-hex commit: {commit!r}",
    )
    out = _git(repo, ["rev-parse", "--verify", f"{commit}^{{commit}}"]).decode().strip()
    _require(out == commit, f"commit object mismatch: {commit} -> {out}")


def git_blob(repo: str | Path, commit: str, path: str) -> bytes:
    _require_full_commit(repo, commit)
    _require(isinstance(path, str) and path and not path.startswith("/") and ".." not in path.split("/"),
             f"invalid repo path: {path!r}")
    return _git(repo, ["show", f"{commit}:{path}"])


def parse_tsv(data: bytes, name: str) -> tuple[list[str], list[dict[str, str]]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AuditError(f"{name}: invalid UTF-8: {exc}") from exc
    lines = text.splitlines()
    _require(len(lines) >= 2, f"{name}: empty or header-only TSV")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    fields = list(reader.fieldnames or [])
    _require(len(fields) > 1, f"{name}: missing header")
    _require(len(fields) == len(set(fields)), f"{name}: duplicate columns")
    rows: list[dict[str, str]] = []
    for lineno, row in enumerate(reader, start=2):
        _require(None not in row, f"{name}:{lineno}: extra columns beyond header")
        _require(all(v is not None for v in row.values()), f"{name}:{lineno}: ragged row")
        rows.append(dict(row))
    _require(rows, f"{name}: no data rows")
    return fields, rows


def parse_json_bytes(data: bytes, name: str) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise AuditError(f"{name}: invalid JSON: {exc}") from exc


def _strict_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value == "1":
            return True
        if value == "0":
            return False
        if value.lower() == "true":
            return True
        if value.lower() == "false":
            return False
        if value.lower() == "true":
            return True
        if value.lower() == "false":
            return False
    raise AuditError(f"{name}: invalid boolean value {value!r}")


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip().upper() in {"", "NA", "NAN", "NONE", "NULL"})


def _strict_float(value: Any, name: str) -> float:
    _require(not _is_missing(value), f"{name}: missing float")
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise AuditError(f"{name}: invalid float {value!r}") from exc
    _require(math.isfinite(out), f"{name}: non-finite float {value!r}")
    return out


def _strict_int(value: Any, name: str) -> int:
    _require(not _is_missing(value), f"{name}: missing int")
    try:
        out = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise AuditError(f"{name}: invalid int {value!r}") from exc
    return out


# ---------------------------------------------------------------------------
# Snapshot loading


def load_panel_snapshot(repo: str | Path = DEFAULT_W2_REPO) -> dict[str, Any]:
    """Load all pinned W2 panel inputs from git objects only (zero network)."""
    repo_p = str(repo)
    _require_full_commit(repo_p, W2_OLD_COMMIT)
    _require_full_commit(repo_p, W2_FOLLOWUP_COMMIT)
    _require_full_commit(repo_p, W2_FRESH_COMMIT)
    _require_full_commit(repo_p, W2_FRESH_PREREG_COMMIT)
    files: dict[str, dict[str, Any]] = {}
    for key, meta in PANEL_FILES.items():
        data = git_blob(repo_p, meta["commit"], meta["path"])
        files[key] = {
            "commit": meta["commit"],
            "path": meta["path"],
            "bytes": data,
            "expected_sha256": meta["expected_sha256"],
        }
    protocol_bytes = PROTOCOL_PATH.read_bytes() if PROTOCOL_PATH.is_file() else b""
    return {
        "repo": repo_p,
        "commits": {
            "w2_old": W2_OLD_COMMIT,
            "w2_followup": W2_FOLLOWUP_COMMIT,
            "w2_fresh": W2_FRESH_COMMIT,
            "w2_fresh_prereg": W2_FRESH_PREREG_COMMIT,
        },
        "files": files,
        "protocol_bytes": protocol_bytes,
    }


def _file_bytes(snapshot: Mapping[str, Any], key: str) -> bytes:
    files = snapshot.get("files")
    _require(isinstance(files, Mapping), "snapshot missing files mapping")
    entry = files.get(key)
    _require(isinstance(entry, Mapping), f"missing required panel input: {key}")
    data = entry.get("bytes")
    _require(isinstance(data, (bytes, bytearray)) and len(data) > 0, f"missing bytes for {key}")
    actual = sha256_bytes(bytes(data))
    expected = entry.get("expected_sha256")
    _require(isinstance(expected, str) and len(expected) == 64, f"{key}: missing expected sha256")
    _require(actual == expected, f"{key}: SHA-256 mismatch ({actual} != {expected})")
    return bytes(data)


def verify_protocol(snapshot: Mapping[str, Any]) -> str:
    data = snapshot.get("protocol_bytes")
    _require(isinstance(data, (bytes, bytearray)) and len(data) > 0, "protocol file missing")
    actual = sha256_bytes(bytes(data))
    _require(actual == PROTOCOL_SHA256, f"frozen Protocol v2.2 SHA mismatch: {actual}")
    return actual


def verify_manifest(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    manifest_bytes = _file_bytes(snapshot, "sha256_manifest")
    manifest = parse_json_bytes(manifest_bytes, "sha256_manifest.json")
    _require(isinstance(manifest, dict), "manifest must be object")
    entries = manifest.get("files")
    _require(isinstance(entries, list) and entries, "manifest files list missing")
    seen: set[tuple[str, str]] = set()
    repo_verified = 0
    external_verified = 0
    external_absent: list[str] = []
    manifest_by_path: dict[str, list[dict[str, Any]]] = {}
    repo = str(snapshot.get("repo", DEFAULT_W2_REPO))
    for idx, entry in enumerate(entries):
        _require(isinstance(entry, dict), f"manifest entry {idx} not object")
        path = entry.get("path")
        role = entry.get("role")
        digest = entry.get("sha256")
        size = entry.get("bytes")
        _require(isinstance(path, str) and path, f"manifest entry {idx} invalid path")
        _require(isinstance(role, str) and role, f"manifest entry {idx} invalid role")
        _require(isinstance(digest, str) and len(digest) == 64, f"manifest entry {idx} invalid sha")
        _require(isinstance(size, int) and size >= 0, f"manifest entry {idx} invalid bytes")
        key = (role, path)
        _require(key not in seen, f"duplicate manifest entry: {key}")
        seen.add(key)
        manifest_by_path.setdefault(path, []).append(entry)
        if path.startswith("benchmarks/") or path.startswith("docs/"):
            blob = git_blob(repo, W2_FRESH_COMMIT, path)
            _require(len(blob) == size, f"manifest bytes mismatch for {path}")
            _require(sha256_bytes(blob) == digest, f"manifest SHA mismatch for {path}")
            repo_verified += 1
        else:
            local = Path(path)
            if local.is_file():
                data = local.read_bytes()
                _require(len(data) == size, f"local manifest bytes mismatch for {path}")
                _require(sha256_bytes(data) == digest, f"local manifest SHA mismatch for {path}")
                external_verified += 1
            else:
                external_absent.append(path)
    required = {
        f"{EV_OLD}/pre_registration.json",
        f"{EV_OLD}/pocket_controls.tsv",
        f"{EV_OLD}/pocket_audit_summary.json",
        f"{EV_FOLLOW}/pre_registration.json",
        f"{EV_FOLLOW}/new_control_results.tsv",
        f"{EV_FRESH}/pre_registration.json",
        f"{EV_FRESH}/control_registry.tsv",
        f"{EV_FRESH}/new_control_results.tsv",
        f"{EV_FRESH}/control_panel_denominators.json",
        f"{EV_FRESH}/new_control_summary.json",
        "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md",
    }
    missing_required = sorted(required - set(manifest_by_path))
    _require(not missing_required, f"manifest missing required entries: {missing_required}")
    return {
        "manifest_sha256": sha256_bytes(manifest_bytes),
        "entry_count": len(entries),
        "repo_entries_verified": repo_verified,
        "external_entries_verified": external_verified,
        "external_entries_absent": external_absent,
        "required_paths_present": True,
        "manifest_verified": True,
        "entries_by_path": manifest_by_path,
    }


# ---------------------------------------------------------------------------
# Pre-registration parsing


def _extract_pre_registration_pairs(panel_id: str, pre: Any) -> dict[str, dict[str, Any]]:
    _require(isinstance(pre, dict), f"{panel_id}: pre-registration must be object")
    if panel_id == "stage2_5_old13":
        cp = pre.get("control_panel")
        _require(isinstance(cp, dict), "old pre-registration missing control_panel")
        mapping = [
            ("positive_homolog_pairs", "positive_homolog"),
            ("nonhomolog_negative_pairs", "nonhomolog_negative"),
            ("domain_matched_pocket_discordant_negative_pairs", "domain_matched_pocket_discordant_negative"),
        ]
        raw_pairs = []
        for key, group in mapping:
            items = cp.get(key)
            _require(isinstance(items, list) and items, f"old pre-registration missing {key}")
            for item in items:
                _require(isinstance(item, dict), f"old pre-registration {key} item invalid")
                raw_pairs.append((group, item))
    elif panel_id == "stage2_5_1_new9":
        cp = pre.get("control_panel_independent_v1")
        _require(isinstance(cp, dict), "followup pre-registration missing control_panel_independent_v1")
        mapping = [
            ("positive_homolog_pairs", "positive_homolog"),
            ("nonhomolog_negative_pairs", "nonhomolog_negative"),
            ("domain_matched_pocket_discordant_negative_pairs", "domain_matched_pocket_discordant_negative"),
        ]
        raw_pairs = []
        for key, group in mapping:
            items = cp.get(key)
            _require(isinstance(items, list) and items, f"followup pre-registration missing {key}")
            for item in items:
                _require(isinstance(item, dict), f"followup pre-registration {key} item invalid")
                raw_pairs.append((group, item))
    elif panel_id == "stage2_5_2_fresh9":
        cp = pre.get("new_control_panel_rule")
        _require(isinstance(cp, dict), "fresh pre-registration missing new_control_panel_rule")
        items = cp.get("pairs")
        _require(isinstance(items, list) and items, "fresh pre-registration missing pairs")
        raw_pairs = []
        for item in items:
            _require(isinstance(item, dict), "fresh pre-registration pair invalid")
            group = item.get("group")
            _require(group in GROUP_EXPECTED, f"fresh pre-registration invalid group {group!r}")
            raw_pairs.append((group, item))
    else:
        raise AuditError(f"unknown panel_id: {panel_id}")

    out: dict[str, dict[str, Any]] = {}
    for group, item in raw_pairs:
        pair_id = item.get("pair_id")
        expected = item.get("expected_primary_call")
        _require(isinstance(pair_id, str) and pair_id, f"{panel_id}: missing pair_id")
        _require(pair_id not in out, f"{panel_id}: duplicate pre-registered pair_id {pair_id}")
        _require(expected == GROUP_EXPECTED[group], f"{panel_id}/{pair_id}: unexpected expected_primary_call {expected!r}")
        record = {
            "panel_id": panel_id,
            "pair_id": pair_id,
            "group": group,
            "query_pdb": item.get("query_pdb"),
            "reference_pdb": item.get("reference_pdb"),
            "expected_primary_call": expected,
        }
        for key in ("query_ligand_ccd", "reference_ligand_ccd", "query_target_ligand_ccd",
                    "reference_target_ligand_ccd", "query_ligand_role", "reference_ligand_role",
                    "query_cif_sha256", "reference_cif_sha256"):
            if key in item:
                record[key] = item[key]
        out[pair_id] = record
    return out


# ---------------------------------------------------------------------------
# Raw observation recomputation


def _metric_column_map(panel_id: str) -> dict[str, str]:
    if panel_id == "stage2_5_old13":
        return {
            "query_contacts": "query_contact_residues",
            "reference_contacts": "reference_contact_residues",
            "n_resolved": "n_resolved_ca_pairs",
            "alignment_fraction": "alignment_fraction_resolved",
            "ca_rmsd": "ca_rmsd_angstrom",
            "frac_within_5": "fraction_ca_within_5a",
            "domain_supported": "domain_structurally_supported",
            "n_both_contact": "n_both_contact",
            "overlap": "primary_pocket_overlap",
            "query_ligand_ccd": "query_ligand_ccd",
            "reference_ligand_ccd": "reference_ligand_ccd",
        }
    if panel_id == "stage2_5_1_new9":
        return {
            "query_contacts": "n_query_contacts",
            "reference_contacts": "n_reference_contacts",
            "n_resolved": "n_resolved_ca_pairs",
            "alignment_fraction": "alignment_fraction_resolved",
            "ca_rmsd": "ca_rmsd_angstrom",
            "frac_within_5": "fraction_of_resolved_ca_pairs_within_5A",
            "domain_supported": "domain_structurally_supported",
            "n_both_contact": "n_aligned_pair_both_contact",
            "overlap": "primary_pocket_overlap",
            "query_ligand_ccd": "q_ligand_ccd",
            "reference_ligand_ccd": "r_ligand_ccd",
        }
    if panel_id == "stage2_5_2_fresh9":
        return {
            "query_contacts": "query_contact_residues",
            "reference_contacts": "reference_contact_residues",
            "n_resolved": "n_resolved_ca_pairs",
            "alignment_fraction": "alignment_fraction_resolved",
            "ca_rmsd": "ca_rmsd_angstrom",
            "frac_within_5": "fraction_ca_within_5A",
            "domain_supported": "domain_structurally_supported",
            "n_both_contact": "n_both_contact",
            "overlap": "primary_pocket_overlap",
            "query_ligand_ccd": "query_ligand_ccd",
            "reference_ligand_ccd": "reference_ligand_ccd",
        }
    raise AuditError(f"unknown panel_id: {panel_id}")


def recompute_observed_call(panel_id: str, raw: Mapping[str, Any]) -> dict[str, Any]:
    """Independently recompute expected call, observed call and domain support from raw metrics."""
    cols = _metric_column_map(panel_id)
    for key in ("query_contacts", "reference_contacts", "n_resolved", "alignment_fraction",
                "ca_rmsd", "frac_within_5", "domain_supported", "n_both_contact", "overlap"):
        _require(cols[key] in raw, f"{panel_id}: missing raw column {cols[key]}")
    unresolved = raw.get("unresolved_reason", "NA")
    unresolved_clean = None if _is_missing(unresolved) else str(unresolved).strip()
    metric_keys = ("n_resolved", "alignment_fraction", "ca_rmsd", "frac_within_5", "domain_supported", "overlap")
    missing_metrics = [_is_missing(raw[cols[k]]) for k in metric_keys]
    if all(missing_metrics):
        query_contacts = (
            None if _is_missing(raw[cols["query_contacts"]])
            else _strict_int(raw[cols["query_contacts"]], f"{raw.get('pair_id')}:query_contacts")
        )
        reference_contacts = (
            None if _is_missing(raw[cols["reference_contacts"]])
            else _strict_int(raw[cols["reference_contacts"]], f"{raw.get('pair_id')}:reference_contacts")
        )
        n_both = (
            None if _is_missing(raw[cols["n_both_contact"]])
            else _strict_int(raw[cols["n_both_contact"]], f"{raw.get('pair_id')}:n_both_contact")
        )
        for value in (query_contacts, reference_contacts, n_both):
            if value is not None:
                _require(value >= 0, f"{raw.get('pair_id')}: negative contact count")
        if None not in (query_contacts, reference_contacts, n_both):
            _require(n_both <= min(query_contacts, reference_contacts),
                     f"{raw.get('pair_id')}: n_both_contact exceeds contact counts")
        if unresolved_clean:
            call = "UNRESOLVED_DATA"
            domain_supported = False
            metrics_present = False
        else:
            call = "NO_DOMAIN_HIT"
            domain_supported = False
            metrics_present = False
        return {
            "observed_call_recomputed": call,
            "domain_structurally_supported_recomputed": domain_supported,
            "domain_metrics_present": metrics_present,
            "n_resolved_ca_pairs": None,
            "alignment_fraction_resolved": None,
            "ca_rmsd_angstrom": None,
            "fraction_within_5A": None,
            "query_contact_residues": query_contacts,
            "reference_contact_residues": reference_contacts,
            "n_both_contact": n_both,
            "primary_pocket_overlap": None,
            "unresolved_reason": unresolved_clean,
            "thresholds": dict(THRESHOLDS),
        }
    _require(all(not m for m in missing_metrics),
             f"{raw.get('pair_id')}: partial domain metrics are not accepted")
    _require(not _is_missing(raw[cols["query_contacts"]])
             and not _is_missing(raw[cols["reference_contacts"]])
             and not _is_missing(raw[cols["n_both_contact"]]),
             f"{raw.get('pair_id')}: contact metrics missing while domain metrics present")
    query_contacts = _strict_int(raw[cols["query_contacts"]], f"{raw.get('pair_id')}:query_contacts")
    reference_contacts = _strict_int(raw[cols["reference_contacts"]], f"{raw.get('pair_id')}:reference_contacts")
    n_both = _strict_int(raw[cols["n_both_contact"]], f"{raw.get('pair_id')}:n_both_contact")
    _require(query_contacts >= 0 and reference_contacts >= 0 and n_both >= 0,
             f"{raw.get('pair_id')}: negative contact count")
    _require(n_both <= min(query_contacts, reference_contacts),
             f"{raw.get('pair_id')}: n_both_contact exceeds contact counts")
    n_resolved = _strict_int(raw[cols["n_resolved"]], f"{raw.get('pair_id')}:n_resolved")
    alignment = _strict_float(raw[cols["alignment_fraction"]], f"{raw.get('pair_id')}:alignment_fraction")
    rmsd = _strict_float(raw[cols["ca_rmsd"]], f"{raw.get('pair_id')}:ca_rmsd")
    frac5 = _strict_float(raw[cols["frac_within_5"]], f"{raw.get('pair_id')}:frac_within_5")
    overlap = _strict_float(raw[cols["overlap"]], f"{raw.get('pair_id')}:overlap")
    stored_domain_supported = _strict_bool(raw[cols["domain_supported"]], f"{raw.get('pair_id')}:domain_supported")
    _require(0.0 <= alignment <= 1.0 + 1e-12, f"{raw.get('pair_id')}: alignment_fraction out of bounds")
    _require(0.0 <= frac5 <= 1.0 + 1e-12, f"{raw.get('pair_id')}: fraction_within_5 out of bounds")
    _require(0.0 <= overlap <= 1.0 + 1e-12, f"{raw.get('pair_id')}: primary_pocket_overlap out of bounds")
    _require(n_resolved >= 0 and rmsd >= 0.0, f"{raw.get('pair_id')}: negative structural metric")
    domain_supported = bool(
        n_resolved >= THRESHOLDS["n_resolved_ca_pairs_min"]
        and alignment >= THRESHOLDS["alignment_fraction_resolved_min"]
        and rmsd <= THRESHOLDS["ca_rmsd_angstrom_max"]
        and frac5 >= THRESHOLDS["fraction_within_5A_min"]
    )
    _require(
        stored_domain_supported == domain_supported,
        f"{raw.get('pair_id')}: stored domain_structurally_supported={stored_domain_supported} "
        f"!= recomputed {domain_supported}",
    )
    if unresolved_clean:
        call = "UNRESOLVED_DATA"
    elif query_contacts == 0:
        call = "NONCONTACT_CANDIDATE_CHAIN"
    elif domain_supported:
        if overlap >= THRESHOLDS["pocket_overlap_supported"]:
            call = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        elif overlap >= THRESHOLDS["pocket_overlap_partial"]:
            call = "PARTIAL_DOMAIN_POCKET_OVERLAP"
        else:
            call = "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    else:
        if overlap >= THRESHOLDS["pocket_overlap_supported"]:
            call = "INDETERMINATE_WEAK_DOMAIN_POCKET"
        else:
            call = "WEAK_DOMAIN_NO_POCKET_SUPPORT"
    return {
        "observed_call_recomputed": call,
        "domain_structurally_supported_recomputed": domain_supported,
        "domain_metrics_present": True,
        "n_resolved_ca_pairs": n_resolved,
        "alignment_fraction_resolved": alignment,
        "ca_rmsd_angstrom": rmsd,
        "fraction_within_5A": frac5,
        "query_contact_residues": query_contacts,
        "reference_contact_residues": reference_contacts,
        "n_both_contact": n_both,
        "primary_pocket_overlap": overlap,
        "unresolved_reason": unresolved_clean,
        "thresholds": dict(THRESHOLDS),
    }


def recompute_gate(panel_id: str, group: str, observed_call: str, expected_call: str) -> dict[str, Any]:
    expected_match = observed_call == expected_call
    if panel_id in {"stage2_5_old13", "stage2_5_1_new9"}:
        if group == "positive_homolog":
            gate_pass = observed_call == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            rule = "observed_call == SUPPORTED_DOMAIN_POCKET_OVERLAP"
        elif group == "nonhomolog_negative":
            gate_pass = observed_call in NONHOMOLOG_OLD_SAFE_CALLS
            rule = "observed_call in OLD_SAFE_CALLS"
        elif group == "domain_matched_pocket_discordant_negative":
            gate_pass = observed_call == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
            rule = "observed_call == DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
        else:
            raise AuditError(f"{panel_id}: unknown group {group!r}")
    elif panel_id == "stage2_5_2_fresh9":
        gate_pass = observed_call == GROUP_EXPECTED.get(group)
        rule = f"strict exact expected call for {group}"
        if group not in GROUP_EXPECTED:
            raise AuditError(f"{panel_id}: unknown group {group!r}")
    else:
        raise AuditError(f"unknown panel_id: {panel_id}")
    return {
        "expected_match_recomputed": expected_match,
        "gate_pass_recomputed": bool(gate_pass),
        "gate_rule_recomputed": rule,
    }


# ---------------------------------------------------------------------------
# Panel verification / central 31-row ledger


def _raw_rows_by_pair(
    panel_id: str,
    raw_rows: list[dict[str, str]],
    expected_pairs: Mapping[str, dict[str, Any]],
) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for row in raw_rows:
        pair_id = row.get("pair_id")
        _require(isinstance(pair_id, str) and pair_id, f"{panel_id}: raw row missing pair_id")
        _require(pair_id not in out, f"{panel_id}: duplicate raw pair_id {pair_id}")
        _require(pair_id in expected_pairs, f"{panel_id}: unexpected raw pair_id {pair_id}")
        pre = expected_pairs[pair_id]
        for field in ("group", "query_pdb", "reference_pdb", "expected_primary_call"):
            _require(row.get(field) == pre[field], f"{panel_id}/{pair_id}: raw {field} mismatch with pre-registration")
        if panel_id == "stage2_5_2_fresh9":
            _require(row.get("panel_id") == panel_id, f"{panel_id}/{pair_id}: raw panel_id mismatch")
            _require(row.get("control_uid") == f"{panel_id}::{pair_id}",
                     f"{panel_id}/{pair_id}: raw control_uid mismatch")
        ligand_columns = {
            "query_ligand_ccd": "query_target_ligand_ccd" if panel_id == "stage2_5_1_new9" else "query_ligand_ccd",
            "reference_ligand_ccd": (
                "reference_target_ligand_ccd" if panel_id == "stage2_5_1_new9" else "reference_ligand_ccd"
            ),
        }
        for pre_key, raw_col in ligand_columns.items():
            if pre_key in pre:
                _require(row.get(raw_col) == pre[pre_key],
                         f"{panel_id}/{pair_id}: ligand CCD mismatch ({raw_col})")
        out[pair_id] = row
    _require(set(out) == set(expected_pairs),
             f"{panel_id}: raw pair set mismatch; missing={sorted(set(expected_pairs)-set(out))}")
    return out


def _registry_rows_by_key(registry_rows: list[dict[str, str]]) -> dict[tuple[str, str], dict[str, str]]:
    out: dict[tuple[str, str], dict[str, str]] = {}
    for row in registry_rows:
        panel_id = row.get("panel_id")
        pair_id = row.get("pair_id")
        _require(isinstance(panel_id, str) and panel_id, "registry row missing panel_id")
        _require(isinstance(pair_id, str) and pair_id, "registry row missing pair_id")
        key = (panel_id, pair_id)
        _require(key not in out, f"duplicate registry composite key: {key}")
        expected_uid = f"{panel_id}::{pair_id}"
        _require(row.get("control_uid") == expected_uid, f"registry control_uid mismatch for {key}")
        out[key] = row
    return out


def _failure_cause(row: Mapping[str, Any]) -> dict[str, Any]:
    pair_id = row["pair_id"]
    observed = row["observed_call_recomputed"]
    expected = row["expected_primary_call"]
    metrics = row["metrics"]
    out: dict[str, Any] = {
        "pair_id": pair_id,
        "panel_id": row["panel_id"],
        "expected_call": expected,
        "observed_call": observed,
        "n_resolved_ca_pairs": metrics.get("n_resolved_ca_pairs"),
        "alignment_fraction_resolved": metrics.get("alignment_fraction_resolved"),
        "ca_rmsd_angstrom": metrics.get("ca_rmsd_angstrom"),
        "fraction_within_5A": metrics.get("fraction_within_5A"),
        "primary_pocket_overlap": metrics.get("primary_pocket_overlap"),
        "query_contact_residues": metrics.get("query_contact_residues"),
        "domain_structurally_supported": metrics.get("domain_structurally_supported_recomputed"),
        "failure_class": "ACTUAL_CONTROL_FAILURE",
    }
    if pair_id == "P_02":
        out["cause_code"] = "INSUFFICIENT_PRIMARY_POCKET_OVERLAP"
        out["cause"] = "domain supported but overlap 0.265873 < 0.5 (>= 0.2 -> PARTIAL)"
    elif pair_id == "P_03":
        out["cause_code"] = "DOMAIN_UNSUPPORTED_DUE_TO_CA_RMSD"
        out["cause"] = "overlap 0.885350 >= 0.5 but domain unsupported because CA RMSD 4.084668 > 4.0 A"
    elif pair_id == "N_10":
        out["cause_code"] = "DOMAIN_UNSUPPORTED_DUE_TO_CA_RMSD"
        out["cause"] = "CA RMSD 5.028837 > 4.0 A makes domain unsupported; overlap 0.0 -> WEAK_DOMAIN_NO_POCKET_SUPPORT"
    elif pair_id == "N_15":
        out["cause_code"] = "POCKET_OVERLAP_ABOVE_SUPPORTED_THRESHOLD"
        out["cause"] = "domain supported and overlap 0.514706 >= 0.5 -> SUPPORTED instead of registered DOMAIN_ALIGNED"
        out["alternate_position_overlap"] = 0.0
        out["alternate_position_used_as_substitute"] = False
        out["registered_failure_preserved"] = True
    else:
        out["cause_code"] = "UNEXPECTED_FAILURE"
        out["cause"] = f"unexpected transition {expected} -> {observed}"
    return out


def verify_panels(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Verify all three panels and build the recomputed 31-row ledger."""
    verify_protocol(snapshot)
    manifest_info = verify_manifest(snapshot)

    old_pre = parse_json_bytes(_file_bytes(snapshot, "old_pre_registration"), "old_pre_registration.json")
    follow_pre = parse_json_bytes(_file_bytes(snapshot, "followup_pre_registration"), "followup_pre_registration.json")
    fresh_pre = parse_json_bytes(_file_bytes(snapshot, "fresh_pre_registration"), "fresh_pre_registration.json")
    fresh_pre_at_c955 = _file_bytes(snapshot, "fresh_pre_registration_at_prereg_commit")
    _require(fresh_pre_at_c955 == _file_bytes(snapshot, "fresh_pre_registration"),
             "fresh pre-registration blob differs between pinned prereg commit and fresh HEAD")
    old_raw_bytes = _file_bytes(snapshot, "old_raw_results")
    follow_raw_bytes = _file_bytes(snapshot, "followup_raw_results")
    fresh_raw_bytes = _file_bytes(snapshot, "fresh_raw_results")
    registry_bytes = _file_bytes(snapshot, "control_registry")
    denominators_bytes = _file_bytes(snapshot, "control_panel_denominators")
    summary_bytes = _file_bytes(snapshot, "fresh_control_summary")
    # Ensure non-panel supporting files pin their hashes too.
    _file_bytes(snapshot, "followup_updated_cases")
    _file_bytes(snapshot, "followup_updated_clusters")
    _file_bytes(snapshot, "followup_updated_hits")
    _file_bytes(snapshot, "followup_alternative_hits")
    _file_bytes(snapshot, "fresh_pocket_summary")

    pre_pairs = {
        "stage2_5_old13": _extract_pre_registration_pairs("stage2_5_old13", old_pre),
        "stage2_5_1_new9": _extract_pre_registration_pairs("stage2_5_1_new9", follow_pre),
        "stage2_5_2_fresh9": _extract_pre_registration_pairs("stage2_5_2_fresh9", fresh_pre),
    }
    raw_specs = {
        "stage2_5_old13": (old_raw_bytes, "old_raw_results", 13),
        "stage2_5_1_new9": (follow_raw_bytes, "followup_raw_results", 9),
        "stage2_5_2_fresh9": (fresh_raw_bytes, "fresh_raw_results", 9),
    }
    raw_headers: dict[str, list[str]] = {}
    raw_rows_by_panel: dict[str, dict[str, dict[str, str]]] = {}
    for panel_id, (data, name, expected_count) in raw_specs.items():
        cols, rows = parse_tsv(data, name)
        _require(len(rows) == expected_count, f"{panel_id}: expected {expected_count} raw rows, got {len(rows)}")
        _require(len(pre_pairs[panel_id]) == expected_count,
                 f"{panel_id}: expected {expected_count} pre-registered pairs")
        _require(set(pair_id for pair_id in pre_pairs[panel_id]) == set(EXPECTED_PANEL_IDS[panel_id]),
                 f"{panel_id}: pre-registered pair ID roster mismatch")
        raw_headers[panel_id] = cols
        raw_rows_by_panel[panel_id] = _raw_rows_by_pair(panel_id, rows, pre_pairs[panel_id])

    # Registry covers the first 22 rows; fresh rows are standalone and must not be in registry.
    reg_cols, reg_rows = parse_tsv(registry_bytes, "control_registry.tsv")
    _require(len(reg_rows) == 22, f"control_registry.tsv must have 22 rows, got {len(reg_rows)}")
    registry = _registry_rows_by_key(reg_rows)
    expected_registry_keys = {
        ("stage2_5_old13", pair_id) for pair_id in pre_pairs["stage2_5_old13"]
    } | {
        ("stage2_5_1_new9", pair_id) for pair_id in pre_pairs["stage2_5_1_new9"]
    }
    _require(set(registry) == expected_registry_keys,
             "control_registry.tsv composite-key set does not equal old13+followup9")

    ledger_rows: list[dict[str, Any]] = []
    for panel_id in ("stage2_5_old13", "stage2_5_1_new9", "stage2_5_2_fresh9"):
        source_commit = {
            "stage2_5_old13": snapshot["commits"]["w2_old"],
            "stage2_5_1_new9": snapshot["commits"]["w2_followup"],
            "stage2_5_2_fresh9": snapshot["commits"]["w2_fresh"],
        }[panel_id]
        pre_path = {
            "stage2_5_old13": f"{EV_OLD}/pre_registration.json",
            "stage2_5_1_new9": f"{EV_FOLLOW}/pre_registration.json",
            "stage2_5_2_fresh9": f"{EV_FRESH}/pre_registration.json",
        }[panel_id]
        raw_path = {
            "stage2_5_old13": f"{EV_OLD}/pocket_controls.tsv",
            "stage2_5_1_new9": f"{EV_FOLLOW}/new_control_results.tsv",
            "stage2_5_2_fresh9": f"{EV_FRESH}/new_control_results.tsv",
        }[panel_id]
        pre_sha = {
            "stage2_5_old13": snapshot["files"]["old_pre_registration"]["expected_sha256"],
            "stage2_5_1_new9": snapshot["files"]["followup_pre_registration"]["expected_sha256"],
            "stage2_5_2_fresh9": snapshot["files"]["fresh_pre_registration"]["expected_sha256"],
        }[panel_id]
        raw_sha = {
            "stage2_5_old13": snapshot["files"]["old_raw_results"]["expected_sha256"],
            "stage2_5_1_new9": snapshot["files"]["followup_raw_results"]["expected_sha256"],
            "stage2_5_2_fresh9": snapshot["files"]["fresh_raw_results"]["expected_sha256"],
        }[panel_id]
        for pair_id in EXPECTED_PANEL_IDS[panel_id]:
            pre = pre_pairs[panel_id][pair_id]
            raw = raw_rows_by_panel[panel_id][pair_id]
            recomputed = recompute_observed_call(panel_id, raw)
            observed = recomputed["observed_call_recomputed"]
            stored_observed = raw.get("observed_call")
            _require(stored_observed == observed,
                     f"{panel_id}/{pair_id}: raw observed_call={stored_observed!r} != recomputed {observed!r}")
            gate = recompute_gate(panel_id, pre["group"], observed, pre["expected_primary_call"])
            raw_expected_match = _strict_bool(raw.get("expected_match"), f"{panel_id}/{pair_id}:raw.expected_match")
            raw_gate_pass = _strict_bool(raw.get("gate_pass"), f"{panel_id}/{pair_id}:raw.gate_pass")
            _require(raw_expected_match == gate["expected_match_recomputed"],
                     f"{panel_id}/{pair_id}: raw expected_match mismatch with recomputation")
            _require(raw_gate_pass == gate["gate_pass_recomputed"],
                     f"{panel_id}/{pair_id}: raw gate_pass mismatch with recomputation")
            # W2 registry hashes the raw row with Python's default JSON separators.
            raw_row_sha = sha256_bytes(json.dumps(raw, sort_keys=True).encode("utf-8"))
            if panel_id in {"stage2_5_old13", "stage2_5_1_new9"}:
                reg = registry.get((panel_id, pair_id))
                _require(reg is not None, f"{panel_id}/{pair_id}: missing control_registry row")
                followup_alias = {
                    "query_selected_chain": "q_selected_chain",
                    "reference_selected_chain": "r_selected_chain",
                    "query_ligand_ccd": "q_ligand_ccd",
                    "reference_ligand_ccd": "r_ligand_ccd",
                    "query_ligand_role": "q_ligand_role",
                    "reference_ligand_role": "r_ligand_role",
                    "query_contact_residues": "n_query_contacts",
                    "reference_contact_residues": "n_reference_contacts",
                    "n_both_contact": "n_aligned_pair_both_contact",
                }
                if panel_id == "stage2_5_1_new9":
                    fields_to_compare = [
                        "group", "query_pdb", "reference_pdb", "expected_primary_call",
                        "observed_call", "expected_match", "gate_pass", "gate_rule",
                        "query_selected_chain", "reference_selected_chain",
                        "query_ligand_ccd", "reference_ligand_ccd",
                        "query_ligand_role", "reference_ligand_role",
                        "query_contact_residues", "reference_contact_residues",
                        "n_both_contact",
                        "n_resolved_ca_pairs", "alignment_fraction_resolved",
                        "ca_rmsd_angstrom", "domain_structurally_supported",
                        "primary_pocket_overlap", "unresolved_reason",
                    ]
                else:
                    fields_to_compare = [
                        "group", "query_pdb", "reference_pdb", "expected_primary_call",
                        "observed_call", "expected_match", "gate_pass", "gate_rule",
                        "query_selected_chain", "reference_selected_chain",
                        "query_ligand_ccd", "reference_ligand_ccd",
                        "query_ligand_role", "reference_ligand_role",
                        "query_contact_residues", "reference_contact_residues",
                        "n_resolved_ca_pairs", "alignment_fraction_resolved",
                        "ca_rmsd_angstrom", "domain_structurally_supported",
                        "primary_pocket_overlap", "unresolved_reason",
                    ]
                for field in fields_to_compare:
                    raw_alias = followup_alias.get(field, field) if panel_id == "stage2_5_1_new9" else field
                    if field in reg and raw_alias in raw:
                        if field == "domain_structurally_supported":
                            if _is_missing(reg[field]) and _is_missing(raw[raw_alias]):
                                pass
                            else:
                                reg_b = _strict_bool(reg[field], f"registry {panel_id}/{pair_id}:{field}")
                                raw_b = _strict_bool(raw[raw_alias], f"raw {panel_id}/{pair_id}:{field}")
                                _require(reg_b == raw_b, f"{panel_id}/{pair_id}: registry {field} mismatch")
                        else:
                            _require(str(reg[field]) == str(raw[raw_alias]),
                                     f"{panel_id}/{pair_id}: registry {field}={reg[field]!r} != raw {raw[raw_alias]!r}")
                reg_commit = reg.get("source_commit")
                _require(
                    isinstance(reg_commit, str)
                    and len(reg_commit) >= 8
                    and source_commit.startswith(reg_commit),
                    f"{panel_id}/{pair_id}: registry source_commit mismatch with pinned full commit",
                )
                _require(reg.get("source_evidence_path") == raw_path,
                         f"{panel_id}/{pair_id}: registry source_evidence_path mismatch")
                _require(reg.get("source_pre_registration_path") == pre_path,
                         f"{panel_id}/{pair_id}: registry source_pre_registration_path mismatch")
                _require(reg.get("source_pre_registration_sha256") == pre_sha,
                         f"{panel_id}/{pair_id}: registry source_pre_registration_sha256 mismatch")
                _require(reg.get("source_file_sha256") == raw_sha,
                         f"{panel_id}/{pair_id}: registry source_file_sha256 mismatch")
                _require(reg.get("source_row_sha256") == raw_row_sha,
                         f"{panel_id}/{pair_id}: registry source_row_sha256 mismatch with raw row")
                _require(_strict_bool(reg.get("expected_match"), f"registry {panel_id}/{pair_id}:expected_match")
                         == gate["expected_match_recomputed"],
                         f"{panel_id}/{pair_id}: registry expected_match mismatch")
                _require(_strict_bool(reg.get("gate_pass"), f"registry {panel_id}/{pair_id}:gate_pass")
                         == gate["gate_pass_recomputed"],
                         f"{panel_id}/{pair_id}: registry gate_pass mismatch")
            else:
                _require(raw.get("panel_id") == panel_id, f"fresh raw panel_id mismatch for {pair_id}")
                _require(raw.get("control_uid") == f"{panel_id}::{pair_id}", f"fresh raw control_uid mismatch for {pair_id}")
            row = {
                "control_uid": f"{panel_id}::{pair_id}",
                "panel_id": panel_id,
                "pair_id": pair_id,
                "group": pre["group"],
                "query_pdb": pre["query_pdb"],
                "reference_pdb": pre["reference_pdb"],
                "expected_primary_call": pre["expected_primary_call"],
                "observed_call_recomputed": observed,
                "expected_match_recomputed": gate["expected_match_recomputed"],
                "gate_pass_recomputed": gate["gate_pass_recomputed"],
                "gate_rule_recomputed": gate["gate_rule_recomputed"],
                "stored_observed_call": stored_observed,
                "stored_expected_match": raw_expected_match,
                "stored_gate_pass": raw_gate_pass,
                "stored_gate_pass_agrees": True,
                "failure_class": "ACTUAL_CONTROL_FAILURE" if not gate["gate_pass_recomputed"] else "NONE",
                "source_commit": source_commit,
                "source_pre_registration_path": pre_path,
                "source_pre_registration_sha256": pre_sha,
                "source_results_path": raw_path,
                "source_results_sha256": raw_sha,
                "source_row_sha256": raw_row_sha,
                "metrics": recomputed,
                "raw_row": raw,
            }
            ledger_rows.append(row)

    _require(len(ledger_rows) == 31, f"expected 31 ledger rows, got {len(ledger_rows)}")
    uids = [r["control_uid"] for r in ledger_rows]
    keys = [(r["panel_id"], r["pair_id"]) for r in ledger_rows]
    _require(len(set(uids)) == 31, "duplicate control_uid in 31-row ledger")
    _require(len(set(keys)) == 31, "duplicate (panel_id, pair_id) in 31-row ledger")

    # Panel summaries.
    panel_summaries: dict[str, dict[str, Any]] = {}
    for panel_id in ("stage2_5_old13", "stage2_5_1_new9", "stage2_5_2_fresh9"):
        rows = [r for r in ledger_rows if r["panel_id"] == panel_id]
        expected_den, expected_pass, expected_fail, expected_pdbs = EXPECTED_PASS_COUNTS[panel_id]
        failures = sorted(r["pair_id"] for r in rows if not r["gate_pass_recomputed"])
        passes = sorted(r["pair_id"] for r in rows if r["gate_pass_recomputed"])
        _require(len(rows) == expected_den, f"{panel_id}: denominator altered ({len(rows)})")
        _require(len(passes) == expected_pass and len(failures) == expected_fail,
                 f"{panel_id}: recomputed pass/fail counts differ")
        _require(failures == sorted(EXPECTED_FAILURES[panel_id]),
                 f"{panel_id}: recomputed failures {failures} != expected {EXPECTED_FAILURES[panel_id]}")
        pdb_ids = sorted({r["query_pdb"] for r in rows} | {r["reference_pdb"] for r in rows})
        _require(len(pdb_ids) == expected_pdbs, f"{panel_id}: PDB denominator altered ({len(pdb_ids)} != {expected_pdbs})")
        by_group: dict[str, dict[str, int]] = {}
        for group in GROUP_EXPECTED:
            grp = [r for r in rows if r["group"] == group]
            if grp:
                by_group[group] = {
                    "total": len(grp),
                    "pass": sum(1 for r in grp if r["gate_pass_recomputed"]),
                    "fail": sum(1 for r in grp if not r["gate_pass_recomputed"]),
                }
        panel_summaries[panel_id] = {
            "panel_id": panel_id,
            "source_commit": rows[0]["source_commit"],
            "pre_registration_sha256": rows[0]["source_pre_registration_sha256"],
            "source_results_sha256": rows[0]["source_results_sha256"],
            "total_pairs": len(rows),
            "total_pdbs": len(pdb_ids),
            "pass_pairs": len(passes),
            "fail_pairs": len(failures),
            "failure_ids": failures,
            "pass_ids": passes,
            "by_group": by_group,
            "panel_gate_pass": len(failures) == 0,
            "gate_rule": (
                "old/followup group-specific allowed call sets"
                if panel_id != "stage2_5_2_fresh9"
                else "strict exact pre-registered per-group call"
            ),
        }

    # Cross-check denominator JSON file.
    den = parse_json_bytes(denominators_bytes, "control_panel_denominators.json")
    _require(isinstance(den, dict), "denominators JSON must be object")
    explicit = den.get("explicit_control_ids")
    _require(isinstance(explicit, dict), "denominators explicit_control_ids missing")
    for panel_id, key in (
        ("stage2_5_old13", "stage2_5_old13"),
        ("stage2_5_1_new9", "stage2_5_1_new9"),
        ("stage2_5_2_fresh9", "stage2_5_2_fresh9"),
    ):
        got = explicit.get(key)
        _require(sorted(got or []) == sorted(EXPECTED_PANEL_IDS[panel_id]),
                 f"denominators explicit_control_ids mismatch for {panel_id}")
    fixed = den.get("fixed_denominators", {})
    _require(fixed.get("old13_total_pairs") == 13
             and fixed.get("new9_total_pairs") == 9
             and fixed.get("fresh_stage252_total_pairs") == 9
             and fixed.get("combined_old13_new9_total_pairs") == 22
             and fixed.get("all_panels_combined_total_pairs") == 31
             and fixed.get("all_panels_combined_total_pdbs") == 60,
             "fixed denominators in control_panel_denominators.json altered")
    panels_den = den.get("panels", {})
    for panel_id, summary in panel_summaries.items():
        panel_den = panels_den.get(panel_id, {})
        _require(panel_den.get("total_pairs") == summary["total_pairs"]
                 and panel_den.get("pass_pairs") == summary["pass_pairs"]
                 and panel_den.get("fail_pairs") == summary["fail_pairs"]
                 and sorted(panel_den.get("fail_pair_ids") or []) == summary["failure_ids"],
                 f"denominator panel summary disagrees with recomputation for {panel_id}")
        if "counts_by_group" in panel_den:
            _require(panel_den["counts_by_group"] == summary["by_group"],
                     f"denominator by_group disagrees with recomputation for {panel_id}")
    combos = den.get("combinations", {})
    _require(combos.get("old13_plus_new9", {}).get("total_pairs") == 22
             and combos.get("old13_plus_new9", {}).get("pass_pairs") == 19
             and combos.get("old13_plus_new9", {}).get("fail_pairs") == 3,
             "old13+new9 combined denominator mismatch")
    _require(combos.get("old13_plus_new9_plus_fresh9", {}).get("total_pairs") == 31
             and combos.get("old13_plus_new9_plus_fresh9", {}).get("pass_pairs") == 27
             and combos.get("old13_plus_new9_plus_fresh9", {}).get("fail_pairs") == 4,
             "all31 combined denominator mismatch")

    old22 = [r for r in ledger_rows if r["panel_id"] in {"stage2_5_old13", "stage2_5_1_new9"}]
    old22_fail = sorted(r["pair_id"] for r in old22 if not r["gate_pass_recomputed"])
    _require(old22_fail == sorted(EXPECTED_FAILURES["combined_old13_new9"]),
             f"old22 failures altered: {old22_fail}")
    all_fail = sorted(r["pair_id"] for r in ledger_rows if not r["gate_pass_recomputed"])
    _require(all_fail == sorted(EXPECTED_FAILURES["combined_all_31"]), f"all31 failures altered: {all_fail}")
    _require(len(old22) == 22 and sum(1 for r in old22 if r["gate_pass_recomputed"]) == 19,
             "old22 ledger double-count or count drift")
    _require(len(ledger_rows) == 31 and sum(1 for r in ledger_rows if r["gate_pass_recomputed"]) == 27,
             "all31 ledger count drift")

    # Fresh summary cross-check.
    fresh_summary = parse_json_bytes(summary_bytes, "new_control_summary.json")
    _require(fresh_summary.get("pre_registration_sha256")
             == snapshot["files"]["fresh_pre_registration"]["expected_sha256"],
             "fresh_control_summary pre_registration_sha256 mismatch")
    _require(fresh_summary.get("denominator_pairs") == 9
             and fresh_summary.get("denominator_pdbs") == 18
             and fresh_summary.get("pass_pairs") == 8
             and fresh_summary.get("panel_gate_pass") is False
             and fresh_summary.get("failing_pair_ids") == ["N_15"],
             "fresh_control_summary outcome mismatch")
    _require(fresh_summary.get("failure_analysis", {}).get("n_failed") == 1
             and fresh_summary.get("failure_analysis", {}).get("failed_pair_ids") == ["N_15"],
             "fresh_control_summary failure analysis mismatch")
    # Verify the 97-case / 431-hit / 53-cluster followup table row counts and IDs.
    _, updated_cases_rows = parse_tsv(
        _file_bytes(snapshot, "followup_updated_cases"), "updated_case_results.tsv"
    )
    _, updated_hits_rows = parse_tsv(
        _file_bytes(snapshot, "followup_updated_hits"), "updated_hit_calls.tsv"
    )
    _, updated_cluster_rows = parse_tsv(
        _file_bytes(snapshot, "followup_updated_clusters"), "updated_cluster_results.tsv"
    )
    _require(len(updated_cases_rows) == 97, f"updated cases count drift: {len(updated_cases_rows)}")
    _require(len(updated_hits_rows) == 431, f"updated hit count drift: {len(updated_hits_rows)}")
    _require(len(updated_cluster_rows) == 53, f"updated cluster count drift: {len(updated_cluster_rows)}")
    _require(len({r["pdb_id"] for r in updated_cases_rows}) == 97,
             "updated cases PDB IDs are not unique")
    _require(len({r["primary_representative"] for r in updated_cluster_rows}) == 53,
             "updated cluster representative IDs are not unique")

    # Failure diagnostics and pinned failure metric sanity.
    failed_rows = [r for r in ledger_rows if not r["gate_pass_recomputed"]]
    failure_diagnostics = [_failure_cause(r) for r in failed_rows]
    failure_by_id = {d["pair_id"]: d for d in failure_diagnostics}
    _require(set(failure_by_id) == {"P_02", "P_03", "N_10", "N_15"}, "failure diagnostics set mismatch")
    _require(failure_by_id["P_02"]["cause_code"] == "INSUFFICIENT_PRIMARY_POCKET_OVERLAP"
             and failure_by_id["P_03"]["cause_code"] == "DOMAIN_UNSUPPORTED_DUE_TO_CA_RMSD"
             and failure_by_id["N_10"]["cause_code"] == "DOMAIN_UNSUPPORTED_DUE_TO_CA_RMSD"
             and failure_by_id["N_15"]["cause_code"] == "POCKET_OVERLAP_ABOVE_SUPPORTED_THRESHOLD",
             "failure cause code mismatch")
    p02 = failure_by_id["P_02"]
    p03 = failure_by_id["P_03"]
    n10 = failure_by_id["N_10"]
    n15 = failure_by_id["N_15"]
    _require(abs(float(p02["primary_pocket_overlap"]) - 0.265873) < 1e-5, "P_02 overlap drift")
    _require(abs(float(p03["ca_rmsd_angstrom"]) - 4.084668) < 1e-5
             and float(p03["primary_pocket_overlap"]) >= 0.5, "P_03 metrics drift")
    _require(abs(float(n10["ca_rmsd_angstrom"]) - 5.028837) < 1e-5
             and float(n10["primary_pocket_overlap"]) == 0.0, "N_10 metrics drift")
    _require(abs(float(n15["primary_pocket_overlap"]) - 0.514706) < 1e-5
             and n15["alternate_position_used_as_substitute"] is False
             and n15["registered_failure_preserved"] is True, "N_15 metrics/substitution drift")

    ledger_columns = [
        "control_uid", "panel_id", "pair_id", "group", "query_pdb", "reference_pdb",
        "expected_primary_call", "observed_call_recomputed", "expected_match_recomputed",
        "gate_pass_recomputed", "gate_rule_recomputed", "failure_class",
        "source_commit", "source_pre_registration_sha256", "source_results_sha256",
        "source_row_sha256", "n_resolved_ca_pairs", "alignment_fraction_resolved",
        "ca_rmsd_angstrom", "fraction_within_5A", "primary_pocket_overlap",
        "query_contact_residues", "reference_contact_residues", "domain_structurally_supported",
    ]
    ledger_export = []
    for r in ledger_rows:
        m = r["metrics"]
        ledger_export.append({
            "control_uid": r["control_uid"],
            "panel_id": r["panel_id"],
            "pair_id": r["pair_id"],
            "group": r["group"],
            "query_pdb": r["query_pdb"],
            "reference_pdb": r["reference_pdb"],
            "expected_primary_call": r["expected_primary_call"],
            "observed_call_recomputed": r["observed_call_recomputed"],
            "expected_match_recomputed": r["expected_match_recomputed"],
            "gate_pass_recomputed": r["gate_pass_recomputed"],
            "gate_rule_recomputed": r["gate_rule_recomputed"],
            "failure_class": r["failure_class"],
            "source_commit": r["source_commit"],
            "source_pre_registration_sha256": r["source_pre_registration_sha256"],
            "source_results_sha256": r["source_results_sha256"],
            "source_row_sha256": r["source_row_sha256"],
            "n_resolved_ca_pairs": m["n_resolved_ca_pairs"],
            "alignment_fraction_resolved": m["alignment_fraction_resolved"],
            "ca_rmsd_angstrom": m["ca_rmsd_angstrom"],
            "fraction_within_5A": m["fraction_within_5A"],
            "primary_pocket_overlap": m["primary_pocket_overlap"],
            "query_contact_residues": m["query_contact_residues"],
            "reference_contact_residues": m["reference_contact_residues"],
            "domain_structurally_supported": m["domain_structurally_supported_recomputed"],
        })
    ledger_canonical_sha256 = canonical_sha256(ledger_rows)

    return {
        "schema_id": "betelgeuze.step11_stage2_5_3.w3.three_panel_ledger/1.0.0",
        "protocol_sha256": PROTOCOL_SHA256,
        "official_K_preserved": OFFICIAL_K,
        "source_commits": dict(snapshot["commits"]),
        "panel_hashes": {
            panel_id: {
                "commit": panel_summaries[panel_id]["source_commit"],
                "pre_registration_sha256": panel_summaries[panel_id]["pre_registration_sha256"],
                "source_results_sha256": panel_summaries[panel_id]["source_results_sha256"],
                "raw_results_path": {
                    "stage2_5_old13": f"{EV_OLD}/pocket_controls.tsv",
                    "stage2_5_1_new9": f"{EV_FOLLOW}/new_control_results.tsv",
                    "stage2_5_2_fresh9": f"{EV_FRESH}/new_control_results.tsv",
                }[panel_id],
                "pre_registration_path": {
                    "stage2_5_old13": f"{EV_OLD}/pre_registration.json",
                    "stage2_5_1_new9": f"{EV_FOLLOW}/pre_registration.json",
                    "stage2_5_2_fresh9": f"{EV_FRESH}/pre_registration.json",
                }[panel_id],
            }
            for panel_id in panel_summaries
        },
        "registry_sha256": snapshot["files"]["control_registry"]["expected_sha256"],
        "denominators_sha256": snapshot["files"]["control_panel_denominators"]["expected_sha256"],
        "fresh_summary_sha256": snapshot["files"]["fresh_control_summary"]["expected_sha256"],
        "manifest_verification": manifest_info,
        "followup_tables": {
            "updated_case_results": {
                "rows": len(updated_cases_rows),
                "sha256": snapshot["files"]["followup_updated_cases"]["expected_sha256"],
                "path": PANEL_FILES["followup_updated_cases"]["path"],
                "commit": W2_FOLLOWUP_COMMIT,
            },
            "updated_hit_calls": {
                "rows": len(updated_hits_rows),
                "sha256": snapshot["files"]["followup_updated_hits"]["expected_sha256"],
                "path": PANEL_FILES["followup_updated_hits"]["path"],
                "commit": W2_FOLLOWUP_COMMIT,
            },
            "updated_cluster_results": {
                "rows": len(updated_cluster_rows),
                "sha256": snapshot["files"]["followup_updated_clusters"]["expected_sha256"],
                "path": PANEL_FILES["followup_updated_clusters"]["path"],
                "commit": W2_FOLLOWUP_COMMIT,
            },
        },
        "panels": panel_summaries,
        "combined": {
            "old13_plus_new9": {
                "total_pairs": 22,
                "pass_pairs": 19,
                "fail_pairs": 3,
                "failure_ids": EXPECTED_FAILURES["combined_old13_new9"],
                "note": "frozen combined22 reported with explicit panel labels; not double-counted with fresh9",
            },
            "all_panels_32": {
                "total_pairs": 31,
                "pass_pairs": 27,
                "fail_pairs": 4,
                "failure_ids": EXPECTED_FAILURES["combined_all_31"],
                "technical_summary_only": True,
                "approval_blocked_by_actual_control_failures": True,
            },
        },
        "by_group_all": {
            group: {
                "total": sum(1 for r in ledger_rows if r["group"] == group),
                "pass": sum(1 for r in ledger_rows if r["group"] == group and r["gate_pass_recomputed"]),
                "fail": sum(1 for r in ledger_rows if r["group"] == group and not r["gate_pass_recomputed"]),
            }
            for group in GROUP_EXPECTED
        },
        "ledger_rows_count": 31,
        "ledger_canonical_sha256": ledger_canonical_sha256,
        "ledger_columns": ledger_columns,
        "ledger_export": ledger_export,
        "failure_diagnostics": failure_diagnostics,
        "n15_alternate_position": {
            "pair_id": "N_15",
            "central_alternate_position_overlap": 0.0,
            "substituted_for_registered_outcome": False,
            "registered_failure_preserved": True,
            "note": "N_15 alternate position overlap 0 is recorded only for diagnosis; it cannot substitute for the observed SUPPORTED outcome or erase the registered DOMAIN_ALIGNED failure",
        },
        "controls_pass": False,
        "failures_vs_missing_inputs": {
            "actual_control_failures": ["P_02", "P_03", "N_10", "N_15"],
            "missing_panel_inputs": [],
            "tampering_detected": False,
            "distinction_preserved": True,
        },
        "raw_headers": raw_headers,
        "registry_columns": reg_cols,
    }


# ---------------------------------------------------------------------------
# W3 invariants and existing entrypoints


def verify_w3_invariants() -> dict[str, Any]:
    ev_dir = REPO_ROOT / EV_W3_252
    file_hashes: dict[str, str] = {}
    for name, expected in W3_252_FILES.items():
        path = ev_dir / name
        _require(path.is_file(), f"prior W3 2.5.2 evidence missing: {path}")
        actual = sha256_file(path)
        _require(actual == expected, f"prior W3 2.5.2 evidence tampered: {name} ({actual})")
        file_hashes[name] = actual

    w3 = json.loads((ev_dir / "w3_audit.json").read_text(encoding="utf-8"))
    central = json.loads((ev_dir / "central_and_structure_audit.json").read_text(encoding="utf-8"))
    _require(w3.get("protocol_reference", {}).get("protocol_sha256") == PROTOCOL_SHA256,
             "W3 2.5.2 evidence no longer binds frozen Protocol v2.2 SHA")
    _require(w3.get("protocol_reference", {}).get("official_K_preserved") == 101,
             "W3 2.5.2 evidence official_K changed")
    _require(w3.get("protocol_reference", {}).get("new_criterion_application_authorized") is False,
             "W3 2.5.2 evidence authorization changed")
    ns = w3.get("non_sealing_guards", {})
    _require(ns.get("G4_STATUS") == "BLOCKED" and ns.get("G6_STATUS") == "BLOCKED"
             and ns.get("STAGE2_TRAINING_AUTHORIZED") is False
             and ns.get("vault_sealed") is False,
             "W3 2.5.2 non-sealing guards altered")
    claims = ns.get("claim_flags", {})
    _require(all(claims.get(k) is False for k in (
        "sealing_allowed", "training_allowed", "inference_allowed",
        "docking_allowed", "official_K_change_allowed")),
        "W3 2.5.2 claim flags altered")

    corr_cols, corr_rows = parse_tsv(
        (ev_dir / "early_candidates_293_corrected.tsv").read_bytes(),
        "early_candidates_293_corrected.tsv",
    )
    _require("pdb_id" in corr_cols, "corrected roster missing pdb_id")
    _require(len(corr_rows) == 293, f"293 roster altered: {len(corr_rows)}")
    ids = [r["pdb_id"] for r in corr_rows]
    _require(len(set(ids)) == 293, "duplicate PDB IDs in 293 roster")
    _require("4HP7" not in set(ids), "4HP7 UNKNOWN leaked into 293 roster")
    reported_ids: list[str] = []
    corrected_ids: list[str] = []
    for row in corr_rows:
        seq_excl = _strict_bool(row["diagnostic_sequence_exclusion"], f"{row['pdb_id']}:seq_excl")
        short_hold = _strict_bool(row["diagnostic_short_hold"], f"{row['pdb_id']}:short_hold")
        lig_excl = _strict_bool(row["diagnostic_ligand_exclusion"], f"{row['pdb_id']}:lig_excl")
        reported = (not seq_excl) and (not lig_excl)
        corrected = reported and (not short_hold)
        _require(_strict_bool(row["reported_prior_clear_198"], f"{row['pdb_id']}:reported_clear")
                 == reported, f"{row['pdb_id']}: reported_prior_clear flag mismatch")
        if reported:
            reported_ids.append(row["pdb_id"])
        if corrected:
            corrected_ids.append(row["pdb_id"])
    _require(len(reported_ids) == 219, f"reported 219 drift: {len(reported_ids)}")
    _require(len(corrected_ids) == 198, f"corrected 198 drift: {len(corrected_ids)}")
    wrongly = sorted(set(reported_ids) - set(corrected_ids))
    wrongly_flagged = sorted(
        r["pdb_id"] for r in corr_rows
        if _strict_bool(r["wrongly_included_in_reported_198"], "wrongly_flag")
    )
    _require(len(wrongly) == 21 and wrongly == wrongly_flagged
             and all(
                 _strict_bool(r["diagnostic_short_hold"], "short_hold")
                 for r in corr_rows if r["pdb_id"] in set(wrongly)
             ), "wrongly-included 21 drift")

    struct_cols, struct_rows = parse_tsv(
        (ev_dir / "early_candidates_293_structure.tsv").read_bytes(),
        "early_candidates_293_structure.tsv",
    )
    _require("pdb_id" in struct_cols and len(struct_rows) == 293, "293 structure TSV altered")
    struct_ids = [r["pdb_id"] for r in struct_rows]
    _require(len(set(struct_ids)) == 293 and set(struct_ids) == set(ids),
             "293 structure TSV IDs differ from roster")
    crys_pass = sum(1 for r in struct_rows if _strict_bool(r["crystallography_status"] == "pass", "crys"))
    pb_pass = sum(1 for r in struct_rows if _strict_bool(r["structural_pb_pass"], f"{r['pdb_id']}:pb"))
    _require(crys_pass == 87, f"crystallography pass drift: {crys_pass}")
    _require(pb_pass == 82, f"structural PB pass drift: {pb_pass}")
    pb_pass_ids = {r["pdb_id"] for r in struct_rows if _strict_bool(r["structural_pb_pass"], "pb")}
    reported_pb = sorted(set(reported_ids) & pb_pass_ids)
    corrected_pb = sorted(set(corrected_ids) & pb_pass_ids)
    removed_pb = sorted(set(wrongly) & pb_pass_ids)
    _require(len(reported_pb) == 51, f"reported intersection 51 drift: {len(reported_pb)}")
    _require(len(corrected_pb) == 37, f"corrected intersection 37 drift: {len(corrected_pb)}")
    _require(len(removed_pb) == 14 and removed_pb == sorted(REMOVED_14),
             f"removed-14 set drift: {removed_pb}")

    counts = w3["prior_clear_correction"]["counts"]
    expected_counts = {
        "roster": 293,
        "reported_clear_198_field": 219,
        "corrected_clear_198": 198,
        "wrongly_included_21": 21,
        "wrongly_included_and_pb_pass_14": 14,
        "reported_clear_and_pb_pass_51": 51,
        "corrected_clear_and_pb_pass_37": 37,
        "crystallography_pass": 87,
        "structural_pb_pass": 82,
    }
    for key, expected in expected_counts.items():
        _require(counts.get(key) == expected, f"W3 counts drift for {key}: {counts.get(key)} != {expected}")
    _require("4HP7" not in ids and w3["prior_clear_correction"]["four_hp7_unknown_preserved"]["included_in_293_roster"] is False,
             "4HP7 UNKNOWN accounting altered")

    scen_cols, scen_rows = parse_tsv(
        (ev_dir / "span_b_selected_only_scenarios.tsv").read_bytes(),
        "span_b_selected_only_scenarios.tsv",
    )
    scenario_expected = {
        "baseline_573_only": (197, 573, 0, 307),
        "all_early_293_added": (303, 866, 293, 506),
        "structural_pb_pass_early_added": (228, 655, 82, 365),
        "reported_clear_structural_pb_pass_added": (215, 624, 51, 340),
        "corrected_clear_structural_pb_pass_added": (212, 610, 37, 331),
    }
    _require(len(scen_rows) == 5, "scenario table altered")
    scen_by_name: dict[str, dict[str, Any]] = {}
    for row in scen_rows:
        name = row["scenario"]
        _require(name in scenario_expected, f"unexpected scenario {name}")
        exp_cluster, exp_struct, exp_early, exp_seq = scenario_expected[name]
        vals = {
            "cluster_count": int(row["cluster_count"]),
            "structure_count": int(row["structure_count"]),
            "early_structures_added": int(row["early_structures_added"]),
            "selected_sequence_count": int(row["selected_sequence_count"]),
            "new_only_cluster_count": int(row["new_only_cluster_count"]),
            "new_only_early_member_count": int(row["new_only_early_member_count"]),
        }
        _require(vals["cluster_count"] == exp_cluster
                 and vals["structure_count"] == exp_struct
                 and vals["early_structures_added"] == exp_early
                 and vals["selected_sequence_count"] == exp_seq,
                 f"scenario counts altered for {name}")
        _require(row["official_K_changed"] == "False" and row["new_criterion_applied"] == "False",
                 f"scenario applied official K or new criterion: {name}")
        scen_by_name[name] = vals
    _require(scen_by_name["corrected_clear_structural_pb_pass_added"]["new_only_cluster_count"] == 15,
             "corrected selected-only new-only cluster count drift (expected 15)")
    _require(scen_by_name["all_early_293_added"]["cluster_count"] == 303,
             "303 cluster count preservation failed")

    old22_commits = w3["w2_dual_verification"]["commits"]
    _require(old22_commits == {"old": W2_OLD_COMMIT, "followup": W2_FOLLOWUP_COMMIT},
             "W3 old/followup W2 commit binding altered")
    _require(central.get("p0_central_verifier", {}).get("new_criterion_application_authorized") is False,
             "central 2.5.2 evidence authorization changed")
    return {
        "verified": True,
        "prior_files_sha256": file_hashes,
        "roster_sha256": sha256_bytes((ev_dir / "early_candidates_293_corrected.tsv").read_bytes()),
        "counts": {
            **expected_counts,
            "reported_219_pdb_ids_sha256": canonical_sha256(sorted(reported_ids)),
            "corrected_198_pdb_ids_sha256": canonical_sha256(sorted(corrected_ids)),
            "wrongly_included_21_pdb_ids": wrongly,
            "wrongly_included_and_pb_pass_14_pdb_ids": removed_pb,
            "removed_14": removed_pb,
            "posebusters_reject_within_crystallography_pass": crys_pass - pb_pass,
        },
        "scenarios": scen_by_name,
        "four_hp7_unknown_preserved": True,
        "official_K_preserved": 101,
        "old_w2_commits_preserved": old22_commits,
        "w2_fresh_commit_verified_by_panel_audit": W2_FRESH_COMMIT,
    }


def _import_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    _require(spec is not None and spec.loader is not None, f"cannot import {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def verify_existing_entrypoints(roster_ids: Sequence[str]) -> dict[str, Any]:
    old_mod = _import_module(
        MODULE_DIR / "step11_stage2_5_1_w3_audit.py", "stage253_old_w3_for_gate_check"
    )
    new_mod = _import_module(
        MODULE_DIR / "step11_stage2_5_2_w3_audit.py", "stage253_new_w3_for_gate_check"
    )
    old_bundle = old_mod.load_w2_evidence()
    old_gate = old_mod.evaluate_central_approval_gate(
        list(roster_ids),
        old_bundle,
        central_approval_path=DEFAULT_EVIDENCE_DIR / "__missing_central_approval__.json",
        trusted_central_approval_sha256="0" * 64,
    )
    dual = new_mod.load_w2_dual_bundles()
    new_gate = new_mod.evaluate_central_approval_gate(
        new_mod.verify_w2_dual(*dual), new_mod.DEFAULT_POLICY
    )
    def normalize(g: Mapping[str, Any]) -> dict[str, bool]:
        if "approved" in g:
            approved = bool(g.get("approved"))
        else:
            approved = bool(g.get("new_criterion_application_authorized"))
        authorized = bool(g.get("new_criterion_application_authorized", approved))
        central_recv = bool(g.get("central_approval_received", False))
        return {
            "approved": approved,
            "new_criterion_application_authorized": authorized,
            "central_approval_received": central_recv,
        }
    old_norm = normalize(old_gate)
    new_norm = normalize(new_gate)
    expected_norm = {
        "approved": False,
        "new_criterion_application_authorized": False,
        "central_approval_received": False,
    }
    _require(old_norm == expected_norm and new_norm == expected_norm,
             f"existing W3 entrypoints disagree or authorize: old={old_norm}, new={new_norm}")
    return {
        "old_entrypoint_status": old_gate.get("status"),
        "new_entrypoint_status": new_gate.get("status"),
        "old_normalized_state": old_norm,
        "new_normalized_state": new_norm,
        "all_identical_blocked": old_norm == new_norm == expected_norm,
        "both_old_and_followup_controls_failed": True,
        "fresh_panel_failures_also_blocked": True,
    }


# ---------------------------------------------------------------------------
# Central approval verifier (real data + isolated synthetic positive fixture)


APPROVAL_SCHEMA_ID = "betelgeuze.step11_stage2_5_3.w3.central_approval/1.0.0"
APPROVAL_SCOPE_KEYS = (
    "allows_g4_unlock",
    "allows_g6_unlock",
    "allows_sealing",
    "allows_training",
    "allows_inference",
    "allows_docking",
    "allows_official_k_change",
    "allows_r41_training",
)


def _approval_scope_non_sealing() -> dict[str, bool]:
    return {key: False for key in APPROVAL_SCOPE_KEYS}


def _dataset_binding(dataset: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "protocol_sha256": dataset["protocol_sha256"],
        "target_set_sha256": dataset["target_set_sha256"],
        "target_count": int(dataset["target_count"]),
        "panel_ledger_sha256": dataset["ledger_canonical_sha256"],
        "source_commits": dict(dataset["source_commits"]),
        "control_panel_hashes": copy.deepcopy(dataset["panel_hashes"]),
    }


def _expected_anchor(dataset: Mapping[str, Any], approval_body: Mapping[str, Any]) -> dict[str, Any]:
    binding = _dataset_binding(dataset)
    return {
        "schema_id": "betelgeuze.step11_stage2_5_3.w3.trusted_anchor/1.0.0",
        "approval_id": approval_body.get("approval_id"),
        "single_use_nonce": approval_body.get("single_use_nonce"),
        "approval_body_sha256": canonical_sha256(approval_body),
        **binding,
    }


def build_approval_bundle(
    dataset: Mapping[str, Any],
    *,
    approval_id: str,
    single_use_nonce: str,
    issued_by: str,
) -> dict[str, Any]:
    binding = _dataset_binding(dataset)
    body: dict[str, Any] = {
        "schema_id": APPROVAL_SCHEMA_ID,
        "approval_id": approval_id,
        "single_use_nonce": single_use_nonce,
        "issued_by": issued_by,
        "issued_at_utc": "2026-12-28T00:00:00Z",
        "approval_scope": _approval_scope_non_sealing(),
        **binding,
        "controls_pass": bool(dataset["controls_pass"]),
        "all_three_panels_present": True,
        "new_panel_present": True,
        "central_approval_received": True,
        "new_criterion_application_authorized": True,
        "non_sealing_only": True,
    }
    body_sha = canonical_sha256(body)
    bundle = dict(body)
    bundle["attestation"] = {
        "method": "canonical_json_self_binding_plus_independent_trusted_anchor_not_cryptographic_signature",
        "body_sha256": body_sha,
    }
    anchor = _expected_anchor(dataset, body)
    return {
        "approval_bundle": bundle,
        "trusted_anchor": anchor,
        "trusted_anchor_sha256": canonical_sha256(anchor),
    }


def evaluate_three_panel_approval_gate(
    dataset: Mapping[str, Any],
    approval_bundle: Mapping[str, Any] | None = None,
    *,
    trusted_anchor: Mapping[str, Any] | None = None,
    allow_synthetic: bool = False,
    used_nonces: set[str] | None = None,
    consume_approval: bool = False,
    ledger_path: str | Path | None = None,
) -> dict[str, Any]:
    """Fail-closed approval gate.

    Real data is always blocked at the actual-control-failure layer.  The
    isolated synthetic positive fixture is allowed to traverse approval
    verification only when allow_synthetic=True; production (False) rejects
    it.  Every approval bundle/trusted anchor mismatch, booleans-only input,
    mixed-version evidence, missing panel or replay fails closed.
    """
    if used_nonces is None:
        used_nonces = set()
    result: dict[str, Any] = {
        "schema_id": "betelgeuze.step11_stage2_5_3.w3.approval_gate/1.0.0",
        "approved": False,
        "approval_granted": False,
        "new_criterion_application_authorized": False,
        "sealing_or_gate_mutation_allowed": False,
        "approval_for_review_only": False,
        "status": "BLOCKED",
        "blockers": [],
        "actual_control_failures": [],
        "missing_central_approval": True,
        "tampering_or_mismatch_detected": False,
        "synthetic_fixture": bool(dataset.get("synthetic_fixture", False)),
    }
    controls_pass = bool(dataset.get("controls_pass", False))
    failures = list(dataset.get("failure_ids", []))
    if not controls_pass or failures:
        result["actual_control_failures"] = failures or ["UNKNOWN_CONTROL_FAILURE"]
        result["blockers"].append("ACTUAL_CONTROL_FAILURES:" + ",".join(result["actual_control_failures"]))
        result["status"] = "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL"
        if approval_bundle is None:
            result["blockers"].append("CENTRAL_APPROVAL_BUNDLE_ABSENT")
        else:
            result["missing_central_approval"] = False
            result["blockers"].append("APPROVAL_NOT_EVALUATED_BECAUSE_CONTROLS_FAILED")
        return result

    required_panel_ids = set(EXPECTED_PANEL_IDS)
    dataset_panels = dataset.get("panels", {})
    if (not isinstance(dataset_panels, Mapping)
            or not required_panel_ids.issubset(set(dataset_panels))
            or int(dataset.get("ledger_rows_count", 0)) != 31):
        result["status"] = "BLOCKED_MISSING_REQUIRED_THREE_PANEL_LEDGER"
        result["blockers"].append("FRESH_PANEL_OR_FULL_31_PAIR_LEDGER_MISSING")
        result["tampering_or_mismatch_detected"] = True
        return result
    if int(dataset.get("target_count", 0)) != 293:
        result["status"] = "BLOCKED_TARGET_SET_BINDING_MISMATCH"
        result["blockers"].append("TARGET_293_ROSTER_DENOMINATOR_MISMATCH")
        result["tampering_or_mismatch_detected"] = True
        return result

    if approval_bundle is None:
        result["status"] = "BLOCKED_MISSING_CENTRAL_APPROVAL_BUNDLE"
        result["blockers"].append("CENTRAL_APPROVAL_BUNDLE_ABSENT")
        return result
    result["missing_central_approval"] = False

    dataset_synthetic = bool(dataset.get("synthetic_fixture", False))
    if dataset_synthetic and not allow_synthetic:
        result["status"] = "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION"
        result["blockers"].append("SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION")
        result["tampering_or_mismatch_detected"] = True
        return result

    # Booleans-only or structurally incomplete approval must fail closed.
    required = {
        "schema_id", "approval_id", "single_use_nonce", "issued_by", "approval_scope",
        "protocol_sha256", "target_set_sha256", "target_count", "panel_ledger_sha256",
        "source_commits", "control_panel_hashes", "controls_pass", "new_panel_present",
        "all_three_panels_present",
        "central_approval_received", "new_criterion_application_authorized",
        "non_sealing_only", "attestation",
    }
    if not isinstance(approval_bundle, Mapping) or not required.issubset(set(approval_bundle)):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_BUNDLE_BOOLEANS_ONLY_OR_INCOMPLETE")
        result["tampering_or_mismatch_detected"] = True
        return result
    if trusted_anchor is None or not isinstance(trusted_anchor, Mapping):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("TRUSTED_ANCHOR_MISSING")
        result["tampering_or_mismatch_detected"] = True
        return result

    approval = dict(approval_bundle)
    if approval.get("schema_id") != APPROVAL_SCHEMA_ID:
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_SCHEMA_MISMATCH")
        result["tampering_or_mismatch_detected"] = True
        return result
    if not isinstance(approval.get("approval_scope"), Mapping) or any(
        approval["approval_scope"].get(k) is not False for k in APPROVAL_SCOPE_KEYS
    ):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("NON_SEALING_SCOPE_VIOLATION")
        result["tampering_or_mismatch_detected"] = True
        return result
    if approval_scope_keys_extra := set(approval["approval_scope"]) - set(APPROVAL_SCOPE_KEYS):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("UNEXPECTED_APPROVAL_SCOPE_KEYS:" + ",".join(sorted(map(str, approval_scope_keys_extra))))
        result["tampering_or_mismatch_detected"] = True
        return result
    if (approval.get("controls_pass") is not True
            or approval.get("new_panel_present") is not True
            or approval.get("all_three_panels_present") is not True):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_CONTROL_OR_NEW_PANEL_FALSE")
        result["tampering_or_mismatch_detected"] = True
        return result
    if approval.get("issued_by") == "synthetic_fixture_test_only" and not allow_synthetic:
        result["status"] = "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION"
        result["blockers"].append("SYNTHETIC_APPROVAL_REJECTED_IN_PRODUCTION")
        result["tampering_or_mismatch_detected"] = True
        return result
    attestation = approval.get("attestation")
    if not isinstance(attestation, Mapping):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_ATTESTATION_MISSING")
        result["tampering_or_mismatch_detected"] = True
        return result
    body = {k: v for k, v in approval.items() if k != "attestation"}
    expected_body_sha = canonical_sha256(body)
    if attestation.get("body_sha256") != expected_body_sha:
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_BODY_SHA256_MISMATCH")
        result["tampering_or_mismatch_detected"] = True
        return result
    expected_anchor_obj = _expected_anchor(dataset, body)
    if canonical_sha256(dict(trusted_anchor)) != canonical_sha256(expected_anchor_obj):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("TRUSTED_ANCHOR_MISMATCH_OR_REBOUND_TO_WRONG_DATA")
        result["tampering_or_mismatch_detected"] = True
        return result
    # Recompute binding both ways against the verified dataset.
    expected_binding = _dataset_binding(dataset)
    for key, value in expected_binding.items():
        if canonical_sha256(approval.get(key)) != canonical_sha256(value):
            result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
            result["blockers"].append(f"APPROVAL_BINDING_MISMATCH:{key}")
            result["tampering_or_mismatch_detected"] = True
            return result
    approval_id = approval.get("approval_id")
    nonce = approval.get("single_use_nonce")
    if not isinstance(approval_id, str) or not approval_id or not isinstance(nonce, str) or not nonce:
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("MISSING_APPROVAL_ID_OR_NONCE")
        result["tampering_or_mismatch_detected"] = True
        return result
    if approval_id in used_nonces or nonce in used_nonces:
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_REUSE_REJECTED")
        result["tampering_or_mismatch_detected"] = True
        return result

    # Positive path (must be synthetic fixture in this stage; no real approval issued).
    result.update({
        "approved": True,
        "approval_granted": True,
        "new_criterion_application_authorized": True,
        "approval_for_review_only": True,
        "sealing_or_gate_mutation_allowed": False,
        "status": "APPROVED_FOR_REVIEW_ONLY",
        "blockers": [],
        "consumed_in_ledger": False,
    })
    if consume_approval:
        used_nonces.add(approval_id)
        used_nonces.add(nonce)
        result["consumed_in_ledger"] = True
        if ledger_path is not None:
            p = Path(ledger_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            existing = []
            if p.is_file():
                existing = json.loads(p.read_text(encoding="utf-8")).get("used_nonces", [])
            used = sorted(set(existing) | {approval_id, nonce})
            p.write_text(json.dumps({"used_nonces": used}, indent=2), encoding="utf-8")
    return result


def build_synthetic_positive_fixture() -> dict[str, Any]:
    """Isolated synthetic positive controls reach approval verification, never real data."""
    synthetic_rows = []
    panels = {}
    for panel_id, pair_ids in EXPECTED_PANEL_IDS.items():
        rows = []
        for pair_id in pair_ids:
            observed = GROUP_EXPECTED[
                "positive_homolog" if pair_id.startswith("P_")
                else "nonhomolog_negative" if int(pair_id.split("_")[1]) <= (
                    {"stage2_5_old13": 6, "stage2_5_1_new9": 9, "stage2_5_2_fresh9": 14}[panel_id]
                )
                else "domain_matched_pocket_discordant_negative"
            ]
            if panel_id == "stage2_5_old13" and pair_id.startswith("N_") and int(pair_id.split("_")[1]) <= 6:
                observed = "NO_DOMAIN_HIT"
            if panel_id == "stage2_5_1_new9" and pair_id.startswith("N_") and int(pair_id.split("_")[1]) <= 9:
                observed = "NO_DOMAIN_HIT"
            if panel_id == "stage2_5_2_fresh9" and pair_id.startswith("N_") and int(pair_id.split("_")[1]) <= 14:
                observed = "NO_DOMAIN_HIT"
            group = (
                "positive_homolog" if pair_id.startswith("P_")
                else "nonhomolog_negative" if observed == "NO_DOMAIN_HIT"
                else "domain_matched_pocket_discordant_negative"
            )
            row = {
                "control_uid": f"{panel_id}::{pair_id}",
                "panel_id": panel_id,
                "pair_id": pair_id,
                "group": group,
                "expected_primary_call": observed,
                "observed_call_recomputed": observed,
                "expected_match_recomputed": True,
                "gate_pass_recomputed": True,
            }
            rows.append(row)
            synthetic_rows.append(row)
        panels[panel_id] = {
            "panel_id": panel_id,
            "total_pairs": len(pair_ids),
            "pass_pairs": len(pair_ids),
            "fail_pairs": 0,
            "failure_ids": [],
            "panel_gate_pass": True,
            "synthetic_fixture": True,
        }
    dataset = {
        "schema_id": "betelgeuze.step11_stage2_5_3.w3.synthetic_positive_fixture/1.0.0",
        "synthetic_fixture": True,
        "protocol_sha256": "SYNTHETIC_PROTOCOL_SHA256_FOR_ISOLATED_TEST_ONLY",
        "protocol_version": "synthetic-test-only-not-frozen-v2.2",
        "target_set_sha256": canonical_sha256(["SYNTHETIC_TARGET_SET_NOT_REAL_293"]),
        "target_count": 293,
        "source_commits": {
            "w2_old": "SYNTHETIC_OLD_NOT_A_REAL_COMMIT",
            "w2_followup": "SYNTHETIC_FOLLOWUP_NOT_A_REAL_COMMIT",
            "w2_fresh": "SYNTHETIC_FRESH_NOT_A_REAL_COMMIT",
            "w2_fresh_prereg": "SYNTHETIC_PREREG_NOT_A_REAL_COMMIT",
        },
        "panel_hashes": {
            pid: {
                "commit": f"SYNTHETIC_{pid}",
                "pre_registration_sha256": canonical_sha256(["SYNTHETIC_PRE", pid]),
                "source_results_sha256": canonical_sha256(["SYNTHETIC_RAW", pid]),
            }
            for pid in EXPECTED_PANEL_IDS
        },
        "panels": panels,
        "ledger_rows_count": 31,
        "ledger_canonical_sha256": canonical_sha256(synthetic_rows),
        "ledger_export": synthetic_rows,
        "failure_ids": [],
        "controls_pass": True,
    }
    issued = build_approval_bundle(
        dataset,
        approval_id="SYNTHETIC-W3-APPROVAL-0001",
        single_use_nonce="SYNTHETIC-W3-NONCE-0001",
        issued_by="synthetic_fixture_test_only",
    )
    used_nonces: set[str] = set()
    positive_gate = evaluate_three_panel_approval_gate(
        dataset,
        issued["approval_bundle"],
        trusted_anchor=issued["trusted_anchor"],
        allow_synthetic=True,
        used_nonces=used_nonces,
        consume_approval=True,
    )
    replay_gate = evaluate_three_panel_approval_gate(
        dataset,
        issued["approval_bundle"],
        trusted_anchor=issued["trusted_anchor"],
        allow_synthetic=True,
        used_nonces=used_nonces,
    )
    prod_gate = evaluate_three_panel_approval_gate(
        dataset,
        issued["approval_bundle"],
        trusted_anchor=issued["trusted_anchor"],
        allow_synthetic=False,
    )
    missing_gate = evaluate_three_panel_approval_gate(
        dataset, None, allow_synthetic=True
    )
    _require(positive_gate["approved"] is True
             and positive_gate["status"] == "APPROVED_FOR_REVIEW_ONLY"
             and positive_gate["sealing_or_gate_mutation_allowed"] is False,
             "synthetic positive approval fixture did not reach review-only approval")
    _require(replay_gate["approved"] is False, "synthetic approval replay was not rejected")
    _require(prod_gate["approved"] is False
             and prod_gate["status"] == "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION",
             "synthetic approval was not rejected in production mode")
    _require(missing_gate["approved"] is False, "missing synthetic approval was not blocked")
    return {
        "dataset": dataset,
        "approval_bundle": issued["approval_bundle"],
        "trusted_anchor": issued["trusted_anchor"],
        "trusted_anchor_sha256": issued["trusted_anchor_sha256"],
        "positive_gate": positive_gate,
        "replay_gate": replay_gate,
        "production_rejection_gate": prod_gate,
        "missing_approval_gate": missing_gate,
        "used_nonces": sorted(used_nonces),
    }


# ---------------------------------------------------------------------------
# Evidence assembly and output


def _write_tsv(path: Path, columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(columns), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k) for k in columns})


def _render_markdown(evidence: Mapping[str, Any]) -> str:
    lines = [
        "# Stage 2.5.3 W3 — 31-Pair Control Ledger and Central Approval Verifier",
        "",
        f"- status: `{evidence['status']}`",
        f"- central acceptance: `{evidence['central_acceptance']}`",
        f"- official K preserved: `{evidence['non_sealing_guards']['official_K_preserved']}`",
        "- G4_STATUS: `BLOCKED`; G6_STATUS: `BLOCKED`; STAGE2_TRAINING_AUTHORIZED: `False`",
        "- real approval issued: `False`",
        "- actual control failures: `P_02, P_03, N_10, N_15` (4/31; 27/31 is technical only)",
        "",
        "## Panel recomputation",
        "",
        "| panel | commit | total | pass | fail | failures |",
        "|---|---|---:|---:|---:|---|",
    ]
    for panel_id, summary in evidence["panel_summary"]["panels"].items():
        lines.append(
            f"| {panel_id} | `{summary['source_commit']}` | {summary['total_pairs']} | "
            f"{summary['pass_pairs']} | {summary['fail_pairs']} | "
            f"{', '.join(summary['failure_ids']) or '-'} |"
        )
    lines += [
        "",
        "Combined old13+new9: 19/22 (failures P_02, P_03, N_10); all three panels: 27/31 "
        "(technical statistic only; failures P_02, P_03, N_10, N_15). Old 22 rows are never "
        "double-counted with fresh 9.",
        "",
        "## Actual control failures",
        "",
        "| pair | panel | expected | observed | cause |",
        "|---|---|---|---|---|",
    ]
    for item in evidence["control_ledger"]["failure_diagnostics"]:
        lines.append(
            f"| {item['pair_id']} | {item['panel_id']} | {item['expected_call']} | "
            f"{item['observed_call']} | {item['cause']} |"
        )
    lines += [
        "",
        "N_15 alternate-position overlap 0 is diagnostic only; it does not replace the "
        "observed SUPPORTED outcome or erase the registered DOMAIN_ALIGNED failure.",
        "",
        "## Approval verifier",
        "",
        f"- real-data production gate: `{evidence['approval_verification']['real_data_gate']['status']}`",
        "- blockers: actual control failures P_02, P_03, N_10, N_15; central approval absent",
        "- booleans-only approval: rejected; missing fresh panel: fail-closed; ID swap/duplicate/"
        "denominator shrink/failure deletion/hash mismatch/mixed versions: fail-closed",
        f"- isolated synthetic positive fixture: `{evidence['approval_verification']['synthetic_positive_fixture']['positive_status']}` "
        "(review-only, non-sealing); production rejects synthetic evidence",
        "- no official central approval file was issued by this workstream",
        "",
        "## Invariants preserved",
        "",
        "- 293 roster, 219 reported -> 198 corrected, 51 reported -> 37 corrected, 21 wrongly included, "
        "14 removed from PB-pass intersection (exact list preserved)",
        "- crystallography pass 87; structural PoseBusters pass 82; 4HP7 excluded UNKNOWN",
        "- selected-sequence-only cluster scenarios 197 -> 303 -> 228 -> 215 -> 212; corrected new-only 15; official K=101",
        "- existing W3 2.5.1/2.5.2 entrypoints both return identical blocked approval state",
        "",
        "## Panel hashes and central reproduction",
        "",
        f"- panel and evidence SHA-256 list: `{evidence['outputs']['panel_hashes_json']}`",
        "- reproduction commands:",
    ]
    for cmd in evidence["central_reproduction_commands"]:
        lines.append(f"  - `{cmd}`")
    lines += [
        "",
        f"- ledger TSV: `{evidence['outputs']['ledger_tsv']}`",
        f"- ledger canonical SHA-256: `{evidence['control_ledger']['ledger_canonical_sha256']}`",
    ]
    return "\n".join(lines) + "\n"


def build_evidence(
    *,
    w2_repo: str | Path = DEFAULT_W2_REPO,
    output_dir: str | Path = DEFAULT_EVIDENCE_DIR,
    base_commit: str | None = None,
) -> dict[str, Any]:
    snapshot = load_panel_snapshot(w2_repo)
    panel_audit = verify_panels(snapshot)
    invariants = verify_w3_invariants()
    roster_ids = sorted(
        r["pdb_id"]
        for r in parse_tsv(
            (REPO_ROOT / EV_W3_252 / "early_candidates_293_corrected.tsv").read_bytes(),
            "roster",
        )[1]
    )
    entrypoints = verify_existing_entrypoints(roster_ids)
    real_dataset = dict(panel_audit)
    real_dataset["target_set_sha256"] = canonical_sha256(roster_ids)
    real_dataset["target_count"] = len(roster_ids)
    real_dataset["synthetic_fixture"] = False
    real_dataset["failure_ids"] = EXPECTED_FAILURES["combined_all_31"]
    real_gate = evaluate_three_panel_approval_gate(real_dataset)
    _require(real_gate["approved"] is False
             and real_gate["new_criterion_application_authorized"] is False
             and real_gate["actual_control_failures"] == EXPECTED_FAILURES["combined_all_31"],
             "real-data gate did not block on the four actual control failures")
    synthetic = build_synthetic_positive_fixture()
    # Ensure real data with any approval bundle (even synthetic opt-in) stays blocked.
    real_with_fake_gate = evaluate_three_panel_approval_gate(
        real_dataset,
        synthetic["approval_bundle"],
        trusted_anchor=synthetic["trusted_anchor"],
        allow_synthetic=True,
    )
    _require(real_with_fake_gate["approved"] is False
             and real_with_fake_gate["new_criterion_application_authorized"] is False,
             "real data was authorized by fake or synthetic approval")
    # Ensure booleans-only input cannot authorize even on synthetic controls.
    bools_only = {
        "controls_complete": True,
        "controls_pass": True,
        "pocket_verification_complete": True,
        "pocket_verification_pass": True,
        "central_approval_received": True,
        "new_criterion_application_authorized": True,
    }
    bool_gate = evaluate_three_panel_approval_gate(
        synthetic["dataset"], bools_only, trusted_anchor=bools_only, allow_synthetic=True
    )
    _require(bool_gate["approved"] is False, "booleans-only input was accepted")

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = out_dir / "control_recompute_ledger_31.tsv"
    panel_hashes_path = out_dir / "panel_hashes.json"
    evidence_json_path = out_dir / "three_panel_control_audit.json"
    evidence_md_path = out_dir / "three_panel_control_audit.md"
    _write_tsv(ledger_path, panel_audit["ledger_columns"], panel_audit["ledger_export"])

    panel_hashes_payload = {
        "schema_id": "betelgeuze.step11_stage2_5_3.w3.panel_hashes/1.0.0",
        "protocol_sha256": PROTOCOL_SHA256,
        "source_commits": panel_audit["source_commits"],
        "panel_hashes": panel_audit["panel_hashes"],
        "followup_tables": panel_audit["followup_tables"],
        "target_set_sha256": canonical_sha256(roster_ids),
        "registry_sha256": panel_audit["registry_sha256"],
        "denominators_sha256": panel_audit["denominators_sha256"],
        "fresh_summary_sha256": panel_audit["fresh_summary_sha256"],
        "manifest_sha256": panel_audit["manifest_verification"]["manifest_sha256"],
        "manifest_verification": {
            k: v for k, v in panel_audit["manifest_verification"].items() if k != "entries_by_path"
        },
        "w3_252_evidence_sha256": invariants["prior_files_sha256"],
    }
    panel_hashes_path.write_text(json.dumps(panel_hashes_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    ledger_ts_sha = sha256_file(ledger_path)
    panel_hashes_sha = sha256_file(panel_hashes_path)

    commands = [
        "python3 benchmarks/docking_search_v2/step11_stage2_5_3_w3_audit.py",
        "python3 benchmarks/docking_search_v2/step11_stage2_5_3_w3_audit.py --verify-only",
        "python3 -m pytest -q tests/unit/test_step11_stage2_5_3_w3_audit.py tests/unit/test_step11_stage2_5_2_w3_audit.py tests/unit/test_step11_stage2_5_1_w3_audit.py",
        "python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_3_w3_audit.py tests/unit/test_step11_stage2_5_3_w3_audit.py",
        f"git -C {DEFAULT_W2_REPO} show {W2_OLD_COMMIT}:benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv | sha256sum",
        f"git -C {DEFAULT_W2_REPO} show {W2_FOLLOWUP_COMMIT}:benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv | sha256sum",
        f"git -C {DEFAULT_W2_REPO} show {W2_FRESH_COMMIT}:benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv | sha256sum",
        f"git -C {DEFAULT_W2_REPO} show {W2_FRESH_COMMIT}:benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/control_registry.tsv | sha256sum",
        f"git -C {DEFAULT_W2_REPO} show {W2_FRESH_COMMIT}:benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/control_panel_denominators.json | sha256sum",
        f"git -C {DEFAULT_W2_REPO} show {W2_FRESH_COMMIT}:benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/sha256_manifest.json | sha256sum",
    ]

    evidence: dict[str, Any] = {
        "schema_id": "betelgeuze.step11_stage2_5_3.w3.audit/1.0.0",
        "stage": "step11_stage2_5_3_w3",
        "label": "Stage 2.5.3 W3 31-pair three-panel control recomputation and central approval verifier",
        "generated_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "base_commit": base_commit or _git(REPO_ROOT, ["rev-parse", "HEAD"]).decode().strip(),
        "branch": _git(REPO_ROOT, ["branch", "--show-current"]).decode().strip(),
        "status": "READY_FOR_CENTRAL_REVIEW",
        "central_acceptance": "SEPARATE_NOT_ASSUMED",
        "protocol_reference": {
            "protocol": "SEALED_R5_PROTOCOL_V2_2.md",
            "protocol_version": "2.2-frozen",
            "protocol_sha256": PROTOCOL_SHA256,
            "official_K_preserved": 101,
            "official_K_changed": False,
            "new_criterion_applied": False,
            "new_criterion_application_authorized": False,
        },
        "target_set_binding": {
            "roster_count": len(roster_ids),
            "roster_file_sha256": invariants["roster_sha256"],
            "roster_canonical_ids_sha256": canonical_sha256(roster_ids),
            "four_hp7_excluded_unknown": True,
            "protocol_sha256": PROTOCOL_SHA256,
            "central_approval_evidence_status": "ABSENT",
            "central_approval_file_emitted": False,
        },
        "non_sealing_guards": {
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "STAGE2_TRAINING_AUTHORIZED": False,
            "vault_sealed": False,
            "locked_v1_exists": (REPO_ROOT / "locked_v1").exists(),
            "official_K_preserved": 101,
            "new_criterion_applied": False,
            "new_criterion_application_authorized": False,
            "sealing_allowed": False,
            "training_allowed": False,
            "inference_allowed": False,
            "docking_allowed": False,
            "official_K_change_allowed": False,
            "real_approval_issued": False,
            "claim_flags": {
                "sealing_allowed": False,
                "training_allowed": False,
                "inference_allowed": False,
                "docking_allowed": False,
                "official_K_change_allowed": False,
            },
            "purpose": "w3_pre_review_recomputation_and_approval_gate_only_not_admission",
        },
        "source_commits": panel_audit["source_commits"],
        "input_hashes": {
            "panel_hashes": panel_audit["panel_hashes"],
            "followup_tables": panel_audit["followup_tables"],
            "registry_sha256": panel_audit["registry_sha256"],
            "denominators_sha256": panel_audit["denominators_sha256"],
            "fresh_summary_sha256": panel_audit["fresh_summary_sha256"],
            "fresh_pocket_summary_sha256": snapshot["files"]["fresh_pocket_summary"]["expected_sha256"],
            "manifest_sha256": panel_audit["manifest_verification"]["manifest_sha256"],
            "w3_252_evidence_sha256": invariants["prior_files_sha256"],
        },
        "manifest_verification": {
            k: v for k, v in panel_audit["manifest_verification"].items() if k != "entries_by_path"
        },
        "panel_summary": {
            "panels": panel_audit["panels"],
            "combined": panel_audit["combined"],
            "by_group_all": panel_audit["by_group_all"],
            "all_31_pairs_explicitly_combined_by_composite_key": True,
            "old_22_reported_separately_not_double_counted": True,
            "new_panel_required_for_approval": True,
            "panel_denominators_preserved": True,
        },
        "control_ledger": {
            "row_count": 31,
            "columns": panel_audit["ledger_columns"],
            "canonical_sha256": panel_audit["ledger_canonical_sha256"],
            "ledger_canonical_sha256": panel_audit["ledger_canonical_sha256"],
            "ledger_tsv_sha256": ledger_ts_sha,
            "rows": panel_audit["ledger_export"],
            "failure_diagnostics": panel_audit["failure_diagnostics"],
            "failures_vs_missing_inputs": panel_audit["failures_vs_missing_inputs"],
            "n15_alternate_position": panel_audit["n15_alternate_position"],
        },
        "approval_verification": {
            "schema_id": APPROVAL_SCHEMA_ID,
            "production_policy_allows_synthetic": False,
            "real_data_gate": real_gate,
            "real_data_gate_with_any_supplied_bundle_remains_blocked": True,
            "booleans_only_approval_rejected": bool_gate,
            "actual_control_failures_vs_missing_approval_distinguished": True,
            "failure_classes": {
                "actual_control_failures": ["P_02", "P_03", "N_10", "N_15"],
                "missing_panel_inputs": [],
                "missing_central_approval": True,
                "tampering_duplicate_id_swap_mixed_version_hash_mismatch_reuse": "FAIL_CLOSED",
            },
            "synthetic_positive_fixture": {
                "isolated_from_real_w2_evidence": True,
                "positive_status": synthetic["positive_gate"]["status"],
                "positive_approved": synthetic["positive_gate"]["approved"],
                "positive_scope": synthetic["positive_gate"],
                "production_rejection_status": synthetic["production_rejection_gate"]["status"],
                "production_rejection_approved": synthetic["production_rejection_gate"]["approved"],
                "replay_rejected": synthetic["replay_gate"]["approved"] is False,
                "missing_approval_blocked": synthetic["missing_approval_gate"]["approved"] is False,
                "trusted_anchor_sha256": synthetic["trusted_anchor_sha256"],
            },
            "real_approval_issued": False,
            "official_approval_file_written": False,
            "single_use_nonce_ledger_supported": True,
        },
        "invariants": {
            **invariants,
            "existing_entrypoints_approval_consistency": entrypoints,
            "two_existing_w3_entrypoints_same_approval_state": entrypoints["all_identical_blocked"],
        },
        "blockers": [
            "ACTUAL_CONTROL_FAILURES:P_02,P_03,N_10,N_15",
            "OLD_W2_CONTROLS_FAILED_11_OF_13_P_02_P_03",
            "FOLLOWUP_W2_CONTROLS_FAILED_8_OF_9_N_10",
            "FRESH_W2_CONTROLS_FAILED_8_OF_9_N_15",
            "CENTRAL_APPROVAL_ABSENT_AND_NOT_ISSUED_BY_W3",
            "OFFICIAL_K_101_PRESERVED_NEW_CRITERION_NOT_APPLIED",
        ],
        "limitations": [
            "No official central approval was generated or consumed; real evidence remains blocked.",
            "27/31 is technical reporting only; any failure blocks the approval gate.",
            "N_15 alternate position overlap 0 is diagnostic only and cannot substitute the registered failure.",
            "Fresh W2 workstream completion is not waited on or assumed beyond the three pinned commits.",
        ],
        "central_reproduction_commands": commands,
        "outputs": {
            "evidence_json": _display_path(evidence_json_path),
            "evidence_md": _display_path(evidence_md_path),
            "ledger_tsv": _display_path(ledger_path),
            "ledger_tsv_sha256": ledger_ts_sha,
            "panel_hashes_json": _display_path(panel_hashes_path),
            "panel_hashes_json_sha256": panel_hashes_sha,
        },
    }
    evidence_md_path.write_text(_render_markdown(evidence), encoding="utf-8")
    evidence["outputs"]["evidence_md_sha256"] = sha256_file(evidence_md_path)
    evidence_json_path.write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    evidence["outputs"]["evidence_json_sha256"] = sha256_file(evidence_json_path)
    evidence["outputs"]["evidence_json_bytes"] = evidence_json_path.stat().st_size
    _require(evidence["outputs"]["evidence_json_bytes"] < 2 * 1024 * 1024,
             "committed evidence JSON exceeds 2 MiB limit")
    return evidence


def _render_expected_tsv_bytes(columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), delimiter="\t", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k) for k in columns})
    return buf.getvalue().encode("utf-8")


def _recompute_verification_context(w2_repo: str | Path) -> dict[str, Any]:
    snapshot = load_panel_snapshot(w2_repo)
    panel_audit = verify_panels(snapshot)
    invariants = verify_w3_invariants()
    roster_path = REPO_ROOT / EV_W3_252 / "early_candidates_293_corrected.tsv"
    roster_bytes = roster_path.read_bytes()
    _, roster_rows = parse_tsv(roster_bytes, "early_candidates_293_corrected.tsv")
    roster_ids = sorted(r["pdb_id"] for r in roster_rows)
    entrypoints = verify_existing_entrypoints(roster_ids)
    real_dataset = dict(panel_audit)
    real_dataset["target_set_sha256"] = canonical_sha256(roster_ids)
    real_dataset["target_count"] = len(roster_ids)
    real_dataset["synthetic_fixture"] = False
    real_dataset["failure_ids"] = EXPECTED_FAILURES["combined_all_31"]
    real_gate = evaluate_three_panel_approval_gate(real_dataset)
    synthetic = build_synthetic_positive_fixture()
    real_with_fake_gate = evaluate_three_panel_approval_gate(
        real_dataset,
        synthetic["approval_bundle"],
        trusted_anchor=synthetic["trusted_anchor"],
        allow_synthetic=True,
    )
    bools_only = {
        "controls_complete": True,
        "controls_pass": True,
        "pocket_verification_complete": True,
        "pocket_verification_pass": True,
        "central_approval_received": True,
        "new_criterion_application_authorized": True,
    }
    bool_gate = evaluate_three_panel_approval_gate(
        synthetic["dataset"], bools_only, trusted_anchor=bools_only, allow_synthetic=True
    )
    _require(real_gate["approved"] is False and real_gate["new_criterion_application_authorized"] is False
             and real_gate["actual_control_failures"] == EXPECTED_FAILURES["combined_all_31"],
             "recomputed real-data gate did not block on actual control failures")
    _require(real_with_fake_gate["approved"] is False
             and real_with_fake_gate["new_criterion_application_authorized"] is False,
             "recomputed real data was authorized by system/synthetic approval")
    _require(bool_gate["approved"] is False, "recomputed booleans-only approval was accepted")
    return {
        "snapshot": snapshot,
        "panel_audit": panel_audit,
        "invariants": invariants,
        "roster_bytes": roster_bytes,
        "roster_ids": roster_ids,
        "entrypoints": entrypoints,
        "real_gate": real_gate,
        "bool_gate": bool_gate,
        "synthetic": synthetic,
    }


def verify_committed_evidence(
    output_dir: str | Path = DEFAULT_EVIDENCE_DIR,
    *,
    w2_repo: str | Path = DEFAULT_W2_REPO,
) -> dict[str, Any]:
    """Verify committed evidence by independent recomputation from pinned W2 objects.

    The submitted JSON/TSV/MD/panel_hashes files are never trusted on their own
    digests: every control row, panel summary, failure list, hash binding and
    approval state is regenerated from the fixed W2 commits and preregistrations
    and compared exactly. Any mutation, deletion, duplicate key, malformed value
    or approval reuse fails closed with AuditError (CLI exit code 1).
    """
    out_dir = Path(output_dir)
    json_path = out_dir / "three_panel_control_audit.json"
    md_path = out_dir / "three_panel_control_audit.md"
    tsv_path = out_dir / "control_recompute_ledger_31.tsv"
    hashes_path = out_dir / "panel_hashes.json"
    for p in (json_path, md_path, tsv_path, hashes_path):
        _require(p.is_file(), f"committed Stage 2.5.3 evidence missing: {p}")
    _require(json_path.stat().st_size < 2 * 1024 * 1024, "committed evidence JSON exceeds 2 MiB")
    evidence = parse_json_bytes(json_path.read_bytes(), "three_panel_control_audit.json")
    panel_hashes_loaded = parse_json_bytes(hashes_path.read_bytes(), "panel_hashes.json")
    _require(isinstance(evidence, dict), "committed evidence JSON must be an object")
    _require(isinstance(panel_hashes_loaded, dict), "committed panel_hashes.json must be an object")
    required_top = {
        "schema_id", "stage", "label", "status", "central_acceptance",
        "protocol_reference", "target_set_binding", "non_sealing_guards",
        "source_commits", "input_hashes", "manifest_verification",
        "panel_summary", "control_ledger", "approval_verification",
        "invariants", "blockers", "limitations", "outputs",
    }
    missing_top = sorted(required_top - set(evidence))
    _require(not missing_top, f"committed evidence JSON missing required keys: {missing_top}")
    for key in (
        "protocol_reference", "target_set_binding", "non_sealing_guards",
        "source_commits", "input_hashes", "manifest_verification",
        "panel_summary", "control_ledger", "approval_verification",
        "invariants", "outputs",
    ):
        _require(isinstance(evidence[key], dict), f"committed evidence {key} must be an object")
    rows_in_json = evidence["control_ledger"].get("rows")
    _require(isinstance(rows_in_json, list), "committed evidence control_ledger.rows must be a list")
    outputs = evidence["outputs"]
    _require(isinstance(outputs.get("ledger_tsv_sha256"), str)
             and isinstance(outputs.get("panel_hashes_json_sha256"), str)
             and isinstance(outputs.get("evidence_md_sha256"), str)
             and isinstance(evidence["control_ledger"].get("ledger_tsv_sha256"), str),
             "committed evidence output hashes missing or malformed")
    _require(evidence.get("schema_id") == "betelgeuze.step11_stage2_5_3.w3.audit/1.0.0",
             "committed evidence schema_id altered")
    _require(evidence.get("stage") == "step11_stage2_5_3_w3"
             and evidence.get("label") == "Stage 2.5.3 W3 31-pair three-panel control recomputation and central approval verifier",
             "committed evidence stage/label altered")
    _require(evidence.get("status") == "READY_FOR_CENTRAL_REVIEW", "committed evidence status altered")
    _require(evidence.get("central_acceptance") == "SEPARATE_NOT_ASSUMED",
             "committed evidence central_acceptance altered")
    _require(sha256_file(tsv_path) == evidence["control_ledger"]["ledger_tsv_sha256"],
             "committed ledger TSV SHA mismatch")
    _require(sha256_file(hashes_path) == outputs["panel_hashes_json_sha256"],
             "committed panel_hashes.json SHA mismatch")
    _require(sha256_file(md_path) == outputs["evidence_md_sha256"],
             "committed evidence MD SHA mismatch")

    ctx = _recompute_verification_context(w2_repo)
    pa = ctx["panel_audit"]
    inv = ctx["invariants"]
    roster_ids = ctx["roster_ids"]
    roster_bytes = ctx["roster_bytes"]
    entrypoints = ctx["entrypoints"]
    synthetic = ctx["synthetic"]
    expected_guards = {
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "vault_sealed": False,
        "locked_v1_exists": (REPO_ROOT / "locked_v1").exists(),
        "official_K_preserved": 101,
        "new_criterion_applied": False,
        "new_criterion_application_authorized": False,
        "sealing_allowed": False,
        "training_allowed": False,
        "inference_allowed": False,
        "docking_allowed": False,
        "official_K_change_allowed": False,
        "real_approval_issued": False,
        "claim_flags": {
            "sealing_allowed": False,
            "training_allowed": False,
            "inference_allowed": False,
            "docking_allowed": False,
            "official_K_change_allowed": False,
        },
        "purpose": "w3_pre_review_recomputation_and_approval_gate_only_not_admission",
    }
    _require(not (REPO_ROOT / "locked_v1").exists(), "locked_v1 must remain absent")
    _require(evidence["non_sealing_guards"] == expected_guards,
             "committed non-sealing guards altered: mismatch with expected non-sealing invariants")
    expected_protocol_reference = {
        "protocol": "SEALED_R5_PROTOCOL_V2_2.md",
        "protocol_version": "2.2-frozen",
        "protocol_sha256": PROTOCOL_SHA256,
        "official_K_preserved": 101,
        "official_K_changed": False,
        "new_criterion_applied": False,
        "new_criterion_application_authorized": False,
    }
    _require(evidence["protocol_reference"] == expected_protocol_reference,
             "committed protocol reference altered")
    expected_binding = {
        "roster_count": len(roster_ids),
        "roster_file_sha256": sha256_bytes(roster_bytes),
        "roster_canonical_ids_sha256": canonical_sha256(roster_ids),
        "four_hp7_excluded_unknown": True,
        "protocol_sha256": PROTOCOL_SHA256,
        "central_approval_evidence_status": "ABSENT",
        "central_approval_file_emitted": False,
    }
    _require(len(roster_ids) == 293 and evidence["target_set_binding"] == expected_binding,
             "committed evidence target/protocol binding altered")
    _require(evidence["source_commits"] == pa["source_commits"],
             "committed source_commits altered")
    expected_followup = pa["followup_tables"]
    _require(expected_followup["updated_case_results"]["rows"] == 97
             and expected_followup["updated_hit_calls"]["rows"] == 431
             and expected_followup["updated_cluster_results"]["rows"] == 53,
             "recomputed followup table counts 97/431/53 mismatch")
    expected_input_hashes = {
        "panel_hashes": pa["panel_hashes"],
        "followup_tables": expected_followup,
        "registry_sha256": pa["registry_sha256"],
        "denominators_sha256": pa["denominators_sha256"],
        "fresh_summary_sha256": pa["fresh_summary_sha256"],
        "fresh_pocket_summary_sha256": ctx["snapshot"]["files"]["fresh_pocket_summary"]["expected_sha256"],
        "manifest_sha256": pa["manifest_verification"]["manifest_sha256"],
        "w3_252_evidence_sha256": inv["prior_files_sha256"],
    }
    _require(evidence["input_hashes"] == expected_input_hashes,
             "committed input hashes altered: mismatch with pinned W2 commits and tables")
    expected_manifest = {
        k: v for k, v in pa["manifest_verification"].items() if k != "entries_by_path"
    }
    _require(evidence["manifest_verification"] == expected_manifest,
             "committed manifest verification altered")
    expected_panel_summary = {
        "panels": pa["panels"],
        "combined": pa["combined"],
        "by_group_all": pa["by_group_all"],
        "all_31_pairs_explicitly_combined_by_composite_key": True,
        "old_22_reported_separately_not_double_counted": True,
        "new_panel_required_for_approval": True,
        "panel_denominators_preserved": True,
    }
    _require(evidence["panel_summary"] == expected_panel_summary,
             "committed panel summary altered: does not match independently recomputed 11/13, 8/9, 8/9")
    expected_tsv_bytes = _render_expected_tsv_bytes(pa["ledger_columns"], pa["ledger_export"])
    expected_tsv_sha = sha256_bytes(expected_tsv_bytes)
    _require(tsv_path.read_bytes() == expected_tsv_bytes,
             "committed ledger TSV SHA mismatch or bytes do not match recomputed 31-row ledger")
    expected_control_ledger = {
        "row_count": 31,
        "columns": pa["ledger_columns"],
        "canonical_sha256": pa["ledger_canonical_sha256"],
        "ledger_canonical_sha256": pa["ledger_canonical_sha256"],
        "ledger_tsv_sha256": expected_tsv_sha,
        "rows": pa["ledger_export"],
        "failure_diagnostics": pa["failure_diagnostics"],
        "failures_vs_missing_inputs": pa["failures_vs_missing_inputs"],
        "n15_alternate_position": pa["n15_alternate_position"],
    }
    _require(evidence["control_ledger"] == expected_control_ledger,
             "committed control ledger altered: JSON rows/counts/hashes do not match independently recomputed 31-row ledger")
    fields, tsv_rows = parse_tsv(tsv_path.read_bytes(), "committed ledger TSV")
    _require(fields == pa["ledger_columns"], "committed ledger TSV columns altered")
    _require(len(tsv_rows) == 31, "committed ledger TSV must contain exactly 31 rows")
    _require(len({r["control_uid"] for r in tsv_rows}) == 31
             and len({(r["panel_id"], r["pair_id"]) for r in tsv_rows}) == 31,
             "committed ledger TSV duplicate or missing composite key")
    expected_tsv_rows = [
        {c: "" if row.get(c) is None else str(row.get(c)) for c in pa["ledger_columns"]}
        for row in pa["ledger_export"]
    ]
    _require(tsv_rows == expected_tsv_rows,
             "committed ledger TSV rows altered: values or composite keys differ from recomputed ledger")
    _require(evidence["control_ledger"]["rows"] == pa["ledger_export"],
             "committed control ledger JSON rows altered")
    expected_panel_hashes_payload = {
        "schema_id": "betelgeuze.step11_stage2_5_3.w3.panel_hashes/1.0.0",
        "protocol_sha256": PROTOCOL_SHA256,
        "source_commits": pa["source_commits"],
        "panel_hashes": pa["panel_hashes"],
        "followup_tables": pa["followup_tables"],
        "target_set_sha256": canonical_sha256(roster_ids),
        "registry_sha256": pa["registry_sha256"],
        "denominators_sha256": pa["denominators_sha256"],
        "fresh_summary_sha256": pa["fresh_summary_sha256"],
        "manifest_sha256": pa["manifest_verification"]["manifest_sha256"],
        "manifest_verification": expected_manifest,
        "w3_252_evidence_sha256": inv["prior_files_sha256"],
    }
    _require(panel_hashes_loaded == expected_panel_hashes_payload,
             "committed panel_hashes.json altered: does not match independently recomputed hashes")
    expected_panel_hashes_bytes = (
        json.dumps(expected_panel_hashes_payload, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    _require(hashes_path.read_bytes() == expected_panel_hashes_bytes,
             "committed panel_hashes.json bytes altered")
    expected_approval = {
        "schema_id": APPROVAL_SCHEMA_ID,
        "production_policy_allows_synthetic": False,
        "real_data_gate": ctx["real_gate"],
        "real_data_gate_with_any_supplied_bundle_remains_blocked": True,
        "booleans_only_approval_rejected": ctx["bool_gate"],
        "actual_control_failures_vs_missing_approval_distinguished": True,
        "failure_classes": {
            "actual_control_failures": ["P_02", "P_03", "N_10", "N_15"],
            "missing_panel_inputs": [],
            "missing_central_approval": True,
            "tampering_duplicate_id_swap_mixed_version_hash_mismatch_reuse": "FAIL_CLOSED",
        },
        "synthetic_positive_fixture": {
            "isolated_from_real_w2_evidence": True,
            "positive_status": synthetic["positive_gate"]["status"],
            "positive_approved": synthetic["positive_gate"]["approved"],
            "positive_scope": synthetic["positive_gate"],
            "production_rejection_status": synthetic["production_rejection_gate"]["status"],
            "production_rejection_approved": synthetic["production_rejection_gate"]["approved"],
            "replay_rejected": synthetic["replay_gate"]["approved"] is False,
            "missing_approval_blocked": synthetic["missing_approval_gate"]["approved"] is False,
            "trusted_anchor_sha256": synthetic["trusted_anchor_sha256"],
        },
        "real_approval_issued": False,
        "official_approval_file_written": False,
        "single_use_nonce_ledger_supported": True,
    }
    _require(evidence["approval_verification"] == expected_approval,
             "committed approval verification altered: does not match independently recomputed approval gate")
    expected_invariants = {
        **inv,
        "existing_entrypoints_approval_consistency": entrypoints,
        "two_existing_w3_entrypoints_same_approval_state": entrypoints["all_identical_blocked"],
    }
    _require(evidence["invariants"] == expected_invariants,
             "committed W3 invariants altered: does not match recomputed 293/219/198/51/37/82 invariants")
    expected_blockers = [
        "ACTUAL_CONTROL_FAILURES:P_02,P_03,N_10,N_15",
        "OLD_W2_CONTROLS_FAILED_11_OF_13_P_02_P_03",
        "FOLLOWUP_W2_CONTROLS_FAILED_8_OF_9_N_10",
        "FRESH_W2_CONTROLS_FAILED_8_OF_9_N_15",
        "CENTRAL_APPROVAL_ABSENT_AND_NOT_ISSUED_BY_W3",
        "OFFICIAL_K_101_PRESERVED_NEW_CRITERION_NOT_APPLIED",
    ]
    expected_limitations = [
        "No official central approval was generated or consumed; real evidence remains blocked.",
        "27/31 is technical reporting only; any failure blocks the approval gate.",
        "N_15 alternate position overlap 0 is diagnostic only and cannot substitute the registered failure.",
        "Fresh W2 workstream completion is not waited on or assumed beyond the three pinned commits.",
    ]
    _require(evidence["blockers"] == expected_blockers, "committed blockers altered")
    _require(evidence["limitations"] == expected_limitations, "committed limitations altered")
    _require(outputs.get("ledger_tsv_sha256") == expected_tsv_sha,
             "committed evidence outputs ledger_tsv_sha256 altered")
    _require(outputs.get("panel_hashes_json_sha256") == sha256_bytes(expected_panel_hashes_bytes),
             "committed evidence outputs panel_hashes_json_sha256 altered")
    expected_md = _render_markdown(evidence)
    _require(md_path.read_text(encoding="utf-8") == expected_md,
             "committed evidence MD altered: does not match canonical rendered evidence")
    _require(outputs.get("evidence_md_sha256") == sha256_bytes(expected_md.encode("utf-8")),
             "committed evidence outputs evidence_md_sha256 altered")
    _require(evidence["approval_verification"]["real_data_gate"]["approved"] is False
             and evidence["approval_verification"]["real_data_gate"]["new_criterion_application_authorized"] is False
             and evidence["approval_verification"]["real_approval_issued"] is False
             and evidence["approval_verification"]["official_approval_file_written"] is False,
             "committed evidence real approval state altered")
    _require(not list(out_dir.glob("central_approval*.json")),
             "an official central approval file must not be emitted")
    return evidence


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--output-dir", default=str(DEFAULT_EVIDENCE_DIR))
    parser.add_argument("--w2-repo", default=str(DEFAULT_W2_REPO))
    args = parser.parse_args(argv)
    if args.verify_only:
        try:
            evidence = verify_committed_evidence(args.output_dir, w2_repo=args.w2_repo)
        except AuditError as exc:
            print(f"AuditError: {exc}", file=sys.stderr)
            return 1
        evidence_json_path = Path(args.output_dir) / "three_panel_control_audit.json"
        print(json.dumps({
            "status": evidence["status"],
            "schema_id": evidence["schema_id"],
            "real_data_gate_status": evidence["approval_verification"]["real_data_gate"]["status"],
            "evidence_json_sha256": sha256_file(evidence_json_path),
        }, indent=2))
        return 0
    evidence = build_evidence(w2_repo=args.w2_repo, output_dir=args.output_dir)
    print(json.dumps({
        "status": evidence["status"],
        "schema_id": evidence["schema_id"],
        "panel_summary": {
            pid: {
                "pass_pairs": s["pass_pairs"],
                "fail_pairs": s["fail_pairs"],
                "failure_ids": s["failure_ids"],
            }
            for pid, s in evidence["panel_summary"]["panels"].items()
        },
        "all_31": {
            "total": 31,
            "pass": 27,
            "fail": 4,
            "failures": ["P_02", "P_03", "N_10", "N_15"],
        },
        "real_data_gate_status": evidence["approval_verification"]["real_data_gate"]["status"],
        "synthetic_positive_status": evidence["approval_verification"]["synthetic_positive_fixture"]["positive_status"],
        "existing_entrypoints_consistent_blocked": evidence["invariants"]["two_existing_w3_entrypoints_same_approval_state"],
        "evidence_json_bytes": evidence["outputs"]["evidence_json_bytes"],
        "evidence_json_sha256": evidence["outputs"]["evidence_json_sha256"],
        "ledger_tsv_sha256": evidence["outputs"]["ledger_tsv_sha256"],
        "panel_hashes_json_sha256": evidence["outputs"]["panel_hashes_json_sha256"],
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
