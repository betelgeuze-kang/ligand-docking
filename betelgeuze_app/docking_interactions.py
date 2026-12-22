"""Geometric receptor-ligand interaction diagnostics for a docking pose.

This module only interprets a supplied ligand pose against a receptor through
vectorized heavy-atom distance criteria (H-bond candidates, hydrophobic
contacts, polar/electrostatic proximity and steric clashes).  The output is
interpretable geometric evidence, not a validated binding claim: ``claim_safe``
and ``scientific_validity_green`` are always ``False`` and no affinity,
docking-accuracy, RDKit-ETKDG or ONSPS mapping claim is made.
"""

from __future__ import annotations

from typing import Any

import torch

from betelgeuze_engine_v2.docking.p0_validity import DEFAULT_RADII_ANGSTROM
from betelgeuze_engine_v2.molecular import AllAtomSystem

REPORT_VERSION = "docking_pose_interactions_v1"
SCHEMA_ID = "betelgeuze.docking.pose_interactions/1.0.0"
EVIDENCE_TIER = "evidence_only"
HBOND_CUTOFF_ANGSTROM = 3.5
HYDROPHOBIC_CUTOFF_ANGSTROM = 4.0
POLAR_ELECTROSTATIC_CUTOFF_ANGSTROM = 4.5
CLASH_VDW_OVERLAP_SCALE = 0.75
MAX_CONTACTS_PER_CATEGORY = 512
DEFAULT_RADIUS_ANGSTROM = 1.70
HYDROGEN_ELEMENTS = frozenset({"H", "D"})
POLAR_ELEMENTS = frozenset({"N", "O", "P", "S"})
CLAIM_BOUNDARY = (
    "Geometric receptor-ligand interaction candidates (H-bond, hydrophobic, "
    "polar/electrostatic proximity, steric clash) from one pose coordinate set. "
    "This is interpretable evidence only, not a binding-affinity, docking-accuracy "
    "or validated binding claim; no RDKit-ETKDG/ONSPS site mapping was run."
)


def _element(atom: Any) -> str:
    return str(getattr(atom, "element", "") or "").strip().upper()


def _is_heavy(element: str) -> bool:
    return element not in HYDROGEN_ELEMENTS


def _radius(element: str) -> float:
    return float(DEFAULT_RADII_ANGSTROM.get(element, DEFAULT_RADIUS_ANGSTROM))


def _validate_ligand_coordinates(
    ligand: AllAtomSystem, ligand_coordinates: torch.Tensor
) -> torch.Tensor:
    if not isinstance(ligand_coordinates, torch.Tensor):
        raise TypeError("ligand_coordinates must be a torch.Tensor")
    expected = (int(ligand.atom_count), 3)
    if tuple(ligand_coordinates.shape) != expected:
        raise ValueError(
            f"ligand_coordinates must have shape {expected}, got "
            f"{tuple(ligand_coordinates.shape)}"
        )
    if not ligand_coordinates.is_floating_point():
        raise TypeError("ligand_coordinates must use a floating-point dtype")
    coordinates = (
        ligand_coordinates.detach()
        .to(device="cpu", dtype=torch.float64)
        .clone()
    )
    if not bool(torch.isfinite(coordinates).all().item()):
        raise ValueError("ligand_coordinates must be finite")
    return coordinates


def _empty_report() -> dict[str, Any]:
    return {
        "report_version": REPORT_VERSION,
        "schema_id": SCHEMA_ID,
        "claim_safe": False,
        "scientific_validity_green": False,
        "evidence_tier": EVIDENCE_TIER,
        "claim_boundary": CLAIM_BOUNDARY,
        "coordinate_unit": "angstrom",
        "cutoffs_angstrom": {
            "hbond": HBOND_CUTOFF_ANGSTROM,
            "hydrophobic": HYDROPHOBIC_CUTOFF_ANGSTROM,
            "polar_electrostatic": POLAR_ELECTROSTATIC_CUTOFF_ANGSTROM,
            "steric_clash_overlap_scale": CLASH_VDW_OVERLAP_SCALE,
        },
        "radii_policy": (
            "p0_validity.DEFAULT_RADII_ANGSTROM with fallback "
            f"{DEFAULT_RADIUS_ANGSTROM:.2f} angstrom for unknown elements"
        ),
        "hbonds": [],
        "hydrophobic_contacts": [],
        "polar_electrostatic_contacts": [],
        "steric_clashes": [],
        "key_residues": [],
        "hbond_count": 0,
        "hydrophobic_count": 0,
        "polar_electrostatic_count": 0,
        "clash_count": 0,
        "steric_clash_count": 0,
        "counts": {
            "hbond": 0,
            "hydrophobic": 0,
            "polar_electrostatic": 0,
            "steric_clash": 0,
        },
        "donor_count": 0,
        "acceptor_count": 0,
        "mapped_site_count": 0,
        "site_count": 0,
        "polar_site_elements": [],
        "mapping_source": "none_geometric_contacts_only",
        "backmap_status": "not_assessed",
        "reason_code": "onsps_mapping_not_run",
        "reason_detail": (
            "geometric contact diagnostics only; no RDKit-ETKDG/ONSPS site "
            "mapping was run"
        ),
        "truncated": False,
        "truncated_categories": [],
        "max_contacts_per_category": MAX_CONTACTS_PER_CATEGORY,
    }


def _ligand_attached_hydrogen_atom_indices(ligand: AllAtomSystem) -> set[int]:
    """Atom indices of ligand heavy atoms bonded to explicit H/D, if bonds exist."""

    attached: set[int] = set()
    atoms = ligand.atoms
    for bond in ligand.bonds:
        i, j = int(bond.atom_i), int(bond.atom_j)
        if not (0 <= i < len(atoms) and 0 <= j < len(atoms)):
            continue
        atom_i, atom_j = atoms[i], atoms[j]
        if _is_heavy(_element(atom_i)) and _element(atom_j) in HYDROGEN_ELEMENTS:
            attached.add(int(atom_i.index))
        elif _is_heavy(_element(atom_j)) and _element(atom_i) in HYDROGEN_ELEMENTS:
            attached.add(int(atom_j.index))
    return attached


def _receptor_residue_metadata(receptor: AllAtomSystem, atom_positions: list[int]) -> list[dict[str, Any]]:
    chain_ids = {int(chain.index): str(chain.chain_id) for chain in receptor.chains}
    metadata: list[dict[str, Any]] = []
    for position in atom_positions:
        atom = receptor.atoms[position]
        residue = receptor.residues[int(atom.residue_index)]
        insertion = str(getattr(residue, "insertion_code", "") or "").strip()
        chain_id = chain_ids.get(int(residue.chain_index), "A")
        residue_name = str(residue.name).strip().upper()
        residue_number = int(residue.sequence_number)
        metadata.append(
            {
                "residue_label": f"{chain_id}:{residue_name}{residue_number}{insertion}",
                "chain_id": chain_id,
                "residue_name": residue_name,
                "residue_number": residue_number,
                "insertion_code": insertion,
                "atom_name": str(atom.name),
                "element": _element(atom),
                "atom_index": int(atom.index),
            }
        )
    return metadata


def _contact_record(
    ligand: AllAtomSystem,
    ligand_position: int,
    ligand_element: str,
    receptor_meta: dict[str, Any],
    distance: float,
    kind: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ligand_atom = ligand.atoms[ligand_position]
    record = {
        "kind": kind,
        "receptor_residue": receptor_meta["residue_label"],
        "chain": receptor_meta["chain_id"],
        "residue_name": receptor_meta["residue_name"],
        "residue_number": receptor_meta["residue_number"],
        "insertion_code": receptor_meta["insertion_code"],
        "receptor_atom_name": receptor_meta["atom_name"],
        "receptor_atom_element": receptor_meta["element"],
        "receptor_atom_index": receptor_meta["atom_index"],
        "ligand_atom_name": str(ligand_atom.name),
        "ligand_atom_element": ligand_element,
        "ligand_atom_index": int(ligand_atom.index),
        "distance_angstrom": round(float(distance), 4),
    }
    if extra:
        record.update(extra)
    return record


def _sorted_pair_tuples(
    pairs: torch.Tensor,
    distances: torch.Tensor,
    ligand_positions: list[int],
    receptor_positions: list[int],
) -> list[tuple[float, int, int, int, int]]:
    """Return (distance, rec_global, lig_global, lig_local, rec_local) sorted."""

    decorated: list[tuple[float, int, int, int, int]] = []
    for i_local, j_local in pairs.tolist():
        decorated.append(
            (
                float(distances[i_local, j_local].item()),
                int(receptor_positions[j_local]),
                int(ligand_positions[i_local]),
                int(i_local),
                int(j_local),
            )
        )
    decorated.sort(key=lambda item: (item[0], item[1], item[2]))
    return decorated


def analyze_pose_interactions(
    receptor: AllAtomSystem,
    ligand: AllAtomSystem,
    ligand_coordinates: torch.Tensor,
) -> dict[str, Any]:
    """Analyze geometric receptor-ligand contacts for one ligand pose.

    ``ligand_coordinates`` must be a CPU-compatible floating-point tensor of
    shape ``(ligand.atom_count, 3)`` in Angstrom.  It is detached, converted to
    float64 CPU coordinates and copied; caller tensors/systems are not mutated.
    """

    ligand_coords_all = _validate_ligand_coordinates(ligand, ligand_coordinates)
    report = _empty_report()
    if ligand.atom_count == 0 or receptor.atom_count == 0 or receptor.model_count == 0:
        return report

    receptor_coords_all = (
        receptor.coordinates[0].detach().to(device="cpu", dtype=torch.float64).clone()
    )
    if receptor_coords_all.shape != (receptor.atom_count, 3):
        raise ValueError(
            "receptor.coordinates[0] must have shape (receptor.atom_count, 3)"
        )
    if not bool(torch.isfinite(receptor_coords_all).all().item()):
        raise ValueError("receptor coordinates must be finite")

    ligand_elements = [_element(atom) for atom in ligand.atoms]
    ligand_heavy_positions = [
        index for index, element in enumerate(ligand_elements) if _is_heavy(element)
    ]
    if not ligand_heavy_positions:
        return report

    receptor_elements = [_element(atom) for atom in receptor.atoms]
    receptor_heavy_positions = [
        index for index, element in enumerate(receptor_elements) if _is_heavy(element)
    ]
    if not receptor_heavy_positions:
        return report

    ligand_heavy_elements = [ligand_elements[i] for i in ligand_heavy_positions]
    ligand_heavy_coords = ligand_coords_all[
        torch.tensor(ligand_heavy_positions, dtype=torch.long)
    ]
    receptor_heavy_coords = receptor_coords_all[
        torch.tensor(receptor_heavy_positions, dtype=torch.long)
    ]

    max_radius = max(
        [float(value) for value in DEFAULT_RADII_ANGSTROM.values()]
        + [DEFAULT_RADIUS_ANGSTROM]
    )
    max_cutoff = max(
        POLAR_ELECTROSTATIC_CUTOFF_ANGSTROM,
        CLASH_VDW_OVERLAP_SCALE * 2.0 * max_radius,
    )
    low = ligand_heavy_coords.min(dim=0).values - max_cutoff
    high = ligand_heavy_coords.max(dim=0).values + max_cutoff
    in_box = ((receptor_heavy_coords >= low) & (receptor_heavy_coords <= high)).all(dim=1)
    selected_local = torch.nonzero(in_box, as_tuple=False).flatten().tolist()
    if not selected_local:
        return report

    receptor_positions = [receptor_heavy_positions[i] for i in selected_local]
    receptor_ex = receptor_heavy_coords[
        torch.tensor(selected_local, dtype=torch.long)
    ]
    receptor_ex_elements = [receptor_elements[i] for i in receptor_positions]
    receptor_meta = _receptor_residue_metadata(receptor, receptor_positions)
    receptor_radii = torch.tensor(
        [_radius(element) for element in receptor_ex_elements], dtype=torch.float64
    )
    ligand_radii = torch.tensor(
        [_radius(element) for element in ligand_heavy_elements], dtype=torch.float64
    )
    ligand_charges = torch.tensor(
        [int(ligand.atoms[i].formal_charge) for i in ligand_heavy_positions],
        dtype=torch.long,
    )
    receptor_charges = torch.tensor(
        [int(receptor.atoms[i].formal_charge) for i in receptor_positions],
        dtype=torch.long,
    )

    delta = ligand_heavy_coords[:, None, :] - receptor_ex[None, :, :]
    distances = torch.sqrt((delta * delta).sum(dim=-1))

    ligand_polar = torch.tensor(
        [element in POLAR_ELEMENTS for element in ligand_heavy_elements],
        dtype=torch.bool,
    )
    receptor_polar = torch.tensor(
        [element in POLAR_ELEMENTS for element in receptor_ex_elements],
        dtype=torch.bool,
    )
    ligand_carbon = torch.tensor(
        [element == "C" for element in ligand_heavy_elements], dtype=torch.bool
    )
    receptor_carbon = torch.tensor(
        [element == "C" for element in receptor_ex_elements], dtype=torch.bool
    )

    hbond_mask = (
        ligand_polar[:, None]
        & receptor_polar[None, :]
        & (distances <= HBOND_CUTOFF_ANGSTROM)
    )
    hydrophobic_mask = (
        ligand_carbon[:, None]
        & receptor_carbon[None, :]
        & (distances <= HYDROPHOBIC_CUTOFF_ANGSTROM)
    )
    charged_pair = (ligand_charges[:, None] != 0) | (receptor_charges[None, :] != 0)
    polar_pair = (ligand_polar[:, None] & receptor_polar[None, :]) | charged_pair
    polar_mask = (
        polar_pair
        & (distances <= POLAR_ELECTROSTATIC_CUTOFF_ANGSTROM)
        & ~hbond_mask
    )
    clash_thresholds = CLASH_VDW_OVERLAP_SCALE * (
        ligand_radii[:, None] + receptor_radii[None, :]
    )
    clash_mask = distances < clash_thresholds

    masks = {
        "hbonds": hbond_mask,
        "hydrophobic_contacts": hydrophobic_mask,
        "polar_electrostatic_contacts": polar_mask,
        "steric_clashes": clash_mask,
    }
    pairs_by_kind = {
        name: torch.nonzero(mask, as_tuple=False) for name, mask in masks.items()
    }
    sorted_by_kind = {
        name: _sorted_pair_tuples(
            pairs, distances, ligand_heavy_positions, receptor_positions
        )
        for name, pairs in pairs_by_kind.items()
    }

    def build_contacts(name: str, kind: str) -> list[dict[str, Any]]:
        selected = sorted_by_kind[name][:MAX_CONTACTS_PER_CATEGORY]
        records: list[dict[str, Any]] = []
        for distance, _rec_global, _lig_global, i_local, j_local in selected:
            extra: dict[str, Any] | None = None
            if kind == "steric_clash":
                radius_sum = float(
                    ligand_radii[i_local].item() + receptor_radii[j_local].item()
                )
                threshold = CLASH_VDW_OVERLAP_SCALE * radius_sum
                extra = {
                    "vdw_radius_sum_angstrom": round(radius_sum, 4),
                    "clash_distance_threshold_angstrom": round(threshold, 4),
                    "overlap_angstrom": round(threshold - distance, 4),
                    "overlap_ratio": round(
                        distance / radius_sum if radius_sum > 0.0 else 0.0, 4
                    ),
                }
            elif kind == "polar_electrostatic_proximity":
                extra = {
                    "receptor_formal_charge": int(receptor_charges[j_local].item()),
                    "ligand_formal_charge": int(ligand_charges[i_local].item()),
                }
            records.append(
                _contact_record(
                    ligand,
                    ligand_heavy_positions[i_local],
                    ligand_heavy_elements[i_local],
                    receptor_meta[j_local],
                    distance,
                    kind,
                    extra,
                )
            )
        return records

    hbonds = build_contacts("hbonds", "hbond_candidate")
    hydrophobic = build_contacts("hydrophobic_contacts", "hydrophobic_contact")
    polar_electrostatic = build_contacts(
        "polar_electrostatic_contacts", "polar_electrostatic_proximity"
    )
    steric_clashes = build_contacts("steric_clashes", "steric_clash")

    truncated_categories = [
        name
        for name, sorted_pairs in sorted_by_kind.items()
        if len(sorted_pairs) > MAX_CONTACTS_PER_CATEGORY
    ]

    key_residues: set[str] = set()
    for pairs in pairs_by_kind.values():
        if pairs.numel() == 0:
            continue
        for j_local in torch.unique(pairs[:, 1]).tolist():
            key_residues.add(receptor_meta[int(j_local)]["residue_label"])

    hbond_pairs = pairs_by_kind["hbonds"]
    participating_ligand_indices: set[int] = set()
    if hbond_pairs.numel() > 0:
        for i_local in torch.unique(hbond_pairs[:, 0]).tolist():
            position = ligand_heavy_positions[int(i_local)]
            participating_ligand_indices.add(int(ligand.atoms[position].index))
    attached_hydrogens = _ligand_attached_hydrogen_atom_indices(ligand)
    donor_count = len(participating_ligand_indices & attached_hydrogens)
    acceptor_count = len(participating_ligand_indices)
    polar_site_elements = sorted(
        {
            ligand_elements[ligand_heavy_positions[int(i_local)]]
            for i_local in (
                torch.unique(hbond_pairs[:, 0]).tolist()
                if hbond_pairs.numel() > 0
                else []
            )
        }
    )

    report.update(
        {
            "hbonds": hbonds,
            "hydrophobic_contacts": hydrophobic,
            "polar_electrostatic_contacts": polar_electrostatic,
            "steric_clashes": steric_clashes,
            "key_residues": sorted(key_residues),
            "hbond_count": len(sorted_by_kind["hbonds"]),
            "hydrophobic_count": len(sorted_by_kind["hydrophobic_contacts"]),
            "polar_electrostatic_count": len(
                sorted_by_kind["polar_electrostatic_contacts"]
            ),
            "clash_count": len(sorted_by_kind["steric_clashes"]),
            "steric_clash_count": len(sorted_by_kind["steric_clashes"]),
            "counts": {
                "hbond": len(sorted_by_kind["hbonds"]),
                "hydrophobic": len(sorted_by_kind["hydrophobic_contacts"]),
                "polar_electrostatic": len(
                    sorted_by_kind["polar_electrostatic_contacts"]
                ),
                "steric_clash": len(sorted_by_kind["steric_clashes"]),
            },
            "donor_count": donor_count,
            "acceptor_count": acceptor_count,
            "mapped_site_count": 0,
            "site_count": acceptor_count,
            "polar_site_elements": polar_site_elements,
            "truncated": bool(truncated_categories),
            "truncated_categories": truncated_categories,
        }
    )
    return report


__all__ = [
    "CLASH_VDW_OVERLAP_SCALE",
    "CLAIM_BOUNDARY",
    "HBOND_CUTOFF_ANGSTROM",
    "HYDROPHOBIC_CUTOFF_ANGSTROM",
    "MAX_CONTACTS_PER_CATEGORY",
    "POLAR_ELECTROSTATIC_CUTOFF_ANGSTROM",
    "REPORT_VERSION",
    "SCHEMA_ID",
    "analyze_pose_interactions",
]
