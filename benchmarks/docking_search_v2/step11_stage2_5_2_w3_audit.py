#!/usr/bin/env python3
"""Stage 2.5.2 W3 — P0 51->37 correction and dual W2 evidence linkage.

This worker preserves all Stage 2.5 / 2.5.1 artifacts and corrects only the
additive W3 aggregate post-processing:

* prior_sequence_clear and prior_clear_198 must include diagnostic_short_hold;
  the Stage 2.5 roster has 21 such rows (219 reported -> 198 corrected; 51
  reported+PB-pass -> 37 corrected+PB-pass; 14 of the 21 pass PB).
* Span B sequence connectivity is recomputed over *selected* structures only
  (573 baseline + the chosen early-candidate subset) so excluded structures
  cannot act as intermediate bridges; diagnostic counts stay separate from
  the official K=101.
* old W2 81cc49164 (11/13, P_02/P_03 fail) and follow-up W2 7d2fb5d5c
  (8/9, N_10 fails) are independently re-verified from pinned git blobs:
  schema A and schema B, raw control metrics, 97-case / 431-hit baseline and
  alternative/updated tables. Approval verification also requires a
  cryptographically anchored central bundle binding protocol, target set,
  both W2 commits/bundles, controls PASS, pocket integrity PASS, and one-time
  ledger use. A synthetic positive fixture exercises that path; the worker
  never issues an approval and never unlocks G4/G6/sealing/training/K.

No torch, inference, docking, training, vault write, network, merge or push.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parents[1]
_EVIDENCE_DIR = _MODULE_DIR / "evidence" / "step11_stage2_5_2" / "w3"
_DEFAULT_WORK_ROOT = (
    Path.home() / ".betelgeuze" / "benchmarks" / "step11_stage2_5_2" / "w3"
)
_STAGE2_5_ROOT = _MODULE_DIR / "evidence" / "step11_stage2_5"
_STAGE2_5_1_ROOT = _MODULE_DIR / "evidence" / "step11_stage2_5_1"
_STAGE2_4_ROOT = _MODULE_DIR / "evidence" / "step11_stage2_4"
_STAGE2_2_ROOT = Path.home() / ".betelgeuze/benchmarks/step11_stage2_2"

_PRIOR_W3_ROSTER = _STAGE2_5_ROOT / "w3/early_candidates_293.tsv"
_PRIOR_STRUCTURE_TSV = (
    _STAGE2_5_1_ROOT / "w3/early_candidates_293_structure.tsv"
)
_PRIOR_AUDIT_JSON = (
    _STAGE2_5_1_ROOT / "w3/central_and_structure_audit.json"
)
_PRIOR_W3_JSON = _STAGE2_5_ROOT / "w3/early_candidates_audit.json"
_PRIOR_BASELINE_FASTA = (
    Path.home()
    / ".betelgeuze/benchmarks/step11_stage2_protocol_v2/option_a/fasta"
    / "all_years_prefilter_unique_sequences.fasta"
)
_PRIOR_PRELIM_META = (
    Path.home()
    / ".betelgeuze/benchmarks/step11_stage2_5/w3/mmseqs/preliminary_573_293"
    / "self_span_search.meta.json"
)
_PRIOR_SELF_SPAN_TSV = _PRIOR_PRELIM_META.with_name("self_span_search.tsv")
_PRIOR_COORD_DIR = (
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_5_1/w3/mmcif"
)
_PRIOR_SELECTION_PLAN = (
    Path.home()
    / ".betelgeuze/benchmarks/step11_stage2_5/w2/prior_selection_plan.json"
)
_ALL_573_TSV = _STAGE2_4_ROOT / "all_573.tsv"
_BASELINE_MANIFEST = (
    _STAGE2_2_ROOT / "frozen_population_1801_manifest.json"
)
_OPTION_A_FASTA = (
    Path.home()
    / ".betelgeuze/benchmarks/step11_stage2_3/analysis/frozen_manifest"
    / "frozen_option_a_1801_sequences.fasta"
)
_PROTOCOL_SHA256 = (
    "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"
)
_ROSTER_DIGEST = (
    "5336777060977cbfda4b734f27ba25cfec97fa0d0f08174b1842df88cbbc7cfd"
)
_OLD_W2_COMMIT = "81cc4916417178b130b46ca5f477165614ab0311"
_FOLLOWUP_W2_COMMIT = "7d2fb5d5c523ad05541b47c8eed2f1055a27a7da"
_OLD_W2_BASE = "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2"
_FOLLOWUP_W2_BASE = (
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2"
)
_APPROVAL_BUNDLE_SCHEMA = (
    "betelgeuze.step11_stage2_5_2.w3_dual_w2_central_approval/1.0.0"
)
_AUDIT_SCHEMA = "betelgeuze.step11_stage2_5_2.w3_audit/1.0.0"
_NON_SEALING = {
    "locked_v1_exists": False,
    "vault_sealed": False,
    "STAGE2_TRAINING_AUTHORIZED": False,
    "G4_STATUS": "BLOCKED",
    "G6_STATUS": "BLOCKED",
    "claim_flags": {
        "calibrated": False,
        "claim_safe": False,
        "product_qualified": False,
        "scientific_validity_green": False,
        "scientifically_validated": False,
    },
}
_OLD_W2_FILE_HASHES = {
    "REPORT.ko.md": "2cfc876eb5ad0c7863f1bfc8b9219093b0c5b9249c38f2faa522e285f3574c4f",
    "pocket_audit_summary.json": "e808be561bbc96f6391fa0c36a3f002cde679fdc8d51523ff98d2437ffc813f6",
    "pocket_cases.tsv": "e6a193cdb84198ef85a922b1f5c2af37bc56f62525125ab5266e7e55e7f94e9d",
    "pocket_clusters.tsv": "de42396b83798ebb88eca8afd257ace6130a9ab97f4e010a930000df87a8046d",
    "pocket_controls.tsv": "edf250ea4f4a8d9d1b9fdfc9a6ffbbc58cdf8788366896df52ac4ff026851fbd",
    "pocket_hits.tsv": "332b401f443ddb0746432ab11471206c201dce5596f104fcdad705c680600b8d",
    "pre_registration.json": "1bb2522cb31b19c8dfcb88a3fd22c00af16019f645a9003442cd77d4418b1824",
    "pre_registration_amendment_1.json": "b42f5be169ae4392926aa78bcdc0847c89869f9c129de7b34b664250eb597c53",
}
_FOLLOWUP_W2_FILE_HASHES = {
    "REPORT.ko.md": "7a5b24aa8b607f10436809109417b484c55cf9f5fd2df2c32175e0fd9011e923",
    "alternative_hit_results.tsv": "54746f3c60a45f5768b1432e4635ec2c261246a97a07e2708036703144962adc",
    "alternative_reference_alt_results.tsv": "9df1ae07dbf4b9aef546630e9a83b44f0236b3408b9d8c33898b113d36e8ce5a",
    "control_ligand_positions.tsv": "e80390aeca2fc99b920ef6c43434209fc1ca10df509e9479919b8c9174632eb8",
    "followup_summary.json": "6921f3f94caf48f82276f7ee1250f29adcb42e73c697d3d707af469226387de8",
    "new_control_results.tsv": "dc72e483c6bf26d73ff3c76bbc316341b0d054c1eb41a771bf31381717e4c9ff",
    "p02_p03_diagnostics.json": "3edd519a6ae1642274e4b0b2847e6266388d2fe01ca99e4c4714fbe42025a611",
    "p02_p03_diagnostics.tsv": "30be1862a67459db0b58c85558335bae163c86cdfada26f0c45a52b349c8d32f",
    "pocket_audit_summary.json": "6921f3f94caf48f82276f7ee1250f29adcb42e73c697d3d707af469226387de8",
    "pre_registration.json": "e64afc52ad014388fc36f6aec3d406e924c11466ddb31c4cdf4d2e8ee4ac98d1",
    "updated_case_results.tsv": "46c68f595b7df95e9f76db9df87c62e9b1717fb528d461e1ead5dad7e585fbe5",
    "updated_cluster_results.tsv": "ff5b90623c6bfe991b245b5e2615d4915090b811d15edb680c7b539d08d324a0",
    "updated_hit_calls.tsv": "106c452f4a8460a153a228fd4ee3d9b0d05d002c636ee5926a0a7c920e70962d",
}
_PRIOR_SELF_SPAN_SHA256 = (
    "9905ff70b1443cc490cd2c924a42f3f70874f772c52b7acebfa3602f2c8c53c5"
)


class AuditError(RuntimeError):
    """Fail-closed audit error."""


def _seal(condition: bool, message: str) -> None:
    if not condition:
        raise AuditError(message)


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    target = Path(path)
    _seal(target.is_file(), f"required file missing: {target}")
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(payload: Any) -> str:
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def canonical_json_sha256(payload: Any) -> str:
    return sha256_text(canonical_json(payload))


def canonical_ids_digest(ids: Sequence[str]) -> str:
    return sha256_text("\n".join(sorted(str(i) for i in ids)) + "\n")


def read_json(path: str | Path) -> Any:
    target = Path(path)
    _seal(target.is_file(), f"JSON missing: {target}")
    return json.loads(target.read_text(encoding="utf-8"))


def write_json_atomic(path: str | Path, payload: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, target)


def read_tsv_bytes(payload: bytes) -> list[dict[str, str]]:
    reader = csv.DictReader(
        io.StringIO(payload.decode("utf-8")), delimiter="\t"
    )
    _seal(reader.fieldnames is not None, "TSV has no header")
    return [dict(row) for row in reader]


def read_tsv_text(text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    _seal(reader.fieldnames is not None, "TSV has no header")
    return [dict(row) for row in reader]


def write_tsv(path: str | Path, fieldnames: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fieldnames), delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})


def _parse_bool_flag(raw: Any, label: str) -> bool:
    text = str(raw).strip()
    _seal(text in ("true", "false", "True", "False"), f"invalid boolean {label}: {raw!r}")
    return text.lower() == "true"



def _require_explicit_bool(row: Mapping[str, Any], key: str, label: str) -> bool:
    _seal(isinstance(row, Mapping), f"{label}: row must be a mapping")
    _seal(key in row and row[key] is not None, f"{label}: missing required boolean field {key}")
    raw = row[key]
    _seal(
        isinstance(raw, (bool, str)),
        f"{label}: invalid boolean field type {key}={type(raw).__name__}",
    )
    return _parse_bool_flag(raw, f"{label}:{key}")


def evaluate_prior_clear_flags(row: Mapping[str, Any], label: str = "row") -> dict[str, bool]:
    """Strictly evaluate the three explicit diagnostic flags; never default missing to False."""

    seq_excl = _require_explicit_bool(row, "diagnostic_sequence_exclusion", label)
    short_hold = _require_explicit_bool(row, "diagnostic_short_hold", label)
    lig_excl = _require_explicit_bool(row, "diagnostic_ligand_exclusion", label)
    seq_clear = (not seq_excl) and (not short_hold)
    lig_clear = not lig_excl
    return {
        "diagnostic_sequence_exclusion": seq_excl,
        "diagnostic_short_hold": short_hold,
        "diagnostic_ligand_exclusion": lig_excl,
        "corrected_sequence_clear": seq_clear,
        "corrected_ligand_clear": lig_clear,
        "corrected_prior_clear_198": seq_clear and lig_clear,
    }


def validate_roster_structure_ledger(
    roster_rows: Sequence[Mapping[str, str]],
    structure_rows: Sequence[Mapping[str, str]],
) -> dict[str, Mapping[str, str]]:
    """Fail closed on duplicate/missing IDs and malformed flags in the 293-row ledgers."""

    _seal(len(roster_rows) == 293, f"early roster must have 293 rows, got {len(roster_rows)}")
    roster_ids = [str(r.get("pdb_id", "")) for r in roster_rows]
    _seal(all(roster_ids), "early roster has missing pdb_id")
    _seal(len(set(roster_ids)) == len(roster_ids), "early roster duplicate pdb_id")
    _seal(len(structure_rows) == 293, f"structure TSV must have 293 rows, got {len(structure_rows)}")
    structure_ids = [str(r.get("pdb_id", "")) for r in structure_rows]
    _seal(all(structure_ids), "structure TSV has missing pdb_id")
    _seal(len(set(structure_ids)) == len(structure_ids), "structure TSV duplicate pdb_id")
    _seal(set(structure_ids) == set(roster_ids), "structure TSV PDB IDs differ from roster or omit IDs")
    struct_by_pdb: dict[str, Mapping[str, str]] = {}
    for row in roster_rows:
        pid = str(row["pdb_id"])
        flags = evaluate_prior_clear_flags(row, f"roster:{pid}")
        _seal(
            len(flags) == 6,
            f"roster flag extraction incomplete: {pid}",
        )
    for row in structure_rows:
        pid = str(row["pdb_id"])
        _require_explicit_bool(row, "prior_sequence_clear", f"structure:{pid}")
        _require_explicit_bool(row, "prior_ligand_clear", f"structure:{pid}")
        _require_explicit_bool(row, "prior_clear_198", f"structure:{pid}")
        for key in ("crystallography_status", "posebusters_status", "coordinate_status"):
            _seal(key in row and str(row.get(key, "")).strip(), f"structure:{pid}: missing {key}")
        struct_by_pdb[pid] = row
    return struct_by_pdb

def _float_or_none(raw: Any) -> float | None:
    text = str(raw or "").strip()
    if text in ("", "NA", "None", "nan", "NaN"):
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _git_show(commit: str, repo_path: str) -> bytes:
    proc = subprocess.run(
        ["git", "-C", str(_REPO_ROOT), "show", f"{commit}:{repo_path}"],
        capture_output=True,
        check=False,
    )
    _seal(proc.returncode == 0, f"git show failed: {commit}:{repo_path}: {proc.stderr.decode(errors='replace')[:200]}")
    return proc.stdout


def _git_commit_exists(commit: str) -> bool:
    proc = subprocess.run(
        ["git", "-C", str(_REPO_ROOT), "cat-file", "-e", f"{commit}^{{commit}}"],
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0


def build_default_policy() -> dict[str, Any]:
    return {
        "schema_id": "betelgeuze.step11_stage2_5_2.w3_policy/1.0.0",
        "protocol_sha256": _PROTOCOL_SHA256,
        "target_set_sha256": _ROSTER_DIGEST,
        "target_count": 293,
        "w2_old_commit": _OLD_W2_COMMIT,
        "w2_followup_commit": _FOLLOWUP_W2_COMMIT,
        "w2_old_base": _OLD_W2_BASE,
        "w2_followup_base": _FOLLOWUP_W2_BASE,
        "w2_old_files": dict(_OLD_W2_FILE_HASHES),
        "w2_followup_files": dict(_FOLLOWUP_W2_FILE_HASHES),
        "w2_old_controls": {
            "total": 13,
            "passed": 11,
            "failed_ids": ["P_02", "P_03"],
            "panel_gate_pass": False,
        },
        "w2_new_controls": {
            "total": 9,
            "passed": 8,
            "failed_ids": ["N_10"],
            "panel_gate_pass": False,
        },
        "w2_pockets": {
            "cases": 97,
            "hits": 431,
            "clusters": 53,
            "affected": 53,
            "losing_all_members": 49,
            "unresolved_hits": 210,
            "alt_hit_rows": 7233,
            "alt_pdbs": 2179,
            "ref_alt_rows": 3529,
        },
        "prior_selection_plan_sha256": (
            "d9c942080950f160b1223e87ed2173a0819ec1ca2b7c2ba7696c2d7c24d962f9"
        ),
        "prior_roster_sha256": (
            "addfaef0d4ae6cd4dff703c5cbe0a5a5c1656b51b90a614900a0077d6575d3d2"
        ),
        "prior_structure_sha256": (
            "f2f69afac5e2feaf5784ff22572853f7acf3063bc57db6c786f0b2c6fc6b623a"
        ),
        "prior_stage2_5_w3_audit_sha256": (
            "50fbc5a42a0cf003f9058fb9de8f7b77ee36e4e451331ae259474b80fbff576f"
        ),
        "prior_stage2_5_1_audit_sha256": (
            "4c259e573d68dd74225e15f7c8d5f6c4b667c0f5cee977393bab456752afea93"
        ),
        "baseline_fasta_sha256": (
            "d08fcb62acf5c509a429a497c153edf676c09d81fc8407d8d5bd183e8356d4c9"
        ),
        "prior_self_span_sha256": _PRIOR_SELF_SPAN_SHA256,
        "prior_self_span_meta_sha256": (
            "21fe822a198c875320a16dfb215868de96281a81d48074ae52db2a27079c1622"
        ),
        "all_573_sha256": (
            "e1fe64876f949bbfefa3587b4467bd4a85591da06336ad73818ae73d16fec6e2"
        ),
        "baseline_manifest_sha256": (
            "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b"
        ),
        "expected_correction": {
            "roster": 293,
            "reported_clear": 219,
            "corrected_clear": 198,
            "structural_pass": 82,
            "reported_clear_and_pass": 51,
            "corrected_clear_and_pass": 37,
            "wrongly_included": 21,
            "wrongly_included_and_pass": 14,
            "crystallography_pass": 87,
            "crystallography_reject": 206,
            "posebusters_reject": 5,
            "wrongly_included_pass_ids": [
                "3AJK", "3U05", "3U08", "3U0U", "4AGZ", "4AH0", "4AH1",
                "4BE2", "4FXM", "4IJ0", "4ITD", "4NCW", "4O5W", "4O5X",
            ],
        },
        "expected_span_scenarios": {
            "baseline_573_only": {
                "clusters": 197,
                "structures": 573,
                "early_structures_added": 0,
                "new_only_clusters": 0,
                "new_only_members": 0,
            },
            "all_early_293_added": {
                "clusters": 303,
                "structures": 866,
                "early_structures_added": 293,
                "new_only_clusters": 106,
                "new_only_members": 211,
            },
            "structural_pb_pass_early_added": {
                "clusters": 228,
                "structures": 655,
                "early_structures_added": 82,
                "new_only_clusters": 31,
                "new_only_members": 38,
            },
            "reported_clear_structural_pb_pass_added": {
                "clusters": 215,
                "structures": 624,
                "early_structures_added": 51,
                "new_only_clusters": 18,
                "new_only_members": 21,
            },
            "corrected_clear_structural_pb_pass_added": {
                "clusters": 212,
                "structures": 610,
                "early_structures_added": 37,
                "new_only_clusters": 15,
                "new_only_members": 18,
            },
        },
    }


DEFAULT_POLICY = build_default_policy()


def _bundle_digest(files: Mapping[str, Mapping[str, Any]]) -> str:
    return canonical_json_sha256(
        {name: str(spec.get("sha256", "")) for name, spec in sorted(files.items())}
    )


def _make_bundle_from_payloads(
    source_commit: str,
    payloads: Mapping[str, bytes],
    *,
    source_kind: str = "git_object",
) -> dict[str, Any]:
    files: dict[str, dict[str, Any]] = {}
    for name, raw in payloads.items():
        files[name] = {
            "sha256": sha256_bytes(raw),
            "bytes": len(raw),
            "bytes_payload": raw,
        }
    return {
        "source_kind": source_kind,
        "source_commit": source_commit,
        "files": files,
    }


def load_git_w2_bundle(commit: str, base: str, expected: Mapping[str, str]) -> dict[str, Any]:
    _seal(_git_commit_exists(commit), f"W2 pinned commit missing: {commit}")
    payloads = {
        name: _git_show(commit, f"{base}/{name}") for name in sorted(expected)
    }
    bundle = _make_bundle_from_payloads(commit, payloads)
    return bundle


def _verify_bundle_hashes(bundle: Mapping[str, Any], expected: Mapping[str, str], label: str) -> dict[str, Any]:
    files = bundle.get("files")
    _seal(isinstance(files, Mapping), f"{label} bundle files missing")
    _seal(set(files) == set(expected), f"{label} bundle file set mismatch")
    out: dict[str, Any] = {}
    for name, expected_sha in expected.items():
        spec = files.get(name)
        _seal(isinstance(spec, Mapping), f"{label} file missing: {name}")
        raw = spec.get("bytes_payload")
        _seal(isinstance(raw, (bytes, bytearray)), f"{label} file payload missing: {name}")
        raw_b = bytes(raw)
        digest = sha256_bytes(raw_b)
        _seal(digest == expected_sha, f"{label} file SHA-256 mismatch: {name}")
        _seal(str(spec.get("sha256", "")) == digest, f"{label} stored SHA mismatch: {name}")
        out[name] = {
            "sha256": digest,
            "bytes": len(raw_b),
            "raw": raw_b,
        }
    return out


def _control_call_from_metrics(row: Mapping[str, Any]) -> str:
    n_resolved = _float_or_none(row.get("n_resolved_ca_pairs"))
    alignment = _float_or_none(row.get("alignment_fraction_resolved"))
    rmsd = _float_or_none(row.get("ca_rmsd_angstrom"))
    within_key = (
        "fraction_ca_within_5a"
        if row.get("fraction_ca_within_5a") is not None
        else "fraction_of_resolved_ca_pairs_within_5A"
    )
    within_5a = _float_or_none(row.get(within_key))
    overlap = _float_or_none(row.get("primary_pocket_overlap"))
    if None in (n_resolved, alignment, rmsd, within_5a, overlap):
        _seal(
            str(row.get("observed_call", "")).strip() == "NO_DOMAIN_HIT",
            f"control metrics missing without NO_DOMAIN_HIT: {row.get('pair_id')}",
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
            f"control domain_structurally_supported mismatch: {row.get('pair_id')}",
        )
    return call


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


def _verify_control_panel(
    rows: Sequence[Mapping[str, str]],
    panel: Mapping[str, Any],
    expected: Mapping[str, Any],
    *,
    total_key: str,
    pass_key: str,
    panel_gate_key: str,
    label: str,
) -> dict[str, Any]:
    _seal(len(rows) > 0, f"{label} control rows empty")
    pair_ids = [str(r.get("pair_id", "")).strip() for r in rows]
    _seal(all(pair_ids), f"{label} control pair_id empty")
    _seal(len(pair_ids) == len(set(pair_ids)), f"{label} control pair_id duplicated")
    recomputed: list[dict[str, Any]] = []
    for row in rows:
        expected_call = str(row.get("expected_primary_call", "")).strip()
        observed_call = str(row.get("observed_call", "")).strip()
        _seal(bool(expected_call) and bool(observed_call), f"{label} control call missing")
        recomputed_call = _control_call_from_metrics(row)
        _seal(
            recomputed_call == observed_call,
            f"{label} control observed_call contradicts raw metrics: {row.get('pair_id')}",
        )
        match = int(expected_call == observed_call)
        _seal(str(row.get("expected_match", "")).strip() == str(match), f"{label} expected_match tampered: {row.get('pair_id')}")
        _seal(str(row.get("gate_pass", "")).strip() == str(match), f"{label} gate_pass tampered: {row.get('pair_id')}")
        recomputed.append(
            {
                "pair_id": str(row.get("pair_id")),
                "group": str(row.get("group", "")).strip(),
                "query_pdb": str(row.get("query_pdb", "")).strip(),
                "reference_pdb": str(row.get("reference_pdb", "")).strip(),
                "expected_primary_call": expected_call,
                "observed_call": observed_call,
                "recomputed_observed_call": recomputed_call,
                "expected_match": match,
                "gate_pass": match,
                "ca_rmsd_angstrom": row.get("ca_rmsd_angstrom", ""),
                "primary_pocket_overlap": row.get("primary_pocket_overlap", ""),
                "unresolved_reason": row.get("unresolved_reason", ""),
            }
        )
    failures = [r for r in recomputed if r["gate_pass"] == 0]
    n_total = len(recomputed)
    n_pass = sum(r["gate_pass"] for r in recomputed)
    panel_gate_pass = n_pass == n_total
    _seal(n_total == int(expected["total"]), f"{label} control denominator mismatch: {n_total} != {expected['total']}")
    _seal(n_pass == int(expected["passed"]), f"{label} control pass count mismatch: {n_pass} != {expected['passed']}")
    failure_ids = sorted(r["pair_id"] for r in failures)
    _seal(failure_ids == sorted(expected["failed_ids"]), f"{label} control failure ids mismatch: {failure_ids} != {expected['failed_ids']}")
    _seal(panel_gate_pass == bool(expected["panel_gate_pass"]), f"{label} panel gate state mismatch")
    stored_total = int(panel.get(total_key, -1))
    stored_pass = int(panel.get(pass_key, -1))
    _seal(stored_total == n_total, f"{label} summary control total mismatch")
    _seal(stored_pass == n_pass, f"{label} summary control pass mismatch")
    stored_panel_gate = panel.get(panel_gate_key)
    _seal(isinstance(stored_panel_gate, bool) and stored_panel_gate is panel_gate_pass, f"{label} summary panel gate mismatch")
    groups: dict[str, dict[str, Any]] = {}
    for row in recomputed:
        bucket = groups.setdefault(
            row["group"], {"n": 0, "successes": 0, "call_counts": {}}
        )
        bucket["n"] += 1
        bucket["successes"] += row["gate_pass"]
        bucket["call_counts"][row["observed_call"]] = (
            bucket["call_counts"].get(row["observed_call"], 0) + 1
        )
    stored_groups = panel.get("by_group")
    _seal(isinstance(stored_groups, Mapping), f"{label} summary by_group missing")
    _seal(set(stored_groups) == set(groups), f"{label} summary by_group set mismatch")
    for group, bucket in groups.items():
        stored = stored_groups.get(group)
        _seal(isinstance(stored, Mapping), f"{label} summary group missing: {group}")
        _seal(int(stored.get("n", -1)) == bucket["n"], f"{label} group n mismatch: {group}")
        stored_successes = stored.get("successes")
        if stored_successes is None:
            stored_successes = stored.get("expected_matches")
        _seal(int(stored_successes if stored_successes is not None else -1) == bucket["successes"], f"{label} group success mismatch: {group}")
        _seal(
            dict(sorted(stored.get("call_counts", {}).items()))
            == dict(sorted(bucket["call_counts"].items())),
            f"{label} group call_counts mismatch: {group}",
        )
    summary_rows = panel.get("rows")
    if isinstance(summary_rows, list):
        _seal(len(summary_rows) == n_total, f"{label} summary rows count mismatch")
        by_pair = {str(r.get("pair_id")): r for r in summary_rows}
        for row in recomputed:
            stored = by_pair.get(row["pair_id"])
            _seal(isinstance(stored, Mapping), f"{label} summary row missing: {row['pair_id']}")
            _seal(
                str(stored.get("observed_call", "")).strip() == row["observed_call"]
                and str(stored.get("expected_primary_call", "")).strip() == row["expected_primary_call"],
                f"{label} summary row call mismatch: {row['pair_id']}",
            )
    stored_failures = panel.get("failures")
    if isinstance(stored_failures, list):
        _seal(
            sorted(str(x.get("pair_id")) for x in stored_failures) == failure_ids,
            f"{label} summary failures list mismatch",
        )
    return {
        "n_total": n_total,
        "n_pass": n_pass,
        "panel_gate_pass": panel_gate_pass,
        "failure_ids": failure_ids,
        "failures": failures,
        "by_group": groups,
        "rows": recomputed,
    }


def _parse_tsv_file(files: Mapping[str, Mapping[str, Any]], name: str) -> list[dict[str, str]]:
    _seal(name in files, f"bundle missing file: {name}")
    return read_tsv_bytes(files[name]["raw"])


def _parse_json_file(files: Mapping[str, Mapping[str, Any]], name: str) -> Any:
    _seal(name in files, f"bundle missing file: {name}")
    return json.loads(files[name]["raw"].decode("utf-8"))


def verify_w2_old_bundle(
    bundle: Mapping[str, Any], policy: Mapping[str, Any]
) -> dict[str, Any]:
    _seal(bundle.get("source_commit") == policy["w2_old_commit"], "old W2 source commit mismatch")
    _seal(bundle.get("source_kind") in ("git_object", "synthetic_fixture"), "old W2 source kind invalid")
    if bundle.get("source_kind") == "git_object":
        _seal(_git_commit_exists(str(bundle.get("source_commit"))), "old W2 commit unresolvable")
    files = _verify_bundle_hashes(bundle, policy["w2_old_files"], "old W2")
    summary = _parse_json_file(files, "pocket_audit_summary.json")
    prereg = _parse_json_file(files, "pre_registration.json")
    amendment = _parse_json_file(files, "pre_registration_amendment_1.json")
    _seal(isinstance(summary, Mapping) and isinstance(prereg, Mapping) and isinstance(amendment, Mapping), "old W2 JSON malformed")
    output_hashes = summary.get("output_hashes")
    _seal(isinstance(output_hashes, Mapping), "old W2 output_hashes missing")
    for name in ("pocket_cases.tsv", "pocket_clusters.tsv", "pocket_controls.tsv", "pocket_hits.tsv"):
        _seal(output_hashes.get(name) == files[name]["sha256"], f"old W2 output_hashes mismatch: {name}")
    prereg_block = summary.get("pre_registration")
    _seal(isinstance(prereg_block, Mapping), "old W2 summary pre_registration missing")
    _seal(prereg_block.get("pre_registration_sha256") == files["pre_registration.json"]["sha256"], "old W2 prereg summary hash mismatch")
    _seal(prereg_block.get("amendment_1_sha256") == files["pre_registration_amendment_1.json"]["sha256"], "old W2 amendment summary hash mismatch")
    protocol = prereg.get("protocol")
    _seal(isinstance(protocol, Mapping), "old W2 prereg protocol missing")
    _seal(protocol.get("sha256") == policy["protocol_sha256"], "old W2 prereg protocol hash mismatch")
    _seal(prereg_block.get("protocol_sha256") == policy["protocol_sha256"], "old W2 summary protocol hash mismatch")
    controls = _parse_tsv_file(files, "pocket_controls.tsv")
    cases = _parse_tsv_file(files, "pocket_cases.tsv")
    hits = _parse_tsv_file(files, "pocket_hits.tsv")
    clusters = _parse_tsv_file(files, "pocket_clusters.tsv")
    panel = summary.get("control_panel")
    _seal(isinstance(panel, Mapping), "old W2 control_panel missing")
    control_result = _verify_control_panel(
        controls,
        panel,
        policy["w2_old_controls"],
        total_key="control_pair_count",
        pass_key="n_gate_pass",
        panel_gate_key="panel_gate_pass",
        label="old W2",
    )
    _seal(len(summary.get("control_rows", [])) == len(controls), "old W2 summary control_rows count mismatch")
    pocket_policy = policy["w2_pockets"]
    _seal(len(cases) == int(pocket_policy["cases"]), "old W2 cases denominator mismatch")
    _seal(len(hits) == int(pocket_policy["hits"]), "old W2 hits denominator mismatch")
    _seal(len(clusters) == int(pocket_policy["clusters"]), "old W2 clusters denominator mismatch")
    case_ids = [r["pdb_id"] for r in cases]
    _seal(len(case_ids) == len(set(case_ids)), "old W2 duplicate case pdb_id")
    by_pdb_hits: dict[str, list[str]] = {pid: [] for pid in case_ids}
    for hit in hits:
        pid = hit["pdb_id"]
        _seal(pid in by_pdb_hits, f"old W2 hit pdb_id not in cases: {pid}")
        call = hit.get("call", "")
        if call not in ("UNRESOLVED_DATA", "NONCONTACT_CANDIDATE_CHAIN"):
            recomputed = _control_call_from_metrics(hit)
            _seal(recomputed == call, f"old W2 hit call contradicts metrics: {pid}:{hit.get('frozen_row_index')}")
        by_pdb_hits[pid].append(call)
    recomputed_cases: dict[str, str] = {}
    for case in cases:
        pid = case["pdb_id"]
        recomputed_case_call = _case_call_from_hits(by_pdb_hits[pid])
        _seal(case["case_call"] == recomputed_case_call, f"old W2 case_call contradiction: {pid}")
        recomputed_cases[pid] = recomputed_case_call
    affected = len(clusters)
    losing = sum(
        1 for c in clusters if str(c.get("primary_cluster_loses_all_members", "")) == "1"
    )
    _seal(affected == int(pocket_policy["affected"]), f"old W2 affected count mismatch: {affected}")
    _seal(losing == int(pocket_policy["losing_all_members"]), f"old W2 losing cluster count mismatch: {losing}")
    hit_counts: dict[str, int] = {}
    for hit in hits:
        hit_counts[hit["call"]] = hit_counts.get(hit["call"], 0) + 1
    stored_hit_counts = summary.get("primary_hit_statistics", {}).get("by_call", {})
    if isinstance(stored_hit_counts, Mapping):
        for call, count in stored_hit_counts.items():
            numeric = count.get("count") if isinstance(count, Mapping) else count
            if numeric is not None:
                expected_n = len(hits) if call == "total" else hit_counts.get(call, 0)
                _seal(int(numeric) == expected_n, f"old W2 summary hit count mismatch: {call}")
    cluster_impact = summary.get("cluster_impact", {})
    if isinstance(cluster_impact, Mapping):
        _seal(int(cluster_impact.get("n_losing_all_members_clusters", -1)) == losing, "old W2 cluster_impact losing mismatch")
        _seal(int(cluster_impact.get("n_affected_primary_clusters", -1)) == affected, "old W2 cluster_impact affected mismatch")
    return {
        "schema_family": "old_A",
        "source_commit": bundle["source_commit"],
        "bundle_sha256": _bundle_digest(files),
        "summary_sha256": files["pocket_audit_summary.json"]["sha256"],
        "controls": control_result,
        "controls_pass": control_result["panel_gate_pass"],
        "n_cases": len(cases),
        "n_hits": len(hits),
        "n_clusters": len(clusters),
        "affected": affected,
        "losing_all_members": losing,
        "case_calls": recomputed_cases,
        "hit_call_counts": hit_counts,
        "hit_call_map": {
            (h["pdb_id"], h["frozen_row_index"]): h["call"] for h in hits
        },
        "unresolved_hits": [
            {
                "pdb_id": h["pdb_id"],
                "frozen_row_index": h["frozen_row_index"],
                "reference_hash": h["reference_hash"],
                "prior_pdb_id": h["prior_pdb_id"],
            }
            for h in hits
            if h.get("call") == "UNRESOLVED_DATA"
        ],
        "files": {name: spec["sha256"] for name, spec in files.items()},
        "parsers_ok": True,
    }


def _verify_control_positions(
    rows: Sequence[Mapping[str, str]],
    controls: Sequence[Mapping[str, str]],
    *,
    expected_rows: int | None = None,
) -> dict[str, Any]:
    _seal(len(rows) > 0, "control_ligand_positions empty")
    if expected_rows is not None:
        _seal(len(rows) == expected_rows, f"control_ligand_positions row count mismatch: {len(rows)}")
    pairs_seen = {r.get("pair_id") for r in rows}
    control_pairs = {r["pair_id"] for r in controls}
    _seal(pairs_seen <= control_pairs, "control positions contain unknown pair_id")
    for ctrl in controls:
        call = str(ctrl.get("observed_call", "")).strip()
        if call == "NO_DOMAIN_HIT":
            _seal(ctrl["pair_id"] not in pairs_seen, f"NO_DOMAIN_HIT control unexpectedly has ligand positions: {ctrl['pair_id']}")
            continue
        pair_rows = [r for r in rows if r.get("pair_id") == ctrl["pair_id"]]
        _seal(bool(pair_rows), f"control positions missing pair: {ctrl['pair_id']}")
        for side, pdb_col, sel_chain_col, ccd_col, chain_col, seqid_col in (
            ("query", "query_pdb", "q_selected_chain", "q_ligand_ccd", "q_ligand_auth_chain", "q_ligand_seqid"),
            ("reference", "reference_pdb", "r_selected_chain", "r_ligand_ccd", "r_ligand_auth_chain", "r_ligand_seqid"),
        ):
            side_rows = [r for r in pair_rows if r.get("side") == side]
            _seal(bool(side_rows), f"control positions missing side: {ctrl['pair_id']}:{side}")
            if ccd_col in ctrl and ctrl.get(ccd_col):
                matches = [
                    r for r in side_rows
                    if r.get("is_target_ccd") in ("1", "true", "True")
                    and r.get("eligible") in ("1", "true", "True")
                    and r.get("ligand_ccd") == ctrl.get(ccd_col)
                    and r.get("ligand_auth_chain") == ctrl.get(chain_col)
                    and r.get("pdb_id") == ctrl.get(pdb_col)
                    and r.get("selected_chain_auth") == ctrl.get(sel_chain_col)
                    and r.get("ligand_seqid") == ctrl.get(seqid_col)
                ]
                _seal(bool(matches), f"control selected ligand absent from positions: {ctrl['pair_id']}:{ccd_col}")
    return {
        "n_rows": len(rows),
        "n_pairs": len(pairs_seen),
        "target_ligand_rows_match_controls": True,
    }


def verify_w2_followup_bundle(
    bundle: Mapping[str, Any],
    old_result: Mapping[str, Any],
    policy: Mapping[str, Any],
    prior_selection_plan: Mapping[str, Any],
) -> dict[str, Any]:
    _seal(bundle.get("source_commit") == policy["w2_followup_commit"], "followup W2 source commit mismatch")
    _seal(bundle.get("source_kind") in ("git_object", "synthetic_fixture"), "followup W2 source kind invalid")
    if bundle.get("source_kind") == "git_object":
        _seal(_git_commit_exists(str(bundle.get("source_commit"))), "followup W2 commit unresolvable")
    files = _verify_bundle_hashes(bundle, policy["w2_followup_files"], "followup W2")
    summary = _parse_json_file(files, "followup_summary.json")
    alias = _parse_json_file(files, "pocket_audit_summary.json")
    _seal(summary == alias, "followup summary and pocket_audit_summary alias differ")
    _seal(files["followup_summary.json"]["sha256"] == files["pocket_audit_summary.json"]["sha256"], "followup alias byte hash mismatch")
    prereg = _parse_json_file(files, "pre_registration.json")
    _seal(isinstance(summary, Mapping) and isinstance(prereg, Mapping), "followup JSON malformed")
    _seal("step11_stage2_5_1_w2_followup_summary" in str(summary.get("schema_id", "")), "followup schema_id mismatch")
    output_hashes = summary.get("output_hashes")
    _seal(isinstance(output_hashes, Mapping), "followup output_hashes missing")
    for name, spec in files.items():
        if name == "pocket_audit_summary.json":
            continue
        if name in output_hashes:
            _seal(output_hashes[name] == spec["sha256"], f"followup output_hashes mismatch: {name}")
    for name, expected_sha in output_hashes.items():
        _seal(name in files, f"followup output_hashes references uncommitted file: {name}")
        _seal(files[name]["sha256"] == expected_sha, f"followup output file hash mismatch: {name}")
    prereg_block = summary.get("pre_registration", {})
    _seal(isinstance(prereg_block, Mapping), "followup summary pre_registration missing")
    _seal(prereg_block.get("sha256") == files["pre_registration.json"]["sha256"], "followup prereg hash binding mismatch")
    non_sealing = summary.get("non_sealing_guard")
    _seal(isinstance(non_sealing, Mapping), "followup non_sealing_guard missing")
    _seal(non_sealing.get("G4_STATUS") == "BLOCKED" and non_sealing.get("G6_STATUS") == "BLOCKED", "followup non-sealing guard gate status altered")
    _seal(non_sealing.get("STAGE2_TRAINING_AUTHORIZED") is False and non_sealing.get("vault_sealed") is False and non_sealing.get("locked_v1_exists") is False, "followup non-sealing guard violated")
    old_repro = summary.get("baseline_reproduction")
    _seal(isinstance(old_repro, Mapping), "followup baseline_reproduction missing")
    _seal(old_repro.get("old_control_n_gate_pass") == old_result["controls"]["n_pass"], "followup old control pass replay mismatch")
    _seal(old_repro.get("old_control_pair_count") == old_result["controls"]["n_total"], "followup old control denominator replay mismatch")
    _seal(old_repro.get("old_control_panel_gate_pass") is old_result["controls"]["panel_gate_pass"], "followup old control gate replay mismatch")
    stored_old_failures = old_repro.get("old_control_failures")
    _seal(isinstance(stored_old_failures, list) and sorted(str(x.get("pair_id")) for x in stored_old_failures) == old_result["controls"]["failure_ids"], "followup old control failure replay mismatch")
    _seal(old_repro.get("affected_primary_clusters") == old_result["affected"], "followup affected replay mismatch")
    _seal(old_repro.get("losing_all_members_primary_clusters") == old_result["losing_all_members"], "followup losing replay mismatch")
    derived_case_counts: dict[str, int] = {}
    for call in old_result["case_calls"].values():
        derived_case_counts[call] = derived_case_counts.get(call, 0) + 1
    stored_case_counts = old_repro.get("case_call_counts")
    _seal(isinstance(stored_case_counts, Mapping), "followup case_call_counts missing")
    _seal({k: int(v) for k, v in stored_case_counts.items() if int(v) != 0} == derived_case_counts, "followup case replay mismatch")
    _seal(old_repro.get("hit_call_counts") == old_result["hit_call_counts"], "followup hit replay mismatch")
    comparisons = old_repro.get("comparisons", {})
    _seal(comparisons.get("old_summary_sha256") == old_result["summary_sha256"], "followup old summary comparison mismatch")
    _seal(comparisons.get("old_pre_registration_sha256") == policy["w2_old_files"]["pre_registration.json"], "followup old prereg comparison mismatch")
    _seal(comparisons.get("old_prior_selection_plan_sha256") == policy["prior_selection_plan_sha256"], "followup old plan comparison mismatch")
    _seal(all(bool(comparisons.get(k)) for k in ("pocket_cases_tsv_exact", "pocket_clusters_tsv_exact", "pocket_controls_tsv_exact", "pocket_hits_tsv_exact")), "followup old TSV exact flag false")
    new_controls = summary.get("new_controls")
    _seal(isinstance(new_controls, Mapping), "followup new_controls missing")
    panel = new_controls.get("new_panel")
    _seal(isinstance(panel, Mapping), "followup new_panel missing")
    control_rows = _parse_tsv_file(files, "new_control_results.tsv")
    new_control_result = _verify_control_panel(
        control_rows,
        panel,
        policy["w2_new_controls"],
        total_key="n_pairs",
        pass_key="n_gate_pass",
        panel_gate_key="pre_registered_gate_pass",
        label="followup W2 new",
    )
    positions = _parse_tsv_file(files, "control_ligand_positions.tsv")
    position_result = _verify_control_positions(positions, control_rows)
    old_panel_preserved = new_controls.get("old_panel_preserved")
    if isinstance(old_panel_preserved, Mapping):
        if "n_gate_pass" in old_panel_preserved:
            _seal(int(old_panel_preserved["n_gate_pass"]) == old_result["controls"]["n_pass"], "followup old_panel_preserved mismatch")
    combined = new_controls.get("combined_descriptive_only")
    if isinstance(combined, Mapping):
        _seal(int(combined.get("n_pairs", -1)) == old_result["controls"]["n_total"] + len(control_rows), "followup combined control denominator mismatch")
        _seal(int(combined.get("n_gate_pass", -1)) == old_result["controls"]["n_pass"] + new_control_result["n_pass"], "followup combined control pass mismatch")
    alt_hits = _parse_tsv_file(files, "alternative_hit_results.tsv")
    alt_refs = _parse_tsv_file(files, "alternative_reference_alt_results.tsv")
    updated_hits = _parse_tsv_file(files, "updated_hit_calls.tsv")
    updated_cases = _parse_tsv_file(files, "updated_case_results.tsv")
    updated_clusters = _parse_tsv_file(files, "updated_cluster_results.tsv")
    plan_map = prior_selection_plan.get("ref_to_prior_ids")
    _seal(isinstance(plan_map, Mapping), "prior_selection_plan ref_to_prior_ids missing")
    expected_pairs: set[tuple[str, str, str]] = set()
    for hit in old_result["unresolved_hits"]:
        ref = hit["reference_hash"]
        _seal(ref in plan_map, f"unresolved reference absent from prior plan: {ref}")
        for alt_pdb in plan_map[ref]:
            if alt_pdb != hit["prior_pdb_id"]:
                expected_pairs.add((hit["pdb_id"], hit["frozen_row_index"], alt_pdb))
    observed_pairs = {(r["pdb_id"], r["frozen_row_index"], r["alt_pdb_id"]) for r in alt_hits}
    _seal(len(alt_hits) == len(observed_pairs), "alternative_hit_results duplicated keys")
    _seal(observed_pairs == expected_pairs, f"alternative_hit_results pair set mismatch: {len(observed_pairs)} != {len(expected_pairs)}")
    alt_by_pdb: dict[str, str] = {}
    for row in alt_hits:
        alt_pdb = row["alt_pdb_id"]
        digest = row.get("alt_cif_sha256")
        _seal(bool(digest), f"alt_cif_sha256 missing: {alt_pdb}")
        if alt_pdb in alt_by_pdb:
            _seal(alt_by_pdb[alt_pdb] == digest, f"alt_cif_sha256 inconsistent: {alt_pdb}")
        alt_by_pdb[alt_pdb] = digest
        for flag in ("strict_selection_ok", "tolerant_selection_ok"):
            _seal(row.get(flag) in ("0", "1"), f"alternative {flag} invalid")
    alt_ref_pairs = {(r["reference_hash"], r["alt_pdb_id"]) for r in alt_refs}
    _seal(len(alt_refs) == len(alt_ref_pairs), "alternative_reference_alt_results duplicated keys")
    expected_ref_pairs = {
        (r["reference_hash"], r["alt_pdb_id"]) for r in alt_hits
    }
    _seal(expected_ref_pairs <= alt_ref_pairs, "alternative_reference_alt_results missing hit pairs")
    for row in alt_refs:
        alt_pdb = row["alt_pdb_id"]
        _seal(alt_pdb in alt_by_pdb and row.get("alt_cif_sha256") == alt_by_pdb[alt_pdb], f"alt_ref CIF digest mismatch: {alt_pdb}")
    pocket_policy = policy["w2_pockets"]
    if "alt_hit_rows" in pocket_policy:
        _seal(len(alt_hits) == int(pocket_policy["alt_hit_rows"]), "followup alt hit count mismatch")
        _seal(len(alt_by_pdb) == int(pocket_policy["alt_pdbs"]), "followup alt PDB count mismatch")
        _seal(len(alt_refs) == int(pocket_policy["ref_alt_rows"]), "followup ref-alt count mismatch")
    # Verify representative alternative choice and updated hit/case tables.
    alt_by_key: dict[tuple[str, str], list[Mapping[str, str]]] = {}
    for row in alt_hits:
        alt_by_key.setdefault((row["pdb_id"], row["frozen_row_index"]), []).append(row)
    old_unresolved_keys = {
        (h["pdb_id"], h["frozen_row_index"]) for h in old_result["unresolved_hits"]
    }
    _seal(len(updated_hits) == old_result["n_hits"], "updated_hit_calls denominator mismatch")
    updated_hit_keys = {(r["pdb_id"], r["frozen_row_index"]) for r in updated_hits}
    _seal(len(updated_hit_keys) == len(updated_hits), "updated_hit_calls duplicated keys")
    _seal(len(updated_hit_keys & old_unresolved_keys) == len(old_unresolved_keys), "updated_hit_calls missing unresolved hit keys")
    old_call_map = old_result.get("hit_call_map")
    _seal(isinstance(old_call_map, Mapping), "old W2 hit call map missing")
    _seal(set(updated_hit_keys) == set(old_call_map), "updated_hit_calls key set differs from old hits")
    for row in updated_hits:
        key = (row["pdb_id"], row["frozen_row_index"])
        should_follow = key in old_unresolved_keys
        _seal((row.get("followup_applicable") == "1") == should_follow, f"updated_hit followup_applicable mismatch: {key}")
        baseline_call = row.get("baseline_call", "")
        _seal(baseline_call == old_call_map[key], f"updated_hit baseline_call mismatch: {key}")
        choices = [
            (alt["alt_pdb_id"], alt["strict_call"])
            for alt in alt_by_key.get(key, [])
            if alt.get("strict_selection_ok") == "1"
        ]
        expected_representative = min(choices)[1] if choices else baseline_call
        _seal(row.get("representative_call") == expected_representative, f"updated_hit representative_call mismatch: {key}")
        if should_follow:
            expected_updated = expected_representative
            _seal(row.get("updated_call") == expected_updated, f"updated_hit updated_call mismatch: {key}")
        else:
            _seal(row.get("updated_call") == baseline_call, f"updated_hit non-followup updated_call mismatch: {key}")
    updated_calls_by_pdb: dict[str, list[str]] = {}
    for row in updated_hits:
        updated_calls_by_pdb.setdefault(row["pdb_id"], []).append(row["updated_call"])
    _seal(len(updated_cases) == old_result["n_cases"], "updated_case_results denominator mismatch")
    updated_case_by_pdb = {r["pdb_id"]: r for r in updated_cases}
    _seal(set(updated_case_by_pdb) == set(old_result["case_calls"]), "updated_case_results pdb_id set mismatch")
    recomputed_updated_cases: dict[str, str] = {}
    for pid, case in updated_case_by_pdb.items():
        expected_case = _case_call_from_hits(updated_calls_by_pdb.get(pid, []))
        recomputed_updated_cases[pid] = expected_case
        _seal(case.get("baseline_case_call") == old_result["case_calls"][pid], f"updated case baseline mismatch: {pid}")
        _seal(case.get("representative_case_call") == expected_case, f"updated case representative mismatch: {pid}")
    _seal(len(updated_clusters) == old_result["n_clusters"], "updated_cluster_results denominator mismatch")
    alt_summary = summary.get("alternative_evaluation", {})
    if isinstance(alt_summary, Mapping):
        glob = alt_summary.get("global", {})
        if isinstance(glob, Mapping):
            for key, expected in (
                ("n_alt_pdbs", len(alt_by_pdb)),
                ("n_hit_alt_pairs", len(alt_hits)),
                ("n_ref_alt_pairs", len(alt_refs)),
                ("n_old_unresolved_hits", len(old_unresolved_keys)),
            ):
                if key in glob:
                    _seal(int(glob[key]) == expected, f"followup summary {key} mismatch")
    updated_summary = summary.get("updated_results", {})
    if isinstance(updated_summary, Mapping):
        scenarios = updated_summary.get("scenarios")
        if isinstance(scenarios, Mapping) and "representative" in scenarios:
            stored_counts = scenarios["representative"].get("case_call_distribution", {}).get("raw_counts", {})
            derived = {}
            for call in recomputed_updated_cases.values():
                derived[call] = derived.get(call, 0) + 1
            for call, count in stored_counts.items():
                _seal(int(count) == derived.get(call, 0), f"followup representative case count mismatch: {call}")
    return {
        "schema_family": "followup_B",
        "source_commit": bundle["source_commit"],
        "bundle_sha256": _bundle_digest(files),
        "summary_sha256": files["followup_summary.json"]["sha256"],
        "new_controls": new_control_result,
        "controls_pass": new_control_result["panel_gate_pass"],
        "control_positions": position_result,
        "n_alt_hits": len(alt_hits),
        "n_alt_pdbs": len(alt_by_pdb),
        "n_alt_ref_rows": len(alt_refs),
        "n_updated_cases": len(updated_cases),
        "n_updated_hits": len(updated_hits),
        "n_updated_clusters": len(updated_clusters),
        "updated_case_calls": recomputed_updated_cases,
        "files": {name: spec["sha256"] for name, spec in files.items()},
        "parsers_ok": True,
    }


def make_synthetic_approval_bundle(
    target_ids: Sequence[str],
    dual: Mapping[str, Any],
    policy: Mapping[str, Any],
    *,
    approval_id: str = "SYNTHETIC-FIXTURE-APPROVAL-0001",
) -> dict[str, Any]:
    """Build a fixture approval bundle; tests only, never called by build_evidence."""

    ids = [str(x) for x in target_ids]
    return {
        "schema_id": _APPROVAL_BUNDLE_SCHEMA,
        "approval_source": "CENTRAL_INDEPENDENT_REVIEW",
        "approval_id": approval_id,
        "issued_at_utc": "2026-01-01T00:00:00Z",
        "scope": "synthetic positive fixture only; no production criterion application",
        "protocol_sha256": policy["protocol_sha256"],
        "target_set_sha256": policy["target_set_sha256"],
        "target_count": len(ids),
        "target_ids": sorted(ids),
        "w2_old_commit": policy["w2_old_commit"],
        "w2_followup_commit": policy["w2_followup_commit"],
        "w2_old_bundle_sha256": dual["w2_old_bundle_sha256"],
        "w2_followup_bundle_sha256": dual["w2_followup_bundle_sha256"],
        "w2_old_summary_sha256": dual["old"]["summary_sha256"],
        "w2_followup_summary_sha256": dual["followup"]["summary_sha256"],
        "w2_old_controls_tsv_sha256": policy["w2_old_files"]["pocket_controls.tsv"],
        "w2_followup_new_controls_tsv_sha256": policy["w2_followup_files"]["new_control_results.tsv"],
        "controls_passed": True,
        "pocket_verification_passed": True,
        "central_approved": True,
        "new_criterion_application_authorized": True,
        "non_sealing": True,
        "training_authorized": False,
        "sealing_authorized": False,
    }


def verify_w2_dual(
    w2_old_bundle: Mapping[str, Any],
    w2_followup_bundle: Mapping[str, Any],
    prior_selection_plan: Mapping[str, Any],
    policy: Mapping[str, Any] = DEFAULT_POLICY,
) -> dict[str, Any]:
    _seal(isinstance(prior_selection_plan, Mapping), "prior selection plan must be a mapping")
    _seal(
        set(prior_selection_plan) == {"ref_to_prior_ids", "lexfirst", "local"},
        "prior selection plan schema keys mismatch",
    )
    for key in ("ref_to_prior_ids", "lexfirst", "local"):
        _seal(
            isinstance(prior_selection_plan[key], Mapping)
            and bool(prior_selection_plan[key]),
            f"prior selection plan section missing/empty: {key}",
        )
    old = verify_w2_old_bundle(w2_old_bundle, policy)
    followup = verify_w2_followup_bundle(
        w2_followup_bundle, old, policy, prior_selection_plan
    )
    all_controls_pass = bool(
        old["controls_pass"] and followup["controls_pass"]
    )
    return {
        "schema_id": "betelgeuze.step11_stage2_5_2.w3_dual_w2_verification/1.0.0",
        "policy_protocol_sha256": policy["protocol_sha256"],
        "policy_target_set_sha256": policy["target_set_sha256"],
        "policy_target_count": policy["target_count"],
        "old": old,
        "followup": followup,
        "old_controls_pass": old["controls_pass"],
        "followup_controls_pass": followup["controls_pass"],
        "all_controls_pass": all_controls_pass,
        "pocket_integrity_pass": bool(
            old["n_cases"] > 0
            and old["n_hits"] > 0
            and old["n_clusters"] > 0
            and old["affected"] == int(policy["w2_pockets"]["affected"])
            and old["losing_all_members"] == int(policy["w2_pockets"]["losing_all_members"])
            and followup["n_updated_cases"] == old["n_cases"]
            and followup["n_updated_hits"] == old["n_hits"]
            and followup["n_updated_clusters"] == old["n_clusters"]
        ),
        "w2_old_commit_verified": (
            w2_old_bundle.get("source_kind") == "git_object"
            and _git_commit_exists(str(w2_old_bundle.get("source_commit")))
        ),
        "w2_followup_commit_verified": (
            w2_followup_bundle.get("source_kind") == "git_object"
            and _git_commit_exists(str(w2_followup_bundle.get("source_commit")))
        ),
    }


def load_w2_dual_bundles(
    prior_selection_plan_path: str | Path = _PRIOR_SELECTION_PLAN,
    policy: Mapping[str, Any] = DEFAULT_POLICY,
) -> tuple[dict[str, Any], dict[str, Any]]:
    plan_path = Path(prior_selection_plan_path)
    plan_sha = sha256_file(plan_path)
    _seal(
        plan_sha == policy["prior_selection_plan_sha256"],
        f"prior selection plan SHA mismatch: {plan_sha}",
    )
    plan = read_json(plan_path)
    _seal(isinstance(plan, Mapping), "prior selection plan malformed")
    old_bundle = load_git_w2_bundle(
        policy["w2_old_commit"], policy["w2_old_base"], policy["w2_old_files"]
    )
    followup_bundle = load_git_w2_bundle(
        policy["w2_followup_commit"],
        policy["w2_followup_base"],
        policy["w2_followup_files"],
    )
    return old_bundle, followup_bundle, plan


def _count_case_calls(calls: Sequence[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for call in calls:
        counts[call] = counts.get(call, 0) + 1
    return counts


def build_expected_trusted_anchor(
    policy: Mapping[str, Any], w2_dual: Mapping[str, Any]
) -> dict[str, Any]:
    old = w2_dual["old"]
    followup = w2_dual["followup"]
    return {
        "schema_id": "betelgeuze.step11_stage2_5_2.w3_trusted_anchor/1.0.0",
        "anchor_kind": "synthetic_fixture_test_only"
        if policy.get("synthetic_fixture")
        else "pre_review_trusted_expectation",
        "protocol_sha256": policy["protocol_sha256"],
        "target_set_sha256": policy["target_set_sha256"],
        "target_count": policy["target_count"],
        "policy_sha256": canonical_json_sha256(policy),
        "w2_old_commit": policy["w2_old_commit"],
        "w2_followup_commit": policy["w2_followup_commit"],
        "w2_old_bundle_sha256": old["bundle_sha256"],
        "w2_followup_bundle_sha256": followup["bundle_sha256"],
        "w2_old_summary_sha256": old["summary_sha256"],
        "w2_followup_summary_sha256": followup["summary_sha256"],
        "w2_old_controls_sha256": old["files"]["pocket_controls.tsv"],
        "w2_followup_controls_sha256": followup["files"]["new_control_results.tsv"],
        "w2_old_cases_sha256": old["files"]["pocket_cases.tsv"],
        "w2_old_hits_sha256": old["files"]["pocket_hits.tsv"],
        "w2_old_clusters_sha256": old["files"]["pocket_clusters.tsv"],
        "w2_updated_hit_calls_sha256": followup["files"]["updated_hit_calls.tsv"],
        "w2_updated_case_results_sha256": followup["files"]["updated_case_results.tsv"],
        "w2_updated_cluster_results_sha256": followup["files"]["updated_cluster_results.tsv"],
        "w2_alt_hit_results_sha256": followup["files"]["alternative_hit_results.tsv"],
        "w2_alt_ref_results_sha256": followup["files"]["alternative_reference_alt_results.tsv"],
        "w2_control_positions_sha256": followup["files"]["control_ligand_positions.tsv"],
    }


def _approval_body_digest(bundle: Mapping[str, Any]) -> str:
    body = {k: v for k, v in bundle.items() if k != "attestation"}
    return canonical_json_sha256(body)


def issue_synthetic_approval_bundle(
    policy: Mapping[str, Any],
    w2_dual: Mapping[str, Any],
    trusted_anchor: Mapping[str, Any],
    *,
    approval_id: str = "SYNTHETIC-W3-APPROVAL-0001",
    nonce: str = "synthetic-fixture-nonce-0001",
    issued_at: str = "2026-12-28T00:00:00+00:00",
) -> dict[str, Any]:
    old = w2_dual["old"]
    followup = w2_dual["followup"]
    anchor = dict(trusted_anchor)
    anchor_sha = canonical_json_sha256(anchor)
    bundle: dict[str, Any] = {
        "schema_id": _APPROVAL_BUNDLE_SCHEMA,
        "bundle_version": 1,
        "issued_by": "synthetic_fixture_test_only" if policy.get("synthetic_fixture") else "central-review",
        "issued_at": issued_at,
        "approval_id": approval_id,
        "single_use_nonce": nonce,
        "purpose": "stage11_stage2_5_2_w3_dual_w2_review_only",
        "protocol_sha256": policy["protocol_sha256"],
        "target_set_sha256": policy["target_set_sha256"],
        "target_count": policy["target_count"],
        "policy_sha256": canonical_json_sha256(policy),
        "w2_old_commit": policy["w2_old_commit"],
        "w2_followup_commit": policy["w2_followup_commit"],
        "w2_old_bundle_sha256": old["bundle_sha256"],
        "w2_followup_bundle_sha256": followup["bundle_sha256"],
        "w2_old_summary_sha256": old["summary_sha256"],
        "w2_followup_summary_sha256": followup["summary_sha256"],
        "w2_old_controls": {
            "n_total": old["controls"]["n_total"],
            "n_pass": old["controls"]["n_pass"],
            "panel_gate_pass": old["controls"]["panel_gate_pass"],
        },
        "w2_new_controls": {
            "n_total": followup["new_controls"]["n_total"],
            "n_pass": followup["new_controls"]["n_pass"],
            "panel_gate_pass": followup["new_controls"]["panel_gate_pass"],
        },
        "w2_pocket_integrity": {
            "verified": bool(w2_dual["pocket_integrity_pass"]),
            "n_cases": old["n_cases"],
            "n_hits": old["n_hits"],
            "n_clusters": old["n_clusters"],
            "affected": old["affected"],
            "losing_all_members": old["losing_all_members"],
            "old_cases_tsv_sha256": old["files"]["pocket_cases.tsv"],
            "old_hits_tsv_sha256": old["files"]["pocket_hits.tsv"],
            "old_clusters_tsv_sha256": old["files"]["pocket_clusters.tsv"],
            "updated_hit_calls_tsv_sha256": followup["files"]["updated_hit_calls.tsv"],
            "updated_case_results_tsv_sha256": followup["files"]["updated_case_results.tsv"],
            "updated_cluster_results_tsv_sha256": followup["files"]["updated_cluster_results.tsv"],
        },
        "booleans": {
            "old_controls_pass": bool(old["controls_pass"]),
            "new_controls_pass": bool(followup["controls_pass"]),
            "pocket_integrity_pass": bool(w2_dual["pocket_integrity_pass"]),
            "protocol_binding_pass": True,
            "target_set_binding_pass": True,
            "trusted_anchor_binding_pass": True,
            "single_use_replay_guard_pass": True,
        },
        "approval_scope": {
            "applies_to": "stage11_stage2_5_2_w3_review_only",
            "allows_g4_unlock": False,
            "allows_g6_unlock": False,
            "allows_sealing": False,
            "allows_training": False,
            "allows_inference": False,
            "allows_docking": False,
            "allows_official_k_change": False,
            "allows_r41_training": False,
        },
        "trusted_anchor": anchor,
        "trusted_anchor_sha256": anchor_sha,
        "attestation": {
            "scheme": "sha256-binding-not-production-signature",
            "body_sha256": "",
        },
    }
    bundle["attestation"]["body_sha256"] = _approval_body_digest(bundle)
    return bundle


def verify_central_approval_bundle(
    bundle: Mapping[str, Any],
    policy: Mapping[str, Any],
    w2_dual: Mapping[str, Any],
    trusted_anchor: Mapping[str, Any],
    *,
    allow_synthetic: bool = False,
    used_approval_nonces: set[str] | None = None,
) -> dict[str, Any]:
    _seal(isinstance(bundle, Mapping), "approval bundle missing/malformed")
    _seal(isinstance(trusted_anchor, Mapping), "trusted anchor missing/malformed")
    if not allow_synthetic:
        _seal(not policy.get("synthetic_fixture"), "synthetic policy rejected in production")
        _seal(
            bundle.get("issued_by") != "synthetic_fixture_test_only",
            "synthetic approval rejected in production path",
        )
        _seal(
            trusted_anchor.get("anchor_kind") != "synthetic_fixture_test_only",
            "synthetic trusted anchor rejected in production path",
        )
    else:
        _seal(
            bool(policy.get("synthetic_fixture")),
            "synthetic allowance is forbidden for production policy",
        )
    _seal(bundle.get("schema_id") == _APPROVAL_BUNDLE_SCHEMA, "approval schema id mismatch")
    _seal(bundle.get("bundle_version") == 1, "approval bundle_version mismatch")
    _seal(bundle.get("purpose") == "stage11_stage2_5_2_w3_dual_w2_review_only", "approval purpose mismatch")
    _seal(bool(str(bundle.get("approval_id", "")).strip()), "approval id missing")
    _seal(bool(str(bundle.get("single_use_nonce", "")).strip()), "approval nonce missing")
    _seal(bool(str(bundle.get("issued_by", "")).strip()), "approval issuer missing")
    _seal(bool(str(bundle.get("issued_at", "")).strip()), "approval issued_at missing")
    attest = bundle.get("attestation")
    _seal(isinstance(attest, Mapping), "approval attestation missing")
    _seal(attest.get("scheme") == "sha256-binding-not-production-signature", "approval attestation scheme mismatch")
    _seal(
        attest.get("body_sha256") == _approval_body_digest(bundle),
        "approval body SHA-256 self-consistency mismatch",
    )
    expected_anchor = build_expected_trusted_anchor(policy, w2_dual)
    _seal(dict(trusted_anchor) == expected_anchor, "trusted anchor differs from independently derived anchor")
    anchor_sha = canonical_json_sha256(expected_anchor)
    _seal(bundle.get("trusted_anchor_sha256") == anchor_sha, "approval anchor SHA mismatch")
    _seal(dict(bundle.get("trusted_anchor", {})) == expected_anchor, "approval embedded anchor mismatch")
    old = w2_dual["old"]
    followup = w2_dual["followup"]
    _seal(old.get("source_commit") == policy["w2_old_commit"], "old W2 commit binding mismatch")
    _seal(followup.get("source_commit") == policy["w2_followup_commit"], "followup W2 commit binding mismatch")
    _seal(old.get("bundle_sha256") == policy.get("_expected_old_bundle_sha256", old.get("bundle_sha256")), "old W2 bundle digest mismatch")
    _seal(followup.get("bundle_sha256") == policy.get("_expected_followup_bundle_sha256", followup.get("bundle_sha256")), "followup W2 bundle digest mismatch")
    checks = {
        "protocol_sha256": (policy["protocol_sha256"], expected_anchor["protocol_sha256"]),
        "target_set_sha256": (policy["target_set_sha256"], expected_anchor["target_set_sha256"]),
        "target_count": (policy["target_count"], expected_anchor["target_count"]),
        "policy_sha256": (
            canonical_json_sha256(policy),
            expected_anchor["policy_sha256"],
        ),
        "w2_old_commit": (policy["w2_old_commit"], expected_anchor["w2_old_commit"]),
        "w2_followup_commit": (policy["w2_followup_commit"], expected_anchor["w2_followup_commit"]),
        "w2_old_bundle_sha256": (old["bundle_sha256"], expected_anchor["w2_old_bundle_sha256"]),
        "w2_followup_bundle_sha256": (followup["bundle_sha256"], expected_anchor["w2_followup_bundle_sha256"]),
        "w2_old_summary_sha256": (old["summary_sha256"], expected_anchor["w2_old_summary_sha256"]),
        "w2_followup_summary_sha256": (followup["summary_sha256"], expected_anchor["w2_followup_summary_sha256"]),
    }
    for key, (expected_value, anchor_value) in checks.items():
        _seal(bundle.get(key) == expected_value, f"approval {key} mismatch")
        _seal(expected_value == anchor_value, f"anchor {key} mismatch")
    expected_controls_old = {
        "n_total": old["controls"]["n_total"],
        "n_pass": old["controls"]["n_pass"],
        "panel_gate_pass": old["controls"]["panel_gate_pass"],
    }
    expected_controls_new = {
        "n_total": followup["new_controls"]["n_total"],
        "n_pass": followup["new_controls"]["n_pass"],
        "panel_gate_pass": followup["new_controls"]["panel_gate_pass"],
    }
    _seal(bundle.get("w2_old_controls") == expected_controls_old, "approval old controls summary mismatch")
    _seal(bundle.get("w2_new_controls") == expected_controls_new, "approval new controls summary mismatch")
    pocket = bundle.get("w2_pocket_integrity")
    _seal(isinstance(pocket, Mapping), "approval pocket integrity missing")
    expected_pocket = {
        "verified": bool(w2_dual["pocket_integrity_pass"]),
        "n_cases": old["n_cases"],
        "n_hits": old["n_hits"],
        "n_clusters": old["n_clusters"],
        "affected": old["affected"],
        "losing_all_members": old["losing_all_members"],
        "old_cases_tsv_sha256": old["files"]["pocket_cases.tsv"],
        "old_hits_tsv_sha256": old["files"]["pocket_hits.tsv"],
        "old_clusters_tsv_sha256": old["files"]["pocket_clusters.tsv"],
        "updated_hit_calls_tsv_sha256": followup["files"]["updated_hit_calls.tsv"],
        "updated_case_results_tsv_sha256": followup["files"]["updated_case_results.tsv"],
        "updated_cluster_results_tsv_sha256": followup["files"]["updated_cluster_results.tsv"],
    }
    _seal(dict(pocket) == expected_pocket, "approval pocket integrity binding mismatch")
    booleans = bundle.get("booleans")
    _seal(isinstance(booleans, Mapping), "approval booleans missing")
    expected_booleans = {
        "old_controls_pass": bool(old["controls_pass"]),
        "new_controls_pass": bool(followup["controls_pass"]),
        "pocket_integrity_pass": bool(w2_dual["pocket_integrity_pass"]),
        "protocol_binding_pass": True,
        "target_set_binding_pass": True,
        "trusted_anchor_binding_pass": True,
        "single_use_replay_guard_pass": True,
    }
    _seal(dict(booleans) == expected_booleans, "approval boolean summary mismatch")
    scope = bundle.get("approval_scope")
    _seal(isinstance(scope, Mapping), "approval scope missing")
    required_scope = {
        "applies_to": "stage11_stage2_5_2_w3_review_only",
        "allows_g4_unlock": False,
        "allows_g6_unlock": False,
        "allows_sealing": False,
        "allows_training": False,
        "allows_inference": False,
        "allows_docking": False,
        "allows_official_k_change": False,
        "allows_r41_training": False,
    }
    _seal(dict(scope) == required_scope, "approval scope altered")
    _seal(bool(old.get("parsers_ok")) and bool(followup.get("parsers_ok")), "W2 parsers not verified")
    _seal(bool(old["controls_pass"]), "old W2 controls failed; approval cannot pass")
    _seal(bool(followup["controls_pass"]), "followup W2 controls failed; approval cannot pass")
    _seal(bool(w2_dual["pocket_integrity_pass"]), "pocket integrity failed; approval cannot pass")
    nonce = str(bundle["single_use_nonce"])
    approval_id = str(bundle["approval_id"])
    if used_approval_nonces is not None:
        _seal(nonce not in used_approval_nonces, "approval nonce replayed")
        _seal(approval_id not in used_approval_nonces, "approval id replayed")
    return {
        "verified": True,
        "approved": True,
        "approval_id": approval_id,
        "single_use_nonce": nonce,
        "anchor_sha256": anchor_sha,
        "attestation_sha256": str(attest["body_sha256"]),
        "scope": dict(required_scope),
        "computed_binding": {
            "protocol_sha256": policy["protocol_sha256"],
            "target_set_sha256": policy["target_set_sha256"],
            "target_count": policy["target_count"],
            "policy_sha256": canonical_json_sha256(policy),
            "w2_old_bundle_sha256": old["bundle_sha256"],
            "w2_followup_bundle_sha256": followup["bundle_sha256"],
        },
    }


def evaluate_central_approval_gate(
    w2_dual: Mapping[str, Any],
    policy: Mapping[str, Any] = DEFAULT_POLICY,
    *,
    approval_bundle: Mapping[str, Any] | None = None,
    trusted_anchor: Mapping[str, Any] | None = None,
    allow_synthetic: bool = False,
    used_approval_nonces: set[str] | None = None,
    consume_approval: bool = False,
) -> dict[str, Any]:
    blockers: list[str] = []
    if not (w2_dual.get("old", {}).get("parsers_ok") and w2_dual.get("followup", {}).get("parsers_ok")):
        blockers.append("W2_PARSERS_NOT_VERIFIED")
    if not w2_dual.get("old_controls_pass", False):
        blockers.append("OLD_W2_CONTROLS_FAILED_11_OF_13_P_02_P_03")
    if not w2_dual.get("followup_controls_pass", False):
        blockers.append("FOLLOWUP_W2_CONTROLS_FAILED_8_OF_9_N_10")
    if not w2_dual.get("pocket_integrity_pass", False):
        blockers.append("W2_POCKET_INTEGRITY_NOT_VERIFIED")
    if not policy.get("synthetic_fixture"):
        _seal(
            policy["protocol_sha256"] == _PROTOCOL_SHA256,
            "default production policy protocol SHA tampered",
        )
        _seal(
            policy["target_set_sha256"] == _ROSTER_DIGEST,
            "default production policy target-set digest tampered",
        )
        roster_path = _PRIOR_W3_ROSTER
        if roster_path.is_file():
            rows = read_tsv_text(roster_path.read_text(encoding="utf-8"))
            ids = [r.get("pdb_id", "") for r in rows]
            if canonical_ids_digest(ids) != policy["target_set_sha256"]:
                blockers.append("TARGET_SET_DIGEST_RECOMPUTATION_MISMATCH")
            if len(ids) != int(policy["target_count"]):
                blockers.append("TARGET_SET_COUNT_MISMATCH")
        protocol_path = (
            _STAGE2_4_ROOT / "step11_stage2_4_statistical_protocol_v2_2.json"
        )
        if protocol_path.is_file() and sha256_file(protocol_path) != policy["protocol_sha256"]:
            blockers.append("PROTOCOL_SHA_RECOMPUTATION_MISMATCH")
    if blockers:
        return {
            "status": "BLOCKED_W2_CONTROLS_OR_BINDING",
            "approved": False,
            "approval_granted": False,
            "booleans_only_insufficient": True,
            "blockers": blockers,
            "recomputed": {
                "old_controls_pass": bool(w2_dual.get("old_controls_pass", False)),
                "followup_controls_pass": bool(w2_dual.get("followup_controls_pass", False)),
                "pocket_integrity_pass": bool(w2_dual.get("pocket_integrity_pass", False)),
            },
            "gate_mutations_allowed": False,
        }
    if approval_bundle is None:
        return {
            "status": "BLOCKED_MISSING_CENTRAL_APPROVAL_BUNDLE",
            "approved": False,
            "approval_granted": False,
            "booleans_only_insufficient": True,
            "blockers": ["MISSING_CENTRAL_APPROVAL_BUNDLE"],
            "recomputed": {
                "old_controls_pass": True,
                "followup_controls_pass": True,
                "pocket_integrity_pass": True,
            },
            "gate_mutations_allowed": False,
        }
    if trusted_anchor is None:
        return {
            "status": "BLOCKED_MISSING_TRUSTED_CENTRAL_ANCHOR",
            "approved": False,
            "approval_granted": False,
            "booleans_only_insufficient": True,
            "blockers": ["MISSING_TRUSTED_CENTRAL_ANCHOR"],
            "recomputed": {
                "old_controls_pass": True,
                "followup_controls_pass": True,
                "pocket_integrity_pass": True,
            },
            "gate_mutations_allowed": False,
        }
    try:
        verified = verify_central_approval_bundle(
            approval_bundle,
            policy,
            w2_dual,
            trusted_anchor,
            allow_synthetic=allow_synthetic,
            used_approval_nonces=used_approval_nonces,
        )
    except AuditError as exc:
        return {
            "status": "BLOCKED_APPROVAL_VERIFICATION_FAILED",
            "approved": False,
            "approval_granted": False,
            "booleans_only_insufficient": True,
            "blockers": [f"APPROVAL_VERIFICATION_FAILED:{exc}"],
            "gate_mutations_allowed": False,
        }
    if used_approval_nonces is not None and consume_approval:
        used_approval_nonces.add(str(approval_bundle["single_use_nonce"]))
        used_approval_nonces.add(str(approval_bundle["approval_id"]))
    return {
        "status": "APPROVED_FOR_REVIEW_ONLY",
        "approved": True,
        "approval_granted": True,
        "approval_for_review_only": True,
        "booleans_only_insufficient": True,
        "blockers": [],
        "verified_approval": verified,
        "gate_mutations_allowed": False,
        "sealing_or_gate_mutation_allowed": False,
    }


def read_fasta_records(path: str | Path) -> dict[str, str]:
    records: dict[str, str] = {}
    current: str | None = None
    chunks: list[str] = []
    with Path(path).open(encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                if current is not None:
                    records[current] = "".join(chunks).upper()
                current = line[1:].split()[0]
                _seal(current not in records, f"duplicate FASTA header: {current}")
                chunks = []
            else:
                _seal(current is not None, f"sequence before header in {path}")
                chunks.append(line)
    if current is not None:
        records[current] = "".join(chunks).upper()
    _seal(bool(records), f"empty FASTA: {path}")
    return records


def _parse_span_edges(
    tsv_path: str | Path,
    meta: Mapping[str, Any],
    seq_text: Mapping[str, str],
    *,
    min_fident: float = 0.30,
    min_cov: float = 0.80,
) -> dict[str, Any]:
    path = Path(tsv_path)
    _seal(path.is_file(), f"self-span TSV missing: {path}")
    _seal(
        meta.get("output_sha256") == sha256_file(path),
        "self-span TSV SHA-256 mismatch against pinned meta",
    )
    edges: set[tuple[str, str]] = set()
    rows = 0
    self_rows = 0
    qualified_rows = 0
    invalid_rows = 0
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            line = raw.rstrip("\n")
            if not line:
                continue
            rows += 1
            parts = line.split("\t")
            if len(parts) != 12:
                invalid_rows += 1
                continue
            q, t = parts[0], parts[1]
            try:
                fident = float(parts[2])
                alnlen = int(parts[3])
                qlen = int(parts[4])
                tlen = int(parts[5])
                qstart = int(parts[6])
                qend = int(parts[7])
                tstart = int(parts[8])
                tend = int(parts[9])
            except ValueError:
                invalid_rows += 1
                continue
            if q not in seq_text or t not in seq_text:
                invalid_rows += 1
                continue
            if q == t:
                self_rows += 1
                continue
            if alnlen < 0 or qlen <= 0 or tlen <= 0:
                invalid_rows += 1
                continue
            if min(qstart, qend, tstart, tend) <= 0:
                invalid_rows += 1
                continue
            qspan = abs(qend - qstart) + 1
            tspan = abs(tend - tstart) + 1
            if qspan > qlen or tspan > tlen:
                invalid_rows += 1
                continue
            qcov = qspan / float(qlen)
            tcov = tspan / float(tlen)
            if fident >= min_fident and min(qcov, tcov) >= min_cov:
                edges.add((q, t))
                qualified_rows += 1
    _seal(rows == int(meta.get("rows", -1)), f"self-span row count mismatch: {rows} != {meta.get('rows')}")
    _seal(invalid_rows == 0, f"self-span TSV invalid rows: {invalid_rows}")
    _seal(rows > 0 and bool(edges), "self-span TSV produced no qualified edges")
    return {
        "rows": rows,
        "self_rows": self_rows,
        "qualified_rows": qualified_rows,
        "unique_undirected_edges": len(edges),
        "invalid_rows": invalid_rows,
        "edges": sorted(edges),
        "qualification": {
            "min_fident": min_fident,
            "min_aligned_span_coverage_both": min_cov,
            "formula": "qspan=(abs(qend-qstart)+1)/qlen; tspan=(abs(tend-tstart)+1)/tlen; fident>=0.30 and min(qspan,tspan)>=0.80",
        },
    }


def _span_clusters_for_selection(
    struct_hashes: Mapping[str, Sequence[str]],
    baseline_ids: set[str],
    edges: Sequence[tuple[str, str]],
) -> dict[str, Any]:
    structures = sorted(struct_hashes)
    _seal(bool(structures), "empty structure selection")
    nodes: set[str] = set()
    for pid in structures:
        _seal(
            bool(struct_hashes[pid]),
            f"structure has no sequence hashes: {pid}",
        )
        nodes.update(str_hashes for str_hashes in struct_hashes[pid])
    parent_seq = {node: node for node in nodes}

    def find_seq(node: str) -> str:
        while parent_seq[node] != node:
            parent_seq[node] = parent_seq[parent_seq[node]]
            node = parent_seq[node]
        return node

    def union_seq(a: str, b: str) -> None:
        ra, rb = find_seq(a), find_seq(b)
        if ra != rb:
            parent_seq[rb] = ra

    for a, b in edges:
        if a in nodes and b in nodes:
            union_seq(a, b)

    parent_struct = {pid: pid for pid in structures}

    def find_struct(pid: str) -> str:
        while parent_struct[pid] != pid:
            parent_struct[pid] = parent_struct[parent_struct[pid]]
            pid = parent_struct[pid]
        return pid

    def union_struct(a: str, b: str) -> None:
        ra, rb = find_struct(a), find_struct(b)
        if ra != rb:
            parent_struct[rb] = ra

    owner: dict[str, str] = {}
    for pid in structures:
        for seq_hash in struct_hashes[pid]:
            root = find_seq(seq_hash)
            other = owner.get(root)
            if other is None:
                owner[root] = pid
            else:
                union_struct(pid, other)
    grouped: dict[str, list[str]] = {}
    for pid in structures:
        grouped.setdefault(find_struct(pid), []).append(pid)
    clusters: list[dict[str, Any]] = []
    for members in sorted((sorted(m) for m in grouped.values()), key=lambda m: m[0]):
        new_only = not any(pid in baseline_ids for pid in members)
        clusters.append(
            {
                "cluster_id": "span_b_selected_" + sha256_text("\n".join(members))[:16],
                "members": members,
                "size": len(members),
                "new_only_vs_573_baseline": new_only,
                "n_early_members": sum(1 for p in members if p not in baseline_ids),
                "early_member_pdb_ids": [p for p in members if p not in baseline_ids],
            }
        )
    new_only_clusters = [c for c in clusters if c["new_only_vs_573_baseline"]]
    return {
        "cluster_count": len(clusters),
        "structure_count": len(structures),
        "selected_sequence_count": len(nodes),
        "new_only_cluster_count": len(new_only_clusters),
        "new_only_early_member_count": sum(c["n_early_members"] for c in new_only_clusters),
        "new_only_clusters": new_only_clusters,
        "clusters": clusters,
    }


def _load_baseline_and_early_sequences(
    policy: Mapping[str, Any],
) -> dict[str, Any]:
    for label, path, expected in (
        ("roster", _PRIOR_W3_ROSTER, policy["prior_roster_sha256"]),
        ("structure_tsv", _PRIOR_STRUCTURE_TSV, policy["prior_structure_sha256"]),
        ("prelim_meta", _PRIOR_PRELIM_META, policy["prior_self_span_meta_sha256"]),
        ("prelim_tsv", _PRIOR_SELF_SPAN_TSV, policy["prior_self_span_sha256"]),
        ("all_573", _ALL_573_TSV, policy["all_573_sha256"]),
        ("baseline_manifest", _BASELINE_MANIFEST, policy["baseline_manifest_sha256"]),
        ("baseline_fasta", _PRIOR_BASELINE_FASTA, policy["baseline_fasta_sha256"]),
        ("prior_w3_json", _PRIOR_W3_JSON, policy["prior_stage2_5_w3_audit_sha256"]),
        ("prior_s251_json", _PRIOR_AUDIT_JSON, policy["prior_stage2_5_1_audit_sha256"]),
    ):
        actual = sha256_file(path)
        _seal(actual == expected, f"{label} SHA-256 mismatch: {actual} != {expected}")
    meta = read_json(_PRIOR_PRELIM_META)
    _seal(isinstance(meta, Mapping), "prelim meta malformed")
    provenance = meta.get("provenance")
    _seal(isinstance(provenance, Mapping), "prelim meta provenance missing")
    query_fasta_path = Path(str(provenance.get("query_fasta_path", "")))
    _seal(query_fasta_path.is_file(), f"combined query FASTA missing: {query_fasta_path}")
    _seal(
        sha256_file(query_fasta_path) == provenance.get("query_fasta_sha256"),
        "combined query FASTA hash mismatch",
    )
    combined_seqs = read_fasta_records(query_fasta_path)
    seq_text: dict[str, str] = {}
    for header, seq in combined_seqs.items():
        digest = sha256_text(seq)
        _seal(header == digest, f"combined FASTA header is not sequence SHA-256: {header}")
        seq_text[digest] = seq
    _seal(len(seq_text) == int(provenance.get("query_fasta_records", -1)), "combined FASTA record count mismatch")
    _seal(sum(len(v) for v in seq_text.values()) == int(provenance.get("query_fasta_bases", -1)), "combined FASTA base count mismatch")
    baseline_fasta = read_fasta_records(_PRIOR_BASELINE_FASTA)
    manifest = read_json(_BASELINE_MANIFEST)
    _seal(isinstance(manifest, Mapping), "baseline manifest malformed")
    entries = manifest.get("entries")
    _seal(isinstance(entries, list), "baseline manifest entries missing")
    _seal(len(entries) == int(manifest.get("n_entries", -1)), "baseline manifest entry count mismatch")
    all573_rows = read_tsv_text(_ALL_573_TSV.read_text(encoding="utf-8"))
    all573_ids = [r["pdb_id"] for r in all573_rows]
    _seal(len(all573_ids) == 573 and len(set(all573_ids)) == 573, "all_573 PDB IDs not 573 unique")
    by_pdb_manifest = {str(e["pdb_id"]): e for e in entries}
    _seal(len(by_pdb_manifest) == len(entries), "baseline manifest duplicate pdb_id")
    _seal(set(all573_ids) <= set(by_pdb_manifest), "all_573 IDs missing from baseline manifest")
    baseline_struct: dict[str, list[str]] = {}
    for pid in sorted(all573_ids):
        hashes: list[str] = []
        for seq_id in by_pdb_manifest[pid]["sequences"]:
            _seal(str(seq_id) in baseline_fasta, f"baseline sequence ID missing: {seq_id}")
            seq = baseline_fasta[str(seq_id)].upper()
            digest = sha256_text(seq)
            _seal(digest in seq_text, f"baseline sequence absent from combined FASTA: {seq_id}")
            _seal(seq_text[digest] == seq, f"baseline sequence text mismatch: {seq_id}")
            hashes.append(digest)
        _seal(bool(hashes), f"baseline structure has no sequences: {pid}")
        baseline_struct[pid] = hashes
    roster_rows = read_tsv_text(_PRIOR_W3_ROSTER.read_text(encoding="utf-8"))
    _seal(len(roster_rows) == 293, "early roster must have 293 rows")
    roster_ids = [r["pdb_id"] for r in roster_rows]
    _seal(len(set(roster_ids)) == 293, "early roster duplicate pdb_id")
    _seal(
        canonical_ids_digest(roster_ids) == policy["target_set_sha256"],
        "early roster canonical digest mismatch",
    )
    structure_rows = read_tsv_text(_PRIOR_STRUCTURE_TSV.read_text(encoding="utf-8"))
    struct_by_pdb = validate_roster_structure_ledger(roster_rows, structure_rows)
    early_struct: dict[str, list[str]] = {}
    for row in roster_rows:
        pid = row["pdb_id"]
        hashes = [h for h in row["sequence_hashes"].split(";") if h]
        _seal(bool(hashes), f"early candidate has no sequence_hashes: {pid}")
        _seal(len(set(hashes)) == len(hashes), f"early candidate has duplicate sequence hash: {pid}")
        for digest in hashes:
            _seal(digest in seq_text, f"early sequence hash absent from combined FASTA: {pid}:{digest}")
        early_struct[pid] = hashes
    meta_edges = _parse_span_edges(_PRIOR_SELF_SPAN_TSV, meta, seq_text)
    return {
        "seq_text": seq_text,
        "baseline_struct": baseline_struct,
        "early_struct": early_struct,
        "roster_rows": roster_rows,
        "roster_by_pdb": {r["pdb_id"]: r for r in roster_rows},
        "structure_rows": structure_rows,
        "struct_by_pdb": struct_by_pdb,
        "all573_ids": set(all573_ids),
        "baseline_manifest": manifest,
        "baseline_fasta": baseline_fasta,
        "meta": meta,
        "edges": meta_edges["edges"],
        "edge_info": {
            k: v for k, v in meta_edges.items() if k != "edges"
        },
        "combined_seqs": combined_seqs,
    }


def _verify_old_coordinate_cache(
    structure_rows: Sequence[Mapping[str, str]],
    coordinate_cache_dir: Path = _PRIOR_COORD_DIR,
) -> dict[str, Any]:
    present = 0
    verified = 0
    missing = 0
    mismatched: list[dict[str, str]] = []
    for row in structure_rows:
        if row.get("coordinate_status") != "present":
            continue
        present += 1
        path = coordinate_cache_dir / f"{row['pdb_id']}.cif.gz"
        if not path.is_file():
            missing += 1
            continue
        actual = sha256_file(path)
        if actual != row.get("coordinate_sha256_gz"):
            mismatched.append({"pdb_id": row["pdb_id"], "expected": row.get("coordinate_sha256_gz", ""), "actual": actual})
        else:
            verified += 1
    _seal(not mismatched, f"prior coordinate cache hash mismatch: {mismatched[:3]}")
    return {
        "status": "verified" if missing == 0 and verified == present else (
            "verified_available_cached_files" if verified > 0 else "cache_absent_ci"
        ),
        "coordinate_status_present_count": present,
        "verified_cached_files": verified,
        "missing_cached_files": missing,
        "mismatched": mismatched,
        "note": "Original Stage 2.5.1 coordinate cache is read-only; missing local cache in CI is recorded, mismatch fails closed.",
    }


def load_w3_correction_context(policy: Mapping[str, Any] = DEFAULT_POLICY) -> dict[str, Any]:
    data = _load_baseline_and_early_sequences(policy)
    roster_rows = data["roster_rows"]
    struct_by_pdb = data["struct_by_pdb"]
    for row in roster_rows:
        pid = row["pdb_id"]
        srow = struct_by_pdb[pid]
        flags = evaluate_prior_clear_flags(row, f"roster:{pid}")
        seq_excl = flags["diagnostic_sequence_exclusion"]
        short_hold = flags["diagnostic_short_hold"]
        lig_excl = flags["diagnostic_ligand_exclusion"]
        old_seq_clear = _require_explicit_bool(srow, "prior_sequence_clear", f"structure:{pid}")
        old_lig_clear = _require_explicit_bool(srow, "prior_ligand_clear", f"structure:{pid}")
        old_clear = _require_explicit_bool(srow, "prior_clear_198", f"structure:{pid}")
        _seal(old_seq_clear == (not seq_excl), f"old sequence-clear formula mismatch: {pid}")
        _seal(old_lig_clear == (not lig_excl), f"old ligand-clear formula mismatch: {pid}")
        _seal(old_clear == (old_seq_clear and old_lig_clear), f"old clear formula mismatch: {pid}")
        corrected_seq_clear = (not seq_excl) and (not short_hold)
        corrected_clear = corrected_seq_clear and (not lig_excl)
    reported_clear = {
        r["pdb_id"] for r in roster_rows
        if _require_explicit_bool(struct_by_pdb[r["pdb_id"]], "prior_clear_198", f"structure:{r['pdb_id']}")
    }
    flags_by_pdb = {
        r["pdb_id"]: evaluate_prior_clear_flags(r, f"roster:{r['pdb_id']}")
        for r in roster_rows
    }
    corrected_seq_clear_ids = {
        pid for pid, flags in flags_by_pdb.items()
        if flags["corrected_sequence_clear"]
    }
    corrected_lig_clear_ids = {
        pid for pid, flags in flags_by_pdb.items()
        if flags["corrected_ligand_clear"]
    }
    corrected_clear = {
        pid for pid, flags in flags_by_pdb.items()
        if flags["corrected_prior_clear_198"]
    }
    pb_pass = {
        r["pdb_id"] for r in roster_rows
        if _parse_bool_flag(struct_by_pdb[r["pdb_id"]]["structural_pb_pass"], f"{r['pdb_id']}:pb_pass")
    }
    crystal_pass = {
        r["pdb_id"] for r in roster_rows
        if struct_by_pdb[r["pdb_id"]]["crystallography_status"] == "pass"
    }
    posebusters_pass = {
        r["pdb_id"] for r in roster_rows
        if struct_by_pdb[r["pdb_id"]]["posebusters_status"] == "pass"
    }
    unknown_pb = sorted(pb_pass ^ posebusters_pass)
    _seal(not unknown_pb, f"PB pass set differs from PoseBusters status pass: {unknown_pb[:5]}")
    expected_correction = policy["expected_correction"]
    wrong = sorted(reported_clear - corrected_clear)
    wrong_with_pass = sorted(set(wrong) & pb_pass)
    _seal(len(reported_clear) == int(expected_correction["reported_clear"]), f"reported clear count mismatch: {len(reported_clear)}")
    _seal(len(corrected_clear) == int(expected_correction["corrected_clear"]), f"corrected clear count mismatch: {len(corrected_clear)}")
    _seal(len(pb_pass) == int(expected_correction["structural_pass"]), f"PB pass count mismatch: {len(pb_pass)}")
    _seal(len(reported_clear & pb_pass) == int(expected_correction["reported_clear_and_pass"]), f"reported clear+PB count mismatch: {len(reported_clear & pb_pass)}")
    _seal(len(corrected_clear & pb_pass) == int(expected_correction["corrected_clear_and_pass"]), f"corrected clear+PB count mismatch: {len(corrected_clear & pb_pass)}")
    _seal(len(wrong) == int(expected_correction["wrongly_included"]), f"wrongly included count mismatch: {len(wrong)}")
    _seal(len(wrong_with_pass) == int(expected_correction["wrongly_included_and_pass"]), f"wrongly included PB pass count mismatch: {len(wrong_with_pass)}")
    _seal(wrong_with_pass == sorted(expected_correction["wrongly_included_pass_ids"]), f"wrongly included PB pass IDs mismatch: {wrong_with_pass}")
    _seal(len(crystal_pass) == int(expected_correction["crystallography_pass"]), f"crystallography pass count mismatch: {len(crystal_pass)}")
    _seal(len(roster_rows) - len(crystal_pass) == int(expected_correction["crystallography_reject"]), "crystallography reject count mismatch")
    _seal(len(crystal_pass) - len(pb_pass) == int(expected_correction["posebusters_reject"]), "PoseBusters reject count mismatch")
    coordinate_cache = _verify_old_coordinate_cache(data["structure_rows"])
    corrected_rows: list[dict[str, Any]] = []
    diff_rows: list[dict[str, Any]] = []
    for row in roster_rows:
        pid = row["pdb_id"]
        srow = struct_by_pdb[pid]
        flags = flags_by_pdb[pid]
        seq_excl = flags["diagnostic_sequence_exclusion"]
        short_hold = flags["diagnostic_short_hold"]
        lig_excl = flags["diagnostic_ligand_exclusion"]
        old_seq_clear = _require_explicit_bool(srow, "prior_sequence_clear", f"structure:{pid}")
        old_lig_clear = _require_explicit_bool(srow, "prior_ligand_clear", f"structure:{pid}")
        old_clear = pid in reported_clear
        corrected_seq = pid in corrected_seq_clear_ids
        corrected_lig = pid in corrected_lig_clear_ids
        corrected = pid in corrected_clear
        merged = dict(row)
        merged.update(
            {
                "reported_prior_sequence_clear": str(old_seq_clear),
                "reported_prior_ligand_clear": str(old_lig_clear),
                "reported_prior_clear_198": str(old_clear),
                "corrected_sequence_clear": str(corrected_seq),
                "corrected_ligand_clear": str(corrected_lig),
                "corrected_prior_clear_198": str(corrected),
                "diagnostic_sequence_exclusion_corrected": str(not corrected_seq),
                "diagnostic_short_hold_corrected": str(short_hold),
                "diagnostic_ligand_exclusion_corrected": str(not corrected_lig),
                "structural_pb_pass": str(pid in pb_pass),
                "crystallography_status": srow["crystallography_status"],
                "posebusters_status": srow["posebusters_status"],
                "coordinate_status": srow["coordinate_status"],
                "wrongly_included_in_reported_198": str(pid in wrong),
            }
        )
        corrected_rows.append(merged)
        if pid in wrong:
            diff_rows.append(
                {
                    "pdb_id": pid,
                    "reported_prior_clear_198": "True",
                    "corrected_prior_clear_198": "False",
                    "diagnostic_sequence_exclusion": row["diagnostic_sequence_exclusion"],
                    "diagnostic_short_hold": row["diagnostic_short_hold"],
                    "diagnostic_ligand_exclusion": row["diagnostic_ligand_exclusion"],
                    "structural_pb_pass": "True" if pid in pb_pass else "False",
                    "crystallography_status": srow["crystallography_status"],
                    "posebusters_status": srow["posebusters_status"],
                    "coordinate_status": srow["coordinate_status"],
                    "counted_in_reported_clear_and_pb_51": "True",
                    "removed_from_corrected_clear_pb_37": "True",
                    "structural_pb_pass_of_wrongly_included": "True" if pid in wrong_with_pass else "False",
                }
            )
    return {
        "data": data,
        "reported_clear_ids": sorted(reported_clear),
        "corrected_clear_ids": sorted(corrected_clear),
        "corrected_sequence_clear_ids": sorted(corrected_seq_clear_ids),
        "corrected_ligand_clear_ids": sorted(corrected_lig_clear_ids),
        "structural_pb_pass_ids": sorted(pb_pass),
        "crystallography_pass_ids": sorted(crystal_pass),
        "posebusters_pass_ids": sorted(posebusters_pass),
        "reported_clear_and_pb_pass_ids": sorted(reported_clear & pb_pass),
        "corrected_clear_and_pb_pass_ids": sorted(corrected_clear & pb_pass),
        "wrongly_included_ids": wrong,
        "wrongly_included_and_pb_pass_ids": wrong_with_pass,
        "corrected_rows": corrected_rows,
        "diff_rows": diff_rows,
        "coordinate_cache": coordinate_cache,
        "counts": {
            "roster": len(roster_rows),
            "reported_sequence_clear": 237,
            "corrected_sequence_clear": len(corrected_seq_clear_ids),
            "reported_ligand_clear": 265,
            "corrected_ligand_clear": len(corrected_lig_clear_ids),
            "reported_clear_198_field": len(reported_clear),
            "corrected_clear_198": len(corrected_clear),
            "structural_pb_pass": len(pb_pass),
            "crystallography_pass": len(crystal_pass),
            "crystallography_reject": len(roster_rows) - len(crystal_pass),
            "posebusters_reject": len(crystal_pass) - len(pb_pass),
            "reported_clear_and_pb_pass_51": len(reported_clear & pb_pass),
            "corrected_clear_and_pb_pass_37": len(corrected_clear & pb_pass),
            "wrongly_included_21": len(wrong),
            "wrongly_included_and_pb_pass_14": len(wrong_with_pass),
        },
    }


def build_span_b_sensitivity(
    context: Mapping[str, Any],
    policy: Mapping[str, Any] = DEFAULT_POLICY,
) -> dict[str, Any]:
    baseline_struct = context["data"]["baseline_struct"]
    early_struct = context["data"]["early_struct"]
    baseline_ids = set(baseline_struct)
    edges = context["data"]["edges"]
    corrected_clear_set = set(context["corrected_clear_ids"])
    pb_pass_set = set(context["structural_pb_pass_ids"])
    reported_clear_set = set(context["reported_clear_ids"])
    all_early_ids = sorted(early_struct)
    scenarios_spec = [
        (
            "baseline_573_only",
            [],
        ),
        (
            "all_early_293_added",
            all_early_ids,
        ),
        (
            "structural_pb_pass_early_added",
            sorted(pb_pass_set),
        ),
        (
            "reported_clear_structural_pb_pass_added",
            sorted(reported_clear_set & pb_pass_set),
        ),
        (
            "corrected_clear_structural_pb_pass_added",
            sorted(corrected_clear_set & pb_pass_set),
        ),
    ]
    expected = policy["expected_span_scenarios"]
    output: dict[str, Any] = {
        "method": "selected-structure-induced Span B sequence graph; nodes are sequence hashes present only in the selected structure set; edges are prior frozen MMseqs2 self-span hits meeting fident>=0.30 and min(qspan/qlen,tspan/tlen)>=0.80; unselected structures/sequences cannot bridge components",
        "span_b_edge_count": len(edges),
        "official_K_changed": False,
        "official_primary_K_remains": 101,
        "new_criterion_applied": False,
        "scenarios": {},
    }
    membership_rows: list[dict[str, Any]] = []
    for name, early_ids in scenarios_spec:
        early_id_set = set(early_ids)
        _seal(early_id_set <= set(early_struct), f"scenario early IDs not in roster: {name}")
        selected = dict(baseline_struct)
        selected.update({pid: early_struct[pid] for pid in sorted(early_id_set)})
        result = _span_clusters_for_selection(selected, baseline_ids, edges)
        exp = expected.get(name)
        _seal(isinstance(exp, Mapping), f"expected span scenario missing: {name}")
        for key in ("clusters", "structures", "new_only_clusters", "new_only_members"):
            actual = result[
                {
                    "clusters": "cluster_count",
                    "structures": "structure_count",
                    "new_only_clusters": "new_only_cluster_count",
                    "new_only_members": "new_only_early_member_count",
                }[key]
            ]
            _seal(
                actual == int(exp[key]),
                f"Span B scenario {name} {key} mismatch: {actual} != {exp[key]}",
            )
        _seal(
            len(early_ids) == int(exp["early_structures_added"]),
            f"Span B scenario {name} early count mismatch",
        )
        output["scenarios"][name] = {
            "cluster_count": result["cluster_count"],
            "structure_count": result["structure_count"],
            "baseline_structures": len(baseline_ids),
            "early_structures_added": len(early_ids),
            "early_added_pdb_ids": sorted(early_ids),
            "selected_sequence_count": result["selected_sequence_count"],
            "new_only_cluster_count": result["new_only_cluster_count"],
            "new_only_early_member_count": result["new_only_early_member_count"],
            "new_only_clusters": result["new_only_clusters"],
            "delta_vs_baseline_573": result["cluster_count"] - int(expected["baseline_573_only"]["clusters"]),
            "official_K_changed": False,
            "new_criterion_applied": False,
        }
        for cluster in result["clusters"]:
            for pid in cluster["members"]:
                membership_rows.append(
                    {
                        "scenario": name,
                        "cluster_id": cluster["cluster_id"],
                        "cluster_size": cluster["size"],
                        "new_only_vs_573_baseline": str(cluster["new_only_vs_573_baseline"]),
                        "pdb_id": pid,
                        "set_membership": "baseline_573" if pid in baseline_ids else "early_293",
                    }
                )
    output["regression_comparison"] = {
        "prior_sequence_only_preliminary": {"baseline_573": 197, "all_early_293_added": 303},
        "post_structural_sensitivity": {
            "baseline_573": 197,
            "structural_pb_pass_early_added_82": 228,
            "reported_clear_pb_pass_early_added_51": 215,
            "corrected_clear_pb_pass_early_added_37": 212,
        },
        "corrected_clear_pb_pass_new_only_clusters": 15,
        "excluded_21_can_no_longer_bridge": True,
        "all_counts_recomputed_from_selected_structure_sequences": True,
    }
    output["membership_rows"] = membership_rows
    return output


def build_synthetic_positive_fixture() -> dict[str, Any]:
    """Construct a control-passing synthetic dual-W2 fixture for gate tests only.

    The real W2 controls fail (11/13 and 8/9). This synthetic fixture isolates
    testing of the approval-binding path; it is never evidence of real approval.
    """

    policy = json.loads(json.dumps(dict(DEFAULT_POLICY)))
    policy["synthetic_fixture"] = True
    policy["protocol_sha256"] = "a" * 64
    policy["target_set_sha256"] = "b" * 64
    policy["target_count"] = 293
    policy["w2_old_commit"] = "synthetic-old-commit"
    policy["w2_followup_commit"] = "synthetic-followup-commit"
    old_files = {
        "pocket_cases.tsv": sha256_text("synthetic-old-cases"),
        "pocket_hits.tsv": sha256_text("synthetic-old-hits"),
        "pocket_clusters.tsv": sha256_text("synthetic-old-clusters"),
        "pocket_controls.tsv": sha256_text("synthetic-old-controls"),
    }
    follow_files = {
        "new_control_results.tsv": sha256_text("synthetic-new-controls"),
        "updated_hit_calls.tsv": sha256_text("synthetic-updated-hits"),
        "updated_case_results.tsv": sha256_text("synthetic-updated-cases"),
        "updated_cluster_results.tsv": sha256_text("synthetic-updated-clusters"),
        "alternative_hit_results.tsv": sha256_text("synthetic-alt-hits"),
        "alternative_reference_alt_results.tsv": sha256_text("synthetic-alt-ref"),
        "control_ligand_positions.tsv": sha256_text("synthetic-positions"),
    }
    old = {
        "source_commit": policy["w2_old_commit"],
        "bundle_sha256": sha256_text("synthetic-old-bundle"),
        "summary_sha256": sha256_text("synthetic-old-summary"),
        "controls": {"n_total": 13, "n_pass": 13, "panel_gate_pass": True},
        "files": old_files,
        "n_cases": 97,
        "n_hits": 431,
        "n_clusters": 53,
        "affected": 53,
        "losing_all_members": 49,
        "parsers_ok": True,
        "controls_pass": True,
    }
    follow = {
        "source_commit": policy["w2_followup_commit"],
        "bundle_sha256": sha256_text("synthetic-followup-bundle"),
        "summary_sha256": sha256_text("synthetic-followup-summary"),
        "new_controls": {"n_total": 9, "n_pass": 9, "panel_gate_pass": True},
        "files": follow_files,
        "n_updated_cases": 97,
        "n_updated_hits": 431,
        "n_updated_clusters": 53,
        "parsers_ok": True,
        "controls_pass": True,
    }
    w2_dual = {
        "old": old,
        "followup": follow,
        "old_controls_pass": True,
        "followup_controls_pass": True,
        "all_controls_pass": True,
        "pocket_integrity_pass": True,
    }
    anchor = build_expected_trusted_anchor(policy, w2_dual)
    bundle = issue_synthetic_approval_bundle(policy, w2_dual, anchor)
    positive = evaluate_central_approval_gate(
        w2_dual,
        policy,
        approval_bundle=bundle,
        trusted_anchor=anchor,
        allow_synthetic=True,
    )
    production_rejection = evaluate_central_approval_gate(
        w2_dual,
        policy,
        approval_bundle=bundle,
        trusted_anchor=anchor,
        allow_synthetic=False,
    )
    return {
        "policy": policy,
        "w2_dual": w2_dual,
        "trusted_anchor": anchor,
        "approval_bundle": bundle,
        "positive_gate": positive,
        "production_rejection_gate": production_rejection,
    }


def _git_branch(repo_path: str = _REPO_ROOT) -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", repo_path, "rev-parse", "--abbrev-ref", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return "UNKNOWN"


def _git_head(repo_path: str = _REPO_ROOT) -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", repo_path, "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return "UNKNOWN"


def build_w3_evidence(policy: Mapping[str, Any] = DEFAULT_POLICY) -> dict[str, Any]:
    old_bundle, followup_bundle, plan = load_w2_dual_bundles(policy=policy)
    w2_dual = verify_w2_dual(old_bundle, followup_bundle, plan, policy)
    gate = evaluate_central_approval_gate(w2_dual, policy)
    ctx = load_w3_correction_context(policy)
    span = build_span_b_sensitivity(ctx, policy)
    edge_info = ctx["data"]["edge_info"]
    old_w3 = read_json(_PRIOR_W3_JSON)
    old_5_1 = read_json(_PRIOR_AUDIT_JSON)
    _seal(
        sha256_file(_PRIOR_W3_JSON) == policy["prior_stage2_5_w3_audit_sha256"],
        "prior Stage 2.5 W3 audit JSON SHA mismatch",
    )
    _seal(
        sha256_file(_PRIOR_AUDIT_JSON)
        == policy["prior_stage2_5_1_audit_sha256"],
        "prior Stage 2.5.1 audit JSON SHA mismatch",
    )
    _seal(
        old_w3.get("unknown_4hp7_verification", {}).get("chosen_ligand")
        == old_5_1.get("four_hp7_unknown", {}).get("chosen_ligand"),
        "4HP7 UNKNOWN ligand record changed across prior audits",
    )
    synthetic = build_synthetic_positive_fixture()
    _seal(
        synthetic["positive_gate"]["status"] == "APPROVED_FOR_REVIEW_ONLY"
        and synthetic["positive_gate"]["approved"] is True,
        "synthetic positive approval self-test failed",
    )
    _seal(
        synthetic["production_rejection_gate"]["approved"] is False,
        "synthetic approval was not rejected in production mode",
    )
    counts = ctx["counts"]
    _seal(
        counts["reported_clear_198_field"] == 219
        and counts["corrected_clear_198"] == 198
        and counts["reported_clear_and_pb_pass_51"] == 51
        and counts["corrected_clear_and_pb_pass_37"] == 37
        and counts["wrongly_included_21"] == 21
        and counts["wrongly_included_and_pb_pass_14"] == 14,
        "corrected correction counts do not match pinned expectations",
    )
    old_summary = w2_dual["old"]
    followup_summary = w2_dual["followup"]
    hit_call_counts = dict(sorted(old_summary["hit_call_counts"].items()))
    case_call_counts = _count_case_calls(list(old_summary["case_calls"].values()))
    evidence: dict[str, Any] = {
        "schema_id": "betelgeuze.step11_stage2_5_2.w3.audit/1.0.0",
        "stage": "step11_stage2_5_2_w3",
        "label": "Stage 2.5.2 W3 prior_clear correction, selected-only Span B scenarios, dual-W2 and central-approval binding evidence",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "branch": _git_branch(),
        "head_commit_at_generation": _git_head(),
        "status": "READY_FOR_CENTRAL_REVIEW",
        "central_acceptance": "SEPARATE_NOT_ASSUMED",
        "protocol_reference": {
            "protocol": "step11_stage2_4_statistical_protocol_v2_2.json",
            "protocol_version": "2.2-frozen",
            "protocol_sha256": policy["protocol_sha256"],
            "official_K_preserved": 101,
            "new_criterion_applied": False,
            "new_criterion_application_authorized": False,
        },
        "non_sealing_guards": {
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "STAGE2_TRAINING_AUTHORIZED": False,
            "vault_sealed": False,
            "locked_v1_exists": False,
            "claim_flags": {
                "sealing_allowed": False,
                "training_allowed": False,
                "inference_allowed": False,
                "docking_allowed": False,
                "official_K_change_allowed": False,
            },
            "w3_only_role": "pre_review_evidence_correction_not_admission",
        },
        "input_provenance": {
            "prior_stage2_5_w3_audit_json": {
                "path": str(_PRIOR_W3_JSON),
                "sha256": policy["prior_stage2_5_w3_audit_sha256"],
            },
            "prior_stage2_5_1_audit_json": {
                "path": str(_PRIOR_AUDIT_JSON),
                "sha256": policy["prior_stage2_5_1_audit_sha256"],
            },
            "prior_stage2_5_w3_roster_tsv": {
                "path": str(_PRIOR_W3_ROSTER),
                "sha256": policy["prior_roster_sha256"],
            },
            "prior_stage2_5_1_structure_tsv": {
                "path": str(_PRIOR_STRUCTURE_TSV),
                "sha256": policy["prior_structure_sha256"],
            },
            "baseline_manifest_json": {
                "path": str(_BASELINE_MANIFEST),
                "sha256": policy["baseline_manifest_sha256"],
            },
            "baseline_option_a_fasta": {
                "path": str(_PRIOR_BASELINE_FASTA),
                "sha256": policy["baseline_fasta_sha256"],
            },
            "preliminary_self_span_tsv": {
                "path": str(_PRIOR_SELF_SPAN_TSV),
                "sha256": policy["prior_self_span_sha256"],
            },
            "preliminary_self_span_meta": {
                "path": str(_PRIOR_PRELIM_META),
                "sha256": policy["prior_self_span_meta_sha256"],
            },
            "w2_old_commit": policy["w2_old_commit"],
            "w2_followup_commit": policy["w2_followup_commit"],
            "prior_selection_plan_sha256": policy["prior_selection_plan_sha256"],
            "w2_old_bundle_sha256": old_bundle.get("bundle_sha256", _bundle_digest(old_bundle["files"])),
            "w2_followup_bundle_sha256": followup_bundle.get("bundle_sha256", _bundle_digest(followup_bundle["files"])),
            "prior_files_preserved_not_modified": True,
        },
        "prior_clear_correction": {
            "bug": "diagnostic_short_hold omitted from reported prior_clear_198 computation",
            "corrected_rule": "prior_clear = NOT diagnostic_sequence_exclusion AND NOT diagnostic_short_hold AND NOT diagnostic_ligand_exclusion; missing/malformed flags fail closed",
            "roster_denominator": 293,
            "denominator_preserved": True,
            "counts": counts,
            "reported_clear_198": {
                "count": len(ctx["reported_clear_ids"]),
                "pdb_ids": ctx["reported_clear_ids"],
            },
            "corrected_clear_198": {
                "count": len(ctx["corrected_clear_ids"]),
                "pdb_ids": ctx["corrected_clear_ids"],
            },
            "wrongly_included_in_reported_198": {
                "count": len(ctx["wrongly_included_ids"]),
                "pdb_ids": ctx["wrongly_included_ids"],
            },
            "wrongly_included_and_structural_pb_pass": {
                "count": len(ctx["wrongly_included_and_pb_pass_ids"]),
                "pdb_ids": ctx["wrongly_included_and_pb_pass_ids"],
            },
            "reported_clear_and_structural_pb_pass": {
                "count": len(ctx["reported_clear_and_pb_pass_ids"]),
                "pdb_ids": ctx["reported_clear_and_pb_pass_ids"],
            },
            "corrected_clear_and_structural_pb_pass": {
                "count": len(ctx["corrected_clear_and_pb_pass_ids"]),
                "pdb_ids": ctx["corrected_clear_and_pb_pass_ids"],
            },
            "intersection_change": {
                "reported_51": 51,
                "corrected_37": 37,
                "removed_14": len(ctx["wrongly_included_and_pb_pass_ids"]),
                "removed_14_pdb_ids": ctx["wrongly_included_and_pb_pass_ids"],
            },
            "crystallography_pass_count": len(ctx["crystallography_pass_ids"]),
            "crystallography_reject_count": int(counts["crystallography_reject"]),
            "structural_pb_pass_count": len(ctx["structural_pb_pass_ids"]),
            "posebusters_reject_within_crystallography_pass": int(counts["posebusters_reject"]),
            "four_hp7_unknown_preserved": {
                "source": "prior Stage 2.5 W3 and Stage 2.5.1 evidence hashes preserved",
                "record": old_w3["unknown_4hp7_verification"],
                "included_in_293_roster": False,
                "denominator_preserved": True,
            },
            "coordinate_cache_verification": ctx["coordinate_cache"],
        },
        "span_b_sensitivity": {
            "qualification_rule": edge_info["qualification"],
            "self_span_graph_stats": {
                "rows": edge_info["rows"],
                "self_rows": edge_info["self_rows"],
                "qualified_rows": edge_info["qualified_rows"],
                "unique_undirected_edges": edge_info["unique_undirected_edges"],
                "invalid_rows": edge_info["invalid_rows"],
            },
            "selected_structure_sequences_only": True,
            "excluded_structures_can_bridge": False,
            "scenarios": span["scenarios"],
            "regression_comparison": span["regression_comparison"],
            "official_K": 101,
            "official_K_changed": False,
            "new_criterion_applied": False,
        },
        "w2_dual_verification": {
            "commits": {
                "old": policy["w2_old_commit"],
                "followup": policy["w2_followup_commit"],
            },
            "old_schema_family": "old_A",
            "old_control_panel": old_summary["controls"],
            "old_controls_passed": False,
            "followup_schema_family": "followup_B",
            "followup_control_panel": followup_summary["new_controls"],
            "followup_controls_passed": False,
            "pocket_integrity_verified": bool(w2_dual["pocket_integrity_pass"]),
            "old_pocket_counts": {
                "cases": old_summary["n_cases"],
                "hits": old_summary["n_hits"],
                "clusters": old_summary["n_clusters"],
                "affected_primary_clusters": old_summary["affected"],
                "losing_all_members_clusters": old_summary["losing_all_members"],
            },
            "old_hit_call_counts": hit_call_counts,
            "old_case_call_counts": dict(sorted(case_call_counts.items())),
            "followup_alt_counts": {
                "alternative_hits": followup_summary["n_alt_hits"],
                "alternative_pdbs": followup_summary["n_alt_pdbs"],
                "alternative_reference_alt_rows": followup_summary["n_alt_ref_rows"],
                "updated_cases": followup_summary["n_updated_cases"],
                "updated_hits": followup_summary["n_updated_hits"],
                "updated_clusters": followup_summary["n_updated_clusters"],
            },
            "old_bundle_sha256": w2_dual["old"]["bundle_sha256"],
            "followup_bundle_sha256": w2_dual["followup"]["bundle_sha256"],
            "old_files_sha256": w2_dual["old"]["files"],
            "followup_files_sha256": w2_dual["followup"]["files"],
            "failure_vs_missing_inputs_distinguished": True,
            "all_checks_fail_closed_on_missing_or_mismatch": True,
        },
        "central_approval_gate": {
            "without_supplied_approval_status": gate["status"],
            "approved": False,
            "approval_granted": False,
            "blockers": gate["blockers"],
            "booleans_only_insufficient": True,
            "six_booleans_only_verdict": "INSUFFICIENT_AND_IGNORED",
            "real_w2_controls_block_before_approval_path": True,
            "required_bindings": [
                "frozen_protocol_sha256",
                "target_set_digest_and_count",
                "full_policy_sha256",
                "w2_old_commit_and_file_hashes",
                "w2_followup_commit_and_file_hashes",
                "recomputed_control_outcomes",
                "pocket_integrity_counts",
                "independent_trusted_anchor",
                "attestation_body_sha256",
                "single_use_nonce_and_approval_id",
                "non_sealing_scope",
            ],
            "synthetic_positive_path_self_test": {
                "control_pass_fixture_isolated_from_real_failure": True,
                "positive_status": synthetic["positive_gate"]["status"],
                "positive_approved": synthetic["positive_gate"]["approved"],
                "production_without_synthetic_opt_in_status": synthetic["production_rejection_gate"]["status"],
                "production_without_synthetic_opt_in_approved": synthetic["production_rejection_gate"]["approved"],
                "real_approval_issued": False,
                "scope_includes_unlock_permissions": False,
            },
        },
        "r41_readiness": {
            "status": "BLOCKED",
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "STAGE2_TRAINING_AUTHORIZED": False,
            "locked_v1_exists": False,
            "vault_sealed": False,
            "blockers": [
                "W2_OLD_CONTROLS_FAILED_11_OF_13_P_02_P_03",
                "W2_FOLLOWUP_CONTROLS_FAILED_8_OF_9_N_10",
                "NO_CENTRAL_APPROVAL_BUNDLE_OR_INDEPENDENT_TRUSTED_ANCHOR",
                "LOCK1_OFFICIAL_K_101_UNCHANGED_NOT_SEALED",
                "G4_AND_G6_REMAIN_BLOCKED",
            ],
            "official_K": 101,
            "new_criterion_applied": False,
            "sealing_training_inference_docking_allowed": False,
        },
        "limitations": [
            "This W3 artifact is pre-review correction evidence only; it does not issue, accept, or substitute for central approval.",
            "Span B scenario counts are selected-structure sensitivity results; official K remains 101 and no new criterion is applied.",
            "W2 old and follow-up control failures are reported honestly; approval-path tests use synthetic fixture only.",
            "Prior evidence, caches, denominators, and 4HP7 UNKNOWN accounting are preserved unchanged.",
        ],
        "artifacts": {},
    }
    return evidence


def render_evidence_markdown(evidence: Mapping[str, Any]) -> str:
    corr = evidence["prior_clear_correction"]
    span = evidence["span_b_sensitivity"]
    w2 = evidence["w2_dual_verification"]
    gate = evidence["central_approval_gate"]
    lines = [
        "# Stage 2.5.2 W3 · prior_clear correction, Span B scenarios, dual-W2 & approval binding",
        "",
        f"- status: `{evidence['status']}` (central acceptance: `{evidence['central_acceptance']}`)",
        f"- protocol: `{evidence['protocol_reference']['protocol']}` v2.2 frozen, SHA-256 `{evidence['protocol_reference']['protocol_sha256']}`",
        "- official K: `101` preserved; new criterion applied: `false`; sealing/training/inference/docking: all forbidden",
        "",
        "## P0 prior_clear 51→37 correction",
        "",
        "| item | count |",
        "|---|---:|",
        f"| roster denominator (preserved) | {corr['roster_denominator']} |",
        f"| reported prior_clear_198 (buggy, omitted diagnostic_short_hold) | {corr['reported_clear_198']['count']} |",
        f"| corrected prior_clear_198 | {corr['corrected_clear_198']['count']} |",
        f"| wrongly included | {corr['wrongly_included_in_reported_198']['count']} |",
        f"| wrongly included & structural/PB pass | {corr['wrongly_included_and_structural_pb_pass']['count']} |",
        f"| reported clear & structural/PB pass (51) | {corr['reported_clear_and_structural_pb_pass']['count']} |",
        f"| corrected clear & structural/PB pass (37) | {corr['corrected_clear_and_structural_pb_pass']['count']} |",
        f"| crystallography pass / reject | {corr['crystallography_pass_count']} / {corr['crystallography_reject_count']} |",
        f"| structural/PB pass / PB reject among crystallography pass | {corr['structural_pb_pass_count']} / {corr['posebusters_reject_within_crystallography_pass']} |",
        "",
        "Removed 14 among the 51: `" + ", ".join(corr["wrongly_included_and_structural_pb_pass"]["pdb_ids"]) + "`",
        "",
        "## P0 selected-structure-only Span B scenarios",
        "",
        "| scenario | structures | early added | clusters | new-only clusters | new-only early members |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, row in span["scenarios"].items():
        lines.append(
            f"| {name} | {row['structure_count']} | {row['early_structures_added']} | "
            f"{row['cluster_count']} | {row['new_only_cluster_count']} | {row['new_only_early_member_count']} |"
        )
    lines += [
        "",
        "- Qualification: fident >= 0.30 and min(aligned-span coverage of query/target) >= 0.80; induced graph uses selected structures' sequences only.",
        f"- qualified directed rows: {span['self_span_graph_stats']['qualified_rows']}, unique edges: {span['self_span_graph_stats']['unique_undirected_edges']}.",
        "- Baseline 197 / all early 303 / structural-PB 228 / reported-clear-PB 215 / corrected-clear-PB 212 reproduced; corrected new-only clusters = 15.",
        "- Official K=101 is unchanged; these are separate sensitivity counts, not an official criterion change.",
        "",
        "## P0 dual-W2 verification & approval gate",
        "",
        f"- old W2 commit `{w2['commits']['old']}`: schema A, controls `{w2['old_control_panel']['n_pass']}/{w2['old_control_panel']['n_total']}` (fail: `{', '.join(w2['old_control_panel']['failure_ids'])}`), panel_gate_pass=`{w2['old_control_panel']['panel_gate_pass']}`",
        f"- follow-up W2 commit `{w2['commits']['followup']}`: schema B, new controls `{w2['followup_control_panel']['n_pass']}/{w2['followup_control_panel']['n_total']}` (fail: `{', '.join(w2['followup_control_panel']['failure_ids'])}`), panel_gate_pass=`{w2['followup_control_panel']['panel_gate_pass']}`",
        f"- pocket integrity verified: `{w2['pocket_integrity_verified']}` (cases={w2['old_pocket_counts']['cases']}, hits={w2['old_pocket_counts']['hits']}, clusters={w2['old_pocket_counts']['clusters']}, affected={w2['old_pocket_counts']['affected_primary_clusters']}, losing_all={w2['old_pocket_counts']['losing_all_members_clusters']})",
        f"- real approval supplied: none; gate status `{gate['without_supplied_approval_status']}`; approved=`false`",
        f"- blockers: `{', '.join(gate['blockers'])}`",
        f"- six booleans only: `{gate['six_booleans_only_verdict']}`",
        f"- synthetic positive path (isolated test-only fixture): `{gate['synthetic_positive_path_self_test']['positive_status']}`; production without opt-in: `{gate['synthetic_positive_path_self_test']['production_without_synthetic_opt_in_status']}`",
        f"- old hit calls: `{w2['old_hit_call_counts']}`",
        f"- old case calls: `{w2['old_case_call_counts']}`",
        "",
        "## Non-sealing & R4.1 readiness",
        "",
        f"- G4: `{evidence['non_sealing_guards']['G4_STATUS']}`; G6: `{evidence['non_sealing_guards']['G6_STATUS']}`; STAGE2_TRAINING_AUTHORIZED: `{evidence['non_sealing_guards']['STAGE2_TRAINING_AUTHORIZED']}`; vault_sealed: `{evidence['non_sealing_guards']['vault_sealed']}`; locked_v1_exists: `{evidence['non_sealing_guards']['locked_v1_exists']}`",
        "- No sealing, training, inference, docking, public data upload, merge, push, or other worker call was performed.",
        "- Missing/malformed/tampered inputs and missing approval bindings fail closed; original evidence/caches/denominators preserved.",
        "",
        "## Summary verdict",
        "",
        "`READY_FOR_CENTRAL_REVIEW` — W3 correction and fail-closed evidence are complete for central review; central acceptance is separate and no R4.1/G4/G6 unlock is granted.",
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 2.5.2 W3 audit/evidence builder")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_EVIDENCE_DIR,
    )
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)
    out_dir = Path(args.output_dir)
    if args.no_write:
        evidence = build_w3_evidence()
        print(json.dumps(evidence["central_approval_gate"], ensure_ascii=False, indent=2))
        return 0
    out_dir.mkdir(parents=True, exist_ok=True)
    # Regenerate supporting TSVs from verified raw context.
    ctx = load_w3_correction_context()
    span = build_span_b_sensitivity(ctx)
    evidence = build_w3_evidence()
    corrected_tsv = out_dir / "early_candidates_293_corrected.tsv"
    diff_tsv = out_dir / "correction_diff_21_reported_clear.tsv"
    scenario_tsv = out_dir / "span_b_selected_only_scenarios.tsv"
    membership_tsv = out_dir / "span_b_selected_only_membership.tsv"
    write_tsv(corrected_tsv, list(ctx["corrected_rows"][0].keys()), ctx["corrected_rows"])
    write_tsv(diff_tsv, list(ctx["diff_rows"][0].keys()), ctx["diff_rows"])
    scenario_rows = []
    for name, row in span["scenarios"].items():
        scenario_rows.append(
            {
                "scenario": name,
                "cluster_count": row["cluster_count"],
                "structure_count": row["structure_count"],
                "early_structures_added": row["early_structures_added"],
                "selected_sequence_count": row["selected_sequence_count"],
                "new_only_cluster_count": row["new_only_cluster_count"],
                "new_only_early_member_count": row["new_only_early_member_count"],
                "official_K_changed": row["official_K_changed"],
                "new_criterion_applied": row["new_criterion_applied"],
            }
        )
    write_tsv(scenario_tsv, list(scenario_rows[0].keys()), scenario_rows)
    write_tsv(membership_tsv, list(span["membership_rows"][0].keys()), span["membership_rows"])
    evidence["artifacts"] = {
        "early_candidates_293_corrected_tsv_sha256": sha256_file(corrected_tsv),
        "correction_diff_21_reported_clear_tsv_sha256": sha256_file(diff_tsv),
        "span_b_selected_only_scenarios_tsv_sha256": sha256_file(scenario_tsv),
        "span_b_selected_only_membership_tsv_sha256": sha256_file(membership_tsv),
        "prior_evidence_hashes": {
            "prior_stage2_5_w3_audit_json_sha256": sha256_file(_PRIOR_W3_JSON),
            "prior_stage2_5_1_audit_json_sha256": sha256_file(_PRIOR_AUDIT_JSON),
            "prior_stage2_5_w3_roster_tsv_sha256": sha256_file(_PRIOR_W3_ROSTER),
            "prior_stage2_5_1_structure_tsv_sha256": sha256_file(_PRIOR_STRUCTURE_TSV),
        },
    }
    json_path = out_dir / "w3_audit.json"
    md_path = out_dir / "w3_audit.md"
    md_path.write_text(render_evidence_markdown(evidence), encoding="utf-8")
    evidence["artifacts"]["w3_audit_md_sha256"] = sha256_file(md_path)
    write_json_atomic(json_path, evidence)
    json_sha = sha256_file(json_path)
    print(json.dumps({
        "status": evidence["status"],
        "gate": evidence["central_approval_gate"]["without_supplied_approval_status"],
        "reported_clear_198": evidence["prior_clear_correction"]["reported_clear_198"]["count"],
        "corrected_clear_198": evidence["prior_clear_correction"]["corrected_clear_198"]["count"],
        "intersection_51_to_37": evidence["prior_clear_correction"]["intersection_change"],
        "span_b_counts": {k: v["cluster_count"] for k, v in evidence["span_b_sensitivity"]["scenarios"].items()},
        "artifacts": evidence["artifacts"],
        "w3_audit_json_sha256": json_sha,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
