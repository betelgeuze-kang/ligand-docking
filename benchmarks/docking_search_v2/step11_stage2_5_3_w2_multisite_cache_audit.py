#!/usr/bin/env python3
"""Stage 2.5.3 W2: multi-position ligand audit, content-addressed cache, path audit.

This module is a pre-registered exploratory post-hoc audit.  It never changes a
frozen threshold, frozen control expectation, old evidence file, or old cache;
it never seals a vault, trains a model, docks, uses a network, or emits a
central acceptance artifact.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "benchmarks" / "docking_search_v2"
EVIDENCE_DIR = BENCH / "evidence" / "step11_stage2_5_3" / "w2"
PRE_REG_PATH = EVIDENCE_DIR / "pre_registration.json"
PROTOCOL_PATH = EVIDENCE_DIR / "SITE_SELECTION_PROTOCOL.ko.md"
PRE_REG_SHA = "73abae3d1420ef6c11fdb146bb7b5b008c6f82c3179da428800c76b0b87d91aa"
PROTOCOL_SHA = "7999e194d486eaa41e70475833eddc8ccdbf50a8f293684d1e37467fa19704ed"
WORK_ROOT_DEFAULT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_3/w2"
)
CACHE_REL = Path("cache") / "alt_mapping_audit_v2.json"
OLD_CACHE_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w2/cache/"
    "alt_mapping_audit.json"
)
ALT_CIF_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w2/prior_cif"
)
CONTROL_CIF_DIRS = {
    "old13": Path(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w2/"
        "control_cif"
    ),
    "new9": Path(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w2/"
        "control_cif"
    ),
    "fresh9": Path(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w2/"
        "control_cif"
    ),
}
ALIGNMENT_DIRS = {
    "old13": Path(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w2/runtime/"
        "baseline_control_mmseqs"
    ),
    "new9": Path(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w2/runtime/"
        "new_control_mmseqs"
    ),
    "fresh9": Path(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w2/"
        "fresh_control_mmseqs"
    ),
}
OLD_EVIDENCE_DIR = BENCH / "evidence" / "step11_stage2_5" / "w2"
FOLLOWUP_EVIDENCE_DIR = BENCH / "evidence" / "step11_stage2_5_1" / "w2"
S252_EVIDENCE_DIR = BENCH / "evidence" / "step11_stage2_5_2" / "w2"
OLD_PRE_PATH = OLD_EVIDENCE_DIR / "pre_registration.json"
FOLLOWUP_PRE_PATH = FOLLOWUP_EVIDENCE_DIR / "pre_registration.json"
FRESH_PRE_PATH = S252_EVIDENCE_DIR / "pre_registration.json"
OLD_CONTROLS_PATH = OLD_EVIDENCE_DIR / "pocket_controls.tsv"
NEW_CONTROLS_PATH = FOLLOWUP_EVIDENCE_DIR / "new_control_results.tsv"
FRESH_CONTROLS_PATH = S252_EVIDENCE_DIR / "new_control_results.tsv"
UNRESOLVED_ROSTER_PATH = S252_EVIDENCE_DIR / "unresolved47_roster.tsv"
ALT_ROWS_PATH = FOLLOWUP_EVIDENCE_DIR / "alternative_hit_results.tsv"

OLD_MODULE_PATH = BENCH / "step11_stage2_5_w2_pocket_audit.py"
FOLLOWUP_MODULE_PATH = BENCH / "step11_stage2_5_1_w2_followup.py"
S252_MODULE_PATH = BENCH / "step11_stage2_5_2_w2_pocket_audit.py"

SOURCE_COMMITS = {
    "old13": "81cc4916417178b130b46ca5f477165614ab0311",
    "new9": "7d2fb5d5c523ad05541b47c8eed2f1055a27a7da",
    "fresh9": "75adb14861358ccccf818e8a825c717755914220",
}
PANEL_IDS = {
    "old13": "stage2_5_old13",
    "new9": "stage2_5_1_new9",
    "fresh9": "stage2_5_2_fresh9",
}
CONTROL_LINK_FIELDS = [
    "pair_id",
    "panel_id",
    "group",
    "expected_call",
    "observed_call",
    "expected_match",
    "gate_pass",
    "source_commit",
    "source_file",
    "source_file_sha256",
    "source_row_sha256",
    "source_pre_registration",
    "source_pre_registration_sha256",
    "current_site_rule_status",
    "current_site_rule_call",
    "decision_change",
    "candidate_count",
    "candidate_calls",
    "candidate_overlaps",
]
DECISION_TABLES = [
    "ligand_position_inventory.tsv",
    "position_candidate_calls.tsv",
    "ligand_position_decision_changes.tsv",
    "control_link_table.tsv",
]
OUTPUTS = [
    "pre_registration.json",
    "SITE_SELECTION_PROTOCOL.ko.md",
    "ligand_position_inventory.tsv",
    "position_candidate_calls.tsv",
    "ligand_position_decision_changes.tsv",
    "duplicate_position_report.json",
    "control_link_table.tsv",
    "alt_mapping_cache_audit.json",
    "cache_integrity_tests.json",
    "path_regression_log.json",
    "pocket_audit_summary.json",
    "REPORT.ko.md",
    "sha256_manifest.json",
]
MANIFEST_EXCLUDED = {"sha256_manifest.json"}

CONTACT_CUTOFF = 5.0
POCKET_RADIUS = 3.0
PRIMARY_RADIUS = 5.0
SPATIAL_CUTOFF = 1.0
SPATIAL_FRACTION = 0.80
COVERAGE_MIN = 0.50
OVERLAP_SUPPORTED = 0.50
OVERLAP_PARTIAL = 0.20
MMSEQS_BIN = Path("/home/betelgeuze/.local/bin/mmseqs")
MMSEQS_SHA = "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
MMSEQS_PARAMS = [
    "--min-seq-id",
    "0.25",
    "-c",
    "0.0",
    "--cov-mode",
    "0",
    "-s",
    "7.5",
    "--max-seqs",
    "20000",
    "-e",
    "10.0",
    "--threads",
    "2",
]
ORIGINAL_FIELDS = (
    "query",
    "target",
    "fident",
    "alnlen",
    "qstart",
    "qend",
    "tstart",
    "tend",
    "evalue",
    "bits",
)
EXTENDED_FIELDS = ORIGINAL_FIELDS + ("qseq", "tseq", "qaln", "taln")
WATER_CCDS = {"HOH", "WAT", "DOD", "H2O"}


class AuditError(RuntimeError):
    """Fatal audit integrity or input error."""


@dataclass(frozen=True)
class AtomRecord:
    name: str
    altloc: str
    occupancy: float
    element: str
    coord: tuple[float, float, float]

    @property
    def is_heavy(self) -> bool:
        return self.element.upper() not in {"H", "D"}


@dataclass
class RawInstance:
    pdb_id: str
    model_index: int
    auth_asym_id: str
    label_asym_id: str
    ccd: str
    auth_seq_id: str
    ins_code: str
    label_seq_id: str
    altloc_labels: tuple[str, ...]
    altloc_set: str
    occupancy_min: float
    occupancy_max: float
    all_atom_count: int
    heavy_atom_count: int
    legacy_heavy_atom_count: int
    has_carbon: bool
    legacy_eligible: bool
    primary_altloc: str
    primary_heavy: tuple[tuple[float, float, float], ...]
    primary_heavy_count: int
    primary_carbon_present: bool
    occupancy_all_zero: bool
    legacy_heavy: tuple[tuple[float, float, float], ...]
    annotation_site_ids: tuple[str, ...] = ()
    annotation_details: tuple[str, ...] = ()
    # Filled after cross-pair grouping.
    pair_ids: tuple[str, ...] = ()
    pair_roles: tuple[str, ...] = ()
    role_labels: tuple[str, ...] = ()
    linear_duplicate_key: str = ""
    linear_duplicate_count: int = 1
    linear_duplicate_group: str = ""
    spatial_duplicate_group: str = ""
    cross_chain_duplicate: bool = False
    pair_reuse_duplicate: bool = False
    duplicate_flags: tuple[str, ...] = ()
    canonical_group_id: str = ""

    @property
    def instance_key(self) -> str:
        return _instance_key_tuple(self)

    @property
    def coordinate_status(self) -> str:
        if self.model_index != 0:
            return "SKIPPED_NONPRIMARY_MODEL"
        if self.primary_heavy_count == 0:
            if self.occupancy_all_zero:
                return "NONVIABLE_ALL_ZERO_OCCUPANCY"
            return "NONVIABLE_NO_HEAVY_ATOMS"
        return "ELIGIBLE_PRIMARY"

    @property
    def viability(self) -> str:
        return self.coordinate_status


@dataclass
class PhysicalSite:
    site_id: str
    pdb_id: str
    ccd: str
    members: tuple[RawInstance, ...]
    representative: RawInstance
    annotation_site_ids: tuple[str, ...]
    annotation_details: tuple[str, ...]
    primary_heavy: np.ndarray
    primary_heavy_count: int
    primary_carbon_present: bool
    flags: tuple[str, ...] = ()


def _instance_key_tuple(instance: RawInstance) -> tuple[Any, ...]:
    return (
        instance.pdb_id,
        instance.model_index,
        instance.auth_asym_id,
        instance.label_asym_id,
        instance.ccd,
        instance.auth_seq_id,
        instance.ins_code,
        instance.altloc_set,
    )


def _instance_key_string(instance_or_fields: Any) -> str:
    if isinstance(instance_or_fields, RawInstance):
        fields = _instance_key_tuple(instance_or_fields)
    else:
        fields = tuple(instance_or_fields)
    return "|".join(str(item) for item in fields)


def _safe_text(value: Any) -> str:
    if value is None or value is False:
        return ""
    if isinstance(value, str):
        text = value.strip()
        return "" if text in {"?", "."} else text
    return str(value)


def _normalise_altloc(value: Any) -> str:
    text = _safe_text(value).upper()
    if text in {"", " ", "\x00", ".", "?"}:
        return ""
    return text


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_json(obj: Any) -> str:
    return sha256_text(canonical_json(obj))


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(path: Path | str) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path | str, payload: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def tsv_value(value: Any) -> str:
    if value is None:
        return "NA"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return "NA"
        return f"{value:.6f}"
    if isinstance(value, (list, tuple)):
        return ",".join(str(item) for item in value)
    return str(value)


def write_tsv(path: Path | str, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: tsv_value(row.get(key)) for key in fieldnames})
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def read_tsv(path: Path | str) -> list[dict[str, str]]:
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def _lazy_load_old_modules():
    """Import frozen modules only when coordinate evaluation is invoked."""
    if str(BENCH) not in sys.path:
        sys.path.insert(0, str(BENCH))
    old = importlib.import_module("step11_stage2_5_w2_pocket_audit")
    followup = importlib.import_module("step11_stage2_5_1_w2_followup")
    s252 = importlib.import_module("step11_stage2_5_2_w2_pocket_audit")
    return old, followup, s252


def non_sealing_guard() -> dict[str, Any]:
    """Enforce the frozen non-sealing boundary using the base audit guard."""
    old, _, _ = _lazy_load_old_modules()
    guard = dict(old.non_sealing_guard())
    guard["stage253_w2_evidence_only"] = True
    guard["central_approval_artifact_issued"] = False
    if guard.get("locked_v1_exists"):
        raise AuditError("locked_v1 unexpectedly exists; refusing Stage 2.5.3 audit")
    expected_false = {
        "vault_sealed": False,
        "STAGE2_TRAINING_AUTHORIZED": False,
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
    }
    for key, expected in expected_false.items():
        if guard.get(key) != expected:
            raise AuditError(f"non-sealing guard violation for {key}: {guard.get(key)!r}")
    if any(guard.get("claim_flags", {}).values()):
        raise AuditError("claim_flags must remain all false")
    return guard


def choose_primary_conformer(atoms: Sequence[AtomRecord]) -> dict[str, Any]:
    """Apply the pre-registered primary conformer rule to one residue."""
    if not atoms:
        return {
            "primary_altloc": "",
            "primary_heavy": (),
            "primary_has_carbon": False,
            "occupancy_all_zero": True,
            "altloc_labels": (),
        }
    altloc_labels = tuple(sorted({_normalise_altloc(a.altloc) for a in atoms}))
    positive = [a for a in atoms if float(a.occupancy) > 0.0]
    heavy_positive = [a for a in positive if a.is_heavy]
    if not positive or not heavy_positive:
        return {
            "primary_altloc": "",
            "primary_heavy": (),
            "primary_has_carbon": False,
            "occupancy_all_zero": not positive,
            "altloc_labels": altloc_labels,
        }
    nonblank = sorted({_normalise_altloc(a.altloc) for a in positive if _normalise_altloc(a.altloc)})
    if not nonblank:
        chosen_label = ""
        chosen = [a for a in positive if _normalise_altloc(a.altloc) == "" and a.is_heavy]
    else:
        scores: dict[str, float] = {}
        for label in nonblank:
            family = [a for a in positive if _normalise_altloc(a.altloc) == label and a.is_heavy]
            if not family:
                family = [a for a in positive if _normalise_altloc(a.altloc) == label]
            scores[label] = sum(float(a.occupancy) for a in family)
        best = max(scores.values())
        tied = [label for label, score in scores.items() if abs(score - best) <= 1e-12]
        chosen_label = sorted(tied)[0]
        # Blank altloc atoms are shared by all altloc families; include them.
        chosen = [
            a
            for a in positive
            if _normalise_altloc(a.altloc) in {"", chosen_label} and a.is_heavy
        ]
    coords = tuple(
        sorted(
            (float(a.coord[0]), float(a.coord[1]), float(a.coord[2]))
            for a in chosen
        )
    )
    return {
        "primary_altloc": chosen_label,
        "primary_heavy": coords,
        "primary_has_carbon": any(a.element.upper() == "C" for a in chosen),
        "occupancy_all_zero": False,
        "altloc_labels": altloc_labels,
    }


def _altloc_display(labels: Sequence[str]) -> str:
    if not labels:
        return ""
    normalised = [label or "blank" for label in labels]
    return ",".join(normalised)


def parse_site_annotations(path: Path | str) -> dict[str, Any]:
    """Parse _struct_site/_struct_site_gen categories mechanically."""
    import gemmi

    try:
        block = gemmi.cif.read(str(path)).sole_block()
    except Exception as error:
        return {"available": False, "error": f"{type(error).__name__}: {error}", "rows": []}
    site = block.get_mmcif_category("_struct_site.")
    gen = block.get_mmcif_category("_struct_site_gen.")
    detail_map: dict[str, str] = {}
    if site:
        ids = site.get("id", [])
        details = site.get("details", [])
        for index, site_id in enumerate(ids):
            sid = _safe_text(site_id)
            detail = _safe_text(details[index]) if index < len(details) else ""
            if sid:
                detail_map[sid] = detail
    rows: list[dict[str, str]] = []
    if gen:
        n = len(gen.get("site_id", []))
        for index in range(n):
            row = {}
            for key, values in gen.items():
                row[key] = _safe_text(values[index]) if index < len(values) else ""
            row["_site_details"] = detail_map.get(row.get("site_id", ""), "")
            rows.append(row)
    return {"available": bool(rows), "error": None, "rows": rows, "detail_map": detail_map}


def match_annotations(
    instance: RawInstance,
    annotation_rows: Sequence[Mapping[str, str]],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Match ligand residue to mmCIF site rows using all available identifiers."""
    matched_ids: set[str] = set()
    matched_details: set[str] = set()
    instance_labels = set(instance.altloc_labels)
    for row in annotation_rows:
        comp = row.get("auth_comp_id") or row.get("label_comp_id") or ""
        if comp and comp.upper() != instance.ccd.upper():
            continue
        label_comp = row.get("label_comp_id") or ""
        if label_comp and label_comp.upper() != instance.ccd.upper():
            continue
        auth_asym = row.get("auth_asym_id") or ""
        label_asym = row.get("label_asym_id") or ""
        if not (
            (auth_asym and auth_asym == instance.auth_asym_id)
            or (label_asym and label_asym == instance.label_asym_id)
        ):
            continue
        auth_seq = row.get("auth_seq_id") or ""
        label_seq = row.get("label_seq_id") or ""
        seq_match = False
        if auth_seq and auth_seq == instance.auth_seq_id:
            seq_match = True
        if label_seq and instance.label_seq_id and label_seq == instance.label_seq_id:
            seq_match = True
        if not seq_match:
            continue
        ins = row.get("pdbx_auth_ins_code") or row.get("auth_ins_code") or ""
        if ins != instance.ins_code:
            continue
        alt_id = _normalise_altloc(row.get("label_alt_id") or row.get("alt_id") or "")
        if alt_id and alt_id not in instance_labels:
            continue
        site_id = row.get("site_id") or ""
        if site_id:
            matched_ids.add(site_id)
            if row.get("_site_details"):
                matched_details.add(row["_site_details"])
    return tuple(sorted(matched_ids)), tuple(sorted(matched_details))


def _is_water_residue(residue: Any) -> bool:
    ccd = _safe_text(residue.name).upper()
    return ccd in WATER_CCDS or bool(getattr(residue, "is_water", lambda: False)())


def parse_raw_cif_instances(
    path: Path | str,
    pdb_id: str,
    target_ccds: Iterable[str] | None = None,
) -> tuple[list[RawInstance], dict[str, Any]]:
    """Parse every model's non-polymer eligible/target ligands from a CIF."""
    import gemmi

    target_set = {str(ccd).upper() for ccd in (target_ccds or []) if ccd}
    structure = gemmi.read_structure(str(path))
    annotations = parse_site_annotations(path)
    rows = annotations.get("rows", [])
    instances: list[RawInstance] = []
    multi_model = len(structure) > 1
    for model_index, model in enumerate(structure):
        for chain in model:
            auth_chain = _safe_text(chain.name)
            for residue in chain:
                if _is_water_residue(residue):
                    continue
                entity_type = str(getattr(residue, "entity_type", ""))
                # gemmi's enum string is e.g. EntityType.Polymer / NonPolymer;
                # do not substring-match "Polymer" because NonPolymer contains it.
                if entity_type == "EntityType.Polymer":
                    continue
                ccd = _safe_text(residue.name).upper()
                if not ccd:
                    continue
                atoms: list[AtomRecord] = []
                for atom in residue:
                    element_obj = getattr(atom, "element", None)
                    # gemmi.Element's str() is "gemmi.Element('C')"; use .name.
                    element = str(getattr(element_obj, "name", element_obj) or "").strip()
                    if not element or element.lower().startswith("x"):
                        element = "".join(ch for ch in atom.name if ch.isalpha())[:1]
                    altloc = _normalise_altloc(getattr(atom, "altloc", ""))
                    try:
                        occupancy = float(getattr(atom, "occ", 0.0))
                    except (TypeError, ValueError):
                        occupancy = 0.0
                    pos = atom.pos
                    atoms.append(
                        AtomRecord(
                            name=_safe_text(atom.name),
                            altloc=altloc,
                            occupancy=occupancy,
                            element=element.upper(),
                            coord=(float(pos.x), float(pos.y), float(pos.z)),
                        )
                    )
                heavy = [a for a in atoms if a.is_heavy]
                heavy_count = len(heavy)
                has_carbon = any(a.element.upper() == "C" for a in heavy)
                legacy_eligible = (
                    heavy_count >= 6 and has_carbon and ccd not in {"NA", ""}
                )
                if not (legacy_eligible or ccd in target_set):
                    continue
                alt_labels = tuple(
                    sorted({_normalise_altloc(a.altloc) for a in atoms})
                )
                occupancies = [float(a.occupancy) for a in atoms]
                primary = choose_primary_conformer(atoms)
                label_asym = _safe_text(getattr(residue, "subchain", ""))
                label_seq = (
                    str(residue.label_seq)
                    if getattr(residue, "label_seq", None) is not None
                    else ""
                )
                ins_code = _safe_text(residue.seqid.icode)
                inst = RawInstance(
                    pdb_id=pdb_id,
                    model_index=int(model_index),
                    auth_asym_id=auth_chain,
                    label_asym_id=label_asym,
                    ccd=ccd,
                    auth_seq_id=str(residue.seqid.num),
                    ins_code=ins_code,
                    label_seq_id=label_seq,
                    altloc_labels=alt_labels,
                    altloc_set=_altloc_display(alt_labels),
                    occupancy_min=min(occupancies) if occupancies else 0.0,
                    occupancy_max=max(occupancies) if occupancies else 0.0,
                    all_atom_count=len(atoms),
                    heavy_atom_count=heavy_count,
                    legacy_heavy_atom_count=heavy_count,
                    has_carbon=has_carbon,
                    legacy_eligible=bool(legacy_eligible),
                    primary_altloc=str(primary["primary_altloc"]),
                    primary_heavy=tuple(primary["primary_heavy"]),
                    primary_heavy_count=len(primary["primary_heavy"]),
                    primary_carbon_present=bool(primary["primary_has_carbon"]),
                    occupancy_all_zero=bool(primary["occupancy_all_zero"]),
                    legacy_heavy=tuple(
                        (float(a.coord[0]), float(a.coord[1]), float(a.coord[2]))
                        for a in heavy
                    ),
                    annotation_site_ids=(),
                    annotation_details=(),
                )
                site_ids, details = match_annotations(inst, rows)
                inst.annotation_site_ids = site_ids
                inst.annotation_details = details
                instances.append(inst)
    meta = {
        "pdb_id": pdb_id,
        "path": str(path),
        "multi_model": bool(multi_model),
        "model_count": len(structure),
        "annotation_available": bool(annotations.get("available")),
        "annotation_error": annotations.get("error"),
    }
    return instances, meta


def spatial_duplicate_fraction(coords_a: np.ndarray, coords_b: np.ndarray, cutoff: float = SPATIAL_CUTOFF) -> float:
    """Fraction of smaller heavy set within cutoff of the other instance."""
    a = np.asarray(coords_a, dtype=float).reshape(-1, 3)
    b = np.asarray(coords_b, dtype=float).reshape(-1, 3)
    if len(a) == 0 or len(b) == 0:
        return 0.0
    smaller, larger = (a, b) if len(a) <= len(b) else (b, a)
    tree = cKDTree(larger)
    dists, _ = tree.query(smaller, k=1)
    return float(np.mean(dists <= cutoff + 1e-9))


def spatial_duplicate_pair(inst_a: RawInstance, inst_b: RawInstance) -> bool:
    if inst_a.pdb_id != inst_b.pdb_id or inst_a.ccd != inst_b.ccd:
        return False
    if inst_a.model_index != 0 or inst_b.model_index != 0:
        return False
    if inst_a.primary_heavy_count == 0 or inst_b.primary_heavy_count == 0:
        return False
    frac = spatial_duplicate_fraction(
        np.asarray(inst_a.primary_heavy, dtype=float),
        np.asarray(inst_b.primary_heavy, dtype=float),
    )
    return frac >= SPATIAL_FRACTION - 1e-12


class UnionFind:
    def __init__(self, items: Iterable[str]):
        self.parent = {item: item for item in items}

    def find(self, item: str) -> str:
        parent = self.parent[item]
        if parent != item:
            self.parent[item] = self.find(parent)
        return self.parent[item]

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra <= rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def annotate_duplicates(
    instances: Sequence[RawInstance],
    pair_membership: Mapping[str, Mapping[str, list[str]]] | None = None,
) -> dict[str, Any]:
    """Annotate instances in place and return a deterministic duplicate report.

    `pair_membership` maps a PDB ID to {pair_id: [roles...]}; pair reuse is
    flagged when the same PDB or same residue instance is used by >1 pair.
    """
    pair_membership = pair_membership or {}
    by_id = {inst.instance_key: inst for inst in instances}
    linear_groups_map: dict[tuple[Any, ...], list[RawInstance]] = defaultdict(list)
    for inst in instances:
        linear_key = (
            inst.pdb_id,
            inst.model_index,
            inst.auth_asym_id,
            inst.auth_seq_id,
            inst.ins_code,
            inst.ccd,
        )
        linear_groups_map[linear_key].append(inst)
        inst.linear_duplicate_key = "|".join(str(x) for x in linear_key)
    linear_groups: list[dict[str, Any]] = []
    for key, members in sorted(linear_groups_map.items()):
        group_id = sorted(m.instance_key for m in members)[0]
        for m in members:
            m.linear_duplicate_count = len(members)
            m.linear_duplicate_group = group_id
        if len(members) > 1:
            linear_groups.append(
                {
                    "group_id": group_id,
                    "linear_key": "|".join(str(x) for x in key),
                    "pdb_id": key[0],
                    "model_index": key[1],
                    "auth_asym_id": key[2],
                    "auth_seq_id": key[3],
                    "ins_code": key[4],
                    "ccd": key[5],
                    "member_instance_ids": sorted(m.instance_key for m in members),
                    "count": len(members),
                    "flags": ["SAME_LINEAR_DUPLICATE"],
                }
            )

    # Spatial duplicate groups per (pdb, ccd), model 0 only.
    by_pdb_ccd: dict[tuple[str, str], list[RawInstance]] = defaultdict(list)
    for inst in instances:
        if inst.model_index == 0:
            by_pdb_ccd[(inst.pdb_id, inst.ccd)].append(inst)
    uf = UnionFind(sorted(by_id))
    spatial_edges: list[dict[str, Any]] = []
    spatial_pair_ids: set[frozenset[str]] = set()
    for (pdb_id, ccd), group in sorted(by_pdb_ccd.items()):
        ordered = sorted(group, key=lambda i: i.instance_key)
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                a, b = ordered[i], ordered[j]
                if a.instance_key == b.instance_key:
                    continue
                if spatial_duplicate_pair(a, b):
                    uf.union(a.instance_key, b.instance_key)
                    spatial_pair_ids.add(frozenset((a.instance_key, b.instance_key)))
                    frac = spatial_duplicate_fraction(
                        np.asarray(a.primary_heavy, dtype=float),
                        np.asarray(b.primary_heavy, dtype=float),
                    )
                    spatial_edges.append(
                        {
                            "pdb_id": pdb_id,
                            "ccd": ccd,
                            "instance_a": a.instance_key,
                            "instance_b": b.instance_key,
                            "smaller_atom_fraction_within_1A": round(frac, 6),
                        }
                    )
    # Also union exact identical instance keys (raw duplicate rows).
    for inst in instances:
        cap_group = linear_groups_map[
            (
                inst.pdb_id,
                inst.model_index,
                inst.auth_asym_id,
                inst.auth_seq_id,
                inst.ins_code,
                inst.ccd,
            )
        ]
        if len(cap_group) > 1:
            base = cap_group[0].instance_key
            for other in cap_group[1:]:
                uf.union(base, other.instance_key)

    components: dict[str, list[RawInstance]] = defaultdict(list)
    for inst in instances:
        components[uf.find(inst.instance_key)].append(inst)
    spatial_groups: list[dict[str, Any]] = []
    cross_chain_groups: list[dict[str, Any]] = []
    for root, members in sorted(components.items()):
        if len(members) <= 1:
            for m in members:
                m.canonical_group_id = sorted(x.instance_key for x in members)[0]
            continue
        group_id = sorted(m.instance_key for m in members)[0]
        has_spatial_edge = any(
            frozenset((members[i].instance_key, members[j].instance_key))
            in spatial_pair_ids
            for i in range(len(members))
            for j in range(i + 1, len(members))
        )
        for m in members:
            m.canonical_group_id = group_id
        if not has_spatial_edge:
            continue
        chains = sorted({m.auth_asym_id for m in members})
        is_cross_chain = len(chains) > 1
        flags = ["SPATIAL_DUPLICATE_GROUP"]
        for m in members:
            m.spatial_duplicate_group = group_id
        if is_cross_chain:
            for m in members:
                m.cross_chain_duplicate = True
            flags.append("CROSS_CHAIN_DUPLICATE")
        group_row = {
            "group_id": group_id,
            "pdb_id": members[0].pdb_id,
            "ccd": members[0].ccd,
            "n_members": len(members),
            "chains": chains,
            "member_instance_ids": sorted(m.instance_key for m in members),
            "flags": flags,
        }
        spatial_groups.append(group_row)
        if is_cross_chain:
            cross_chain_groups.append(group_row)
    for inst in instances:
        if not inst.canonical_group_id:
            inst.canonical_group_id = inst.instance_key

    # Pair reuse: PDB reused across >1 pair OR same residue instance in >1 pair.
    pair_reuse_pdbs: list[dict[str, Any]] = []
    for pdb_id, mapping in sorted(pair_membership.items()):
        if len(mapping) > 1:
            pair_reuse_pdbs.append(
                {
                    "pdb_id": pdb_id,
                    "pair_ids": sorted(mapping),
                    "n_pairs": len(mapping),
                    "flag": "PAIR_REUSE_DUPLICATE",
                }
            )
            for inst in instances:
                if inst.pdb_id == pdb_id:
                    inst.pair_reuse_duplicate = True
    # Instance-level pair reuse across query/reference roles or pairs.
    pairs_per_instance: dict[str, set[str]] = defaultdict(set)
    for inst in instances:
        for pid in inst.pair_ids:
            pairs_per_instance[inst.instance_key].add(pid)
    residue_pair_reuse = [
        {
            "instance_id": key,
            "pair_ids": sorted(pids),
            "n_pairs": len(pids),
            "flag": "PAIR_REUSE_DUPLICATE",
        }
        for key, pids in sorted(pairs_per_instance.items())
        if len(pids) > 1
    ]
    # Record flags on instances.
    for inst in instances:
        flags: list[str] = []
        if inst.linear_duplicate_count > 1:
            flags.append("SAME_LINEAR_DUPLICATE")
        if inst.spatial_duplicate_group:
            flags.append("SPATIAL_DUPLICATE_GROUP")
        if inst.cross_chain_duplicate:
            flags.append("CROSS_CHAIN_DUPLICATE")
        if inst.pair_reuse_duplicate or len(pairs_per_instance.get(inst.instance_key, set())) > 1:
            flags.append("PAIR_REUSE_DUPLICATE")
        inst.duplicate_flags = tuple(sorted(set(flags)))

    return {
        "linear_duplicate_groups": linear_groups,
        "spatial_duplicate_groups": spatial_groups,
        "spatial_edges": spatial_edges,
        "cross_chain_duplicate_groups": cross_chain_groups,
        "pair_reuse_pdbs": pair_reuse_pdbs,
        "pair_reuse_residue_instances": residue_pair_reuse,
        "counts": {
            "inventory_instances": len(instances),
            "unique_instance_identities": len({i.instance_key for i in instances}),
            "linear_duplicate_groups": len(linear_groups),
            "spatial_duplicate_groups": len(spatial_groups),
            "cross_chain_duplicate_groups": len(cross_chain_groups),
            "pair_reuse_pdbs": len(pair_reuse_pdbs),
            "pair_reuse_residue_instances": len(residue_pair_reuse),
        },
    }


def build_physical_sites(
    instances: Sequence[RawInstance],
    target_ccd: str,
    *,
    model_index: int = 0,
) -> list[PhysicalSite]:
    """Collapse duplicated residue rows into deterministic physical sites."""
    ccd = str(target_ccd).upper()
    candidates = [
        inst
        for inst in instances
        if inst.pdb_id == instances[0].pdb_id
        and inst.model_index == model_index
        and inst.ccd == ccd
        and inst.primary_heavy_count > 0
    ]
    if not candidates:
        return []
    # Use canonical_group_id computed by annotate_duplicates.
    grouped: dict[str, list[RawInstance]] = defaultdict(list)
    for inst in candidates:
        grouped[inst.canonical_group_id or inst.instance_key].append(inst)
    sites: list[PhysicalSite] = []
    for group_id, members in sorted(grouped.items()):
        ordered = sorted(members, key=lambda i: i.instance_key)
        rep = ordered[0]
        site_ids = sorted({sid for m in ordered for sid in m.annotation_site_ids})
        details = sorted({d for m in ordered for d in m.annotation_details if d})
        flags: list[str] = []
        if any(m.cross_chain_duplicate for m in ordered):
            flags.append("CROSS_CHAIN_DUPLICATE")
        sites.append(
            PhysicalSite(
                site_id=group_id,
                pdb_id=rep.pdb_id,
                ccd=ccd,
                members=tuple(ordered),
                representative=rep,
                annotation_site_ids=tuple(site_ids),
                annotation_details=tuple(details),
                primary_heavy=np.asarray(rep.primary_heavy, dtype=float),
                primary_heavy_count=rep.primary_heavy_count,
                primary_carbon_present=rep.primary_carbon_present,
                flags=tuple(flags),
            )
        )
    return sorted(sites, key=lambda s: s.site_id)


def resolve_side_site_selection(
    *,
    target_ccd: str | None,
    cif_status: str = "OK",
    parse_error: str | None = None,
    sites: Sequence[PhysicalSite] = (),
    n_self_mapping_chains: int = 1,
    n_target_instances: int = 0,
    target_all_zero: bool = False,
    n_physical_sites_before_collapse: int | None = None,
) -> dict[str, Any]:
    """Pure side-level site resolution rule (before cross-side consensus)."""
    if target_ccd is None or str(target_ccd).strip().upper() in {"", "NA", "NONE"}:
        return {
            "status": "NO_TARGET_LIGAND_NA",
            "selected_site_ids": [],
            "site_ids_to_evaluate": [],
            "site_count": 0,
            "annotated_site_ids": [],
            "pending_consensus": False,
            "reason": "target_ccd_NA",
        }
    sites_order = sorted(sites, key=lambda s: s.site_id)
    annotated = [s.site_id for s in sites_order if s.annotation_site_ids]
    if cif_status != "OK":
        status = (
            "UNKNOWN_MISSING_COORDINATES"
            if cif_status in {"MISSING", "MISSING_COORDINATES"}
            else "UNKNOWN_PARSE_FAILURE"
        )
        return {
            "status": status,
            "selected_site_ids": [],
            "site_ids_to_evaluate": [s.site_id for s in sites_order],
            "site_count": len(sites_order),
            "annotated_site_ids": annotated,
            "pending_consensus": False,
            "reason": parse_error or f"cif_status={cif_status}",
        }
    if n_self_mapping_chains <= 0:
        return {
            "status": "UNKNOWN_NO_POLYMER_CHAIN_SELF_MAP",
            "selected_site_ids": [],
            "site_ids_to_evaluate": [s.site_id for s in sites_order],
            "site_count": len(sites_order),
            "annotated_site_ids": annotated,
            "pending_consensus": False,
            "reason": "no polymer chain maps to full query/reference sequence",
        }
    if not sites_order:
        if n_target_instances > 0 and target_all_zero:
            status = "UNKNOWN_ALL_ZERO_OCCUPANCY"
            reason = "all target-CCD heavy atoms have occupancy <= 0"
        else:
            status = "UNKNOWN_NO_TARGET_LIGAND_POSITION"
            reason = "no viable target-CCD model0 physical site"
        return {
            "status": status,
            "selected_site_ids": [],
            "site_ids_to_evaluate": [],
            "site_count": 0,
            "annotated_site_ids": [],
            "pending_consensus": False,
            "reason": reason,
        }
    if len(sites_order) == 1:
        return {
            "status": "OK_UNIQUE_POSITION",
            "selected_site_ids": [sites_order[0].site_id],
            "site_ids_to_evaluate": [sites_order[0].site_id],
            "site_count": 1,
            "annotated_site_ids": annotated,
            "pending_consensus": False,
            "reason": "single viable target-CCD physical site",
        }
    if len(annotated) == 1:
        return {
            "status": "OK_ANNOTATED_UNIQUE",
            "selected_site_ids": list(annotated),
            "site_ids_to_evaluate": [s.site_id for s in sites_order],
            "site_count": len(sites_order),
            "annotated_site_ids": annotated,
            "pending_consensus": False,
            "reason": "exactly one of multiple physical sites has structural annotation",
        }
    return {
        "status": "MULTI_POSITION_PENDING",
        "selected_site_ids": [],
        "site_ids_to_evaluate": [s.site_id for s in sites_order],
        "site_count": len(sites_order),
        "annotated_site_ids": annotated,
        "pending_consensus": True,
        "reason": (
            "multiple physical sites and multiple annotated sites"
            if len(annotated) > 1
            else "multiple physical sites and no structural annotation"
        ),
    }


def overlap_band(call: str | None, overlap: Any) -> str:
    """Map a call/overlap pair to the pre-registered overlap classification."""
    if call == "NO_DOMAIN_HIT":
        return "NO_DOMAIN"
    if overlap is None or call == "UNRESOLVED_DATA":
        return "INDETERMINATE"
    try:
        value = float(overlap)
    except (TypeError, ValueError):
        return "INDETERMINATE"
    if math.isnan(value):
        return "INDETERMINATE"
    if value >= OVERLAP_SUPPORTED:
        return "SUPPORTED"
    if value >= OVERLAP_PARTIAL:
        return "PARTIAL"
    return "NO_OVERLAP"


def parse_optional_float(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in {"", "NA", "None", "none"}:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def parse_optional_int(value: Any) -> int | None:
    number = parse_optional_float(value)
    return None if number is None else int(number)


def parse_bool_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def sha256_row_default(row: Mapping[str, Any]) -> str:
    """Frozen Stage 2.5.2 source-row hash recipe (sorted JSON, default separators)."""
    return sha256_text(json.dumps(dict(row), sort_keys=True, ensure_ascii=False))


def _root_relative_or_absolute(path: Path | str) -> tuple[str, str]:
    resolved = Path(path).resolve()
    try:
        relative = resolved.relative_to(ROOT.resolve())
    except ValueError:
        return resolved.as_posix(), "absolute_external"
    return relative.as_posix(), "repo_relative"


def _control_cif_hash_maps(old_pre: dict[str, Any], follow_pre: dict[str, Any], fresh_pre: dict[str, Any]):
    old_map = dict(old_pre["control_panel"]["control_cif_sha256"])
    new_map = dict(
        follow_pre["control_panel_independent_v1"]["new_control_cif_sha256"]
    )
    fresh_map = {
        pdb_id: entry["sha256"]
        for pdb_id, entry in fresh_pre["new_control_panel_rule"][
            "cif_provenance"
        ].items()
    }
    return old_map, new_map, fresh_map


def load_frozen_control_pairs() -> list[dict[str, Any]]:
    """Load all 31 frozen control pairs with provenance and exact identifiers."""
    old_pre = read_json(OLD_PRE_PATH)
    follow_pre = read_json(FOLLOWUP_PRE_PATH)
    fresh_pre = read_json(FRESH_PRE_PATH)
    old_map, new_map, fresh_map = _control_cif_hash_maps(
        old_pre, follow_pre, fresh_pre
    )
    specs = [
        {
            "panel": "old13",
            "panel_id": PANEL_IDS["old13"],
            "path": OLD_CONTROLS_PATH,
            "pre_path": OLD_PRE_PATH,
            "pre_sha": sha256_file(OLD_PRE_PATH),
            "cif_dir": CONTROL_CIF_DIRS["old13"],
            "alignment_dir": ALIGNMENT_DIRS["old13"],
            "hash_map": old_map,
            "commit": SOURCE_COMMITS["old13"],
            "q_ccd_keys": ("query_target_ligand_ccd", "query_ligand_ccd"),
            "r_ccd_keys": ("reference_target_ligand_ccd", "reference_ligand_ccd"),
            "q_chain_key": "query_selected_chain",
            "r_chain_key": "reference_selected_chain",
        },
        {
            "panel": "new9",
            "panel_id": PANEL_IDS["new9"],
            "path": NEW_CONTROLS_PATH,
            "pre_path": FOLLOWUP_PRE_PATH,
            "pre_sha": sha256_file(FOLLOWUP_PRE_PATH),
            "cif_dir": CONTROL_CIF_DIRS["new9"],
            "alignment_dir": ALIGNMENT_DIRS["new9"],
            "hash_map": new_map,
            "commit": SOURCE_COMMITS["new9"],
            "q_ccd_keys": ("query_target_ligand_ccd", "q_ligand_ccd"),
            "r_ccd_keys": ("reference_target_ligand_ccd", "r_ligand_ccd"),
            "q_chain_key": "q_selected_chain",
            "r_chain_key": "r_selected_chain",
        },
        {
            "panel": "fresh9",
            "panel_id": PANEL_IDS["fresh9"],
            "path": FRESH_CONTROLS_PATH,
            "pre_path": FRESH_PRE_PATH,
            "pre_sha": sha256_file(FRESH_PRE_PATH),
            "cif_dir": CONTROL_CIF_DIRS["fresh9"],
            "alignment_dir": ALIGNMENT_DIRS["fresh9"],
            "hash_map": fresh_map,
            "commit": SOURCE_COMMITS["fresh9"],
            "q_ccd_keys": ("query_target_ligand_ccd",),
            "r_ccd_keys": ("reference_target_ligand_ccd",),
            "q_chain_key": "query_selected_chain",
            "r_chain_key": "reference_selected_chain",
        },
    ]
    pairs: list[dict[str, Any]] = []
    for spec in specs:
        rows = read_tsv(spec["path"])
        file_sha = sha256_file(spec["path"])
        source_file, _ = _root_relative_or_absolute(spec["path"])
        source_pre, _ = _root_relative_or_absolute(spec["pre_path"])
        for row in rows:
            pair_id = row.get("pair_id") or row.get("control_uid")
            if not pair_id:
                raise AuditError(f"control row lacks pair_id/control_uid: {spec['path']}")
            q_ccd = next((row[k] for k in spec["q_ccd_keys"] if row.get(k) not in {None, "", "NA"}), None)
            r_ccd = next((row[k] for k in spec["r_ccd_keys"] if row.get(k) not in {None, "", "NA"}), None)
            record = {
                "pair_id": pair_id,
                "control_uid": row.get("control_uid") or f"{spec['panel_id']}::{pair_id}",
                "panel": spec["panel"],
                "panel_id": spec["panel_id"],
                "group": row.get("group", ""),
                "query_pdb": row.get("query_pdb", "").strip().upper(),
                "reference_pdb": row.get("reference_pdb", "").strip().upper(),
                "expected_call": row.get("expected_primary_call", ""),
                "observed_call": row.get("observed_call", ""),
                "expected_match": parse_bool_flag(row.get("expected_match")),
                "gate_pass": parse_bool_flag(row.get("gate_pass")),
                "query_target_ccd": q_ccd,
                "reference_target_ccd": r_ccd,
                "frozen_q_chain": row.get(spec["q_chain_key"], "").strip(),
                "frozen_r_chain": row.get(spec["r_chain_key"], "").strip(),
                "frozen_q_ligand_ccd": row.get("query_ligand_ccd") or row.get("q_ligand_ccd"),
                "frozen_r_ligand_ccd": row.get("reference_ligand_ccd") or row.get("r_ligand_ccd"),
                "frozen_q_ligand_auth_chain": row.get("query_ligand_auth_chain") or row.get("q_ligand_auth_chain"),
                "frozen_r_ligand_auth_chain": row.get("reference_ligand_auth_chain") or row.get("r_ligand_auth_chain"),
                "frozen_q_ligand_label_chain": row.get("query_ligand_label_asym_id") or row.get("q_ligand_label_asym_id"),
                "frozen_r_ligand_label_chain": row.get("reference_ligand_label_asym_id") or row.get("r_ligand_label_asym_id"),
                "frozen_q_ligand_seqid": row.get("query_ligand_seqid") or row.get("q_ligand_seqid"),
                "frozen_r_ligand_seqid": row.get("reference_ligand_seqid") or row.get("r_ligand_seqid"),
                "frozen_primary_pocket_overlap": row.get("primary_pocket_overlap"),
                "source_commit": spec["commit"],
                "source_file": source_file,
                "source_file_sha256": file_sha,
                "source_row_sha256": sha256_row_default(row),
                "source_pre_registration": source_pre,
                "source_pre_registration_sha256": spec["pre_sha"],
                "raw_row": row,
                "cif_dir": spec["cif_dir"],
                "alignment_dir": spec["alignment_dir"],
                "hash_map": spec["hash_map"],
            }
            pairs.append(record)
    pairs.sort(key=lambda item: (item["panel"], item["pair_id"]))
    if len(pairs) != 31:
        raise AuditError(f"expected 31 frozen control pairs, got {len(pairs)}")
    pair_ids = [item["pair_id"] for item in pairs]
    if len(set(pair_ids)) != len(pair_ids):
        raise AuditError("frozen control pair IDs are not unique across panels")
    return pairs


def load_frozen_alignment_rows(
    pair: Mapping[str, Any], old_module: Any
) -> dict[str, Any]:
    pair_dir = Path(pair["alignment_dir"]) / pair["pair_id"]
    orig_path = pair_dir / "original.tsv"
    ext_path = pair_dir / "extended.tsv"
    if not orig_path.exists():
        raise AuditError(f"missing frozen alignment original.tsv: {orig_path}")
    original_rows = old_module.parse_mmseqs_tsv(
        orig_path, old_module.MMSEQS_ORIGINAL_FIELDS
    )
    qualifying = [
        row
        for row in original_rows
        if float(row["fident"]) >= 0.30
        and int(float(row["alnlen"])) >= 50
    ]
    qualifying.sort(key=old_module.mmseqs_row_sort_key, reverse=True)
    chosen = qualifying[0] if qualifying else None
    extended_row = None
    matching_extended = 0
    if chosen is not None:
        if not ext_path.exists():
            raise AuditError(f"missing extended.tsv for domain hit pair: {ext_path}")
        extended_rows = old_module.parse_mmseqs_tsv(
            ext_path, old_module.MMSEQS_EXTENDED_FIELDS
        )
        matching = [
            row
            for row in extended_rows
            if old_module.validate_rerun_against_frozen(chosen, row)[0]
        ]
        matching.sort(key=old_module.mmseqs_row_sort_key, reverse=True)
        matching_extended = len(matching)
        extended_row = matching[0] if matching else None
    return {
        "pair_dir": str(pair_dir),
        "original_path": str(orig_path),
        "extended_path": str(ext_path) if ext_path.exists() else None,
        "original_sha256": sha256_file(orig_path),
        "extended_sha256": sha256_file(ext_path) if ext_path.exists() else None,
        "n_original_rows": len(original_rows),
        "n_qualifying_rows": len(qualifying),
        "n_extended_matching_rows": matching_extended,
        "chosen_original": chosen,
        "chosen_extended": extended_row,
        "has_domain_hit": chosen is not None,
    }


def self_mapped_chains(structure: Any, old_module: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for chain_index, chain in enumerate(structure.polymer_chains):
        mapping = old_module.map_chain_to_full(
            chain, chain.sequence, chain_index=chain_index
        )
        if mapping is not None:
            result.append(
                {"chain": chain, "chain_index": chain_index, "mapping": mapping}
            )
    return result


def _contact_residue_labels(chain: Any, contacts: Iterable[int]) -> str:
    residues = chain.residues
    labels: list[str] = []
    for index in sorted(set(int(i) for i in contacts)):
        if 0 <= index < len(residues):
            residue = residues[index]
            labels.append(f"{residue.auth_seqid}:{residue.resname}")
    return ";".join(labels)


def build_old_ligand(
    old_module: Any,
    instance: RawInstance,
    conformer: str,
) -> Any:
    if conformer == "legacy":
        coords = np.asarray(instance.legacy_heavy, dtype=float).reshape(-1, 3)
        has_carbon = bool(instance.has_carbon)
    elif conformer == "primary":
        coords = np.asarray(instance.primary_heavy, dtype=float).reshape(-1, 3)
        has_carbon = bool(instance.primary_carbon_present)
    else:
        raise AuditError(f"unknown conformer: {conformer}")
    seqid_text = f"{instance.auth_seq_id}{instance.ins_code}".strip()
    try:
        seqid_num = int(float(instance.auth_seq_id))
    except (TypeError, ValueError):
        seqid_num = 0
    return old_module.Ligand(
        ccd=instance.ccd,
        auth=instance.auth_asym_id,
        label=instance.label_asym_id,
        seqid=seqid_text,
        seqid_num=seqid_num,
        heavy=coords,
        heavy_count=int(len(coords)),
        has_carbon=has_carbon,
    )


def build_side_context(
    old_module: Any,
    chain: Any,
    mapping: Any,
    ligand: Any,
    contact_cache: dict[Any, Any],
    *,
    n_eligible_ligands: int | None = None,
) -> dict[str, Any]:
    distances = old_module.residue_contact_distances(chain, ligand, contact_cache)
    contacts = old_module.contact_indices(distances, old_module.CONTACT_CUTOFF)
    pocket = old_module.pocket_coords_for_indices(chain, contacts)
    return {
        "ok": True,
        "chain": chain,
        "mapping": mapping,
        "ligand": ligand,
        "distances": distances,
        "contact_indices": contacts,
        "contact_count": int(len(contacts)),
        "pocket_coords": pocket,
        "ranked_ligands": [],
        "n_eligible_ligands": n_eligible_ligands,
    }


def _rank_key_for_side(side: Mapping[str, Any]) -> tuple[Any, ...]:
    chain = side["chain"]
    ligand = side["ligand"]
    return (
        -int(side.get("contact_count", 0)),
        -int(ligand.heavy_count),
        chain.auth,
        chain.label,
        ligand.ccd,
        ligand.seqid,
    )


def _site_chain_candidates(
    old_module: Any,
    structure: Any,
    site: PhysicalSite,
    conformer: str,
    *,
    n_eligible_ligands: int | None = None,
) -> list[dict[str, Any]]:
    chains = self_mapped_chains(structure, old_module)
    candidates: list[dict[str, Any]] = []
    contact_cache: dict[Any, Any] = {}
    for item in chains:
        ligand = build_old_ligand(old_module, site.representative, conformer)
        side = build_side_context(
            old_module,
            item["chain"],
            item["mapping"],
            ligand,
            contact_cache,
            n_eligible_ligands=n_eligible_ligands,
        )
        side["site_id"] = site.site_id
        side["chain_index"] = item["chain_index"]
        candidates.append(side)
    candidates.sort(key=_rank_key_for_side)
    return candidates


def _eval_selected_combo(
    old_module: Any,
    *,
    base: dict[str, Any],
    q_structure: Any,
    r_structure: Any,
    q_site: PhysicalSite,
    r_site: PhysicalSite,
    q_chain_entry: Mapping[str, Any],
    r_chain_entry: Mapping[str, Any],
    q_conformer: str,
    r_conformer: str,
    original_row: dict[str, Any] | None,
    extended_row: dict[str, Any] | None,
    n_q_eligible: int,
    n_r_eligible: int,
    site_scope: str = "primary_selection",
    selected_for_primary: bool = True,
) -> dict[str, Any]:
    q_lig = build_old_ligand(
        old_module, q_site.representative, q_conformer
    )
    r_lig = build_old_ligand(
        old_module, r_site.representative, r_conformer
    )
    cache: dict[Any, Any] = {}
    q_side = build_side_context(
        old_module,
        q_chain_entry["chain"],
        q_chain_entry["mapping"],
        q_lig,
        cache,
        n_eligible_ligands=n_q_eligible,
    )
    r_side = build_side_context(
        old_module,
        r_chain_entry["chain"],
        r_chain_entry["mapping"],
        r_lig,
        cache,
        n_eligible_ligands=n_r_eligible,
    )
    row: dict[str, Any] = {
        **base,
        "site_scope": site_scope,
        "selected_for_primary": selected_for_primary,
        "query_site_id": q_site.site_id,
        "reference_site_id": r_site.site_id,
        "query_site_annotations": ";".join(q_site.annotation_site_ids),
        "reference_site_annotations": ";".join(r_site.annotation_site_ids),
        "query_site_instance_id": q_site.representative.instance_key,
        "reference_site_instance_id": r_site.representative.instance_key,
        "query_site_altloc": q_site.representative.altloc_set,
        "reference_site_altloc": r_site.representative.altloc_set,
        "query_conformer": q_conformer,
        "reference_conformer": r_conformer,
        "query_chain": q_side["chain"].auth,
        "query_chain_label": q_side["chain"].label,
        "reference_chain": r_side["chain"].auth,
        "reference_chain_label": r_side["chain"].label,
        "query_contact_count": q_side["contact_count"],
        "reference_contact_count": r_side["contact_count"],
        "query_contact_residues": _contact_residue_labels(
            q_side["chain"], q_side["contact_indices"]
        ),
        "reference_contact_residues": _contact_residue_labels(
            r_side["chain"], r_side["contact_indices"]
        ),
        "query_ligand_heavy_atoms": q_lig.heavy_count,
        "reference_ligand_heavy_atoms": r_lig.heavy_count,
        "primary_call": None,
        "primary_pocket_overlap": None,
        "legacy_call": None,
        "legacy_pocket_overlap": None,
        "chain_pairing_ambiguous": False,
        "chain_pairing_candidates": [],
        "unresolved_reason": None,
        "n_resolved_ca_pairs": None,
        "ca_rmsd_angstrom": None,
        "domain_structurally_supported": None,
        "alignment_fraction_resolved": None,
        "fraction_ca_within_5A": None,
        "n_both_contact": None,
    }
    if original_row is None or extended_row is None:
        row["primary_call"] = "UNRESOLVED_DATA"
        row["unresolved_reason"] = "missing_frozen_alignment_row"
        return row
    ctx = old_module.evaluate_selected_pair(
        base,
        q_side,
        r_side,
        original_row,
        extended_row,
        reason_prefix_candidate="query",
        reason_prefix_reference="reference",
    )
    domain = ctx.get("domain_metrics") or {}
    contact = ctx.get("contact_metrics") or {}
    call = ctx.get("call") or "UNRESOLVED_DATA"
    overlap = ctx.get("primary_pocket_overlap")
    row.update(
        {
            "primary_pocket_overlap": overlap,
            "n_resolved_ca_pairs": domain.get("n_resolved_ca_pairs"),
            "ca_rmsd_angstrom": domain.get("ca_rmsd_angstrom"),
            "domain_structurally_supported": domain.get(
                "domain_structurally_supported"
            ),
            "alignment_fraction_resolved": domain.get(
                "alignment_fraction_resolved"
            ),
            "fraction_ca_within_5A": domain.get(
                "fraction_of_resolved_ca_pairs_within_5A"
            ),
            "n_both_contact": contact.get("n_aligned_pair_both_contact"),
            "unresolved_reason": ctx.get("unresolved_reason"),
        }
    )
    if q_conformer == "primary" and r_conformer == "primary":
        row["primary_call"] = call
    else:
        row["legacy_call"] = call
        row["legacy_pocket_overlap"] = overlap
    return row


def _select_best_chain_pair(
    old_module: Any,
    *,
    q_chains: list[dict[str, Any]],
    r_chains: list[dict[str, Any]],
    q_site: PhysicalSite,
    r_site: PhysicalSite,
    base: dict[str, Any],
    original_row: dict[str, Any] | None,
    extended_row: dict[str, Any] | None,
    n_q_eligible: int,
    n_r_eligible: int,
    site_scope: str,
    selected_for_primary: bool,
    q_conformer: str,
    r_conformer: str,
) -> dict[str, Any]:
    """Evaluate all contacting chain pairs and detect tied-best ambiguity."""
    q_contact = [c for c in q_chains if c["contact_count"] > 0]
    r_contact = [c for c in r_chains if c["contact_count"] > 0]
    if not q_contact or not r_contact:
        return {
            "query_call": "UNRESOLVED_DATA",
            "reference_call": "UNRESOLVED_DATA",
            "primary_call": "UNRESOLVED_DATA",
            "primary_pocket_overlap": None,
            "legacy_call": "UNRESOLVED_DATA",
            "legacy_pocket_overlap": None,
            "chain_pairing_ambiguous": True,
            "unresolved_reason": "no_contacting_self_mapped_chain_for_site",
            "chain_pairing_candidates": [],
            "combo_row": None,
        }
    q_best = q_contact[0]
    r_best = r_contact[0]
    q_top_score = (q_best["contact_count"], q_best["ligand"].heavy_count)
    r_top_score = (r_best["contact_count"], r_best["ligand"].heavy_count)
    q_tied = [
        c
        for c in q_contact
        if (c["contact_count"], c["ligand"].heavy_count) == q_top_score
    ]
    r_tied = [
        c
        for c in r_contact
        if (c["contact_count"], c["ligand"].heavy_count) == r_top_score
    ]
    evaluated_tied: list[dict[str, Any]] = []
    for qc in q_tied:
        for rc in r_tied:
            evaluated_tied.append(
                _eval_selected_combo(
                    old_module,
                    base=base,
                    q_structure=None,
                    r_structure=None,
                    q_site=q_site,
                    r_site=r_site,
                    q_chain_entry=qc,
                    r_chain_entry=rc,
                    q_conformer=q_conformer,
                    r_conformer=r_conformer,
                    original_row=original_row,
                    extended_row=extended_row,
                    n_q_eligible=n_q_eligible,
                    n_r_eligible=n_r_eligible,
                    site_scope=site_scope,
                    selected_for_primary=selected_for_primary,
                )
            )
    calls = {item.get("primary_call") for item in evaluated_tied}
    ambiguous = len(calls) > 1 and None not in calls
    chosen = evaluated_tied[0]
    chosen["chain_pairing_ambiguous"] = ambiguous
    if ambiguous:
        chosen["primary_call"] = "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS"
        chosen["unresolved_reason"] = "tied_best_chain_pairings_yield_different_calls"
    # Full contacting chain-pair enumeration summary (all pairs reported).
    chain_pairs: list[dict[str, Any]] = []
    for qc in q_contact:
        for rc in r_contact:
            chain_pairs.append(
                {
                    "query_chain": qc["chain"].auth,
                    "query_chain_label": qc["chain"].label,
                    "reference_chain": rc["chain"].auth,
                    "reference_chain_label": rc["chain"].label,
                    "query_contacts": qc["contact_count"],
                    "reference_contacts": rc["contact_count"],
                    "query_heavy": qc["ligand"].heavy_count,
                    "reference_heavy": rc["ligand"].heavy_count,
                    "best_ranked": qc in q_tied and rc in r_tied,
                }
            )
    chosen["chain_pairing_candidates"] = chain_pairs
    return chosen


def _alignment_pair_evaluation(
    old_module: Any,
    *,
    pair: Mapping[str, Any],
    q_structure: Any,
    r_structure: Any,
    q_instances: Sequence[RawInstance],
    r_instances: Sequence[RawInstance],
    alignment: Mapping[str, Any],
) -> dict[str, Any]:
    """Evaluate site selection and all site/chain candidate combinations."""
    q_ccd = pair["query_target_ccd"]
    r_ccd = pair["reference_target_ccd"]
    q_chains_total = self_mapped_chains(q_structure, old_module)
    r_chains_total = self_mapped_chains(r_structure, old_module)
    q = _prepare_side(
        pair,
        side="query",
        target_ccd=q_ccd,
        instances=q_instances,
        structure=q_structure,
        n_self_mapping_chains=len(q_chains_total),
    )
    r = _prepare_side(
        pair,
        side="reference",
        target_ccd=r_ccd,
        instances=r_instances,
        structure=r_structure,
        n_self_mapping_chains=len(r_chains_total),
    )
    original = alignment["chosen_original"]
    extended = alignment["chosen_extended"]
    has_domain_hit = bool(alignment["has_domain_hit"])
    base = {
        "pair_id": pair["pair_id"],
        "panel_id": pair["panel_id"],
        "group": pair["group"],
        "query_pdb": pair["query_pdb"],
        "reference_pdb": pair["reference_pdb"],
        "expected_primary_call": pair["expected_call"],
        "observed_call": pair["observed_call"],
        "query_target_ligand_ccd": q_ccd,
        "reference_target_ligand_ccd": r_ccd,
    }
    candidates: list[dict[str, Any]] = []
    selected_calls: list[str] = []
    selected_site_combos: list[tuple[str, str]] = []
    q_status = q["status"]
    r_status = r["status"]
    q_selected_sites = q["selected_sites"]
    r_selected_sites = r["selected_sites"]
    q_eligible = [lig for lig in q_structure.ligands if lig.eligible]
    r_eligible = [lig for lig in r_structure.ligands if lig.eligible]

    # NA target pair: no ligand selection; call follows whether a domain hit exists.
    if q_status == "NO_TARGET_LIGAND_NA" or r_status == "NO_TARGET_LIGAND_NA":
        if q_status != "NO_TARGET_LIGAND_NA" or r_status != "NO_TARGET_LIGAND_NA":
            current_status = (
                q_status
                if q_status != "NO_TARGET_LIGAND_NA"
                else r_status
            )
        else:
            current_status = "NO_TARGET_LIGAND_NA"
        current_call = "NO_DOMAIN_HIT" if not has_domain_hit else "UNRESOLVED_DATA"
        return {
            "q": q,
            "r": r,
            "candidates": candidates,
            "q_status": q_status,
            "r_status": r_status,
            "current_status": current_status,
            "current_call": current_call,
            "q_selected_site_ids": [],
            "r_selected_site_ids": [],
            "site_scope": "none",
            "selected_site_combos": [],
            "unresolved_reason": (
                None
                if not has_domain_hit
                else "target_ccd_NA_but_frozen_domain_hit_present"
            ),
        }

    if not has_domain_hit:
        # No qualifying frozen MMseqs2 hit: the legacy call is NO_DOMAIN_HIT.
        # Still enumerate target-ligand positions/physical-site consensus and
        # report basic contacting-chain context for every selected site pair.
        q_sites = q.get("sites", [])
        r_sites = r.get("sites", [])
        q_sel_ids = (
            {s.site_id for s in q_sites}
            if q_status == "MULTI_POSITION_PENDING"
            else {s.site_id for s in q.get("selected_sites", [])}
        )
        r_sel_ids = (
            {s.site_id for s in r_sites}
            if r_status == "MULTI_POSITION_PENDING"
            else {s.site_id for s in r.get("selected_sites", [])}
        )
        selected_combos: list[tuple[str, str]] = []
        for q_site in q_sites:
            for r_site in r_sites:
                q_chains = _site_chain_candidates(
                    old_module, q_structure, q_site, "primary",
                    n_eligible_ligands=len(q_eligible),
                )
                r_chains = _site_chain_candidates(
                    old_module, r_structure, r_site, "primary",
                    n_eligible_ligands=len(r_eligible),
                )
                qc = q_chains[0] if q_chains else None
                rc = r_chains[0] if r_chains else None
                selected_combo = (
                    q_site.site_id in q_sel_ids
                    and r_site.site_id in r_sel_ids
                )
                if selected_combo:
                    selected_combos.append((q_site.site_id, r_site.site_id))
                candidates.append(
                    {
                        **base,
                        "site_scope": (
                            "primary_selection"
                            if selected_combo
                            else "candidate_sensitivity"
                        ),
                        "selected_for_primary": selected_combo,
                        "query_site_id": q_site.site_id,
                        "reference_site_id": r_site.site_id,
                        "query_site_annotations": ";".join(q_site.annotation_site_ids),
                        "reference_site_annotations": ";".join(r_site.annotation_site_ids),
                        "query_site_instance_id": q_site.representative.instance_key,
                        "reference_site_instance_id": r_site.representative.instance_key,
                        "query_site_altloc": q_site.representative.altloc_set,
                        "reference_site_altloc": r_site.representative.altloc_set,
                        "query_conformer": "primary",
                        "reference_conformer": "primary",
                        "query_chain": qc["chain"].auth if qc else None,
                        "query_chain_label": qc["chain"].label if qc else None,
                        "reference_chain": rc["chain"].auth if rc else None,
                        "reference_chain_label": rc["chain"].label if rc else None,
                        "query_contact_count": qc["contact_count"] if qc else 0,
                        "reference_contact_count": rc["contact_count"] if rc else 0,
                        "query_contact_residues": (
                            _contact_residue_labels(qc["chain"], qc["contact_indices"])
                            if qc
                            else ""
                        ),
                        "reference_contact_residues": (
                            _contact_residue_labels(rc["chain"], rc["contact_indices"])
                            if rc
                            else ""
                        ),
                        "query_ligand_heavy_atoms": qc["ligand"].heavy_count if qc else q_site.primary_heavy_count,
                        "reference_ligand_heavy_atoms": rc["ligand"].heavy_count if rc else r_site.primary_heavy_count,
                        "primary_call": "NO_DOMAIN_HIT",
                        "primary_pocket_overlap": None,
                        "legacy_call": "NO_DOMAIN_HIT",
                        "legacy_pocket_overlap": None,
                        "chain_pairing_ambiguous": False,
                        "chain_pairing_candidates": [],
                        "unresolved_reason": None,
                        "n_resolved_ca_pairs": None,
                        "ca_rmsd_angstrom": None,
                        "domain_structurally_supported": None,
                        "alignment_fraction_resolved": None,
                        "fraction_ca_within_5A": None,
                        "n_both_contact": None,
                    }
                )
        q_status_out = (
            "OK_MULTI_POSITION_STABLE"
            if q_status == "MULTI_POSITION_PENDING"
            else q_status
        )
        r_status_out = (
            "OK_MULTI_POSITION_STABLE"
            if r_status == "MULTI_POSITION_PENDING"
            else r_status
        )
        if q_status_out.startswith("UNKNOWN"):
            current_status = q_status_out
        elif r_status_out.startswith("UNKNOWN"):
            current_status = r_status_out
        else:
            current_status = q_status_out
        return {
            "q": q,
            "r": r,
            "candidates": candidates,
            "q_status": q_status_out,
            "r_status": r_status_out,
            "current_status": current_status,
            "current_call": "NO_DOMAIN_HIT",
            "q_selected_site_ids": sorted(q_sel_ids),
            "r_selected_site_ids": sorted(r_sel_ids),
            "site_scope": "primary_selection",
            "selected_site_combos": selected_combos,
            "unresolved_reason": None,
        }

    # Fatal side statuses (no sites / parse / all zero) remain explicit UNKNOWN.
    fatal_q = q_status in {
        "UNKNOWN_MISSING_COORDINATES",
        "UNKNOWN_PARSE_FAILURE",
        "UNKNOWN_NO_POLYMER_CHAIN_SELF_MAP",
        "UNKNOWN_NO_TARGET_LIGAND_POSITION",
        "UNKNOWN_ALL_ZERO_OCCUPANCY",
    }
    fatal_r = r_status in {
        "UNKNOWN_MISSING_COORDINATES",
        "UNKNOWN_PARSE_FAILURE",
        "UNKNOWN_NO_POLYMER_CHAIN_SELF_MAP",
        "UNKNOWN_NO_TARGET_LIGAND_POSITION",
        "UNKNOWN_ALL_ZERO_OCCUPANCY",
    }
    if fatal_q or fatal_r:
        status = q_status if fatal_q else r_status
        return {
            "q": q,
            "r": r,
            "candidates": candidates,
            "q_status": q_status,
            "r_status": r_status,
            "current_status": status,
            "current_call": "UNRESOLVED_DATA" if has_domain_hit else "NO_DOMAIN_HIT",
            "q_selected_site_ids": [],
            "r_selected_site_ids": [],
            "site_scope": "primary_selection",
            "selected_site_combos": [],
            "unresolved_reason": q["reason"] if fatal_q else r["reason"],
        }

    q_sites: list[PhysicalSite] = q["sites"]
    r_sites: list[PhysicalSite] = r["sites"]
    if q_status == "MULTI_POSITION_PENDING":
        q_selected_sites = list(q_sites)
    if r_status == "MULTI_POSITION_PENDING":
        r_selected_sites = list(r_sites)
    selected_q_ids = {s.site_id for s in q_selected_sites}
    selected_r_ids = {s.site_id for s in r_selected_sites}

    # Evaluate all viable site combinations for sensitivity; primary selection
    # consensus uses only pre-registered selected sites.
    for q_site in q_sites:
        for r_site in r_sites:
            selected_combo = (
                q_site.site_id in selected_q_ids
                and r_site.site_id in selected_r_ids
            )
            q_site_chains = _site_chain_candidates(
                old_module, q_structure, q_site, "primary", n_eligible_ligands=len(q_eligible)
            )
            r_site_chains = _site_chain_candidates(
                old_module, r_structure, r_site, "primary", n_eligible_ligands=len(r_eligible)
            )
            # Evaluate all contacting chain pairs (report all) using legacy and primary.
            q_c = [c for c in q_site_chains if c["contact_count"] > 0]
            r_c = [c for c in r_site_chains if c["contact_count"] > 0]
            all_pair_details: list[dict[str, Any]] = []
            for qc in q_c:
                for rc in r_c:
                    legacy_row = _eval_selected_combo(
                        old_module,
                        base=base,
                        q_structure=None,
                        r_structure=None,
                        q_site=q_site,
                        r_site=r_site,
                        q_chain_entry=qc,
                        r_chain_entry=rc,
                        q_conformer="legacy",
                        r_conformer="legacy",
                        original_row=original,
                        extended_row=extended,
                        n_q_eligible=len(q_eligible),
                        n_r_eligible=len(r_eligible),
                        site_scope="candidate_sensitivity",
                        selected_for_primary=False,
                    )
                    primary_row = _eval_selected_combo(
                        old_module,
                        base=base,
                        q_structure=None,
                        r_structure=None,
                        q_site=q_site,
                        r_site=r_site,
                        q_chain_entry=qc,
                        r_chain_entry=rc,
                        q_conformer="primary",
                        r_conformer="primary",
                        original_row=original,
                        extended_row=extended,
                        n_q_eligible=len(q_eligible),
                        n_r_eligible=len(r_eligible),
                        site_scope="candidate_sensitivity",
                        selected_for_primary=False,
                    )
                    all_pair_details.append(
                        {
                            "query_chain": qc["chain"].auth,
                            "query_chain_label": qc["chain"].label,
                            "reference_chain": rc["chain"].auth,
                            "reference_chain_label": rc["chain"].label,
                            "query_contacts": qc["contact_count"],
                            "reference_contacts": rc["contact_count"],
                            "legacy_call": legacy_row["primary_call"],
                            "legacy_overlap": legacy_row["primary_pocket_overlap"],
                            "primary_call": primary_row["primary_call"],
                            "primary_overlap": primary_row["primary_pocket_overlap"],
                            "n_resolved_ca_pairs": primary_row["n_resolved_ca_pairs"],
                            "ca_rmsd_angstrom": primary_row["ca_rmsd_angstrom"],
                            "unresolved_reason": primary_row["unresolved_reason"],
                        }
                    )
            if not all_pair_details:
                # No contacting chain pairing: explicit unresolved candidate.
                unresolved_row = {
                    **base,
                    "site_scope": "primary_selection" if selected_combo else "candidate_sensitivity",
                    "selected_for_primary": selected_combo,
                    "query_site_id": q_site.site_id,
                    "reference_site_id": r_site.site_id,
                    "query_site_annotations": ";".join(q_site.annotation_site_ids),
                    "reference_site_annotations": ";".join(r_site.annotation_site_ids),
                    "query_site_instance_id": q_site.representative.instance_key,
                    "reference_site_instance_id": r_site.representative.instance_key,
                    "query_site_altloc": q_site.representative.altloc_set,
                    "reference_site_altloc": r_site.representative.altloc_set,
                    "query_conformer": "primary",
                    "reference_conformer": "primary",
                    "query_chain": None,
                    "query_chain_label": None,
                    "reference_chain": None,
                    "reference_chain_label": None,
                    "query_contact_count": 0,
                    "reference_contact_count": 0,
                    "query_contact_residues": "",
                    "reference_contact_residues": "",
                    "query_ligand_heavy_atoms": q_site.primary_heavy_count,
                    "reference_ligand_heavy_atoms": r_site.primary_heavy_count,
                    "primary_call": "UNRESOLVED_DATA" if has_domain_hit else "NO_DOMAIN_HIT",
                    "primary_pocket_overlap": None,
                    "legacy_call": "UNRESOLVED_DATA" if has_domain_hit else "NO_DOMAIN_HIT",
                    "legacy_pocket_overlap": None,
                    "chain_pairing_ambiguous": True,
                    "chain_pairing_candidates": all_pair_details,
                    "unresolved_reason": "no_contacting_self_mapped_chain_for_site",
                    "n_resolved_ca_pairs": None,
                    "ca_rmsd_angstrom": None,
                    "domain_structurally_supported": None,
                    "alignment_fraction_resolved": None,
                    "fraction_ca_within_5A": None,
                    "n_both_contact": None,
                }
                candidates.append(unresolved_row)
                if selected_combo:
                    selected_calls.append(unresolved_row["primary_call"])
                continue
            # Choose top-ranked chain pair and assess tied-best ambiguity.
            q_contact = [c for c in q_site_chains if c["contact_count"] > 0]
            r_contact = [c for c in r_site_chains if c["contact_count"] > 0]
            q_top = (q_contact[0]["contact_count"], q_contact[0]["ligand"].heavy_count)
            r_top = (r_contact[0]["contact_count"], r_contact[0]["ligand"].heavy_count)
            q_tied = [
                c for c in q_contact
                if (c["contact_count"], c["ligand"].heavy_count) == q_top
            ]
            r_tied = [
                c for c in r_contact
                if (c["contact_count"], c["ligand"].heavy_count) == r_top
            ]
            tied_calls = {
                d["primary_call"]
                for d in all_pair_details
                if d["query_chain"] in {c["chain"].auth for c in q_tied}
                and d["reference_chain"] in {c["chain"].auth for c in r_tied}
                and d["query_chain_label"]
                in {c["chain"].label for c in q_tied}
                and d["reference_chain_label"]
                in {c["chain"].label for c in r_tied}
            }
            ambiguous = len(tied_calls) > 1
            chosen_primary = _eval_selected_combo(
                old_module,
                base=base,
                q_structure=None,
                r_structure=None,
                q_site=q_site,
                r_site=r_site,
                q_chain_entry=q_tied[0],
                r_chain_entry=r_tied[0],
                q_conformer="primary",
                r_conformer="primary",
                original_row=original,
                extended_row=extended,
                n_q_eligible=len(q_eligible),
                n_r_eligible=len(r_eligible),
                site_scope="primary_selection" if selected_combo else "candidate_sensitivity",
                selected_for_primary=selected_combo,
            )
            chosen_legacy = _eval_selected_combo(
                old_module,
                base=base,
                q_structure=None,
                r_structure=None,
                q_site=q_site,
                r_site=r_site,
                q_chain_entry=q_tied[0],
                r_chain_entry=r_tied[0],
                q_conformer="legacy",
                r_conformer="legacy",
                original_row=original,
                extended_row=extended,
                n_q_eligible=len(q_eligible),
                n_r_eligible=len(r_eligible),
                site_scope="candidate_sensitivity",
                selected_for_primary=False,
            )
            chosen_primary["legacy_call"] = chosen_primary.get("legacy_call") or chosen_legacy["primary_call"]
            chosen_primary["legacy_pocket_overlap"] = (
                chosen_primary.get("legacy_pocket_overlap")
                if chosen_primary.get("legacy_pocket_overlap") is not None
                else chosen_legacy["primary_pocket_overlap"]
            )
            chosen_primary["chain_pairing_ambiguous"] = bool(ambiguous)
            if ambiguous:
                chosen_primary["primary_call"] = "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS"
                chosen_primary["unresolved_reason"] = (
                    "tied_best_chain_pairings_yield_different_calls"
                )
            chosen_primary["chain_pairing_candidates"] = all_pair_details
            candidates.append(chosen_primary)
            if selected_combo:
                selected_calls.append(chosen_primary["primary_call"])
                selected_site_combos.append((q_site.site_id, r_site.site_id))

    # Determine consensus/status on selected sites.
    chain_ambiguous = any(c.get("chain_pairing_ambiguous") for c in candidates)
    pending = q_status == "MULTI_POSITION_PENDING" or r_status == "MULTI_POSITION_PENDING"
    if q_status == "MULTI_POSITION_PENDING":
        q_status_out = (
            "OK_MULTI_POSITION_STABLE"
            if len(set(selected_calls)) == 1
            and selected_calls
            and selected_calls[0] != "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS"
            else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
        )
    else:
        q_status_out = q_status
    if r_status == "MULTI_POSITION_PENDING":
        r_status_out = (
            "OK_MULTI_POSITION_STABLE"
            if len(set(selected_calls)) == 1
            and selected_calls
            and selected_calls[0] != "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS"
            else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
        )
    else:
        r_status_out = r_status
    if chain_ambiguous:
        current_status = "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS"
    elif q_status_out.startswith("UNKNOWN"):
        current_status = q_status_out
    elif r_status_out.startswith("UNKNOWN"):
        current_status = r_status_out
    elif pending:
        current_status = "OK_MULTI_POSITION_STABLE" if len(set(selected_calls)) == 1 else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    else:
        # Report deterministic combined OK status.
        current_status = q_status_out
        if r_status_out != q_status_out:
            current_status = "OK_MULTI_POSITION_STABLE" if pending else q_status_out

    distinct_selected_calls = {call for call in selected_calls if call}
    if chain_ambiguous:
        current_call = "UNRESOLVED_DATA"
    elif current_status.startswith("UNKNOWN"):
        current_call = "UNRESOLVED_DATA" if has_domain_hit else "NO_DOMAIN_HIT"
    elif len(distinct_selected_calls) == 1:
        current_call = next(iter(distinct_selected_calls))
    elif not selected_calls:
        current_call = "UNRESOLVED_DATA" if has_domain_hit else "NO_DOMAIN_HIT"
    else:
        current_call = "UNRESOLVED_DATA"
    return {
        "q": q,
        "r": r,
        "q_status": q_status_out,
        "r_status": r_status_out,
        "current_status": current_status,
        "current_call": current_call,
        "q_selected_site_ids": sorted(selected_q_ids),
        "r_selected_site_ids": sorted(selected_r_ids),
        "site_scope": "primary_selection",
        "selected_site_combos": selected_site_combos,
        "candidates": candidates,
        "unresolved_reason": None,
    }


def _prepare_side(
    pair: Mapping[str, Any],
    *,
    side: str,
    target_ccd: str | None,
    instances: Sequence[RawInstance],
    structure: Any,
    n_self_mapping_chains: int,
) -> dict[str, Any]:
    pdb_id = pair["query_pdb"] if side == "query" else pair["reference_pdb"]
    ccd = None if target_ccd is None else str(target_ccd).strip().upper()
    if ccd in {None, "", "NA"}:
        status = "NO_TARGET_LIGAND_NA"
        sites: list[PhysicalSite] = []
        target_instances: list[RawInstance] = []
    else:
        target_instances = [
            inst
            for inst in instances
            if inst.pdb_id == pdb_id
            and inst.model_index == 0
            and inst.ccd == ccd
        ]
        sites = build_physical_sites(instances, ccd, model_index=0) if any(i.pdb_id == pdb_id for i in instances) else []
        # build_physical_sites uses instances[0].pdb_id; filter call above ensures same pdb.
        all_zero = bool(target_instances) and all(i.occupancy_all_zero or i.primary_heavy_count == 0 for i in target_instances)
        resolution = resolve_side_site_selection(
            target_ccd=ccd,
            cif_status="OK",
            sites=sites,
            n_self_mapping_chains=n_self_mapping_chains,
            n_target_instances=len(target_instances),
            target_all_zero=all_zero,
            n_physical_sites_before_collapse=len(target_instances),
        )
        status = str(resolution["status"])
        selected_ids = set(resolution["selected_site_ids"])
        selected_sites = [s for s in sites if s.site_id in selected_ids]
        if status == "MULTI_POSITION_PENDING":
            selected_sites = list(sites)
        return {
            "status": status,
            "reason": resolution["reason"],
            "sites": sites,
            "target_ccd": ccd,
            "n_target_instances": len(target_instances),
            "n_physical_sites": len(sites),
            "selected_sites": selected_sites,
            "annotated_site_ids": resolution["annotated_site_ids"],
            "all_zero": all_zero,
        }
    return {
        "status": status,
        "reason": "target_ccd_NA",
        "sites": sites,
        "target_ccd": None,
        "n_target_instances": len(target_instances),
        "n_physical_sites": 0,
        "selected_sites": [],
        "annotated_site_ids": [],
        "all_zero": False,
    }


INVENTORY_FIELDS = [
    "pdb_id",
    "model_index",
    "auth_asym_id",
    "label_asym_id",
    "ccd",
    "auth_seq_id",
    "ins_code",
    "label_seq_id",
    "altloc_set",
    "altloc_labels",
    "occupancy_min",
    "occupancy_max",
    "all_atom_count",
    "heavy_atom_count",
    "legacy_heavy_atom_count",
    "has_carbon",
    "legacy_eligible",
    "primary_altloc",
    "primary_heavy_atom_count",
    "primary_carbon_present",
    "occupancy_all_zero",
    "coordinate_status",
    "viability",
    "canonical_group_id",
    "annotation_site_ids",
    "annotation_details",
    "pair_ids",
    "pair_roles",
    "target_pair_roles",
    "duplicate_flags",
    "linear_duplicate_group",
    "linear_duplicate_count",
    "spatial_duplicate_group",
    "cross_chain_duplicate",
    "pair_reuse_duplicate",
    "is_target_ligand_for_any_pair",
]

CANDIDATE_FIELDS = [
    "pair_id",
    "panel_id",
    "group",
    "query_pdb",
    "reference_pdb",
    "expected_primary_call",
    "observed_call",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "site_scope",
    "selected_for_primary",
    "selection_reason",
    "query_site_id",
    "query_site_annotations",
    "query_site_instance_id",
    "query_site_auth_seq_id",
    "query_site_ins_code",
    "query_site_altloc",
    "reference_site_id",
    "reference_site_annotations",
    "reference_site_instance_id",
    "reference_site_auth_seq_id",
    "reference_site_ins_code",
    "reference_site_altloc",
    "query_conformer",
    "reference_conformer",
    "query_chain",
    "query_chain_label",
    "reference_chain",
    "reference_chain_label",
    "query_contact_count",
    "reference_contact_count",
    "query_contact_residues",
    "reference_contact_residues",
    "query_ligand_heavy_atoms",
    "reference_ligand_heavy_atoms",
    "primary_call",
    "primary_pocket_overlap",
    "legacy_call",
    "legacy_pocket_overlap",
    "chain_pairing_ambiguous",
    "unresolved_reason",
    "n_resolved_ca_pairs",
    "ca_rmsd_angstrom",
    "domain_structurally_supported",
    "alignment_fraction_resolved",
    "fraction_ca_within_5A",
    "n_both_contact",
    "chain_pairing_candidates_json",
]


@dataclass
class ControlWorld:
    pairs: list[dict[str, Any]]
    raw_by_pdb: dict[str, list[RawInstance]]
    all_instances: list[RawInstance]
    duplicate_report: dict[str, Any]
    pdb_paths: dict[str, Path]
    pdb_hashes: dict[str, str]
    cif_metadata: dict[str, dict[str, Any]]
    pair_membership: dict[str, dict[str, list[str]]]
    old_module: Any
    studies: dict[tuple[str, str], Any]
    alignments: dict[str, dict[str, Any]]

    def structure(self, pdb_id: str) -> Any:
        key = (str(self.pdb_paths[pdb_id]), pdb_id)
        if key not in self.studies:
            self.studies[key] = self.old_module.parse_structure(
                self.pdb_paths[pdb_id],
                expected_sha=self.pdb_hashes[pdb_id],
            )
        return self.studies[key]


def load_control_world() -> ControlWorld:
    old_module = _lazy_load_old_modules()[0]
    pairs = load_frozen_control_pairs()
    target_ccds = {
        str(value).upper()
        for pair in pairs
        for value in (pair["query_target_ccd"], pair["reference_target_ccd"])
        if value not in {None, "", "NA"}
    }
    pdb_paths: dict[str, Path] = {}
    pdb_hashes: dict[str, str] = {}
    pair_membership: dict[str, dict[str, list[str]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for pair in pairs:
        for side, pdb_key in (
            ("query", "query_pdb"),
            ("reference", "reference_pdb"),
        ):
            pdb_id = pair[pdb_key]
            path = Path(pair["cif_dir"]) / f"{pdb_id}.cif.gz"
            if not path.exists():
                raise AuditError(f"missing frozen control CIF for {pdb_id}: {path}")
            expected_sha = pair["hash_map"].get(pdb_id)
            if not expected_sha:
                raise AuditError(
                    f"no frozen control CIF hash for {pdb_id} in {pair['panel']}"
                )
            if pdb_id in pdb_paths and (
                pdb_paths[pdb_id] != path or pdb_hashes[pdb_id] != expected_sha
            ):
                raise AuditError(
                    f"conflicting frozen control CIF paths/hashes for {pdb_id}"
                )
            pdb_paths[pdb_id] = path
            pdb_hashes[pdb_id] = expected_sha
            pair_membership[pdb_id][pair["pair_id"]].append(side)
    raw_by_pdb: dict[str, list[RawInstance]] = {}
    all_instances: list[RawInstance] = []
    cif_metadata: dict[str, dict[str, Any]] = {}
    for pdb_id, path in sorted(pdb_paths.items()):
        actual_sha = sha256_file(path)
        if actual_sha != pdb_hashes[pdb_id]:
            raise AuditError(
                f"frozen control CIF SHA mismatch for {pdb_id}: "
                f"{actual_sha} != {pdb_hashes[pdb_id]}"
            )
        instances, meta = parse_raw_cif_instances(path, pdb_id, target_ccds)
        meta["sha256"] = actual_sha
        meta["expected_sha256"] = pdb_hashes[pdb_id]
        raw_by_pdb[pdb_id] = instances
        all_instances.extend(instances)
        cif_metadata[pdb_id] = meta
    for inst in all_instances:
        membership = pair_membership[inst.pdb_id]
        inst.pair_ids = tuple(sorted(membership))
        inst.pair_roles = tuple(
            sorted({role for roles in membership.values() for role in roles})
        )
    duplicate_report = annotate_duplicates(
        all_instances,
        pair_membership={
            pdb_id: {pid: list(roles) for pid, roles in mapping.items()}
            for pdb_id, mapping in pair_membership.items()
        },
    )
    # Pair-reuse flags from the PDB map must be reflected on instances too.
    for inst in all_instances:
        if len(pair_membership.get(inst.pdb_id, {})) > 1:
            inst.pair_reuse_duplicate = True
            flags = list(inst.duplicate_flags)
            if "PAIR_REUSE_DUPLICATE" not in flags:
                flags.append("PAIR_REUSE_DUPLICATE")
                inst.duplicate_flags = tuple(sorted(flags))
    alignments = {
        pair["pair_id"]: load_frozen_alignment_rows(pair, old_module)
        for pair in pairs
    }
    return ControlWorld(
        pairs=pairs,
        raw_by_pdb=raw_by_pdb,
        all_instances=all_instances,
        duplicate_report=duplicate_report,
        pdb_paths=pdb_paths,
        pdb_hashes=pdb_hashes,
        cif_metadata=cif_metadata,
        pair_membership={
            pdb_id: {pid: list(roles) for pid, roles in mapping.items()}
            for pdb_id, mapping in pair_membership.items()
        },
        old_module=old_module,
        studies={},
        alignments=alignments,
    )


def _target_pair_roles(world: ControlWorld, instance: RawInstance) -> str:
    labels: list[str] = []
    for pair in world.pairs:
        if pair["query_pdb"] == instance.pdb_id:
            target = str(pair["query_target_ccd"] or "").upper()
            if target and target != "NA" and target == instance.ccd:
                labels.append(f"{pair['pair_id']}:query_target")
        if pair["reference_pdb"] == instance.pdb_id:
            target = str(pair["reference_target_ccd"] or "").upper()
            if target and target != "NA" and target == instance.ccd:
                labels.append(f"{pair['pair_id']}:reference_target")
    return ";".join(sorted(set(labels)))


def build_inventory_rows(world: ControlWorld) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    by_pdb = {pdb_id: raw for pdb_id, raw in world.raw_by_pdb.items()}
    target_pair_roles = {
        inst.instance_key: _target_pair_roles(world, inst)
        for raw in by_pdb.values()
        for inst in raw
    }
    for inst in sorted(
        world.all_instances,
        key=lambda item: (
            item.pdb_id,
            item.model_index,
            item.auth_asym_id,
            item.label_asym_id,
            item.ccd,
            item.auth_seq_id,
            item.ins_code,
            item.altloc_set,
        ),
    ):
        roles = target_pair_roles.get(inst.instance_key, "")
        rows.append(
            {
                "pdb_id": inst.pdb_id,
                "model_index": inst.model_index,
                "auth_asym_id": inst.auth_asym_id,
                "label_asym_id": inst.label_asym_id,
                "ccd": inst.ccd,
                "auth_seq_id": inst.auth_seq_id,
                "ins_code": inst.ins_code,
                "label_seq_id": inst.label_seq_id,
                "altloc_set": inst.altloc_set,
                "altloc_labels": ";".join(inst.altloc_labels),
                "occupancy_min": f"{inst.occupancy_min:.6f}",
                "occupancy_max": f"{inst.occupancy_max:.6f}",
                "all_atom_count": inst.all_atom_count,
                "heavy_atom_count": inst.heavy_atom_count,
                "legacy_heavy_atom_count": inst.legacy_heavy_atom_count,
                "has_carbon": inst.has_carbon,
                "legacy_eligible": inst.legacy_eligible,
                "primary_altloc": inst.primary_altloc,
                "primary_heavy_atom_count": inst.primary_heavy_count,
                "primary_carbon_present": inst.primary_carbon_present,
                "occupancy_all_zero": inst.occupancy_all_zero,
                "coordinate_status": inst.coordinate_status,
                "viability": inst.viability,
                "canonical_group_id": inst.canonical_group_id,
                "annotation_site_ids": ";".join(inst.annotation_site_ids),
                "annotation_details": ";".join(inst.annotation_details),
                "pair_ids": ";".join(inst.pair_ids),
                "pair_roles": ";".join(inst.pair_roles),
                "target_pair_roles": roles,
                "duplicate_flags": ";".join(inst.duplicate_flags),
                "linear_duplicate_group": inst.linear_duplicate_group,
                "linear_duplicate_count": inst.linear_duplicate_count,
                "spatial_duplicate_group": inst.spatial_duplicate_group,
                "cross_chain_duplicate": inst.cross_chain_duplicate,
                "pair_reuse_duplicate": inst.pair_reuse_duplicate,
                "is_target_ligand_for_any_pair": bool(roles),
            }
        )
    return rows


def _format_overlap(value: Any) -> str:
    number = parse_optional_float(value)
    return "NA" if number is None else f"{number:.6f}"


def _candidate_flat_row(
    row: Mapping[str, Any],
    query_site: PhysicalSite | None,
    reference_site: PhysicalSite | None,
) -> dict[str, Any]:
    flat = {field_name: row.get(field_name) for field_name in CANDIDATE_FIELDS}
    scope = row.get("site_scope")
    if scope == "role_alternative":
        selection_reason = "role_alternative_sensitivity_only"
    elif row.get("selected_for_primary"):
        selection_reason = "selected_by_pre_registered_primary_site_rule"
    elif scope == "primary_selection":
        selection_reason = "primary_site_rule_candidate_not_selected"
    else:
        selection_reason = "candidate_sensitivity_only"
    if row.get("unresolved_reason"):
        selection_reason += f";unresolved_reason={row.get('unresolved_reason')}"
    flat["selection_reason"] = selection_reason
    if query_site is not None:
        flat["query_site_auth_seq_id"] = query_site.representative.auth_seq_id
        flat["query_site_ins_code"] = query_site.representative.ins_code
    if reference_site is not None:
        flat["reference_site_auth_seq_id"] = reference_site.representative.auth_seq_id
        flat["reference_site_ins_code"] = reference_site.representative.ins_code
    flat["primary_pocket_overlap"] = _format_overlap(row.get("primary_pocket_overlap"))
    flat["legacy_pocket_overlap"] = _format_overlap(row.get("legacy_pocket_overlap"))
    for key in (
        "ca_rmsd_angstrom",
        "alignment_fraction_resolved",
        "fraction_ca_within_5A",
    ):
        if flat.get(key) is not None:
            flat[key] = f"{float(flat[key]):.6f}"
    flat["chain_pairing_candidates_json"] = canonical_json(
        row.get("chain_pairing_candidates", [])
    )
    return flat


def evaluate_all_control_pairs(world: ControlWorld) -> dict[str, Any]:
    old_module = world.old_module
    pair_results: dict[str, dict[str, Any]] = {}
    candidate_rows_all: list[dict[str, Any]] = []
    candidate_row_objects: list[dict[str, Any]] = []
    for pair in world.pairs:
        q_instances = world.raw_by_pdb[pair["query_pdb"]]
        r_instances = world.raw_by_pdb[pair["reference_pdb"]]
        result = _alignment_pair_evaluation(
            old_module,
            pair=pair,
            q_structure=world.structure(pair["query_pdb"]),
            r_structure=world.structure(pair["reference_pdb"]),
            q_instances=q_instances,
            r_instances=r_instances,
            alignment=world.alignments[pair["pair_id"]],
        )
        q_site_map = {s.site_id: s for s in result["q"].get("sites", [])}
        r_site_map = {s.site_id: s for s in result["r"].get("sites", [])}
        for cand in result["candidates"]:
            q_site = q_site_map.get(cand.get("query_site_id"))
            r_site = r_site_map.get(cand.get("reference_site_id"))
            candidate_row_objects.append(cand)
            candidate_rows_all.append(_candidate_flat_row(cand, q_site, r_site))
        pair_results[pair["pair_id"]] = {
            "pair": pair,
            "result": result,
        }
    # P_02 role-alternative sensitivity: 1RX2 FOL (never replaces primary NAP).
    p02 = next((p for p in world.pairs if p["pair_id"] == "P_02"), None)
    p02_role_alt: dict[str, Any] = {}
    if p02 is not None:
        alt_pair = dict(p02)
        alt_pair["reference_target_ccd"] = "FOL"
        alt_result = _alignment_pair_evaluation(
            old_module,
            pair=alt_pair,
            q_structure=world.structure(p02["query_pdb"]),
            r_structure=world.structure(p02["reference_pdb"]),
            q_instances=world.raw_by_pdb[p02["query_pdb"]],
            r_instances=world.raw_by_pdb[p02["reference_pdb"]],
            alignment=world.alignments[p02["pair_id"]],
        )
        q_site_map = {s.site_id: s for s in alt_result["q"].get("sites", [])}
        r_site_map = {s.site_id: s for s in alt_result["r"].get("sites", [])}
        role_alt_rows: list[dict[str, Any]] = []
        for cand in alt_result["candidates"]:
            cand = dict(cand)
            cand["site_scope"] = "role_alternative"
            cand["selected_for_primary"] = False
            q_site = q_site_map.get(cand.get("query_site_id"))
            r_site = r_site_map.get(cand.get("reference_site_id"))
            flat = _candidate_flat_row(cand, q_site, r_site)
            candidate_rows_all.append(flat)
            role_alt_rows.append(flat)
        p02_role_alt = {
            "pair_id": "P_02",
            "query_pdb": p02["query_pdb"],
            "reference_pdb": p02["reference_pdb"],
            "query_target_ccd": p02["query_target_ccd"],
            "primary_reference_target_ccd": p02["reference_target_ccd"],
            "role_alternative_reference_target_ccd": "FOL",
            "result": {
                "q_status": alt_result["q_status"],
                "r_status": alt_result["r_status"],
                "current_status": alt_result["current_status"],
                "current_call": alt_result["current_call"],
                "r_site_count": alt_result["r"]["n_physical_sites"],
                "r_annotated_site_ids": alt_result["r"]["annotated_site_ids"],
                "selected_site_combos": alt_result["selected_site_combos"],
            },
            "candidate_count": len(role_alt_rows),
            "candidate_calls": sorted(
                {str(row.get("primary_call")) for row in role_alt_rows}
            ),
            "candidate_overlaps": sorted(
                {
                    str(row.get("primary_pocket_overlap"))
                    for row in role_alt_rows
                    if row.get("primary_pocket_overlap") not in {None, "", "NA"}
                }
            ),
            "rows": role_alt_rows,
        }
    return {
        "pair_results": pair_results,
        "candidate_rows": candidate_rows_all,
        "candidate_objects": candidate_row_objects,
        "p02_role_alternative": p02_role_alt,
    }


def _overlap_fingerprint(value: Any) -> str:
    number = parse_optional_float(value)
    return "NA" if number is None else f"{number:.6f}"


def build_decision_and_link_rows(
    world: ControlWorld,
    evaluations: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    decision_rows: list[dict[str, Any]] = []
    link_rows: list[dict[str, Any]] = []
    pair_results = evaluations["pair_results"]
    role_alt = evaluations.get("p02_role_alternative") or {}
    for pair in world.pairs:
        result = pair_results[pair["pair_id"]]["result"]
        candidates = result["candidates"]
        role_alt_rows = [
            row
            for row in (role_alt.get("rows", []) if pair["pair_id"] == "P_02" else [])
            if row.get("site_scope") == "role_alternative"
        ]
        evaluated_candidates = list(candidates) + role_alt_rows
        candidate_calls = sorted(
            {
                str(row.get("primary_call"))
                for row in evaluated_candidates
                if row.get("primary_call") is not None
            }
        )
        candidate_overlaps = sorted(
            {
                str(row.get("primary_pocket_overlap"))
                for row in evaluated_candidates
                if row.get("primary_pocket_overlap") not in {None, "", "NA"}
            }
        )
        selected = [
            row for row in candidates if row.get("selected_for_primary")
        ]
        selected_overlap_values = sorted(
            {
                _overlap_fingerprint(row.get("primary_pocket_overlap"))
                for row in selected
                if row.get("primary_call")
                not in {"NO_DOMAIN_HIT", "UNRESOLVED_DATA"}
            }
        )
        current_overlap = (
            selected_overlap_values[0]
            if len(selected_overlap_values) == 1
            else (
                "MULTIPLE:"
                + ";".join(selected_overlap_values)
                if selected_overlap_values
                else "NA"
            )
        )
        frozen_overlap = _overlap_fingerprint(pair["frozen_primary_pocket_overlap"])
        current_call = result["current_call"]
        observed_call = pair["observed_call"]
        frozen_band = overlap_band(
            observed_call,
            None if frozen_overlap == "NA" else frozen_overlap,
        )
        candidate_overlap_bands = sorted(
            {
                overlap_band(
                    str(row.get("primary_call")),
                    parse_optional_float(row.get("primary_pocket_overlap")),
                )
                for row in evaluated_candidates
            }
        )
        reasons: list[str] = []
        if current_call != observed_call:
            reasons.append("call_changed_vs_frozen_observed")
        if (
            current_call != "NO_DOMAIN_HIT"
            and current_overlap != "NA"
            and "MULTIPLE:" not in current_overlap
            and frozen_overlap != "NA"
            and current_overlap != frozen_overlap
        ):
            reasons.append("overlap_changed_vs_frozen_observed")
        if result["current_status"].startswith("UNKNOWN"):
            reasons.append(f"site_status_unknown:{result['current_status']}")
        if any(
            str(row.get("primary_call"))
            not in {observed_call, "NO_DOMAIN_HIT"}
            for row in evaluated_candidates
        ):
            reasons.append("candidate_call_differs_from_frozen_observed")
        if any(band != frozen_band for band in candidate_overlap_bands):
            reasons.append("candidate_overlap_band_differs_from_frozen")
        decision_change = bool(reasons)
        if role_alt and pair["pair_id"] == "P_02":
            role_alt_calls = role_alt.get("candidate_calls", [])
            role_alt_overlaps = role_alt.get("candidate_overlaps", [])
        else:
            role_alt_calls = []
            role_alt_overlaps = []
        selected_sites = [
            row for row in selected
        ]
        first_selected = selected_sites[0] if selected_sites else {}
        selection_reason_parts = [
            f"site_rule_status={result['current_status']}",
            f"query_site_status={result['q_status']}",
            f"reference_site_status={result['r_status']}",
            f"primary_sites_selected={len(selected_sites)}",
        ]
        if role_alt_rows:
            selection_reason_parts.append(
                f"role_alternative_fol_candidates={len(role_alt_rows)}"
            )
        if result.get("unresolved_reason"):
            selection_reason_parts.append(
                f"unresolved_reason={result['unresolved_reason']}"
            )
        decision_rows.append(
            {
                "pair_id": pair["pair_id"],
                "panel_id": pair["panel_id"],
                "group": pair["group"],
                "query_pdb": pair["query_pdb"],
                "reference_pdb": pair["reference_pdb"],
                "expected_primary_call": pair["expected_call"],
                "observed_call": observed_call,
                "expected_match": str(pair["expected_match"]).lower(),
                "gate_pass": str(pair["gate_pass"]).lower(),
                "current_site_rule_status": result["current_status"],
                "current_site_rule_call": current_call,
                "selection_reason": ";".join(selection_reason_parts),
                "decision_change": str(decision_change).lower(),
                "decision_change_reasons": ";".join(reasons),
                "query_target_ligand_ccd": pair["query_target_ccd"] or "NA",
                "reference_target_ligand_ccd": pair["reference_target_ccd"] or "NA",
                "query_site_status": result["q_status"],
                "reference_site_status": result["r_status"],
                "n_query_physical_sites": result["q"]["n_physical_sites"],
                "n_reference_physical_sites": result["r"]["n_physical_sites"],
                "selected_query_site_ids": ";".join(str(v) for v in result["q_selected_site_ids"]),
                "selected_reference_site_ids": ";".join(str(v) for v in result["r_selected_site_ids"]),
                "selected_site_combination_count": len(
                    result.get("selected_site_combos", [])
                ),
                "frozen_primary_pocket_overlap": frozen_overlap,
                "current_primary_pocket_overlap": current_overlap,
                "current_overlap_band": overlap_band(
                    current_call,
                    None if current_overlap in {"NA", "MULTIPLE:"} or current_overlap.startswith("MULTIPLE:") else current_overlap,
                ),
                "frozen_overlap_band": frozen_band,
                "selected_primary_call": first_selected.get("primary_call"),
                "selected_legacy_coords_call": first_selected.get("legacy_call"),
                "selected_query_chain": first_selected.get("query_chain"),
                "selected_reference_chain": first_selected.get("reference_chain"),
                "selected_query_contact_count": first_selected.get("query_contact_count"),
                "selected_reference_contact_count": first_selected.get("reference_contact_count"),
                "candidate_count": len(evaluated_candidates),
                "candidate_calls": ";".join(candidate_calls),
                "candidate_overlaps": ";".join(candidate_overlaps),
                "candidate_overlap_bands": ";".join(candidate_overlap_bands),
                "p02_role_alternative_calls": ";".join(role_alt_calls),
                "p02_role_alternative_overlaps": ";".join(role_alt_overlaps),
                "unresolved_reason": result.get("unresolved_reason") or "",
            }
        )
        link_row = {
            "pair_id": pair["pair_id"],
            "panel_id": pair["panel_id"],
            "group": pair["group"],
            "expected_call": pair["expected_call"],
            "observed_call": observed_call,
            "expected_match": str(pair["expected_match"]).lower(),
            "gate_pass": str(pair["gate_pass"]).lower(),
            "source_commit": pair["source_commit"],
            "source_file": pair["source_file"],
            "source_file_sha256": pair["source_file_sha256"],
            "source_row_sha256": pair["source_row_sha256"],
            "source_pre_registration": pair["source_pre_registration"],
            "source_pre_registration_sha256": pair["source_pre_registration_sha256"],
            "current_site_rule_status": result["current_status"],
            "current_site_rule_call": current_call,
            "decision_change": str(decision_change).lower(),
            "candidate_count": len(evaluated_candidates),
            "candidate_calls": ";".join(candidate_calls),
            "candidate_overlaps": ";".join(candidate_overlaps),
        }
        link_rows.append(link_row)
    return decision_rows, link_rows


# ---------------------------------------------------------------------------
# Content-addressed alternative mapping cache (P1)
# ---------------------------------------------------------------------------

CACHE_SCHEMA_ID = "stage253_alt_mapping_audit_content_addressed_v2"
CACHE_MAPPING_RULES_VERSION = "stage253_alt_mapping_rules_v1"
CACHE_VERSIONED_FIELDS = [
    "schema_id",
    "mapping_rules_version",
    "old_module_sha256",
    "followup_module_sha256",
    "coverage_min",
    "x_match_rule",
    "ligand_contact_cutoff",
    "mmseqs_version_params_if_used",
]
CACHE_INPUT_FIELDS = [
    "sorted_alt_pair_keys",
    "cif_actual_sha256_by_pdb_id",
    "reference_sequence_sha256_by_reference_hash",
]
CACHE_REQUIRED_FIELDS = [
    "schema_id",
    "mapping_rules_version",
    "cache_key",
    "input_digest",
    "result_digest",
    "rules",
    "inputs",
    "results_by_pdb",
    "parse_failures",
    "complete",
    "n_unique_pdbs",
    "n_reference_alt_pairs",
    "n_alt_rows",
    "generated_at_utc",
    "elapsed_seconds",
]
DECISION_TABLE_FILES = [
    "ligand_position_inventory.tsv",
    "position_candidate_calls.tsv",
    "ligand_position_decision_changes.tsv",
    "control_link_table.tsv",
]
DECISION_FIELDS = [
    "pair_id",
    "panel_id",
    "group",
    "query_pdb",
    "reference_pdb",
    "expected_primary_call",
    "observed_call",
    "expected_match",
    "gate_pass",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "query_site_status",
    "reference_site_status",
    "current_site_rule_status",
    "current_site_rule_call",
    "selection_reason",
    "n_query_physical_sites",
    "n_reference_physical_sites",
    "selected_query_site_ids",
    "selected_reference_site_ids",
    "selected_site_combination_count",
    "frozen_primary_pocket_overlap",
    "current_primary_pocket_overlap",
    "current_overlap_band",
    "frozen_overlap_band",
    "selected_primary_call",
    "selected_legacy_coords_call",
    "selected_query_chain",
    "selected_reference_chain",
    "selected_query_contact_count",
    "selected_reference_contact_count",
    "candidate_count",
    "candidate_calls",
    "candidate_overlaps",
    "candidate_overlap_bands",
    "p02_role_alternative_calls",
    "p02_role_alternative_overlaps",
    "decision_change",
    "decision_change_reasons",
    "unresolved_reason",
]


def write_json_atomic(path: Path | str, payload: Any) -> None:
    """Write complete JSON via temp file + fsync + atomic replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(
        prefix=target.name + ".tmp.", suffix=".partial", dir=str(target.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        try:
            dir_fd = os.open(str(target.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _cache_rules() -> dict[str, Any]:
    return {
        "schema_id": CACHE_SCHEMA_ID,
        "mapping_rules_version": CACHE_MAPPING_RULES_VERSION,
        "old_module_sha256": sha256_file(OLD_MODULE_PATH),
        "followup_module_sha256": sha256_file(FOLLOWUP_MODULE_PATH),
        "coverage_min": 0.50,
        "x_match_rule": "frozen_strict_and_tolerant_mapping_rules_v1",
        "ligand_contact_cutoff": 5.0,
        "mmseqs_version_params_if_used": "none_no_sequence_search_needed_for_alt_mapping",
    }


def load_alt_rows_and_inputs() -> dict[str, Any]:
    """Load all 7,233 alt rows and compute current, content-addressed inputs."""
    alt_rows = read_tsv(ALT_ROWS_PATH)
    follow_pre = read_json(FOLLOWUP_PRE_PATH)
    old_pre = read_json(OLD_PRE_PATH)
    old_fixture = _lazy_load_old_modules()[0].load_stage25_fixture(old_pre)
    target_sequences = old_fixture["target_sequences"]
    expected_alt = dict(
        follow_pre["followup_scope"]["alternative_prior_pdbs"]["alt_cif_sha256"]
    )
    pair_keys = sorted(
        {(row["alt_pdb_id"], row["reference_hash"]) for row in alt_rows}
    )
    pdbs = sorted({row["alt_pdb_id"] for row in alt_rows})
    ref_hashes = sorted({row["reference_hash"] for row in alt_rows})
    missing_refs = [h for h in ref_hashes if h not in target_sequences]
    if missing_refs:
        raise AuditError(
            f"missing {len(missing_refs)} reference sequences from frozen fixture"
        )
    cif_actual: dict[str, str] = {}
    missing_cifs: list[str] = []
    expected_mismatches: list[dict[str, str]] = []
    for pdb_id in pdbs:
        cif_path = ALT_CIF_DIR / f"{pdb_id}.cif.gz"
        if not cif_path.exists():
            missing_cifs.append(pdb_id)
            continue
        actual = sha256_file(cif_path)
        cif_actual[pdb_id] = actual
        expected = expected_alt.get(pdb_id)
        if expected is None:
            expected_mismatches.append(
                {"pdb_id": pdb_id, "reason": "missing_in_frozen_followup_preregistration"}
            )
        elif actual != expected:
            expected_mismatches.append(
                {
                    "pdb_id": pdb_id,
                    "reason": "actual_vs_frozen_preregistration_mismatch",
                    "expected": expected,
                    "actual": actual,
                }
            )
    row_expected_mismatches = 0
    for row in alt_rows:
        expected = expected_alt.get(row["alt_pdb_id"])
        if expected and row.get("alt_cif_sha256") and row["alt_cif_sha256"] != expected:
            row_expected_mismatches += 1
    if missing_cifs or expected_mismatches or row_expected_mismatches:
        raise AuditError(
            "alt CIF input integrity failed: "
            f"missing={len(missing_cifs)} expected_mismatches={len(expected_mismatches)} "
            f"row_expected_mismatches={row_expected_mismatches}"
        )
    ref_seq_hashes = {
        h: sha256_text(target_sequences[h]) for h in ref_hashes
    }
    ref_hash_mismatches = [h for h in ref_hashes if ref_seq_hashes[h] != h]
    if ref_hash_mismatches:
        raise AuditError(
            f"reference sequence digest mismatch for {len(ref_hash_mismatches)} hashes"
        )
    inputs = {
        "sorted_alt_pair_keys": [[pdb_id, ref_hash] for pdb_id, ref_hash in pair_keys],
        "cif_actual_sha256_by_pdb_id": cif_actual,
        "reference_sequence_sha256_by_reference_hash": ref_seq_hashes,
    }
    pdb_to_refs: dict[str, list[str]] = defaultdict(list)
    for pdb_id, ref_hash in pair_keys:
        pdb_to_refs[pdb_id].append(ref_hash)
    return {
        "alt_rows": alt_rows,
        "follow_pre": follow_pre,
        "target_sequences": target_sequences,
        "expected_alt_hashes": expected_alt,
        "pair_keys": pair_keys,
        "pdb_to_refs": {k: sorted(v) for k, v in pdb_to_refs.items()},
        "rules": _cache_rules(),
        "inputs": inputs,
        "diagnostics": {
            "n_alt_rows": len(alt_rows),
            "n_unique_pdbs": len(pdbs),
            "n_reference_alt_pairs": len(pair_keys),
            "missing_alt_cif_count": len(missing_cifs),
            "expected_hash_mismatch_count": len(expected_mismatches),
            "row_expected_hash_mismatch_count": row_expected_mismatches,
            "reference_hash_mismatch_count": len(ref_hash_mismatches),
        },
    }


def compute_cache_digests(
    rules: Mapping[str, Any],
    inputs: Mapping[str, Any],
    results_by_pdb: Mapping[str, Any],
) -> dict[str, str]:
    merged = dict(rules)
    merged.update(inputs)
    return {
        "cache_key": sha256_text(canonical_json(merged)),
        "input_digest": sha256_text(canonical_json(inputs)),
        "result_digest": sha256_text(canonical_json(results_by_pdb)),
    }


def _alt_cache_worker(args: tuple[str, str, str, dict[str, str]]) -> dict[str, Any]:
    alt_pdb_id, cif_path, expected_sha, seq_map = args
    old_module, followup_module, _ = _lazy_load_old_modules()
    result: dict[str, Any] = {
        "alt_pdb_id": alt_pdb_id,
        "cif_path": cif_path,
        "expected_sha256": expected_sha,
        "actual_sha256": None,
        "sha_ok": False,
        "parse_error": None,
        "reference_sequences": {},
    }
    try:
        path = Path(cif_path)
        if not path.exists():
            result["parse_error"] = "missing_cif"
            return result
        actual_sha = sha256_file(path)
        result["actual_sha256"] = actual_sha
        if expected_sha != actual_sha:
            result["parse_error"] = "sha_mismatch"
            return result
        result["sha_ok"] = True
        structure = old_module.parse_structure(path, expected_sha=expected_sha)
    except Exception as error:  # pragma: no cover - defensive worker boundary
        result["parse_error"] = f"parse_failed:{type(error).__name__}:{error}"
        return result
    for ref_hash in sorted(seq_map):
        ref_seq = seq_map[ref_hash]
        strict_chains: list[str] = []
        tolerant_chains: list[str] = []
        for chain_index, chain in enumerate(structure.polymer_chains):
            if old_module.map_chain_to_full(chain, ref_seq, chain_index=chain_index) is not None:
                strict_chains.append(chain.auth)
            if followup_module.map_chain_to_full_tolerant(chain, ref_seq) is not None:
                tolerant_chains.append(chain.auth)
        result["reference_sequences"][ref_hash] = {
            "strict_matching_chain_auth_ids": sorted(set(strict_chains)),
            "tolerant_matching_chain_auth_ids": sorted(set(tolerant_chains)),
        }
    return result


def build_cache_payload_from_results(
    *,
    rules: Mapping[str, Any],
    inputs: Mapping[str, Any],
    results_by_pdb: Mapping[str, Any],
    n_alt_rows: int,
    elapsed_seconds: float,
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    results = {k: results_by_pdb[k] for k in sorted(results_by_pdb)}
    parse_failures = [
        {"pdb_id": pdb_id, "parse_error": entry.get("parse_error")}
        for pdb_id, entry in results.items()
        if entry.get("parse_error")
    ]
    n_pdbs = len({p[0] for p in inputs["sorted_alt_pair_keys"]})
    digests = compute_cache_digests(rules, inputs, results)
    return {
        "schema_id": rules["schema_id"],
        "mapping_rules_version": rules["mapping_rules_version"],
        "cache_key": digests["cache_key"],
        "input_digest": digests["input_digest"],
        "result_digest": digests["result_digest"],
        "rules": dict(rules),
        "inputs": dict(inputs),
        "results_by_pdb": results,
        "parse_failures": parse_failures,
        "complete": True,
        "n_unique_pdbs": n_pdbs,
        "n_reference_alt_pairs": len(inputs["sorted_alt_pair_keys"]),
        "n_alt_rows": int(n_alt_rows),
        "generated_at_utc": generated_at_utc or utc_now(),
        "elapsed_seconds": round(float(elapsed_seconds), 3),
        "versioned_fields": list(CACHE_VERSIONED_FIELDS),
        "input_fields": list(CACHE_INPUT_FIELDS),
    }


def _cache_pair_map(inputs: Mapping[str, Any]) -> dict[str, list[str]]:
    pair_map: dict[str, list[str]] = defaultdict(list)
    for pdb_id, ref_hash in inputs.get("sorted_alt_pair_keys", []):
        pair_map[str(pdb_id)].append(str(ref_hash))
    return {k: sorted(v) for k, v in pair_map.items()}


def validate_cache_payload(
    payload: Any,
    *,
    expected_rules: Mapping[str, Any],
    expected_inputs: Mapping[str, Any],
    expected_n_alt_rows: int,
) -> dict[str, Any]:
    """Validate a decoded content-addressed cache payload without recomputing."""
    reasons: list[str] = []
    detail: dict[str, Any] = {}
    if not isinstance(payload, dict):
        return {
            "valid": False,
            "reasons": ["payload_not_object"],
            "missing_fields": [],
            "input_fields_differing": [],
            "rules_differing": [],
        }
    missing_fields = [f for f in CACHE_REQUIRED_FIELDS if f not in payload]
    if missing_fields:
        reasons.append("required_fields_missing")
        detail["missing_fields"] = missing_fields
    if payload.get("schema_id") != CACHE_SCHEMA_ID:
        reasons.append("schema_mismatch")
    if payload.get("mapping_rules_version") != CACHE_MAPPING_RULES_VERSION:
        reasons.append("mapping_rules_version_mismatch")
    rules = payload.get("rules")
    rules_diff = []
    if not isinstance(rules, dict):
        reasons.append("rules_missing_or_not_object")
    else:
        for key in sorted(set(expected_rules) | set(rules)):
            if rules.get(key) != expected_rules.get(key):
                rules_diff.append(key)
        if rules_diff:
            reasons.append("rules_mismatch")
            if "mapping_rules_version" in rules_diff:
                reasons.append("mapping_rules_version_mismatch")
        extra_rule_keys = sorted(set(rules) - set(CACHE_VERSIONED_FIELDS))
        if extra_rule_keys:
            reasons.append("unexpected_rule_fields")
            detail["extra_rule_fields"] = extra_rule_keys
    inputs = payload.get("inputs")
    inputs_diff: list[str] = []
    if not isinstance(inputs, dict):
        reasons.append("inputs_missing_or_not_object")
    else:
        for key in CACHE_INPUT_FIELDS:
            if canonical_json(inputs.get(key)) != canonical_json(expected_inputs.get(key)):
                inputs_diff.append(key)
        if inputs_diff:
            reasons.append("inputs_mismatch")
        extra_input_keys = sorted(set(inputs) - set(CACHE_INPUT_FIELDS))
        if extra_input_keys:
            reasons.append("unexpected_input_fields")
            detail["extra_input_fields"] = extra_input_keys
    if payload.get("complete") is not True:
        reasons.append("complete_not_true")
    expected_pair_map = _cache_pair_map(expected_inputs)
    expected_pairs = {
        (pdb_id, ref_hash)
        for pdb_id, ref_hashes in expected_pair_map.items()
        for ref_hash in ref_hashes
    }
    n_pdbs = len(expected_pair_map)
    if payload.get("n_unique_pdbs") != n_pdbs:
        reasons.append("n_unique_pdbs_mismatch")
    if payload.get("n_reference_alt_pairs") != len(expected_pairs):
        reasons.append("n_reference_alt_pairs_mismatch")
    if payload.get("n_alt_rows") != expected_n_alt_rows:
        reasons.append("n_alt_rows_mismatch")
    results = payload.get("results_by_pdb")
    parse_failures = payload.get("parse_failures")
    if not isinstance(results, dict):
        reasons.append("results_not_object")
        results = {}
    if not isinstance(parse_failures, list):
        reasons.append("parse_failures_not_list")
        parse_failures = []
    missing_pdbs = sorted(set(expected_pair_map) - set(results))
    extra_pdbs = sorted(set(results) - set(expected_pair_map))
    if missing_pdbs:
        reasons.append("results_missing_pdbs")
    if extra_pdbs:
        reasons.append("results_extra_pdbs")
    missing_pairs = 0
    extra_pairs = 0
    result_errors: list[dict[str, Any]] = []
    invalid_entries: list[str] = []
    cif_hashes = expected_inputs.get("cif_actual_sha256_by_pdb_id", {})
    for pdb_id in sorted(set(expected_pair_map) & set(results)):
        entry = results[pdb_id]
        if not isinstance(entry, dict):
            invalid_entries.append(pdb_id)
            continue
        if entry.get("parse_error"):
            result_errors.append({"pdb_id": pdb_id, "parse_error": entry["parse_error"]})
        if entry.get("actual_sha256") != cif_hashes.get(pdb_id):
            invalid_entries.append(f"{pdb_id}:actual_sha256")
        expected_refs = set(expected_pair_map[pdb_id])
        seq_entries = entry.get("reference_sequences")
        if not isinstance(seq_entries, dict):
            invalid_entries.append(f"{pdb_id}:reference_sequences")
            continue
        got_refs = set(seq_entries)
        missing_pairs += len(expected_refs - got_refs)
        extra_pairs += len(got_refs - expected_refs)
        for ref_hash in sorted(expected_refs & got_refs):
            value = seq_entries[ref_hash]
            if not isinstance(value, dict):
                invalid_entries.append(f"{pdb_id}:{ref_hash}")
                continue
            if not isinstance(value.get("strict_matching_chain_auth_ids"), list):
                invalid_entries.append(f"{pdb_id}:{ref_hash}:strict")
            if not isinstance(value.get("tolerant_matching_chain_auth_ids"), list):
                invalid_entries.append(f"{pdb_id}:{ref_hash}:tolerant")
    if invalid_entries:
        reasons.append("result_entries_invalid")
        detail["invalid_result_entries"] = invalid_entries[:20]
        detail["invalid_result_entry_count"] = len(invalid_entries)
    if missing_pairs:
        reasons.append("result_pairs_missing")
    if extra_pairs:
        reasons.append("result_pairs_extra")
    if result_errors != sorted(parse_failures, key=lambda item: str(item.get("pdb_id"))):
        reasons.append("parse_failures_inconsistent")
    if parse_failures:
        reasons.append("parse_failures_present")
    expected_digests = compute_cache_digests(
        expected_rules, expected_inputs, results
    ) if isinstance(results, dict) else {}
    if payload.get("cache_key") != expected_digests.get("cache_key"):
        reasons.append("cache_key_mismatch")
    if payload.get("input_digest") != expected_digests.get("input_digest"):
        reasons.append("input_digest_mismatch")
    if payload.get("result_digest") != expected_digests.get("result_digest"):
        reasons.append("result_digest_mismatch")
    if not isinstance(payload.get("generated_at_utc"), str) or not payload.get("generated_at_utc"):
        reasons.append("generated_at_utc_missing")
    elapsed = payload.get("elapsed_seconds")
    if not isinstance(elapsed, (int, float)) or isinstance(elapsed, bool) or elapsed < 0:
        reasons.append("elapsed_seconds_invalid")
    return {
        "valid": not reasons,
        "reasons": sorted(set(reasons)),
        "missing_fields": missing_fields,
        "rules_differing": rules_diff,
        "input_fields_differing": inputs_diff,
        "missing_pdbs": len(missing_pdbs),
        "extra_pdbs": len(extra_pdbs),
        "missing_pairs": missing_pairs,
        "extra_pairs": extra_pairs,
        "parse_failures_count": len(parse_failures),
        "cache_key": payload.get("cache_key"),
        "input_digest": payload.get("input_digest"),
        "result_digest": payload.get("result_digest"),
        "validated_pdbs": len(set(expected_pair_map) & set(results)),
        "validated_pairs": len(expected_pairs),
    }


def compute_alt_cache(
    cache_inputs: Mapping[str, Any],
    cache_path: Path | str,
    *,
    max_workers: int = 4,
    force_rebuild: bool = False,
) -> dict[str, Any]:
    """Load and validate a cache, or recompute from current CIFs atomically."""
    path = Path(cache_path)
    rules = cache_inputs["rules"]
    inputs = cache_inputs["inputs"]
    n_alt_rows = cache_inputs["diagnostics"]["n_alt_rows"]
    attempts: list[dict[str, Any]] = []
    counters = {"cache_hit": 0, "cache_miss": 0, "cache_invalid": 0, "recomputations": 0}
    payload: dict[str, Any] | None = None
    initial_exists = path.exists()
    initial_validation: dict[str, Any] = {"valid": False, "reasons": []}
    if initial_exists and not force_rebuild:
        try:
            loaded = read_json(path)
            validation = validate_cache_payload(
                loaded,
                expected_rules=rules,
                expected_inputs=inputs,
                expected_n_alt_rows=n_alt_rows,
            )
            initial_validation = validation
            attempts.append({"attempt": "load", "valid": validation["valid"], "reasons": validation["reasons"]})
            if validation["valid"]:
                payload = loaded
                counters["cache_hit"] += 1
            else:
                counters["cache_invalid"] += 1
        except Exception as error:
            initial_validation = {
                "valid": False,
                "reasons": [f"unreadable_or_malformed:{type(error).__name__}", str(error)],
            }
            attempts.append({"attempt": "load", "valid": False, "reasons": initial_validation["reasons"]})
            counters["cache_invalid"] += 1
    elif not initial_exists:
        counters["cache_miss"] += 1
        attempts.append({"attempt": "load", "valid": False, "reasons": ["missing_cache"]})
    else:
        attempts.append({"attempt": "load", "valid": False, "reasons": ["force_rebuild"]})
        counters["cache_invalid"] += 1
    build_performed = False
    if payload is None:
        elapsed_start = time.monotonic()
        pdb_to_refs = cache_inputs["pdb_to_refs"]
        target_sequences = cache_inputs["target_sequences"]
        expected_hashes = cache_inputs["inputs"]["cif_actual_sha256_by_pdb_id"]
        tasks = []
        for pdb_id in sorted(pdb_to_refs):
            ref_map = {h: target_sequences[h] for h in pdb_to_refs[pdb_id]}
            tasks.append(
                (
                    pdb_id,
                    str(ALT_CIF_DIR / f"{pdb_id}.cif.gz"),
                    expected_hashes[pdb_id],
                    ref_map,
                )
            )
        results_by_pdb: dict[str, Any] = {}
        worker_count = max(1, min(int(max_workers), 4, len(tasks) or 1))
        if worker_count == 1:
            for task in tasks:
                item = _alt_cache_worker(task)
                results_by_pdb[item["alt_pdb_id"]] = item
        else:
            with ProcessPoolExecutor(max_workers=worker_count) as executor:
                for item in executor.map(_alt_cache_worker, tasks, chunksize=8):
                    results_by_pdb[item["alt_pdb_id"]] = item
        elapsed = time.monotonic() - elapsed_start
        payload = build_cache_payload_from_results(
            rules=rules,
            inputs=inputs,
            results_by_pdb=results_by_pdb,
            n_alt_rows=n_alt_rows,
            elapsed_seconds=elapsed,
        )
        final_build_validation = validate_cache_payload(
            payload,
            expected_rules=rules,
            expected_inputs=inputs,
            expected_n_alt_rows=n_alt_rows,
        )
        if not final_build_validation["valid"]:
            raise AuditError(
                "freshly built cache failed self-validation: "
                + ",".join(final_build_validation["reasons"])
            )
        write_json_atomic(path, payload)
        build_performed = True
        counters["recomputations"] += 1
        attempts.append(
            {
                "attempt": "recompute",
                "worker_count": worker_count,
                "elapsed_seconds": round(elapsed, 3),
                "valid": True,
                "reasons": [],
            }
        )
    final_validation = validate_cache_payload(
        payload,
        expected_rules=rules,
        expected_inputs=inputs,
        expected_n_alt_rows=n_alt_rows,
    )
    if not final_validation["valid"]:
        raise AuditError(
            "final cache validation failed: " + ",".join(final_validation["reasons"])
        )
    cache_sha256 = sha256_file(path)
    partials = sorted(
        str(p.relative_to(path.parent))
        for p in path.parent.glob(path.name + "*.partial")
    ) if path.parent.exists() else []
    return {
        "cache_path": path,
        "payload": payload,
        "status": (
            "BUILT_MISSING_CACHE"
            if not initial_exists
            else ("BUILT_INVALID_CACHE" if build_performed else "REUSED_VALID_CACHE")
        ),
        "initial_cache_exists": initial_exists,
        "initial_validation": initial_validation,
        "final_validation": final_validation,
        "attempts": attempts,
        "counters": counters,
        "build_performed": build_performed,
        "cache_file_sha256": cache_sha256,
        "cache_file_bytes": path.stat().st_size,
        "ignored_partial_files": partials,
    }


def compare_old_cache(
    old_cache_path: Path | str,
    new_results_by_pdb: Mapping[str, Any],
) -> dict[str, Any]:
    old = read_json(old_cache_path)
    old_results = old.get("results_by_pdb", {})
    mismatches: list[dict[str, Any]] = []
    pair_comparisons = 0
    for pdb_id in sorted(old_results):
        old_entry = old_results[pdb_id]
        new_entry = new_results_by_pdb.get(pdb_id)
        if new_entry is None:
            mismatches.append({"pdb_id": pdb_id, "reason": "pdb_missing_in_new_cache"})
            continue
        old_refs = old_entry.get("reference_sequences", {})
        new_refs = new_entry.get("reference_sequences", {})
        for ref_hash in sorted(old_refs):
            pair_comparisons += 1
            if ref_hash not in new_refs:
                mismatches.append(
                    {"pdb_id": pdb_id, "reference_hash": ref_hash, "reason": "pair_missing_in_new"}
                )
                continue
            for field_name in (
                "strict_matching_chain_auth_ids",
                "tolerant_matching_chain_auth_ids",
            ):
                old_val = sorted(old_refs[ref_hash].get(field_name, []))
                new_val = sorted(new_refs[ref_hash].get(field_name, []))
                if old_val != new_val:
                    mismatches.append(
                        {
                            "pdb_id": pdb_id,
                            "reference_hash": ref_hash,
                            "field": field_name,
                            "old": old_val,
                            "new": new_val,
                        }
                    )
    return {
        "old_cache_path": str(Path(old_cache_path).resolve()),
        "old_cache_sha256": sha256_file(old_cache_path),
        "old_cache_bytes": Path(old_cache_path).stat().st_size,
        "old_schema_id": old.get("schema_id"),
        "old_n_unique_pdbs": old.get("n_unique_pdbs"),
        "old_n_reference_alt_pairs": old.get("n_reference_alt_pairs"),
        "old_results_by_pdb_count": len(old_results),
        "new_n_unique_pdbs": len(new_results_by_pdb),
        "new_n_reference_alt_pairs": sum(
            len(e.get("reference_sequences", {})) for e in new_results_by_pdb.values()
        ),
        "overlap_pair_comparisons": pair_comparisons,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:50],
        "scope_note": (
            "Frozen old cache covers the unresolved47 subset (1,588 PDBs / 1,944 pairs); "
            "the new content-addressed cache covers all 7,233 alt rows (2,179 PDBs / 3,529 pairs)."
        ),
    }


def verify_alt_rows_against_cache(
    alt_rows: Sequence[Mapping[str, str]],
    cache_payload: Mapping[str, Any],
) -> dict[str, Any]:
    _, _, s252 = _lazy_load_old_modules()
    checked = s252.verify_frozen_alt_rows(list(alt_rows), dict(cache_payload))
    return {
        "checked_rows": len(alt_rows),
        "result": checked,
        "mismatch_count": len(checked.get("mismatches", [])) if isinstance(checked, dict) else None,
    }


def run_cache_integrity_tests(
    cache_payload: Mapping[str, Any],
    cache_inputs: Mapping[str, Any],
    cache_computation: Mapping[str, Any],
    work_dir: Path | str,
) -> dict[str, Any]:
    import copy

    rules = cache_inputs["rules"]
    inputs = cache_inputs["inputs"]
    n_alt_rows = cache_inputs["diagnostics"]["n_alt_rows"]
    tests: list[dict[str, Any]] = []

    def check(name: str, payload_variant: Any, *, expect_valid: bool, expected_reason: str | None = None, rules_override=None, inputs_override=None) -> None:
        validation = validate_cache_payload(
            payload_variant,
            expected_rules=rules_override if rules_override is not None else rules,
            expected_inputs=inputs_override if inputs_override is not None else inputs,
            expected_n_alt_rows=n_alt_rows,
        )
        reason_ok = True
        if expected_reason is not None:
            reason_ok = any(expected_reason in r for r in validation["reasons"])
        passed = (validation["valid"] == expect_valid) and reason_ok
        tests.append(
            {
                "name": name,
                "expect_valid": expect_valid,
                "actual_valid": validation["valid"],
                "expected_reason": expected_reason,
                "actual_reasons": validation["reasons"],
                "passed": passed,
            }
        )

    check("valid_payload_accepted", cache_payload, expect_valid=True)

    sample_pdb = sorted(inputs["cif_actual_sha256_by_pdb_id"])[0]
    changed_inputs = copy.deepcopy(inputs)
    changed_inputs["cif_actual_sha256_by_pdb_id"][sample_pdb] = "0" * 64
    check(
        "same_pdb_id_changed_cif_hash_rejected",
        cache_payload,
        expect_valid=False,
        expected_reason="inputs_mismatch",
        inputs_override=changed_inputs,
    )

    changed_inputs_ref = copy.deepcopy(inputs)
    sample_ref = sorted(changed_inputs_ref["reference_sequence_sha256_by_reference_hash"])[0]
    changed_inputs_ref["reference_sequence_sha256_by_reference_hash"][sample_ref] = "1" * 64
    check(
        "changed_reference_sequence_hash_rejected",
        cache_payload,
        expect_valid=False,
        expected_reason="inputs_mismatch",
        inputs_override=changed_inputs_ref,
    )

    changed_rules = copy.deepcopy(rules)
    changed_rules["old_module_sha256"] = "2" * 64
    check(
        "changed_mapping_rule_or_module_hash_rejected",
        cache_payload,
        expect_valid=False,
        expected_reason="rules_mismatch",
        rules_override=changed_rules,
    )

    changed_rules_version = copy.deepcopy(rules)
    changed_rules_version["mapping_rules_version"] = "stage253_tampered_rules_v999"
    check(
        "changed_mapping_version_rejected",
        cache_payload,
        expect_valid=False,
        expected_reason="mapping_rules_version_mismatch",
        rules_override=changed_rules_version,
    )

    tampered_digest = dict(cache_payload)
    tampered_digest["result_digest"] = "f" * 64
    check(
        "tampered_result_digest_rejected",
        tampered_digest,
        expect_valid=False,
        expected_reason="result_digest_mismatch",
    )

    tampered_results = dict(cache_payload)
    tampered_results["results_by_pdb"] = dict(cache_payload["results_by_pdb"])
    first_pdb = sorted(tampered_results["results_by_pdb"])[0]
    mutated_entry = copy.deepcopy(tampered_results["results_by_pdb"][first_pdb])
    mutated_entry["actual_sha256"] = "3" * 64
    tampered_results["results_by_pdb"][first_pdb] = mutated_entry
    check(
        "tampered_result_content_rejected",
        tampered_results,
        expect_valid=False,
        expected_reason="result_digest_mismatch",
    )

    incomplete = dict(cache_payload)
    incomplete["complete"] = False
    check(
        "partial_interrupted_complete_false_rejected",
        incomplete,
        expect_valid=False,
        expected_reason="complete_not_true",
    )

    missing_fields = dict(cache_payload)
    missing_fields.pop("results_by_pdb", None)
    check(
        "partial_interrupted_missing_fields_rejected",
        missing_fields,
        expect_valid=False,
        expected_reason="required_fields_missing",
    )

    stale_schema = dict(cache_payload)
    stale_schema["schema_id"] = "stage252_alt_mapping_audit_v1"
    check(
        "stale_list_only_old_schema_rejected",
        stale_schema,
        expect_valid=False,
        expected_reason="schema_mismatch",
    )

    # Temp/partial leftover is ignored; atomic writer leaves no partial.
    partial_work = Path(work_dir) / "cache_integrity_probe"
    partial_work.mkdir(parents=True, exist_ok=True)
    temp_target = partial_work / "probe.json"
    leftover = partial_work / "probe.json.tmp.leftover.partial"
    leftover.write_text('{"complete": false', encoding="utf-8")
    write_json_atomic(temp_target, {"complete": True, "probe": 1})
    partial_files_after = list(partial_work.glob("*.partial"))
    loaded_after = read_json(temp_target)
    atomic_ok = (
        loaded_after.get("complete") is True
        and leftover.exists()
        and all(p.name.startswith("probe.json.tmp.") for p in partial_files_after)
    )
    tests.append(
        {
            "name": "leftover_temp_ignored_and_atomic_write_preserves_valid_cache",
            "expect_valid": True,
            "actual_valid": atomic_ok,
            "expected_reason": None,
            "actual_reasons": [],
            "passed": bool(atomic_ok),
        }
    )
    # Clean the probe's deliberately created leftover/temp files.
    shutil.rmtree(partial_work, ignore_errors=True)

    counters = cache_computation.get("counters", {})
    counters_ok = all(
        key in counters and isinstance(counters[key], int) and counters[key] >= 0
        for key in ("cache_hit", "cache_miss", "cache_invalid", "recomputations")
    )
    tests.append(
        {
            "name": "cache_hit_miss_invalid_counters_observable",
            "passed": bool(counters_ok),
            "observed_counters": dict(counters),
        }
    )
    return {
        "schema_id": "stage253_cache_integrity_tests_v1",
        "generated_at_utc": utc_now(),
        "cache_path": str(Path(cache_computation["cache_path"]).resolve()),
        "initial_cache_exists": cache_computation["initial_cache_exists"],
        "computed_status": cache_computation["status"],
        "counters": dict(counters),
        "test_count": len(tests),
        "passed_count": sum(1 for t in tests if t.get("passed")),
        "failed_count": sum(1 for t in tests if not t.get("passed")),
        "all_passed": all(t.get("passed") for t in tests),
        "tests": tests,
    }


# ---------------------------------------------------------------------------
# Path regression, manifest, and atomic evidence writing (P1)
# ---------------------------------------------------------------------------


def _manifest_entry(path: Path | str, role: str) -> dict[str, Any]:
    resolved = Path(path).resolve()
    serialized, scope = _root_relative_or_absolute(resolved)
    return {
        "path": serialized,
        "path_scope": scope,
        "role": role,
        "sha256": sha256_file(resolved),
        "bytes": resolved.stat().st_size,
    }


def _resolve_manifest_path(entry: Mapping[str, Any]) -> Path:
    raw = str(entry["path"])
    scope = entry.get("path_scope")
    if scope == "repo_relative":
        return ROOT / raw
    return Path(raw)


def reproduce_old_external_path_bug(work_dir: Path | str) -> dict[str, Any]:
    """Reproduce the frozen s252 build_manifest relative_to(ROOT) failure."""
    import traceback

    _, _, s252 = _lazy_load_old_modules()
    fresh_pre = read_json(FRESH_PRE_PATH)
    fresh_hash_map = {
        pdb_id: entry["sha256"]
        for pdb_id, entry in fresh_pre["new_control_panel_rule"]["cif_provenance"].items()
    }
    probe_parent = Path(work_dir) / "path_bug_probe"
    probe_parent.mkdir(parents=True, exist_ok=True)
    external = Path(tempfile.mkdtemp(prefix="s252_external_probe_", dir="/tmp"))
    try:
        (external / "probe.txt").write_text("probe\n", encoding="utf-8")
        result: dict[str, Any] = {
            "command": f"s252.build_manifest({str(external)!r}, fresh_pre, fresh_hash_map)",
            "external_path": str(external.resolve()),
            "raised": False,
            "exception_type": None,
            "message": None,
            "file": None,
            "line": None,
            "function": None,
            "source_line": None,
            "traceback_tail": [],
        }
        try:
            s252.build_manifest(external, fresh_pre, fresh_hash_map)
        except Exception as error:
            result["raised"] = True
            result["exception_type"] = type(error).__name__
            result["message"] = str(error)
            frames = traceback.extract_tb(error.__traceback__)
            tail_frames = frames[-5:]
            result["traceback_tail"] = [
                {
                    "file": frame.filename,
                    "line": frame.lineno,
                    "function": frame.name,
                    "source": frame.line,
                }
                for frame in tail_frames
            ]
            module_frames = [
                frame for frame in frames if Path(frame.filename).name == S252_MODULE_PATH.name
            ]
            focus = module_frames[-1] if module_frames else frames[-1]
            result["file"] = focus.filename
            result["line"] = focus.lineno
            result["function"] = focus.name
            result["source_line"] = focus.line
        return result
    finally:
        shutil.rmtree(external, ignore_errors=True)


def build_evidence_manifest(
    evidence_dir: Path | str,
    *,
    work_dir: Path | str,
    cache_path: Path | str,
    include_alt_cifs: bool = True,
) -> dict[str, Any]:
    evidence = Path(evidence_dir).resolve()
    work = Path(work_dir).resolve()
    cache = Path(cache_path).resolve()
    evidence_files: list[dict[str, Any]] = []
    for path in sorted(evidence.rglob("*")):
        if not path.is_file():
            continue
        if path.name == "sha256_manifest.json":
            continue
        if path.name.endswith(".partial") or ".tmp." in path.name:
            continue
        evidence_files.append(_manifest_entry(path, "committed_evidence_output"))
    frozen_paths: list[tuple[Path, str]] = [
        (PRE_REG_PATH, "stage253_pre_registration"),
        (PROTOCOL_PATH, "stage253_site_selection_protocol"),
        (OLD_PRE_PATH, "stage25_pre_registration"),
        (OLD_CONTROLS_PATH, "stage25_pocket_controls"),
        (FOLLOWUP_PRE_PATH, "stage251_pre_registration"),
        (NEW_CONTROLS_PATH, "stage251_new_control_results"),
        (ALT_ROWS_PATH, "stage251_alternative_hit_results"),
        (FRESH_PRE_PATH, "stage252_pre_registration"),
        (FRESH_CONTROLS_PATH, "stage252_new_control_results"),
        (UNRESOLVED_ROSTER_PATH, "stage252_unresolved47_roster"),
        (OLD_MODULE_PATH, "frozen_stage25_module"),
        (FOLLOWUP_MODULE_PATH, "frozen_stage251_module"),
        (S252_MODULE_PATH, "frozen_stage252_module"),
        (Path(__file__).resolve(), "stage253_new_audit_module"),
    ]
    # Pre-registration and protocol are also evidence outputs; keep frozen entries too
    # so provenance is explicit even if they are listed in both sections.
    frozen_inputs: list[dict[str, Any]] = []
    seen_frozen: set[Path] = set()
    for path, role in frozen_paths:
        resolved = path.resolve()
        if resolved in seen_frozen:
            continue
        seen_frozen.add(resolved)
        frozen_inputs.append(_manifest_entry(resolved, role))
    old_pre = read_json(OLD_PRE_PATH)
    follow_pre = read_json(FOLLOWUP_PRE_PATH)
    fresh_pre = read_json(FRESH_PRE_PATH)
    old_map, new_map, fresh_map = _control_cif_hash_maps(old_pre, follow_pre, fresh_pre)
    control_cifs: list[dict[str, Any]] = []
    all_control_pdbs = sorted(set(old_map) | set(new_map) | set(fresh_map))
    for pdb_id in all_control_pdbs:
        candidates = []
        if pdb_id in old_map:
            candidates.append(CONTROL_CIF_DIRS["old13"] / f"{pdb_id}.cif.gz")
        if pdb_id in new_map:
            candidates.append(CONTROL_CIF_DIRS["new9"] / f"{pdb_id}.cif.gz")
        if pdb_id in fresh_map:
            candidates.append(CONTROL_CIF_DIRS["fresh9"] / f"{pdb_id}.cif.gz")
        chosen = next((p for p in candidates if p.exists()), candidates[0])
        entry = _manifest_entry(chosen, "fresh_control_cif")
        expected = (
            old_map.get(pdb_id)
            or new_map.get(pdb_id)
            or fresh_map.get(pdb_id)
        )
        entry["pdb_id"] = pdb_id
        entry["expected_sha256_match"] = entry["sha256"] == expected
        control_cifs.append(entry)
    alt_cifs: list[dict[str, Any]] = []
    if include_alt_cifs:
        alt_expected = dict(
            follow_pre["followup_scope"]["alternative_prior_pdbs"]["alt_cif_sha256"]
        )
        for pdb_id in sorted(alt_expected):
            alt_path = ALT_CIF_DIR / f"{pdb_id}.cif.gz"
            entry = _manifest_entry(alt_path, "frozen_alternative_cif")
            entry["pdb_id"] = pdb_id
            entry["expected_sha256_match"] = entry["sha256"] == alt_expected[pdb_id]
            alt_cifs.append(entry)
    work_artifacts = [_manifest_entry(cache, "content_addressed_alt_mapping_cache")]
    manifest = {
        "schema_id": "stage253_sha256_manifest_v1",
        "generated_at_utc": utc_now(),
        "repo_root": str(ROOT.resolve()),
        "evidence_dir": {
            "path": _root_relative_or_absolute(evidence)[0],
            "path_scope": _root_relative_or_absolute(evidence)[1],
        },
        "work_dir": {
            "path": _root_relative_or_absolute(work)[0],
            "path_scope": _root_relative_or_absolute(work)[1],
        },
        "pre_registration_sha256": sha256_file(PRE_REG_PATH),
        "protocol_sha256": sha256_file(PROTOCOL_PATH),
        "files": evidence_files,
        "frozen_inputs": frozen_inputs,
        "control_cifs": control_cifs,
        "frozen_alt_cifs": alt_cifs,
        "work_artifacts": work_artifacts,
        "counts": {
            "evidence_output_files": len(evidence_files),
            "frozen_inputs": len(frozen_inputs),
            "control_cifs": len(control_cifs),
            "frozen_alt_cifs": len(alt_cifs),
            "work_artifacts": len(work_artifacts),
        },
        "manifest_self_excluded": True,
    }
    return manifest


def verify_evidence_manifest(
    evidence_dir: Path | str,
    manifest: Mapping[str, Any],
    *,
    check_extra_evidence_files: bool = True,
) -> dict[str, Any]:
    evidence = Path(evidence_dir).resolve()
    sections = {
        "files": manifest.get("files", []),
        "frozen_inputs": manifest.get("frozen_inputs", []),
        "control_cifs": manifest.get("control_cifs", []),
        "frozen_alt_cifs": manifest.get("frozen_alt_cifs", []),
        "work_artifacts": manifest.get("work_artifacts", []),
    }
    mismatches: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    checked_files = 0
    checked_bytes = 0
    section_counts: dict[str, int] = {}
    expected_evidence_paths: set[Path] = set()
    for section, entries in sections.items():
        section_counts[section] = len(entries)
        for entry in entries:
            resolved = _resolve_manifest_path(entry).resolve()
            if section == "files":
                expected_evidence_paths.add(resolved)
            if not resolved.exists():
                missing.append(
                    {"section": section, "path": entry.get("path"), "role": entry.get("role")}
                )
                continue
            actual_sha = sha256_file(resolved)
            actual_bytes = resolved.stat().st_size
            checked_files += 1
            checked_bytes += actual_bytes
            if actual_sha != entry.get("sha256") or actual_bytes != entry.get("bytes"):
                mismatches.append(
                    {
                        "section": section,
                        "path": entry.get("path"),
                        "role": entry.get("role"),
                        "expected_sha256": entry.get("sha256"),
                        "actual_sha256": actual_sha,
                        "expected_bytes": entry.get("bytes"),
                        "actual_bytes": actual_bytes,
                    }
                )
    extra: list[str] = []
    if check_extra_evidence_files and evidence.exists():
        actual_evidence_paths = {
            p.resolve()
            for p in evidence.rglob("*")
            if p.is_file()
            and p.name != "sha256_manifest.json"
            and not p.name.endswith(".partial")
            and ".tmp." not in p.name
        }
        extra = sorted(
            str(p) for p in (actual_evidence_paths - expected_evidence_paths)
        )
    return {
        "ok": not mismatches and not missing and not extra,
        "mismatch_count": len(mismatches),
        "missing_count": len(missing),
        "extra_count": len(extra),
        "checked_files": checked_files,
        "checked_bytes": checked_bytes,
        "section_counts": section_counts,
        "mismatches": mismatches[:20],
        "missing": missing[:20],
        "extra": extra[:20],
    }


def _read_evidence_sha_manifest(evidence_dir: Path | str) -> dict[str, Any]:
    return read_json(Path(evidence_dir) / "sha256_manifest.json")


def _write_core_outputs(
    evidence_dir: Path | str,
    *,
    work_dir: Path | str,
    world: ControlWorld,
    evaluations: Mapping[str, Any],
    decision_rows: Sequence[Mapping[str, Any]],
    link_rows: Sequence[Mapping[str, Any]],
    cache_inputs: Mapping[str, Any],
    cache_computation: Mapping[str, Any],
    old_cache_comparison: Mapping[str, Any],
    alt_row_verification: Mapping[str, Any],
    cache_integrity_tests: Mapping[str, Any],
    regression_child: bool = False,
) -> dict[str, Any]:
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    inventory_rows = build_inventory_rows(world)
    candidate_rows = evaluations["candidate_rows"]
    write_tsv(
        evidence / "ligand_position_inventory.tsv",
        inventory_rows,
        INVENTORY_FIELDS,
    )
    write_tsv(
        evidence / "position_candidate_calls.tsv",
        candidate_rows,
        CANDIDATE_FIELDS,
    )
    write_tsv(
        evidence / "ligand_position_decision_changes.tsv",
        [dict(row) for row in decision_rows],
        DECISION_FIELDS,
    )
    write_tsv(
        evidence / "control_link_table.tsv",
        [dict(row) for row in link_rows],
        CONTROL_LINK_FIELDS,
    )
    # Duplicate position report.
    duplicate_report = dict(world.duplicate_report)
    duplicate_report.update(
        {
            "schema_id": "stage253_duplicate_position_report_v1",
            "generated_at_utc": utc_now(),
            "n_structures": len(world.pdb_paths),
            "n_inventory_instances": len(world.all_instances),
            "n_duplicate_groups": (
                len(duplicate_report.get("linear_duplicate_groups", []))
                + len(duplicate_report.get("spatial_duplicate_groups", []))
            ),
            "pair_membership_counts": {
                pdb: sorted(membership)
                for pdb, membership in sorted(world.pair_membership.items())
            },
        }
    )
    write_json(evidence / "duplicate_position_report.json", duplicate_report)

    # Cache audit (metadata only; no full results_by_pdb dump).
    cache_payload = cache_computation["payload"]
    cache_payload_summary = {
        "schema_id": cache_payload.get("schema_id"),
        "mapping_rules_version": cache_payload.get("mapping_rules_version"),
        "cache_key": cache_payload.get("cache_key"),
        "input_digest": cache_payload.get("input_digest"),
        "result_digest": cache_payload.get("result_digest"),
        "rules": cache_payload.get("rules"),
        "complete": cache_payload.get("complete"),
        "n_unique_pdbs": cache_payload.get("n_unique_pdbs"),
        "n_reference_alt_pairs": cache_payload.get("n_reference_alt_pairs"),
        "n_alt_rows": cache_payload.get("n_alt_rows"),
        "parse_failures": cache_payload.get("parse_failures"),
        "generated_at_utc": cache_payload.get("generated_at_utc"),
        "elapsed_seconds": cache_payload.get("elapsed_seconds"),
    }
    cache_audit = {
        "schema_id": "stage253_alt_mapping_cache_audit_v1",
        "generated_at_utc": utc_now(),
        "exploratory_post_hoc_audit": True,
        "old_cache": {
            "path": str(OLD_CACHE_PATH.resolve()),
            "schema_id": "stage252_alt_mapping_audit_v1",
            "known_validation_weakness": (
                "old cache only checks unique_pdbs and schema_id; mtime/only-list cache "
                "topology is insufficient and unsafe to reuse"
            ),
            "unchanged_sha256": sha256_file(OLD_CACHE_PATH),
            "comparison": dict(old_cache_comparison),
        },
        "preregistered_recompute_scope_note": (
            "pre-registration text records old cache's unresolved47 subset (1,588 PDBs / "
            "1,944 reference-alt pairs) alongside the full 7,233 alt rows; this audit "
            "recomputed the full alt-row scope (2,179 PDBs / 3,529 pairs) to avoid leaving "
            "any alt row unverified"
        ),
        "full_alt_row_scope": {
            "n_alt_rows": cache_inputs["diagnostics"]["n_alt_rows"],
            "n_unique_pdbs": cache_inputs["diagnostics"]["n_unique_pdbs"],
            "n_reference_alt_pairs": cache_inputs["diagnostics"]["n_reference_alt_pairs"],
            "input_diagnostics": cache_inputs["diagnostics"],
        },
        "new_cache": {
            "path": str(Path(cache_computation["cache_path"]).resolve()),
            "cache_file_sha256": cache_computation["cache_file_sha256"],
            "cache_file_bytes": cache_computation["cache_file_bytes"],
            "status": cache_computation["status"],
            "build_performed": cache_computation["build_performed"],
            "counters": cache_computation["counters"],
            "attempts": cache_computation["attempts"],
            "initial_validation": cache_computation["initial_validation"],
            "final_validation": cache_computation["final_validation"],
            "ignored_partial_files": cache_computation["ignored_partial_files"],
            "payload_summary": cache_payload_summary,
        },
        "validation_rules_applied": read_json(PRE_REG_PATH)["p1_cache_path_rules"][
            "validation_rules"
        ],
        "frozen_alt_row_verification": dict(alt_row_verification),
    }
    write_json(evidence / "alt_mapping_cache_audit.json", cache_audit)
    write_json(evidence / "cache_integrity_tests.json", cache_integrity_tests)

    pair_summaries = _build_pair_summaries(
        world,
        evaluations,
        decision_rows,
        link_rows,
        cache_audit,
    )
    write_json(evidence / "pocket_audit_summary.json", pair_summaries)
    write_korean_report(evidence / "REPORT.ko.md", pair_summaries)

    if regression_child:
        path_log = {
            "schema_id": "stage253_path_regression_log_v1",
            "generated_at_utc": utc_now(),
            "mode": "external_regression_child",
            "status": "EXTERNAL_CHILD_COMPLETE",
            "old_bug_reproduction": "skipped_in_child_by_design",
        }
        write_json(evidence / "path_regression_log.json", path_log)
    return {
        "inventory_rows": inventory_rows,
        "candidate_rows": candidate_rows,
        "decision_rows": decision_rows,
        "link_rows": link_rows,
        "pair_summaries": pair_summaries,
    }


def _build_pair_summaries(
    world: ControlWorld,
    evaluations: Mapping[str, Any],
    decision_rows: Sequence[Mapping[str, Any]],
    link_rows: Sequence[Mapping[str, Any]],
    cache_audit: Mapping[str, Any],
) -> dict[str, Any]:
    pair_results = evaluations["pair_results"]
    rows: list[dict[str, Any]] = []
    status_counts = Counter()
    call_counts = Counter()
    site_status_counts = Counter()
    multi_position_pairs: list[dict[str, Any]] = []
    unknown_ambiguous_pairs: list[dict[str, Any]] = []
    for pair in world.pairs:
        result = pair_results[pair["pair_id"]]["result"]
        q = result["q"]
        r = result["r"]
        row = {
            "pair_id": pair["pair_id"],
            "panel_id": pair["panel_id"],
            "group": pair["group"],
            "query_pdb": pair["query_pdb"],
            "reference_pdb": pair["reference_pdb"],
            "query_target_ccd": pair["query_target_ccd"],
            "reference_target_ccd": pair["reference_target_ccd"],
            "query_site_count": q.get("n_physical_sites"),
            "reference_site_count": r.get("n_physical_sites"),
            "query_site_status": q.get("status"),
            "reference_site_status": r.get("status"),
            "current_site_rule_status": result["current_status"],
            "current_site_rule_call": result["current_call"],
            "frozen_legacy_official_call": pair.get("observed_call"),
            "frozen_legacy_expected_call": pair.get("expected_call"),
            "frozen_gate_pass": pair.get("gate_pass"),
            "candidate_count": len(result.get("candidates", [])),
            "candidate_calls": sorted(
                {str(c.get("primary_call")) for c in result.get("candidates", [])}
            ),
            "candidate_overlaps": sorted(
                {
                    _format_overlap(c.get("primary_pocket_overlap"))
                    for c in result.get("candidates", [])
                    if c.get("primary_pocket_overlap") not in {None, "", "NA"}
                }
            ),
            "selected_site_combos": result.get("selected_site_combos", []),
        }
        rows.append(row)
        status_counts[result["current_status"]] += 1
        call_counts[str(result["current_call"])] += 1
        site_status_counts[f"{pair['pair_id']}:query:{q.get('status')}"] += 1
        site_status_counts[f"{pair['pair_id']}:reference:{r.get('status')}"] += 1
        if (q.get("n_physical_sites") or 0) > 1 or (r.get("n_physical_sites") or 0) > 1:
            multi_position_pairs.append(
                {
                    "pair_id": pair["pair_id"],
                    "query_pdb": pair["query_pdb"],
                    "reference_pdb": pair["reference_pdb"],
                    "query_sites": q.get("n_physical_sites"),
                    "reference_sites": r.get("n_physical_sites"),
                    "status": result["current_status"],
                    "candidate_calls": row["candidate_calls"],
                }
            )
        if result["current_status"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION":
            unknown_ambiguous_pairs.append(
                {
                    "pair_id": pair["pair_id"],
                    "query_pdb": pair["query_pdb"],
                    "reference_pdb": pair["reference_pdb"],
                    "query_site_count": q.get("n_physical_sites"),
                    "reference_site_count": r.get("n_physical_sites"),
                    "candidate_calls": row["candidate_calls"],
                }
            )
    decision_changes = [dict(row) for row in decision_rows if parse_bool_flag(row.get("decision_change"))]
    p02 = evaluations.get("p02_role_alternative", {})
    n15_rows = [
        dict(row)
        for row in evaluations["candidate_rows"]
        if row.get("pair_id") == "N_15" and row.get("site_scope") != "role_alternative"
    ]
    n15_detail = []
    for row in n15_rows:
        n15_detail.append(
            {
                "reference_site_id": row.get("reference_site_id"),
                "reference_site_auth_seq_id": row.get("reference_site_auth_seq_id"),
                "reference_site_altloc": row.get("reference_site_altloc"),
                "reference_site_annotations": row.get("reference_site_annotations"),
                "query_site_auth_seq_id": row.get("query_site_auth_seq_id"),
                "query_chain": row.get("query_chain"),
                "reference_chain": row.get("reference_chain"),
                "primary_call": row.get("primary_call"),
                "primary_pocket_overlap": row.get("primary_pocket_overlap"),
                "query_contact_count": row.get("query_contact_count"),
                "reference_contact_count": row.get("reference_contact_count"),
                "n_resolved_ca_pairs": row.get("n_resolved_ca_pairs"),
                "ca_rmsd_angstrom": row.get("ca_rmsd_angstrom"),
                "domain_structurally_supported": row.get("domain_structurally_supported"),
                "chain_pairing_ambiguous": row.get("chain_pairing_ambiguous"),
            }
        )
    p02_rows = [
        dict(row)
        for row in evaluations["candidate_rows"]
        if row.get("pair_id") == "P_02"
    ]
    p02_detail = {
        "primary_reference_ccd": "NAP",
        "role_alternative_reference_ccd": "FOL",
        "role_alternative_summary": {
            k: v for k, v in p02.items() if k not in {"rows", "result"}
        },
        "role_alternative_result": p02.get("result"),
        "base_pair_candidates": [
            {
                "site_scope": row.get("site_scope"),
                "query_site_auth_seq_id": row.get("query_site_auth_seq_id"),
                "query_chain": row.get("query_chain"),
                "reference_chain": row.get("reference_chain"),
                "reference_site_id": row.get("reference_site_id"),
                "reference_site_auth_seq_id": row.get("reference_site_auth_seq_id"),
                "primary_call": row.get("primary_call"),
                "primary_pocket_overlap": row.get("primary_pocket_overlap"),
                "query_contact_count": row.get("query_contact_count"),
                "reference_contact_count": row.get("reference_contact_count"),
                "n_resolved_ca_pairs": row.get("n_resolved_ca_pairs"),
                "ca_rmsd_angstrom": row.get("ca_rmsd_angstrom"),
                "chain_pairing_ambiguous": row.get("chain_pairing_ambiguous"),
            }
            for row in p02_rows
            if row.get("site_scope") == "primary_selection"
        ],
        "role_alternative_candidates": [
            {
                "site_scope": row.get("site_scope"),
                "query_site_auth_seq_id": row.get("query_site_auth_seq_id"),
                "query_chain": row.get("query_chain"),
                "reference_chain": row.get("reference_chain"),
                "reference_site_id": row.get("reference_site_id"),
                "reference_site_auth_seq_id": row.get("reference_site_auth_seq_id"),
                "primary_call": row.get("primary_call"),
                "primary_pocket_overlap": row.get("primary_pocket_overlap"),
                "query_contact_count": row.get("query_contact_count"),
                "reference_contact_count": row.get("reference_contact_count"),
                "n_resolved_ca_pairs": row.get("n_resolved_ca_pairs"),
                "ca_rmsd_angstrom": row.get("ca_rmsd_angstrom"),
                "chain_pairing_ambiguous": row.get("chain_pairing_ambiguous"),
            }
            for row in p02_rows
            if row.get("site_scope") == "role_alternative"
        ],
        "note": (
            "FOL at 1RX2 residue 161 is evaluated only as role-alternative sensitivity; "
            "it never replaces the primary registered NAP site at residue 164."
        ),
    }
    return {
        "schema_id": "stage253_pocket_audit_summary_v1",
        "generated_at_utc": utc_now(),
        "status": "READY_FOR_CENTRAL_REVIEW",
        "exploratory_post_hoc_audit": True,
        "not_independent_validation": True,
        "independent_validation_note": (
            "Existing 31 control pairs are exploratory post-hoc evidence only; "
            "independent validation requires a separate future pre-registration."
        ),
        "official_control_results_preserved": True,
        "non_sealing_guard": non_sealing_guard(),
        "pair_count": len(world.pairs),
        "file_counts": {
            "inventory_rows": len(build_inventory_rows(world)),
            "candidate_rows": len(evaluations["candidate_rows"]),
            "decision_rows": len(decision_rows),
            "link_rows": len(link_rows),
        },
        "control_panel_counts": dict(Counter(pair["panel_id"] for pair in world.pairs)),
        "gate_pass_counts": dict(
            Counter(str(pair.get("gate_pass")).lower() for pair in world.pairs)
        ),
        "site_rule_status_counts": dict(status_counts),
        "site_rule_call_counts": dict(call_counts),
        "decision_change_count": len(decision_changes),
        "decision_changes": decision_changes,
        "multi_position_pairs": multi_position_pairs,
        "unknown_ambiguous_pairs": unknown_ambiguous_pairs,
        "n15_independent_site_reproduction": n15_detail,
        "p02_role_alternative": p02_detail,
        "frozen_official_failures_preserved": sorted(
            pair["pair_id"] for pair in world.pairs if not pair.get("gate_pass")
        ),
        "pair_summaries": rows,
        "cache_audit_overview": {
            "old_cache_comparison": cache_audit["old_cache"]["comparison"],
            "frozen_alt_row_verification": cache_audit["frozen_alt_row_verification"],
            "new_cache_status": cache_audit["new_cache"]["status"],
            "counters": cache_audit["new_cache"]["counters"],
            "cache_key": cache_audit["new_cache"]["payload_summary"]["cache_key"],
            "input_digest": cache_audit["new_cache"]["payload_summary"]["input_digest"],
            "result_digest": cache_audit["new_cache"]["payload_summary"]["result_digest"],
        },
    }


def write_korean_report(path: Path | str, summary: Mapping[str, Any]) -> None:
    lines: list[str] = []
    lines.append("# Stage 2.5.3 W2 다중 위치 리간드 선택·캐시·경로 감사 보고서")
    lines.append("")
    lines.append("- 상태: **READY_FOR_CENTRAL_REVIEW**")
    lines.append("- 성격: 사전등록된 **탐색적 사후 감사(post-hoc exploratory audit)**이며 독립 검증이 아닙니다.")
    lines.append(
        "- 기존 31개 대조군 쌍의 동결 공식 판정과 실패는 보존했습니다. 독립 검증은 별도 사전등록이 필요합니다."
    )
    lines.append(
        "- 비봉인: `locked_v1` 부재, `vault_sealed=false`, `STAGE2_TRAINING_AUTHORIZED=false`, "
        "`G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`, 5개 claim flag=false 유지."
    )
    lines.append("")
    lines.append("## 1. 입력·분모")
    lines.append(
        f"- 대조군 쌍 {summary['pair_count']}개, 패널별 {summary['control_panel_counts']}, "
        f"동결 gate_pass 분포 {summary['gate_pass_counts']}."
    )
    lines.append(
        f"- 리간드 인스턴스 재고 {summary['file_counts']['inventory_rows']}행, "
        f"후보 위치-쌍 평가 {summary['file_counts']['candidate_rows']}행, "
        f"결정변화 표 {summary['file_counts']['decision_rows']}행, "
        f"대조군 연결표 {summary['file_counts']['link_rows']}행."
    )
    lines.append(
        f"- {summary['file_counts']['inventory_rows']}개 전체 리간드 인스턴스의 "
        "model/chain/CCD/residue/icode/altloc/occupancy는 "
        "`ligand_position_inventory.tsv`에, 위치·쌍 선택 사유(`selection_reason`)는 "
        "`position_candidate_calls.tsv`와 `ligand_position_decision_changes.tsv`에 빠짐없이 기록했습니다."
    )
    lines.append(
        f"- 동결 공식 실패 보존: {', '.join(summary['frozen_official_failures_preserved'])}."
    )
    lines.append("")
    lines.append("## 2. 위치 선택 규칙 감사")
    lines.append(
        f"- 사이트 규칙 상태 집계: `{json.dumps(summary['site_rule_status_counts'], ensure_ascii=False, sort_keys=True)}`."
    )
    lines.append(
        f"- 사이트 규칙 관측 call 집계: `{json.dumps(summary['site_rule_call_counts'], ensure_ascii=False, sort_keys=True)}`."
    )
    lines.append(
        f"- decision_change=true 쌍: {summary['decision_change_count']}개 ("
        + ", ".join(row["pair_id"] for row in summary["decision_changes"])
        + "). "
        "공식 관측/기대/게이트 값은 덮어쓰지 않고 별도 민감도 열로만 표시했습니다."
    )
    lines.append(
        f"- 다중 위치 후보 쌍 {len(summary['multi_position_pairs'])}개: "
        + ", ".join(
            f"{item['pair_id']}({item['query_pdb']} {item['query_sites']} vs "
            f"{item['reference_pdb']} {item['reference_sites']} → {item['status']})"
            for item in summary["multi_position_pairs"]
        )
        + "."
    )
    lines.append(
        "- 다중 위치에서 주석으로 유일 사이트를 결정할 수 없고 후보 call이 갈리면 "
        "기하·접촉 수·관측 결과로 tie-break하지 않고 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`으로 보존했습니다."
    )
    lines.append("")
    lines.append("### N_15 독립 재현 (1HA2 SWF vs 2BXM IMN 2001/2002)")
    if not summary["n15_independent_site_reproduction"]:
        lines.append("- N_15 후보 행이 없습니다.")
    for row in summary["n15_independent_site_reproduction"]:
        lines.append(
            f"- 2BXM IMN residue {row['reference_site_auth_seq_id']} "
            f"(site_id={row['reference_site_id']}): call `{row['primary_call']}`, "
            f"overlap `{row['primary_pocket_overlap']}`, contacts "
            f"query/ref={row['query_contact_count']}/{row['reference_contact_count']}, "
            f"resolved CA={row['n_resolved_ca_pairs']}, RMSD={row['ca_rmsd_angstrom']} Å, "
            f"domain_supported={row['domain_structurally_supported']}."
        )
    lines.append(
        "- 사전등록 감사 질문의 정확한 수치(2001·2002 각각의 overlap/RMSD/접촉 수)를 "
        "공식 판정과 분리해 위에 기록했습니다."
    )
    lines.append("")
    lines.append("### P_02 NAP/FOL 역할 분리 (4DFR MTX vs 1RX2 NAP/FOL)")
    p02 = summary["p02_role_alternative"]
    lines.append(
        "- 실험 맥락: E. coli DHFR에서 MTX와 NADPH/folate가 동일 활성부위를 공유합니다. "
        "1RX2의 NAP를 동결 사전등록 primary로 유지하고, FOL은 역할 대안 민감도로만 평가합니다."
    )
    for row in p02.get("base_pair_candidates", []):
        lines.append(
            f"- 기준 primary(NAP) 후보: scope={row['site_scope']}, "
            f"query_site={row.get('query_site_auth_seq_id')}, chains={row.get('query_chain')}/{row.get('reference_chain')}, "
            f"ref_site={row['reference_site_auth_seq_id']}, "
            f"call=`{row['primary_call']}`, overlap=`{row['primary_pocket_overlap']}`, "
            f"contacts={row['query_contact_count']}/{row['reference_contact_count']}, "
            f"RMSD={row['ca_rmsd_angstrom']} Å."
        )
    for row in p02.get("role_alternative_candidates", []):
        lines.append(
            f"- 역할 대안 FOL 후보: scope={row['site_scope']}, "
            f"query_site={row.get('query_site_auth_seq_id')}, chains={row.get('query_chain')}/{row.get('reference_chain')}, "
            f"ref_site={row['reference_site_auth_seq_id']}, "
            f"call=`{row['primary_call']}`, overlap=`{row['primary_pocket_overlap']}`, "
            f"contacts={row['query_contact_count']}/{row['reference_contact_count']}, "
            f"RMSD={row['ca_rmsd_angstrom']} Å."
        )
    lines.append("- " + str(p02.get("note", "")))
    lines.append(
        "- 역할 대안 FOL 후보는 SUPPORTED를 보이지만 공식 primary NAP 판정(PARTIAL 실패)은 "
        "덮어쓰지 않으며, 사전등록 민감도 규칙에 따라 P_02의 decision_change=true 근거로만 기록합니다."
    )
    lines.append("")
    lines.append("## 3. 31개 대조군 쌍 전체 요약")
    lines.append(
        "동결 공식 판정·기대값·게이트와 별도로 계산한 사이트 규칙 상태/호출을 "
        "31개 쌍 모두에 대해 기록합니다. 모든 후보 조합의 접촉 잔기, 선택 사유, "
        "overlap, chain/domain 지표는 아래 4절과 `position_candidate_calls.tsv`에 있습니다."
    )
    lines.append("")
    lines.append(
        "| pair | group | query -> reference | target CCD (q/r) | sites (q/r) | "
        "query/reference site status | rule status | rule call | candidates | "
        "frozen gate | decision_change |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    decision_change_ids = {
        row["pair_id"] for row in summary.get("decision_changes", [])
    }
    for row in summary.get("pair_summaries", []):
        sites = (
            f"{row['query_site_count']}/{row['reference_site_count']}"
        )
        ccds = (
            f"{row['query_target_ccd'] or 'NA'}/"
            f"{row['reference_target_ccd'] or 'NA'}"
        )
        lines.append(
            "| "
            + " | ".join(
                str(value)
                for value in (
                    row["pair_id"],
                    row["group"],
                    f"{row['query_pdb']} -> {row['reference_pdb']}",
                    ccds,
                    sites,
                    f"{row['query_site_status']}/{row['reference_site_status']}",
                    row["current_site_rule_status"],
                    row["current_site_rule_call"],
                    row["candidate_count"],
                    "PASS" if row["frozen_gate_pass"] else "FAIL",
                    "true" if row["pair_id"] in decision_change_ids else "false",
                )
            )
            + " |"
        )
    lines.append("")
    lines.append("## 4. 후보별 위치·접촉·선택 사유 상세")
    candidate_tsv = Path(path).parent / "position_candidate_calls.tsv"
    if candidate_tsv.exists():
        with candidate_tsv.open(encoding="utf-8", newline="") as handle:
            candidate_rows = list(csv.DictReader(handle, delimiter="\t"))
        lines.append(
            f"전체 {len(candidate_rows)}개 후보 위치-쌍(primary 선택 + multi-position "
            "전수 조합 + P_02 역할 대안)의 접촉 잔기, 선택 사유, overlap, domain 지표, "
            "호출을 아래에 모두 나열합니다. 원본 수치와 추가 열은 "
            "`position_candidate_calls.tsv`와 `ligand_position_decision_changes.tsv`에 "
            "그대로 보존했습니다."
        )
        lines.append("")
        lines.append(
            "| pair | scope | sel | query site/chain | reference site/chain | "
            "contacts q/r | query contact residues | reference contact residues | "
            "overlap | RMSD | resolved CA | alignment fraction | CA<=5 fraction | "
            "chain ambiguous | call | selection_reason |"
        )
        lines.append(
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"
        )
        for row in candidate_rows:
            def _cell(value: Any) -> str:
                return str(value or "").replace("|", "/").replace("\n", " ")

            query_site = (
                f"{row.get('query_site_auth_seq_id', '')}"
                f"{row.get('query_site_ins_code', '')}"
                f"/{row.get('query_chain', '')}"
                f" (alt={row.get('query_site_altloc', '') or 'blank'})"
            )
            reference_site = (
                f"{row.get('reference_site_auth_seq_id', '')}"
                f"{row.get('reference_site_ins_code', '')}"
                f"/{row.get('reference_chain', '')}"
                f" (alt={row.get('reference_site_altloc', '') or 'blank'})"
            )
            lines.append(
                "| "
                + " | ".join(
                    _cell(value)
                    for value in (
                        row.get("pair_id", ""),
                        row.get("site_scope", ""),
                        row.get("selected_for_primary", ""),
                        query_site,
                        reference_site,
                        (
                            f"{row.get('query_contact_count', '')}/"
                            f"{row.get('reference_contact_count', '')}"
                        ),
                        row.get("query_contact_residues", ""),
                        row.get("reference_contact_residues", ""),
                        row.get("primary_pocket_overlap", ""),
                        row.get("ca_rmsd_angstrom", ""),
                        row.get("n_resolved_ca_pairs", ""),
                        row.get("alignment_fraction_resolved", ""),
                        row.get("fraction_ca_within_5A", ""),
                        row.get("chain_pairing_ambiguous", ""),
                        row.get("primary_call", ""),
                        row.get("selection_reason", ""),
                    )
                )
                + " |"
            )
    else:
        lines.append(
            "- `position_candidate_calls.tsv`가 없어 후보 상세 표를 생략했습니다."
        )
    lines.append("")
    lines.append("## 5. 내용 주소 캐시 감사")
    cache = summary["cache_audit_overview"]
    old = cache["old_cache_comparison"]
    lines.append(
        "- 구 캐시 취약점: schema/unique_pdbs만 확인하고 CIF 해시·참조 서열 해시·규칙 버전·"
        "결과 다이제스트를 묶지 않아 동일 ID의 다른 좌표나 규칙 변경을 재사용할 수 있었습니다."
    )
    lines.append(
        f"- 신 캐시 상태: `{cache['new_cache_status']}`, 카운터 `{json.dumps(cache['counters'], ensure_ascii=False, sort_keys=True)}`."
    )
    lines.append(
        f"- cache_key=`{cache['cache_key']}`, input_digest=`{cache['input_digest']}`, "
        f"result_digest=`{cache['result_digest']}`."
    )
    lines.append(
        f"- 구 동결 캐시는 unresolved47 부분집합 {old['old_n_unique_pdbs']} PDB / "
        f"{old['old_n_reference_alt_pairs']} 쌍을 덮었고, 신 캐시는 전체 alt 행 "
        f"{old['new_n_unique_pdbs']} PDB / {old['new_n_reference_alt_pairs']} 쌍을 다시 계산했습니다. "
        f"중복 비교 {old['overlap_pair_comparisons']}쌍, mismatch={old['mismatch_count']}."
    )
    frozen = cache["frozen_alt_row_verification"]
    lines.append(
        f"- 동결 alt 행 검증: checked_rows={frozen['checked_rows']}, "
        f"mismatch_count={frozen['mismatch_count']}."
    )
    lines.append(
        "- 검증 규칙(동일 PDB ID의 CIF 해시 변경, 참조 서열 해시 변경, 규칙/모듈 해시 변경, "
        "digest/필드 변조, complete=false/부분 파일, 구 스키마 거부, 정상 재사용·누락 시 재계산, "
        "원자적 쓰기, hit/miss/invalid 카운터)은 `cache_integrity_tests.json`에 기록했습니다."
    )
    lines.append("")
    lines.append("## 6. 경로 회귀 감사")
    log_path = Path(path).parent / "path_regression_log.json"
    if log_path.exists():
        log = read_json(log_path)
        lines.append(
            f"- 구 `build_manifest` 외부 경로 ValueError 재현: raised={log.get('old_bug_reproduction', {}).get('raised')}, "
            f"exception={log.get('old_bug_reproduction', {}).get('exception_type')}, "
            f"file={log.get('old_bug_reproduction', {}).get('file')}, "
            f"line={log.get('old_bug_reproduction', {}).get('line')}, "
            f"function={log.get('old_bug_reproduction', {}).get('function')}."
        )
        eq = log.get("internal_external_equivalence", {})
        lines.append(
            f"- 신 경로 규칙: 내부/외부 실행 모두 exit code "
            f"{eq.get('internal_exit_code')}/{eq.get('external_exit_code')}, "
            f"동일 출력 파일 집합={eq.get('same_output_filenames')}, "
            f"4개 결정 TSV 바이트 동일={eq.get('decision_tables_byte_identical')}, "
            f"임시 내부 manifest 검증(자식 실행 직전) mismatch/missing/extra="
            f"{eq.get('internal_manifest_verification', {}).get('mismatch_count')}/"
            f"{eq.get('internal_manifest_verification', {}).get('missing_count')}/"
            f"{eq.get('internal_manifest_verification', {}).get('extra_count')}."
        )
        lines.append(
            "- 최종 `sha256_manifest.json`은 경로 로그·보고서 갱신 뒤 다시 생성해 검증하며, "
            "자기 자신은 manifest에 포함할 수 없으므로 최종 검증 결과는 실행 영수증과 작업 폴더의 "
            "`manifest_verification_final.json`에 기록합니다."
        )
    else:
        lines.append("- 외부 경로 자식 실행에서는 경로 회귀 로그를 부모 감사 실행에서 기록합니다.")
    lines.append("")
    lines.append("## 7. 한계와 정직한 경계")
    lines.append(
        "- 31개 기존 대조군은 사후 탐색적 감사용이며 독립 검증 표본이 아닙니다. "
        "임계값·대조군 기대값·공식 실패 판정은 변경하지 않았습니다."
    )
    lines.append(
        "- 다중 위치에서 구조 주석이 부족한 경우 `UNKNOWN`으로 남겼고, 동일 call로 수렴한 경우에만 "
        "`OK_MULTI_POSITION_STABLE`로 기록했습니다. 어떤 기하/접촉/결과 기반 tie-break도 사용하지 않았습니다."
    )
    lines.append(
        "- 구 캐시 커버리지(1,588 PDB/1,944쌍, unresolved47 부분집합)와 전체 alt 행(2,179 PDB/3,529쌍)의 "
        "범위 차이를 숨기지 않았고, 전체 alt 행을 새로 계산해 검증했습니다."
    )
    lines.append(
        "- 구 경로 버그는 실제 예외와 traceback을 보존했으며, 신 manifest는 저장소 밖 경로를 "
        "`path_scope=absolute_external`로 직렬화합니다."
    )
    lines.append("")
    lines.append("## 8. 증적 파일")
    for name in [
        "pre_registration.json",
        "SITE_SELECTION_PROTOCOL.ko.md",
        "ligand_position_inventory.tsv",
        "position_candidate_calls.tsv",
        "ligand_position_decision_changes.tsv",
        "duplicate_position_report.json",
        "control_link_table.tsv",
        "alt_mapping_cache_audit.json",
        "cache_integrity_tests.json",
        "path_regression_log.json",
        "pocket_audit_summary.json",
        "REPORT.ko.md",
        "sha256_manifest.json",
    ]:
        lines.append(f"- `{name}`")
    lines.append("")
    lines.append(
        "중앙 수용 여부는 별도이며, 본 산출물은 중앙 승인 증적이 아닙니다."
    )
    lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def _run_external_path_regression(
    *,
    work_dir: Path,
    internal_evidence_dir: Path,
    max_workers: int,
    internal_core: Mapping[str, Any],
) -> dict[str, Any]:
    external_dir = Path(tempfile.mkdtemp(prefix="step253_external_evidence_", dir="/tmp"))
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--evidence-dir",
        str(external_dir),
        "--work-dir",
        str(work_dir),
        "--max-workers",
        str(max_workers),
        "--regression-child",
    ]
    started = time.monotonic()
    child = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    elapsed = time.monotonic() - started
    child_log = {
        "command": command,
        "exit_code": child.returncode,
        "elapsed_seconds": round(elapsed, 3),
        "stdout_tail": child.stdout[-2000:],
        "stderr_tail": child.stderr[-2000:],
    }
    try:
        if child.returncode != 0:
            raise AuditError(
                f"external regression child failed exit={child.returncode}: {child.stderr[-1000:]}"
            )
        excluded_names = {
            "sha256_manifest.json",
            "pre_registration.json",
            "SITE_SELECTION_PROTOCOL.ko.md",
        }
        internal_names = sorted(
            p.relative_to(internal_evidence_dir).as_posix()
            for p in internal_evidence_dir.rglob("*")
            if p.is_file() and p.name not in excluded_names
        )
        external_names = sorted(
            p.relative_to(external_dir).as_posix()
            for p in external_dir.rglob("*")
            if p.is_file() and p.name not in excluded_names
        )
        decision_hashes: dict[str, Any] = {}
        same_decisions = True
        for name in DECISION_TABLE_FILES:
            internal_path = internal_evidence_dir / name
            external_path = external_dir / name
            if not internal_path.exists() or not external_path.exists():
                same_decisions = False
                decision_hashes[name] = {
                    "internal_sha256": sha256_file(internal_path) if internal_path.exists() else None,
                    "external_sha256": sha256_file(external_path) if external_path.exists() else None,
                    "byte_identical": False,
                }
                continue
            internal_sha = sha256_file(internal_path)
            external_sha = sha256_file(external_path)
            byte_identical = internal_path.read_bytes() == external_path.read_bytes()
            same_decisions = same_decisions and byte_identical
            decision_hashes[name] = {
                "internal_sha256": internal_sha,
                "external_sha256": external_sha,
                "byte_identical": byte_identical,
            }
        external_manifest = _read_evidence_sha_manifest(external_dir)
        external_manifest_verification = verify_evidence_manifest(
            external_dir, external_manifest, check_extra_evidence_files=True
        )
        internal_manifest = _read_evidence_sha_manifest(internal_evidence_dir)
        internal_manifest_verification = verify_evidence_manifest(
            internal_evidence_dir, internal_manifest, check_extra_evidence_files=True
        )
        return {
            "external_path": str(external_dir),
            "external_path_resolved": str(external_dir.resolve()),
            "child_execution": child_log,
            "external_output_filenames": external_names,
            "internal_output_filenames": internal_names,
            "same_output_filenames": internal_names == external_names,
            "internal_exit_code": 0,
            "external_exit_code": child.returncode,
            "decision_tables": decision_hashes,
            "decision_tables_byte_identical": same_decisions,
            "internal_manifest_verification": internal_manifest_verification,
            "external_manifest_verification": external_manifest_verification,
            "external_manifest_sha256": sha256_file(external_dir / "sha256_manifest.json"),
        }
    finally:
        shutil.rmtree(external_dir, ignore_errors=True)


def run_core_audit(
    *,
    evidence_dir: Path | str,
    work_dir: Path | str,
    max_workers: int = 4,
    regression_child: bool = False,
) -> dict[str, Any]:
    non_sealing_guard()
    pre = read_json(PRE_REG_PATH)
    if sha256_file(PRE_REG_PATH) != PRE_REG_SHA:
        raise AuditError("pre-registration file hash changed")
    if sha256_file(PROTOCOL_PATH) != PROTOCOL_SHA:
        raise AuditError("site-selection protocol hash changed")
    world = load_control_world()
    evaluations = evaluate_all_control_pairs(world)
    decision_rows, link_rows = build_decision_and_link_rows(world, evaluations)
    cache_inputs = load_alt_rows_and_inputs()
    cache_path = Path(work_dir) / CACHE_REL
    cache_computation = compute_alt_cache(
        cache_inputs, cache_path, max_workers=max_workers
    )
    old_cache_comparison = compare_old_cache(
        OLD_CACHE_PATH, cache_computation["payload"]["results_by_pdb"]
    )
    alt_row_verification = verify_alt_rows_against_cache(
        cache_inputs["alt_rows"], cache_computation["payload"]
    )
    cache_tests = run_cache_integrity_tests(
        cache_computation["payload"], cache_inputs, cache_computation, work_dir
    )
    core_outputs = _write_core_outputs(
        evidence_dir,
        work_dir=work_dir,
        world=world,
        evaluations=evaluations,
        decision_rows=decision_rows,
        link_rows=link_rows,
        cache_inputs=cache_inputs,
        cache_computation=cache_computation,
        old_cache_comparison=old_cache_comparison,
        alt_row_verification=alt_row_verification,
        cache_integrity_tests=cache_tests,
        regression_child=regression_child,
    )
    return {
        "world": world,
        "evaluations": evaluations,
        "decision_rows": decision_rows,
        "link_rows": link_rows,
        "cache_inputs": cache_inputs,
        "cache_computation": cache_computation,
        "old_cache_comparison": old_cache_comparison,
        "alt_row_verification": alt_row_verification,
        "cache_tests": cache_tests,
        "core_outputs": core_outputs,
        "pre": pre,
    }


def run_audit(
    *,
    evidence_dir: Path | str = EVIDENCE_DIR,
    work_dir: Path | str = WORK_ROOT_DEFAULT,
    max_workers: int = 4,
    regression_child: bool = False,
) -> int:
    evidence = Path(evidence_dir).resolve()
    work = Path(work_dir).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    result = run_core_audit(
        evidence_dir=evidence,
        work_dir=work,
        max_workers=max_workers,
        regression_child=regression_child,
    )
    cache_path = Path(result["cache_computation"]["cache_path"])
    if regression_child:
        # Child writes its own manifest so its directory verifies standalone.
        child_manifest = build_evidence_manifest(
            evidence, work_dir=work, cache_path=cache_path
        )
        write_json_atomic(evidence / "sha256_manifest.json", child_manifest)
        child_verification = verify_evidence_manifest(
            evidence, child_manifest, check_extra_evidence_files=True
        )
        if not child_verification["ok"]:
            raise AuditError(
                f"external child manifest verification failed: {child_verification}"
            )
        return 0

    # Parent: build provisional manifest for internal checks, run external child,
    # write path regression log, then final manifest and verification.
    old_bug = reproduce_old_external_path_bug(work)
    write_json_atomic(
        evidence / "path_regression_log.json",
        {
            "schema_id": "stage253_path_regression_log_v1",
            "generated_at_utc": utc_now(),
            "mode": "internal_parent_pending_external",
            "status": "PENDING_EXTERNAL_REGRESSION",
            "old_bug_reproduction": old_bug,
        },
    )
    provisional_manifest = build_evidence_manifest(
        evidence, work_dir=work, cache_path=cache_path
    )
    write_json_atomic(evidence / "sha256_manifest.json", provisional_manifest)
    provisional_verification = verify_evidence_manifest(
        evidence, provisional_manifest, check_extra_evidence_files=True
    )
    if not provisional_verification["ok"]:
        raise AuditError(
            f"provisional manifest verification failed: {provisional_verification}"
        )
    regression = _run_external_path_regression(
        work_dir=work,
        internal_evidence_dir=evidence,
        max_workers=max_workers,
        internal_core=result["core_outputs"],
    )
    external_ok = (
        regression["same_output_filenames"]
        and regression["decision_tables_byte_identical"]
        and regression["external_manifest_verification"]["ok"]
        and regression["internal_exit_code"] == 0
        and regression["external_exit_code"] == 0
    )
    if not external_ok:
        raise AuditError(f"internal/external path regression failed: {regression}")
    path_log = {
        "schema_id": "stage253_path_regression_log_v1",
        "generated_at_utc": utc_now(),
        "mode": "internal_parent",
        "status": "PASS",
        "old_bug_reproduction": old_bug,
        "new_path_rule": (
            "manifest path serialization uses ROOT-relative only when path is under "
            "repo ROOT, otherwise absolute POSIX plus path_scope=absolute_external; "
            "never calls relative_to on external paths without is_relative_to"
        ),
        "internal_external_equivalence": regression,
        "decision_table_sha256_pairs": regression["decision_tables"],
        "manifest_verification": {
            "self_excluded": True,
            "verification_phase": "provisional_before_external_child",
            "checked_files": provisional_verification["checked_files"],
            "checked_bytes": provisional_verification["checked_bytes"],
            "section_counts": provisional_verification["section_counts"],
            "mismatch_count": provisional_verification["mismatch_count"],
            "missing_count": provisional_verification["missing_count"],
            "extra_count": provisional_verification["extra_count"],
            "ok": provisional_verification["ok"],
            "note": (
                "provisional manifest verification performed before launching the external "
                "child; the final sha256_manifest.json is rebuilt and verified after the path "
                "log and report are finalized, with the final receipt stored in "
                "work_dir/manifest_verification_final.json and CLI output"
            ),
        },
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    write_json_atomic(evidence / "path_regression_log.json", path_log)
    # Rebuild REPORT not needed? REPORT contains path regression summary referencing file
    # written above; core REPORT was written before path log. Update REPORT so it sees log.
    write_korean_report(
        evidence / "REPORT.ko.md",
        result["core_outputs"]["pair_summaries"],
    )
    final_manifest = build_evidence_manifest(
        evidence, work_dir=work, cache_path=cache_path
    )
    write_json_atomic(evidence / "sha256_manifest.json", final_manifest)
    final_verification = verify_evidence_manifest(
        evidence, final_manifest, check_extra_evidence_files=True
    )
    if not final_verification["ok"]:
        raise AuditError(
            f"final manifest verification failed: {final_verification}"
        )
    (work / "manifest_verification_final.json").write_text(
        json.dumps(
            {
                "generated_at_utc": utc_now(),
                "verification": final_verification,
                "sha256_manifest_sha256": sha256_file(evidence / "sha256_manifest.json"),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "status": "READY_FOR_CENTRAL_REVIEW",
                "evidence_dir": str(evidence),
                "cache_path": str(cache_path),
                "cache_status": result["cache_computation"]["status"],
                "cache_old_comparison_mismatches": result["old_cache_comparison"]["mismatch_count"],
                "alt_rows_verified": result["alt_row_verification"]["checked_rows"],
                "cache_tests_passed": result["cache_tests"]["passed_count"],
                "cache_tests_total": result["cache_tests"]["test_count"],
                "old_bug_raised": old_bug["raised"],
                "old_bug_line": old_bug["line"],
                "decision_changes": result["core_outputs"]["pair_summaries"]["decision_change_count"],
                "manifest_verification": {
                    "ok": final_verification["ok"],
                    "checked_files": final_verification["checked_files"],
                    "mismatch_count": final_verification["mismatch_count"],
                    "missing_count": final_verification["missing_count"],
                    "extra_count": final_verification["extra_count"],
                },
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", default=str(EVIDENCE_DIR))
    parser.add_argument("--work-dir", default=str(WORK_ROOT_DEFAULT))
    parser.add_argument("--max-workers", type=int, default=4)
    parser.add_argument("--regression-child", action="store_true")
    args = parser.parse_args(argv)
    return run_audit(
        evidence_dir=Path(args.evidence_dir),
        work_dir=Path(args.work_dir),
        max_workers=args.max_workers,
        regression_child=args.regression_child,
    )


if __name__ == "__main__":
    raise SystemExit(main())
