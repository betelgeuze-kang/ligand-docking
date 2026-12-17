"""Wave-11 independent QA for the static SF-1A run artifact audit.

All fixtures are synthetic files under ``tmp_path``.  No CASF/PDB/SDF/pickle
input is opened, no product code is imported by the audit tool, and no product
file is modified by this test module.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIT_TOOL = REPO_ROOT / "tools" / "r7" / "audit_sf1a_run_artifacts.py"
FIXED_CANDIDATES = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
TARGET_ID = "1gpk"
RUNNER_CONTRACT = "r7-sf1a-preparation-runner/1.0.0"
MANIFEST_CONTRACT = "r7-sf1a-artifact-manifest/1.0.0"
STORE_CONTRACT = "r7-sf1a-artifact-store/1.0.0"
APPROVAL_CONTRACT = "r7-sf1a-execution-approval/1.0.0"
BINDING_CONTRACT = "r7-sf1a-preparation-binding/1.0.0"
MOLECULE_CONTRACT = "r7-sf1a-molecule-artifact/1.0.0"
PREPARATION_CONTRACT = "r7-sf1a-input-preparation/2.0.0"
REFERENCE_CONTRACT = "r7-sf1a-reference-record/1.0.0"
CHARGE_CONTRACT = "r7-sf1a-formal-charge/1.0.0"
CHARGE_MODEL = "formal-charge/1.0.0"
H_PARENT_CONTRACT = "r7-sf1a-hydrogen-parent-map/1.0.0"
GEOMETRY_CONTRACT = "hydrogen-geometry/1.0.0"
PREPARATION_POLICY = "r7-sf1a-preserve-explicit-h/1.0.0"
SANITIZATION_POLICY = "rdkit-sanitize-fail-closed/1.0.0"
REFERENCE_LIGAND_KEY = "HUP:A:1540 "
H_BOND_LENGTHS = {6: 1.09, 7: 1.01, 8: 0.96}
HEAVY_ELEMENTS = ["C", "O", "N"] + ["C"] * 11 + ["N"] + ["C"] * 3
TETRAHEDRAL = [
    np.array([1.0, 1.0, 1.0], dtype=np.float64) / math.sqrt(3.0),
    np.array([1.0, -1.0, -1.0], dtype=np.float64) / math.sqrt(3.0),
    np.array([-1.0, 1.0, -1.0], dtype=np.float64) / math.sqrt(3.0),
    np.array([-1.0, -1.0, 1.0], dtype=np.float64) / math.sqrt(3.0),
]


def _canonical_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")


def _digest(payload: Any) -> str:
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _opaque(label: str) -> str:
    return hashlib.sha256(("wave11-opaque:" + label).encode("utf-8")).hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_canonical_bytes(payload))


def _write_npy(path: Path, array: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.save(path, np.ascontiguousarray(array, dtype=np.float64))


def _coordinates_digest(array: np.ndarray) -> str:
    contiguous = np.ascontiguousarray(array, dtype=np.float64).astype("<f8", copy=False)
    return hashlib.sha256(contiguous.tobytes(order="C")).hexdigest()


def _record_charge_digest(charges: list[int]) -> str:
    return _digest(
        {
            "contract": MOLECULE_CONTRACT,
            "formal_charges": [int(charge) for charge in charges],
            "total_formal_charge": sum(int(charge) for charge in charges),
        }
    )


def _source_charge_digest(charges: list[int]) -> str:
    return _digest(
        {
            "contract": CHARGE_CONTRACT,
            "charge_model": CHARGE_MODEL,
            "formal_charges": [int(charge) for charge in charges],
            "total_formal_charge": sum(int(charge) for charge in charges),
        }
    )


def _residue_digest(molecule_kind: str, atoms: list[dict[str, Any]]) -> str:
    rows = [
        {"index": atom["index"], **atom["residue_identity"]}
        for atom in atoms
        if atom.get("residue_identity") is not None
    ]
    return _digest(
        {
            "contract": MOLECULE_CONTRACT,
            "molecule_kind": molecule_kind,
            "atoms": rows,
        }
    )


def _identity_digest(
    *,
    molecule_kind: str,
    molecule_id: str,
    atom_count: int,
    bond_count: int,
    heavy_atom_count: int,
    explicit_hydrogen_count: int,
    digests: dict[str, str],
) -> str:
    return _digest(
        {
            "contract": MOLECULE_CONTRACT,
            "molecule_kind": molecule_kind,
            "id": molecule_id,
            "atom_count": atom_count,
            "bond_count": bond_count,
            "heavy_atom_count": heavy_atom_count,
            "explicit_hydrogen_count": explicit_hydrogen_count,
            "topology_sha256": digests["topology_sha256"],
            "coordinates_sha256": digests["coordinates_sha256"],
            "charge_sha256": digests["charge_sha256"],
            "residue_identity_sha256": digests["residue_identity_sha256"],
        }
    )


def _atom(
    index: int,
    element: str,
    *,
    formal_charge: int = 0,
    hybridization: str,
    hydrogen_parent_index: int | None = None,
    residue_identity: dict[str, Any] | None = None,
    aromatic: bool = False,
) -> dict[str, Any]:
    atomic_numbers = {"H": 1, "C": 6, "N": 7, "O": 8, "S": 16}
    return {
        "atomic_number": atomic_numbers[element],
        "aromatic": aromatic,
        "chiral_tag": "CHI_UNSPECIFIED",
        "formal_charge": formal_charge,
        "hybridization": hybridization,
        "hydrogen_parent_index": hydrogen_parent_index,
        "index": index,
        "isotope": 0,
        "no_implicit": False,
        "num_explicit_hs": 0,
        "radical_electrons": 0,
        "residue_identity": residue_identity,
    }


def _bond(begin: int, end: int, order: str = "SINGLE", aromatic: bool = False) -> dict[str, Any]:
    return {
        "aromatic": aromatic,
        "begin": begin,
        "end": end,
        "order": order,
        "stereo": "STEREONONE",
        "stereo_atoms": [],
    }


def _topology(
    atoms: list[dict[str, Any]], bonds: list[dict[str, Any]], molecule_kind: str
) -> dict[str, Any]:
    return {
        "atom_count": len(atoms),
        "atoms": atoms,
        "bond_count": len(bonds),
        "bonds": bonds,
        "contract": MOLECULE_CONTRACT,
        "molecule_kind": molecule_kind,
    }


def _make_units(atom_count: int) -> dict[str, Any]:
    return {
        "coordinates_dtype": "float64",
        "coordinates_order": "C",
        "coordinates_shape": [atom_count, 3],
        "length": "angstrom",
    }


def _geometry_report(
    coordinates: np.ndarray,
    parent_map: list[list[int]],
    *,
    accepted: bool = True,
) -> dict[str, Any]:
    parent_by_hydrogen = {hydrogen: parent for hydrogen, parent in parent_map}
    heavy_atom_count = 18
    hydrogen_count = 19
    max_deviation = 0.0
    for hydrogen in range(18, 37):
        parent = parent_by_hydrogen[hydrogen]
        parent_element = HEAVY_ELEMENTS[parent]
        reference = H_BOND_LENGTHS[{"C": 6, "N": 7, "O": 8}[parent_element]]
        distance = float(np.linalg.norm(coordinates[hydrogen] - coordinates[parent]))
        max_deviation = max(max_deviation, abs(distance - reference))
    min_contact = None
    for left in range(18, 37):
        for right in range(left + 1, 37):
            distance = float(np.linalg.norm(coordinates[left] - coordinates[right]))
            min_contact = distance if min_contact is None else min(min_contact, distance)
    return {
        "accepted": accepted,
        "angle_violations": [],
        "bond_length_violations": [],
        "contact_violations": [],
        "contract": GEOMETRY_CONTRACT,
        "heavy_atom_count": heavy_atom_count,
        "hydrogen_count": hydrogen_count,
        "maximum_bond_length_deviation_angstrom": max_deviation,
        "minimum_hydrogen_contact_angstrom": min_contact,
        "offending_hydrogens": [],
        "topology_violations": [],
        "truncated": False,
        "violation_count": 0 if accepted else 1,
    }


def _ligand_parents() -> list[int]:
    parents: list[int] = []
    parents.extend([0, 0, 0])
    parents.append(1)
    parents.extend([2, 2])
    parents.extend([index for index in range(3, 14)])
    parents.extend([14, 14])
    assert len(parents) == 19
    return parents


def _make_ligand(
    candidate_id: str,
    *,
    casf_pin: str,
    rev7_pin: str,
    net_charge_zero: bool = False,
    geometry_scale: float = 1.0,
    include_geometry_report: bool = True,
) -> dict[str, Any]:
    parents = _ligand_parents()
    elements = HEAVY_ELEMENTS + ["H"] * 19
    coordinates = np.zeros((37, 3), dtype=np.float64)
    for index in range(18):
        coordinates[index] = [
            4.0 * index,
            0.25 * ((index * 3) % 5),
            0.125 * ((index * 7) % 4),
        ]
    parent_counts: dict[int, int] = {}
    for parent in parents:
        parent_counts[parent] = parent_counts.get(parent, 0) + 1
    used: dict[int, int] = {}
    hydrogen_index = 18
    parent_map: list[list[int]] = []
    for parent in parents:
        child_number = used.get(parent, 0)
        used[parent] = child_number + 1
        direction = TETRAHEDRAL[child_number % 4]
        reference = H_BOND_LENGTHS[{"C": 6, "N": 7, "O": 8}[HEAVY_ELEMENTS[parent]]]
        coordinates[hydrogen_index] = coordinates[parent] + direction * reference * geometry_scale
        parent_map.append([hydrogen_index, parent])
        hydrogen_index += 1
    parent_by_hydrogen = {hydrogen: parent for hydrogen, parent in parent_map}
    charges = [0] * 37
    charges[14] = 0 if net_charge_zero else 1
    atoms: list[dict[str, Any]] = []
    for index, element in enumerate(elements):
        if element == "H":
            atoms.append(
                _atom(
                    index,
                    element,
                    hybridization="S",
                    hydrogen_parent_index=parent_by_hydrogen[index],
                )
            )
        else:
            atoms.append(
                _atom(index, element, formal_charge=charges[index], hybridization="SP3")
            )
    bonds = [_bond(index, index + 1, "DOUBLE" if index == 0 else "SINGLE") for index in range(17)]
    for hydrogen, parent in parent_map:
        bonds.append(_bond(hydrogen, parent, "SINGLE"))
    topology = _topology(atoms, bonds, "ligand")

    raw_coordinate_pin = _opaque("raw-coordinates:" + candidate_id)
    prepared_coordinate_pin = _opaque("prepared-coordinates:" + candidate_id)
    source = {
        "atom_count": 37,
        "atom_order": elements,
        "atom_typing_contract": "r7-sf1a-atom-typing/1.0.0",
        "atom_typing_sha256": _opaque("atom-typing:" + candidate_id),
        "candidate_id": candidate_id,
        "casf_file_sha256": casf_pin,
        "charge_model": CHARGE_MODEL,
        "charge_policy": "r7-sf1a-formal-charge-only/1.0.0",
        "charge_sha256": _source_charge_digest(charges),
        "contract": PREPARATION_CONTRACT,
        "coordinate_order_preserved": True,
        "coordinate_tolerance_angstrom": 0.0,
        "expected_element_counts": [["C", 15], ["H", 19], ["N", 2], ["O", 1]],
        "expected_heavy_atom_count": 18,
        "expected_heavy_atom_order": HEAVY_ELEMENTS,
        "expected_hydrogen_atom_count": 19,
        "expected_net_charge": 1,
        "expected_total_atom_count": 37,
        "explicit_hydrogens_preserved": True,
        "formal_charges": charges,
        "heavy_atom_count": 18,
        "heavy_atom_indices": list(range(18)),
        "heavy_atom_order": HEAVY_ELEMENTS,
        "heavy_coordinates_sha256_after": _opaque("heavy-coordinates:" + candidate_id),
        "heavy_coordinates_sha256_before": _opaque("heavy-coordinates:" + candidate_id),
        "heavy_topology_sha256": _opaque("heavy-topology:" + candidate_id),
        "hydrogen_count": 19,
        "hydrogen_parent_map": parent_map,
        "hydrogen_parent_map_sha256": _digest(
            {"contract": H_PARENT_CONTRACT, "pairs": parent_map}
        ),
        "hydrogen_policy": "r7-sf1a-preserve-explicit-h/1.0.0",
        "preparation_policy": PREPARATION_POLICY,
        "prepared_coordinate_sha256": prepared_coordinate_pin,
        "protonation_policy": "r7-sf1a-explicit-formal-charge/1.0.0",
        "rev7_mapping_sha256": rev7_pin,
        "rev7_proposal_sha256": None,
        "sanitization_policy": SANITIZATION_POLICY,
        "source_atom_count": 37,
        "source_atom_order": elements,
        "source_coordinate_sha256": raw_coordinate_pin,
        "source_hydrogen_count": 19,
        "target_id": TARGET_ID,
        "topology_sha256": _opaque("source-topology:" + candidate_id),
        "total_formal_charge": sum(charges),
    }
    source_record_sha = _digest(source)
    digests = {
        "topology_sha256": _digest(topology),
        "coordinates_sha256": _coordinates_digest(coordinates),
        "charge_sha256": _record_charge_digest(charges),
        "residue_identity_sha256": _residue_digest("ligand", atoms),
    }
    digests["identity_sha256"] = _identity_digest(
        molecule_kind="ligand",
        molecule_id=candidate_id,
        atom_count=37,
        bond_count=len(bonds),
        heavy_atom_count=18,
        explicit_hydrogen_count=19,
        digests=digests,
    )
    record: dict[str, Any] = {
        "atom_count": 37,
        "bond_count": len(bonds),
        "contract": MOLECULE_CONTRACT,
        "digests": digests,
        "explicit_hydrogen_count": 19,
        "heavy_atom_count": 18,
        "id": candidate_id,
        "molecule_kind": "ligand",
        "source_record": source,
        "source_record_sha256": source_record_sha,
        "units": _make_units(37),
    }
    report = _geometry_report(coordinates, parent_map, accepted=True)
    if include_geometry_report:
        record["hydrogen_geometry"] = report
    return {
        "candidate_id": candidate_id,
        "topology": topology,
        "record": record,
        "coordinates": coordinates,
        "source": source,
        "parent_map": parent_map,
        "geometry_report": report,
    }


def _make_receptor() -> dict[str, Any]:
    elements = ["C"] * 14 + ["N"] * 5 + ["O"] * 4 + ["S"] * 1
    coordinates = np.zeros((24, 3), dtype=np.float64)
    for index in range(24):
        coordinates[index] = [
            2.5 * index,
            0.2 * ((index * 3) % 5),
            -0.15 * ((index * 7) % 4),
        ]
    atoms: list[dict[str, Any]] = []
    for index, element in enumerate(elements):
        residue_identity = {
            "atom_name": f"{element}{index}",
            "chain_id": "A",
            "insertion_code": " ",
            "residue_name": "SER",
            "residue_number": index // 4 + 1,
        }
        atoms.append(
            _atom(
                index,
                element,
                hybridization="SP3",
                residue_identity=residue_identity,
            )
        )
    bonds = [_bond(index, index + 1) for index in range(23)]
    topology = _topology(atoms, bonds, "receptor")
    charges = [0] * 24
    receptor_topology_pin = _opaque("receptor-topology")
    receptor_coordinates_pin = _opaque("receptor-coordinates")
    pocket_indices = list(range(24))
    receptor_system_sha = _digest(
        {
            "contract": "r7-sf1a-receptor-fingerprint/1.0.0",
            "target_id": TARGET_ID,
            "receptor_topology_sha256": receptor_topology_pin,
            "receptor_coordinates_sha256": receptor_coordinates_pin,
            "receptor_atom_count": 24,
            "receptor_heavy_atom_count": 24,
        }
    )
    pocket_sha = _digest(
        {
            "contract": "r7-sf1a-pocket-definition/1.0.0",
            "target_id": TARGET_ID,
            "pocket_universe": "ATOM",
            "pocket_atom_indices": pocket_indices,
            "receptor_system_sha256": receptor_system_sha,
        }
    )
    source = {
        "contract": PREPARATION_CONTRACT,
        "pocket_atom_count": 24,
        "pocket_atom_indices": pocket_indices,
        "pocket_definition_sha256": pocket_sha,
        "pocket_universe": "ATOM",
        "receptor_atom_count": 24,
        "receptor_atom_order": elements,
        "receptor_coordinates_sha256": receptor_coordinates_pin,
        "receptor_element_counts": [["C", 14], ["N", 5], ["O", 4], ["S", 1]],
        "receptor_heavy_atom_count": 24,
        "receptor_system_sha256": receptor_system_sha,
        "receptor_topology_sha256": receptor_topology_pin,
        "sanitization_policy": SANITIZATION_POLICY,
        "target_id": TARGET_ID,
    }
    digests = {
        "topology_sha256": _digest(topology),
        "coordinates_sha256": _coordinates_digest(coordinates),
        "charge_sha256": _record_charge_digest(charges),
        "residue_identity_sha256": _residue_digest("receptor", atoms),
    }
    digests["identity_sha256"] = _identity_digest(
        molecule_kind="receptor",
        molecule_id=TARGET_ID,
        atom_count=24,
        bond_count=23,
        heavy_atom_count=24,
        explicit_hydrogen_count=0,
        digests=digests,
    )
    record = {
        "atom_count": 24,
        "bond_count": 23,
        "contract": MOLECULE_CONTRACT,
        "digests": digests,
        "explicit_hydrogen_count": 0,
        "heavy_atom_count": 24,
        "id": TARGET_ID,
        "molecule_kind": "receptor",
        "source_record": source,
        "source_record_sha256": _digest(source),
        "units": _make_units(24),
    }
    return {
        "topology": topology,
        "record": record,
        "coordinates": coordinates,
        "source": source,
        "elements": elements,
    }


def _make_reference(
    *,
    frame_complex_sha256: str,
    frame_freeze_sha256: str,
    reference_mapping_sha256: str,
) -> dict[str, Any]:
    elements = ["C", "O", "N"] * 6
    coordinates = np.zeros((18, 3), dtype=np.float64)
    for index in range(18):
        coordinates[index] = [
            0.75 * index,
            0.2 * ((index * 3) % 4),
            -0.1 * ((index * 5) % 3),
        ]
    atoms = [_atom(index, element, hybridization="UNSPECIFIED") for index, element in enumerate(elements)]
    topology = _topology(atoms, [], "ligand")
    source = {
        "contract": REFERENCE_CONTRACT,
        "record": {
            "atom_count": 18,
            "coordinate_frame": "CARTESIAN_FROZEN_COMPLEX",
            "frame_complex_sha256": frame_complex_sha256,
            "frame_evidence_contract": "r7-1b6-frame-evidence/1.0.0",
            "frame_freeze_sha256": frame_freeze_sha256,
            "ligand_key": REFERENCE_LIGAND_KEY,
            "mapping_sha256": reference_mapping_sha256,
            "target_id": TARGET_ID,
        },
        "reference_atom_count": 18,
        "reference_atom_order": elements,
        "reference_coordinate_sha256": _opaque("reference-coordinate"),
    }
    charges = [0] * 18
    digests = {
        "topology_sha256": _digest(topology),
        "coordinates_sha256": _coordinates_digest(coordinates),
        "charge_sha256": _record_charge_digest(charges),
        "residue_identity_sha256": _residue_digest("ligand", atoms),
    }
    digests["identity_sha256"] = _identity_digest(
        molecule_kind="ligand",
        molecule_id=REFERENCE_LIGAND_KEY,
        atom_count=18,
        bond_count=0,
        heavy_atom_count=18,
        explicit_hydrogen_count=0,
        digests=digests,
    )
    record = {
        "atom_count": 18,
        "bond_count": 0,
        "contract": MOLECULE_CONTRACT,
        "digests": digests,
        "explicit_hydrogen_count": 0,
        "heavy_atom_count": 18,
        "id": REFERENCE_LIGAND_KEY,
        "molecule_kind": "ligand",
        "source_record": source,
        "source_record_sha256": _digest(source),
        "units": _make_units(18),
    }
    return {
        "topology": topology,
        "record": record,
        "coordinates": coordinates,
        "source": source,
        "elements": elements,
    }


def _artifact_mapping(artifact: dict[str, Any], file_hashes: dict[str, str]) -> dict[str, Any]:
    record = artifact["record"]
    digests = record["digests"]
    return {
        "contract": record["contract"],
        "atom_count": record["atom_count"],
        "bond_count": record["bond_count"],
        "heavy_atom_count": record["heavy_atom_count"],
        "explicit_hydrogen_count": record["explicit_hydrogen_count"],
        "topology_sha256": digests["topology_sha256"],
        "coordinates_sha256": digests["coordinates_sha256"],
        "charge_sha256": digests["charge_sha256"],
        "identity_sha256": digests["identity_sha256"],
        "residue_identity_sha256": digests["residue_identity_sha256"],
        "file_sha256": file_hashes,
    }


def build_synthetic_sf1a_run(tmp_path: Path, variant: str | None = None) -> Path:
    """Build a fully sealed synthetic run; ``variant`` introduces controlled defects."""

    run_dir = tmp_path / "sf1a-run"
    for directory in ("receptor", "reference", "candidate_arrays"):
        (run_dir / directory).mkdir(parents=True, exist_ok=True)
    for candidate_id in FIXED_CANDIDATES:
        (run_dir / "ligands" / candidate_id).mkdir(parents=True, exist_ok=True)

    frame_complex_sha = _opaque("frame-complex")
    frame_freeze_sha = _opaque("frame-freeze")
    reference_mapping_sha = _opaque("reference-mapping")
    casf_pins = {candidate_id: _opaque("casf:" + candidate_id) for candidate_id in FIXED_CANDIDATES}
    rev7_pins = {candidate_id: _opaque("rev7:" + candidate_id) for candidate_id in FIXED_CANDIDATES}
    approval = {
        "address_space_limit_bytes": 4 * 1024**3,
        "approval_id": "r7-sf1a-wave11-synthetic-001",
        "approval_message_id": "wave11-synthetic-APPROVED",
        "approval_nonce": "a" * 32,
        "candidate_ids": list(FIXED_CANDIDATES),
        "candidate_set_sha256": _opaque("candidate-set"),
        "casf_file_sha256_by_candidate": casf_pins,
        "claim_path": str(tmp_path / "claim.json"),
        "contract": APPROVAL_CONTRACT,
        "evaluator_calls_allowed": 0,
        "evaluator_global_calls_before": 104,
        "expires_at": "2026-12-16T00:00:00+09:00",
        "frame_complex_sha256": frame_complex_sha,
        "frame_freeze_sha256": frame_freeze_sha,
        "issued_at": "2026-12-15T00:00:00+09:00",
        "loader_source_sha256": _opaque("loader"),
        "policy_document_sha256": _opaque("policy-document"),
        "preparation_policy": PREPARATION_POLICY,
        "provider_source_sha256": _opaque("provider"),
        "reference_mapping_artifact_sha256": _opaque("reference-mapping-artifact"),
        "reference_mapping_sha256": reference_mapping_sha,
        "rev7_mapping_sha256_by_candidate": rev7_pins,
        "rev7_rows_sha256": _opaque("rev7-rows"),
        "runner_source_sha256": _opaque("runner"),
        "selection_file_sha256": _opaque("selection-file"),
        "selection_sha256": _opaque("selection"),
        "status": "APPROVED",
        "target_id": TARGET_ID,
        "wall_time_limit_seconds": 300,
    }
    approval_sha = _digest(approval)
    claim = {
        "approval_id": approval["approval_id"],
        "approval_nonce": approval["approval_nonce"],
        "approval_sha256": approval_sha,
        "claim_path": approval["claim_path"],
    }
    claim_sha = _digest(
        {
            "contract": RUNNER_CONTRACT,
            "kind": "single-use-claim",
            "approval_id": approval["approval_id"],
            "approval_sha256": approval_sha,
            "approval_nonce": approval["approval_nonce"],
            "consumed": True,
        }
    )
    claim["claim_sha256"] = claim_sha

    receipt_pins = {candidate_id: (casf_pins[candidate_id], rev7_pins[candidate_id]) for candidate_id in FIXED_CANDIDATES}
    if variant == "pin_swap":
        swapped = FIXED_CANDIDATES[1]
        receipt_pins[FIXED_CANDIDATES[0]] = (casf_pins[swapped], rev7_pins[swapped])

    receptor = _make_receptor()
    reference = _make_reference(
        frame_complex_sha256=frame_complex_sha,
        frame_freeze_sha256=frame_freeze_sha,
        reference_mapping_sha256=reference_mapping_sha,
    )
    ligands = {
        candidate_id: _make_ligand(
            candidate_id,
            casf_pin=receipt_pins[candidate_id][0],
            rev7_pin=receipt_pins[candidate_id][1],
            net_charge_zero=variant == "net_charge_zero",
            geometry_scale=1.5 if variant == "h_geometry_scale" else 1.0,
            include_geometry_report=variant != "h_geometry_absent",
        )
        for candidate_id in FIXED_CANDIDATES
    }

    _write_json(run_dir / "approval.json", approval)
    _write_json(run_dir / "claim_receipt.json", claim)
    for name, artifact in (("receptor", receptor), ("reference", reference)):
        _write_json(run_dir / name / "topology.json", artifact["topology"])
        _write_npy(run_dir / name / "coordinates.npy", artifact["coordinates"])
        _write_json(run_dir / name / "record.json", artifact["record"])
    for candidate_id, artifact in ligands.items():
        ligand_dir = run_dir / "ligands" / candidate_id
        _write_json(ligand_dir / "topology.json", artifact["topology"])
        _write_npy(ligand_dir / "coordinates.npy", artifact["coordinates"])
        _write_json(ligand_dir / "record.json", artifact["record"])

    def _early_file_hashes(directory: str) -> dict[str, str]:
        return {
            name: _sha_file(run_dir / directory / name)
            for name in ("topology.json", "record.json", "coordinates.npy")
        }

    early_ligand_mappings = {
        candidate_id: _artifact_mapping(ligands[candidate_id], _early_file_hashes(f"ligands/{candidate_id}"))
        for candidate_id in FIXED_CANDIDATES
    }
    early_receptor_mapping = _artifact_mapping(receptor, _early_file_hashes("receptor"))
    early_reference_mapping = _artifact_mapping(reference, _early_file_hashes("reference"))
    early_molecule_digests = {
        "ligands": early_ligand_mappings,
        "receptor": early_receptor_mapping,
        "reference": early_reference_mapping,
    }

    result_rows: list[dict[str, Any]] = []
    for candidate_id, artifact in ligands.items():
        source = artifact["source"]
        record = artifact["record"]
        row: dict[str, Any] = {
            "candidate_id": candidate_id,
            "casf_file_sha256": source["casf_file_sha256"],
            "contract": RUNNER_CONTRACT,
            "failure": None,
            "hydrogen_parent_map": source["hydrogen_parent_map"],
            "peak_rss_bytes": 1024,
            "pocket_diagnostics": {
                "pocket_atom_count": 24,
                "receptor_atom_count": 24,
                "role": "pocket_diagnostics_only",
            },
            "preparation_policy": PREPARATION_POLICY,
            "prepared_atom_order": source["atom_order"],
            "prepared_coordinate_sha256": source["prepared_coordinate_sha256"],
            "prepared_coordinates": artifact["coordinates"].tolist(),
            "prepared_ligand_sha256": record["source_record_sha256"],
            "raw_atom_order": source["atom_order"],
            "raw_coordinate_sha256": source["source_coordinate_sha256"],
            "raw_coordinates": artifact["coordinates"].tolist(),
            "receptor_coordinates_sha256": receptor["source"]["receptor_coordinates_sha256"],
            "reference_coordinates_sha256": reference["source"]["reference_coordinate_sha256"],
            "reference_mapping_sha256": reference_mapping_sha,
            "reload_verified": True,
            "rev7_mapping_sha256": source["rev7_mapping_sha256"],
            "status": "COMPLETED",
            "status_detail": "completed",
            "wall_elapsed_seconds": 0.01,
        }
        if variant != "h_geometry_absent":
            row["hydrogen_geometry"] = artifact["geometry_report"]
        result_rows.append(row)

    binding_payload = {
        "contract": BINDING_CONTRACT,
        "kind": "sf1a-preparation-binding",
        "approval_id": approval["approval_id"],
        "preparation_policy": PREPARATION_POLICY,
        "receptor_system_sha256": receptor["source"]["receptor_system_sha256"],
        "receptor_coordinates_sha256": receptor["source"]["receptor_coordinates_sha256"],
        "reference_coordinates_sha256": reference["source"]["reference_coordinate_sha256"],
        "reference_mapping_sha256": reference_mapping_sha,
        "candidates": [
            {
                "candidate_id": row["candidate_id"],
                "status": row["status"],
                "casf_file_sha256": row["casf_file_sha256"],
                "rev7_mapping_sha256": row["rev7_mapping_sha256"],
                "raw_coordinate_sha256": row["raw_coordinate_sha256"],
                "prepared_coordinate_sha256": row["prepared_coordinate_sha256"],
                "prepared_ligand_sha256": row["prepared_ligand_sha256"],
                "hydrogen_parent_map": row["hydrogen_parent_map"],
            }
            for row in result_rows
        ],
    }
    binding_sha = _digest(binding_payload)
    result_body = {
        "abort_code": None,
        "abort_message": None,
        "address_space_limit_bytes": 4 * 1024**3,
        "address_space_limit_enforced": True,
        "address_space_limit_kind": "RLIMIT_AS",
        "applied_hard_limit_bytes": -1,
        "applied_soft_limit_bytes": 4 * 1024**3,
        "approval_id": approval["approval_id"],
        "attempted_count": 4,
        "candidate_count": 4,
        "candidates": result_rows,
        "claim_receipt": claim,
        "completed_count": 4,
        "contract": RUNNER_CONTRACT,
        "evaluator_calls_after": 105 if variant == "evaluator_after" else 104,
        "evaluator_calls_before": 104,
        "failed_count": 0,
        "failures": [],
        "not_run_count": 0,
        "observed_memory_kind": "peak_rss",
        "output_dir": str(run_dir),
        "peak_rss_bytes": 1024,
        "preparation_binding_sha256": binding_sha,
        "preparation_policy": PREPARATION_POLICY,
        "receptor_coordinates_sha256": receptor["source"]["receptor_coordinates_sha256"],
        "receptor_system_sha256": receptor["source"]["receptor_system_sha256"],
        "reference_coordinates_sha256": reference["source"]["reference_coordinate_sha256"],
        "reference_mapping_sha256": reference_mapping_sha,
        "resource_metrics": {"peak_rss_bytes": 1024},
        "scorer_called": False,
        "scorer_status": "BLOCKED",
        "sf1b_called": variant == "sf1b_called",
        "sf1c_called": False,
        "status": "COMPLETED",
        "wall_elapsed_seconds": 0.01,
        "wall_time_limit_seconds": 300,
    }
    result_wrapper = {
        "artifacts": {
            "artifact_manifest": "artifact_manifest.json",
            "artifact_manifest_contract": MANIFEST_CONTRACT,
            "candidate_statuses": {candidate_id: "COMPLETED" for candidate_id in FIXED_CANDIDATES},
            "complete": True,
            "counts": {
                "completed_candidates": 4,
                "failed_candidates": 0,
                "not_run_candidates": 0,
                "required_candidates": 4,
            },
            "molecule_digests": early_molecule_digests,
            "receptor_target_id": TARGET_ID,
            "reference_ligand_key": REFERENCE_LIGAND_KEY,
            "store_contract": STORE_CONTRACT,
            "status": "COMPLETED",
        },
        "contract": RUNNER_CONTRACT,
        "kind": "preparation-run-result",
        "preparation_binding_sha256": binding_sha,
        "result": result_body,
        "result_sha256": _digest(result_body),
        "scorer_status": "BLOCKED",
    }
    _write_json(run_dir / "result.json", result_wrapper)

    if variant not in {"omit_candidate_arrays"}:
        for candidate_id, artifact in ligands.items():
            source = artifact["source"]
            record = artifact["record"]
            payload: dict[str, Any] = {
                "candidate_id": candidate_id,
                "casf_file_sha256": source["casf_file_sha256"],
                "contract": RUNNER_CONTRACT,
                "heavy_atom_indices": source["heavy_atom_indices"],
                "hydrogen_parent_map": source["hydrogen_parent_map"],
                "hydrogen_parent_map_sha256": source["hydrogen_parent_map_sha256"],
                "kind": "candidate-coordinate-evidence",
                "preparation_policy": PREPARATION_POLICY,
                "prepared_atom_order": source["atom_order"],
                "prepared_coordinate_sha256": source["prepared_coordinate_sha256"],
                "prepared_coordinates": artifact["coordinates"].tolist(),
                "prepared_ligand_sha256": record["source_record_sha256"],
                "prepared_record": copy.deepcopy(source),
                "raw_atom_order": source["atom_order"],
                "raw_coordinate_sha256": source["source_coordinate_sha256"],
                "raw_coordinates": artifact["coordinates"].tolist(),
                "rev7_mapping_sha256": source["rev7_mapping_sha256"],
            }
            payload["evidence_sha256"] = _digest(payload)
            _write_json(run_dir / "candidate_arrays" / f"{candidate_id}.json", payload)

    receptor_reference: dict[str, Any] = {
        "candidate_id": None,
        "contract": RUNNER_CONTRACT,
        "kind": "receptor-reference-coordinate-evidence",
        "pocket_atom_indices": receptor["source"]["pocket_atom_indices"],
        "pocket_definition_sha256": receptor["source"]["pocket_definition_sha256"],
        "prepared_coordinate_sha256": receptor["source"]["receptor_coordinates_sha256"],
        "prepared_coordinates": receptor["coordinates"].tolist(),
        "raw_coordinate_sha256": receptor["source"]["receptor_coordinates_sha256"],
        "raw_coordinates": receptor["coordinates"].tolist(),
        "receptor_atom_count": 24,
        "receptor_atom_order": receptor["source"]["receptor_atom_order"],
        "receptor_system_sha256": receptor["source"]["receptor_system_sha256"],
        "reference_atom_count": 18,
        "reference_atom_order": reference["source"]["reference_atom_order"],
        "reference_coordinate_sha256": reference["source"]["reference_coordinate_sha256"],
        "reference_coordinates": reference["coordinates"].tolist(),
        "reference_mapping_sha256": reference_mapping_sha,
    }
    receptor_reference["evidence_sha256"] = _digest(receptor_reference)
    _write_json(run_dir / "receptor_reference.json", receptor_reference)

    if variant != "omit_progress":
        progress: dict[str, Any] = {
            "abort_code": None,
            "abort_message": None,
            "address_space_limit_bytes": 4 * 1024**3,
            "approval_id": approval["approval_id"],
            "attempted_count": 4,
            "candidate_count": 4,
            "candidate_ids": list(FIXED_CANDIDATES),
            "candidates": result_rows,
            "claim_receipt": claim,
            "completed_count": 4,
            "contract": RUNNER_CONTRACT,
            "failed_count": 0,
            "failures": [],
            "kind": "preparation-run-progress",
            "not_run_count": 0,
            "output_dir": str(run_dir),
            "phase": "finalizing",
            "preparation_policy": PREPARATION_POLICY,
            "receptor_coordinates_sha256": receptor["source"]["receptor_coordinates_sha256"],
            "receptor_system_sha256": receptor["source"]["receptor_system_sha256"],
            "reference_coordinates_sha256": reference["source"]["reference_coordinate_sha256"],
            "reference_mapping_sha256": reference_mapping_sha,
            "resource_metrics": {"peak_rss_bytes": 1024},
            "status": "RUNNING",
            "wall_time_limit_seconds": 300,
        }
        progress["progress_sha256"] = _digest(progress)
        _write_json(run_dir / "progress.json", progress)

    ledger: dict[str, Any] = {
        "abort_code": None,
        "abort_message": None,
        "address_space_limit_bytes": 4 * 1024**3,
        "address_space_limit_enforced": True,
        "address_space_limit_kind": "RLIMIT_AS",
        "applied_hard_limit_bytes": -1,
        "applied_soft_limit_bytes": 4 * 1024**3,
        "approval_id": approval["approval_id"],
        "attempted_count": 4,
        "candidate_count": 4,
        "candidate_statuses": [
            {
                "candidate_id": candidate_id,
                "failure": None,
                "status": "COMPLETED",
                "status_detail": "completed",
            }
            for candidate_id in FIXED_CANDIDATES
        ],
        "completed_count": 4,
        "contract": RUNNER_CONTRACT,
        "failed_count": 0,
        "failures": [],
        "kind": "failure-accounting",
        "no_automatic_regeneration": True,
        "not_run_count": 0,
        "observed_memory_kind": "peak_rss",
        "peak_rss_bytes": 1024,
        "wall_elapsed_seconds": 0.01,
        "wall_time_limit_seconds": 300,
    }
    ledger["ledger_sha256"] = _digest(ledger)
    _write_json(run_dir / "failure_ledger.json", ledger)

    files = sorted(
        path.relative_to(run_dir).as_posix()
        for path in run_dir.rglob("*")
        if path.is_file() and path.name != "artifact_manifest.json"
    )
    file_digests = {
        relative: {
            "sha256": _sha_file(run_dir / relative),
            "size": (run_dir / relative).stat().st_size,
        }
        for relative in files
    }

    ligand_mappings = early_ligand_mappings
    receptor_mapping = early_receptor_mapping
    reference_mapping = early_reference_mapping
    manifest = {
        "approval_file_sha256": file_digests["approval.json"]["sha256"],
        "artifact_files": [
            {
                "path": relative,
                "sha256": file_digests[relative]["sha256"],
                "size": file_digests[relative]["size"],
            }
            for relative in files
        ],
        "candidate_statuses": {candidate_id: "COMPLETED" for candidate_id in FIXED_CANDIDATES},
        "candidates": {
            candidate_id: {
                "artifact": ligand_mappings[candidate_id],
                "artifact_directory": f"ligands/{candidate_id}",
                "candidate_id": candidate_id,
                "failure": None,
                "failure_recorded_in_failure_ledger": False,
                "status": "COMPLETED",
            }
            for candidate_id in FIXED_CANDIDATES
        },
        "claim_receipt_file_sha256": file_digests["claim_receipt.json"]["sha256"],
        "complete": variant != "manifest_incomplete",
        "contract": MANIFEST_CONTRACT,
        "counts": {
            "artifact_files": len(files),
            "completed_candidates": 4,
            "failed_candidates": 0,
            "not_run_candidates": 0,
            "required_candidates": 4,
        },
        "failure_ledger_digest_sha256": ledger["ledger_sha256"],
        "failure_ledger_file_sha256": file_digests["failure_ledger.json"]["sha256"],
        "file_digests": file_digests,
        "molecule_digests": {
            "ligands": ligand_mappings,
            "receptor": receptor_mapping,
            "reference": reference_mapping,
        },
        "receptor": {
            "artifact": receptor_mapping,
            "artifact_directory": "receptor",
            "target_id": TARGET_ID,
        },
        "reference": {
            "artifact": reference_mapping,
            "artifact_directory": "reference",
            "ligand_key": REFERENCE_LIGAND_KEY,
            "record": reference["source"]["record"],
        },
        "required_candidate_ids": list(FIXED_CANDIDATES),
        "result_file_sha256": file_digests["result.json"]["sha256"],
        "result_sha256": result_wrapper["result_sha256"],
        "run_identity": {
            "approval_id": approval["approval_id"],
            "approval_nonce": approval["approval_nonce"],
            "approval_sha256": approval_sha,
            "candidate_ids": list(FIXED_CANDIDATES),
            "claim_sha256": claim_sha,
            "preparation_policy": PREPARATION_POLICY,
            "target_id": TARGET_ID,
        },
        "status": "COMPLETED",
        "store_contract": STORE_CONTRACT,
    }
    _write_json(run_dir / "artifact_manifest.json", manifest)
    return run_dir


def _run_audit(run_dir: Path, tmp_path: Path) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    json_out = tmp_path / "audit-report.json"
    completed = subprocess.run(
        [sys.executable, str(AUDIT_TOOL), str(run_dir), "--json-out", str(json_out)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    report = json.loads(json_out.read_text(encoding="utf-8"))
    return completed, report


def _failure_codes(report: dict[str, Any]) -> set[str]:
    return {failure["code"] for failure in report["failures"]}


def _snapshot(run_dir: Path) -> dict[str, str]:
    return {
        path.relative_to(run_dir).as_posix(): _sha_file(path)
        for path in run_dir.rglob("*")
        if path.is_file()
    }


def test_valid_synthetic_run_passes_and_is_read_only(tmp_path: Path) -> None:
    run_dir = build_synthetic_sf1a_run(tmp_path)
    before = _snapshot(run_dir)
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 0, completed.stderr
    assert report["status"] == "PASS"
    assert report["exit_code"] == 0
    assert report["failures"] == []
    assert report["summary"]["artifact_files_verified"] == report["summary"]["artifact_files_listed"]
    assert report["summary"]["evaluator_calls_before"] == 104
    assert report["summary"]["evaluator_calls_after"] == 104
    assert report["summary"]["sf1b_called"] == 0
    assert report["summary"]["sf1c_called"] == 0
    assert "SF-1A independent artifact audit: PASS" in completed.stderr
    json_stdout = json.loads(completed.stdout)
    assert json_stdout["status"] == "PASS"
    assert _snapshot(run_dir) == before


def test_audit_tool_does_not_import_product_preparation_code() -> None:
    tree = ast.parse(AUDIT_TOOL.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    assert not any(module.startswith("betelgeuze") for module in modules)


@pytest.mark.parametrize("scenario", ["missing_dir", "missing_manifest", "corrupt_manifest"])
def test_invalid_input_returns_exit_code_2(tmp_path: Path, scenario: str) -> None:
    if scenario == "missing_dir":
        run_dir = tmp_path / "does-not-exist"
    elif scenario == "missing_manifest":
        run_dir = tmp_path / "empty-run"
        run_dir.mkdir()
    else:
        run_dir = tmp_path / "corrupt-run"
        run_dir.mkdir()
        (run_dir / "artifact_manifest.json").write_text("{not valid json", encoding="utf-8")
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 2
    assert report["status"] == "INVALID_INPUT"
    assert report["exit_code"] == 2
    assert _failure_codes(report) == {"INVALID_INPUT"}


def _mutate_ligand_topology(run_dir: Path, candidate_id: str, mutate) -> None:
    path = run_dir / "ligands" / candidate_id / "topology.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    mutate(payload)
    _write_json(path, payload)


def _flip_coordinate_bit(path: Path) -> None:
    array = np.load(path, allow_pickle=False)
    view = array.view(np.uint8).copy()
    view[0] ^= 1
    _write_npy(path, view.view(np.float64))


@pytest.mark.parametrize(
    ("tamper", "expected_code"),
    [
        ("coordinate_bit", "MANIFEST_FILE_SHA_MISMATCH"),
        ("bond_order", "MANIFEST_FILE_SHA_MISMATCH"),
        ("formal_charge", "CANDIDATE_FORMAL_CHARGE"),
        ("h_parent", "CANDIDATE_H_PARENT_MISMATCH"),
        ("candidate_swap", "MANIFEST_FILE_SHA_MISMATCH"),
        ("receptor_swap", "MANIFEST_FILE_SHA_MISMATCH"),
        ("reference_coordinate", "MANIFEST_FILE_SHA_MISMATCH"),
        ("incomplete_manifest", "MANIFEST_INCOMPLETE"),
        ("missing_candidate_file", "MISSING_ARTIFACT"),
    ],
)
def test_tampered_or_incomplete_runs_are_rejected(
    tmp_path: Path, tamper: str, expected_code: str
) -> None:
    if tamper == "incomplete_manifest":
        run_dir = build_synthetic_sf1a_run(tmp_path, variant="manifest_incomplete")
    else:
        run_dir = build_synthetic_sf1a_run(tmp_path)
    if tamper == "coordinate_bit":
        _flip_coordinate_bit(run_dir / "ligands" / "1gpk_159" / "coordinates.npy")
    elif tamper == "bond_order":
        def change_bond(payload: dict[str, Any]) -> None:
            for bond in payload["bonds"]:
                if bond["order"] == "SINGLE":
                    bond["order"] = "DOUBLE"
                    return
            raise AssertionError("no SINGLE bond found")

        _mutate_ligand_topology(run_dir, "1gpk_159", change_bond)
    elif tamper == "formal_charge":
        def change_charge(payload: dict[str, Any]) -> None:
            payload["atoms"][14]["formal_charge"] = 2

        _mutate_ligand_topology(run_dir, "1gpk_159", change_charge)
    elif tamper == "h_parent":
        def change_parent(payload: dict[str, Any]) -> None:
            for atom in payload["atoms"]:
                if atom["atomic_number"] == 1:
                    atom["hydrogen_parent_index"] = 1
                    return

        _mutate_ligand_topology(run_dir, "1gpk_159", change_parent)
    elif tamper == "candidate_swap":
        first = run_dir / "ligands" / "1gpk_159"
        second = run_dir / "ligands" / "1gpk_182"
        temporary = run_dir / "ligands" / ".swap"
        first.rename(temporary)
        second.rename(first)
        temporary.rename(second)
    elif tamper == "receptor_swap":
        donor = build_synthetic_sf1a_run(tmp_path / "donor")
        donor_coordinates = np.load(donor / "receptor" / "coordinates.npy", allow_pickle=False)
        donor_coordinates[0, 0] += 0.5
        _write_npy(donor / "receptor" / "coordinates.npy", donor_coordinates)
        shutil.rmtree(run_dir / "receptor")
        shutil.copytree(donor / "receptor", run_dir / "receptor")
    elif tamper == "reference_coordinate":
        _flip_coordinate_bit(run_dir / "reference" / "coordinates.npy")
    elif tamper == "missing_candidate_file":
        (run_dir / "ligands" / "1gpk_231" / "record.json").unlink()
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 3, report
    assert report["status"] == "FAIL"
    assert expected_code in _failure_codes(report)


def test_missing_hydrogen_geometry_evidence_is_an_audit_failure(tmp_path: Path) -> None:
    run_dir = build_synthetic_sf1a_run(tmp_path, variant="h_geometry_absent")
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 3
    assert _failure_codes(report) == {"HYDROGEN_GEOMETRY_EVIDENCE_MISSING"}
    assert len(report["failures"]) == 4


def test_self_consistent_bad_geometry_is_rejected_independently(tmp_path: Path) -> None:
    run_dir = build_synthetic_sf1a_run(tmp_path, variant="h_geometry_scale")
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 3
    assert "CANDIDATE_H_GEOMETRY_INVALID" in _failure_codes(report)


def test_evaluator_call_change_is_rejected(tmp_path: Path) -> None:
    run_dir = build_synthetic_sf1a_run(tmp_path, variant="evaluator_after")
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 3
    assert "EVALUATOR_CHANGED" in _failure_codes(report)
    assert "EVALUATOR_AFTER" in _failure_codes(report)


def test_sf1b_called_is_rejected(tmp_path: Path) -> None:
    run_dir = build_synthetic_sf1a_run(tmp_path, variant="sf1b_called")
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 3
    assert "SF1BC_CALLED" in _failure_codes(report)


def test_self_consistent_candidate_pin_swap_is_rejected(tmp_path: Path) -> None:
    run_dir = build_synthetic_sf1a_run(tmp_path, variant="pin_swap")
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 3
    assert "APPROVAL_CASF_PIN" in _failure_codes(report)
    assert "APPROVAL_REV7_PIN" in _failure_codes(report)


def test_self_consistent_net_charge_is_rejected(tmp_path: Path) -> None:
    run_dir = build_synthetic_sf1a_run(tmp_path, variant="net_charge_zero")
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 3
    assert "CANDIDATE_FORMAL_CHARGE" in _failure_codes(report)


def test_optional_candidate_arrays_and_progress_may_be_absent(tmp_path: Path) -> None:
    run_dir = build_synthetic_sf1a_run(tmp_path, variant="omit_candidate_arrays")
    shutil.rmtree(run_dir / "candidate_arrays")
    # Re-seal the manifest after removing the optional evidence directory.
    manifest_path = run_dir / "artifact_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = sorted(
        path.relative_to(run_dir).as_posix()
        for path in run_dir.rglob("*")
        if path.is_file() and path.name != "artifact_manifest.json"
    )
    file_digests = {
        relative: {"sha256": _sha_file(run_dir / relative), "size": (run_dir / relative).stat().st_size}
        for relative in files
    }
    manifest["file_digests"] = file_digests
    manifest["artifact_files"] = [
        {"path": relative, "sha256": file_digests[relative]["sha256"], "size": file_digests[relative]["size"]}
        for relative in files
    ]
    manifest["counts"]["artifact_files"] = len(files)
    manifest["claim_receipt_file_sha256"] = file_digests["claim_receipt.json"]["sha256"]
    manifest["approval_file_sha256"] = file_digests["approval.json"]["sha256"]
    manifest["result_file_sha256"] = file_digests["result.json"]["sha256"]
    manifest["result_sha256"] = json.loads(
        (run_dir / "result.json").read_text(encoding="utf-8")
    )["result_sha256"]
    manifest["failure_ledger_digest_sha256"] = json.loads(
        (run_dir / "failure_ledger.json").read_text(encoding="utf-8")
    )["ledger_sha256"]
    manifest["failure_ledger_file_sha256"] = file_digests["failure_ledger.json"]["sha256"]
    _write_json(manifest_path, manifest)
    completed, report = _run_audit(run_dir, tmp_path)
    assert completed.returncode == 0, report
    codes = {warning["code"] for warning in report["warnings"]}
    assert "CANDIDATE_ARRAYS_ABSENT" in codes
