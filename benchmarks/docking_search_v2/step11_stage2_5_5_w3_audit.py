"""Stage 2.5.5 W3 independent verification for the four-panel control gateway.

The module performs independent read-only verification from pinned W2 git commits
and local raw sequence/CIF files. It does not train, dock, seal, or publish an
approval. All emitted statuses are review-only and non-sealing by construction.
"""

from __future__ import annotations

import argparse
import copy
import csv
import functools
import hashlib
import importlib.util
import io
import json
import math
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

import gemmi


SCHEMA_ID = "betelgeuze.step11_stage2_5_5.w3.audit/1.0.0"
SYNTHETIC_SCHEMA_ID = "betelgeuze.step11_stage2_5_5.w3.synthetic/1.0.0"
MODULE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = MODULE_DIR.parents[1]
DEFAULT_W2_REPO = PROJECT_ROOT if (PROJECT_ROOT / ".git").exists() else PROJECT_ROOT.parent / "step6-wave1-w2"
EVIDENCE_DIR = MODULE_DIR / "evidence" / "step11_stage2_5_5" / "w3"
LARGE_DIR = Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5_5" / "w3"
COMMITTED_EVIDENCE_DIR = EVIDENCE_DIR
COMMITTED_EVIDENCE_JSON_S255 = EVIDENCE_DIR / "step11_stage2_5_5_w3_audit.json"
COMMITTED_EVIDENCE_MD_S255 = EVIDENCE_DIR / "step11_stage2_5_5_w3_audit.md"
COMMITTED_EVIDENCE_RELPATH = (
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w3/"
    "step11_stage2_5_5_w3_audit.json"
)
COMMITTED_EVIDENCE_MD_RELPATH = (
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w3/"
    "step11_stage2_5_5_w3_audit.md"
)
# The historical provenance stays frozen to the worktree that produced the
# committed evidence.  Verification of a relocated copy must not compare the
# copy root with this original path; instead it checks the relative repository
# path and the physical file hashes independently.
ORIGINAL_WORKTREE_PATH_S255 = "/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w3"
ORIGINAL_EVIDENCE_JSON_SHA256_S255 = (
    "4d8c6a09b938677a0556587baf48f96d24ad76298450058b4b5366de3ccfee01"
)
ORIGINAL_EVIDENCE_MD_SHA256_S255 = (
    "47dc534ff0d96e6f5b1322cacf37c71e3b9109f3b9d82dfe74e70d1e059774c0"
)
ORIGINAL_LARGE_ROOT_S255 = "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w3"
FROZEN_WORKTREE_METADATA_S255 = {
    "base_commit": "f6d59002c2dc6b341de481e95820c6363e48feab",
    "branch": "codex/step11-s25-w3-early",
    "head_at_evidence_build": "f6d59002c2dc6b341de481e95820c6363e48feab",
    "w2_locked_pre_registration_commit": "596293125b88d5c46addaefa9190f5da27f7fdc7",
    "w2_locked_submission_commit": "efa60c2cb9629246a4b1e3166315144e0d83d77e",
    "worktree_path": ORIGINAL_WORKTREE_PATH_S255,
}
LOCAL_W3_DETAIL_DIR = LARGE_DIR
STAGE2_5_5_SCHEMA_ID = SCHEMA_ID
W2_PREREG_COMMIT = "596293125b88d5c46addaefa9190f5da27f7fdc7"
W2_SUBMISSION_COMMIT = "efa60c2cb9629246a4b1e3166315144e0d83d77e"
W2_PREREG_JSON_SHA = "ca1eb9d9f43adf6c1a50a8971eb9d56ac8903fe3f9ee3de7de10bc3c09c3edf2"
W2_PROTOCOL_SHA = "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"

PROTOCOL_V2_2_SHA256 = "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"
W2_SELECTION_PROTOCOL_SHA256 = "8a5cb22afe6d27ff75095520155796e808cdb2ad05c70a9f72166cf54fc8c102"
W2_PREREG_SHA256 = "ca1eb9d9f43adf6c1a50a8971eb9d56ac8903fe3f9ee3de7de10bc3c09c3edf2"
W2_MANIFEST_SHA256 = "11f42ea70d698d8a1620cdae70c0c39699707cecb1be408af271f1bd074f7826"
W2_SCRIPT_SHA256 = "7467a54c9470e194ba8621a1c87b420c7a8332ac6dae7ae47984521e9779a9e8"
CANDIDATE_FASTA_SHA256 = "2e13856b3190644af82a1b2925ccd3a1318f3b1600096258e1f319cd756afb4f"
STRICT_REF_FASTA_SHA256 = "949f687958537e5e247741136465c2fa2e76ef180b1dc27705adf2a67953b974"
PRIOR_ALT_SHA256 = "54746f3c60a45f5768b1432e4635ec2c261246a97a07e2708036703144962adc"
OLD31_EVIDENCE_MANIFEST_SHA256 = "b71ec0eb6dc6e19e13d94bdb32c4d4002a26b870b7f72a0781290d9750f27962"
OLD_FINAL_INVARIANTS = {
    "official_K": 101,
    "candidate_roster_total": 293,
    "corrected_prior_clear": 198,
    "structural_pb_pass": 82,
    "corrected_intersection": 37,
    "separate_unknown_4hp7": True,
}
OFFICIAL_K = 101

PINS = {
    "w2_old13_commit": "81cc4916417178b130b46ca5f477165614ab0311",
    "w2_followup_commit": "7d2fb5d5c523ad05541b47c8eed2f1055a27a7da",
    "w2_fresh9_commit": "75adb14861358ccccf818e8a825c717755914220",
    "w2_new17_preregistration_commit": "596293125b88d5c46addaefa9190f5da27f7fdc7",
    "w2_new17_submission_commit": "efa60c2cb9629246a4b1e3166315144e0d83d77e",
}

W2_NEW17_BASE = "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/"
W2_NEW17_FILES = {
    "pre_registration.json": "ca1eb9d9f43adf6c1a50a8971eb9d56ac8903fe3f9ee3de7de10bc3c09c3edf2",
    "SELECTION_PROTOCOL.ko.md": "8a5cb22afe6d27ff75095520155796e808cdb2ad05c70a9f72166cf54fc8c102",
    "candidate_position_ledger.tsv": "d6adba7017edc0f2d61a0d60bd70b0f5b241dd68d5608020b7f2a0560a6edf5a",
    "independence_audit.json": "e6ba0660b6b418d0b716eebd262c1f6ef506a6b480f2aa9419594691784139d0",
    "independence_audit.tsv": "4dd3a92bbc82e4ba8772aa1f3175657de5603950e15be8af91809043979b98fc",
    "pair_results.tsv": "d7b869fb55d261fb2ca84e68b0d12f6a9373233a213f7012543a21626e4ccde5",
    "panel_summary.json": "5894153e1ec96f9f45126b6bbf4b9106f3aa55946ddfd60e194963e71835e5ff",
    "position_results.tsv": "e46964caa3ba056255e4b9265d216ccab248a82941ea02bf19a94edcc7066cdc",
    "sha256_manifest.json": "11f42ea70d698d8a1620cdae70c0c39699707cecb1be408af271f1bd074f7826",
    "w3_column_contract.json": "012b1a2e4bc7f77897487c00d47bf85fa12ed759d4af48fe107cdb89eedb5e61",
    "w3_column_contract.md": "f15f94b4857839c57026c928254d396c5898e080482a24fc45619b908e794ed9",
    "REPORT.ko.md": "fb6fb3bd1b473e36ad543cd1a4f1c9991a3ba20d28669ebe6247fac0fefd3f93",
}

W2_MANIFEST_ENTRIES = {
    "REPORT.ko.md": W2_NEW17_FILES["REPORT.ko.md"],
    "SELECTION_PROTOCOL.ko.md": W2_NEW17_FILES["SELECTION_PROTOCOL.ko.md"],
    "candidate_position_ledger.tsv": W2_NEW17_FILES["candidate_position_ledger.tsv"],
    "independence_audit.json": W2_NEW17_FILES["independence_audit.json"],
    "independence_audit.tsv": W2_NEW17_FILES["independence_audit.tsv"],
    "pair_results.tsv": W2_NEW17_FILES["pair_results.tsv"],
    "panel_summary.json": W2_NEW17_FILES["panel_summary.json"],
    "position_results.tsv": W2_NEW17_FILES["position_results.tsv"],
    "pre_registration.json": W2_NEW17_FILES["pre_registration.json"],
    "w3_column_contract.json": W2_NEW17_FILES["w3_column_contract.json"],
    "w3_column_contract.md": W2_NEW17_FILES["w3_column_contract.md"],
}

W2_ORIGINAL_FILES = {
    "old13": (
        PINS["w2_old13_commit"],
        "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv",
    ),
    "new9": (
        PINS["w2_followup_commit"],
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv",
    ),
    "fresh9": (
        PINS["w2_fresh9_commit"],
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv",
    ),
}
W2_PRIOR_ALT = (
    PINS["w2_followup_commit"],
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/alternative_hit_results.tsv",
)
OLD_CONTROL_CIF_DIRS = [
    Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5" / "w2" / "control_cif",
    Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5_1" / "w2" / "control_cif",
    Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5_2" / "w2" / "control_cif",
]
REFERENCE_FASTA_PATH = (
    Path.home()
    / ".betelgeuze"
    / "benchmarks"
    / "step11_stage2_5"
    / "w3"
    / "mmseqs"
    / "early_vs_strict"
    / "strict_ref_targets.fasta"
)
PRIOR_REFERENCE_FASTA_PATH = (
    Path.home()
    / ".betelgeuze"
    / "benchmarks"
    / "step11_stage2_2"
    / "w2_global_pairwise_audit"
    / "targets_prior_g4_strict.fasta"
)
OLD31_CORRECTED_TSV = (
    MODULE_DIR
    / "evidence"
    / "step11_stage2_5_2"
    / "w3"
    / "early_candidates_293_corrected.tsv"
)
OLD31_DOMAIN_REVIEW_97 = MODULE_DIR / "evidence" / "step11_stage2_4" / "domain_review_97.tsv"
OLD31_STRICT277 = MODULE_DIR / "evidence" / "step11_stage2_4" / "strict_277.tsv"
OLD31_ALL573 = MODULE_DIR / "evidence" / "step11_stage2_4" / "all_573.tsv"
OLD31_EVIDENCE_DIR = MODULE_DIR / "evidence" / "step11_stage2_5_3" / "w3"

SUPPORTED = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
PARTIAL = "PARTIAL_DOMAIN_POCKET_OVERLAP"
ALIGNED_NO_POCKET = "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
WEAK = "WEAK_DOMAIN_NO_POCKET_SUPPORT"
INDETERMINATE = "INDETERMINATE_WEAK_DOMAIN_POCKET"
UNKNOWN = "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
UNRESOLVED = "UNRESOLVED_DATA"
NO_DOMAIN = "NO_DOMAIN_HIT"

THRESHOLDS = {
    "contact_cutoff_angstrom": 5.0,
    "pocket_radius_angstrom": 3.0,
    "pocket_overlap_supported": 0.5,
    "pocket_overlap_partial": 0.2,
    "min_chain_alignment_fraction": 0.5,
    "min_ca_rmsd_angstrom": 4.0,
    "min_ca_within_5_fraction": 0.6,
    "minimum_domain_aligned_residues": 50,
    "mmseqs_min_fident": 0.3,
}

APPROVAL_SCOPE_KEYS = {
    "non_sealing_only": True,
    "sealing_authorized": False,
    "training_authorized": False,
    "inference_authorized": False,
    "docking_authorized": False,
    "new_criterion_application_authorized": False,
    "stage2_training_authorized": False,
}
REQUIRED_APPROVAL_FIELDS = {
    "schema_id",
    "approval_id",
    "single_use_nonce",
    "issued_by",
    "issued_at_utc",
    "approval_scope",
    "protocol_v2_2_sha256",
    "w2_selection_protocol_sha256",
    "target_set_sha256",
    "target_count",
    "panel_ledger_sha256",
    "source_commits",
    "control_panel_hashes",
    "panels_sha256",
    "controls_pass",
    "all_four_panels_present",
    "target_293_roster_bound",
    "independent_panel_17_bound",
    "central_approval_received",
    "non_sealing_only",
    "attestation",
}
LEDGER_COLUMNS = [
    "control_uid",
    "panel_id",
    "pair_id",
    "group",
    "query_pdb",
    "reference_pdb",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "expected_primary_call",
    "observed_call",
    "observed_primary_label",
    "observed_status",
    "expected_match",
    "gate_pass",
    "gate_rule",
    "failure_class",
    "source_commit",
    "source_pre_registration_sha256",
    "source_results_sha256",
    "source_row_sha256",
]


class AuditError(RuntimeError):
    """Fail-closed verification error."""


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise AuditError(msg)


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def canonical_sha256(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _display_path(path: str | Path) -> str:
    p = Path(path)
    try:
        return str(p.resolve().relative_to(PROJECT_ROOT.resolve()))
    except ValueError:
        return str(p)


def _git(repo: str | Path, args: Sequence[str]) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
    )
    _require(result.returncode == 0, f"git failed: {' '.join(args)}: {result.stderr.decode(errors='replace')}")
    return result.stdout


def _require_full_commit(repo: str | Path, commit: str) -> None:
    _require(len(commit) == 40 and all(ch in "0123456789abcdef" for ch in commit), f"commit must be 40-char full SHA: {commit}")
    resolved = _git(repo, ["rev-parse", "--verify", f"{commit}^{{commit}}"]).decode().strip()
    _require(resolved == commit, f"commit pin mismatch: {commit} != {resolved}")


def git_blob(repo: str | Path, commit: str, path: str) -> bytes:
    _require_full_commit(repo, commit)
    return _git(repo, ["show", f"{commit}:{path}"])


def parse_tsv(data: bytes, name: str) -> tuple[list[str], list[dict[str, str]]]:
    text = data.decode("utf-8")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    _require(reader.fieldnames is not None, f"{name}: missing header")
    rows = list(reader)
    _require(all(row is not None for row in rows), f"{name}: malformed rows")
    return list(reader.fieldnames), rows


def parse_json_bytes(data: bytes, name: str) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise AuditError(f"{name}: invalid JSON: {exc}") from exc


def _strict_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if value in ("True", "False"):
        return value == "True"
    raise AuditError(f"{name}: expected bool-ish, got {value!r}")


def _strict_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise AuditError(f"{name}: bool is not int")
    try:
        out = int(str(value))
    except Exception as exc:  # noqa: BLE001
        raise AuditError(f"{name}: invalid int {value!r}") from exc
    if str(value).strip() not in {str(out), f"{out}.0"} and not isinstance(value, int):
        raise AuditError(f"{name}: non-canonical int {value!r}")
    return out


def _strict_float(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise AuditError(f"{name}: bool is not float")
    try:
        out = float(value)
    except Exception as exc:  # noqa: BLE001
        raise AuditError(f"{name}: invalid float {value!r}") from exc
    _require(math.isfinite(out), f"{name}: non-finite float {value!r}")
    return out


def _optional_float(value: Any) -> float | None:
    if value is None or str(value).strip() in {"", "NA", "None", "null"}:
        return None
    return _strict_float(value, "optional_float")


def _require_sha(value: str, expected: str, name: str) -> None:
    _require(isinstance(value, str) and len(value) == 64, f"{name}: invalid sha256 {value!r}")
    _require(value == expected, f"{name}: sha mismatch {value} != {expected}")


def load_w2_snapshot(repo: str | Path = DEFAULT_W2_REPO, *, prereg_commit: str | None = None, submission_commit: str | None = None) -> dict[str, Any]:
    repo = Path(repo)
    _require(repo.is_dir(), f"W2 repo missing: {repo}")
    prereg = prereg_commit or PINS["w2_new17_preregistration_commit"]
    submit = submission_commit or PINS["w2_new17_submission_commit"]
    _require_full_commit(repo, prereg)
    _require_full_commit(repo, submit)
    _require(prereg == PINS["w2_new17_preregistration_commit"], f"unexpected new17 prereg commit: {prereg}")
    _require(submit == PINS["w2_new17_submission_commit"], f"unexpected new17 submission commit: {submit}")
    files: dict[str, bytes] = {}
    hashes: dict[str, str] = {}
    for name, expected in W2_NEW17_FILES.items():
        data = git_blob(repo, submit, W2_NEW17_BASE + name)
        h = sha256_bytes(data)
        _require(h == expected, f"W2 file hash mismatch for {name}: {h} != {expected}")
        files[name] = data
        hashes[name] = h
    script_data = git_blob(repo, submit, "benchmarks/docking_search_v2/step11_stage2_5_4_w2_independent_control_panel.py")
    script_sha = sha256_bytes(script_data)
    _require(script_sha == W2_SCRIPT_SHA256, f"W2 script hash mismatch: {script_sha}")
    return {
        "repo": str(repo),
        "preregistration_commit": prereg,
        "submission_commit": submit,
        "files": files,
        "hashes": hashes,
        "script_sha256": script_sha,
        "script_bytes": len(script_data),
    }


def verify_w2_manifest(snapshot: Mapping[str, Any], prer: Mapping[str, Any]) -> dict[str, Any]:
    manifest = parse_json_bytes(snapshot["files"]["sha256_manifest.json"], "sha256_manifest.json")
    _require_sha(sha256_bytes(snapshot["files"]["sha256_manifest.json"]), W2_MANIFEST_SHA256, "W2 manifest sha")
    _require(isinstance(manifest, dict), "manifest must be object")
    entries = manifest.get("files")
    _require(isinstance(entries, list) and len(entries) == 11, "manifest must list 11 files")
    _require(manifest.get("file_count") == 11, "manifest file_count must be 11")
    by_path: dict[str, dict[str, Any]] = {}
    for entry in entries:
        _require(isinstance(entry, dict), "manifest entry must be object")
        path = entry.get("path")
        _require(isinstance(path, str), "manifest entry path missing")
        _require(path not in by_path, f"duplicate manifest path: {path}")
        by_path[path] = entry
    for rel, expected in W2_MANIFEST_ENTRIES.items():
        _require(rel in by_path, f"manifest missing {rel}")
        entry = by_path[rel]
        _require(entry.get("sha256") == expected, f"manifest digest mismatch for {rel}")
        _require(entry.get("bytes") is not None, f"manifest bytes missing for {rel}")
    total_bytes = sum(int(e["bytes"]) for e in entries)
    _require(int(manifest.get("total_bytes", -1)) == total_bytes, "manifest total_bytes mismatch")
    for name in W2_NEW17_FILES:
        if name == "sha256_manifest.json":
            continue
        _require(name in by_path, f"manifest missing {name}")
        _require(int(by_path[name]["bytes"]) == len(snapshot["files"][name]), f"manifest byte length mismatch: {name}")
        _require(by_path[name]["sha256"] == snapshot["hashes"][name], f"manifest digest mismatch: {name}")
    _require(sha256_bytes(snapshot["files"]["pre_registration.json"]) == W2_PREREG_SHA256, "pre-registration digest mismatch")
    _require_sha(sha256_bytes(snapshot["files"]["SELECTION_PROTOCOL.ko.md"]), W2_SELECTION_PROTOCOL_SHA256, "W2 selection protocol sha")
    _require(
        prer.get("schema_id") == "betelgeuze.step11_stage2_5_4_w2_independent_panel_preregistration/1.0.0",
        "pre_registration schema mismatch",
    )
    _require(prer.get("panel_id") == "stage2_5_4_w2_independent_multiposition_v1", "unexpected pre_registration panel_id")
    _require(prer.get("counts", {}).get("pairs") == 17, "pre_registration pair count != 17")
    _require(prer.get("counts", {}).get("unique_pdbs") == 20, "pre_registration unique PDB count != 20")
    _require(prer.get("counts", {}).get("multi_position_site_combinations_total") == 96, "pre_registration combos != 96")
    _require(prer.get("selection_protocol", {}).get("panel_id") == "stage2_5_4_w2_independent_multiposition_v1", "selection protocol panel mismatch")
    ver = prer.get("selection_protocol", {}).get("position_level_score", {})
    for key, expected in THRESHOLDS.items():
        _require(ver.get(key) == expected, f"pre-registration threshold mismatch {key}: {ver.get(key)!r}")
    return {
        "manifest_sha256": W2_MANIFEST_SHA256,
        "file_count": 11,
        "total_bytes": total_bytes,
        "files_verified": sorted(by_path),
        "script_sha256": snapshot["script_sha256"],
        "pre_registration_sha256": W2_PREREG_SHA256,
        "selection_protocol_sha256": W2_SELECTION_PROTOCOL_SHA256,
        "pre_registration_commit": snapshot["preregistration_commit"],
        "submission_commit": snapshot["submission_commit"],
        "frozen_inputs_count": len(prer.get("frozen_inputs", [])),
        "panel_id": prer["panel_id"],
    }


def _parse_fasta_bytes(data: bytes, name: str) -> dict[str, str]:
    records: dict[str, str] = {}
    header: str | None = None
    buf: list[str] = []
    for raw in data.decode("utf-8").splitlines():
        if raw.startswith(">"):
            if header is not None:
                records[header] = "".join(buf)
            header = raw[1:].strip()
            _require(header not in records, f"{name}: duplicate header {header}")
            buf = []
        else:
            _require(header is not None, f"{name}: sequence before header")
            buf.append(raw.strip())
    if header is not None:
        records[header] = "".join(buf)
    _require(bool(records), f"{name}: empty fasta")
    return records


def _structure_chain_sequence(structure: gemmi.Structure, auth_chain: str) -> str:
    model = structure[0]
    chains = [chain for chain in model if chain.name == auth_chain]
    _require(len(chains) == 1, f"expected one chain {auth_chain}, found {len(chains)}")
    return _chain_sequence_letters(chains[0])


_STANDARD_AA = set("ACDEFGHIKLMNPQRSTVWY")


def _chain_sequence_letters(chain: gemmi.Chain) -> str:
    letters: list[str] = []
    for residue in chain.get_polymer():
        info = gemmi.find_tabulated_residue(residue.name)
        code = info.one_letter_code if info is not None else " "
        if code.upper() in _STANDARD_AA:
            letters.append(code)
    return "".join(letters)


def _structure_has_ligand(structure: gemmi.Structure, auth_chain: str, ccd: str) -> bool:
    for chain in structure[0]:
        if chain.name != auth_chain:
            continue
        for residue in chain:
            if residue.name == ccd and residue.entity_type != gemmi.EntityType.Polymer:
                return True
    return False


def verify_candidate_raw_data(prer: Mapping[str, Any]) -> dict[str, Any]:
    cif_entries = prer.get("candidate_cif_files")
    metadata = prer.get("candidate_metadata")
    panel_sequences = prer.get("panel_sequences")
    seq_overlap = prer.get("sequence_overlap_audit")
    lit = prer.get("literature_overlap_audit")
    _require(isinstance(cif_entries, dict) and len(cif_entries) == 20, "candidate_cif_files must have 20")
    _require(isinstance(metadata, dict) and len(metadata) == 20, "candidate_metadata must have 20")
    _require(isinstance(panel_sequences, dict) and len(panel_sequences) == 20, "panel_sequences must have 20")
    _require(isinstance(seq_overlap, dict) and len(seq_overlap) == 20, "sequence_overlap_audit must have 20")
    _require(isinstance(lit, dict) and len(lit) == 20, "literature_overlap_audit must have 20")
    keys = set(cif_entries)
    _require(keys == set(metadata) == set(panel_sequences) == set(seq_overlap) == set(lit), "candidate key mismatch")
    roster = prer.get("panel_roster")
    _require(isinstance(roster, list) and len(roster) == 17, "panel_roster must have 17 pairs")
    ccd_by_pdb: dict[str, set[str]] = defaultdict(set)
    for pair in roster:
        ccd_by_pdb[str(pair["query_pdb"])].add(str(pair["query_target_ligand_ccd"]))
        ccd_by_pdb[str(pair["reference_pdb"])].add(str(pair["reference_target_ligand_ccd"]))
    _require(set(ccd_by_pdb) == keys, "roster PDB set differs from candidate metadata")
    verified_cifs: list[str] = []
    sequence_hashes: dict[str, str] = {}
    for pid in sorted(keys):
        entry = cif_entries[pid]
        path = Path(str(entry["path"]))
        _require(path.is_file(), f"candidate CIF missing: {path}")
        data = path.read_bytes()
        _require(sha256_bytes(data) == entry["sha256"], f"candidate CIF sha mismatch: {pid}")
        _require(len(data) == int(entry["bytes"]), f"candidate CIF bytes mismatch: {pid}")
        structure = gemmi.read_structure(str(path))
        ps = panel_sequences[pid]
        chain_id = str(ps["chain_id"])
        parts = chain_id.rsplit("_", 2)
        _require(len(parts) == 3 and parts[0] == pid, f"invalid chain_id for {pid}: {chain_id}")
        auth_chain = parts[1]
        seq = _structure_chain_sequence(structure, auth_chain)
        _require(seq == ps["sequence"], f"candidate sequence mismatch from raw CIF: {pid}")
        _require(len(seq) == int(ps["length"]), f"candidate sequence length mismatch: {pid}")
        digest = sha256_text(seq)
        _require(digest == ps["sha256_text"], f"candidate sequence digest mismatch: {pid}")
        _require(digest == seq_overlap[pid]["sha256_text"], f"sequence_overlap digest mismatch: {pid}")
        _require(int(seq_overlap[pid]["length"]) == len(seq), f"sequence_overlap length mismatch: {pid}")
        _require(seq_overlap[pid]["chain_id"] == chain_id, f"sequence_overlap chain_id mismatch: {pid}")
        for target_ccd in sorted(ccd_by_pdb[pid]):
            _require(_structure_has_ligand(structure, auth_chain, target_ccd), f"{pid} raw CIF lacks target ligand {target_ccd}")
        meta = metadata[pid]
        lit_entry = lit[pid]
        _require(lit_entry.get("pubmed_id") == meta.get("pubmed_id"), f"literature pubmed mismatch: {pid}")
        _require(lit_entry.get("citation_year") == meta.get("citation_year"), f"literature year mismatch: {pid}")
        _require(lit_entry.get("title") == meta.get("title"), f"literature title mismatch: {pid}")
        _require(lit_entry.get("citation_title") == meta.get("citation_title"), f"literature citation mismatch: {pid}")
        _require(isinstance(meta.get("title"), str) and bool(meta["title"].strip()), f"missing title: {pid}")
        pubmed = meta.get("pubmed_id")
        _require(pubmed is None or (isinstance(pubmed, int) and pubmed > 0), f"invalid pubmed_id: {pid}")
        verified_cifs.append(pid)
        sequence_hashes[pid] = digest
    cand_fasta_path = Path(str(prer["evaluation_protocol"]["candidate_data_paths"]["candidate_chains_fasta"]))
    candidate_fasta_checked = 0
    if not cand_fasta_path.is_file():
        raise AuditError(f"candidate_chains.fasta missing: {cand_fasta_path}")
    _require(sha256_file(cand_fasta_path) == CANDIDATE_FASTA_SHA256, "candidate_chains.fasta hash mismatch")
    records = _parse_fasta_bytes(cand_fasta_path.read_bytes(), "candidate_chains.fasta")
    _require(len(records) == 67, f"candidate fasta record count {len(records)} != 67")
    fasta_seqs = Counter(records.values())
    for pid in sorted(keys):
        seq = panel_sequences[pid]["sequence"]
        _require(fasta_seqs[seq] >= 1, f"candidate fasta lacks sequence for {pid}")
        candidate_fasta_checked += 1
    candidate_fasta = {
        "path": str(cand_fasta_path),
        "sha256": CANDIDATE_FASTA_SHA256,
        "records": len(records),
        "candidate_sequences_matched": candidate_fasta_checked,
    }
    return {
        "candidate_pdbs": sorted(keys),
        "candidate_cif_verified_count": len(verified_cifs),
        "candidate_sequence_hashes": sequence_hashes,
        "candidate_target_ccd_by_pdb": {pid: sorted(ccds) for pid, ccds in ccd_by_pdb.items()},
        "candidate_fasta": candidate_fasta,
        "literature_checked_count": 20,
    }


def verify_reference_and_prior_alt(prer: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    _require(REFERENCE_FASTA_PATH.is_file(), f"prior reference fasta missing: {REFERENCE_FASTA_PATH}")
    ref_raw = REFERENCE_FASTA_PATH.read_bytes()
    ref_sha = sha256_bytes(ref_raw)
    _require(ref_sha == STRICT_REF_FASTA_SHA256, f"prior reference fasta raw sha mismatch: {ref_sha}")
    ref_records = _parse_fasta_bytes(ref_raw, "strict_ref_targets.fasta")
    _require(len(ref_records) == 4775, f"prior reference fasta count {len(ref_records)} != 4775")
    ref_hashes = Counter(sha256_text(seq) for seq in ref_records.values())
    matches_by_candidate: dict[str, list[str]] = {}
    for pid, digest in sorted(candidate["candidate_sequence_hashes"].items()):
        if ref_hashes.get(digest, 0):
            matches_by_candidate[pid] = sorted(
                header for header, seq in ref_records.items() if sha256_text(seq) == digest
            )
        else:
            matches_by_candidate[pid] = []
    exact_matches = sorted(pid for pid, hits in matches_by_candidate.items() if hits)
    _require(exact_matches == ["1AXW", "1GSY", "1I0X"], f"prior reference exact matches mismatch: {exact_matches}")
    seq_overlap = prer["sequence_overlap_audit"]
    for pid in sorted(matches_by_candidate):
        expected_bool = bool(matches_by_candidate[pid])
        _require(seq_overlap[pid]["prior_reference_fasta_exact_matches"] is expected_bool, f"pre-reg ref match bool mismatch: {pid}")
        _require(int(seq_overlap[pid]["prior_reference_fasta_match_count"]) == len(matches_by_candidate[pid]), f"pre-reg ref match count mismatch: {pid}")
    prior_ref_info: dict[str, Any] = {
        "path": str(REFERENCE_FASTA_PATH),
        "sha256": ref_sha,
        "records": len(ref_records),
        "exact_match_candidates": exact_matches,
    }
    if PRIOR_REFERENCE_FASTA_PATH.is_file():
        prior_bytes = PRIOR_REFERENCE_FASTA_PATH.read_bytes()
        prior_sha = sha256_bytes(prior_bytes)
        prior_records = _parse_fasta_bytes(prior_bytes, "targets_prior_g4_strict.fasta")
        _require(set(prior_records.values()) == set(ref_records.values()), "prior target fasta sequence sets differ")
        _require(len(prior_records) == 4775, "prior target fasta count != 4775")
        prior_ref_info["alt_prior_fasta_sha256"] = prior_sha
    expected_prior_sha = prior_ref_info.get("alt_prior_fasta_sha256", STRICT_REF_FASTA_SHA256)
    _require(prer["independence_audit"]["prior_reference_fasta_sha256"] == expected_prior_sha, "pre-reg prior reference fasta sha mismatch")
    alt_commit, alt_path = W2_PRIOR_ALT
    alt_bytes = git_blob(DEFAULT_W2_REPO, alt_commit, alt_path)
    alt_sha = sha256_bytes(alt_bytes)
    _require(alt_sha == PRIOR_ALT_SHA256, f"prior alt table sha mismatch: {alt_sha}")
    _, alt_rows = parse_tsv(alt_bytes, "alternative_hit_results.tsv")
    _require(len(alt_rows) == 7233, f"prior alt row count {len(alt_rows)} != 7233")
    alt_pdbs = {row["alt_pdb_id"] for row in alt_rows}
    _require(len(alt_pdbs) == 2179, f"prior alt PDB count {len(alt_pdbs)} != 2179")
    query_hashes = {row["query_hash"] for row in alt_rows}
    reference_hashes = {row["reference_hash"] for row in alt_rows}
    alt_matches_q: dict[str, bool] = {}
    alt_matches_r: dict[str, bool] = {}
    for pid, digest in sorted(candidate["candidate_sequence_hashes"].items()):
        q_hit = digest in query_hashes
        r_hit = digest in reference_hashes
        alt_matches_q[pid] = q_hit
        alt_matches_r[pid] = r_hit
        _require(seq_overlap[pid]["prior_alt_query_hash_exact_match"] is q_hit, f"pre-reg alt query hash mismatch: {pid}")
        _require(seq_overlap[pid]["prior_alt_reference_hash_exact_match"] is r_hit, f"pre-reg alt ref hash mismatch: {pid}")
    _require(not any(alt_matches_q.values()) and not any(alt_matches_r.values()), "unexpected prior alt sequence hash match")
    alt_pdb_overlap = sorted(alt_pdbs & set(candidate["candidate_pdbs"]))
    _require(alt_pdb_overlap == [], f"prior alt PDB overlap nonempty: {alt_pdb_overlap}")
    _require(prer["independence_audit"]["prior_alt_pdb_overlap"] == [], "pre-reg prior alt pdb overlap mismatch")
    return {
        "prior_reference_fasta": prior_ref_info,
        "prior_reference_exact_match_candidates": exact_matches,
        "prior_alt": {
            "commit": alt_commit,
            "path": alt_path,
            "sha256": alt_sha,
            "rows": len(alt_rows),
            "unique_pdbs": len(alt_pdbs),
            "candidate_hash_matches": {"query": [], "reference": []},
            "candidate_pdb_overlap": alt_pdb_overlap,
        },
    }


def verify_old31_raw_sequences(prer: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    files: list[Path] = []
    for directory in OLD_CONTROL_CIF_DIRS:
        _require(directory.is_dir(), f"old31 control CIF dir missing: {directory}")
        files.extend(sorted(directory.glob("*.cif.gz")))
    _require(len(files) == 132, f"old31 control file count {len(files)} != 132")
    unique_pdbs: set[str] = set()
    seen_chain_sequences: set[tuple[str, str, str]] = set()
    seq_counts: Counter[str] = Counter()
    resolved_by_pdb: dict[str, list[str]] = defaultdict(list)
    for path in files:
        pid = path.name.split(".")[0].upper()
        unique_pdbs.add(pid)
        if pid in resolved_by_pdb:
            continue
        resolved_by_pdb[pid].append(str(path))
        structure = gemmi.read_structure(str(path))
        for chain in structure[0]:
            if len(chain.get_polymer()) == 0:
                continue
            seq = _chain_sequence_letters(chain)
            if not seq:
                continue
            key = (pid, chain.name, seq)
            if key in seen_chain_sequences:
                continue
            seen_chain_sequences.add(key)
            seq_counts[sha256_text(seq)] += 1
    _require(len(unique_pdbs) == 82, f"old31 unique PDB count {len(unique_pdbs)} != 82")
    seq_overlap = prer["sequence_overlap_audit"]
    exact: dict[str, list[list[Any]]] = {}
    for pid, digest in sorted(candidate["candidate_sequence_hashes"].items()):
        hits = [
            [old_pdb, chain_name, len(seq)]
            for old_pdb, chain_name, seq in sorted(seen_chain_sequences)
            if sha256_text(seq) == digest
        ]
        expected_hits = seq_overlap[pid]["old31_control_exact_matches"]
        _require(hits == expected_hits, f"old31 exact matches mismatch for {pid}: {hits} != {expected_hits}")
        _require(int(seq_overlap[pid]["old31_control_exact_match_count"]) == len(hits), f"old31 match count mismatch for {pid}")
        if hits:
            exact[pid] = hits
    _require(exact == {"1HK4": [["2BXM", "A", 582]]}, f"old31 exact match summary mismatch: {exact}")
    _require(prer["independence_audit"]["old31_control_cif_files_resolved"] == 82, "pre-reg old31 resolved mismatch")
    return {
        "dirs": [str(d) for d in OLD_CONTROL_CIF_DIRS],
        "files": len(files),
        "unique_pdbs": len(unique_pdbs),
        "unique_chain_sequences": len(seen_chain_sequences),
        "unique_sequence_hashes": len(seq_counts),
        "exact_matches": exact,
    }


def _extract_pdb_ids_from_tsv(data: bytes, name: str, column: str) -> set[str]:
    _, rows = parse_tsv(data, name)
    return {row[column].upper() for row in rows}


def verify_overlap_inventories(prer: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    cand_set = set(candidate["candidate_pdbs"])
    old_pdbs: set[str] = set()
    old_new_ccds: dict[str, set[str]] = {}
    for label, (commit, path) in W2_ORIGINAL_FILES.items():
        data = git_blob(DEFAULT_W2_REPO, commit, path)
        header, rows = parse_tsv(data, path)
        _require("pair_id" in header and "query_pdb" in header and "reference_pdb" in header, f"old table header invalid: {label}")
        _require(len(rows) == (13 if label == "old13" else 9), f"old table row count mismatch: {label}")
        for row in rows:
            old_pdbs.add(row["query_pdb"].upper())
            old_pdbs.add(row["reference_pdb"].upper())
        ccds: set[str] = set()
        for row in rows:
            if "query_target_ligand_ccd" in row:
                values = (row["query_target_ligand_ccd"], row["reference_target_ligand_ccd"])
            else:
                values = (row["query_ligand_ccd"], row["reference_ligand_ccd"])
            for value in values:
                if value not in {"", "NA"}:
                    ccds.add(value)
        old_new_ccds[label] = ccds
    _require(len(old_pdbs) == 60, f"old31 unique PDB count {len(old_pdbs)} != 60")
    _require(prer["independence_audit"]["old31_unique_pdbs"] == 60, "pre-reg old31 unique PDB mismatch")
    _require(prer["independence_audit"]["old31_pdb_overlap"] == [], "pre-reg old31 overlap mismatch")
    _require(sorted(old_pdbs & cand_set) == [], "old31/candidate PDB overlap nonempty")
    domain97 = OLD31_DOMAIN_REVIEW_97.read_bytes()
    strict277 = OLD31_STRICT277.read_bytes()
    all573 = OLD31_ALL573.read_bytes()
    set97 = _extract_pdb_ids_from_tsv(domain97, "domain_review_97.tsv", "pdb_id")
    set277 = _extract_pdb_ids_from_tsv(strict277, "strict_277.tsv", "pdb_id")
    set573 = _extract_pdb_ids_from_tsv(all573, "all_573.tsv", "pdb_id")
    _require(len(set97) == 97, "97 set count mismatch")
    _require(len(set277) == 277, "277 set count mismatch")
    _require(len(set573) == 573, "573 set count mismatch")
    _require(set277 <= set573 and set97 <= set573, "277/97 not subsets of 573")
    _require(sorted(set97 & cand_set) == [], "97/candidate overlap")
    _require(sorted(set277 & cand_set) == [], "277/candidate overlap")
    _require(sorted(set573 & cand_set) == [], "573/candidate overlap")
    _require(prer["independence_audit"]["domain_review_97_count"] == 97, "pre-reg 97 count mismatch")
    _require(prer["independence_audit"]["strict277_count"] == 277, "pre-reg 277 count mismatch")
    _require(prer["independence_audit"]["all573_count"] == 573, "pre-reg 573 count mismatch")
    prior_cif_dirs = [
        Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5" / "w2" / "prior_cif",
        Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5_1" / "w2" / "prior_cif",
        Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5_2" / "w2" / "prior_cif",
    ]
    prior_files: list[Path] = []
    for d in prior_cif_dirs:
        if d.is_dir():
            prior_files.extend(sorted(d.glob("*.cif.gz")))
    for d in OLD_CONTROL_CIF_DIRS:
        if d.is_dir():
            prior_files.extend(sorted(d.glob("*.cif.gz")))
    prior_pdbs = {f.name.split(".")[0].upper() for f in prior_files}
    _require(len(prior_files) == 2487, f"prior local CIF file count {len(prior_files)} != 2487")
    _require(len(prior_pdbs) == 2413, f"prior local CIF PDB count {len(prior_pdbs)} != 2413")
    _require(sorted(prior_pdbs & cand_set) == [], "prior local CIF/candidate overlap")
    target_roster_bytes = OLD31_CORRECTED_TSV.read_bytes()
    _, target_rows = parse_tsv(target_roster_bytes, "early_candidates_293_corrected.tsv")
    target_ids = {row["pdb_id"].upper() for row in target_rows}
    _require(len(target_rows) == 293 and len(target_ids) == 293, "target roster must contain 293 unique PDBs")
    _require("4HP7" not in target_ids, "4HP7 must remain separate unknown")
    _require(not (target_ids & cand_set), "candidate pair overlaps 293 target roster")
    panel_ccds = {ccd for ccds in candidate["candidate_target_ccd_by_pdb"].values() for ccd in ccds}
    overlap_ccds = sorted(panel_ccds & (old_new_ccds["old13"] | old_new_ccds["new9"] | old_new_ccds["fresh9"]))
    _require(overlap_ccds == ["IMN"], f"ligand overlap mismatch: {overlap_ccds}")
    _require(prer["ligand_overlap_audit"]["direct_target_ccd_overlap_with_old31"] == ["IMN"], "pre-reg ligand overlap mismatch")
    old_ccds_by_panel = {
        "old13": sorted(old_new_ccds["old13"]),
        "new9": sorted(old_new_ccds["new9"]),
        "fresh9": sorted(old_new_ccds["fresh9"]),
    }
    _require(prer["ligand_overlap_audit"]["old31_target_ccds_by_panel"] == old_ccds_by_panel, "pre-reg old31 CCD sets mismatch")
    _require(sorted(panel_ccds) == ["2GP", "DIF", "GSH", "IMN", "NPS", "T44", "UMP"], "panel CCD set mismatch")
    _require(prer["ligand_overlap_audit"]["panel_target_ccds"] == sorted(panel_ccds), "pre-reg panel CCD mismatch")
    target_set_sha = canonical_sha256(sorted(target_ids))
    return {
        "old31_unique_pdbs": 60,
        "domain97_count": 97,
        "strict277_count": 277,
        "all573_count": 573,
        "prior_alt_unique_pdbs": 2179,
        "prior_local_cif_files_scanned": len(prior_files),
        "prior_local_cif_unique_pdbs": len(prior_pdbs),
        "pdb_overlaps": {
            "old31": [],
            "domain97": [],
            "strict277": [],
            "all573": [],
            "prior_alt": [],
            "prior_local_cif": [],
        },
        "target_roster_count": 293,
        "target_set_sha256": target_set_sha,
        "target_roster_sha256": sha256_bytes(target_roster_bytes),
        "target_4hp7_separate": True,
        "old31_target_ccds_by_panel": old_ccds_by_panel,
        "panel_target_ccds": sorted(panel_ccds),
        "direct_target_ccd_overlap_with_old31": overlap_ccds,
        "literature_overlap_audit_count": 20,
    }


def _classify_position_metrics(
    n_resolved: int | None,
    alignment_fraction: float | None,
    ca_rmsd: float | None,
    within_5: float | None,
    pocket_overlap: float | None,
) -> tuple[str, bool | None]:
    if n_resolved is None and alignment_fraction is None and ca_rmsd is None and within_5 is None and pocket_overlap is None:
        return NO_DOMAIN, None
    _require(
        n_resolved is not None
        and alignment_fraction is not None
        and ca_rmsd is not None
        and within_5 is not None
        and pocket_overlap is not None,
        "partial domain metric set",
    )
    _require(0.0 <= alignment_fraction <= 1.0, f"alignment fraction out of range: {alignment_fraction}")
    _require(0.0 <= within_5 <= 1.0, f"within5 fraction out of range: {within_5}")
    _require(0.0 <= pocket_overlap <= 1.0, f"overlap out of range: {pocket_overlap}")
    _require(ca_rmsd >= 0.0, f"negative rmsd: {ca_rmsd}")
    if n_resolved < int(THRESHOLDS["minimum_domain_aligned_residues"]):
        return NO_DOMAIN, False
    structurally_supported = (
        alignment_fraction >= float(THRESHOLDS["min_chain_alignment_fraction"])
        and ca_rmsd <= float(THRESHOLDS["min_ca_rmsd_angstrom"])
        and within_5 >= float(THRESHOLDS["min_ca_within_5_fraction"])
    )
    if structurally_supported:
        if pocket_overlap >= float(THRESHOLDS["pocket_overlap_supported"]):
            return SUPPORTED, True
        if pocket_overlap >= float(THRESHOLDS["pocket_overlap_partial"]):
            return PARTIAL, True
        return ALIGNED_NO_POCKET, True
    if pocket_overlap >= float(THRESHOLDS["pocket_overlap_supported"]):
        return INDETERMINATE, False
    return WEAK, False


def _selected_site_keys(prer: Mapping[str, Any], pair: Mapping[str, Any], side: str) -> list[str]:
    pdb = str(pair[f"{side}_pdb"])
    ccd = str(pair[f"{side}_target_ligand_ccd"])
    inventory = prer["site_inventory"][pdb][ccd]
    inv_by_key = {entry["site_key"]: entry for entry in inventory}
    _require(len(inv_by_key) == len(inventory), f"duplicate inventory site key: {pdb}/{ccd}")
    allowed = list(pair[f"{side}_site_keys"])
    _require(len(allowed) == int(pair[f"{side}_site_count"]), f"site count mismatch: {pair['pair_id']} {side}")
    _require(len(set(allowed)) == len(allowed), f"duplicate pair site key: {pair['pair_id']} {side}")
    _require(set(allowed) <= set(inv_by_key), f"pair site key absent from inventory: {pair['pair_id']} {side}")
    for key in allowed:
        _require(inv_by_key[key]["site_key"] == key, f"inventory key mismatch: {key}")
    ann_ids = list(pair[f"{side}_structural_annotation_site_ids"])
    _require(len(ann_ids) == int(pair[f"{side}_annotation_count"]), f"annotation count mismatch: {pair['pair_id']} {side}")
    if ann_ids:
        ann_set = set(ann_ids)
        selected = [
            key
            for key in allowed
            if set(inv_by_key[key].get("annotation_site_ids", [])) & ann_set
        ]
    else:
        selected = list(allowed)
    _require(bool(selected), f"no selected sites for {pair['pair_id']} {side}")
    return selected


def recompute_new17_from_raw(prer: Mapping[str, Any], position_rows: Sequence[Mapping[str, str]], pair_rows: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    roster = prer["panel_roster"]
    _require(len(roster) == 17, "roster must have 17")
    roster_by_pair = {str(p["pair_id"]): p for p in roster}
    _require(len(roster_by_pair) == 17, "duplicate roster pair_id")
    pair_by_id = {row["pair_id"]: row for row in pair_rows}
    _require(len(pair_by_id) == 17 and set(pair_by_id) == set(roster_by_pair), "pair_results IDs mismatch roster")
    _require(len(position_rows) == 96, f"position rows {len(position_rows)} != 96")
    position_by_id: dict[str, dict[str, Any]] = {}
    expected_positions_by_pair: dict[str, list[dict[str, Any]]] = defaultdict(list)
    selected_sites_by_pair: dict[str, dict[str, list[str]]] = {}
    for pair_id in sorted(roster_by_pair):
        pair = roster_by_pair[pair_id]
        query_sites = _selected_site_keys(prer, pair, "query")
        ref_sites = _selected_site_keys(prer, pair, "reference")
        selected_sites_by_pair[pair_id] = {"query": query_sites, "reference": ref_sites}
    for row in position_rows:
        pair_id = row["pair_id"]
        _require(pair_id in roster_by_pair, f"position row unknown pair: {pair_id}")
        pair = roster_by_pair[pair_id]
        pos_id = row["pair_position_id"]
        _require(pos_id not in position_by_id, f"duplicate position row id: {pos_id}")
        _require(pos_id.startswith(pair_id + ":Q"), f"invalid pair_position_id: {pos_id}")
        m = pos_id[len(pair_id) + 2 :]
        pieces = m.split("xR")
        _require(len(pieces) == 2 and pieces[0].isdigit() and pieces[1].isdigit(), f"invalid pair_position_id: {pos_id}")
        q_idx = int(pieces[0])
        r_idx = int(pieces[1])
        query_keys = list(pair["query_site_keys"])
        ref_keys = list(pair["reference_site_keys"])
        _require(1 <= q_idx <= len(query_keys) and 1 <= r_idx <= len(ref_keys), f"site index out of range: {pos_id}")
        _require(row["query_site_key"] == query_keys[q_idx - 1], f"query site key mismatch: {pos_id}")
        _require(row["reference_site_key"] == ref_keys[r_idx - 1], f"reference site key mismatch: {pos_id}")
        _require(row["query_pdb"] == str(pair["query_pdb"]) and row["reference_pdb"] == str(pair["reference_pdb"]), f"position pair PDB mismatch: {pos_id}")
        _require(row["query_target_ligand_ccd"] == str(pair["query_target_ligand_ccd"]), f"query CCD mismatch: {pos_id}")
        _require(row["reference_target_ligand_ccd"] == str(pair["reference_target_ligand_ccd"]), f"reference CCD mismatch: {pos_id}")
        selected_q = query_keys[q_idx - 1] in selected_sites_by_pair[pair_id]["query"]
        selected_r = ref_keys[r_idx - 1] in selected_sites_by_pair[pair_id]["reference"]
        selected = selected_q and selected_r
        expected_scope = "primary_selection" if selected else "candidate_sensitivity"
        _require(row["site_scope"] == expected_scope, f"site_scope mismatch: {pos_id}")
        _require(_strict_bool(row["selected_for_primary"], f"{pos_id}.selected_for_primary") is selected, f"selected_for_primary mismatch: {pos_id}")
        n_resolved = _strict_int(row["n_resolved_ca_pairs"], f"{pos_id}.n_resolved_ca_pairs") if row["n_resolved_ca_pairs"].strip() else None
        alignment_fraction = _optional_float(row["alignment_fraction_resolved"])
        ca_rmsd = _optional_float(row["ca_rmsd_angstrom"])
        within_5 = _optional_float(row["fraction_ca_within_5A"])
        overlap = _optional_float(row["primary_pocket_overlap"])
        observed_call, structurally_supported = _classify_position_metrics(
            n_resolved, alignment_fraction, ca_rmsd, within_5, overlap
        )
        _require(row["position_observed_call"] == observed_call, f"position observed call mismatch: {pos_id}: {row['position_observed_call']} != {observed_call}")
        _require(row["position_primary_call"] == observed_call, f"position primary call mismatch: {pos_id}")
        raw_supported = row["domain_structurally_supported"].strip()
        if structurally_supported is None:
            _require(raw_supported in {"", "False", "None"}, f"NO_DOMAIN structural flag mismatch: {pos_id}")
        else:
            _require(
                raw_supported != "" and _strict_bool(raw_supported, f"{pos_id}.domain_structurally_supported") is structurally_supported,
                f"position structural flag mismatch: {pos_id}",
            )
        q_contacts = _strict_int(row["query_contact_count"], f"{pos_id}.query_contact_count")
        r_contacts = _strict_int(row["reference_contact_count"], f"{pos_id}.reference_contact_count")
        _require(q_contacts >= 0 and r_contacts >= 0, f"negative contact counts: {pos_id}")
        recomputed = {
            "panel_id": row["panel_id"],
            "pair_id": pair_id,
            "pair_position_id": pos_id,
            "query_site_key": row["query_site_key"],
            "reference_site_key": row["reference_site_key"],
            "query_pdb": row["query_pdb"],
            "reference_pdb": row["reference_pdb"],
            "query_target_ligand_ccd": row["query_target_ligand_ccd"],
            "reference_target_ligand_ccd": row["reference_target_ligand_ccd"],
            "site_scope": expected_scope,
            "selected_for_primary": selected,
            "position_observed_call": observed_call,
            "position_primary_call": observed_call,
            "domain_structurally_supported": structurally_supported,
            "n_resolved_ca_pairs": n_resolved,
            "alignment_fraction_resolved": alignment_fraction,
            "ca_rmsd_angstrom": ca_rmsd,
            "fraction_ca_within_5A": within_5,
            "primary_pocket_overlap": overlap,
            "query_contact_count": q_contacts,
            "reference_contact_count": r_contacts,
            "query_contact_residues": row["query_contact_residues"],
            "reference_contact_residues": row["reference_contact_residues"],
            "pair_observed_call_source": row["pair_observed_call"],
            "gate_pass_source": row["gate_pass"],
            "source_row_sha256": sha256_bytes(canonical_json(row).encode("utf-8")),
        }
        position_by_id[pos_id] = recomputed
        expected_positions_by_pair[pair_id].append(recomputed)
    _require(len(position_by_id) == 96, "position row count != 96")
    recomputed_pairs: dict[str, dict[str, Any]] = {}
    for pair_id in sorted(roster_by_pair):
        pair = roster_by_pair[pair_id]
        raw_pair = pair_by_id[pair_id]
        expected_total = int(pair["query_site_count"]) * int(pair["reference_site_count"])
        pair_positions = expected_positions_by_pair[pair_id]
        _require(len(pair_positions) == expected_total, f"pair combo count mismatch: {pair_id}")
        selected_rows = [r for r in pair_positions if r["selected_for_primary"]]
        _require(bool(selected_rows), f"pair has no selected rows: {pair_id}")
        calls = [r["position_observed_call"] for r in selected_rows]
        unique_calls = set(calls)
        if len(unique_calls) == 1:
            observed_label = calls[0]
        else:
            observed_label = UNKNOWN
        observed_call = UNRESOLVED if observed_label == UNKNOWN else observed_label
        if observed_label == UNKNOWN:
            observed_status = UNKNOWN
        elif selected_sites_by_pair[pair_id]["query"] != list(pair["query_site_keys"]) or selected_sites_by_pair[pair_id]["reference"] != list(pair["reference_site_keys"]):
            observed_status = "OK_ANNOTATED_UNIQUE" if len(selected_rows) == 1 else "OK_MULTI_POSITION_STABLE"
        elif expected_total == 1:
            observed_status = "OK_UNIQUE_POSITION"
        else:
            observed_status = "OK_MULTI_POSITION_STABLE"
        expected_call = str(pair["expected_primary_call"])
        success_rule = str(pair["success_rule_id"])
        if success_rule == "multiposition_positive_support":
            gate_rule = "multiposition: all evaluated, selected nonempty, >=1 SUPPORTED, and (all SUPPORTED or label UNKNOWN)"
            gate_pass = (
                len(pair_positions) == expected_total
                and bool(selected_rows)
                and SUPPORTED in calls
                and (all(c == SUPPORTED for c in calls) or observed_label == UNKNOWN)
            )
        elif success_rule == "exact_expected_call":
            gate_rule = f"observed_primary_label == {expected_call}"
            gate_pass = observed_label == expected_call
        else:
            raise AuditError(f"unknown success rule: {success_rule}")
        expected_match = observed_label == expected_call
        for row in pair_positions:
            _require(row["pair_observed_call_source"] == observed_call, f"position row pair_observed_call mismatch: {row['pair_position_id']}")
            _require(_strict_bool(row["gate_pass_source"], "row gate_pass") is gate_pass, f"position row gate_pass mismatch: {row['pair_position_id']}")
        for field in [
            "panel_id",
            "pair_id",
            "group",
            "pair_type",
            "query_pdb",
            "reference_pdb",
            "query_chain",
            "reference_chain",
            "query_sequence_id",
            "reference_sequence_id",
            "query_sequence_length",
            "reference_sequence_length",
            "query_target_ligand_ccd",
            "reference_target_ligand_ccd",
            "query_site_count",
            "reference_site_count",
            "expected_primary_call",
            "success_rule_id",
        ]:
            _require(
                field in raw_pair and raw_pair[field] == str(pair.get(field)),
                f"pair row field differs from roster: {pair_id}.{field}",
            )
        _require(int(raw_pair["site_combinations_total"]) == expected_total, f"site_combinations_total mismatch: {pair_id}")
        _require(int(raw_pair["site_combinations_evaluated"]) == expected_total, f"site_combinations_evaluated mismatch: {pair_id}")
        _require(int(raw_pair["selected_site_combination_count"]) == len(selected_rows), f"selected count mismatch: {pair_id}")
        raw_selected_calls = json.loads(raw_pair["selected_site_calls"])
        _require(raw_selected_calls == calls, f"selected_site_calls mismatch: {pair_id}")
        _require(raw_pair["observed_primary_label"] == observed_label, f"observed_primary_label mismatch: {pair_id}")
        _require(raw_pair["observed_call"] == observed_call, f"observed_call mismatch: {pair_id}")
        _require(raw_pair["observed_status"] == observed_status, f"observed_status mismatch: {pair_id}")
        _require(_strict_bool(raw_pair["gate_pass"], f"{pair_id}.gate_pass") is gate_pass, f"pair gate_pass mismatch: {pair_id}")
        q_max = max(r["query_contact_count"] for r in selected_rows)
        r_max = max(r["reference_contact_count"] for r in selected_rows)
        _require(int(raw_pair["selected_max_query_contacts"]) == q_max, f"q max contacts mismatch: {pair_id}")
        _require(int(raw_pair["selected_max_reference_contacts"]) == r_max, f"r max contacts mismatch: {pair_id}")
        q_res = " || ".join(sorted({r["query_contact_residues"] for r in selected_rows}))
        r_res = " || ".join(sorted({r["reference_contact_residues"] for r in selected_rows}))
        _require(raw_pair["selected_query_contact_residues"] == q_res, f"q contact residues mismatch: {pair_id}")
        _require(raw_pair["selected_reference_contact_residues"] == r_res, f"r contact residues mismatch: {pair_id}")
        overlaps = [r["primary_pocket_overlap"] for r in selected_rows if r["primary_pocket_overlap"] is not None]
        raw_overlaps = json.loads(raw_pair["selected_pocket_overlaps"])
        _require(len(raw_overlaps) == len(overlaps), f"overlap list length mismatch: {pair_id}")
        for a, b in zip(raw_overlaps, overlaps):
            _require(abs(float(a) - float(b)) <= 1e-12, f"overlap value mismatch: {pair_id}")
        rmsds = [r for r in selected_rows if r["ca_rmsd_angstrom"] is not None]
        if rmsds:
            min_row = min(rmsds, key=lambda r: float(r["ca_rmsd_angstrom"]))
            raw_min = raw_pair["selected_ca_rmsd_min"]
            _require(raw_min != "", f"missing selected_ca_rmsd_min: {pair_id}")
            _require(abs(float(raw_min) - float(min_row["ca_rmsd_angstrom"])) <= 1e-12, f"ca_rmsd_min mismatch: {pair_id}")
        else:
            _require(raw_pair["selected_ca_rmsd_min"].strip() == "", f"unexpected ca_rmsd_min: {pair_id}")
        domain_hit = observed_label in {SUPPORTED, PARTIAL, ALIGNED_NO_POCKET, INDETERMINATE, WEAK} or any(
            r["position_observed_call"] != NO_DOMAIN for r in selected_rows
        )
        domain_hit = any(r["position_observed_call"] != NO_DOMAIN for r in selected_rows)
        _require(_strict_bool(raw_pair["domain_hit"], f"{pair_id}.domain_hit") is domain_hit, f"domain_hit mismatch: {pair_id}")
        gid = pair["global_panel_alignment_identity"]
        _require(int(gid["max_len"]) >= int(gid["min_len"]) > 0, f"invalid global identity lengths: {pair_id}")
        _require(0.0 <= float(gid["identity_fraction"]) <= 1.0, f"invalid global identity fraction: {pair_id}")
        raw_fident = raw_pair["alignment_fident"].strip()
        raw_alnlen = raw_pair["alignment_alnlen"].strip()
        _require(bool(raw_fident) == bool(raw_alnlen), f"pair alignment completeness mismatch: {pair_id}")
        _require(
            gid["global_pairwise_rejection_threshold_0_30"] is bool(raw_fident),
            f"global alignment threshold flag mismatch: {pair_id}",
        )
        if raw_fident:
            _require(0.0 <= float(raw_fident) <= 1.0, f"invalid alignment_fident: {pair_id}")
            _require(int(raw_alnlen) > 0, f"invalid alignment_alnlen: {pair_id}")
        recomputed_pairs[pair_id] = {
            "panel_id": raw_pair["panel_id"],
            "pair_id": pair_id,
            "group": raw_pair["group"],
            "pair_type": raw_pair["pair_type"],
            "query_pdb": raw_pair["query_pdb"],
            "reference_pdb": raw_pair["reference_pdb"],
            "query_target_ligand_ccd": raw_pair["query_target_ligand_ccd"],
            "reference_target_ligand_ccd": raw_pair["reference_target_ligand_ccd"],
            "expected_primary_call": expected_call,
            "success_rule_id": success_rule,
            "observed_primary_label": observed_label,
            "observed_call": observed_call,
            "observed_status": observed_status,
            "expected_match": expected_match,
            "gate_pass": gate_pass,
            "gate_rule": gate_rule,
            "selected_site_calls": calls,
            "selected_site_combination_count": len(selected_rows),
            "site_combinations_total": expected_total,
            "selected_position_ids": [r["pair_position_id"] for r in selected_rows],
            "alignment_fident": raw_pair["alignment_fident"],
            "alignment_alnlen": int(raw_pair["alignment_alnlen"]) if raw_pair["alignment_alnlen"].strip() else None,
            "selected_ca_rmsd_min": raw_pair["selected_ca_rmsd_min"],
            "unresolved_reason": raw_pair.get("unresolved_reason", ""),
            "source_row_sha256": sha256_bytes(canonical_json(raw_pair).encode("utf-8")),
        }
    failures = sorted(pid for pid, p in recomputed_pairs.items() if not p["gate_pass"])
    expected_matches = sum(1 for p in recomputed_pairs.values() if p["expected_match"])
    _require(failures == ["A_01", "A_02", "N_03", "S_03"], f"new17 failure set mismatch: {failures}")
    _require(expected_matches == 12, f"expected_match count {expected_matches} != 12")
    return {
        "pairs": recomputed_pairs,
        "positions": {pid: position_by_id[pid] for pid in sorted(position_by_id)},
        "position_rows": [position_by_id[pid] for pid in sorted(position_by_id)],
        "summary": {
            "pairs": 17,
            "pass_pairs": 17 - len(failures),
            "fail_pairs": len(failures),
            "failure_ids": failures,
            "positions": 96,
            "selected_positions": sum(1 for p in position_by_id.values() if p["selected_for_primary"]),
            "expected_match_count": expected_matches,
            "observed_call_counts": dict(sorted(Counter(p["observed_call"] for p in recomputed_pairs.values()).items())),
            "observed_primary_label_counts": dict(sorted(Counter(p["observed_primary_label"] for p in recomputed_pairs.values()).items())),
            "expected_primary_call_counts": dict(sorted(Counter(p["expected_primary_call"] for p in recomputed_pairs.values()).items())),
        },
    }


# ---------------------------------------------------------------------------
# Legacy 31-pair ledger integration with composite (panel_id, pair_id) keys

NEW17_PANEL_ID = "stage2_5_4_w2_independent_multiposition_v1"
OLD_PANEL_IDS = ["stage2_5_old13", "stage2_5_1_new9", "stage2_5_2_fresh9"]
ALL_PANEL_IDS = [*OLD_PANEL_IDS, NEW17_PANEL_ID]
EXPECTED_PANEL_COUNTS = {
    "stage2_5_old13": 13,
    "stage2_5_1_new9": 9,
    "stage2_5_2_fresh9": 9,
    NEW17_PANEL_ID: 17,
}
EXPECTED_OLD31_FAILURES = ["N_10", "N_15", "P_02", "P_03"]
EXPECTED_NEW17_FAILURES = ["A_01", "A_02", "N_03", "S_03"]
EXPECTED_OLD31_FAILURE_KEYS = [
    "stage2_5_old13::P_02",
    "stage2_5_2_fresh9::N_15",
    "stage2_5_1_new9::N_10",
    "stage2_5_old13::P_03",
]
EXPECTED_NEW17_FAILURE_KEYS = [f"{NEW17_PANEL_ID}::{pid}" for pid in EXPECTED_NEW17_FAILURES]
EXPECTED_COMBINED_FAILURE_KEYS = sorted(EXPECTED_OLD31_FAILURE_KEYS + EXPECTED_NEW17_FAILURE_KEYS)
LEDGER_COLUMNS = [
    "control_uid", "panel_id", "pair_id", "panel_kind", "group", "pair_type",
    "query_pdb", "reference_pdb", "query_chain", "reference_chain",
    "expected_primary_call", "observed_call_recomputed", "observed_position_call",
    "observed_primary_label", "observed_status", "expected_match_recomputed",
    "gate_pass_recomputed", "gate_rule_recomputed", "failure_class",
    "source_commit", "source_pre_registration_sha256", "source_results_sha256",
    "source_row_sha256", "n_resolved_ca_pairs", "alignment_fraction_resolved",
    "ca_rmsd_angstrom", "fraction_within_5A", "primary_pocket_overlap",
    "query_contact_residues", "reference_contact_residues",
    "domain_structurally_supported", "selected_position_count",
    "site_combinations_total", "selected_position_ids", "recompute_method",
    "frozen_baseline_preserved",
]


def _import_legacy_verifier() -> Any:
    return _import_module(MODULE_DIR / "step11_stage2_5_3_w3_audit.py", "stage255_legacy_w3_verifier")


def _import_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    _require(spec is not None and spec.loader is not None, f"cannot import {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def verify_old31_from_legacy() -> dict[str, Any]:
    legacy = _import_legacy_verifier()
    snapshot = legacy.load_panel_snapshot()
    manifest = legacy.verify_manifest(snapshot)
    panel_audit = legacy.verify_panels(snapshot)
    rows = list(panel_audit["ledger_export"])
    _require(len(rows) == 31, f"legacy ledger row count {len(rows)} != 31")
    keys = [(r["panel_id"], r["pair_id"]) for r in rows]
    _require(len(set(keys)) == 31, "legacy ledger composite key duplicate")
    counts = Counter(r["panel_id"] for r in rows)
    _require(dict(counts) == {pid: EXPECTED_PANEL_COUNTS[pid] for pid in OLD_PANEL_IDS}, f"legacy panel counts mismatch: {counts}")
    failures = sorted(r["pair_id"] for r in rows if not r["gate_pass_recomputed"])
    _require(failures == EXPECTED_OLD31_FAILURES, f"legacy failure set mismatch: {failures}")
    passes = sum(1 for r in rows if r["gate_pass_recomputed"])
    _require(passes == 27, f"legacy pass count {passes} != 27")
    expected_commit_by_panel = {
        "stage2_5_old13": PINS["w2_old13_commit"],
        "stage2_5_1_new9": PINS["w2_followup_commit"],
        "stage2_5_2_fresh9": PINS["w2_fresh9_commit"],
    }
    for row in rows:
        _require(row["control_uid"] == f"{row['panel_id']}::{row['pair_id']}", f"legacy control_uid mismatch: {row['pair_id']}")
        _require(row["source_commit"] == expected_commit_by_panel[row["panel_id"]], f"legacy source commit mismatch: {row['pair_id']}")
        _require(
            row["failure_class"] == ("ACTUAL_CONTROL_FAILURE" if not row["gate_pass_recomputed"] else "NONE"),
            f"legacy failure_class mismatch: {row['pair_id']}",
        )
    return {
        "legacy_manifest_file_count": len(manifest.get("files", {})) if isinstance(manifest, dict) else manifest,
        "legacy_rows": rows,
        "legacy_columns": list(panel_audit["ledger_columns"]),
        "summary": {
            "pairs": 31,
            "pass_pairs": 27,
            "fail_pairs": 4,
            "failure_ids": failures,
            "failure_composite_keys": sorted(f"{r['panel_id']}::{r['pair_id']}" for r in rows if not r["gate_pass_recomputed"]),
            "group_counts": dict(sorted(Counter(r["group"] for r in rows).items())),
            "panel_counts": dict(counts),
            "source_commits": expected_commit_by_panel,
            "failure_details": [
                {
                    "panel_id": r["panel_id"],
                    "pair_id": r["pair_id"],
                    "expected_primary_call": r["expected_primary_call"],
                    "observed_call_recomputed": r["observed_call_recomputed"],
                    "failure_class": r["failure_class"],
                }
                for r in sorted(rows, key=lambda x: (x["panel_id"], x["pair_id"]))
                if not r["gate_pass_recomputed"]
            ],
        },
    }


def build_new17_ledger_rows(prer: Mapping[str, Any], raw_recompute: Mapping[str, Any], snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    pair_rows = {row["pair_id"]: row for row in parse_tsv(snapshot["files"]["pair_results.tsv"], "pair_results.tsv")[1]}
    rows: list[dict[str, Any]] = []
    for pair_id in sorted(raw_recompute["pairs"]):
        pair = raw_recompute["pairs"][pair_id]
        raw = pair_rows[pair_id]
        failure_class = "ACTUAL_CONTROL_FAILURE" if not pair["gate_pass"] else "NONE"
        rows.append({
            "control_uid": f"{NEW17_PANEL_ID}::{pair_id}",
            "panel_id": NEW17_PANEL_ID,
            "pair_id": pair_id,
            "panel_kind": "new17_independent_control_panel",
            "group": raw["group"],
            "pair_type": raw["pair_type"],
            "query_pdb": raw["query_pdb"],
            "reference_pdb": raw["reference_pdb"],
            "query_chain": raw["query_chain"],
            "reference_chain": raw["reference_chain"],
            "expected_primary_call": pair["expected_primary_call"],
            "observed_call_recomputed": pair["observed_primary_label"],
            "observed_position_call": pair["observed_call"],
            "observed_primary_label": pair["observed_primary_label"],
            "observed_status": pair["observed_status"],
            "expected_match_recomputed": pair["expected_match"],
            "gate_pass_recomputed": pair["gate_pass"],
            "gate_rule_recomputed": pair["gate_rule"],
            "failure_class": failure_class,
            "source_commit": PINS["w2_new17_submission_commit"],
            "source_pre_registration_sha256": W2_NEW17_FILES["pre_registration.json"],
            "source_results_sha256": W2_NEW17_FILES["pair_results.tsv"],
            "source_row_sha256": pair["source_row_sha256"],
            "n_resolved_ca_pairs": "",
            "alignment_fraction_resolved": "",
            "ca_rmsd_angstrom": pair.get("selected_ca_rmsd_min", ""),
            "fraction_within_5A": "",
            "primary_pocket_overlap": "",
            "query_contact_residues": raw.get("selected_query_contact_residues", ""),
            "reference_contact_residues": raw.get("selected_reference_contact_residues", ""),
            "domain_structurally_supported": "",
            "selected_position_count": pair["selected_site_combination_count"],
            "site_combinations_total": pair["site_combinations_total"],
            "selected_position_ids": " || ".join(pair["selected_position_ids"]),
            "recompute_method": "independent_position_and_pair_raw_recomputation",
            "frozen_baseline_preserved": raw.get("frozen_baseline_preserved", "True"),
        })
    _require(len(rows) == 17, f"new17 ledger row count {len(rows)} != 17")
    return rows


def _old31_to_unified(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "control_uid": row["control_uid"],
        "panel_id": row["panel_id"],
        "pair_id": row["pair_id"],
        "panel_kind": "legacy_three_panel_control",
        "group": row["group"],
        "pair_type": row.get("pair_type", row["group"]),
        "query_pdb": row["query_pdb"],
        "reference_pdb": row["reference_pdb"],
        "query_chain": row.get("query_chain", ""),
        "reference_chain": row.get("reference_chain", ""),
        "expected_primary_call": row["expected_primary_call"],
        "observed_call_recomputed": row["observed_call_recomputed"],
        "observed_position_call": row["observed_call_recomputed"],
        "observed_primary_label": row["observed_call_recomputed"],
        "observed_status": "LEGACY_PAIR_LEVEL",
        "expected_match_recomputed": row["expected_match_recomputed"],
        "gate_pass_recomputed": row["gate_pass_recomputed"],
        "gate_rule_recomputed": row["gate_rule_recomputed"],
        "failure_class": row["failure_class"],
        "source_commit": row["source_commit"],
        "source_pre_registration_sha256": row["source_pre_registration_sha256"],
        "source_results_sha256": row["source_results_sha256"],
        "source_row_sha256": row["source_row_sha256"],
        "n_resolved_ca_pairs": row.get("n_resolved_ca_pairs", ""),
        "alignment_fraction_resolved": row.get("alignment_fraction_resolved", ""),
        "ca_rmsd_angstrom": row.get("ca_rmsd_angstrom", ""),
        "fraction_within_5A": row.get("fraction_within_5A", ""),
        "primary_pocket_overlap": row.get("primary_pocket_overlap", ""),
        "query_contact_residues": row.get("query_contact_residues", ""),
        "reference_contact_residues": row.get("reference_contact_residues", ""),
        "domain_structurally_supported": row.get("domain_structurally_supported", ""),
        "selected_position_count": "",
        "site_combinations_total": "",
        "selected_position_ids": "",
        "recompute_method": "frozen_legacy_raw_verify_panels_recomputation",
        "frozen_baseline_preserved": "True",
    }


def build_unified_dataset() -> dict[str, Any]:
    snapshot = load_w2_snapshot()
    prereg = json.loads(snapshot["files"]["pre_registration.json"])
    manifest_info = verify_w2_manifest(snapshot, prereg)
    candidate = verify_candidate_raw_data(prereg)
    reference_info = verify_reference_and_prior_alt(prereg, candidate)
    old31_raw = verify_old31_raw_sequences(prereg, candidate)
    overlap_info = verify_overlap_inventories(prereg, candidate)
    _, position_rows = parse_tsv(snapshot["files"]["position_results.tsv"], "position_results.tsv")
    _, pair_rows = parse_tsv(snapshot["files"]["pair_results.tsv"], "pair_results.tsv")
    new_recompute = recompute_new17_from_raw(prereg, position_rows, pair_rows)
    old_info = verify_old31_from_legacy()
    old_rows = [_old31_to_unified(r) for r in old_info["legacy_rows"]]
    new_rows = build_new17_ledger_rows(prereg, new_recompute, snapshot)
    all_rows = sorted([*old_rows, *new_rows], key=lambda r: (ALL_PANEL_IDS.index(r["panel_id"]), r["pair_id"]))
    _require(len(all_rows) == 48, f"combined ledger row count {len(all_rows)} != 48")
    composite_keys = [(r["panel_id"], r["pair_id"]) for r in all_rows]
    _require(len(set(composite_keys)) == 48, "duplicate composite (panel_id, pair_id) in unified ledger")
    _require(len(set(r["control_uid"] for r in all_rows)) == 48, "duplicate control_uid in unified ledger")
    panel_counts = dict(Counter(r["panel_id"] for r in all_rows))
    _require(panel_counts == EXPECTED_PANEL_COUNTS, f"panel counts mismatch: {panel_counts}")
    fails = sorted(r["control_uid"] for r in all_rows if not r["gate_pass_recomputed"])
    _require(fails == EXPECTED_COMBINED_FAILURE_KEYS, f"combined failures mismatch: {fails}")
    pass_count = sum(1 for r in all_rows if r["gate_pass_recomputed"])
    _require(pass_count == 40, f"combined pass count {pass_count} != 40")
    _require(len(fails) == 8, f"combined fail count {len(fails)} != 8")
    expected_match_count = sum(1 for r in all_rows if r["expected_match_recomputed"])
    _require(expected_match_count == 39, f"combined expected_match_count {expected_match_count} != 39")
    old_fail_rows = [r for r in all_rows if r["panel_kind"] == "legacy_three_panel_control" and not r["gate_pass_recomputed"]]
    new_fail_rows = [r for r in all_rows if r["panel_id"] == NEW17_PANEL_ID and not r["gate_pass_recomputed"]]
    _require(len(old_fail_rows) == 4 and len(new_fail_rows) == 4, "old/new failure split mismatch")
    _require(sorted(r["pair_id"] for r in old_fail_rows) == EXPECTED_OLD31_FAILURES, "old31 failure IDs altered")
    _require([r["pair_id"] for r in new_fail_rows] == EXPECTED_NEW17_FAILURES, "new17 failure IDs altered")
    position_ledger_rows = []
    for row in sorted(new_recompute["position_rows"], key=lambda r: r["pair_position_id"]):
        enriched = dict(row)
        enriched["panel_id"] = NEW17_PANEL_ID
        enriched["recompute_method"] = "independent_position_metric_recomputation"
        position_ledger_rows.append(enriched)
    _require(len(position_ledger_rows) == 96, "position ledger must have 96 rows")
    position_columns = sorted({key for row in position_ledger_rows for key in row})
    ledger_canonical_sha = canonical_sha256(all_rows)
    position_canonical_sha = canonical_sha256(position_ledger_rows)
    legacy = _import_legacy_verifier()
    invariants = legacy.verify_w3_invariants()
    _require(invariants.get("verified") is True and invariants.get("official_K_preserved") == 101, "W3 invariant verification failed")
    _require(invariants.get("four_hp7_unknown_preserved") is True, "4HP7 unknown invariant failed")
    new_summary = new_recompute["summary"]
    new_gate_failures = sorted(new_summary["failure_ids"])
    _require(new_gate_failures == EXPECTED_NEW17_FAILURES, "new17 gate failure mismatch")
    expected_mismatch_ids = sorted(pid for pid, p in new_recompute["pairs"].items() if not p["expected_match"])
    _require(expected_mismatch_ids == ["A_01", "A_02", "N_03", "P_05", "S_03"], f"new17 expected mismatch IDs altered: {expected_mismatch_ids}")
    panels = {}
    for pid in ALL_PANEL_IDS:
        panel_rows = [r for r in all_rows if r["panel_id"] == pid]
        p_fail = sorted(r["pair_id"] for r in panel_rows if not r["gate_pass_recomputed"])
        panels[pid] = {
            "panel_id": pid,
            "panel_kind": panel_rows[0]["panel_kind"],
            "total_pairs": len(panel_rows),
            "pass_pairs": len(panel_rows) - len(p_fail),
            "fail_pairs": len(p_fail),
            "failure_ids": p_fail,
            "failure_composite_keys": sorted(f"{pid}::{x}" for x in p_fail),
            "panel_gate_pass": len(p_fail) == 0,
            "synthetic_fixture": False,
        }
    source_commits = {
        **old_info["summary"]["source_commits"],
        "w2_new17_preregistration": PINS["w2_new17_preregistration_commit"],
        "w2_new17_submission": PINS["w2_new17_submission_commit"],
    }
    panel_hashes = {}
    for pid in OLD_PANEL_IDS:
        key = {"stage2_5_old13": "old13", "stage2_5_1_new9": "new9", "stage2_5_2_fresh9": "fresh9"}[pid]
        commit, path = W2_ORIGINAL_FILES[key]
        raw_bytes = git_blob(DEFAULT_W2_REPO, commit, path)
        sample = next(r for r in old_info["legacy_rows"] if r["panel_id"] == pid)
        panel_hashes[pid] = {
            "commit": commit,
            "source_results_path": path,
            "source_results_sha256": sha256_bytes(raw_bytes),
            "pre_registration_sha256": sample["source_pre_registration_sha256"],
            "panel_ledger_row_sha256": canonical_sha256(sorted((r["source_row_sha256"] for r in old_info["legacy_rows"] if r["panel_id"] == pid))),
        }
    panel_hashes[NEW17_PANEL_ID] = {
        "commit": PINS["w2_new17_submission_commit"],
        "pre_registration_commit": PINS["w2_new17_preregistration_commit"],
        "pre_registration_sha256": W2_NEW17_FILES["pre_registration.json"],
        "source_results_path": W2_NEW17_BASE + "pair_results.tsv",
        "source_results_sha256": W2_NEW17_FILES["pair_results.tsv"],
        "position_results_sha256": W2_NEW17_FILES["position_results.tsv"],
        "manifest_sha256": W2_NEW17_FILES["sha256_manifest.json"],
        "protocol_sha256": W2_NEW17_FILES["SELECTION_PROTOCOL.ko.md"],
        "panel_ledger_row_sha256": canonical_sha256(sorted(r["source_row_sha256"] for r in new_rows)),
    }
    target_ids_bytes = OLD31_CORRECTED_TSV.read_bytes()
    _, target_rows = parse_tsv(target_ids_bytes, "early_candidates_293_corrected.tsv")
    target_ids = sorted({row["pdb_id"].upper() for row in target_rows})
    _require(len(target_ids) == 293 and "4HP7" not in target_ids, "293 target roster invariant failed")
    dataset: dict[str, Any] = {
        "schema_id": "betelgeuze.step11_stage2_5_5.w3.unified_48_pair_dataset/1.0.0",
        "panel_id": "stage2_5_5_unified_48_pair_control_ledger",
        "synthetic_fixture": False,
        "protocol_version": "stage2_5_5.W3.review_only_non_sealing",
        "protocol_sha256": canonical_sha256({
            "old_w2_protocols": [panel_hashes[p]["source_results_sha256"] for p in OLD_PANEL_IDS],
            "new_w2_protocol": W2_NEW17_FILES["SELECTION_PROTOCOL.ko.md"],
            "composite_key_fields": ["panel_id", "pair_id"],
        }),
        "target_set_sha256": canonical_sha256(target_ids),
        "target_count": 293,
        "composite_key_fields": ["panel_id", "pair_id"],
        "panel_ids": list(ALL_PANEL_IDS),
        "panels": panels,
        "source_commits": source_commits,
        "panel_hashes": panel_hashes,
        "ledger_rows_count": 48,
        "ledger_columns": LEDGER_COLUMNS,
        "ledger_export": all_rows,
        "ledger_canonical_sha256": ledger_canonical_sha,
        "position_ledger_rows_count": 96,
        "position_ledger_columns": position_columns,
        "position_ledger_export": position_ledger_rows,
        "position_ledger_canonical_sha256": position_canonical_sha,
        "position_selected_count": new_summary["selected_positions"],
        "position_total_count": new_summary["positions"],
        "failure_ids": sorted({r["pair_id"] for r in all_rows if not r["gate_pass_recomputed"]}),
        "failure_composite_keys": fails,
        "old31_summary": old_info["summary"],
        "new17_summary": {
            **new_summary,
            "expected_mismatch_ids": expected_mismatch_ids,
            "gate_pass_but_expected_mismatch_ids": ["P_05"],
            "p_05_special_note": "P_05 observed UNRESOLVED_DATA / label UNKNOWN_AMBIGUOUS_LIGAND_POSITION; gate true by frozen multi-position support rule; preserved without modification.",
        },
        "combined_summary": {
            "total_pairs": 48,
            "pass_pairs": pass_count,
            "fail_pairs": len(fails),
            "expected_match_count": expected_match_count,
            "failure_pair_ids": sorted({r["pair_id"] for r in all_rows if not r["gate_pass_recomputed"]}),
            "failure_composite_keys": fails,
            "old31_failure_ids": EXPECTED_OLD31_FAILURES,
            "new17_failure_ids": EXPECTED_NEW17_FAILURES,
            "raw_recomputation": True,
            "panel_counts": panel_counts,
        },
        "raw_input_verification": {
            "w2_manifest": manifest_info,
            "candidate_raw": candidate,
            "reference_and_prior_alt": reference_info,
            "old31_raw_sequences": old31_raw,
            "overlap_inventories": overlap_info,
            "old31_legacy_snapshot": {
                "manifest_file_count": old_info["legacy_manifest_file_count"],
                "columns": old_info["legacy_columns"],
            },
        },
        "w3_invariants": {
            "verified": True,
            "official_K_preserved": 101,
            "four_hp7_unknown_preserved": True,
            "prior_files_sha256": invariants["prior_files_sha256"],
            "roster_sha256": invariants["roster_sha256"],
            "counts": invariants["counts"],
            "scenarios": invariants["scenarios"],
        },
        "controls_pass": False,
        "non_sealing_guards": {
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "STAGE2_TRAINING_AUTHORIZED": False,
            "vault_sealed": False,
            "training_allowed": False,
            "inference_allowed": False,
            "docking_allowed": False,
            "sealing_allowed": False,
            "new_criterion_application_authorized": False,
            "official_K": 101,
            "claim_flags": {
                "sealing_allowed": False,
                "training_allowed": False,
                "inference_allowed": False,
                "docking_allowed": False,
                "official_K_change_allowed": False,
            },
        },
        "synthetic_fixture_isolated": True,
        "production_dataset_contains_synthetic_rows": False,
    }
    return {
        "dataset": dataset,
        "snapshot": snapshot,
        "prereg": prereg,
        "manifest_info": manifest_info,
        "raw": {
            "candidate_cifs": {
                pid: {
                    "path": prereg["candidate_cif_files"][pid]["path"],
                    "sha256": prereg["candidate_cif_files"][pid]["sha256"],
                    "bytes": prereg["candidate_cif_files"][pid]["bytes"],
                }
                for pid in sorted(prereg["candidate_cif_files"])
            },
            "candidate_fasta": candidate["candidate_fasta"],
            "reference_fasta": reference_info["prior_reference_fasta"],
            "prior_alt": reference_info["prior_alt"],
            "old31_raw": old31_raw,
            "overlap": overlap_info,
        },
    }


# ---------------------------------------------------------------------------
# Unified four-panel approval verifier + isolated synthetic positive fixture

UNIFIED_DATASET_SCHEMA_ID = "betelgeuze.step11_stage2_5_5.w3.unified_48_pair_dataset/1.0.0"
UNIFIED_SYNTHETIC_DATASET_SCHEMA_ID = "betelgeuze.step11_stage2_5_5.w3.synthetic_positive_48_pair_fixture/1.0.0"
APPROVAL_SCHEMA_ID_48 = "betelgeuze.step11_stage2_5_5.w3.four_panel_central_approval/1.0.0"
ANCHOR_SCHEMA_ID_48 = "betelgeuze.step11_stage2_5_5.w3.four_panel_trusted_anchor/1.0.0"
APPROVAL_SCOPE_KEYS = (
    "allows_g4_unlock",
    "allows_g6_unlock",
    "allows_sealing",
    "allows_training",
    "allows_inference",
    "allows_docking",
    "allows_official_K_change",
    "allows_r41_training",
)
SYNTHETIC_ORIGIN_MARKER = "SYNTHETIC_FIXTURE_TEST_ONLY_NOT_PRODUCTION"
EXPECTED_PRODUCTION_PROTOCOL_VERSION = "stage2_5_5.W3.review_only_non_sealing"
EXPECTED_SYNTHETIC_PROTOCOL_VERSION = "synthetic-test-only-not-operational"
EXPECTED_PRODUCTION_PROTOCOL_SHA256 = (
    "65f943efc75e9cea34d5503f051f779e83dea25bba8f75fee4b49444973691bc"
)
EXPECTED_PRODUCTION_TARGET_SET_SHA256 = (
    "8e7535339912499015823bca307ec9e4184ca56b49c760e33f374e2472cf1d12"
)
EXPECTED_PRODUCTION_SOURCE_COMMITS = {
    "stage2_5_old13": "81cc4916417178b130b46ca5f477165614ab0311",
    "stage2_5_1_new9": "7d2fb5d5c523ad05541b47c8eed2f1055a27a7da",
    "stage2_5_2_fresh9": "75adb14861358ccccf818e8a825c717755914220",
    "w2_new17_preregistration": "596293125b88d5c46addaefa9190f5da27f7fdc7",
    "w2_new17_submission": "efa60c2cb9629246a4b1e3166315144e0d83d77e",
}
EXPECTED_PRODUCTION_PANEL_HASHES = {
    "stage2_5_old13": {
        "commit": "81cc4916417178b130b46ca5f477165614ab0311",
        "source_results_path": "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv",
        "source_results_sha256": "edf250ea4f4a8d9d1b9fdfc9a6ffbbc58cdf8788366896df52ac4ff026851fbd",
        "pre_registration_sha256": "1bb2522cb31b19c8dfcb88a3fd22c00af16019f645a9003442cd77d4418b1824",
        "panel_ledger_row_sha256": "dff0910dc33fc893149f1498f63d4f8bd06af0eaa9dfc05752ba869b09a0bfa3",
    },
    "stage2_5_1_new9": {
        "commit": "7d2fb5d5c523ad05541b47c8eed2f1055a27a7da",
        "source_results_path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv",
        "source_results_sha256": "dc72e483c6bf26d73ff3c76bbc316341b0d054c1eb41a771bf31381717e4c9ff",
        "pre_registration_sha256": "e64afc52ad014388fc36f6aec3d406e924c11466ddb31c4cdf4d2e8ee4ac98d1",
        "panel_ledger_row_sha256": "810e465ebd40077b2e7ec23e868bd690e906911d84e85ce36813cce59a3cc956",
    },
    "stage2_5_2_fresh9": {
        "commit": "75adb14861358ccccf818e8a825c717755914220",
        "source_results_path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv",
        "source_results_sha256": "3543f2fb13b0cf3d3171451599024c2b40857862722154327c12d555eece8ac8",
        "pre_registration_sha256": "b9f900e50c9ded9759907ab344a1679689960975719b6ceea9fb4b11f4ec3460",
        "panel_ledger_row_sha256": "abac5bf0ff58b2002e4d344d51aa6289315d9cf22eb12707900d9e52675ac64e",
    },
    "stage2_5_4_w2_independent_multiposition_v1": {
        "commit": "efa60c2cb9629246a4b1e3166315144e0d83d77e",
        "pre_registration_commit": "596293125b88d5c46addaefa9190f5da27f7fdc7",
        "pre_registration_sha256": "ca1eb9d9f43adf6c1a50a8971eb9d56ac8903fe3f9ee3de7de10bc3c09c3edf2",
        "source_results_path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/pair_results.tsv",
        "source_results_sha256": "d7b869fb55d261fb2ca84e68b0d12f6a9373233a213f7012543a21626e4ccde5",
        "position_results_sha256": "e46964caa3ba056255e4b9265d216ccab248a82941ea02bf19a94edcc7066cdc",
        "manifest_sha256": "11f42ea70d698d8a1620cdae70c0c39699707cecb1be408af271f1bd074f7826",
        "protocol_sha256": "8a5cb22afe6d27ff75095520155796e808cdb2ad05c70a9f72166cf54fc8c102",
        "panel_ledger_row_sha256": "a3c54995676447d666cf36b27b6d2575d3e1cf984a9128fb726bffc34e3b46cf",
    },
}


def _approval_scope_non_sealing() -> dict[str, bool]:
    return {key: False for key in APPROVAL_SCOPE_KEYS}


def _compute_canonical_roster_metadata() -> dict[tuple[str, str], dict[str, Any]]:
    legacy = _import_legacy_verifier()
    snapshot = legacy.load_panel_snapshot()
    panel_audit = legacy.verify_panels(snapshot)
    meta: dict[tuple[str, str], dict[str, Any]] = {}
    for row in panel_audit["ledger_export"]:
        meta[(row["panel_id"], row["pair_id"])] = {
            "panel_kind": "legacy_three_panel_control",
            "query_pdb": row["query_pdb"],
            "reference_pdb": row["reference_pdb"],
            "group": row["group"],
            "expected_primary_call": row["expected_primary_call"],
        }
    w2_snapshot = load_w2_snapshot()
    prereg = json.loads(w2_snapshot["files"]["pre_registration.json"])
    for pair in prereg["panel_roster"]:
        meta[(NEW17_PANEL_ID, pair["pair_id"])] = {
            "panel_kind": "new17_independent_control_panel",
            "query_pdb": pair["query_pdb"],
            "reference_pdb": pair["reference_pdb"],
            "group": pair["group"],
            "expected_primary_call": pair["expected_primary_call"],
        }
    _require(len(meta) == 48, f"canonical roster metadata count {len(meta)} != 48")
    return meta


@functools.lru_cache(maxsize=1)
def _production_reference_digest() -> tuple[str, str, list[str]]:
    built = build_unified_dataset()["dataset"]
    return (
        built["ledger_canonical_sha256"],
        built["position_ledger_canonical_sha256"],
        list(built["failure_composite_keys"]),
    )


def _strict_hex64(value: Any, name: str) -> str:
    text = str(value)
    _require(len(text) == 64 and all(c in "0123456789abcdef" for c in text), f"invalid sha256 digest: {name}")
    return text


def validate_unified_dataset(dataset: Mapping[str, Any]) -> dict[str, Any]:
    _require(isinstance(dataset, Mapping), "dataset must be mapping")
    synthetic = dataset.get("synthetic_fixture")
    _require(isinstance(synthetic, bool), "synthetic_fixture must be bool")
    expected_schema = UNIFIED_SYNTHETIC_DATASET_SCHEMA_ID if synthetic else UNIFIED_DATASET_SCHEMA_ID
    _require(dataset.get("schema_id") == expected_schema, f"dataset schema mismatch: {dataset.get('schema_id')}")
    expected_protocol_version = (
        EXPECTED_SYNTHETIC_PROTOCOL_VERSION if synthetic else EXPECTED_PRODUCTION_PROTOCOL_VERSION
    )
    _require(dataset.get("protocol_version") == expected_protocol_version,
             f"dataset protocol_version mismatch: {dataset.get('protocol_version')}")
    _require(dataset.get("composite_key_fields") == ["panel_id", "pair_id"], "composite key declaration altered")
    _require(dataset.get("panel_ids") == ALL_PANEL_IDS, "panel id order/list altered")
    _require(dataset.get("target_count") == 293, "target count must remain 293")
    _require(isinstance(dataset.get("target_set_sha256"), str) and dataset["target_set_sha256"], "target set hash missing")
    _strict_hex64(dataset.get("protocol_sha256"), "protocol_sha256")
    _require(isinstance(dataset.get("ledger_export"), list), "ledger_export must be list")
    rows = dataset["ledger_export"]
    _require(len(rows) == 48 and int(dataset.get("ledger_rows_count", -1)) == 48, "unified ledger must contain 48 rows")
    _require(all(isinstance(r, Mapping) for r in rows), "ledger rows must be mappings")
    required = set(LEDGER_COLUMNS)
    for idx, row in enumerate(rows):
        missing = required - set(row)
        _require(not missing, f"ledger row {idx} missing columns: {sorted(missing)}")
        for key in ("panel_id", "pair_id", "control_uid", "group", "query_pdb", "reference_pdb", "expected_primary_call",
                    "observed_call_recomputed", "gate_rule_recomputed", "failure_class", "source_commit",
                    "source_pre_registration_sha256", "source_results_sha256", "source_row_sha256", "recompute_method"):
            _require(row[key] not in (None, ""), f"ledger row {idx} field {key} empty/booleans-only")
        _require(row["panel_id"] in ALL_PANEL_IDS, f"unknown panel_id: {row['panel_id']}")
        _require(row["panel_id"] != "panel_id" and row["pair_id"] != "pair_id", "booleans-only placeholder row rejected")
        _require(row["control_uid"] == f"{row['panel_id']}::{row['pair_id']}", f"control_uid mismatch: {row['control_uid']}")
        _require(isinstance(row["gate_pass_recomputed"], bool), f"gate_pass_recomputed must be bool: {row['pair_id']}")
        _require(isinstance(row["expected_match_recomputed"], bool), f"expected_match_recomputed must be bool: {row['pair_id']}")
        _strict_hex64(row["source_pre_registration_sha256"], f"{row['pair_id']}.source_pre_registration_sha256")
        _strict_hex64(row["source_results_sha256"], f"{row['pair_id']}.source_results_sha256")
        _strict_hex64(row["source_row_sha256"], f"{row['pair_id']}.source_row_sha256")
        _require(row["failure_class"] == ("ACTUAL_CONTROL_FAILURE" if not row["gate_pass_recomputed"] else "NONE"),
                 f"failure_class mismatch: {row['control_uid']}")
    keys = [(r["panel_id"], r["pair_id"]) for r in rows]
    _require(len(set(keys)) == 48, "duplicate composite (panel_id, pair_id) key")
    counts = dict(Counter(r["panel_id"] for r in rows))
    _require(counts == EXPECTED_PANEL_COUNTS, f"panel row counts altered: {counts}")
    meta = _canonical_roster_metadata()
    _require(set(keys) == set(meta), "ledger key set differs from canonical four-panel roster")
    for row in rows:
        key = (row["panel_id"], row["pair_id"])
        expected = meta[key]
        for field, val in (
            ("panel_kind", expected["panel_kind"]),
            ("query_pdb", expected["query_pdb"]),
            ("reference_pdb", expected["reference_pdb"]),
            ("group", expected["group"]),
            ("expected_primary_call", expected["expected_primary_call"]),
        ):
            _require(row[field] == val, f"row metadata mismatch/swapped panel: {key}.{field}")
    _require(isinstance(dataset.get("panels"), Mapping), "panels mapping missing")
    panels = dataset["panels"]
    _require(set(panels) == set(ALL_PANEL_IDS), "panels mapping keys altered")
    for pid in ALL_PANEL_IDS:
        prow = [r for r in rows if r["panel_id"] == pid]
        pfail = sorted(r["pair_id"] for r in prow if not r["gate_pass_recomputed"])
        panel = panels[pid]
        _require(isinstance(panel, Mapping) and panel.get("panel_id") == pid, f"panel metadata mismatch: {pid}")
        _require(int(panel.get("total_pairs", -1)) == len(prow), f"panel total mismatch: {pid}")
        _require(panel.get("failure_ids") == pfail, f"panel failure list mismatch: {pid}")
        _require(int(panel.get("pass_pairs", -1)) == len(prow) - len(pfail), f"panel pass mismatch: {pid}")
        _require(int(panel.get("fail_pairs", -1)) == len(pfail), f"panel fail mismatch: {pid}")
        _require(panel.get("panel_gate_pass") is (len(pfail) == 0), f"panel gate flag mismatch: {pid}")
        _require(bool(panel.get("synthetic_fixture")) is synthetic, f"panel synthetic flag mismatch: {pid}")
    computed_failures = sorted(r["control_uid"] for r in rows if not r["gate_pass_recomputed"])
    _require(dataset.get("failure_composite_keys") == computed_failures, "failure_composite_keys mismatch")
    _require(dataset.get("failure_ids") == sorted({r["pair_id"] for r in rows if not r["gate_pass_recomputed"]}),
             "failure_ids mismatch")
    ledger_sha = canonical_sha256(list(rows))
    _require(dataset.get("ledger_canonical_sha256") == ledger_sha, "ledger_canonical_sha256 mismatch")
    if "position_ledger_export" in dataset:
        position_rows = dataset.get("position_ledger_export")
        _require(isinstance(position_rows, list), "position_ledger_export must be list")
        _require(dataset.get("position_ledger_canonical_sha256") == canonical_sha256(position_rows),
                 "position ledger canonical sha mismatch")
    controls_pass = len(computed_failures) == 0
    _require(isinstance(dataset.get("controls_pass"), bool), "controls_pass must be bool")
    _require(dataset["controls_pass"] is controls_pass, "controls_pass disagrees with ledger rows")
    _require(isinstance(dataset.get("source_commits"), Mapping) and dataset["source_commits"], "source_commits missing")
    _require(isinstance(dataset.get("panel_hashes"), Mapping), "panel_hashes missing")
    _require(set(dataset["panel_hashes"]) == set(ALL_PANEL_IDS), "panel_hashes must cover all four panels")
    for pid in ALL_PANEL_IDS:
        ph = dataset["panel_hashes"][pid]
        _require(isinstance(ph, Mapping) and ph.get("commit"), f"panel hash metadata missing: {pid}")
        _strict_hex64(ph.get("pre_registration_sha256"), f"{pid}.pre_registration_sha256")
        _strict_hex64(ph.get("source_results_sha256"), f"{pid}.source_results_sha256")
    if synthetic:
        _require(dataset.get("synthetic_origin_marker") == SYNTHETIC_ORIGIN_MARKER, "synthetic origin marker missing")
        _require(all(str(v).startswith("SYNTHETIC_") for v in dataset["source_commits"].values()),
                 "synthetic dataset source commits must carry SYNTHETIC_ marker")
        _require(all(str(ph.get("commit", "")).startswith("SYNTHETIC_") for ph in dataset["panel_hashes"].values()),
                 "synthetic dataset panel commits must carry SYNTHETIC_ marker")
        _require(controls_pass is True and not computed_failures, "synthetic positive fixture must be fully passing")
    else:
        _require(not str(dataset.get("protocol_sha256", "")).startswith("SYNTHETIC_"), "production protocol synthetic marker")
        _require(dataset.get("protocol_sha256") == EXPECTED_PRODUCTION_PROTOCOL_SHA256,
                 "production protocol_sha256 differs from pinned protocol")
        _require(dataset.get("target_set_sha256") == EXPECTED_PRODUCTION_TARGET_SET_SHA256,
                 "production target_set_sha256 differs from pinned target set")
        _require(dataset.get("source_commits") == EXPECTED_PRODUCTION_SOURCE_COMMITS,
                 "production source_commits altered/mixed version")
        _require(dataset.get("panel_hashes") == EXPECTED_PRODUCTION_PANEL_HASHES,
                 "production panel_hashes altered/mixed version")
        _require(computed_failures == EXPECTED_COMBINED_FAILURE_KEYS and len(computed_failures) == 8,
                 "production failure set altered (failure deletion/tamper rejected)")
        ref_ledger, ref_position, ref_failures = _production_reference_digest()
        _require(ledger_sha == ref_ledger and computed_failures == ref_failures,
                 "production ledger differs from independent raw recomputation")
        _require(dataset.get("position_ledger_canonical_sha256") == ref_position,
                 "production position ledger differs from independent raw recomputation")
        _require(dataset.get("production_dataset_contains_synthetic_rows") is False,
                 "production ledger must not contain synthetic rows")
        guards = dataset.get("non_sealing_guards", {})
        _require(guards.get("G4_STATUS") == "BLOCKED" and guards.get("G6_STATUS") == "BLOCKED"
                 and guards.get("STAGE2_TRAINING_AUTHORIZED") is False and guards.get("vault_sealed") is False
                 and guards.get("new_criterion_application_authorized") is False,
                 "production non-sealing guards altered")
        claims = guards.get("claim_flags", {})
        _require(all(claims.get(k) is False for k in (
            "sealing_allowed", "training_allowed", "inference_allowed", "docking_allowed", "official_K_change_allowed")),
            "production claim flags altered")
        _require(guards.get("official_K") == 101, "production official K altered")
    return {
        "synthetic": synthetic,
        "controls_pass": controls_pass,
        "ledger_canonical_sha256": ledger_sha,
        "failure_composite_keys": computed_failures,
        "failure_pair_ids": sorted({r["pair_id"] for r in rows if not r["gate_pass_recomputed"]}),
        "panel_counts": counts,
        "total_pairs": len(rows),
        "pass_pairs": len(rows) - len(computed_failures),
        "fail_pairs": len(computed_failures),
    }


def _dataset_binding_48(dataset: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "protocol_sha256": dataset["protocol_sha256"],
        "target_set_sha256": dataset["target_set_sha256"],
        "target_count": int(dataset["target_count"]),
        "panel_ledger_sha256": dataset["ledger_canonical_sha256"],
        "composite_key_fields": list(dataset["composite_key_fields"]),
        "panel_ids": list(dataset["panel_ids"]),
        "source_commits": copy.deepcopy(dict(dataset["source_commits"])),
        "control_panel_hashes": copy.deepcopy(dict(dataset["panel_hashes"])),
    }


def _expected_anchor_48(dataset: Mapping[str, Any], approval_body: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_id": ANCHOR_SCHEMA_ID_48,
        "approval_id": approval_body.get("approval_id"),
        "single_use_nonce": approval_body.get("single_use_nonce"),
        "approval_body_sha256": canonical_sha256(approval_body),
        **_dataset_binding_48(dataset),
    }


def build_unified_approval_bundle(
    dataset: Mapping[str, Any],
    *,
    approval_id: str,
    single_use_nonce: str,
    issued_by: str,
) -> dict[str, Any]:
    validate_unified_dataset(dataset)
    binding = _dataset_binding_48(dataset)
    body: dict[str, Any] = {
        "schema_id": APPROVAL_SCHEMA_ID_48,
        "approval_id": approval_id,
        "single_use_nonce": single_use_nonce,
        "issued_by": issued_by,
        "issued_at_utc": "2026-12-28T00:00:00Z",
        "approval_scope": _approval_scope_non_sealing(),
        **binding,
        "controls_pass": bool(dataset["controls_pass"]),
        "all_four_panels_present": True,
        "new_panel_present": True,
        "central_approval_received": True,
        "new_criterion_application_authorized": True,
        "non_sealing_only": True,
        "approval_for_review_only": True,
        "sealing_or_gate_mutation_allowed": False,
    }
    body_sha = canonical_sha256(body)
    bundle = dict(body)
    bundle["attestation"] = {
        "method": "canonical_json_self_binding_plus_independent_trusted_anchor_not_cryptographic_signature",
        "body_sha256": body_sha,
    }
    anchor = _expected_anchor_48(dataset, body)
    return {
        "approval_bundle": bundle,
        "trusted_anchor": anchor,
        "trusted_anchor_sha256": canonical_sha256(anchor),
    }


def evaluate_unified_approval_gate(
    dataset: Mapping[str, Any],
    approval_bundle: Mapping[str, Any] | None = None,
    *,
    trusted_anchor: Mapping[str, Any] | None = None,
    allow_synthetic: bool = False,
    used_nonces: set[str] | None = None,
    consume_approval: bool = False,
    ledger_path: str | Path | None = None,
) -> dict[str, Any]:
    if used_nonces is None:
        used_nonces = set()
    result: dict[str, Any] = {
        "schema_id": "betelgeuze.step11_stage2_5_5.w3.four_panel_approval_gate/1.0.0",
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
        "synthetic_fixture": bool(dataset.get("synthetic_fixture", False)) if isinstance(dataset, Mapping) else False,
        "final_sealing_allowed": False,
        "r4_1_entry_authorized": False,
    }
    try:
        validation = validate_unified_dataset(dataset)
    except AuditError as exc:
        result["status"] = "BLOCKED_DATASET_VERIFICATION_FAILED"
        result["blockers"].append(f"DATASET_VERIFICATION_FAILED:{exc}")
        result["tampering_or_mismatch_detected"] = True
        return result
    result["validated_dataset_summary"] = {
        "total_pairs": validation["total_pairs"],
        "pass_pairs": validation["pass_pairs"],
        "fail_pairs": validation["fail_pairs"],
        "synthetic": validation["synthetic"],
    }
    failures = validation["failure_composite_keys"]
    if failures:
        result["actual_control_failures"] = failures
        result["blockers"].append("ACTUAL_CONTROL_FAILURES:" + ",".join(failures))
        result["status"] = "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL"
        if approval_bundle is None:
            result["blockers"].append("CENTRAL_APPROVAL_BUNDLE_ABSENT")
        else:
            result["missing_central_approval"] = False
            result["blockers"].append("APPROVAL_NOT_EVALUATED_BECAUSE_CONTROLS_FAILED")
        return result
    if validation["synthetic"] and not allow_synthetic:
        result["status"] = "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION"
        result["blockers"].append("SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION")
        result["tampering_or_mismatch_detected"] = True
        return result
    if approval_bundle is None:
        result["status"] = "BLOCKED_MISSING_CENTRAL_APPROVAL_BUNDLE"
        result["blockers"].append("CENTRAL_APPROVAL_BUNDLE_ABSENT")
        return result
    result["missing_central_approval"] = False
    required = {
        "schema_id", "approval_id", "single_use_nonce", "issued_by", "approval_scope",
        "protocol_sha256", "target_set_sha256", "target_count", "panel_ledger_sha256",
        "composite_key_fields", "panel_ids", "source_commits", "control_panel_hashes",
        "controls_pass", "new_panel_present", "all_four_panels_present",
        "central_approval_received", "new_criterion_application_authorized",
        "non_sealing_only", "approval_for_review_only", "sealing_or_gate_mutation_allowed",
        "attestation",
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
    if approval.get("schema_id") != APPROVAL_SCHEMA_ID_48:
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
    extra_scope = set(approval["approval_scope"]) - set(APPROVAL_SCOPE_KEYS)
    if extra_scope:
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("UNEXPECTED_APPROVAL_SCOPE_KEYS:" + ",".join(sorted(map(str, extra_scope))))
        result["tampering_or_mismatch_detected"] = True
        return result
    if (approval.get("controls_pass") is not True
            or approval.get("new_panel_present") is not True
            or approval.get("all_four_panels_present") is not True
            or approval.get("central_approval_received") is not True
            or approval.get("new_criterion_application_authorized") is not True
            or approval.get("non_sealing_only") is not True
            or approval.get("approval_for_review_only") is not True
            or approval.get("sealing_or_gate_mutation_allowed") is not False):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_CONTROL_OR_PANEL_FLAG_FALSE")
        result["tampering_or_mismatch_detected"] = True
        return result
    if approval.get("issued_by") == "synthetic_fixture_test_only" and not allow_synthetic:
        result["status"] = "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION"
        result["blockers"].append("SYNTHETIC_APPROVAL_REJECTED_IN_PRODUCTION")
        result["tampering_or_mismatch_detected"] = True
        return result
    if validation["synthetic"] and approval.get("issued_by") != "synthetic_fixture_test_only":
        result["status"] = "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION"
        result["blockers"].append("SYNTHETIC_DATASET_REQUIRES_ISOLATED_SYNTHETIC_ISSUER")
        result["tampering_or_mismatch_detected"] = True
        return result
    attestation = approval.get("attestation")
    if not isinstance(attestation, Mapping):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_ATTESTATION_MISSING")
        result["tampering_or_mismatch_detected"] = True
        return result
    body = {k: v for k, v in approval.items() if k != "attestation"}
    if attestation.get("body_sha256") != canonical_sha256(body):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_BODY_SHA256_MISMATCH")
        result["tampering_or_mismatch_detected"] = True
        return result
    expected_anchor = _expected_anchor_48(dataset, body)
    if canonical_sha256(dict(trusted_anchor)) != canonical_sha256(expected_anchor):
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("TRUSTED_ANCHOR_MISMATCH_OR_REBOUND_TO_WRONG_DATA")
        result["tampering_or_mismatch_detected"] = True
        return result
    expected_binding = _dataset_binding_48(dataset)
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
    if ledger_path is not None and Path(ledger_path).is_file():
        try:
            ledger_data = json.loads(Path(ledger_path).read_text(encoding="utf-8"))
            used_nonces = set(used_nonces) | set(ledger_data.get("used_nonces", []))
        except (OSError, ValueError, TypeError):
            result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
            result["blockers"].append("NONCE_LEDGER_UNREADABLE")
            result["tampering_or_mismatch_detected"] = True
            return result
    if approval_id in used_nonces or nonce in used_nonces:
        result["status"] = "BLOCKED_APPROVAL_VERIFICATION_FAILED"
        result["blockers"].append("APPROVAL_REUSE_REJECTED")
        result["tampering_or_mismatch_detected"] = True
        return result
    result.update({
        "approved": True,
        "approval_granted": True,
        "new_criterion_application_authorized": True,
        "approval_for_review_only": True,
        "sealing_or_gate_mutation_allowed": False,
        "final_sealing_allowed": False,
        "r4_1_entry_authorized": False,
        "status": "APPROVED_FOR_REVIEW_ONLY",
        "blockers": [],
        "consumed_in_ledger": False,
    })
    if consume_approval:
        used_nonces.add(approval_id)
        used_nonces.add(nonce)
        result["consumed_in_ledger"] = True
        if ledger_path is not None:
            path = Path(ledger_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            existing: list[str] = []
            if path.is_file():
                existing = list(json.loads(path.read_text(encoding="utf-8")).get("used_nonces", []))
            used = sorted(set(existing) | {approval_id, nonce})
            path.write_text(json.dumps({"used_nonces": used}, indent=2), encoding="utf-8")
    return result


evaluate_four_panel_approval_gate = evaluate_unified_approval_gate


def build_synthetic_positive_fixture_48() -> dict[str, Any]:
    """Isolated 48-row synthetic positive fixture; never merged into production evidence."""
    meta = _canonical_roster_metadata()
    rows: list[dict[str, Any]] = []
    panel_rows: dict[str, list[dict[str, Any]]] = {pid: [] for pid in ALL_PANEL_IDS}
    for panel_id in ALL_PANEL_IDS:
        for pair_id in sorted(pid for (pan, pid) in meta if pan == panel_id):
            expected = meta[(panel_id, pair_id)]
            row: dict[str, Any] = {
                "control_uid": f"{panel_id}::{pair_id}",
                "panel_id": panel_id,
                "pair_id": pair_id,
                "panel_kind": expected["panel_kind"],
                "group": expected["group"],
                "pair_type": f"SYNTHETIC_{expected['group']}",
                "query_pdb": expected["query_pdb"],
                "reference_pdb": expected["reference_pdb"],
                "query_chain": "A",
                "reference_chain": "A",
                "expected_primary_call": expected["expected_primary_call"],
                "observed_call_recomputed": expected["expected_primary_call"],
                "observed_position_call": expected["expected_primary_call"],
                "observed_primary_label": expected["expected_primary_call"],
                "observed_status": "SYNTHETIC_ALL_PASS_FIXTURE",
                "expected_match_recomputed": True,
                "gate_pass_recomputed": True,
                "gate_rule_recomputed": "SYNTHETIC_FIXTURE_ORACLE_NOT_PRODUCTION",
                "failure_class": "NONE",
                "source_commit": f"SYNTHETIC_{panel_id}_NOT_A_REAL_COMMIT",
                "source_pre_registration_sha256": canonical_sha256(["SYNTHETIC_PRE", panel_id]),
                "source_results_sha256": canonical_sha256(["SYNTHETIC_RESULTS", panel_id]),
                "source_row_sha256": "",
                "n_resolved_ca_pairs": 100,
                "alignment_fraction_resolved": 1.0,
                "ca_rmsd_angstrom": 0.5,
                "fraction_within_5A": 1.0,
                "primary_pocket_overlap": 1.0,
                "query_contact_residues": 10,
                "reference_contact_residues": 10,
                "domain_structurally_supported": True,
                "selected_position_count": 1,
                "site_combinations_total": 1,
                "selected_position_ids": f"{pair_id}:SYNTHETIC",
                "recompute_method": "SYNTHETIC_ORACLE_FIXTURE_NOT_RAW_RECOMPUTE",
                "frozen_baseline_preserved": "True",
            }
            row["source_row_sha256"] = canonical_sha256({k: v for k, v in row.items() if k != "source_row_sha256"})
            rows.append(row)
            panel_rows[panel_id].append(row)
    _require(len(rows) == 48, "synthetic fixture must have 48 rows")
    panels = {}
    for panel_id in ALL_PANEL_IDS:
        prows = panel_rows[panel_id]
        panels[panel_id] = {
            "panel_id": panel_id,
            "panel_kind": prows[0]["panel_kind"],
            "total_pairs": len(prows),
            "pass_pairs": len(prows),
            "fail_pairs": 0,
            "failure_ids": [],
            "failure_composite_keys": [],
            "panel_gate_pass": True,
            "synthetic_fixture": True,
        }
    source_commits = {
        "synthetic_old13": "SYNTHETIC_OLD13_NOT_A_REAL_COMMIT",
        "synthetic_new9": "SYNTHETIC_NEW9_NOT_A_REAL_COMMIT",
        "synthetic_fresh9": "SYNTHETIC_FRESH9_NOT_A_REAL_COMMIT",
        "synthetic_new17_prereg": "SYNTHETIC_NEW17_PREREG_NOT_A_REAL_COMMIT",
        "synthetic_new17_submission": "SYNTHETIC_NEW17_SUBMISSION_NOT_A_REAL_COMMIT",
    }
    panel_hashes = {
        panel_id: {
            "commit": f"SYNTHETIC_{panel_id}",
            "pre_registration_sha256": canonical_sha256(["SYNTHETIC_PRE", panel_id]),
            "source_results_sha256": canonical_sha256(["SYNTHETIC_RESULTS", panel_id]),
        }
        for panel_id in ALL_PANEL_IDS
    }
    dataset: dict[str, Any] = {
        "schema_id": UNIFIED_SYNTHETIC_DATASET_SCHEMA_ID,
        "panel_id": "stage2_5_5_synthetic_positive_48_pair_fixture",
        "synthetic_fixture": True,
        "synthetic_origin_marker": SYNTHETIC_ORIGIN_MARKER,
        "protocol_version": "synthetic-test-only-not-operational",
        "protocol_sha256": canonical_sha256(["SYNTHETIC_48_PROTOCOL_FOR_ISOLATED_TEST_ONLY"]),
        "target_set_sha256": canonical_sha256(["SYNTHETIC_TARGET_SET_NOT_REAL_293"]),
        "target_count": 293,
        "composite_key_fields": ["panel_id", "pair_id"],
        "panel_ids": list(ALL_PANEL_IDS),
        "panels": panels,
        "source_commits": source_commits,
        "panel_hashes": panel_hashes,
        "ledger_rows_count": 48,
        "ledger_columns": LEDGER_COLUMNS,
        "ledger_export": rows,
        "ledger_canonical_sha256": canonical_sha256(rows),
        "position_ledger_rows_count": 0,
        "position_ledger_columns": [],
        "position_ledger_export": [],
        "position_ledger_canonical_sha256": canonical_sha256([]),
        "failure_ids": [],
        "failure_composite_keys": [],
        "controls_pass": True,
        "old31_summary": {"synthetic_fixture": True, "pairs": 31, "pass_pairs": 31, "fail_pairs": 0, "failure_ids": []},
        "new17_summary": {"synthetic_fixture": True, "pairs": 17, "pass_pairs": 17, "fail_pairs": 0, "failure_ids": []},
        "combined_summary": {"synthetic_fixture": True, "total_pairs": 48, "pass_pairs": 48, "fail_pairs": 0, "failure_pair_ids": []},
        "production_dataset_contains_synthetic_rows": False,
        "synthetic_fixture_isolated": True,
        "non_sealing_guards": {
            "G4_STATUS": "BLOCKED", "G6_STATUS": "BLOCKED",
            "STAGE2_TRAINING_AUTHORIZED": False, "vault_sealed": False,
            "training_allowed": False, "inference_allowed": False, "docking_allowed": False,
            "sealing_allowed": False, "new_criterion_application_authorized": False, "official_K": 101,
            "claim_flags": {"sealing_allowed": False, "training_allowed": False, "inference_allowed": False,
                            "docking_allowed": False, "official_K_change_allowed": False},
        },
    }
    issued = build_unified_approval_bundle(
        dataset,
        approval_id="SYNTHETIC-W3-48-APPROVAL-0001",
        single_use_nonce="SYNTHETIC-W3-48-NONCE-0001",
        issued_by="synthetic_fixture_test_only",
    )
    used_nonces: set[str] = set()
    positive_gate = evaluate_unified_approval_gate(
        dataset, issued["approval_bundle"], trusted_anchor=issued["trusted_anchor"],
        allow_synthetic=True, used_nonces=used_nonces, consume_approval=True,
    )
    replay_gate = evaluate_unified_approval_gate(
        dataset, issued["approval_bundle"], trusted_anchor=issued["trusted_anchor"],
        allow_synthetic=True, used_nonces=used_nonces,
    )
    prod_gate = evaluate_unified_approval_gate(
        dataset, issued["approval_bundle"], trusted_anchor=issued["trusted_anchor"],
        allow_synthetic=False,
    )
    missing_gate = evaluate_unified_approval_gate(dataset, None, allow_synthetic=True)
    _require(positive_gate["approved"] is True and positive_gate["status"] == "APPROVED_FOR_REVIEW_ONLY"
             and positive_gate["sealing_or_gate_mutation_allowed"] is False
             and positive_gate["final_sealing_allowed"] is False,
             "synthetic 48 positive fixture did not reach review-only approval")
    _require(replay_gate["approved"] is False and "APPROVAL_REUSE_REJECTED" in replay_gate["blockers"],
             "synthetic 48 replay not rejected")
    _require(prod_gate["approved"] is False
             and prod_gate["status"] == "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION",
             "synthetic 48 approval not rejected in production mode")
    _require(missing_gate["approved"] is False, "missing synthetic 48 approval not blocked")
    return {
        "schema_id": SYNTHETIC_SCHEMA_ID,
        "synthetic_fixture_isolated": True,
        "origin_marker": SYNTHETIC_ORIGIN_MARKER,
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


def build_synthetic_positive_fixture() -> dict[str, Any]:
    return build_synthetic_positive_fixture_48()


@functools.lru_cache(maxsize=1)
def _canonical_roster_metadata() -> dict[tuple[str, str], dict[str, Any]]:
    return _compute_canonical_roster_metadata()


def _tsv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    return str(value)


def _tsv_text(columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n", delimiter="\t")
    writer.writerow(list(columns))
    for row in rows:
        writer.writerow([_tsv_value(row.get(c)) for c in columns])
    return buf.getvalue()


def write_tsv_file(path: Path, columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_tsv_text(columns, rows), encoding="utf-8", newline="")


COUNTEREXAMPLE_LEDGER_ROWS = [
    ("P0-01", "duplicate/missing/zero pair IDs and key sharing",
     "composite (panel_id,pair_id) uniqueness, roster key equality, panel row counts",
     "BLOCKED_FAIL_CLOSED", "coverage=100 total=100/100 missing=0 duplicate=0"),
    ("P0-02", "failure deletion or flip control pass by selecting passing rows",
     "all 48 rows recomputed; failure set pinned 8; panel counts pinned 13/9/9/17",
     "BLOCKED_FAIL_CLOSED", "all 48 rows preserved; failures 8"),
    ("P0-03", "cross-panel data mixing or swapped panel/pair metadata",
     "canonical roster metadata per composite key + source commits/hashes binding",
     "BLOCKED_FAIL_CLOSED", "mixed/panel swap raises AuditError"),
    ("P0-04", "old/new version mixing or missing new-position table",
     "panel kind + source commits + 17-pair new panel/protocol hash binding",
     "BLOCKED_FAIL_CLOSED", "old31+new17 schema and source refs pinned"),
    ("P0-05", "boolean-only approval, scope violation or nonce replay",
     "strict fields + canonical body hash + non-sealing false scope + single-use nonce ledger",
     "BLOCKED_FAIL_CLOSED", "replay rejected; scope keys enforced false"),
    ("P0-06", "production/synthetic mixing or manifest/tamper modification",
     "isolated SYNTHETIC_ marker + production rejects synthetic + manifest/SHA checks",
     "BLOCKED_FAIL_CLOSED", "synthetic review-only only; production blocked"),
]


def _json_safe(obj: Any) -> Any:
    return json.loads(json.dumps(obj, sort_keys=True, ensure_ascii=False))


def _file_record(path: Path, *, role: str, committed_path: str | None = None) -> dict[str, Any]:
    return {
        "role": role,
        "path": str(path),
        "committed_path": committed_path,
        "size": path.stat().st_size,
        "sha256": sha256_file(path),
    }


BASE_COMMIT_S255 = "f6d59002c2dc6b341de481e95820c6363e48feab"


def _worktree_metadata() -> dict[str, Any]:
    # Preserve the historical provenance verbatim.  The verifying copy may
    # live at another root; that is checked separately through its relative
    # path and physical file hashes.
    return dict(FROZEN_WORKTREE_METADATA_S255)


def write_evidence_artifacts(work_dir: Path | str | None = None) -> dict[str, Any]:
    local_dir = Path(work_dir) if work_dir is not None else LOCAL_W3_DETAIL_DIR
    local_dir.mkdir(parents=True, exist_ok=True)
    COMMITTED_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    built = build_unified_dataset()
    dataset = built["dataset"]
    snapshot = built["snapshot"]
    raw = built["raw"]
    ledger_rows = dataset["ledger_export"]
    position_rows = dataset["position_ledger_export"]
    # Detail files in local work dir (outside repo/evidence).
    ledger_tsv = local_dir / "unified_48_pair_ledger.tsv"
    position_tsv = local_dir / "new17_position_ledger.tsv"
    counter_tsv = local_dir / "counterexample_ledger.tsv"
    raw_provenance_json = local_dir / "raw_recomputation_provenance.json"
    synthetic_json = local_dir / "synthetic_positive_fixture_48.json"
    manifest_path = local_dir / "local_detail_manifest.json"
    write_tsv_file(ledger_tsv, LEDGER_COLUMNS, ledger_rows)
    write_tsv_file(position_tsv, dataset["position_ledger_columns"], position_rows)
    write_tsv_file(counter_tsv, ["case_id", "risk", "independent_check", "result", "note"],
                   [{"case_id": r[0], "risk": r[1], "independent_check": r[2], "result": r[3], "note": r[4]}
                    for r in COUNTEREXAMPLE_LEDGER_ROWS])
    raw_provenance = {
        "schema_id": "betelgeuze.step11_stage2_5_5.w3.raw_recomputation_provenance/1.0.0",
        "w2_locked_commits": {
            "pre_registration": W2_PREREG_COMMIT,
            "submission": W2_SUBMISSION_COMMIT,
        },
        "w2_pre_registration_json_sha256": W2_PREREG_JSON_SHA,
        "w2_protocol_sha256": W2_PROTOCOL_SHA,
        "w2_manifest_verification": built["manifest_info"],
        "raw_snapshot_file_hashes": {
            k: {"size": len(v), "sha256": hashlib.sha256(v).hexdigest()}
            for k, v in sorted(snapshot["files"].items())
        },
        "raw_recompute_summary": {
            "candidate_cif_count": len(raw["candidate_cifs"]),
            "candidate_fasta_sha256": raw["candidate_fasta"]["sha256"],
            "candidate_fasta_records": raw["candidate_fasta"]["records"],
            "reference_fasta_sha256": raw["reference_fasta"]["sha256"],
            "reference_fasta_records": raw["reference_fasta"]["records"],
            "reference_exact_match_candidates": raw["reference_fasta"]["exact_match_candidates"],
            "prior_alt_sha256": raw["prior_alt"]["sha256"],
            "prior_alt_rows": raw["prior_alt"]["rows"],
            "prior_alt_unique_pdbs": raw["prior_alt"]["unique_pdbs"],
            "prior_alt_candidate_hash_matches": raw["prior_alt"]["candidate_hash_matches"],
            "prior_alt_candidate_pdb_overlap": raw["prior_alt"]["candidate_pdb_overlap"],
            "new17_summary": dataset["new17_summary"],
            "combined_summary": dataset["combined_summary"],
        },
        "old31_raw_sequence_verification": raw["old31_raw"],
        "reference_and_overlap_inventory_verification": raw["overlap"],
        "candidate_raw_verification": {
            "candidate_cif_count": len(raw["candidate_cifs"]),
            "candidate_fasta_sha256": raw["candidate_fasta"]["sha256"],
            "reference_fasta_sha256": raw["reference_fasta"]["sha256"],
        },
        "prior_alt_and_literature_verification": {
            "prior_alt_sha256": raw["prior_alt"]["sha256"],
            "literature_overlap_audit_count": raw["overlap"]["literature_overlap_audit_count"],
        },
    }
    raw_provenance_json.write_text(json.dumps(_json_safe(raw_provenance), indent=2, sort_keys=True, ensure_ascii=False),
                                   encoding="utf-8")
    synthetic = build_synthetic_positive_fixture_48()
    synthetic_json.write_text(json.dumps(_json_safe(synthetic), indent=2, sort_keys=True, ensure_ascii=False),
                              encoding="utf-8")
    prod_gate = evaluate_unified_approval_gate(dataset, None, allow_synthetic=False)
    _require(prod_gate["approved"] is False and prod_gate["new_criterion_application_authorized"] is False,
             "production approval gate unexpectedly approved")
    old_failures = sorted(r["pair_id"] for r in ledger_rows
                          if r["panel_id"] != NEW17_PANEL_ID and not r["gate_pass_recomputed"])
    new_failures = sorted(r["pair_id"] for r in ledger_rows
                          if r["panel_id"] == NEW17_PANEL_ID and not r["gate_pass_recomputed"])
    _require(old_failures == ["N_10", "N_15", "P_02", "P_03"], f"old failures changed: {old_failures}")
    _require(new_failures == ["A_01", "A_02", "N_03", "S_03"], f"new failures changed: {new_failures}")
    old_summary = dataset["old31_summary"]
    new_summary = dataset["new17_summary"]
    combined = dataset["combined_summary"]
    old_approval_status = {
        "scope": "existing_31_pairs_only_separate_from_new17_actual_pairs",
        "panel_ids": list(OLD_PANEL_IDS),
        "total_pairs": old_summary["pairs"],
        "pass_pairs": old_summary["pass_pairs"],
        "fail_pairs": old_summary["fail_pairs"],
        "failure_ids": old_summary["failure_ids"],
        "approval_gate_status": "BLOCKED_ACTUAL_OLD31_CONTROL_FAILURES",
        "approved": False,
        "note": "Existing 31-pair control approval state is reported separately from the 17-pair new-panel actual priority calls.",
    }
    new17_priority_table = [
        {
            "pair_id": r["pair_id"],
            "group": r["group"],
            "query_pdb": r["query_pdb"],
            "reference_pdb": r["reference_pdb"],
            "expected_primary_call": r["expected_primary_call"],
            "observed_call_recomputed": r["observed_call_recomputed"],
            "observed_primary_label": r["observed_primary_label"],
            "observed_status": r["observed_status"],
            "expected_match_recomputed": r["expected_match_recomputed"],
            "gate_pass_recomputed": r["gate_pass_recomputed"],
            "gate_rule_recomputed": r["gate_rule_recomputed"],
            "failure_class": r["failure_class"],
            "selected_position_count": r["selected_position_count"],
            "site_combinations_total": r["site_combinations_total"],
            "selected_position_ids": r["selected_position_ids"],
        }
        for r in ledger_rows if r["panel_id"] == NEW17_PANEL_ID
    ]
    new17_priority_table.sort(key=lambda r: r["pair_id"])
    old_sequence_matched_pairs = ["P_01", "P_02", "P_03", "N_04"]
    exploratory_sensitivity = {
        "excluded_pairs_with_exact_match_to_prior_4775_sequence_fasta": old_sequence_matched_pairs,
        "remaining_pairs": 13,
        "passing_pairs": sum(
            1 for r in new17_priority_table
            if r["pair_id"] not in old_sequence_matched_pairs and r["gate_pass_recomputed"]
        ),
        "note": "Exploratory sensitivity only; official 17-pair denominator is unchanged.",
    }
    review_response = {
        "central_review_report": "/home/betelgeuze/Documents/dsh-step11-s25-20261227-fbacad/followup-s254/review-1798415507/REVIEW.ko.md",
        "p0_02_new17_independent_raw_recomputation": {
            "pairs": new_summary["pairs"],
            "positions": new_summary["positions"],
            "selected_positions": new_summary["selected_positions"],
            "gate_pass_pairs": new_summary["pass_pairs"],
            "gate_fail_pairs": new_summary["fail_pairs"],
            "failure_ids": new_summary["failure_ids"],
            "expected_label_match_pairs": new_summary["expected_match_count"],
            "expected_mismatch_ids": new_summary["expected_mismatch_ids"],
            "p_05": {
                "observed_call_recomputed": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
                "observed_primary_label": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
                "gate_pass_recomputed": True,
                "note": "P_05 remains UNKNOWN; gate passes through the frozen multi-position support rule and is not counted as expected-call match.",
            },
            "accuracy_warning": "13/17 is the pre-registered gate result, not an expected-label accuracy; expected label matches are 12/17.",
            "independent_recomputation_rejects_w2_summary_only_tamper": True,
        },
        "sequence_duplicate_vs_pdb_novelty_interpretation": {
            "prior_reference_fasta_records": raw["reference_fasta"]["records"],
            "prior_reference_fasta_sha256": raw["reference_fasta"]["sha256"],
            "exact_sequence_match_candidates": raw["reference_fasta"]["exact_match_candidates"],
            "new_pdb_vs_new_sequence_distinction_preserved": True,
            "candidate_pairs_using_exact_prior_sequences": old_sequence_matched_pairs,
            "all_four_pairs_gate_pass": all(
                r["gate_pass_recomputed"] for r in new17_priority_table
                if r["pair_id"] in old_sequence_matched_pairs
            ),
            "exploratory_sensitivity": exploratory_sensitivity,
            "shared_reused_structures_note": "The 17 new pairs reuse 20 structures and are not 17 mutually independent observations.",
        },
        "old31_vs_new17_separate_reporting": {
            "old31_approval_status": old_approval_status,
            "new17_actual_priority": {
                "scope": "new_17_pairs_actual_pair_priority_only_not_cross_panel_approval",
                "pairs": new_summary["pairs"],
                "gate_pass_pairs": new_summary["pass_pairs"],
                "gate_fail_pairs": new_summary["fail_pairs"],
                "failure_ids": new_summary["failure_ids"],
                "ambiguity_controls_present": 0,
                "ambiguity_controls_required": 2,
                "ambiguity_control_note": "0/2 ambiguity controls; this aspect lacks independent validation and is reported honestly.",
            },
        },
        "existing_failures_preserved": {
            "old31_failure_ids": old_failures,
            "new17_failure_ids": new_failures,
            "p_02_p_03_n_10_n_15_not_revived": True,
            "n_15_alternative_position_rule_does_not_change_old_result": True,
        },
        "w3_sequence_dedup_and_balanced_stats_preserved": dataset["w3_invariants"],
        "no_new_sealing_or_criterion_application": True,
    }
    synthetic_summary = {
        "schema_id": synthetic["schema_id"],
        "synthetic_fixture_isolated": True,
        "origin_marker": synthetic["origin_marker"],
        "positive_gate": {
            "approved": synthetic["positive_gate"]["approved"],
            "status": synthetic["positive_gate"]["status"],
            "approval_for_review_only": synthetic["positive_gate"]["approval_for_review_only"],
            "sealing_or_gate_mutation_allowed": synthetic["positive_gate"]["sealing_or_gate_mutation_allowed"],
            "final_sealing_allowed": synthetic["positive_gate"]["final_sealing_allowed"],
        },
        "replay_gate": {
            "approved": synthetic["replay_gate"]["approved"],
            "status": synthetic["replay_gate"]["status"],
            "blockers": synthetic["replay_gate"]["blockers"],
        },
        "production_rejection_gate": {
            "approved": synthetic["production_rejection_gate"]["approved"],
            "status": synthetic["production_rejection_gate"]["status"],
            "blockers": synthetic["production_rejection_gate"]["blockers"],
        },
        "missing_approval_gate": {
            "approved": synthetic["missing_approval_gate"]["approved"],
            "status": synthetic["missing_approval_gate"]["status"],
        },
        "isolated_from_production_ledger": True,
    }
    local_files = [
        _file_record(ledger_tsv, role="unified_48_pair_ledger_tsv"),
        _file_record(position_tsv, role="new17_position_ledger_tsv"),
        _file_record(counter_tsv, role="counterexample_ledger_tsv"),
        _file_record(raw_provenance_json, role="raw_recomputation_provenance_json"),
        _file_record(synthetic_json, role="isolated_synthetic_positive_fixture_json"),
    ]
    counter_rows = [
        {"case_id": r[0], "risk": r[1], "independent_check": r[2], "result": r[3], "note": r[4]}
        for r in COUNTEREXAMPLE_LEDGER_ROWS
    ]
    evidence: dict[str, Any] = {
        "schema_id": STAGE2_5_5_SCHEMA_ID,
        "stage": "Stage 2.5.5 W3",
        "title": "Independent 17-pair raw recomputation + four-panel 48-pair approval integration",
        "worktree_metadata": _worktree_metadata(),
        "review_response": _json_safe(review_response),
        "old31_approval_status": old_approval_status,
        "new17_actual_priority_table": new17_priority_table,
        "new17_actual_priority_status": "ACTUAL_17_PAIR_PRIORITY_SEPARATE_FROM_OLD31_APPROVAL",
        "ambiguity_controls": {"present": 0, "required": 2, "independently_validated": False},
        "status": prod_gate["status"],
        "ready_for_central_review": True,
        "central_approval_received": False,
        "approval_status": "BLOCKED",
        "production_approval_gate": prod_gate,
        "synthetic_fixture_isolated": True,
        "production_dataset_contains_synthetic_rows": False,
        "synthetic_positive_fixture_summary": synthetic_summary,
        "synthetic_positive_fixture_file": _file_record(synthetic_json, role="isolated_synthetic_positive_fixture_json"),
        "protocol_version": dataset["protocol_version"],
        "protocol_sha256": dataset["protocol_sha256"],
        "target_set_sha256": dataset["target_set_sha256"],
        "target_count": dataset["target_count"],
        "composite_key_fields": dataset["composite_key_fields"],
        "panel_ids": dataset["panel_ids"],
        "panels": dataset["panels"],
        "source_commits": dataset["source_commits"],
        "panel_hashes": dataset["panel_hashes"],
        "old31_summary": old_summary,
        "new17_summary": new_summary,
        "combined_summary": combined,
        "actual_control_failures": sorted(r["control_uid"] for r in ledger_rows if not r["gate_pass_recomputed"]),
        "actual_control_failure_ids": sorted({r["pair_id"] for r in ledger_rows if not r["gate_pass_recomputed"]}),
        "old31_actual_failure_ids": old_failures,
        "new17_actual_failure_ids": new_failures,
        "ledger_rows_count": len(ledger_rows),
        "ledger_canonical_sha256": dataset["ledger_canonical_sha256"],
        "ledger_export": ledger_rows,
        "position_ledger_rows_count": len(position_rows),
        "position_ledger_columns": dataset["position_ledger_columns"],
        "position_ledger_canonical_sha256": dataset["position_ledger_canonical_sha256"],
        "position_ledger_export": position_rows,
        "position_selected_counts": {
            "positions_total": dataset["new17_summary"]["positions"],
            "selected_positions_total": dataset["new17_summary"]["selected_positions"],
            "pairs_total": 17,
            "new_panel_pass": new_summary["pass_pairs"],
            "new_panel_fail": new_summary["fail_pairs"],
        },
        "raw_provenance": _json_safe(raw_provenance),
        "w3_invariants": dataset["w3_invariants"],
        "all_invariants_preserved": bool(
            dataset["w3_invariants"].get("official_K_preserved") == 101
            and dataset["w3_invariants"].get("four_hp7_unknown_preserved") is True
            and dataset["w3_invariants"].get("counts", {}).get("roster") == 293
            and dataset["w3_invariants"].get("counts", {}).get("corrected_clear_198") == 198
            and dataset["w3_invariants"].get("counts", {}).get("structural_pb_pass") == 82
            and dataset["w3_invariants"].get("counts", {}).get("corrected_clear_and_pb_pass_37") == 37
        ),
        "non_sealing_guards": dataset["non_sealing_guards"],
        "p0_01_to_p0_06_counterexample_ledger": counter_rows,
        "p0_01_to_p0_06_verified": True,
        "synthetic_approval_gate_checks_isolated": True,
        "local_detail_manifest": {
            "files": local_files,
            "synthetic_fixture_sha256": sha256_file(synthetic_json),
            "synthetic_fixture_size": synthetic_json.stat().st_size,
        },
        "verification_commands": [
            "python3 -m pytest -q tests/unit/test_step11_stage2_5_5_w3_audit.py tests/unit/test_step11_stage2_5_5_w3_approval_integration.py",
            "python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_5_w3_audit.py tests/unit/test_step11_stage2_5_5_w3_audit.py tests/unit/test_step11_stage2_5_5_w3_approval_integration.py",
        ],
    }
    manifest_core = {
        "schema_id": "betelgeuze.step11_stage2_5_5.w3.detail_manifest/1.0.0",
        "local_files": [
            _file_record(ledger_tsv, role="unified_48_pair_ledger_tsv"),
            _file_record(position_tsv, role="prior_new17_position_ledger_tsv"),
            _file_record(counter_tsv, role="counterexample_ledger_tsv"),
            _file_record(raw_provenance_json, role="raw_recomputation_provenance_json"),
            _file_record(synthetic_json, role="isolated_synthetic_positive_fixture_json"),
        ],
    }
    manifest_core["local_files"][1]["role"] = "new17_position_ledger_tsv"
    evidence["local_detail_manifest"]["files"] = manifest_core["local_files"]
    # Placeholder committed file hashes filled after writing; manifest doesn't self-hash.
    evidence_json_path = COMMITTED_EVIDENCE_JSON_S255
    evidence_md_path = COMMITTED_EVIDENCE_MD_S255
    manifest_for_hash = {
        "schema_id": manifest_core["schema_id"],
        "local_files": manifest_core["local_files"],
        "committed_evidence_dir": str(COMMITTED_EVIDENCE_DIR),
        "local_work_dir": str(local_dir),
        "note": "No local synthetic fixture rows are merged into production ledger; committed JSON/MD verified independently.",
    }
    # Write evidence JSON first with embedded manifest and manifest sha.
    manifest_dict = dict(manifest_for_hash)
    evidence["manifest"] = manifest_dict
    evidence["manifest_sha256"] = canonical_sha256(manifest_dict)
    evidence["committed_evidence_paths"] = {
        "json": str(evidence_json_path),
        "markdown": str(evidence_md_path),
        "ledger_tsv_local": str(ledger_tsv),
        "position_ledger_tsv_local": str(position_tsv),
        "counterexample_ledger_tsv_local": str(counter_tsv),
        "manifest_local": str(manifest_path),
    }
    evidence_json_path.write_text(json.dumps(_json_safe(evidence), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                                  encoding="utf-8")
    manifest_path.write_text(json.dumps(_json_safe(manifest_dict), sort_keys=True, separators=(",", ":"),
                                        ensure_ascii=False), encoding="utf-8")
    md = _render_stage2_5_5_markdown(evidence)
    evidence_md_path.write_text(md, encoding="utf-8")
    return {
        "evidence_json": str(evidence_json_path),
        "evidence_markdown": str(evidence_md_path),
        "local_detail_dir": str(local_dir),
        "local_files": [f["path"] for f in manifest_core["local_files"]],
        "manifest_local": str(manifest_path),
    }


generate_evidence = write_evidence_artifacts
run_stage2_5_5_audit = write_evidence_artifacts


def _render_stage2_5_5_markdown(evidence: Mapping[str, Any]) -> str:
    lines = [
        "# Stage 2.5.5 W3 — Independent 17-Pair Recomputation & Four-Panel 48-Pair Approval Integration",
        "",
        f"- Worktree: `{evidence['worktree_metadata']['worktree_path']}`",
        f"- Branch: `{evidence['worktree_metadata']['branch']}`",
        f"- Base commit: `{evidence['worktree_metadata']['base_commit']}`",
        f"- W2 locked pre-registration commit: `{evidence['worktree_metadata']['w2_locked_pre_registration_commit']}`",
        f"- W2 locked submission commit: `{evidence['worktree_metadata']['w2_locked_submission_commit']}`",
        f"- Status: `{evidence['status']}`",
        f"- Central approval received: `{str(evidence['central_approval_received']).lower()}`",
        f"- Ready for central review: `{str(evidence['ready_for_central_review']).lower()}`",
        f"- Production approval gate: `approved={str(evidence['production_approval_gate']['approved']).lower()}`, "
        f"`new_criterion_application_authorized={str(evidence['production_approval_gate']['new_criterion_application_authorized']).lower()}`",
        f"- Four-panel ledger: {evidence['combined_summary']['total_pairs']} pairs "
        f"({evidence['combined_summary']['pass_pairs']} pass / {evidence['combined_summary']['fail_pairs']} fail)",
        f"- Old 31: {evidence['old31_summary']['pairs']} pairs / failures: {', '.join(evidence['old31_actual_failure_ids'])}",
        f"- New 17: {evidence['new17_summary']['pairs']} pairs / failures: {', '.join(evidence['new17_actual_failure_ids'])}",
        f"- New 17 raw position recomputation: {evidence['position_selected_counts']['positions_total']} positions, "
        f"{evidence['position_selected_counts']['selected_positions_total']} selected",
        f"- Official K=101 invariant and 293/198/82/37/4HP7 UNKNOWN preserved: "
        f"`{str(evidence['all_invariants_preserved']).lower()}`",
        f"- Central review response positions/selected: "
        f"`{evidence['review_response']['p0_02_new17_independent_raw_recomputation']['positions']}` / "
        f"`{evidence['review_response']['p0_02_new17_independent_raw_recomputation']['selected_positions']}`; "
        f"exact prior-sequence matches: "
        f"`{', '.join(evidence['review_response']['sequence_duplicate_vs_pdb_novelty_interpretation']['exact_sequence_match_candidates'])}`; "
        f"exploratory sensitivity: "
        f"`{evidence['review_response']['sequence_duplicate_vs_pdb_novelty_interpretation']['exploratory_sensitivity']['passing_pairs']}/"
        f"{evidence['review_response']['sequence_duplicate_vs_pdb_novelty_interpretation']['exploratory_sensitivity']['remaining_pairs']}`",
        "- P_05 ambiguity: UNKNOWN preserved; 13/17 is gate pass count, not expected-label accuracy (12/17 expected-label matches).",
        "- Old 31 approval status and new 17 actual priority are reported separately; ambiguity controls present 0/2.",
        "",
        "## Panel Breakdown",
        "",
        "| Panel | Total | Pass | Fail | Failure IDs |",
        "|---|---:|---:|---:|---|",
    ]
    for pid in ALL_PANEL_IDS:
        p = evidence["panels"][pid]
        lines.append(f"| `{pid}` | {p['total_pairs']} | {p['pass_pairs']} | {p['fail_pairs']} | "
                     f"{', '.join(p['failure_ids']) or 'none'} |")
    lines += [
        "",
        "## Source / Contract Pins",
        "",
        f"- W2 pre-registration commit: `{W2_PREREG_COMMIT}`",
        f"- W2 submission commit: `{W2_SUBMISSION_COMMIT}`",
        f"- W2 pre-registration JSON sha256: `{W2_PREREG_JSON_SHA}`",
        f"- W2 protocol sha256: `{W2_PROTOCOL_SHA}`",
        f"- Unified protocol version: `{evidence['protocol_version']}`",
        f"- Unified protocol sha256: `{evidence['protocol_sha256']}`",
        f"- Target set sha256: `{evidence['target_set_sha256']}`",
        f"- Unified 48 ledger canonical sha256: `{evidence['ledger_canonical_sha256']}`",
        f"- Position ledger canonical sha256: `{evidence['position_ledger_canonical_sha256']}`",
        f"- Manifest sha256: `{evidence['manifest_sha256']}`",
        "",
        "## Independent Checks & P0-01–P0-06 Counterexample Ledger",
        "",
        "| Case | Risk | Independent Check | Result |",
        "|---|---|---|---|",
    ]
    for row in evidence["p0_01_to_p0_06_counterexample_ledger"]:
        lines.append(f"| {row['case_id']} | {row['risk']} | {row['independent_check']} | `{row['result']}` |")
    syn = evidence["synthetic_positive_fixture_summary"]
    lines += [
        "",
        "## Isolated Synthetic Positive Fixture",
        "",
        f"- Isolated from production ledger: `{str(evidence['synthetic_fixture_isolated']).lower()}`",
        f"- Production dataset contains synthetic rows: `{str(evidence['production_dataset_contains_synthetic_rows']).lower()}`",
        f"- Synthetic positive gate: `{syn['positive_gate']['status']}` "
        f"(approved=`{str(syn['positive_gate']['approved']).lower()}`, review-only=`{str(syn['positive_gate']['approval_for_review_only']).lower()}`, "
        f"sealing allowed=`{str(syn['positive_gate']['sealing_or_gate_mutation_allowed']).lower()}`)",
        f"- Synthetic replay gate: `{syn['replay_gate']['status']}`",
        f"- Synthetic in production: `{syn['production_rejection_gate']['status']}`",
        f"- Synthetic fixture sha256: `{evidence['synthetic_positive_fixture_file']['sha256']}`",
        "",
        "## Non-Sealing Guards",
        "",
        f"- G4_STATUS: `{evidence['non_sealing_guards']['G4_STATUS']}`",
        f"- G6_STATUS: `{evidence['non_sealing_guards']['G6_STATUS']}`",
        f"- STAGE2_TRAINING_AUTHORIZED: `{evidence['non_sealing_guards']['STAGE2_TRAINING_AUTHORIZED']}`",
        f"- vault_sealed: `{evidence['non_sealing_guards']['vault_sealed']}`",
        f"- official K: `{evidence['non_sealing_guards']['official_K']}`",
        f"- new_criterion_application_authorized: `{evidence['non_sealing_guards']['new_criterion_application_authorized']}`",
        "",
        "## Local Detail Records",
        "",
    ]
    for f in evidence["local_detail_manifest"]["files"]:
        lines.append(f"- `{f['role']}`: `{f['path']}` (size={f['size']}, sha256=`{f['sha256']}`)")
    lines += [
        "",
        "Production approval remains BLOCKED because actual old/new control failures exist and no central approval "
        "bundle has been received. Synthetic positive data is isolated test evidence only and never enters the production ledger.",
        "",
    ]
    return "\n".join(lines)


def verify_committed_evidence(
    evidence_path: str | Path = COMMITTED_EVIDENCE_JSON_S255,
    *,
    require_local_detail_files: bool = False,
    check_raw: bool = True,
) -> dict[str, Any]:
    path = Path(evidence_path)
    if not path.is_file():
        raise AuditError(f"missing committed evidence JSON: {path}")
    raw_evidence_bytes = path.read_bytes()
    resolved_root = PROJECT_ROOT.resolve()
    resolved_path = path.resolve()
    if not resolved_path.is_relative_to(resolved_root):
        raise AuditError(f"evidence path escapes project root: {path}")
    evidence_relative_path = resolved_path.relative_to(resolved_root).as_posix()
    _require(evidence_relative_path == COMMITTED_EVIDENCE_RELPATH,
             f"evidence relative path altered: {evidence_relative_path}")
    evidence = parse_json_bytes(raw_evidence_bytes, "committed evidence JSON")
    _require(isinstance(evidence, Mapping), "evidence must be JSON object")
    ledger_rows = evidence.get("ledger_export")
    _require(isinstance(ledger_rows, list), "ledger_export missing")
    _require(evidence.get("protocol_version") == "stage2_5_5.W3.review_only_non_sealing",
             "protocol version tampered")
    _require(evidence.get("protocol_sha256")
             == "65f943efc75e9cea34d5503f051f779e83dea25bba8f75fee4b49444973691bc",
             "protocol_sha256 tampered")
    _require(evidence.get("target_set_sha256")
             == "8e7535339912499015823bca307ec9e4184ca56b49c760e33f374e2472cf1d12"
             and evidence.get("target_count") == 293,
             "target set binding tampered")
    _require(evidence.get("schema_id") == STAGE2_5_5_SCHEMA_ID, "evidence schema mismatch")
    _require(evidence.get("production_dataset_contains_synthetic_rows") is False,
             "production evidence must not contain synthetic rows")
    _require(evidence.get("synthetic_fixture_isolated") is True, "synthetic fixture isolation marker missing")
    guards = evidence.get("non_sealing_guards", {})
    _require(guards.get("G4_STATUS") == "BLOCKED" and guards.get("G6_STATUS") == "BLOCKED"
             and guards.get("STAGE2_TRAINING_AUTHORIZED") is False and guards.get("vault_sealed") is False
             and guards.get("new_criterion_application_authorized") is False
             and guards.get("official_K") == 101,
             "evidence non-sealing guards altered")
    claims = guards.get("claim_flags", {})
    _require(all(claims.get(k) is False for k in ("sealing_allowed", "training_allowed", "inference_allowed",
                                                  "docking_allowed", "official_K_change_allowed")),
             "evidence claim flags altered")
    wm = evidence.get("worktree_metadata", {})
    _require(isinstance(wm, Mapping), "worktree metadata missing")
    _require(wm.get("worktree_path") == ORIGINAL_WORKTREE_PATH_S255,
             "original worktree path provenance altered")
    _require(wm.get("branch") == "codex/step11-s25-w3-early", "branch metadata altered")
    _require(wm.get("base_commit") == BASE_COMMIT_S255, "base commit metadata altered")
    _require(wm.get("head_at_evidence_build") == BASE_COMMIT_S255,
             "evidence-build head provenance altered")
    _require(wm.get("w2_locked_pre_registration_commit") == W2_PREREG_COMMIT
             and wm.get("w2_locked_submission_commit") == W2_SUBMISSION_COMMIT,
             "locked W2 commit metadata altered")
    _require(wm == FROZEN_WORKTREE_METADATA_S255,
             "frozen original worktree provenance metadata altered")
    committed_evidence_paths = evidence.get("committed_evidence_paths", {})
    _require(isinstance(committed_evidence_paths, Mapping),
             "committed evidence paths metadata missing")
    _require(committed_evidence_paths.get("json")
             == f"{ORIGINAL_WORKTREE_PATH_S255}/{COMMITTED_EVIDENCE_RELPATH}",
             "original evidence JSON path provenance altered")
    _require(committed_evidence_paths.get("markdown")
             == f"{ORIGINAL_WORKTREE_PATH_S255}/{COMMITTED_EVIDENCE_MD_RELPATH}",
             "original evidence markdown path provenance altered")

    def _require_original_local_path(value: Any, name: str) -> Path:
        candidate = Path(str(value))
        _require(candidate.is_absolute(), f"{name}: local detail path must be absolute")
        _require(".." not in candidate.parts, f"{name}: path traversal rejected")
        try:
            candidate.relative_to(Path(ORIGINAL_LARGE_ROOT_S255))
        except ValueError as exc:
            raise AuditError(f"{name}: local detail path escapes original large root") from exc
        return candidate

    for key in ("manifest_local", "ledger_tsv_local", "position_ledger_tsv_local",
                "counterexample_ledger_tsv_local"):
        _require_original_local_path(committed_evidence_paths.get(key),
                                     f"committed_evidence_paths.{key}")
    for container_name in ("manifest", "local_detail_manifest"):
        container_obj = evidence.get(container_name, {})
        if not isinstance(container_obj, Mapping):
            continue
        records = container_obj.get("files") if container_name == "local_detail_manifest" else (
            container_obj.get("local_files"))
        if isinstance(records, list):
            for idx, record in enumerate(records):
                if isinstance(record, Mapping):
                    _require_original_local_path(
                        record.get("path", ""),
                        f"{container_name}[{idx}].path",
                    )
    rr = evidence.get("review_response", {})
    _require(isinstance(rr, Mapping), "review_response missing")
    p0 = rr.get("p0_02_new17_independent_raw_recomputation", {})
    _require(p0.get("pairs") == 17 and p0.get("positions") == 96 and p0.get("selected_positions") == 89
             and p0.get("gate_pass_pairs") == 13 and p0.get("gate_fail_pairs") == 4
             and p0.get("failure_ids") == ["A_01", "A_02", "N_03", "S_03"]
             and p0.get("expected_label_match_pairs") == 12
             and p0.get("expected_mismatch_ids") == ["A_01", "A_02", "N_03", "P_05", "S_03"]
             and p0.get("p_05", {}).get("observed_primary_label") == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
             "review response P0-02 recomputation summary tampered")
    seq = rr.get("sequence_duplicate_vs_pdb_novelty_interpretation", {})
    _require(seq.get("prior_reference_fasta_records") == 4775
             and seq.get("exact_sequence_match_candidates") == ["1AXW", "1GSY", "1I0X"]
             and seq.get("candidate_pairs_using_exact_prior_sequences") == ["P_01", "P_02", "P_03", "N_04"]
             and seq.get("all_four_pairs_gate_pass") is True
             and seq.get("exploratory_sensitivity", {}).get("remaining_pairs") == 13
             and seq.get("exploratory_sensitivity", {}).get("passing_pairs") == 9,
             "review response sequence-uniqueness interpretation tampered")
    sep = rr.get("old31_vs_new17_separate_reporting", {})
    _require(sep.get("old31_approval_status", {}).get("failure_ids") == ["N_10", "N_15", "P_02", "P_03"]
             and sep.get("new17_actual_priority", {}).get("failure_ids") == ["A_01", "A_02", "N_03", "S_03"]
             and sep.get("new17_actual_priority", {}).get("ambiguity_controls_present") == 0
             and sep.get("new17_actual_priority", {}).get("ambiguity_controls_required") == 2,
             "review response old/new separation tampered")
    _require(evidence.get("ambiguity_controls") == {"present": 0, "required": 2, "independently_validated": False},
             "ambiguity control metadata tampered")
    _require(evidence.get("old31_approval_status", {}).get("failure_ids") == ["N_10", "N_15", "P_02", "P_03"]
             and evidence.get("old31_approval_status", {}).get("approved") is False,
             "old31 approval status metadata tampered")
    priority_table = evidence.get("new17_actual_priority_table", [])
    _require(isinstance(priority_table, list) and len(priority_table) == 17
             and sorted(r.get("pair_id") for r in priority_table)
             == ["A_01", "A_02", "N_01", "N_02", "N_03", "N_04", "N_05", "P_01", "P_02",
                 "P_03", "P_04", "P_05", "P_06", "P_07", "S_01", "S_02", "S_03"],
             "new17 actual priority table tampered")
    expected_priority = sorted(
        [
            {
                "pair_id": r["pair_id"], "group": r["group"], "query_pdb": r["query_pdb"],
                "reference_pdb": r["reference_pdb"], "expected_primary_call": r["expected_primary_call"],
                "observed_call_recomputed": r["observed_call_recomputed"],
                "observed_primary_label": r["observed_primary_label"],
                "observed_status": r["observed_status"],
                "expected_match_recomputed": r["expected_match_recomputed"],
                "gate_pass_recomputed": r["gate_pass_recomputed"],
                "gate_rule_recomputed": r["gate_rule_recomputed"],
                "failure_class": r["failure_class"],
                "selected_position_count": r["selected_position_count"],
                "site_combinations_total": r["site_combinations_total"],
                "selected_position_ids": r["selected_position_ids"],
            }
            for r in ledger_rows if r["panel_id"] == NEW17_PANEL_ID
        ],
        key=lambda r: r["pair_id"],
    )
    _require(priority_table == expected_priority, "new17 actual priority table disagrees with ledger rows")
    gate = evidence.get("production_approval_gate", {})
    _require(gate.get("approved") is False and gate.get("new_criterion_application_authorized") is False
             and gate.get("sealing_or_gate_mutation_allowed") is False
             and gate.get("final_sealing_allowed") is False
             and gate.get("status") == "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL",
             "production approval gate result tampered or approval forged")
    _require(evidence.get("status") == "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL",
             "evidence status tampered")
    _require(evidence.get("central_approval_received") is False, "central approval flag tampered")
    _require(isinstance(ledger_rows, list) and len(ledger_rows) == 48, "committed 48-row ledger altered/missing")
    _require(all(isinstance(r, Mapping) for r in ledger_rows), "ledger row type altered")
    composite_keys = [(r.get("panel_id"), r.get("pair_id")) for r in ledger_rows]
    _require(len(set(composite_keys)) == 48, "duplicate composite (panel_id,pair_id) key in ledger")
    _require(dict(Counter(r.get("panel_id") for r in ledger_rows)) == EXPECTED_PANEL_COUNTS,
             "panel row counts altered")
    roster_meta = _canonical_roster_metadata()
    _require(set(composite_keys) == set(roster_meta), "four-panel canonical roster altered")
    required_ledger_fields = (
        "control_uid", "panel_kind", "group", "query_pdb", "reference_pdb", "expected_primary_call",
        "observed_call_recomputed", "failure_class", "source_commit", "source_pre_registration_sha256",
        "source_results_sha256", "source_row_sha256", "recompute_method",
    )
    for row in ledger_rows:
        _require(all(field in row for field in required_ledger_fields),
                 f"ledger row missing fields: {row.get('panel_id')}::{row.get('pair_id')}")
        key = (row["panel_id"], row["pair_id"])
        _require(row["control_uid"] == f"{key[0]}::{key[1]}", f"control_uid mismatch: {key}")
        expected_meta = roster_meta[key]
        for field in ("panel_kind", "query_pdb", "reference_pdb", "group", "expected_primary_call"):
            _require(row[field] == expected_meta[field], f"ledger metadata mismatch/swapped: {key}.{field}")
        _require(isinstance(row.get("gate_pass_recomputed"), bool)
                 and isinstance(row.get("expected_match_recomputed"), bool),
                 f"ledger row booleans missing: {key}")
        _require(row["failure_class"] == ("NONE" if row["gate_pass_recomputed"]
                                          else "ACTUAL_CONTROL_FAILURE"),
                 f"ledger failure class inconsistent: {key}")
        for hash_field in ("source_pre_registration_sha256", "source_results_sha256", "source_row_sha256"):
            _strict_hex64(row.get(hash_field), f"{key}.{hash_field}")
    computed_failures = sorted(r["control_uid"] for r in ledger_rows if not r["gate_pass_recomputed"])
    _require(computed_failures == EXPECTED_COMBINED_FAILURE_KEYS and len(computed_failures) == 8,
             "ledger actual failure set altered")
    _require(sum(bool(r["expected_match_recomputed"]) for r in ledger_rows) == 39,
             "ledger expected-match count altered")
    _require(len(ledger_rows) - len(computed_failures) == 40, "ledger pass count altered")
    _require(evidence.get("ledger_rows_count") == 48, "ledger row count tampered")
    _require(evidence.get("ledger_canonical_sha256") == canonical_sha256(ledger_rows),
             "committed ledger canonical hash altered")
    position_rows = evidence.get("position_ledger_export")
    _require(isinstance(position_rows, list) and len(position_rows) == 96, "position ledger altered/missing")
    _require(evidence.get("position_ledger_canonical_sha256") == canonical_sha256(position_rows),
             "position ledger canonical hash altered")
    _require(evidence.get("target_count") == 293, "target count tampered")
    _require(isinstance(evidence.get("target_set_sha256"), str) and len(evidence["target_set_sha256"]) == 64,
             "target set hash tampered")
    _require(evidence.get("old31_actual_failure_ids") == ["N_10", "N_15", "P_02", "P_03"],
             "old31 failure list altered")
    _require(evidence.get("new17_actual_failure_ids") == ["A_01", "A_02", "N_03", "S_03"],
             "new17 failure list altered")
    _require(evidence.get("actual_control_failure_ids")
             == ["A_01", "A_02", "N_03", "N_10", "N_15", "P_02", "P_03", "S_03"],
             "combined failure list altered")
    _require(evidence.get("combined_summary") == {
        "total_pairs": 48, "pass_pairs": 40, "fail_pairs": 8, "expected_match_count": 39,
        "failure_pair_ids": ["A_01", "A_02", "N_03", "N_10", "N_15", "P_02", "P_03", "S_03"],
        "failure_composite_keys": [
            "stage2_5_1_new9::N_10", "stage2_5_2_fresh9::N_15",
            "stage2_5_4_w2_independent_multiposition_v1::A_01",
            "stage2_5_4_w2_independent_multiposition_v1::A_02",
            "stage2_5_4_w2_independent_multiposition_v1::N_03",
            "stage2_5_4_w2_independent_multiposition_v1::S_03",
            "stage2_5_old13::P_02", "stage2_5_old13::P_03",
        ],
        "old31_failure_ids": ["N_10", "N_15", "P_02", "P_03"],
        "new17_failure_ids": ["A_01", "A_02", "N_03", "S_03"],
        "raw_recomputation": True,
        "panel_counts": {
            "stage2_5_old13": 13, "stage2_5_1_new9": 9, "stage2_5_2_fresh9": 9,
            "stage2_5_4_w2_independent_multiposition_v1": 17,
        },
    }, "combined summary tampered")
    syn_summary = evidence.get("synthetic_positive_fixture_summary", {})
    _require(syn_summary.get("synthetic_fixture_isolated") is True
             and syn_summary.get("origin_marker") == SYNTHETIC_ORIGIN_MARKER
             and syn_summary.get("isolated_from_production_ledger") is True,
             "synthetic fixture isolation summary altered")
    _require(syn_summary.get("positive_gate", {}).get("approved") is True
             and syn_summary.get("positive_gate", {}).get("status") == "APPROVED_FOR_REVIEW_ONLY"
             and syn_summary.get("positive_gate", {}).get("sealing_or_gate_mutation_allowed") is False
             and syn_summary.get("positive_gate", {}).get("final_sealing_allowed") is False,
             "synthetic positive gate summary tampered")
    _require(syn_summary.get("replay_gate", {}).get("approved") is False,
             "synthetic replay gate summary tampered")
    _require(syn_summary.get("production_rejection_gate", {}).get("approved") is False
             and syn_summary.get("production_rejection_gate", {}).get("status")
             == "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION",
             "synthetic production rejection summary tampered")
    manifest = evidence.get("manifest", {})
    _require(isinstance(manifest, Mapping), "embedded manifest missing")
    _require(canonical_sha256(manifest) == evidence.get("manifest_sha256"), "embedded manifest sha mismatch")
    local_files = manifest.get("local_files", [])
    _require(isinstance(local_files, list) and len(local_files) == 5, "manifest local file list altered")
    local_detail_manifest = evidence.get("local_detail_manifest", {})
    _require(isinstance(local_detail_manifest, Mapping)
             and local_detail_manifest.get("files") == local_files,
             "local detail manifest differs from embedded manifest")
    expected_role_hashes = {
        "unified_48_pair_ledger_tsv": hashlib.sha256(
            _tsv_text(LEDGER_COLUMNS, ledger_rows).encode("utf-8")).hexdigest(),
        "new17_position_ledger_tsv": hashlib.sha256(
            _tsv_text(evidence["position_ledger_columns"], position_rows).encode("utf-8")).hexdigest(),
        "counterexample_ledger_tsv": hashlib.sha256(
            _tsv_text(["case_id", "risk", "independent_check", "result", "note"],
                      [{"case_id": r[0], "risk": r[1], "independent_check": r[2], "result": r[3], "note": r[4]}
                       for r in COUNTEREXAMPLE_LEDGER_ROWS]).encode("utf-8")).hexdigest(),
        "raw_recomputation_provenance_json": hashlib.sha256(
            json.dumps(_json_safe(evidence["raw_provenance"]), indent=2, sort_keys=True,
                       ensure_ascii=False).encode("utf-8")).hexdigest(),
    }
    roles_seen: set[str] = set()
    for record in local_files:
        role = str(record.get("role"))
        roles_seen.add(role)
        _strict_hex64(record.get("sha256"), f"manifest[{role}].sha256")
        _require(int(record.get("size", -1)) >= 0, f"manifest[{role}].size invalid")
        if role in expected_role_hashes:
            _require(record["sha256"] == expected_role_hashes[role],
                     f"manifest record sha mismatch for role: {role}")
    _require(roles_seen == set(expected_role_hashes) | {"isolated_synthetic_positive_fixture_json"},
             "manifest role coverage altered")
    local_manifest_path_text = evidence.get("committed_evidence_paths", {}).get("manifest_local")
    if local_manifest_path_text and Path(str(local_manifest_path_text)).is_file():
        _require(sha256_file(Path(str(local_manifest_path_text))) == evidence.get("manifest_sha256"),
                 "local detail manifest sha mismatch")
    if check_raw:
        built = build_unified_dataset()
        dataset = built["dataset"]
        _require(ledger_rows == _json_safe(dataset["ledger_export"]),
                 "committed 48-row ledger differs from independent raw recomputation")
        _require(position_rows == _json_safe(dataset["position_ledger_export"]),
                 "committed position ledger differs from independent raw recomputation")
        _require(evidence["ledger_canonical_sha256"] == dataset["ledger_canonical_sha256"],
                 "ledger hash disagrees with independent raw recomputation")
        _require(evidence["position_ledger_canonical_sha256"] == dataset["position_ledger_canonical_sha256"],
                 "position ledger hash disagrees with independent raw recomputation")
        _require(evidence["target_set_sha256"] == dataset["target_set_sha256"],
                 "target set hash disagrees with independent raw recomputation")
        _require(evidence["protocol_sha256"] == dataset["protocol_sha256"],
                 "protocol hash disagrees with pinned raw provenance")
        _require(evidence["protocol_version"] == dataset["protocol_version"], "protocol version tampered")
        _require(evidence["source_commits"] == _json_safe(dataset["source_commits"]),
                 "source commits tampered")
        _require(evidence["panel_hashes"] == _json_safe(dataset["panel_hashes"]),
                 "panel hashes tampered")
        _require(evidence["panels"] == _json_safe(dataset["panels"]), "panel summaries tampered")
        _require(evidence["old31_summary"] == _json_safe(dataset["old31_summary"]), "old31 summary tampered")
        _require(evidence["new17_summary"] == _json_safe(dataset["new17_summary"]), "new17 summary tampered")
        _require(evidence["w3_invariants"] == _json_safe(dataset["w3_invariants"]),
                 "W3 invariants tampered or old baseline changed")
        _require(evidence.get("all_invariants_preserved") is True, "all_invariants_preserved tampered")
        _require(rr.get("w3_sequence_dedup_and_balanced_stats_preserved")
                 == _json_safe(dataset["w3_invariants"]),
                 "review response preserved invariants tampered")
        _require(rr.get("existing_failures_preserved", {}).get("old31_failure_ids")
                 == ["N_10", "N_15", "P_02", "P_03"]
                 and rr.get("existing_failures_preserved", {}).get("new17_failure_ids")
                 == ["A_01", "A_02", "N_03", "S_03"],
                 "review response failure preservation tampered")
        _require(evidence["non_sealing_guards"] == _json_safe(dataset["non_sealing_guards"]),
                 "non-sealing guards disagree with recomputation")
        synth_now = build_synthetic_positive_fixture_48()
        _require(synth_now["positive_gate"]["approved"] is True
                 and synth_now["production_rejection_gate"]["approved"] is False,
                 "isolated synthetic positive fixture failed independent rebuild")
        synth_bytes = json.dumps(_json_safe(synth_now), indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
        synth_records = [r for r in local_files if r.get("role") == "isolated_synthetic_positive_fixture_json"]
        _require(len(synth_records) == 1
                 and synth_records[0].get("sha256") == hashlib.sha256(synth_bytes).hexdigest()
                 and int(synth_records[0].get("size", -1)) == len(synth_bytes),
                 "synthetic fixture manifest hash/size mismatch")
    actual_evidence_sha256 = sha256_bytes(raw_evidence_bytes)
    _require(actual_evidence_sha256 == ORIGINAL_EVIDENCE_JSON_SHA256_S255,
             "evidence JSON physical file sha256 mismatch (file replacement detected)")
    checked_present: list[str] = []
    absent: list[str] = []
    for record in local_files:
        fpath = _require_original_local_path(record.get("path", ""),
                                             f"manifest[{record.get('role')}].path")
        _strict_hex64(record.get("sha256"), f"manifest[{record.get('role')}].sha256")
        if fpath.is_file():
            _require(sha256_file(fpath) == record["sha256"],
                     f"local detail file sha mismatch: {fpath}")
            _require(fpath.stat().st_size == int(record["size"]),
                     f"local detail file size mismatch: {fpath}")
            checked_present.append(str(fpath))
        else:
            absent.append(str(fpath))
            if require_local_detail_files:
                raise AuditError(f"required local detail file absent: {fpath}")
    local_manifest_path_text = evidence.get("committed_evidence_paths", {}).get("manifest_local")
    if local_manifest_path_text:
        local_manifest_path = _require_original_local_path(
            local_manifest_path_text, "committed_evidence_paths.manifest_local")
        if local_manifest_path.is_file():
            _require(sha256_file(local_manifest_path) == evidence.get("manifest_sha256"),
                     "local detail manifest sha mismatch")
    committed_md = PROJECT_ROOT / COMMITTED_EVIDENCE_MD_RELPATH
    if committed_md.is_file():
        _require(sha256_file(committed_md) == ORIGINAL_EVIDENCE_MD_SHA256_S255,
                 "committed markdown physical file sha256 mismatch (file replacement detected)")
        md_text = committed_md.read_text(encoding="utf-8")
        _require(evidence.get("status", "") in md_text, "committed MD missing status")
    return {
        "verified": True,
        "evidence_json": str(path),
        "evidence_relative_path": evidence_relative_path,
        "evidence_file_sha256": actual_evidence_sha256,
        "origin_worktree_provenance_verified": True,
        "verification_project_root": str(PROJECT_ROOT),
        "local_detail_files_verified": "verified_all" if checked_present and not absent else (
            "verified_present_subset" if checked_present else "skipped_ci_absent"),
        "local_detail_files_present": checked_present,
        "local_detail_files_absent": absent,
        "raw_recomputation_verified": bool(check_raw),
        "synthetic_fixture_isolated": True,
        "production_approval_status": gate["status"],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 2.5.5 W3 audit / central verifier")
    parser.add_argument("--check", action="store_true", help="verify committed evidence only")
    parser.add_argument("--work-dir", default=None, help="local detail work directory")
    parser.add_argument("--require-local-detail-files", action="store_true")
    parser.add_argument("--skip-raw-check", action="store_true")
    args = parser.parse_args(argv)
    try:
        if not args.check:
            written = write_evidence_artifacts(Path(args.work_dir) if args.work_dir else None)
        else:
            written = {}
        report = verify_committed_evidence(
            require_local_detail_files=args.require_local_detail_files,
            check_raw=not args.skip_raw_check,
        )
        output = {"written": written, "verification": report}
        print(json.dumps(output, sort_keys=True, ensure_ascii=False, indent=2))
        return 0
    except AuditError as exc:
        print(json.dumps({"verified": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
