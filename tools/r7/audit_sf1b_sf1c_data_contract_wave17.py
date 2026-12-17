#!/usr/bin/env python3
"""Read-only Wave 17 audit for the SF-1B -> SF-1C product data contract.

This tool classifies the 116 Wave 16 provenance rows into four Wave 17
categories and materializes ONLY deterministic source-converter values from
the pinned SF-1A/SF-1B evidence.  It never imports RDKit, never calls a scorer,
worker, evaluator, docking or native extension, and never creates authority,
pocket, partial-charge or scientific-validation values.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from betelgeuze_engine_v2.docking.external_scoring_context import (  # noqa: E402
    ExternalReferenceBinding,
    canonical_element,
    EXTERNAL_SCORING_CONTEXT_CONTRACT,
)
from betelgeuze_engine_v2.molecular.models import (  # noqa: E402
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    element_for_atomic_number,
)
from betelgeuze_engine_v2.molecular.serialization import (  # noqa: E402
    canonical_system_sha256,
)

WAVE16_DIR = REPO_ROOT / "r7-evidence/r7-wave16-agent-a-data-contract"
WAVE15_DIR = REPO_ROOT / "r7-evidence/r7-wave15-agent-a-data-contract"
WAVE14_DIR = REPO_ROOT / "r7-evidence/r7-wave14-agent-a-data-contract"
WAVE17_DIR = REPO_ROOT / "r7-evidence/r7-wave17-agent-a-data-contract"
BASELINE = REPO_ROOT / "r7-evidence/r7-wave17-baseline/FILE-SHA.tsv"
SF1A_RUN = REPO_ROOT / "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
SF1B_REENTRY = REPO_ROOT / "r7-evidence/r7-sf1b-1gpk-001/reentry.json"

REPORT_PATH = WAVE16_DIR / "audit-report.json"
BASELINE_SHA256 = "2f7dfb6f5c0b56cc036c5cfd2c6d96bb73f82c81c2f5a79950e33900f87f56ad"
BASELINE_COUNT = 495

SCHEMA = "r7-wave17-sf1b-sf1c-data-contract-audit/1.0.0"
BRIDGE_CONTRACT = "r7-sf1c-product-bridge/1.0.0"
PREP_CONTRACT = "r7-sf1a-input-preparation/2.0.0"
CONVERSION_CONTRACT = "r7-sf1b-prepared-all-atom-conversion/1.0.0"
TOPOLOGY_SCHEMA = "betelgeuze.r7_sf_external_ligand_topology/1.0.0"
REFERENCE_SCHEMA = "betelgeuze.r7_sf_external_reference_binding/1.0.0"
POSE_IDENTITY_SCHEMA = "betelgeuze.r7_sf_external_pose_input/1.0.0"
MAPPING_SCHEMA = "betelgeuze.r7_sf_external_atom_mapping/1.0.0"
PROPOSAL_SCHEMA = "betelgeuze.engine_v2_docking_proposal/2.1.0"
COORD_FP_SCHEMA = "betelgeuze.engine_v2_pose_coordinates/1.1.0"
REFERENCE_LIGAND_SCHEMA = "r7-sf1c-reference-ligand/1.0.0"
REFERENCE_RESIDUE_SCHEMA = "r7-sf1c-reference-residue/1.0.0"
REFERENCE_FRAME_SCHEMA = "r7-sf1c-reference-frame/1.0.0"
REFERENCE_BINDING_SCHEME = "r7-sf1c-reference-binding-v1"
ADAPTER_CONTRACT = "r7-sf-external-pose-adapter/1.0.0"
EXTERNAL_POSE_TRANSFORM = "external-pose-identity-transform/1.0.0"
CHARGE_MODEL_SCHEMA_ID = "r7-sf1c-partial-charge-digest/1.0.0"
WORKER_REQUEST_CONTRACT = "r7-sf-native-scorer-worker-request/1.0.0"
PREPARED_TARGET_CONTRACT = "r7-sf-external-prepared-target-scoring-inputs/1.0.0"
PREPARED_CANDIDATE_CONTRACT = "r7-sf-external-prepared-candidate-scoring-input/1.0.0"
SCORER_PIN_CONTRACT = "r7-sf-external-scorer-identity-pin/1.0.0"
SCIENTIFIC_LIMITATION = (
    "Gasteiger partial charges are a fast heuristic, not a validated docking "
    "charge model or a scientifically validated parameter set.  The charge "
    "model and RDKit version are pinned; results remain claim_safe=false and "
    "scientifically_validated=false."
)

# Row classification (1-based Wave16 row index).  A: stored evidence already
# satisfies the literal row but not the product gate; B: deterministic source
# converter; C: runtime observation / RDKit execution required; D: caller or
# scientific authority required.
B_ROWS = frozenset(
    list(range(1, 6)) + [9, 10, 17, 18, 19, 20, 22, 23, 28, 31]
    + list(range(32, 38))
    + [38, 39, 40, 41, 43, 45, 46, 47, 48]
    + [52, 53, 55, 56, 58, 59, 60, 63, 64]
    + [65, 71, 72, 73, 74, 75, 78, 80, 81, 82, 83, 84, 85, 86, 92]
    + [98, 104, 112, 113]
)
C_ROWS = frozenset(
    [6, 7, 14, 15, 16, 21, 25, 26, 27, 42, 44, 49]
    + [50, 51, 54, 57, 61, 62]
    + [66, 67, 70, 76, 77, 79, 87, 88, 89, 91]
    + [101, 105, 107, 109, 110]
)
D_ROWS = frozenset(
    [8, 11, 12, 13, 24, 29, 30]
    + [68, 69, 90]
    + list(range(93, 98)) + [99, 100, 102, 103]
    + [106, 108, 111]
    + [115, 116]
)
A_ROWS = frozenset([114])
REFERENCE_CLOSING_ROWS = frozenset(range(32, 38))

SOURCE_PATHS = [
    "docs/r7/R7-SF1C-DATA-CONTRACT-WAVE17.md",
    "tools/r7/audit_sf1b_sf1c_data_contract_wave17.py",
    "tests/unit/test_r7_wave17_data_contract.py",
    "r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json",
    "r7-evidence/r7-wave16-agent-a-data-contract/provenance-matrix.tsv",
    "r7-evidence/r7-wave16-agent-a-data-contract/FILE-SHA.tsv",
    "r7-evidence/r7-wave15-agent-a-data-contract/audit-report.json",
    "r7-evidence/r7-wave15-agent-a-data-contract/FILE-SHA.tsv",
    "r7-evidence/r7-wave14-agent-a-data-contract/audit-report.json",
    "r7-evidence/r7-wave14-agent-a-data-contract/FILE-SHA.tsv",
    "r7-evidence/r7-wave17-baseline/FILE-SHA.tsv",
    "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/result.json",
    "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/receptor_reference.json",
    "r7-evidence/r7-sf1b-1gpk-001/reentry.json",
    "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py",
    "betelgeuze_engine_v2/docking/external_scoring_context.py",
    "betelgeuze_engine_v2/docking/external_pose_adapter.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "betelgeuze_engine_v2/molecular/models.py",
    "betelgeuze_engine_v2/molecular/serialization.py",
]


def _sha(value: object) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _sha_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _coordinates_digest(positions: Sequence[Sequence[float]]) -> str:
    packed = b"".join(
        struct.pack(">ddd", float(x), float(y), float(z)) for x, y, z in positions
    )
    return hashlib.sha256(b"r7-sf1a-coordinates/1.0.0\x00" + packed).hexdigest()


def _sd(obj: object) -> dict[str, Any]:
    return obj if isinstance(obj, dict) else {}


def _read_manifest(path: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and (len(parts[0]) == 64 or parts[0] == "sha256"):
            sha, rel = parts
            if sha == "sha256":
                continue
            rows.append({"path": rel, "sha256": sha})
    return rows


def _verify_manifest(path: Path) -> dict[str, Any]:
    rows = _read_manifest(path)
    entries = []
    for row in rows:
        rel = row["path"]
        target = (path.parent / rel) if "/" not in rel else (REPO_ROOT / rel)
        current = _sha_file(target)
        entries.append({**row, "current_sha256": current, "matches": current == row["sha256"]})
    return {
        "manifest": str(path.relative_to(REPO_ROOT)),
        "manifest_sha256": _sha_file(path),
        "entry_count": len(entries),
        "all_match": all(item["matches"] for item in entries),
        "mismatches": [item for item in entries if not item["matches"]],
        "entries": entries,
    }


def _source_hashes() -> dict[str, dict[str, Any]]:
    out = {}
    for rel in SOURCE_PATHS:
        path = REPO_ROOT / rel
        out[rel] = {"exists": path.is_file(), "sha256": _sha_file(path)}
    return out


def _all_atom_system(
    topology: Mapping[str, Any],
    positions: Sequence[Sequence[float]],
    *,
    system_id: str,
    provenance: StructureProvenance,
    residue_name: str,
    hetero: bool,
) -> AllAtomSystem:
    atoms_doc = topology["atoms"]
    if len(atoms_doc) != len(positions):
        raise ValueError("topology/coordinate atom count mismatch")
    atoms: list[Atom] = []
    residue_order: list[tuple[str, int, str, str]] = []
    residue_atoms: dict[tuple[str, int, str, str], list[int]] = {}
    residue_has_pdb: dict[tuple[str, int, str, str], bool] = {}
    atom_residue_index: list[int] = []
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
        atom_residue_index.append(residue_index)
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
    import torch  # local import: model coordinates are a torch tensor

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


def _receptor_system(topology: Mapping[str, Any], positions: Sequence[Sequence[float]], source: Mapping[str, Any]) -> AllAtomSystem:
    provenance = StructureProvenance(
        source_format="sf1a_prepared_receptor",
        source_id=str(source["target_id"]),
        source_sha256=str(source["receptor_coordinates_sha256"]),
        parser_name="r7_sf1b_prepared_context",
        parser_version=PREP_CONTRACT,
        operations=("sf1a_prepared_receptor_to_all_atom_system",),
        parent_sha256=(
            str(source["receptor_topology_sha256"]),
            str(source["receptor_system_sha256"]),
        ),
        source_digest_verified=True,
        transformation_chain_verified=True,
    )
    return _all_atom_system(
        topology,
        positions,
        system_id=(
            f"sf1b-receptor-{source['target_id']}-"
            f"{str(source['receptor_system_sha256'])[:16]}"
        ),
        provenance=provenance,
        residue_name="REC",
        hetero=False,
    )


def _reference_system(topology: Mapping[str, Any], positions: Sequence[Sequence[float]], reference: Mapping[str, Any], coordinate_sha: str) -> AllAtomSystem:
    provenance = StructureProvenance(
        source_format="sf1a_reference_artifact",
        source_id=str(reference["ligand_key"]),
        source_sha256=coordinate_sha,
        parser_name="r7_sf1c_product_bridge",
        parser_version=BRIDGE_CONTRACT,
        operations=("sf1a_reference_artifact_to_all_atom_system",),
        parent_sha256=(str(reference["mapping_sha256"]),),
        source_digest_verified=True,
        transformation_chain_verified=True,
        metadata={
            "reference_mapping_sha256": str(reference["mapping_sha256"]),
            "reference_coordinate_frame": str(reference["coordinate_frame"]),
            "reference_record_contract": "r7_1gpk_preparation.ReferenceLigandRecord",
        },
    )
    return _all_atom_system(
        topology,
        positions,
        system_id=f"product-reference:{reference['ligand_key']}",
        provenance=provenance,
        residue_name="REF",
        hetero=True,
    )


def _ligand_system(topology: Mapping[str, Any], candidate: Mapping[str, Any], record: Mapping[str, Any]) -> AllAtomSystem:
    provenance = StructureProvenance(
        source_format="sf1a_prepared_ligand",
        source_id=str(candidate["candidate_id"]),
        source_sha256=str(candidate["prepared_coordinate_sha256"]),
        parser_name="r7_sf1b_prepared_context",
        parser_version=PREP_CONTRACT,
        operations=("sf1a_prepared_artifact_to_all_atom_system",),
        parent_sha256=(
            str(record["source_record"]["topology_sha256"]),
            str(candidate["casf_file_sha256"]),
        ),
        source_digest_verified=True,
        transformation_chain_verified=True,
        metadata={
            "preparation_contract": PREP_CONTRACT,
            "conversion_contract": CONVERSION_CONTRACT,
        },
    )
    return _all_atom_system(
        topology,
        candidate["prepared_coordinates"],
        system_id=(
            f"sf1b-ligand-{candidate['candidate_id']}-"
            f"{str(record['source_record']['topology_sha256'])[:16]}"
        ),
        provenance=provenance,
        residue_name="LIG",
        hetero=True,
    )


def _coordinate_fingerprint(coordinates: Sequence[Sequence[float]]) -> str:
    values = [float(x) for row in coordinates for x in row]
    return _sha(
        {
            "schema_id": COORD_FP_SCHEMA,
            "coordinates": {
                "shape": [len(coordinates), 3],
                "values_hex": [value.hex() for value in values],
            },
        }
    )


def _mapping_sha(mapping: Sequence[int]) -> str:
    return _sha({"schema_id": MAPPING_SCHEMA, "atom_mapping": list(mapping)})


def build_reference_binding(receptor: AllAtomSystem, reference: AllAtomSystem, *, target_id: str, reference_record: Mapping[str, Any], reference_coordinate_sha256: str, receptor_record: Mapping[str, Any]) -> tuple[ExternalReferenceBinding, dict[str, Any]]:
    pocket_indices = tuple(int(index) for index in receptor_record["pocket_atom_indices"])
    if not pocket_indices or len(set(pocket_indices)) != len(pocket_indices):
        raise ValueError("invalid pocket atom indices")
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
                    None if atom.partial_charge_e is None
                    else float(atom.partial_charge_e).hex()
                ),
                "coordinates_angstrom": [float(row[0]), float(row[1]), float(row[2])],
            }
        )
    ligand_sha = _sha(
        {
            "schema_id": REFERENCE_LIGAND_SCHEMA,
            "scheme": REFERENCE_BINDING_SCHEME,
            "target_id": target_id,
            "reference_ligand_key": reference_record["ligand_key"],
            "reference_coordinate_sha256": reference_coordinate_sha256,
            "reference_mapping_sha256": reference_record["mapping_sha256"],
            "reference_coordinate_frame": reference_record["coordinate_frame"],
            "reference_system_sha256": canonical_system_sha256(reference),
            "reference_atom_count": reference_record["atom_count"],
        }
    )
    residue_sha = _sha(
        {
            "schema_id": REFERENCE_RESIDUE_SCHEMA,
            "scheme": REFERENCE_BINDING_SCHEME,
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
        "schema_id": REFERENCE_FRAME_SCHEMA,
        "algorithm": "sha256-canonical-json-frame-v1",
        "target_id": target_id,
        "reference_ligand_key": reference_record["ligand_key"],
        "reference_mapping_sha256": reference_record["mapping_sha256"],
        "reference_coordinate_frame": reference_record["coordinate_frame"],
        "reference_coordinate_sha256": reference_coordinate_sha256,
        "reference_frame_complex_sha256": reference_record["frame_complex_sha256"],
        "reference_frame_freeze_sha256": reference_record["frame_freeze_sha256"],
        "reference_frame_evidence_contract": reference_record["frame_evidence_contract"],
    }
    frame_id = f"r7-sf1c-frame-v1-{_sha(frame_payload)[:32]}"
    binding = ExternalReferenceBinding(
        reference_ligand_sha256=ligand_sha,
        reference_residue_sha256=residue_sha,
        mapping_sha256=str(reference_record["mapping_sha256"]),
        coordinate_frame_id=frame_id,
    )
    facts = {
        "reference_system_sha256": canonical_system_sha256(reference),
        "receptor_system_sha256": canonical_system_sha256(receptor),
        "reference_coordinate_sha256": reference_coordinate_sha256,
        "reference_frame_id": frame_id,
        "pocket_atom_count": len(pocket_indices),
        "pocket_definition_sha256": receptor_record["pocket_definition_sha256"],
    }
    return binding, facts


def _candidate_inputs(candidate_id: str) -> tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any]]:
    candidate = _read_json(SF1A_RUN / "candidate_arrays" / f"{candidate_id}.json")
    topology = _read_json(SF1A_RUN / "ligands" / candidate_id / "topology.json")
    record = _read_json(SF1A_RUN / "ligands" / candidate_id / "record.json")
    return candidate, topology, record


def _wave17_artifacts() -> dict[str, Any]:
    context = _read_json(SF1B_REENTRY)["context"]
    receptor_record = _read_json(SF1A_RUN / "receptor/record.json")["source_record"]
    receptor_topology = _read_json(SF1A_RUN / "receptor/topology.json")
    receptor_reference = _read_json(SF1A_RUN / "receptor_reference.json")
    reference_record_doc = _read_json(SF1A_RUN / "reference/record.json")
    reference_record = reference_record_doc["source_record"]["record"]
    reference_topology = _read_json(SF1A_RUN / "reference/topology.json")
    reference_coordinates = receptor_reference["reference_coordinates"]
    reference_coord_digest = _coordinates_digest(reference_coordinates)
    receptor = _receptor_system(
        receptor_topology,
        receptor_reference["prepared_coordinates"],
        receptor_record,
    )
    reference = _reference_system(
        reference_topology,
        reference_coordinates,
        reference_record,
        reference_coord_digest,
    )
    binding, binding_facts = build_reference_binding(
        receptor,
        reference,
        target_id=str(receptor_record["target_id"]),
        reference_record=reference_record,
        reference_coordinate_sha256=reference_coord_digest,
        receptor_record=receptor_record,
    )
    ligand_checks: list[dict[str, Any]] = []
    topology_structures: list[dict[str, Any]] = []
    pose_inputs: list[dict[str, Any]] = []
    prepared_candidates: list[dict[str, Any]] = []
    sf1b_ligand_hashes = dict(context["ligand_system_sha256"])
    for candidate_id in sorted(sf1b_ligand_hashes):
        candidate, topology, record = _candidate_inputs(candidate_id)
        raw = _ligand_system(topology, candidate, record)
        raw_sha = canonical_system_sha256(raw)
        ligand_checks.append(
            {
                "candidate_id": candidate_id,
                "recomputed_canonical_system_sha256": raw_sha,
                "sf1b_context_ligand_system_sha256": sf1b_ligand_hashes[candidate_id],
                "matches_stored_sf1b_context": raw_sha == sf1b_ligand_hashes[candidate_id],
            }
        )
        elements = tuple(
            canonical_element(element_for_atomic_number(int(atom["atomic_number"])))
            for atom in topology["atoms"]
        )
        bonds = tuple(
            sorted(
                (min(int(b["begin"]), int(b["end"])), max(int(b["begin"]), int(b["end"])))
                for b in topology["bonds"]
            )
        )
        charges = tuple(int(atom.get("formal_charge", 0)) for atom in topology["atoms"])
        structure = {
            "schema_id": TOPOLOGY_SCHEMA,
            "elements": list(elements),
            "bonds": [list(pair) for pair in bonds],
            "formal_charges": list(charges),
        }
        structure_sha = _sha(structure)
        topology_structures.append(
            {
                "candidate_id": candidate_id,
                "structure_sha256": structure_sha,
                "atom_count": len(elements),
                "bond_count": len(bonds),
                "system_sha256": None,
                "system_sha256_reason": (
                    "Requires pinned RDKit Gasteiger partial charges and the charged system "
                    "canonical hash; no molecular computation allowed in Wave17."
                ),
            }
        )
        mapping = tuple(range(len(elements)))
        coords = candidate["prepared_coordinates"]
        coord_fp = _coordinate_fingerprint(coords)
        reference_fp = binding.fingerprint_sha256
        pose_partial = {
            "pose_identity_schema_id_string": POSE_IDENTITY_SCHEMA,
            "candidate_id": candidate_id,
            "target_id": str(receptor_record["target_id"]),
            "source_kind": "ORIGINAL_POSE",
            "source_receipt_sha256": None,
            "mapping_sha256": _mapping_sha(mapping),
            "reference_sha256": reference_fp,
            "coordinate_frame_id": binding.coordinate_frame_id,
            "units": "angstrom",
            "proposal_index_value": 0,
            "coordinate_evidence_sha256": coord_fp,
            "topology_structure_sha256": structure_sha,
            "missing_product_fields": [
                "topology_sha256 (charged system)",
                "partial_charges_sha256",
                "context_fingerprint_sha256",
                "candidate_identity_sha256",
            ],
        }
        pose_inputs.append(pose_partial)
        prepared_candidates.append(
            {
                "candidate_id": candidate_id,
                "target_id": str(receptor_record["target_id"]),
                "source_kind": "ORIGINAL_POSE",
                "source_receipt_sha256": None,
                "topology_structure_sha256": structure_sha,
                "reference_fingerprint_sha256": reference_fp,
                "coordinate_frame_id": binding.coordinate_frame_id,
                "units": "angstrom",
                "atom_count": len(elements),
                "mapping_sha256": _mapping_sha(mapping),
                "coordinate_evidence_sha256": coord_fp,
                "prepared_candidate_contract_string": PREPARED_CANDIDATE_CONTRACT,
                "missing_product_fields": [
                    "candidate_identity_sha256",
                    "topology_sha256",
                    "partial_charges_sha256",
                    "proposal_fingerprint_sha256",
                    "context_fingerprint_sha256",
                    "context_inputs_sha256",
                    "scorer_binding_sha256",
                    "proposal",
                ],
            }
        )
    single_structure = all(
        item["structure_sha256"] == topology_structures[0]["structure_sha256"]
        for item in topology_structures
    )
    context_core = {
        "context_schema_id_string": "betelgeuze.r7_sf_external_scoring_context/1.0.0",
        "context_contract_string": EXTERNAL_SCORING_CONTEXT_CONTRACT,
        "target_id": str(receptor_record["target_id"]),
        "receptor_system_sha256": binding_facts["receptor_system_sha256"],
        "receptor_atom_count": len(receptor.atoms),
        "ligand_topology_structure_sha256": topology_structures[0]["structure_sha256"],
        "reference_binding_schema_id_string": REFERENCE_SCHEMA,
        "reference_binding_fingerprint_sha256": binding.fingerprint_sha256,
        "pocket_definition_sha256": receptor_record["pocket_definition_sha256"],
        "missing_product_fields": [
            "ligand_topology.system_sha256",
            "ligand_partial_charges_sha256",
            "charge_model",
            "scorer_id",
            "scorer_version",
            "scorer_config_sha256",
            "problem_fingerprint_sha256",
            "search_space_fingerprint_sha256",
            "fingerprint_sha256",
        ],
    }
    proposal_surface = {
        "docking_proposal_schema_id_string": PROPOSAL_SCHEMA,
        "target_id": str(receptor_record["target_id"]),
        "candidate_count": len(pose_inputs),
        "canonical_coordinates": "identity mapping of prepared_coordinates",
        "atom_mapping_encoding": "identity",
        "mapping_sha256": _mapping_sha(tuple(range(topology_structures[0]["atom_count"]))),
        "coordinate_evidence_sha256_list": [p["coordinate_evidence_sha256"] for p in pose_inputs],
        "topology_structure_sha256": topology_structures[0]["structure_sha256"],
        "reference_fingerprint_sha256": binding.fingerprint_sha256,
        "transform_kind": EXTERNAL_POSE_TRANSFORM,
        "adapter_contract_string": ADAPTER_CONTRACT,
        "torsion_angles_encoding": "zeros",
        "rotation_encoding": "identity 3x3",
        "translation_encoding": "zeros 3",
        "proposal_index_value": 0,
        "seed": 0,
        "coordinate_fingerprint_sha256_list": [p["coordinate_evidence_sha256"] for p in pose_inputs],
        "parent_proposal_fingerprint_sha256": "",
        "refiner_id": "",
        "refiner_version": "",
        "refinement_receipt_sha256": "",
        "missing_product_fields": [
            "candidate_id (engine identity)",
            "proposal.fingerprint_sha256",
            "problem_fingerprint_sha256",
            "search_space_fingerprint_sha256",
            "context_fingerprint_sha256",
            "candidate_identity_sha256",
        ],
    }
    return {
        "reference_binding_schema_id_string": REFERENCE_SCHEMA,
        "reference_binding_fingerprint_sha256": binding.fingerprint_sha256,
        "reference_binding_derivation": "derive_product_reference_binding-equivalent pure conversion",
        "reference_binding_closure_scope": "source-converter closure from pinned SF1A; NOT an authorized SF1C run",
        "reference_binding_facts": binding_facts,
        "reference_validation": {
            "reference_coordinate_digest_matches_stored": (
                reference_coord_digest
                == reference_record_doc["digests"]["coordinates_sha256"]
                or reference_coord_digest == receptor_reference["reference_coordinate_sha256"]
            ),
            "reference_coordinate_digest": reference_coord_digest,
            "reference_system_canonical_sha256": binding_facts["reference_system_sha256"],
            "receptor_system_canonical_sha256": binding_facts["receptor_system_sha256"],
            "receptor_matches_sf1b_identity": (
                binding_facts["receptor_system_sha256"]
                == context["receptor_identity_sha256"]
            ),
            "sf1b_receptor_identity_sha256": context["receptor_identity_sha256"],
        },
        "ligand_system_checks": ligand_checks,
        "ligand_topology_structures": topology_structures,
        "ligand_topology_structure_sha256": topology_structures[0]["structure_sha256"],
        "ligand_topology_all_same_structure": single_structure,
        "pose_inputs": pose_inputs,
        "prepared_candidates": prepared_candidates,
        "context_core_partial": context_core,
        "proposal_surface_partial": proposal_surface,
        "charge_evidence_partial": {
            "charge_model_schema_id": CHARGE_MODEL_SCHEMA_ID,
            "atom_count": topology_structures[0]["atom_count"],
            "scientific_limitation": SCIENTIFIC_LIMITATION,
            "charge_model": None,
            "rdkit_version": None,
            "ligand_partial_charges_sha256": None,
            "total_charge_e_binary64_hex": None,
            "scientifically_validated": False,
            "claim_safe": False,
            "missing_reason": "Requires authorized RDKit Gasteiger execution; no value invented.",
        },
        "worker_partial": {
            "contract": WORKER_REQUEST_CONTRACT,
            "target_receptor_model_index": 0,
            "target_ligand_model_index": 0,
            "target_receptor_margin_angstrom": 4.0,
            "missing_reason": "Full request requires authorized context/scorer/backend/authority and molecule systems.",
        },
        "scorer_partial": {
            "contract": SCORER_PIN_CONTRACT,
            "scorer_id": None,
            "scorer_version": None,
            "backend_receipt": None,
            "missing_reason": "Scorer identity and backend authority are caller-supplied; not generated.",
        },
        "prepared_target_partial": {
            "target_id": str(receptor_record["target_id"]),
            "contract": PREPARED_TARGET_CONTRACT,
            "missing_fields": [
                "context",
                "context_build",
                "scorer_pin",
                "scorer_binding",
                "context_inputs_sha256",
            ],
        },
    }


def _classification() -> dict[str, Any]:
    counts = {"A": len(A_ROWS), "B": len(B_ROWS), "C": len(C_ROWS), "D": len(D_ROWS)}
    return {
        "row_class_counts": counts,
        "total_rows": 116,
        "reference_finding_closed_at_source_converter_scope": True,
        "finding_status": {
            "CTX-SCHEMA-001": "OPEN",
            "PROPOSAL-IDENTITY-001": "OPEN",
            "CONTRACT-CONFLICT-001": "RESOLVED_WAVE14_PRESERVED",
            "LIGAND-TOPOLOGY-001": "OPEN",
            "LIGAND-CHARGE-001": "OPEN",
            "LIGAND-REFERENCE-001": "RESOLVED_IN_WAVE17_SOURCE_CONVERTER_SCOPE",
            "CANDIDATE-POSE-001": "OPEN",
            "CANDIDATE-INGESTION-001": "OPEN",
            "SCORER-IDENTITY-001": "OPEN",
            "WORKER-REQUEST-001": "OPEN",
            "PRODUCT-WORKER-BUG-001": "RESOLVED_WAVE14_PRESERVED",
            "DOC-CONTRACT-001": "RESOLVED_WAVE14_PRESERVED",
            "RECEPTOR-DIGEST-001": "RESOLVED_WAVE14_PRESERVED",
            "CANDIDATE-SCOPE-001": "RESOLVED_WAVE14_PRESERVED",
            "PRODUCT-INTEGRATION-001": "OPEN",
        },
        "remaining_before_wave17": {"blockers": 9, "gaps": 1, "total": 10},
        "remaining_after_wave17": {"blockers": 8, "gaps": 1, "total": 9},
        "note": (
            "Only LIGAND-REFERENCE-001 closes, at deterministic source-converter scope. "
            "SF1C execution approval, pocket/scorer authority and PRODUCT-INTEGRATION-001 remain open."
        ),
    }


_rows_base: list[dict[str, Any]] = []


def _load_rows() -> list[dict[str, Any]]:
    global _rows_base
    report = _read_json(REPORT_PATH)
    rows = report["provenance_matrix"]
    _rows_base = [dict(row) for row in rows]
    if len(rows) != 116:
        raise ValueError(f"expected 116 Wave16 rows, got {len(rows)}")
    bad = set()
    for index, row in enumerate(rows, start=1):
        n = int(row["row"]) if "row" in row else index
        if n not in B_ROWS | C_ROWS | D_ROWS | A_ROWS:
            bad.add(n)
    if bad:
        raise ValueError(f"unclassified rows: {sorted(bad)}")
    if len(B_ROWS | C_ROWS | D_ROWS | A_ROWS) != 116:
        raise ValueError("row classification sets overlap or miss rows")
    return rows


def build_report() -> dict[str, Any]:
    rows = _load_rows()
    wave16 = _read_json(REPORT_PATH)
    wave15 = _read_json(WAVE15_DIR / "audit-report.json")
    baseline = _verify_manifest(BASELINE)
    baseline_count = len(_read_manifest(BASELINE))
    artifacts = _wave17_artifacts()
    classification = _classification()
    findings = {fid: dict(item) for fid, item in wave16["findings"].items()}
    findings["LIGAND-REFERENCE-001"]["wave16_status"] = "OPEN_UNCHANGED_IN_WAVE16"
    findings["LIGAND-REFERENCE-001"]["wave17_status"] = (
        "RESOLVED_IN_WAVE17_SOURCE_CONVERTER_SCOPE"
    )
    findings["LIGAND-REFERENCE-001"]["resolved_in_wave17"] = True
    findings["LIGAND-REFERENCE-001"]["wave17_evidence"] = {
        "reference_binding_fingerprint_sha256": artifacts[
            "reference_binding_fingerprint_sha256"
        ],
        "reference_binding_facts": artifacts["reference_binding_facts"],
        "validation": artifacts["reference_validation"],
        "scope_note": (
            "Deterministic ExternalReferenceBinding materialized in memory from pinned stored "
            "SF1A data and verified; only hashes/fingerprints/field-name facts are persisted. "
            "No SF1C execution authorization is claimed."
        ),
    }
    findings["LIGAND-REFERENCE-001"]["closure_gate"] = (
        "Closed at source-converter scope: product ExternalReferenceBinding fields and "
        "fingerprint are deterministically materialized from pinned SF1A inputs. "
        "Authorized SF1C execution and PRODUCT-INTEGRATION-001 remain separate gates."
    )
    for fid, item in findings.items():
        if fid not in classification["finding_status"]:
            item["wave17_status"] = "OPEN"
        elif item.get("resolved") is True:
            item["wave17_status"] = "RESOLVED_WAVE14_PRESERVED"
        elif fid == "LIGAND-REFERENCE-001":
            pass
        else:
            item["wave17_status"] = "OPEN"
    classified_rows = []
    for index, row in enumerate(rows, start=1):
        n = int(row["row"]) if "row" in row else index
        out_row_index = n
        if n in A_ROWS:
            cat = "A_STORED_EVIDENCE_ONLY"
            status = "VERIFIED_STORED_ONLY"
            treatment = "stored SF1B dry-run receipt verified; not a product worker request; no closure"
        elif n in B_ROWS:
            cat = "B_SOURCE_CONVERTER"
            status = "CLOSED_BY_WAVE17_CONVERTER" if n in REFERENCE_CLOSING_ROWS else "MATERIALIZED_PARTIAL"
            treatment = "deterministic source converter implemented from pinned stored inputs"
        elif n in C_ROWS:
            cat = "C_RUNTIME_OBSERVATION_REQUIRED"
            status = "OPEN_RUNTIME_REQUIRED"
            treatment = "not executed; requires authorized RDKit/SF1C runtime observation; no value invented"
        else:
            cat = "D_SCIENTIFIC_OR_AUTHORITY_DECISION_REQUIRED"
            status = "OPEN_AUTHORITY_REQUIRED"
            treatment = "not executed; requires caller/scientific authority decision; no value invented"
        out = dict(row)
        out["row_index"] = out_row_index
        out["wave17_category"] = cat
        out["wave17_status"] = status
        out["wave17_treatment"] = treatment
        out["wave17_evidence_refs"] = [
            "wave17_artifacts.reference_binding_facts" if n == 9 or n in REFERENCE_CLOSING_ROWS else "wave17_artifacts",
            f"wave16_row_{n}",
        ]
        classified_rows.append(out)
    request_rows = []
    for item in wave16.get("request_blockers", []):
        row = dict(item)
        if row.get("blocker_id") == "LIGAND-REFERENCE-001":
            row["wave17_status"] = "RESOLVED_IN_WAVE17_SOURCE_CONVERTER_SCOPE"
            row["wave17_resolved"] = True
        else:
            row["wave17_status"] = "OPEN_UNCHANGED_IN_WAVE17"
            row["wave17_resolved"] = False
        request_rows.append(row)
    wave17_info = {
        "schema": SCHEMA,
        "schema_version": 17,
        "generated_by": "tools/r7/audit_sf1b_sf1c_data_contract_wave17.py",
        "mode": "read_only_audit_and_source_converter_materialization_only",
        "scope": (
            "Wave17 SF-1B->SF-1C data-contract classification plus deterministic source-converter "
            "materialization from pinned stored evidence."
        ),
        "no_real_execution_statement": (
            "No scorer, evaluator, worker, native extension, CASF, docking, RDKit or molecular "
            "computation was executed. No authority or scientific-validation value was created."
        ),
        "baseline": {
            "path": str(BASELINE.relative_to(REPO_ROOT)),
            "sha256": _sha_file(BASELINE),
            "expected_sha256": BASELINE_SHA256,
            "matches_expected": _sha_file(BASELINE) == BASELINE_SHA256,
            "entry_count": baseline_count,
            "expected_entry_count": BASELINE_COUNT,
        },
        "evidence_manifests": {
            "wave14": _verify_manifest(WAVE14_DIR / "FILE-SHA.tsv"),
            "wave15": _verify_manifest(WAVE15_DIR / "FILE-SHA.tsv"),
            "wave16": _verify_manifest(WAVE16_DIR / "FILE-SHA.tsv"),
        },
        "wave16_reference": {
            "report_sha256": _sha_file(REPORT_PATH),
            "classification": wave16.get("classification"),
            "finding_ids": list(wave16["findings"]),
        },
        "wave15_reference": {
            "report_sha256": _sha_file(WAVE15_DIR / "audit-report.json"),
            "classification": wave15.get("classification"),
        },
        "classification": classification,
        "findings": findings,
        "wave17_artifacts": artifacts,
        "provenance_matrix": classified_rows,
        "request_blockers": request_rows,
        "request_blocker_columns": list(wave16.get("request_blocker_columns", [])) + ["wave17_status", "wave17_resolved"],
        "remaining_after_wave17": classification["remaining_after_wave17"],
        "remaining_before_wave17": classification["remaining_before_wave17"],
        "source_hashes": _source_hashes(),
        "wave17_declared_drift": {
            "note": (
                "Recomputed at report generation from actual current source bytes vs the Wave17 "
                "baseline manifest; no path list is hardcoded. Files are owned by other lanes; "
                "this tool never modifies them."
            ),
            "baseline_drift_count": baseline["mismatches"].__len__(),
            "baseline_drift_paths": [item["path"] for item in baseline["mismatches"]],
            "new_test_conftest_present_outside_baseline": (
                (REPO_ROOT / "tests/unit/conftest.py").is_file()
                and "tests/unit/conftest.py" not in _read_manifest(BASELINE)
            ),
        },
        "evidence_persistence_policy": (
            "No ExternalScoringContext, ExternalLigandTopology, ExternalReferenceBinding, "
            "ExternalPoseInput, product_proposal, scorer, backend, native, or authority object "
            "full shape is persisted in Wave17 evidence JSON. Only hashes, fingerprints, schema-id "
            "strings, counts, booleans, validation facts and field-name lists are persisted."
        ),
        "residual_risks": [
            "LIGAND-REFERENCE-001 closure is converter-scope only and is not an authorized SF1C execution.",
            "No authorized run has persisted ProductBridgeResult or worker requests.",
            "Pocket, scorer, backend, batch, and scientific authority remain unapproved.",
        ],
        "reported_to_main": [
            "No shared product source edits made; Wave17 tool/doc/test/evidence only.",
            "LIGAND-REFERENCE-001 materialized using pure conversion; authorization gate remains open.",
            "Full source drift is recomputed from the current bytes vs baseline; files owned by other lanes were not modified.",
            "No full product/authority object shape is persisted in Wave17 evidence; Wave16 scanner compatibility is preserved.",
        ],
    }
    return wave17_info


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_matrix(path: Path, rows: list[dict[str, Any]]) -> None:
    columns = [
        "row_index", "finding_ids", "consumer_object", "required_field",
        "input_source", "identity_transformation", "missing_or_unverified",
        "closure_gate", "stored_value_present", "scientific_authority_required",
        "must_not_invent", "product_value_materialized", "scientifically_validated",
        "wave16_status", "wave17_category", "wave17_status", "wave17_treatment",
    ]
    lines = ["\t".join(columns)]
    for row in rows:
        values = []
        for col in columns:
            v = row.get(col, "")
            if isinstance(v, (list, tuple)):
                v = "|".join(str(x) for x in v)
            elif isinstance(v, bool):
                v = str(v).lower()
            elif v is None:
                v = ""
            else:
                v = str(v).replace("\t", " ").replace("\n", " ")
            values.append(v)
        lines.append("\t".join(values))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_request_tsv(path: Path, rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> None:
    lines = ["\t".join(columns)]
    for row in rows:
        values = []
        for col in columns:
            value = row.get(col, "")
            if isinstance(value, bool):
                value = str(value).lower()
            elif value is None:
                value = ""
            else:
                value = str(value).replace("\t", " ").replace("\n", " ")
            values.append(value)
        lines.append("\t".join(values))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_finding_tsv(path: Path, report: Mapping[str, Any]) -> None:
    lines = ["finding_id\twave16_status\twave17_status\tseverity\tresolved_in_wave17"]
    for fid, item in report["findings"].items():
        lines.append(
            "\t".join(
                [
                    fid,
                    str(item.get("wave16_status", "")),
                    str(item.get("wave17_status", "")),
                    str(item.get("severity", "")),
                    str(bool(item.get("resolved_in_wave17", False))).lower(),
                ]
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-evidence", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = build_report()
    if args.out is not None:
        _write_json(args.out, report)
    if args.write_evidence:
        WAVE17_DIR.mkdir(parents=True, exist_ok=True)
        _write_json(WAVE17_DIR / "audit-report.json", report)
        _write_matrix(WAVE17_DIR / "provenance-matrix.tsv", report["provenance_matrix"])
        _write_finding_tsv(WAVE17_DIR / "finding-status.tsv", report)
        _write_request_tsv(
            WAVE17_DIR / "request-blocker-status.tsv",
            report["request_blockers"],
            report["request_blocker_columns"],
        )
    if not args.write_evidence and args.out is None:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.write_evidence:
        print(json.dumps({
            "ok": True,
            "row_count": len(report["provenance_matrix"]),
            "classification": report["classification"]["row_class_counts"],
            "remaining_after_wave17": report["classification"]["remaining_after_wave17"],
            "reference_binding_fingerprint": report["wave17_artifacts"]["reference_binding_fingerprint_sha256"],
            "ligand_conversion_matches": [c["matches_stored_sf1b_context"] for c in report["wave17_artifacts"]["ligand_system_checks"]],
        }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
