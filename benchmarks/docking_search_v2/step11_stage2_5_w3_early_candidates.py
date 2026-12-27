#!/usr/bin/env python3
"""Stage 2.5 W3 — 2010–2014 early-candidate independent preflight.

Non-sealing, zero-torch, zero-network research preflight.  This worker only
reads frozen caches/evidence from earlier stages and writes its own evidence
under ``benchmarks/docking_search_v2/evidence/step11_stage2_5/w3`` plus large
working artifacts under ``~/.betelgeuze/benchmarks/step11_stage2_5/w3``.

All checks fail closed on missing or mutated inputs.  W2 control/pocket
verification and central approval are required before any new criterion can be
applied as final eligibility; consequently this script reports diagnostic
flags only and never promotes a new clean cohort, seals a vault, authorizes
training, or runs docking/inference.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

MIB = 1024 * 1024
_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parents[1]
_EVIDENCE_DIR = _MODULE_DIR / "evidence" / "step11_stage2_5" / "w3"
_DEFAULT_WORK_ROOT = Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5" / "w3"
_STAGE2_3_ROOT = Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_protocol_v2" / "stage2_3_early"
_STAGE2_2_ROOT = Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_2"
_VAULT_ROOT = Path.home() / ".betelgeuze" / "sealed_r5_vault"
_OPTION_A_FASTA = Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_protocol_v2" / "option_a" / "fasta" / "all_years_prefilter_unique_sequences.fasta"

_BASE_COMMIT = "e93e1b2a2"
_EARLY_ROSTER_SHA256 = "5336777060977cbfda4b734f27ba25cfec97fa0d0f08174b1842df88cbbc7cfd"
_EARLY_YEAR_COUNTS = {2014: 83, 2013: 79, 2012: 47, 2011: 47, 2010: 37}
_EARLY_YEAR_HASHES = {
    2014: "38f6e048f3a154ff36392d9e0e9c5f90ec1d52c79f0413cf8cf518e93ca36d0b",
    2013: "5b3edc13bdba60b9a9a7e143ec87d3f78e4201a45a492c07f687b23cb5d8ede8",
    2012: "fadf9ff66388bf5c98cd1f05030f5b4d2b1023bbada4ced9f8fa69904f9f12dd",
    2011: "29bd4cc84d07157ba828fa34f56b87a935e028a913233565a800c7868fa2b0eb",
    2010: "8826c0b6c4bb97fc645a251f3487cbda2abceb0bda7992032a43b8f45b5b2ba7",
}

_PROTOCOL_V2_2_SHA256 = "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"
_PROTOCOL_V2_1_SHA256 = "0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8"
_PROTOCOL_V2_SHA256 = "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1"

_EXPECTED_HASHES: dict[str, tuple[str, str]] = {
    "protocol_v2_2": (_REPO_ROOT / "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md", _PROTOCOL_V2_2_SHA256),
    "w1_exposure_evidence": (
        _MODULE_DIR / "evidence/step11_stage2_2_2_w1_exposure_contract_audit.json",
        "27fe3b5e9a6b68598dafe9833cbbb767eaa535ff9a95810b885170c76b0ac9b8",
    ),
    "w1_contract": (
        _MODULE_DIR / "evidence/step11_stage2_2_w1_protocol_v2_1_contract.json",
        "e51a4273d185cf09808f13142a5e903a7ce5b96552d0f443c4504e3f034a2dcc",
    ),
    "w2_audit": (
        _MODULE_DIR / "evidence/step11_stage2_2_w2_structural_pb_audit.json",
        "a5f138bdab860cf3ea5218a5e39ecb82eda6bb6e91467a66ef4640d7b37b5bde",
    ),
    "w3_leakage": (
        _MODULE_DIR / "evidence/step11_stage2_2_w3_leakage_and_attribution.json",
        "4c03f1bac247244d98cdd6ade4186697a59d8aa9146ac271fb23f062c27290e1",
    ),
    "stage2_4_receipt": (
        _MODULE_DIR / "evidence/step11_stage2_4/receipt.md",
        "6e4b27f8cb7a7b3babdeb3b84a587320f0da034329fc091aea2429f11647a0b3",
    ),
    "stage2_4_all_573": (
        _MODULE_DIR / "evidence/step11_stage2_4/all_573.tsv",
        "e1fe64876f949bbfefa3587b4467bd4a85591da06336ad73818ae73d16fec6e2",
    ),
    "stage2_4_controls": (
        _MODULE_DIR / "evidence/step11_stage2_4/controls.tsv",
        "f5a7fe72660cc5949a1d8feb2570eb90e99a8341812a4d99bf7e00764c0b1785",
    ),
    "stage2_4_strict_277": (
        _MODULE_DIR / "evidence/step11_stage2_4/strict_277.tsv",
        "68378ef59cebe74c8d942c31426181c9bade5bf98926dfb0202cef298b98399c",
    ),
    "frozen_population_manifest": (
        _STAGE2_2_ROOT / "frozen_population_1801_manifest.json",
        "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b",
    ),
    "w2_detail": (
        _STAGE2_2_ROOT / "w2_structural_pb_1801_detail.json",
        "36fc6c11586f8509097ce6bf56e04f65568b64961aa3c855d6433d49d655de93",
    ),
    "option_a_fasta": (
        _OPTION_A_FASTA,
        "d08fcb62acf5c509a429a497c153edf676c09d81fc8407d8d5bd183e8356d4c9",
    ),
    "scope_sets": (
        Path.home() / ".betelgeuze/benchmarks/step11_stage1_5/analysis/part_b_g4_scope_sets.json",
        "56518e823b975c0fbad6cb5de73f7aa4a436829f5295c7da8c57aac29658dd3a",
    ),
    "ref_full_fasta": (
        Path.home() / ".betelgeuze/sealed_r5_vault/work/ref_full.fasta",
        "c116310396247680d71b387358f4664b7485bb7854931dfa8536343dd078e9d6",
    ),
    "ref_full_map": (
        Path.home() / ".betelgeuze/sealed_r5_vault/work/ref_full_map.json",
        "d8467871ccec46361bfea4c6b227e5e34678d21774f18b43d4a72b76a0669190",
    ),
    "protected_refs": (
        Path.home() / ".betelgeuze/benchmarks/step11_stage1_4/g6_diversity/analysis/protected_reference_sequences.json",
        "dc7c5590f38d83a29b99465729b6dce3d8ecbd238f0f21a4e92ee89fcfb1e8c2",
    ),
    "protected_full_fasta": (
        Path.home() / ".betelgeuze/benchmarks/step11_stage1_4/g6_diversity/analysis/protected_full_targets.fasta",
        "9f6c929fd56ac2968b96f5ba7339c799a07ce6549266872a38b0de46658f88d0",
    ),
    "train_manifest": (
        Path.home() / ".gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/train_r3_manifest.json",
        "e746a783d1057752640fb6170bc0355f19bf23495dc55c9a41cd83ff2b301219",
    ),
    "eval_canonical": (
        Path.home() / ".betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json",
        "3aacd27129819ea58f6c0634223ef0e193b8b7964da38d7be1cf3996402fc4f7",
    ),
    "prior_cohorts": (
        Path.home() / ".betelgeuze/sealed_r5_vault/work/prior_cohorts.json",
        "bf23cca4f0ee23aeb238b0530066954ab653256f0b63e45ce7da1bd88d4b0cd5",
    ),
    "lit_pcba_manifest": (
        Path.home() / ".betelgeuze/benchmarks/lit_pcba/manifest.json",
        "f41a272636fb04e18e8b70ad0276a362dd452ec1c8c8ccf41b3bda2399092403",
    ),
    "overlap_json": (
        _STAGE2_3_ROOT / "analysis/overlap.json",
        "2e4b94e6620da12b6b2ecc26897676b7e4c2c3b23cb8da2bef7a2067d327e0f0",
    ),
}
for _year in range(2010, 2015):
    _EXPECTED_HASHES[f"metadata_{_year}"] = (
        _STAGE2_3_ROOT / f"analysis/metadata_{_year}_protocol_v2.json",
        {
            2010: "795a6c67f355db8f1cf09da9cb44858b72b9f198686f55d0a4a1583c1cddce7c",
            2011: "9562a7f17d30c2e0f8e34eb75fec633e62c6fc1b5c0ea126e5872a48931bf254",
            2012: "0d0b3434542374cb3b3cee3c6f58c5b8843c1dfe5c63eb2669ec62edadf34d7c",
            2013: "78dd5f0ed543f54148569a257609db79af2ce2a8d522d516b60027ed817d1334",
            2014: "1e6116c1eb4ec7331e018e2dcb28bbe537da02a63341cd9c367e5c4e6e72cd26",
        }[_year],
    )

_STAGE2_3_REFERENCE = {
    "commit": "f80f360e0",
    "json_path": "benchmarks/docking_search_v2/evidence/step11_stage2_3_early_feasibility.json",
    "json_sha256": "6eba812db3a6edcbfc4703ffdf44e6a3e2021275fe527d60e978f30196910bc9",
    "md_path": "benchmarks/docking_search_v2/evidence/step11_stage2_3_early_feasibility.md",
    "md_sha256": "a1bd74650c53537db7154a63d08551cf036c1abde2cbdd011515ea3d9a5d7185",
}

_SCOPE_NAMES = ("strict_current_g4_scope", "verified_g4_scope", "protected_combined_scope")


class EnginePaths:
    """Owned Stage 2.5 paths; all tunable for fail-closed unit tests."""

    def __init__(
        self,
        *,
        evidence_dir: str | Path = _EVIDENCE_DIR,
        work_root: str | Path = _DEFAULT_WORK_ROOT,
        stage2_3_root: str | Path = _STAGE2_3_ROOT,
        stage2_2_root: str | Path = _STAGE2_2_ROOT,
        vault_root: str | Path = _VAULT_ROOT,
        option_a_fasta: str | Path = _OPTION_A_FASTA,
        w2_stage2_5_receipt: str | Path | None = None,
    ) -> None:
        self.evidence_dir = Path(evidence_dir)
        self.work_root = Path(work_root)
        self.stage2_3_root = Path(stage2_3_root)
        self.stage2_2_root = Path(stage2_2_root)
        self.vault_root = Path(vault_root)
        self.option_a_fasta = Path(option_a_fasta)
        self.w2_stage2_5_receipt = (
            Path(w2_stage2_5_receipt)
            if w2_stage2_5_receipt is not None
            else _MODULE_DIR / "evidence/step11_stage2_5/w2/controls_and_pockets_receipt.json"
        )
        self.global_cache = self.work_root / "global_pairwise"
        self.mmseqs_cache = self.work_root / "mmseqs"
        self.lit_cache = self.work_root / "lit_pcba"
        self.detail_path = self.work_root / "early_candidates_detail.json"
        self.evidence_json = self.evidence_dir / "early_candidates_audit.json"
        self.evidence_md = self.evidence_dir / "early_candidates_audit.md"
        self.roster_tsv = self.evidence_dir / "early_candidates_293.tsv"
        self.run_manifest = self.work_root / "run_manifest.json"


# ---------------------------------------------------------------------------
# Generic fail-closed helpers
# ---------------------------------------------------------------------------


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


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
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def read_json(path: str | Path) -> Any:
    target = Path(path)
    require(target.is_file(), f"required JSON missing: {target}")
    with target.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_text_atomic(path: str | Path, text: str) -> str:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, target)
    return sha256_file(target)


def write_json_atomic(path: str | Path, payload: Any) -> str:
    return write_text_atomic(
        path,
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
    )


def sha256_ids(ids: Sequence[str]) -> str:
    return sha256_text("".join(f"{item}\n" for item in sorted(ids)))


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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


def _w3_module() -> Any:
    return _load_module(
        _MODULE_DIR / "step11_stage2_2_leakage_and_attribution.py",
        "step11_stage2_5_w3_lib_stage2_2_leakage",
    )


def _w1_amendment_module() -> Any:
    return _load_module(
        _MODULE_DIR / "step11_sealed_r5_protocol_v2_1_amendment.py",
        "step11_stage2_5_w1_v2_1_amendment",
    )


def _w1_contract_validate_module() -> Any:
    return _load_module(
        _MODULE_DIR / "step11_sealed_r5_protocol_v2_contract.py",
        "step11_stage2_5_w1_v2_contract",
    )


def _w2_module() -> Any:
    return _load_module(
        _MODULE_DIR / "step11_stage2_2_2_global_pairwise_audit.py",
        "step11_stage2_5_w2_global_pairwise",
    )


# ---------------------------------------------------------------------------
# Input provenance and structural guards
# ---------------------------------------------------------------------------


def verify_inputs(paths: EnginePaths) -> dict[str, Any]:
    """Verify every frozen input digest before reading any payload."""

    provenance: dict[str, Any] = {}
    for label, (default_path, expected) in _EXPECTED_HASHES.items():
        path = default_path
        if label == "option_a_fasta":
            path = paths.option_a_fasta
        elif label.startswith("metadata_"):
            path = paths.stage2_3_root / "analysis" / default_path.name
        elif label == "overlap_json":
            path = paths.stage2_3_root / "analysis" / default_path.name
        elif label == "frozen_population_manifest":
            path = paths.stage2_2_root / "frozen_population_1801_manifest.json"
        elif label == "w2_detail":
            path = paths.stage2_2_root / "w2_structural_pb_1801_detail.json"
        require(path.is_file(), f"frozen input missing [{label}]: {path}")
        actual = sha256_file(path)
        require(
            actual == expected,
            f"frozen input SHA mismatch [{label}]: expected {expected}, got {actual}",
        )
        provenance[label] = {
            "path": str(path),
            "sha256": actual,
            "bytes": path.stat().st_size,
            "expected_sha256": expected,
        }
    for label in (
        "w2_stage2_5_receipt",
    ):
        path = paths.w2_stage2_5_receipt
        if path.is_file():
            provenance[label] = {
                "path": str(path),
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
                "present": True,
            }
        else:
            provenance[label] = {
                "path": str(path),
                "present": False,
                "status": "MISSING_FAIL_CLOSED",
            }
    for label, path in (
        ("w3_script", _MODULE_DIR / "step11_stage2_2_leakage_and_attribution.py"),
        ("w2_module", _MODULE_DIR / "step11_stage2_2_2_global_pairwise_audit.py"),
        ("w1_amendment_module", _MODULE_DIR / "step11_sealed_r5_protocol_v2_1_amendment.py"),
        ("w1_parent_contract_module", _MODULE_DIR / "step11_sealed_r5_protocol_v2_contract.py"),
        ("self_script", Path(__file__)),
    ):
        require(path.is_file(), f"source module missing [{label}]: {path}")
        provenance[label] = {
            "path": str(path),
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
        }
    require(not (paths.vault_root / "locked_v1").exists(), "locked_v1 MUST remain absent")
    return provenance


def _load_w1_contract() -> dict[str, Any]:
    contract = read_json(_MODULE_DIR / "evidence/step11_stage2_2_w1_protocol_v2_1_contract.json")
    require(contract.get("protocol_v2_1_sha256") == _PROTOCOL_V2_1_SHA256, "W1 v2.1 contract digest mismatch")
    require(contract.get("parent_protocol_v2_sha256") == _PROTOCOL_V2_SHA256, "W1 parent v2 digest mismatch")
    require(contract.get("G4_STATUS") == "BLOCKED", "W1 contract G4 must be BLOCKED")
    require(contract.get("G6_STATUS") == "BLOCKED", "W1 contract G6 must be BLOCKED")
    require(contract.get("STAGE2_TRAINING_AUTHORIZED") is False, "W1 contract training flag must be false")
    require(contract.get("locked_v1_exists") is False, "W1 contract locked_v1 must be false")
    require(contract.get("vault_sealed") is False, "W1 contract vault must be unsealed")
    require(contract.get("require_lock1_freeze_before_r41_training") is True, "R4.1 freeze requirement missing")
    return contract


def _load_stage2_4_inputs() -> dict[str, Any]:
    receipt = _MODULE_DIR / "evidence/step11_stage2_4/receipt.md"
    receipt_text = receipt.read_text(encoding="utf-8")
    match = re.search(r"```json\s*\n(\{.*?\})\s*\n```", receipt_text, flags=re.S)
    require(match is not None, "Stage 2.4 receipt JSON block missing")
    payload = json.loads(match.group(1))
    require(isinstance(payload, dict), "Stage 2.4 receipt JSON block malformed")
    require(payload.get("protocol_sha256") == _PROTOCOL_V2_2_SHA256, "Stage 2.4 protocol digest mismatch")
    guards = payload.get("guards", {})
    require(guards.get("locked_v1_exists") is False, "Stage 2.4 locked_v1 guard failed")
    require(guards.get("vault_sealed") is False, "Stage 2.4 vault guard failed")
    require(payload.get("lock1_sealing_allowed") is False, "Stage 2.4 sealing guard failed")
    rows = _read_tsv(_MODULE_DIR / "evidence/step11_stage2_4/all_573.tsv")
    require(len(rows) == 573 and len({r["pdb_id"] for r in rows}) == 573, "Stage 2.4 573 denominator broken")
    controls = _read_tsv(_MODULE_DIR / "evidence/step11_stage2_4/controls.tsv")
    require(len(controls) == 307, "Stage 2.4 controls denominator changed")
    return {"receipt": payload, "rows": rows, "controls": controls}


def _read_tsv(path: str | Path, delimiter: str = "\t") -> list[dict[str, str]]:
    target = Path(path)
    require(target.is_file(), f"TSV missing: {target}")
    lines = target.read_text(encoding="utf-8").splitlines()
    require(bool(lines), f"TSV empty: {target}")
    header = lines[0].split(delimiter)
    rows = []
    for line in lines[1:]:
        if not line.strip():
            continue
        parts = line.split(delimiter)
        require(len(parts) == len(header), f"malformed TSV row in {target}")
        rows.append(dict(zip(header, parts)))
    return rows


def _canonical_pdb(value: Any) -> str:
    return str(value or "").strip().upper()


def _parse_fasta(path: str | Path) -> dict[str, str]:
    target = Path(path)
    require(target.is_file(), f"FASTA missing: {target}")
    records: dict[str, str] = {}
    current: str | None = None
    with target.open(encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                header = line[1:].split()[0]
                require(header not in records, f"duplicate FASTA header: {header}")
                records[header] = ""
                current = header
            else:
                require(current is not None, f"sequence before header in {target}")
                records[current] += line.replace(" ", "").upper()
    return records


def _write_fasta(path: str | Path, records: Mapping[str, str]) -> str:
    lines: list[str] = []
    for key in sorted(records):
        lines.append(f">{key}")
        sequence = records[key]
        for offset in range(0, len(sequence), 80):
            lines.append(sequence[offset : offset + 80])
    return write_text_atomic(path, "\n".join(lines) + "\n")


def _load_candidate_universe(paths: EnginePaths) -> dict[str, Any]:
    """Load frozen Stage 2.2/2.3 context and verify roster consistency."""

    metadata: dict[int, dict[str, Any]] = {}
    for year in range(2010, 2015):
        payload = read_json(paths.stage2_3_root / f"analysis/metadata_{year}_protocol_v2.json")
        require(payload.get("year") == year, f"metadata year mismatch: {year}")
        require(
            len(payload["entries"]) == int(payload["counts"]["stage1_prefilter_passing_entries"]),
            f"metadata prefilter count mismatch: {year}",
        )
        require(payload["counts"].get("release_year_strict_validation_passed") is True, f"year window failed: {year}")
        metadata[year] = payload
        for entry in payload["entries"]:
            require(_canonical_pdb(entry["pdb_id"]) == entry["pdb_id"], "non-canonical metadata PDB id")
    overlap = read_json(paths.stage2_3_root / "analysis/overlap.json")
    groups = {
        year: {
            _canonical_pdb(member)
            for group in overlap["groups"][str(year)]
            for member in group["members"]
        }
        for year in range(2010, 2016)
    }
    require(len(groups[2015]) == 1801, "overlap baseline group is not 1801")
    roster_by_year: dict[int, list[str]] = {}
    for year in range(2014, 2009, -1):
        members = sorted(groups[year] - groups[year + 1])
        require(len(members) == _EARLY_YEAR_COUNTS[year], f"roster year count mismatch: {year}")
        require(
            sha256_text("\n".join(members) + "\n") == _EARLY_YEAR_HASHES[year],
            f"roster year digest mismatch: {year}",
        )
        metadata_ids = {entry["pdb_id"] for entry in metadata[year]["entries"]}
        require(set(members) <= metadata_ids, f"roster member absent from metadata: {year}")
        roster_by_year[year] = members
    roster = sorted(member for members in roster_by_year.values() for member in members)
    require(len(roster) == 293 and len(set(roster)) == 293, "early roster is not 293 unique PDB IDs")
    require(sha256_text("\n".join(roster) + "\n") == _EARLY_ROSTER_SHA256, "early roster digest mismatch")
    require(roster == sorted(set(roster)), "early roster ordering")
    manifest = read_json(paths.stage2_2_root / "frozen_population_1801_manifest.json")
    baseline_ids = {_canonical_pdb(entry["pdb_id"]) for entry in manifest["entries"]}
    require(len(baseline_ids) == 1801, "baseline manifest is not 1801")
    require(baseline_ids.isdisjoint(roster), "early roster overlaps baseline 1801")
    require("4HP7" not in roster, "4HP7 must stay outside the 293 roster")
    stage2_4 = _load_stage2_4_inputs()
    pb_pass_ids = {row["pdb_id"] for row in stage2_4["rows"]}
    require(len(pb_pass_ids) == 573, "PB-pass denominator is not 573")
    require(pb_pass_ids.isdisjoint(roster), "early roster overlaps 573 PB-pass set")
    return {
        "metadata": metadata,
        "overlap": overlap,
        "roster_by_year": roster_by_year,
        "roster": roster,
        "manifest": manifest,
        "baseline_ids": baseline_ids,
        "pb_pass_ids": pb_pass_ids,
        "stage2_4": stage2_4,
    }


def _entries_by_pdb(metadata: Mapping[int, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for year in sorted(metadata):
        for entry in metadata[year]["entries"]:
            pdb_id = _canonical_pdb(entry["pdb_id"])
            require(pdb_id not in out, f"duplicate metadata PDB: {pdb_id}")
            row = dict(entry)
            row["year"] = int(year)
            row["pdb_id"] = pdb_id
            out[pdb_id] = row
    return out


# ---------------------------------------------------------------------------
# 4HP7 UNKNOWN verification
# ---------------------------------------------------------------------------


def verify_4hp7_unknown(context: Mapping[str, Any]) -> dict[str, Any]:
    metadata = context["metadata"]
    roster = set(context["roster"])
    entries = _entries_by_pdb(metadata)
    require("4HP7" in entries, "4HP7 entry missing from metadata_2013")
    entry = entries["4HP7"]
    require(entry["year"] == 2013, "4HP7 year changed")
    require(entry.get("polymer_sequences") == [], "4HP7 must remain UNKNOWN_NO_POLYMER_SEQUENCE")
    ligand = entry.get("chosen_ligand") or {}
    require(ligand.get("ccd") == "GUN", "4HP7 chosen ligand changed")
    require(ligand.get("smiles") == "c1[nH]c2c(n1)C(=O)NC(=N2)N", "4HP7 ligand SMILES changed")
    require(ligand.get("inchikey") == "UYTPUPDQBNUYGX-UHFFFAOYSA-N", "4HP7 ligand InChIKey changed")
    unknown_ids = sorted(
        pid
        for pid, row in entries.items()
        if not row.get("polymer_sequences")
    )
    require(unknown_ids == ["4HP7"], f"unexpected no-polymer-sequence entries: {unknown_ids}")
    require(entry["pdb_id"] not in roster, "4HP7 must not be smuggled into 293 roster")
    require(
        int(metadata[2013]["counts"]["entries_without_polymer_sequences"]) == 1,
        "metadata_2013 unknown count must be 1",
    )
    require(
        int(metadata[2013]["counts"]["stage1_prefilter_passing_entries"])
        == int(metadata[2013]["counts"]["prefilter_passing_entries_with_polymer_sequences"]) + 1,
        "metadata_2013 unknown denominator must be preserved",
    )
    return {
        "pdb_id": "4HP7",
        "year": 2013,
        "status": "UNKNOWN_NO_POLYMER_SEQUENCE",
        "denominator_preserved": True,
        "included_in_293_roster": False,
        "included_in_unknown_no_polymer_sequence_total": 1,
        "polymer_sequences": [],
        "chosen_ligand": {
            "ccd": ligand.get("ccd"),
            "smiles": ligand.get("smiles"),
            "inchikey": ligand.get("inchikey"),
            "formula": ligand.get("formula"),
            "mw": ligand.get("mw"),
            "heavy_atoms": ligand.get("heavy_atoms"),
            "rotors": ligand.get("rotors"),
            "stereo_specified": ligand.get("stereo_specified"),
        },
        "resolution": entry.get("resolution"),
        "r_free": entry.get("r_free"),
        "reason": "no polymer_sequences in frozen metadata; cannot perform sequence/channel audit; excluded from the 293 definable candidates but retained in denominator/UNKNOWN accounting",
        "source": "metadata_2013_protocol_v2.json entries",
    }


# ---------------------------------------------------------------------------
# Exposure audit
# ---------------------------------------------------------------------------


def _load_exposure_sources(paths: EnginePaths) -> dict[str, set[str]]:
    train = read_json(
        Path.home() / ".gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/train_r3_manifest.json"
    )
    eval_data = read_json(Path.home() / ".betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json")
    scope_data = read_json(Path.home() / ".betelgeuze/benchmarks/step11_stage1_5/analysis/part_b_g4_scope_sets.json")
    prior = read_json(Path.home() / ".betelgeuze/sealed_r5_vault/work/prior_cohorts.json")

    train_ids = {_canonical_pdb(case.get("pdb_id")) for case in train["cases"]}
    eval_ids = {
        _canonical_pdb(case.get("pdb_id_normalized") or case.get("pdb_id"))
        for case in eval_data["cases"]
    }
    strict_prior = {_canonical_pdb(pid) for pid in scope_data["strict_current_g4_scope"]["pdb_ids"]}
    prior_ids = {_canonical_pdb(pid) for pid in prior["unique_pdb_ids"]}
    rmsd_ids = {
        _canonical_pdb(case.get("pdb_id_normalized") or case.get("pdb_id"))
        for case in eval_data["cases"]
        if _has_rmsd_metric(case.get("raw_metrics"))
    }
    require(len(train_ids) == 4269, f"training source count changed: {len(train_ids)}")
    require(len(eval_ids) == 815, f"eval source count changed: {len(eval_ids)}")
    require(len(strict_prior) == 21548, f"prior_g4 source count changed: {len(strict_prior)}")
    require(prior_ids == strict_prior, "prior cohorts and strict prior_g4 differ")
    require(len(rmsd_ids) == 605, f"historical RMSD source count changed: {len(rmsd_ids)}")
    return {
        "training_manifest": train_ids,
        "eval_canonical": eval_ids,
        "historical_rmsd_605": rmsd_ids,
        "prior_g4_strict": strict_prior,
        "prior_cohorts": prior_ids,
    }


def _has_rmsd_metric(node: Any) -> bool:
    if isinstance(node, Mapping):
        for key, value in node.items():
            if "rmsd" in str(key).lower() and value is not None:
                return True
            if _has_rmsd_metric(value):
                return True
    elif isinstance(node, (list, tuple)):
        return any(_has_rmsd_metric(item) for item in node)
    return False


def build_exposure_audit(
    sources: Mapping[str, set[str]],
    roster: Sequence[str],
    context: Mapping[str, Any],
    unknown: Mapping[str, Any],
) -> dict[str, Any]:
    roster_set = set(roster)
    summary: dict[str, Any] = {}
    per_candidate: dict[str, list[str]] = {pid: [] for pid in sorted(roster_set)}
    union_ids: set[str] = set()
    for label, ids in sources.items():
        overlap = sorted(roster_set & ids)
        if overlap:
            union_ids.update(overlap)
            for pid in overlap:
                per_candidate[pid].append(label)
        summary[label] = {
            "source_size": len(ids),
            "overlap_count_with_293": len(overlap),
            "overlap_pdb_ids": overlap,
        }
    summary["locked_v1"] = {
        "source_size": 0,
        "overlap_count_with_293": 0,
        "overlap_pdb_ids": [],
        "note": "locked_v1 absent; verified fail-closed",
    }
    baseline_overlap = sorted(roster_set & context["baseline_ids"])
    pb_overlap = sorted(roster_set & context["pb_pass_ids"])
    summary["baseline_1801"] = {
        "source_size": len(context["baseline_ids"]),
        "overlap_count_with_293": len(baseline_overlap),
        "overlap_pdb_ids": baseline_overlap,
    }
    summary["baseline_573_pb_pass"] = {
        "source_size": len(context["pb_pass_ids"]),
        "overlap_count_with_293": len(pb_overlap),
        "overlap_pdb_ids": pb_overlap,
    }
    require(not baseline_overlap and not pb_overlap, "roster overlaps frozen baseline denominators")
    return {
        "sources": summary,
        "any_pdb_exposure": bool(union_ids),
        "exposed_293_count": len(union_ids),
        "exposed_293_pdb_ids": sorted(union_ids),
        "per_candidate_reasons": {pid: reasons for pid, reasons in per_candidate.items() if reasons},
        "unknown_4hp7": {
            "pdb_id": unknown["pdb_id"],
            "status": unknown["status"],
            "pdb_id_exposure": False,
            "note": "UNKNOWN retained; not counted among the 293 definable candidates",
        },
    }


# ---------------------------------------------------------------------------
# Sequence audit: exact, local MMseqs2, global pairwise v2.2
# ---------------------------------------------------------------------------


_GLOBAL_QUERIES: dict[str, str] = {}
_GLOBAL_TARGETS: list[tuple[str, str]] = []
_GLOBAL_ALIGNER: Any = None


def _global_measure(aligner: Any, a: str, b: str) -> tuple[int, int]:
    counts = aligner.align(a, b)[0].counts()
    return int(counts.identities), int(counts.identities + counts.mismatches)


def _global_covered(identities: int, paired: int, length_a: int, length_b: int) -> bool:
    return bool(
        paired >= 50
        and 5 * paired >= 4 * max(length_a, length_b)
        and 10 * identities >= 3 * paired
    )


def _global_worker_init(queries: Mapping[str, str], targets: Sequence[tuple[str, str]]) -> None:
    global _GLOBAL_QUERIES, _GLOBAL_TARGETS, _GLOBAL_ALIGNER
    _GLOBAL_QUERIES = dict(queries)
    _GLOBAL_TARGETS = sorted(targets)
    _GLOBAL_ALIGNER = _w2_module().create_global_pairwise_aligner()


def _global_worker_run(query_hash: str) -> tuple[str, dict[str, Any]]:
    sequence = _GLOBAL_QUERIES[query_hash]
    n = len(sequence)
    data: list[tuple[int, int]] = []
    for _, target_sequence in _GLOBAL_TARGETS:
        data.append(_global_measure(_GLOBAL_ALIGNER, sequence, target_sequence))
    control = None
    if n >= 50:
        mutated = "".join(
            char if (index + 1) % 4 else ("A" if char != "A" else "G")
            for index, char in enumerate(sequence)
        )
        self_i, self_p = _global_measure(_GLOBAL_ALIGNER, sequence, sequence)
        mut_i, mut_p = _global_measure(_GLOBAL_ALIGNER, sequence, mutated)
        control = {
            "n": n,
            "self_identity": self_i,
            "self_paired": self_p,
            "self_hit": _global_covered(self_i, self_p, n, n),
            "mutant_identity": mut_i,
            "mutant_paired": mut_p,
            "mutant_hit": _global_covered(mut_i, mut_p, n, n),
            "shuffled_null_control": "NOT_RUN_PENDING_W2_CONTROLS_GATE",
        }
    return query_hash, {"query": query_hash, "control": control, "data": data}


def run_global_pairwise_matrix(
    query_sequences: Mapping[str, str],
    target_sequences: Mapping[str, str],
    cache_dir: Path,
    *,
    workers: int = 4,
    force: bool = False,
) -> tuple[dict[str, list[tuple[int, int]]], dict[str, Any]]:
    """Compute/validate complete global pairwise rows with fail-closed ledger."""

    require(1 <= workers <= 4, "CPU worker limit is 4")
    queries = dict(sorted(query_sequences.items()))
    targets = dict(sorted(target_sequences.items()))
    preimage = {
        "schema": "stage2_5_w3_global_pairwise_v1",
        "aligner": "Biopython PairwiseAligner global first alignment match2 mismatch-1 open-10 extend-0.5",
        "bio_version": "1.81",
        "query_hashes": sorted(queries),
        "query_fasta_sha256": sha256_text(
            "".join(f">{key}\n{queries[key]}\n" for key in sorted(queries))
        ),
        "target_hashes": sorted(targets),
        "target_fasta_sha256": sha256_text(
            "".join(f">{key}\n{targets[key]}\n" for key in sorted(targets))
        ),
        "n_queries": len(queries),
        "n_targets": len(targets),
    }
    cache_dir.mkdir(parents=True, exist_ok=True)
    matrix_path = cache_dir / "matrix.json"
    ledger_path = cache_dir / "rows.tsv"
    expected_meta_hash = sha256_text(canonical_json_text(preimage))
    if matrix_path.exists() and not force:
        stored = read_json(matrix_path)
        require(stored == preimage, "global pairwise matrix provenance mismatch")
    else:
        write_json_atomic(matrix_path, preimage)
        if ledger_path.exists():
            ledger_path.unlink()
    committed: dict[str, str] = {}
    if ledger_path.exists():
        for row in _read_tsv(ledger_path, delimiter="\t"):
            query_hash = row["query_hash"]
            row_path = cache_dir / f"{query_hash}.row.json"
            require(row_path.is_file(), f"missing global row: {query_hash}")
            digest = sha256_file(row_path)
            require(digest == row["row_sha256"], f"global row ledger digest mismatch: {query_hash}")
            committed[query_hash] = digest
    require(set(committed) <= set(queries), "global row ledger has unknown query")
    missing = [query_hash for query_hash in queries if query_hash not in committed]
    if missing:
        ctx = concurrent.futures.ProcessPoolExecutor(
            max_workers=workers,
            initializer=_global_worker_init,
            initargs=(queries, sorted(targets.items())),
        )
        spawned = []
        try:
            for query_hash in missing:
                spawned.append(ctx.submit(_global_worker_run, query_hash))
            for future in concurrent.futures.as_completed(spawned):
                query_hash, row_payload = future.result()
                row_path = cache_dir / f"{query_hash}.row.json"
                write_json_atomic(row_path, row_payload)
                digest = sha256_file(row_path)
                committed[query_hash] = digest
                with ledger_path.open("a", encoding="utf-8") as handle:
                    if ledger_path.stat().st_size == 0:
                        handle.write("query_hash\trow_sha256\n")
                    handle.write(f"{query_hash}\t{digest}\n")
        finally:
            ctx.shutdown(wait=True)
    require(set(committed) == set(queries), "global pairwise matrix incomplete")
    rows: dict[str, list[tuple[int, int]]] = {}
    ledger_rows = _read_tsv(ledger_path, delimiter="\t")
    require(len(ledger_rows) == len(queries), "global row ledger count mismatch")
    require(len({row["query_hash"] for row in ledger_rows}) == len(queries), "duplicate global ledger rows")
    for row in ledger_rows:
        query_hash = row["query_hash"]
        row_path = cache_dir / f"{query_hash}.row.json"
        require(sha256_file(row_path) == row["row_sha256"], "global row digest changed")
        payload = read_json(row_path)
        require(payload.get("query") == query_hash, "global row query mismatch")
        data = payload.get("data")
        require(isinstance(data, list) and len(data) == len(targets), "global row incomplete")
        pairs: list[tuple[int, int]] = []
        for item in data:
            require(isinstance(item, list) and len(item) == 2, "global row pair malformed")
            identities, paired = int(item[0]), int(item[1])
            require(0 <= identities <= paired, "global row identities exceed paired")
            pairs.append((identities, paired))
        rows[query_hash] = pairs
    return rows, {
        "matrix": preimage,
        "matrix_provenance_sha256": expected_meta_hash,
        "matrix_path": str(matrix_path),
        "matrix_sha256": sha256_file(matrix_path),
        "rows_path": str(ledger_path),
        "rows_sha256": sha256_file(ledger_path),
        "rows_count": len(queries),
        "pairs_per_row": len(targets),
    }


def _load_baseline_sequences(context: Mapping[str, Any]) -> dict[str, str]:
    manifest = context["manifest"]
    option_a = _parse_fasta(_OPTION_A_FASTA)
    out: dict[str, str] = {}
    for entry in manifest["entries"]:
        for sequence_id in entry["sequences"]:
            require(sequence_id in option_a, f"manifest sequence missing from option_a: {sequence_id}")
            out[sequence_id] = option_a[sequence_id]
    return out


def _short_reference_matches(
    candidate_sequences: Mapping[str, str],
    reference_sequences: Mapping[str, str],
) -> tuple[dict[str, list[str]], dict[str, list[str]], dict[str, list[str]]]:
    """Return exact substring matches to refs of length 15-49 and <15."""

    short_refs = {
        ref_hash: seq
        for ref_hash, seq in reference_sequences.items()
        if 15 <= len(seq) <= 49
    }
    micro_refs = {
        ref_hash: seq
        for ref_hash, seq in reference_sequences.items()
        if len(seq) < 15
    }
    short_hits: dict[str, list[str]] = {}
    micro_hits: dict[str, list[str]] = {}
    for query_hash, sequence in sorted(candidate_sequences.items()):
        matched_short = sorted(
            ref_hash for ref_hash, ref_seq in short_refs.items() if ref_seq in sequence
        )
        matched_micro = sorted(
            ref_hash for ref_hash, ref_seq in micro_refs.items() if ref_seq in sequence
        )
        if matched_short:
            short_hits[query_hash] = matched_short
        if matched_micro:
            micro_hits[query_hash] = matched_micro
    return short_hits, micro_hits, {"short_ref_count_15_49": len(short_refs), "micro_ref_count_lt15": len(micro_refs)}


def _run_local_searches(
    paths: EnginePaths,
    w: Any,
    early_sequences: Mapping[str, str],
    reference_sequences: Mapping[str, str],
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Run frozen W3 default and short-mode local searches against strict refs."""

    seq_dir = paths.mmseqs_cache / "early_vs_strict"
    seq_dir.mkdir(parents=True, exist_ok=True)
    query_records = {f"cs_{key}": value for key, value in sorted(early_sequences.items())}
    target_records = {f"seq_{key}": value for key, value in sorted(reference_sequences.items())}
    query_fasta = seq_dir / "early_strict_query.fasta"
    target_fasta = seq_dir / "strict_ref_targets.fasta"
    query_sha = _write_fasta(query_fasta, query_records)
    target_sha = _write_fasta(target_fasta, target_records)
    outputs: dict[str, Any] = {}
    for label, params in (
        ("default", dict(w.DEFAULT_LOCAL_SEARCH_PARAMS)),
        ("short_mode", dict(w.DEFAULT_SHORT_SEARCH_PARAMS)),
    ):
        tsv = seq_dir / f"{label}.tsv"
        meta_path = seq_dir / f"{label}.meta.json"
        tmp_dir = seq_dir / f"tmp_{label}"
        meta = w.run_provenance_bound_search(
            query_fasta,
            target_fasta,
            tsv,
            meta_path,
            tmp_dir,
            params,
            force=force,
        )
        require(meta.get("output_sha256") == sha256_file(tsv), f"local search digest mismatch: {label}")
        hits = w.parse_span_output(tsv)
        outputs[label] = {
            "params": params,
            "tsv_path": str(tsv),
            "tsv_sha256": sha256_file(tsv),
            "meta_path": str(meta_path),
            "meta_sha256": sha256_file(meta_path),
            "rows": len(hits),
            "hits": hits,
            "cache_hit": bool(meta.get("cache_hit")),
        }
    return {
        "query_fasta": str(query_fasta),
        "query_fasta_sha256": query_sha,
        "target_fasta": str(target_fasta),
        "target_fasta_sha256": target_sha,
        "searches": outputs,
    }


def build_sequence_audit(
    paths: EnginePaths,
    context: Mapping[str, Any],
    entries_by_pdb: Mapping[str, Mapping[str, Any]],
    roster: Sequence[str],
    *,
    workers: int = 4,
    force: bool = False,
) -> dict[str, Any]:
    w = _w3_module()
    reference_bundle = w.load_reference_bundle(w.EnginePaths(), enforce_frozen_counts=True)
    strict_scope = reference_bundle["scopes"]["strict_current_g4_scope"]
    strict_ref_hashes = set(strict_scope["full_target_hashes"])
    strict_ref_sequences = {
        key: value
        for key, value in reference_bundle["ref_seq_by_hash"].items()
        if key in strict_ref_hashes
    }
    require(len(strict_ref_sequences) == 4775, "strict reference sequence count changed")
    baseline_sequences = _load_baseline_sequences(context)
    early_sequences: dict[str, str] = {}
    candidate_structures: dict[str, list[str]] = {}
    for pdb_id in sorted(roster):
        hashes = []
        for sequence in entries_by_pdb[pdb_id]["polymer_sequences"]:
            hex_hash = w.sequence_sha256(sequence)
            hashes.append(hex_hash)
            early_sequences.setdefault(hex_hash, sequence.upper())
        candidate_structures[pdb_id] = hashes
    require(len(early_sequences) == 213, "early unique sequence count changed")
    require(len(strict_ref_sequences) == len(strict_ref_hashes), "reference hash collision")
    exact_ref_hits = sorted(set(early_sequences) & strict_ref_hashes)
    hash_to_candidates: dict[str, list[str]] = defaultdict(list)
    for pdb_id, hashes in candidate_structures.items():
        for digest in hashes:
            hash_to_candidates[digest].append(pdb_id)
    candidate_duplicate_hashes = {
        digest: sorted({pdb for pdb in pdbs})
        for digest, pdbs in hash_to_candidates.items()
        if len(pdbs) > 1
    }
    short_hits, micro_hits, short_ref_meta = _short_reference_matches(
        early_sequences, strict_ref_sequences
    )

    local = _run_local_searches(
        paths, w, early_sequences, strict_ref_sequences, force=force
    )
    per_query_local: dict[str, dict[str, Any]] = {
        digest: {
            "span_b_guard": False,
            "local_domain50_default": False,
            "local_domain50_short": False,
            "local_domain50_any": False,
            "local_domain30_default": False,
            "span_b_targets": [],
            "domain50_targets": [],
            "domain30_targets": [],
        }
        for digest in sorted(early_sequences)
    }
    local_counts = {}
    for label, payload in local["searches"].items():
        parsed_hits = 0
        for hit in payload["hits"]:
            query_id = str(hit.get("query"))
            target_id = str(hit.get("target"))
            require(query_id.startswith("cs_"), "local search query prefix changed")
            require(target_id.startswith("seq_"), "local search target prefix changed")
            query_hash = query_id[3:]
            target_hash = target_id[4:]
            require(query_hash in per_query_local, "local search unknown query")
            require(target_hash in strict_ref_sequences, "local search unknown target")
            parsed_hits += 1
            geometry = w.compute_span_geometry(hit)
            if not geometry.get("valid"):
                raise RuntimeError("invalid MMseqs2 geometry row in local search")
            fident = float(geometry["fident"])
            alnlen = int(geometry["alnlen"])
            record = per_query_local[query_hash]
            if w.evaluate_span_hit(hit)[w.RULE_SPAN_B]:
                record["span_b_guard"] = True
                if len(record["span_b_targets"]) < 20:
                    record["span_b_targets"].append(target_hash)
            if fident >= 0.50 and alnlen >= 50:
                if label == "default":
                    record["local_domain50_default"] = True
                else:
                    record["local_domain50_short"] = True
                record["local_domain50_any"] = True
                if target_hash not in record["domain50_targets"] and len(record["domain50_targets"]) < 20:
                    record["domain50_targets"].append(target_hash)
            if label == "default" and fident >= 0.30 and alnlen >= 50:
                record["local_domain30_default"] = True
                if target_hash not in record["domain30_targets"] and len(record["domain30_targets"]) < 20:
                    record["domain30_targets"].append(target_hash)
        local_counts[label] = {
            "rows_parsed": parsed_hits,
            "rows": payload["rows"],
            "tsv_sha256": payload["tsv_sha256"],
            "params": payload["params"],
        }

    global_rows, global_meta = run_global_pairwise_matrix(
        early_sequences,
        strict_ref_sequences,
        paths.global_cache,
        workers=workers,
        force=force,
    )
    target_hashes = sorted(strict_ref_sequences)
    target_lengths = [len(strict_ref_sequences[key]) for key in target_hashes]
    per_query_global: dict[str, dict[str, Any]] = {}
    legacy_pair_hits = 0
    v22_pair_hits = 0
    paired_capable_pairs = 0
    for query_hash in sorted(early_sequences):
        sequence = early_sequences[query_hash]
        n = len(sequence)
        legacy_hits = 0
        v22_hits = 0
        any_legacy = False
        any_v22 = False
        covered_pairs = 0
        for (identities, paired), target_len in zip(global_rows[query_hash], target_lengths):
            min_ab = min(n, target_len)
            if min_ab > 0 and 10 * identities >= 3 * min_ab:
                legacy_hits += 1
                any_legacy = True
            if (
                paired >= 50
                and 5 * paired >= 4 * max(n, target_len)
                and 10 * identities >= 3 * paired
            ):
                v22_hits += 1
                any_v22 = True
            if min_ab >= 50 and 5 * min_ab >= 4 * max(n, target_len):
                covered_pairs += 1
        raw_row = read_json(paths.global_cache / f"{query_hash}.row.json")
        control = raw_row.get("control")
        if n >= 50:
            require(isinstance(control, dict), "missing self/mutant control row")
            require(control.get("self_hit") is True, "self positive control failed")
            require(control.get("mutant_hit") is True, "mutant positive control failed")
        per_query_global[query_hash] = {
            "length": n,
            "legacy_pair_hits": legacy_hits,
            "legacy_any": any_legacy,
            "v22_pair_hits": v22_hits,
            "v22_any": any_v22,
            "covered_candidate_pairs": covered_pairs,
            "control": control,
        }
        legacy_pair_hits += legacy_hits
        v22_pair_hits += v22_hits
        paired_capable_pairs += covered_pairs
    require(len(per_query_global) == 213, "global query count changed")
    require(len(target_hashes) == 4775, "global target count changed")

    candidate_results: dict[str, dict[str, Any]] = {}
    for pdb_id in sorted(roster):
        hashes = candidate_structures[pdb_id]
        lengths = [
            len(sequence)
            for sequence in entries_by_pdb[pdb_id]["polymer_sequences"]
        ]
        flags = {
            "exact_reference_duplicate": any(h in exact_ref_hits for h in hashes),
            "span_b_guard": any(per_query_local[h]["span_b_guard"] for h in hashes),
            "global_pairwise_v22": any(per_query_global[h]["v22_any"] for h in hashes),
            "local_domain50": any(per_query_local[h]["local_domain50_any"] for h in hashes),
            "local_domain30_sensitivity": any(
                per_query_local[h]["local_domain30_default"] for h in hashes
            ),
            "short_hold_polymer_lt_50": any(length < 50 for length in lengths),
            "short_reference_exact_match_15_49": any(h in short_hits for h in hashes),
            "short_reference_micro_fragment_lt_15": any(h in micro_hits for h in hashes),
            "candidate_sequence_duplicate": any(
                h in candidate_duplicate_hashes for h in hashes
            ),
        }
        exclusion = bool(
            flags["exact_reference_duplicate"]
            or flags["span_b_guard"]
            or flags["global_pairwise_v22"]
            or flags["local_domain50"]
            or flags["short_reference_exact_match_15_49"]
        )
        sequence_flags = [
            key for key, value in flags.items() if value and key != "short_reference_micro_fragment_lt_15"
        ]
        candidate_results[pdb_id] = {
            "sequence_hashes": hashes,
            "sequence_lengths": lengths,
            "unique_sequence_count": len(set(hashes)),
            "flags": flags,
            "diagnostic_sequence_exclusion": exclusion,
            "diagnostic_short_hold": flags["short_hold_polymer_lt_50"],
            "diagnostic_sequence_flags": sequence_flags,
            "legacy_global_any": any(per_query_global[h]["legacy_any"] for h in hashes),
            "legacy_global_pair_hits": sum(per_query_global[h]["legacy_pair_hits"] for h in hashes),
            "v22_global_pair_hits": sum(per_query_global[h]["v22_pair_hits"] for h in hashes),
        }
    flag_counts = {
        key: sum(1 for row in candidate_results.values() if row["flags"][key])
        for key in next(iter(candidate_results.values()))["flags"]
    }
    return {
        "early_unique_sequences": len(early_sequences),
        "baseline_unique_sequences": len(baseline_sequences),
        "strict_reference_sequences": len(strict_ref_sequences),
        "exact_reference_duplicate_sequence_count": len(exact_ref_hits),
        "exact_reference_duplicate_sequence_hashes": exact_ref_hits,
        "candidate_sequence_duplicate_groups": candidate_duplicate_hashes,
        "short_reference_exact_match_hashes": short_hits,
        "short_reference_micro_fragment_hashes": micro_hits,
        "short_reference_meta": short_ref_meta,
        "local_search": {
            "query_fasta": local["query_fasta"],
            "query_fasta_sha256": local["query_fasta_sha256"],
            "target_fasta": local["target_fasta"],
            "target_fasta_sha256": local["target_fasta_sha256"],
            "counts": local_counts,
        },
        "local_query_flags": {key: per_query_local[key] for key in sorted(per_query_local)},
        "global_pairwise": {
            "meta": global_meta,
            "queries": len(global_rows),
            "targets": len(target_hashes),
            "pairs_evaluated": len(global_rows) * len(target_hashes),
            "legacy_pair_hits": legacy_pair_hits,
            "v22_pair_hits": v22_pair_hits,
            "paired_capable_pairs": paired_capable_pairs,
            "per_query_summary": {
                key: {
                    "length": row["length"],
                    "legacy_pair_hits": row["legacy_pair_hits"],
                    "legacy_any": row["legacy_any"],
                    "v22_pair_hits": row["v22_pair_hits"],
                    "v22_any": row["v22_any"],
                    "control": row["control"],
                }
                for key, row in sorted(per_query_global.items())
            },
        },
        "candidate_results": candidate_results,
        "flag_counts": flag_counts,
        "diagnostic_excluded_by_sequence_count": sum(
            1 for row in candidate_results.values() if row["diagnostic_sequence_exclusion"]
        ),
        "diagnostic_short_hold_count": sum(
            1 for row in candidate_results.values() if row["diagnostic_short_hold"]
        ),
        "diagnostic_sequence_clear_count": sum(
            1
            for row in candidate_results.values()
            if not row["diagnostic_sequence_exclusion"] and not row["diagnostic_short_hold"]
        ),
        "reference_bundle": {
            "scope_sets_path": str(w.EnginePaths().scope_sets),
            "strict_full_target_ids": len(strict_ref_hashes),
            "strict_site_target_ids": len(strict_scope["site_target_ids"]),
        },
    }


# ---------------------------------------------------------------------------
# Ligand + LIT-PCBA audit
# ---------------------------------------------------------------------------


def build_ligand_audit(
    paths: EnginePaths,
    entries_by_pdb: Mapping[str, Mapping[str, Any]],
    roster: Sequence[str],
    *,
    force: bool = False,
) -> dict[str, Any]:
    w = _w3_module()
    bundle = w.load_reference_bundle(w.EnginePaths(), enforce_frozen_counts=True)
    manifest_like = {
        "entries_by_pdb": {
            pdb_id: {"chosen_ligand": entries_by_pdb[pdb_id]["chosen_ligand"]}
            for pdb_id in roster
        }
    }
    pb_entries = [{"pdb_id": pdb_id} for pdb_id in roster]
    screener = w.screen_ligands_against_scopes(
        w.EnginePaths(), pb_entries, manifest_like, bundle
    )
    rows = screener["rows_by_pdb"]
    query_records = []
    candidate_descriptor: dict[str, dict[str, Any]] = {}
    for pdb_id in sorted(roster):
        row = rows[pdb_id]
        canonical = row.get("canonical_smiles") or ""
        inchikey = row.get("inchikey") or ""
        candidate_descriptor[pdb_id] = {
            "status": row.get("status"),
            "canonical_smiles_sha256": sha256_text(canonical) if canonical else None,
            "inchikey": inchikey,
            "scopes": {
                scope: dict(values) for scope, values in row["scopes"].items()
            },
        }
        if canonical:
            query_records.append({"canonical_smiles": canonical, "inchikey": inchikey})
    lit = w.run_lit_pcba_streaming_scan(
        query_records,
        _EXPECTED_HASHES["lit_pcba_manifest"][0],
        paths.lit_cache,
        force=force,
    )
    require(lit.get("summary", {}).get("invalid_rows_zero") is True, "LIT scan invalid rows")
    require(lit.get("summary", {}).get("malformed_rows") == 0, "LIT scan malformed rows")
    require(lit.get("summary", {}).get("row_count_matches_declared_total") is True, "LIT scan row count mismatch")
    bad_smiles = set(lit.get("bad_canonical_smiles") or [])
    exact_smiles_hits = {
        lit["query_smiles"][index] for index in lit.get("exact_query_indices", [])
    }
    exact_ik_hits = {
        lit["query_smiles"][index] for index in lit.get("exact_inchikey_query_indices", [])
    }
    tanimoto_hits = {
        lit["query_smiles"][index]
        for index in lit.get("tanimoto_ge_0.85_query_indices", [])
    }
    lit_flags_by_pdb: dict[str, dict[str, bool]] = {}
    for pdb_id in sorted(roster):
        descriptor = rows[pdb_id]
        canonical = descriptor.get("canonical_smiles") or ""
        lit_flags_by_pdb[pdb_id] = {
            "ligand_parse_failed": descriptor.get("status") != "OK",
            "lit_any_hit": canonical in bad_smiles,
            "lit_exact_smiles_hit": canonical in exact_smiles_hits,
            "lit_exact_inchikey_hit": canonical in exact_ik_hits,
            "lit_tanimoto_ge_0_85_hit": canonical in tanimoto_hits,
        }
    ligand_groups: dict[str, list[str]] = defaultdict(list)
    for pdb_id, descriptor in rows.items():
        canonical = descriptor.get("canonical_smiles") or f"raw:{descriptor.get('raw_smiles')}"
        ligand_groups[canonical].append(pdb_id)
    duplicate_ligand_groups = {
        sha256_text(canonical): sorted(pdbs)
        for canonical, pdbs in ligand_groups.items()
        if len(pdbs) > 1
    }
    scope_summary = {}
    for scope in _SCOPE_NAMES:
        if scope in screener.get("scope_summary", {}):
            scope_summary[scope] = dict(screener["scope_summary"][scope])
        else:
            scope_summary[scope] = {
                "candidates_screened": len(rows),
                "excluded_count": sum(
                    1 for row in rows.values() if row["scopes"][scope]["excluded"]
                ),
            }
    candidate_results = {}
    for pdb_id in sorted(roster):
        scope_info = candidate_descriptor[pdb_id]["scopes"]
        flags = dict(lit_flags_by_pdb[pdb_id])
        flags["strict_excluded"] = bool(scope_info["strict_current_g4_scope"]["excluded"])
        flags["verified_excluded"] = bool(scope_info["verified_g4_scope"]["excluded"])
        flags["protected_combined_excluded"] = bool(
            scope_info["protected_combined_scope"]["excluded"]
        )
        flags["duplicate_candidate_ligand"] = any(
            pdb_id in pdbs and len(pdbs) > 1
            for pdbs in ligand_groups.values()
        )
        candidate_results[pdb_id] = {
            "descriptor": candidate_descriptor[pdb_id],
            "lit_flags": flags,
            "diagnostic_ligand_exclusion": bool(
                flags["ligand_parse_failed"]
                or flags["strict_excluded"]
                or flags["lit_any_hit"]
            ),
        }
    return {
        "scope_summary": scope_summary,
        "lit_pcba": {
            "summary": dict(lit["summary"]),
            "bad_canonical_smiles_count": len(bad_smiles),
            "exact_query_indices_count": len(exact_smiles_hits),
            "exact_inchikey_count": len(exact_ik_hits),
            "tanimoto_ge_0_85_count": len(tanimoto_hits),
            "results_path": lit.get("results_path"),
            "results_sha256": sha256_file(lit.get("results_path")) if lit.get("results_path") and Path(lit.get("results_path")).is_file() else None,
            "meta_path": lit.get("meta_path"),
            "cache_hit": bool(lit.get("cache_hit")),
            "manifest_path": lit.get("manifest_path"),
            "manifest_sha256": lit.get("manifest_sha256"),
            "bad_canonical_smiles_sha256": sha256_text("\n".join(sorted(bad_smiles))),
        },
        "duplicate_candidate_ligand_groups": duplicate_ligand_groups,
        "duplicate_candidate_ligand_count": len(duplicate_ligand_groups),
        "candidate_results": candidate_results,
        "diagnostic_excluded_by_ligand_count": sum(
            1
            for row in candidate_results.values()
            if row["diagnostic_ligand_exclusion"]
        ),
        "lit_hit_candidates": sorted(
            pdb_id
            for pdb_id, row in candidate_results.items()
            if row["lit_flags"]["lit_any_hit"]
        ),
    }


# ---------------------------------------------------------------------------
# Coordinate / cache audit
# ---------------------------------------------------------------------------


def build_coordinate_audit(
    paths: EnginePaths,
    context: Mapping[str, Any],
    roster: Sequence[str],
) -> dict[str, Any]:
    cache_dirs = [
        paths.stage2_2_root / "mmcif",
        paths.stage2_2_root / "w2_structural_pb" / "mmcif",
        paths.stage2_3_root / "mmcif",
        _stage2_5_receipt_parent(paths),
    ]
    # Keep only real candidate cache directories; report absent candidates as UNKNOWN.
    checked = []
    seen: set[Path] = set()
    for directory in cache_dirs:
        resolved = directory
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_dir():
            files = sorted(
                entry.name
                for entry in resolved.iterdir()
                if entry.is_file() and entry.suffix.lower() in {".cif", ".mmcif", ".gz"}
            )
            stems = {name.split(".")[0].upper() for name in files}
            found = sorted(set(roster) & stems)
            checked.append(
                {
                    "path": str(resolved),
                    "exists": True,
                    "file_count": len(files),
                    "found_early_candidates": found,
                    "found_count": len(found),
                }
            )
        else:
            checked.append(
                {
                    "path": str(resolved),
                    "exists": False,
                    "file_count": 0,
                    "found_early_candidates": [],
                    "found_count": 0,
                }
            )
    found_any = sorted({pid for row in checked for pid in row["found_early_candidates"]})
    baseline_cache = paths.stage2_2_root / "mmcif"
    baseline_files = []
    if baseline_cache.is_dir():
        baseline_files = [
            entry.name
            for entry in baseline_cache.iterdir()
            if entry.is_file() and entry.suffix.lower() in {".cif", ".mmcif", ".gz"}
        ]
    baseline_stems = {name.split(".")[0].upper() for name in baseline_files}
    baseline_found = sorted(context["baseline_ids"] & baseline_stems)
    return {
        "coordinate_verification_status": (
            "UNKNOWN_COORDINATES_NOT_CACHED"
            if not found_any
            else "COORDINATES_FOUND_NOT_REVALIDATED_REQUIRES_W2_GATE"
        ),
        "new_candidates_with_local_coordinate_file": found_any,
        "new_candidates_with_local_coordinate_file_count": len(found_any),
        "new_candidates_without_local_coordinate_file_count": len(roster) - len(found_any),
        "cache_dirs_checked": checked,
        "baseline_cache": {
            "path": str(baseline_cache),
            "exists": baseline_cache.is_dir(),
            "file_count": len(baseline_files),
            "expected_baseline_files": 1801,
            "baseline_found_count": len(baseline_found),
            "non_baseline_candidate_files_present": bool(found_any),
        },
        "mmcif_downloads_performed": 0,
        "posebusters_runs_performed": 0,
        "binding_site_3d_verification": "UNKNOWN_NO_COORDINATES_PENDING_W2",
        "coordinate_conclusion": (
            "All 293 definable early candidates have no local mmCIF coordinate cache; "
            "coordinate-dependent exposure, binding-site, pocket and PoseBusters checks "
            "remain UNKNOWN and cannot be treated as passed."
            if not found_any
            else "Local coordinate files exist for at least one early candidate; W2 "
            "control/pocket verification is still required before any reliance."
        ),
    }


def _stage2_5_receipt_parent(paths: EnginePaths) -> Path:
    return paths.work_root / "w2" / "mmcif"


# ---------------------------------------------------------------------------
# Preliminary 573+293 sequence graph (explicitly preliminary)
# ---------------------------------------------------------------------------


class _UnionFind:
    def __init__(self, nodes: Sequence[str]) -> None:
        self.parent = {node: node for node in nodes}

    def find(self, node: str) -> str:
        root = node
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[node] != node:
            nxt = self.parent[node]
            self.parent[node] = root
            node = nxt
        return root

    def union(self, left: str, right: str) -> None:
        a, b = self.find(left), self.find(right)
        if a != b:
            if a < b:
                self.parent[b] = a
            else:
                self.parent[a] = b

    def components(self) -> dict[str, list[str]]:
        grouped: dict[str, list[str]] = defaultdict(list)
        for node in sorted(self.parent):
            grouped[self.find(node)].append(node)
        return {root: members for root, members in sorted(grouped.items())}


def build_preliminary_cluster_impact(
    paths: EnginePaths,
    context: Mapping[str, Any],
    entries_by_pdb: Mapping[str, Mapping[str, Any]],
    roster: Sequence[str],
    *,
    workers: int = 4,
    force: bool = False,
) -> dict[str, Any]:
    del workers
    w = _w3_module()
    baseline_sequences = _load_baseline_sequences(context)
    pb_pass_ids = set(context["pb_pass_ids"])
    early_ids = set(roster)
    baseline_manifest = {entry["pdb_id"]: entry for entry in context["manifest"]["entries"]}
    baseline_struct_hashes: dict[str, list[str]] = {}
    early_struct_hashes: dict[str, list[str]] = {}
    sequence_text: dict[str, str] = {}
    baseline_seq_hashes: set[str] = set()
    early_seq_hashes: set[str] = set()
    for pdb_id in sorted(pb_pass_ids):
        entry = baseline_manifest[pdb_id]
        hashes = []
        for sequence_id in entry["sequences"]:
            sequence = baseline_sequences[sequence_id].upper()
            digest = w.sequence_sha256(sequence)
            sequence_text[digest] = sequence
            baseline_seq_hashes.add(digest)
            hashes.append(digest)
        baseline_struct_hashes[pdb_id] = hashes
    for pdb_id in sorted(roster):
        hashes = []
        for raw_sequence in entries_by_pdb[pdb_id]["polymer_sequences"]:
            sequence = raw_sequence.upper()
            digest = w.sequence_sha256(sequence)
            sequence_text[digest] = sequence
            early_seq_hashes.add(digest)
            hashes.append(digest)
        early_struct_hashes[pdb_id] = hashes
    all_hashes = sorted(sequence_text)
    require(len(all_hashes) == len(set(all_hashes)), "sequence hash collision")
    seq_dir = paths.mmseqs_cache / "preliminary_573_293"
    seq_dir.mkdir(parents=True, exist_ok=True)
    fasta = seq_dir / "combined_573_293_sequences.fasta"
    fasta_sha = _write_fasta(fasta, {key: sequence_text[key] for key in all_hashes})
    tsv = seq_dir / "self_span_search.tsv"
    meta_path = seq_dir / "self_span_search.meta.json"
    tmp_dir = seq_dir / "tmp"
    meta = w.run_provenance_bound_search(
        fasta,
        fasta,
        tsv,
        meta_path,
        tmp_dir,
        dict(w.DEFAULT_SELF_SEARCH_PARAMS),
        force=force,
    )
    require(meta.get("output_sha256") == sha256_file(tsv), "preliminary cluster search digest mismatch")
    hits = w.parse_span_output(tsv)
    node_set = set(all_hashes)
    edges: list[tuple[str, str]] = []
    for hit in hits:
        query = str(hit.get("query"))
        target = str(hit.get("target"))
        if query not in node_set or target not in node_set:
            raise RuntimeError(f"unexpected preliminary search node: {query} -> {target}")
        if query == target:
            continue
        if w.evaluate_span_hit(hit)[w.RULE_SPAN_B]:
            edges.append((query, target))
    baseline_seq_uf = _UnionFind(sorted(baseline_seq_hashes))
    early_seq_uf = _UnionFind(sorted(early_seq_hashes))
    combined_seq_uf = _UnionFind(all_hashes)
    for left, right in edges:
        combined_seq_uf.union(left, right)
        if left in baseline_seq_hashes and right in baseline_seq_hashes:
            baseline_seq_uf.union(left, right)
        if left in early_seq_hashes and right in early_seq_hashes:
            early_seq_uf.union(left, right)

    def structure_clusters(
        struct_hashes: Mapping[str, Sequence[str]],
        seq_uf: _UnionFind,
    ) -> dict[str, list[str]]:
        structures = sorted(struct_hashes)
        uf = _UnionFind(structures)
        groups_by_seq: dict[str, list[str]] = defaultdict(list)
        for pdb_id in structures:
            for digest in set(struct_hashes[pdb_id]):
                seq_root = seq_uf.find(digest)
                groups_by_seq[seq_root].append(pdb_id)
        for pdbs in groups_by_seq.values():
            unique = sorted(set(pdbs))
            for other in unique[1:]:
                uf.union(unique[0], other)
        return uf.components()

    baseline_clusters = structure_clusters(baseline_struct_hashes, baseline_seq_uf)
    early_clusters = structure_clusters(early_struct_hashes, early_seq_uf)
    combined_structs = dict(baseline_struct_hashes)
    combined_structs.update(early_struct_hashes)
    combined_clusters = structure_clusters(combined_structs, combined_seq_uf)
    baseline_cluster_of = {
        pdb_id: root for root, members in baseline_clusters.items() for pdb_id in members
    }
    combined_cluster_of = {
        pdb_id: root for root, members in combined_clusters.items() for pdb_id in members
    }
    combined_members = {root: set(members) for root, members in combined_clusters.items()}
    require(set(baseline_cluster_of) == pb_pass_ids, "baseline cluster membership incomplete")
    require(
        set(combined_cluster_of) == pb_pass_ids | early_ids,
        "combined cluster membership incomplete",
    )
    early_joined_baseline = sorted(
        pdb_id
        for pdb_id in roster
        if combined_members[combined_cluster_of[pdb_id]] & pb_pass_ids
    )
    early_new_only = sorted(early_ids - set(early_joined_baseline))
    early_only_clusters = [
        sorted(members)
        for members in combined_clusters.values()
        if members and set(members) <= early_ids
    ]
    affected_details: list[dict[str, Any]] = []
    baseline_affected_roots: set[str] = set()
    for root, members in sorted(combined_clusters.items()):
        base_members = sorted(set(members) & pb_pass_ids)
        early_members = sorted(set(members) & early_ids)
        if base_members and early_members:
            baseline_roots = sorted({baseline_cluster_of[pdb_id] for pdb_id in base_members})
            baseline_affected_roots.update(baseline_roots)
            affected_details.append(
                {
                    "combined_cluster_id": root,
                    "baseline_cluster_ids": baseline_roots,
                    "baseline_members": base_members,
                    "early_members": early_members,
                }
            )
    expected_affected_roots = {
        baseline_cluster_of[pdb_id]
        for pdb_id in pb_pass_ids
        if combined_cluster_of[pdb_id] in {combined_cluster_of[eid] for eid in early_joined_baseline}
    }
    require(
        baseline_affected_roots == expected_affected_roots,
        "preliminary cluster accounting inconsistent: affected baseline roots",
    )
    require(
        baseline_affected_roots <= set(baseline_clusters),
        "preliminary cluster accounting inconsistent: unknown baseline root",
    )
    require(
        sum(len(row["early_members"]) for row in affected_details) == len(early_joined_baseline),
        "preliminary cluster accounting inconsistent: joined early denominator",
    )
    require(
        sum(len(members) for members in early_only_clusters) == len(early_new_only),
        "preliminary cluster accounting inconsistent: early-only clusters",
    )
    require(
        len(baseline_clusters) > 0
        and len(combined_clusters) > 0
        and len(combined_clusters) <= len(baseline_clusters) + len(early_clusters),
        "preliminary cluster accounting inconsistent",
    )
    by_year = {}
    for year in sorted(context["roster_by_year"]):
        members = context["roster_by_year"][year]
        by_year[str(year)] = {
            "candidates": len(members),
            "combined_sequence_clusters_containing_year_members": len(
                {combined_cluster_of[pid] for pid in members}
            ),
            "joined_baseline_cluster_members": len(
                [pid for pid in members if pid in set(early_joined_baseline)]
            ),
            "new_only_cluster_members": len(
                [pid for pid in members if pid in set(early_new_only)]
            ),
        }
    return {
        "label": "PRELIMINARY_SEQUENCE_GRAPH_ONLY_NOT_ELIGIBILITY",
        "scope": "frozen 573 PoseBusters-pass structures + 293 definable early candidates",
        "method": (
            "Frozen W3 Span B graph (fident>=0.30 and min aligned-span coverage>=0.80) "
            "over candidate polymer sequences; baseline graph uses baseline sequences only, "
            "early-only graph uses early sequences only, combined graph uses 573+293 sequences; "
            "structures sharing a sequence component are merged; no reference/candidate "
            "exclusion, binding-chain attribution, coordinates or PoseBusters applied here"
        ),
        "sequence_self_search": {
            "fasta": str(fasta),
            "fasta_sha256": fasta_sha,
            "tsv": str(tsv),
            "tsv_sha256": sha256_file(tsv),
            "meta": str(meta_path),
            "meta_sha256": sha256_file(meta_path),
            "params": dict(w.DEFAULT_SELF_SEARCH_PARAMS),
            "rows": len(hits),
            "span_b_edges": len(edges),
            "cache_hit": bool(meta.get("cache_hit")),
        },
        "baseline_573_structure_clusters": len(baseline_clusters),
        "early_293_structure_clusters": len(early_clusters),
        "combined_573_plus_293_structure_clusters": len(combined_clusters),
        "net_cluster_delta_vs_baseline_573": len(combined_clusters) - len(baseline_clusters),
        "early_only_clusters": len(early_only_clusters),
        "early_only_cluster_sizes": sorted(len(members) for members in early_only_clusters),
        "baseline_clusters_absorbing_early": len(baseline_affected_roots),
        "baseline_clusters_unchanged": len(baseline_clusters) - len(baseline_affected_roots),
        "early_candidates_joining_baseline_clusters": len(early_joined_baseline),
        "early_candidates_in_new_only_clusters": len(early_new_only),
        "affected_baseline_clusters": affected_details,
        "by_year": by_year,
        "caveat": (
            "This is a provisional sequence-similarity cluster-impact estimate only. "
            "It does not use new-candidate binding-chain attribution, structural "
            "PoseBusters, coordinates, pockets/controls, or official v2.2 eligibility "
            "and must not be reported as a new frozen K or cluster count."
        ),
    }


# ---------------------------------------------------------------------------
# W2 control/pocket gate and R4.1 readiness
# ---------------------------------------------------------------------------


def build_w2_gate(paths: EnginePaths) -> dict[str, Any]:
    path = paths.w2_stage2_5_receipt
    checked = [str(path)]
    if not path.is_file():
        return {
            "status": "BLOCKED_MISSING_W2_CONTROLS_AND_POCKET_VERIFICATION",
            "receipt_paths_checked": checked,
            "receipt_present": False,
            "controls_complete": False,
            "pocket_verification_complete": False,
            "central_approval_received": False,
            "new_criterion_application_authorized": False,
            "reason": "W2 control/pocket verification receipt is absent; any new candidate criterion application or final eligibility is blocked until W2 completion and central approval.",
        }
    receipt = read_json(path)
    controls = receipt.get("controls_complete") is True and receipt.get("controls_pass") is True
    pockets = (
        receipt.get("pocket_verification_complete") is True
        and receipt.get("pocket_verification_pass") is True
    )
    approved = receipt.get("central_approval_received") is True
    authorized = bool(controls and pockets and approved and receipt.get("new_criterion_application_authorized") is True)
    return {
        "status": (
            "READY_FOR_NEW_CRITERION_APPLICATION"
            if authorized
            else "BLOCKED_W2_OR_CENTRAL_APPROVAL_GATE"
        ),
        "receipt_paths_checked": checked,
        "receipt_present": True,
        "receipt_sha256": sha256_file(path),
        "controls_complete": controls,
        "pocket_verification_complete": pockets,
        "central_approval_received": approved,
        "new_criterion_application_authorized": authorized,
        "reason": "W2 controls/pocket verification and central approval must both be complete before applying any new eligibility criterion.",
    }


def build_r41_readiness(
    context: Mapping[str, Any],
    w2_gate: Mapping[str, Any],
    coordinate_audit: Mapping[str, Any],
    exposure_audit: Mapping[str, Any],
) -> dict[str, Any]:
    contract = _load_w1_contract()
    stage2_4 = context["stage2_4"]
    receipt = stage2_4["receipt"]
    primary_k = int(receipt.get("graphs", {}).get("primary", {}).get("K", -1))
    require(primary_k >= 0, "primary K missing")
    blockers = [
        {
            "id": "LOCK1_NOT_FROZEN_OR_SEALED",
            "status": "BLOCKED",
            "detail": f"locked_v1_absent=true, vault_sealed=false, Lock-1 current K={primary_k}; target 150 not met (hard minimum 100); sealing requires PoseBusters 100% gate, zero-leakage-all-channels gate, provenance/manifest gate and owner approval.",
        },
        {
            "id": "G4_TIER_A_STRICT_BLOCKED",
            "status": "BLOCKED",
            "detail": "G4_STATUS=BLOCKED; binding-site 3D status PARTIAL_3D_SITE_UNVERIFIED (prior 3D refs missing; 116/123 candidate contact sets), independent evaluation N max 4 < 200 (Kd 1 / Ki 4), no threshold weakening or surrogate fallback.",
        },
        {
            "id": "G6_SEALED_R5_LOCK1_BLOCKED",
            "status": "BLOCKED",
            "detail": "G6_STATUS=BLOCKED; locked_v1 absent and vault unsealed; independent evaluation separation and owner approval not established.",
        },
        {
            "id": "W2_CONTROLS_AND_POCKETS_NOT_APPROVED",
            "status": "BLOCKED",
            "detail": w2_gate.get("reason", "W2 gate blocked"),
        },
        {
            "id": "NEW_CANDIDATE_STRUCTURAL_AND_COORDINATE_CHANNELS_INCOMPLETE",
            "status": "BLOCKED_PENDING",
            "detail": (
                "New 293 early candidates have no local mmCIF coordinates "
                f"({coordinate_audit['coordinate_verification_status']}); structural PoseBusters, "
                "binding-site/coordinate, pocket, and 3D leakage checks are UNKNOWN and not "
                "completed; 4HP7 remains UNKNOWN with no polymer sequence."
            ),
        },
        {
            "id": "NEW_CANDIDATE_EXPOSURE_AND_DUPLICATE_REVIEW_PENDING",
            "status": "BLOCKED_PENDING",
            "detail": (
                f"Diagnostic exposure check found {exposure_audit['exposed_293_count']} "
                "early candidates overlapping frozen historical sources; W2 control and central "
                "review are required before final interpretation."
            ),
        },
        {
            "id": "R41_CROSS_LEAKAGE_GATE_NOT_EXECUTED",
            "status": "BLOCKED",
            "detail": "Bidirectional Lock-1/final-clean-corpus cross-leakage gate (PDB exact, ligand exact/ECFP4, full-chain/local/site) is not executable before Lock-1 freeze, final corpus approval, and W2/central gates.",
        },
        {
            "id": "OWNER_APPROVAL_AND_TRAINING_AUTHORIZATION_MISSING",
            "status": "BLOCKED",
            "detail": "STAGE2_TRAINING_AUTHORIZED=false; owner approval and explicit authorization for any R4.1 clean training or independent evaluation are absent.",
        },
        {
            "id": "INDEPENDENT_EVALUATION_SEPARATION_PENDING",
            "status": "BLOCKED",
            "detail": "R4.1 requires separate independent-evaluation data not used for training or selection; this audit is retrospective development preflight and cannot establish independent pose performance.",
        },
    ]
    return {
        "r41_entry_ready": False,
        "requires_all_gates": True,
        "blockers": blockers,
        "require_lock1_freeze_before_r41_training": bool(
            contract.get("require_lock1_freeze_before_r41_training")
        ),
        "G4_STATUS": contract.get("G4_STATUS"),
        "G6_STATUS": contract.get("G6_STATUS"),
        "STAGE2_TRAINING_AUTHORIZED": False,
        "lock1_sealing_allowed": False,
        "primary_v2_2_K": primary_k,
        "primary_v2_2_target": 150,
        "owner_approval_required": True,
    }


# ---------------------------------------------------------------------------
# Evidence assembly / reporting
# ---------------------------------------------------------------------------


def build_evidence(
    paths: EnginePaths,
    *,
    workers: int = 4,
    force: bool = False,
    skip_lit: bool = False,
    skip_global: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    require(skip_global is False, "skip_global is not allowed for production evidence")
    provenance = verify_inputs(paths)
    context = _load_candidate_universe(paths)
    entries_by_pdb = _entries_by_pdb(context["metadata"])
    roster = context["roster"]
    unknown = verify_4hp7_unknown(context)
    exposure_sources = _load_exposure_sources(paths)
    exposure = build_exposure_audit(exposure_sources, roster, context, unknown)
    sequence = build_sequence_audit(
        paths, context, entries_by_pdb, roster, workers=workers, force=force
    )
    ligand = build_ligand_audit(paths, entries_by_pdb, roster, force=force) if not skip_lit else {
        "status": "SKIPPED_NOT_ALLOWED_FOR_FINAL",
        "diagnostic_excluded_by_ligand_count": None,
        "candidate_results": {},
    }
    if skip_lit:
        raise RuntimeError("skip_lit is not allowed for final evidence; all channels must execute")
    coordinate = build_coordinate_audit(paths, context, roster)
    preliminary = build_preliminary_cluster_impact(
        paths, context, entries_by_pdb, roster, workers=workers, force=force
    )
    w2_gate = build_w2_gate(paths)
    r41 = build_r41_readiness(context, w2_gate, coordinate, exposure)
    require(len(roster) == 293, "roster size changed during evidence assembly")
    candidate_rows = []
    for pdb_id in sorted(roster):
        entry = entries_by_pdb[pdb_id]
        seq_row = sequence["candidate_results"][pdb_id]
        lig_row = ligand["candidate_results"][pdb_id]
        candidate_rows.append(
            {
                "pdb_id": pdb_id,
                "year": int(entry["year"]),
                "initial_release_date": entry.get("initial_release_date"),
                "resolution": entry.get("resolution"),
                "r_free": entry.get("r_free"),
                "chosen_ligand_ccd": (entry.get("chosen_ligand") or {}).get("ccd"),
                "sequence_hashes": seq_row["sequence_hashes"],
                "sequence_lengths": seq_row["sequence_lengths"],
                "sequence_flags": seq_row["flags"],
                "diagnostic_sequence_exclusion": seq_row["diagnostic_sequence_exclusion"],
                "diagnostic_short_hold": seq_row["diagnostic_short_hold"],
                "ligand_flags": lig_row["lit_flags"],
                "diagnostic_ligand_exclusion": lig_row["diagnostic_ligand_exclusion"],
                "coordinate_status": (
                    "FOUND_REQUIRES_W2_GATE"
                    if pdb_id in coordinate["new_candidates_with_local_coordinate_file"]
                    else "UNKNOWN_NO_LOCAL_COORDINATE_FILE"
                ),
                "diagnostic_exposure_reasons": exposure["per_candidate_reasons"].get(pdb_id, []),
            }
        )
    diagnostic = {
        "new_criterion_application_authorized": bool(
            w2_gate.get("new_criterion_application_authorized")
        ),
        "label": "DIAGNOSTIC_PREFLIGHT_ONLY_NOT_FINAL_ELIGIBILITY",
        "definable_candidates_293": len(roster),
        "diagnostic_sequence_excluded_count": sequence["diagnostic_excluded_by_sequence_count"],
        "diagnostic_short_hold_count": sequence["diagnostic_short_hold_count"],
        "diagnostic_sequence_clear_count": sequence["diagnostic_sequence_clear_count"],
        "diagnostic_ligand_excluded_count": ligand["diagnostic_excluded_by_ligand_count"],
        "diagnostic_exposed_candidates_count": exposure["exposed_293_count"],
        "diagnostic_coordinates_unknown_count": len(roster)
        - coordinate["new_candidates_with_local_coordinate_file_count"],
        "final_new_eligible_count": None,
        "note": "No final eligibility list is produced; diagnostic flags cannot override W2/central gate.",
    }
    evidence = {
        "schema_id": "betelgeuze.step11_stage2_5_w3_early_candidates/1.0.0",
        "stage": "STEP11_STAGE2_5_W3_EARLY_FEASIBILITY",
        "generated_at_utc": utc_now(),
        "base_commit": _BASE_COMMIT,
        "branch": "codex/step11-s25-w3-early",
        "version": "1.0.0",
        "label": "INDEPENDENT_PREFLIGHT_NOT_ELIGIBILITY",
        "status": "READY_FOR_CENTRAL_REVIEW",
        "claim_flags": {
            "novel_method_claim": False,
            "new_benchmark_claim": False,
            "calibrated_pkappa_claim": False,
            "selective_risk_claim": False,
            "stage2_eligibility_claim": False,
        },
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "pathology_guards": {
            "locked_v1_absent": not (paths.vault_root / "locked_v1").exists(),
            "vault_sealed": False,
            "stage2_training_authorized": False,
            "new_criterion_application_authorized": False,
            "central_approval_required": True,
            "zero_torch_runtime": True,
            "zero_network": True,
            "zero_docking": True,
            "zero_training": True,
            "zero_gpu": True,
            "new_mmcif_downloads": 0,
            "new_posebusters_runs": 0,
        },
        "protocol_reference": {
            "protocol_v2_2_sha256": _PROTOCOL_V2_2_SHA256,
            "protocol_v2_2_path": "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md",
            "protocol_v2_1_sha256": _PROTOCOL_V2_1_SHA256,
            "parent_protocol_v2_sha256": _PROTOCOL_V2_SHA256,
            "v2_1_contract_sha256": provenance["w1_contract"]["sha256"],
            "frozen_before_573_replay": True,
        },
        "input_provenance": provenance,
        "reference_evidence": _STAGE2_3_REFERENCE,
        "definitions": {
            "roster_source": "Stage 2.3 cached overlap groups: year y roster = groups[y] - groups[y+1], with groups[2015] = frozen 1801 baseline; independently matched to metadata_YYYY entries and hashed.",
            "unknown_policy": "4HP7 has no polymer sequences in frozen metadata; retained as UNKNOWN, not silently dropped or fabricated.",
            "diagnostic_only_policy": "All new-candidate flags are diagnostic preflight only until W2 controls/pockets and central approval; final eligibility count is intentionally null.",
            "sequence_channel_policy": "Exact sequence duplicate, Span B guard, v2.2 global pairwise rule (P>=50, paired/total>=0.80 both, I/P>=0.30 integer), local default/short domain fident>=0.50 & alnlen>=50; wider sensitivity fident>=0.30 default; short-hold polymer<50; short-reference exact match 15-49.",
            "coordinate_policy": "No new mmCIF coordinates are cached; coordinate-dependent channels are UNKNOWN and fail closed.",
            "preliminary_cluster_policy": "Sequence Span B structure clusters over 573 PB-pass + 293 early candidates are provisional only and are not a new official K or eligibility result.",
        },
        "roster": {
            "total": len(roster),
            "by_year": {str(year): list(ids) for year, ids in context["roster_by_year"].items()},
            "year_counts": {str(year): len(ids) for year, ids in context["roster_by_year"].items()},
            "roster_sha256": _EARLY_ROSTER_SHA256,
            "disjoint_from_baseline_1801": True,
            "disjoint_from_573_pb_pass": True,
            "with_valid_polymer_sequences": len(roster),
            "unique_sequences": sequence["early_unique_sequences"],
            "sequence_occurrences": sum(
                len(entries_by_pdb[pid]["polymer_sequences"]) for pid in roster
            ),
        },
        "unknown_4hp7_verification": unknown,
        "exposure_audit": exposure,
        "sequence_audit": {
            key: value
            for key, value in sequence.items()
            if key not in {"candidate_results", "local_query_flags"}
        },
        "ligand_audit": {
            key: value
            for key, value in ligand.items()
            if key not in {"candidate_results"}
        },
        "coordinate_audit": coordinate,
        "preliminary_cluster_impact": preliminary,
        "diagnostic_summary": diagnostic,
        "w2_controls_and_pockets_gate": w2_gate,
        "r41_readiness": r41,
        "candidate_results": candidate_rows,
        "limitations": [
            "Retrospective development preflight only; cannot demonstrate independent pose performance.",
            "New 293 candidates are not a new frozen eligibility cohort; all diagnostic flags are non-final.",
            "No local coordinates for early candidates: coordinate/binding-site/pocket/PoseBusters channels remain UNKNOWN.",
            "W2 control/pocket verification receipt and central approval are absent; no new criterion may be finalized.",
            "4HP7 is UNKNOWN_NO_POLYMER_SEQUENCE and excluded from the definable 293 only; denominator and UNKNOWN accounting are preserved.",
            "Local and global searches are heuristic; absence of remote homology is not certified.",
            "Preliminary sequence graph over 573+293 is not the official v2.2 binding-chain attribution or K.",
        ],
    }
    # Private large detail; committed evidence carries only compact candidate rows.
    detail = {
        "schema_id": "betelgeuze.step11_stage2_5_w3_early_candidates_detail/1.0.0",
        "generated_at_utc": evidence["generated_at_utc"],
        "base_commit": _BASE_COMMIT,
        "input_provenance": provenance,
        "candidate_results": sequence["candidate_results"],
        "ligand_results": ligand["candidate_results"],
        "local_query_flags": sequence["local_query_flags"],
        "global_pairwise": sequence["global_pairwise"],
        "roster": roster,
        "limitations": evidence["limitations"],
    }
    return evidence, detail


def render_markdown(evidence: Mapping[str, Any]) -> str:
    diag = evidence["diagnostic_summary"]
    roster = evidence["roster"]
    exposure = evidence["exposure_audit"]
    seq = evidence["sequence_audit"]
    lig = evidence["ligand_audit"]
    coord = evidence["coordinate_audit"]
    prelim = evidence["preliminary_cluster_impact"]
    w2 = evidence["w2_controls_and_pockets_gate"]
    r41 = evidence["r41_readiness"]
    unknown = evidence["unknown_4hp7_verification"]
    lines = [
        "# Stage 2.5 W3 — 2010–2014 Early Candidate Independent Preflight",
        "",
        f"- **Status:** `{evidence['status']}` — `{evidence['label']}`",
        f"- **Base:** `{evidence['base_commit']}`; branch `{evidence['branch']}`",
        f"- **Protocol:** v2.2 `{evidence['protocol_reference']['protocol_v2_2_sha256']}`",
        f"- **Guard:** `locked_v1_exists={evidence['locked_v1_exists']}`, `vault_sealed={evidence['vault_sealed']}`, `STAGE2_TRAINING_AUTHORIZED={evidence['STAGE2_TRAINING_AUTHORIZED']}`, `G4_STATUS={evidence['G4_STATUS']}`, `G6_STATUS={evidence['G6_STATUS']}`",
        f"- **New criterion authorization:** `{w2['new_criterion_application_authorized']}`; W2 gate status `{w2['status']}`",
        "- **Non-sealing:** all claim flags false; zero network, docking, training, GPU; no new mmCIF downloads or PoseBusters runs.",
        "",
        "## 1. Frozen Cohort Accounting",
        "",
        f"- Definable roster: **{roster['total']}** candidates; by year: "
        + ", ".join(f"{year}={count}" for year, count in sorted(roster["year_counts"].items(), reverse=True)),
        f"- Roster SHA-256: `{roster['roster_sha256']}`",
        f"- Disjoint from baseline 1801: `{roster['disjoint_from_baseline_1801']}`; disjoint from 573 PB-pass set: `{roster['disjoint_from_573_pb_pass']}`",
        f"- Unique sequences: {roster['unique_sequences']} (occurrences {roster['sequence_occurrences']})",
        f"- 4HP7 UNKNOWN verification: `{unknown['status']}`, denominator preserved `{unknown['denominator_preserved']}`, included in 293 `{unknown['included_in_293_roster']}`",
        "",
        "## 2. Exposure, Duplicates and Provisional Sequence Checks",
        "",
        f"- Historical PDB exposure overlaps among 293: **{exposure['exposed_293_count']}** (diagnostic, not final).",
        "",
        "| Source | Source size | Overlap with 293 |",
        "|---|---:|---:|",
    ]
    for key, value in sorted(exposure["sources"].items()):
        lines.append(f"| {key} | {value['source_size']} | {value['overlap_count_with_293']} |")
    lines += [
        "",
        f"- Sequence unique count: {seq['early_unique_sequences']}; exact strict-reference duplicate hashes: {seq['exact_reference_duplicate_sequence_count']}",
        f"- Global pairwise pairs evaluated: {seq['global_pairwise']['pairs_evaluated']}; v2.2 pair hits: {seq['global_pairwise']['v22_pair_hits']}; legacy pair hits: {seq['global_pairwise']['legacy_pair_hits']}",
        f"- Local search rows: default {seq['local_search']['counts']['default']['rows_parsed']}, short-mode {seq['local_search']['counts']['short_mode']['rows_parsed']}",
        f"- Diagnostic sequence-excluded: **{diag['diagnostic_sequence_excluded_count']}**; short-hold: **{diag['diagnostic_short_hold_count']}**; sequence-clear diagnostic: **{diag['diagnostic_sequence_clear_count']}** (non-final).",
        "- Short-reference exact matches (15–49): "
        + ", ".join(
            f"{key}={value}"
            for key, value in seq["flag_counts"].items()
            if "short_reference" in key
        )
        + f"; short reference meta {seq['short_reference_meta']}",
        "",
        "## 3. Ligand and LIT-PCBA Channels (Diagnostic)",
        "",
        f"- Ligand diagnostic excluded count: **{lig['diagnostic_excluded_by_ligand_count']}**; duplicate candidate ligand groups: {lig['duplicate_candidate_ligand_count']}",
        f"- LIT-PCBA rows scanned: {lig['lit_pcba']['summary']['n_lit_rows_scanned']} / declared {lig['lit_pcba']['summary']['declared_total_rows']}; invalid rows {lig['lit_pcba']['summary']['invalid_rows']}; bad queries {lig['lit_pcba']['summary']['n_bad_queries_union']}",
        f"- LIT hit candidates: {len(lig['lit_hit_candidates'])}",
        "",
        "## 4. Coordinate / Pocket Channel — UNKNOWN",
        "",
        f"- `{coord['coordinate_verification_status']}`: local coordinate files found for **{coord['new_candidates_with_local_coordinate_file_count']} / 293**; missing **{coord['new_candidates_without_local_coordinate_file_count']}**; downloads {coord['mmcif_downloads_performed']}; PoseBusters runs {coord['posebusters_runs_performed']}",
        f"- Baseline cache files: {coord['baseline_cache']['file_count']} (expected 1801); binding-site 3D verification `{coord['binding_site_3d_verification']}`",
        "",
        "## 5. Preliminary Cluster Impact vs Existing 573 (Not Final K)",
        "",
        f"- `{prelim['label']}` over `{prelim['scope']}`",
        f"- Baseline 573 structure clusters: **{prelim['baseline_573_structure_clusters']}**; combined 573+293: **{prelim['combined_573_plus_293_structure_clusters']}**; net delta: **{prelim['net_cluster_delta_vs_baseline_573']}**",
        f"- Early-only clusters: {prelim['early_only_clusters']}; baseline clusters absorbing early: {prelim['baseline_clusters_absorbing_early']}; early joined baseline: {prelim['early_candidates_joining_baseline_clusters']}; early new-only: {prelim['early_candidates_in_new_only_clusters']}",
        f"- Caveat: {prelim['caveat']}",
        "",
        "## 6. W2 Controls/Pockets Gate and R4.1 Readiness",
        "",
        f"- W2 gate: `{w2['status']}` — {w2['reason']}",
        f"- R4.1 entry ready: **{r41['r41_entry_ready']}**; G4 `{r41['G4_STATUS']}`, G6 `{r41['G6_STATUS']}`, training authorized `{r41['STAGE2_TRAINING_AUTHORIZED']}`",
        "",
        "| Blocker | Status | Detail |",
        "|---|---|---|",
    ]
    for blocker in r41["blockers"]:
        lines.append(f"| {blocker['id']} | {blocker['status']} | {blocker['detail']} |")
    lines += [
        "",
        "## 7. Limitations and Non-Sealing Statement",
        "",
    ]
    for item in evidence["limitations"]:
        lines.append(f"- {item}")
    lines += [
        "",
        f"Committed JSON SHA is reported in the run receipt; evidence is non-sealing. `final_new_eligible_count={diag['final_new_eligible_count']}`.",
        "",
    ]
    return "\n".join(lines)


def write_roster_tsv(
    path: Path,
    evidence: Mapping[str, Any],
) -> str:
    columns = [
        "pdb_id",
        "year",
        "initial_release_date",
        "resolution",
        "r_free",
        "chosen_ligand_ccd",
        "sequence_count",
        "unique_sequence_count",
        "sequence_hashes",
        "sequence_lengths",
        "coordinate_status",
        "exposure_reasons",
        "sequence_flags",
        "diagnostic_sequence_exclusion",
        "diagnostic_short_hold",
        "ligand_flags",
        "diagnostic_ligand_exclusion",
    ]
    lines = ["\t".join(columns)]
    for row in sorted(evidence["candidate_results"], key=lambda item: (item["year"], item["pdb_id"])):
        values = [
            row["pdb_id"],
            str(row["year"]),
            str(row["initial_release_date"] or ""),
            str(row["resolution"] if row["resolution"] is not None else ""),
            str(row["r_free"] if row["r_free"] is not None else ""),
            str(row["chosen_ligand_ccd"] or ""),
            str(len(row["sequence_hashes"])),
            str(len(set(row["sequence_hashes"]))),
            ";".join(row["sequence_hashes"]),
            ";".join(str(length) for length in row["sequence_lengths"]),
            row["coordinate_status"],
            ",".join(row["diagnostic_exposure_reasons"]),
            ",".join(key for key, value in row["sequence_flags"].items() if value),
            str(row["diagnostic_sequence_exclusion"]).lower(),
            str(row["diagnostic_short_hold"]).lower(),
            ",".join(key for key, value in row["ligand_flags"].items() if value),
            str(row["diagnostic_ligand_exclusion"]).lower(),
        ]
        for value in values:
            require("\t" not in value and "\n" not in value, "TSV value contains delimiter")
        lines.append("\t".join(values))
    return write_text_atomic(path, "\n".join(lines) + "\n")


def _assert_evidence_invariants(evidence: Mapping[str, Any], detail: Mapping[str, Any]) -> None:
    require(evidence["G4_STATUS"] == "BLOCKED", "G4 must be blocked")
    require(evidence["G6_STATUS"] == "BLOCKED", "G6 must be blocked")
    require(evidence["STAGE2_TRAINING_AUTHORIZED"] is False, "training must be unauthorized")
    require(evidence["locked_v1_exists"] is False and evidence["vault_sealed"] is False, "sealing guard violated")
    require(all(value is False for value in evidence["claim_flags"].values()), "claim flags must stay false")
    require(evidence["diagnostic_summary"]["final_new_eligible_count"] is None, "final eligibility must be null")
    require(evidence["diagnostic_summary"]["new_criterion_application_authorized"] is False, "new criterion unauthorized")
    require(evidence["r41_readiness"]["r41_entry_ready"] is False, "R4.1 entry must be blocked")
    require(evidence["roster"]["total"] == 293, "roster total must be 293")
    require(evidence["unknown_4hp7_verification"]["included_in_293_roster"] is False, "4HP7 in roster")
    require(evidence["coordinate_audit"]["new_candidates_with_local_coordinate_file_count"] == 0, "unexpected coordinate found")
    require(len(detail["candidate_results"]) == 293, "detail candidate rows mismatch")
    require(len(detail["local_query_flags"]) == 213, "detail local query rows mismatch")
    require(len(evidence["candidate_results"]) == 293, "candidate rows mismatch")
    require(len(evidence["sequence_audit"]["global_pairwise"]["per_query_summary"]) == 213, "global summary incomplete")
    require(evidence["sequence_audit"]["global_pairwise"]["queries"] == 213, "global query count")
    require(evidence["sequence_audit"]["global_pairwise"]["targets"] == 4775, "global target count")


def run_stage2_5(
    paths: EnginePaths,
    *,
    workers: int = 4,
    force: bool = False,
) -> dict[str, Any]:
    evidence, detail = build_evidence(paths, workers=workers, force=force)
    _assert_evidence_invariants(evidence, detail)
    write_json_atomic(paths.detail_path, detail)
    detail_sha = sha256_file(paths.detail_path)
    evidence["artifacts"] = {
        "private_detail_path": str(paths.detail_path),
        "private_detail_sha256": detail_sha,
        "private_detail_bytes": paths.detail_path.stat().st_size,
        "private_detail_committed": False,
        "roster_tsv_path": str(paths.roster_tsv),
    }
    tsv_sha = write_roster_tsv(paths.roster_tsv, evidence)
    evidence["artifacts"]["roster_tsv_sha256"] = tsv_sha
    json_sha = write_json_atomic(paths.evidence_json, evidence)
    md_sha = write_text_atomic(paths.evidence_md, render_markdown(evidence))
    require(
        paths.evidence_json.stat().st_size < 2 * MIB,
        f"committed JSON exceeds 2 MiB: {paths.evidence_json.stat().st_size}",
    )
    evidence["artifacts"]["evidence_json_sha256"] = json_sha
    evidence["artifacts"]["evidence_md_sha256"] = md_sha
    # Persist manifest without recursive artifact hash of itself.
    manifest = {
        "schema_id": "betelgeuze.step11_stage2_5_w3_run_manifest/1.0.0",
        "generated_at_utc": utc_now(),
        "base_commit": _BASE_COMMIT,
        "branch": "codex/step11-s25-w3-early",
        "evidence_json_path": str(paths.evidence_json),
        "evidence_json_sha256": json_sha,
        "evidence_md_path": str(paths.evidence_md),
        "evidence_md_sha256": md_sha,
        "roster_tsv_path": str(paths.roster_tsv),
        "roster_tsv_sha256": tsv_sha,
        "private_detail_path": str(paths.detail_path),
        "private_detail_sha256": detail_sha,
        "w2_gate_status": evidence["w2_controls_and_pockets_gate"]["status"],
        "status": evidence["status"],
        "final_new_eligible_count": evidence["diagnostic_summary"]["final_new_eligible_count"],
    }
    write_json_atomic(paths.run_manifest, manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 5))
    parser.add_argument("--force", action="store_true", help="rerun caches")
    parser.add_argument(
        "--evidence-dir",
        type=Path,
        default=_EVIDENCE_DIR,
        help="owned Stage 2.5 W3 evidence directory",
    )
    parser.add_argument(
        "--work-root",
        type=Path,
        default=_DEFAULT_WORK_ROOT,
        help="private large-artifact cache root",
    )
    args = parser.parse_args()
    paths = EnginePaths(evidence_dir=args.evidence_dir, work_root=args.work_root)
    manifest = run_stage2_5(paths, workers=args.workers, force=args.force)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
