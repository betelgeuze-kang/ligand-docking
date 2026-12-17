#!/usr/bin/env python3
"""Independent, read-only Wave 18 check of Agent A's preserved reference conversion.

This script does not import Agent A's audit tool.  It reconstructs the product
`ExternalReferenceBinding` digest inputs directly from pinned SF1A JSON files
(reference/receptor records, topology, coordinates) using the product model
classes and the formulas implemented by
`betelgeuze_engine_v2.docking.r7_sf1b_sf1c_product_bridge`, then checks that
the Wave 18 Agent A report copies the same facts and that the Wave 17 closure
was preserved without invented values.
No RDKit, scorer, worker, evaluator, native extension, docking or molecular
execution is used.
"""
from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking.external_scoring_context import ExternalReferenceBinding
from betelgeuze_engine_v2.molecular.models import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    element_for_atomic_number,
)
from betelgeuze_engine_v2.molecular.serialization import canonical_system_sha256

SF1A = ROOT / "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
SF1B = ROOT / "r7-evidence/r7-sf1b-1gpk-001/reentry.json"
AGENT_A_REPORT = ROOT / "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json"
WAVE17_REPORT = ROOT / "r7-evidence/r7-wave17-agent-a-data-contract/audit-report.json"
OUT = Path(__file__).with_name("agent-a-reference-independent-check.json")

SCHEME = "r7-sf1c-reference-binding-v1"
LIGAND_SCHEMA = "r7-sf1c-reference-ligand/1.0.0"
RESIDUE_SCHEMA = "r7-sf1c-reference-residue/1.0.0"
FRAME_SCHEMA = "r7-sf1c-reference-frame/1.0.0"
FRAME_ALGORITHM = "sha256-canonical-json-frame-v1"
BRIDGE_CONTRACT = "r7-sf1c-product-bridge/1.0.0"
PREP_CONTRACT = "r7-sf1a-input-preparation/2.0.0"
CONVERSION_CONTRACT = "r7-sf1b-prepared-all-atom-conversion/1.0.0"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def plain_sha(value: object) -> str:
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def coordinates_digest(positions: Sequence[Sequence[float]]) -> str:
    packed = b"".join(struct.pack(">ddd", float(x), float(y), float(z)) for x, y, z in positions)
    return hashlib.sha256(b"r7-sf1a-coordinates/1.0.0\x00" + packed).hexdigest()


def build_system(
    topology: Mapping[str, Any],
    positions: Sequence[Sequence[float]],
    *,
    system_id: str,
    provenance: StructureProvenance,
    residue_name: str,
    hetero: bool,
) -> AllAtomSystem:
    import torch

    atoms_doc = topology["atoms"]
    if len(atoms_doc) != len(positions):
        raise ValueError("topology/coordinate atom count mismatch")
    atoms: list[Atom] = []
    residue_order: list[tuple[str, int, str, str]] = []
    residue_atoms: dict[tuple[str, int, str, str], list[int]] = {}
    residue_has_pdb: dict[tuple[str, int, str, str], bool] = {}
    for atom in atoms_doc:
        index = int(atom["index"])
        if index != len(atoms):
            raise ValueError("topology atom indices are not contiguous")
        identity = atom.get("residue_identity")
        if isinstance(identity, Mapping):
            key = (
                str(identity.get("chain_id", "")),
                int(identity.get("residue_number", 0)),
                str(identity.get("insertion_code", "")).strip(),
                str(identity.get("residue_name", "")).strip() or "UNK",
            )
            has_pdb = True
        else:
            key = ("L", 1, "", "LIG")
            has_pdb = False
        if key not in residue_atoms:
            residue_order.append(key)
            residue_atoms[key] = []
            residue_has_pdb[key] = False
        residue_has_pdb[key] = residue_has_pdb[key] or has_pdb
        residue_index = residue_order.index(key)
        residue_atoms[key].append(index)
        element = element_for_atomic_number(int(atom["atomic_number"]))
        if isinstance(identity, Mapping) and identity.get("atom_name"):
            name = str(identity["atom_name"]).strip()
        else:
            name = f"{element}{index + 1}"
        atoms.append(
            Atom(
                index=index,
                name=name,
                element=element,
                atomic_number=int(atom["atomic_number"]),
                residue_index=residue_index,
                formal_charge=int(atom.get("formal_charge", 0)),
                aromatic=bool(atom.get("aromatic", False)),
            )
        )
    residues: list[Residue] = []
    chain_residues: dict[str, list[int]] = {}
    for index, key in enumerate(residue_order):
        chain, sequence, insertion, name = key
        residues.append(
            Residue(
                index=index,
                name=name if residue_has_pdb[key] else residue_name,
                chain_index=0,
                sequence_number=sequence,
                atom_indices=tuple(residue_atoms[key]),
                insertion_code=insertion,
                entity_type="non-polymer" if hetero else "polymer",
                hetero=hetero,
            )
        )
        chain_residues.setdefault(chain, []).append(index)
    chains = tuple(
        Chain(index=index, chain_id=chain, residue_indices=tuple(indices))
        for index, (chain, indices) in enumerate(chain_residues.items())
    )
    bond_orders = {"SINGLE": 1.0, "DOUBLE": 2.0, "TRIPLE": 3.0, "AROMATIC": 1.5}
    bonds: list[Bond] = []
    for index, bond in enumerate(topology.get("bonds", [])):
        first, second = sorted((int(bond["begin"]), int(bond["end"])))
        order_value = bond["order"]
        if isinstance(order_value, str):
            order_value = bond_orders[order_value.upper()]
        bonds.append(
            Bond(
                index=index,
                atom_i=first,
                atom_j=second,
                order=float(order_value),
                aromatic=bool(bond.get("aromatic", False)),
                source="r7_sf1b_prepared_conversion",
            )
        )
    return AllAtomSystem(
        system_id=system_id,
        atoms=tuple(atoms),
        bonds=tuple(bonds),
        residues=tuple(residues),
        chains=chains,
        coordinates=torch.tensor([positions], dtype=torch.float64, device="cpu"),
        provenance=provenance,
        coordinate_unit="angstrom",
        metadata={"conversion_contract": CONVERSION_CONTRACT},
    )


def main() -> int:
    receptor_record = read_json(SF1A / "receptor/record.json")["source_record"]
    receptor_topology = read_json(SF1A / "receptor/topology.json")
    receptor_reference = read_json(SF1A / "receptor_reference.json")
    reference_doc = read_json(SF1A / "reference/record.json")
    reference_record = reference_doc["source_record"]["record"]
    reference_topology = read_json(SF1A / "reference/topology.json")
    reference_coordinates = receptor_reference["reference_coordinates"]
    reference_coordinate_digest = coordinates_digest(reference_coordinates)
    target_id = str(receptor_record["target_id"])

    # Stored fact checks (no invented values).
    stored_checks = {
        "reference_coordinate_digest_matches_stored": (
            reference_coordinate_digest == reference_doc["source_record"]["reference_coordinate_sha256"]
        ),
        "receptor_reference_coordinate_matches": (
            reference_coordinate_digest == receptor_reference["reference_coordinate_sha256"]
        ),
        "mapping_sha256_matches_stored": (
            reference_record["mapping_sha256"] == receptor_reference["reference_mapping_sha256"]
        ),
        "reference_atom_count_matches": len(reference_coordinates) == len(reference_topology["atoms"]) == int(reference_record["atom_count"]),
        "ligand_key": reference_record["ligand_key"],
        "coordinate_frame": reference_record["coordinate_frame"],
    }

    receptor_provenance = StructureProvenance(
        source_format="sf1a_prepared_receptor",
        source_id=target_id,
        source_sha256=str(receptor_record["receptor_coordinates_sha256"]),
        parser_name="r7_sf1b_prepared_context",
        parser_version=PREP_CONTRACT,
        operations=("sf1a_prepared_receptor_to_all_atom_system",),
        parent_sha256=(
            str(receptor_record["receptor_topology_sha256"]),
            str(receptor_record["receptor_system_sha256"]),
        ),
        source_digest_verified=True,
        transformation_chain_verified=True,
    )
    receptor = build_system(
        receptor_topology,
        receptor_reference["prepared_coordinates"],
        system_id=f"sf1b-receptor-{target_id}-{receptor_record['receptor_system_sha256'][:16]}",
        provenance=receptor_provenance,
        residue_name="REC",
        hetero=False,
    )
    reference_provenance = StructureProvenance(
        source_format="sf1a_reference_artifact",
        source_id=str(reference_record["ligand_key"]),
        source_sha256=reference_coordinate_digest,
        parser_name="r7_sf1c_product_bridge",
        parser_version=BRIDGE_CONTRACT,
        operations=("sf1a_reference_artifact_to_all_atom_system",),
        parent_sha256=(str(reference_record["mapping_sha256"]),),
        source_digest_verified=True,
        transformation_chain_verified=True,
        metadata={
            "reference_mapping_sha256": str(reference_record["mapping_sha256"]),
            "reference_coordinate_frame": str(reference_record["coordinate_frame"]),
            "reference_record_contract": "r7_1gpk_preparation.ReferenceLigandRecord",
        },
    )
    reference = build_system(
        reference_topology,
        reference_coordinates,
        system_id=f"product-reference:{reference_record['ligand_key']}",
        provenance=reference_provenance,
        residue_name="REF",
        hetero=True,
    )

    pocket_indices = tuple(int(index) for index in receptor_record["pocket_atom_indices"])
    rows = receptor.coordinates[0].detach().cpu().tolist()
    pocket_atoms = []
    for index in pocket_indices:
        atom = receptor.atoms[index]
        residue = receptor.residues[atom.residue_index]
        chain = receptor.chains[residue.chain_index]
        row = rows[index]
        pocket_atoms.append(
            {
                "index": index,
                "element": str(atom.element).upper(),
                "name": atom.name,
                "residue_name": residue.name,
                "residue_sequence_number": residue.sequence_number,
                "residue_insertion_code": residue.insertion_code,
                "chain_id": chain.chain_id,
                "formal_charge": int(atom.formal_charge),
                "partial_charge_e_binary64_hex": (
                    None if atom.partial_charge_e is None else float(atom.partial_charge_e).hex()
                ),
                "coordinates_angstrom": [float(row[0]), float(row[1]), float(row[2])],
            }
        )
    ligand_sha = plain_sha(
        {
            "schema_id": LIGAND_SCHEMA,
            "scheme": SCHEME,
            "target_id": target_id,
            "reference_ligand_key": reference_record["ligand_key"],
            "reference_coordinate_sha256": reference_coordinate_digest,
            "reference_mapping_sha256": reference_record["mapping_sha256"],
            "reference_coordinate_frame": reference_record["coordinate_frame"],
            "reference_system_sha256": canonical_system_sha256(reference),
            "reference_atom_count": reference_record["atom_count"],
        }
    )
    residue_sha = plain_sha(
        {
            "schema_id": RESIDUE_SCHEMA,
            "scheme": SCHEME,
            "target_id": target_id,
            "reference_ligand_key": reference_record["ligand_key"],
            "pocket_atom_indices": list(pocket_indices),
            "pocket_atoms": pocket_atoms,
            "receptor_system_sha256": canonical_system_sha256(receptor),
            "receptor_coordinate_sha256": receptor_record["receptor_coordinates_sha256"],
            "reference_sf1a_pocket_definition_sha256": receptor_record["pocket_definition_sha256"],
        }
    )
    frame_payload = {
        "schema_id": FRAME_SCHEMA,
        "algorithm": FRAME_ALGORITHM,
        "target_id": target_id,
        "reference_ligand_key": reference_record["ligand_key"],
        "reference_mapping_sha256": reference_record["mapping_sha256"],
        "reference_coordinate_frame": reference_record["coordinate_frame"],
        "reference_coordinate_sha256": reference_coordinate_digest,
        "reference_frame_complex_sha256": reference_record["frame_complex_sha256"],
        "reference_frame_freeze_sha256": reference_record["frame_freeze_sha256"],
        "reference_frame_evidence_contract": reference_record["frame_evidence_contract"],
    }
    frame_id = f"r7-sf1c-frame-v1-{plain_sha(frame_payload)[:32]}"
    binding = ExternalReferenceBinding(
        reference_ligand_sha256=ligand_sha,
        reference_residue_sha256=residue_sha,
        mapping_sha256=str(reference_record["mapping_sha256"]),
        coordinate_frame_id=frame_id,
    )
    sf1b = read_json(SF1B)["context"]
    computed = {
        "reference_system_sha256": canonical_system_sha256(reference),
        "receptor_system_sha256": canonical_system_sha256(receptor),
        "reference_coordinate_sha256": reference_coordinate_digest,
        "reference_frame_id": frame_id,
        "pocket_atom_count": len(pocket_indices),
        "pocket_definition_sha256": receptor_record["pocket_definition_sha256"],
    }
    report = read_json(AGENT_A_REPORT)
    wave18 = report["source_converter_verification"]
    expected_facts = wave18["wave17_reference_binding_facts"]
    expected_fingerprint = wave18["wave17_reference_binding_fingerprint_sha256"]
    validation = wave18["wave17_reference_validation"]
    wave17_report = read_json(WAVE17_REPORT)
    wave17_artifacts = wave17_report["wave17_artifacts"]
    wave17_facts = wave17_artifacts["reference_binding_facts"]
    wave17_fingerprint = wave17_artifacts["reference_binding_fingerprint_sha256"]
    report_checks = {
        "computed_facts_equal_agent_a_wave18_copy": computed == expected_facts,
        "computed_facts_equal_wave17_frozen_facts": computed == wave17_facts,
        "fingerprint_matches_agent_a_wave18_copy": (
            binding.fingerprint_sha256 == expected_fingerprint
        ),
        "fingerprint_matches_wave17_frozen_value": (
            binding.fingerprint_sha256 == wave17_fingerprint
        ),
        "agent_a_wave18_copied_facts_equal_wave17_frozen_facts": (
            expected_facts == wave17_facts
        ),
        "agent_a_wave18_fingerprint_equals_wave17_frozen_value": (
            expected_fingerprint == wave17_fingerprint
        ),
        "receptor_matches_sf1b_identity": (
            computed["receptor_system_sha256"] == sf1b["receptor_identity_sha256"]
        ),
        "agent_a_wave18_validation_reference_system_matches_computed": (
            validation["reference_system_canonical_sha256"]
            == computed["reference_system_sha256"]
        ),
        "agent_a_wave18_validation_receptor_system_matches_computed": (
            validation["receptor_system_canonical_sha256"]
            == computed["receptor_system_sha256"]
        ),
        "agent_a_wave18_validation_reference_coordinate_matches_computed": (
            validation["reference_coordinate_digest"]
            == computed["reference_coordinate_sha256"]
        ),
        "agent_a_wave18_pocket_count_matches_computed": (
            wave18["pocket_atom_count"] == computed["pocket_atom_count"]
        ),
        "agent_a_wave18_pocket_definition_matches_computed": (
            wave18["pocket_definition_sha256"]
            == computed["pocket_definition_sha256"]
        ),
        "agent_a_wave18_reference_closure_preserved": bool(
            wave18["wave17_reference_closure_preserved"]
        ),
        "reference_independent_of_agent_a_tool": True,
    }
    output = {
        "schema": "r7.wave18.agent-c.reference-binding-independent-check/1.0.0",
        "agent_a_report_sha256": hashlib.sha256(AGENT_A_REPORT.read_bytes()).hexdigest(),
        "agent_a_manifest_sha256": hashlib.sha256(
            (AGENT_A_REPORT.parent / "FILE-SHA.tsv").read_bytes()
        ).hexdigest(),
        "wave17_report_sha256": hashlib.sha256(WAVE17_REPORT.read_bytes()).hexdigest(),
        "stored_checks": stored_checks,
        "computed": computed,
        "reference_ligand_sha256": ligand_sha,
        "reference_residue_sha256": residue_sha,
        "mapping_sha256": reference_record["mapping_sha256"],
        "coordinate_frame_id": frame_id,
        "fingerprint_sha256": binding.fingerprint_sha256,
        "report_checks": report_checks,
        "expected_facts": expected_facts,
        "expected_fingerprint": expected_fingerprint,
        "no_rdkit_or_molecular_execution": True,
    }
    OUT.write_text(
        json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(output, indent=2, ensure_ascii=False))
    failures = [k for k, v in {**stored_checks, **report_checks}.items() if v is False]
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
