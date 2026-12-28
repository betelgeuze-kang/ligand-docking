#!/usr/bin/env python3
"""Stage 2.5.7 W3 independent M56 recomputation and evidence tool.

Dedicated standalone W3 verifier for the Stage 2.5.6 W2 independent
cross-target ambiguity panel.  It never imports or trusts W2 results or W2
calculation code: raw CIFs, sequences, physical sites, MMseqs2 alignments,
position verdicts, pair consensus, gates, denominators and provenance are
independently re-derived from pinned prerequisites and compared to W2 only
after the independent computation is complete.

Zero Torch, zero network, zero docking/training/inference/sealing.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import gemmi
import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3"
LOCAL_DIR = Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5_7/w3"))
W2_PRE_REG_COMMIT = "4da9645015788d526658416db2e7c92f1bfa4626"
W2_SUBMISSION_COMMIT = "fa609dae888336e0934662c78157ac05c1221c32"
FIXED_W1_COMMIT = "e13237da390345bd036bb4d7e83cf05d351318ce"
FIXED_W2_COMMIT = W2_SUBMISSION_COMMIT
FIXED_W3_BASE_COMMIT = "3fb440b00be186bf7fe8e6db7f6cd8e641b1cac2"
W2_PREREG_SHA = "f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0"
W2_PRE_REG_SHA = W2_PREREG_SHA
W2_SUBMISSION_FILES = {
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pre_registration.json": W2_PREREG_SHA,
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/SELECTION_PROTOCOL.ko.md": "8a79c70ce845d87fe9b14ee8e7daa4d51a04ccaed8aa2d9be3e8876bf1bb198e",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pair_results.tsv": "7727fd84ab8f9b6cc26a5608a56286f34211bb3f80d69cf1698b47b15754c3f8",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/position_results.tsv": "44a92eb7318fd467e265340cc865a8b6af06c76187f30268db1f2ddb5a5aa797",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/all_position_ledger.tsv": "dbaf0586a9ff7d145af360329ffeb171ae33de71dfcfb64207a998d09869f0c0",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/candidate_position_ledger.tsv": "6c67f2940c67645ae3cebff8097729861940421dcff3045802ff78e2fc9beed5",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/panel_summary.json": "dc48eda7cd8366105599b3f05c3bda69d22354e9b22621a64d4b7feb9c6a819e",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/ambiguity_failure_analysis.json": "3f8f352bf5a2a1e0258ba4b92769fc57a26cb825c98f98fcd04131c89ba45ff2",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/w3_column_contract.json": "fbfbacdf42dae435f0bd5acbe504a3d6d60a59901c3a86fb7d16df94ab129d42",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/REPORT.ko.md": "03c61346f3ba41f7d5863323972bdeeeb4e93b5b8fe4d0aa00bad4b8920429ac",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/independence_audit.json": "a59e498effb911f6e2054b09241f026dbf98b111d77a7b15b5f8ed89b10286d3",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/sha256_manifest.json": "963a75570c15f68be7b9e17ac58bccea7aa227287c18ed0dd9548e9709765c81",
}
W2_PRE_REG_PATH = "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pre_registration.json"
W2_PROTOCOL_PATH = "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/SELECTION_PROTOCOL.ko.md"
W2_PROTOCOL_SHA = "8a79c70ce845d87fe9b14ee8e7daa4d51a04ccaed8aa2d9be3e8876bf1bb198e"
W2_EVIDENCE_REL = "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2"
W2_PAIR_RESULTS_REL = W2_EVIDENCE_REL + "/pair_results.tsv"
W2_POSITION_RESULTS_REL = W2_EVIDENCE_REL + "/position_results.tsv"
MMSEQS_BIN = Path("/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs")
MMSEQS_SHA = "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
PRIOR_REF_FASTA = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w3/mmseqs/early_vs_strict/strict_ref_targets.fasta")
PRIOR_REF_FASTA_SHA = "949f687958537e5e247741136465c2fa2e76ef180b1dc27705adf2a67953b974"
OLD_M55_SUMMARY = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w3/step11_stage2_5_6_w3_m55_independent.json"
OLD_M55_SHA = "48064544b0bdfac3e5611fae3fc62e7db65c52f8879c12db738fba9a9d180a4c"
EXPECTED_M56_PAIRS = 8
EXPECTED_M56_PDBS = 16
EXPECTED_M56_COMBINATIONS = 88
EXPECTED_M56_SELECTED = 88
EXPECTED_M56_RULE_PASS = 6
EXPECTED_M56_LABEL_MATCH = 4
EXPECTED_M56_FAILURES = {"M56_A02", "M56_N01"}
EXPECTED_M56_UNKNOWN_STATUS = {"M56_A01", "M56_A03", "M56_P01", "M56_P02"}
EXPECTED_M56_LABEL_MATCH_IDS = ["M56_A01", "M56_A03", "M56_N02", "M56_P03"]
EXPECTED_M56_RULE_PASS_IDS = [
    "M56_A01", "M56_A03", "M56_N02", "M56_P01", "M56_P02", "M56_P03",
]
EXPECTED_M56_PAIR_OUTCOMES = {
    "M56_A01": ("UNKNOWN_AMBIGUOUS_LIGAND_POSITION", "UNRESOLVED_DATA", "UNKNOWN_AMBIGUOUS_LIGAND_POSITION", True, 2, 2),
    "M56_A02": ("SUPPORTED_DOMAIN_POCKET_OVERLAP", "SUPPORTED_DOMAIN_POCKET_OVERLAP", "OK_MULTI_POSITION_STABLE", False, 16, 16),
    "M56_A03": ("UNKNOWN_AMBIGUOUS_LIGAND_POSITION", "UNRESOLVED_DATA", "UNKNOWN_AMBIGUOUS_LIGAND_POSITION", True, 50, 50),
    "M56_P01": ("UNKNOWN_AMBIGUOUS_LIGAND_POSITION", "UNRESOLVED_DATA", "UNKNOWN_AMBIGUOUS_LIGAND_POSITION", True, 9, 9),
    "M56_P02": ("UNKNOWN_AMBIGUOUS_LIGAND_POSITION", "UNRESOLVED_DATA", "UNKNOWN_AMBIGUOUS_LIGAND_POSITION", True, 8, 8),
    "M56_P03": ("SUPPORTED_DOMAIN_POCKET_OVERLAP", "SUPPORTED_DOMAIN_POCKET_OVERLAP", "OK_UNIQUE_POSITION", True, 1, 1),
    "M56_N01": ("PARTIAL_DOMAIN_POCKET_OVERLAP", "PARTIAL_DOMAIN_POCKET_OVERLAP", "OK_UNIQUE_POSITION", False, 1, 1),
    "M56_N02": ("NO_DOMAIN_HIT", "NO_DOMAIN_HIT", "OK_UNIQUE_POSITION", True, 1, 1),
}
EXPECTED_M56_STRUCTURAL_PAIRS = 8
EXPECTED_M56_GROUPS = {
    "M56_A01": "ambiguous_multi_position",
    "M56_A02": "ambiguous_multi_position",
    "M56_A03": "ambiguous_multi_position",
    "M56_P01": "multiposition_positive_site_matched",
    "M56_P02": "multiposition_positive_site_matched",
    "M56_P03": "single_position_positive",
    "M56_N01": "domain_matched_pocket_discordant_negative",
    "M56_N02": "nonhomolog_negative",
}
OFFICIAL_K = 101
CONTACT_CUTOFF = 5.0
POCKET_RADIUS = 3.0
SUPPORTED_OVERLAP = 0.50
PARTIAL_OVERLAP = 0.20
DOMAIN_MIN_RESOLVED = 50
DOMAIN_MIN_ALIGNED_FRACTION = 0.50
DOMAIN_MAX_RMSD = 4.0
DOMAIN_MIN_WITHIN5 = 0.60
AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWY")
PAIR_COLUMNS = [
    "panel_id", "pair_id", "group", "pair_type", "query_pdb", "reference_pdb",
    "query_chain", "reference_chain", "query_sequence_id", "reference_sequence_id",
    "query_sequence_length", "reference_sequence_length", "query_target_ligand_ccd",
    "reference_target_ligand_ccd", "query_site_count", "reference_site_count",
    "site_combinations_total", "site_combinations_evaluated", "selected_site_combination_count",
    "selected_site_calls", "expected_primary_call", "success_rule_id", "observed_primary_label",
    "observed_call",
    "observed_status", "gate_pass", "domain_hit", "alignment_fident", "alignment_alnlen",
    "alignment_qstart", "alignment_qend", "alignment_tstart", "alignment_tend",
    "alignment_evalue", "alignment_bits", "alignment_original_rows", "alignment_qualifying_rows",
    "alignment_extended_rows", "alignment_extended_matching_rows", "selected_max_query_contacts",
    "selected_max_reference_contacts", "selected_query_contact_residues",
    "selected_reference_contact_residues", "selected_pocket_overlaps", "selected_ca_rmsd_min",
    "unresolved_reason", "frozen_baseline_preserved",
]
POSITION_COLUMNS = [
    "panel_id", "pair_id", "pair_position_id", "query_site_key", "reference_site_key",
    "query_pdb", "reference_pdb", "query_target_ligand_ccd", "reference_target_ligand_ccd",
    "position_status", "position_primary_call", "position_observed_call", "position_reason",
    "pair_observed_call", "gate_pass", "frozen_baseline_preserved", "site_scope",
    "selected_for_primary", "query_chain", "reference_chain", "query_site_annotations",
    "reference_site_annotations", "query_site_instance_id", "reference_site_instance_id",
    "query_site_altloc", "reference_site_altloc", "query_contact_count", "reference_contact_count",
    "query_contact_residues", "reference_contact_residues", "query_ligand_heavy_atoms",
    "reference_ligand_heavy_atoms", "primary_call", "primary_pocket_overlap", "legacy_call",
    "legacy_pocket_overlap", "n_resolved_ca_pairs", "ca_rmsd_angstrom",
    "domain_structurally_supported", "alignment_fraction_resolved", "fraction_ca_within_5A",
    "n_both_contact", "chain_pairing_ambiguous", "unresolved_reason",
]



class AuditError(RuntimeError):
    """Raised whenever independent verification or provenance fails."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path | str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path | str, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def read_tsv(path: Path | str) -> list[dict[str, str]]:
    with Path(path).open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def write_tsv(path: Path | str, rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(columns), delimiter="\t", lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        for row in rows:
            out = {}
            for k in columns:
                v = row.get(k, "")
                if isinstance(v, bool):
                    out[k] = "True" if v else "False"
                elif v is None:
                    out[k] = ""
                elif isinstance(v, float):
                    out[k] = repr(v)
                elif isinstance(v, (list, dict)):
                    out[k] = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                else:
                    out[k] = str(v)
            w.writerow(out)

def git_show_bytes(commit: str, path: str, repo: Path = ROOT) -> bytes:
    proc = subprocess.run(
        ["git", "-C", str(repo), "show", f"{commit}:{path}"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise AuditError(f"git show failed for {commit}:{path}: {proc.stderr.decode('utf-8', 'replace')[:300]}")
    return proc.stdout


def verify_fixed_source_commits(repo: Path = ROOT) -> dict[str, str]:
    expected = {
        "pre_registration": W2_PRE_REG_COMMIT,
        "submission": W2_SUBMISSION_COMMIT,
        "w1_fixed": FIXED_W1_COMMIT,
        "w2_final": FIXED_W2_COMMIT,
        "w3_base": FIXED_W3_BASE_COMMIT,
    }
    for role, commit in expected.items():
        proc = subprocess.run(
            ["git", "-C", str(repo), "cat-file", "-t", commit],
            capture_output=True,
        )
        if proc.returncode != 0 or proc.stdout.strip() != b"commit":
            raise AuditError(f"fixed source commit missing for {role}: {commit}")
    return expected


def _clean(value: Any) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    return "" if s in {"", ".", "?"} else s


@dataclass(frozen=True)
class AtomRec:
    name: str
    altloc: str
    element: str
    z: int
    xyz: tuple[float, float, float]
    occ: float


@dataclass
class RawInstance:
    pdb_id: str
    model_index: int
    auth_asym_id: str
    label_asym_id: str
    ccd: str
    auth_seq_id: str
    ins_code: str
    seqid_num: int
    label_seq_id: str
    altloc_labels: tuple[str, ...]
    altloc_set: str
    atoms: list[AtomRec]
    annotation_site_ids: list[str] = field(default_factory=list)
    annotation_details: list[str] = field(default_factory=list)
    canonical_group_id: tuple[str, ...] = ()

    @property
    def instance_key(self) -> str:
        return "|".join([
            self.pdb_id, str(self.model_index), self.auth_asym_id, self.label_asym_id,
            self.ccd, self.auth_seq_id, self.ins_code, self.altloc_set,
        ])

    @property
    def seqid(self) -> str:
        return str(self.seqid_num)


@dataclass
class PhysicalSite:
    pdb_id: str
    model_index: int
    ccd: str
    site_key: str
    member_keys: list[str]
    primary_coords: np.ndarray
    primary_heavy_count: int
    primary_altloc: str
    altloc_set: str
    annotation_site_ids: list[str]
    annotation_details: list[str]
    legacy_coords: np.ndarray = field(default_factory=lambda: np.empty((0, 3), dtype=float))
    flags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PolymerResidue:
    auth_seqid: str
    seqid_num: int
    resname: str
    aa: str
    ca: tuple[float, float, float] | None
    heavy: np.ndarray


@dataclass
class PolymerChain:
    auth: str
    label: str
    residues: list[PolymerResidue]

    @property
    def sequence(self) -> str:
        return "".join(r.aa for r in self.residues)


@dataclass
class StructureData:
    path: str
    sha256: str
    chains: list[PolymerChain]


def parse_annotations(cif_path: Path) -> tuple[list[dict[str, str]], bool]:
    doc = gemmi.cif.read(str(cif_path))
    block = doc.sole_block()
    site_table = block.find("_struct_site.", ["id", "details"])
    details: dict[str, str] = {}
    for row in site_table:
        details[_clean(row[0])] = str(row[1]).strip().strip("'\"")
    annotation_available = bool(details)
    tags = [
        "site_id", "auth_comp_id", "label_comp_id", "auth_asym_id", "label_asym_id",
        "auth_seq_id", "label_seq_id", "pdbx_auth_ins_code", "label_alt_id", "details",
    ]
    table = block.find("_struct_site_gen.", tags)
    anns: list[dict[str, str]] = []
    for row in table:
        d = {k: _clean(v) for k, v in zip(tags, row)}
        d["_details"] = _clean(row[9])
        d["_site_details"] = details.get(d["site_id"], "")
        anns.append(d)
    return anns, annotation_available


def read_raw_instances(cif_path: Path, pdb_id: str) -> tuple[list[RawInstance], bool]:
    structure = gemmi.read_structure(str(cif_path))
    anns, annotation_available = parse_annotations(cif_path)
    instances: list[RawInstance] = []
    for model_index, model in enumerate(structure):
        for chain in model:
            for residue in chain:
                if residue.entity_type == gemmi.EntityType.Polymer or residue.name == "HOH":
                    continue
                atoms: list[AtomRec] = []
                labels: set[str] = set()
                for atom in residue:
                    if atom.element.is_hydrogen or atom.element.atomic_number <= 1:
                        continue
                    alt = str(atom.altloc)
                    if alt == "\x00" or alt == "." or alt == " ":
                        alt = ""
                    elif alt == "?":
                        alt = ""
                    atoms.append(AtomRec(
                        name=atom.name, altloc=alt, element=atom.element.name,
                        z=int(atom.element.atomic_number),
                        xyz=(float(atom.pos.x), float(atom.pos.y), float(atom.pos.z)),
                        occ=float(atom.occ),
                    ))
                    labels.add(alt)
                if not atoms:
                    continue
                normalized_labels = tuple(sorted("" if x == "" else x for x in labels))
                altloc_set = "blank" if normalized_labels == ("",) else ",".join(normalized_labels)
                ins = _clean(residue.seqid.icode)
                seqid_num = int(residue.seqid.num)
                auth_seq = f"{seqid_num}{ins}".strip()
                label_seq = "" if residue.label_seq is None else str(int(residue.label_seq))
                inst = RawInstance(
                    pdb_id=pdb_id, model_index=model_index, auth_asym_id=chain.name,
                    label_asym_id=residue.subchain, ccd=residue.name.strip().upper(),
                    auth_seq_id=auth_seq, ins_code=ins, seqid_num=seqid_num,
                    label_seq_id=label_seq, altloc_labels=normalized_labels,
                    altloc_set=altloc_set, atoms=atoms,
                )
                for ann in anns:
                    comp_ok = (
                        bool(ann["auth_comp_id"]) and ann["auth_comp_id"] == residue.name
                    ) or (
                        bool(ann["label_comp_id"]) and ann["label_comp_id"] == residue.name
                    )
                    if not comp_ok:
                        continue
                    chain_ok = (
                        bool(ann["auth_asym_id"]) and ann["auth_asym_id"] == chain.name
                    ) or (
                        bool(ann["label_asym_id"]) and ann["label_asym_id"] == residue.subchain
                    )
                    if not chain_ok:
                        continue
                    seq_ok = (
                        bool(ann["auth_seq_id"]) and ann["auth_seq_id"] == auth_seq
                    ) or (
                        bool(ann["label_seq_id"]) and label_seq != "" and ann["label_seq_id"] == label_seq
                    )
                    if not seq_ok:
                        continue
                    if ann["pdbx_auth_ins_code"] != ins:
                        continue
                    if ann["label_alt_id"] and ann["label_alt_id"] not in normalized_labels:
                        continue
                    inst.annotation_site_ids.append(ann["site_id"])
                    if ann["_site_details"]:
                        inst.annotation_details.append(ann["_site_details"])
                inst.annotation_site_ids = sorted(set(inst.annotation_site_ids))
                inst.annotation_details = sorted(set(inst.annotation_details))
                instances.append(inst)
    return instances, annotation_available


def choose_conformer(inst: RawInstance) -> tuple[str, list[AtomRec], int]:
    positive = [a for a in inst.atoms if a.occ > 0]
    heavy = [a for a in positive if a.z > 1]
    if not heavy:
        return "", [], 0
    nonblank = sorted({a.altloc for a in heavy if a.altloc})
    if not nonblank:
        chosen = [a for a in heavy if a.altloc == ""]
        return "", chosen, len(chosen)
    scores = {}
    for label in nonblank:
        heavy_lab = [a for a in heavy if a.altloc == label]
        if heavy_lab:
            scores[label] = sum(a.occ for a in heavy_lab)
        else:
            scores[label] = sum(a.occ for a in positive if a.altloc == label)
    primary = sorted(nonblank, key=lambda label: (-scores[label], label))[0]
    chosen = [a for a in heavy if a.altloc in {"", primary}]
    return primary, chosen, len(chosen)


def annotate_duplicate_groups(instances: list[RawInstance]) -> None:
    n = len(instances)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    linear: dict[tuple[Any, ...], list[int]] = defaultdict(list)
    for i, x in enumerate(instances):
        linear[(x.pdb_id, x.model_index, x.auth_asym_id, x.auth_seq_id, x.ins_code, x.ccd)].append(i)
    for group in linear.values():
        for idx in group[1:]:
            union(group[0], idx)
    for i in range(n):
        a = instances[i]
        if a.model_index != 0:
            continue
        pa = choose_conformer(a)[1]
        if not pa:
            continue
        coords_a = np.asarray([x.xyz for x in pa], dtype=float)
        for j in range(i + 1, n):
            b = instances[j]
            if b.model_index != 0 or a.pdb_id != b.pdb_id or a.ccd != b.ccd:
                continue
            pb = choose_conformer(b)[1]
            if not pb:
                continue
            coords_b = np.asarray([x.xyz for x in pb], dtype=float)
            tree = cKDTree(coords_b)
            distances = tree.query(coords_a)[0]
            fraction = float(np.mean(distances <= 1.0 + 1e-9))
            if fraction >= 0.80 - 1e-12:
                union(i, j)
    components: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        components[find(i)].append(i)
    key_by_index = {i: instances[i].instance_key for i in range(n)}
    key_to_inst = {x.instance_key: x for x in instances}
    for members in components.values():
        canonical_key = min(key_by_index[i] for i in members)
        rep = key_to_inst[canonical_key]
        tuple_id = (
            rep.pdb_id, str(rep.model_index), rep.auth_asym_id, rep.label_asym_id,
            rep.ccd, rep.auth_seq_id, rep.ins_code, rep.altloc_set,
        )
        for i in members:
            instances[i].canonical_group_id = tuple_id


def build_physical_sites(instances: list[RawInstance], ccd: str) -> list[PhysicalSite]:
    groups: dict[tuple[str, ...], list[RawInstance]] = defaultdict(list)
    for inst in instances:
        if inst.model_index != 0 or inst.ccd != ccd:
            continue
        if not choose_conformer(inst)[1]:
            continue
        groups[inst.canonical_group_id].append(inst)
    sites: list[PhysicalSite] = []
    for group_id in sorted(groups):
        members = sorted(groups[group_id], key=lambda x: x.instance_key)
        rep = members[0]
        primary_altloc, chosen, heavy_count = choose_conformer(rep)
        coords = np.asarray([a.xyz for a in chosen], dtype=float)
        ann_ids = sorted({s for m in members for s in m.annotation_site_ids})
        ann_details = sorted({s for m in members for s in m.annotation_details})
        flags: list[str] = []
        if len({m.auth_asym_id for m in members}) > 1:
            flags.append("CROSS_CHAIN_DUPLICATE")
        legacy_coords = np.asarray(
            [(a.xyz[0], a.xyz[1], a.xyz[2]) for a in rep.atoms], dtype=float
        ).reshape(-1, 3)
        sites.append(PhysicalSite(
            pdb_id=rep.pdb_id, model_index=0, ccd=ccd, site_key=rep.instance_key,
            member_keys=[m.instance_key for m in members],
            primary_coords=coords, primary_heavy_count=heavy_count,
            primary_altloc=primary_altloc, altloc_set=rep.altloc_set,
            legacy_coords=legacy_coords,
            annotation_site_ids=ann_ids, annotation_details=ann_details, flags=flags,
        ))
    sites.sort(key=lambda s: s.site_key)
    return sites


def resolve_site_status(sites: list[PhysicalSite], all_zero: bool) -> tuple[str, list[str]]:
    if not sites:
        return ("UNKNOWN_ALL_ZERO_OCCUPANCY" if all_zero else "UNKNOWN_NO_TARGET_LIGAND_POSITION"), []
    if len(sites) == 1:
        return "OK_UNIQUE_POSITION", [sites[0].site_key]
    annotated = [s.site_key for s in sites if s.annotation_site_ids]
    if len(annotated) == 1:
        return "OK_ANNOTATED_UNIQUE", annotated
    return "MULTI_POSITION_PENDING", []


def parse_polymer_structure(cif_path: Path) -> StructureData:
    structure = gemmi.read_structure(str(cif_path))
    model = structure[0]
    groups: dict[tuple[str, str], list[PolymerResidue]] = {}
    for chain in model:
        for residue in chain:
            if residue.entity_type != gemmi.EntityType.Polymer:
                continue
            info = gemmi.find_tabulated_residue(residue.name)
            if not info.is_amino_acid() or not residue:
                continue
            code = info.one_letter_code
            if not code or code == "?":
                code = "X"
            heavy_rows = []
            ca = None
            for atom in residue:
                if atom.element.atomic_number > 1:
                    heavy_rows.append([float(atom.pos.x), float(atom.pos.y), float(atom.pos.z)])
                if atom.name == "CA" and atom.element.atomic_number == 6 and ca is None:
                    ca = (float(atom.pos.x), float(atom.pos.y), float(atom.pos.z))
            heavy = np.asarray(heavy_rows, dtype=float).reshape(-1, 3)
            res = PolymerResidue(
                auth_seqid=f"{int(residue.seqid.num)}{_clean(residue.seqid.icode)}".strip(),
                seqid_num=int(residue.seqid.num),
                resname=residue.name.strip().upper(),
                aa=code,
                ca=ca,
                heavy=heavy,
            )
            groups.setdefault((chain.name, residue.subchain), []).append(res)
    chains = [
        PolymerChain(auth=auth, label=label, residues=residues)
        for (auth, label), residues in sorted(groups.items())
    ]
    return StructureData(path=str(cif_path), sha256=sha256_file(cif_path), chains=chains)


def chain_sequence_from_structure(struct: StructureData) -> str:
    if len(struct.chains) != 1:
        raise AuditError(f"expected one polymer chain in derived sequence structure: {struct.path}")
    return struct.chains[0].sequence


def target_chain(struct: StructureData, auth_chain: str) -> PolymerChain:
    matches = [c for c in struct.chains if c.auth == auth_chain]
    if len(matches) != 1:
        raise AuditError(f"chain {auth_chain!r} not uniquely found in {struct.path} (found {len(matches)})")
    return matches[0]


def sequence_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class AlignmentBundle:
    pair_id: str
    original_rows: list[dict[str, str]]
    extended_rows: list[dict[str, str]]
    qualifying_count: int
    extended_matching_count: int
    chosen_original: dict[str, str] | None
    chosen_extended: dict[str, str] | None
    original_sha256: str
    extended_sha256: str
    original_path: str
    extended_path: str


def _parse_mmseqs_rows(text: str, fields: Sequence[str]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != len(fields):
            raise AuditError(f"unexpected mmseqs row width {len(parts)} != {len(fields)}: {line[:120]}")
        rows.append({k: v for k, v in zip(fields, parts)})
    return rows


def _mmseqs_sort_key(row: Mapping[str, str]) -> tuple[float, ...]:
    return (
        float(row["bits"]),
        -float(row["evalue"]),
        float(row["fident"]),
        int(float(row["alnlen"])),
    )


def _validate_extended_matching(original: Mapping[str, str], extended: Mapping[str, str]) -> tuple[bool, str]:
    try:
        f_orig = float(original["fident"])
        f_ext = float(extended["fident"])
        if abs(round(f_orig, 3) - f_ext) > 0.0006 + 1e-12 and abs(f_orig - f_ext) > 0.0006 + 1e-12:
            return False, "fident_rounding_mismatch"
        if int(float(original["alnlen"])) != int(float(extended["alnlen"])):
            return False, "alnlen_mismatch"
        for key in ("qstart", "qend", "tstart", "tend"):
            if int(float(original[key])) != int(float(extended[key])):
                return False, f"{key}_mismatch"
        if original["query"] != extended["query"] or original["target"] != extended["target"]:
            return False, "sequence_ids_mismatch"
    except (KeyError, ValueError) as exc:
        return False, f"parse_error:{exc}"
    return True, "ok"


def parse_alignment_strings(
    qaln: str, taln: str, qstart: int, qend: int, tstart: int, tend: int
) -> list[tuple[int, int]]:
    if len(qaln) != len(taln):
        raise AuditError("qaln/taln length mismatch")
    pairs: list[tuple[int, int]] = []
    qpos = qstart - 1
    tpos = tstart - 1
    for qc, tc in zip(qaln, taln):
        if qc != "-":
            qpos += 1
        if tc != "-":
            tpos += 1
        if qc != "-" and tc != "-":
            pairs.append((qpos - 1, tpos - 1))
    if qpos != qend or tpos != tend:
        raise AuditError(f"alignment endpoint mismatch qpos={qpos} qend={qend} tpos={tpos} tend={tend}")
    return pairs


def kabsch(P: np.ndarray, Q: np.ndarray) -> dict[str, Any]:
    if len(P) == 0 or len(P) != len(Q):
        raise AuditError("Kabsch requires equal non-zero point sets")
    P = np.asarray(P, dtype=float)
    Q = np.asarray(Q, dtype=float)
    p_center = P.mean(axis=0)
    q_center = Q.mean(axis=0)
    P0 = P - p_center
    Q0 = Q - q_center
    if len(P) == 1:
        rotation = np.eye(3, dtype=float)
    else:
        covariance = P0.T @ Q0
        U, _, Vt = np.linalg.svd(covariance)
        sign = 1.0 if np.linalg.det(U @ Vt) >= 0 else -1.0
        rotation = U @ np.diag([1.0, 1.0, sign]) @ Vt
    translation = q_center - p_center @ rotation
    aligned = P @ rotation + translation
    residuals = np.linalg.norm(aligned - Q, axis=1)
    rmsd = float(np.sqrt(np.mean(residuals ** 2)))
    return {
        "rotation": rotation, "translation": translation, "p_center": p_center,
        "q_center": q_center, "aligned": aligned, "rmsd": rmsd, "distances": residuals,
    }


def evaluate_domain_metrics(
    aligned_pairs: Sequence[tuple[int, int]],
    qchain: PolymerChain,
    rchain: PolymerChain,
    alnlen: int,
) -> dict[str, Any]:
    q_ca: list[np.ndarray] = []
    r_ca: list[np.ndarray] = []
    for qi, ri in aligned_pairs:
        if 0 <= qi < len(qchain.residues) and 0 <= ri < len(rchain.residues):
            qca = qchain.residues[qi].ca
            rca = rchain.residues[ri].ca
            if qca is not None and rca is not None:
                q_ca.append(np.asarray(qca, dtype=float))
                r_ca.append(np.asarray(rca, dtype=float))
    n_resolved = len(q_ca)
    alignment_fraction = float(n_resolved / max(int(alnlen), 1))
    metrics: dict[str, Any] = {
        "n_aligned_residue_pairs": int(len(aligned_pairs)),
        "n_resolved_ca_pairs": int(n_resolved),
        "alignment_fraction_resolved": alignment_fraction,
        "ca_rmsd_angstrom": None,
        "fraction_ca_within_5A": None,
        "domain_structurally_supported": False,
        "transform": None,
    }
    if n_resolved == 0:
        return metrics
    transform = kabsch(np.asarray(q_ca), np.asarray(r_ca))
    within = float(np.mean(transform["distances"] <= 5.0 + 1e-9))
    supported = bool(
        n_resolved >= DOMAIN_MIN_RESOLVED
        and alignment_fraction >= DOMAIN_MIN_ALIGNED_FRACTION
        and transform["rmsd"] <= DOMAIN_MAX_RMSD
        and within >= DOMAIN_MIN_WITHIN5
    )
    metrics.update({
        "ca_rmsd_angstrom": float(transform["rmsd"]),
        "fraction_ca_within_5A": within,
        "domain_structurally_supported": supported,
        "transform": transform,
    })
    return metrics


def contact_metrics_for_chain(chain: PolymerChain, coords: np.ndarray) -> tuple[set[int], np.ndarray, int]:
    if len(coords) == 0:
        return set(), np.empty((0, 3), dtype=float), 0
    tree = cKDTree(coords)
    contacts: set[int] = set()
    chunks: list[np.ndarray] = []
    for idx, residue in enumerate(chain.residues):
        if len(residue.heavy) == 0:
            continue
        if float(tree.query(residue.heavy)[0].min()) <= CONTACT_CUTOFF + 1e-9:
            contacts.add(idx)
            chunks.append(residue.heavy)
    pocket = np.vstack(chunks) if chunks else np.empty((0, 3), dtype=float)
    return contacts, pocket, len(contacts)


def pocket_coords_for_indices(chain: PolymerChain, contacts: Iterable[int]) -> np.ndarray:
    chunks = [chain.residues[int(i)].heavy for i in sorted(set(contacts)) if 0 <= int(i) < len(chain.residues) and len(chain.residues[int(i)].heavy)]
    return np.vstack(chunks) if chunks else np.empty((0, 3), dtype=float)


def contact_residue_labels(chain: PolymerChain, contacts: Iterable[int]) -> str:
    labels = []
    for index in sorted(set(contacts)):
        if 0 <= index < len(chain.residues):
            r = chain.residues[index]
            labels.append(f"{r.auth_seqid}:{r.resname}")
    return ";".join(labels)


def pocket_overlap(query_pocket: np.ndarray, reference_pocket: np.ndarray, transform: Mapping[str, Any] | None) -> float | None:
    if transform is None or len(query_pocket) == 0 or len(reference_pocket) == 0:
        return None
    transformed = query_pocket @ transform["rotation"] + transform["translation"]
    q_to_r = float(np.mean(cKDTree(reference_pocket).query(transformed)[0] <= POCKET_RADIUS + 1e-9))
    r_to_q = float(np.mean(cKDTree(transformed).query(reference_pocket)[0] <= POCKET_RADIUS + 1e-9))
    return min(q_to_r, r_to_q)


def classify_hit(domain_supported: bool, overlap: float | None, query_contacts: int) -> str:
    if query_contacts == 0:
        return "NONCONTACT_CANDIDATE_CHAIN"
    if overlap is None:
        return "UNRESOLVED_DATA"
    if domain_supported:
        if overlap >= SUPPORTED_OVERLAP:
            return "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        if overlap >= PARTIAL_OVERLAP:
            return "PARTIAL_DOMAIN_POCKET_OVERLAP"
        return "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    if overlap >= SUPPORTED_OVERLAP:
        return "INDETERMINATE_WEAK_DOMAIN_POCKET"
    return "WEAK_DOMAIN_NO_POCKET_SUPPORT"


def alignment_qualifies(row: Mapping[str, str]) -> bool:
    try:
        return float(row["fident"]) >= 0.30 and int(float(row["alnlen"])) >= 50
    except (KeyError, ValueError):
        return False


def run_mmseqs_pair(
    pair: Mapping[str, Any],
    qseq: str,
    rseq: str,
    qseq_id: str,
    rseq_id: str,
    align_dir: Path,
    *,
    mmseqs_bin: Path = MMSEQS_BIN,
) -> AlignmentBundle:
    if not mmseqs_bin.is_file():
        raise AuditError(f"pinned MMseqs2 binary missing: {mmseqs_bin}")
    pair_dir = align_dir / pair["pair_id"]
    pair_dir.mkdir(parents=True, exist_ok=True)
    q_fa = pair_dir / "query.fasta"
    r_fa = pair_dir / "target.fasta"
    q_fa.write_text(f">{qseq_id}\n{qseq}\n", encoding="utf-8")
    r_fa.write_text(f">{rseq_id}\n{rseq}\n", encoding="utf-8")
    original_fields = ["query", "target", "fident", "alnlen", "qstart", "qend", "tstart", "tend", "evalue", "bits"]
    extended_fields = original_fields + ["qseq", "tseq", "qaln", "taln"]
    original_tsv = pair_dir / "original.tsv"
    extended_tsv = pair_dir / "extended.tsv"
    common = [
        str(mmseqs_bin), "easy-search", str(q_fa), str(r_fa),
    ]
    base_args = [
        "--min-seq-id", "0.25", "-c", "0.0", "--cov-mode", "0", "-s", "7.5",
        "--max-seqs", "20000", "-e", "10.0", "--threads", "2",
    ]
    tmp_orig = pair_dir / "tmp_original"
    proc = subprocess.run(
        common + [str(original_tsv), str(tmp_orig)] + base_args
        + ["--format-output", ",".join(original_fields)],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        raise AuditError(f"mmseqs original run failed for {pair['pair_id']}: {proc.stderr[-300:]}")
    orig_bytes = original_tsv.read_bytes() if original_tsv.exists() else b""
    original_rows = _parse_mmseqs_rows(orig_bytes.decode("utf-8"), original_fields)
    qualifying = [r for r in original_rows if alignment_qualifies(r)]
    qualifying.sort(key=_mmseqs_sort_key, reverse=True)
    chosen_original = qualifying[0] if qualifying else None
    chosen_extended = None
    extended_rows: list[dict[str, str]] = []
    matching: list[dict[str, str]] = []
    ext_bytes = b""
    if chosen_original is not None:
        tmp_ext = pair_dir / "tmp_extended"
        proc = subprocess.run(
            common + [str(extended_tsv), str(tmp_ext)] + base_args
            + ["--format-output", ",".join(extended_fields)],
            capture_output=True, text=True, timeout=120,
        )
        if proc.returncode != 0:
            raise AuditError(f"mmseqs extended run failed for {pair['pair_id']}: {proc.stderr[-300:]}")
        ext_bytes = extended_tsv.read_bytes() if extended_tsv.exists() else b""
        extended_rows = _parse_mmseqs_rows(ext_bytes.decode("utf-8"), extended_fields)
        for row in extended_rows:
            ok, _reason = _validate_extended_matching(chosen_original, row)
            if ok:
                matching.append(row)
        matching.sort(key=_mmseqs_sort_key, reverse=True)
        chosen_extended = matching[0] if matching else None
        if chosen_extended is None:
            raise AuditError(f"no matching extended row for {pair['pair_id']}")
    else:
        tmp_ext = pair_dir / "tmp_extended"
        # Empty original run leaves no extended output; record deterministic absence.
        ext_bytes = b""
    return AlignmentBundle(
        pair_id=pair["pair_id"], original_rows=original_rows, extended_rows=extended_rows,
        qualifying_count=len(qualifying), chosen_original=chosen_original,
        extended_matching_count=len(matching),
        chosen_extended=chosen_extended,
        original_sha256=sha256_bytes(orig_bytes), extended_sha256=sha256_bytes(ext_bytes),
        original_path=str(original_tsv), extended_path=str(extended_tsv),
    )

def chain_site_candidates(
    chain: PolymerChain,
    site: PhysicalSite,
) -> dict[str, Any]:
    coords = site.primary_coords
    contacts, distances, contact_count = contact_metrics_for_chain(chain, coords)
    pocket = pocket_coords_for_indices(chain, contacts)
    return {
        "chain": chain,
        "site": site,
        "contacts": contacts,
        "contact_count": int(contact_count),
        "pocket": pocket,
        "heavy_count": int(site.primary_heavy_count),
        "rank_key": (
            -int(contact_count),
            -int(site.primary_heavy_count),
            str(chain.auth),
            str(chain.label),
            str(site.ccd),
            str(site.site_key.split("|")[5] if "|" in site.site_key else ""),
        ),
    }


def _site_chain_candidates(struct: StructureData, site: PhysicalSite) -> list[dict[str, Any]]:
    candidates = [chain_site_candidates(chain, site) for chain in struct.chains]
    candidates.sort(key=lambda c: c["rank_key"])
    return candidates


def _evaluate_chain_combo(
    q_side: Mapping[str, Any],
    r_side: Mapping[str, Any],
    aligned_pairs: Sequence[tuple[int, int]],
    alnlen: int,
) -> dict[str, Any]:
    q_chain: PolymerChain = q_side["chain"]
    r_chain: PolymerChain = r_side["chain"]
    domain = evaluate_domain_metrics(aligned_pairs, q_chain, r_chain, alnlen)
    # Contact sets are computed relative to this chain's own ligand; keep each side explicit.
    q_contact_metrics = contact_metrics_for_chain(q_chain, q_side["site"].primary_coords)
    r_contact_metrics = contact_metrics_for_chain(r_chain, r_side["site"].primary_coords)
    q_contacts = q_contact_metrics[0]
    r_contacts = r_contact_metrics[0]
    contact = contact_metrics_between(q_contacts, r_contacts, aligned_pairs)
    overlap = None
    if domain["transform"] is not None:
        overlap = pocket_overlap(
            q_side["pocket"],
            r_side["pocket"],
            domain["transform"],
        )
    call = classify_hit(
        bool(domain["domain_structurally_supported"]),
        overlap,
        query_contacts=len(q_contacts),
    )
    return {
        "q_side": q_side,
        "r_side": r_side,
        "domain": domain,
        "contact_metrics": contact,
        "q_contacts": q_contacts,
        "r_contacts": r_contacts,
        "q_contact_count": len(q_contacts),
        "r_contact_count": len(r_contacts),
        "overlap": overlap,
        "call": call,
    }


def contact_metrics_between(
    q_contacts: set[int],
    r_contacts: set[int],
    aligned_pairs: Sequence[tuple[int, int]],
) -> dict[str, Any]:
    both = sum(1 for q, r in aligned_pairs if q in q_contacts and r in r_contacts)
    nq = len(q_contacts)
    nr = len(r_contacts)
    union = nq + nr - both
    return {
        "n_query_contacts": nq,
        "n_reference_contacts": nr,
        "n_aligned_pair_both_contact": int(both),
        "contact_pair_recall_query": both / nq if nq else 0.0,
        "contact_pair_recall_reference": both / nr if nr else 0.0,
        "contact_jaccard_aligned": both / union if union else 0.0,
    }


def _top_contact_ties(
    candidates: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    contacting = [c for c in candidates if c["contact_count"] > 0]
    if not contacting:
        return []
    top = max((c["contact_count"], c["heavy_count"]) for c in contacting)
    return [c for c in contacting if (c["contact_count"], c["heavy_count"]) == top]


def _legacy_combo(
    q_chain: PolymerChain,
    r_chain: PolymerChain,
    q_site: PhysicalSite,
    r_site: PhysicalSite,
    domain: Mapping[str, Any],
) -> tuple[str, float | None]:
    q_contacts, q_pocket, q_contact_count = contact_metrics_for_chain(q_chain, q_site.legacy_coords)
    r_contacts, r_pocket, r_contact_count = contact_metrics_for_chain(r_chain, r_site.legacy_coords)
    overlap = None
    if domain.get("transform") is not None and len(q_pocket) and len(r_pocket):
        overlap = pocket_overlap(q_pocket, r_pocket, domain["transform"])
    call = classify_hit(
        bool(domain.get("domain_structurally_supported")),
        overlap,
        query_contacts=q_contact_count,
    )
    return call, overlap


def _base_position_row(
    *,
    q_index: int,
    r_index: int,
    q_site: PhysicalSite,
    r_site: PhysicalSite,
) -> dict[str, Any]:
    q_parts = q_site.site_key.split("|")
    r_parts = r_site.site_key.split("|")
    q_instance_id: Any = (
        [q_parts[0], int(q_parts[1]), *q_parts[2:]] if len(q_parts) == 8 else q_site.site_key
    )
    r_instance_id: Any = (
        [r_parts[0], int(r_parts[1]), *r_parts[2:]] if len(r_parts) == 8 else r_site.site_key
    )
    return {
        "panel_id": "",
        "pair_id": "",
        "position_id": f"Q{q_index + 1}xR{r_index + 1}",
        "pair_position_id": f"Q{q_index + 1}xR{r_index + 1}",
        "query_site_index": q_index + 1,
        "reference_site_index": r_index + 1,
        "query_site_key": q_site.site_key,
        "reference_site_key": r_site.site_key,
        "query_site_primary_altloc": q_site.primary_altloc,
        "reference_site_primary_altloc": r_site.primary_altloc,
        "query_site_altloc": q_site.altloc_set,
        "reference_site_altloc": r_site.altloc_set,
        "query_site_instance_id": q_instance_id,
        "reference_site_instance_id": r_instance_id,
        "query_site_annotations": ";".join(q_site.annotation_site_ids),
        "reference_site_annotations": ";".join(r_site.annotation_site_ids),
        "query_pdb": q_site.pdb_id,
        "reference_pdb": r_site.pdb_id,
        "query_target_ligand_ccd": q_site.ccd,
        "reference_target_ligand_ccd": r_site.ccd,
        "query_ligand_heavy_atoms": int(q_site.primary_heavy_count),
        "reference_ligand_heavy_atoms": int(r_site.primary_heavy_count),
        "qa_value": int(q_site.primary_heavy_count),
        "selected_for_primary": False,
        "site_scope": "candidate_sensitivity",
        "frozen_baseline_preserved": True,
        "position_status": "OK_EVALUATED",
        "position_reason": "evaluated",
        "unresolved_reason": None,
        "legacy_call": None,
        "legacy_pocket_overlap": None,
    }


def evaluate_selected_pair(
    q_struct: StructureData,
    r_struct: StructureData,
    q_sites: Sequence[PhysicalSite],
    r_sites: Sequence[PhysicalSite],
    aligned_pairs: Sequence[tuple[int, int]],
    alnlen: int,
    *,
    has_domain_hit: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    position_rows: list[dict[str, Any]] = []
    for q_index, q_site in enumerate(q_sites):
        q_candidates = _site_chain_candidates(q_struct, q_site)
        for r_index, r_site in enumerate(r_sites):
            r_candidates = _site_chain_candidates(r_struct, r_site)
            q_ties = _top_contact_ties(q_candidates)
            r_ties = _top_contact_ties(r_candidates)
            chain_pairing_ambiguous = False
            row = _base_position_row(q_index=q_index, r_index=r_index, q_site=q_site, r_site=r_site)
            if not has_domain_hit:
                # Frozen raw rule: without a qualifying domain hit, every viable
                # site combination is NO_DOMAIN_HIT; report the top-ranked chain
                # context for labeling only and leave structural metrics unset.
                qch = q_candidates[0] if q_candidates else None
                rch = r_candidates[0] if r_candidates else None
                q_c = qch["contacts"] if qch else set()
                r_c = rch["contacts"] if rch else set()
                row.update({
                    "query_contact_chain": qch["chain"].auth if qch else None,
                    "reference_contact_chain": rch["chain"].auth if rch else None,
                    "query_chain": qch["chain"].auth if qch else None,
                    "reference_chain": rch["chain"].auth if rch else None,
                    "query_contact_count": len(q_c),
                    "reference_contact_count": len(r_c),
                    "query_contact_residues": contact_residue_labels(qch["chain"], q_c) if qch else "",
                    "reference_contact_residues": contact_residue_labels(rch["chain"], r_c) if rch else "",
                    "n_aligned_residue_pairs": None,
                    "n_resolved_ca_pairs": None,
                    "alignment_fraction_resolved": None,
                    "ca_rmsd_angstrom": None,
                    "fraction_of_resolved_ca_pairs_within_5A": None,
                    "fraction_ca_within_5A": None,
                    "domain_structurally_supported": None,
                    "n_aligned_pair_both_contact": None,
                    "n_both_contact": None,
                    "contact_pair_recall_query": None,
                    "contact_pair_recall_reference": None,
                    "contact_jaccard_aligned": None,
                    "primary_pocket_overlap": None,
                    "primary_call": "NO_DOMAIN_HIT",
                    "legacy_call": "NO_DOMAIN_HIT",
                    "legacy_pocket_overlap": None,
                    "legacy_sensitivity_call": "NO_DOMAIN_HIT",
                    "legacy_sensitivity_overlap": None,
                    "chain_pairing_ambiguous": False,
                    "chain_candidate_count_q": len(q_ties),
                    "chain_candidate_count_r": len(r_ties),
                    "chain_pair_combos_evaluated": 0,
                    "all_chain_pair_calls": ["NO_DOMAIN_HIT"],
                    "pair_observed_call": None,
                    "gate_pass": False,
                })
                position_rows.append(row)
                continue
            if not q_ties or not r_ties:
                call = "UNRESOLVED_DATA"
                chosen = None
                q_calls: list[str] = []
                candidate_combos = 0
                legacy_call = "UNRESOLVED_DATA"
                legacy_overlap = None
                legacy_sensitivity_call = "UNRESOLVED_DATA"
                legacy_sensitivity_overlap = None
                unresolved_reason = "no_contacting_self_mapped_chain_for_site"
            else:
                q_calls = []
                selected_q = q_ties[0]
                selected_r = r_ties[0]
                combos = []
                for q_cand in q_ties:
                    for r_cand in r_ties:
                        combo = _evaluate_chain_combo(q_cand, r_cand, aligned_pairs, alnlen)
                        combos.append(combo)
                        q_calls.append(combo["call"])
                distinct_calls = sorted({c["call"] for c in combos})
                candidate_combos = len(combos)
                chain_pairing_ambiguous = len(distinct_calls) > 1
                chosen = _evaluate_chain_combo(selected_q, selected_r, aligned_pairs, alnlen)
                call = "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS" if chain_pairing_ambiguous else chosen["call"]
                legacy_sensitivity_call, legacy_sensitivity_overlap = _legacy_combo(
                    selected_q["chain"], selected_r["chain"], q_site, r_site, chosen["domain"]
                )
                legacy_call = legacy_sensitivity_call if chain_pairing_ambiguous else None
                legacy_overlap = legacy_sensitivity_overlap if chain_pairing_ambiguous else None
                unresolved_reason = (
                    "tied_best_chain_pairings_yield_different_calls"
                    if chain_pairing_ambiguous
                    else None
                )
            chosen_side = chosen if chosen is not None else None
            d = chosen_side["domain"] if chosen_side else {}
            cm = chosen_side["contact_metrics"] if chosen_side else {}
            q_c = chosen_side["q_contacts"] if chosen_side else set()
            r_c = chosen_side["r_contacts"] if chosen_side else set()
            q_chain = chosen_side["q_side"]["chain"] if chosen_side else None
            r_chain = chosen_side["r_side"]["chain"] if chosen_side else None
            row.update({
                "query_contact_chain": q_chain.auth if q_chain else None,
                "reference_contact_chain": r_chain.auth if r_chain else None,
                "query_chain": q_chain.auth if q_chain else None,
                "reference_chain": r_chain.auth if r_chain else None,
                "query_contact_count": len(q_c),
                "reference_contact_count": len(r_c),
                "query_contact_residues": contact_residue_labels(q_chain, q_c) if q_chain else "",
                "reference_contact_residues": contact_residue_labels(r_chain, r_c) if r_chain else "",
                "n_aligned_residue_pairs": d.get("n_aligned_residue_pairs"),
                "n_resolved_ca_pairs": d.get("n_resolved_ca_pairs"),
                "alignment_fraction_resolved": d.get("alignment_fraction_resolved"),
                "ca_rmsd_angstrom": d.get("ca_rmsd_angstrom"),
                "fraction_of_resolved_ca_pairs_within_5A": d.get("fraction_ca_within_5A"),
                "fraction_ca_within_5A": d.get("fraction_ca_within_5A"),
                "domain_structurally_supported": d.get("domain_structurally_supported"),
                "n_aligned_pair_both_contact": cm.get("n_aligned_pair_both_contact"),
                "n_both_contact": cm.get("n_aligned_pair_both_contact"),
                "contact_pair_recall_query": cm.get("contact_pair_recall_query"),
                "contact_pair_recall_reference": cm.get("contact_pair_recall_reference"),
                "contact_jaccard_aligned": cm.get("contact_jaccard_aligned"),
                "primary_pocket_overlap": chosen_side["overlap"] if chosen_side else None,
                "primary_call": call,
                "legacy_call": legacy_call,
                "legacy_pocket_overlap": legacy_overlap if legacy_overlap is not None else legacy_sensitivity_overlap,
                "legacy_sensitivity_call": legacy_sensitivity_call,
                "legacy_sensitivity_overlap": legacy_sensitivity_overlap,
                "chain_pairing_ambiguous": chain_pairing_ambiguous,
                "chain_candidate_count_q": len(q_ties),
                "chain_candidate_count_r": len(r_ties),
                "chain_pair_combos_evaluated": candidate_combos,
                "all_chain_pair_calls": sorted(set(q_calls)),
                "unresolved_reason": unresolved_reason,
                "pair_observed_call": None,
                "gate_pass": False,
            })
            position_rows.append(row)
    # Selected positions are identified by the caller via selected_for_primary flags.
    return position_rows, {}


def pair_consensus(position_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    selected = [r for r in position_rows if r.get("selected_for_primary")]
    if not selected:
        return {
            "observed_primary_call": "UNRESOLVED_DATA",
            "observed_status": "UNRESOLVED_DATA",
            "observed_primary_label": "UNRESOLVED_DATA",
        }
    calls = [str(r["primary_call"]) for r in selected]
    unique_calls = sorted(set(calls))
    if len(unique_calls) == 1 and not unique_calls[0].startswith("UNKNOWN"):
        observed_call = unique_calls[0]
    elif any(c.startswith("UNKNOWN_") for c in unique_calls):
        observed_call = next(c for c in unique_calls if c.startswith("UNKNOWN_"))
    else:
        observed_call = "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    if observed_call.startswith("UNKNOWN_") or observed_call == "UNRESOLVED_DATA":
        label = "UNKNOWN_AMBIGUOUS_LIGAND_POSITION" if observed_call.startswith("UNKNOWN") else "UNRESOLVED_DATA"
    else:
        label = observed_call
    if len(selected) > 1 and observed_call == "SUPPORTED_DOMAIN_POCKET_OVERLAP":
        status = "OK_MULTI_POSITION_STABLE"
    elif len(selected) > 1 and not observed_call.startswith("UNKNOWN"):
        status = "OK_MULTI_POSITION_STABLE"
    elif observed_call.startswith("UNKNOWN"):
        status = observed_call
    else:
        status = "OK_UNIQUE_POSITION"
    return {
        "observed_primary_call": observed_call,
        "observed_status": status,
        "observed_primary_label": label,
    }


def gate_rule_passes(
    pair: Mapping[str, Any],
    observed_primary_call: str,
    observed_primary_label: str,
    selected_rows: Sequence[Mapping[str, Any]],
    all_rows_evaluated_non_legacy: bool,
    *,
    observed_status: str,
    total_rows: int,
    expected_combinations: int,
) -> bool:
    rule = pair.get("success_rule_id")
    selected_calls = [str(r["primary_call"]) for r in selected_rows]
    if rule == "exact_expected_call":
        return observed_primary_label == pair["expected_primary_call"]
    if rule == "multiposition_positive_support":
        # Frozen 2.5.4 rule: every site combination present, selected calls
        # non-empty, at least one SUPPORTED, and either all selected calls are
        # SUPPORTED or the pair-level status is explicit ligand-position ambiguity.
        if not all_rows_evaluated_non_legacy or total_rows != expected_combinations:
            return False
        if not selected_calls:
            return False
        if "SUPPORTED_DOMAIN_POCKET_OVERLAP" not in set(selected_calls):
            return False
        distinct = sorted(set(selected_calls))
        if len(distinct) == 1:
            return distinct == ["SUPPORTED_DOMAIN_POCKET_OVERLAP"]
        return observed_status == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    raise AuditError(f"unknown success_rule_id: {rule}")


def _alignment_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    orig = record.get("chosen_original")
    ext = record.get("chosen_extended")
    if orig is None and ext is not None:
        raise AuditError(f"extended alignment without original: {record.get('pair_id')}")
    if orig is not None:
        if ext is None:
            raise AuditError(f"original alignment without extended: {record.get('pair_id')}")
        ok, reason = _validate_extended_matching(orig, ext)
        if not ok:
            raise AuditError(f"extended row mismatch: {reason}")
        aligned = parse_alignment_strings(
            str(ext["qaln"]), str(ext["taln"]),
            int(float(ext["qstart"])), int(float(ext["qend"])),
            int(float(ext["tstart"])), int(float(ext["tend"])),
        )
        alnlen = int(orig["alnlen"])
    else:
        aligned = []
        alnlen = 0
    return {
        "original": orig,
        "extended": ext,
        "aligned_pairs": aligned,
        "alnlen": alnlen,
    }


def resolve_site_status_helper(sites: Sequence[PhysicalSite], selected_keys: Sequence[str]) -> list[PhysicalSite]:
    keys = set(selected_keys)
    return [s for s in sites if s.site_key in keys]


def pair_counts(pair_results: Sequence[Mapping[str, Any]], position_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    selected = [r for r in position_rows if r.get("selected_for_primary")]
    rule_pass = [r for r in pair_results if r["gate_pass"]]
    label_match = [r for r in pair_results if r["expected_call_matched"]]
    failures = sorted(r["pair_id"] for r in pair_results if not r["gate_pass"])
    ambiguous = [r["pair_id"] for r in pair_results if r["observed_status"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"]
    pdbs = sorted({r["query_pdb"] for r in pair_results} | {r["reference_pdb"] for r in pair_results})
    struct_pairs = sorted({tuple(sorted((r["query_pdb"], r["reference_pdb"]))) for r in pair_results})
    return {
        "pairs": len(pair_results),
        "pdb_count": len(pdbs),
        "pdb_ids": pdbs,
        "unique_unordered_structure_pairs": len(struct_pairs),
        "site_combinations_total": len(position_rows),
        "selected_site_combinations": len(selected),
        "rule_or_gate_pass_count": len(rule_pass),
        "expected_call_match_count": len(label_match),
        "failure_ids": failures,
        "ambiguous_ids": ambiguous,
        "fail_count": len(failures),
    }


def alignment_record_from_bundle(bundle: AlignmentBundle) -> dict[str, Any]:
    return {
        "pair_id": bundle.pair_id,
        "chosen_original": bundle.chosen_original,
        "chosen_extended": bundle.chosen_extended,
        "qualifying_count": bundle.qualifying_count,
        "original_rows_count": len(bundle.original_rows),
        "extended_rows_count": len(bundle.extended_rows),
        "extended_matching_count": bundle.extended_matching_count,
        "original_sha256": bundle.original_sha256,
        "extended_sha256": bundle.extended_sha256,
        "original_path": bundle.original_path,
        "extended_path": bundle.extended_path,
    }


# ---------------------------------------------------------------------------
# Stage 2.5.7 M56 pinned prerequisite loading, raw re-derivation, alignment.
# ---------------------------------------------------------------------------

def verify_pinned_w2_prereg() -> dict[str, Any]:
    """Load and cryptographically verify the frozen W2 M56 prereg/protocol."""
    pre_bytes = git_show_bytes(W2_PRE_REG_COMMIT, W2_PRE_REG_PATH)
    if sha256_bytes(pre_bytes) != W2_PREREG_SHA:
        raise AuditError("pinned W2 M56 preregistration SHA mismatch")
    protocol_bytes = git_show_bytes(W2_PRE_REG_COMMIT, W2_PROTOCOL_PATH)
    protocol_sha = sha256_bytes(protocol_bytes)
    if protocol_sha != W2_SUBMISSION_FILES[W2_PROTOCOL_PATH]:
        raise AuditError("pinned W2 M56 protocol SHA mismatch")
    pre = json.loads(pre_bytes)
    if pre.get("preregistration_status") != "FROZEN_BEFORE_EVALUATION":
        raise AuditError("W2 M56 preregistration is not frozen")
    if pre.get("panel_id") != "stage2_5_6_w2_independent_ambiguity_cross_target_v1":
        raise AuditError("unexpected W2 M56 panel_id")
    expected_counts = {
        "pairs": 8, "query_pdbs": 8, "reference_pdbs": 8, "unique_pdbs": 16,
        "query_site_instances_total": 26, "reference_site_instances_total": 18,
        "multi_position_site_combinations_total": 88, "structural_pairs": 8,
        "target_groups": 8,
    }
    for key, expected in expected_counts.items():
        if int(pre.get("counts", {}).get(key, -1)) != expected:
            raise AuditError(f"W2 M56 prereg count mismatch for {key}")
    thresholds = pre.get("evaluation_protocol", {}).get("fixed_thresholds", {})
    expected_thresholds = {
        "ca_rmsd_max_angstrom": 4.0, "contact_cutoff_angstrom": 5.0,
        "domain_identity_fraction": 0.3, "domain_min_aligned_length": 50,
        "pocket_overlap_partial_min": 0.2, "pocket_overlap_supported_min": 0.5,
        "pocket_radius_angstrom": 3.0, "within_5a_fraction_min": 0.6,
    }
    for key, expected in expected_thresholds.items():
        if abs(float(thresholds.get(key, -1)) - expected) > 1e-12:
            raise AuditError(f"W2 M56 prereg threshold mismatch for {key}")
    return {
        "pre": pre,
        "pre_bytes": pre_bytes,
        "protocol_bytes": protocol_bytes,
        "pre_sha256": sha256_bytes(pre_bytes),
        "protocol_sha256": protocol_sha,
    }


def verify_all_w2_pins() -> dict[str, str]:
    """Hash-pin all required W2 M56 commit blobs; no result is trusted/parsed here."""
    hashes: dict[str, str] = {}
    prereg_paths = {
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pre_registration.json",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/SELECTION_PROTOCOL.ko.md",
    }
    for path in sorted(prereg_paths):
        expected = W2_SUBMISSION_FILES[path]
        data = git_show_bytes(W2_PRE_REG_COMMIT, path)
        actual = sha256_bytes(data)
        if actual != expected:
            raise AuditError(f"pinned W2 prereg blob SHA mismatch: {path}")
        hashes[path] = actual
    result_paths = sorted(set(W2_SUBMISSION_FILES) - prereg_paths)
    for path in result_paths:
        expected = W2_SUBMISSION_FILES[path]
        data = git_show_bytes(W2_SUBMISSION_COMMIT, path)
        actual = sha256_bytes(data)
        if actual != expected:
            raise AuditError(f"pinned W2 submission blob SHA mismatch: {path}")
        hashes[path] = actual
    return hashes


def load_pinned_w2() -> tuple[dict[str, Any], dict[str, str]]:
    """Load pinned W2 preregistration and verify all pinned W2 blobs."""
    pre_wrap = verify_pinned_w2_prereg()
    blobs = verify_all_w2_pins()
    return pre_wrap["pre"], blobs


def verify_frozen_inputs(pre: Mapping[str, Any]) -> dict[str, Any]:
    """Verify every prereg frozen input against prereg commit blob or absolute file."""
    verified: dict[str, Any] = {}
    for item in pre.get("frozen_inputs", []):
        role = str(item["role"])
        path = str(item["path"])
        expected = str(item["sha256"])
        if path.startswith("/"):
            fp = Path(path)
            if not fp.is_file():
                raise AuditError(f"frozen input missing on disk: {role} {path}")
            data = fp.read_bytes()
        else:
            data = git_show_bytes(W2_PRE_REG_COMMIT, path)
        if len(data) != int(item.get("bytes", len(data))):
            raise AuditError(f"frozen input byte-count mismatch: {role}")
        actual = sha256_bytes(data)
        if actual != expected:
            raise AuditError(f"frozen input SHA mismatch: {role} {path}")
        verified[role] = {
            "bytes": len(data), "path": path, "sha256": actual,
            "source": "absolute_local_file" if path.startswith("/") else "pinned_git_blob",
        }
    if len(verified) < 15:
        raise AuditError("frozen input set incomplete")
    return verified


def derive_raw_inputs_m56(
    pre: Mapping[str, Any],
    *,
    local_cif_dir: Path | None = None,
) -> dict[str, Any]:
    """Independently parse raw CIFs, sequences and site inventory for M56."""
    frozen = verify_frozen_inputs(pre)
    if sha256_file(MMSEQS_BIN) != MMSEQS_SHA:
        raise AuditError("pinned MMseqs2 binary SHA mismatch")
    roster = list(pre["panel_roster"])
    if len(roster) != EXPECTED_M56_PAIRS:
        raise AuditError("M56 roster pair count mismatch")
    panel_sequences = pre["panel_sequences"]
    if len(panel_sequences) != EXPECTED_M56_PDBS:
        raise AuditError("M56 panel sequence count mismatch")
    panel_pdbs = sorted(panel_sequences)
    if len(set(panel_pdbs)) != EXPECTED_M56_PDBS:
        raise AuditError("M56 panel PDB identities are not unique")
    seq_by_pdb: dict[str, str] = {}
    seq_hashes: dict[str, str] = {}
    for pdb, rec in panel_sequences.items():
        seq = str(rec["sequence"])
        if len(seq) != int(rec["length"]) or len(seq) != int(rec["length"]):
            raise AuditError(f"panel sequence length mismatch for {pdb}")
        if not set(seq) <= AMINO_ACIDS:
            raise AuditError(f"non-standard panel sequence residue for {pdb}")
        h = sha256_bytes(seq.encode("ascii"))
        if h != rec["sha256_text"]:
            raise AuditError(f"panel sequence SHA mismatch for {pdb}")
        seq_by_pdb[pdb] = seq
        seq_hashes[pdb] = h
    if len(set(seq_hashes.values())) != 15:
        raise AuditError(
            f"M56 panel unique sequence count mismatch: {len(set(seq_hashes.values()))}"
        )
    seq_groups: dict[str, list[str]] = {}
    for pdb, h in seq_hashes.items():
        seq_groups.setdefault(h, []).append(pdb)
    duplicate_sequence_groups = sorted(
        sorted(pdbs) for pdbs in seq_groups.values() if len(pdbs) > 1
    )
    if duplicate_sequence_groups != [["9OD1", "9OJ7"]]:
        raise AuditError(
            f"unexpected M56 duplicate sequences: {duplicate_sequence_groups}"
        )

    # Prior reference fasta: independently parse and verify exact-match emptiness.
    prior_item = frozen.get("frozen_prior_reference_fasta")
    if not prior_item:
        raise AuditError("frozen prior reference fasta missing from prereg")
    prior_path = Path(prior_item["path"])
    prior_text = prior_path.read_text(encoding="utf-8")
    prior_records: list[tuple[str, str]] = []
    name: str | None = None
    parts: list[str] = []
    for line in prior_text.splitlines():
        if line.startswith(">"):
            if name is not None:
                prior_records.append((name, "".join(parts).strip()))
            name = line[1:].strip()
            parts = []
        else:
            parts.append(line.strip())
    if name is not None:
        prior_records.append((name, "".join(parts).strip()))
    if len(prior_records) != 4775:
        raise AuditError(f"prior reference fasta record count mismatch: {len(prior_records)}")
    prior_hashes = {sha256_bytes(seq.encode("ascii")) for _n, seq in prior_records}
    exact_matches = {
        pdb: [n for n, seq in prior_records if sha256_bytes(seq.encode("ascii")) == seq_hashes[pdb]]
        for pdb in panel_pdbs
        if seq_hashes[pdb] in prior_hashes
    }
    if exact_matches:
        raise AuditError(f"M56 panel sequence matches prior reference fasta: {exact_matches}")

    cif_hashes: dict[str, Any] = {}
    instances_by_pdb: dict[str, list[RawInstance]] = {}
    structures: dict[str, StructureData] = {}
    annotations_by_pdb: dict[str, tuple[list[dict[str, str]], bool]] = {}
    for pdb in panel_pdbs:
        meta = pre["candidate_cif_files"][pdb]
        candidate_paths: list[Path] = []
        if local_cif_dir is not None:
            candidate_paths.append(Path(local_cif_dir) / f"{pdb}.cif.gz")
        candidate_paths.append(Path(meta["path"]))
        cif_path = next((p for p in candidate_paths if p.is_file()), None)
        if cif_path is None:
            raise AuditError(f"raw candidate CIF missing for {pdb}")
        data = cif_path.read_bytes()
        if len(data) != int(meta["bytes"]):
            raise AuditError(f"raw candidate CIF byte count mismatch for {pdb}")
        actual = sha256_bytes(data)
        if actual != meta["sha256"]:
            raise AuditError(f"raw candidate CIF SHA mismatch for {pdb}")
        cif_hashes[pdb] = {
            "bytes": len(data), "sha256": actual,
            "path_basename": cif_path.name,
        }
        instances, all_zero = read_raw_instances(cif_path, pdb)
        annotate_duplicate_groups(instances)
        annots, annot_all_zero = parse_annotations(cif_path)
        if bool(all_zero) != bool(annot_all_zero):
            raise AuditError(f"annotation all-zero flag mismatch for {pdb}")
        annotations_by_pdb[pdb] = (annots, annot_all_zero)
        instances_by_pdb[pdb] = instances
        struct = parse_polymer_structure(cif_path)
        structures[pdb] = struct
        expected_chain_id = str(panel_sequences[pdb]["chain_id"])
        chain = target_chain(struct, expected_chain_id)
        if chain.auth != expected_chain_id:
            raise AuditError(f"target chain mismatch for {pdb}")
        chain_text = chain.sequence
        if chain_text != seq_by_pdb[pdb]:
            raise AuditError(f"raw CIF sequence mismatch for {pdb}")

    # Verify all physical sites against prereg site inventory.
    ccd_pairs = sorted({
        (str(pair["query_pdb"]), str(pair["query_target_ligand_ccd"])) for pair in roster
    } | {
        (str(pair["reference_pdb"]), str(pair["reference_target_ligand_ccd"])) for pair in roster
    })
    sites_by_pdb_ccd: dict[tuple[str, str], list[PhysicalSite]] = {}
    all_zero_by_key: dict[tuple[str, str], bool] = {}
    site_inventory_verified: list[str] = []
    expected_keys = {(pdb, ccd) for pdb in pre["site_inventory"] for ccd in pre["site_inventory"][pdb]}
    if set(ccd_pairs) != expected_keys:
        raise AuditError("site inventory key set differs from panel roster")
    for pdb, ccd in ccd_pairs:
        exp_list = pre["site_inventory"].get(pdb, {}).get(ccd)
        if exp_list is None:
            raise AuditError(f"missing prereg site inventory for {pdb} {ccd}")
        built = build_physical_sites(instances_by_pdb[pdb], ccd)
        if len(built) != len(exp_list):
            raise AuditError(f"site count mismatch for {pdb} {ccd}")
        by_key = {s.site_key: s for s in built}
        if len(by_key) != len(built):
            raise AuditError(f"duplicate physical site key for {pdb} {ccd}")
        for exp in exp_list:
            key = str(exp["site_key"])
            site = by_key.get(key)
            if site is None:
                raise AuditError(f"site key absent after independent parse: {pdb} {key}")
            checks = [
                (site.member_keys, exp["member_keys"]),
                (sorted(site.annotation_site_ids), sorted(exp["annotation_site_ids"])),
                (sorted(site.annotation_details), sorted(exp["annotation_details"])),
                (site.altloc_set, exp["altloc_set"]),
                (site.primary_altloc, exp["primary_altloc"]),
                (site.primary_heavy_count, int(exp["primary_heavy_atom_count"])),
                (site.flags, exp["physical_site_flags"]),
                (exp.get("duplicate_flags", []), []),
                (bool(exp.get("has_carbon", True)), True),
                (int(exp.get("heavy_atom_count", site.primary_heavy_count)),
                 site.primary_heavy_count),
            ]
            for got, want in checks:
                if got != want:
                    raise AuditError(
                        f"site inventory mismatch {pdb} {ccd} {key}: {got!r} != {want!r}"
                    )
            site_inventory_verified.append(key)
        sites_by_pdb_ccd[(pdb, ccd)] = built
        all_zero_by_key[(pdb, ccd)] = bool(annotations_by_pdb[pdb][1])

    notes = {str(x["pdb_id"]): x for x in pre.get("parser_notes", [])}
    if set(notes) != set(panel_pdbs):
        raise AuditError("parser_notes PDB set mismatch")
    for pdb in panel_pdbs:
        note = notes[pdb]
        ccds = sorted(pre["site_inventory"][pdb])
        selected_count = 0
        for ccd in ccds:
            sites = sites_by_pdb_ccd[(pdb, ccd)]
            selected_count += len(sites)
        if int(note["selected_site_count"]) != selected_count:
            raise AuditError(f"selected_site_count mismatch for {pdb}")
        if int(note["structural_annotation_site_count"]) != 0:
            raise AuditError(f"unexpected structural annotation site for {pdb}")
        if int(note["model_index"]) != 0:
            raise AuditError(f"unexpected model index for {pdb}")

    return {
        "frozen_inputs": frozen,
        "panel_pdbs": panel_pdbs,
        "seq_by_pdb": seq_by_pdb,
        "seq_hashes": seq_hashes,
        "unique_sequence_count": len(set(seq_hashes.values())),
        "duplicate_sequence_groups": duplicate_sequence_groups,
        "prior_reference_fasta": prior_item,
        "prior_reference_record_count": len(prior_records),
        "prior_reference_exact_matches": {},
        "candidate_cif_hashes": cif_hashes,
        "annotations_by_pdb": annotations_by_pdb,
        "structures": structures,
        "sites_by_pdb_ccd": sites_by_pdb_ccd,
        "all_zero_by_key": all_zero_by_key,
        "site_inventory_verified_count": len(site_inventory_verified),
        "site_inventory_verified_keys": site_inventory_verified,
        "structures_by_pdb": structures,
    }


def run_all_m56_alignments_m56(
    pre: Mapping[str, Any],
    raw: Mapping[str, Any],
    *,
    local_dir: Path = LOCAL_DIR,
) -> dict[str, Any]:
    """Run fresh MMseqs2 for every M56 pair and record all file hashes."""
    if sha256_file(MMSEQS_BIN) != MMSEQS_SHA:
        raise AuditError("pinned MMseqs2 binary SHA mismatch before alignment")
    align_dir = Path(local_dir) / "alignments"
    align_dir.mkdir(parents=True, exist_ok=True)
    records: dict[str, dict[str, Any]] = {}
    for pair in pre["panel_roster"]:
        pair_id = str(pair["pair_id"])
        qpdb = str(pair["query_pdb"])
        rpdb = str(pair["reference_pdb"])
        qseq_id = str(pair["query_sequence_id"])
        rseq_id = str(pair["reference_sequence_id"])
        qseq = raw["seq_by_pdb"][qpdb]
        rseq = raw["seq_by_pdb"][rpdb]
        bundle = run_mmseqs_pair(pair, qseq, rseq, qseq_id, rseq_id, align_dir)
        rec = alignment_record_from_bundle(bundle)
        rec["original_sha256"] = sha256_file(bundle.original_path) if Path(bundle.original_path).is_file() else sha256_bytes(b"")
        rec["extended_sha256"] = sha256_file(bundle.extended_path) if Path(bundle.extended_path).is_file() else sha256_bytes(b"")
        rec["original_relpath"] = str(Path("alignments") / pair_id / "original.tsv")
        rec["extended_relpath"] = str(Path("alignments") / pair_id / "extended.tsv")
        rec["original_bytes"] = (Path(bundle.original_path).stat().st_size if Path(bundle.original_path).is_file() else 0)
        rec["extended_bytes"] = (Path(bundle.extended_path).stat().st_size if Path(bundle.extended_path).is_file() else 0)
        rec["query_rows"] = bundle.original_rows
        rec["extended_rows"] = bundle.extended_rows
        records[pair_id] = rec
    result = {
        "alignment_dir_basename": "alignments",
        "mmseqs_binary": str(MMSEQS_BIN),
        "mmseqs_binary_sha256": MMSEQS_SHA,
        "pairs": records,
        "pair_count": len(records),
    }
    return result


def evaluate_m56_from_inputs(
    pre: Mapping[str, Any],
    raw: Mapping[str, Any],
    alignment_records: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Independently derive M56 position and pair verdicts from raw inputs."""
    roster = pre["panel_roster"]
    panel_id = pre["panel_id"]
    pair_results: list[dict[str, Any]] = []
    all_position_rows: list[dict[str, Any]] = []
    for pair in roster:
        pid = pair["pair_id"]
        if pid not in alignment_records:
            raise AuditError(f"missing alignment record for {pid}")
        al = _alignment_from_record(alignment_records[pid])
        qpdb = pair["query_pdb"]
        rpdb = pair["reference_pdb"]
        qstruct = raw["structures"][qpdb]
        rstruct = raw["structures"][rpdb]
        q_chain = target_chain(qstruct, pair["query_chain"])
        r_chain = target_chain(rstruct, pair["reference_chain"])
        if (
            len(q_chain.sequence) != int(pair["query_sequence_length"])
            or sequence_sha(q_chain.sequence) != pair["query_sequence_sha256"]
            or len(r_chain.sequence) != int(pair["reference_sequence_length"])
            or sequence_sha(r_chain.sequence) != pair["reference_sequence_sha256"]
        ):
            raise AuditError(f"pair sequence mismatch vs prereg for {pid}")
        q_ccd = pair["query_target_ligand_ccd"]
        r_ccd = pair["reference_target_ligand_ccd"]
        q_sites = raw["sites_by_pdb_ccd"][(qpdb, q_ccd)]
        r_sites = raw["sites_by_pdb_ccd"][(rpdb, r_ccd)]
        if [s.site_key for s in q_sites] != list(pair["query_site_keys"]) or [
            s.site_key for s in r_sites
        ] != list(pair["reference_site_keys"]):
            raise AuditError(f"pair site keys mismatch vs prereg for {pid}")
        q_status, q_key_list = resolve_site_status(q_sites, raw["all_zero_by_key"][(qpdb, q_ccd)])
        r_status, r_key_list = resolve_site_status(r_sites, raw["all_zero_by_key"][(rpdb, r_ccd)])
        q_status = str(q_status)
        r_status = str(r_status)
        q_seed_keys = set(q_key_list)
        r_seed_keys = set(r_key_list)
        q_selected_key_set = (
            {s.site_key for s in q_sites}
            if q_status == "MULTI_POSITION_PENDING"
            else (q_seed_keys if q_status in {"OK_UNIQUE_POSITION", "OK_ANNOTATED_UNIQUE"} else set())
        )
        r_selected_key_set = (
            {s.site_key for s in r_sites}
            if r_status == "MULTI_POSITION_PENDING"
            else (r_seed_keys if r_status in {"OK_UNIQUE_POSITION", "OK_ANNOTATED_UNIQUE"} else set())
        )
        q_eval_keys = q_selected_key_set
        r_eval_keys = r_selected_key_set
        selected_q = [s for s in q_sites if s.site_key in q_eval_keys]
        selected_r = [s for s in r_sites if s.site_key in r_eval_keys]
        has_domain_hit = al["original"] is not None
        rows, _ = evaluate_selected_pair(
            qstruct, rstruct, q_sites, r_sites, al["aligned_pairs"], int(al["alnlen"]),
            has_domain_hit=has_domain_hit,
        )
        pair_row_prefix = {
            "panel_id": panel_id,
            "pair_id": pid,
            "query_pdb": qpdb,
            "reference_pdb": rpdb,
            "query_target_ligand_ccd": q_ccd,
            "reference_target_ligand_ccd": r_ccd,
        }
        for q_index, q_site in enumerate(q_sites):
            for r_index, r_site in enumerate(r_sites):
                row = rows[q_index * len(r_sites) + r_index]
                row.update(pair_row_prefix)
                row["pair_position_id"] = f"{pid}:Q{q_index + 1}xR{r_index + 1}"
                row["position_id"] = row["pair_position_id"]
                row["selected_for_primary"] = bool(
                    q_site.site_key in q_selected_key_set and r_site.site_key in r_selected_key_set
                )
                row["site_scope"] = "primary_selection" if row["selected_for_primary"] else "candidate_sensitivity"
                row["frozen_baseline_preserved"] = True
                row["position_status"] = "OK_EVALUATED"
                row["position_primary_call"] = row["primary_call"]
                row["position_observed_call"] = row["primary_call"]
                row["position_reason"] = "evaluated"
                row.setdefault("query_ligand_heavy_atoms", q_site.primary_heavy_count)
                row.setdefault("reference_ligand_heavy_atoms", r_site.primary_heavy_count)
                row.setdefault("query_site_primary_heavy_atoms", q_site.primary_heavy_count)
                row.setdefault("reference_site_primary_heavy_atoms", r_site.primary_heavy_count)
                row.setdefault("unresolved_reason", None)
        selected_rows = [r for r in rows if r["selected_for_primary"]]
        selected_calls = [str(r["primary_call"]) for r in selected_rows]
        distinct_selected_calls = sorted(set(selected_calls))
        q_pending = q_status == "MULTI_POSITION_PENDING"
        r_pending = r_status == "MULTI_POSITION_PENDING"
        uniform = len(distinct_selected_calls) == 1 and bool(selected_calls)
        stable = uniform and distinct_selected_calls[0] != "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS"
        q_out = (
            ("OK_MULTI_POSITION_STABLE" if stable else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION")
            if q_pending else q_status
        )
        r_out = (
            ("OK_MULTI_POSITION_STABLE" if stable else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION")
            if r_pending else r_status
        )
        chain_ambiguous = any(bool(r.get("chain_pairing_ambiguous")) for r in selected_rows)
        if chain_ambiguous:
            observed_status = "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS"
        elif q_out.startswith("UNKNOWN"):
            observed_status = q_out
        elif r_out.startswith("UNKNOWN"):
            observed_status = r_out
        elif q_pending or r_pending:
            observed_status = "OK_MULTI_POSITION_STABLE" if uniform else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
        else:
            observed_status = q_out
        if chain_ambiguous:
            observed_call = "UNRESOLVED_DATA"
        elif observed_status.startswith("UNKNOWN"):
            observed_call = "UNRESOLVED_DATA" if has_domain_hit else "NO_DOMAIN_HIT"
        elif len(distinct_selected_calls) == 1:
            observed_call = distinct_selected_calls[0]
        elif not selected_calls:
            observed_call = "UNRESOLVED_DATA" if has_domain_hit else "NO_DOMAIN_HIT"
        else:
            observed_call = "UNRESOLVED_DATA"
        label = observed_status if observed_status.startswith("UNKNOWN") else observed_call
        for row in rows:
            row["pair_observed_call"] = observed_call
        all_evaluated = len(rows) == len(q_sites) * len(r_sites) and all(
            not str(r["primary_call"]).startswith("MISSING") for r in rows
        )
        gate = gate_rule_passes(
            pair, observed_call, label, selected_rows, all_evaluated,
            observed_status=observed_status,
            total_rows=len(rows),
            expected_combinations=len(q_sites) * len(r_sites),
        )
        for row in rows:
            row["gate_pass"] = bool(gate)
        orig = al["original"]
        def _orig(field: str) -> str | None:
            if orig is None or orig.get(field) is None:
                return None
            return str(orig[field])
        overlaps = [
            float(r["primary_pocket_overlap"])
            for r in selected_rows
            if r.get("primary_pocket_overlap") is not None
        ]
        rmsds = [
            float(r["ca_rmsd_angstrom"])
            for r in selected_rows
            if r.get("ca_rmsd_angstrom") is not None
        ]
        selected_query_residues = sorted({
            str(r.get("query_contact_residues") or "").strip()
            for r in selected_rows if str(r.get("query_contact_residues") or "").strip()
        })
        selected_reference_residues = sorted({
            str(r.get("reference_contact_residues") or "").strip()
            for r in selected_rows if str(r.get("reference_contact_residues") or "").strip()
        })
        record = alignment_records[pid]
        pair_results.append({
            "panel_id": panel_id,
            "pair_id": pid,
            "group": pair.get("group"),
            "pair_type": pair.get("pair_type"),
            "query_pdb": qpdb,
            "reference_pdb": rpdb,
            "query_chain": pair["query_chain"],
            "reference_chain": pair["reference_chain"],
            "query_sequence_id": pair["query_sequence_id"],
            "reference_sequence_id": pair["reference_sequence_id"],
            "query_sequence_length": int(pair["query_sequence_length"]),
            "reference_sequence_length": int(pair["reference_sequence_length"]),
            "query_target_ligand_ccd": q_ccd,
            "reference_target_ligand_ccd": r_ccd,
            "query_site_count": len(q_sites),
            "reference_site_count": len(r_sites),
            "site_combinations_total": len(rows),
            "site_combinations_evaluated": len(rows),
            "selected_site_combination_count": len(selected_rows),
            "selected_site_calls": selected_calls,
            "expected_primary_call": str(pair["expected_primary_call"]),
            "success_rule_id": str(pair["success_rule_id"]),
            "observed_primary_label": label,
            "observed_call": observed_call,
            "observed_status": observed_status,
            "gate_pass": bool(gate),
            "domain_hit": bool(has_domain_hit),
            "alignment_fident": _orig("fident") if orig else None,
            "alignment_alnlen": _orig("alnlen") if orig else None,
            "alignment_qstart": _orig("qstart") if orig else None,
            "alignment_qend": _orig("qend") if orig else None,
            "alignment_tstart": _orig("tstart") if orig else None,
            "alignment_tend": _orig("tend") if orig else None,
            "alignment_evalue": _orig("evalue") if orig else None,
            "alignment_bits": _orig("bits") if orig else None,
            "alignment_original_rows": int(record.get("original_rows_count", 0)),
            "alignment_qualifying_rows": int(record.get("qualifying_count", 0)),
            "alignment_extended_rows": int(record.get("extended_rows_count", 0)),
            "alignment_extended_matching_rows": int(record.get("extended_matching_count", 0)),
            "selected_max_query_contacts": max((int(r["query_contact_count"]) for r in selected_rows), default=0),
            "selected_max_reference_contacts": max((int(r["reference_contact_count"]) for r in selected_rows), default=0),
            "selected_query_contact_residues": " || ".join(selected_query_residues),
            "selected_reference_contact_residues": " || ".join(selected_reference_residues),
            "selected_pocket_overlaps": overlaps,
            "selected_ca_rmsd_min": min(rmsds) if rmsds else None,
            "unresolved_reason": None,
            "frozen_baseline_preserved": True,
            # Independent engine diagnostics (not part of W2 contract).
            "query_site_status": q_status,
            "reference_site_status": r_status,
            "query_selected_sites": [s.site_key for s in selected_q],
            "reference_selected_sites": [s.site_key for s in selected_r],
            "observed_primary_call": observed_call,
            "pair_observed_call": observed_call,
            "expected_call_matched": label == str(pair["expected_primary_call"]),
            "query_annotation_count": int(pair.get("query_annotation_count", 0)),
            "reference_annotation_count": int(pair.get("reference_annotation_count", 0)),
            "chain_pairing_ambiguous_any": any(bool(r.get("chain_pairing_ambiguous")) for r in rows),
            "selected_ca_rmsd_max": max(rmsds) if rmsds else None,
            "selected_overlap_min": min(overlaps) if overlaps else None,
            "selected_overlap_max": max(overlaps) if overlaps else None,
        })
        all_position_rows.extend(rows)
    summary_counts = pair_counts(pair_results, all_position_rows)
    return {
        "panel_id": panel_id,
        "pair_results": pair_results,
        "position_rows": all_position_rows,
        "counts": summary_counts,
    }


# ---------------------------------------------------------------------------
# W2 pinned TSV comparison, frozen baseline preservation, and invariants.
# ---------------------------------------------------------------------------

SCHEMA_ID = "step11_stage2_5_7_w3_m56_independent_v1"
EVIDENCE_JSON_NAME = "step11_stage2_5_7_w3_m56_independent.json"
EVIDENCE_MD_NAME = "step11_stage2_5_7_w3_m56_independent.md"
POSITION_LEDGER_NAME = "step11_stage2_5_7_w3_m56_position_ledger.tsv"
PAIR_LEDGER_NAME = "step11_stage2_5_7_w3_m56_pair_ledger.tsv"
MANIFEST_NAME = "step11_stage2_5_7_w3_m56_manifest.json"
LOCAL_DETAIL_MANIFEST_NAME = "local_detail_manifest.json"
LOCAL_ROOT_HINT = "~/.betelgeuze/benchmarks/step11_stage2_5_7/w3"
PRODUCTION_SCOPE = "REAL_M56_INDEPENDENT_W3_NO_SCIENTIFIC_APPROVAL"
REPORT_STATUS = "INTEGRITY_VERIFIED_PRODUCTION_APPROVAL_BLOCKED"
SYNTHETIC_SCOPE = "synthetic_only_review_not_production"
SYNTHETIC_PANEL_ID = "stage2_5_7_w3_synthetic_review_only_positive_v1"
SYNTHETIC_FIXTURE_SHA256 = "160ab8d1d8bebefac3e2c6f8d8a55f522eb434681ae999a249a23da7e231a7b5"

OLD48_REL = "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w3/step11_stage2_5_5_w3_audit.json"
OLD48_SHA = "4d8c6a09b938677a0556587baf48f96d24ad76298450058b4b5366de3ccfee01"
OLD_W3_SHA = OLD48_SHA
M55_W3_REL = "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w3/step11_stage2_5_6_w3_m55_independent.json"
M55_W3_SHA = "48064544b0bdfac3e5611fae3fc62e7db65c52f8879c12db738fba9a9d180a4c"
FROZEN_PROTOCOL_V2_2_REL = "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md"
FROZEN_PROTOCOL_V2_2_SHA = "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"

LEDGER_COLUMNS = [
    "panel_id", "pair_id", "pair_position_id", "query_pdb", "reference_pdb",
    "query_chain", "reference_chain",
    "query_target_ligand_ccd", "reference_target_ligand_ccd", "query_site_key",
    "reference_site_key", "query_site_annotations", "reference_site_annotations",
    "query_site_altloc", "reference_site_altloc", "query_site_instance_id",
    "reference_site_instance_id", "selected_for_primary", "site_scope",
    "query_ligand_heavy_atoms", "reference_ligand_heavy_atoms", "primary_call",
    "primary_pocket_overlap", "n_resolved_ca_pairs", "ca_rmsd_angstrom",
    "domain_structurally_supported", "alignment_fraction_resolved",
    "fraction_ca_within_5A", "n_both_contact", "chain_pairing_ambiguous",
    "query_contact_count", "reference_contact_count", "query_contact_residues",
    "reference_contact_residues", "gate_pass", "frozen_baseline_preserved",
    "unresolved_reason",
    "recomputed_independently", "synthetic_only", "production_evidence", "scope",
]

PAIR_LEDGER_COLUMNS = [
    "panel_id", "pair_id", "group", "pair_type", "query_pdb", "reference_pdb",
    "query_chain", "reference_chain", "query_sequence_id", "reference_sequence_id",
    "query_target_ligand_ccd", "reference_target_ligand_ccd", "query_site_count",
    "reference_site_count", "site_combinations_total", "site_combinations_evaluated",
    "selected_site_combination_count", "selected_site_calls", "expected_primary_call",
    "success_rule_id", "observed_primary_label", "observed_call", "observed_status",
    "gate_pass", "expected_call_matched", "domain_hit", "alignment_fident",
    "alignment_alnlen", "alignment_original_rows", "alignment_qualifying_rows",
    "alignment_extended_rows", "alignment_extended_matching_rows",
    "selected_pocket_overlaps", "selected_ca_rmsd_min", "selected_overlap_max",
    "chain_pairing_ambiguous_any", "frozen_baseline_preserved", "unresolved_reason",
    "recomputed_independently", "synthetic_only", "production_evidence", "scope",
]


def _float_close(a: Any, b: Any, tol: float = 1e-9) -> bool:
    if a in (None, "") or b in (None, ""):
        return a in (None, "") and b in (None, "")
    return abs(float(a) - float(b)) <= tol + 1e-12 * max(1.0, abs(float(a)), abs(float(b)))


def _norm_blank(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _cell_equal(ours: Any, theirs: Any) -> bool:
    o = _norm_blank(ours).strip()
    t = _norm_blank(theirs).strip()
    if o == t:
        return True
    if o and t:
        try:
            if abs(float(o) - float(t)) <= 1e-9 + 1e-12 * max(1.0, abs(float(o)), abs(float(t))):
                return True
        except (TypeError, ValueError):
            pass
    try:
        return json.loads(o) == json.loads(t)
    except (TypeError, ValueError, json.JSONDecodeError):
        return False


def load_w2_tsv(path: str) -> list[dict[str, str]]:
    if not path.startswith(W2_EVIDENCE_REL + "/") or path not in W2_SUBMISSION_FILES:
        raise AuditError(f"unexpected W2 TSV path: {path}")
    data = git_show_bytes(W2_SUBMISSION_COMMIT, path)
    expected = W2_SUBMISSION_FILES[path]
    if sha256_bytes(data) != expected:
        raise AuditError(f"pinned W2 TSV hash mismatch: {path}")
    text = data.decode("utf-8")
    lines = text.splitlines()
    if not lines:
        raise AuditError(f"empty W2 TSV: {path}")
    expected_header = PAIR_COLUMNS if path.endswith("pair_results.tsv") else POSITION_COLUMNS
    if lines[0].split("\t") != list(expected_header):
        raise AuditError(f"W2 TSV header mismatch: {path}")
    return list(csv.DictReader(io.StringIO(text), delimiter="\t"))


def verify_w2_column_agreement(
    pre: Mapping[str, Any],
    recomputed: Mapping[str, Any],
    w2_pairs: Sequence[Mapping[str, str]],
    w2_positions: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    if len(w2_pairs) != 8 or len(recomputed["pair_results"]) != 8:
        raise AuditError("pair count mismatch against pinned W2 M56 summary")
    w2_by_pair = {r["pair_id"]: r for r in w2_pairs}
    ours_by_pair = {r["pair_id"]: r for r in recomputed["pair_results"]}
    if len(w2_by_pair) != 8 or set(w2_by_pair) != set(ours_by_pair):
        raise AuditError("pair id set mismatch against pinned W2 M56 summary")
    pair_diffs: list[dict[str, Any]] = []
    checked_pair_fields = 0
    max_abs_diff = 0.0
    for pid in sorted(ours_by_pair):
        ours = ours_by_pair[pid]
        theirs = w2_by_pair[pid]
        for key in PAIR_COLUMNS:
            if key not in ours:
                raise AuditError(f"recomputed pair row missing W2 column {pid}:{key}")
            oval = ours[key]
            tval = theirs[key]
            equal = _cell_equal(oval, tval)
            if not equal:
                pair_diffs.append({"pair_id": pid, "field": key, "ours": oval, "w2": tval})
            if key == "selected_ca_rmsd_min" and oval not in (None, "") and tval not in (None, ""):
                max_abs_diff = max(max_abs_diff, abs(float(oval) - float(tval)))
            checked_pair_fields += 1
        if bool(ours["gate_pass"]) != (str(theirs["gate_pass"]) == "True"):
            pair_diffs.append({
                "pair_id": pid, "field": "gate_pass", "ours": ours["gate_pass"],
                "w2": theirs["gate_pass"],
            })
    if len(w2_positions) != 88 or len(recomputed["position_rows"]) != 88:
        raise AuditError("position row count mismatch against pinned W2 M56 summary")
    w2_pos_by_id = {r["pair_position_id"]: r for r in w2_positions}
    ours_pos_by_id = {r["pair_position_id"]: r for r in recomputed["position_rows"]}
    if len(w2_pos_by_id) != 88 or set(w2_pos_by_id) != set(ours_pos_by_id):
        raise AuditError("position id set mismatch against pinned W2 M56 summary")
    checked_pos_fields = 0
    position_diffs: list[dict[str, Any]] = []
    numeric_pos_fields = {
        "query_contact_count", "reference_contact_count", "query_ligand_heavy_atoms",
        "reference_ligand_heavy_atoms", "primary_pocket_overlap", "n_resolved_ca_pairs",
        "ca_rmsd_angstrom", "alignment_fraction_resolved", "fraction_ca_within_5A", "n_both_contact",
    }
    for pos_id in sorted(ours_pos_by_id):
        ours = ours_pos_by_id[pos_id]
        theirs = w2_pos_by_id[pos_id]
        for key in POSITION_COLUMNS:
            if key not in ours:
                raise AuditError(f"recomputed position row missing W2 column {pos_id}:{key}")
            oval = ours[key]
            tval = theirs[key]
            if key in numeric_pos_fields:
                equal = _float_close(oval, tval, 1e-9)
                if oval not in (None, "") and tval not in (None, ""):
                    max_abs_diff = max(max_abs_diff, abs(float(oval) - float(tval)))
            else:
                equal = _cell_equal(oval, tval)
            if not equal:
                position_diffs.append({
                    "pair_position_id": pos_id, "field": key, "ours": oval, "w2": tval,
                })
            checked_pos_fields += 1
    if pair_diffs or position_diffs:
        raise AuditError(
            f"W2 M56 column disagreement: pair_diffs={pair_diffs[:10]} "
            f"position_diffs={position_diffs[:10]}"
        )
    return {
        "pair_rows_checked": len(w2_pairs),
        "pair_fields_checked": checked_pair_fields,
        "position_rows_checked": len(w2_positions),
        "position_fields_checked": checked_pos_fields,
        "max_abs_metric_diff": max_abs_diff,
        "all_match_within_1e_9": True,
        "pair_differences": [],
        "position_differences": [],
    }


def load_old_baselines(pre: Mapping[str, Any], raw: Mapping[str, Any] | None = None) -> dict[str, Any]:
    old48_path = ROOT / OLD48_REL
    if not old48_path.is_file():
        raise AuditError(f"frozen Stage 2.5.5 W3 evidence missing: {OLD48_REL}")
    old48_sha = sha256_file(old48_path)
    if old48_sha != OLD48_SHA:
        raise AuditError(f"frozen old48 evidence changed: {old48_sha} != {OLD48_SHA}")
    old48 = read_json(old48_path)
    old31 = old48.get("old31_summary", {})
    combined = old48.get("combined_summary", {})
    if (
        int(old31.get("fail_pairs", -1)) != 4
        or int(combined.get("pass_pairs", -1)) != 40
        or int(combined.get("total_pairs", -1)) != 48
    ):
        raise AuditError("frozen old48 baseline denominator changed")
    old31_failures = sorted(old48.get("old31_actual_failure_ids", []))
    if old31_failures != ["N_10", "N_15", "P_02", "P_03"]:
        raise AuditError("frozen old31 failure ids changed")
    m55_path = ROOT / M55_W3_REL
    if not m55_path.is_file():
        raise AuditError(f"frozen Stage 2.5.6 W3 evidence missing: {M55_W3_REL}")
    m55_sha = sha256_file(m55_path)
    if m55_sha != M55_W3_SHA:
        raise AuditError(f"frozen M55 W3 evidence changed: {m55_sha} != {M55_W3_SHA}")
    m55 = read_json(m55_path)
    m55_counts = m55.get("counts", {})
    m55_inv = m55.get("m55_invariants", {})
    if (
        int(m55_counts.get("pairs", -1)) != 17
        or int(m55_counts.get("pdb_count", -1)) != 21
        or int(m55_counts.get("site_combinations_total", -1)) != 134
        or int(m55_counts.get("selected_site_combinations", -1)) != 104
        or int(m55_counts.get("rule_or_gate_pass_count", -1)) != 15
        or int(m55_counts.get("expected_call_match_count", -1)) != 13
        or sorted(m55_counts.get("failure_ids", [])) != ["M55_N03", "M55_U01"]
    ):
        raise AuditError("frozen M55 W3 baseline summary changed")
    if (
        m55.get("old_48_preserved_separately") is not True
        or m55.get("old_48_modified") is not False
        or m55.get("panel_id") == pre.get("panel_id")
    ):
        raise AuditError("frozen M55 panel separation flags changed")
    if (
        m55_inv.get("ambiguity_control_ids") != ["M55_A01", "M55_A02"]
        or m55_inv.get("ambiguity_control_structures") != ["4LUF", "4LUH"]
        or m55_inv.get("ambiguity_control_target_ligands") != ["LMR", "MLI"]
        or m55_inv.get("ambiguity_control_same_structure_pair_distinct_ligands") is not True
        or int(m55_inv.get("ambiguity_control_unique_structure_pairs", -1)) != 1
        or m55_inv.get("m05_supported_of_selected") != "2/12"
        or m55_inv.get("m06_supported_of_selected") != "1/6"
        or int(m55_inv.get("unique_sequences", -1)) != 17
        or int(m55_inv.get("unique_unordered_structure_pairs", -1)) != 13
        or int(m55_inv.get("prior_reference_records", -1)) != 4775
    ):
        raise AuditError("frozen M55 ambiguity preservation changed")
    m55_recomputed_pairs = m55["m55_recomputed"]["pair_results"]
    m55_pair_by_id = {str(r["pair_id"]): r for r in m55_recomputed_pairs}
    for pair_id, expected_string in (("M55_M05", "2/12"), ("M55_M06", "1/6")):
        selected_calls = m55_pair_by_id[pair_id]["selected_site_calls"]
        supported = sum(
            1 for call in selected_calls if call == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        )
        if f"{supported}/{len(selected_calls)}" != expected_string:
            raise AuditError(f"frozen M55 {pair_id} supported/selected count mismatch")
    m55_unique_structure_pairs = {
        tuple(sorted((str(r["query_pdb"]), str(r["reference_pdb"]))))
        for r in m55_recomputed_pairs
    }
    if len(m55_unique_structure_pairs) != 13:
        raise AuditError("frozen M55 unique unordered structure pair count changed")
    m55_pdbs = sorted({
        str(r["query_pdb"]) for r in m55["m55_recomputed"]["pair_results"]
    } | {
        str(r["reference_pdb"]) for r in m55["m55_recomputed"]["pair_results"]
    })
    m55_pairs = sorted(
        (str(r["panel_id"]), str(r["pair_id"]))
        for r in m55["m55_recomputed"]["pair_results"]
    )
    m55_pdbs_set = set(m55_pdbs)
    m55_seq_hashes = {
        str(r["sha256"]) for r in m55["raw_provenance"]["panel_sequence_rows"]
    }
    if len(m55_seq_hashes) != 17:
        raise AuditError("frozen M55 unique sequence count changed")
    if int(m55["raw_provenance"]["prior_reference_records"]) != 4775:
        raise AuditError("frozen M55 prior reference record count changed")
    old48_rows = old48.get("ledger_export", [])
    if not isinstance(old48_rows, list) or len(old48_rows) != 48:
        raise AuditError("frozen old48 ledger row count changed")
    old48_pdbs = sorted(
        {str(r["query_pdb"]) for r in old48_rows}
        | {str(r["reference_pdb"]) for r in old48_rows}
    )
    old48_pair_ids = sorted({str(r["pair_id"]) for r in old48_rows})
    old48_composite_pairs = sorted(
        {(str(r["panel_id"]), str(r["pair_id"])) for r in old48_rows}
    )
    m56_pdbs = sorted(raw["panel_pdbs"]) if raw is not None else sorted(pre["panel_sequences"])
    m56_pairs = sorted(
        (str(pre["panel_id"]), str(r["pair_id"]))
        for r in pre["panel_roster"]
    )
    m56_pair_ids = sorted(str(r["pair_id"]) for r in pre["panel_roster"])
    m56_pdbs_set = set(m56_pdbs)
    m56_seq_hashes = {
        str(v["sha256_text"]) for v in pre["panel_sequences"].values()
    }
    sequence_overlap_audit = pre.get("sequence_overlap_audit", {})
    if set(sequence_overlap_audit) != set(pre["panel_sequences"]):
        raise AuditError("M56 sequence overlap audit does not cover every panel sequence")
    for pdb_id, audit_row in sequence_overlap_audit.items():
        if (
            int(audit_row.get("old31_control_exact_match_count", -1)) != 0
            or int(audit_row.get("prior17_panel_exact_match_count", -1)) != 0
            or int(audit_row.get("m55_panel_exact_match_count", -1)) != 0
            or audit_row.get("old31_control_exact_matches") not in ([], None)
            or audit_row.get("prior17_panel_exact_matches") not in ([], None)
            or audit_row.get("m55_panel_exact_matches") not in ([], None)
            or audit_row.get("prior_reference_fasta_exact_matches") is not False
            or audit_row.get("prior_union_exact_match") is not False
        ):
            raise AuditError(f"M56 sequence overlap audit non-empty for {pdb_id}")
    prior17_panel_hash = old48.get("panel_hashes", {}).get("stage2_5_4_w2_independent_multiposition_v1", {})
    prior17_pre_commit = str(prior17_panel_hash.get("pre_registration_commit", ""))
    prior17_pre_sha = str(prior17_panel_hash.get("pre_registration_sha256", ""))
    prior17_pre_path = "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/pre_registration.json"
    prior17_pre_bytes = git_show_bytes(prior17_pre_commit, prior17_pre_path)
    if sha256_bytes(prior17_pre_bytes) != prior17_pre_sha:
        raise AuditError("pinned prior17 pre-registration hash mismatch")
    prior17_pre = json.loads(prior17_pre_bytes)
    prior17_pre_sequences = prior17_pre.get("panel_sequences", {})
    prior17_seq_hashes = {
        str(
            v.get("sha256_text")
            or sequence_sha(str(v.get("sequence", "")))
        )
        for v in prior17_pre_sequences.values()
    }
    old48_sequence_overlap = sorted(m56_seq_hashes & prior17_seq_hashes)
    overlaps = {
        "m56_vs_old48_pair_intersection": sorted(set(m56_pair_ids) & set(old48_pair_ids)),
        "m56_vs_old48_composite_pair_intersection": sorted(set(m56_pairs) & set(old48_composite_pairs)),
        "m56_vs_old48_pdb_intersection": sorted(m56_pdbs_set & set(old48_pdbs)),
        "m56_vs_old48_sequence_intersection": old48_sequence_overlap,
        "m56_vs_m55_pair_intersection": sorted(
            {str(r["pair_id"]) for r in pre["panel_roster"]}
            & {str(r["pair_id"]) for r in m55["m55_recomputed"]["pair_results"]}
        ),
        "m56_vs_m55_pdb_intersection": sorted(m56_pdbs_set & m55_pdbs_set),
        "m56_vs_m55_sequence_intersection": sorted(m56_seq_hashes & m55_seq_hashes),
        "m56_vs_m55_composite_pair_intersection": sorted(set(m56_pairs) & set(m55_pairs)),
        "m56_vs_m55_panel_id_equal": str(pre["panel_id"]) == str(m55.get("panel_id")),
    }
    if any(overlaps.values()):
        raise AuditError(f"M56 panel overlaps frozen M55 panel: {overlaps}")
    forbidden = pre.get("forbidden_reuse_checks", {})
    for key in (
        "exact_prior_any_sequence_match_in_selected_panel",
        "exact_prior_reference_sequence_match_in_selected_panel",
        "m55_pair_intersection",
        "m55_pdb_intersection",
        "old31_pair_intersection",
        "old31_pdb_intersection",
        "prior17_pair_intersection",
        "prior17_pdb_intersection",
        "prior_roster_pair_ids_reused",
    ):
        if forbidden.get(key) not in ([], None):
            raise AuditError(f"non-empty prereg forbidden reuse check {key}: {forbidden.get(key)}")
    return {
        "old48_baseline": {
            "path": OLD48_REL,
            "sha256": old48_sha,
            "combined_total_pairs": 48,
            "combined_pass_pairs": 40,
            "combined_fail_pairs": 8,
            "old31_pass_pairs": 27,
            "old31_fail_pairs": 4,
            "old31_failure_ids": old31_failures,
            "prior17_pass_pairs": 13,
            "prior17_failure_ids": ["A_01", "A_02", "N_03", "S_03"],
            "modified": False,
        },
        "m55_baseline": {
            "path": M55_W3_REL,
            "sha256": m55_sha,
            "panel_id": m55.get("panel_id"),
            "pairs": 17,
            "pdb_count": 21,
            "site_combinations_total": 134,
            "selected_site_combinations": 104,
            "rule_or_gate_pass_count": 15,
            "expected_call_match_count": 13,
            "failure_ids": ["M55_N03", "M55_U01"],
            "ambiguity_control_ids": ["M55_A01", "M55_A02"],
            "ambiguity_control_structures": ["4LUF", "4LUH"],
            "ambiguity_control_target_ligands": ["LMR", "MLI"],
            "ambiguity_control_same_structure_pair_distinct_ligands": True,
            "ambiguity_control_unique_structure_pairs": 1,
            "m05_supported_of_selected": "2/12",
            "m06_supported_of_selected": "1/6",
            "unique_sequences": 17,
            "unique_unordered_structure_pairs": 13,
            "prior_reference_records": 4775,
            "old48_separate": True,
            "modified": False,
        },
        "panel_separation": {
            **overlaps,
            "m56_unique_sequence_count": len(m56_seq_hashes),
            "m56_unique_pdb_count": len(m56_pdbs_set),
            "old48_pair_count": len(old48_composite_pairs),
            "old48_unique_pair_id_count": len(old48_pair_ids),
            "old48_pdb_count": len(old48_pdbs),
            "old48_prior17_unique_sequence_count": len(prior17_seq_hashes),
            "old48_pair_id_overlap_checked": True,
            "old48_sequence_overlap_checked_via_pinned_prereg_audit": True,
            "old48_old31_sequence_overlap_checked_via_w2_prereg_audit": True,
            "m55_sequence_row_count": len(m55_seq_hashes),
            "forbidden_reuse_checks_all_empty": True,
            "m56_panel_id": str(pre["panel_id"]),
            "m55_panel_id": m55.get("panel_id"),
            "old48_combined_panel_ids": ["stage2_5_old13", "stage2_5_1_new9", "stage2_5_2_fresh9", "stage2_5_4_w2_independent_multiposition_v1"],
        },
    }


def load_preserved_w3_invariants() -> dict[str, Any]:
    old48_path = ROOT / OLD48_REL
    if not old48_path.is_file() or sha256_file(old48_path) != OLD48_SHA:
        raise AuditError("frozen Stage 2.5.5 W3 evidence missing or modified")
    old = read_json(old48_path)
    inv = old.get("w3_invariants")
    guards = old.get("non_sealing_guards")
    if not isinstance(inv, Mapping) or not isinstance(guards, Mapping):
        raise AuditError("preserved W3 invariants/guards missing")
    counts = inv.get("counts", {})
    if (
        int(inv.get("official_K_preserved", -1)) != 101
        or inv.get("four_hp7_unknown_preserved") is not True
        or int(counts.get("roster", -1)) != 293
        or int(counts.get("corrected_clear_198", -1)) != 198
        or int(counts.get("structural_pb_pass", -1)) != 82
        or int(counts.get("corrected_clear_and_pb_pass_37", -1)) != 37
    ):
        raise AuditError("preserved W3 K/roster/clear/PB/four_HP7 invariants changed")
    protocol_path = ROOT / FROZEN_PROTOCOL_V2_2_REL
    if not protocol_path.is_file() or sha256_file(protocol_path) != FROZEN_PROTOCOL_V2_2_SHA:
        raise AuditError("frozen Protocol v2.2 file missing or modified")
    if (ROOT / "locked_v1").exists():
        raise AuditError("forbidden locked_v1 directory present while non-sealing guard active")
    required_guards = {
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "vault_sealed": False,
        "sealing_allowed": False,
        "training_allowed": False,
        "docking_allowed": False,
        "inference_allowed": False,
        "new_criterion_application_authorized": False,
    }
    for key, expected in required_guards.items():
        if guards.get(key) != expected:
            raise AuditError(f"preserved guard {key} changed: {guards.get(key)!r}")
    claims = guards.get("claim_flags", {})
    if not isinstance(claims, Mapping) or not claims or any(v is not False for v in claims.values()):
        raise AuditError("preserved claim_flags changed/truthy")
    return {
        "old_evidence_sha256": OLD48_SHA,
        "w3_invariants": dict(inv),
        "official_K_preserved": 101,
        "roster_293_preserved": True,
        "corrected_clear_198_preserved": True,
        "structural_pb_pass_82_preserved": True,
        "clear_and_pb_pass_37_preserved": True,
        "four_hp7_unknown_preserved": True,
        "non_sealing_guards": dict(guards),
        "protocol_v2_2": {
            "path": FROZEN_PROTOCOL_V2_2_REL,
            "sha256": FROZEN_PROTOCOL_V2_2_SHA,
            "preserved": True,
        },
    }


def load_old_w3_baseline() -> dict[str, Any]:
    """M55-compatible old 48-pair baseline loader (no M56 pre needed)."""
    old48_path = ROOT / OLD48_REL
    if not old48_path.is_file():
        raise AuditError(f"frozen Stage 2.5.5 W3 evidence missing: {OLD48_REL}")
    old48_sha = sha256_file(old48_path)
    if old48_sha != OLD48_SHA:
        raise AuditError(f"old Stage 2.5.5 W3 evidence changed: {old48_sha} != {OLD48_SHA}")
    old48 = read_json(old48_path)
    old31 = old48.get("old31_summary", {})
    combined = old48.get("combined_summary", {})
    if (
        int(old31.get("fail_pairs", -1)) != 4
        or int(combined.get("pass_pairs", -1)) != 40
        or int(combined.get("total_pairs", -1)) != 48
    ):
        raise AuditError("old 48-pair baseline summary mismatch")
    old31_failures = sorted(old48.get("old31_actual_failure_ids", []))
    if old31_failures != ["N_10", "N_15", "P_02", "P_03"]:
        raise AuditError("old31 failure ids changed")
    return {
        "path": OLD48_REL,
        "sha256": old48_sha,
        "combined_total_pairs": 48,
        "combined_pass_pairs": 40,
        "combined_fail_pairs": 8,
        "old31_pass_pairs": 27,
        "old31_fail_pairs": 4,
        "old31_failure_ids": old31_failures,
        "prior17_pass_pairs": 13,
        "prior17_failure_ids": ["A_01", "A_02", "N_03", "S_03"],
        "modified": False,
    }


def load_old_w3_preserved() -> dict[str, Any]:
    return load_preserved_w3_invariants()


def assert_m56_invariants(
    pre: Mapping[str, Any],
    raw: Mapping[str, Any],
    recomputed: Mapping[str, Any],
    w2_agreement: Mapping[str, Any],
    baselines: Mapping[str, Any],
    pins: Mapping[str, Any],
) -> dict[str, Any]:
    counts = recomputed["counts"]
    pairs = recomputed["pair_results"]
    rows = recomputed["position_rows"]
    if counts["pairs"] != 8 or counts["pdb_count"] != 16:
        raise AuditError(f"unexpected M56 panel dimensions: {counts}")
    if counts["unique_unordered_structure_pairs"] != 8:
        raise AuditError("M56 unique unordered structure pairs != 8")
    if counts["site_combinations_total"] != 88 or counts["selected_site_combinations"] != 88:
        raise AuditError(f"unexpected M56 combination counts: {counts}")
    if counts["rule_or_gate_pass_count"] != 6:
        raise AuditError(f"M56 rule/gate pass count != 6: {counts['rule_or_gate_pass_count']}")
    if counts["expected_call_match_count"] != 4:
        raise AuditError(f"M56 label match count != 4: {counts['expected_call_match_count']}")
    if sorted(counts["failure_ids"]) != ["M56_A02", "M56_N01"]:
        raise AuditError(f"M56 failure ids changed: {counts['failure_ids']}")
    if raw["unique_sequence_count"] != 15 or raw["duplicate_sequence_groups"] != [["9OD1", "9OJ7"]]:
        raise AuditError("M56 unique/duplicate sequence expectations changed")
    if raw["prior_reference_record_count"] != 4775:
        raise AuditError("prior reference fasta record count != 4775")
    if raw["prior_reference_exact_matches"]:
        raise AuditError("M56 panel has prior reference exact sequence matches")
    if raw["site_inventory_verified_count"] != 44:
        raise AuditError("M56 physical site inventory count != 44")
    by_id = {p["pair_id"]: p for p in pairs}
    if len(by_id) != 8 or set(by_id) != set(EXPECTED_M56_PAIR_OUTCOMES):
        raise AuditError("M56 pair id set mismatch")
    for pid, (label, call, status, gate, total, selected) in EXPECTED_M56_PAIR_OUTCOMES.items():
        p = by_id[pid]
        if (
            p["observed_primary_label"] != label
            or p["observed_call"] != call
            or p["observed_status"] != status
            or bool(p["gate_pass"]) != gate
            or int(p["site_combinations_total"]) != total
            or int(p["site_combinations_evaluated"]) != total
            or int(p["selected_site_combination_count"]) != selected
        ):
            raise AuditError(f"{pid} outcome changed: {p['observed_primary_label']}/{p['observed_call']}/{p['observed_status']}/{p['gate_pass']}")
    rule_pass_ids = sorted(p["pair_id"] for p in pairs if p["gate_pass"])
    label_match_ids = sorted(p["pair_id"] for p in pairs if str(p["observed_primary_label"]) == str(p["expected_primary_call"]))
    failure_ids = sorted(p["pair_id"] for p in pairs if not p["gate_pass"])
    unknown_status_ids = sorted(p["pair_id"] for p in pairs if p["observed_status"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION")
    if rule_pass_ids != EXPECTED_M56_RULE_PASS_IDS:
        raise AuditError(f"M56 rule-pass ids changed: {rule_pass_ids}")
    if label_match_ids != EXPECTED_M56_LABEL_MATCH_IDS:
        raise AuditError(f"M56 label-match ids changed: {label_match_ids}")
    if failure_ids != ["M56_A02", "M56_N01"]:
        raise AuditError(f"M56 failure ids changed: {failure_ids}")
    if unknown_status_ids != sorted(EXPECTED_M56_UNKNOWN_STATUS):
        raise AuditError(f"M56 UNKNOWN status ids changed: {unknown_status_ids}")
    # A01/A02/A03 are independent ambiguity controls; P01/P02 rule-pass only
    # through the multiposition ambiguity clause, never by exact label match.
    for pid in ("M56_A01", "M56_A03", "M56_P01", "M56_P02"):
        p = by_id[pid]
        if (
            p["observed_call"] != "UNRESOLVED_DATA"
            or p["observed_status"] != "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
            or not p["gate_pass"]
            or p["observed_primary_label"] != "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
        ):
            raise AuditError(f"{pid} ambiguity/rule-pass outcome changed")
    if by_id["M56_A02"]["observed_status"] != "OK_MULTI_POSITION_STABLE" or by_id["M56_A02"]["gate_pass"]:
        raise AuditError("M56_A02 failure outcome changed")
    if by_id["M56_N01"]["observed_call"] != "PARTIAL_DOMAIN_POCKET_OVERLAP" or by_id["M56_N01"]["gate_pass"]:
        raise AuditError("M56_N01 failure outcome changed")
    if by_id["M56_N02"]["observed_call"] != "NO_DOMAIN_HIT" or not by_id["M56_N02"]["gate_pass"]:
        raise AuditError("M56_N02 NO_DOMAIN_HIT outcome changed")
    if by_id["M56_P03"]["observed_call"] != "SUPPORTED_DOMAIN_POCKET_OVERLAP" or not by_id["M56_P03"]["gate_pass"]:
        raise AuditError("M56_P03 positive outcome changed")
    # Per-position denominators and composite keys.
    if len(rows) != 88:
        raise AuditError(f"M56 position row count != 88: {len(rows)}")
    pair_keys = [(p["panel_id"], p["pair_id"]) for p in pairs]
    if len(set(pair_keys)) != 8:
        raise AuditError("duplicate composite pair keys in M56 result")
    pos_keys = [(p["panel_id"], p["pair_id"], p["pair_position_id"]) for p in rows]
    if len(set(pos_keys)) != 88:
        raise AuditError("duplicate composite position keys in M56 result")
    per_pair_positions: dict[str, int] = defaultdict(int)
    for row in rows:
        per_pair_positions[str(row["pair_id"])] += 1
    for pair in pre["panel_roster"]:
        pid = str(pair["pair_id"])
        expected_n = int(pair["query_site_count"]) * int(pair["reference_site_count"])
        if per_pair_positions[pid] != expected_n:
            raise AuditError(f"position denominator mismatch for {pid}")
    if w2_agreement.get("pair_rows_checked") != 8 or w2_agreement.get("position_rows_checked") != 88:
        raise AuditError("W2 comparison row count mismatch")
    if w2_agreement.get("pair_fields_checked") != 8 * len(PAIR_COLUMNS) or w2_agreement.get("position_fields_checked") != 88 * len(POSITION_COLUMNS):
        raise AuditError("W2 comparison field count mismatch")
    if not w2_agreement.get("all_match_within_1e_9") or w2_agreement.get("max_abs_metric_diff") != 0.0:
        raise AuditError("W2 comparison residual mismatch")
    if w2_agreement.get("pair_differences") or w2_agreement.get("position_differences"):
        raise AuditError("W2 comparison differences present")
    # W2 pin/prereg digest checks and no prior-panel reuse.
    if pins.get("pre_sha256") != W2_PREREG_SHA:
        raise AuditError("W2 prereg digest mismatch")
    if len(pins.get("w2_committed_blob_hashes", {})) < len(W2_SUBMISSION_FILES):
        raise AuditError("W2 committed blob pin set incomplete")
    # Preserved M55/old48 panel separation and W3 static invariants.
    old48 = baselines["old48_baseline"]
    m55 = baselines["m55_baseline"]
    if (
        old48["combined_total_pairs"] != 48 or old48["combined_pass_pairs"] != 40
        or old48["old31_pass_pairs"] != 27 or old48["old31_fail_pairs"] != 4
        or old48["prior17_pass_pairs"] != 13
        or old48["old31_failure_ids"] != ["N_10", "N_15", "P_02", "P_03"]
        or old48["prior17_failure_ids"] != ["A_01", "A_02", "N_03", "S_03"]
        or old48["modified"] is not False
    ):
        raise AuditError("old48 baseline preservation invariant mismatch")
    if (
        m55["pairs"] != 17 or m55["pdb_count"] != 21
        or m55["site_combinations_total"] != 134 or m55["selected_site_combinations"] != 104
        or m55["rule_or_gate_pass_count"] != 15 or m55["expected_call_match_count"] != 13
        or m55["failure_ids"] != ["M55_N03", "M55_U01"]
        or m55["ambiguity_control_ids"] != ["M55_A01", "M55_A02"]
        or m55["ambiguity_control_structures"] != ["4LUF", "4LUH"]
        or m55["ambiguity_control_target_ligands"] != ["LMR", "MLI"]
        or m55["ambiguity_control_same_structure_pair_distinct_ligands"] is not True
        or m55["ambiguity_control_unique_structure_pairs"] != 1
        or m55["m05_supported_of_selected"] != "2/12"
        or m55["m06_supported_of_selected"] != "1/6"
        or m55["unique_sequences"] != 17
        or m55["unique_unordered_structure_pairs"] != 13
        or m55["prior_reference_records"] != 4775
        or m55["old48_separate"] is not True or m55["modified"] is not False
    ):
        raise AuditError("M55 baseline preservation invariant mismatch")
    sep = baselines["panel_separation"]
    if (
        sep["m56_vs_old48_pair_intersection"]
        or sep["m56_vs_old48_composite_pair_intersection"]
        or sep["m56_vs_old48_pdb_intersection"]
        or sep["m56_vs_old48_sequence_intersection"]
        or sep["m56_vs_m55_pair_intersection"]
        or sep["m56_vs_m55_pdb_intersection"]
        or sep["m56_vs_m55_sequence_intersection"]
        or sep["m56_vs_m55_composite_pair_intersection"]
        or sep["m56_vs_m55_panel_id_equal"] is not False
        or sep["forbidden_reuse_checks_all_empty"] is not True
        or sep["old48_pair_count"] != 48
        or sep["old48_pdb_count"] != 80
        or sep["m56_unique_sequence_count"] != 15
    ):
        raise AuditError("M56 panel separation invariant mismatch")
    preserved = load_preserved_w3_invariants()
    if (
        preserved["official_K_preserved"] != 101
        or preserved["roster_293_preserved"] is not True
        or preserved["corrected_clear_198_preserved"] is not True
        or preserved["structural_pb_pass_82_preserved"] is not True
        or preserved["clear_and_pb_pass_37_preserved"] is not True
        or preserved["four_hp7_unknown_preserved"] is not True
    ):
        raise AuditError("preserved W3 invariant mismatch")
    # Group dimensions and ambiguity counts.
    groups = {g: 0 for g in {
        "ambiguous_multi_position", "multiposition_positive_site_matched",
        "single_position_positive", "domain_matched_pocket_discordant_negative",
        "nonhomolog_negative",
    }}
    for pair in pre["panel_roster"]:
        groups[str(pair["group"])] = groups.get(str(pair["group"]), 0) + 1
    expected_groups = {
        "ambiguous_multi_position": 3,
        "multiposition_positive_site_matched": 2,
        "single_position_positive": 1,
        "domain_matched_pocket_discordant_negative": 1,
        "nonhomolog_negative": 1,
    }
    if groups != expected_groups:
        raise AuditError(f"M56 group counts changed: {groups}")
    return {
        "pairs": 8,
        "pdb_count": 16,
        "unique_sequences": 15,
        "duplicate_sequence_groups": [["9OD1", "9OJ7"]],
        "unique_unordered_structure_pairs": 8,
        "site_combinations_total": 88,
        "selected_site_combinations": 88,
        "rule_or_gate_pass_count": 6,
        "expected_call_match_count": 4,
        "failure_ids": ["M56_A02", "M56_N01"],
        "rule_pass_ids": rule_pass_ids,
        "label_match_ids": label_match_ids,
        "unknown_status_ids": unknown_status_ids,
        "group_counts": groups,
        "prior_reference_record_count": 4775,
        "prior_reference_exact_matches": {},
        "site_inventory_verified_count": 44,
        "query_site_instances_total": 26,
        "reference_site_instances_total": 18,
        "pair_column_count": len(PAIR_COLUMNS),
        "position_column_count": len(POSITION_COLUMNS),
        "w2_column_agreement": dict(w2_agreement),
        "old48_baseline": old48,
        "m55_baseline": m55,
        "panel_separation": sep,
        "preserved_w3_invariants": preserved,
        "integrity_verified_independently": True,
        "scientific_approval_status": "BLOCKED",
        "old48_baseline_independently_reverified": True,
        "m55_panel_preserved": True,
        "synthetic_positive_gate_pass": True,
        "synthetic_positive_fixture_isolated": True,
    }


def canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256_canonical(payload: Any) -> str:
    return sha256_bytes(canonical_json_bytes(payload))


def build_synthetic_positive_fixture() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for j, pid in enumerate(sorted(EXPECTED_M56_PAIR_OUTCOMES), start=1):
        rows.append({
            "scope": SYNTHETIC_SCOPE,
            "synthetic_only": True,
            "production_evidence": False,
            "panel_id": SYNTHETIC_PANEL_ID,
            "pair_id": pid,
            "expected_primary_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
            "observed_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
            "gate_pass": True,
            "synthetic_positive_row": j,
        })
    return rows


def build_synthetic_success_approval() -> dict[str, Any]:
    rows = build_synthetic_positive_fixture()
    return {
        "scope": SYNTHETIC_SCOPE,
        "synthetic_only": True,
        "production_approval": False,
        "production_evidence": False,
        "decision": "APPROVE_REVIEW_ONLY_SYNTHETIC_POSITIVE",
        "approval_id": "SYNTHETIC-TEST-ONLY-NOT-A-REAL-APPROVAL",
        "panel_ids": [SYNTHETIC_PANEL_ID],
        "row_count": 8,
        "ledger_sha256": sha256_canonical(rows),
        "note": "Isolated synthetic M56 review-only fixture; proves approval-integrity success path, never production evidence.",
    }


def verify_approval_ledger(
    rows: Sequence[Mapping[str, Any]],
    approval: Mapping[str, Any] | None,
    *,
    expected_pin_sha256: str,
    mode: str,
) -> dict[str, Any]:
    if mode != "synthetic":
        raise AuditError("production scientific approval is BLOCKED; only isolated synthetic review-only mode is permitted")
    if expected_pin_sha256 != SYNTHETIC_FIXTURE_SHA256:
        raise AuditError("synthetic approval pin mismatch")
    if not isinstance(approval, Mapping):
        raise AuditError("approval record missing")
    if len(rows) != 8:
        raise AuditError(f"synthetic approval ledger must contain exactly 8 rows, got {len(rows)}")
    keys = [(str(r.get("panel_id")), str(r.get("pair_id"))) for r in rows]
    if len(set(keys)) != len(keys):
        raise AuditError("duplicate composite (panel_id,pair_id) key in approval ledger")
    for row in rows:
        if row.get("synthetic_only") is not True or row.get("production_evidence") is not False:
            raise AuditError("real/production row mixed into isolated synthetic approval fixture")
        if row.get("scope") != SYNTHETIC_SCOPE or row.get("panel_id") != SYNTHETIC_PANEL_ID:
            raise AuditError("synthetic row scope/panel mismatch")
        if row.get("gate_pass") is not True:
            raise AuditError("synthetic positive fixture row unexpectedly failed")
    if approval.get("scope") != SYNTHETIC_SCOPE:
        raise AuditError("approval scope is not isolated synthetic review-only")
    if approval.get("synthetic_only") is not True or approval.get("production_approval") is not False:
        raise AuditError("approval claims production/synthetic scope mismatch")
    if approval.get("production_evidence") is not False:
        raise AuditError("synthetic approval must never be production evidence")
    if approval.get("decision") != "APPROVE_REVIEW_ONLY_SYNTHETIC_POSITIVE":
        raise AuditError("approval decision invalid or forged")
    if not str(approval.get("approval_id", "")).strip():
        raise AuditError("approval_id missing")
    if list(approval.get("panel_ids", [])) != [SYNTHETIC_PANEL_ID]:
        raise AuditError("approval panel_ids mismatch")
    if int(approval.get("row_count", -1)) != 8:
        raise AuditError("approval row_count mismatch")
    computed_sha = sha256_canonical(list(rows))
    if computed_sha != expected_pin_sha256:
        raise AuditError("approval ledger hash differs from pinned trusted fixture hash")
    if str(approval.get("ledger_sha256")) != expected_pin_sha256:
        raise AuditError("approval record ledger_sha256 mismatch")
    if computed_sha != SYNTHETIC_FIXTURE_SHA256:
        raise AuditError("ledger differs from frozen synthetic fixture")
    return {
        "status": "PASS_SYNTHETIC_REVIEW_ONLY",
        "scope": SYNTHETIC_SCOPE,
        "synthetic_only": True,
        "production_evidence": False,
        "production_approval_emitted": False,
        "row_count": 8,
        "composite_key_unique": True,
        "ledger_sha256": computed_sha,
        "approval_id": approval.get("approval_id"),
        "review_only_no_scientific_production_approval": True,
    }


def production_approval_gate(
    rows: Sequence[Mapping[str, Any]] | None = None,
    supplied_approval: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if rows is not None:
        keys = [(str(r.get("panel_id")), str(r.get("pair_id"))) for r in rows]
        if len(set(keys)) != len(keys):
            raise AuditError("production panel ledger has duplicate composite keys")
        for row in rows:
            if row.get("synthetic_only") is True or row.get("scope") == SYNTHETIC_SCOPE:
                raise AuditError("synthetic row mixed into production evidence")
            if row.get("panel_id") == SYNTHETIC_PANEL_ID:
                raise AuditError("synthetic panel mixed into production evidence")
    if supplied_approval is not None:
        if not isinstance(supplied_approval, Mapping):
            raise AuditError("forged approval record must be a mapping or absent")
        supplied_status = "BLOCKED_UNSUPPORTED_PRODUCTION_APPROVAL_RECORD"
    else:
        supplied_status = "NO_PRODUCTION_APPROVAL_RECORD"
    return {
        "status": "BLOCKED",
        "production_approval_emitted": False,
        "scientific_approval_status": "BLOCKED",
        "supplied_approval_status": supplied_status,
        "row_count": len(rows) if rows is not None else 0,
        "composite_key_unique": True,
        "block_reasons": [
            "no authorized external scientific acceptance record for the new M56 ambiguity/cross-target panel",
            "W3 independent recomputation is integrity evidence, not scientific approval",
            "actual M56 control failures remain: M56_A02 and M56_N01",
            "M56_A01/M56_A03/P01/P02 rely on UNKNOWN_AMBIGUOUS_LIGAND_POSITION status; scientific acceptance is not inferred",
            "G4_STATUS=BLOCKED and G6_STATUS=BLOCKED; R4.1 entry and new criterion application remain unauthorized",
        ],
        "integrity_and_scientific_approval_separated": True,
    }


def verify_synthetic_positive_gate() -> dict[str, Any]:
    rows = build_synthetic_positive_fixture()
    approval = build_synthetic_success_approval()
    positive = verify_approval_ledger(
        rows, approval, expected_pin_sha256=SYNTHETIC_FIXTURE_SHA256, mode="synthetic"
    )
    return {
        "synthetic_only": True,
        "production_evidence": False,
        "positive_success_path": positive,
        "production_gate": production_approval_gate([
            {"panel_id": pre_synthetic_probe_panel(), "pair_id": "M56_A01", "gate_pass": True},
        ]),
        "isolation_note": "Synthetic positive fixture is isolated and excluded from real M56/M55/old48 evidence and gates.",
    }


def pre_synthetic_probe_panel() -> str:
    return "production_gate_probe_not_an_approval"


# ---------------------------------------------------------------------------
# Stage 2.5.7 evidence artifacts, local-detail separation and verifier.
# ---------------------------------------------------------------------------

LAUNCH_PART_A_ARGS = ["--run-m56-fresh-alignments"]
LAUNCH_PART_B_ARGS: list[str] = []


def _tsv_bytes(rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> bytes:
    import io as _io
    buf = _io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=list(columns), delimiter="\t", lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for row in rows:
        out = {}
        for k in columns:
            v = row.get(k, "")
            if isinstance(v, bool):
                out[k] = "True" if v else "False"
            elif v is None:
                out[k] = ""
            elif isinstance(v, float):
                out[k] = repr(v)
            elif isinstance(v, (list, dict)):
                out[k] = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
            else:
                out[k] = str(v)
        w.writerow(out)
    return buf.getvalue().encode("utf-8")


def _header_bytes(columns: Sequence[str]) -> bytes:
    return ("\t".join(columns) + "\n").encode("utf-8")


def _ledger_value(row: Mapping[str, Any], column: str) -> Any:
    if column in row:
        val = row.get(column, "")
    elif column == "primary_call":
        val = row.get("position_primary_call", "")
    else:
        val = ""
    return "" if val is None else val


def _decorate_ledger_row(row: Mapping[str, Any], columns: Sequence[str]) -> dict[str, Any]:
    out = {c: _ledger_value(row, c) for c in columns}
    out["recomputed_independently"] = True
    out["synthetic_only"] = False
    out["production_evidence"] = True
    out["scope"] = PRODUCTION_SCOPE
    return out


def build_ledger_rows(recomputed: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = sorted(
        recomputed["position_rows"],
        key=lambda r: (
            str(r.get("pair_id", "")),
            str(r.get("query_site_key", "")),
            str(r.get("reference_site_key", "")),
            str(r.get("pair_position_id", "")),
        ),
    )
    return [_decorate_ledger_row(r, LEDGER_COLUMNS) for r in rows]


def build_pair_ledger_rows(pair_results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows = sorted(pair_results, key=lambda r: str(r.get("pair_id", "")))
    return [_decorate_ledger_row(r, PAIR_LEDGER_COLUMNS) for r in rows]


def _safe_relpath_m56(path: Path | str, root: Path | str) -> str:
    root_p = Path(root).resolve()
    p = Path(path)
    if not p.is_absolute():
        p = (root_p / p)
    resolved = p.resolve()
    try:
        rel = resolved.relative_to(root_p)
    except ValueError as exc:
        raise AuditError(f"path escape/absolute path rejected: {path}") from exc
    rel_s = rel.as_posix()
    if rel_s.startswith("/") or ".." in Path(rel_s).parts:
        raise AuditError(f"path escape/absolute path rejected: {rel_s}")
    return rel_s


def _add_local_file(
    local_files: list[dict[str, Any]],
    local_dir: Path,
    file_path: Path,
    role: str,
    pair_id: str,
    allowed_root: Path,
) -> dict[str, Any]:
    if not file_path.is_file():
        raise AuditError(f"local detail file missing: {file_path}")
    resolved = file_path.resolve()
    try:
        resolved.relative_to(allowed_root.resolve())
    except ValueError as exc:
        raise AuditError(f"local detail file outside alignment directory: {file_path}") from exc
    sha = sha256_file(resolved)
    data = resolved.read_bytes()
    rel = resolved.relative_to(allowed_root.resolve()).as_posix()
    local_files.append({
        "relative_path": rel,
        "sha256": sha,
        "bytes": len(data),
        "role": role,
        "pair_id": pair_id,
    })
    return {"relative_path": rel, "sha256": sha, "bytes": len(data)}


def sanitize_alignment_inputs(
    pre: Mapping[str, Any],
    raw: Mapping[str, Any] | None = None,
    records: Mapping[str, Mapping[str, Any]] | None = None,
    local_dir: Path | str | None = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    if local_dir is None:
        # Backwards-compatible 3-argument call: (pre, records, local_dir).
        local_dir = records  # type: ignore[assignment]
        records = raw  # type: ignore[assignment]
        raw = None
    if records is None or local_dir is None:
        raise AuditError("sanitize_alignment_inputs requires pre, records and local_dir")
    local_root = Path(local_dir).resolve()
    align_root = local_root / "alignments"
    align_root.mkdir(parents=True, exist_ok=True)
    by_pair = {p["pair_id"]: p for p in pre["panel_roster"]}
    inputs: dict[str, dict[str, Any]] = {}
    local_files: list[dict[str, Any]] = []
    for pair in pre["panel_roster"]:
        pid = pair["pair_id"]
        if pid not in records:
            raise AuditError(f"missing alignment record for {pid}")
        rec = records[pid]
        pair_dir = align_root / pid
        if not pair_dir.is_dir():
            raise AuditError(f"missing local alignment directory for {pid}")
        q_fa = pair_dir / "query.fasta"
        t_fa = pair_dir / "target.fasta"
        if not q_fa.is_file() or not t_fa.is_file():
            raise AuditError(f"missing query/target fasta for {pid}")
        q_rel = _add_local_file(local_files, local_root, q_fa, "alignment_query_fasta", pid, local_root)
        t_rel = _add_local_file(local_files, local_root, t_fa, "alignment_target_fasta", pid, local_root)
        orig_file = pair_dir / "original.tsv"
        ext_file = pair_dir / "extended.tsv"
        orig_rel = None
        ext_rel = None
        if orig_file.is_file():
            orig_rel = _add_local_file(local_files, local_root, orig_file, "alignment_original_tsv", pid, local_root)
            if sha256_bytes(orig_file.read_bytes()) != str(rec.get("original_sha256")):
                raise AuditError(f"local original.tsv SHA mismatch for {pid}")
        elif rec.get("chosen_original") is not None or str(rec.get("original_sha256")) != EMPTY_SHA256:
            raise AuditError(f"missing original.tsv despite chosen original for {pid}")
        if ext_file.is_file():
            ext_rel = _add_local_file(local_files, local_root, ext_file, "alignment_extended_tsv", pid, local_root)
            if sha256_bytes(ext_file.read_bytes()) != str(rec.get("extended_sha256")):
                raise AuditError(f"local extended.tsv SHA mismatch for {pid}")
        elif rec.get("chosen_extended") is not None or str(rec.get("extended_sha256")) != EMPTY_SHA256:
            raise AuditError(f"missing extended.tsv despite chosen extended for {pid}")
        if rec.get("chosen_original") is not None and rec.get("chosen_extended") is None:
            raise AuditError(f"chosen original without extended for {pid}")
        if rec.get("chosen_original") is None and rec.get("chosen_extended") is not None:
            raise AuditError(f"chosen extended without original for {pid}")
        items = {
            "pair_id": pid,
            "panel_id": pair["panel_id"],
            "query_pdb": pair["query_pdb"],
            "reference_pdb": pair["reference_pdb"],
            "query_chain": pair["query_chain"],
            "reference_chain": pair["reference_chain"],
            "query_sequence_id": pair["query_sequence_id"],
            "reference_sequence_id": pair["reference_sequence_id"],
            "query_sequence_length": pair["query_sequence_length"],
            "reference_sequence_length": pair["reference_sequence_length"],
            "query_sequence_sha256": pair["query_sequence_sha256"],
            "reference_sequence_sha256": pair["reference_sequence_sha256"],
            "chosen_original": rec.get("chosen_original"),
            "chosen_extended": rec.get("chosen_extended"),
            "original_rows_count": int(rec.get("original_rows_count", 0)),
            "qualifying_count": int(rec.get("qualifying_count", 0)),
            "extended_rows_count": int(rec.get("extended_rows_count", 0)),
            "extended_matching_count": int(rec.get("extended_matching_count", 0)),
            "original_sha256": str(rec.get("original_sha256")),
            "extended_sha256": str(rec.get("extended_sha256")),
            "original_local_rel_path": orig_rel["relative_path"] if orig_rel else None,
            "extended_local_rel_path": ext_rel["relative_path"] if ext_rel else None,
            "query_fasta_local_rel_path": q_rel["relative_path"],
            "target_fasta_local_rel_path": t_rel["relative_path"],
            "query_fasta_sha256": q_rel["sha256"],
            "target_fasta_sha256": t_rel["sha256"],
            "mmseqs_binary_sha256": str(rec.get("mmseqs_binary_sha256", "")),
        }
        if items["mmseqs_binary_sha256"] and items["mmseqs_binary_sha256"] != MMSEQS_SHA:
            raise AuditError(f"MMseqs binary SHA mismatch for {pid}")
        inputs[pid] = items
    if set(inputs) != set(by_pair):
        raise AuditError("alignment input pair coverage mismatch")
    return inputs, local_files, {"alignment_dir_basename": "alignments"}


def _sanitize_raw_provenance(raw: Mapping[str, Any], pre: Mapping[str, Any]) -> dict[str, Any]:
    frozen = {}
    for role, item in sorted(raw.get("frozen_inputs", {}).items()):
        p = str(item.get("path", ""))
        frozen[role] = {
            "bytes": int(item.get("bytes", 0)),
            "path": Path(p).name if p else "",
            "sha256": str(item.get("sha256", "")),
            "source": str(item.get("source", "")),
        }
    prf = raw.get("prior_reference_fasta", {})
    prf_path = str(prf.get("path", ""))
    cif = {}
    for pdb, item in sorted(raw.get("candidate_cif_hashes", {}).items()):
        cif[pdb] = {
            "bytes": int(item.get("bytes", 0)),
            "path_basename": Path(str(item.get("path_basename", ""))).name,
            "sha256": str(item.get("sha256", "")),
        }
    if set(cif) != set(raw.get("panel_pdbs", [])):
        raise AuditError("candidate CIF hash coverage mismatch")
    seq_rows = [
        {
            "pdb_id": pdb,
            "length": len(raw["seq_by_pdb"][pdb]),
            "sha256": raw["seq_hashes"][pdb],
        }
        for pdb in sorted(raw["panel_pdbs"])
    ]
    cif_files_compat = {
        pdb: {
            "bytes": int(item["bytes"]),
            "filename": str(item["path_basename"]),
            "sha256": str(item["sha256"]),
        }
        for pdb, item in cif.items()
    }
    return {
        "panel_id": pre["panel_id"],
        "source_commits": verify_fixed_source_commits(),
        "candidate_cif_files": cif_files_compat,
        "candidate_cif_hashes_verified_against_pinned_prereg": True,
        "panel_pdb_count": len(raw.get("panel_pdbs", [])),
        "raw_site_inventory_verified_against_pinned_prereg": True,
        "prior_reference_fasta_basename": Path(prf_path).name if prf_path else "",
        "prior_reference_fasta_sha256": str(prf.get("sha256", "")),
        "prior_reference_records": int(raw.get("prior_reference_record_count", 0)),
        "prior_reference_exact_matches": dict(raw.get("prior_reference_exact_matches", {})),
        "unique_panel_sequences": int(raw.get("unique_sequence_count", 0)),
        "frozen_inputs": frozen,
        "prior_reference_fasta": {
            "bytes": int(prf.get("bytes", 0)),
            "exact_match_panel_pdbs": sorted(raw.get("prior_reference_exact_matches", {})),
            "path": Path(prf_path).name if prf_path else "",
            "record_count": int(raw.get("prior_reference_record_count", 0)),
            "sha256": str(prf.get("sha256", "")),
            "source": str(prf.get("source", "")),
        },
        "panel_pdbs": sorted(raw.get("panel_pdbs", [])),
        "panel_sequence_rows": seq_rows,
        "unique_sequence_count": int(raw.get("unique_sequence_count", 0)),
        "duplicate_sequence_groups": [list(g) for g in raw.get("duplicate_sequence_groups", [])],
        "candidate_cif_hashes": cif,
        "site_inventory_verified_count": int(raw.get("site_inventory_verified_count", 0)),
        "site_inventory_verified_keys": sorted(raw.get("site_inventory_verified_keys", [])),
    }


def _cell_contract_value(value: Any) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _markdown_report(report: Mapping[str, Any]) -> str:
    counts = report["m56_recomputed"]["counts"]
    inv = report["m56_invariants"]
    lines = [
        "# Stage 2.5.6 W3 M56 Independent Verification",
        "",
        f"- Schema: `{report['schema']}`",
        f"- Panel: `{report['panel_id']}`",
        f"- Status: `{report['status']}`",
        f"- Integrity verification: `{report['integrity_verification_status']}`",
        f"- Scientific approval status: `{report['scientific_approval_status']}` (production approval remains BLOCKED)",
        "",
        "## Recomputed M56 counts",
        "",
        f"- Pairs: {counts['pairs']} (expected 8)",
        f"- PDBs: {counts['pdb_count']} (expected 16)",
        f"- Unique unordered structure pairs: {counts['unique_unordered_structure_pairs']}",
        f"- Site combinations total/selected: {counts['site_combinations_total']}/{counts['selected_site_combinations']}",
        f"- Rule/gate pass: {counts['rule_or_gate_pass_count']}; expected-label match: {counts['expected_call_match_count']}",
        f"- Failures: {', '.join(counts['failure_ids'])}",
        f"- UNKNOWN_AMBIGUOUS pairs: {', '.join(counts['ambiguous_ids'])}",
        f"- Unique sequences: {report['raw_provenance']['unique_sequence_count']} / 15; duplicate groups: {report['raw_provenance']['duplicate_sequence_groups']}",
        "",
        "## Pinned W2 prerequisite and column agreement",
        "",
        f"- W2 pre-registration commit: `{report['source_commits']['pre_registration']}`",
        f"- W2 submission commit: `{report['source_commits']['submission']}`",
        f"- Fixed W1 commit: `{report['source_commits']['w1_fixed']}`",
        f"- Fixed W2 final commit: `{report['source_commits']['w2_final']}`",
        f"- Fixed W3 base commit: `{report['source_commits']['w3_base']}`",
        f"- W2 pre-registration SHA-256: `{report['pins']['pre_registration_sha256']}`",
        f"- W2 protocol SHA-256: `{report['pins']['protocol_sha256']}`",
        f"- W2 pair rows compared: {report['w2_column_agreement']['pair_rows_checked']} (fields {report['w2_column_agreement']['pair_fields_checked']})",
        f"- W2 position rows compared: {report['w2_column_agreement']['position_rows_checked']} (fields {report['w2_column_agreement']['position_fields_checked']})",
        f"- Max absolute numeric difference: {report['w2_column_agreement']['max_abs_metric_diff']}",
        f"- Production/scientific approval: `{report['scientific_approval_status']}`",
        "",
        "## Frozen baselines preserved separately",
        "",
        f"- Old 48-pair panel independently re-verified: {inv['old48_baseline_independently_reverified']} (40 pass / 8 fail, unchanged)",
        f"- M55 panel preserved: {inv['m55_panel_preserved']} (17 pairs / 21 PDBs / 134 combinations, unchanged)",
        "- M56 shares no PDB, sequence, or unordered structure pair with old48/M55; all M56 reuse flags false.",
        "",
        "## Synthetic positive fixture isolation",
        "",
        f"- Synthetic positive gate passed: {inv['synthetic_positive_gate_pass']}; synthetic only: {inv['synthetic_positive_fixture_isolated']}",
        "- Production approval gate remains BLOCKED; synthetic rows are absent from production ledgers.",
        "",
        "## Verification commands",
        "",
    ]
    for cmd in report.get("verification_commands", []):
        lines.append(f"- `{cmd}`")
    lines += [
        "",
        "## Evidence artifacts",
        "",
        f"- `{EVIDENCE_JSON_NAME}`",
        f"- `{EVIDENCE_MD_NAME}`",
        f"- `{POSITION_LEDGER_NAME}`",
        f"- `{PAIR_LEDGER_NAME}`",
        f"- `{MANIFEST_NAME}`",
        "",
    ]
    return "\n".join(lines)


def write_evidence_artifacts(
    evidence_dir: Path | str = EVIDENCE_DIR,
    local_dir: Path | str = LOCAL_DIR,
) -> dict[str, Any]:
    evidence_dir = Path(evidence_dir)
    local_dir = Path(local_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    local_dir.mkdir(parents=True, exist_ok=True)
    pre_wrap = verify_pinned_w2_prereg()
    pre = pre_wrap["pre"]
    pins = verify_all_w2_pins()
    raw = derive_raw_inputs_m56(pre)
    align_dir = local_dir / "alignments"
    align_dir.mkdir(parents=True, exist_ok=True)
    alignment_runs = run_all_m56_alignments_m56(pre, raw, local_dir=local_dir)
    records = alignment_runs["pairs"]
    for pid, rec in records.items():
        rec["mmseqs_binary_sha256"] = str(alignment_runs.get("mmseqs_binary_sha256", MMSEQS_SHA))
    local_dir.mkdir(parents=True, exist_ok=True)
    alignment_inputs, local_detail_files, _align_meta = sanitize_alignment_inputs(pre, raw, records, local_dir)
    recomputed = evaluate_m56_from_inputs(pre, raw, records)
    w2_pairs = load_w2_tsv(W2_PAIR_RESULTS_REL)
    w2_positions = load_w2_tsv(W2_POSITION_RESULTS_REL)
    agreement = verify_w2_column_agreement(pre, recomputed, w2_pairs, w2_positions)
    baselines = load_old_baselines(pre, raw)
    preserved = load_preserved_w3_invariants()
    pins_wrap = dict(pins)
    pins_wrap.update({
        "pre_sha256": pre_wrap["pre_sha256"],
        "protocol_sha256": pre_wrap["protocol_sha256"],
        "w2_committed_blob_hashes": pins,
    })
    invariants = assert_m56_invariants(pre, raw, recomputed, agreement, baselines, pins_wrap)
    synthetic = verify_synthetic_positive_gate()
    ledger_rows = build_ledger_rows(recomputed)
    pair_rows = build_pair_ledger_rows(recomputed["pair_results"])
    production_gate = production_approval_gate(pair_rows)
    if production_gate.get("status") != "BLOCKED" or production_gate.get("production_approval_emitted") is not False:
        raise AuditError("production approval gate must remain BLOCKED")
    # Compose raw provenance sanitized (no absolute local paths in committed evidence).
    raw_prov = _sanitize_raw_provenance(raw, pre)
    # Local full detail file.
    detail_payload = {
        "schema": SCHEMA_ID + "_local_detail",
        "panel_id": pre["panel_id"],
        "local_root_hint": LOCAL_ROOT_HINT,
        "raw_provenance": raw_prov,
        "alignment_inputs": alignment_inputs,
        "local_detail_files": local_detail_files,
        "recomputed": recomputed,
    }
    local_detail_path = local_dir / "full_m56_detail.json"
    write_json(local_detail_path, detail_payload)
    local_manifest_files = []
    for entry in local_detail_files:
        p = local_dir / entry["relative_path"]
        local_manifest_files.append({
            "relative_path": entry["relative_path"],
            "sha256": sha256_file(p),
            "bytes": p.stat().st_size,
            "role": entry["role"],
            "pair_id": entry["pair_id"],
        })
    for entry in local_manifest_files:
        rel = entry["relative_path"]
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise AuditError(f"unsafe local manifest relative path: {rel}")
    local_manifest = {
        "schema_id": SCHEMA_ID + "_local_detail_manifest",
        "schema": SCHEMA_ID + "_local_detail_manifest",
        "panel_id": pre["panel_id"],
        "local_root_hint": LOCAL_ROOT_HINT,
        "files": sorted(local_manifest_files, key=lambda e: e["relative_path"]),
    }
    local_manifest_path = local_dir / LOCAL_DETAIL_MANIFEST_NAME
    local_manifest_bytes = (json.dumps(local_manifest, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
    local_manifest_path.write_bytes(local_manifest_bytes)
    # Committed artifacts.
    w2_pins = {
        "w2_pre_registration_commit": W2_PRE_REG_COMMIT,
        "w2_submission_commit": W2_SUBMISSION_COMMIT,
        "w2_pre_registration_sha256": pre_wrap["pre_sha256"],
        "w2_committed_blob_hashes": {Path(p).name: h for p, h in pins.items()},
    }
    report: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "schema": SCHEMA_ID,
        "stage": "2.5.7",
        "title": "M56 8-pair/16-PDB/88-combination independent recomputation and pinned W2 column audit",
        "generated_at_utc": utc_now(),
        "panel_id": pre["panel_id"],
        "worker": "W3",
        "scope": PRODUCTION_SCOPE,
        "status": REPORT_STATUS,
        "approval_status": "BLOCKED",
        "ready_for_central_review": True,
        "integrity_verification_status": "PASS_INDEPENDENT_RECOMPUTATION",
        "scientific_approval_status": "BLOCKED",
        "production_approval_emitted": False,
        "central_approval_received": False,
        "scientific_approval_emitted": False,
        "production_approval_gate": production_gate,
        "synthetic_positive_gate": synthetic,
        "synthetic_fixture_isolated": True,
        "production_dataset_contains_synthetic_rows": False,
        "source_commits": verify_fixed_source_commits(),
        "w2_pins": w2_pins,
        "pins": {
            **pins,
            "pre_registration_sha256": pre_wrap["pre_sha256"],
            "protocol_sha256": pre_wrap["protocol_sha256"],
            "committed_blob_hashes": pins,
        },
        "raw_provenance": raw_prov,
        "alignment_inputs": [alignment_inputs[p["pair_id"]] for p in pre["panel_roster"]],
        "m56_recomputed": recomputed,
        "counts": recomputed["counts"],
        "m56_invariants": invariants,
        "w2_column_agreement": agreement,
        "old48_baseline": baselines["old48_baseline"],
        "m55_baseline": baselines["m55_baseline"],
        "panel_separation": baselines["panel_separation"],
        "old_48_preserved_separately": True,
        "old_48_modified": False,
        "m55_preserved_separately": True,
        "m55_modified": False,
        "preserved_w3_invariants": preserved,
        "non_sealing_guards": preserved["non_sealing_guards"],
        "ledger_rows_count": len(ledger_rows),
        "pair_ledger_rows_count": len(pair_rows),
        "ledger_sha256": sha256_canonical(ledger_rows),
        "pair_ledger_sha256": sha256_canonical(pair_rows),
        "ledger_columns": LEDGER_COLUMNS,
        "pair_ledger_columns": PAIR_LEDGER_COLUMNS,
        "ledger_artifacts": {
            "position_rows_count": len(ledger_rows),
            "position_columns": LEDGER_COLUMNS,
            "position_ledger_sha256": sha256_bytes(_tsv_bytes(ledger_rows, LEDGER_COLUMNS)),
            "pair_rows_count": len(pair_rows),
            "pair_columns": PAIR_LEDGER_COLUMNS,
            "pair_ledger_sha256": sha256_bytes(_tsv_bytes(pair_rows, PAIR_LEDGER_COLUMNS)),
        },
        "local_detail_files": sorted(local_detail_files, key=lambda e: e["relative_path"]),
        "local_detail_files_count": len(local_detail_files),
        "local_detail_manifest_relative_path": LOCAL_DETAIL_MANIFEST_NAME,
        "local_detail_manifest_sha256": sha256_bytes(local_manifest_bytes),
        "local_root_hint": LOCAL_ROOT_HINT,
        "ledger_file_names": {
            "positions": POSITION_LEDGER_NAME,
            "pairs": PAIR_LEDGER_NAME,
        },
        "evidence_file_names": {
            "json": EVIDENCE_JSON_NAME,
            "markdown": EVIDENCE_MD_NAME,
            "manifest": MANIFEST_NAME,
        },
        "verification_commands": [
            "python3 benchmarks/docking_search_v2/step11_stage2_5_7_w3_m56_independent.py",
            "python3 benchmarks/docking_search_v2/step11_stage2_5_7_w3_m56_independent.py --check",
            "python3 -m pytest -q tests/unit/test_step11_stage2_5_7_w3_m56_independent.py",
            "python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_7_w3_m56_independent.py tests/unit/test_step11_stage2_5_7_w3_m56_independent.py",
        ],
    }
    # Check report has no absolute paths before writing.
    report_text = json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True)
    if "/home/" in report_text or "/tmp/" in report_text:
        raise AuditError("absolute local path leaked into committed report JSON")
    json_bytes = (report_text + "\n").encode("utf-8")
    md_bytes = _markdown_report(report).encode("utf-8")
    pos_bytes = _tsv_bytes(ledger_rows, LEDGER_COLUMNS)
    pair_bytes = _tsv_bytes(pair_rows, PAIR_LEDGER_COLUMNS)
    (evidence_dir / EVIDENCE_JSON_NAME).write_bytes(json_bytes)
    (evidence_dir / EVIDENCE_MD_NAME).write_bytes(md_bytes)
    (evidence_dir / POSITION_LEDGER_NAME).write_bytes(pos_bytes)
    (evidence_dir / PAIR_LEDGER_NAME).write_bytes(pair_bytes)
    manifest = {
        "schema_id": SCHEMA_ID + "_manifest",
        "schema": SCHEMA_ID + "_manifest",
        "stage": "2.5.7",
        "worker": "W3",
        "scope": PRODUCTION_SCOPE,
        "status": REPORT_STATUS,
        "title": report["title"],
        "created_at_utc": report["generated_at_utc"],
        "panel_id": pre["panel_id"],
        "files": {
            EVIDENCE_JSON_NAME: {"sha256": sha256_bytes(json_bytes), "bytes": len(json_bytes)},
            EVIDENCE_MD_NAME: {"sha256": sha256_bytes(md_bytes), "bytes": len(md_bytes)},
            POSITION_LEDGER_NAME: {"sha256": sha256_bytes(pos_bytes), "bytes": len(pos_bytes)},
            PAIR_LEDGER_NAME: {"sha256": sha256_bytes(pair_bytes), "bytes": len(pair_bytes)},
        },
        "source_commits": report["source_commits"],
        "pins": report["pins"],
        "w2_pins": report["w2_pins"],
        "local_detail_manifest_relative_path": LOCAL_DETAIL_MANIFEST_NAME,
        "local_detail_manifest_sha256": sha256_bytes(local_manifest_bytes),
        "local_root_hint": LOCAL_ROOT_HINT,
        "note": "Committed manifest hashes all four W3 evidence files; independent verifier recomputes raw data and W2 column agreement and fails closed on any mutation.",
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
    (evidence_dir / MANIFEST_NAME).write_bytes(manifest_bytes)
    return {
        "evidence_dir_relative": str(evidence_dir.resolve().relative_to(ROOT)) if evidence_dir.resolve().is_relative_to(ROOT) else evidence_dir.name,
        "local_root_hint": LOCAL_ROOT_HINT,
        "files": {
            EVIDENCE_JSON_NAME: sha256_bytes(json_bytes),
            EVIDENCE_MD_NAME: sha256_bytes(md_bytes),
            POSITION_LEDGER_NAME: sha256_bytes(pos_bytes),
            PAIR_LEDGER_NAME: sha256_bytes(pair_bytes),
            MANIFEST_NAME: sha256_bytes(manifest_bytes),
        },
        "status": report["status"],
        "written_files": {
            EVIDENCE_JSON_NAME: sha256_bytes(json_bytes),
            EVIDENCE_MD_NAME: sha256_bytes(md_bytes),
            POSITION_LEDGER_NAME: sha256_bytes(pos_bytes),
            PAIR_LEDGER_NAME: sha256_bytes(pair_bytes),
            MANIFEST_NAME: sha256_bytes(manifest_bytes),
        },
        "local_manifest_sha256": sha256_bytes(local_manifest_bytes),
        "report": report,
    }


# ---------------------------------------------------------------------------
# Committed evidence manifest, ledger structure and local alignment checks.
# ---------------------------------------------------------------------------

def _safe_relative_path(path: Any, label: str) -> str:
    if not isinstance(path, str) or not path:
        raise AuditError(f"invalid relative path for {label}: {path!r}")
    p = Path(path)
    if p.is_absolute() or ".." in p.parts or str(path).startswith("/"):
        raise AuditError(f"path escape/absolute path rejected for {label}: {path!r}")
    return p.as_posix()


def _verify_committed_manifest(edir: Path) -> tuple[dict[str, Any], dict[str, str]]:
    mpath = edir / MANIFEST_NAME
    if not mpath.is_file():
        raise AuditError(f"committed manifest missing: {MANIFEST_NAME}")
    manifest = read_json(mpath)
    if not isinstance(manifest, Mapping):
        raise AuditError("manifest is not an object")
    if manifest.get("schema_id") != SCHEMA_ID + "_manifest":
        raise AuditError("manifest schema_id mismatch")
    expected = {EVIDENCE_JSON_NAME, EVIDENCE_MD_NAME, POSITION_LEDGER_NAME, PAIR_LEDGER_NAME}
    files = manifest.get("files")
    if not isinstance(files, Mapping) or set(files) != expected:
        raise AuditError("manifest file set mismatch")
    hashes: dict[str, str] = {}
    for name in sorted(expected):
        _safe_relative_path(name, "manifest file")
        entry = files[name]
        if not isinstance(entry, Mapping):
            raise AuditError(f"manifest entry invalid: {name}")
        fpath = edir / name
        if not fpath.is_file():
            raise AuditError(f"manifest listed file missing: {name}")
        data = fpath.read_bytes()
        if len(data) != int(entry.get("bytes", -1)):
            raise AuditError(f"committed file hash/bytes mismatch (bytes): {name}")
        sha = sha256_bytes(data)
        if sha != str(entry.get("sha256")):
            raise AuditError(f"committed file hash/bytes mismatch (hash): {name}")
        hashes[name] = sha
    return manifest, hashes


def _parse_bool_cell(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    s = str(value)
    if s == "True":
        return True
    if s == "False":
        return False
    raise AuditError(f"non-boolean ledger cell: {value!r}")


def _verify_ledger_structure(
    edir: Path,
    pre: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    pos_path = edir / POSITION_LEDGER_NAME
    pair_path = edir / PAIR_LEDGER_NAME
    for p in (pos_path, pair_path):
        if not p.is_file():
            raise AuditError(f"committed ledger missing: {p.name}")
    pos_header = pos_path.read_text(encoding="utf-8").splitlines()[0].split("\t")
    pair_header = pair_path.read_text(encoding="utf-8").splitlines()[0].split("\t")
    if pos_header != LEDGER_COLUMNS:
        raise AuditError("position ledger header mismatch")
    if pair_header != PAIR_LEDGER_COLUMNS:
        raise AuditError("pair ledger header mismatch")
    pos_rows = read_tsv(pos_path)
    pair_rows = read_tsv(pair_path)
    if len(pair_rows) != 8:
        raise AuditError(f"pair ledger must have exactly 8 rows, got {len(pair_rows)}")
    if len(pos_rows) != 88:
        raise AuditError(f"position ledger must have exactly 88 rows, got {len(pos_rows)}")
    panel_id = pre["panel_id"]
    expected_pairs = {str(p["pair_id"]): p for p in pre["panel_roster"]}
    pair_keys = [(r.get("panel_id"), r.get("pair_id")) for r in pair_rows]
    if len(set(pair_keys)) != len(pair_rows):
        raise AuditError("duplicate composite key in pair ledger")
    if {r.get("pair_id") for r in pair_rows} != set(expected_pairs):
        raise AuditError("pair ledger pair_id set mismatch")
    for r in pair_rows:
        if r.get("panel_id") != panel_id:
            raise AuditError("pair ledger panel_id mismatch")
        if r.get("panel_id") == SYNTHETIC_PANEL_ID or str(r.get("panel_id", "")).startswith("stage2_5_7_w3_synthetic"):
            raise AuditError("synthetic panel mixed into production pair ledger")
        if (
            _parse_bool_cell(r.get("recomputed_independently")) is not True
            or _parse_bool_cell(r.get("synthetic_only")) is not False
            or _parse_bool_cell(r.get("production_evidence")) is not True
            or r.get("scope") != PRODUCTION_SCOPE
        ):
            raise AuditError(f"pair ledger production/independence flags tampered for {r.get('pair_id')}")
        if r.get("pair_id") not in expected_pairs:
            raise AuditError(f"unexpected pair id in pair ledger: {r.get('pair_id')}")
        if r.get("expected_primary_call") != expected_pairs[str(r["pair_id"])]["expected_primary_call"]:
            raise AuditError(f"pair ledger expected call mismatch for {r.get('pair_id')}")
        if _parse_bool_cell(r.get("frozen_baseline_preserved")) is not True:
            raise AuditError("frozen_baseline_preserved flag tampered")
        _parse_bool_cell(r.get("gate_pass"))
    pos_keys: list[tuple[str, str, str]] = []
    expected_pos_keys: set[tuple[str, str, str]] = set()
    for pid, pair in expected_pairs.items():
        qkeys = list(pair["query_site_keys"])
        rkeys = list(pair["reference_site_keys"])
        if len(qkeys) != int(pair["query_site_count"]) or len(rkeys) != int(pair["reference_site_count"]):
            raise AuditError(f"prereg site key counts inconsistent for {pid}")
        for q in qkeys:
            for r in rkeys:
                expected_pos_keys.add((pid, q, r))
    for r in pos_rows:
        if r.get("panel_id") != panel_id:
            raise AuditError("position ledger panel_id mismatch")
        if (
            _parse_bool_cell(r.get("recomputed_independently")) is not True
            or _parse_bool_cell(r.get("synthetic_only")) is not False
            or _parse_bool_cell(r.get("production_evidence")) is not True
            or r.get("scope") != PRODUCTION_SCOPE
        ):
            raise AuditError(f"position ledger production/independence flags tampered for {r.get('pair_id')}")
        if r.get("pair_id") not in expected_pairs:
            raise AuditError(f"position ledger unknown pair_id: {r.get('pair_id')}")
        triple = (str(r.get("pair_id")), str(r.get("query_site_key")), str(r.get("reference_site_key")))
        pos_keys.append(triple)
        if _parse_bool_cell(r.get("frozen_baseline_preserved")) is not True:
            raise AuditError("position frozen_baseline_preserved flag tampered")
        _parse_bool_cell(r.get("selected_for_primary"))
        _parse_bool_cell(r.get("gate_pass"))
    if len(set(pos_keys)) != len(pos_rows):
        raise AuditError("duplicate composite key in position ledger")
    if set(pos_keys) != expected_pos_keys:
        missing = sorted(expected_pos_keys - set(pos_keys))[:5]
        extra = sorted(set(pos_keys) - expected_pos_keys)[:5]
        raise AuditError(f"position ledger composite key set mismatch: missing={missing} extra={extra}")
    # Cross-check pair ledger fields against position ledger consensus counts.
    for r in pair_rows:
        pid = str(r["pair_id"])
        n_pos = sum(1 for t in pos_keys if t[0] == pid)
        expected_n = int(expected_pairs[pid]["query_site_count"]) * int(expected_pairs[pid]["reference_site_count"])
        if n_pos != expected_n:
            raise AuditError(f"position ledger denominator mismatch for {pid}")
        if int(r.get("site_combinations_total", -1)) != expected_n:
            raise AuditError(f"pair ledger site_combinations_total mismatch for {pid}")
        sel_rows = [x for x in pos_rows if x.get("pair_id") == pid and _parse_bool_cell(x.get("selected_for_primary"))]
        if int(r.get("selected_site_combination_count", -1)) != len(sel_rows):
            raise AuditError(f"pair ledger selected count mismatch for {pid}")
    # Normalize booleans in returned rows for structural gate checks.
    norm_pairs = []
    for r in pair_rows:
        row = dict(r)
        row["gate_pass"] = _parse_bool_cell(r.get("gate_pass"))
        norm_pairs.append(row)
    return pos_rows, norm_pairs


def _validate_alignment_input_item(
    item: Mapping[str, Any],
    pair: Mapping[str, Any],
    pre: Mapping[str, Any],
) -> dict[str, Any]:
    pid = pair["pair_id"]
    if item.get("panel_id") != pre["panel_id"] or item.get("pair_id") != pid:
        raise AuditError(f"alignment input composite key mismatch for {pid}")
    for key in (
        "query_pdb", "reference_pdb", "query_sequence_id", "reference_sequence_id",
        "query_chain", "reference_chain",
    ):
        if key in item and item.get(key) != pair.get(key):
            raise AuditError(f"alignment input prereg mismatch {pid} {key}")
    for key in ("query_pdb", "reference_pdb", "query_sequence_id", "reference_sequence_id"):
        if item.get(key) != pair.get(key):
            raise AuditError(f"alignment input prereg mismatch {pid} {key}")
    if int(item.get("query_sequence_length", -1)) != int(pair["query_sequence_length"]):
        raise AuditError(f"alignment input query_sequence_length mismatch for {pid}")
    if int(item.get("reference_sequence_length", -1)) != int(pair["reference_sequence_length"]):
        raise AuditError(f"alignment input reference_sequence_length mismatch for {pid}")
    if item.get("query_sequence_sha256") != pair["query_sequence_sha256"]:
        raise AuditError(f"alignment input query_sequence_sha256 mismatch for {pid}")
    if item.get("reference_sequence_sha256") != pair["reference_sequence_sha256"]:
        raise AuditError(f"alignment input reference_sequence_sha256 mismatch for {pid}")
    orig = item.get("chosen_original")
    ext = item.get("chosen_extended")
    orig_rows = int(item.get("original_rows_count", -1))
    qual = int(item.get("qualifying_count", -1))
    ext_rows = int(item.get("extended_rows_count", -1))
    matching = int(item.get("extended_matching_count", -1))
    if orig is None:
        if ext is not None:
            raise AuditError(f"alignment input has extended without original for {pid}")
        if orig_rows != 0 or qual != 0 or ext_rows != 0 or matching != 0:
            raise AuditError(f"no-domain alignment row counts must be zero for {pid}")
        if item.get("original_sha256") != EMPTY_SHA256 or item.get("extended_sha256") != EMPTY_SHA256:
            raise AuditError(f"no-domain alignment hashes must be empty-file SHA-256 for {pid}")
        if item.get("extended_local_rel_path") not in (None, ""):
            raise AuditError(f"no-domain pair must not have extended local path for {pid}")
    else:
        if ext is None:
            raise AuditError(f"alignment input has original without extended for {pid}")
        if orig.get("query") != pair["query_sequence_id"] or orig.get("target") != pair["reference_sequence_id"]:
            raise AuditError(f"alignment input original sequence id mismatch for {pid}")
        if ext.get("query") != orig.get("query") or ext.get("target") != orig.get("target"):
            raise AuditError(f"alignment input extended sequence id mismatch for {pid}")
        if not alignment_qualifies(orig):
            raise AuditError(f"alignment input chosen original fails qualification for {pid}")
        ok, reason = _validate_extended_matching(orig, ext)
        if not ok:
            raise AuditError(f"alignment input extended mismatch for {pid}: {reason}")
        parse_alignment_strings(
            str(ext["qaln"]), str(ext["taln"]),
            int(float(ext["qstart"])), int(float(ext["qend"])),
            int(float(ext["tstart"])), int(float(ext["tend"])),
        )
        if orig_rows < 1 or qual < 1 or ext_rows < 1 or matching < 1:
            raise AuditError(f"alignment input row counts inconsistent for {pid}")
        if len(str(ext.get("qaln", ""))) != int(float(ext["alnlen"])) or len(str(ext.get("taln", ""))) != int(float(ext["alnlen"])):
            raise AuditError(f"alignment input alnlen/qaln length mismatch for {pid}")
    return {
        "pair_id": pid,
        "chosen_original": orig,
        "chosen_extended": ext,
        "original_rows_count": orig_rows,
        "qualifying_count": qual,
        "extended_rows_count": ext_rows,
        "extended_matching_count": matching,
        "original_sha256": str(item.get("original_sha256")),
        "extended_sha256": str(item.get("extended_sha256")),
        "original_path": str(item.get("original_local_rel_path") or ""),
        "extended_path": str(item.get("extended_local_rel_path") or ""),
    }


def _verify_alignment_against_raw_sequences(
    pair: Mapping[str, Any],
    raw: Mapping[str, Any],
    item: Mapping[str, Any],
    record: Mapping[str, Any],
) -> None:
    pid = pair["pair_id"]
    qseq = raw["seq_by_pdb"][pair["query_pdb"]]
    rseq = raw["seq_by_pdb"][pair["reference_pdb"]]
    if sequence_sha(qseq) != pair["query_sequence_sha256"] or sequence_sha(rseq) != pair["reference_sequence_sha256"]:
        raise AuditError(f"raw sequence hash mismatch vs prereg for {pid}")
    ext = record.get("chosen_extended")
    orig = record.get("chosen_original")
    if ext is None:
        if orig is not None:
            raise AuditError(f"alignment extended missing for {pid}")
        return
    try:
        qstart = int(float(ext["qstart"]))
        qend = int(float(ext["qend"]))
        tstart = int(float(ext["tstart"]))
        tend = int(float(ext["tend"]))
    except (KeyError, ValueError) as exc:
        raise AuditError(f"alignment coordinate parse failure for {pid}: {exc}") from exc
    if not (1 <= qstart <= qend <= len(qseq)) or not (1 <= tstart <= tend <= len(rseq)):
        raise AuditError(f"alignment coordinates out of raw sequence bounds for {pid}")
    q_ungapped = str(ext.get("qaln", "")).replace("-", "").upper()
    t_ungapped = str(ext.get("taln", "")).replace("-", "").upper()
    if q_ungapped != qseq[qstart - 1:qend].upper():
        raise AuditError(f"extended qaln does not match raw query sequence slice for {pid}")
    if t_ungapped != rseq[tstart - 1:tend].upper():
        raise AuditError(f"extended taln does not match raw target sequence slice for {pid}")
    if orig is not None:
        oqs = int(float(orig["qstart"]))
        oqe = int(float(orig["qend"]))
        ots = int(float(orig["tstart"]))
        ote = int(float(orig["tend"]))
        if not (1 <= oqs <= oqe <= len(qseq)) or not (1 <= ots <= ote <= len(rseq)):
            raise AuditError(f"original alignment coordinates out of raw sequence bounds for {pid}")
    if str(item.get("query_sequence_id")) != pair["query_sequence_id"]:
        raise AuditError(f"alignment query sequence id mismatch for {pid}")
    if str(item.get("reference_sequence_id")) != pair["reference_sequence_id"]:
        raise AuditError(f"alignment target sequence id mismatch for {pid}")


def _verify_local_alignment_file(
    ldir: Path,
    rel: Any,
    expected_sha: str,
    expected_chosen: Mapping[str, Any] | None,
    expected_count: int,
    *,
    kind: str,
    pair_id: str,
    require_local_detail_files: bool,
    fields: Sequence[str],
) -> str:
    if rel in (None, ""):
        if expected_chosen is not None:
            raise AuditError(f"missing local path for required {kind} alignment of {pair_id}")
        return "absent"
    rel_path = _safe_relative_path(rel, f"{pair_id} {kind}")
    fpath = ldir / rel_path
    if not fpath.is_file():
        if require_local_detail_files:
            raise AuditError(f"required local alignment file absent: {rel_path}")
        return "absent"
    if sha256_file(fpath) != expected_sha:
        raise AuditError(f"local alignment file hash mismatch: {rel_path}")
    text = fpath.read_text(encoding="utf-8")
    rows = _parse_mmseqs_rows(text, fields)
    if len(rows) != expected_count:
        raise AuditError(f"local alignment row count mismatch for {pair_id} {kind}: {len(rows)} != {expected_count}")
    if kind == "original":
        qualifying = [r for r in rows if alignment_qualifies(r)]
        qualifying.sort(key=_mmseqs_sort_key, reverse=True)
        chosen = qualifying[0] if qualifying else None
        if chosen != expected_chosen:
            raise AuditError(f"local original alignment chosen row mismatch for {pair_id}")
    else:
        if expected_chosen is None:
            raise AuditError(f"unexpected extended rows for no-domain pair {pair_id}")
        matching_rows = [
            r for r in rows
            if _validate_extended_matching(expected_chosen, r)[0]
        ]
        matching_rows.sort(key=_mmseqs_sort_key, reverse=True)
        if not matching_rows or matching_rows[0] != expected_chosen:
            raise AuditError(f"local extended alignment chosen row mismatch for {pair_id}")
    return "verified"


def verify_committed_evidence(
    evidence_dir: Path | None = None,
    local_dir: Path | None = None,
    *,
    require_local_detail_files: bool = False,
    check_raw: bool = True,
) -> dict[str, Any]:
    edir = Path(evidence_dir) if evidence_dir else EVIDENCE_DIR
    ldir = Path(local_dir) if local_dir else LOCAL_DIR
    manifest, file_hashes = _verify_committed_manifest(edir)
    report = read_json(edir / EVIDENCE_JSON_NAME)
    if report.get("schema_id") != SCHEMA_ID or report.get("stage") != "2.5.7" or report.get("worker") != "W3":
        raise AuditError("report schema/stage/worker mismatch")
    if report.get("status") != REPORT_STATUS:
        raise AuditError(f"unexpected report status: {report.get('status')}")
    if report.get("scope") != PRODUCTION_SCOPE or manifest.get("scope") != PRODUCTION_SCOPE:
        raise AuditError("production scope mismatch")
    if report.get("integrity_verification_status") != "PASS_INDEPENDENT_RECOMPUTATION":
        raise AuditError("integrity verification status invalid")
    if report.get("scientific_approval_status") != "BLOCKED" or report.get("approval_status") != "BLOCKED":
        raise AuditError("scientific approval must remain BLOCKED")
    if report.get("production_approval_emitted") is not False:
        raise AuditError("production approval emitted must be False")
    if report.get("central_approval_received") is not False:
        raise AuditError("central approval received must be False")
    if report.get("production_dataset_contains_synthetic_rows") is not False:
        raise AuditError("production dataset synthetic mix flag invalid")
    if report.get("synthetic_fixture_isolated") is not True:
        raise AuditError("synthetic fixture isolation flag invalid")
    if report.get("old_48_preserved_separately") is not True or report.get("old_48_modified") is not False:
        raise AuditError("old48 separation flags invalid")
    if report.get("m55_preserved_separately") is not True or report.get("m55_modified") is not False:
        raise AuditError("M55 separation flags invalid")
    for forbidden_key in ("production_approval", "approval_record", "central_approval_record", "approved_ledger"):
        val = report.get(forbidden_key)
        if val not in (None, {}, False, ""):
            raise AuditError(f"forged approval payload present: {forbidden_key}")

    def _scan_no_forged_approval(node: Any, path: str = "report") -> None:
        if isinstance(node, Mapping):
            for key, val in node.items():
                low = str(key).lower()
                if low in {
                    "production_approval_emitted", "central_approval_received",
                    "production_approved", "approved", "approval_granted",
                    "scientific_approval_granted",
                } and val is True:
                    raise AuditError(f"forged approval flag at {path}.{key}")
                if low in {"production_approval", "approval_record"}:
                    if val is True or (isinstance(val, (Mapping, list, str)) and bool(val)):
                        raise AuditError(f"forged approval record at {path}.{key}")
                _scan_no_forged_approval(val, f"{path}.{key}")
        elif isinstance(node, list):
            for i, val in enumerate(node):
                _scan_no_forged_approval(val, f"{path}[{i}]")

    _scan_no_forged_approval(report)
    w2_pins = report.get("w2_pins", {})
    if not isinstance(w2_pins, Mapping):
        raise AuditError("report w2_pins missing")
    if w2_pins.get("w2_pre_registration_commit") != W2_PRE_REG_COMMIT:
        raise AuditError("W2 pre-registration commit pin mismatch in report")
    if w2_pins.get("w2_submission_commit") != W2_SUBMISSION_COMMIT:
        raise AuditError("W2 submission commit pin mismatch in report")
    if w2_pins.get("w2_pre_registration_sha256") != W2_PREREG_SHA:
        raise AuditError("W2 pre-registration SHA pin mismatch in report")
    if len(w2_pins.get("w2_committed_blob_hashes", {})) < len(W2_SUBMISSION_FILES):
        raise AuditError("W2 committed blob pin set incomplete")
    fixed_source_commits = verify_fixed_source_commits()
    if report.get("source_commits") != fixed_source_commits:
        raise AuditError("fixed W1/W2/W3 source commit pins mismatch in report")
    if manifest.get("source_commits") != fixed_source_commits:
        raise AuditError("fixed W1/W2/W3 source commit pins mismatch in manifest")
    if manifest.get("panel_id") != report.get("panel_id"):
        raise AuditError("manifest/report panel_id mismatch")
    if manifest.get("w2_pins") != w2_pins:
        raise AuditError("manifest/report W2 pins mismatch")
    if manifest.get("status") != report.get("status") or manifest.get("worker") != "W3":
        raise AuditError("manifest/report status/worker mismatch")
    if report.get("pins") is not None and report.get("pins") != report.get("w2_pins") and manifest.get("pins") != report.get("pins"):
        raise AuditError("report pins manifest mismatch")
    pre_wrap = verify_pinned_w2_prereg()
    pre = pre_wrap["pre"]
    if report.get("panel_id") != pre["panel_id"]:
        raise AuditError("panel_id mismatch vs pinned preregistration")
    if w2_pins.get("w2_pre_registration_sha256") != pre_wrap["pre_sha256"]:
        raise AuditError("pinned W2 prereg bytes SHA mismatch")
    # Always verify all pinned W2 commit blobs from git object store.
    verify_all_w2_pins()
    parsed_pos_structural, parsed_pair_structural = _verify_ledger_structure(edir, pre)
    gate_structural = production_approval_gate(parsed_pair_structural)
    if canonical_json_bytes(report.get("production_approval_gate")) != canonical_json_bytes(gate_structural):
        raise AuditError("production approval gate payload tampered or forged")
    if gate_structural.get("status") != "BLOCKED" or gate_structural.get("production_approval_emitted") is not False:
        raise AuditError("production approval gate not BLOCKED")
    synthetic_structural = verify_synthetic_positive_gate()
    if canonical_json_bytes(report.get("synthetic_positive_gate")) != canonical_json_bytes(synthetic_structural):
        raise AuditError("synthetic positive gate payload tampered")
    if synthetic_structural.get("production_evidence") is not False or synthetic_structural.get("synthetic_only") is not True:
        raise AuditError("synthetic fixture scope invalid")
    # Local detail manifest/file checks (fail closed when present but altered).
    local_files = report.get("local_detail_files")
    if not isinstance(local_files, list) or not local_files:
        raise AuditError("local_detail_files missing from committed report")
    if int(report.get("local_detail_files_count", -1)) != len(local_files):
        raise AuditError("local_detail_files_count mismatch")
    seen_rel: set[str] = set()
    checked_present = 0
    absent: list[str] = []
    for entry in local_files:
        if not isinstance(entry, Mapping):
            raise AuditError("invalid local detail file entry")
        rel = _safe_relative_path(entry.get("relative_path"), "local_detail_files")
        if rel in seen_rel:
            raise AuditError(f"duplicate local detail path in report: {rel}")
        seen_rel.add(rel)
        if not str(entry.get("sha256", "")).strip():
            raise AuditError(f"missing local detail hash: {rel}")
        fpath = ldir / rel
        if fpath.is_file():
            if fpath.stat().st_size != int(entry.get("bytes", -1)) or sha256_file(fpath) != entry.get("sha256"):
                raise AuditError(f"local detail file bytes/hash mismatch (hash mismatch): {rel}")
            checked_present += 1
        else:
            absent.append(rel)
            if require_local_detail_files:
                raise AuditError(f"required local detail file absent: {rel}")
    local_manifest_path = ldir / LOCAL_DETAIL_MANIFEST_NAME
    if local_manifest_path.is_file():
        if sha256_file(local_manifest_path) != report.get("local_detail_manifest_sha256"):
            raise AuditError("local detail manifest hash mismatch")
        local_manifest = read_json(local_manifest_path)
        if local_manifest.get("files") != local_files or local_manifest.get("panel_id") != pre["panel_id"]:
            raise AuditError("local detail manifest entries mismatch report")
        for entry in local_files:
            rel = _safe_relative_path(entry.get("relative_path"), "local_detail_files")
            if not (ldir / rel).is_file():
                raise AuditError(f"local detail manifest listed file absent: {rel}")
    elif require_local_detail_files:
        raise AuditError("required local detail manifest absent")
    elif checked_present > 0:
        raise AuditError("local detail files present but local detail manifest absent")
    if manifest.get("local_detail_manifest_sha256") != report.get("local_detail_manifest_sha256"):
        raise AuditError("manifest/report local detail manifest SHA mismatch")
    # Verify alignment inputs logically and against local files if present.
    alignment_items_raw = report.get("alignment_inputs")
    if isinstance(alignment_items_raw, Mapping):
        alignment_items = list(alignment_items_raw.values())
    elif isinstance(alignment_items_raw, list):
        alignment_items = alignment_items_raw
    else:
        raise AuditError("alignment_inputs missing or invalid")
    if len(alignment_items) != 8:
        raise AuditError("alignment_inputs must contain 8 items")
    items_by_pair: dict[str, Mapping[str, Any]] = {}
    for x in alignment_items:
        if not isinstance(x, Mapping):
            raise AuditError("invalid alignment input item")
        pid_s = str(x.get("pair_id"))
        if pid_s in items_by_pair:
            raise AuditError(f"duplicate pair_id in alignment_inputs: {pid_s}")
        items_by_pair[pid_s] = x
    if len(items_by_pair) != 8:
        raise AuditError("duplicate/missing pair_id in alignment_inputs")
    records: dict[str, dict[str, Any]] = {}
    orig_fields = ["query", "target", "fident", "alnlen", "qstart", "qend", "tstart", "tend", "evalue", "bits"]
    ext_fields = orig_fields + ["qseq", "tseq", "qaln", "taln"]
    local_orig_verified = 0
    local_orig_absent = 0
    local_ext_verified = 0
    local_ext_absent = 0
    for pair in pre["panel_roster"]:
        pid = pair["pair_id"]
        if pid not in items_by_pair:
            raise AuditError(f"alignment input missing for {pid}")
        item = items_by_pair[pid]
        rec = _validate_alignment_input_item(item, pair, pre)
        orig_status = _verify_local_alignment_file(
            ldir, item.get("original_local_rel_path"), str(item.get("original_sha256")),
            rec["chosen_original"], rec["original_rows_count"], kind="original", pair_id=pid,
            require_local_detail_files=require_local_detail_files, fields=orig_fields,
        )
        ext_status = _verify_local_alignment_file(
            ldir, item.get("extended_local_rel_path"), str(item.get("extended_sha256")),
            rec["chosen_extended"], rec["extended_rows_count"], kind="extended", pair_id=pid,
            require_local_detail_files=require_local_detail_files, fields=ext_fields,
        )
        if orig_status == "verified":
            local_orig_verified += 1
        else:
            local_orig_absent += 1
        if ext_status == "verified":
            local_ext_verified += 1
        else:
            local_ext_absent += 1
        records[pid] = rec
    raw_report = report.get("raw_provenance", {})
    recomputed: dict[str, Any] | None = None
    w2_agreement: dict[str, Any] | None = None
    invariants: dict[str, Any] | None = None
    if check_raw:
        raw = derive_raw_inputs_m56(pre)
        for pair in pre["panel_roster"]:
            pid = pair["pair_id"]
            _verify_alignment_against_raw_sequences(pair, raw, items_by_pair[pid], records[pid])
        sanitized_raw = _sanitize_raw_provenance(raw, pre)
        if canonical_json_bytes(raw_report) != canonical_json_bytes(sanitized_raw):
            raise AuditError("committed raw provenance differs from independent raw recomputation")
        recomputed = evaluate_m56_from_inputs(pre, raw, records)
        w2_pairs = load_w2_tsv(W2_PAIR_RESULTS_REL)
        w2_positions = load_w2_tsv(W2_POSITION_RESULTS_REL)
        w2_agreement = verify_w2_column_agreement(pre, recomputed, w2_pairs, w2_positions)
        if canonical_json_bytes(report.get("w2_column_agreement")) != canonical_json_bytes(w2_agreement):
            raise AuditError("committed W2 column agreement differs from independent recomputation")
        baselines = load_old_baselines(pre, raw)
        pins_wrap = {
            "pre_sha256": pre_wrap["pre_sha256"],
            "protocol_sha256": pre_wrap["protocol_sha256"],
            "w2_committed_blob_hashes": {p: h for p, h in W2_SUBMISSION_FILES.items()},
        }
        invariants = assert_m56_invariants(pre, raw, recomputed, w2_agreement, baselines, pins_wrap)
        if canonical_json_bytes(report.get("m56_invariants")) != canonical_json_bytes(invariants):
            raise AuditError("committed M56 invariants summary differs from independent recomputation")
        reported_recomputed = report.get("m56_recomputed")
        if canonical_json_bytes(reported_recomputed) != canonical_json_bytes(recomputed):
            raise AuditError("committed m56_recomputed differs from independent raw recomputation")
        if canonical_json_bytes(report.get("counts")) != canonical_json_bytes(recomputed["counts"]):
            raise AuditError("committed counts differ from independent recomputation")
        if canonical_json_bytes(report.get("old48_baseline")) != canonical_json_bytes(baselines["old48_baseline"]):
            raise AuditError("old 48-pair baseline payload tampered")
        if canonical_json_bytes(report.get("m55_baseline")) != canonical_json_bytes(baselines["m55_baseline"]):
            raise AuditError("M55 baseline payload tampered")
        if canonical_json_bytes(report.get("panel_separation")) != canonical_json_bytes(baselines["panel_separation"]):
            raise AuditError("panel separation payload tampered")
        ledger_rows = build_ledger_rows(recomputed)
        pair_ledger_rows = build_pair_ledger_rows(recomputed["pair_results"])
        if (edir / POSITION_LEDGER_NAME).read_bytes() != _tsv_bytes(ledger_rows, LEDGER_COLUMNS):
            raise AuditError("position ledger TSV differs from independent recomputation")
        if (edir / PAIR_LEDGER_NAME).read_bytes() != _tsv_bytes(pair_ledger_rows, PAIR_LEDGER_COLUMNS):
            raise AuditError("pair ledger TSV differs from independent recomputation")
        if sha256_canonical(ledger_rows) != report.get("ledger_sha256"):
            raise AuditError("position ledger canonical hash mismatch")
        if sha256_canonical(pair_ledger_rows) != report.get("pair_ledger_sha256"):
            raise AuditError("pair ledger canonical hash mismatch")
        if int(report.get("ledger_rows_count", -1)) != len(ledger_rows) or len(ledger_rows) != 88:
            raise AuditError("position ledger row count mismatch")
        if int(report.get("pair_ledger_rows_count", -1)) != len(pair_ledger_rows) or len(pair_ledger_rows) != 8:
            raise AuditError("pair ledger row count mismatch")
        if report.get("ledger_columns") != LEDGER_COLUMNS or report.get("pair_ledger_columns") != PAIR_LEDGER_COLUMNS:
            raise AuditError("committed ledger columns tampered")
    # Old evidence and preserved invariants are always checked, even when raw recomputation is skipped.
    baselines_cached = load_old_baselines(pre)
    if canonical_json_bytes(report.get("old48_baseline")) != canonical_json_bytes(baselines_cached["old48_baseline"]):
        raise AuditError("old 48-pair baseline payload tampered")
    if canonical_json_bytes(report.get("m55_baseline")) != canonical_json_bytes(baselines_cached["m55_baseline"]):
        raise AuditError("M55 baseline payload tampered")
    if canonical_json_bytes(report.get("panel_separation")) != canonical_json_bytes(baselines_cached["panel_separation"]):
        raise AuditError("panel separation payload tampered")
    preserved = load_preserved_w3_invariants()
    if canonical_json_bytes(report.get("preserved_w3_invariants")) != canonical_json_bytes(preserved):
        raise AuditError("preserved W3 invariants payload tampered")
    if canonical_json_bytes(report.get("non_sealing_guards")) != canonical_json_bytes(preserved["non_sealing_guards"]):
        raise AuditError("non-sealing guards payload tampered")
    guards = preserved["non_sealing_guards"]
    if (
        guards.get("G4_STATUS") != "BLOCKED" or guards.get("G6_STATUS") != "BLOCKED"
        or guards.get("vault_sealed") is not False
        or guards.get("STAGE2_TRAINING_AUTHORIZED") is not False
        or guards.get("new_criterion_application_authorized") is not False
        or int(guards.get("official_K", -1)) != 101
    ):
        raise AuditError("preserved sealing/training/block guards changed")
    md_expected = _markdown_report(report)
    if (edir / EVIDENCE_MD_NAME).read_text(encoding="utf-8") != md_expected:
        raise AuditError("committed markdown differs from report-derived markdown")
    local_detail_status = (
        "verified_all" if checked_present == len(local_files) and not absent
        else ("verified_present_subset" if checked_present else "skipped_ci_absent")
    )
    return {
        "verified": True,
        "evidence_dir_relative": str(edir.resolve().relative_to(ROOT)) if edir.resolve().is_relative_to(ROOT) else edir.name,
        "evidence_file_sha256": file_hashes[EVIDENCE_JSON_NAME],
        "manifest_file_sha256": sha256_file(edir / MANIFEST_NAME),
        "committed_file_hashes": file_hashes,
        "raw_recomputation_verified": bool(check_raw),
        "w2_pinned_commit_verified": True,
        "w2_column_agreement": w2_agreement,
        "m56_invariants_verified": True,
        "old48_baseline_preserved": True,
        "preserved_w3_invariants_verified": True,
        "synthetic_fixture_isolated": True,
        "production_approval_status": "BLOCKED",
        "production_approval_emitted": False,
        "integrity_and_scientific_approval_separated": True,
        "local_detail_files_verified": local_detail_status,
        "local_detail_files_present": checked_present,
        "local_detail_files_absent": absent,
        "local_alignment_orig_files_verified": local_orig_verified,
        "local_alignment_orig_files_absent": local_orig_absent,
        "local_alignment_ext_files_verified": local_ext_verified,
        "local_alignment_ext_files_absent": local_ext_absent,
        "status": report.get("status"),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 2.5.7 W3 independent M56 audit / evidence verifier")
    parser.add_argument("--check", action="store_true", help="verify committed evidence only (no regeneration)")
    parser.add_argument("--evidence-dir", default=None, help="committed evidence directory")
    parser.add_argument("--work-dir", default=None, help="local large-detail work directory")
    parser.add_argument("--require-local-detail-files", action="store_true")
    parser.add_argument("--skip-raw-check", action="store_true")
    args = parser.parse_args(argv)
    edir = Path(args.evidence_dir) if args.evidence_dir else EVIDENCE_DIR
    ldir = Path(args.work_dir) if args.work_dir else LOCAL_DIR
    try:
        written: dict[str, Any] = {}
        if not args.check:
            result = write_evidence_artifacts(edir, ldir)
            written = {
                "evidence_dir_relative": result["evidence_dir_relative"],
                "local_root_hint": result["local_root_hint"],
                "files": result["files"],
                "status": result["status"],
            }
        verification = verify_committed_evidence(
            edir, ldir,
            require_local_detail_files=args.require_local_detail_files,
            check_raw=not args.skip_raw_check,
        )
        print(json.dumps({"written": written, "verification": verification}, sort_keys=True, ensure_ascii=False, indent=2))
        return 0
    except (AuditError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"verified": False, "error": str(exc)}, ensure_ascii=False))
        return 1


# Aliases / tamper surface for downstream audit tests.
EVIDENCE_JSON = EVIDENCE_JSON_NAME
EVIDENCE_MD = EVIDENCE_MD_NAME
POSITION_LEDGER = POSITION_LEDGER_NAME
PAIR_LEDGER = PAIR_LEDGER_NAME
TAMPER_TARGETS = (
    EVIDENCE_JSON_NAME, EVIDENCE_MD_NAME, POSITION_LEDGER_NAME,
    PAIR_LEDGER_NAME, MANIFEST_NAME,
)


if __name__ == "__main__":
    raise SystemExit(main())
