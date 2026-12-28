from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import math
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2"
EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2"

PANEL_ID = "stage2_5_6_w2_independent_ambiguity_cross_target_v1"
AUDIT_ID = "stage2_5_7_w2_m56_rule_label_audit_v1"
AUDIT_SCHEMA_ID = "betelgeuze.step11_stage2_5_7_w2_m56_rule_label_audit/1.0.0"
MANIFEST_SCHEMA_ID = "betelgeuze.step11_stage2_5_7_w2_sha256_manifest/1.0.0"

UPSTREAM_SUBMISSION_COMMIT = "fa609dae888336e0934662c78157ac05c1221c32"
UPSTREAM_PREREGISTRATION_COMMIT = "4da9645015788d526658416db2e7c92f1bfa4626"
UPSTREAM_PRE_REGISTRATION_SHA256 = (
    "f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0"
)
UPSTREAM_MANIFEST_SHA256 = (
    "963a75570c15f68be7b9e17ac58bccea7aa227287c18ed0dd9548e9709765c81"
)

# Thresholds frozen in the M56 pre-registration and independent audit constants.
MIN_RESOLVED_CA_PAIRS = 40
MIN_ALIGNMENT_FRACTION = 0.50
MAX_CA_RMSD = 4.0
MIN_CA_WITHIN_5A_FRACTION = 0.60
POCKET_OVERLAP_SUPPORTED = 0.50
POCKET_OVERLAP_PARTIAL = 0.20
CA_WITHIN_DISTANCE = 5.0
POCKET_RADIUS = 3.0
CONTACT_CUTOFF = 5.0
PINNED_THRESHOLDS = {
    "ca_rmsd_max_angstrom": 4.0,
    "contact_cutoff_angstrom": 5.0,
    "domain_identity_fraction": 0.3,
    "domain_min_aligned_length": 50,
    "mmseqs_coverage": 0.0,
    "mmseqs_coverage_mode": 0,
    "mmseqs_evalue": 10.0,
    "mmseqs_max_seqs": 20000,
    "mmseqs_min_seq_id": 0.25,
    "mmseqs_sensitivity": 7.5,
    "pocket_overlap_partial_min": 0.2,
    "pocket_overlap_supported_min": 0.5,
    "pocket_radius_angstrom": 3.0,
    "within_5a_fraction_min": 0.6,
}

EXPECTED_GROUP_COUNTS = {
    "ambiguous_multi_position": 3,
    "domain_matched_pocket_discordant_negative": 1,
    "multiposition_positive_site_matched": 2,
    "nonhomolog_negative": 1,
    "single_position_positive": 1,
}
EXPECTED_PAIR_IDS = (
    "M56_A01",
    "M56_A02",
    "M56_A03",
    "M56_P01",
    "M56_P02",
    "M56_P03",
    "M56_N01",
    "M56_N02",
)
EXPECTED_PAIR_GROUPS = {
    "M56_A01": "ambiguous_multi_position",
    "M56_A02": "ambiguous_multi_position",
    "M56_A03": "ambiguous_multi_position",
    "M56_P01": "multiposition_positive_site_matched",
    "M56_P02": "multiposition_positive_site_matched",
    "M56_P03": "single_position_positive",
    "M56_N01": "domain_matched_pocket_discordant_negative",
    "M56_N02": "nonhomolog_negative",
}
EXPECTED_PAIR_CALLS = {
    "M56_A01": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
    "M56_A02": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
    "M56_A03": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
    "M56_P01": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "M56_P02": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "M56_P03": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "M56_N01": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "M56_N02": "NO_DOMAIN_HIT",
}
EXPECTED_PAIR_RULES = {
    "M56_A01": "exact_expected_call",
    "M56_A02": "exact_expected_call",
    "M56_A03": "exact_expected_call",
    "M56_P01": "multiposition_positive_support",
    "M56_P02": "multiposition_positive_support",
    "M56_P03": "exact_expected_call",
    "M56_N01": "exact_expected_call",
    "M56_N02": "exact_expected_call",
}
EXPECTED_FOCUS_PAIRS = ("M56_P01", "M56_P02", "M56_A02", "M56_N01")
EXPECTED_UPSTREAM_FROZEN_OUTCOMES = {
    "gate_pass_count": 6,
    "gate_pass_denominator": 8,
    "gate_failed_pair_ids": ["M56_A02", "M56_N01"],
    "label_match_count": 4,
    "label_match_denominator": 8,
    "label_mismatch_pair_ids": ["M56_A02", "M56_N01", "M56_P01", "M56_P02"],
}

CALL_ORDER = (
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "PARTIAL_DOMAIN_POCKET_OVERLAP",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
    "NONCONTACT_CANDIDATE_CHAIN",
    "NO_DOMAIN_HIT",
)
SITE_RESIDUE_PATTERN = re.compile(r"^-?\d+:[A-Z]{3}$")
NATURAL_POSITION_PATTERN = re.compile(r"^Q(\d+)xR(\d+)$")

OLD13_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv"
NEW9_TSV = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv"
)
FRESH9_TSV = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv"
)
PRIOR17_PRE_REG = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/pre_registration.json"
)
M55_PRE_REG = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pre_registration.json"
)
PRIOR17_PAIR_RESULTS_TSV = (
    ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/pair_results.tsv"
)
M55_PAIR_RESULTS_TSV = (
    ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pair_results.tsv"
)
PRIOR17_PANEL_SEQUENCES = PRIOR17_PRE_REG
M55_PANEL_SEQUENCES = M55_PRE_REG
DOMAIN97_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_4/domain_review_97.tsv"
STRICT277_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_4/strict_277.tsv"
ALL573_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_4/all_573.tsv"
PRIOR_ALT_TSV = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/alternative_hit_results.tsv"
)
PRIOR_REFERENCE_FASTA_DEFAULT = (
    Path.home()
    / ".betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/"
    "targets_prior_g4_strict.fasta"
)
PRIOR_UNIPROT_CACHE_DEFAULT = (
    Path.home()
    / ".betelgeuze/benchmarks/step11_stage2_5_6/w2/selection_cache/"
    "prior_entries_uniprot_graphql.json"
)
PRIOR_CIF_ROOTS: tuple[Path, ...] = (
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_5_1/w2/prior_cif",
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_5_1/w2/control_cif",
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_5/w2/prior_cif",
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_5/w2/control_cif",
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_5_2/w2/control_cif",
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_5_2/w1/rcsb/cif",
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_5_4/w2/candidate_cif",
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_5_5/w2/candidate_cif",
    Path.home() / ".betelgeuze/benchmarks/step11_stage2_2/mmcif",
)
_CIF_PDB_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        _require(reader.fieldnames is not None, f"TSV has no header: {path}")
        fieldnames = list(reader.fieldnames)
        rows: list[dict[str, str]] = []
        for row in reader:
            _require(
                None not in row and all(v is not None for v in row.values()),
                f"malformed TSV row in {path}: {row}",
            )
            rows.append({key: str(value) for key, value in row.items()})
    return fieldnames, rows


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _json_compact(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(_json_dumps(payload), encoding="utf-8")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _parse_bool_text(value: str, context: str) -> bool:
    if value == "True":
        return True
    if value == "False":
        return False
    raise ValueError(f"{context}: expected boolean text True/False, got {value!r}")


def _optional_bool_text(value: str, context: str) -> bool | None:
    stripped = value.strip()
    if stripped == "":
        return None
    return _parse_bool_text(stripped, context)


def _parse_int(value: str, context: str = "integer") -> int:
    stripped = value.strip()
    _require(stripped != "", f"{context}: expected integer, got empty")
    try:
        return int(stripped)
    except ValueError as exc:
        raise ValueError(f"{context}: invalid integer {value!r}") from exc


def _parse_float(value: str, context: str) -> float:
    stripped = value.strip()
    _require(stripped != "", f"{context}: expected float, got empty")
    try:
        number = float(stripped)
    except ValueError as exc:
        raise ValueError(f"{context}: invalid float {value!r}") from exc
    _require(math.isfinite(number), f"{context}: non-finite float {value!r}")
    return number


def _parse_json_list(value: str, context: str) -> list[Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{context}: invalid JSON list {value!r}") from exc
    _require(isinstance(parsed, list), f"{context}: expected JSON list")
    return parsed


def _parse_site_key(site_key: str, context: str) -> dict[str, Any]:
    parts = site_key.split("|")
    _require(len(parts) == 8, f"{context}: invalid site key {site_key!r}")
    pdb, model, auth_asym, label_asym, ccd, auth_seq, ins, altloc = parts
    _require(
        model.isdigit(),
        f"{context}: site key model index is not an integer: {site_key!r}",
    )
    _require(pdb.strip() != "", f"{context}: site key missing PDB id: {site_key!r}")
    _require(ccd.strip() != "", f"{context}: site key missing CCD: {site_key!r}")
    return {
        "pdb_id": pdb,
        "model_index": int(model),
        "auth_asym_id": auth_asym,
        "label_asym_id": label_asym,
        "ccd": ccd,
        "auth_seq_id": auth_seq,
        "ins_code": ins,
        "altloc": altloc,
    }


def _site_instance_payload(site_key: str, context: str) -> list[Any]:
    parsed = _parse_site_key(site_key, context)
    return [
        parsed["pdb_id"],
        parsed["model_index"],
        parsed["auth_asym_id"],
        parsed["label_asym_id"],
        parsed["ccd"],
        parsed["auth_seq_id"],
        parsed["ins_code"],
        parsed["altloc"],
    ]


def _natural_position_key(pair_position_id: str) -> tuple[int, int, str]:
    suffix = pair_position_id.split(":", 1)[1] if ":" in pair_position_id else pair_position_id
    match = NATURAL_POSITION_PATTERN.match(suffix)
    if match:
        return int(match.group(1)), int(match.group(2)), pair_position_id
    return 10**9, 10**9, pair_position_id


def validate_pre_registration(pre_reg: dict[str, Any]) -> dict[str, Any]:
    _require(pre_reg.get("panel_id") == PANEL_ID, "pre-registration panel_id mismatch")
    _require(
        pre_reg.get("preregistration_status") == "FROZEN_BEFORE_EVALUATION",
        "pre-registration is not FROZEN_BEFORE_EVALUATION",
    )
    roster = pre_reg.get("panel_roster")
    _require(isinstance(roster, list) and len(roster) == 8, "panel_roster must have 8 pairs")
    pair_ids = tuple(row.get("pair_id") for row in roster)
    _require(pair_ids == EXPECTED_PAIR_IDS, "panel_roster pair_id order/set mismatch")
    for row in roster:
        pid = row["pair_id"]
        _require(
            row.get("panel_id") == PANEL_ID,
            f"roster {pid}: panel_id mismatch",
        )
        _require(
            row.get("group") == EXPECTED_PAIR_GROUPS[pid],
            f"roster {pid}: group mismatch",
        )
        _require(
            row.get("expected_primary_call") == EXPECTED_PAIR_CALLS[pid],
            f"roster {pid}: expected_primary_call mismatch",
        )
        _require(
            row.get("success_rule_id") == EXPECTED_PAIR_RULES[pid],
            f"roster {pid}: success_rule_id mismatch",
        )
        _require(
            row.get("query_pdb") != row.get("reference_pdb"),
            f"roster {pid}: query and reference PDB identical",
        )
        _require(
            str(row.get("expected_call_basis", "")).strip() != "",
            f"roster {pid}: missing expected_call_basis",
        )
        q_count = _parse_int(str(row.get("query_site_count")), f"roster {pid} query_site_count")
        r_count = _parse_int(
            str(row.get("reference_site_count")), f"roster {pid} reference_site_count"
        )
        _require(q_count > 0 and r_count > 0, f"roster {pid}: non-positive site count")
        q_keys = row.get("query_site_keys")
        r_keys = row.get("reference_site_keys")
        _require(isinstance(q_keys, list) and len(q_keys) == q_count, f"roster {pid}: query_site_keys mismatch")
        _require(isinstance(r_keys, list) and len(r_keys) == r_count, f"roster {pid}: reference_site_keys mismatch")
        _require(len(set(q_keys)) == q_count, f"roster {pid}: duplicate query_site_keys")
        _require(len(set(r_keys)) == r_count, f"roster {pid}: duplicate reference_site_keys")
        for key in q_keys:
            parsed = _parse_site_key(str(key), f"roster {pid} query_site_key")
            _require(
                parsed["pdb_id"] == row.get("query_pdb")
                and parsed["ccd"] == row.get("query_target_ligand_ccd"),
                f"roster {pid}: query site key does not match PDB/CCD",
            )
        for key in r_keys:
            parsed = _parse_site_key(str(key), f"roster {pid} reference_site_key")
            _require(
                parsed["pdb_id"] == row.get("reference_pdb")
                and parsed["ccd"] == row.get("reference_target_ligand_ccd"),
                f"roster {pid}: reference site key does not match PDB/CCD",
            )
        _require(
            _parse_int(str(row.get("query_annotation_count")), f"roster {pid} q annotations") == 0,
            f"roster {pid}: query_annotation_count must be 0 for frozen panel",
        )
        _require(
            _parse_int(str(row.get("reference_annotation_count")), f"roster {pid} r annotations") == 0,
            f"roster {pid}: reference_annotation_count must be 0 for frozen panel",
        )
        _require(
            isinstance(row.get("target_uniprot_accessions"), list)
            and len(row["target_uniprot_accessions"]) >= 1,
            f"roster {pid}: target_uniprot_accessions missing",
        )

    group_counts: Counter[str] = Counter(row["group"] for row in roster)
    _require(dict(group_counts) == EXPECTED_GROUP_COUNTS, "computed group counts mismatch")
    _require(pre_reg.get("expected_group_counts") == EXPECTED_GROUP_COUNTS, "expected_group_counts mismatch")

    selected_pdbs = {row["query_pdb"] for row in roster} | {
        row["reference_pdb"] for row in roster
    }
    _require(len(selected_pdbs) == 16, "union of query/reference PDBs must be 16")
    _require(len({row["query_pdb"] for row in roster}) == 8, "query PDB count must be 8")
    _require(len({row["reference_pdb"] for row in roster}) == 8, "reference PDB count must be 8")
    structural_pairs = {
        (min(row["query_pdb"], row["reference_pdb"]), max(row["query_pdb"], row["reference_pdb"]))
        for row in roster
    }
    _require(len(structural_pairs) == 8, "unique structural pairs must be 8")
    target_groups = {row["target_group_id"] for row in roster}
    _require(len(target_groups) == 8, "unique target groups must be 8")
    selected_ccds = {
        row["query_target_ligand_ccd"] for row in roster
    } | {row["reference_target_ligand_ccd"] for row in roster}
    _require(len(selected_ccds) == 16, "selected target ligand CCDs must be 16")
    total_combinations = sum(
        _parse_int(str(row["query_site_count"])) * _parse_int(str(row["reference_site_count"]))
        for row in roster
    )
    q_site_total = sum(_parse_int(str(row["query_site_count"])) for row in roster)
    r_site_total = sum(_parse_int(str(row["reference_site_count"])) for row in roster)
    _require(total_combinations == 88, "total site combinations must be 88")
    _require(q_site_total == 26 and r_site_total == 18, "site totals must be 26/18")

    counts = pre_reg.get("counts")
    _require(isinstance(counts, dict), "counts missing")
    expected_counts = {
        "pairs": 8,
        "query_pdbs": 8,
        "reference_pdbs": 8,
        "unique_pdbs": 16,
        "structural_pairs": 8,
        "target_groups": 8,
        "query_site_instances_total": 26,
        "reference_site_instances_total": 18,
        "multi_position_site_combinations_total": 88,
    }
    for key, value in expected_counts.items():
        _require(counts.get(key) == value, f"pre-reg counts[{key}] mismatch")
    _require(counts.get("groups") == EXPECTED_GROUP_COUNTS, "pre-reg counts.groups mismatch")

    eval_protocol = pre_reg.get("evaluation_protocol")
    _require(isinstance(eval_protocol, dict), "evaluation_protocol missing")
    _require(eval_protocol.get("fixed_thresholds") == PINNED_THRESHOLDS, "fixed_thresholds mismatch")
    _require(eval_protocol.get("mmseqs_threads") == 2, "mmseqs_threads must be 2")

    definitions = pre_reg.get("target_group_definitions")
    _require(isinstance(definitions, list) and len(definitions) == 8, "target_group_definitions must have 8 entries")
    def_pairs = {entry.get("pair_id"): entry for entry in definitions}
    _require(set(def_pairs) == set(EXPECTED_PAIR_IDS), "target_group_definitions pair ids mismatch")
    for row in roster:
        definition = def_pairs[row["pair_id"]]
        _require(
            definition.get("target_group_id") == row["target_group_id"],
            f"target definition {row['pair_id']}: target_group_id mismatch",
        )
        _require(
            sorted(definition.get("uniprot_accessions") or [])
            == sorted(row["target_uniprot_accessions"]),
            f"target definition {row['pair_id']}: accession mismatch",
        )
        _require(
            str(definition.get("expected_annotation_basis", "")).strip() != "",
            f"target definition {row['pair_id']}: missing expected_annotation_basis",
        )

    return {
        "panel_id": PANEL_ID,
        "preregistration_status": "FROZEN_BEFORE_EVALUATION",
        "created_at_utc": pre_reg.get("created_at_utc"),
        "start_head": pre_reg.get("start_head"),
        "counts": dict(counts),
        "expected_group_counts": dict(EXPECTED_GROUP_COUNTS),
        "selected_pdbs": sorted(selected_pdbs),
        "selected_ccds": sorted(selected_ccds),
        "target_group_ids": sorted(target_groups),
        "thresholds_match": True,
    }


def verify_git_ancestry(root: Path = ROOT) -> dict[str, Any]:
    if not (root / ".git").exists():
        return {"available": False, "verified": False, "reason": "git metadata absent"}
    commands = [
        ["git", "-C", str(root), "cat-file", "-t", UPSTREAM_PREREGISTRATION_COMMIT],
        ["git", "-C", str(root), "cat-file", "-t", UPSTREAM_SUBMISSION_COMMIT],
        [
            "git",
            "-C",
            str(root),
            "merge-base",
            "--is-ancestor",
            UPSTREAM_PREREGISTRATION_COMMIT,
            UPSTREAM_SUBMISSION_COMMIT,
        ],
    ]
    try:
        types: list[str] = []
        for command in commands[:2]:
            proc = subprocess.run(command, capture_output=True, text=True, check=False)
            _require(proc.returncode == 0, f"git commit lookup failed: {proc.stderr.strip()}")
            types.append(proc.stdout.strip())
        proc = subprocess.run(commands[2], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise ValueError("pre-registration commit is not an ancestor of submission commit")
    except (OSError, ValueError) as exc:
        return {
            "available": True,
            "verified": False,
            "reason": str(exc),
            "preregistration_commit_type": types[0] if "types" in locals() and types else None,
            "submission_commit_type": types[1] if "types" in locals() and len(types) > 1 else None,
        }
    return {
        "available": True,
        "verified": True,
        "reason": "ok",
        "preregistration_commit_type": types[0],
        "submission_commit_type": types[1],
        "preregistration_commit_is_ancestor_of_submission": True,
    }


def verify_upstream_manifest(upstream_dir: Path = UPSTREAM_DIR) -> dict[str, Any]:
    upstream_dir = Path(upstream_dir)
    _require(upstream_dir.is_dir(), f"upstream evidence directory missing: {upstream_dir}")
    pre_reg_path = upstream_dir / "pre_registration.json"
    manifest_path = upstream_dir / "sha256_manifest.json"
    _require(pre_reg_path.is_file(), "upstream pre_registration.json missing")
    _require(manifest_path.is_file(), "upstream sha256_manifest.json missing")
    pre_reg_sha = sha256_file(pre_reg_path)
    manifest_sha = sha256_file(manifest_path)
    _require(
        pre_reg_sha == UPSTREAM_PRE_REGISTRATION_SHA256,
        f"upstream pre_registration.json SHA-256 mismatch: {pre_reg_sha}",
    )
    _require(
        manifest_sha == UPSTREAM_MANIFEST_SHA256,
        f"upstream sha256_manifest.json SHA-256 mismatch: {manifest_sha}",
    )
    manifest = read_json(manifest_path)
    _require(manifest.get("panel_id") == PANEL_ID, "upstream manifest panel_id mismatch")
    _require(
        manifest.get("pre_registration_commit") == UPSTREAM_PREREGISTRATION_COMMIT,
        "upstream manifest pre_registration_commit mismatch",
    )
    entries = manifest.get("files")
    _require(isinstance(entries, list) and len(entries) == 16, "upstream manifest files must have 16 entries")
    manifest_paths: set[str] = set()
    verified_files: list[dict[str, Any]] = []
    for entry in entries:
        rel_path = entry.get("path")
        _require(isinstance(rel_path, str) and rel_path != "", "upstream manifest path missing")
        _require("/" not in rel_path and "\\" not in rel_path and ".." not in rel_path, f"unsafe manifest path {rel_path}")
        _require(rel_path not in manifest_paths, f"duplicate upstream manifest path {rel_path}")
        manifest_paths.add(rel_path)
        path = upstream_dir / rel_path
        _require(path.is_file(), f"upstream manifest file missing: {rel_path}")
        actual_bytes = path.stat().st_size
        actual_sha = sha256_file(path)
        _require(actual_bytes == entry.get("bytes"), f"upstream manifest bytes mismatch: {rel_path}")
        _require(actual_sha == entry.get("sha256"), f"upstream manifest SHA-256 mismatch: {rel_path}")
        verified_files.append(
            {"path": rel_path, "bytes": actual_bytes, "sha256": actual_sha}
        )
    actual_flat_files = {p.name for p in upstream_dir.iterdir() if p.is_file()}
    expected_flat_files = manifest_paths | {"sha256_manifest.json"}
    _require(
        actual_flat_files == expected_flat_files,
        "upstream directory file set differs from manifest + manifest file",
    )
    _require("pre_registration.json" in manifest_paths, "manifest lacks pre_registration.json")
    for required in (
        "pair_results.tsv",
        "position_results.tsv",
        "all_position_ledger.tsv",
        "group_summary.tsv",
        "ambiguity_failure_analysis.json",
        "panel_summary.json",
    ):
        _require(required in manifest_paths, f"upstream manifest lacks required file {required}")
    return {
        "upstream_dir": upstream_dir,
        "pre_registration_sha256": pre_reg_sha,
        "manifest_sha256": manifest_sha,
        "manifest_entry_count": len(entries),
        "verified_files": sorted(verified_files, key=lambda item: item["path"]),
        "verified_file_count": len(verified_files),
        "file_set_exact": True,
        "upstream_commit": UPSTREAM_SUBMISSION_COMMIT,
        "preregistration_commit": UPSTREAM_PREREGISTRATION_COMMIT,
    }


def load_upstream_bundle(upstream_dir: Path = UPSTREAM_DIR) -> dict[str, Any]:
    upstream_dir = Path(upstream_dir)
    manifest_info = verify_upstream_manifest(upstream_dir)
    pre_reg = read_json(upstream_dir / "pre_registration.json")
    pre_summary = validate_pre_registration(pre_reg)
    pair_fields, pair_rows = read_tsv(upstream_dir / "pair_results.tsv")
    position_fields, position_rows = read_tsv(upstream_dir / "position_results.tsv")
    ledger_fields, ledger_rows = read_tsv(upstream_dir / "all_position_ledger.tsv")
    group_fields, group_rows = read_tsv(upstream_dir / "group_summary.tsv")
    _require(len(pair_rows) == 8, "frozen pair_results.tsv must have 8 rows")
    _require(len(position_rows) == 88, "frozen position_results.tsv must have 88 rows")
    _require(len(ledger_rows) == 88, "frozen all_position_ledger.tsv must have 88 rows")
    _require(len(group_rows) == 5, "frozen group_summary.tsv must have 5 rows")
    return {
        "upstream_dir": upstream_dir,
        "manifest_info": manifest_info,
        "pre_registration": pre_reg,
        "pre_registration_summary": pre_summary,
        "pair_fields": pair_fields,
        "pair_rows": pair_rows,
        "position_fields": position_fields,
        "position_rows": position_rows,
        "ledger_fields": ledger_fields,
        "ledger_rows": ledger_rows,
        "group_fields": group_fields,
        "group_rows": group_rows,
    }


def verify_frozen_inputs(
    pre_reg: dict[str, Any],
    *,
    root: Path = ROOT,
) -> dict[str, Any]:
    inputs = pre_reg.get("frozen_inputs")
    _require(isinstance(inputs, list) and inputs, "pre-registration frozen_inputs missing")
    verified: list[str] = []
    deferred_external: list[str] = []
    committed_count = 0
    for entry in inputs:
        role = str(entry.get("role", ""))
        raw_path = str(entry.get("path", ""))
        path = Path(raw_path)
        if role == "frozen_prior_reference_fasta":
            deferred_external.append(role)
            continue
        committed_count += 1
        if not path.is_absolute():
            path = root / path
        if not path.exists():
            raise ValueError(f"frozen input missing: {role} {raw_path}")
        actual_sha = sha256_file(path)
        actual_bytes = path.stat().st_size
        _require(actual_sha == entry.get("sha256"), f"frozen input SHA-256 mismatch: {role}")
        _require(actual_bytes == entry.get("bytes"), f"frozen input bytes mismatch: {role}")
        verified.append(role)
    return {
        "frozen_input_count": len(inputs),
        "committed_input_count": committed_count,
        "committed_verified_count": len(verified),
        "verified_roles": verified,
        "deferred_external_roles": deferred_external,
        "all_committed_inputs_verified": len(verified) == committed_count,
    }


def _validate_contact_residues(
    value: str, expected_count: int, context: str
) -> list[str]:
    tokens = [] if value == "" else value.split(";")
    _require(
        len(tokens) == expected_count,
        f"{context} contact residue count mismatch: string={len(tokens)} count={expected_count}",
    )
    for token in tokens:
        _require(
            SITE_RESIDUE_PATTERN.match(token) is not None,
            f"{context}: malformed contact residue {token!r}",
        )
    return tokens


def _recompute_position_row(
    row: dict[str, str], roster: dict[str, Any]
) -> dict[str, Any]:
    pid = roster["pair_id"]
    ppid = row.get("pair_position_id", "")
    context = f"position {ppid}"
    _require(ppid.startswith(f"{pid}:"), f"{context}: pair_position_id prefix mismatch")
    _require(row.get("panel_id") == PANEL_ID, f"{context}: panel_id mismatch")
    _require(row.get("pair_id") == pid, f"{context}: pair_id mismatch")
    _require(row.get("query_pdb") == roster["query_pdb"], f"{context}: query_pdb mismatch")
    _require(row.get("reference_pdb") == roster["reference_pdb"], f"{context}: reference_pdb mismatch")
    _require(
        row.get("query_target_ligand_ccd") == roster["query_target_ligand_ccd"],
        f"{context}: query ligand CCD mismatch",
    )
    _require(
        row.get("reference_target_ligand_ccd") == roster["reference_target_ligand_ccd"],
        f"{context}: reference ligand CCD mismatch",
    )
    q_key = row.get("query_site_key", "")
    r_key = row.get("reference_site_key", "")
    _require(q_key in roster["query_site_keys"], f"{context}: query_site_key not in roster")
    _require(r_key in roster["reference_site_keys"], f"{context}: reference_site_key not in roster")
    q_parsed = _parse_site_key(q_key, f"{context} query_site_key")
    r_parsed = _parse_site_key(r_key, f"{context} reference_site_key")
    _require(
        q_parsed["pdb_id"] == roster["query_pdb"]
        and q_parsed["ccd"] == roster["query_target_ligand_ccd"],
        f"{context}: query site key metadata mismatch",
    )
    _require(
        r_parsed["pdb_id"] == roster["reference_pdb"]
        and r_parsed["ccd"] == roster["reference_target_ligand_ccd"],
        f"{context}: reference site key metadata mismatch",
    )
    q_instance = _parse_json_list(
        row.get("query_site_instance_id", ""), f"{context} query_site_instance_id"
    )
    r_instance = _parse_json_list(
        row.get("reference_site_instance_id", ""), f"{context} reference_site_instance_id"
    )
    _require(
        q_instance == _site_instance_payload(q_key, context),
        f"{context}: query_site_instance_id does not match query_site_key",
    )
    _require(
        r_instance == _site_instance_payload(r_key, context),
        f"{context}: reference_site_instance_id does not match reference_site_key",
    )
    _require(str(row.get("query_chain", "")).strip() != "", f"{context}: query_chain missing")
    _require(
        str(row.get("reference_chain", "")).strip() != "",
        f"{context}: reference_chain missing",
    )
    _require(
        _parse_bool_text(row.get("selected_for_primary", ""), f"{context} selected_for_primary") is True,
        f"{context}: selected_for_primary must be True for frozen panel",
    )
    _require(
        row.get("site_scope") == "primary_selection",
        f"{context}: site_scope must be primary_selection",
    )
    _require(
        row.get("position_status") == "OK_EVALUATED",
        f"{context}: position_status must be OK_EVALUATED",
    )
    _require(row.get("position_reason") == "evaluated", f"{context}: position_reason must be evaluated")
    for field_name in ("query_site_annotations", "reference_site_annotations"):
        raw = row.get(field_name, "").strip()
        if raw != "":
            parsed = _parse_json_list(raw, f"{context} {field_name}")
            _require(parsed == [], f"{context}: {field_name} must be empty for frozen panel")

    _require(
        _parse_bool_text(row.get("chain_pairing_ambiguous", ""), f"{context} chain_pairing_ambiguous")
        is False,
        f"{context}: chain_pairing_ambiguous must be False",
    )
    _require(row.get("unresolved_reason", "") == "", f"{context}: unresolved_reason must be empty")

    q_contacts = _parse_int(
        row.get("query_contact_count", ""), f"{context} query_contact_count"
    )
    r_contacts = _parse_int(
        row.get("reference_contact_count", ""), f"{context} reference_contact_count"
    )
    _require(q_contacts >= 0 and r_contacts >= 0, f"{context}: negative contact counts")
    q_tokens = _validate_contact_residues(
        row.get("query_contact_residues", ""),
        q_contacts,
        f"{context} query_contact_residues",
    )
    r_tokens = _validate_contact_residues(
        row.get("reference_contact_residues", ""),
        r_contacts,
        f"{context} reference_contact_residues",
    )
    q_heavy = _parse_int(
        row.get("query_ligand_heavy_atoms", ""), f"{context} query_ligand_heavy_atoms"
    )
    r_heavy = _parse_int(
        row.get("reference_ligand_heavy_atoms", ""),
        f"{context} reference_ligand_heavy_atoms",
    )
    _require(q_heavy > 0 and r_heavy > 0, f"{context}: ligand heavy atom counts must be positive")

    domain_fields = (
        "domain_structurally_supported",
        "primary_pocket_overlap",
        "n_resolved_ca_pairs",
        "ca_rmsd_angstrom",
        "alignment_fraction_resolved",
        "fraction_ca_within_5A",
    )
    raw_values = {field: row.get(field, "").strip() for field in domain_fields}
    n_both_raw = row.get("n_both_contact", "").strip()
    no_domain_metrics = all(value == "" for value in raw_values.values())
    any_domain_metrics = any(value != "" for value in raw_values.values())
    _require(
        no_domain_metrics or any_domain_metrics,
        f"{context}: inconsistent empty domain metric fields",
    )
    _require(
        not (no_domain_metrics and any_domain_metrics),
        f"{context}: ambiguous domain metric emptiness",
    )
    if no_domain_metrics:
        _require(n_both_raw == "", f"{context}: NO_DOMAIN_HIT requires empty n_both_contact")
        stored_domain_raw = row.get("domain_structurally_supported", "").strip()
        _require(stored_domain_raw == "", f"{context}: domain flag must be empty for NO_DOMAIN_HIT")
        recomputed_domain = False
        reported_domain: bool | None = None
        checks: dict[str, bool | None] = {
            "n_resolved_ca_pairs_ge_40": None,
            "alignment_fraction_resolved_ge_0_50": None,
            "ca_rmsd_le_4_0": None,
            "fraction_ca_within_5A_ge_0_60": None,
        }
        overlap: float | None = None
        n_resolved: int | None = None
        rmsd: float | None = None
        aligned_fraction: float | None = None
        within_fraction: float | None = None
        n_both: int | None = None
    else:
        for field, value in raw_values.items():
            _require(value != "", f"{context}: partial domain metric fields ({field} empty)")
        _require(n_both_raw != "", f"{context}: n_both_contact missing on domain-hit row")
        reported_domain = _parse_bool_text(
            raw_values["domain_structurally_supported"],
            f"{context} domain_structurally_supported",
        )
        overlap = _parse_float(
            raw_values["primary_pocket_overlap"], f"{context} primary_pocket_overlap"
        )
        _require(0.0 <= overlap <= 1.0, f"{context}: primary_pocket_overlap outside [0,1]")
        n_resolved = _parse_int(
            raw_values["n_resolved_ca_pairs"], f"{context} n_resolved_ca_pairs"
        )
        _require(n_resolved >= 0, f"{context}: negative n_resolved_ca_pairs")
        rmsd = _parse_float(raw_values["ca_rmsd_angstrom"], f"{context} ca_rmsd_angstrom")
        _require(rmsd >= 0.0, f"{context}: negative ca_rmsd_angstrom")
        aligned_fraction = _parse_float(
            raw_values["alignment_fraction_resolved"],
            f"{context} alignment_fraction_resolved",
        )
        within_fraction = _parse_float(
            raw_values["fraction_ca_within_5A"], f"{context} fraction_ca_within_5A"
        )
        _require(
            0.0 <= aligned_fraction <= 1.0 and 0.0 <= within_fraction <= 1.0,
            f"{context}: fraction outside [0,1]",
        )
        n_both = _parse_int(n_both_raw, f"{context} n_both_contact")
        _require(n_both >= 0, f"{context}: negative n_both_contact")
        _require(
            n_both <= min(q_contacts, r_contacts),
            f"{context}: n_both_contact exceeds contact count",
        )
        checks = {
            "n_resolved_ca_pairs_ge_40": n_resolved >= MIN_RESOLVED_CA_PAIRS,
            "alignment_fraction_resolved_ge_0_50": aligned_fraction >= MIN_ALIGNMENT_FRACTION,
            "ca_rmsd_le_4_0": rmsd <= MAX_CA_RMSD,
            "fraction_ca_within_5A_ge_0_60": within_fraction >= MIN_CA_WITHIN_5A_FRACTION,
        }
        recomputed_domain = all(bool(value) for value in checks.values())
        _require(
            reported_domain == recomputed_domain,
            f"{context} domain_structurally_supported mismatch: "
            f"frozen={reported_domain} recomputed={recomputed_domain}",
        )

    if no_domain_metrics:
        recomputed_call = "NO_DOMAIN_HIT"
    elif q_contacts == 0:
        recomputed_call = "NONCONTACT_CANDIDATE_CHAIN"
    elif recomputed_domain:
        assert overlap is not None
        if overlap >= POCKET_OVERLAP_SUPPORTED:
            recomputed_call = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        elif overlap >= POCKET_OVERLAP_PARTIAL:
            recomputed_call = "PARTIAL_DOMAIN_POCKET_OVERLAP"
        else:
            recomputed_call = "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    else:
        assert overlap is not None
        if overlap >= POCKET_OVERLAP_SUPPORTED:
            recomputed_call = "INDETERMINATE_WEAK_DOMAIN_POCKET"
        else:
            recomputed_call = "WEAK_DOMAIN_NO_POCKET_SUPPORT"

    for field_name in ("primary_call", "position_primary_call", "position_observed_call"):
        frozen_call = row.get(field_name, "")
        _require(
            frozen_call == recomputed_call,
            f"{context} classification mismatch: {field_name}={frozen_call!r} "
            f"recomputed={recomputed_call!r}",
        )

    failed_checks = [name for name, passed in checks.items() if passed is False]
    return {
        "panel_id": PANEL_ID,
        "pair_id": pid,
        "pair_position_id": ppid,
        "query_site_key": q_key,
        "reference_site_key": r_key,
        "recomputed_call": recomputed_call,
        "frozen_calls": {
            "primary_call": row["primary_call"],
            "position_primary_call": row["position_primary_call"],
            "position_observed_call": row["position_observed_call"],
        },
        "no_domain_hit": no_domain_metrics,
        "recomputed_domain_supported": recomputed_domain,
        "frozen_domain_supported": reported_domain,
        "domain_checks": checks,
        "failed_domain_checks": failed_checks,
        "overlap": overlap,
        "n_resolved_ca_pairs": n_resolved,
        "ca_rmsd_angstrom": rmsd,
        "alignment_fraction_resolved": aligned_fraction,
        "fraction_ca_within_5A": within_fraction,
        "n_both_contact": n_both,
        "query_contact_count": q_contacts,
        "reference_contact_count": r_contacts,
        "query_contact_tokens": q_tokens,
        "reference_contact_tokens": r_tokens,
        "query_ligand_heavy_atoms": q_heavy,
        "reference_ligand_heavy_atoms": r_heavy,
        "source_row": row,
    }


def _classify_outcome_category(
    expected_call: str, observed_label: str, group: str
) -> str:
    if expected_call == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION":
        if observed_label == expected_call:
            return "expected_ambiguity_abstained"
        return "expected_ambiguity_collapsed"
    if expected_call == "SUPPORTED_DOMAIN_POCKET_OVERLAP" or group in {
        "multiposition_positive_site_matched",
        "single_position_positive",
    }:
        if observed_label == expected_call:
            return "positive_exact_supported"
        if observed_label.startswith("UNKNOWN"):
            return "positive_abstained_under_success_rule"
        return "positive_other_label_mismatch"
    if observed_label == expected_call:
        return "negative_exact"
    if observed_label == "PARTIAL_DOMAIN_POCKET_OVERLAP":
        return "negative_pocket_limit_overlap"
    return "negative_other_label_mismatch"


def _active_call_counts(calls: Sequence[str]) -> dict[str, int]:
    counter = Counter(calls)
    return {call: counter[call] for call in CALL_ORDER if counter.get(call, 0) > 0}


def _position_failure_text(record: dict[str, Any]) -> str:
    if record["no_domain_hit"]:
        return "NO_DOMAIN_HIT (empty domain/overlap metrics)"
    if record["recomputed_domain_supported"]:
        return "domain_supported=True; no failed domain threshold"
    failed = []
    if not record["domain_checks"]["ca_rmsd_le_4_0"]:
        failed.append(f"ca_rmsd={record['ca_rmsd_angstrom']:.6f}>{MAX_CA_RMSD:.1f}")
    if not record["domain_checks"]["fraction_ca_within_5A_ge_0_60"]:
        failed.append(
            f"within5={record['fraction_ca_within_5A']:.6f}<{MIN_CA_WITHIN_5A_FRACTION:.2f}"
        )
    if not record["domain_checks"]["alignment_fraction_resolved_ge_0_50"]:
        failed.append(
            f"aligned_fraction={record['alignment_fraction_resolved']:.6f}"
            f"<{MIN_ALIGNMENT_FRACTION:.2f}"
        )
    if not record["domain_checks"]["n_resolved_ca_pairs_ge_40"]:
        failed.append(
            f"n_resolved_ca={record['n_resolved_ca_pairs']}<{MIN_RESOLVED_CA_PAIRS}"
        )
    if not failed:
        failed.append("domain_supported=False")
    return "domain_supported=False: " + "; ".join(failed)


def _build_position_decision_text(record: dict[str, Any]) -> str:
    call = record["recomputed_call"]
    if record["no_domain_hit"]:
        return (
            "NO_DOMAIN_HIT: primary_call=NO_DOMAIN_HIT with empty domain/overlap "
            "metrics; contact evidence retained in position row."
        )
    overlap = record["overlap"]
    assert overlap is not None
    threshold_text = _position_failure_text(record)
    if record["recomputed_domain_supported"]:
        return (
            f"domain_supported=True (all four thresholds met); overlap={overlap:.6f} "
            f"-> {call}; {threshold_text}."
        )
    return (
        f"domain_supported=False ({threshold_text}); overlap={overlap:.6f} "
        f"-> {call}."
    )


def _validate_group_summary(
    group_rows: list[dict[str, str]], pair_records: list[dict[str, Any]]
) -> dict[str, Any]:
    expected_groups = sorted(EXPECTED_GROUP_COUNTS)
    frozen_by_group = {row.get("group"): row for row in group_rows}
    _require(set(frozen_by_group) == set(expected_groups), "group_summary.tsv group set mismatch")
    mismatches: list[str] = []
    for group in expected_groups:
        recs = [rec for rec in pair_records if rec["group"] == group]
        frozen = frozen_by_group[group]
        gate_count = sum(1 for rec in recs if rec["gate_pass_recomputed"])
        label_match_count = sum(1 for rec in recs if rec["label_match_recomputed"])
        failed_ids = [rec["pair_id"] for rec in recs if not rec["gate_pass_recomputed"]]
        mismatch_ids = [rec["pair_id"] for rec in recs if not rec["label_match_recomputed"]]
        struct_count = len({rec["structural_pair_id"] for rec in recs})
        target_count = len({rec["target_group_id"] for rec in recs})
        accession_count = len(
            {acc for rec in recs for acc in rec["target_uniprot_accessions"]}
        )
        comparisons = {
            "n_pairs": str(len(recs)),
            "gate_pass_count": str(gate_count),
            "gate_pass_denominator": str(len(recs)),
            "label_match_count": str(label_match_count),
            "label_agreement_denominator": str(len(recs)),
            "structural_pair_count": str(struct_count),
            "target_group_count": str(target_count),
            "unique_uniprot_accession_count": str(accession_count),
            "failed_pair_ids": _json_compact(failed_ids),
            "label_mismatch_pair_ids": _json_compact(mismatch_ids),
        }
        for field_name, expected in comparisons.items():
            if frozen.get(field_name) != expected:
                mismatches.append(
                    f"group {group} {field_name}: frozen={frozen.get(field_name)!r} expected={expected!r}"
                )
        for field_name, numerator in (
            ("gate_pass_rate", gate_count),
            ("label_match_rate", label_match_count),
        ):
            try:
                frozen_rate = float(frozen.get(field_name, "nan"))
            except ValueError:
                frozen_rate = math.nan
            expected_rate = numerator / len(recs) if recs else 0.0
            if not math.isclose(frozen_rate, expected_rate, rel_tol=0.0, abs_tol=1e-12):
                mismatches.append(
                    f"group {group} {field_name}: frozen={frozen.get(field_name)!r} "
                    f"expected={expected_rate!r}"
                )
    _require(not mismatches, "; ".join(mismatches))
    return {"groups_verified": expected_groups, "mismatch_count": 0}


def _validate_ledger_rows(
    ledger_rows: list[dict[str, str]],
    pair_records: list[dict[str, Any]],
    position_records: list[dict[str, Any]],
) -> dict[str, Any]:
    pair_by_id = {rec["pair_id"]: rec for rec in pair_records}
    pos_by_id = {rec["pair_position_id"]: rec for rec in position_records}
    roster_keys = set(pos_by_id)
    seen: set[str] = set()
    for row in ledger_rows:
        ppid = row.get("pair_position_id", "")
        _require(ppid != "", "ledger row missing pair_position_id")
        _require(ppid not in seen, f"duplicate ledger row for pair_position_id {ppid}")
        seen.add(ppid)
    missing = sorted(roster_keys - seen)
    _require(not missing, f"missing ledger row for pair_position_id {missing[0] if missing else ''}")
    extra = sorted(seen - roster_keys)
    _require(not extra, f"unexpected ledger row for pair_position_id {extra[0] if extra else ''}")

    for row in ledger_rows:
        ppid = row["pair_position_id"]
        pos_rec = pos_by_id[ppid]
        pid = pos_rec["pair_id"]
        pair_rec = pair_by_id[pid]
        roster = pair_rec["roster_row"]
        _require(row.get("panel_id") == PANEL_ID, f"ledger row {ppid} panel_id mismatch")
        _require(row.get("pair_id") == pid, f"ledger row {ppid} pair_id mismatch")
        _require(row.get("group") == roster["group"], f"ledger row {ppid} group mismatch")
        _require(
            row.get("structural_pair_id") == pair_rec["structural_pair_id"],
            f"ledger row {ppid} structural_pair_id mismatch",
        )
        _require(
            row.get("target_group_id") == roster["target_group_id"],
            f"ledger row {ppid} target_group_id mismatch",
        )
        try:
            ledger_accessions = json.loads(row.get("target_uniprot_accessions", ""))
        except json.JSONDecodeError as exc:
            raise ValueError(f"ledger row {ppid}: invalid target_uniprot_accessions JSON") from exc
        _require(
            sorted(ledger_accessions) == sorted(roster["target_uniprot_accessions"]),
            f"ledger row {ppid} target_uniprot_accessions mismatch",
        )
        expected_fields = {
            "query_pdb": roster["query_pdb"],
            "reference_pdb": roster["reference_pdb"],
            "query_target_ligand_ccd": roster["query_target_ligand_ccd"],
            "reference_target_ligand_ccd": roster["reference_target_ligand_ccd"],
            "query_site_key": pos_rec["query_site_key"],
            "reference_site_key": pos_rec["reference_site_key"],
            "site_scope": pos_rec["source_row"]["site_scope"],
            "position_status": pos_rec["source_row"]["position_status"],
            "position_observed_call": pos_rec["recomputed_call"],
            "position_reason": pos_rec["source_row"]["position_reason"],
            "pair_observed_label": pair_rec["observed_primary_label_recomputed"],
            "expected_primary_call": pair_rec["expected_primary_call"],
            "failure_or_abstention_class": pair_rec["failure_or_abstention_class"],
        }
        for field_name, expected in expected_fields.items():
            actual = row.get(field_name)
            _require(
                actual == expected,
                f"ledger row {ppid} {field_name} mismatch: frozen={actual!r} recomputed={expected!r}",
            )
        for field_name, expected_bool in (
            ("selected_for_primary", True),
            (
                "pair_label_match",
                pair_rec["label_match_recomputed"],
            ),
            ("gate_pass", pair_rec["gate_pass_recomputed"]),
        ):
            actual_bool = _parse_bool_text(
                row.get(field_name, ""), f"ledger row {ppid} {field_name}"
            )
            _require(
                actual_bool == expected_bool,
                f"ledger row {ppid} {field_name} mismatch: frozen={actual_bool} "
                f"recomputed={expected_bool}",
            )
    return {"ledger_rows_verified": len(ledger_rows), "missing": 0, "duplicates": 0}


def recompute_and_validate(
    pre_reg: dict[str, Any],
    pair_rows: list[dict[str, str]],
    position_rows: list[dict[str, str]],
    ledger_rows: list[dict[str, str]],
    group_rows: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    validate_pre_registration(pre_reg)
    roster = pre_reg["panel_roster"]
    roster_by_id = {row["pair_id"]: row for row in roster}

    # Pair-row omission and duplication checks.
    seen_pair_ids: set[str] = set()
    for row in pair_rows:
        pid = row.get("pair_id", "")
        _require(pid != "", "pair row missing pair_id")
        _require(pid not in seen_pair_ids, f"duplicate pair row for {pid}")
        seen_pair_ids.add(pid)
    missing_pairs = [pid for pid in EXPECTED_PAIR_IDS if pid not in seen_pair_ids]
    _require(not missing_pairs, f"missing pair row for {missing_pairs[0] if missing_pairs else ''}")
    extra_pairs = sorted(seen_pair_ids - set(EXPECTED_PAIR_IDS))
    _require(not extra_pairs, f"unexpected pair row for {extra_pairs[0] if extra_pairs else ''}")
    pair_row_by_id = {row["pair_id"]: row for row in pair_rows}

    # Position-row omission and duplication checks.
    seen_ppids: set[str] = set()
    seen_combos: dict[str, set[tuple[str, str]]] = {pid: set() for pid in EXPECTED_PAIR_IDS}
    for row in position_rows:
        ppid = row.get("pair_position_id", "")
        pid = row.get("pair_id", "")
        _require(ppid != "", "position row missing pair_position_id")
        _require(ppid not in seen_ppids, f"duplicate position row pair_position_id {ppid}")
        _require(pid in roster_by_id, f"position row {ppid}: unknown pair_id {pid}")
        seen_ppids.add(ppid)
        combo = (row.get("query_site_key", ""), row.get("reference_site_key", ""))
        _require(
            combo not in seen_combos[pid],
            f"duplicate site combination for pair {pid}: {combo}",
        )
        seen_combos[pid].add(combo)
    for roster_row in roster:
        pid = roster_row["pair_id"]
        expected_combos = {
            (q_key, r_key)
            for q_key in roster_row["query_site_keys"]
            for r_key in roster_row["reference_site_keys"]
        }
        missing_combos = expected_combos - seen_combos[pid]
        if missing_combos:
            missing_combo = sorted(missing_combos)[0]
            raise ValueError(
                f"missing selected site combination for pair {pid}: "
                f"query_site_key={missing_combo[0]} reference_site_key={missing_combo[1]}"
            )
        extra_combos = seen_combos[pid] - expected_combos
        if extra_combos:
            raise ValueError(f"unexpected selected site combination for pair {pid}: {sorted(extra_combos)[0]}")
    _require(len(position_rows) == 88, "position row count must be 88")

    position_records: list[dict[str, Any]] = []
    records_by_pair: dict[str, list[dict[str, Any]]] = {pid: [] for pid in EXPECTED_PAIR_IDS}
    for row in position_rows:
        pid = row["pair_id"]
        record = _recompute_position_row(row, roster_by_id[pid])
        position_records.append(record)
        records_by_pair[pid].append(record)

    pair_records: list[dict[str, Any]] = []
    pair_record_by_id: dict[str, dict[str, Any]] = {}
    for roster_row in roster:
        pid = roster_row["pair_id"]
        pair_row = pair_row_by_id[pid]
        pos_recs = sorted(
            records_by_pair[pid], key=lambda rec: _natural_position_key(rec["pair_position_id"])
        )
        _require(
            len(pos_recs) == len(roster_row["query_site_keys"]) * len(roster_row["reference_site_keys"]),
            f"pair {pid}: selected position count mismatch",
        )
        _require(
            pair_row.get("panel_id") == PANEL_ID,
            f"pair {pid}: panel_id mismatch",
        )
        _require(pair_row.get("group") == roster_row["group"], f"pair {pid}: group mismatch")
        _require(
            pair_row.get("expected_primary_call") == roster_row["expected_primary_call"],
            f"pair {pid}: expected_primary_call mismatch",
        )
        _require(
            pair_row.get("success_rule_id") == roster_row["success_rule_id"],
            f"pair {pid}: success_rule_id mismatch",
        )
        _require(
            pair_row.get("query_pdb") == roster_row["query_pdb"]
            and pair_row.get("reference_pdb") == roster_row["reference_pdb"],
            f"pair {pid}: PDB ID mismatch",
        )
        _require(
            _parse_int(pair_row.get("query_site_count", ""), f"pair {pid} q_site_count")
            == len(roster_row["query_site_keys"]),
            f"pair {pid}: query_site_count mismatch",
        )
        _require(
            _parse_int(
                pair_row.get("reference_site_count", ""), f"pair {pid} r_site_count"
            )
            == len(roster_row["reference_site_keys"]),
            f"pair {pid}: reference_site_count mismatch",
        )

        calls = [rec["recomputed_call"] for rec in pos_recs]
        stored_selected_calls = _parse_json_list(
            pair_row.get("selected_site_calls", ""), f"pair {pid} selected_site_calls"
        )
        _require(
            Counter(stored_selected_calls) == Counter(calls),
            f"pair {pid} selected_site_calls mismatch: frozen={stored_selected_calls} "
            f"recomputed={calls}",
        )
        q_count = len(roster_row["query_site_keys"])
        r_count = len(roster_row["reference_site_keys"])
        if q_count > 1 or r_count > 1:
            if len(set(calls)) == 1:
                observed_status = "OK_MULTI_POSITION_STABLE"
                observed_call = calls[0]
            else:
                observed_status = "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
                observed_call = (
                    "UNRESOLVED_DATA"
                    if any(call != "NO_DOMAIN_HIT" for call in calls)
                    else "NO_DOMAIN_HIT"
                )
        else:
            observed_status = "OK_UNIQUE_POSITION"
            observed_call = calls[0]
        observed_primary_label = (
            observed_status if observed_status.startswith("UNKNOWN") else observed_call
        )
        expected_call = roster_row["expected_primary_call"]
        success_rule = roster_row["success_rule_id"]
        label_match = observed_primary_label == expected_call
        if success_rule == "exact_expected_call":
            gate_pass = observed_primary_label == expected_call
            gate_evaluation = {
                "rule": success_rule,
                "conditions": {
                    "observed_primary_label_equals_expected": gate_pass,
                },
                "expected_primary_call": expected_call,
                "observed_primary_label": observed_primary_label,
            }
        elif success_rule == "multiposition_positive_support":
            conditions = {
                "all_site_combinations_present": len(pos_recs) == q_count * r_count,
                "selected_for_primary_count_equals_total": all(
                    rec["source_row"]["selected_for_primary"] == "True" for rec in pos_recs
                ),
                "at_least_one_supported": any(
                    call == "SUPPORTED_DOMAIN_POCKET_OVERLAP" for call in calls
                ),
                "all_selected_calls_supported": all(
                    call == "SUPPORTED_DOMAIN_POCKET_OVERLAP" for call in calls
                ),
                "pair_status_unknown_ambiguous": observed_status
                == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
            }
            gate_pass = (
                conditions["all_site_combinations_present"]
                and conditions["selected_for_primary_count_equals_total"]
                and conditions["at_least_one_supported"]
                and (
                    conditions["all_selected_calls_supported"]
                    or conditions["pair_status_unknown_ambiguous"]
                )
            )
            gate_evaluation = {
                "rule": success_rule,
                "conditions": conditions,
                "expected_primary_call": expected_call,
                "observed_primary_label": observed_primary_label,
            }
        else:
            raise ValueError(f"pair {pid}: unknown success_rule_id {success_rule!r}")

        for field_name, expected_value, stored_value in (
            ("observed_status", observed_status, pair_row.get("observed_status")),
            ("observed_call", observed_call, pair_row.get("observed_call")),
            (
                "observed_primary_label",
                observed_primary_label,
                pair_row.get("observed_primary_label"),
            ),
        ):
            _require(
                stored_value == expected_value,
                f"pair {pid} {field_name} mismatch: frozen={stored_value!r} "
                f"recomputed={expected_value!r}",
            )
        stored_gate = _parse_bool_text(pair_row.get("gate_pass", ""), f"pair {pid} gate_pass")
        _require(
            stored_gate == gate_pass,
            f"pair {pid} gate_pass mismatch: frozen={stored_gate} recomputed={gate_pass}",
        )

        recomputed_domain_hit = any(call != "NO_DOMAIN_HIT" for call in calls)
        stored_domain_hit = _parse_bool_text(pair_row.get("domain_hit", ""), f"pair {pid} domain_hit")
        _require(
            stored_domain_hit == recomputed_domain_hit,
            f"pair {pid} domain_hit mismatch: frozen={stored_domain_hit} "
            f"recomputed={recomputed_domain_hit}",
        )
        max_q_contacts = max(rec["query_contact_count"] for rec in pos_recs)
        max_r_contacts = max(rec["reference_contact_count"] for rec in pos_recs)
        _require(
            _parse_int(
                pair_row.get("selected_max_query_contacts", ""),
                f"pair {pid} selected_max_query_contacts",
            )
            == max_q_contacts,
            f"pair {pid} selected_max_query_contacts mismatch",
        )
        _require(
            _parse_int(
                pair_row.get("selected_max_reference_contacts", ""),
                f"pair {pid} selected_max_reference_contacts",
            )
            == max_r_contacts,
            f"pair {pid} selected_max_reference_contacts mismatch",
        )
        rmsd_values = [
            rec["ca_rmsd_angstrom"]
            for rec in pos_recs
            if rec["ca_rmsd_angstrom"] is not None
        ]
        if rmsd_values:
            stored_min_rmsd = _parse_float(
                pair_row.get("selected_ca_rmsd_min", ""),
                f"pair {pid} selected_ca_rmsd_min",
            )
            _require(
                math.isclose(stored_min_rmsd, min(rmsd_values), rel_tol=0.0, abs_tol=1e-12),
                f"pair {pid} selected_ca_rmsd_min mismatch",
            )
        else:
            _require(
                pair_row.get("selected_ca_rmsd_min", "").strip() == "",
                f"pair {pid} selected_ca_rmsd_min must be empty for NO_DOMAIN_HIT",
            )
        overlaps = [
            rec["overlap"] for rec in pos_recs if rec["overlap"] is not None
        ]
        frozen_overlaps = _parse_json_list(
            pair_row.get("selected_pocket_overlaps", ""),
            f"pair {pid} selected_pocket_overlaps",
        )
        _require(
            len(frozen_overlaps) == len(overlaps),
            f"pair {pid} selected_pocket_overlaps length mismatch",
        )
        for frozen_value, expected_value in zip(
            sorted(float(x) for x in frozen_overlaps), sorted(overlaps)
        ):
            _require(
                math.isclose(frozen_value, expected_value, rel_tol=0.0, abs_tol=1e-12),
                f"pair {pid} selected_pocket_overlaps mismatch",
            )
        _require(
            _parse_int(
                pair_row.get("site_combinations_total", ""),
                f"pair {pid} site_combinations_total",
            )
            == q_count * r_count,
            f"pair {pid} site_combinations_total mismatch",
        )
        _require(
            _parse_int(
                pair_row.get("site_combinations_evaluated", ""),
                f"pair {pid} site_combinations_evaluated",
            )
            == len(pos_recs),
            f"pair {pid} site_combinations_evaluated mismatch",
        )
        _require(
            _parse_int(
                pair_row.get("selected_site_combination_count", ""),
                f"pair {pid} selected_site_combination_count",
            )
            == len(pos_recs),
            f"pair {pid} selected_site_combination_count mismatch",
        )
        _require(
            pair_row.get("selected_site_combination_count", "").strip() != "",
            f"pair {pid}: selected_site_combination_count missing",
        )
        _require(
            pair_row.get("unresolved_reason", "") == "",
            f"pair {pid}: unresolved_reason must be empty",
        )

        structural_pair_id = (
            f"{min(roster_row['query_pdb'], roster_row['reference_pdb'])}--"
            f"{max(roster_row['query_pdb'], roster_row['reference_pdb'])}"
        )
        failure_class = (
            "selected_primary_pass"
            if gate_pass
            else "selected_position_pair_gate_failure"
        )
        outcome_category = _classify_outcome_category(
            expected_call, observed_primary_label, roster_row["group"]
        )
        position_call_counts = _active_call_counts(calls)
        failed_position_ids = [
            rec["pair_position_id"]
            for rec in pos_recs
            if rec["recomputed_call"] != expected_call
        ]
        record = {
            "panel_id": PANEL_ID,
            "pair_id": pid,
            "group": roster_row["group"],
            "structural_pair_id": structural_pair_id,
            "target_group_id": roster_row["target_group_id"],
            "target_uniprot_accessions": list(roster_row["target_uniprot_accessions"]),
            "query_pdb": roster_row["query_pdb"],
            "reference_pdb": roster_row["reference_pdb"],
            "query_chain": roster_row["query_chain"],
            "reference_chain": roster_row["reference_chain"],
            "query_target_ligand_ccd": roster_row["query_target_ligand_ccd"],
            "reference_target_ligand_ccd": roster_row["reference_target_ligand_ccd"],
            "query_site_count": q_count,
            "reference_site_count": r_count,
            "site_combinations_total": q_count * r_count,
            "selected_site_combination_count": len(pos_recs),
            "expected_primary_call": expected_call,
            "success_rule_id": success_rule,
            "observed_status_recomputed": observed_status,
            "observed_call_recomputed": observed_call,
            "observed_primary_label_recomputed": observed_primary_label,
            "gate_pass_recomputed": gate_pass,
            "label_match_recomputed": label_match,
            "strict_joint_success": gate_pass and label_match,
            "failure_or_abstention_class": failure_class,
            "audit_outcome_category": outcome_category,
            "domain_hit_recomputed": recomputed_domain_hit,
            "position_call_counts": position_call_counts,
            "selected_site_calls_recomputed": calls,
            "gate_rule_evaluation": gate_evaluation,
            "position_records": pos_recs,
            "roster_row": roster_row,
            "max_query_contacts": max_q_contacts,
            "max_reference_contacts": max_r_contacts,
            "rmsd_values": rmsd_values,
            "overlaps": overlaps,
            "failed_position_ids_vs_expected": failed_position_ids,
            "recomputed_equals_frozen": True,
        }
        record["decision_evidence_summary"] = _build_pair_decision_evidence(record)
        pair_records.append(record)
        pair_record_by_id[pid] = record

    ledger_summary = _validate_ledger_rows(ledger_rows, pair_records, position_records)
    group_summary = (
        _validate_group_summary(group_rows, pair_records)
        if group_rows is not None
        else {"groups_verified": [], "mismatch_count": 0, "not_provided": True}
    )
    position_records_sorted: list[dict[str, Any]] = []
    for roster_row in roster:
        pid = roster_row["pair_id"]
        position_records_sorted.extend(
            sorted(records_by_pair[pid], key=lambda rec: _natural_position_key(rec["pair_position_id"]))
        )
    _require(len(position_records_sorted) == 88, "sorted position count must be 88")
    return {
        "pair_records": pair_records,
        "position_records": position_records_sorted,
        "ledger_summary": ledger_summary,
        "group_summary": group_summary,
        "pair_record_by_id": pair_record_by_id,
        "position_record_by_id": {
            rec["pair_position_id"]: rec for rec in position_records_sorted
        },
    }


def _build_pair_decision_evidence(pair_record: dict[str, Any]) -> dict[str, Any]:
    pos_recs = pair_record["position_records"]
    counts = pair_record["position_call_counts"]
    failed_thresholds: list[dict[str, Any]] = []
    for rec in pos_recs:
        if rec["no_domain_hit"]:
            continue
        if not rec["recomputed_domain_supported"]:
            failed_thresholds.append(
                {
                    "pair_position_id": rec["pair_position_id"],
                    "call": rec["recomputed_call"],
                    "failed_checks": list(rec["failed_domain_checks"]),
                    "ca_rmsd_angstrom": rec["ca_rmsd_angstrom"],
                    "fraction_ca_within_5A": rec["fraction_ca_within_5A"],
                    "alignment_fraction_resolved": rec["alignment_fraction_resolved"],
                    "n_resolved_ca_pairs": rec["n_resolved_ca_pairs"],
                    "primary_pocket_overlap": rec["overlap"],
                    "decision_text": _build_position_decision_text(rec),
                }
            )
    gate_eval = pair_record["gate_rule_evaluation"]
    expected = pair_record["expected_primary_call"]
    observed = pair_record["observed_primary_label_recomputed"]
    if pair_record["gate_pass_recomputed"] and pair_record["label_match_recomputed"]:
        gate_label_summary = (
            f"gate PASS and label MATCH ({observed} == expected {expected})."
        )
    elif pair_record["gate_pass_recomputed"] and not pair_record["label_match_recomputed"]:
        gate_label_summary = (
            f"gate PASS via {pair_record['success_rule_id']} but label MISMATCH "
            f"(observed {observed} != expected {expected}); gate pass is not label agreement."
        )
    elif not pair_record["gate_pass_recomputed"] and pair_record["label_match_recomputed"]:
        gate_label_summary = (
            f"gate FAIL despite label match ({observed} == expected {expected})."
        )
    else:
        gate_label_summary = (
            f"gate FAIL and label MISMATCH (observed {observed} != expected {expected})."
        )
    return {
        "expected_primary_call": expected,
        "success_rule_id": pair_record["success_rule_id"],
        "observed_primary_label_recomputed": observed,
        "gate_pass_recomputed": pair_record["gate_pass_recomputed"],
        "label_match_recomputed": pair_record["label_match_recomputed"],
        "strict_joint_success": pair_record["strict_joint_success"],
        "gate_rule_evaluation": gate_eval,
        "position_call_counts": counts,
        "failed_domain_threshold_positions": failed_thresholds,
        "summary_text": gate_label_summary,
    }


def classify_position_failure_reason(record: dict[str, Any]) -> str:
    classification = record["classification_recomputed"]
    if classification == "SUPPORTED_DOMAIN_POCKET_OVERLAP":
        return "supported_domain_pocket_overlap"
    if classification == "PARTIAL_DOMAIN_POCKET_OVERLAP":
        return (
            "partial_pocket_overlap_0.20_to_0.50"
            f" (primary={record['primary_pocket_overlap_value']:.6f})"
        )
    if classification == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP":
        return "aligned_domain_but_zero_pocket_overlap"
    if classification == "INDETERMINATE_WEAK_DOMAIN_POCKET":
        return (
            "weak_domain_support_and_pocket_below_0.20"
            f" (primary={record['primary_pocket_overlap_value']:.6f})"
        )
    return "no_domain_hit"


def _alternative_input_limitations(pre_reg: dict[str, Any]) -> dict[str, Any]:
    return {
        "evidence_digests_checked": False,
        "mmseqs_regression_checked": False,
        "alternative_control_inputs_replayed": False,
        "alternative_control_ccd": "ZNC",
        "reason_for_znc_not_replayed": (
            "ZNC is an organic ligand in this panel, not a divalent zinc ion; "
            "the alternative-input rule evidence is not an alternative control input."
        ),
    }


def _declared_prior_sequence_union(pre_reg: dict[str, Any]) -> int | None:
    ind = pre_reg.get("independence_audit", {})
    value = ind.get("prior_all_sequence_hash_count")
    return int(value) if isinstance(value, int) else None


def _prior_gate_bool(row: dict[str, str], context: str) -> bool:
    value = str(row.get("gate_pass", "")).strip().lower()
    if value in {"true", "1"}:
        return True
    if value in {"false", "0"}:
        return False
    raise ValueError(f"{context}: unrecognized prior gate_pass value {value!r}")


def _audit_prior_reuse_core(pre_reg: dict[str, Any]) -> dict[str, Any]:
    selected_pairs = list(pre_reg["panel_roster"])
    selected_pdbs = sorted(
        {r["query_pdb"] for r in selected_pairs} | {r["reference_pdb"] for r in selected_pairs}
    )
    selected_pair_ids = sorted(r["pair_id"] for r in selected_pairs)
    selected_uniprot = sorted(
        {
            acc
            for r in selected_pairs
            for acc in str(r.get("target_uniprot_accessions", "")).split(";")
            if acc
        }
    )

    prior_panel_seqs: dict[str, dict[str, str]] = {}
    for label, path in (
        ("prior17", PRIOR17_PANEL_SEQUENCES),
        ("m55_panel", M55_PANEL_SEQUENCES),
    ):
        payload = read_json(path)
        entries = payload.get("panel_sequences", payload)
        _require(
            isinstance(entries, dict) and bool(entries),
            f"prior panel sequences unavailable in {path}",
        )
        prior_panel_seqs[label] = entries

    for pdb, entry in sorted(pre_reg["panel_sequences"].items()):
        seq = str(entry["sequence"])
        recomputed = sha256_text(seq)
        _require(
            recomputed == entry["sha256_text"],
            f"M56 panel_sequences sha256 mismatch for {pdb}",
        )
        _require(
            len(seq) == entry["length"],
            f"M56 panel_sequences length mismatch for {pdb}",
        )

    prior17_pdbs = set()
    for pdb in prior_panel_seqs["prior17"]:
        prior17_pdbs.add(pdb)
    m55_pdbs = set()
    for pdb in prior_panel_seqs["m55_panel"]:
        m55_pdbs.add(pdb)
    old31_rows = (
        read_tsv(OLD13_TSV)[1]
        + read_tsv(NEW9_TSV)[1]
        + read_tsv(FRESH9_TSV)[1]
    )
    m55_rows = read_tsv(M55_PAIR_RESULTS_TSV)[1]
    prior17_rows = read_tsv(PRIOR17_PAIR_RESULTS_TSV)[1]

    prior_roster_pdbs = {
        "prior17": prior17_pdbs,
        "m55_panel": m55_pdbs,
        "old31": {r["query_pdb"] for r in old31_rows}
        | {r["reference_pdb"] for r in old31_rows},
    }
    domain97_rows = read_tsv(DOMAIN97_TSV)[1]
    strict277_rows = read_tsv(STRICT277_TSV)[1]
    all573_rows = read_tsv(ALL573_TSV)[1]
    domain97_pdbs = {r.get("pdb_id", r.get("query_pdb", "")) for r in domain97_rows}
    domain97_pdbs.discard("")
    strict277_pdbs = {r.get("pdb_id", r.get("query_pdb", "")) for r in strict277_rows}
    strict277_pdbs.discard("")
    all573_pdbs = {r.get("pdb_id", r.get("query_pdb", "")) for r in all573_rows}
    all573_pdbs.discard("")
    prior_sets = {
        "prior17_panel_pdbs": prior17_pdbs,
        "m55_panel_pdbs": m55_pdbs,
        "old31_control_pdbs": prior_roster_pdbs["old31"],
        "domain97_pdbs": domain97_pdbs,
        "strict277_pdbs": strict277_pdbs,
        "all573_pdbs": all573_pdbs,
    }
    prior_alt_rows = read_tsv(PRIOR_ALT_TSV)[1]
    prior_alt_primary_pdbs = {
        r["pdb_id"] for r in prior_alt_rows if r.get("pdb_id")
    }
    prior_alt_replacement_pdbs = {
        r["alt_pdb_id"] for r in prior_alt_rows if r.get("alt_pdb_id")
    }
    prior_alt_pdbs = prior_alt_replacement_pdbs
    _require(
        len(prior17_pdbs)
        == int(pre_reg["independence_audit"].get("prior17_panel_pdbs", -1))
        == 20,
        "prior17 panel PDB count mismatch",
    )
    _require(
        len(m55_pdbs)
        == int(pre_reg["independence_audit"].get("m55_panel_pdbs", -1))
        == 21,
        "M55 panel PDB count mismatch",
    )
    _require(
        len(prior_alt_pdbs)
        == int(pre_reg["independence_audit"].get("prior_alt_unique_pdbs", -1))
        == 2179,
        "prior alternative structure PDB count mismatch",
    )
    prior_union = set().union(*prior_sets.values())
    for label, pdb_set in {
        **prior_sets,
        "prior_alt_primary_pdbs": prior_alt_primary_pdbs,
        "prior_alt_replacement_pdbs": prior_alt_replacement_pdbs,
    }.items():
        _require(
            not (set(selected_pdbs) & pdb_set),
            f"selected panel overlaps prior {label}: {sorted(set(selected_pdbs) & pdb_set)}",
        )

    prior_pair_ids = {
        "prior17": {r.get("pair_id", "") for r in prior17_rows},
        "m55_panel": {r.get("pair_id", "") for r in m55_rows},
        "old31": {r.get("pair_id", "") for r in old31_rows},
    }
    for label, pair_ids in prior_pair_ids.items():
        overlap = set(selected_pair_ids) & (pair_ids - {""})
        _require(not overlap, f"selected panel overlaps prior {label} pair ids: {sorted(overlap)}")

    prior17_selected_hashes: set[str] = set()
    m55_selected_hashes: set[str] = set()
    for entry in prior_panel_seqs["prior17"].values():
        prior17_selected_hashes.add(sha256_text(str(entry["sequence"])))
    for entry in prior_panel_seqs["m55_panel"].values():
        m55_selected_hashes.add(sha256_text(str(entry["sequence"])))
    selected_hashes = {
        sha256_text(str(entry["sequence"])) for entry in pre_reg["panel_sequences"].values()
    }
    _require(
        not (selected_hashes & prior17_selected_hashes),
        "selected panel sequence hashes overlap prior17 panel sequences",
    )
    _require(
        not (selected_hashes & m55_selected_hashes),
        "selected panel sequence hashes overlap m55 panel sequences",
    )

    # Check old31 names, if present, by the same strict pair-id and pdb rules.
    old31_has_pdbs = prior_roster_pdbs["old31"]
    _require(
        not (set(selected_pdbs) & old31_has_pdbs),
        "selected panel overlaps old31 PDBs",
    )

    target_ccds: set[str] = set()
    for group in ("query", "reference"):
        for r in selected_pairs:
            values = [x for x in str(r[f"{group}_target_ligand_ccd"]).split(";") if x]
            target_ccds.update(values)
    _require(len(target_ccds) == 16, "selected panel must reference 16 target ligand CCDs")

    ignored_ccds = {"NA", "NONE", "UNK", "UNL", "-", ".", "?"}
    pattern = re.compile(r"^[A-Z0-9]{2,5}$")

    def _ccds_from_rows(
        rows: Sequence[dict[str, str]], columns: Sequence[str]
    ) -> set[str]:
        ccds = set()
        for row in rows:
            for column in columns:
                for token in str(row.get(column, "")).split(";"):
                    token = token.strip()
                    if token and token not in ignored_ccds and pattern.match(token):
                        ccds.add(token)
        return ccds

    old13_ccds = _ccds_from_rows(
        read_tsv(OLD13_TSV)[1], ["query_ligand_ccd", "reference_ligand_ccd"]
    )
    new9_ccds = _ccds_from_rows(
        read_tsv(NEW9_TSV)[1],
        ["query_target_ligand_ccd", "reference_target_ligand_ccd"],
    )
    fresh9_ccds = _ccds_from_rows(
        read_tsv(FRESH9_TSV)[1],
        ["query_target_ligand_ccd", "reference_target_ligand_ccd"],
    )
    prior17_ccds = _ccds_from_rows(
        read_tsv(PRIOR17_PAIR_RESULTS_TSV)[1],
        ["query_target_ligand_ccd", "reference_target_ligand_ccd"],
    )
    m55_ccds = _ccds_from_rows(
        read_tsv(M55_PAIR_RESULTS_TSV)[1],
        ["query_target_ligand_ccd", "reference_target_ligand_ccd"],
    )
    alt_ccds = _ccds_from_rows(
        read_tsv(PRIOR_ALT_TSV)[1],
        [
            "strict_selected_ligand_ccd",
            "secondary_ligand_ccd",
            "tolerant_selected_ligand_ccd",
        ],
    )
    prior_ligand_ccds: dict[str, list[str]] = {
        "old13": sorted(old13_ccds),
        "new9": sorted(new9_ccds),
        "fresh9": sorted(fresh9_ccds),
        "prior17": sorted(prior17_ccds),
        "m55_panel": sorted(m55_ccds),
        "prior_alt": sorted(alt_ccds),
    }
    prior_target_union = (
        old13_ccds | new9_ccds | fresh9_ccds | prior17_ccds | m55_ccds
    )
    prior_ligand_union = prior_target_union | alt_ccds
    _require(len(prior_ligand_union) == 94, "prior ligand CCD union must be 94")
    _require(
        len(old13_ccds) == 9
        and len(new9_ccds) == 16
        and len(fresh9_ccds) == 17
        and len(prior17_ccds) == 7
        and len(m55_ccds) == 16
        and len(alt_ccds) == 40,
        "prior ligand set counts do not match M56 audit",
    )
    overlap = sorted(target_ccds & prior_ligand_union)
    # M56 reported one cofactor overlap via 36EO (MLI) and 7M95 (CLR) in the wider
    # candidate pool; no selected 16 panel target CCDs overlap prior ligand CCDs.
    _require(not overlap, f"selected panel ligand CCDs overlap prior controls: {overlap}")
    ligand_audit = pre_reg.get("ligand_overlap_audit", {})
    declared_ligand_overlap = {
        "panel_target_ccds": sorted(ligand_audit.get("panel_target_ccds", [])),
        "prior_all_target_ligand_ccd_count": int(
            ligand_audit.get("prior_all_target_ligand_ccd_count", 0)
        ),
        "prior_alt_ligand_ccds": sorted(ligand_audit.get("prior_alt_ligand_ccds", [])),
        "candidate_pool_prior_target_ligand_ccd_overlap": pre_reg.get(
            "candidate_pool_audit", {}
        ).get("candidate_pool_prior_target_ligand_ccd_overlap", {}),
        "candidate_pool_prior_alt_ligand_ccd_overlap": pre_reg.get(
            "candidate_pool_audit", {}
        ).get("candidate_pool_prior_alt_ligand_ccd_overlap", {}),
    }
    _require(
        sorted(target_ccds) == declared_ligand_overlap["panel_target_ccds"],
        "selected target CCD set disagrees with M56 declared ligand audit",
    )
    declared_target_sets = {
        "old13": sorted(ligand_audit.get("old31_target_ccds_by_panel", {}).get("old13", [])),
        "new9": sorted(ligand_audit.get("old31_target_ccds_by_panel", {}).get("new9", [])),
        "fresh9": sorted(ligand_audit.get("old31_target_ccds_by_panel", {}).get("fresh9", [])),
        "prior17": sorted(ligand_audit.get("prior17_target_ccds", [])),
        "m55_panel": sorted(ligand_audit.get("m55_target_ccds", [])),
        "prior_alt": sorted(ligand_audit.get("prior_alt_ligand_ccds", [])),
    }
    _require(
        declared_target_sets
        == {
            "old13": sorted(old13_ccds),
            "new9": sorted(new9_ccds),
            "fresh9": sorted(fresh9_ccds),
            "prior17": sorted(prior17_ccds),
            "m55_panel": sorted(m55_ccds),
            "prior_alt": sorted(alt_ccds),
        },
        "recomputed prior ligand CCD sets disagree with M56 declared ligand audit",
    )
    _require(
        declared_ligand_overlap["prior_all_target_ligand_ccd_count"]
        == len(prior_ligand_union),
        "prior all ligand CCD count mismatch",
    )

    literature = pre_reg.get("literature_overlap_audit", {})
    declared_lit_overlap = sorted(
        literature.get("selected_overlap_keys_with_prior_corpus", [])
    )
    _require(not declared_lit_overlap, "M56 literature audit declares a citation overlap")
    selected_lit_keys = sorted(
        {
            str(key)
            for citation in literature.get("selected_panel_citations", {}).values()
            for key in citation.get("identity_keys", [])
            if key
        }
    )
    _require(selected_lit_keys, "no selected citation identity keys")
    prior_lit_counts = {
        k: int(literature.get(k, 0))
        for k in (
            "prior_corpus_citation_key_count",
            "old31_citation_key_count",
            "prior17_citation_key_count",
            "m55_citation_key_count",
        )
    }

    frozen = pre_reg.get("frozen_inputs", [])
    external = [e for e in frozen if e.get("role") == "frozen_prior_reference_fasta"]
    _require(len(external) == 1, "M56 pre-registration must have one reference FASTA input")
    declared_ref_sha = str(external[0].get("sha256", ""))
    ind = pre_reg.get("independence_audit", {})
    _require(
        declared_ref_sha == str(ind.get("prior_reference_fasta_sha256", "")),
        "reference FASTA SHA-256 differs between frozen_inputs and independence audit",
    )
    _require(
        int(ind.get("prior_reference_fasta_sequences", -1)) == 4775,
        "M56 declared reference FASTA sequence count is not 4,775",
    )
    selected_seq_match_fields = {}
    for pdb, entry in sorted(pre_reg["sequence_overlap_audit"].items()):
        if not isinstance(entry, dict):
            continue
        matches = bool(entry.get("prior_reference_fasta_exact_matches", False))
        _require(
            not matches,
            f"M56 sequence audit declares a reference FASTA match for {pdb}",
        )
        selected_seq_match_fields[pdb] = True
    _require(
        len(selected_seq_match_fields) == 16,
        "M56 sequence audit must cover 16 selected PDBs",
    )

    prior17_roster = pre_reg["selection_protocol"]["baseline_preservation"]
    _require(
        prior17_roster["prior17_roster_count"] == len(prior17_rows) == 17,
        "prior17 roster count mismatch",
    )
    _require(
        prior17_roster["prior17_unique_pair_count"]
        == len({(r["query_pdb"], r["reference_pdb"]) for r in prior17_rows})
        == 16,
        "prior17 unique structural pair count mismatch",
    )
    _require(
        prior17_roster["m55_roster_count"] == len(m55_rows) == 17,
        "M55 roster count mismatch",
    )
    _require(
        prior17_roster["m55_unique_pair_count"]
        == len({(r["query_pdb"], r["reference_pdb"]) for r in m55_rows})
        == 13,
        "M55 unique structural pair count mismatch",
    )
    old31_failed = [
        r["pair_id"]
        for r in old31_rows
        if not _prior_gate_bool(r, f"old31 {r['pair_id']}")
    ]
    expected_old31 = f"27/31 with failures {', '.join(old31_failed)}"
    _require(
        prior17_roster["old31_gate_pass"] == expected_old31,
        "old31 baseline gate text does not match source TSV",
    )
    m55_ambiguity_rows = [
        r
        for r in m55_rows
        if str(r.get("expected_primary_call", "")).startswith("UNKNOWN")
    ]
    ambiguity_pair_set = {
        f"{r['query_pdb']}--{r['reference_pdb']}" for r in m55_ambiguity_rows
    }
    _require(
        len(m55_ambiguity_rows) == 2 and ambiguity_pair_set == {"4LUF--4LUH"},
        "M55 ambiguity pair evidence changed",
    )
    expected_m55_ambiguity = (
        "2/2 ambiguity rows on 4LUF-4LUH remain one structural pair; "
        "not replaced by new panel"
    )
    _require(
        prior17_roster["m55_ambiguity_failure_preserved"] == expected_m55_ambiguity,
        "M55 ambiguity baseline text mismatch",
    )

    target_defs = pre_reg.get("target_group_definitions", [])
    _require(isinstance(target_defs, list) and len(target_defs) == 8, "target definitions missing")
    detail = target_defs
    target_audit = {
        "selected_target_group_keys": sorted(
            f"{r['query_pdb']}:{r['query_target_ligand_ccd']}:{r['reference_pdb']}:"
            f"{r['reference_target_ligand_ccd']}"
            for r in selected_pairs
        ),
        "selected_panel_uniprot_accessions": selected_uniprot,
        "selected_panel_uniprot_accession_count": len(selected_uniprot),
        "target_group_definition_count": len(detail),
        "target_group_definition_pair_ids": sorted(
            str(x.get("pair_id", x.get("group", ""))) for x in detail
        ),
        "m56_declared_prior_uniprot_accession_count": int(
            pre_reg["independence_audit"].get("prior_uniprot_accession_count", 0)
        ),
        "m56_declared_prior_uniprot_accession_sha256": str(
            pre_reg["independence_audit"].get("prior_uniprot_accession_sha256", "")
        ),
        "declared_selected_prior_uniprot_overlap": pre_reg.get(
            "forbidden_reuse_checks", {}
        ).get("selected_panel_uniprot_overlap_with_prior", []),
    }
    sequence_audit = {
        "selected_panel_unique_sequence_hashes": sorted(selected_hashes),
        "selected_panel_sequence_count": len(selected_hashes),
        "selected_panel_sequence_sha256_verified": True,
        "prior17_panel_unique_sequence_count": len(prior17_selected_hashes),
        "m55_panel_unique_sequence_count": len(m55_selected_hashes),
        "selected_vs_prior17_sequence_overlap": sorted(
            selected_hashes & prior17_selected_hashes
        ),
        "selected_vs_m55_sequence_overlap": sorted(selected_hashes & m55_selected_hashes),
        "selected_panel_vs_prior_panel_sequence_overlap_count": len(
            selected_hashes & (prior17_selected_hashes | m55_selected_hashes)
        ),
        "m56_declared_prior_all_sequence_hash_count": _declared_prior_sequence_union(pre_reg),
        "m56_declared_reference_fasta_sequence_count": int(
            ind.get("prior_reference_fasta_sequences", 0)
        ),
        "m56_declared_reference_fasta_sha256": declared_ref_sha,
        "m56_declared_prior_reference_fasta_matches": sum(
            1
            for entry in pre_reg["sequence_overlap_audit"].values()
            if isinstance(entry, dict)
            and bool(entry.get("prior_reference_fasta_exact_matches", False))
        ),
        "prior_reference_fasta_metadata_status": (
            "sequence_hash_headers_only_no_pdb_or_uniprot_annotations"
        ),
        "prior_reference_fasta_metadata_unlinkable_fields": [
            "pdb_id",
            "uniprot_accession",
            "target_group",
            "ligand_ccd",
            "citation_identity_keys",
        ],
        "prior_reference_fasta_exact_sequence_match_scope": "selected_16_chains",
    }
    ligand_audit_core = {
        "selected_panel_target_ccds": sorted(target_ccds),
        "prior_panel_control_ligand_ccds": {k: v for k, v in sorted(prior_ligand_ccds.items())},
        "prior_panel_control_ligand_union_count": len(prior_ligand_union),
        "prior_target_only_ligand_union_count": len(prior_target_union),
        "prior_alt_overlap_with_target_ligands": sorted(
            prior_target_union & alt_ccds
        ),
        "selected_vs_prior_control_ligand_overlap": overlap,
        "m56_declared_ligand_audit": declared_ligand_overlap,
    }
    literature_audit = {
        "selected_panel_citation_identity_keys": selected_lit_keys,
        "selected_panel_citation_identity_key_count": len(selected_lit_keys),
        "m56_declared_selected_panel_citation_direct_overlap": declared_lit_overlap,
        "m56_declared_prior_corpus_citation_key_count": prior_lit_counts[
            "prior_corpus_citation_key_count"
        ],
        "m56_declared_old31_citation_identity_key_count": prior_lit_counts[
            "old31_citation_key_count"
        ],
        "m56_declared_prior17_citation_identity_key_count": prior_lit_counts[
            "prior17_citation_key_count"
        ],
        "m56_declared_m55_citation_identity_key_count": prior_lit_counts[
            "m55_citation_key_count"
        ],
    }
    id_audit = {
        "selected_pdbs": selected_pdbs,
        "selected_panel_pdb_count": len(selected_pdbs),
        "selected_pair_ids": selected_pair_ids,
        "selected_structural_pairs": sorted(
            {f"{r['query_pdb']}--{r['reference_pdb']}" for r in selected_pairs}
        ),
        "prior_pdb_sets": {k: sorted(v) for k, v in prior_sets.items()},
        "prior_pdb_union_count": len(prior_union),
        "prior_alt_rows": len(prior_alt_rows),
        "prior_alt_primary_pdb_count": len(prior_alt_primary_pdbs),
        "prior_alt_replacement_pdb_count": len(prior_alt_replacement_pdbs),
        "prior_alt_unique_pdb_count": len(prior_alt_pdbs),
        "prior_alt_primary_or_replacement_union_count": len(
            prior_alt_primary_pdbs | prior_alt_replacement_pdbs
        ),
        "m56_declared_prior17_panel_pdbs": int(
            pre_reg["independence_audit"].get("prior17_panel_pdbs", 0)
        ),
        "m56_declared_m55_panel_pdbs": int(
            pre_reg["independence_audit"].get("m55_panel_pdbs", 0)
        ),
        "m56_declared_prior_alt_unique_pdbs": int(
            pre_reg["independence_audit"].get("prior_alt_unique_pdbs", 0)
        ),
        "selected_vs_prior_local_cif_inventory_overlap": pre_reg.get(
            "candidate_pool_audit", {}
        ).get("candidate_pool_prior_local_cif_overlap", []),
        "selected_vs_prior_union_pdb_overlap": sorted(set(selected_pdbs) & prior_union),
        "m56_declared_prior_local_cif_file_count": int(
            pre_reg["independence_audit"].get("prior_local_cif_file_count", 0)
        ),
        "m56_declared_prior_local_cif_unique_pdbs": int(
            pre_reg["independence_audit"].get("prior_local_cif_unique_pdbs", 0)
        ),
    }
    baseline_audit = {
        "old31_pair_result_count": len(old31_rows),
        "old31_gate_failed_pair_ids": old31_failed,
        "old31_gate_pass_text_matches_m56": True,
        "prior17_pair_result_count": len(prior17_rows),
        "prior17_unique_structural_pair_count": len(
            {(r["query_pdb"], r["reference_pdb"]) for r in prior17_rows}
        ),
        "m55_pair_result_count": len(m55_rows),
        "m55_unique_structural_pair_count": len(
            {(r["query_pdb"], r["reference_pdb"]) for r in m55_rows}
        ),
        "m55_ambiguity_row_count": len(m55_ambiguity_rows),
        "m55_ambiguity_structural_pairs": sorted(ambiguity_pair_set),
        "m55_ambiguity_text_matches_m56": True,
        "m55_failed_pair_ids": sorted(
            r["pair_id"]
            for r in m55_rows
            if not _prior_gate_bool(r, f"M55 {r['pair_id']}")
        ),
    }
    return {
        "schema_id": AUDIT_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "id_reuse_audit": id_audit,
        "sequence_reuse_audit": sequence_audit,
        "ligand_reuse_audit": ligand_audit_core,
        "target_group_reuse_audit": target_audit,
        "literature_reuse_audit": literature_audit,
        "baseline_preservation_audit": baseline_audit,
        "core_summary": {
            "id_overlap_zero": True,
            "sequence_overlap_zero": True,
            "ligand_overlap_zero": True,
            "target_group_declared_overlap_zero": not bool(
                target_audit["declared_selected_prior_uniprot_overlap"]
            ),
            "literature_declared_overlap_zero": not bool(declared_lit_overlap),
            "baseline_preserved": True,
        },
    }


def _collect_cache_accessions(payload: Any) -> set[str]:
    accessions: set[str] = set()

    def _walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"uniprot_ids", "uniprot_accessions"}:
                    if isinstance(child, str):
                        accessions.add(child.strip())
                    elif isinstance(child, list):
                        accessions.update(
                            str(item).strip() for item in child if str(item).strip()
                        )
                else:
                    _walk(child)
        elif isinstance(value, list):
            for item in value:
                _walk(item)

    _walk(payload)
    return {item for item in accessions if item}


def _live_reference_fasta_check(
    pre_reg: dict[str, Any], reference_fasta: Path
) -> dict[str, Any]:
    reference_fasta = Path(reference_fasta)
    declared_sha = ""
    for entry in pre_reg.get("frozen_inputs", []):
        if entry.get("role") == "frozen_prior_reference_fasta":
            declared_sha = str(entry.get("sha256", ""))
    selected_pdb_by_hash = {
        sha256_text(str(entry["sequence"])): pdb
        for pdb, entry in pre_reg["panel_sequences"].items()
    }
    if not reference_fasta.is_file():
        return {
            "available": False,
            "source_kind": "external_frozen_prior_reference_fasta",
            "declared_sha256": declared_sha,
            "note": "external reference FASTA not available in this environment",
        }
    actual_sha = sha256_file(reference_fasta)
    sequence_lines: list[str] = []
    hashes: list[str] = []
    count = 0
    with reference_fasta.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if sequence_lines:
                    hashes.append(sha256_text("".join(sequence_lines)))
                    count += 1
                    sequence_lines = []
                continue
            sequence_lines.append(line.upper())
    if sequence_lines:
        hashes.append(sha256_text("".join(sequence_lines)))
        count += 1
    reference_hash_set = set(hashes)
    matches = {
        pdb: seq_hash
        for seq_hash, pdb in sorted(selected_pdb_by_hash.items())
        if seq_hash in reference_hash_set
    }
    return {
        "available": True,
        "source_kind": "external_frozen_prior_reference_fasta",
        "declared_sha256": declared_sha,
        "actual_sha256": actual_sha,
        "sha256_matches_declared": actual_sha == declared_sha,
        "recomputed_sequence_count": count,
        "m56_declared_sequence_count": int(
            pre_reg.get("independence_audit", {}).get("prior_reference_fasta_sequences", 0)
        ),
        "sequence_count_matches_m56": count
        == int(pre_reg.get("independence_audit", {}).get("prior_reference_fasta_sequences", 0)),
        "selected_exact_match_pdbs": sorted(matches),
        "selected_exact_match_count": len(matches),
    }


def _live_uniprot_cache_check(
    pre_reg: dict[str, Any], cache_path: Path
) -> dict[str, Any]:
    cache_path = Path(cache_path)
    selected_accessions = sorted(
        {
            str(acc)
            for row in pre_reg["panel_roster"]
            for acc in (
                row["target_uniprot_accessions"]
                if isinstance(row["target_uniprot_accessions"], list)
                else str(row["target_uniprot_accessions"]).split(";")
            )
            if str(acc).strip()
        }
    )
    declared_count = int(
        pre_reg.get("independence_audit", {}).get("prior_uniprot_accession_count", 0)
    )
    if not cache_path.is_file():
        return {
            "available": False,
            "selected_panel_uniprot_accessions": selected_accessions,
            "m56_declared_prior_accession_count": declared_count,
            "note": "prior UniProt cache not available in this environment",
        }
    payload = read_json(cache_path)
    accessions = _collect_cache_accessions(payload)
    overlap = sorted(set(selected_accessions) & accessions)
    return {
        "available": True,
        "cache_sha256": sha256_file(cache_path),
        "cache_entry_count": len(payload) if isinstance(payload, dict) else 0,
        "recomputed_prior_accession_count": len(accessions),
        "m56_declared_prior_accession_count": declared_count,
        "accession_count_matches_m56": len(accessions) == declared_count,
        "selected_panel_uniprot_accessions": selected_accessions,
        "selected_exact_accession_overlap": overlap,
        "selected_exact_accession_overlap_count": len(overlap),
    }


def _prior_cif_path_index() -> tuple[dict[str, Path], int, list[str]]:
    path_by_pdb: dict[str, Path] = {}
    file_count = 0
    missing_roots: list[str] = []
    for root in PRIOR_CIF_ROOTS:
        if not root.is_dir():
            missing_roots.append(str(root))
            continue
        for path in sorted(root.iterdir()):
            if not path.is_file() or not path.name.endswith((".cif", ".cif.gz")):
                continue
            file_count += 1
            pdb = path.name.split(".", 1)[0].upper()
            if _CIF_PDB_RE.fullmatch(pdb) and pdb not in path_by_pdb:
                path_by_pdb[pdb] = path
    return path_by_pdb, file_count, missing_roots


def _required_prior_subsets() -> dict[str, set[str]]:
    old31: set[str] = set()
    for path in (OLD13_TSV, NEW9_TSV, FRESH9_TSV):
        _, rows = read_tsv(path)
        for row in rows:
            for key in ("query_pdb", "reference_pdb"):
                value = str(row.get(key, "")).strip().upper()
                if _CIF_PDB_RE.fullmatch(value):
                    old31.add(value)
    prior17 = {
        key.strip().upper()
        for key in read_json(PRIOR17_PRE_REG).get("panel_sequences", {})
        if _CIF_PDB_RE.fullmatch(key.strip().upper())
    }
    m55 = {
        key.strip().upper()
        for key in read_json(M55_PRE_REG).get("panel_sequences", {})
        if _CIF_PDB_RE.fullmatch(key.strip().upper())
    }
    other: set[str] = set()
    for path in (DOMAIN97_TSV, STRICT277_TSV, ALL573_TSV):
        _, rows = read_tsv(path)
        for row in rows:
            value = str(row.get("pdb_id", "")).strip().upper()
            if _CIF_PDB_RE.fullmatch(value):
                other.add(value)
    union = old31 | prior17 | m55 | other
    return {
        "old31": old31,
        "prior17": prior17,
        "m55": m55,
        "domain97_strict277_all573": other,
        "union": union,
    }


def _cif_values_optional(block: Any, tag: str) -> list[str]:
    try:
        return [str(value).strip() for value in block.find_values(tag)]
    except Exception:  # noqa: BLE001 - absent optional CIF tag
        return []


def _citation_identity_keys_from_cif(
    *,
    pmid: str,
    doi: str,
    title: str,
    journal: str,
    year: str,
) -> set[str]:
    keys: set[str] = set()
    pmid_text = str(pmid or "").strip()
    if pmid_text and pmid_text.lower() not in {"?", ".", "none"}:
        keys.add(f"pmid:{pmid_text}")
    doi_text = str(doi or "").strip().lower()
    if doi_text and doi_text not in {"?", ".", "none"}:
        keys.add(f"doi:{doi_text}")
    title_text = re.sub(r"\s+", " ", str(title or "").strip().strip("'\"")).lower()
    if title_text and title_text not in {"?", ".", "to be published"}:
        keys.add(f"title:{title_text}")
        year_text = str(year or "").strip()
        if journal and year_text:
            journal_text = re.sub(r"\s+", " ", str(journal).strip().lower())
            keys.add(f"title_journal_year:{title_text}|{journal_text}|{year_text}")
    return keys


def _scan_prior_cif_metadata(
    pre_reg: dict[str, Any],
) -> dict[str, Any]:
    subsets = _required_prior_subsets()
    required = subsets["union"]
    selected_accessions = sorted(
        {
            str(acc)
            for row in pre_reg["panel_roster"]
            for acc in (
                row["target_uniprot_accessions"]
                if isinstance(row["target_uniprot_accessions"], list)
                else str(row["target_uniprot_accessions"]).split(";")
            )
            if str(acc).strip()
        }
    )
    selected_lit_keys = sorted(
        {
            str(key)
            for citation in pre_reg.get("literature_overlap_audit", {})
            .get("selected_panel_citations", {})
            .values()
            for key in citation.get("identity_keys", [])
            if key
        }
    )
    ind = pre_reg.get("independence_audit", {})
    lit = pre_reg.get("literature_overlap_audit", {})
    declared = {
        "prior_uniprot_accession_count": int(
            ind.get("prior_uniprot_accession_count", 0)
        ),
        "prior_corpus_citation_key_count": int(
            lit.get("prior_corpus_citation_key_count", 0)
        ),
        "old31_citation_key_count": int(lit.get("old31_citation_key_count", 0)),
        "prior17_citation_key_count": int(lit.get("prior17_citation_key_count", 0)),
        "m55_citation_key_count": int(lit.get("m55_citation_key_count", 0)),
    }
    base = {
        "required_prior_pdb_count": len(required),
        "selected_panel_uniprot_accessions": selected_accessions,
        "selected_literature_identity_keys_count": len(selected_lit_keys),
        "m56_declared": declared,
    }
    path_by_pdb, file_count, missing_roots = _prior_cif_path_index()
    missing_required = sorted(required - set(path_by_pdb))
    if missing_roots or missing_required:
        return {
            **base,
            "available": False,
            "reason": "local prior CIF inventory incomplete",
            "local_cif_file_count": file_count,
            "missing_root_count": len(missing_roots),
            "missing_required_pdb_count": len(missing_required),
        }
    try:
        import gemmi
    except Exception as exc:  # noqa: BLE001
        return {
            **base,
            "available": False,
            "reason": f"gemmi unavailable: {type(exc).__name__}",
            "local_cif_file_count": file_count,
        }
    uniprot_by_pdb: dict[str, set[str]] = {}
    citations_by_pdb: dict[str, set[str]] = {}
    failures: list[str] = []
    for pdb in sorted(required):
        try:
            block = gemmi.cif.read(str(path_by_pdb[pdb])).sole_block()
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{pdb}:{type(exc).__name__}")
            continue
        uniprot: set[str] = set()
        db_names = _cif_values_optional(block, "_struct_ref.db_name")
        accessions = _cif_values_optional(block, "_struct_ref.pdbx_db_accession")
        if len(db_names) == len(accessions):
            for db_name, accession in zip(db_names, accessions):
                if (
                    db_name.upper() == "UNP"
                    and accession
                    and accession not in {"?", "."}
                ):
                    uniprot.add(accession)
        uniprot_by_pdb[pdb] = uniprot
        citation_keys: set[str] = set()
        titles = _cif_values_optional(block, "_citation.title")
        pmids = _cif_values_optional(block, "_citation.pdbx_database_id_PubMed")
        dois = _cif_values_optional(block, "_citation.pdbx_database_id_DOI")
        years = _cif_values_optional(block, "_citation.year")
        journals = _cif_values_optional(block, "_citation.journal_abbrev")
        n_citations = max(
            len(titles), len(pmids), len(dois), len(years), len(journals)
        )
        for index in range(n_citations):
            citation_keys.update(
                _citation_identity_keys_from_cif(
                    title=titles[index] if index < len(titles) else "",
                    pmid=pmids[index] if index < len(pmids) else "",
                    doi=dois[index] if index < len(dois) else "",
                    year=years[index] if index < len(years) else "",
                    journal=journals[index] if index < len(journals) else "",
                )
            )
        citations_by_pdb[pdb] = citation_keys
    if failures:
        return {
            **base,
            "available": False,
            "reason": "local prior CIF parse failures",
            "local_cif_file_count": file_count,
            "parse_failure_count": len(failures),
            "parse_failure_examples": failures[:5],
        }

    def _union_uniprot(pdbs: set[str]) -> set[str]:
        out: set[str] = set()
        for pdb in pdbs:
            out.update(uniprot_by_pdb.get(pdb, set()))
        return out

    def _union_citations(pdbs: set[str]) -> set[str]:
        out: set[str] = set()
        for pdb in pdbs:
            out.update(citations_by_pdb.get(pdb, set()))
        return out

    prior_uniprot = _union_uniprot(required)
    prior_citations = _union_citations(required)
    old31_citations = _union_citations(subsets["old31"])
    prior17_citations = _union_citations(subsets["prior17"])
    m55_citations = _union_citations(subsets["m55"])
    selected_uniprot_overlap = sorted(set(selected_accessions) & prior_uniprot)
    selected_lit_overlap = sorted(set(selected_lit_keys) & prior_citations)
    recomputed = {
        "prior_uniprot_accession_count": len(prior_uniprot),
        "prior_corpus_citation_key_count": len(prior_citations),
        "old31_citation_key_count": len(old31_citations),
        "prior17_citation_key_count": len(prior17_citations),
        "m55_citation_key_count": len(m55_citations),
    }
    matches = {key: recomputed[key] == declared[key] for key in declared}
    return {
        **base,
        "available": True,
        "local_cif_file_count": file_count,
        "scanned_required_pdb_count": len(required),
        "recomputed": recomputed,
        "recomputed_matches_m56_declared_counts": matches,
        "all_declared_counts_match": all(matches.values()),
        "selected_uniprot_overlap": selected_uniprot_overlap,
        "selected_uniprot_overlap_count": len(selected_uniprot_overlap),
        "selected_citation_overlap": selected_lit_overlap,
        "selected_citation_overlap_count": len(selected_lit_overlap),
        "selected_uniprot_overlap_zero": not selected_uniprot_overlap,
        "selected_citation_overlap_zero": not selected_lit_overlap,
    }


def build_prior_reuse_audit(
    pre_reg: dict[str, Any],
    *,
    reference_fasta: Path = PRIOR_REFERENCE_FASTA_DEFAULT,
    uniprot_cache: Path = PRIOR_UNIPROT_CACHE_DEFAULT,
    include_live: bool = True,
) -> dict[str, Any]:
    core = _audit_prior_reuse_core(pre_reg)
    if not include_live:
        return core
    return {
        **core,
        "live_optional_checks": {
            "included_at_generation": True,
            "reference_fasta": _live_reference_fasta_check(pre_reg, reference_fasta),
            "prior_uniprot_cache": _live_uniprot_cache_check(pre_reg, uniprot_cache),
            "prior_cif_metadata_scan": _scan_prior_cif_metadata(pre_reg),
        },
    }


def _expected_observed(pair_row: dict[str, str]) -> tuple[str, str]:
    observed = (
        pair_row["observed_status"]
        if pair_row["observed_status"].startswith("UNKNOWN")
        else pair_row["observed_call"]
    )
    return pair_row["expected_primary_call"], observed


def _pair_outcome_row(pair_record: dict[str, Any]) -> dict[str, Any]:
    counts = pair_record["position_call_counts"]
    return {
        "pair_id": pair_record["pair_id"],
        "group": pair_record["group"],
        "structural_pair_id": pair_record["structural_pair_id"],
        "target_group_id": pair_record["target_group_id"],
        "target_uniprot_accessions": pair_record["target_uniprot_accessions"],
        "query_pdb": pair_record["query_pdb"],
        "reference_pdb": pair_record["reference_pdb"],
        "query_target_ligand_ccd": pair_record["query_target_ligand_ccd"],
        "reference_target_ligand_ccd": pair_record["reference_target_ligand_ccd"],
        "expected_primary_call": pair_record["expected_primary_call"],
        "success_rule_id": pair_record["success_rule_id"],
        "observed_status": pair_record["observed_status_recomputed"],
        "observed_call": pair_record["observed_call_recomputed"],
        "observed_primary_label": pair_record["observed_primary_label_recomputed"],
        "gate_pass": pair_record["gate_pass_recomputed"],
        "label_match": pair_record["label_match_recomputed"],
        "gate_pass_and_label_match": pair_record["strict_joint_success"],
        "gate_minus_label": (
            pair_record["gate_pass_recomputed"] and not pair_record["label_match_recomputed"]
        ),
        "failure_or_abstention_class": pair_record["failure_or_abstention_class"],
        "outcome_category": pair_record["audit_outcome_category"],
        "position_count": pair_record["selected_site_combination_count"],
        "position_call_counts": counts,
        "supported_position_count": counts.get("SUPPORTED_DOMAIN_POCKET_OVERLAP", 0),
        "partial_position_count": counts.get("PARTIAL_DOMAIN_POCKET_OVERLAP", 0),
        "indeterminate_position_count": counts.get("INDETERMINATE_WEAK_DOMAIN_POCKET", 0),
        "aligned_no_pocket_position_count": counts.get(
            "DOMAIN_ALIGNED_NO_POCKET_OVERLAP", 0
        ),
        "no_domain_hit_position_count": counts.get("NO_DOMAIN_HIT", 0),
        "gate_rule_evaluation": pair_record["gate_rule_evaluation"],
        "decision_summary": pair_record["decision_evidence_summary"],
    }


def _group_strict_metrics(
    pair_records: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for group in sorted(EXPECTED_GROUP_COUNTS):
        recs = [r for r in pair_records if r["group"] == group]
        _require(len(recs) == EXPECTED_GROUP_COUNTS[group], f"group {group} pair count mismatch")
        n_pairs = len(recs)
        gate_pass = sum(1 for r in recs if r["gate_pass_recomputed"])
        label_match = sum(1 for r in recs if r["label_match_recomputed"])
        joint = sum(1 for r in recs if r["strict_joint_success"])
        rows.append(
            {
                "group": group,
                "n_pairs": n_pairs,
                "gate_pass_count": gate_pass,
                "gate_pass_denominator": n_pairs,
                "gate_pass_rate": gate_pass / n_pairs,
                "label_match_count": label_match,
                "label_agreement_denominator": n_pairs,
                "label_match_rate": label_match / n_pairs,
                "gate_pass_and_label_match_count": joint,
                "gate_pass_and_label_match_rate": joint / n_pairs,
                "gate_pass_but_label_mismatch_pair_ids": sorted(
                    r["pair_id"]
                    for r in recs
                    if r["gate_pass_recomputed"] and not r["label_match_recomputed"]
                ),
                "failed_pair_ids": sorted(r["pair_id"] for r in recs if not r["gate_pass_recomputed"]),
                "label_mismatch_pair_ids": sorted(
                    r["pair_id"] for r in recs if not r["label_match_recomputed"]
                ),
                "success_rule_ids": sorted({str(r["success_rule_id"]) for r in recs}),
                "expected_label_counts": dict(
                    sorted(Counter(r["expected_primary_call"] for r in recs).items())
                ),
                "observed_label_counts": dict(
                    sorted(
                        Counter(r["observed_primary_label_recomputed"] for r in recs).items()
                    )
                ),
            }
        )
    return rows


def build_strict_metric_summary(
    pair_records: Sequence[dict[str, Any]],
    group_rows: Sequence[dict[str, str]],
    pre_reg: dict[str, Any],
) -> dict[str, Any]:
    computed_groups = _group_strict_metrics(pair_records)
    frozen_by_group = {row["group"]: row for row in group_rows}
    _require(
        set(frozen_by_group) == {row["group"] for row in computed_groups},
        "group set mismatch in strict metrics",
    )
    for computed in computed_groups:
        frozen = frozen_by_group[computed["group"]]
        for key in (
            "n_pairs",
            "gate_pass_count",
            "label_match_count",
        ):
            _require(
                computed[key] == int(frozen[key]),
                f"group strict metric mismatch for {computed['group']} {key}",
            )
    n_pairs = len(pair_records)
    gate_pass = sum(1 for r in pair_records if r["gate_pass_recomputed"])
    label_match = sum(1 for r in pair_records if r["label_match_recomputed"])
    joint = sum(1 for r in pair_records if r["strict_joint_success"])
    outcomes = [_pair_outcome_row(r) for r in pair_records]
    baseline = pre_reg["selection_protocol"]["baseline_preservation"]
    return {
        "schema_id": AUDIT_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "audit_id": AUDIT_ID,
        "scope_note": (
            "Primary strict metrics: frozen gate rule pass is reported separately from "
            "observed-vs-expected label agreement and from their joint success. No outcome "
            "thresholds or pre-registered expected labels were changed."
        ),
        "strict_denominator": {
            "pair_count": n_pairs,
            "position_count": sum(r["selected_site_combination_count"] for r in pair_records),
            "group_count": len(computed_groups),
            "structural_pair_count": len({r["structural_pair_id"] for r in pair_records}),
            "target_group_count": len({r["target_group_id"] for r in pair_records}),
        },
        "headline": {
            "gate_rule_pass_count": gate_pass,
            "gate_rule_pass_denominator": n_pairs,
            "gate_rule_pass_rate": gate_pass / n_pairs,
            "label_match_count": label_match,
            "label_match_denominator": n_pairs,
            "label_match_rate": label_match / n_pairs,
            "gate_pass_and_label_match_count": joint,
            "gate_pass_and_label_match_denominator": n_pairs,
            "gate_pass_and_label_match_rate": joint / n_pairs,
            "gate_pass_but_label_mismatch_count": gate_pass - joint,
            "gate_fail_count": n_pairs - gate_pass,
            "label_mismatch_count": n_pairs - label_match,
            "strict_joint_failure_count": n_pairs - joint,
        },
        "gate_rule_pass_by_success_rule": dict(
            sorted(
                (
                    rule,
                    {
                        "pair_count": sum(
                            1 for r in pair_records if r["success_rule_id"] == rule
                        ),
                        "gate_pass_count": sum(
                            1
                            for r in pair_records
                            if r["success_rule_id"] == rule
                            and r["gate_pass_recomputed"]
                        ),
                        "label_match_count": sum(
                            1
                            for r in pair_records
                            if r["success_rule_id"] == rule
                            and r["label_match_recomputed"]
                        ),
                    },
                )
                for rule in sorted({r["success_rule_id"] for r in pair_records})
            )
        ),
        "groups": computed_groups,
        "pair_outcomes": outcomes,
        "gate_pass_but_label_mismatch": {
            "pair_ids": sorted(
                r["pair_id"]
                for r in pair_records
                if r["gate_pass_recomputed"] and not r["label_match_recomputed"]
            ),
            "explanation": (
                "multiposition_positive_support passes when selected sites include at least "
                "one SUPPORTED call and remaining disagreement is recorded as "
                "UNKNOWN_AMBIGUOUS_LIGAND_POSITION; this gate pass is not exact label "
                "agreement with the pre-registered expected label."
            ),
            "affected_pairs": [
                {
                    "pair_id": r["pair_id"],
                    "group": r["group"],
                    "success_rule_id": r["success_rule_id"],
                    "expected_primary_call": r["expected_primary_call"],
                    "observed_primary_label": r["observed_primary_label_recomputed"],
                    "position_call_counts": r["position_call_counts"],
                }
                for r in pair_records
                if r["gate_pass_recomputed"] and not r["label_match_recomputed"]
            ],
        },
        "failure_breakdown": {
            "gate_fail_pair_ids": sorted(
                r["pair_id"] for r in pair_records if not r["gate_pass_recomputed"]
            ),
            "label_mismatch_pair_ids": sorted(
                r["pair_id"] for r in pair_records if not r["label_match_recomputed"]
            ),
            "strict_joint_failure_pair_ids": sorted(
                r["pair_id"] for r in pair_records if not r["strict_joint_success"]
            ),
        },
        "preserved_baseline": baseline,
        "baseline_note": (
            "Prior old31 27/31 gate pass, prior17 17 roster/16 unique structural pairs "
            "(ambiguity 0/2 gate pass), and M55 17 roster/13 unique structural pairs "
            "(ambiguity 2/2 on one 4LUF-4LUH pair; M55_M05/M06 gate pass with ambiguous "
            "labels) are preserved. M56 results are reported on this separate 8-pair panel "
            "and do not replace any prior denominator or failure."
        ),
    }


def build_ambiguity_independence_limits(
    pair_records: Sequence[dict[str, Any]],
    pre_reg: dict[str, Any],
    *,
    old_outputs_dir: Path = UPSTREAM_DIR,
) -> dict[str, Any]:
    ambiguous_recs = [
        r for r in pair_records if r["group"] == "ambiguous_multi_position"
    ]
    _require(len(ambiguous_recs) == 3, "M56 must have 3 ambiguous pairs")
    structural_pairs = {
        tuple(sorted((r["query_pdb"], r["reference_pdb"]))) for r in ambiguous_recs
    }
    target_groups = {r["target_group_id"] for r in ambiguous_recs}
    _require(len(structural_pairs) == 3, "M56 ambiguity does not have 3 independent structural pairs")
    _require(len(target_groups) == 3, "M56 ambiguity does not have 3 independent target groups")

    prior17_rows = read_tsv(PRIOR17_PAIR_RESULTS_TSV)[1]
    old13_rows = read_tsv(OLD13_TSV)[1]
    new9_rows = read_tsv(NEW9_TSV)[1]
    fresh9_rows = read_tsv(FRESH9_TSV)[1]
    m55_rows = read_tsv(M55_PAIR_RESULTS_TSV)[1]
    old31_rows = old13_rows + new9_rows + fresh9_rows
    _require(len(old31_rows) == 31, "old31 combined row count must be 31")
    prior17_amb = [
        r
        for r in prior17_rows
        if str(r.get("expected_primary_call", "")).startswith("UNKNOWN")
    ]
    m55_amb = [
        r
        for r in m55_rows
        if str(r.get("expected_primary_call", "")).startswith("UNKNOWN")
    ]
    old31_failed = [
        r["pair_id"]
        for r in old31_rows
        if not _prior_gate_bool(r, f"old31 {r['pair_id']}")
    ]
    prior17_gate = sum(
        1 for r in prior17_rows if _prior_gate_bool(r, f"prior17 {r['pair_id']}")
    )
    m55_gate = sum(
        1 for r in m55_rows if _prior_gate_bool(r, f"M55 {r['pair_id']}")
    )
    m55_amb_pair_set = sorted(
        {tuple(sorted((r["query_pdb"], r["reference_pdb"]))) for r in m55_amb}
    )
    prior17_amb_pair_set = sorted(
        {tuple(sorted((r["query_pdb"], r["reference_pdb"]))) for r in prior17_amb}
    )

    resolved = []
    for rec in ambiguous_recs:
        observed = rec["observed_primary_label_recomputed"]
        resolved.append(
            {
                "pair_id": rec["pair_id"],
                "query_pdb": rec["query_pdb"],
                "reference_pdb": rec["reference_pdb"],
                "query_target_ligand_ccd": rec["query_target_ligand_ccd"],
                "reference_target_ligand_ccd": rec["reference_target_ligand_ccd"],
                "target_group_id": rec["target_group_id"],
                "expected_primary_call": rec["expected_primary_call"],
                "observed_primary_label_recomputed": observed,
                "abstained_as_expected": observed == rec["expected_primary_call"],
                "gate_pass_recomputed": rec["gate_pass_recomputed"],
                "label_match_recomputed": rec["label_match_recomputed"],
                "position_call_counts": rec["position_call_counts"],
                "failure_or_abstention_class": rec["failure_or_abstention_class"],
            }
        )
    outcome = {
        "schema_id": AUDIT_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "m56_ambiguity_group": {
            "pair_count": len(ambiguous_recs),
            "pair_ids": sorted(r["pair_id"] for r in ambiguous_recs),
            "unique_structural_pair_count": len(structural_pairs),
            "structural_pairs": ["--".join(x) for x in sorted(structural_pairs)],
            "unique_target_group_count": len(target_groups),
            "target_group_ids": sorted(target_groups),
            "pair_results": sorted(resolved, key=lambda r: r["pair_id"]),
            "gate_pass_count": sum(1 for r in ambiguous_recs if r["gate_pass_recomputed"]),
            "label_match_count": sum(1 for r in ambiguous_recs if r["label_match_recomputed"]),
            "abstention_matches_expected_count": sum(
                1
                for r in ambiguous_recs
                if r["observed_primary_label_recomputed"] == r["expected_primary_call"]
            ),
            "note": (
                "All 3 ambiguous multi-position pairs use distinct unordered structural pairs "
                "and distinct target groups; unlike M55 they are not ligand variants on one "
                "shared structural pair. They remain pre-registered abstention controls and "
                "do not replace the prior 0/2 or M55 17 results."
            ),
        },
        "baseline_separation": {
            "old31": {
                "n_pairs": len(old31_rows),
                "gate_pass_count": len(old31_rows) - len(old31_failed),
                "gate_pass_denominator": len(old31_rows),
                "gate_failed_pair_ids": old31_failed,
            },
            "prior17": {
                "n_pairs": len(prior17_rows),
                "unique_structural_pair_count": len(
                    {
                        tuple(sorted((r["query_pdb"], r["reference_pdb"])))
                        for r in prior17_rows
                    }
                ),
                "gate_pass_count": prior17_gate,
                "ambiguity_pair_count": len(prior17_amb),
                "ambiguity_pair_ids": sorted(r["pair_id"] for r in prior17_amb),
                "ambiguity_unique_structural_pairs": [
                    "--".join(x) for x in prior17_amb_pair_set
                ],
                "ambiguity_gate_pass_count": sum(
                    1
                    for r in prior17_amb
                    if _prior_gate_bool(r, f"prior17 ambiguity {r['pair_id']}")
                ),
                "ambiguity_label_match_count": sum(
                    1
                    for r in prior17_amb
                    if str(r.get("observed_primary_label", "")).startswith("UNKNOWN")
                ),
            },
            "m55": {
                "n_pairs": len(m55_rows),
                "unique_structural_pair_count": len(
                    {
                        tuple(sorted((r["query_pdb"], r["reference_pdb"])))
                        for r in m55_rows
                    }
                ),
                "gate_pass_count": m55_gate,
                "ambiguity_pair_count": len(m55_amb),
                "ambiguity_pair_ids": sorted(r["pair_id"] for r in m55_amb),
                "ambiguity_unique_structural_pairs": [
                    "--".join(x) for x in m55_amb_pair_set
                ],
                "ambiguity_gate_pass_count": sum(
                    1
                    for r in m55_amb
                    if _prior_gate_bool(r, f"M55 ambiguity {r['pair_id']}")
                ),
                "ambiguity_label_match_count": sum(
                    1
                    for r in m55_amb
                    if str(r.get("observed_primary_label", "")).startswith("UNKNOWN")
                ),
                "m55_m05_m06_gate_pass": {
                    r["pair_id"]: _prior_gate_bool(r, f"M55 {r['pair_id']}")
                    for r in m55_rows
                    if r["pair_id"] in {"M55_M05", "M55_M06"}
                },
                "m55_u01_n03_failed": {
                    r["pair_id"]: not _prior_gate_bool(r, f"M55 {r['pair_id']}")
                    for r in m55_rows
                    if r["pair_id"] in {"M55_U01", "M55_N03"}
                },
                "note": (
                    "M55_M05 and M55_M06 remain gate passes with ambiguous observed labels; "
                    "M55_U01 and M55_N03 remain gate failures; M55 ambiguity 2/2 remains on "
                    "the single structural pair 4LUF--4LUH."
                ),
            },
        },
        "alternative_input_limitations": _alternative_input_limitations(pre_reg),
        "required_additional_evidence_before_generalization": [
            "New independent ambiguity pairs across further structural pairs and target "
            "groups, pre-registered before evaluation; M56's 3 pairs do not replace prior 0/2.",
            "Separate evaluation of true alternative control inputs (not ZNC, which is an "
            "organic ligand in this panel) with retained digests and counterexamples.",
            "MMseqs2 alignment regression evidence where alignment input changes; none is "
            "provided by this M56 evidence audit.",
            "External re-verification of the prior metadata/ligand/literature corpus in an "
            "environment where those caches are available.",
        ],
        "boundary_statement": (
            "M56 results establish a separate independent panel result, not replacement of "
            "prior denominators or failure counts. No claim of exhaustive structural-space "
            "coverage, alternative-control-input audit completion, or MMseqs2 regression "
            "is made."
        ),
    }
    return outcome


def _position_trace_row(rec: dict[str, Any]) -> dict[str, Any]:
    row = rec["source_row"]
    return {
        "pair_id": rec["pair_id"],
        "pair_position_id": rec["pair_position_id"],
        "query_site_key": rec["query_site_key"],
        "reference_site_key": rec["reference_site_key"],
        "query_chain": row["query_chain"],
        "reference_chain": row["reference_chain"],
        "query_contact_count": int(row["query_contact_count"]),
        "reference_contact_count": int(row["reference_contact_count"]),
        "query_contact_residues": row["query_contact_residues"],
        "reference_contact_residues": row["reference_contact_residues"],
        "n_both_contact": rec["n_both_contact"],
        "primary_pocket_overlap": rec["overlap"],
        "overlap_scope_note": (
            "primary_pocket_overlap is the frozen M56/CIF pocket overlap value used by "
            "the classification thresholds; legacy_pocket_overlap is retained separately "
            "and is not substituted for the primary metric."
        ),
        "legacy_pocket_overlap": row.get("legacy_pocket_overlap", ""),
        "n_resolved_ca_pairs": rec["n_resolved_ca_pairs"],
        "alignment_fraction_resolved": rec["alignment_fraction_resolved"],
        "ca_rmsd_angstrom": rec["ca_rmsd_angstrom"],
        "fraction_ca_within_5A": rec["fraction_ca_within_5A"],
        "domain_structurally_supported_recomputed": rec["recomputed_domain_supported"],
        "domain_checks": rec["domain_checks"],
        "failed_domain_checks": rec["failed_domain_checks"],
        "primary_call_recomputed": rec["recomputed_call"],
        "stored_primary_call": row["primary_call"],
        "position_status": row["position_status"],
        "position_reason": row["position_reason"],
        "chain_pairing_ambiguous": _parse_bool_text(
            row["chain_pairing_ambiguous"], f"{rec['pair_position_id']} chain_pairing_ambiguous"
        ),
        "unresolved_reason": row["unresolved_reason"],
    }


def build_focus_position_trace(
    pair_records: Sequence[dict[str, Any]],
    position_records: Sequence[dict[str, Any]],
    *,
    focus_pairs: Sequence[str] = EXPECTED_FOCUS_PAIRS,
) -> dict[str, Any]:
    pair_by_id = {r["pair_id"]: r for r in pair_records}
    _require(
        sorted(pair_by_id) == sorted(EXPECTED_PAIR_IDS),
        "focus trace requires exactly the 8 M56 pair records",
    )
    _require(
        tuple(focus_pairs) == EXPECTED_FOCUS_PAIRS,
        "focus pairs must be the frozen order P01, P02, A02, N01",
    )
    trace_pairs: list[dict[str, Any]] = []
    for pid in focus_pairs:
        rec = pair_by_id[pid]
        positions = sorted(
            [p for p in position_records if p["pair_id"] == pid],
            key=lambda p: _natural_position_key(p["pair_position_id"]),
        )
        counts = rec["position_call_counts"]
        trace_pairs.append(
            {
                **_pair_outcome_row(rec),
                "decision_evidence_summary": rec["decision_evidence_summary"],
                "selected_site_calls_recomputed": list(rec["selected_site_calls_recomputed"]),
                "positions": [_position_trace_row(p) for p in positions],
                "expected_observed_explanation": (
                    f"expected={rec['expected_primary_call']}; "
                    f"observed={rec['observed_primary_label_recomputed']}; "
                    f"gate={rec['gate_pass_recomputed']}; "
                    f"label_match={rec['label_match_recomputed']}; "
                    f"counts={json.dumps(counts, sort_keys=True)}"
                ),
            }
        )
    focus_ids = set(focus_pairs)
    all_other = [
        _pair_outcome_row(r)
        for r in pair_records
        if r["pair_id"] not in focus_ids
    ]
    return {
        "schema_id": AUDIT_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "audit_id": AUDIT_ID,
        "focus_pair_ids": list(focus_pairs),
        "focus_definition": (
            "P01/P02: multiposition positive gate passes with observed label INDETERMINATE/"
            "UNKNOWN ambiguity; A02: ambiguous-group gate failure with all positions "
            "SUPPORTED; N01: domain-matched negative gate failure with PARTIAL overlap."
        ),
        "focus_pair_count": len(focus_pairs),
        "focus_position_count": sum(len(p["positions"]) for p in trace_pairs),
        "focus_pairs": trace_pairs,
        "remaining_pairs": all_other,
        "remaining_position_count": sum(
            int(p["position_count"]) for p in all_other
        ),
        "total_pair_count": len(pair_records),
        "total_position_count": len(position_records),
    }


def run_tamper_counterexamples(
    pre_reg: dict[str, Any],
    pair_rows: Sequence[dict[str, str]],
    position_rows: Sequence[dict[str, str]],
    ledger_rows: Sequence[dict[str, str]],
    group_rows: Sequence[dict[str, str]],
) -> dict[str, Any]:
    _require(
        len(pair_rows) == 8 and len(position_rows) == 88 and len(ledger_rows) == 88,
        "tamper counterexamples require 8 pairs / 88 positions / 88 ledger rows",
    )

    def _execute(
        case_name: str,
        description: str,
        mutation: Any,
        expected_keyword: str,
    ) -> dict[str, Any]:
        pairs = copy.deepcopy(list(pair_rows))
        positions = copy.deepcopy(list(position_rows))
        ledger = copy.deepcopy(list(ledger_rows))
        groups = copy.deepcopy(list(group_rows))
        mutated_scope = mutation(pairs, positions, ledger, groups)
        try:
            recompute_and_validate(
                pre_reg, pairs, positions, ledger, groups
            )
        except ValueError as exc:
            message = str(exc)
            detected = expected_keyword.lower() in message.lower()
            return {
                "case": case_name,
                "description": description,
                "mutation_scope": mutated_scope,
                "expected_error_keyword": expected_keyword,
                "detected": detected,
                "observed_error": message[:500],
            }
        return {
            "case": case_name,
            "description": description,
            "mutation_scope": mutated_scope,
            "expected_error_keyword": expected_keyword,
            "detected": False,
            "observed_error": "NO_EXCEPTION_RAISED",
        }

    def _find(rows: list[dict[str, str]], key: str, value: str) -> dict[str, str]:
        for row in rows:
            if row.get(key) == value:
                return row
        raise ValueError(f"tamper setup could not find {key}={value}")

    def _ledger_keyed_by_position(pid: str) -> str:
        first = sorted(
            [r for r in position_rows if r["pair_id"] == pid],
            key=lambda r: _natural_position_key(r["pair_position_id"]),
        )[0]
        return first["pair_position_id"]

    def mutation_omit_pair(p, pos, led, grp):
        del p[next(i for i, r in enumerate(p) if r["pair_id"] == "M56_P01")]
        return "recomputed_pair_results copy: delete M56_P01 row"

    def mutation_duplicate_pair(p, pos, led, grp):
        row = _find(p, "pair_id", "M56_P01")
        p.append(copy.deepcopy(row))
        return "recomputed_pair_results copy: duplicate M56_P01 row"

    def mutation_omit_position(p, pos, led, grp):
        ppid = _ledger_keyed_by_position("M56_P01")
        del pos[next(i for i, r in enumerate(pos) if r["pair_position_id"] == ppid)]
        return f"recomputed_position_ledger copy: delete {ppid}"

    def mutation_duplicate_position(p, pos, led, grp):
        ppid = _ledger_keyed_by_position("M56_P01")
        pos.append(copy.deepcopy(_find(pos, "pair_position_id", ppid)))
        return f"recomputed_position_ledger copy: duplicate {ppid}"

    def mutation_omit_ledger(p, pos, led, grp):
        ppid = _ledger_keyed_by_position("M56_P01")
        del led[next(i for i, r in enumerate(led) if r["pair_position_id"] == ppid)]
        return f"recomputed_position_ledger copy: delete ledger row {ppid}"

    def mutation_duplicate_ledger(p, pos, led, grp):
        ppid = _ledger_keyed_by_position("M56_P01")
        led.append(copy.deepcopy(_find(led, "pair_position_id", ppid)))
        return f"recomputed_position_ledger copy: duplicate ledger row {ppid}"

    def mutation_p01_rewrite_supported(p, pos, led, grp):
        p_row = _find(p, "pair_id", "M56_P01")
        p_positions = sorted(
            [r for r in pos if r["pair_id"] == "M56_P01"],
            key=lambda r: _natural_position_key(r["pair_position_id"]),
        )
        p_ledger = sorted(
            [r for r in led if r["pair_id"] == "M56_P01"],
            key=lambda r: _natural_position_key(r["pair_position_id"]),
        )
        for row in p_positions:
            for key in ("primary_call", "position_primary_call", "position_observed_call"):
                row[key] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        p_row["selected_site_calls"] = json.dumps(
            ["SUPPORTED_DOMAIN_POCKET_OVERLAP"] * len(p_positions)
        )
        p_row["observed_status"] = "OK_MULTI_POSITION_STABLE"
        p_row["observed_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        p_row["observed_primary_label"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        for row in p_ledger:
            row["primary_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            row["position_primary_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            row["position_observed_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            row["pair_observed_label"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            row["pair_label_match"] = "True"
        return (
            "rewrite all M56_P01 positions as SUPPORTED plus pair/ledger consensus as "
            "stable SUPPORTED (conceal abstention)"
        )

    def mutation_p01_ledger_label_match_only(p, pos, led, grp):
        rows = [r for r in led if r["pair_id"] == "M56_P01"]
        for row in rows:
            row["pair_label_match"] = "True"
        return "recomputed_position_ledger P01 rows: pair_label_match false -> true"

    def mutation_a02_gate_flip(p, pos, led, grp):
        _find(p, "pair_id", "M56_A02")["gate_pass"] = "True"
        for row in led:
            if row["pair_id"] == "M56_A02":
                row["gate_pass"] = "True"
        for row in pos:
            if row["pair_id"] == "M56_A02":
                row["gate_pass"] = "True"
        return "recomputed pair/position/ledger A02 gate_pass false -> true"

    def mutation_p01_domain_flag_flip(p, pos, led, grp):
        candidates = [
            r
            for r in pos
            if r["pair_id"] == "M56_P01"
            and r.get("domain_structurally_supported", "").lower() == "false"
        ]
        target = sorted(
            candidates, key=lambda r: _natural_position_key(r["pair_position_id"])
        )[0]
        target["domain_structurally_supported"] = "True"
        return (
            f"recomputed_position_ledger {target['pair_position_id']}: "
            "domain_structurally_supported false -> true"
        )

    def mutation_n01_overlap_band(p, pos, led, grp):
        target = sorted(
            [r for r in pos if r["pair_id"] == "M56_N01"],
            key=lambda r: _natural_position_key(r["pair_position_id"]),
        )[0]
        target["primary_pocket_overlap"] = "0.190000"
        return (
            f"recomputed_position_ledger {target['pair_position_id']}: "
            "primary_pocket_overlap -> 0.19 while call left PARTIAL"
        )

    def mutation_p01_contact_count(p, pos, led, grp):
        target = sorted(
            [r for r in pos if r["pair_id"] == "M56_P01"],
            key=lambda r: _natural_position_key(r["pair_position_id"]),
        )[0]
        tokens = [x for x in target["query_contact_residues"].split(";") if x]
        target["query_contact_residues"] = ";".join(tokens[:-1])
        return (
            f"recomputed_position_ledger {target['pair_position_id']}: "
            "drop one query contact residue while leaving count/text count inconsistent"
        )

    def mutation_a03_chain_field_flip(p, pos, led, grp):
        target = sorted(
            [r for r in pos if r["pair_id"] == "M56_A03"],
            key=lambda r: _natural_position_key(r["pair_position_id"]),
        )[0]
        target["reference_chain"] = ""
        return (
            f"recomputed_position_ledger {target['pair_position_id']}: "
            "reference_chain -> empty string"
        )

    cases = [
        _execute(
            "omit_pair_row",
            "Deleting one pair row from the recomputed pair ledger.",
            mutation_omit_pair,
            "missing pair row",
        ),
        _execute(
            "duplicate_pair_row",
            "Duplicating one pair row in the recomputed pair ledger.",
            mutation_duplicate_pair,
            "duplicate pair row",
        ),
        _execute(
            "omit_position_row",
            "Deleting one of the 88 position rows.",
            mutation_omit_position,
            "missing selected site combination",
        ),
        _execute(
            "duplicate_position_row",
            "Duplicating one of the 88 position rows.",
            mutation_duplicate_position,
            "duplicate position row",
        ),
        _execute(
            "omit_ledger_row",
            "Deleting one position row from the materialized all-position ledger.",
            mutation_omit_ledger,
            "missing ledger row",
        ),
        _execute(
            "duplicate_ledger_row",
            "Duplicating one position row in the materialized all-position ledger.",
            mutation_duplicate_ledger,
            "duplicate ledger row",
        ),
        _execute(
            "p01_abstention_rewritten_as_supported",
            "Rewriting P01 supported/indeterminate site calls, pair consensus, and "
            "ledger labels as unanimous SUPPORTED to conceal the abstention.",
            mutation_p01_rewrite_supported,
            "classification mismatch",
        ),
        _execute(
            "p01_ledger_label_match_flipped",
            "Marking P01 pair_label_match true in the ledger while pair label is not "
            "exact-matched.",
            mutation_p01_ledger_label_match_only,
            "pair_label_match mismatch",
        ),
        _execute(
            "a02_gate_pass_flipped",
            "Setting A02 gate_pass true in pair, position, and ledger rows.",
            mutation_a02_gate_flip,
            "gate_pass mismatch",
        ),
        _execute(
            "p01_domain_flag_flipped",
            "Flipping P01 recomputed domain_structurally_supported from false to true.",
            mutation_p01_domain_flag_flip,
            "domain_structurally_supported mismatch",
        ),
        _execute(
            "n01_overlap_band_mutated",
            "Changing N01 primary_pocket_overlap to 0.19 while preserving its PARTIAL call.",
            mutation_n01_overlap_band,
            "classification mismatch",
        ),
        _execute(
            "p01_contact_residue_dropped",
            "Dropping one query contact residue string from a P01 position row.",
            mutation_p01_contact_count,
            "contact residue",
        ),
        _execute(
            "a03_reference_chain_emptied",
            "Emptying reference_chain in an A03 position row.",
            mutation_a03_chain_field_flip,
            "reference_chain",
        ),
    ]
    return {
        "schema_id": "betelgeuze.step11_stage2_5_7_w2_tamper_counterexamples/1.0.0",
        "panel_id": PANEL_ID,
        "audit_id": AUDIT_ID,
        "case_count": len(cases),
        "detected_count": sum(1 for c in cases if c["detected"]),
        "all_detected": all(c["detected"] for c in cases),
        "status": "ALL_TAMPER_COUNTEREXAMPLES_REJECTED",
        "evidence_integrity_note": (
            "Each case mutates only an in-memory deep copy of recomputed rows after "
            "loading frozen upstream evidence; frozen upstream files are never written."
        ),
        "cases": cases,
    }


PAIR_RESULT_COLUMNS = (
    "pair_id",
    "group",
    "structural_pair_id",
    "target_group_id",
    "target_uniprot_accessions",
    "query_pdb",
    "reference_pdb",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "expected_primary_call",
    "success_rule_id",
    "observed_status",
    "observed_call",
    "observed_primary_label",
    "gate_pass",
    "label_match",
    "gate_pass_and_label_match",
    "gate_minus_label",
    "failure_or_abstention_class",
    "outcome_category",
    "position_count",
    "supported_position_count",
    "partial_position_count",
    "indeterminate_position_count",
    "aligned_no_pocket_position_count",
    "no_domain_hit_position_count",
    "selected_site_calls",
    "gate_rule_evaluation",
)
POSITION_AUDIT_EXTRA_COLUMNS = (
    "recomputed_call",
    "recomputed_domain_structurally_supported",
    "frozen_matches_recomputed",
    "failed_domain_checks",
)
SUMMARY_FILE = "audit_summary.json"
PAIR_FILE = "recomputed_pair_results.tsv"
POSITION_FILE = "recomputed_position_ledger.tsv"
FOCUS_FILE = "focus_position_trace.json"
STRICT_FILE = "strict_metric_summary.json"
AMBIGUITY_FILE = "ambiguity_independence_limits.json"
PRIOR_FILE = "prior_reuse_cross_audit.json"
LOCAL_SOURCE_FILE = "local_source_recheck.json"
TAMPER_FILE = "tamper_counterexamples.json"
REPORT_FILE = "REPORT.ko.md"
MANIFEST_FILE = "sha256_manifest.json"
AUDIT_OUTPUT_FILENAMES = (
    SUMMARY_FILE,
    PAIR_FILE,
    POSITION_FILE,
    FOCUS_FILE,
    STRICT_FILE,
    AMBIGUITY_FILE,
    PRIOR_FILE,
    LOCAL_SOURCE_FILE,
    TAMPER_FILE,
    REPORT_FILE,
)
EVIDENCE_RELATIVE_DIR = "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2"


def _tsv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (dict, list, tuple)):
        return _json_compact(value)
    return str(value)


def _tsv_text(columns: Sequence[str], rows: Iterable[dict[str, Any]]) -> str:
    lines = ["\t".join(columns)]
    for row in rows:
        lines.append("\t".join(_tsv_cell(row.get(column)) for column in columns))
    return "\n".join(lines) + "\n"


def _recomputed_pair_rows(pair_records: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for rec in pair_records:
        row = _pair_outcome_row(rec)
        row["target_uniprot_accessions"] = ";".join(rec["target_uniprot_accessions"])
        row["selected_site_calls"] = list(rec["selected_site_calls_recomputed"])
        row["gate_rule_evaluation"] = rec["gate_rule_evaluation"]
        rows.append(row)
    return rows


def _recomputed_position_rows(
    position_records: Sequence[dict[str, Any]],
    position_fields: Sequence[str],
) -> tuple[list[str], list[dict[str, Any]]]:
    columns = list(position_fields) + [
        column
        for column in POSITION_AUDIT_EXTRA_COLUMNS
        if column not in position_fields
    ]
    rows: list[dict[str, Any]] = []
    for rec in position_records:
        row: dict[str, Any] = dict(rec["source_row"])
        row["recomputed_call"] = rec["recomputed_call"]
        row["recomputed_domain_structurally_supported"] = rec[
            "recomputed_domain_supported"
        ]
        row["frozen_matches_recomputed"] = True
        row["failed_domain_checks"] = list(rec["failed_domain_checks"])
        rows.append(row)
    return columns, rows


def _md_cell(value: Any) -> str:
    text = _tsv_cell(value)
    return text.replace("|", "\\|").replace("\n", "<br>")


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(_md_cell(x) for x in row) + " |")
    return "\n".join(lines)


def _format_float(value: Any, digits: int = 4) -> str:
    if value is None or value == "":
        return "NA"
    return f"{float(value):.{digits}f}"


def _build_local_source_recheck(
    pre_reg: dict[str, Any],
    *,
    reference_fasta: Path = PRIOR_REFERENCE_FASTA_DEFAULT,
    uniprot_cache: Path = PRIOR_UNIPROT_CACHE_DEFAULT,
    root: Path = ROOT,
) -> dict[str, Any]:
    frozen_summary = verify_frozen_inputs(pre_reg, root=root)
    live = build_prior_reuse_audit(
        pre_reg,
        reference_fasta=reference_fasta,
        uniprot_cache=uniprot_cache,
        include_live=True,
    )["live_optional_checks"]
    return {
        "schema_id": "betelgeuze.step11_stage2_5_7_w2_local_source_recheck/1.0.0",
        "panel_id": PANEL_ID,
        "audit_id": AUDIT_ID,
        "scope_note": (
            "Optional local re-verification of committed frozen inputs plus external "
            "reference FASTA and prior UniProt cache when available. Core verdicts in "
            "this audit do not depend on availability of the external sources."
        ),
        "frozen_inputs": frozen_summary,
        "live_optional_checks": live,
    }


def _preserved_upstream_outcome_summary(
    recompute: dict[str, Any],
) -> dict[str, Any]:
    pair_records = recompute["pair_records"]
    gate_pass = sum(1 for rec in pair_records if rec["gate_pass_recomputed"])
    label_match = sum(1 for rec in pair_records if rec["label_match_recomputed"])
    gate_failed = sorted(
        rec["pair_id"] for rec in pair_records if not rec["gate_pass_recomputed"]
    )
    label_mismatch = sorted(
        rec["pair_id"] for rec in pair_records if not rec["label_match_recomputed"]
    )
    summary = {
        "gate_pass_count": gate_pass,
        "gate_pass_denominator": len(pair_records),
        "gate_failed_pair_ids": gate_failed,
        "label_match_count": label_match,
        "label_match_denominator": len(pair_records),
        "label_mismatch_pair_ids": label_mismatch,
    }
    _require(
        summary == EXPECTED_UPSTREAM_FROZEN_OUTCOMES,
        "recomputed upstream frozen outcomes differ from pinned M56 outcome summary",
    )
    return summary


def _focus_summary(focus: dict[str, Any]) -> dict[str, Any]:
    pairs = []
    for item in focus["focus_pairs"]:
        pairs.append(
            {
                "pair_id": item["pair_id"],
                "group": item["group"],
                "query_pdb": item["query_pdb"],
                "reference_pdb": item["reference_pdb"],
                "expected_primary_call": item["expected_primary_call"],
                "observed_primary_label": item["observed_primary_label"],
                "gate_pass": item["gate_pass"],
                "label_match": item["label_match"],
                "position_call_counts": item["position_call_counts"],
                "failure_or_abstention_class": item["failure_or_abstention_class"],
                "outcome_category": item["outcome_category"],
                "position_row_count": len(item["positions"]),
            }
        )
    return {
        "focus_pair_ids": list(focus["focus_pair_ids"]),
        "focus_pair_count": focus["focus_pair_count"],
        "focus_position_count": focus["focus_position_count"],
        "remaining_pair_count": len(focus["remaining_pairs"]),
        "remaining_position_count": focus["remaining_position_count"],
        "pairs": pairs,
        "focus_definition": focus["focus_definition"],
    }


def _render_report(
    pre_reg: dict[str, Any],
    bundle: dict[str, Any],
    recompute: dict[str, Any],
    strict: dict[str, Any],
    ambiguity: dict[str, Any],
    focus: dict[str, Any],
    prior_core: dict[str, Any],
    frozen_summary: dict[str, Any],
    tamper: dict[str, Any],
    local_recheck: dict[str, Any] | None = None,
) -> str:
    manifest_info = bundle["manifest_info"]
    headline = strict["headline"]
    lines: list[str] = []
    lines.append("# Stage 2.5.7 W2 · M56 원장·판정 규칙·라벨 전수 감사")
    lines.append("")
    lines.append(
        f"- 패널 ID: `{PANEL_ID}` / 감사 ID: `{AUDIT_ID}`"
    )
    lines.append(f"- 동결 upstream 제출 커밋: `{UPSTREAM_SUBMISSION_COMMIT}`")
    lines.append(f"- 동결 사전등록 커밋: `{UPSTREAM_PREREGISTRATION_COMMIT}`")
    lines.append(
        f"- upstream `pre_registration.json` SHA-256: "
        f"`{manifest_info['pre_registration_sha256']}`"
    )
    lines.append(
        f"- upstream `sha256_manifest.json` SHA-256: "
        f"`{manifest_info['manifest_sha256']}`"
    )
    lines.append(
        "- 감사 범위: 입력 파일은 읽기 전용이며, 동결된 8쌍/88위치 원장과 판정·게이트·"
        "라벨 일치 지표를 재계산하고 변조 반례·이전 자료 재사용·감사 한계를 기록한다."
    )
    lines.append("")
    lines.append("## 1. 핵심 결과")
    lines.append("")
    lines.append(
        "- **8/8쌍 · 88/88위치 재검산 일치**: `recompute_and_validate`가 8쌍, 88위치, "
        "88개 전체 원장 행, 5개 그룹 행을 동결 TSV와 일치시켰다."
    )
    lines.append(
        f"- **동결 입력 무결성**: 커밋된 동결 입력 {frozen_summary['committed_verified_count']}/"
        f"{frozen_summary['committed_input_count']} 검증; 외부 이전 참조 FASTA는 "
        f"`deferred_external_roles={frozen_summary['deferred_external_roles']}`로 분리했다."
    )
    lines.append(
        f"- **동결 결과 보존**: M56 보고 기준 게이트 통과 "
        f"{EXPECTED_UPSTREAM_FROZEN_OUTCOMES['gate_pass_count']}/8, 라벨 일치 "
        f"{EXPECTED_UPSTREAM_FROZEN_OUTCOMES['label_match_count']}/8을 변경하지 않았다."
    )
    lines.append(
        f"- **엄격 지표 동시 보고**: 게이트 통과 {headline['gate_rule_pass_count']}/8 "
        f"({headline['gate_rule_pass_rate']:.3f}), 라벨 일치 "
        f"{headline['label_match_count']}/8 ({headline['label_match_rate']:.3f}), "
        f"게이트 통과∩라벨 일치 {headline['gate_pass_and_label_match_count']}/8 "
        f"({headline['gate_pass_and_label_match_rate']:.3f})."
    )
    lines.append(
        f"- **변조 반례**: {tamper['detected_count']}/{tamper['case_count']} 탐지 "
        f"(`{tamper['status']}`)."
    )
    lines.append("")
    lines.append("## 2. 8쌍 재검산 결과")
    lines.append("")
    pair_table = []
    for row in strict["pair_outcomes"]:
        pair_table.append(
            [
                row["pair_id"],
                row["group"],
                f"{row['query_pdb']}--{row['reference_pdb']}",
                row["expected_primary_call"],
                row["observed_primary_label"],
                row["gate_pass"],
                row["label_match"],
                row["gate_pass_and_label_match"],
                row["failure_or_abstention_class"],
                row["outcome_category"],
            ]
        )
    lines.append(
        _md_table(
            [
                "pair",
                "group",
                "PDB pair",
                "expected",
                "observed",
                "gate",
                "label",
                "joint",
                "failure/abstention",
                "outcome",
            ],
            pair_table,
        )
    )
    lines.append("")
    lines.append(
        "게이트 통과와 라벨 일치는 서로 다른 지표다. `multiposition_positive_support` "
        "규칙은 위치 다수결이 SUPPORTED와 UNKNOWN으로 갈릴 때 게이트를 통과시키지만, "
        "사전등록 기대 라벨은 SUPPORTED이므로 P01·P02는 게이트 통과·라벨 불일치로 "
        "남는다. 이 감사는 어떤 라벨이나 임계값도 변경하지 않는다."
    )
    lines.append("")
    lines.append("## 3. 엄격 지표와 그룹별 집계")
    lines.append("")
    group_rows = []
    for group in strict["groups"]:
        group_rows.append(
            [
                group["group"],
                group["n_pairs"],
                f"{group['gate_pass_count']}/{group['gate_pass_denominator']}",
                f"{group['label_match_count']}/{group['label_agreement_denominator']}",
                f"{group['gate_pass_and_label_match_count']}/{group['n_pairs']}",
                ";".join(group["gate_pass_but_label_mismatch_pair_ids"]),
                ";".join(group["failed_pair_ids"]),
                ";".join(group["label_mismatch_pair_ids"]),
            ]
        )
    lines.append(
        _md_table(
            [
                "group",
                "pairs",
                "gate pass",
                "label match",
                "joint",
                "gate_pass & !label",
                "gate fail",
                "label mismatch",
            ],
            group_rows,
        )
    )
    lines.append("")
    lines.append(
        "위치 수준 라벨은 동결 규칙으로 분류했으며 `primary_pocket_overlap`을 사용했다. "
        "`legacy_pocket_overlap`은 별도 보존 필드로만 남긴다."
    )
    lines.append("")
    lines.append("## 4. P01·P02·A02·N01 위치별 근거 추적")
    lines.append("")
    lines.append(
        "집중 4쌍(34위치)의 각 위치에 대해 접촉 잔기 수, 겹침, 정렬 잔기 비율, CA RMSD, "
        "5 Å 이내 비율, domain 지원 여부와 분류를 원장에서 추적했다. 아래 값은 동결 "
        "근거 컬럼과 재계산 분류가 일치함을 확인한 요약이다."
    )
    lines.append("")
    focus_rows = []
    for pair in focus["focus_pairs"]:
        counts = pair["position_call_counts"]
        focus_rows.append(
            [
                pair["pair_id"],
                pair["expected_primary_call"],
                pair["observed_primary_label"],
                pair["gate_pass"],
                pair["label_match"],
                ";".join(f"{key}={value}" for key, value in sorted(counts.items())),
            ]
        )
    lines.append(
        _md_table(
            ["pair", "expected", "observed", "gate", "label", "position calls"],
            focus_rows,
        )
    )
    lines.append("")
    for pair in focus["focus_pairs"]:
        lines.append(
            f"### {pair['pair_id']} ({pair['query_pdb']}--{pair['reference_pdb']}, "
            f"{pair['group']})"
        )
        lines.append("")
        lines.append(f"- {pair['expected_observed_explanation']}")
        lines.append(
            f"- 결정 근거: `{_json_compact(pair['decision_evidence_summary'])}`"
        )
        lines.append("")
        rows = []
        for pos in pair["positions"]:
            rows.append(
                [
                    pos["pair_position_id"],
                    pos["query_site_key"],
                    pos["reference_site_key"],
                    pos["query_contact_count"],
                    pos["reference_contact_count"],
                    pos["n_both_contact"],
                    _format_float(pos["primary_pocket_overlap"]),
                    _format_float(pos["alignment_fraction_resolved"], 3),
                    _format_float(pos["ca_rmsd_angstrom"], 3),
                    _format_float(pos["fraction_ca_within_5A"], 3),
                    pos["domain_structurally_supported_recomputed"],
                    pos["primary_call_recomputed"],
                ]
            )
        lines.append(
            _md_table(
                [
                    "position",
                    "query site",
                    "ref site",
                    "q contacts",
                    "r contacts",
                    "both",
                    "overlap",
                    "aln frac",
                    "RMSD",
                    "within5A",
                    "domain",
                    "call",
                ],
                rows,
            )
        )
        lines.append("")
    lines.append("## 5. 모호성 대조군의 독립성과 한계")
    lines.append("")
    m56_amb = ambiguity["m56_ambiguity_group"]
    prior17_amb = ambiguity["baseline_separation"]["prior17"]
    m55_amb = ambiguity["baseline_separation"]["m55"]
    lines.append(
        f"- M56 모호성 {m56_amb['pair_count']}쌍({', '.join(m56_amb['pair_ids'])})은 "
        f"서로 다른 구조쌍 {m56_amb['unique_structural_pair_count']}개와 표적군 "
        f"{m56_amb['unique_target_group_count']}개로 구성된다: "
        f"`{', '.join(m56_amb['structural_pairs'])}`."
    )
    lines.append(
        f"- 3쌍 모두 기대 라벨은 UNKNOWN 기권이다. 실제 gate pass "
        f"{m56_amb['gate_pass_count']}/3, label match "
        f"{m56_amb['label_match_count']}/3, abstention match "
        f"{m56_amb['abstention_matches_expected_count']}/3이며, "
        "M56_A02는 SUPPORTED로 기권에 실패했다."
    )
    lines.append(
        f"- 과거 prior17 모호성은 {prior17_amb['ambiguity_pair_count']}건, "
        f"게이트 통과 {prior17_amb['ambiguity_gate_pass_count']}건이고, "
        f"M55 모호성은 {m55_amb['ambiguity_pair_count']}건으로 모두 "
        f"`{', '.join(m55_amb['ambiguity_unique_structural_pairs'])}` 한 구조쌍에 "
        "집중되어 있었다."
    )
    lines.append(
        "- M56의 독립 구조쌍·표적군 3건은 새 증거이지만 과거 0/2나 M55 17건의 "
        "분모·실패를 대체하지 않는다."
    )
    alt_lim = ambiguity["alternative_input_limitations"]
    lines.append(
        f"- 대체 입력 한계: `{_json_compact(alt_lim)}`"
    )
    lines.append(f"- 경계 문장: {ambiguity['boundary_statement']}")
    lines.append("")
    lines.append("## 6. 이전 단계 조건 재사용·참조 교차감사")
    lines.append("")
    core = prior_core["core_summary"]
    ids = prior_core["id_reuse_audit"]
    ligand = prior_core["ligand_reuse_audit"]
    seq = prior_core["sequence_reuse_audit"]
    lit = prior_core["literature_reuse_audit"]
    lines.append(
        f"- ID 겹침 0: 선택 {ids['selected_panel_pdb_count']}개 PDB vs 핵심 과거 PDB "
        f"합집합 {ids['prior_pdb_union_count']}개(선언 prior17 {ids['m56_declared_prior17_panel_pdbs']}, "
        f"M55 {ids['m56_declared_m55_panel_pdbs']} 등 재구성), 선택 PDB 겹침 "
        f"`{ids['selected_vs_prior_union_pdb_overlap']}`. 별도 prior alt 고유 PDB "
        f"{ids['prior_alt_unique_pdb_count']}개(primary {ids['prior_alt_primary_pdb_count']}, "
        f"replacement {ids['prior_alt_replacement_pdb_count']}; 선언 "
        f"{ids['m56_declared_prior_alt_unique_pdbs']})와의 겹침도 0이다. 후보 풀"
        f"(선택 전)에서 과거 로컬 CIF와 겹친 "
        f"`{ids['selected_vs_prior_local_cif_inventory_overlap']}`는 선택에서 제외됐다."
    )
    lines.append(
        f"- 서열 완전 일치 0: 핵심 이전 참조 FASTA "
        f"{seq.get('m56_declared_reference_fasta_sha256', '')} "
        f"{seq.get('m56_declared_reference_fasta_sequence_count', 0)}개 서열 "
        f"대 선택 16개 사슬의 정확 일치 "
        f"{seq.get('m56_declared_prior_reference_fasta_matches', 0)}건."
    )
    lines.append(
        "- 4,775참조 FASTA의 헤더는 `seq_<sha256>`뿐이라 PDB ID·UniProt·표적군·"
        "리간드·문헌 식별키가 없으므로, 이 FASTA에서는 정확 서열 일치만 독립 "
        "재검증할 수 있다. ID·리간드·표적군·문헌 축은 별도의 이전 제어 TSV·CIF·"
        "사전등록 원장과 라이브 로컬 재계산으로 교차 확인했다."
    )
    lines.append(
        f"- 표적군·리간드: 선택 표적 CCD {len(ligand['selected_panel_target_ccds'])}개, "
        f"과거 제어 표적 리간드 합집합 {ligand['prior_panel_control_ligand_union_count']}개, "
        f"겹침 `{ligand['selected_vs_prior_control_ligand_overlap']}`. 과거 alt 리간드 "
        f"{len(ligand['m56_declared_ligand_audit'].get('prior_alt_ligand_ccds', []))}개와의 "
        "겹침도 없다. 후보 풀의 공유 보조인자 `36EO:MLI`, `7M95:CLR`은 선택 표적 "
        "리간드가 아닌 후보 수준 중첩으로 분리 기록했다."
    )
    lines.append(
        f"- 문헌 교차키: 선택 문헌 키 {lit['selected_panel_citation_identity_key_count']}개 "
        f"대 과거 문헌 키 {lit['m56_declared_prior_corpus_citation_key_count']}개, "
        "직접 겹침 0. 식별키가 있는 항목만 비교했으므로 키 없는 문헌까지 포함한 "
        "완전 서지 동일성은 주장하지 않는다."
    )
    lines.append(
        f"- 핵심 감사 플래그: `{_json_compact(core)}`; 기준선 보존: "
        f"`{_json_compact(prior_core['baseline_preservation_audit'])}`."
    )
    lines.append(
        "- 외부 참조 FASTA와 UniProt 캐시의 라이브 재검증은 별도 "
        f"`{LOCAL_SOURCE_FILE}`에 기록했다."
    )
    if local_recheck is not None:
        live = local_recheck.get("live_optional_checks", {})
        ref = live.get("reference_fasta", {})
        uni = live.get("prior_uniprot_cache", {})
        cif_meta = live.get("prior_cif_metadata_scan", {})
        if ref.get("available"):
            lines.append(
                f"- 참조 FASTA 라이브 확인: sha 일치 `{ref.get('sha256_matches_declared')}`, "
                f"서열 수 {ref.get('recomputed_sequence_count')}="
                f"{ref.get('m56_declared_sequence_count')} 일치 "
                f"`{ref.get('sequence_count_matches_m56')}`, 선택 정확 일치 "
                f"{ref.get('selected_exact_match_count')}건."
            )
        if uni.get("available"):
            lines.append(
                f"- 과거 UniProt GraphQL 캐시(674 PDB) 라이브 확인: "
                f"캐시 유래 고유 accession {uni.get('recomputed_prior_accession_count')}개 "
                f"대 M56 CIF 스캔 선언 {uni.get('m56_declared_prior_accession_count')}개"
                f"(일치 `{uni.get('accession_count_matches_m56')}`). 선택 10개 accession "
                f"겹침은 `{uni.get('selected_exact_accession_overlap_count')}`건이다. "
                "이 보조 GraphQL 캐시는 1개 적게 담고 있어 판정 근거로 사용하지 않으며, "
                "아래 CIF 직접 스캔으로 274개 accession을 독립 재계산했다."
            )
        if cif_meta.get("available"):
            rec = cif_meta.get("recomputed", {})
            dec = cif_meta.get("m56_declared", {})
            matches = cif_meta.get("recomputed_matches_m56_declared_counts", {})
            lines.append(
                f"- 과거 CIF 메타데이터 직접 재계산: 필수 {cif_meta.get('scanned_required_pdb_count')} "
                f"PDB CIF를 스캔해 UniProt accession {rec.get('prior_uniprot_accession_count')}개"
                f"(선언 {dec.get('prior_uniprot_accession_count')}개, 일치 "
                f"`{matches.get('prior_uniprot_accession_count')}`), 문헌 키 "
                f"{rec.get('prior_corpus_citation_key_count')}개"
                f"(선언 {dec.get('prior_corpus_citation_key_count')}개, 일치 "
                f"`{matches.get('prior_corpus_citation_key_count')}`; old31/prior17/m55 "
                f"{rec.get('old31_citation_key_count')}/"
                f"{rec.get('prior17_citation_key_count')}/"
                f"{rec.get('m55_citation_key_count')}개)을 독립 재계산했다. "
                f"선택 표적 accession 겹침 {cif_meta.get('selected_uniprot_overlap_count')}건, "
                f"선택 문헌 키 겹침 {cif_meta.get('selected_citation_overlap_count')}건."
            )
        elif cif_meta:
            lines.append(
                "- 과거 CIF 메타데이터 직접 재계산은 로컬 CIF 인벤토리 부재로 "
                f"생략했다(`{cif_meta.get('reason', 'unavailable')}`)."
            )
    lines.append("")
    lines.append("## 7. 변조 반례 검증")
    lines.append("")
    lines.append(
        f"동결 입력을 변경하지 않고 메모리 내 재계산 사본만 변조한 "
        f"{tamper['case_count']}건 모두 탐지됐다({tamper['detected_count']}/{tamper['case_count']})."
    )
    lines.append("")
    tamper_rows = [
        [case["case"], case["detected"], case["expected_error_keyword"], case["observed_error"]]
        for case in tamper["cases"]
    ]
    lines.append(
        _md_table(
            ["counterexample", "detected", "expected keyword", "observed error"],
            tamper_rows,
        )
    )
    lines.append("")
    lines.append("## 8. 증적 파일과 재현 CLI")
    lines.append("")
    lines.append(
        "동결 upstream 입력은 수정·재작성하지 않았다. 이 감사의 증적은 다음 파일에 "
        "분리 저장되며 `sha256_manifest.json`에 바이트 수와 해시가 기록된다:"
    )
    lines.append("")
    for name in AUDIT_OUTPUT_FILENAMES:
        lines.append(f"- `{EVIDENCE_RELATIVE_DIR}/{name}`")
    lines.append("")
    lines.append("```bash")
    lines.append(
        "python3 benchmarks/docking_search_v2/step11_stage2_5_7_w2_m56_rule_label_audit.py audit"
    )
    lines.append(
        "python3 benchmarks/docking_search_v2/step11_stage2_5_7_w2_m56_rule_label_audit.py verify"
    )
    lines.append(
        "python3 -m pytest -q tests/unit/test_step11_stage2_5_7_w2_m56_rule_label_audit.py"
    )
    lines.append("```")
    lines.append("")
    lines.append("## 9. 해석 한계와 금지 주장")
    lines.append("")
    lines.append(
        "- 88위치 전체는 동결 원장·사전등록 기대 라벨·동결 규칙 기준으로 재검산됐다. "
        "구조 좌표에서부터 전 위치를 다시 정렬·측정한 독립 재평가는 아니며, "
        "동결된 위치·접촉·겹침·정렬 지표의 일관성 및 분류·게이트 재계산 감사다."
    )
    lines.append(
        "- 새 좌표 선택이나 대체 구조 매핑은 재평가하지 않았다. ZNC를 포함한 대체 "
        "입력 감사는 이 감사의 범위 밖이며 한계 파일에 기록한다."
    )
    lines.append(
        "- MMseqs2 정렬 회귀나 전체 구조공간 포괄성 검증은 포함하지 않는다. "
        "게이트 통과 6/8을 라벨 일치 4/8과 혼동하거나, M56 3개 모호성으로 과거 "
        "분모를 대체하지 않는다."
    )
    lines.append(
        "- 공식 K=101, G4·G6·R4.1 차단, 봉인 없음, 도킹·추론·재학습 없음. "
        "이 증적은 중앙 수용이나 승인 발행이 아니다."
    )
    lines.append("")
    return "\n".join(lines)


def _build_audit_artifacts(
    pre_reg: dict[str, Any],
    bundle: dict[str, Any],
    *,
    reference_fasta: Path = PRIOR_REFERENCE_FASTA_DEFAULT,
    uniprot_cache: Path = PRIOR_UNIPROT_CACHE_DEFAULT,
    root: Path = ROOT,
) -> dict[str, Any]:
    recompute = recompute_and_validate(
        pre_reg,
        bundle["pair_rows"],
        bundle["position_rows"],
        bundle["ledger_rows"],
        bundle["group_rows"],
    )
    pair_records = recompute["pair_records"]
    position_records = recompute["position_records"]
    _require(len(pair_records) == 8, "recomputed pair count must be 8")
    _require(len(position_records) == 88, "recomputed position count must be 88")
    _require(
        all(rec["recomputed_equals_frozen"] for rec in pair_records),
        "all recomputed pairs must match frozen pair rows",
    )
    preserved_outcomes = _preserved_upstream_outcome_summary(recompute)
    strict = build_strict_metric_summary(pair_records, bundle["group_rows"], pre_reg)
    ambiguity = build_ambiguity_independence_limits(pair_records, pre_reg)
    focus = build_focus_position_trace(pair_records, position_records)
    tamper = run_tamper_counterexamples(
        pre_reg,
        bundle["pair_rows"],
        bundle["position_rows"],
        bundle["ledger_rows"],
        bundle["group_rows"],
    )
    _require(tamper["all_detected"], "all tamper counterexamples must be detected")
    frozen_summary = verify_frozen_inputs(pre_reg, root=root)
    _require(
        frozen_summary["all_committed_inputs_verified"],
        "all committed frozen inputs must verify",
    )
    prior_core = build_prior_reuse_audit(pre_reg, include_live=False)
    local_recheck = _build_local_source_recheck(
        pre_reg,
        reference_fasta=reference_fasta,
        uniprot_cache=uniprot_cache,
        root=root,
    )
    manifest_info = bundle["manifest_info"]
    _require(
        manifest_info["file_set_exact"] is True
        and manifest_info["verified_file_count"] == 16,
        "upstream manifest must verify exactly 16 files",
    )
    pair_rows = _recomputed_pair_rows(pair_records)
    position_columns, position_rows = _recomputed_position_rows(
        position_records, bundle["position_fields"]
    )
    report_text = _render_report(
        pre_reg,
        bundle,
        recompute,
        strict,
        ambiguity,
        focus,
        prior_core,
        frozen_summary,
        tamper,
        local_recheck,
    )

    ambiguity_summary = {
        "pair_count": ambiguity["m56_ambiguity_group"]["pair_count"],
        "pair_ids": ambiguity["m56_ambiguity_group"]["pair_ids"],
        "unique_structural_pair_count": ambiguity["m56_ambiguity_group"][
            "unique_structural_pair_count"
        ],
        "structural_pairs": ambiguity["m56_ambiguity_group"]["structural_pairs"],
        "unique_target_group_count": ambiguity["m56_ambiguity_group"][
            "unique_target_group_count"
        ],
        "gate_pass_count": ambiguity["m56_ambiguity_group"]["gate_pass_count"],
        "label_match_count": ambiguity["m56_ambiguity_group"]["label_match_count"],
        "abstention_matches_expected_count": ambiguity["m56_ambiguity_group"][
            "abstention_matches_expected_count"
        ],
        "prior17_ambiguity_pair_count": ambiguity["baseline_separation"]["prior17"][
            "ambiguity_pair_count"
        ],
        "prior17_ambiguity_gate_pass_count": ambiguity["baseline_separation"]["prior17"][
            "ambiguity_gate_pass_count"
        ],
        "m55_ambiguity_pair_count": ambiguity["baseline_separation"]["m55"][
            "ambiguity_pair_count"
        ],
        "m55_ambiguity_unique_structural_pairs": ambiguity["baseline_separation"]["m55"][
            "ambiguity_unique_structural_pairs"
        ],
    }
    prior_summary = {
        "selected_reuse_flags": prior_core["core_summary"],
        "selected_panel_pdb_count": prior_core["id_reuse_audit"][
            "selected_panel_pdb_count"
        ],
        "prior_pdb_union_count": prior_core["id_reuse_audit"]["prior_pdb_union_count"],
        "selected_vs_prior_union_pdb_overlap": prior_core["id_reuse_audit"][
            "selected_vs_prior_union_pdb_overlap"
        ],
        "selected_vs_prior_local_cif_inventory_overlap": prior_core["id_reuse_audit"][
            "selected_vs_prior_local_cif_inventory_overlap"
        ],
        "prior_local_cif_file_count_recomputed": prior_core["id_reuse_audit"].get(
            "prior_local_cif_file_count_recomputed"
        ),
        "prior_local_cif_unique_pdbs_recomputed": prior_core["id_reuse_audit"].get(
            "prior_local_cif_unique_pdbs_recomputed"
        ),
        "selected_sequence_exact_overlap": prior_core["sequence_reuse_audit"].get(
            "recomputed_selected_sequence_overlap_count"
        ),
        "selected_ligand_ccd_overlap": prior_core["ligand_reuse_audit"][
            "selected_vs_prior_control_ligand_overlap"
        ],
        "prior_control_ligand_union_count": prior_core["ligand_reuse_audit"][
            "prior_panel_control_ligand_union_count"
        ],
        "selected_target_group_overlap": prior_core["target_group_reuse_audit"].get(
            "declared_selected_prior_uniprot_overlap"
        ),
        "selected_literature_direct_overlap_declared": prior_core[
            "literature_reuse_audit"
        ].get("m56_declared_selected_panel_citation_direct_overlap"),
        "baseline_preservation_audit": prior_core["baseline_preservation_audit"],
    }
    audit_summary = {
        "schema_id": AUDIT_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "audit_id": AUDIT_ID,
        "scope_note": (
            "Read-only audit of frozen Stage 2.5.6 W2 evidence: full 8-pair/88-position "
            "recomputation, strict gate-vs-label metrics, focus-pair trace, ambiguity "
            "independence, prior reuse cross-audit, and in-memory tamper counterexamples."
        ),
        "source_preservation": {
            "upstream_submission_commit": UPSTREAM_SUBMISSION_COMMIT,
            "upstream_preregistration_commit": UPSTREAM_PREREGISTRATION_COMMIT,
            "upstream_pre_registration_sha256": manifest_info[
                "pre_registration_sha256"
            ],
            "upstream_manifest_sha256": manifest_info["manifest_sha256"],
            "upstream_manifest_entry_count": manifest_info["manifest_entry_count"],
            "upstream_manifest_verified_file_count": manifest_info[
                "verified_file_count"
            ],
            "upstream_manifest_file_set_exact": manifest_info["file_set_exact"],
            "upstream_frozen_results_preserved": preserved_outcomes,
            "upstream_files_modified_or_rewritten": False,
        },
        "panel_denominators": {
            "pair_count": 8,
            "position_count": 88,
            "ledger_row_count": 88,
            "group_count": 5,
            "structural_pair_count": strict["strict_denominator"][
                "structural_pair_count"
            ],
            "target_group_count": strict["strict_denominator"]["target_group_count"],
        },
        "recomputation": {
            "pair_rows_recomputed": 8,
            "position_rows_recomputed": 88,
            "all_pairs_match_frozen": True,
            "all_positions_match_frozen": True,
            "all_position_three_call_columns_match_frozen": True,
            "ledger_summary": recompute["ledger_summary"],
            "group_rows_validated": 5,
            "domain_rule_thresholds": {
                "min_resolved_ca_pairs": MIN_RESOLVED_CA_PAIRS,
                "min_alignment_fraction": MIN_ALIGNMENT_FRACTION,
                "max_ca_rmsd_angstrom": MAX_CA_RMSD,
                "min_fraction_ca_within_5A": MIN_CA_WITHIN_5A_FRACTION,
                "pocket_overlap_supported": POCKET_OVERLAP_SUPPORTED,
                "pocket_overlap_partial": POCKET_OVERLAP_PARTIAL,
            },
            "frozen_input_integrity": frozen_summary,
        },
        "pair_hard_recomputed_checks": {
            "roster_rows_validated": 8,
            "roster_share_no_overlap_and_reuse_checks": True,
            "candidate_inputs_all_invariant": True,
            "frozen_output_columns_preserved": True,
        },
        "strict_metric_headline": strict["headline"],
        "strict_group_metrics": strict["groups"],
        "strict_gate_rule_pass_by_success_rule": strict[
            "gate_rule_pass_by_success_rule"
        ],
        "strict_pair_outcomes": strict["pair_outcomes"],
        "gate_pass_but_label_mismatch": strict["gate_pass_but_label_mismatch"],
        "focus_pairs": _focus_summary(focus),
        "ambiguity_independence": ambiguity_summary,
        "ambiguity_boundary_statement": ambiguity["boundary_statement"],
        "prior_reuse_summary": prior_summary,
        "tamper_counterexamples": {
            "case_count": tamper["case_count"],
            "detected_count": tamper["detected_count"],
            "all_detected": tamper["all_detected"],
            "status": tamper["status"],
        },
        "local_source_recheck": {
            "file": LOCAL_SOURCE_FILE,
            "core_verdicts_dependent_on_external_sources": False,
            "optional_local_checks_dependent_on_environment": True,
        },
        "artifacts": {
            "evidence_dir": EVIDENCE_RELATIVE_DIR,
            "files": list(AUDIT_OUTPUT_FILENAMES),
            "manifest": MANIFEST_FILE,
        },
        "claim_boundaries": [
            "All 8 frozen pairs and all 88 frozen positions were recomputed from frozen "
            "ledger fields using the frozen M56 rules; no frozen coordinate mapping was "
            "re-run de novo from raw structures.",
            f"Gate pass {strict['headline']['gate_rule_pass_count']}/8, label match "
            f"{strict['headline']['label_match_count']}/8, and joint success "
            f"{strict['headline']['gate_pass_and_label_match_count']}/8 are distinct "
            "metrics; no pre-registered rule, threshold, or expected label was changed.",
            "M56 has 3 distinct structural-pair/target-group ambiguity controls but does "
            "not replace prior 0/2 ambiguity or M55 17 results.",
            "No alternative control inputs, MMseqs2 regression, new structure selection, "
            "docking, training, sealing, approval, push, or central acceptance occurred.",
        ],
        "reproduction_commands": [
            "python3 benchmarks/docking_search_v2/step11_stage2_5_7_w2_m56_rule_label_audit.py audit",
            "python3 benchmarks/docking_search_v2/step11_stage2_5_7_w2_m56_rule_label_audit.py verify",
            "python3 -m pytest -q tests/unit/test_step11_stage2_5_7_w2_m56_rule_label_audit.py",
        ],
    }

    artifacts: dict[str, bytes] = {
        SUMMARY_FILE: _json_dumps(audit_summary).encode("utf-8"),
        PAIR_FILE: _tsv_text(PAIR_RESULT_COLUMNS, pair_rows).encode("utf-8"),
        POSITION_FILE: _tsv_text(position_columns, position_rows).encode("utf-8"),
        FOCUS_FILE: _json_dumps(focus).encode("utf-8"),
        STRICT_FILE: _json_dumps(strict).encode("utf-8"),
        AMBIGUITY_FILE: _json_dumps(ambiguity).encode("utf-8"),
        PRIOR_FILE: _json_dumps(prior_core).encode("utf-8"),
        LOCAL_SOURCE_FILE: _json_dumps(local_recheck).encode("utf-8"),
        TAMPER_FILE: _json_dumps(tamper).encode("utf-8"),
        REPORT_FILE: (report_text + ("" if report_text.endswith("\n") else "\n")).encode(
            "utf-8"
        ),
    }
    git_info = verify_git_ancestry(root)
    manifest = {
        "schema_id": MANIFEST_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "audit_id": AUDIT_ID,
        "upstream_submission_commit": UPSTREAM_SUBMISSION_COMMIT,
        "upstream_preregistration_commit": UPSTREAM_PREREGISTRATION_COMMIT,
        "upstream_pre_registration_sha256": manifest_info["pre_registration_sha256"],
        "upstream_manifest_sha256": manifest_info["manifest_sha256"],
        "upstream_manifest_verified_file_count": manifest_info["verified_file_count"],
        "preregistration_commit_is_ancestor_of_submission_commit": bool(
            git_info.get("available") and git_info.get("verified")
        ),
        "git_ancestry_check": git_info,
        "files": [
            {
                "path": name,
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
            for name, payload in sorted(artifacts.items())
        ],
        "file_count": len(artifacts),
        "self_hash_excluded_note": (
            "This manifest hashes all other 10 audit outputs; it does not hash itself."
        ),
    }
    artifacts[MANIFEST_FILE] = _json_dumps(manifest).encode("utf-8")
    return {
        "artifacts": artifacts,
        "summary": audit_summary,
        "manifest": manifest,
        "verification": {
            "upstream_manifest": manifest_info,
            "frozen_inputs": frozen_summary,
            "git_ancestry": git_info,
            "recompute": recompute,
        },
    }


def write_audit_artifacts(
    output_dir: Path,
    artifacts: dict[str, bytes],
) -> dict[str, Any]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    expected = set(AUDIT_OUTPUT_FILENAMES) | {MANIFEST_FILE}
    _require(
        set(artifacts) == expected,
        f"output artifact set mismatch: {sorted(set(artifacts) ^ expected)}",
    )
    existing = {p.name for p in output_dir.iterdir() if p.is_file()}
    unexpected = sorted(existing - expected)
    _require(not unexpected, f"unexpected files in audit evidence dir: {unexpected}")
    for name in sorted(artifacts):
        path = output_dir / name
        path.write_bytes(artifacts[name])
    return {
        "output_dir": str(output_dir),
        "files_written": sorted(artifacts),
        "file_count": len(artifacts),
    }


def verify_evidence(
    output_dir: Path = EVIDENCE_DIR,
    upstream_dir: Path = UPSTREAM_DIR,
    *,
    reference_fasta: Path = PRIOR_REFERENCE_FASTA_DEFAULT,
    uniprot_cache: Path = PRIOR_UNIPROT_CACHE_DEFAULT,
    root: Path = ROOT,
    require_git: bool = False,
) -> dict[str, Any]:
    output_dir = Path(output_dir)
    upstream_dir = Path(upstream_dir)
    expected = set(AUDIT_OUTPUT_FILENAMES) | {MANIFEST_FILE}
    _require(output_dir.is_dir(), f"audit evidence dir missing: {output_dir}")
    actual_files = {p.name for p in output_dir.iterdir() if p.is_file()}
    _require(
        actual_files == expected,
        f"audit evidence file set mismatch: missing={sorted(expected - actual_files)} "
        f"unexpected={sorted(actual_files - expected)}",
    )
    manifest_path = output_dir / MANIFEST_FILE
    manifest = read_json(manifest_path)
    _require(manifest.get("schema_id") == MANIFEST_SCHEMA_ID, "manifest schema_id mismatch")
    _require(manifest.get("panel_id") == PANEL_ID, "manifest panel_id mismatch")
    _require(manifest.get("audit_id") == AUDIT_ID, "manifest audit_id mismatch")
    entries = manifest.get("files")
    _require(isinstance(entries, list), "manifest files must be a list")
    manifest_paths: set[str] = set()
    for entry in entries:
        rel = str(entry.get("path", ""))
        _require(
            rel in expected and rel != MANIFEST_FILE,
            f"unexpected manifest path: {rel}",
        )
        _require(rel not in manifest_paths, f"duplicate manifest path: {rel}")
        manifest_paths.add(rel)
        path = output_dir / rel
        payload = path.read_bytes()
        _require(len(payload) == int(entry.get("bytes", -1)), f"manifest bytes mismatch: {rel}")
        _require(
            hashlib.sha256(payload).hexdigest() == entry.get("sha256"),
            f"manifest SHA-256 mismatch: {rel}",
        )
    _require(
        manifest_paths == expected - {MANIFEST_FILE},
        "manifest does not cover exactly the expected audit outputs",
    )
    bundle = load_upstream_bundle(upstream_dir)
    generated = _build_audit_artifacts(
        bundle["pre_registration"],
        bundle,
        reference_fasta=reference_fasta,
        uniprot_cache=uniprot_cache,
        root=root,
    )
    artifacts = generated["artifacts"]
    all_local_sources_available = (
        Path(reference_fasta).is_file()
        and Path(uniprot_cache).is_file()
        and all(root.is_dir() for root in PRIOR_CIF_ROOTS)
    )
    deterministic_files = [
        name
        for name in AUDIT_OUTPUT_FILENAMES
        if name != LOCAL_SOURCE_FILE
        and (all_local_sources_available or name != REPORT_FILE)
    ]
    for name in deterministic_files:
        actual = (output_dir / name).read_bytes()
        _require(
            actual == artifacts[name],
            f"recomputed deterministic artifact mismatch: {name}",
        )
    local_recomputed = False
    if all_local_sources_available:
        _require(
            (output_dir / LOCAL_SOURCE_FILE).read_bytes() == artifacts[LOCAL_SOURCE_FILE],
            "recomputed local_source_recheck.json mismatch with available sources",
        )
        local_recomputed = True
    git_info = verify_git_ancestry(root)
    full_recompute = all_local_sources_available and bool(git_info.get("available"))
    manifest_recomputed = False
    if full_recompute:
        _require(
            (output_dir / MANIFEST_FILE).read_bytes() == artifacts[MANIFEST_FILE],
            "recomputed sha256_manifest.json mismatch",
        )
        manifest_recomputed = True
    if require_git or git_info.get("available"):
        _require(
            bool(git_info.get("available") and git_info.get("verified")),
            f"pre-registration git ancestry verification failed: {git_info}",
        )
    return {
        "verify_status": "VERIFIED_EVIDENCE_AND_RECOMPUTATION",
        "panel_id": PANEL_ID,
        "audit_id": AUDIT_ID,
        "files_verified": len(expected),
        "manifest_entries_verified": len(entries),
        "deterministic_files_recomputed": len(deterministic_files),
        "local_source_recheck_recomputed": local_recomputed,
        "manifest_recomputed": manifest_recomputed,
        "pairs_recomputed": 8,
        "positions_recomputed": 88,
        "ledger_rows_verified": 88,
        "groups_verified": 5,
        "tamper_cases_detected": (
            f"{generated['summary']['tamper_counterexamples']['detected_count']}/"
            f"{generated['summary']['tamper_counterexamples']['case_count']}"
        ),
        "upstream_manifest_verified": True,
        "upstream_pre_registration_sha256": bundle["manifest_info"][
            "pre_registration_sha256"
        ],
        "upstream_manifest_sha256": bundle["manifest_info"]["manifest_sha256"],
        "git_ancestry": git_info,
        "reproduction_commands": generated["summary"]["reproduction_commands"],
    }


def run_audit(
    *,
    output_dir: Path = EVIDENCE_DIR,
    upstream_dir: Path = UPSTREAM_DIR,
    reference_fasta: Path = PRIOR_REFERENCE_FASTA_DEFAULT,
    uniprot_cache: Path = PRIOR_UNIPROT_CACHE_DEFAULT,
    root: Path = ROOT,
) -> dict[str, Any]:
    bundle = load_upstream_bundle(upstream_dir)
    generated = _build_audit_artifacts(
        bundle["pre_registration"],
        bundle,
        reference_fasta=reference_fasta,
        uniprot_cache=uniprot_cache,
        root=root,
    )
    written = write_audit_artifacts(output_dir, generated["artifacts"])
    verified = verify_evidence(
        output_dir,
        upstream_dir,
        reference_fasta=reference_fasta,
        uniprot_cache=uniprot_cache,
        root=root,
    )
    return {
        "status": "AUDIT_COMPLETE_AND_VERIFIED",
        "written": written,
        "verification": verified,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit frozen Stage 2.5.6 W2 ledger, rules, labels, and reuse boundaries."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("audit", "verify"):
        sub = subparsers.add_parser(command)
        sub.add_argument("--output-dir", type=Path, default=EVIDENCE_DIR)
        sub.add_argument("--upstream-dir", type=Path, default=UPSTREAM_DIR)
        sub.add_argument(
            "--reference-fasta", type=Path, default=PRIOR_REFERENCE_FASTA_DEFAULT
        )
        sub.add_argument(
            "--uniprot-cache", type=Path, default=PRIOR_UNIPROT_CACHE_DEFAULT
        )
        sub.add_argument("--root", type=Path, default=ROOT)
        sub.add_argument("--require-git", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "audit":
        result = run_audit(
            output_dir=args.output_dir,
            upstream_dir=args.upstream_dir,
            reference_fasta=args.reference_fasta,
            uniprot_cache=args.uniprot_cache,
            root=args.root,
        )
    else:
        result = verify_evidence(
            args.output_dir,
            args.upstream_dir,
            reference_fasta=args.reference_fasta,
            uniprot_cache=args.uniprot_cache,
            root=args.root,
            require_git=args.require_git,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
