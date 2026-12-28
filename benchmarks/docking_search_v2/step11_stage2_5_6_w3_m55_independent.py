#!/usr/bin/env python3
"""Stage 2.5.6 W3 independent M55 recomputation and evidence tool.

This module deliberately does not import or trust the W2 Stage 2.5.5 engine's
decisions.  It pins W2 committed raw inputs, re-parses the raw CIFs, re-derives
ligand site selections, re-runs MMseqs2 alignments from sequences derived from
raw CIFs, and independently recomputes every position and pair decision,
gate, ledger, provenance manifest, and approval-integrity distinction.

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
EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w3"
LOCAL_DIR = Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5_6/w3"))
W2_PRE_REG_COMMIT = "0f0bd68e70b773014c40ff54db65a6381bfcd534"
W2_SUBMISSION_COMMIT = "b88c064406327c8b1d4f8b048be3d5b64ab664b9"
W2_PRE_REG_SHA = "0e5daf5238b325b59cf54f610d47606be7395f7ea1591aace096a5614880726a"
W2_SUBMISSION_FILES = {
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pre_registration.json": W2_PRE_REG_SHA,
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/SELECTION_PROTOCOL.ko.md": "038fb6e11eb9d308bd422fb2bcbe098a687c3b93c55f2e331057546a6b43b33f",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pair_results.tsv": "2ad5a58d8408b2b7feb05f9482a25371596f5efe2ef3585b82fa858ff79ea602",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/position_results.tsv": "cd507691c0afb3b6ed5ae374fcc16ebc4964e71bfc6c2ae54fefd2ad70c1bc16",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/candidate_position_ledger.tsv": "9d17c1b30b3aaa7630635a7f7edd2c9ce7e35718aed1e74127b6943f30b8350a",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/panel_summary.json": "b1081b1946d22bd691408b811feb88d6711dffa02bd26b9448c3468fc061c357",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/ambiguity_failure_analysis.json": "714f027b54034c5d15f5822e235a42c27c54a94fa6cccf6e759b8087356678b5",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/w3_column_contract.json": "1e90e19ef8f7877a8affad60d1754d1a4da66f7dbf13d88810fe7cadb274bda7",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/REPORT.ko.md": "cfe0e3900979a47f456776ed3d6d089b9a3acc704e8b75f44b167118540ad913",
}
MMSEQS_BIN = Path("/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs")
MMSEQS_SHA = "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
PRIOR_REF_FASTA = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w3/mmseqs/early_vs_strict/strict_ref_targets.fasta")
PRIOR_REF_FASTA_SHA = "949f687958537e5e247741136465c2fa2e76ef180b1dc27705adf2a67953b974"
OLD_W3_SUMMARY = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w3/step11_stage2_5_5_w3_audit.json"
# Verified Stage 2.5.5 W3 invariants (must remain unchanged).
EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
OFFICIAL_K = 101
REQUIRED_OLD31_PASS = 27
REQUIRED_OLD31_FAILURES = {"P_02", "P_03", "N_10", "N_15"}
REQUIRED_PRIOR17_PASS = 13
REQUIRED_PRIOR17_FAILURES = {"S_03", "A_01", "A_02", "N_03"}
VALID_CALLS = {
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "PARTIAL_DOMAIN_POCKET_OVERLAP",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
    "NO_DOMAIN_HIT",
    "NONCONTACT_CANDIDATE_CHAIN",
    "UNRESOLVED_DATA",
}
DOMAIN_CLASSIFICATION_CALLS = {
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "PARTIAL_DOMAIN_POCKET_OVERLAP",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
}
PAIR_COLUMNS = [
    "panel_id", "pair_id", "query_pdb", "reference_pdb", "query_chain", "reference_chain",
    "query_target_ligand_ccd", "reference_target_ligand_ccd", "query_sequence_id", "reference_sequence_id",
    "query_site_count", "reference_site_count", "site_combinations_total",
    "site_combinations_evaluated", "selected_site_combination_count", "expected_primary_call",
    "success_rule_id", "observed_primary_label", "observed_call", "observed_status",
    "gate_pass", "gate_rule", "selected_calls_distinct", "all_positions_supported",
    "ambiguous_position_pair", "failure_kind", "query_chain_pairing_ambiguous",
    "reference_chain_pairing_ambiguous", "frozen_baseline_preserved",
]
POSITION_COLUMNS = [
    "panel_id", "pair_id", "pair_position_id", "query_position_index", "reference_position_index",
    "query_site_key", "reference_site_key", "query_site_annotations", "reference_site_annotations",
    "query_site_altloc", "reference_site_altloc", "query_site_primary_heavy_atoms",
    "reference_site_primary_heavy_atoms", "query_chain", "reference_chain",
    "query_contact_count", "reference_contact_count", "query_contact_residues",
    "reference_contact_residues", "selected_for_primary", "primary_call", "position_status",
    "primary_pocket_overlap", "n_resolved_ca_pairs", "ca_rmsd_angstrom",
    "domain_structurally_supported", "alignment_fraction_resolved", "fraction_ca_within_5A",
    "n_both_contact", "chain_pairing_ambiguous", "unresolved_reason",
]
LEDGER_COLUMNS = [
    "panel_id", "pair_id", "pair_position_id", "query_pdb", "reference_pdb",
    "query_target_ligand_ccd", "reference_target_ligand_ccd", "query_site_key",
    "reference_site_key", "selected_for_primary", "site_scope", "query_ligand_heavy_atoms",
    "reference_ligand_heavy_atoms", "primary_call", "primary_pocket_overlap",
    "n_resolved_ca_pairs", "ca_rmsd_angstrom", "domain_structurally_supported",
    "alignment_fraction_resolved", "fraction_ca_within_5A", "n_both_contact",
    "chain_pairing_ambiguous", "unresolved_reason", "recomputed_independently",
    "synthetic_only", "production_evidence", "scope",
]
PAIR_LEDGER_COLUMNS = [
    "panel_id", "pair_id", "query_pdb", "reference_pdb", "query_chain", "reference_chain",
    "query_target_ligand_ccd", "reference_target_ligand_ccd", "query_sequence_id",
    "reference_sequence_id", "query_sequence_length", "reference_sequence_length",
    "expected_primary_call", "observed_call", "observed_status", "observed_primary_label",
    "gate_pass", "expected_call_matched", "site_combinations_total", "site_combinations_evaluated",
    "selected_site_combination_count", "alignment_fident", "alignment_original_rows",
    "alignment_qualifying_rows", "alignment_extended_rows", "alignment_extended_matching_rows",
    "recomputed_independently", "synthetic_only", "production_evidence", "scope",
]
CONTACT_CUTOFF = 5.0
POCKET_RADIUS = 3.0
SUPPORTED_OVERLAP = 0.50
PARTIAL_OVERLAP = 0.20
DOMAIN_MIN_RESOLVED = 40
DOMAIN_MIN_ALIGNED_FRACTION = 0.50
DOMAIN_MAX_RMSD = 4.0
DOMAIN_MIN_WITHIN5 = 0.60
AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWY")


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


def load_pinned_w2() -> tuple[dict[str, Any], dict[str, str]]:
    blobs: dict[str, str] = {}
    for path, expected in W2_SUBMISSION_FILES.items():
        data = git_show_bytes(W2_SUBMISSION_COMMIT, path)
        got = sha256_bytes(data)
        if got != expected:
            raise AuditError(f"pinned W2 committed blob hash mismatch {path}: {got} != {expected}")
        blobs[path] = got
    pre_data = git_show_bytes(W2_PRE_REG_COMMIT, "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pre_registration.json")
    if sha256_bytes(pre_data) != W2_PRE_REG_SHA:
        raise AuditError("pinned W2 preregistration blob differs from submission copy")
    pre = json.loads(pre_data.decode("utf-8"))
    # Also inspect pinned pre-registration protocol file itself.
    proto_data = git_show_bytes(W2_PRE_REG_COMMIT, "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/SELECTION_PROTOCOL.ko.md")
    if sha256_bytes(proto_data) != W2_SUBMISSION_FILES["benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/SELECTION_PROTOCOL.ko.md"]:
        raise AuditError("pinned W2 preregistration protocol blob hash mismatch")
    return pre, blobs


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


def derive_raw_inputs(pre: Mapping[str, Any], local_cache_dir: Path | None = None) -> dict[str, Any]:
    """Re-read raw CIFs, re-extract sequences and physical sites, verify pins."""
    raw_dir = local_cache_dir or Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5_5/w2/candidate_cif"))
    pdb_ids = sorted({r["query_pdb"] for r in pre["panel_roster"]} | {r["reference_pdb"] for r in pre["panel_roster"]})
    if len(pdb_ids) != 21:
        raise AuditError(f"expected 21 M55 candidate PDBs, got {len(pdb_ids)}")
    structures: dict[str, StructureData] = {}
    raw_instances: dict[str, list[RawInstance]] = {}
    annotation_available: dict[str, bool] = {}
    raw_hashes: dict[str, dict[str, Any]] = {}
    for pdb in pdb_ids:
        meta = pre["candidate_cif_files"][pdb]
        path = Path(meta["path"])
        if not path.is_file():
            path = raw_dir / f"{pdb}.cif.gz"
        if not path.is_file():
            raise AuditError(f"raw candidate CIF missing for {pdb}: {path}")
        digest = sha256_file(path)
        if digest != meta["sha256"]:
            raise AuditError(f"raw candidate CIF hash mismatch for {pdb}: {digest} != {meta['sha256']}")
        raw_hashes[pdb] = {"path": str(path), "sha256": digest, "bytes": path.stat().st_size}
        instances, ann_avail = read_raw_instances(path, pdb)
        annotate_duplicate_groups(instances)
        raw_instances[pdb] = instances
        annotation_available[pdb] = ann_avail
        structures[pdb] = parse_polymer_structure(path)
    # Verify raw sequences against prereg for all panel sequence entries.
    seq_rows: list[dict[str, Any]] = []
    seq_by_pdb_chain: dict[tuple[str, str], str] = {}
    for pdb, entry in sorted(pre["panel_sequences"].items()):
        chain_id = entry["chain_id"]
        parts = chain_id.split("_")
        auth_chain = parts[1]
        seq = target_chain(structures[pdb], auth_chain).sequence
        if seq != entry["sequence"] or sequence_sha(seq) != entry["sha256_text"] or len(seq) != int(entry["length"]):
            raise AuditError(f"raw sequence re-derivation mismatch for {pdb} {chain_id}")
        seq_rows.append({"pdb_id": pdb, "chain_id": chain_id, "length": len(seq), "sha256": sequence_sha(seq)})
        seq_by_pdb_chain[(pdb, auth_chain)] = seq
    unique_sequences = len({sequence_sha(v["sequence"]) for v in pre["panel_sequences"].values()})
    if unique_sequences != 17:
        raise AuditError(f"expected 17 unique panel sequences, got {unique_sequences}")
    # Verify all target physical site inventories against prereg.
    sites_by_pdb_ccd: dict[tuple[str, str], list[PhysicalSite]] = {}
    all_zero_by_key: dict[tuple[str, str], bool] = {}
    for pdb in pdb_ids:
        instances = raw_instances[pdb]
        target_ccds = sorted({
            x["query_target_ligand_ccd"] for x in pre["panel_roster"] if x["query_pdb"] == pdb
        } | {
            x["reference_target_ligand_ccd"] for x in pre["panel_roster"] if x["reference_pdb"] == pdb
        })
        for ccd in target_ccds:
            sites = build_physical_sites(instances, ccd)
            exp_inv = pre["site_inventory"][pdb][ccd]
            if not isinstance(exp_inv, list):
                raise AuditError(f"invalid prereg inventory for {pdb} {ccd}")
            if len(sites) != len(exp_inv):
                raise AuditError(f"site count mismatch {pdb} {ccd}: {len(sites)} != {len(exp_inv)}")
            for site, exp in zip(sites, exp_inv):
                if (
                    site.site_key != exp["site_key"]
                    or site.member_keys != exp["member_keys"]
                    or site.annotation_site_ids != sorted(exp["annotation_site_ids"])
                    or site.annotation_details != sorted(exp["annotation_details"])
                    or site.altloc_set != exp["altloc_set"]
                    or site.primary_altloc != exp["primary_altloc"]
                    or site.primary_heavy_count != int(exp["primary_heavy_atom_count"])
                    or site.flags != exp.get("physical_site_flags", [])
                ):
                    raise AuditError(f"raw physical site recomputation mismatch for {pdb} {ccd} {exp['site_key']}")
            sites_by_pdb_ccd[(pdb, ccd)] = sites
            target_instances = [x for x in instances if x.model_index == 0 and x.ccd == ccd]
            all_zero = bool(target_instances) and all(
                (not x.atoms) or max(a.occ for a in x.atoms) <= 0 for x in target_instances
            )
            all_zero_by_key[(pdb, ccd)] = all_zero
    # Prior reference fasta and non-overlap checks.
    fasta_path = PRIOR_REF_FASTA
    if not fasta_path.is_file():
        # fallback path from frozen inputs if available
        for item in pre.get("frozen_inputs", []):
            if "reference" in str(item.get("path", "")) and str(item.get("path", "")).endswith(".fasta"):
                fasta_path = Path(item["path"])
                break
    if not fasta_path.is_file():
        raise AuditError(f"prior reference fasta missing: {fasta_path}")
    if sha256_file(fasta_path) != PRIOR_REF_FASTA_SHA:
        raise AuditError("prior reference fasta hash mismatch")
    ref_headers: list[str] = []
    ref_sequences: list[str] = []
    current: list[str] = []
    for line in fasta_path.read_text(encoding="utf-8").splitlines():
        if line.startswith(">"):
            if current:
                ref_sequences.append("".join(current))
                current = []
            ref_headers.append(line[1:])
        else:
            current.append(line.strip())
    if current:
        ref_sequences.append("".join(current))
    if len(ref_headers) != 4775 or len(ref_sequences) != 4775:
        raise AuditError(f"prior reference fasta record count mismatch: {len(ref_headers)}")
    selected_pdbs = set(pdb_ids)
    exact_sequence_matches: dict[str, list[str]] = {}
    prior_seq_hashes = {sequence_sha(s): i for i, s in enumerate(ref_sequences)}
    for pdb in pdb_ids:
        seq = next(iter(seq_by_pdb_chain[(pdb, ch)] for (p, ch) in seq_by_pdb_chain if p == pdb))
        if sequence_sha(seq) in prior_seq_hashes:
            exact_sequence_matches[pdb] = [ref_headers[prior_seq_hashes[sequence_sha(seq)]]]
    if exact_sequence_matches:
        raise AuditError(f"selected M55 panel has prior reference exact sequence matches: {exact_sequence_matches}")
    return {
        "pdb_ids": pdb_ids,
        "structures": structures,
        "raw_instances": raw_instances,
        "annotation_available": annotation_available,
        "raw_hashes": raw_hashes,
        "seq_by_pdb_chain": seq_by_pdb_chain,
        "sequence_rows": seq_rows,
        "unique_sequences": unique_sequences,
        "sites_by_pdb_ccd": sites_by_pdb_ccd,
        "all_zero_by_key": all_zero_by_key,
        "prior_reference_records": len(ref_headers),
        "prior_reference_sha256": sha256_file(fasta_path),
        "prior_reference_exact_matches": exact_sequence_matches,
        "selected_pdbs": selected_pdbs,
    }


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


def evaluate_m55_from_inputs(
    pre: Mapping[str, Any],
    raw: Mapping[str, Any],
    alignment_records: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Independently derive M55 position and pair verdicts from raw inputs.

    The pair/position field names mirror the frozen W2 audit contract so that
    agreement can be checked column-by-column without importing W2's engine.
    """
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
        # W2 selects annotated/unique sites directly; MULTI_POSITION_PENDING
        # promotes every physical site into the primary consensus denominator.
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
        # Exact frozen W2 status/call assembly (matching w2_253.py L2088-2180).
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
        pair_observed_call = observed_call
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
            "pair_observed_call": pair_observed_call,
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


def run_all_alignments(
    pre: Mapping[str, Any], raw: Mapping[str, Any], align_root: Path
) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for pair in pre["panel_roster"]:
        pid = pair["pair_id"]
        qkey = (pair["query_pdb"], pair["query_chain"])
        rkey = (pair["reference_pdb"], pair["reference_chain"])
        if qkey not in raw["seq_by_pdb_chain"] or rkey not in raw["seq_by_pdb_chain"]:
            raise AuditError(f"missing raw derived sequence for {pid}")
        qseq = raw["seq_by_pdb_chain"][qkey]
        rseq = raw["seq_by_pdb_chain"][rkey]
        bundle = run_mmseqs_pair(
            pair, qseq, rseq, pair["query_sequence_id"], pair["reference_sequence_id"], align_root
        )
        records[pid] = alignment_record_from_bundle(bundle)
    return records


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
    # Numeric representation / float formatting equivalence.
    if o and t:
        try:
            return abs(float(o) - float(t)) <= 1e-9 + 1e-12 * max(1.0, abs(float(o)), abs(float(t)))
        except (TypeError, ValueError):
            pass
    # JSON list/dict canonical comparison.
    try:
        return json.loads(o) == json.loads(t)
    except (TypeError, ValueError, json.JSONDecodeError):
        return False


def verify_w2_column_agreement(
    pre: Mapping[str, Any],
    recomputed: Mapping[str, Any],
    w2_pairs: Sequence[Mapping[str, str]],
    w2_positions: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    if len(w2_pairs) != 17 or len(recomputed["pair_results"]) != 17:
        raise AuditError("pair count mismatch against W2 committed summary")
    w2_by_pair = {r["pair_id"]: r for r in w2_pairs}
    ours_by_pair = {r["pair_id"]: r for r in recomputed["pair_results"]}
    if set(w2_by_pair) != set(ours_by_pair) or len(w2_by_pair) != 17:
        raise AuditError("pair id set mismatch against W2 committed summary")
    checked_pair_fields = 0
    max_abs_diff = 0.0
    for pid, ours in ours_by_pair.items():
        theirs = w2_by_pair[pid]
        for key, w2val in theirs.items():
            if key not in ours:
                raise AuditError(f"recomputed pair row missing W2 column {pid}:{key}")
            if key in {"selected_site_calls", "selected_pocket_overlaps"}:
                oval = ours[key]
                tval = json.loads(w2val)
                if key == "selected_site_calls":
                    if list(oval) != tval:
                        raise AuditError(f"W2 disagreement {pid} {key}: {oval} vs {tval}")
                else:
                    if len(oval) != len(tval) or any(
                        abs(float(a) - float(b)) > 1e-9 for a, b in zip(oval, tval)
                    ):
                        raise AuditError(f"W2 disagreement {pid} {key}: {oval} vs {tval}")
            elif key in {"selected_ca_rmsd_min"}:
                if not _cell_equal(ours.get(key), w2val):
                    raise AuditError(f"W2 disagreement {pid} {key}: {ours.get(key)} vs {w2val}")
                if ours.get(key) not in (None, "") and w2val not in (None, ""):
                    max_abs_diff = max(max_abs_diff, abs(float(ours[key]) - float(w2val)))
            elif key in {
                "gate_pass", "domain_hit", "frozen_baseline_preserved",
                "site_combinations_total", "site_combinations_evaluated",
                "selected_site_combination_count", "query_site_count",
                "reference_site_count", "query_sequence_length", "reference_sequence_length",
                "alignment_original_rows", "alignment_qualifying_rows",
                "alignment_extended_rows", "alignment_extended_matching_rows",
                "selected_max_query_contacts", "selected_max_reference_contacts",
            }:
                if not _cell_equal(ours.get(key), w2val):
                    raise AuditError(f"W2 disagreement {pid} {key}: {ours.get(key)} vs {w2val}")
            else:
                if not _cell_equal(ours.get(key), w2val):
                    raise AuditError(f"W2 disagreement {pid} {key}: {ours.get(key)} vs {w2val}")
            checked_pair_fields += 1
        if bool(ours["gate_pass"]) != (str(theirs["gate_pass"]) == "True"):
            raise AuditError(f"W2 disagreement {pid} gate_pass")
        if bool(ours["expected_call_matched"]) != (
            str(ours["observed_primary_label"]) == str(ours["expected_primary_call"])
        ):
            raise AuditError(f"internal expected match inconsistency {pid}")
    # Position-level exact comparison on every committed W2 column.
    if len(w2_positions) != 134:
        raise AuditError(f"W2 position row count != 134: {len(w2_positions)}")
    ours_pos = {r["pair_position_id"]: r for r in recomputed["position_rows"]}
    if len(ours_pos) != 134:
        raise AuditError(f"recomputed position row count != 134: {len(ours_pos)}")
    w2_pos_by_id = {r["pair_position_id"]: r for r in w2_positions}
    if set(w2_pos_by_id) != set(ours_pos):
        raise AuditError("position id set mismatch vs W2 committed position results")
    checked_pos_fields = 0
    numeric_pos_fields = {
        "query_contact_count", "reference_contact_count", "query_ligand_heavy_atoms",
        "reference_ligand_heavy_atoms", "primary_pocket_overlap", "n_resolved_ca_pairs",
        "ca_rmsd_angstrom", "alignment_fraction_resolved", "fraction_ca_within_5A",
        "n_both_contact",
    }
    bool_pos_fields = {
        "selected_for_primary", "domain_structurally_supported",
        "gate_pass", "chain_pairing_ambiguous", "frozen_baseline_preserved",
    }
    list_pos_fields = {"query_site_instance_id", "reference_site_instance_id"}
    for pos_id, ours in ours_pos.items():
        theirs = w2_pos_by_id[pos_id]
        for key, w2val in theirs.items():
            if key not in ours:
                raise AuditError(f"recomputed position row missing W2 column {pos_id}:{key}")
            oval = ours.get(key)
            if key in list_pos_fields:
                t_parsed = json.loads(w2val)
                if oval != t_parsed:
                    raise AuditError(f"W2 position instance id mismatch {pos_id} {key}: {oval} vs {t_parsed}")
            elif key in bool_pos_fields:
                if bool(oval) != (w2val == "True"):
                    raise AuditError(f"W2 position bool mismatch {pos_id} {key}: {oval} vs {w2val}")
            elif key in numeric_pos_fields:
                if not _float_close(oval, w2val, 1e-9):
                    raise AuditError(f"W2 position metric mismatch {pos_id} {key}: {oval} vs {w2val}")
                if oval not in (None, "") and w2val not in (None, ""):
                    max_abs_diff = max(max_abs_diff, abs(float(oval) - float(w2val)))
            else:
                ov = _norm_blank(oval)
                tv = _norm_blank(w2val)
                if key == "unresolved_reason":
                    ov = "" if ov.strip() in {"None"} else ov
                if ov != tv:
                    raise AuditError(f"W2 position mismatch {pos_id} {key}: {oval!r} vs {w2val!r}")
            checked_pos_fields += 1
    return {
        "pair_rows_checked": len(w2_pairs),
        "pair_fields_checked": checked_pair_fields,
        "position_rows_checked": len(w2_positions),
        "position_fields_checked": checked_pos_fields,
        "max_abs_metric_diff": max_abs_diff,
        "all_match_within_1e_9": True,
    }


def build_ledger_rows(recomputed: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    pairs_by_id = {r["pair_id"]: r for r in recomputed["pair_results"]}
    for pos in recomputed["position_rows"]:
        pair = pairs_by_id[pos["pair_id"]]
        rows.append(
            {
                "panel_id": pair["panel_id"],
                "pair_id": pos["pair_id"],
                "pair_position_id": pos["pair_position_id"],
                "query_pdb": pair["query_pdb"],
                "reference_pdb": pair["reference_pdb"],
                "query_target_ligand_ccd": pair["query_target_ligand_ccd"],
                "reference_target_ligand_ccd": pair["reference_target_ligand_ccd"],
                "query_site_key": pos["query_site_key"],
                "reference_site_key": pos["reference_site_key"],
                "selected_for_primary": bool(pos["selected_for_primary"]),
                "site_scope": pos["site_scope"],
                "query_ligand_heavy_atoms": pos["query_ligand_heavy_atoms"],
                "reference_ligand_heavy_atoms": pos["reference_ligand_heavy_atoms"],
                "primary_call": pos["primary_call"],
                "primary_pocket_overlap": pos["primary_pocket_overlap"],
                "n_resolved_ca_pairs": pos["n_resolved_ca_pairs"],
                "ca_rmsd_angstrom": pos["ca_rmsd_angstrom"],
                "domain_structurally_supported": pos["domain_structurally_supported"],
                "alignment_fraction_resolved": pos["alignment_fraction_resolved"],
                "fraction_ca_within_5A": pos["fraction_ca_within_5A"],
                "n_both_contact": pos["n_both_contact"],
                "chain_pairing_ambiguous": pos["chain_pairing_ambiguous"],
                "unresolved_reason": pos.get("unresolved_reason") or "",
                "recomputed_independently": True,
                "synthetic_only": False,
                "production_evidence": True,
                "scope": "REAL_M55_INDEPENDENT_W3_NO_SCIENTIFIC_APPROVAL",
            }
        )
    return rows


def load_old_w3_baseline() -> dict[str, Any]:
    old_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w3/step11_stage2_5_5_w3_audit.json"
    if not old_path.is_file():
        raise AuditError(f"old Stage 2.5.5 W3 evidence missing: {old_path}")
    digest = sha256_file(old_path)
    if digest != OLD_W3_SHA:
        raise AuditError(f"old Stage 2.5.5 W3 evidence changed: {digest} != {OLD_W3_SHA}")
    old = read_json(old_path)
    old31 = old.get("old31_summary", {})
    combined = old.get("combined_summary", {})
    if int(old31.get("fail_pairs", -1)) != 4 or int(combined.get("pass_pairs", -1)) != 40 or int(combined.get("total_pairs", -1)) != 48:
        raise AuditError("old 48-pair baseline summary mismatch")
    if set(old.get("old31_actual_failure_ids", [])) != REQUIRED_OLD31_FAILURES:
        raise AuditError("old31 failure ids changed")
    return {
        "path": str(old_path.relative_to(ROOT)),
        "sha256": digest,
        "old31_pass_pairs": 27,
        "old31_fail_pairs": 4,
        "old31_failure_ids": sorted(REQUIRED_OLD31_FAILURES),
        "prior17_pass_pairs": 13,
        "prior17_failure_ids": sorted(REQUIRED_PRIOR17_FAILURES),
        "combined_total_pairs": 48,
        "combined_pass_pairs": 40,
        "combined_fail_pairs": 8,
        "note": "Preserved unchanged; M55 17-pair panel is reported separately and never merged into the old 48-pair acceptance ledger.",
    }


def assert_m55_invariants(
    pre: Mapping[str, Any],
    raw: Mapping[str, Any],
    recomputed: Mapping[str, Any],
    w2_agreement: Mapping[str, Any],
) -> dict[str, Any]:
    counts = recomputed["counts"]
    pairs = recomputed["pair_results"]
    rows = recomputed["position_rows"]
    if counts["pairs"] != 17 or counts["pdb_count"] != 21:
        raise AuditError(f"unexpected M55 panel dimensions: {counts}")
    if len({sequence_sha(v["sequence"]) for v in pre["panel_sequences"].values()}) != 17:
        raise AuditError("unique M55 panel sequence count != 17")
    if counts["site_combinations_total"] != 134 or counts["selected_site_combinations"] != 104:
        raise AuditError(f"unexpected M55 combination counts: {counts}")
    if counts["rule_or_gate_pass_count"] != 15:
        raise AuditError(f"M55 rule/gate pass count != 15: {counts['rule_or_gate_pass_count']}")
    if counts["expected_call_match_count"] != 13:
        raise AuditError(f"M55 expected label match count != 13: {counts['expected_call_match_count']}")
    if sorted(counts["failure_ids"]) != ["M55_N03", "M55_U01"]:
        raise AuditError(f"M55 failure ids changed: {counts['failure_ids']}")
    if counts["unique_unordered_structure_pairs"] != 13:
        raise AuditError(f"M55 unique unordered structure pairs != 13: {counts['unique_unordered_structure_pairs']}")
    if raw["prior_reference_records"] != 4775:
        raise AuditError("prior reference fasta record count != 4775")
    if raw["prior_reference_exact_matches"]:
        raise AuditError("M55 panel has prior reference exact sequence matches")
    by_id = {p["pair_id"]: p for p in pairs}
    if by_id["M55_U01"]["gate_pass"] or by_id["M55_U01"]["observed_call"] != "DOMAIN_ALIGNED_NO_POCKET_OVERLAP":
        raise AuditError("M55_U01 outcome changed")
    if by_id["M55_N03"]["gate_pass"] or by_id["M55_N03"]["observed_status"] != "UNKNOWN_AMBIGUOUS_LIGAND_POSITION":
        raise AuditError("M55_N03 outcome changed")
    for pid in ("M55_N04", "M55_N05"):
        if by_id[pid]["observed_call"] != "NO_DOMAIN_HIT" or not by_id[pid]["gate_pass"]:
            raise AuditError(f"{pid} NO_DOMAIN_HIT preservation failed")
    # Ambiguity controls: exactly 2 expected-ambiguity controls reusing same 4LUF-4LUH structures.
    expected_ambiguity = [p for p in pairs if str(p["expected_primary_call"]).startswith("UNKNOWN_")]
    if sorted(p["pair_id"] for p in expected_ambiguity) != ["M55_A01", "M55_A02"]:
        raise AuditError("expected ambiguity control set changed")
    if {(p["query_pdb"], p["reference_pdb"]) for p in expected_ambiguity} != {("4LUF", "4LUH")}:
        raise AuditError("ambiguity controls no longer reuse identical 4LUF-4LUH structures")
    if len({p["pair_id"] for p in expected_ambiguity}) != 2:
        raise AuditError("duplicate ambiguity pair ids")
    ambiguity_ligands = sorted({
        str(p["query_target_ligand_ccd"]) for p in expected_ambiguity
    })
    if ambiguity_ligands != ["LMR", "MLI"] or any(
        p["query_target_ligand_ccd"] != p["reference_target_ligand_ccd"]
        for p in expected_ambiguity
    ):
        raise AuditError("ambiguity controls must reuse one structure pair with distinct target ligands LMR/MLI")
    for p in expected_ambiguity:
        if (
            p["observed_call"] != "UNRESOLVED_DATA"
            or p["observed_status"] != "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
            or not p["gate_pass"]
        ):
            raise AuditError(f"{p['pair_id']} ambiguity control outcome changed")
    # M05/M06 rule-pass with preserved final ambiguity label.
    for pid in ("M55_M05", "M55_M06"):
        p = by_id[pid]
        if (
            p["observed_call"] != "UNRESOLVED_DATA"
            or p["observed_status"] != "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
            or not p["gate_pass"]
            or p["observed_primary_label"] != "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
        ):
            raise AuditError(f"{pid} rule-pass/ambiguity outcome changed")
    # M05 2/12 and M06 1/6 supported among selected.
    for pid, expected_supported, expected_selected in (("M55_M05", 2, 12), ("M55_M06", 1, 6)):
        selected = [r for r in rows if r["pair_id"] == pid and r["selected_for_primary"]]
        supported = sum(1 for r in selected if r["primary_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP")
        if len(selected) != expected_selected or supported != expected_supported:
            raise AuditError(f"{pid} supported/selected {supported}/{len(selected)} != {expected_supported}/{expected_selected}")
    # Composite key uniqueness.
    pair_keys = [(p["panel_id"], p["pair_id"]) for p in pairs]
    if len(set(pair_keys)) != 17:
        raise AuditError("duplicate composite pair keys in M55 result")
    pos_keys = [(p["panel_id"], p["pair_id"], p["position_id"]) for p in rows]
    if len(set(pos_keys)) != 134:
        raise AuditError("duplicate composite position keys in M55 result")
    old = load_old_w3_baseline()
    return {
        "pairs": 17,
        "pdb_count": 21,
        "unique_sequences": 17,
        "unique_unordered_structure_pairs": 13,
        "site_combinations_total": 134,
        "selected_site_combinations": 104,
        "rule_or_gate_pass_count": 15,
        "expected_call_match_count": 13,
        "failure_ids": ["M55_N03", "M55_U01"],
        "ambiguity_control_ids": ["M55_A01", "M55_A02"],
        "ambiguity_control_unique_structure_pairs": 1,
        "ambiguity_control_structures": ["4LUF", "4LUH"],
        "ambiguity_control_target_ligands": ["LMR", "MLI"],
        "ambiguity_control_same_structure_pair_distinct_ligands": True,
        "observed_ambiguous_status_ids": ["M55_A01", "M55_A02", "M55_M05", "M55_M06", "M55_N03"],
        "m05_supported_of_selected": "2/12",
        "m06_supported_of_selected": "1/6",
        "prior_reference_records": 4775,
        "prior_reference_exact_matches": {},
        "w2_column_agreement": dict(w2_agreement),
        "old_48_preserved_separately": old,
        "old_48_modified": False,
    }


OLD_W3_SHA = "4d8c6a09b938677a0556587baf48f96d24ad76298450058b4b5366de3ccfee01"
FROZEN_PROTOCOL_V2_2_REL = "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md"
FROZEN_PROTOCOL_V2_2_SHA = "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"
SYNTHETIC_PANEL_COUNTS = {
    "stage2_5_old13": 13,
    "stage2_5_1_new9": 9,
    "stage2_5_2_fresh9": 9,
    "stage2_5_4_w2_independent_multiposition_v1": 17,
}
SYNTHETIC_FIXTURE_SHA256 = "d1ab4a28af4669bea4beafcfe10f859775a551f611f66518ca55aa7da8756fef"
SYNTHETIC_APPROVAL_SCOPE = "synthetic_only_review_not_production"


def canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256_canonical(payload: Any) -> str:
    return sha256_bytes(canonical_json_bytes(payload))


def build_synthetic_positive_fixture() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    index = 0
    for panel_id, count in SYNTHETIC_PANEL_COUNTS.items():
        for j in range(1, count + 1):
            index += 1
            rows.append(
                {
                    "scope": SYNTHETIC_APPROVAL_SCOPE,
                    "synthetic_only": True,
                    "production_evidence": False,
                    "panel_id": panel_id,
                    "pair_id": f"SYNTHETIC_REVIEW_ONLY_{panel_id}_{j:02d}",
                    "panel_position": j,
                    "expected_primary_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
                    "observed_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
                    "gate_pass": True,
                    "synthetic_positive_row": index,
                }
            )
    return rows


def build_synthetic_success_approval() -> dict[str, Any]:
    rows = build_synthetic_positive_fixture()
    return {
        "scope": SYNTHETIC_APPROVAL_SCOPE,
        "synthetic_only": True,
        "production_approval": False,
        "production_evidence": False,
        "decision": "APPROVE_REVIEW_ONLY_SYNTHETIC_POSITIVE",
        "approval_id": "SYNTHETIC-TEST-ONLY-NOT-A-REAL-APPROVAL",
        "panel_ids": sorted(SYNTHETIC_PANEL_COUNTS),
        "row_count": 48,
        "ledger_sha256": sha256_canonical(rows),
        "note": "Isolated synthetic positive fixture; proves the approval-integrity engine has a success path. Never mixed with real M55 or old 48-pair evidence.",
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
    if len(rows) != 48:
        raise AuditError(f"approval ledger must contain exactly 48 rows, got {len(rows)}")
    keys = [(str(r.get("panel_id")), str(r.get("pair_id"))) for r in rows]
    if len(set(keys)) != len(keys):
        raise AuditError("duplicate or missing composite (panel_id,pair_id) key in approval ledger")
    panel_counts: dict[str, int] = defaultdict(int)
    for row in rows:
        if row.get("synthetic_only") is not True or row.get("production_evidence") is not False:
            raise AuditError("real/production row mixed into isolated synthetic approval fixture")
        if row.get("scope") != SYNTHETIC_APPROVAL_SCOPE:
            raise AuditError("synthetic row scope mismatch")
        panel_id = str(row.get("panel_id"))
        if panel_id not in SYNTHETIC_PANEL_COUNTS:
            raise AuditError(f"unknown synthetic panel_id: {panel_id}")
        panel_counts[panel_id] += 1
        if row.get("gate_pass") is not True:
            raise AuditError("synthetic positive fixture row unexpectedly failed")
    if dict(panel_counts) != SYNTHETIC_PANEL_COUNTS:
        raise AuditError(f"panel distribution mismatch: {dict(panel_counts)}")
    if str(approval.get("scope")) != SYNTHETIC_APPROVAL_SCOPE:
        raise AuditError("approval scope is not isolated synthetic review-only")
    if approval.get("synthetic_only") is not True or approval.get("production_approval") is not False:
        raise AuditError("approval claims production/synthetic scope mismatch")
    if approval.get("production_evidence") is not False:
        raise AuditError("synthetic approval must never be production evidence")
    if approval.get("decision") != "APPROVE_REVIEW_ONLY_SYNTHETIC_POSITIVE":
        raise AuditError("approval decision invalid or forged")
    if not str(approval.get("approval_id", "")).strip():
        raise AuditError("approval_id missing")
    if list(approval.get("panel_ids", [])) != sorted(SYNTHETIC_PANEL_COUNTS):
        raise AuditError("approval panel_ids mismatch")
    if int(approval.get("row_count", -1)) != 48:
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
        "scope": SYNTHETIC_APPROVAL_SCOPE,
        "synthetic_only": True,
        "production_evidence": False,
        "production_approval_emitted": False,
        "row_count": 48,
        "composite_key_unique": True,
        "panel_counts": dict(panel_counts),
        "ledger_sha256": computed_sha,
        "approval_id": approval.get("approval_id"),
        "review_only_no_scientific_production_approval": True,
    }


def production_approval_gate(rows: Sequence[Mapping[str, Any]], supplied_approval: Mapping[str, Any] | None = None) -> dict[str, Any]:
    keys = [(str(r.get("panel_id")), str(r.get("pair_id"))) for r in rows]
    if len(set(keys)) != len(keys):
        raise AuditError("production panel ledger has duplicate composite keys")
    for row in rows:
        if row.get("synthetic_only") is True or row.get("scope") == SYNTHETIC_APPROVAL_SCOPE:
            raise AuditError("synthetic row mixed into production evidence")
    # Production scientific approval is deliberately never granted by W3.
    if supplied_approval is not None:
        # Do not crash on rejected production approval; record BLOCKED with explicit rejection reason.
        supplied_status = "BLOCKED_UNSUPPORTED_PRODUCTION_APPROVAL_RECORD"
    else:
        supplied_status = "NO_PRODUCTION_APPROVAL_RECORD"
    return {
        "status": "BLOCKED",
        "production_approval_emitted": False,
        "scientific_approval_status": "BLOCKED",
        "supplied_approval_status": supplied_status,
        "row_count": len(rows),
        "composite_key_unique": True,
        "block_reasons": [
            "no authorized external scientific acceptance record for a real panel",
            "W3 independent recomputation is integrity evidence, not scientific approval",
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
            {"panel_id": "SYNTHETIC_PRODUCTION_CHECK", "pair_id": "M55_M01", "gate_pass": True}
        ]),
        "isolation_note": "Synthetic positive fixture is isolated and excluded from real M55/old48 evidence and gates.",
    }


SCHEMA_ID = "step11_stage2_5_6_w3_m55_independent_v1"
EVIDENCE_JSON_NAME = "step11_stage2_5_6_w3_m55_independent.json"
EVIDENCE_MD_NAME = "step11_stage2_5_6_w3_m55_independent.md"
POSITION_LEDGER_NAME = "step11_stage2_5_6_w3_m55_position_ledger.tsv"
PAIR_LEDGER_NAME = "step11_stage2_5_6_w3_m55_pair_ledger.tsv"
MANIFEST_NAME = "step11_stage2_5_6_w3_m55_manifest.json"
LOCAL_DETAIL_MANIFEST_NAME = "local_detail_manifest.json"
LOCAL_ROOT_HINT = "~/.betelgeuze/benchmarks/step11_stage2_5_6/w3"
PRODUCTION_SCOPE = "REAL_M55_INDEPENDENT_W3_NO_SCIENTIFIC_APPROVAL"
REPORT_STATUS = "INTEGRITY_VERIFIED_PRODUCTION_APPROVAL_BLOCKED"


def _tsv_bytes(rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(
        buf, fieldnames=list(columns), delimiter="\t", lineterminator="\n", extrasaction="ignore"
    )
    writer.writeheader()
    for row in rows:
        out = {}
        for key in columns:
            value = row.get(key, "")
            if isinstance(value, bool):
                out[key] = "True" if value else "False"
            elif value is None:
                out[key] = ""
            elif isinstance(value, float):
                out[key] = repr(value)
            else:
                out[key] = str(value)
        writer.writerow(out)
    return buf.getvalue().encode("utf-8")


def load_w2_tsv(path: str) -> list[dict[str, str]]:
    data = git_show_bytes(W2_SUBMISSION_COMMIT, path)
    expected = W2_SUBMISSION_FILES[path]
    actual = sha256_bytes(data)
    if actual != expected:
        raise AuditError(f"pinned W2 TSV hash mismatch {path}: {actual} != {expected}")
    reader = csv.DictReader(io.StringIO(data.decode("utf-8")), delimiter="\t")
    return list(reader)


def build_pair_ledger_rows(pair_results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pair in pair_results:
        rows.append({
            "panel_id": pair["panel_id"],
            "pair_id": pair["pair_id"],
            "query_pdb": pair["query_pdb"],
            "reference_pdb": pair["reference_pdb"],
            "query_chain": pair["query_chain"],
            "reference_chain": pair["reference_chain"],
            "query_target_ligand_ccd": pair["query_target_ligand_ccd"],
            "reference_target_ligand_ccd": pair["reference_target_ligand_ccd"],
            "query_sequence_id": pair["query_sequence_id"],
            "reference_sequence_id": pair["reference_sequence_id"],
            "query_sequence_length": pair["query_sequence_length"],
            "reference_sequence_length": pair["reference_sequence_length"],
            "expected_primary_call": pair["expected_primary_call"],
            "observed_call": pair["observed_call"],
            "observed_status": pair["observed_status"],
            "observed_primary_label": pair["observed_primary_label"],
            "gate_pass": bool(pair["gate_pass"]),
            "expected_call_matched": bool(pair["expected_call_matched"]),
            "site_combinations_total": pair["site_combinations_total"],
            "site_combinations_evaluated": pair["site_combinations_evaluated"],
            "selected_site_combination_count": pair["selected_site_combination_count"],
            "alignment_fident": pair["alignment_fident"],
            "alignment_original_rows": pair["alignment_original_rows"],
            "alignment_qualifying_rows": pair["alignment_qualifying_rows"],
            "alignment_extended_rows": pair["alignment_extended_rows"],
            "alignment_extended_matching_rows": pair["alignment_extended_matching_rows"],
            "recomputed_independently": True,
            "synthetic_only": False,
            "production_evidence": True,
            "scope": PRODUCTION_SCOPE,
        })
    return rows


def load_old_w3_preserved() -> dict[str, Any]:
    old_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w3/step11_stage2_5_5_w3_audit.json"
    if not old_path.is_file():
        raise AuditError(f"old Stage 2.5.5 W3 evidence missing: {old_path}")
    digest = sha256_file(old_path)
    if digest != OLD_W3_SHA:
        raise AuditError(f"old Stage 2.5.5 W3 evidence changed: {digest} != {OLD_W3_SHA}")
    old = read_json(old_path)
    inv = old.get("w3_invariants")
    guards = old.get("non_sealing_guards")
    if not isinstance(inv, Mapping) or not isinstance(guards, Mapping):
        raise AuditError("old W3 preserved invariants/guards missing")
    protocol_path = ROOT / FROZEN_PROTOCOL_V2_2_REL
    if not protocol_path.is_file() or sha256_file(protocol_path) != FROZEN_PROTOCOL_V2_2_SHA:
        raise AuditError("frozen Protocol v2.2 file missing or modified")
    old_raw = old.get("raw_provenance", {})
    if isinstance(old_raw, Mapping) and old_raw.get("w2_protocol_sha256") not in (None, FROZEN_PROTOCOL_V2_2_SHA):
        raise AuditError("old evidence protocol v2.2 digest changed")
    counts = inv.get("counts", {})
    if (
        int(inv.get("official_K_preserved", -1)) != 101
        or inv.get("four_hp7_unknown_preserved") is not True
        or int(counts.get("roster", -1)) != 293
        or int(counts.get("corrected_clear_198", -1)) != 198
        or int(counts.get("structural_pb_pass", -1)) != 82
        or int(counts.get("corrected_clear_and_pb_pass_37", -1)) != 37
    ):
        raise AuditError("old W3 invariant counts changed")
    return {
        "old_evidence_sha256": digest,
        "w3_invariants": inv,
        "non_sealing_guards": guards,
        "official_K_preserved": 101,
        "roster_293_preserved": True,
        "corrected_clear_198_preserved": True,
        "structural_pb_pass_82_preserved": True,
        "clear_and_pb_pass_37_preserved": True,
        "four_hp7_unknown_preserved": True,
        "protocol_v2_2": {
            "path": FROZEN_PROTOCOL_V2_2_REL,
            "sha256": FROZEN_PROTOCOL_V2_2_SHA,
            "preserved": True,
        },
    }


def sanitize_alignment_inputs(
    pre: Mapping[str, Any],
    records: Mapping[str, Mapping[str, Any]],
    local_dir: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    items: list[dict[str, Any]] = []
    local_files: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for pair in pre["panel_roster"]:
        pid = pair["pair_id"]
        rec = records[pid]
        pair_dir = local_dir / "alignments" / pid
        rel_orig = f"alignments/{pid}/original.tsv"
        rel_ext = f"alignments/{pid}/extended.tsv"
        orig_file = pair_dir / "original.tsv"
        ext_file = pair_dir / "extended.tsv"
        for fa in ("query.fasta", "target.fasta"):
            fpath = pair_dir / fa
            rel = f"alignments/{pid}/{fa}"
            if not fpath.is_file():
                raise AuditError(f"local alignment input missing: {fpath}")
            if rel in seen_paths:
                raise AuditError(f"duplicate local detail path {rel}")
            seen_paths.add(rel)
            local_files.append({"relative_path": rel, "bytes": fpath.stat().st_size, "sha256": sha256_file(fpath)})
        orig_present = orig_file.is_file()
        ext_present = ext_file.is_file()
        if orig_present:
            if sha256_file(orig_file) != rec["original_sha256"]:
                raise AuditError(f"local original.tsv hash mismatch for {pid}")
            local_files.append({"relative_path": rel_orig, "bytes": orig_file.stat().st_size, "sha256": rec["original_sha256"]})
        if ext_present:
            if sha256_file(ext_file) != rec["extended_sha256"]:
                raise AuditError(f"local extended.tsv hash mismatch for {pid}")
            local_files.append({"relative_path": rel_ext, "bytes": ext_file.stat().st_size, "sha256": rec["extended_sha256"]})
        items.append({
            "panel_id": pre["panel_id"],
            "pair_id": pid,
            "query_pdb": pair["query_pdb"],
            "reference_pdb": pair["reference_pdb"],
            "query_sequence_id": pair["query_sequence_id"],
            "reference_sequence_id": pair["reference_sequence_id"],
            "chosen_original": rec.get("chosen_original"),
            "chosen_extended": rec.get("chosen_extended"),
            "original_rows_count": int(rec.get("original_rows_count", 0)),
            "qualifying_count": int(rec.get("qualifying_count", 0)),
            "extended_rows_count": int(rec.get("extended_rows_count", 0)),
            "extended_matching_count": int(rec.get("extended_matching_count", 0)),
            "original_sha256": str(rec.get("original_sha256")),
            "extended_sha256": str(rec.get("extended_sha256")),
            "original_local_rel_path": rel_orig if orig_present else None,
            "extended_local_rel_path": rel_ext if ext_present else None,
        })
    local_files.sort(key=lambda entry: entry["relative_path"])
    return items, local_files


def _sanitize_raw_provenance(raw: Mapping[str, Any]) -> dict[str, Any]:
    cif = {
        pdb: {
            "filename": f"{pdb}.cif.gz",
            "sha256": meta["sha256"],
            "bytes": int(meta["bytes"]),
        }
        for pdb, meta in sorted(raw["raw_hashes"].items())
    }
    return {
        "panel_pdb_count": len(raw["pdb_ids"]),
        "panel_pdbs": list(raw["pdb_ids"]),
        "candidate_cif_files": cif,
        "candidate_cif_hashes_verified_against_pinned_prereg": True,
        "unique_panel_sequences": int(raw["unique_sequences"]),
        "panel_sequence_rows": raw["sequence_rows"],
        "raw_site_inventory_verified_against_pinned_prereg": True,
        "prior_reference_records": int(raw["prior_reference_records"]),
        "prior_reference_fasta_sha256": raw["prior_reference_sha256"],
        "prior_reference_fasta_basename": "strict_ref_targets.fasta",
        "prior_reference_exact_matches": raw["prior_reference_exact_matches"],
    }


def _markdown_report(report: Mapping[str, Any]) -> str:
    counts = report["counts"]
    pins = report["w2_pins"]
    inv = report["preserved_w3_invariants"]
    lines = [
        "# Stage 2.5.6 W3 — M55 Independent Recomputation (Integrity Verified, Scientific Approval Blocked)",
        "",
        f"- Status: `{report['status']}`",
        f"- Integrity: `{report['integrity_verification_status']}`",
        f"- Scientific approval: `{report['scientific_approval_status']}` (production approval emitted: `{report['production_approval_emitted']}`)",
        f"- Panel: `{report['panel_id']}` (M55 independent panel, reported separately from old 48-pair panel)",
        f"- Generated (UTC): `{report['generated_at_utc']}`",
        "",
        "## Pinned W2 contract",
        f"- W2 pre-registration commit: `{pins['w2_pre_registration_commit']}`",
        f"- W2 submission commit: `{pins['w2_submission_commit']}`",
        f"- W2 pre-registration SHA-256: `{pins['w2_pre_registration_sha256']}`",
        f"- W2 column comparison: {report['w2_column_agreement']['pair_rows_checked']} pair rows/{report['w2_column_agreement']['pair_fields_checked']} fields; "
        f"{report['w2_column_agreement']['position_rows_checked']} position rows/{report['w2_column_agreement']['position_fields_checked']} fields; max diff {report['w2_column_agreement']['max_abs_metric_diff']}",
        "",
        "## Independently recomputed M55 denominators",
        f"- Pairs: {counts['pairs']}; PDBs: {counts['pdb_count']}; unique unordered structure pairs: {counts['unique_unordered_structure_pairs']}",
        f"- Site combinations total: {counts['site_combinations_total']}; selected: {counts['selected_site_combinations']}",
        f"- Rule/gate pass: {counts['rule_or_gate_pass_count']}; expected-label match: {counts['expected_call_match_count']}",
        f"- Actual failures: {', '.join(counts['failure_ids'])}",
        f"- M05: {report['m55_invariants']['m05_supported_of_selected']} supported/selected; M06: {report['m55_invariants']['m06_supported_of_selected']} supported/selected",
        f"- Ambiguity controls: {', '.join(report['m55_invariants']['ambiguity_control_ids'])} reuse one 4LUF-4LUH structure pair with distinct target ligands {', '.join(report['m55_invariants']['ambiguity_control_target_ligands'])}; prior reference records: {report['m55_invariants']['prior_reference_records']}; exact matches: {len(report['m55_invariants']['prior_reference_exact_matches'])}; ambiguity controls do not replace the old panel's 0/2.",
        "",
        "## Separation from old panel and preserved invariants",
        f"- Old 48-pair panel: {report['old48_baseline']['combined_pass_pairs']}/{report['old48_baseline']['combined_total_pairs']} pass; old31 failures: {', '.join(report['old48_baseline']['old31_failure_ids'])}; prior17 failures: {', '.join(report['old48_baseline']['prior17_failure_ids'])}; old evidence SHA: `{report['old48_baseline']['sha256']}`",
        "- M55 pair ledger uses composite key `(panel_id, pair_id)` and position ledger uses `(panel_id, pair_id, pair_position_id)`; rows are never merged into the old 48-pair ledger.",
        f"- Preserved invariants: official K={inv['official_K_preserved']}, roster 293, corrected clear 198, structural/PB pass 82, clear+PB 37, 4HP7 UNKNOWN kept.",
        "- G4_STATUS=BLOCKED, G6_STATUS=BLOCKED, R4.1 entry/new criterion application unauthorized; sealing/training/inference/docking remain False.",
        "",
        "## Synthetic isolation and approval gate",
        f"- Synthetic positive fixture: `{report['synthetic_positive_gate']['positive_success_path']['status']}`; isolated: `{report['synthetic_fixture_isolated']}`; production evidence: `{report['synthetic_positive_gate']['production_evidence']}`",
        f"- Production/scientific approval: `{report['production_approval_gate']['status']}` ({'; '.join(report['production_approval_gate']['block_reasons'])})",
        "",
        "## Evidence files",
        f"- JSON: `{EVIDENCE_JSON_NAME}`",
        f"- Position ledger TSV (134 rows): `{POSITION_LEDGER_NAME}`; canonical SHA-256: `{report['ledger_sha256']}`",
        f"- Pair ledger TSV (17 rows): `{PAIR_LEDGER_NAME}`; canonical SHA-256: `{report['pair_ledger_sha256']}`",
        f"- Manifest: `{MANIFEST_NAME}`",
        f"- Local large-data root: `{LOCAL_ROOT_HINT}` (relative alignment files and local manifest; no absolute host paths in committed evidence).",
        "",
        "## Verification commands",
        "- `python3 benchmarks/docking_search_v2/step11_stage2_5_6_w3_m55_independent.py --check`",
        "- `python3 -m pytest -q tests/unit/test_step11_stage2_5_6_w3_m55_independent.py`",
        "",
        "## Integrity vs scientific acceptance",
        "Integrity verification success (independent raw recomputation, W2 column agreement, pinned provenance, manifest and tamper resistance) is deliberately separated from scientific approval. Scientific approval remains BLOCKED.",
        "",
    ]
    return "\n".join(lines)


def write_evidence_artifacts(
    evidence_dir: Path | None = None,
    local_dir: Path | None = None,
    *,
    run_fresh_alignments: bool = True,
) -> dict[str, Any]:
    edir = evidence_dir or EVIDENCE_DIR
    ldir = local_dir or LOCAL_DIR
    edir.mkdir(parents=True, exist_ok=True)
    ldir.mkdir(parents=True, exist_ok=True)
    pre, _blobs = load_pinned_w2()
    raw = derive_raw_inputs(pre)
    align_root = ldir / "alignments"
    if run_fresh_alignments or not align_root.is_dir():
        records = run_all_alignments(pre, raw, align_root)
    else:
        raise AuditError("committed evidence generation requires fresh deterministic MMseqs2 alignments")
    recomputed = evaluate_m55_from_inputs(pre, raw, records)
    w2_pairs = load_w2_tsv("benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pair_results.tsv")
    w2_positions = load_w2_tsv("benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/position_results.tsv")
    w2_agreement = verify_w2_column_agreement(pre, recomputed, w2_pairs, w2_positions)
    invariants = assert_m55_invariants(pre, raw, recomputed, w2_agreement)
    old_baseline = load_old_w3_baseline()
    preserved = load_old_w3_preserved()
    synthetic = verify_synthetic_positive_gate()
    ledger_rows = build_ledger_rows(recomputed)
    pair_ledger_rows = build_pair_ledger_rows(recomputed["pair_results"])
    if len(ledger_rows) != 134 or len(pair_ledger_rows) != 17:
        raise AuditError("unexpected ledger row counts")
    pos_keys = [(r["panel_id"], r["pair_id"], r["pair_position_id"]) for r in ledger_rows]
    pair_keys = [(r["panel_id"], r["pair_id"]) for r in pair_ledger_rows]
    if len(set(pos_keys)) != 134 or len(set(pair_keys)) != 17:
        raise AuditError("duplicate composite keys in generated ledger")
    production_gate = production_approval_gate(pair_ledger_rows)
    if production_gate["status"] != "BLOCKED" or production_gate["production_approval_emitted"] is not False:
        raise AuditError("production approval gate must remain BLOCKED")
    alignment_inputs, local_detail_files = sanitize_alignment_inputs(pre, records, ldir)
    local_manifest_payload = {
        "schema_id": f"{SCHEMA_ID}_local_detail_manifest",
        "panel_id": pre["panel_id"],
        "local_root_hint": LOCAL_ROOT_HINT,
        "files": local_detail_files,
    }
    local_manifest_path = ldir / LOCAL_DETAIL_MANIFEST_NAME
    write_json(local_manifest_path, local_manifest_payload)
    local_manifest_sha = sha256_file(local_manifest_path)
    full_detail_path = ldir / "full_m55_detail.json"
    write_json(full_detail_path, {
        "schema_id": f"{SCHEMA_ID}_local_full_detail",
        "panel_id": pre["panel_id"],
        "alignment_inputs": alignment_inputs,
        "m55_recomputed": recomputed,
        "w2_column_agreement": w2_agreement,
    })
    raw_prov = _sanitize_raw_provenance(raw)
    report: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": "2.5.6",
        "worker": "W3",
        "title": "M55 17-pair/21-PDB/134-combination independent recomputation and pinned W2 column audit",
        "status": REPORT_STATUS,
        "ready_for_central_review": True,
        "integrity_verification_status": "PASS_INDEPENDENT_RECOMPUTATION",
        "scientific_approval_status": "BLOCKED",
        "approval_status": "BLOCKED",
        "production_approval_emitted": False,
        "central_approval_received": False,
        "scope": PRODUCTION_SCOPE,
        "panel_id": pre["panel_id"],
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "w2_pins": {
            "w2_pre_registration_commit": W2_PRE_REG_COMMIT,
            "w2_submission_commit": W2_SUBMISSION_COMMIT,
            "w2_pre_registration_sha256": W2_PRE_REG_SHA,
            "w2_committed_blob_hashes": {
                "pre_registration.json": W2_PRE_REG_SHA,
                "pair_results.tsv": W2_SUBMISSION_FILES["benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pair_results.tsv"],
                "position_results.tsv": W2_SUBMISSION_FILES["benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/position_results.tsv"],
                "panel_summary.json": W2_SUBMISSION_FILES["benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/panel_summary.json"],
            },
        },
        "raw_provenance": raw_prov,
        "counts": recomputed["counts"],
        "m55_invariants": invariants,
        "w2_column_agreement": w2_agreement,
        "alignment_inputs": alignment_inputs,
        "m55_recomputed": {
            "panel_id": recomputed["panel_id"],
            "pair_results": recomputed["pair_results"],
            "position_rows": recomputed["position_rows"],
            "counts": recomputed["counts"],
        },
        "ledger_rows_count": len(ledger_rows),
        "ledger_columns": list(LEDGER_COLUMNS),
        "ledger_sha256": sha256_canonical(ledger_rows),
        "pair_ledger_rows_count": len(pair_ledger_rows),
        "pair_ledger_columns": list(PAIR_LEDGER_COLUMNS),
        "pair_ledger_sha256": sha256_canonical(pair_ledger_rows),
        "old48_baseline": old_baseline,
        "old_48_preserved_separately": True,
        "old_48_modified": False,
        "preserved_w3_invariants": preserved,
        "non_sealing_guards": preserved["non_sealing_guards"],
        "synthetic_positive_gate": synthetic,
        "synthetic_fixture_isolated": True,
        "production_dataset_contains_synthetic_rows": False,
        "production_approval_gate": production_gate,
        "local_detail_manifest_relative_path": LOCAL_DETAIL_MANIFEST_NAME,
        "local_detail_manifest_sha256": local_manifest_sha,
        "local_detail_files_count": len(local_detail_files),
        "local_detail_files": local_detail_files,
        "local_root_hint": LOCAL_ROOT_HINT,
    }
    # Write deterministic committed files.
    report_path = edir / EVIDENCE_JSON_NAME
    md_path = edir / EVIDENCE_MD_NAME
    pos_path = edir / POSITION_LEDGER_NAME
    pair_path = edir / PAIR_LEDGER_NAME
    manifest_path = edir / MANIFEST_NAME
    write_json(report_path, report)
    write_tsv(pos_path, ledger_rows, LEDGER_COLUMNS)
    write_tsv(pair_path, pair_ledger_rows, PAIR_LEDGER_COLUMNS)
    md_path.write_text(_markdown_report(report), encoding="utf-8")
    # Verify TSV bytes are canonical and deterministic.
    if pos_path.read_bytes() != _tsv_bytes(ledger_rows, LEDGER_COLUMNS):
        raise AuditError("position ledger TSV bytes not canonical")
    if pair_path.read_bytes() != _tsv_bytes(pair_ledger_rows, PAIR_LEDGER_COLUMNS):
        raise AuditError("pair ledger TSV bytes not canonical")
    committed_names = [EVIDENCE_JSON_NAME, EVIDENCE_MD_NAME, POSITION_LEDGER_NAME, PAIR_LEDGER_NAME]
    manifest_payload = {
        "schema_id": f"{SCHEMA_ID}_manifest",
        "stage": "2.5.6",
        "worker": "W3",
        "status": REPORT_STATUS,
        "panel_id": pre["panel_id"],
        "scope": PRODUCTION_SCOPE,
        "w2_pins": report["w2_pins"],
        "local_root_hint": LOCAL_ROOT_HINT,
        "local_detail_manifest_relative_path": LOCAL_DETAIL_MANIFEST_NAME,
        "local_detail_manifest_sha256": local_manifest_sha,
        "files": {
            name: {
                "bytes": (edir / name).stat().st_size,
                "sha256": sha256_file(edir / name),
            }
            for name in committed_names
        },
        "note": "Committed manifest hashes all four W3 evidence files; independent verifier recomputes raw data and W2 column agreement and fails closed on any mutation.",
    }
    write_json(manifest_path, manifest_payload)
    written_files = {name: {"path": name, "sha256": sha256_file(edir / name), "bytes": (edir / name).stat().st_size} for name in committed_names + [MANIFEST_NAME]}
    return {
        "evidence_dir_relative": str(edir.relative_to(ROOT)) if edir.is_relative_to(ROOT) else edir.name,
        "local_root_hint": LOCAL_ROOT_HINT,
        "files": written_files,
        "status": REPORT_STATUS,
        "counts": recomputed["counts"],
        "w2_column_agreement": w2_agreement,
        "report": report,
    }


def _safe_relative_path(rel: Any, label: str) -> str:
    if not isinstance(rel, str) or not rel.strip():
        raise AuditError(f"{label}: empty/non-string relative path")
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        raise AuditError(f"{label}: path escape/absolute path rejected: {rel}")
    return p.as_posix()


def _verify_committed_manifest(edir: Path) -> tuple[dict[str, Any], dict[str, str]]:
    manifest_path = edir / MANIFEST_NAME
    if not manifest_path.is_file():
        raise AuditError(f"committed manifest missing: {MANIFEST_NAME}")
    manifest = read_json(manifest_path)
    if manifest.get("schema_id") != f"{SCHEMA_ID}_manifest" or manifest.get("stage") != "2.5.6" or manifest.get("worker") != "W3":
        raise AuditError("committed manifest schema/stage/worker mismatch")
    files = manifest.get("files")
    if not isinstance(files, Mapping):
        raise AuditError("committed manifest files mapping missing")
    required = {EVIDENCE_JSON_NAME, EVIDENCE_MD_NAME, POSITION_LEDGER_NAME, PAIR_LEDGER_NAME}
    if set(files) != required:
        raise AuditError(f"committed manifest file set mismatch: {sorted(files)}")
    hashes: dict[str, str] = {}
    for name in sorted(required):
        fpath = edir / name
        if not fpath.is_file():
            raise AuditError(f"manifest-listed committed file missing: {name}")
        meta = files[name]
        if not isinstance(meta, Mapping):
            raise AuditError(f"manifest metadata invalid for {name}")
        actual_sha = sha256_file(fpath)
        actual_bytes = fpath.stat().st_size
        if actual_sha != meta.get("sha256") or actual_bytes != int(meta.get("bytes", -1)):
            raise AuditError(f"committed file hash/bytes mismatch: {name}")
        hashes[name] = actual_sha
        raw_text = fpath.read_bytes().decode("utf-8")
        for forbidden in ("/home/", "/Users/", "/tmp/"):
            if forbidden in raw_text:
                raise AuditError(f"committed file {name} embeds absolute host path prefix {forbidden}")
    return manifest, hashes


def _verify_ledger_structure(edir: Path, pre: Mapping[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Always-on structural verification of committed M55 ledgers.

    This runs even when raw CIF/MMseqs recomputation is skipped: it rejects
    missing rows, duplicated composite keys, mixed/old panel IDs, and any
    synthetic-only row inside production evidence.
    """
    for name, expected_header, label in (
        (POSITION_LEDGER_NAME, LEDGER_COLUMNS, "position"),
        (PAIR_LEDGER_NAME, PAIR_LEDGER_COLUMNS, "pair"),
    ):
        fpath = edir / name
        if not fpath.is_file():
            raise AuditError(f"required {label} ledger missing: {name}")
        lines = fpath.read_text(encoding="utf-8").splitlines()
        if not lines or lines[0].split("\t") != list(expected_header):
            raise AuditError(f"{label} ledger header mismatch")
    parsed_pos = read_tsv(edir / POSITION_LEDGER_NAME)
    parsed_pair = read_tsv(edir / PAIR_LEDGER_NAME)
    expected_pair_ids = {str(p["pair_id"]) for p in pre["panel_roster"]}
    expected_pos_count = sum(
        int(p["query_site_count"]) * int(p["reference_site_count"])
        for p in pre["panel_roster"]
    )
    if len(expected_pair_ids) != 17 or expected_pos_count != 134:
        raise AuditError("pinned M55 preregistration roster denominators changed")
    if len(parsed_pair) != 17:
        raise AuditError(f"pair ledger row count mismatch: {len(parsed_pair)} != 17")
    if len(parsed_pos) != 134:
        raise AuditError(f"position ledger row count mismatch: {len(parsed_pos)} != 134")
    old_panel_ids = {str(x) for x in pre.get("old_panel_ids", [])} or {
        "stage2_5_old13", "stage2_5_1_new9", "stage2_5_2_fresh9",
        "stage2_5_4_w2_independent_multiposition_v1",
    }
    pair_keys: set[tuple[str, str]] = set()
    for row in parsed_pair:
        if row.get("panel_id") != pre["panel_id"] or row.get("pair_id") not in expected_pair_ids:
            raise AuditError("missing/mixed/unknown pair ledger composite key")
        if row.get("panel_id") in old_panel_ids:
            raise AuditError("old panel row mixed into M55 pair ledger")
        if row.get("synthetic_only", "False") not in ("False", "") or row.get("production_evidence", "True") not in ("True", ""):
            raise AuditError("synthetic row mixed into production pair ledger")
        if row.get("scope", PRODUCTION_SCOPE) != PRODUCTION_SCOPE:
            raise AuditError("pair ledger scope is not production")
        pair_keys.add((row["panel_id"], row["pair_id"]))
    if pair_keys != {(pre["panel_id"], pid) for pid in expected_pair_ids}:
        raise AuditError("pair ledger pair_id set differs from pinned M55 roster")
    pos_keys: set[tuple[str, str, str]] = set()
    per_pair_counts: dict[str, int] = {}
    for row in parsed_pos:
        pid = str(row.get("pair_id"))
        if row.get("panel_id") != pre["panel_id"] or pid not in expected_pair_ids:
            raise AuditError("missing/mixed/unknown position ledger composite key")
        if row.get("panel_id") in old_panel_ids:
            raise AuditError("old panel row mixed into M55 position ledger")
        if row.get("synthetic_only", "False") not in ("False", "") or row.get("production_evidence", "True") not in ("True", ""):
            raise AuditError("synthetic row mixed into production position ledger")
        if row.get("scope", PRODUCTION_SCOPE) != PRODUCTION_SCOPE:
            raise AuditError("position ledger scope is not production")
        ppid = str(row.get("pair_position_id", ""))
        if not ppid.startswith(f"{pid}:") or not ppid:
            raise AuditError("position ledger composite pair_position_id malformed/mixed")
        key = (row["panel_id"], pid, ppid)
        if key in pos_keys:
            raise AuditError("duplicate composite key in position ledger")
        pos_keys.add(key)
        per_pair_counts[pid] = per_pair_counts.get(pid, 0) + 1
    if set(per_pair_counts) != expected_pair_ids:
        raise AuditError("position ledger missing pair_id rows")
    for roster_pair in pre["panel_roster"]:
        pid = str(roster_pair["pair_id"])
        expected_n = int(roster_pair["query_site_count"]) * int(roster_pair["reference_site_count"])
        if per_pair_counts.get(pid) != expected_n:
            raise AuditError(f"position ledger row count for {pid} mismatch: {per_pair_counts.get(pid)} != {expected_n}")
    return parsed_pos, parsed_pair


def _validate_alignment_input_item(
    item: Mapping[str, Any],
    pair: Mapping[str, Any],
    pre: Mapping[str, Any],
) -> dict[str, Any]:
    pid = pair["pair_id"]
    if item.get("panel_id") != pre["panel_id"] or item.get("pair_id") != pid:
        raise AuditError(f"alignment input composite key mismatch for {pid}")
    for key in ("query_pdb", "reference_pdb", "query_sequence_id", "reference_sequence_id"):
        if item.get(key) != pair.get(key):
            raise AuditError(f"alignment input prereg mismatch {pid} {key}")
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
    qseq = raw["seq_by_pdb_chain"][(pair["query_pdb"], pair["query_chain"])]
    rseq = raw["seq_by_pdb_chain"][(pair["reference_pdb"], pair["reference_chain"])]
    ext = record.get("chosen_extended")
    if ext is None:
        if record.get("chosen_original") is not None:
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
    if str(item.get("query_sequence_id")) != _expected_sequence_id(pair, "query"):
        raise AuditError(f"alignment query sequence id mismatch for {pid}")
    if str(item.get("reference_sequence_id")) != _expected_sequence_id(pair, "reference"):
        raise AuditError(f"alignment target sequence id mismatch for {pid}")


def _expected_sequence_id(pair: Mapping[str, Any], side: str) -> str:
    return str(pair[f"{side}_sequence_id"])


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
    edir = evidence_dir or EVIDENCE_DIR
    ldir = local_dir or LOCAL_DIR
    manifest, file_hashes = _verify_committed_manifest(edir)
    report = read_json(edir / EVIDENCE_JSON_NAME)
    if report.get("schema_id") != SCHEMA_ID or report.get("stage") != "2.5.6" or report.get("worker") != "W3":
        raise AuditError("report schema/stage/worker mismatch")
    if report.get("status") != REPORT_STATUS:
        raise AuditError(f"unexpected report status: {report.get('status')}")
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
    for forbidden_key in ("production_approval", "approval_record", "central_approval_record", "approved_ledger"):
        if report.get(forbidden_key) not in (None, {}):
            raise AuditError(f"forged approval payload present: {forbidden_key}")
    # Recursively reject any truthy approval marker anywhere in the report.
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
                if low in {"production_approval", "approval_record"} and val not in (None, {}, []):
                    raise AuditError(f"forged approval record at {path}.{key}")
                _scan_no_forged_approval(val, f"{path}.{key}")
        elif isinstance(node, list):
            for i, val in enumerate(node):
                _scan_no_forged_approval(val, f"{path}[{i}]")

    _scan_no_forged_approval(report)
    pins = report.get("w2_pins", {})
    if pins.get("w2_pre_registration_commit") != W2_PRE_REG_COMMIT:
        raise AuditError("W2 pre-registration commit pin mismatch in report")
    if pins.get("w2_submission_commit") != W2_SUBMISSION_COMMIT:
        raise AuditError("W2 submission commit pin mismatch in report")
    if pins.get("w2_pre_registration_sha256") != W2_PRE_REG_SHA:
        raise AuditError("W2 pre-registration SHA pin mismatch in report")
    if manifest.get("panel_id") != report.get("panel_id"):
        raise AuditError("manifest/report panel_id mismatch")
    if manifest.get("scope") != PRODUCTION_SCOPE or report.get("scope") != PRODUCTION_SCOPE:
        raise AuditError("production scope mismatch")
    if manifest.get("w2_pins") != pins:
        raise AuditError("manifest/report W2 pins mismatch")
    pre, _blobs = load_pinned_w2()
    if report.get("panel_id") != pre["panel_id"]:
        raise AuditError("panel_id mismatch vs pinned preregistration")
    parsed_pos_structural, parsed_pair_structural = _verify_ledger_structure(edir, pre)
    # Production gate and isolated synthetic-positive gate are always rechecked.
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
    # Local detail manifest/file checks (fail closed if present but altered).
    local_files = report.get("local_detail_files")
    if not isinstance(local_files, list) or not local_files:
        raise AuditError("local_detail_files missing from committed report")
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
        fpath = ldir / rel
        if fpath.is_file():
            if fpath.stat().st_size != int(entry.get("bytes", -1)) or sha256_file(fpath) != entry.get("sha256"):
                raise AuditError(f"local detail file bytes/hash mismatch: {rel}")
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
    # Verify alignment inputs logically and against local files if present.
    alignment_items = report.get("alignment_inputs")
    if not isinstance(alignment_items, list) or len(alignment_items) != 17:
        raise AuditError("alignment_inputs must contain 17 items")
    items_by_pair = {str(x.get("pair_id")): x for x in alignment_items if isinstance(x, Mapping)}
    if len(items_by_pair) != 17:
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
        raw = derive_raw_inputs(pre)
        for pair in pre["panel_roster"]:
            pid = pair["pair_id"]
            _verify_alignment_against_raw_sequences(pair, raw, items_by_pair[pid], records[pid])
        sanitized_raw = _sanitize_raw_provenance(raw)
        if canonical_json_bytes(raw_report) != canonical_json_bytes(sanitized_raw):
            raise AuditError("committed raw provenance differs from independent raw recomputation")
        recomputed = evaluate_m55_from_inputs(pre, raw, records)
        w2_pairs = load_w2_tsv("benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pair_results.tsv")
        w2_positions = load_w2_tsv("benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/position_results.tsv")
        w2_agreement = verify_w2_column_agreement(pre, recomputed, w2_pairs, w2_positions)
        if canonical_json_bytes(report.get("w2_column_agreement")) != canonical_json_bytes(w2_agreement):
            raise AuditError("committed W2 column agreement differs from independent recomputation")
        invariants = assert_m55_invariants(pre, raw, recomputed, w2_agreement)
        if canonical_json_bytes(report.get("m55_invariants")) != canonical_json_bytes(invariants):
            raise AuditError("committed M55 invariants summary differs from independent recomputation")
        reported_recomputed = report.get("m55_recomputed")
        if canonical_json_bytes(reported_recomputed) != canonical_json_bytes(recomputed):
            raise AuditError("committed m55_recomputed differs from independent raw recomputation")
        if canonical_json_bytes(report.get("counts")) != canonical_json_bytes(recomputed["counts"]):
            raise AuditError("committed counts differ from independent recomputation")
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
        if int(report.get("ledger_rows_count", -1)) != len(ledger_rows) or len(ledger_rows) != 134:
            raise AuditError("position ledger row count mismatch")
        if int(report.get("pair_ledger_rows_count", -1)) != len(pair_ledger_rows) or len(pair_ledger_rows) != 17:
            raise AuditError("pair ledger row count mismatch")
    # Old evidence and preserved invariants are always checked.
    old_baseline = load_old_w3_baseline()
    if canonical_json_bytes(report.get("old48_baseline")) != canonical_json_bytes(old_baseline):
        raise AuditError("old 48-pair baseline payload tampered")
    preserved = load_old_w3_preserved()
    report_preserved = report.get("preserved_w3_invariants")
    if canonical_json_bytes(report_preserved) != canonical_json_bytes(preserved):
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
    # Committed MD must match expected report markdown exactly.
    md_expected = _markdown_report(report)
    if (edir / EVIDENCE_MD_NAME).read_text(encoding="utf-8") != md_expected:
        raise AuditError("committed markdown differs from report-derived markdown")
    local_detail_status = (
        "verified_all" if checked_present == len(local_files) and not absent
        else ("verified_present_subset" if checked_present else "skipped_ci_absent")
    )
    return {
        "verified": True,
        "evidence_dir_relative": str(edir.relative_to(ROOT)) if edir.is_relative_to(ROOT) else edir.name,
        "evidence_file_sha256": file_hashes[EVIDENCE_JSON_NAME],
        "manifest_file_sha256": sha256_file(edir / MANIFEST_NAME),
        "committed_file_hashes": file_hashes,
        "raw_recomputation_verified": bool(check_raw),
        "w2_pinned_commit_verified": True,
        "w2_column_agreement": w2_agreement,
        "m55_invariants_verified": True,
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
    parser = argparse.ArgumentParser(description="Stage 2.5.6 W3 independent M55 audit / evidence verifier")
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


if __name__ == "__main__":
    raise SystemExit(main())
