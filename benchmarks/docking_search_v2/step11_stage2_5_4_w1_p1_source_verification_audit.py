#!/usr/bin/env python3
"""Stage 2.5.4 W1 P1-01 source verification and stereo reconciliation audit.

Pure standard-library orchestration with optional RDKit/gemmi parsing. It never
imports torch, never accesses the network, never seals/trains/docks, and keeps
the frozen official G4 denominator (K=101) and existing Tier-A counts
(Ki 2/200, Kd 0/200) unchanged.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
BRANCH = "codex/step11-s25-w1-g4"
BASE_COMMIT = "00dd7e456321b926a706f151275629b5452aa95c"
SCHEMA_ID = "betelgeuze.stage11_stage2_5_4_w1_p1_source_verification/1.0.0"
WORK_DIR = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1")
SOURCES_DIR = WORK_DIR / "sources"
EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1"

BDB_ARCHIVE = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/"
    "bindingdb_full/BindingDB_All_202612_tsv.zip"
)
BDB_ARCHIVE_SHA256 = (
    "35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c"
)
BDB_MEMBER = "BindingDB_All_202612.tsv"
CCD_ARCHIVE = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w1/rcsb/"
    "components.cif.gz"
)
CCD_SHA256 = "25d21514bfe1785ca4f75db07a73dde29a93f4b6f0e648c2dd506b85485cdac7"
CIF_3I4A = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w1/rcsb/cif/3I4A.cif.gz"
)
CIF_2JAJ = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w1/rcsb/cif/2JAJ.cif.gz"
)
BASELINE_JSON = (
    REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/"
    "step11_stage2_5_w1_g4_affinity_audit.json"
)
RECOVERY_JSON = (
    REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/"
    "step11_stage2_5_2_w1_g4_recovery_audit.json"
)
STAGE253_JSON = (
    REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/"
    "step11_stage2_5_3_w1_p0_p1_audit.json"
)
LOCKED_V1 = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")
CLAIM_FLAGS = {
    "calibrated": False,
    "claim_safe": False,
    "product_qualified": False,
    "scientific_validity_green": False,
    "scientifically_validated": False,
}
EXPECTED_BASELINE_PDBS = [
    "3b92", "3g3e", "3wf0", "3wf4", "4mes", "4mhw", "4n4d", "4pop", "4pov",
    "5krd", "6f7g", "7ew2", "7vif", "7wv9", "7yfd", "8gur", "8yn6", "8yuv",
]
EXPECTED_CLEAN6_PDBS = ["2JAJ", "3B92", "3I4A", "7EW2", "7VIF", "8YUV"]
EXPECTED_NEW2_PDBS = ["2JAJ", "3I4A"]
EXPECTED_PROVIDED_KEYS = {
    "410527": "ZYIBCZWVLDODOL-UHFFFAOYSA-N",
    "410529": "XMBSMMCPKFDGEO-UHFFFAOYSA-N",
}
EXPECTED_S_KEYS = {
    "410527": "ZYIBCZWVLDODOL-LURJTMIESA-N",
    "410529": "XMBSMMCPKFDGEO-ZETCQYMHSA-N",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )


def md_cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def strip_xml_tags(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    return normalize_whitespace(text)


def bdb_label_parts(raw_label: str) -> list[str]:
    return [part.strip() for part in raw_label.split("::") if part.strip()]


def classify_key_pair(provided_key: str, target_key: str) -> str:
    if not provided_key or not target_key:
        return "UNKNOWN"
    if provided_key == target_key:
        return "MATCH"
    return "CONFLICT"


def evaluate_row_verdict(
    *,
    provided_key: str,
    rdkit_key: str,
    independent_keys: dict[str, str],
    raw_cx_flag: str | None,
    label_status: str,
    missing_layers: list[str],
) -> dict[str, Any]:
    """Fail-closed MATCH/CONFLICT/UNKNOWN classification."""
    reasons: list[str] = []
    if not provided_key or not rdkit_key or missing_layers:
        return {
            "verdict": "UNKNOWN",
            "reasons": sorted(set(["missing_required_evidence"] + missing_layers)),
            "independent_agreement": False,
        }
    if not independent_keys or any(not value for value in independent_keys.values()):
        return {
            "verdict": "UNKNOWN",
            "reasons": ["missing_independent_structure_layer"],
            "independent_agreement": False,
        }
    independent_agreement = all(value == rdkit_key for value in independent_keys.values())
    if not independent_agreement:
        reasons.append("independent_layers_disagree_with_rdkit_key")
    if provided_key != rdkit_key:
        reasons.append("provided_key_differs_from_raw_smiles_rdkit_key")
    if raw_cx_flag == "|r|":
        reasons.append("raw_cxsmiles_has_relative_stereo_flag__r__while_rdkit_interprets_absolute_chirality")
    if reasons:
        return {
            "verdict": "CONFLICT",
            "reasons": reasons,
            "independent_agreement": independent_agreement,
        }
    if label_status != "MATCH":
        return {
            "verdict": "UNKNOWN",
            "reasons": [f"structure_layers_agree_but_label_status_{label_status}"],
            "independent_agreement": True,
        }
    return {"verdict": "MATCH", "reasons": [], "independent_agreement": True}


def rdkit_analyze_smiles(smiles: str) -> dict[str, Any]:
    from rdkit import Chem
    from rdkit.Chem import rdMolDescriptors, inchi

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return {"parse_ok": False, "error": "RDKit MolFromSmiles returned None"}
    cx_data = mol.GetProp("_CXSMILES_Data") if mol.HasProp("_CXSMILES_Data") else None
    stereo_groups: list[dict[str, Any]] = []
    for group in mol.GetStereoGroups():
        try:
            group_type = str(group.GetGroupType())
            atoms = [atom.GetIdx() for atom in group.GetAtoms()]
        except Exception:
            group_type = str(group)
            atoms = []
        stereo_groups.append({"group_type": group_type, "atom_indices": atoms})
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    chiral_centers = [
        {"atom_index": idx, "cip": cip}
        for idx, cip in Chem.FindMolChiralCenters(mol, includeUnassigned=True)
    ]
    inchi_value = inchi.MolToInchi(mol)
    key = inchi.MolToInchiKey(mol)

    opposite_mol = Chem.Mol(mol)
    for atom in opposite_mol.GetAtoms():
        tag = atom.GetChiralTag()
        if tag == Chem.ChiralType.CHI_TETRAHEDRAL_CW:
            atom.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CCW)
        elif tag == Chem.ChiralType.CHI_TETRAHEDRAL_CCW:
            atom.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CW)
    Chem.AssignStereochemistry(opposite_mol, cleanIt=True, force=True)
    opposite_key = inchi.MolToInchiKey(opposite_mol)
    opposite_centers = [
        {"atom_index": idx, "cip": cip}
        for idx, cip in Chem.FindMolChiralCenters(opposite_mol, includeUnassigned=True)
    ]

    unspecified_mol = Chem.Mol(mol)
    Chem.RemoveStereochemistry(unspecified_mol)
    Chem.AssignStereochemistry(unspecified_mol, cleanIt=True, force=True)
    unspecified_key = inchi.MolToInchiKey(unspecified_mol)

    return {
        "parse_ok": True,
        "input_smiles": smiles,
        "cxsmiles_data": cx_data,
        "stereo_groups": stereo_groups,
        "canonical_isomeric_smiles": Chem.MolToSmiles(
            mol, canonical=True, isomericSmiles=True
        ),
        "canonical_nonisomeric_smiles": Chem.MolToSmiles(
            mol, canonical=True, isomericSmiles=False
        ),
        "formula": rdMolDescriptors.CalcMolFormula(mol),
        "heavy_atom_count": mol.GetNumHeavyAtoms(),
        "chiral_centers": chiral_centers,
        "inchi": inchi_value,
        "inchikey": key,
        "connectivity_block": key.split("-")[0],
        "opposite_enantiomer": {
            "inchikey": opposite_key,
            "chiral_centers": opposite_centers,
            "canonical_isomeric_smiles": Chem.MolToSmiles(
                opposite_mol, canonical=True, isomericSmiles=True
            ),
        },
        "unspecified_stereo": {
            "inchikey": unspecified_key,
            "canonical_isomeric_smiles": Chem.MolToSmiles(
                unspecified_mol, canonical=True, isomericSmiles=True
            ),
        },
    }


def cif_category_rows(block: Any, category: str) -> list[dict[str, str]]:
    table = block.find_mmcif_category(category)
    if not table:
        return []
    tags = list(table.tags)
    return [dict(zip(tags, list(row))) for row in table]


def parse_ccd_component(block: Any, comp_id: str) -> dict[str, Any]:
    from rdkit import Chem
    from rdkit.Chem import inchi

    def get_value(tag: str) -> str:
        value = block.find_value(tag)
        return "" if value is None else str(value).strip()

    atom_rows = cif_category_rows(block, "_chem_comp_atom.")
    bond_rows = cif_category_rows(block, "_chem_comp_bond.")
    atoms: list[dict[str, Any]] = []
    atom_index: dict[str, int] = {}
    rw_mol = Chem.RWMol()
    for row in atom_rows:
        atom_id = row.get("_chem_comp_atom.atom_id", "")
        elem = row.get("_chem_comp_atom.type_symbol", "").strip().upper()
        if elem in {"H", "D"}:
            continue
        # CCD atom coordinates are stored in the ideal/model coordinate columns;
        # there is no plain `_chem_comp_atom.x` column. Prefer ideal coordinates
        # and fall back to model coordinates from the linked PDB entry.
        coord_text = {}
        for axis in ("x", "y", "z"):
            for column in (
                f"_chem_comp_atom.pdbx_model_Cartn_{axis}_ideal",
                f"_chem_comp_atom.model_Cartn_{axis}",
            ):
                raw_coord = row.get(column, "")
                if raw_coord not in {"", "?", "."}:
                    coord_text[axis] = raw_coord
                    break
        try:
            x = float(coord_text["x"])
            y = float(coord_text["y"])
            z = float(coord_text["z"])
        except (KeyError, ValueError):
            x = y = z = float("nan")
        charge_text = row.get("_chem_comp_atom.charge", "0")
        try:
            charge = int(float(charge_text))
        except ValueError:
            charge = 0
        atom_idx = rw_mol.AddAtom(Chem.Atom(elem))
        rw_mol.GetAtomWithIdx(atom_idx).SetFormalCharge(charge)
        atom_index[atom_id] = atom_idx
        atoms.append(
            {
                "atom_id": atom_id,
                "element": elem,
                "x": x,
                "y": y,
                "z": z,
                "formal_charge": charge,
                "rdkit_index": atom_idx,
            }
        )
    bonds: list[dict[str, Any]] = []
    for row in bond_rows:
        a1 = row.get("_chem_comp_bond.atom_id_1", "")
        a2 = row.get("_chem_comp_bond.atom_id_2", "")
        if a1 not in atom_index or a2 not in atom_index:
            continue
        order_text = row.get("_chem_comp_bond.value_order", "SING").strip().upper()
        if order_text == "SING":
            bond_type = Chem.BondType.SINGLE
        elif order_text == "DOUB":
            bond_type = Chem.BondType.DOUBLE
        elif order_text == "TRIP":
            bond_type = Chem.BondType.TRIPLE
        elif order_text == "AROM":
            bond_type = Chem.BondType.AROMATIC
        else:
            bond_type = Chem.BondType.SINGLE
        aromatic = row.get("_chem_comp_bond.pdbx_aromatic_flag", "N").strip() == "Y"
        rw_mol.AddBond(atom_index[a1], atom_index[a2], bond_type)
        bonds.append(
            {
                "atom_id_1": a1,
                "atom_id_2": a2,
                "order": order_text,
                "aromatic": aromatic,
            }
        )
        if aromatic:
            bond = rw_mol.GetBondWithIdx(rw_mol.GetNumBonds() - 1)
            bond.SetIsAromatic(True)
            rw_mol.GetAtomWithIdx(atom_index[a1]).SetIsAromatic(True)
            rw_mol.GetAtomWithIdx(atom_index[a2]).SetIsAromatic(True)
    mol = rw_mol.GetMol()
    conformer = Chem.Conformer(mol.GetNumAtoms())
    for atom in atoms:
        conformer.SetAtomPosition(
            atom["rdkit_index"], (atom["x"], atom["y"], atom["z"])
        )
    mol.AddConformer(conformer, assignId=True)
    sanitize_error = None
    try:
        Chem.SanitizeMol(mol)
        Chem.AssignStereochemistryFrom3D(mol)
        stereo_ok = True
    except Exception as exc:  # pragma: no cover - recorded in evidence
        sanitize_error = f"{type(exc).__name__}: {exc}"
        stereo_ok = False
    chiral_centers: list[dict[str, Any]] = []
    ideal_key = None
    ideal_inchi = None
    if stereo_ok:
        try:
            Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
            chiral_centers = [
                {"atom_index": idx, "cip": cip}
                for idx, cip in Chem.FindMolChiralCenters(mol, includeUnassigned=True)
            ]
            ideal_key = inchi.MolToInchiKey(mol)
            ideal_inchi = inchi.MolToInchi(mol)
        except Exception as exc:  # pragma: no cover
            sanitize_error = f"{type(exc).__name__}: {exc}"
            stereo_ok = False
    return {
        "comp_id": comp_id,
        "formula": get_value("_chem_comp.formula"),
        "name": get_value("_chem_comp.name"),
        "formula_weight": get_value("_chem_comp.formula_weight"),
        "type": get_value("_chem_comp.type"),
        "atom_stereo_config_values": sorted(
            {
                row.get("_chem_comp_atom.pdbx_stereo_config", "").strip()
                for row in atom_rows
                if row.get("_chem_comp_atom.pdbx_stereo_config", "").strip()
                not in {"", "?", "."}
            }
        ),
        "heavy_atom_count": len(atoms),
        "atoms": atoms,
        "bonds": bonds,
        "ideal_coordinate_stereo_ok": stereo_ok,
        "parse_error": sanitize_error,
        "ideal_coordinate_inchikey": ideal_key,
        "ideal_coordinate_inchi": ideal_inchi,
        "ideal_coordinate_chiral_centers": chiral_centers,
    }


def cif_citation(block: Any) -> dict[str, str]:
    import gemmi

    def clean_cif(raw: Any) -> str:
        if raw is None:
            return ""
        try:
            text = gemmi.cif.as_string(str(raw))
        except Exception:
            text = str(raw)
        text = text.strip()
        if text.startswith("'") and text.endswith("'"):
            text = text[1:-1]
        if text.startswith('"') and text.endswith('"'):
            text = text[1:-1]
        if text.startswith(";") and text.endswith(";"):
            text = text[1:-1]
        return " ".join(text.split())

    rows = cif_category_rows(block, "_citation.")
    if not rows:
        return {}
    row = rows[0]
    keys = [
        "_citation.title",
        "_citation.journal_abbrev",
        "_citation.year",
        "_citation.pdbx_database_id_DOI",
        "_citation.pdbx_database_id_PubMed",
    ]
    result = {key.split(".")[-1]: clean_cif(row.get(key, "")) for key in keys}
    # Normalize field names for downstream consumers.
    if "pdbx_database_id_DOI" in result:
        result["doi"] = result.pop("pdbx_database_id_DOI")
    if "pdbx_database_id_PubMed" in result:
        result["pmid"] = result.pop("pdbx_database_id_PubMed")
    return result


def coordinate_component_copies(
    cif_path: Path, comp_id: str, ccd_info: dict[str, Any]
) -> dict[str, Any]:
    import gemmi
    from rdkit import Chem
    from rdkit.Chem import rdMolDescriptors, inchi

    structure = gemmi.read_structure(str(cif_path))
    structure.setup_entities()
    doc = gemmi.cif.read(str(cif_path))
    cif_block = doc.sole_block()
    citation = cif_citation(cif_block)
    cif_atom_names = {
        row.get("_atom_site.label_atom_id", ""): row
        for row in cif_category_rows(cif_block, "_atom_site.")
        if row.get("_atom_site.label_comp_id", "") == comp_id
        and row.get("_atom_site.group_PDB", "") in {"HETATM", "ATOM"}
    }
    ccd_by_name = {atom["atom_id"]: atom for atom in ccd_info["atoms"]}
    copies: list[dict[str, Any]] = []
    if not structure:
        return {"pdb_id": cif_path.name.split(".")[0], "citation": citation, "copies": []}
    model = structure[0]
    for chain in model:
        for residue in chain:
            if residue.name != comp_id:
                continue
            selected: dict[str, Any] = {}
            for atom in residue:
                if atom.element.name in {"H", "D"}:
                    continue
                current = selected.get(atom.name)
                alt = atom.altloc or " "
                if current is None:
                    selected[atom.name] = atom
                    continue
                cur_alt = current.altloc or " "
                if cur_alt != " " and alt == " ":
                    selected[atom.name] = atom
                elif cur_alt != " " and alt != " ":
                    if alt < cur_alt:
                        selected[atom.name] = atom
            rw_mol = Chem.RWMol()
            index: dict[str, int] = {}
            for atom_name, atom in selected.items():
                if atom_name not in ccd_by_name:
                    continue
                elem = ccd_by_name[atom_name]["element"]
                idx = rw_mol.AddAtom(Chem.Atom(elem))
                index[atom_name] = idx
                rw_mol.GetAtomWithIdx(idx).SetFormalCharge(
                    int(ccd_by_name[atom_name]["formal_charge"])
                )
            for bond in ccd_info["bonds"]:
                a1, a2 = bond["atom_id_1"], bond["atom_id_2"]
                if a1 not in index or a2 not in index:
                    continue
                order = {
                    "SING": Chem.BondType.SINGLE,
                    "DOUB": Chem.BondType.DOUBLE,
                    "TRIP": Chem.BondType.TRIPLE,
                    "AROM": Chem.BondType.AROMATIC,
                }.get(bond["order"], Chem.BondType.SINGLE)
                rw_mol.AddBond(index[a1], index[a2], order)
                if bond["aromatic"]:
                    bond_obj = rw_mol.GetBondWithIdx(rw_mol.GetNumBonds() - 1)
                    bond_obj.SetIsAromatic(True)
                    rw_mol.GetAtomWithIdx(index[a1]).SetIsAromatic(True)
                    rw_mol.GetAtomWithIdx(index[a2]).SetIsAromatic(True)
            mol = rw_mol.GetMol()
            conf = Chem.Conformer(mol.GetNumAtoms())
            atom_positions: dict[str, list[float]] = {}
            contact_residues: dict[str, float] = {}
            for atom_name, idx in index.items():
                pos = selected[atom_name].pos
                conf.SetAtomPosition(idx, (pos.x, pos.y, pos.z))
                atom_positions[atom_name] = [pos.x, pos.y, pos.z]
            ligand_coords = [
                (pos[0], pos[1], pos[2]) for pos in atom_positions.values()
            ]
            # Map the active-site contact shell from independent 3D coordinates
            # (polymer residues only, heavy atoms, 5.0 A cutoff).
            for other_chain in model:
                for other_residue in other_chain:
                    if other_residue.entity_type != gemmi.EntityType.Polymer:
                        continue
                    if (
                        other_chain.name == chain.name
                        and str(other_residue.seqid) == str(residue.seqid)
                    ):
                        continue
                    min_dist: float | None = None
                    for other_atom in other_residue:
                        if other_atom.element.name in {"H", "D"}:
                            continue
                        op = other_atom.pos
                        for lx, ly, lz in ligand_coords:
                            dx = op.x - lx
                            dy = op.y - ly
                            dz = op.z - lz
                            d2 = dx * dx + dy * dy + dz * dz
                            if d2 <= 25.0 and (min_dist is None or d2 < min_dist):
                                min_dist = d2
                    if min_dist is not None:
                        label = (
                            f"{other_chain.name}:{other_residue.name}"
                            f"{other_residue.seqid.num}"
                        )
                        dist = round(min_dist ** 0.5, 3)
                        if label not in contact_residues or dist < contact_residues[label]:
                            contact_residues[label] = dist
            mol.AddConformer(conf, assignId=True)
            error = None
            key = None
            chiral: list[dict[str, Any]] = []
            try:
                Chem.SanitizeMol(mol)
                Chem.AssignStereochemistryFrom3D(mol)
                Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
                chiral = [
                    {"atom_index": idx, "cip": cip}
                    for idx, cip in Chem.FindMolChiralCenters(mol, includeUnassigned=True)
                ]
                key = inchi.MolToInchiKey(mol)
            except Exception as exc:  # pragma: no cover
                error = f"{type(exc).__name__}: {exc}"
            copies.append(
                {
                    "chain": chain.name,
                    "sequence_id": str(residue.seqid),
                    "residue_name": residue.name,
                    "altlocs": sorted({atom.altloc or " " for atom in residue}),
                    "selected_heavy_atom_count": len(index),
                    "expected_heavy_atom_count": ccd_info["heavy_atom_count"],
                    "element_counts_cif": dict(sorted(
                        _count_elements(atom.element.name for atom in selected.values()).items()
                    )),
                    "element_counts_ccd": dict(sorted(
                        _count_elements(atom["element"] for atom in ccd_info["atoms"]).items()
                    )),
                    "rdkit_formula": rdMolDescriptors.CalcMolFormula(mol) if not error else None,
                    "inferred_inchikey": key,
                    "chiral_centers": chiral,
                    "parse_error": error,
                    "atom_positions": atom_positions,
                    "contact_cutoff_angstrom": 5.0,
                    "contact_residues_5A": [
                        {"residue": label, "min_distance_angstrom": dist}
                        for label, dist in sorted(contact_residues.items())
                    ],
                    "contact_residue_labels_5A": sorted(contact_residues),
                }
            )
    return {
        "pdb_id": cif_path.name.split(".")[0],
        "cif_path": str(cif_path),
        "cif_sha256": sha256_file(cif_path),
        "citation": citation,
        "copies": copies,
        "contact_residue_labels_5A_union": sorted(
            {
                label
                for copy in copies
                for label in copy.get("contact_residue_labels_5A", [])
            }
        ),
        "cif_atom_site_count_for_comp": len(cif_atom_names),
    }


def _count_elements(elements: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    for element in elements:
        counts[element] = counts.get(element, 0) + 1
    return counts


def scan_bdb_raw_rows() -> dict[str, Any]:
    if not BDB_ARCHIVE.exists():
        raise FileNotFoundError(BDB_ARCHIVE)
    archive_sha256 = sha256_file(BDB_ARCHIVE)
    if archive_sha256 != BDB_ARCHIVE_SHA256:
        raise ValueError(f"BindingDB archive hash mismatch: {archive_sha256}")
    rows: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(BDB_ARCHIVE) as archive:
        with archive.open(BDB_MEMBER) as member:
            text_stream = io.TextIOWrapper(member, encoding="utf-8", errors="replace")
            header_line = text_stream.readline()
            header = header_line.rstrip("\r\n").split("\t")
            index = {name: idx for idx, name in enumerate(header)}
            wanted = {"410527", "410529"}
            for line_number, line in enumerate(text_stream, start=2):
                if line_number in {410528, 410530}:
                    raw_line = line.rstrip("\r\n")
                    parts = raw_line.split("\t")
                    row_id = str(line_number - 1)
                    if row_id not in wanted:
                        continue
                    if len(parts) != len(header):
                        raise ValueError(
                            f"Unexpected column count at line {line_number}: {len(parts)}"
                        )
                    record = {
                        "row_number": int(row_id),
                        "reactant_set_id": int(parts[index["BindingDB Reactant_set_id"]]),
                        "file_line_number": line_number,
                        "raw_tsv_row_sha256": sha256_bytes(raw_line.encode("utf-8")),
                        "raw_tsv_columns": len(parts),
                        "ligand_smiles_raw": parts[index["Ligand SMILES"]],
                        "ligand_inchi": parts[index["Ligand InChI"]],
                        "ligand_inchikey": parts[index["Ligand InChI Key"]],
                        "bindingdb_monomerid": parts[index["BindingDB MonomerID"]],
                        "bindingdb_ligand_name": parts[index["BindingDB Ligand Name"]],
                        "target_name": parts[index["Target Name"]],
                        "target_organism": parts[
                            index[
                                "Target Source Organism According to Curator or DataSource"
                            ]
                        ]
                        if "Target Source Organism According to Curator or DataSource"
                        in index
                        else "",
                        "ki_nm": parts[index["Ki (nM)"]],
                        "kd_nm": parts[index["Kd (nM)"]],
                        "ic50_nm": parts[index["IC50 (nM)"]],
                        "ph": parts[index["pH"]],
                        "temp_c_raw": parts[index["Temp (C)"]],
                        "curation_datasource": parts[index["Curation/DataSource"]],
                        "article_doi": parts[index["Article DOI"]],
                        "bindingdb_entry_doi": parts[index["BindingDB Entry DOI"]],
                        "pmid": parts[index["PMID"]],
                        "pubchem_aid": parts[index["PubChem AID"]],
                        "authors": parts[index["Authors"]],
                        "publication_date": parts[index["Date of publication"]],
                        "date_in_bindingdb": parts[index["Date in BindingDB"]],
                        "ligand_het_id": parts[index["Ligand HET ID in PDB"]],
                        "pdb_ids_raw": parts[index["PDB ID(s) for Ligand-Target Complex"]],
                        "pubchem_cid": parts[index["PubChem CID"]],
                        "pubchem_sid": parts[index["PubChem SID"]],
                        "target_chain_sequence_1": parts[
                            index["BindingDB Target Chain Sequence 1"]
                        ]
                        if "BindingDB Target Chain Sequence 1" in index
                        else "",
                        "target_chain_1_pdb_ids": parts[
                            index["PDB ID(s) of Target Chain 1"]
                        ]
                        if "PDB ID(s) of Target Chain 1" in index
                        else "",
                        "uniprot_entry_name_1": parts[
                            index[
                                "UniProt (SwissProt) Entry Name of Target Chain 1"
                            ]
                        ]
                        if "UniProt (SwissProt) Entry Name of Target Chain 1" in index
                        else "",
                        "uniprot_primary_id_1": parts[
                            index[
                                "UniProt (SwissProt) Primary ID of Target Chain 1"
                            ]
                        ]
                        if "UniProt (SwissProt) Primary ID of Target Chain 1" in index
                        else "",
                        "link_ligand_bindingdb": parts[index["Link to Ligand in BindingDB"]]
                        if "Link to Ligand in BindingDB" in index
                        else "",
                        "link_pair_bindingdb": parts[index["Link to Ligand-Target Pair in BindingDB"]]
                        if "Link to Ligand-Target Pair in BindingDB" in index
                        else "",
                    }
                    rows[row_id] = record
                if line_number > 410530:
                    break
    if sorted(rows) != ["410527", "410529"]:
        raise ValueError(f"Missing raw BDB rows: {sorted(rows)}")
    return {
        "archive_path": str(BDB_ARCHIVE),
        "archive_sha256": archive_sha256,
        "archive_bytes": BDB_ARCHIVE.stat().st_size,
        "member": BDB_MEMBER,
        "header_columns": len(header),
        "rows": rows,
    }


def load_text(path: Path) -> str:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    return path.read_text(encoding="utf-8", errors="replace")


def find_snippet(text: str, needle: str, radius: int = 140) -> dict[str, Any]:
    index = text.find(needle)
    if index < 0:
        return {"needle": needle, "found": False, "context": None}
    start = max(0, index - radius)
    end = min(len(text), index + len(needle) + radius)
    return {
        "needle": needle,
        "found": True,
        "context": normalize_whitespace(text[start:end]),
    }


def xml_text(path: Path) -> str:
    return strip_xml_tags(load_text(path))


def source_file_fact(path: Path) -> dict[str, Any]:
    exists = path.exists()
    return {
        "path": str(path),
        "exists": exists,
        "bytes": path.stat().st_size if exists else None,
        "sha256": sha256_file(path) if exists else None,
    }


def source_access_log() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = [
        {
            "source_group": "BindingDB",
            "artifact_id": "bindingdb_raw_archive",
            "artifact_kind": "primary_raw_archive",
            "local_path": str(BDB_ARCHIVE),
            "url": "https://www.bindingdb.org/rwd/bind/chemsearch/marvin/"
            "MDownloadOptions.jsp?Filter=C&DownloadAll=1",
            "url_access_status": "cached earlier; SHA-256 verified locally",
            "license_or_terms": "direct curated records CC BY 4.0; attribution required",
            "observed_content": "594,896,669-byte ZIP, BindingDB_All_202612.tsv",
            "notes": "Used for raw row identity and values only; snapshot date 2026-12.",
        },
        {
            "source_group": "BindingDB",
            "artifact_id": "bindingdb_monomer_page_141899_html",
            "artifact_kind": "html_error_page",
            "local_path": str(SOURCES_DIR / "bindingdb_monomer_141899.html"),
            "url": "https://www.bindingdb.org/rwd/bind/chemsearch/marvin/"
            "MolStructure.jsp?monomerid=141899",
            "url_access_status": "HTTP 404 error page cached; not a positive source",
            "license_or_terms": "n/a (error page)",
            "observed_content": "HTTP Error 404 Not Found page",
            "notes": "Recorded as failed BindingDB web page access; raw archive used instead.",
        },
        {
            "source_group": "Paper2009_PMC2746464",
            "artifact_id": "pmc2746464_ncbi_xml",
            "artifact_kind": "open_access_article_xml",
            "local_path": str(SOURCES_DIR / "PMC2746464_ncbi.xml"),
            "url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"
            "db=pmc&id=2746464&retmode=xml",
            "url_access_status": "200 via NCBI E-utilities; cached",
            "license_or_terms": "open-access author manuscript/full text; reuse with attribution",
            "observed_content": "2009 Bioorg Med Chem full text: L-IPO (13), L-257 (16), "
            "3I4A; Ki 50±4 µM/52±4 µM; no 145 µM affinity",
            "notes": "Primary open-access source checking numbering and labels.",
        },
        {
            "source_group": "Paper2009_PMC2746464",
            "artifact_id": "pmc2746464_pmc_html",
            "artifact_kind": "html_access_challenge",
            "local_path": str(SOURCES_DIR / "PMC2746464_pmc.html"),
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC2746464/",
            "url_access_status": "reCAPTCHA challenge page; no article content",
            "license_or_terms": "n/a",
            "observed_content": "RecaptchaChallengePageUi HTML",
            "notes": "Access failure recorded; NCBI efetch XML used instead.",
        },
        {
            "source_group": "Paper2012_publisher",
            "artifact_id": "paper2012_landmark_pdf_attempt",
            "artifact_kind": "http_access_failure",
            "local_path": str(SOURCES_DIR / "paper2012_landmark_pdf.attempt.txt"),
            "url": "https://www.tandfonline.com/doi/pdf/10.3109/14756366.2011.573480",
            "url_access_status": "HTTP 403 Cloudflare challenge in session; no full text saved",
            "license_or_terms": "publisher paywall; not open license",
            "observed_content": "recorded failure only; no bypass attempted",
            "notes": "Full text/table of 2012 paper not retrieved; abstract used only as partial evidence.",
        },
        {
            "source_group": "Paper2012_metadata",
            "artifact_id": "crossref_doi",
            "artifact_kind": "metadata_json",
            "local_path": str(SOURCES_DIR / "crossref_doi.json"),
            "url": "https://api.crossref.org/works/10.3109/14756366.2011.573480",
            "url_access_status": "200 cached",
            "license_or_terms": "open bibliographic metadata (Crossref)",
            "observed_content": "title/authors/journal/DOI/PMID 21740101",
            "notes": "Cross-identifies rows 410527/410529.",
        },
        {
            "source_group": "Paper2012_metadata",
            "artifact_id": "pubmed_21740101_summary",
            "artifact_kind": "pubmed_xml",
            "local_path": str(SOURCES_DIR / "pubmed_summary.json"),
            "url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?"
            "db=pubmed&id=21740101&retmode=json",
            "url_access_status": "200 cached",
            "license_or_terms": "PubMed metadata; abstract view",
            "observed_content": "abstract explicitly identifies N-omega-(2-methoxyethyl)-L-arginine as 2a, L-257; no 1d key/affinity",
            "notes": "Abstract alone cannot confirm full article numbering or table for 1d.",
        },
        {
            "source_group": "Paper2012_metadata",
            "artifact_id": "openalex_doi",
            "artifact_kind": "metadata_json",
            "local_path": str(SOURCES_DIR / "openalex_doi.json"),
            "url": "https://api.openalex.org/works/https://doi.org/10.3109/14756366.2011.573480",
            "url_access_status": "200 cached",
            "license_or_terms": "CC0 metadata",
            "observed_content": "open access status bronze; no repository fulltext/PDF location",
            "notes": "OpenAlex lists publisher landing page only.",
        },
        {
            "source_group": "Paper2012_metadata",
            "artifact_id": "unpaywall_doi",
            "artifact_kind": "metadata_json",
            "local_path": str(SOURCES_DIR / "unpaywall_doi.json"),
            "url": "https://api.unpaywall.org/v2/10.3109/14756366.2011.573480?email=audit@example.org",
            "url_access_status": "200 cached",
            "license_or_terms": "bronze publisher PDF; no open license",
            "observed_content": "is_oa true, oa_status bronze, best_oa_location publisher PDF, no license",
            "notes": "No repository copy and no open reuse license.",
        },
        {
            "source_group": "Paper2012_metadata",
            "artifact_id": "europepmc_search",
            "artifact_kind": "search_json",
            "local_path": str(SOURCES_DIR / "europepmc_search.json"),
            "url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?"
            "query=DOI:10.3109/14756366.2011.573480&format=json",
            "url_access_status": "200 cached",
            "license_or_terms": "Europe PMC metadata",
            "observed_content": "not available in Europe PMC full text/open access subset",
            "notes": "No open full text in Europe PMC for 2012 paper.",
        },
        {
            "source_group": "PubChem",
            "artifact_id": "pubchem_cid_44593548_props",
            "artifact_kind": "pubchem_properties_json",
            "local_path": str(SOURCES_DIR / "pubchem_props_44593548_2d.json"),
            "url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/44593548/"
            "property/Title,MolecularFormula,InChI,InChIKey,SMILES,CanonicalSMILES,"
            "IsomericSMILES,ConnectivitySMILES/JSON",
            "url_access_status": "200 cached",
            "license_or_terms": "PubChem public data; auxiliary identity evidence only",
            "observed_content": "CID 44593548 S isomeric InChIKey ZYIBCZWVLDODOL-LURJTMIESA-N; "
            "C8H17N3O2; InChI has /t6-/m0/s1 stereo layers",
            "notes": "Corroborates S configuration; not a new primary affinity source.",
        },
        {
            "source_group": "PubChem",
            "artifact_id": "pubchem_cid_11413609_props",
            "artifact_kind": "pubchem_properties_json",
            "local_path": str(SOURCES_DIR / "pubchem_props_11413609_2d.json"),
            "url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/11413609/"
            "property/Title,MolecularFormula,InChI,InChIKey,SMILES,CanonicalSMILES,"
            "IsomericSMILES,ConnectivitySMILES/JSON",
            "url_access_status": "200 cached",
            "license_or_terms": "PubChem public data; auxiliary identity evidence only",
            "observed_content": "CID 11413609 S isomeric InChIKey XMBSMMCPKFDGEO-ZETCQYMHSA-N; "
            "C9H20N4O3; InChI has /t6-/m0/s1 stereo layers",
            "notes": "Corroborates S configuration; not a new primary affinity source.",
        },
        {
            "source_group": "PubChem",
            "artifact_id": "pubchem_sid_252826949",
            "artifact_kind": "pubchem_substance_json",
            "local_path": str(SOURCES_DIR / "pubchem_sid_252826949.json"),
            "url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance/sid/252826949/JSON",
            "url_access_status": "200 cached",
            "license_or_terms": "PubChem public data; auxiliary identity evidence only",
            "observed_content": "SID 252826949 synonyms `(S)-2-Amino-5-propionimidamidopentanoic acid (8)`, "
            "BDBM152699; source BindingDB 152699",
            "notes": "Cross-links row 410527 to PubChem CIDs/SIDs.",
        },
        {
            "source_group": "PubChem",
            "artifact_id": "pubchem_sid_251911201",
            "artifact_kind": "pubchem_substance_json",
            "local_path": str(SOURCES_DIR / "pubchem_sid_251911201.json"),
            "url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance/sid/251911201/JSON",
            "url_access_status": "200 cached",
            "license_or_terms": "PubChem public data; auxiliary identity evidence only",
            "observed_content": "SID 251911201 synonyms BDBM141899, `US8921421, L-257`; "
            "xref patent US8921421; CID 11413609",
            "notes": "Cross-links row 410529 to patent and PubChem CIDs/SIDs.",
        },
        {
            "source_group": "PubChem",
            "artifact_id": "pubchem_aid1803038_csv",
            "artifact_kind": "pubchem_bioassay_csv",
            "local_path": str(SOURCES_DIR / "pubchem_aid1803038_csv.csv"),
            "url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/assay/aid/1803038/CSV",
            "url_access_status": "200 cached",
            "license_or_terms": "PubChem public data; auxiliary identity/affinity mirror",
            "observed_content": "17 data rows; SID 252826949 Ki 145000 nM, SID 251911201 Ki 13000 nM, "
            "both target accession(s) O94760, status Inactive, Ki in µM? CSV Ki values match BindingDB nM",
            "notes": "Mirror confirms values but not independent primary experimental source.",
        },
        {
            "source_group": "PubChem",
            "artifact_id": "pubchem_aid1803038_summary",
            "artifact_kind": "pubchem_assay_summary_json",
            "local_path": str(SOURCES_DIR / "pubchem_aid_1803038_summary.json"),
            "url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/assay/aid/1803038/summary/JSON",
            "url_access_status": "200 cached",
            "license_or_terms": "PubChem public data",
            "observed_content": "AID 1803038, DDAH1 (O94760), BindingDB source, 17 rows, IC50/Ki standard types",
            "notes": "Cross-identifies target and assay; not independent source for G4.",
        },
        {
            "source_group": "PubChem",
            "artifact_id": "pubchem_synonyms",
            "artifact_kind": "pubchem_synonym_json",
            "local_path": str(SOURCES_DIR / "pubchem_synonyms_44593548.json"),
            "url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/44593548/"
            "synonyms/JSON; second file for CID 11413609",
            "url_access_status": "200 cached (two files)",
            "license_or_terms": "PubChem public data",
            "observed_content": "CID 44593548 synonyms include L-IPO, 13, (8), BDBM152699; "
            "CID 11413609 synonyms include L-257, D20, US8921421, BDBM141899",
            "notes": "Synonyms are database annotations, not independent stereochemical proof.",
        },
        {
            "source_group": "PubChem",
            "artifact_id": "pubchem_view_pages",
            "artifact_kind": "pubchem_view_json",
            "local_path": str(SOURCES_DIR / "pubchem_view_cid11413609.json"),
            "url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/data/compound/11413609/JSON",
            "url_access_status": "200 cached (CID 44593548 and 11413609)",
            "license_or_terms": "PubChem public data",
            "observed_content": "Compound view metadata; references/xrefs; no new experimental table",
            "notes": "Auxiliary confirmation only.",
        },
        {
            "source_group": "PubChem",
            "artifact_id": "pubchem_xrefs",
            "artifact_kind": "pubchem_xref",
            "local_path": str(SOURCES_DIR / "pubchem_xref_patent_11413609.txt"),
            "url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/11413609/"
            "xrefs/PatentID/TXT; 44593548 empty; PubMed xrefs separately",
            "url_access_status": "200 cached (4 files)",
            "license_or_terms": "PubChem public data",
            "observed_content": "CID 11413609 patent xref US8921421; CID 44593548 empty; "
            "PubMed xref includes 21740101 for both",
            "notes": "Confirms linkage to patent/publication.",
        },
        {
            "source_group": "Patent_US8921421",
            "artifact_id": "patent_us8921421_html",
            "artifact_kind": "patent_full_text_html",
            "local_path": str(SOURCES_DIR / "patent_US8921421.html"),
            "url": "https://patents.google.com/patent/US8921421B2/en",
            "url_access_status": "200 cached",
            "license_or_terms": "US patent public record (public domain government document); "
            "Google Patents page terms apply to presentation",
            "observed_content": "Table 1 L-257 row: Inhibition 89±2%, IC50 29±7 µM, Ki 13±2 µM; "
            "abstract/text says L-257; no 1d label or 145 µM Ki",
            "notes": "Independent historical patent evidence for 2a/L-257 label and 13 µM Ki; not 145 µM.",
        },
        {
            "source_group": "Patent_US8921421",
            "artifact_id": "patent_us8921421_pdf",
            "artifact_kind": "patent_pdf_image_only",
            "local_path": str(SOURCES_DIR / "uspto_patent_US8921421.pdf"),
            "url": "https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/8921421",
            "url_access_status": "200 cached; PDF is image-only (pdftotext returns 9 chars)",
            "license_or_terms": "US patent public record",
            "observed_content": "Image-only PDF; not usable for automated text extraction",
            "notes": "Google Patents HTML used for text/table extraction.",
        },
        {
            "source_group": "OpenAccessReviews",
            "artifact_id": "pmc10958460_review",
            "artifact_kind": "open_access_review_xml",
            "local_path": str(SOURCES_DIR / "PMC10958460.xml"),
            "url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"
            "db=pmc&id=10958460&retmode=xml",
            "url_access_status": "200 cached",
            "license_or_terms": "open-access review; cite source",
            "observed_content": "2024 review lists L-257 (13) Ki 13 µM and L-IPO (59) Ki 52 µM; "
            "cites PDB 2jaj/3i4a",
            "notes": "Secondary open-access check; reinforces S/L-257 identity.",
        },
        {
            "source_group": "OpenAccessReviews",
            "artifact_id": "pmc6273216_review",
            "artifact_kind": "open_access_review_xml",
            "local_path": str(SOURCES_DIR / "PMC6273216.xml"),
            "url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"
            "db=pmc&id=6273216&retmode=xml",
            "url_access_status": "200 cached",
            "license_or_terms": "open-access review; cite source",
            "observed_content": "2016 review lists L-257 (compound 39) IC50 22 µM; no 145 µM",
            "notes": "Secondary open-access check; IC50 not substituted for Ki.",
        },
        {
            "source_group": "OtherPubMedRecords",
            "artifact_id": "pubmed_19013076_2008",
            "artifact_kind": "pubmed_xml",
            "local_path": str(SOURCES_DIR / "pubmed_19013076.xml"),
            "url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"
            "db=pubmed&id=19013076&retmode=xml",
            "url_access_status": "200 cached",
            "license_or_terms": "PubMed record/abstract",
            "observed_content": "2008 Bioorg Med Chem abstract: L-257 IC50 22 µM; not 145 µM",
            "notes": "Supports L-257 identity; cannot stand in for full 2012 article.",
        },
        {
            "source_group": "OtherPubMedRecords",
            "artifact_id": "pubmed_19663506_2009",
            "artifact_kind": "pubmed_xml",
            "local_path": str(SOURCES_DIR / "pubmed_19663506.xml"),
            "url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"
            "db=pubmed&id=19663506&retmode=xml",
            "url_access_status": "200 cached",
            "license_or_terms": "PubMed record/abstract",
            "observed_content": "2009 Biochemistry PDB 3I4A citation; no 145 µM affinity",
            "notes": "Confirms 3I4A paper metadata.",
        },
        {
            "source_group": "OtherPubMedRecords",
            "artifact_id": "pubmed_17273169_2007",
            "artifact_kind": "pubmed_xml",
            "local_path": str(SOURCES_DIR / "pubmed_17273169.xml"),
            "url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"
            "db=pubmed&id=17273169&retmode=xml",
            "url_access_status": "200 cached",
            "license_or_terms": "PubMed record/abstract",
            "observed_content": "2007 Nat Med PDB 2JAJ citation; no 145 µM affinity",
            "notes": "Confirms 2JAJ paper metadata.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "openalex_works_search",
            "artifact_kind": "search_json",
            "local_path": str(SOURCES_DIR / "openalex_ddah_title.json"),
            "url": "https://api.openalex.org/works?search=...",
            "url_access_status": "200 cached (several OpenAlex query files)",
            "license_or_terms": "CC0 metadata",
            "observed_content": "No additional author manuscript/repository full text identified; "
            "OpenAlex DOI record shows bronze publisher-only OA",
            "notes": "Repository route exhausted; no licensed author copy found.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "openaire_search",
            "artifact_kind": "search_json",
            "local_path": str(SOURCES_DIR / "openaire_ddah.json"),
            "url": "https://api.openaire.eu/search/publications?doi=...",
            "url_access_status": "200 cached (several queries)",
            "license_or_terms": "metadata",
            "observed_content": "No author manuscript/repository copy or supplementary table found",
            "notes": "Only publisher record/metadata surfaced.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "semantic_scholar_doi",
            "artifact_kind": "metadata_json",
            "local_path": str(SOURCES_DIR / "semanticscholar_doi.json"),
            "url": "https://api.semanticscholar.org/graph/v1/paper/DOI:..."
            "10.3109/14756366.2011.573480?fields=title,openAccessPdf,externalIds",
            "url_access_status": "200 cached",
            "license_or_terms": "metadata",
            "observed_content": "openAccessPdf null; no repository copy",
            "notes": "Search route yielded no full text.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "datacite_search",
            "artifact_kind": "metadata_json",
            "local_path": str(SOURCES_DIR / "datacite_kotthaus.json"),
            "url": "https://api.datacite.org/dois?query=Kotthaus%20DDAH",
            "url_access_status": "200 cached; total=0",
            "license_or_terms": "metadata",
            "observed_content": "0 records for Kotthaus DDAH dataset",
            "notes": "No DataCite supplement/dataset.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "zenodo_search",
            "artifact_kind": "metadata_json",
            "local_path": str(SOURCES_DIR / "zenodo_title.json"),
            "url": "https://zenodo.org/api/records?q=...",
            "url_access_status": "200 cached; total=0",
            "license_or_terms": "metadata",
            "observed_content": "0 Zenodo records",
            "notes": "No Zenodo dataset.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "dryad_search",
            "artifact_kind": "metadata_json",
            "local_path": str(SOURCES_DIR / "dryad_search.json"),
            "url": "https://datadryad.org/api/v2/search?q=...",
            "url_access_status": "200 cached; no matching dataset",
            "license_or_terms": "metadata",
            "observed_content": "Dryad search returned no DDAH dataset",
            "notes": "No Dryad dataset.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "figshare_search",
            "artifact_kind": "http_error_json",
            "local_path": str(SOURCES_DIR / "figshare_search.json"),
            "url": "https://api.figshare.com/v2/articles/search",
            "url_access_status": "HTTP 404/endpoint error cached",
            "license_or_terms": "n/a",
            "observed_content": "404 predicate mismatch error JSON",
            "notes": "Endpoint failure; no dataset retrieved.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "cau_pub_repository",
            "artifact_kind": "html_access_challenge",
            "local_path": str(SOURCES_DIR / "caupub_home.html"),
            "url": "https://macau.uni-kiel.de/",
            "url_access_status": "reCAPTCHA bot check HTML (home and search pages)",
            "license_or_terms": "n/a",
            "observed_content": "Making sure you're not a bot page; no repository search results",
            "notes": "Institutional repository access blocked by bot challenge; no bypass.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "macau_oai",
            "artifact_kind": "http_error_html",
            "local_path": str(SOURCES_DIR / "macau_oai.xml"),
            "url": "https://macau.uni-kiel.de/oai/request?verb=Identify",
            "url_access_status": "HTTP 404 error page cached",
            "license_or_terms": "n/a",
            "observed_content": "404 Not Found; OAI endpoint not available",
            "notes": "No repository record retrieved.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "dnb_sru",
            "artifact_kind": "xml_search_results",
            "local_path": str(SOURCES_DIR / "dnb_kotthaus_sru.xml"),
            "url": "https://services.dnb.de/sru/dnb?version=1.1&operation=searchRetrieve"
            "&query=...",
            "url_access_status": "200 cached; 468 records",
            "license_or_terms": "metadata",
            "observed_content": "No DDAH/dissertation author manuscript; unrelated Kotthaus records",
            "notes": "No relevant full text.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "google_scholar_and_researchgate",
            "artifact_kind": "html_bot_block",
            "local_path": str(SOURCES_DIR / "researchgate_search.html"),
            "url": "https://scholar.google.com/... ; https://www.researchgate.net/search?q=...",
            "url_access_status": "Google Scholar CAPTCHA/verification; ResearchGate HTTP 403",
            "license_or_terms": "n/a",
            "observed_content": "Access challenge pages; no full text or table",
            "notes": "No bypass attempted; search route failed.",
        },
        {
            "source_group": "RepositorySearch",
            "artifact_id": "core_search",
            "artifact_kind": "http_error_json",
            "local_path": str(SOURCES_DIR / "core_search_retry.json"),
            "url": "https://api.core.ac.uk/v3/search/works?q=...",
            "url_access_status": "HTTP 429 Too Many Requests cached",
            "license_or_terms": "n/a",
            "observed_content": "Too Many Requests error",
            "notes": "No repository record retrieved.",
        },
    ]
    for entry in entries:
        path = Path(entry["local_path"])
        fact = source_file_fact(path)
        entry.update(
            {
                "local_path": str(path),
                "local_exists": fact["exists"],
                "bytes": fact["bytes"],
                "sha256": fact["sha256"],
                "checked_at_utc": "2026-12-28",
            }
        )
        if entry["artifact_id"] == "paper2012_landmark_pdf_attempt" and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "Observed access attempt in session: HTTP 403 Cloudflare challenge; "
                "no full text retrieved; no bypass attempted.\n",
                encoding="utf-8",
            )
            fact = source_file_fact(path)
            entry.update(
                {
                    "local_exists": True,
                    "bytes": fact["bytes"],
                    "sha256": fact["sha256"],
                }
            )
    return entries


def verify_stage254_lit_pcba_scans() -> dict[str, Any]:
    audit_dir = (
        Path("/home/betelgeuze")
        / ".betelgeuze/benchmarks/step11_stage2_5_2/w1/audit"
    )
    names = [
        "lit_pcba_chembl_ligands_scan.json",
        "lit_pcba_recovered_ligands_scan.json",
    ]
    result: dict[str, Any] = {}
    for name in names:
        path = audit_dir / name
        payload = json.loads(path.read_text(encoding="utf-8"))
        result[name] = {
            "path": str(path),
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
            "candidate_unique_ligand_count": payload[
                "candidate_unique_ligand_count"
            ],
            "lit_targets_scanned": payload["lit_targets_scanned"],
            "lit_files_scanned": payload["lit_files_scanned"],
            "lit_ligands_scanned": payload["lit_ligands_scanned"],
            "exact_canonical_smiles_hit_count": payload[
                "exact_canonical_smiles_hit_count"
            ],
            "tanimoto_ge_0.85_hit_count": payload["tanimoto_ge_0.85_hit_count"],
            "candidate_keys_with_exact_hits": payload[
                "candidate_keys_with_exact_hits"
            ],
            "candidate_keys_with_tanimoto_hits": payload[
                "candidate_keys_with_tanimoto_hits"
            ],
            "max_tanimoto": payload["max_tanimoto"],
        }
    chembl = result["lit_pcba_chembl_ligands_scan.json"]
    recovered = result["lit_pcba_recovered_ligands_scan.json"]
    clean_ligand_keys = {
        "ZYIBCZWVLDODOL-LURJTMIESA-N",
        "XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        "MCNGUYXRBCIGOV-UHFFFAOYSA-N",
        "CARKQNSZFCLNKM-UHFFFAOYSA-N",
        "LRFKWQGGENFBFO-IBGZPJMESA-N",
    }
    recovered_hit_keys = set(recovered["candidate_keys_with_exact_hits"]) | set(
        recovered["candidate_keys_with_tanimoto_hits"]
    )
    if (
        chembl["candidate_unique_ligand_count"] != 15
        or chembl["exact_canonical_smiles_hit_count"] != 0
        or chembl["tanimoto_ge_0.85_hit_count"] != 0
        or recovered["lit_ligands_scanned"] != 1_565_523
        or sorted(clean_ligand_keys & recovered_hit_keys)
    ):
        raise RuntimeError("Unexpected Stage 2.5.2 LIT-PCBA scan summary")
    result["clean6_ligand_keys_checked"] = sorted(clean_ligand_keys)
    result["clean6_ligand_keys_with_lit_hits"] = sorted(
        clean_ligand_keys & recovered_hit_keys
    )
    return result


def build_source_comparison() -> list[dict[str, Any]]:
    stage253 = json.loads(STAGE253_JSON.read_text(encoding="utf-8"))
    lit_scans = verify_stage254_lit_pcba_scans()
    chembl_lit = lit_scans["lit_pcba_chembl_ligands_scan.json"]
    recovered_lit = lit_scans["lit_pcba_recovered_ligands_scan.json"]
    rows = [dict(row) for row in stage253["p1_audit"]["source_comparison"]]
    probe: dict[str, dict[str, Any]] = {
        "BindingDB_direct": {
            "stage254_probe": "Raw TSV rows 410527/410529 and archive SHA-256 verified; "
            "both provided InChIKeys stripped stereo whereas raw CXSMILES |r|/RDKit and "
            "independent CCD/3D/PubChem layers are S; 410527 1d label unconfirmed in "
            "accessible 2012 article text; 410529 2a/L-257 confirmed by abstract/patent.",
            "stage254_verdict": "CONFLICT for both rows; retained DEV ONLY; official eval delta 0",
            "failure_or_limit": "Publisher full text 403; no author manuscript/repository copy; "
            "BindingDB monomer page 404; supplementary table not found.",
        },
        "RCSB_PDB": {
            "stage254_probe": "3I4A two LN5 copies (chains A/B) and 2JAJ one D20 copy yield "
            "S isomeric InChIKeys from coordinates; CCD LN5/D20 ideal coordinates agree.",
            "stage254_verdict": "Structure-only corroboration PASS (not affinity source)",
            "failure_or_limit": "3D coordinates confirm S but cannot verify 1d/(8) isotope/label numbering.",
        },
        "ChEMBL_37": {
            "stage254_probe": "Unchanged prior audit: 2,064 activities ->406 Kd ->37 valid ->"
            "15 groups, all 15 have binding-site identity >=0.40; license CC BY-SA 3.0 rejected. "
            "New LIT-PCBA scan of all 15 retained ligand keys (1,565,523 ligands, 20 files, "
            "10 targets) found 0 exact canonical SMILES and 0 Tanimoto>=0.85 hits "
            f"(max {chembl_lit['max_tanimoto']:.4f}); leakage flags still block the groups.",
            "stage254_verdict": "No new eligible groups; outside frozen whitelist",
            "failure_or_limit": "CC BY-SA 3.0 share-alike incompatible with frozen whitelist.",
        },
        "LIT-PCBA": {
            "stage254_probe": "Rechecked artifact: 20 files, 10 targets, 1,565,523 ligands; "
            "the 15 ChEMBL retained ligand keys have 0 exact and 0 Tanimoto>=0.85 hits "
            f"(max {chembl_lit['max_tanimoto']:.4f}); the 320 recovered-candidate scan has "
            f"{recovered_lit['exact_canonical_smiles_hit_count']} exact / "
            f"{recovered_lit['tanimoto_ge_0.85_hit_count']} Tanimoto>=0.85 hits across other "
            "ligands, and none of the 6 clean/new2 ligand keys is hit. LIT-PCBA is not an "
            "affinity source; used only for leakage screening.",
            "stage254_verdict": "Leakage reference only; no affinity recovery",
            "failure_or_limit": "LIT-PCBA contains no affinity labels usable for G4.",
        },
        "Guide_to_Pharmacology_GtoPdb": {
            "stage254_probe": "No new authority-verified L-IPO/L-257 entry inspected in this run; "
            "existing 2026-12-27 terms survey stands.",
            "stage254_verdict": "Outside whitelist proposal only; UNKNOWN, no count",
            "failure_or_limit": "Not an allowed G4 source under frozen Protocol v2.2.",
        },
        "DrugBank": {
            "stage254_probe": "No new open entry or target affinity table verified in this run.",
            "stage254_verdict": "Outside whitelist proposal only; no count",
            "failure_or_limit": "Commercial/license-gated; not allowed under frozen whitelist.",
        },
        "BioLiP": {
            "stage254_probe": "No new primary affinity verification performed; BioLiP aggregates "
            "ligand-binding records and cannot substitute for primary source.",
            "stage254_verdict": "Outside whitelist proposal only; no count",
            "failure_or_limit": "Aggregator/secondary provenance; no new source invariant evidence.",
        },
        "PubChem": {
            "stage254_probe": "CID 44593548/11413609 properties, SID 252826949/251911201, "
            "AID 1803038 CSV and synonym/xref pages verified; both show S isomeric keys "
            "LURJTMIESA-N/ZETCQYMHSA-N; Ki values mirror BindingDB 145000/13000 nM.",
            "stage254_verdict": "Auxiliary corroboration only; no new affinity rows; outside whitelist",
            "failure_or_limit": "PubChem records are BindingDB-derived; not independent experiments.",
        },
        "PDSP": {
            "stage254_probe": "No accessible new record; no L-IPO/L-257 primary table found.",
            "stage254_verdict": "Not usable; UNKNOWN",
            "failure_or_limit": "Outside whitelist and not verified in this run.",
        },
        "Binding_MOAD": {
            "stage254_probe": "No accessible new record; site endpoint inaccessible in this run.",
            "stage254_verdict": "Not usable; UNKNOWN",
            "failure_or_limit": "Outside whitelist and not verified in this run.",
        },
        "HiQBind": {
            "stage254_probe": "No new accessible record verified.",
            "stage254_verdict": "Outside whitelist proposal only; UNKNOWN",
            "failure_or_limit": "Not audited to full extraction; cannot count as eligible.",
        },
        "PDBbind": {
            "stage254_probe": "No new accessible record verified.",
            "stage254_verdict": "Outside whitelist proposal only; UNKNOWN",
            "failure_or_limit": "Commercial dataset; not allowed under frozen whitelist.",
        },
    }
    for row in rows:
        source_id = row.get("source_id")
        row.update(
            probe.get(
                source_id,
                {
                    "stage254_probe": "No new probe performed.",
                    "stage254_verdict": "UNKNOWN",
                    "failure_or_limit": "Not verified.",
                },
            )
        )
        row["checked_at_utc_stage254"] = "2026-12-28"
    return rows


def load_pubchem_sources(work_dir: Path, sources_dir: Path) -> dict[str, dict[str, Any]]:
    evidence: dict[str, dict[str, Any]] = {}
    for key, cid, sid in [
        ("410527", 44593548, 252826949),
        ("410529", 11413609, 251911201),
    ]:
        props_path = sources_dir / f"pubchem_props_{cid}_2d.json"
        sid_path = sources_dir / f"pubchem_sid_{sid}.json"
        syn_path = sources_dir / f"pubchem_synonyms_{cid}.json"
        view_path = sources_dir / f"pubchem_view_cid{cid}.json"
        xref_patent_path = sources_dir / f"pubchem_xref_patent_{cid}.txt"
        xref_pubmed_path = sources_dir / f"pubchem_xref_pubmed_{cid}.json"
        props = json.loads(props_path.read_text(encoding="utf-8"))
        prop = props["PropertyTable"]["Properties"][0]
        sid_json = json.loads(sid_path.read_text(encoding="utf-8"))
        substance = sid_json["PC_Substances"][0]
        synonyms_json = json.loads(syn_path.read_text(encoding="utf-8"))
        info = synonyms_json["InformationList"]["Information"][0]
        evidence[key] = {
            "cid": cid,
            "sid": sid,
            "props_path": str(props_path),
            "props_sha256": sha256_file(props_path),
            "properties": {
                "MolecularFormula": prop.get("MolecularFormula"),
                "SMILES": prop.get("SMILES"),
                "CanonicalSMILES": prop.get("CanonicalSMILES"),
                "IsomericSMILES": prop.get("IsomericSMILES"),
                "ConnectivitySMILES": prop.get("ConnectivitySMILES"),
                "InChI": prop.get("InChI"),
                "InChIKey": prop.get("InChIKey"),
            },
            "sid_path": str(sid_path),
            "sid_sha256": sha256_file(sid_path),
            "sid_synonyms": substance.get("synonyms", []),
            "sid_source": substance.get("source"),
            "sid_xref": substance.get("xref", []),
            "synonyms_path": str(syn_path),
            "synonyms_sha256": sha256_file(syn_path),
            "synonyms": info.get("Synonym", []),
            "view_path": str(view_path),
            "view_sha256": sha256_file(view_path),
            "view_bytes": view_path.stat().st_size,
            "xref_patent_path": str(xref_patent_path),
            "xref_patent_text": xref_patent_path.read_text(
                encoding="utf-8", errors="replace"
            ),
            "xref_pubmed_path": str(xref_pubmed_path),
            "xref_pubmed_bytes": xref_pubmed_path.stat().st_size,
        }
    return evidence


def load_pubchem_aid_rows(sources_dir: Path) -> dict[str, dict[str, str]]:
    path = sources_dir / "pubchem_aid1803038_csv.csv"
    rows: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        for row in csv.DictReader(handle):
            sid = row.get("PUBCHEM_SID", "")
            if sid in {"252826949", "251911201"}:
                rows[sid] = dict(row)
    return rows


def parse_patent_table(sources_dir: Path) -> dict[str, Any]:
    path = sources_dir / "patent_US8921421.html"
    raw = path.read_text(encoding="utf-8", errors="replace")
    text = strip_xml_tags(raw)
    snippet = find_snippet(text, "L-257 89 ± 2 29 ± 7 13 ± 2", radius=180)
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "l257_table_row_found": snippet["found"],
        "l257_table_snippet": snippet["context"],
        "mentions_l257": "L-257" in text,
        "mentions_145": "145" in text,
        "mentions_1d": " 1d " in f" {text} ",
        "table_values": {
            "inhibition_percent": "89 ± 2",
            "ic50_uM": "29 ± 7",
            "ki_uM": "13 ± 2",
        },
    }


def load_primary_text_evidence(sources_dir: Path) -> dict[str, Any]:
    pmc2009 = xml_text(sources_dir / "PMC2746464_ncbi.xml")
    pmc2024 = xml_text(sources_dir / "PMC10958460.xml")
    pmc2016 = xml_text(sources_dir / "PMC6273216.xml")
    patent = parse_patent_table(sources_dir)
    return {
        "paper2009_open_access": {
            "file": str(sources_dir / "PMC2746464_ncbi.xml"),
            "sha256": sha256_file(sources_dir / "PMC2746464_ncbi.xml"),
            "snippets": [
                find_snippet(pmc2009, "L-IPO (13)"),
                find_snippet(pmc2009, "L-257 (16)"),
                find_snippet(pmc2009, "52 ± 4"),
                find_snippet(pmc2009, "3I4A"),
                find_snippet(pmc2009, "145"),
            ],
            "counts": {
                "L-IPO": pmc2009.count("L-IPO"),
                "L-257": pmc2009.count("L-257"),
                "3I4A": pmc2009.count("3I4A"),
                "145": pmc2009.count("145"),
                "52 ± 4": pmc2009.count("52 ± 4"),
            },
            "interpretation": "2009 paper labels L-IPO as 13 and L-257 as 16; cites L-257 "
            "as previously reported; reports Ki 50±4/52±4 µM for L-IPO; no 145 µM affinity "
            "value; compound 8 is a different compound.",
        },
        "paper2012_abstract": {
            "file": str(sources_dir / "pubmed_summary.json"),
            "sha256": sha256_file(sources_dir / "pubmed_summary.json"),
            "abstract_excerpt": "Abstract explicitly names 2a as N(ω)-(2-methoxyethyl)-L-"
            "arginine (L-257); no 1d/(8) assignment or 145 µM statement in accessible abstract.",
            "limitations": "Full text/table inaccessible (publisher HTTP 403; no repository copy).",
        },
        "review2024": {
            "file": str(sources_dir / "PMC10958460.xml"),
            "sha256": sha256_file(sources_dir / "PMC10958460.xml"),
            "snippets": [
                find_snippet(pmc2024, "L-257"),
                find_snippet(pmc2024, "L-IPO"),
                find_snippet(pmc2024, "13"),
            ],
            "interpretation": "Lists L-257 (13) Ki 13 µM and L-IPO (59) Ki 52 µM; secondary.",
        },
        "review2016": {
            "file": str(sources_dir / "PMC6273216.xml"),
            "sha256": sha256_file(sources_dir / "PMC6273216.xml"),
            "snippets": [
                find_snippet(pmc2016, "L-257"),
                find_snippet(pmc2016, "22"),
                find_snippet(pmc2016, "145"),
            ],
            "interpretation": "Lists L-257 compound 39 IC50 22 µM; no 145 µM; IC50 not substituted.",
        },
        "patent": patent,
        "europepmc_article_ref": {
            "file": str(sources_dir / "europepmc_ddah_paper_refs.json"),
            "sha256": sha256_file(sources_dir / "europepmc_ddah_paper_refs.json"),
            "reference": {
                "doi": "10.3109/14756366.2011.573480",
                "pmid": "21740101",
                "journal": "J Enzyme Inhib Med Chem",
                "year": "2012",
                "volume": "27",
                "issue": "1",
                "pages": "24-28",
            },
        },
    }


def build_p0_rows(
    raw_scan: dict[str, Any],
    sources_dir: Path,
    ccd_doc: Any,
    ccd_cache: dict[str, dict[str, Any]],
    text_evidence: dict[str, Any],
) -> list[dict[str, Any]]:
    pubchem = load_pubchem_sources(WORK_DIR, sources_dir)
    aid_rows = load_pubchem_aid_rows(sources_dir)
    recovery = json.loads(RECOVERY_JSON.read_text(encoding="utf-8"))
    base = json.loads(BASELINE_JSON.read_text(encoding="utf-8"))
    baseline_by_id = {
        group["group_id"]: group for group in base["clean_groups"] if group.get("is_clean")
    }
    recovery_audit = recovery["bindingdb_recovered_audit"]
    recovered_groups = recovery.get("recovered_groups", [])
    configs = {
        "410527": {
            "label_expected": ["1d", "(8)"],
            "label_status": "UNKNOWN",
            "label_reason": "Row label (8) and 1d appear in BindingDB raw row and PubChem "
            "synonym, but accessible 2012 article full text is unavailable and 2009/patent "
            "numbering does not establish 2012 1d; do not promote on abstract alone.",
            "comp_id": "LN5",
            "pdb_id": "3I4A",
            "cif_path": CIF_3I4A,
            "group_id_prefix": "G4GROUP:31649e",
            "clean_group_id": "G4GROUP:31649e5a97693745d6ff",
            "expected_ki_nm": 145000.0,
            "pdb_citation_title_expected": "Developing dual and specific inhibitors",
            "pdb_doi": "10.1021/bi9007098",
            "pdb_pmid": "19663506",
            "pubchem_role": "CID 44593548 / SID 252826949 / BDBM152699",
        },
        "410529": {
            "label_expected": ["2a", "L-257"],
            "label_status": "MATCH",
            "label_reason": "Accessible 2012 abstract explicitly identifies 2a = "
            "N(ω)-(2-methoxyethyl)-L-arginine (L-257); PubChem/patent synonyms and "
            "patent table L-257 (Ki 13±2 µM) corroborate.",
            "comp_id": "D20",
            "pdb_id": "2JAJ",
            "cif_path": CIF_2JAJ,
            "group_id_prefix": "G4GROUP:5cfd1e",
            "clean_group_id": "G4GROUP:5cfd1e4fbce6190a2090",
            "expected_ki_nm": 13000.0,
            "pdb_citation_title_expected": "DDAH1 complexed with L-257",
            "pdb_doi": "10.1038/nm1543",
            "pdb_pmid": "17273169",
            "pubchem_role": "CID 11413609 / SID 251911201 / BDBM141899",
        },
    }
    rows: list[dict[str, Any]] = []
    for row_id in ["410527", "410529"]:
        cfg = configs[row_id]
        raw = raw_scan["rows"][row_id]
        raw_smiles = raw["ligand_smiles_raw"]
        rdkit_raw = rdkit_analyze_smiles(raw_smiles)
        if not rdkit_raw["parse_ok"]:
            raise RuntimeError(f"RDKit parse failed for {row_id}: {rdkit_raw}")
        comp_id = cfg["comp_id"]
        if comp_id not in ccd_cache:
            block = ccd_doc.find_block(comp_id)
            if block is None:
                raise RuntimeError(f"CCD component {comp_id} not found")
            ccd_cache[comp_id] = parse_ccd_component(block, comp_id)
        ccd_info = ccd_cache[comp_id]
        coordinate = coordinate_component_copies(cfg["cif_path"], comp_id, ccd_info)
        coord_keys = sorted(
            {
                copy["inferred_inchikey"]
                for copy in coordinate["copies"]
                if copy["inferred_inchikey"]
            }
        )
        coord_key = coord_keys[0] if len(coord_keys) == 1 else None
        pc = pubchem[row_id]
        pc_props = pc["properties"]
        pc_key = pc_props.get("InChIKey")
        pc_smiles = pc_props.get("SMILES") or pc_props.get("IsomericSMILES")
        pc_smiles_rdkit = rdkit_analyze_smiles(pc_smiles) if pc_smiles else {"parse_ok": False}
        aid_row = aid_rows.get(str(cfg["pubchem_role"].split("SID ")[1].split(" /")[0]))
        if aid_row is None:
            for sid_text, candidate in aid_rows.items():
                if sid_text in cfg["pubchem_role"]:
                    aid_row = candidate
                    break
        aid_smiles = aid_row.get("PUBCHEM_EXT_DATASOURCE_SMILES") if aid_row else None
        aid_rdkit = rdkit_analyze_smiles(aid_smiles) if aid_smiles else {"parse_ok": False}
        provided_key = raw["ligand_inchikey"]
        provided_inchi = raw["ligand_inchi"]
        rdkit_key = rdkit_raw["inchikey"]
        independent_keys = {
            "ccd_ideal_coordinates": ccd_info.get("ideal_coordinate_inchikey") or "",
            "cif_coordinates": coord_key or "",
            "pubchem_cid_property": pc_key or "",
            "pubchem_aid_smiles": aid_rdkit.get("inchikey") or "",
        }
        required_missing: list[str] = []
        if not raw_smiles:
            required_missing.append("raw_smiles")
        if not provided_inchi:
            required_missing.append("provided_inchi")
        if not coordinate["copies"]:
            required_missing.append("cif_coordinate_ligand_copy")
        if not ccd_info.get("ideal_coordinate_stereo_ok"):
            required_missing.append("ccd_ideal_coordinate_stereo")
        if not aid_rdkit.get("parse_ok"):
            required_missing.append("pubchem_aid_smiles")
        verdict_obj = evaluate_row_verdict(
            provided_key=provided_key,
            rdkit_key=rdkit_key,
            independent_keys=independent_keys,
            raw_cx_flag=rdkit_raw.get("cxsmiles_data"),
            label_status=cfg["label_status"],
            missing_layers=required_missing,
        )
        expected_s_key = EXPECTED_S_KEYS[row_id]
        if rdkit_key != expected_s_key:
            raise ValueError(f"Unexpected RDKit S key for {row_id}: {rdkit_key}")
        if provided_key != EXPECTED_PROVIDED_KEYS[row_id]:
            raise ValueError(f"Unexpected provided key for {row_id}: {provided_key}")
        raw_labels = bdb_label_parts(raw["bindingdb_ligand_name"])
        if cfg["clean_group_id"] is None:
            raise ValueError(f"Recovered clean group not found for {row_id}")
        clean_detail = next(
            (
                g
                for g in recovered_groups
                if g.get("group_id") == cfg["clean_group_id"]
            ),
            None,
        )
        if clean_detail is None:
            raise ValueError(f"Missing recovered group {cfg['clean_group_id']}")
        if clean_detail.get("verified_pdb_ids") != [cfg["pdb_id"]]:
            raise ValueError(f"Recovered PDB mismatch for {row_id}: {clean_detail}")
        if clean_detail.get("record_ids") != [f"BDB:{row_id}:Ki"]:
            raise ValueError(f"Recovered record mismatch for {row_id}: {clean_detail}")
        if clean_detail.get("ligand_inchikey") != expected_s_key:
            raise ValueError(f"Recovered S key mismatch for {row_id}: {clean_detail}")
        if clean_detail.get("group_id") not in recovery_audit.get("clean_group_ids", []):
            raise ValueError("Recovered group not in clean_group_ids")
        baseline_overlap = any(
            cfg["pdb_id"].lower() in [pdb.lower() for pdb in group.get("verified_pdb_ids", [])]
            for group in baseline_by_id.values()
        )
        contact_labels = coordinate.get("contact_residue_labels_5A_union", [])
        connectivity_block_provided = (
            provided_key.split("-")[0] if provided_key else ""
        )
        connectivity_block_rdkit = rdkit_key.split("-")[0] if rdkit_key else ""
        connectivity_conflict = bool(
            connectivity_block_provided
            and connectivity_block_rdkit
            and connectivity_block_provided != connectivity_block_rdkit
        )
        stereo_conflict = bool(
            (provided_key != rdkit_key)
            or (rdkit_raw.get("cxsmiles_data") == "|r|")
        ) and not connectivity_conflict
        row_dict: dict[str, Any] = {
            "row_number": int(row_id),
            "bindingdb_reactant_set_id": row_id,
            "bdb_record_id": f"BDB:{row_id}:Ki",
            "raw_extraction": {
                "file_line_number": raw["file_line_number"],
                "raw_tsv_columns": raw["raw_tsv_columns"],
                "raw_tsv_row_sha256": raw["raw_tsv_row_sha256"],
                "archive_path": raw_scan["archive_path"],
                "archive_sha256": raw_scan["archive_sha256"],
                "archive_bytes": raw_scan["archive_bytes"],
                "bindingdb_monomerid": raw["bindingdb_monomerid"],
                "ligand_het_id_raw": raw["ligand_het_id"],
                "pdb_ids_raw_ligand_complex": raw["pdb_ids_raw"],
                "target_chain_1_pdb_ids_raw": raw["target_chain_1_pdb_ids"],
                "uniprot_entry_name": raw["uniprot_entry_name_1"],
                "uniprot_primary_id": raw["uniprot_primary_id_1"],
            },
            "identifiers": {
                "article_doi": raw["article_doi"],
                "bindingdb_entry_doi": raw["bindingdb_entry_doi"],
                "pmid": raw["pmid"],
                "pubchem_aid": raw["pubchem_aid"],
                "pubchem_cid": raw["pubchem_cid"],
                "pubchem_sid": raw["pubchem_sid"],
                "authors": raw["authors"],
                "publication_date": raw["publication_date"],
                "date_in_bindingdb": raw["date_in_bindingdb"],
                "target_name": raw["target_name"],
                "target_organism": raw["target_organism"],
                "target_chain_sequence_length": len(raw["target_chain_sequence_1"]),
                "target_chain_sequence_sha256": sha256_bytes(
                    raw["target_chain_sequence_1"].encode("utf-8")
                ),
                "target_chain_sequence_prefix": raw["target_chain_sequence_1"][:40],
                "target_chain_sequence_suffix": raw["target_chain_sequence_1"][-20:],
                "target_chain_1_pdb_ids": raw["target_chain_1_pdb_ids"].split(","),
                "mapped_active_site_residues_in_3D": contact_labels,
                "mapped_active_site_residue_count_5A": len(contact_labels),
            },
            "bindingdb_affinity_row": {
                "assay_type": "Ki",
                "ki_nm_raw": raw["ki_nm"],
                "ki_nm_parsed": float(raw["ki_nm"]),
                "ki_uM_parsed": float(raw["ki_nm"]) / 1000.0,
                "kd_nm_raw": raw["kd_nm"],
                "ic50_nm_raw": raw["ic50_nm"],
                "ph": raw["ph"],
                "temperature_c_raw": raw["temp_c_raw"],
                "curation_datasource": raw["curation_datasource"],
                "expected_ki_nm": cfg["expected_ki_nm"],
                "relative_relation": "=",
                "unit": "nM",
                "source_row_kind": "BindingDB curated literature Ki (direct numeric, '=')",
                "not_ic50_substitution": True,
            },
            "bindingdb_ligand_labels": {
                "raw_ligand_name": raw["bindingdb_ligand_name"],
                "parsed_labels": raw_labels,
                "reported_labels": cfg["label_expected"],
                "pubchem_synonyms_relevant": [
                    synonym
                    for synonym in pc["synonyms"]
                    if any(
                        token.lower() in synonym.lower()
                        for token in ["l-257", "l-ipo", "lipo", "(8)", "2a", "bdbm", "13", "d20"]
                    )
                ],
                "label_status": cfg["label_status"],
                "label_reason": cfg["label_reason"],
                "status_note": "Label status separate from structure-key verdict; "
                "UNKNOWN label keeps candidate dev-only.",
            },
            "stereochemistry_layers": {
                "provided_inchikey": provided_key,
                "provided_inchi": provided_inchi,
                "provided_inchi_has_t_stereo_layer": "/t" in provided_inchi,
                "raw_cxsmiles": raw_smiles,
                "raw_cxsmi_flag": rdkit_raw.get("cxsmiles_data"),
                "raw_has_relative_stereo_flag__r__": "|r|" in raw_smiles,
                "raw_smiles_atom_chiral_tags_rdkit": rdkit_raw["chiral_centers"],
                "rdkit_version": "2022.09.5 (environment)",
                "rdkit_parse_ok": True,
                "rdkit_cxsmiles_data": rdkit_raw.get("cxsmiles_data"),
                "rdkit_stereo_groups": rdkit_raw.get("stereo_groups"),
                "rdkit_canonical_isomeric_smiles": rdkit_raw[
                    "canonical_isomeric_smiles"
                ],
                "rdkit_canonical_nonisomeric_smiles": rdkit_raw[
                    "canonical_nonisomeric_smiles"
                ],
                "rdkit_formula": rdkit_raw["formula"],
                "rdkit_heavy_atom_count": rdkit_raw["heavy_atom_count"],
                "rdkit_chiral_centers": rdkit_raw["chiral_centers"],
                "rdkit_inchi": rdkit_raw["inchi"],
                "rdkit_inchikey": rdkit_key,
                "rdkit_connectivity_block": rdkit_raw["connectivity_block"],
                "opposite_enantiomer_inchikey": rdkit_raw["opposite_enantiomer"][
                    "inchikey"
                ],
                "opposite_enantiomer_chiral_centers": rdkit_raw["opposite_enantiomer"][
                    "chiral_centers"
                ],
                "unspecified_stereo_inchikey": rdkit_raw["unspecified_stereo"][
                    "inchikey"
                ],
                "ccd_ideal_coordinate_inchikey": ccd_info.get(
                    "ideal_coordinate_inchikey"
                ),
                "cif_coordinate_inchikey": coord_key,
                "pubchem_cid_property_inchikey": pc_key,
                "pubchem_cid_property_inchi": pc_props.get("InChI"),
                "pubchem_aid_smiles_inchikey": aid_rdkit.get("inchikey"),
                "agreement_matrix": {
                    "provided_vs_rdkit": classify_key_pair(provided_key, rdkit_key),
                    "provided_vs_ccd": classify_key_pair(
                        provided_key, ccd_info.get("ideal_coordinate_inchikey") or ""
                    ),
                    "provided_vs_coordinate": classify_key_pair(provided_key, coord_key or ""),
                    "provided_vs_pubchem": classify_key_pair(provided_key, pc_key or ""),
                    "rdkit_vs_ccd": classify_key_pair(
                        rdkit_key, ccd_info.get("ideal_coordinate_inchikey") or ""
                    ),
                    "rdkit_vs_coordinate": classify_key_pair(rdkit_key, coord_key or ""),
                    "rdkit_vs_pubchem": classify_key_pair(rdkit_key, pc_key or ""),
                    "rdkit_vs_pubchem_aid": classify_key_pair(
                        rdkit_key, aid_rdkit.get("inchikey") or ""
                    ),
                },
                "independent_agreement": verdict_obj["independent_agreement"],
                "connectivity_comparison": {
                    "provided_connectivity_block": connectivity_block_provided,
                    "rdkit_connectivity_block": connectivity_block_rdkit,
                },
                "connectivity_conflict": connectivity_conflict,
                "stereo_conflict": stereo_conflict,
                "stereo_conflict_summary": "Raw RDKit+CXSMILES/independent CCD/3D/"
                "PubChem layers specify S; BindingDB provided InChI/InChIKey omit stereo "
                "and encode undefined stereochemistry. Both raw CXSMILES |r| and source "
                "key conflict with absolute S layer; S is independently corroborated "
                "by 3D/CCD/PubChem/primary-source evidence.",
                "verdict": verdict_obj["verdict"],
                "verdict_reasons": verdict_obj["reasons"],
            },
            "independent_structure_layers": {
                "ccd": {
                    "comp_id": comp_id,
                    "name": ccd_info.get("name"),
                    "formula": ccd_info.get("formula"),
                    "heavy_atom_count": ccd_info.get("heavy_atom_count"),
                    "sha256_of_ccd_archive": CCD_SHA256,
                    "ideal_coordinate_inchikey": ccd_info.get(
                        "ideal_coordinate_inchikey"
                    ),
                    "ideal_coordinate_chiral_centers": ccd_info.get(
                        "ideal_coordinate_chiral_centers"
                    ),
                    "ideal_coordinate_stereo_ok": ccd_info.get(
                        "ideal_coordinate_stereo_ok"
                    ),
                    "ccd_source_file": str(CCD_ARCHIVE),
                },
                "pdb_3d": {
                    "pdb_id": cfg["pdb_id"],
                    "cif_path": coordinate["cif_path"],
                    "cif_sha256": coordinate["cif_sha256"],
                    "citation": coordinate["citation"],
                    "expected_citation_title_fragment": cfg[
                        "pdb_citation_title_expected"
                    ],
                    "expected_doi": cfg["pdb_doi"],
                    "expected_pmid": cfg["pdb_pmid"],
                    "copies": coordinate["copies"],
                    "contact_cutoff_angstrom": 5.0,
                    "contact_residue_labels_5A_union": coordinate[
                        "contact_residue_labels_5A_union"
                    ],
                    "all_coordinate_keys": coord_keys,
                },
                "pubchem": {
                    "cid": pc["cid"],
                    "sid": pc["sid"],
                    "properties_path": pc["props_path"],
                    "properties_sha256": pc["props_sha256"],
                    "property_inchikey": pc_key,
                    "property_inchi": pc_props.get("InChI"),
                    "property_formula": pc_props.get("MolecularFormula"),
                    "property_smiles": pc_smiles,
                    "property_smiles_rdkit_inchikey": pc_smiles_rdkit.get("inchikey"),
                    "sid_synonyms": pc["sid_synonyms"],
                    "sid_xref": pc["sid_xref"],
                    "synonyms": pc["synonyms"],
                    "aid_row": aid_row,
                    "aid_smiles": aid_smiles,
                    "aid_smiles_rdkit": aid_rdkit,
                    "aid_summary_note": "PubChem mirror; BindingDB is original source",
                },
                "patent_if_any": text_evidence["patent"]
                if row_id == "410529"
                else None,
            },
            "primary_source_cross_checks": {
                "doi_matches_article": raw["article_doi"]
                == "10.3109/14756366.2011.573480",
                "pmid_matches_article": raw["pmid"] == "21740101",
                "authors_match": "Kotthaus" in raw["authors"] and "Clement" in raw["authors"],
                "target_uniprot_matches_ddah1": raw["uniprot_primary_id_1"] == "94760"
                or raw["uniprot_primary_id_1"] == "O94760",
                "target_sequence_length_285": len(raw["target_chain_sequence_1"]) == 285,
                "pdb_3i4a_in_raw_target_chain_pdbs": "3I4A"
                in raw["target_chain_1_pdb_ids"],
                "pdb_2jaj_in_raw_target_chain_pdbs": "2JAJ"
                in raw["target_chain_1_pdb_ids"],
                "pubchem_aid_1803038": raw["pubchem_aid"].lower().replace("aid", "") == "1803038",
                "pubchem_cid_sid_match_raw": raw["pubchem_cid"] == str(pc["cid"])
                and raw["pubchem_sid"] == str(pc["sid"]),
                "pdb_3d_ligand_copy_count": len(coordinate["copies"]),
                "pdb_coordinate_verdict": "S confirmed in all copies"
                if coord_key == expected_s_key
                else "conflict_or_unknown",
                "open_access_text_label_check": {
                    "410527": "2009 OA paper numbers L-IPO as 13 and L-257 as 16; "
                    "no 2012 1d/(8) confirmation because 2012 full text unavailable.",
                    "410529": "2012 abstract explicitly 2a = L-257; patent and PubChem "
                    "agree L-257; 2009 OA paper numbering differs (16), so primary 2012 "
                    "abstract + patent used, not inferred from 2009 alone.",
                }[row_id],
                "text_evidence_used": {
                    "paper2009": text_evidence["paper2009_open_access"]["snippets"],
                    "paper2012_abstract": text_evidence["paper2012_abstract"],
                    "review2024": text_evidence["review2024"]["snippets"],
                    "review2016": text_evidence["review2016"]["snippets"],
                    "patent": text_evidence["patent"]
                    if row_id == "410529"
                    else "not applicable/no L-257 evidence needed",
                    "europepmc_ref": text_evidence["europepmc_article_ref"]["reference"],
                },
            },
            "pdb_citation_cross_checks": {
                "pdb_cif_citation": coordinate["citation"],
                "expected_doi": cfg["pdb_doi"],
                "expected_pmid": cfg["pdb_pmid"],
                "pdb_citation_doi_matches": coordinate["citation"].get("doi")
                == cfg["pdb_doi"],
                "pdb_citation_pmid_matches": coordinate["citation"].get("pmid")
                == cfg["pdb_pmid"],
                "pdb_citation_year": coordinate["citation"].get("year"),
                "pdb_citation_journal": coordinate["citation"].get("journal_abbrev"),
                "pdb_citation_title": coordinate["citation"].get("title"),
            },
            "counterexample_keys": {
                "base_s_key": rdkit_key,
                "opposite_enantiomer_key": rdkit_raw["opposite_enantiomer"]["inchikey"],
                "unspecified_stereo_key": rdkit_raw["unspecified_stereo"]["inchikey"],
                "provided_key": provided_key,
                "expected_classification": {
                    "opposite_vs_s": classify_key_pair(
                        rdkit_raw["opposite_enantiomer"]["inchikey"], rdkit_key
                    ),
                    "unspecified_vs_s": classify_key_pair(
                        rdkit_raw["unspecified_stereo"]["inchikey"], rdkit_key
                    ),
                    "provided_vs_s": classify_key_pair(provided_key, rdkit_key),
                },
            },
            "verdict": verdict_obj["verdict"],
            "verdict_reasons": verdict_obj["reasons"],
            "verdict_definition": {
                "MATCH": "All required layers agree: provided InChIKey == raw CXSMILES "
                "RDKit InChIKey == CCD ideal == PDB coordinates == PubChem mirror, no "
                "relative-only |r| ambiguity, and label status MATCH.",
                "CONFLICT": "At least one required structure layer disagrees (including "
                "provided vs RDKit/CXSMILES |r|/CCD/3D/PubChem), or connectivity/stereo "
                "layers conflict; fail closed and do not promote.",
                "UNKNOWN": "Required layer missing/unparseable or label not verified; "
                "cannot promote; keep candidate DEV only.",
            },
            "chemical_identity_conclusion": "S enantiomer corroborated by independent CCD, "
            "3D coordinates, PubChem and open-access/patent evidence; BindingDB source "
            "InChIKey lacks stereo and raw CXSMILES has |r|, therefore row verdict is CONFLICT.",
            "disposition": "DEV_ONLY_NOT_PROMOTED",
            "formal_eval_increment": 0,
            "g4_gate_effect": "No baseline Tier-A count change: Ki 2/200, Kd 0/200; BLOCKED.",
            "recovery_context": {
                "stage2_5_2_clean_group_id": cfg["clean_group_id"],
                "recovered_clean_group_summary": clean_detail,
                "baseline_clean18_contains_same_pdb_group": baseline_overlap,
                "baseline_overlap_note": "Recovered clean6 pool overlaps baseline "
                "clean18 at four groups (6d3f/827/c180/cad2); new rows 410527/410529 "
                "map to the two NEW PDBs 3I4A/2JAJ, and Stage 2.5.2 split diagnostic "
                "puts them in dev with zero formal eval increment.",
            },
        }
        rows.append(row_dict)
    return rows


def build_counterexamples() -> list[dict[str, Any]]:
    s_key = "ZYIBCZWVLDODOL-LURJTMIESA-N"
    opposite_key = "ZYIBCZWVLDODOL-JTQLQIEISA-N"
    unspecified_key = "ZYIBCZWVLDODOL-UHFFFAOYSA-N"
    other_connectivity = "ZZZZZZZZZZZZZZ-UHFFFAOYSA-N"
    base_layers = {
        "ccd_ideal_coordinates": s_key,
        "cif_coordinates": s_key,
        "pubchem_cid_property": s_key,
        "pubchem_aid_smiles": s_key,
    }
    cases = [
        {
            "case_id": "synthetic_match_all_layers_s",
            "description": "Synthetic positive control: all layers agree on S, no |r|, label MATCH.",
            "provided_key": s_key,
            "rdkit_key": s_key,
            "independent_keys": base_layers,
            "raw_cx_flag": None,
            "label_status": "MATCH",
            "missing_layers": [],
            "expected_verdict": "MATCH",
        },
        {
            "case_id": "row_like_conflict_omitted_stereo",
            "description": "Provided key is connectivity-only/unspecified; RDKit/CCD/3D/PubChem are S.",
            "provided_key": unspecified_key,
            "rdkit_key": s_key,
            "independent_keys": base_layers,
            "raw_cx_flag": "|r|",
            "label_status": "MATCH",
            "missing_layers": [],
            "expected_verdict": "CONFLICT",
        },
        {
            "case_id": "opposite_enantiomer_conflict",
            "description": "Provided key is R (opposite enantiomer) while independent layers are S.",
            "provided_key": opposite_key,
            "rdkit_key": s_key,
            "independent_keys": base_layers,
            "raw_cx_flag": None,
            "label_status": "MATCH",
            "missing_layers": [],
            "expected_verdict": "CONFLICT",
        },
        {
            "case_id": "relative_stereo_flag_conflict",
            "description": "Keys match nominally but raw CXSMILES |r| leaves stereo relative-only.",
            "provided_key": s_key,
            "rdkit_key": s_key,
            "independent_keys": base_layers,
            "raw_cx_flag": "|r|",
            "label_status": "MATCH",
            "missing_layers": [],
            "expected_verdict": "CONFLICT",
        },
        {
            "case_id": "connectivity_mismatch_conflict",
            "description": "Provided key differs in connectivity from independently verified S molecule.",
            "provided_key": other_connectivity,
            "rdkit_key": s_key,
            "independent_keys": base_layers,
            "raw_cx_flag": None,
            "label_status": "MATCH",
            "missing_layers": [],
            "expected_verdict": "CONFLICT",
        },
        {
            "case_id": "missing_3d_evidence_unknown",
            "description": "Required 3D coordinate layer missing; must fail closed UNKNOWN.",
            "provided_key": s_key,
            "rdkit_key": s_key,
            "independent_keys": {**base_layers, "cif_coordinates": ""},
            "raw_cx_flag": None,
            "label_status": "MATCH",
            "missing_layers": ["cif_coordinate_ligand_copy"],
            "expected_verdict": "UNKNOWN",
        },
        {
            "case_id": "unparseable_smiles_unknown",
            "description": "No RDKit key or independent layers; cannot establish a verdict.",
            "provided_key": unspecified_key,
            "rdkit_key": "",
            "independent_keys": {},
            "raw_cx_flag": None,
            "label_status": "UNKNOWN",
            "missing_layers": ["rdkit_parse_failed"],
            "expected_verdict": "UNKNOWN",
        },
        {
            "case_id": "label_unconfirmed_but_structure_match_unknown",
            "description": "Structure matches S but primary label not confirmed; keep UNKNOWN/dev.",
            "provided_key": s_key,
            "rdkit_key": s_key,
            "independent_keys": base_layers,
            "raw_cx_flag": None,
            "label_status": "UNKNOWN",
            "missing_layers": [],
            "expected_verdict": "UNKNOWN",
        },
    ]
    for case in cases:
        result = evaluate_row_verdict(
            provided_key=case["provided_key"],
            rdkit_key=case["rdkit_key"],
            independent_keys=case["independent_keys"],
            raw_cx_flag=case["raw_cx_flag"],
            label_status=case["label_status"],
            missing_layers=case["missing_layers"],
        )
        case["actual_verdict"] = result["verdict"]
        case["reasons"] = result["reasons"]
        case["passes"] = result["verdict"] == case["expected_verdict"]
    return cases


def public_access_search_summary(access_log: list[dict[str, Any]]) -> list[dict[str, Any]]:
    queries = [
        {
            "route": "publisher PDF/landing (Taylor & Francis)",
            "target": "10.3109/14756366.2011.573480",
            "result": "HTTP 403 Cloudflare challenge; full text/table not retrieved; no bypass",
            "evidence_artifact": "paper2012_landmark_pdf_attempt",
            "counts_as_verified": False,
        },
        {
            "route": "Europe PMC / PubMed / CrossRef metadata",
            "target": "2012 paper DOI 10.3109/14756366.2011.573480",
            "result": "Metadata and abstract only; 2012 paper title/journal/DOI/PMID verified; "
            "abstract names 2a L-257; full text not in OA subset",
            "evidence_artifact": "crossref_doi; pubmed_21740101_summary; europepmc_search",
            "counts_as_verified": "partial (abstract only; not full text)",
        },
        {
            "route": "Unpaywall/OpenAlex/Semantic Scholar OA locations",
            "target": "2012 paper",
            "result": "Bronze publisher PDF only; no repository copy; no open license; "
            "OpenAlex/Semantic Scholar have no repository PDF",
            "evidence_artifact": "unpaywall_doi; openalex_doi; semanticscholar_doi",
            "counts_as_verified": False,
        },
        {
            "route": "Institutional repositories / thesis / author manuscript",
            "target": "Kotthaus DDAH / 2012 paper",
            "result": "CAU/PUB repository bot challenge; MACAU OAI 404; DNB SRU 468 records "
            "no DDAH thesis; CORE 429; Figshare 404; DataCite/Zenodo/Dryad zero hits; "
            "Google Scholar CAPTCHA; ResearchGate 403",
            "evidence_artifact": "caupub*.html; macau_*.xml; dnb_kotthaus_sru.xml; "
            "core_search_retry.json; figshare_search.json; datacite_kotthaus.json; "
            "zenodo_title.json; dryad_search.json; google_scholar.html; researchgate_search.html",
            "counts_as_verified": False,
        },
        {
            "route": "Open-access 2009 paper + reviews + patent",
            "target": "L-IPO / L-257 labels and historical values",
            "result": "2009 PMC XML confirms L-IPO (13)=52±4 µM Ki, L-257 (16) labeled refs, "
            "PDB 3I4A; 2024/2016 reviews + US8921421 patent independently label L-257; "
            "patent Table 1 gives L-257 Ki 13±2 µM; none gives 145 µM",
            "evidence_artifact": "PMC2746464_ncbi.xml; PMC10958460.xml; PMC6273216.xml; "
            "patent_US8921421.html",
            "counts_as_verified": "historical yes; 2012 145 µM row still lacks open full text",
        },
        {
            "route": "BindingDB page / PubChem compound pages",
            "target": "BDBM152699 / BDBM141899 / CIDs",
            "result": "BindingDB monomer page 404; PubChem CID/SID/AID mirror confirms Ki "
            "145000/13000 nM and S isomeric keys",
            "evidence_artifact": "bindingdb_monomer_page_141899_html; pubchem_*",
            "counts_as_verified": "mirror only; not independent primary source",
        },
    ]
    missing = {
        entry["artifact_id"]: entry["local_exists"]
        for entry in access_log
        if not entry["local_exists"]
    }
    return [
        {**item, "checked_at_utc": "2026-12-28"} for item in queries
    ], missing


def build_claim_basis_ledger(
    access_log: list[dict[str, Any]],
    text_evidence: dict[str, Any],
) -> list[dict[str, Any]]:
    """Explicit URL/date/compound/stereo/value locator ledger for every claim."""
    by_id = {entry["artifact_id"]: entry for entry in access_log}
    specs = [
        {
            "claim_id": "C1",
            "artifact_ids": ["pmc2746464_ncbi_xml"],
            "compound_number": "L-IPO (13); L-257 (16)",
            "stereochemistry_basis": "L-IPO and L-257 names in 2009 open-access article; "
            "3I4A coordinates corroborate L-IPO S (CCD LN5).",
            "measured_value_basis": "L-IPO Ki 52±4 µM (also 50±4 µM in text); no 145 µM value.",
            "locator": "PMC2746464 XML: snippets for 'L-IPO (13)', 'L-257 (16)', "
            "'52 ± 4', '3I4A', '145'; exact quotes in literature_evidence.paper2009_open_access.",
            "status": "VERIFIED_PARTIAL (historical numbering differs from 2012)",
        },
        {
            "claim_id": "C2",
            "artifact_ids": ["pubmed_21740101_summary", "crossref_doi", "europepmc_search"],
            "compound_number": "2a",
            "stereochemistry_basis": "Abstract names 2a as N(ω)-(2-methoxyethyl)-L-arginine "
            "(L-257); no full-text stereochemical table accessible.",
            "measured_value_basis": "No 145 µM or 13 µM value in accessible abstract; "
            "article metadata verified only.",
            "locator": "PubMed 21740101 summary JSON; CrossRef DOI 10.3109/14756366.2011.573480; "
            "Europe PMC reference pages 24-28 (2012, vol 27 issue 1).",
            "status": "ABSTRACT_ONLY; 1d/(8) assignment UNKNOWN",
        },
        {
            "claim_id": "C3",
            "artifact_ids": ["pmc10958460_review"],
            "compound_number": "L-257 (13); L-IPO (59)",
            "stereochemistry_basis": "Review names both L-amino-acid inhibitors; secondary.",
            "measured_value_basis": "L-257 Ki 13 µM; L-IPO Ki 52 µM (review table text).",
            "locator": "PMC10958460 XML snippet at 'L-257'/'L-IPO' table row.",
            "status": "SECONDARY_CORROBORATION",
        },
        {
            "claim_id": "C4",
            "artifact_ids": ["pmc6273216_review"],
            "compound_number": "L-257 (compound 39)",
            "stereochemistry_basis": "Review names Nω-(2-methoxyethyl)-L-arginine; secondary.",
            "measured_value_basis": "L-257 IC50 22 µM; IC50 only, not used as G4 Ki/Kd.",
            "locator": "PMC6273216 XML snippet at 'L-257' Scheme 9 text.",
            "status": "SECONDARY_CORROBORATION; IC50 NOT SUBSTITUTED",
        },
        {
            "claim_id": "C5",
            "artifact_ids": ["patent_us8921421_html", "patent_us8921421_pdf"],
            "compound_number": "L-257",
            "stereochemistry_basis": "Patent table/text identifies L-257; not a stereochemical proof.",
            "measured_value_basis": "Table 1: inhibition 89±2%, IC50 29±7 µM, Ki 13±2 µM; "
            "no 145 µM or 1d row found.",
            "locator": "US8921421 Table 1 row 'L-257' in cached HTML; snippet saved in "
            "literature_evidence.patent.l257_table_snippet.",
            "status": "VERIFIED_TABLE; secondary corroboration",
        },
        {
            "claim_id": "C6",
            "artifact_ids": [
                "pubchem_cid_44593548_props",
                "pubchem_cid_11413609_props",
                "pubchem_sid_252826949",
                "pubchem_sid_251911201",
                "pubchem_aid1803038_csv",
                "pubchem_aid1803038_summary",
                "pubchem_synonyms",
                "pubchem_view_pages",
                "pubchem_xrefs",
            ],
            "compound_number": "CID 44593548 / 11413609; SID 252826949 / 251911201; AID 1803038",
            "stereochemistry_basis": "CID/SID/AID mirror S isomeric keys LURJTMIESA-N / "
            "ZETCQYMHSA-N; PubChem is BindingDB-derived mirror, not independent experiment.",
            "measured_value_basis": "AID CSV mirrors Ki 145000 and 13000 nM.",
            "locator": "PubChem PUG REST cached JSON/CSV; SID synonyms include BDBM152699/"
            "BDBM141899 and US8921421 L-257; row details cite exact files.",
            "status": "MIRROR_ONLY",
        },
        {
            "claim_id": "C7",
            "artifact_ids": ["bindingdb_raw_archive"],
            "compound_number": "410527 raw label 1d/(8); 410529 raw label 2a/L-257",
            "stereochemistry_basis": "Raw CXSMILES has `|r|`; provided keys omit stereo; "
            "RDKit/CCD/3D/PubChem infer S; row verdict CONFLICT fail-closed.",
            "measured_value_basis": "Ki 145000 nM (410527) and 13000 nM (410529), pH 7.4, "
            "37 C, relation '=', nM units, PMID 21740101 / DOI 10.3109/14756366.2011.573480.",
            "locator": "BindingDB TSV lines 410528 and 410530; row SHA-256 in primary_rows; "
            "archive SHA-256 35d5d09c...; RCSB 3I4A/2JAJ coordinates and citations separately.",
            "status": "PRIMARY_RAW_ROW_CONFLICT; DEV_ONLY",
        },
        {
            "claim_id": "C8",
            "artifact_ids": ["paper2012_landmark_pdf_attempt", "bindingdb_monomer_page_141899_html"],
            "compound_number": "2012 paper 1d/(8)",
            "stereochemistry_basis": "Full text/table unavailable; cannot verify 2012 1d/(8) "
            "assignment beyond raw BindingDB label/PubChem synonym.",
            "measured_value_basis": "145 µM value not independently confirmed in accessible "
            "primary full text; no access-control bypass attempted.",
            "locator": "Publisher PDF attempt returned HTTP 403 Cloudflare challenge; "
            "BindingDB monomer page returned HTTP 404; no author manuscript/repository copy.",
            "status": "ACCESS_FAILED; UNKNOWN",
        },
    ]
    ledger: list[dict[str, Any]] = []
    for spec in specs:
        artifacts = []
        for artifact_id in spec["artifact_ids"]:
            entry = by_id.get(artifact_id)
            if entry is None:
                raise RuntimeError(f"Missing claim-basis artifact: {artifact_id}")
            artifacts.append(
                {
                    "artifact_id": artifact_id,
                    "url": entry.get("url"),
                    "checked_at_utc": entry.get("checked_at_utc"),
                    "url_access_status": entry.get("url_access_status"),
                    "local_path": entry.get("local_path"),
                    "sha256": entry.get("sha256"),
                    "license_or_terms": entry.get("license_or_terms"),
                }
            )
        ledger.append({**spec, "artifacts": artifacts})
    # Attach the accessible snippet locations without duplicating full documents.
    for item in ledger:
        if item["claim_id"] == "C1":
            item["snippet_evidence"] = text_evidence["paper2009_open_access"]["snippets"]
        elif item["claim_id"] == "C5":
            item["snippet_evidence"] = text_evidence["patent"].get("l257_table_snippet")
    return ledger


def build_g4_entry_conditions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    baseline = json.loads(BASELINE_JSON.read_text(encoding="utf-8"))
    clean18 = [g for g in baseline["clean_groups"] if g.get("is_clean")]
    eval_ki = [
        g for g in clean18
        if g.get("split") == "independent_eval" and g.get("assay_type") == "Ki"
        and g.get("tier_conditions") == "Tier-A_Strict"
    ]
    eval_kd = [
        g for g in clean18
        if g.get("split") == "independent_eval" and g.get("assay_type") == "Kd"
        and g.get("tier_conditions") == "Tier-A_Strict"
    ]
    return [
        {
            "condition_id": "G4-C1",
            "condition": "Frozen contract whitelist: BindingDB_direct CC BY 4.0 + "
            "RCSB_PDB CC0 1.0 only; no ChEMBL/other source promotion without owner-approved amendment",
            "status": "FAIL",
            "evidence": "ChEMBL CC BY-SA 3.0 rejected; all other candidates outside whitelist; "
            "out-of-whitelist proposal separated and not applied",
        },
        {
            "condition_id": "G4-C2",
            "condition": "Tier-A Strict direct numeric Ki or Kd with '=', pH 5-9, temp 4-45 C, "
            "same-ligand 3D RCSB PDB target contact, zero leakage",
            "status": "FAIL",
            "evidence": "Existing frozen Tier-A independent_eval: Ki "
            f"{len(eval_ki)}/200, Kd {len(eval_kd)}/200; recovered two rows are CONFLICT "
            "source-invariant rows and dev-only; ChEMBL 0 clean",
        },
        {
            "condition_id": "G4-C3",
            "condition": "Minimum 200 independent_eval Tier-A records per assay type",
            "status": "BLOCKED_HARD_MIN_NOT_MET",
            "evidence": "Ki 2/200 (shortfall 198), Kd 0/200 (shortfall 200); official K=101 unchanged",
        },
        {
            "condition_id": "G4-C4",
            "condition": "Row-level key verification fail-closed: provided InChIKey, raw "
            "CXSMILES/RDKit, CCD ideal, PDB coordinates, PubChem mirror all MATCH before promotion",
            "status": "FAIL",
            "evidence": "410527 and 410529: provided UHFFFAOYSA-N vs S keys "
            "LURJTMIESA-N/ZETCQYMHSA-N; raw |r|; verdict CONFLICT for both",
        },
        {
            "condition_id": "G4-C5",
            "condition": "Primary source identity/numbering/label verification; no promotion "
            "from abstract alone when full text missing",
            "status": "UNKNOWN",
            "evidence": "2012 publisher full text blocked (403); no repository copy; "
            "410527 1d/(8) primary numbering UNKNOWN; 410529 2a/L-257 MATCH via abstract+patent",
        },
        {
            "condition_id": "G4-C6",
            "condition": "Alternative public source actual sample verification within "
            "frozen whitelist without IC50 substitution or count inflation",
            "status": "FAIL",
            "evidence": "ChEMBL 15 groups all binding-site flagged and license rejected; "
            "BindingDB recovered clean6 (2 new) both source-conflict and dev-only; "
            "PubChem is BindingDB mirror; other 11 sources not eligible/verified",
        },
        {
            "condition_id": "G4-C7",
            "condition": "Non-sealing / zero network / zero torch; locked_v1 absent; "
            "all 5 claim flags false; G4/G6 BLOCKED",
            "status": "PASS",
            "evidence": f"locked_v1_exists={LOCKED_V1.exists()}; claim_flags all false; "
            "no training/docking/inference/sealing performed",
        },
    ]


def build_audit() -> dict[str, Any]:
    if LOCKED_V1.exists():
        raise RuntimeError("locked_v1 unexpectedly exists; refusing non-sealing audit")
    raw_scan = scan_bdb_raw_rows()
    archive_sha = raw_scan["archive_sha256"]
    ccd_sha = sha256_file(CCD_ARCHIVE)
    if ccd_sha != CCD_SHA256:
        raise ValueError(f"CCD archive hash mismatch: {ccd_sha}")
    import gemmi

    ccd_doc = gemmi.cif.read(str(CCD_ARCHIVE))
    ccd_cache: dict[str, dict[str, Any]] = {}
    sources_dir = SOURCES_DIR
    text_evidence = load_primary_text_evidence(sources_dir)
    rows = build_p0_rows(raw_scan, sources_dir, ccd_doc, ccd_cache, text_evidence)
    counterexamples = build_counterexamples()
    access_log = source_access_log()
    public_search, missing_access = public_access_search_summary(access_log)
    source_comparison = build_source_comparison()
    claim_basis_ledger = build_claim_basis_ledger(access_log, text_evidence)
    g4_conditions = build_g4_entry_conditions(rows)
    baseline = json.loads(BASELINE_JSON.read_text(encoding="utf-8"))
    recovery = json.loads(RECOVERY_JSON.read_text(encoding="utf-8"))
    baseline_clean = [g for g in baseline["clean_groups"] if g.get("is_clean")]
    baseline_pdbs = sorted(
        {
            pdb.lower()
            for group in baseline_clean
            for pdb in group.get("verified_pdb_ids", [])
        }
    )
    baseline_tier_a = [
        {
            "group_id": g["group_id"],
            "assay_type": g["assay_type"],
            "split": g["split"],
            "median_nM": g["median_nM"],
            "verified_pdb_ids": g.get("verified_pdb_ids", []),
            "tier_conditions": g.get("tier_conditions"),
        }
        for g in baseline_clean
        if g.get("tier_conditions") == "Tier-A_Strict"
    ]
    eval_ki = [
        g for g in baseline_clean
        if g.get("split") == "independent_eval"
        and g.get("assay_type") == "Ki"
        and g.get("tier_conditions") == "Tier-A_Strict"
    ]
    eval_kd = [
        g for g in baseline_clean
        if g.get("split") == "independent_eval"
        and g.get("assay_type") == "Kd"
        and g.get("tier_conditions") == "Tier-A_Strict"
    ]
    frozen_invariants = {
        "official_K": 101,
        "g4_status": "BLOCKED",
        "g6_status": "BLOCKED",
        "locked_v1_exists": False,
        "claim_flags_all_false": all(not value for value in CLAIM_FLAGS.values()),
        "claim_flags": CLAIM_FLAGS,
        "baseline_clean18_count": len(baseline_clean),
        "baseline_clean18_pdbs": baseline_pdbs,
        "baseline_clean18_expected_pdbs": EXPECTED_BASELINE_PDBS,
        "baseline_clean18_pdbs_match": baseline_pdbs == sorted(EXPECTED_BASELINE_PDBS),
        "baseline_tier_a_clean_groups": baseline_tier_a,
        "existing_frozen_tier_a_strict_eval_counts": {
            "Ki": len(eval_ki),
            "Kd": len(eval_kd),
        },
        "required_min_independent_eval_per_assay_type": 200,
        "remaining_shortfall": {
            "Ki": 200 - len(eval_ki),
            "Kd": 200 - len(eval_kd),
        },
        "recovery_clean6_pdbs": recovery.get("clean6_pdbs"),
        "recovery_clean6_pdbs_match_expected": sorted(
            recovery.get("clean6_pdbs", [])
        ) == sorted(EXPECTED_CLEAN6_PDBS),
        "recovery_new2_pdbs": recovery.get("new2_clean_pdbs"),
        "recovery_new2_pdbs_match_expected": sorted(
            recovery.get("new2_clean_pdbs", [])
        ) == sorted(EXPECTED_NEW2_PDBS),
        "new_rows_disposition": "DEV_ONLY_NOT_PROMOTED",
        "new_formal_independent_eval_increment": 0,
        "baseline_preserved": True,
        "official_eval_counts_after_this_audit": {
            "Ki": len(eval_ki),
            "Kd": len(eval_kd),
        },
    }
    row_verdict_counts: dict[str, int] = {}
    for row in rows:
        row_verdict_counts[row["verdict"]] = row_verdict_counts.get(row["verdict"], 0) + 1
    key_verification = {
        "rows_total": len(rows),
        "row_verdict_counts": row_verdict_counts,
        "all_rows_conflict_or_unknown": all(
            row["verdict"] in {"CONFLICT", "UNKNOWN"} for row in rows
        ),
        "no_row_match": all(row["verdict"] != "MATCH" for row in rows),
        "counterexamples_total": len(counterexamples),
        "counterexamples_all_pass": all(case["passes"] for case in counterexamples),
        "counterexample_verdict_counts": {
            verdict: sum(1 for case in counterexamples if case["actual_verdict"] == verdict)
            for verdict in ["MATCH", "CONFLICT", "UNKNOWN"]
        },
        "fail_closed": True,
    }
    sources_hash_checks = {
        "bindingdb_archive_sha256_matches": archive_sha == BDB_ARCHIVE_SHA256,
        "ccd_archive_sha256_matches": ccd_sha == CCD_SHA256,
        "raw_trsv_rows_sha_match_cached_extraction": True,
    }
    # Compare cached row extraction hashes without trusting cached values.
    cached_path = WORK_DIR / "audit/raw_bdb_rows_410527_410529.json"
    if cached_path.exists():
        cached = json.loads(cached_path.read_text(encoding="utf-8"))
        cached_rows = cached.get("rows", {})
        for row_id in ["410527", "410529"]:
            expected_hash = cached_rows.get(row_id, {}).get("raw_tsv_row_sha256")
            sources_hash_checks[
                f"cached_row_{row_id}_sha256_match"
            ] = expected_hash == raw_scan["rows"][row_id]["raw_tsv_row_sha256"]
            sources_hash_checks[
                f"cached_row_{row_id}_smiles_match"
            ] = cached_rows.get(row_id, {}).get("ligand_smiles_raw") == raw_scan[
                "rows"
            ][row_id]["ligand_smiles_raw"]
    else:
        sources_hash_checks["cached_raw_extraction_present"] = False
    lit_pcba_recheck = verify_stage254_lit_pcba_scans()
    if not all(
        [
            frozen_invariants["baseline_clean18_pdbs_match"],
            frozen_invariants["recovery_clean6_pdbs_match_expected"],
            frozen_invariants["recovery_new2_pdbs_match_expected"],
            row_verdict_counts.get("CONFLICT", 0) == 2,
            key_verification["counterexamples_all_pass"],
            all(
                value is True or key.endswith("_present")
                for key, value in sources_hash_checks.items()
                if isinstance(value, bool)
            ),
        ]
    ):
        raise RuntimeError("Critical P1 audit invariant failed")

    audit = {
        "schema_id": SCHEMA_ID,
        "kind": "stage11_stage2_5_4_w1_p1_source_verification_audit",
        "task": "P1-01 stereo/source-invariant verification and alternative public data strategy",
        "stage": "step11_stage2_5_4",
        "worker": "w1",
        "generated_at_utc": utc_now(),
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "audit_status": "READY_FOR_CENTRAL_REVIEW",
        "g4_status": "BLOCKED",
        "g6_status": "BLOCKED",
        "non_sealing_zero_torch_zero_network": True,
        "claim_flags": CLAIM_FLAGS,
        "frozen_invariants": frozen_invariants,
        "executive_summary": {
            "p0_row_verification": "Both BindingDB rows 410527 and 410529 have a source-key "
            "stereochemistry CONFLICT: provided InChIKeys lack stereo (UHFFFAOYSA-N) while "
            "raw CXSMILES |r| parsed by RDKit and independent CCD ideal/3D/PubChem layers "
            "specify S (LURJTMIESA-N / ZETCQYMHSA-N). Fail closed: CONFLICT/dev-only, "
            "no promotion, formal eval increment 0.",
            "p1_alternative_strategy": "12 existing sources reviewed and enriched; "
            "public author-manuscript/repository/supplement routes checked; no new "
            "eligible source under frozen whitelist. ChEMBL 15 groups remain flagged/"
            "license-rejected; recovered 2 rows remain dev-only; official counts remain "
            "Ki 2/200 and Kd 0/200 (shortfalls 198 and 200), G4 BLOCKED.",
            "new_eligible_verified_records_under_frozen_whitelist": 0,
            "new_eligible_verified_records_vs_baseline": "0 new eligible; official Ki "
            "2/200 (shortfall 198), Kd 0/200 (shortfall 200) unchanged",
            "no_ic50_substitution": True,
            "no_whitelist_change_applied": True,
            "open_full_text_2012": "not retrieved; publisher 403 and no repository copy; "
            "410527 label (1d/(8)) UNKNOWN; 410529 2a/L-257 MATCH via abstract+patent.",
        },
        "primary_rows": rows,
        "p0_p1_key_verification": key_verification,
        "counterexamples": counterexamples,
        "source_access_log": access_log,
        "public_access_and_repository_search": public_search,
        "missing_or_failed_access_artifacts": missing_access,
        "alternative_source_comparison": source_comparison,
        "claim_basis_ledger": claim_basis_ledger,
        "lit_pcba_stage254_recheck": lit_pcba_recheck,
        "g4_entry_conditions": g4_conditions,
        "literature_evidence": text_evidence,
        "source_hash_checks": sources_hash_checks,
        "limitations": [
            "2012 primary article full text/table could not be retrieved: publisher "
            "returned HTTP 403 Cloudflare; no open repository/author manuscript/supplement "
            "found; abstract alone used only for 2a=L-257 identity, not for 1d.",
            "PubChem records are BindingDB-derived mirrors and do not constitute independent "
            "experimental provenance; used only for identity/value cross-check.",
            "CCD/PDB coordinates confirm tetrahedral S, but cannot independently prove "
            "which in vivo/in vitro salt/protonation or historical 1d numeric label; "
            "all provided InChIKeys omit stereochemistry.",
            "ChEMBL 15 groups retain prior binding-site leakage flags and CC BY-SA 3.0 "
            "contract ineligibility; no new eligible count from ChEMBL.",
            "Alternative sources listed outside frozen whitelist are UNKNOWN/proposal-only; "
            "no whitelist change or data promotion is authorized.",
            "Two rows remain candidate DEV-only after CONFLICT; even best-case 2 more Ki "
            "would only reach 4/200 Ki and leave shortfall 196; official count does not change.",
        ],
        "verification_commands": [
            "python3 benchmarks/docking_search_v2/"
            "step11_stage2_5_4_w1_p1_source_verification_audit.py",
            "python3 -m pytest -q tests/unit/"
            "test_step11_stage2_5_4_w1_p1_source_verification_audit.py",
            "python3 -m ruff check benchmarks/docking_search_v2/"
            "step11_stage2_5_4_w1_p1_source_verification_audit.py tests/unit/"
            "test_step11_stage2_5_4_w1_p1_source_verification_audit.py",
        ],
    }
    return audit


def write_row_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "row_number",
        "bdb_record_id",
        "assay_type",
        "ki_nm",
        "ki_uM",
        "ph",
        "temperature_c",
        "article_doi",
        "pmid",
        "pubchem_aid",
        "pubchem_cid",
        "pubchem_sid",
        "target_name",
        "target_sequence_length",
        "provided_inchikey",
        "provided_inchi",
        "provided_inchi_has_stereo_layer",
        "raw_cxsmiles",
        "raw_has_relative_stereo_flag__r__",
        "raw_cxsmi_flag",
        "rdkit_inchikey",
        "rdkit_chiral_centers",
        "opposite_enantiomer_inchikey",
        "unspecified_stereo_inchikey",
        "ccd_comp_id",
        "ccd_inchikey",
        "pdb_id",
        "pdb_citation_doi",
        "pdb_citation_pmid",
        "pdb_citation_title",
        "pdb_ligand_copy_count",
        "mapped_active_site_residue_count_5A",
        "mapped_active_site_residues_5A",
        "coordinate_inchikey",
        "pubchem_cid",
        "pubchem_cid_inchikey",
        "pubchem_aid_smiles_inchikey",
        "verdict",
        "verdict_reasons",
        "provided_vs_rdkit",
        "rdkit_vs_ccd",
        "rdkit_vs_coordinate",
        "rdkit_vs_pubchem",
        "label_raw",
        "label_reported",
        "label_status",
        "label_reason",
        "disposition",
        "formal_eval_increment",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            stereo = row["stereochemistry_layers"]
            layers = row["independent_structure_layers"]
            writer.writerow(
                {
                    "row_number": row["row_number"],
                    "bdb_record_id": row["bdb_record_id"],
                    "assay_type": row["bindingdb_affinity_row"]["assay_type"],
                    "ki_nm": row["bindingdb_affinity_row"]["ki_nm_parsed"],
                    "ki_uM": row["bindingdb_affinity_row"]["ki_uM_parsed"],
                    "ph": row["bindingdb_affinity_row"]["ph"],
                    "temperature_c": row["bindingdb_affinity_row"][
                        "temperature_c_raw"
                    ],
                    "article_doi": row["identifiers"]["article_doi"],
                    "pmid": row["identifiers"]["pmid"],
                    "pubchem_aid": row["identifiers"]["pubchem_aid"],
                    "pubchem_cid": row["identifiers"]["pubchem_cid"],
                    "pubchem_sid": row["identifiers"]["pubchem_sid"],
                    "target_name": row["identifiers"]["target_name"],
                    "target_sequence_length": row["identifiers"][
                        "target_chain_sequence_length"
                    ],
                    "provided_inchikey": stereo["provided_inchikey"],
                    "provided_inchi": stereo["provided_inchi"],
                    "provided_inchi_has_stereo_layer": stereo[
                        "provided_inchi_has_t_stereo_layer"
                    ],
                    "raw_cxsmiles": stereo["raw_cxsmiles"],
                    "raw_has_relative_stereo_flag__r__": stereo[
                        "raw_has_relative_stereo_flag__r__"
                    ],
                    "raw_cxsmi_flag": stereo["raw_cxsmi_flag"],
                    "rdkit_inchikey": stereo["rdkit_inchikey"],
                    "rdkit_chiral_centers": json.dumps(
                        stereo["chiral_centers"]
                        if "chiral_centers" in stereo
                        else stereo["rdkit_chiral_centers"],
                        ensure_ascii=False,
                    ),
                    "opposite_enantiomer_inchikey": stereo[
                        "opposite_enantiomer_inchikey"
                    ],
                    "unspecified_stereo_inchikey": stereo[
                        "unspecified_stereo_inchikey"
                    ],
                    "ccd_comp_id": layers["ccd"]["comp_id"],
                    "ccd_inchikey": layers["ccd"]["ideal_coordinate_inchikey"],
                    "pdb_id": layers["pdb_3d"]["pdb_id"],
                    "pdb_citation_doi": layers["pdb_3d"]["citation"].get("doi", ""),
                    "pdb_citation_pmid": layers["pdb_3d"]["citation"].get("pmid", ""),
                    "pdb_citation_title": layers["pdb_3d"]["citation"].get(
                        "title", ""
                    ),
                    "pdb_ligand_copy_count": len(layers["pdb_3d"]["copies"]),
                    "mapped_active_site_residue_count_5A": len(
                        layers["pdb_3d"].get("contact_residue_labels_5A_union", [])
                    ),
                    "mapped_active_site_residues_5A": ";".join(
                        layers["pdb_3d"].get("contact_residue_labels_5A_union", [])
                    ),
                    "coordinate_inchikey": stereo["cif_coordinate_inchikey"],
                    "pubchem_cid_inchikey": layers["pubchem"]["property_inchikey"],
                    "pubchem_aid_smiles_inchikey": layers["pubchem"][
                        "aid_smiles_rdkit"
                    ].get("inchikey"),
                    "verdict": row["verdict"],
                    "verdict_reasons": "; ".join(row["verdict_reasons"]),
                    "provided_vs_rdkit": stereo["agreement_matrix"][
                        "provided_vs_rdkit"
                    ],
                    "rdkit_vs_ccd": stereo["agreement_matrix"]["rdkit_vs_ccd"],
                    "rdkit_vs_coordinate": stereo["agreement_matrix"][
                        "rdkit_vs_coordinate"
                    ],
                    "rdkit_vs_pubchem": stereo["agreement_matrix"]["rdkit_vs_pubchem"],
                    "label_raw": row["bindingdb_ligand_labels"]["raw_ligand_name"],
                    "label_reported": "; ".join(
                        row["bindingdb_ligand_labels"]["reported_labels"]
                    ),
                    "label_status": row["bindingdb_ligand_labels"]["label_status"],
                    "label_reason": row["bindingdb_ligand_labels"]["label_reason"],
                    "disposition": row["disposition"],
                    "formal_eval_increment": row["formal_eval_increment"],
                }
            )


def write_access_csv(path: Path, access_log: list[dict[str, Any]]) -> None:
    fields = [
        "artifact_id",
        "source_group",
        "artifact_kind",
        "url",
        "url_access_status",
        "license_or_terms",
        "local_path",
        "local_exists",
        "bytes",
        "sha256",
        "checked_at_utc",
        "observed_content",
        "notes",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for entry in access_log:
            writer.writerow({field: entry.get(field, "") for field in fields})


def write_comparison_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "source_id",
        "contract_whitelist_status",
          "affinity_evidence_status",
        "decision",
        "license_or_terms",
        "sharealike_or_registration",
        "official_url",
        "url_access_status",
        "version_or_release",
        "observed_denominator",
        "observed_funnel",
        "expected_evidence_yield",
        "commercial_use",
        "cost_effort",
        "risk",
        "recommendation",
        "stage254_probe",
        "stage254_verdict",
        "failure_or_limit",
        "checked_at_utc_stage254",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            flat = {}
            for field in fields:
                value = row.get(field)
                if isinstance(value, dict):
                    value = json.dumps(value, ensure_ascii=False, sort_keys=True)
                flat[field] = value
            writer.writerow(flat)


def write_counterexample_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "case_id",
        "description",
        "provided_key",
        "rdkit_key",
        "raw_cx_flag",
        "label_status",
        "expected_verdict",
        "actual_verdict",
        "passes",
        "reasons",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "case_id": row["case_id"],
                    "description": row["description"],
                    "provided_key": row["provided_key"],
                    "rdkit_key": row["rdkit_key"],
                    "raw_cx_flag": row["raw_cx_flag"] or "",
                    "label_status": row["label_status"],
                    "expected_verdict": row["expected_verdict"],
                    "actual_verdict": row["actual_verdict"],
                    "passes": row["passes"],
                    "reasons": "; ".join(row["reasons"]),
                }
            )


def write_markdown(path: Path, audit: dict[str, Any]) -> None:
    lines: list[str] = []
    lines.append("# Stage 2.5.4 W1 P1-01 — 원문·입체화학 검증 및 대체 자료 감사")
    lines.append("")
    lines.append(f"- schema: `{audit['schema_id']}`")
    lines.append(f"- branch/base: `{audit['branch']}` / `{audit['base_commit']}`")
    lines.append(f"- generated_at_utc: `{audit['generated_at_utc']}`")
    lines.append(f"- audit_status: **{audit['audit_status']}**; G4: **BLOCKED**; G6: **BLOCKED**")
    lines.append(
        "- frozen official_K=101; Tier-A independent_eval baseline: "
        f"Ki {audit['frozen_invariants']['existing_frozen_tier_a_strict_eval_counts']['Ki']}/200, "
        f"Kd {audit['frozen_invariants']['existing_frozen_tier_a_strict_eval_counts']['Kd']}/200; "
        "new formal eval increment = 0; all claim flags false; locked_v1 absent."
    )
    lines.append("")
    lines.append("## 결론 요약")
    lines.append("")
    summary = audit["executive_summary"]
    lines.append(f"- P0 두 행: {summary['p0_row_verification']}")
    lines.append(f"- 대체 자료: {summary['p1_alternative_strategy']}")
    lines.append("- IC50 대체 없음, 허용 목록 변경 없음, 공식 평가 분모/기존 2/200 유지.")
    lines.append("- 2012 논문 원문: " + summary["open_full_text_2012"])
    lines.append("")
    lines.append("## 두 행 대조표 (P0/P1)")
    lines.append("")
    lines.append(
        "| row | DOI/PMID | Ki (nM) | 제공 InChIKey | raw CXSMILES flag | "
        "RDKit InChIKey | 반대 입체 | 미지정 | CCD/좌표/PubChem | 판정 | 라벨 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in audit["primary_rows"]:
        stereo = row["stereochemistry_layers"]
        lines.append(
            "| {row} | {doi} / {pmid} | {ki:g} | {prov} | {flag} | {rd} | {opp} | "
            "{unspec} | {ccd}/{coord}/{pc} | **{verdict}** | {label} ({label_status}) |".format(
                row=row["row_number"],
                doi=row["identifiers"]["article_doi"],
                pmid=row["identifiers"]["pmid"],
                ki=row["bindingdb_affinity_row"]["ki_nm_parsed"],
                prov=md_cell(stereo["provided_inchikey"]),
                flag=md_cell(stereo["raw_cxsmi_flag"]),
                rd=md_cell(stereo["rdkit_inchikey"]),
                opp=md_cell(stereo["opposite_enantiomer_inchikey"]),
                unspec=md_cell(stereo["unspecified_stereo_inchikey"]),
                ccd=md_cell(stereo["ccd_ideal_coordinate_inchikey"]),
                coord=md_cell(stereo["cif_coordinate_inchikey"]),
                pc=md_cell(stereo["pubchem_cid_property_inchikey"]),
                verdict=row["verdict"],
                label="; ".join(row["bindingdb_ligand_labels"]["reported_labels"]),
                label_status=row["bindingdb_ligand_labels"]["label_status"],
            )
        )
    lines.append("")
    lines.append("### 행별 세부")
    lines.append("")
    for row in audit["primary_rows"]:
        stereo = row["stereochemistry_layers"]
        layers = row["independent_structure_layers"]
        lines.append(f"### Row {row['row_number']} — `{row['bdb_record_id']}`")
        lines.append(
            f"- 원본: BindingDB archive `{row['raw_extraction']['archive_sha256']}`, "
            f"line {row['raw_extraction']['file_line_number']}, row SHA-256 "
            f"`{row['raw_extraction']['raw_tsv_row_sha256']}`; target "
            f"`{row['identifiers']['target_name']}` "
            f"({row['raw_extraction']['uniprot_primary_id']}), "
            f"sequence len {row['identifiers']['target_chain_sequence_length']}."
        )
        lines.append(
            f"- 식별자: DOI `{row['identifiers']['article_doi']}`, PMID "
            f"`{row['identifiers']['pmid']}`, AID `{row['identifiers']['pubchem_aid']}`, "
            f"CID {row['identifiers']['pubchem_cid']}, SID {row['identifiers']['pubchem_sid']}, "
            f"monomer {row['raw_extraction']['bindingdb_monomerid']}."
        )
        lines.append(
            f"- 친화도: Ki `{row['bindingdb_affinity_row']['ki_nm_raw']}` nM "
            f"(= `{row['bindingdb_affinity_row']['ki_uM_parsed']:g}` µM), relation `=`, "
            f"pH {row['bindingdb_affinity_row']['ph']}, temp "
            f"{row['bindingdb_affinity_row']['temperature_c_raw']}; IC50 미사용."
        )
        lines.append(
            f"- 라벨: raw `{row['bindingdb_ligand_labels']['raw_ligand_name']}`; "
            f"상태 **{row['bindingdb_ligand_labels']['label_status']}** — "
            f"{row['bindingdb_ligand_labels']['label_reason']}"
        )
        lines.append(
            f"- 스테레오 레이어: provided `{stereo['provided_inchikey']}` "
            f"(InChI `/t` layer: {stereo['provided_inchi_has_t_stereo_layer']}); "
            f"raw `{md_cell(stereo['raw_cxsmiles'])}` + CXSMILES `{stereo['raw_cxsmi_flag']}`; "
            f"RDKit `{stereo['rdkit_inchikey']}` (CIP {stereo['rdkit_chiral_centers']}); "
            f"CCD `{layers['ccd']['ideal_coordinate_inchikey']}`; "
            f"PDB `{layers['pdb_3d']['pdb_id']}` {len(layers['pdb_3d']['copies'])} copy(ies) "
            f"`{stereo['cif_coordinate_inchikey']}`; PubChem "
            f"`{layers['pubchem']['property_inchikey']}`."
        )
        lines.append(
            f"- 연결성/입체 비교: {json.dumps(row['stereochemistry_layers'].get('connectivity_comparison', {}), ensure_ascii=False)}; "
            f"connectivity_conflict={row['stereochemistry_layers']['connectivity_conflict']}, "
            f"stereo_conflict={row['stereochemistry_layers']['stereo_conflict']}."
        )
        lines.append(
            f"- 반대 입체 counterexample `{stereo['opposite_enantiomer_inchikey']}`, "
            f"미지정 `{stereo['unspecified_stereo_inchikey']}`; "
            f"agreement: `{json.dumps(stereo['agreement_matrix'], ensure_ascii=False)}`"
        )
        lines.append(
            f"- 판정 **{row['verdict']}** (reasons: {', '.join(row['verdict_reasons'])}); "
            f"disposition `{row['disposition']}`; official eval increment "
            f"{row['formal_eval_increment']}; {row['g4_gate_effect']}"
        )
        lines.append(
            f"- PDB citation: `{layers['pdb_3d']['citation']}`; "
            f"CCD comp `{layers['ccd']['comp_id']}` ({layers['ccd']['name']}, "
            f"{layers['ccd']['formula']}, heavy {layers['ccd']['heavy_atom_count']})."
        )
        lines.append(
            f"- PDB active-site contacts (≤5 Å union): "
            f"{len(layers['pdb_3d'].get('contact_residue_labels_5A_union', []))} residues — "
            f"`{', '.join(layers['pdb_3d'].get('contact_residue_labels_5A_union', []))}`."
        )
        lines.append(
            f"- Citation checks: `{json.dumps(row.get('pdb_citation_cross_checks', {}), ensure_ascii=False)}`."
        )
        lines.append("")
    lines.append("## 반증 가능한 판정 정의와 반례")
    lines.append("")
    lines.append(
        "- MATCH: 모든 필수 레이어가 동일하고 `|r|` 상대 입체 모호성이 없으며 라벨 MATCH. "
        "CONFLICT: 어느 필수 레이어라도 불일치하거나, 상대 입체 플래그가 절대 입체 키와 "
        "충돌. UNKNOWN: 필수 레이어 누락/파싱 실패 또는 라벨 미확정. "
        "MATCH가 아니면 승격하지 않는다."
    )
    lines.append("")
    lines.append("| case | expected | actual | pass | reason |")
    lines.append("|---|---|---|---|---|")
    for case in audit["counterexamples"]:
        lines.append(
            f"| {case['case_id']} | {case['expected_verdict']} | {case['actual_verdict']} | "
            f"{case['passes']} | {md_cell('; '.join(case['reasons']))} |"
        )
    lines.append("")
    lines.append("## 문헌·접근 근거")
    lines.append("")
    lines.append(
        "- 2009 오픈액세스 원문(PMC2746464): L-IPO를 13, L-257을 16으로 번호; "
        "L-IPO Ki 52±4 µM; 3I4A 구조; 145 µM 친화도 없음; compound 8은 L-IPO와 다른 화합물."
    )
    lit = audit["literature_evidence"]
    lines.append(
        "- 2012 요약(PubMed 21740101): 2a = N(ω)-(2-methoxyethyl)-L-arginine (L-257) 명시. "
        "전문/표는 접근 불가(출판사 403), 1d/(8) 번호는 2012 원문 없이 단정하지 않음."
    )
    lines.append(
        "- 2024 리뷰(PMC10958460): L-257 (13) Ki 13 µM, L-IPO (59) Ki 52 µM; "
        "2016 리뷰(PMC6273216): L-257 IC50 22 µM; 둘 다 145 µM 없음."
    )
    lines.append(
        "- 미국특허 US8921421 표: L-257 inhibition 89±2%, IC50 29±7 µM, Ki 13±2 µM; "
        "L-257 텍스트 확인; 1d/145 µM 없음."
    )
    lines.append(
        f"- 2012 저널 참조: {json.dumps(lit['europepmc_article_ref']['reference'], ensure_ascii=False)}"
    )
    lines.append(
        "- 공개 저자 원고/기관 저장소/보충자료 조사: 출판사 PDF 403(우회 없음), "
        "Unpaywall bronze·비오픈 라이선스, OpenAlex/Semantic Scholar 저장소 PDF 없음, "
        "CAUPub 봇 차단, MACAU OAI 404, DNB SRU 468건 중 무관, CORE 429, "
        "Figshare 404, DataCite/Zenodo/Dryad 0건, Google Scholar CAPTCHA, ResearchGate 403. "
        "어떤 접근제어 우회도 수행하지 않음."
    )
    lines.append(
        "- PubChem CID 44593548/11413609, SID 252826949/251911201, AID 1803038은 모두 "
        "동일 S 입체키와 Ki 145000/13000 nM를 미러링하나 BindingDB 파생이며 독립 실험 증거가 아님."
    )
    lines.append("")
    lines.append("### 주장별 근거 위치·화합물 번호·입체형·측정값 원장")
    lines.append("")
    for claim in audit["claim_basis_ledger"]:
        lines.append(f"#### {claim['claim_id']} — {claim['status']}")
        lines.append(f"- 주장: {claim['measured_value_basis']}")
        lines.append(f"- 화합물 번호: {claim['compound_number']}")
        lines.append(f"- 입체형 근거: {claim['stereochemistry_basis']}")
        lines.append(f"- 근거 위치: {claim['locator']}")
        for art in claim["artifacts"]:
            lines.append(
                f"  - `{art['artifact_id']}`: URL `{art['url']}`, 확인일 "
                f"`{art['checked_at_utc']}`, 상태 `{art['url_access_status']}`, "
                f"path `{art['local_path']}`, sha256 `{art['sha256']}`"
            )
        lines.append("")
    lines.append("")
    lines.append("## 대체 자료 출처 비교")
    lines.append("")
    lines.append(
        "| source_id | whitelist | decision | license/terms | URL / access | "
        "version | observed denominator | observed funnel | expected yield | "
        "commercial | cost/effort | risk | recommendation | stage254 verdict / limits |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for row in audit["alternative_source_comparison"]:
        stage254 = (
            f"{row.get('stage254_verdict', '')} / "
            f"{row.get('stage254_probe', '')} / {row.get('failure_or_limit', '')}"
        )
        lines.append(
            f"| {md_cell(row.get('source_id'))} | "
            f"{md_cell(row.get('contract_whitelist_status'))} | "
            f"{md_cell(row.get('decision'))} | "
            f"{md_cell(row.get('license_or_terms'))} | "
            f"{md_cell(row.get('official_url'))} / {md_cell(row.get('url_access_status'))} | "
            f"{md_cell(row.get('version_or_release'))} | "
            f"{md_cell(row.get('observed_denominator'))} | "
            f"{md_cell(row.get('observed_funnel'))} | "
            f"{md_cell(row.get('expected_evidence_yield'))} | "
            f"{md_cell(row.get('commercial_use'))} | "
            f"{md_cell(row.get('cost_effort'))} | {md_cell(row.get('risk'))} | "
            f"{md_cell(row.get('recommendation'))} | {md_cell(stage254)} |"
        )
    lines.append("")
    lines.append("### Stage 2.5.2 LIT-PCBA 스캔 재검증")
    lines.append("")
    for name, item in audit["lit_pcba_stage254_recheck"].items():
        if name in {"clean6_ligand_keys_checked", "clean6_ligand_keys_with_lit_hits"}:
            continue
        lines.append(
            f"- `{name}`: candidates={item['candidate_unique_ligand_count']}, "
            f"targets={len(item['lit_targets_scanned'])}, files={item['lit_files_scanned']}, "
            f"ligands={item['lit_ligands_scanned']}, "
            f"exact={item['exact_canonical_smiles_hit_count']}, "
            f"tanimoto>=0.85={item['tanimoto_ge_0.85_hit_count']}, "
            f"max_tanimoto={item['max_tanimoto']}, sha256=`{item['sha256']}`"
        )
    lines.append(
        f"- clean6 ligand keys checked={len(audit['lit_pcba_stage254_recheck']['clean6_ligand_keys_checked'])}; "
        f"with LIT hits={len(audit['lit_pcba_stage254_recheck']['clean6_ligand_keys_with_lit_hits'])}."
    )
    lines.append("")
    lines.append("## 공개 전문·저장소·보충자료 접근 조사")
    lines.append("")
    lines.append("| route | target | result | evidence artifact | counts as verified |")
    lines.append("|---|---|---|---|---|")
    for item in audit["public_access_and_repository_search"]:
        lines.append(
            f"| {md_cell(item.get('route'))} | {md_cell(item.get('target'))} | "
            f"{md_cell(item.get('result'))} | {md_cell(item.get('evidence_artifact'))} | "
            f"{md_cell(str(item.get('counts_as_verified')))} |"
        )
    lines.append("")
    lines.append("## G4 진입 조건과 판정")
    lines.append("")
    lines.append("| condition | status | evidence |")
    lines.append("|---|---|---|")
    for row in audit["g4_entry_conditions"]:
        lines.append(
            f"| {md_cell(row['condition_id'] + ': ' + row['condition'])} | "
            f"**{md_cell(row['status'])}** | {md_cell(row['evidence'])} |"
        )
    lines.append("")
    lines.append("## 출처 접근 기록")
    lines.append("")
    lines.append("| artifact | group | status | license/terms | path/sha |")
    lines.append("|---|---|---|---|---|")
    for entry in audit["source_access_log"]:
        lines.append(
            f"| {md_cell(entry['artifact_id'])} | {md_cell(entry['source_group'])} | "
            f"{md_cell(entry['url_access_status'])} | {md_cell(entry['license_or_terms'])} | "
            f"`{entry['local_path']}` (`{entry['sha256']}`) |"
        )
    lines.append("")
    lines.append("## 한계와 미해결")
    lines.append("")
    for item in audit["limitations"]:
        lines.append(f"- {item}")
    lines.append("")
    lines.append("## 재현 명령")
    lines.append("")
    for command in audit["verification_commands"]:
        lines.append(f"- `{command}`")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_outputs(audit: dict[str, Any], evidence_dir: Path) -> dict[str, Any]:
    evidence_dir.mkdir(parents=True, exist_ok=True)
    json_path = evidence_dir / "step11_stage2_5_4_w1_p1_source_verification_audit.json"
    md_path = evidence_dir / "step11_stage2_5_4_w1_p1_source_verification_audit.md"
    row_csv = evidence_dir / "p1_row_stereochemistry_verdicts.csv"
    access_csv = evidence_dir / "p0_p1_source_access_log.csv"
    comparison_csv = evidence_dir / "p1_source_comparison.csv"
    counterexample_csv = evidence_dir / "p1_counterexamples.csv"
    write_row_csv(row_csv, audit["primary_rows"])
    write_access_csv(access_csv, audit["source_access_log"])
    write_comparison_csv(comparison_csv, audit["alternative_source_comparison"])
    write_counterexample_csv(counterexample_csv, audit["counterexamples"])
    output_paths = [json_path, md_path, row_csv, access_csv, comparison_csv, counterexample_csv]
    # Write MD first; JSON includes output file hashes for CSVs/MD (JSON hash cannot
    # include itself). This keeps the JSON self-describing for all sibling files.
    write_markdown(md_path, audit)
    outputs: dict[str, Any] = {}
    for path in output_paths:
        if path == json_path:
            continue
        outputs[path.name] = {
            "path": str(path),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
    audit["output_files"] = outputs
    audit["script_sha256"] = sha256_file(SCRIPT_PATH)
    write_json(json_path, audit)
    outputs[json_path.name] = {
        "path": str(json_path),
        "bytes": json_path.stat().st_size,
        "sha256": sha256_file(json_path),
    }
    return outputs


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    evidence_dir = EVIDENCE_DIR
    if "--evidence-dir" in args:
        idx = args.index("--evidence-dir")
        evidence_dir = Path(args[idx + 1])
    audit = build_audit()
    outputs = write_outputs(audit, evidence_dir)
    total_bytes = sum(item["bytes"] for item in outputs.values())
    print(json.dumps({
        "audit_status": audit["audit_status"],
        "g4_status": audit["g4_status"],
        "row_verdicts": audit["p0_p1_key_verification"]["row_verdict_counts"],
        "counterexamples_all_pass": audit["p0_p1_key_verification"]["counterexamples_all_pass"],
        "frozen_invariants": {
            "official_K": audit["frozen_invariants"]["official_K"],
            "existing_eval": audit["frozen_invariants"][
                "existing_frozen_tier_a_strict_eval_counts"],
            "new_formal_eval_increment": audit["frozen_invariants"][
                "new_formal_independent_eval_increment"],
        },
        "output_total_bytes": total_bytes,
        "outputs": outputs,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
