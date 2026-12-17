#!/usr/bin/env python3
"""Read-only Wave 18 audit for the SF-1B -> SF-1C product data contract.

Wave 18 starts from the frozen Wave 17 audit.  It:

* keeps all 116 provenance rows and all 15 findings;
* reclassifies the eight remaining blockers and the one remaining gap into
  SOURCE_CONVERTER_VERIFIED / RUNTIME_REQUIRED / AUTHORITY_REQUIRED /
  SCIENTIFIC_REQUIRED;
* re-runs the deterministic source-converter checks that can be performed from
  the pinned SF-1A/SF-1B inputs without RDKit, a scorer, a worker, a native
  extension, CASF, docking or any molecular computation;
* never creates an authority, pocket, scorer, charge-model or
  scientific-validation value.

Only hashes, schema/contract strings, counts, field names and validation
booleans are persisted.  Full product/authority object shapes are never stored.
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

WAVE14_DIR = REPO_ROOT / "r7-evidence/r7-wave14-agent-a-data-contract"
WAVE15_DIR = REPO_ROOT / "r7-evidence/r7-wave15-agent-a-data-contract"
WAVE16_DIR = REPO_ROOT / "r7-evidence/r7-wave16-agent-a-data-contract"
WAVE17_DIR = REPO_ROOT / "r7-evidence/r7-wave17-agent-a-data-contract"
WAVE18_DIR = REPO_ROOT / "r7-evidence/r7-wave18-agent-a-data-contract"
BASELINE = REPO_ROOT / "r7-evidence/r7-wave18-baseline/FILE-SHA.tsv"
BASELINE_SHA256 = "8cda0e599099ec907c472508cae301c64d71a1cab640b5694776841cd7910600"
BASELINE_COUNT = 503

WAVE17_REPORT = WAVE17_DIR / "audit-report.json"
SF1A_RUN = REPO_ROOT / "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
SF1B_REENTRY = REPO_ROOT / "r7-evidence/r7-sf1b-1gpk-001/reentry.json"

SCHEMA = "r7-wave18-sf1b-sf1c-data-contract-audit/1.0.0"
TOPOLOGY_SCHEMA = "betelgeuze.r7_sf_external_ligand_topology/1.0.0"
COORD_FP_SCHEMA = "betelgeuze.engine_v2_pose_coordinates/1.1.0"
MAPPING_SCHEMA = "betelgeuze.r7_sf_external_atom_mapping/1.0.0"

SOURCE_CONVERTER_VERIFIED = "SOURCE_CONVERTER_VERIFIED"
RUNTIME_REQUIRED = "RUNTIME_REQUIRED"
AUTHORITY_REQUIRED = "AUTHORITY_REQUIRED"
SCIENTIFIC_REQUIRED = "SCIENTIFIC_REQUIRED"

FOUR_CLASSES = (
    SOURCE_CONVERTER_VERIFIED,
    RUNTIME_REQUIRED,
    AUTHORITY_REQUIRED,
    SCIENTIFIC_REQUIRED,
)

OPEN_FINDING_IDS = (
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
    "PRODUCT-INTEGRATION-001",
)

# Primary class = the first gate that cannot be satisfied by a source converter
# working from the pinned inputs.  The other classes required by the finding's
# rows / closure gate are recorded separately in required_classes.
PRIMARY_CLASS = {
    "CTX-SCHEMA-001": AUTHORITY_REQUIRED,
    "PROPOSAL-IDENTITY-001": RUNTIME_REQUIRED,
    "LIGAND-TOPOLOGY-001": RUNTIME_REQUIRED,
    "LIGAND-CHARGE-001": SCIENTIFIC_REQUIRED,
    "CANDIDATE-POSE-001": RUNTIME_REQUIRED,
    "CANDIDATE-INGESTION-001": AUTHORITY_REQUIRED,
    "SCORER-IDENTITY-001": AUTHORITY_REQUIRED,
    "WORKER-REQUEST-001": AUTHORITY_REQUIRED,
    "PRODUCT-INTEGRATION-001": AUTHORITY_REQUIRED,
}

PRIMARY_RATIONALE = {
    "CTX-SCHEMA-001": (
        "The context core is source-convertible, but the remaining fields include "
        "caller-supplied scorer identity/config and pocket/charge-model acceptance. "
        "Rows 11-13 are authority gates, row 8 is a scientific gate, and rows "
        "6/7/14-16 require runtime materialization.  The first blocking gate is "
        "caller authority."
    ),
    "PROPOSAL-IDENTITY-001": (
        "All source-side proposal surfaces (coordinates, mapping, topology "
        "structure, reference and transform constants) are verified.  The "
        "remaining problem/search/context fingerprints and product proposal "
        "objects require the complete authorized product context and the "
        "authorized bridge run; no caller value is itself a product proposal."
    ),
    "LIGAND-TOPOLOGY-001": (
        "The topology body and structure hash are source-converter verified for "
        "all four candidates.  The charged system hash still requires runtime "
        "Gasteiger partial charges (and the still-open scientific charge-model "
        "gate of LIGAND-CHARGE-001)."
    ),
    "LIGAND-CHARGE-001": (
        "SF1A stores only formal-charge/1.0.0.  The product bridge's Gasteiger "
        "charge model and partial charges are computed values with "
        "scientifically_validated=false/claim_safe=false; no stored RDKit "
        "version or partial-charge evidence exists.  Caller/scorer acceptance "
        "of a charge model is a scientific decision, not a source conversion."
    ),
    "CANDIDATE-POSE-001": (
        "The source-convertible pose surface is verified (coordinates/elements, "
        "mapping, reference, frame, units, receipt and proposal index).  The "
        "remaining topology/charge-dependent digests, context fingerprint and "
        "candidate identity require runtime materialization from a complete "
        "authorized context."
    ),
    "CANDIDATE-INGESTION-001": (
        "Target/source fields are source-convertible, but the remaining scorer "
        "pin/binding and prepared-input context/scorer fingerprints require "
        "caller scorer authority plus an authorized runtime build."
    ),
    "SCORER-IDENTITY-001": (
        "Only the contract string is source-convertible.  No scorer identity "
        "pin, config, backend receipt, native pin or product authority artifact "
        "exists; these are caller/authored inputs and must not be fabricated."
    ),
    "WORKER-REQUEST-001": (
        "Only the contract and default model/margin fields are available.  The "
        "product request body needs complete context, external proposals, "
        "scorer pin/config/backend/receipt and target systems; authority is the "
        "first gate and an authorized runtime build is also required."
    ),
    "PRODUCT-INTEGRATION-001": (
        "The gap is the actual authorized SF1C bridge integration run and "
        "preserved product outputs.  SF1C approval/authority is not granted and "
        "no authorized run has persisted ProductBridgeResult or worker rows; "
        "no source-only conversion can close this gap."
    ),
}

CLOSURE_SCOPE = {
    "CTX-SCHEMA-001": (
        "Partial only: context core (target id, receptor canonical hash, "
        "receptor atom count, common topology structure hash, reference "
        "fingerprint, pocket definition hash) is verified in memory.  The full "
        "16-field product ExternalScoringContext is not materialized."
    ),
    "PROPOSAL-IDENTITY-001": (
        "Partial only: proposal surface (canonical coordinate identity, mapping, "
        "coordinate evidence list, topology structure, reference fingerprint, "
        "transform/adapter constants) is verified.  No product DockingProposal/"
        "ExternalProposal identity is materialized."
    ),
    "LIGAND-TOPOLOGY-001": (
        "Partial only: 4/4 topology bodies and structure hashes are verified; "
        "system_sha256 is not computed.  No charged system hash or partial "
        "charge value is created."
    ),
    "LIGAND-CHARGE-001": (
        "Partial only: formal-charge source data and non-claim constants are "
        "verified.  No partial charges, RDKit version, charge model or "
        "scientific-validation assertion is created."
    ),
    "CANDIDATE-POSE-001": (
        "Partial only: coordinates, elements, atom mapping, reference, frame, "
        "units and source kind are verified.  Charged topology/partial-charge "
        "digests, context fingerprint and candidate identity remain unbuilt."
    ),
    "CANDIDATE-INGESTION-001": (
        "Partial only: target/source surface fields are verified.  Prepared "
        "target/candidate inputs and scorer bindings are not materialized."
    ),
    "SCORER-IDENTITY-001": (
        "Partial only: the scorer-identity contract string is retained.  No "
        "identity pin, config, backend or authority value is materialized."
    ),
    "WORKER-REQUEST-001": (
        "Partial only: contract and default model indices/margin are verified.  "
        "No product worker request body is materialized."
    ),
    "PRODUCT-INTEGRATION-001": (
        "None: no authorized SF1C run, ProductBridgeResult, prepared inputs, "
        "worker requests or execution/authority receipts exist in this wave."
    ),
}

DEPENDENCY_FINDINGS = {
    "CTX-SCHEMA-001": ["LIGAND-TOPOLOGY-001", "LIGAND-CHARGE-001", "LIGAND-REFERENCE-001"],
    "PROPOSAL-IDENTITY-001": ["CTX-SCHEMA-001", "LIGAND-CHARGE-001", "SCORER-IDENTITY-001"],
    "LIGAND-TOPOLOGY-001": ["LIGAND-CHARGE-001"],
    "LIGAND-CHARGE-001": [],
    "CANDIDATE-POSE-001": ["CTX-SCHEMA-001", "LIGAND-TOPOLOGY-001", "LIGAND-CHARGE-001"],
    "CANDIDATE-INGESTION-001": ["CTX-SCHEMA-001", "SCORER-IDENTITY-001", "CANDIDATE-POSE-001"],
    "SCORER-IDENTITY-001": [],
    "WORKER-REQUEST-001": ["CTX-SCHEMA-001", "PROPOSAL-IDENTITY-001", "SCORER-IDENTITY-001"],
    "PRODUCT-INTEGRATION-001": [
        "CTX-SCHEMA-001",
        "PROPOSAL-IDENTITY-001",
        "CANDIDATE-INGESTION-001",
        "SCORER-IDENTITY-001",
        "WORKER-REQUEST-001",
    ],
}

SOURCE_PATHS = [
    "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py",
    "betelgeuze_engine_v2/docking/external_scoring_context.py",
    "betelgeuze_engine_v2/docking/external_pose_adapter.py",
    "betelgeuze_engine_v2/docking/proposals.py",
    "betelgeuze_engine_v2/docking/external_scoring_runner.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py",
    "betelgeuze_engine_v2/docking/external_target_context_contract.py",
    "betelgeuze_engine_v2/docking/external_candidate_ingestion.py",
    "tools/r7/audit_sf1b_sf1c_data_contract_wave17.py",
    "tests/unit/test_r7_wave17_data_contract.py",
    "docs/r7/R7-SF1C-DATA-CONTRACT-WAVE17.md",
    "tools/r7/audit_sf1b_sf1c_data_contract_wave18.py",
    "tests/unit/test_r7_wave18_data_contract.py",
    "docs/r7/R7-SF1C-DATA-CONTRACT-WAVE18.md",
    "r7-evidence/r7-wave17-agent-a-data-contract/audit-report.json",
    "r7-evidence/r7-wave17-agent-a-data-contract/FILE-SHA.tsv",
]

# Detection signatures mirror the frozen Wave16 scanner.  They are key sets,
# not object shapes; only this tool's own generated report is scanned here.
PRODUCT_SIGNATURES = (
    {
        "name": "ExternalScoringContext",
        "id_key": "schema_id",
        "id": "betelgeuze.r7_sf_external_scoring_context/1.0.0",
        "required_keys": {
            "schema_id", "target_id", "ligand_topology", "reference",
            "charge_model", "contract",
        },
    },
    {
        "name": "ExternalLigandTopology",
        "id_key": "schema_id",
        "id": TOPOLOGY_SCHEMA,
        "required_keys": {"schema_id", "elements", "bonds", "formal_charges"},
    },
    {
        "name": "ExternalReferenceBinding",
        "id_key": "schema_id",
        "id": "betelgeuze.r7_sf_external_reference_binding/1.0.0",
        "required_keys": {
            "schema_id", "reference_ligand_sha256", "reference_residue_sha256",
            "mapping_sha256", "coordinate_frame_id",
        },
    },
    {
        "name": "ExternalPoseInput",
        "id_key": "schema_id",
        "id": "betelgeuze.r7_sf_external_pose_input/1.0.0",
        "required_keys": {
            "schema_id", "candidate_id", "coordinates", "elements",
            "topology_sha256", "partial_charges_sha256",
        },
    },
    {
        "name": "product_proposal",
        "id_key": "schema_id",
        "id": "betelgeuze.engine_v2_docking_proposal/2.1.0",
        "required_keys": {
            "schema_id", "proposal_index", "torsion_angles", "rotation",
            "translation",
        },
    },
    {
        "name": "PreparedCandidateScoringInput",
        "id_key": "contract",
        "id": "r7-sf-external-prepared-candidate-scoring-input/1.0.0",
        "required_keys": {
            "contract", "candidate_id", "target_id",
            "proposal_fingerprint_sha256", "context_fingerprint_sha256",
        },
    },
    {
        "name": "PreparedTargetScoringInputs",
        "id_key": "contract",
        "id": "r7-sf-external-prepared-target-scoring-inputs/1.0.0",
        "required_keys": {"contract", "target_id", "scorer_binding", "shared_identity"},
    },
    {
        "name": "partial_charge_digest",
        "id_key": "schema_id",
        "id": "r7-sf1c-partial-charge-digest/1.0.0",
        "required_keys": {
            "schema_id", "partial_charges_e_binary64_hex", "charge_model", "elements",
        },
    },
    {
        "name": "product_worker_request",
        "id_key": "contract",
        "id": "r7-sf-native-scorer-worker-request/1.0.0",
        "required_keys": {
            "contract", "target_id", "context", "scorer_pin", "scorer_config",
            "external_proposal",
        },
    },
)

AUTHORITY_SIGNATURES = (
    {
        "name": "ScorerIdentityPin",
        "id_key": "contract",
        "id": "r7-sf-external-scorer-identity-pin/1.0.0",
        "required_keys": {
            "contract", "scorer_id", "scorer_version", "backend_receipt",
            "native_extension", "scorer_source_path",
        },
    },
    {
        "name": "NativeExtensionIdentityPin",
        "id_key": "contract",
        "id": "r7-sf-external-native-extension-pin/1.0.0",
        "required_keys": {
            "contract", "extension_module", "extension_path", "extension_sha256",
            "cargo_lock_sha256",
        },
    },
    {
        "name": "ScorerBackendReceiptBinding",
        "id_key": "contract",
        "id": "r7-sf-external-scorer-backend-receipt-binding/1.0.0",
        "required_keys": {
            "contract", "backend", "backend_version",
            "implementation_source_sha256", "extension_sha256",
        },
    },
    {
        "name": "ProductBridgeAuthority",
        "id_key": "contract",
        "id": "r7-sf1c-product-authority/1.0.0",
        "required_keys": {
            "contract", "manifest_sha256", "approval_id", "source_authority_id",
            "source_authority_sha256",
        },
    },
    {
        "name": "ScorerV1Config",
        "id_key": "schema_id",
        "id": "betelgeuze.engine_v2_scorer_v1_config/1.0.0",
        "required_keys": {
            "schema_id", "typed_vdw_weight", "electrostatics_weight",
            "max_ligand_pair_checks",
        },
    },
    {
        "name": "PocketDefinition",
        "id_key": None,
        "id": None,
        "required_keys": {
            "scope", "method_id", "method_version", "center", "radius_angstrom",
            "source_artifact_sha256", "implementation_source_sha256",
        },
    },
)


def _sha(value: object) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        allow_nan=False,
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
    evidence_prefix = path.parent.relative_to(REPO_ROOT).as_posix() + "/"
    entries = []
    for row in rows:
        rel = row["path"]
        target = (path.parent / rel) if "/" not in rel else (REPO_ROOT / rel)
        current = _sha_file(target)
        entries.append({**row, "current_sha256": current, "matches": current == row["sha256"]})
    evidence_entries = [item for item in entries if item["path"].startswith(evidence_prefix)]
    return {
        "manifest": str(path.relative_to(REPO_ROOT)),
        "manifest_sha256": _sha_file(path),
        "entry_count": len(entries),
        "all_match": all(item["matches"] for item in entries),
        "evidence_entry_count": len(evidence_entries),
        "evidence_all_match": all(item["matches"] for item in evidence_entries),
        "mismatches": [item for item in entries if not item["matches"]],
        "entries": entries,
    }


def _source_hashes() -> dict[str, dict[str, Any]]:
    out = {}
    for rel in SOURCE_PATHS:
        path = REPO_ROOT / rel
        out[rel] = {"exists": path.is_file(), "sha256": _sha_file(path)}
    return out


def _input_hashes() -> dict[str, Any]:
    paths = [SF1B_REENTRY, SF1A_RUN / "result.json", SF1A_RUN / "receptor_reference.json"]
    paths += [
        SF1A_RUN / "receptor/record.json",
        SF1A_RUN / "receptor/topology.json",
        SF1A_RUN / "reference/record.json",
        SF1A_RUN / "reference/topology.json",
    ]
    context = _read_json(SF1B_REENTRY).get("context", {})
    for pair in sorted(context.get("ligand_system_sha256", [])):
        candidate_id = pair[0]
        paths += [
            SF1A_RUN / "ligands" / candidate_id / "record.json",
            SF1A_RUN / "ligands" / candidate_id / "topology.json",
            SF1A_RUN / "candidate_arrays" / f"{candidate_id}.json",
        ]
    out: dict[str, Any] = {}
    for path in paths:
        rel = path.relative_to(REPO_ROOT).as_posix()
        out[rel] = {"exists": path.is_file(), "sha256": _sha_file(path)}
    return out


def _walk_json(value: object, path: tuple[str, ...] = ()):
    if isinstance(value, dict):
        yield path, value
        for key, child in value.items():
            yield from _walk_json(child, path + (str(key),))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_json(child, path + (str(index),))


def _scan_objects(document: object) -> dict[str, Any]:
    hits = []
    scanned_nodes = 0
    for path, node in _walk_json(document):
        scanned_nodes += 1
        keys = set(node)
        for signature in PRODUCT_SIGNATURES + AUTHORITY_SIGNATURES:
            id_key = signature["id_key"]
            if id_key is not None and node.get(id_key) != signature["id"]:
                continue
            if signature["name"] == "PocketDefinition" and node.get(
                "scope"
            ) not in ("known_pocket_docking", "KNOWN_POCKET"):
                continue
            if not signature["required_keys"] <= keys:
                continue
            hits.append(
                {
                    "json_path": "/".join(path),
                    "object_type": signature["name"],
                    "category": (
                        "product"
                        if signature["name"] != "PocketDefinition"
                        and signature in PRODUCT_SIGNATURES
                        else "authority"
                    ),
                }
            )
    return {
        "scanned_nodes": scanned_nodes,
        "product_authority_object_hits": hits,
        "no_full_product_or_authority_object_shape": not hits,
    }


def _load_inputs_and_verify() -> dict[str, Any]:
    reentry = _read_json(SF1B_REENTRY)
    context = reentry["context"]
    worker = reentry["worker_dry_run"]
    candidate_ids = sorted(pair[0] for pair in context["ligand_system_sha256"])
    if len(candidate_ids) != 4:
        raise ValueError(f"expected 4 candidates, got {len(candidate_ids)}")

    checks = []
    atom_counts = []
    bond_counts = []
    charge_models = set()
    charge_policies = set()
    partial_charge_field_names: set[str] = set()

    receptor_record_doc = _read_json(SF1A_RUN / "receptor/record.json")
    receptor_record = receptor_record_doc["source_record"]
    receptor_topology = _read_json(SF1A_RUN / "receptor/topology.json")
    context_core = _read_json(WAVE17_REPORT)["wave17_artifacts"]["context_core_partial"]
    topology_structures = _read_json(WAVE17_REPORT)["wave17_artifacts"][
        "ligand_topology_structures"
    ]
    by_id = {item["candidate_id"]: item for item in topology_structures}
    pose_by_id = {
        item["candidate_id"]: item
        for item in _read_json(WAVE17_REPORT)["wave17_artifacts"]["pose_inputs"]
    }

    for candidate_id in candidate_ids:
        record = _read_json(SF1A_RUN / "ligands" / candidate_id / "record.json")
        topology = _read_json(SF1A_RUN / "ligands" / candidate_id / "topology.json")
        candidate = _read_json(SF1A_RUN / "candidate_arrays" / f"{candidate_id}.json")
        source_record = record["source_record"]
        atom_counts.append(len(topology["atoms"]))
        bond_counts.append(len(topology.get("bonds", [])))
        charge_models.add(str(source_record.get("charge_model")))
        charge_policies.add(str(source_record.get("charge_policy")))
        for node_path, node in _walk_json(record):
            for key in node:
                if "partial_charge" in str(key).lower():
                    partial_charge_field_names.add(str(key))

        elements = [
            _element_from_atomic_number(int(atom["atomic_number"]))
            for atom in topology["atoms"]
        ]
        bonds = sorted(
            (min(int(b["begin"]), int(b["end"])), max(int(b["begin"]), int(b["end"])))
            for b in topology.get("bonds", [])
        )
        formal_charges = [int(atom.get("formal_charge", 0)) for atom in topology["atoms"]]
        structure_sha = _sha(
            {
                "schema_id": TOPOLOGY_SCHEMA,
                "elements": elements,
                "bonds": [list(pair) for pair in bonds],
                "formal_charges": formal_charges,
            }
        )
        mapping = list(range(len(elements)))
        mapping_sha = _mapping_sha(mapping)
        coordinate_fp = _coordinate_fingerprint(candidate["prepared_coordinates"])
        wave17_struct = by_id.get(candidate_id, {})
        wave17_pose = pose_by_id.get(candidate_id, {})
        checks.append(
            {
                "candidate_id": candidate_id,
                "atom_count": len(elements),
                "bond_count": len(bonds),
                "structure_sha256": structure_sha,
                "structure_matches_wave17": structure_sha
                == wave17_struct.get("structure_sha256"),
                "mapping_sha256": mapping_sha,
                "mapping_matches_wave17": mapping_sha
                == wave17_pose.get("mapping_sha256"),
                "coordinate_evidence_sha256": coordinate_fp,
                "coordinate_evidence_matches_wave17": coordinate_fp
                == wave17_pose.get("coordinate_evidence_sha256"),
            }
        )

    all_same_structure = len({item["structure_sha256"] for item in checks}) == 1
    source_record_lists = [
        _read_json(SF1A_RUN / "ligands" / candidate_id / "record.json")["source_record"]
        for candidate_id in candidate_ids
    ]
    result_doc = _read_json(SF1A_RUN / "result.json")
    result_body = result_doc.get("result", result_doc)
    context_keys = sorted(context)
    product_context_field_names = {
        "schema_id", "ligand_topology", "reference", "charge_model",
        "scorer_id", "scorer_version", "scorer_config_sha256",
        "problem_fingerprint_sha256", "search_space_fingerprint_sha256",
        "fingerprint_sha256", "ligand_partial_charges_sha256",
    }
    source_scorer_fields = {
        "scorer_id", "scorer_version", "scorer_config", "scorer_config_sha256",
        "scorer_pin", "scorer_binding", "backend_receipt", "native_extension",
        "authority", "product_authority",
    }
    worker_keys = sorted(worker)
    pocket_indices = receptor_record["pocket_atom_indices"]

    return {
        "candidate_count": len(candidate_ids),
        "candidate_ids": candidate_ids,
        "candidate_atom_counts": atom_counts,
        "candidate_bond_counts": bond_counts,
        "formal_charge_models": sorted(charge_models),
        "formal_charge_policies": sorted(charge_policies),
        "partial_charge_field_names_in_sf1a": sorted(partial_charge_field_names),
        "source_record_charge_sha256_values": sorted(
            {str(item.get("charge_sha256")) for item in source_record_lists}
        ),
        "topology_structure_checks": checks,
        "topology_common_structure_sha256": (
            checks[0]["structure_sha256"] if checks else None
        ),
        "topology_all_same_structure": all_same_structure,
        "wave17_topology_structure_sha256": _read_json(WAVE17_REPORT)[
            "wave17_artifacts"
        ]["ligand_topology_structure_sha256"],
        "receptor_atom_count": len(receptor_topology["atoms"]),
        "receptor_bond_count": len(receptor_topology.get("bonds", [])),
        "pocket_atom_count": len(pocket_indices),
        "pocket_definition_sha256": receptor_record["pocket_definition_sha256"],
        "receptor_cofactor_basis": "SF1B context receptor_identity_sha256 and Wave17 binding facts",
        "sf1b_context_key_count": len(context_keys),
        "sf1b_context_keys": context_keys,
        "sf1b_context_has_product_field_names": sorted(
            set(context_keys) & product_context_field_names
        ),
        "sf1b_context_has_scorer_field_names": sorted(
            set(context_keys) & source_scorer_fields
        ),
        "worker_dry_run_keys": worker_keys,
        "worker_dry_run_contract": worker.get("contract"),
        "worker_dry_run_has_request_body": any(
            key in worker for key in ("request", "context", "scorer_pin", "external_proposal")
        ),
        "sf1a_result_status": result_body.get("status"),
        "sf1a_result_candidate_count": result_body.get("candidate_count"),
        "sf1a_result_scorer_called": result_body.get("scorer_called"),
        "sf1a_result_evaluator_calls": result_body.get("evaluator_calls"),
        "context_core": context_core,
        "wave17_reference_binding_fingerprint_sha256": _read_json(WAVE17_REPORT)[
            "wave17_artifacts"
        ]["reference_binding_fingerprint_sha256"],
        "wave17_reference_validation": _read_json(WAVE17_REPORT)[
            "wave17_artifacts"
        ]["reference_validation"],
        "wave17_reference_binding_facts": _read_json(WAVE17_REPORT)[
            "wave17_artifacts"
        ]["reference_binding_facts"],
        "wave17_reference_closure_preserved": (
            _read_json(WAVE17_REPORT)["classification"]["finding_status"].get(
                "LIGAND-REFERENCE-001"
            )
            == "RESOLVED_IN_WAVE17_SOURCE_CONVERTER_SCOPE"
        ),
    }


def _element_from_atomic_number(atomic_number: int) -> str:
    # Tiny local copy of the element symbol table used by the pinned SF1A
    # topology JSON; no RDKit or chemistry computation is performed.
    symbols = {
        1: "H", 5: "B", 6: "C", 7: "N", 8: "O", 9: "F", 14: "Si", 15: "P",
        16: "S", 17: "Cl", 35: "Br", 53: "I",
    }
    try:
        return symbols[int(atomic_number)]
    except KeyError as exc:
        raise ValueError(
            f"unexpected atomic number in pinned SF1A topology: {atomic_number}"
        ) from exc


def _row_class(row: Mapping[str, Any]) -> tuple[str, str]:
    category = str(row.get("wave17_category", ""))
    scientific = bool(row.get("scientific_authority_required", False))
    if category == "B_SOURCE_CONVERTER":
        return SOURCE_CONVERTER_VERIFIED, (
            "deterministic source-converter fact verified from pinned inputs; "
            "no additional product value needed for this row"
        )
    if category == "A_STORED_EVIDENCE_ONLY":
        return AUTHORITY_REQUIRED, (
            "stored SF1B dry-run receipt fields verified only; not a product "
            "request and not a closure; the product worker request requires "
            "caller authority and runtime materialization"
        )
    if category == "C_RUNTIME_OBSERVATION_REQUIRED":
        return RUNTIME_REQUIRED, (
            "requires authorized runtime observation/materialization; no value "
            "was generated"
        )
    if category == "D_SCIENTIFIC_OR_AUTHORITY_DECISION_REQUIRED":
        if scientific:
            return SCIENTIFIC_REQUIRED, (
                "requires scientific/caller authority decision; no value was "
                "generated"
            )
        return AUTHORITY_REQUIRED, (
            "requires caller authority; no value was generated"
        )
    raise ValueError(f"unrecognized Wave17 row category: {category!r}")


def _required_classes_for_rows(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    required = {
        row["wave18_row_class"]
        for row in rows
        if row["wave18_row_class"] not in (SOURCE_CONVERTER_VERIFIED,)
    }
    return [item for item in (
        RUNTIME_REQUIRED, AUTHORITY_REQUIRED, SCIENTIFIC_REQUIRED
    ) if item in required]


def _build_classification(wave17: Mapping[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    wave17_rows = wave17["provenance_matrix"]
    if len(wave17_rows) != 116:
        raise ValueError(f"expected 116 Wave17 rows, got {len(wave17_rows)}")
    rows: list[dict[str, Any]] = []
    for index, source_row in enumerate(wave17_rows, start=1):
        row = dict(source_row)
        row_index = int(row.get("row_index", row.get("row", index)) or index)
        if row_index != index:
            raise ValueError(f"Wave17 row index mismatch at {index}: {row_index}")
        row_class, treatment = _row_class(row)
        row["wave18_row_class"] = row_class
        row["wave18_row_treatment"] = treatment
        row["wave18_row_source_converter_verified"] = (
            row_class == SOURCE_CONVERTER_VERIFIED
        )
        row["wave18_row_stored_evidence_only"] = (
            row.get("wave17_category") == "A_STORED_EVIDENCE_ONLY"
        )
        row["wave18_row_finding_closure"] = False
        row["wave18_row_evidence_refs"] = [f"wave17_row_{row_index}"]
        row["wave18_row_independent_recheck"] = (
            "structure_sha256/mapping_sha256/coordinate_evidence_sha256"
            if row_index in (38, 39, 40, 41, 43, 45, 46, 47, 48, 52, 53, 63)
            else "wave17_source_converter_or_stored_evidence"
        )
        rows.append(row)

    by_finding: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        for finding_id in row.get("finding_ids", []):
            by_finding.setdefault(finding_id, []).append(row)

    finding_classes: dict[str, Any] = {}
    for finding_id in OPEN_FINDING_IDS:
        finding_rows = by_finding.get(finding_id, [])
        required = _required_classes_for_rows(finding_rows)
        if finding_id == "PRODUCT-INTEGRATION-001" and RUNTIME_REQUIRED not in required:
            # Wave17 row 115/116 is labeled authority/scientific by row class,
            # while the finding's own closure gate explicitly requires an
            # authorized SF1C runtime run.
            required.append(RUNTIME_REQUIRED)
            required.sort(key=(RUNTIME_REQUIRED, AUTHORITY_REQUIRED, SCIENTIFIC_REQUIRED).index)
        primary = PRIMARY_CLASS[finding_id]
        if primary not in required:
            required.append(primary)
            required.sort(key=(RUNTIME_REQUIRED, AUTHORITY_REQUIRED, SCIENTIFIC_REQUIRED).index)
        row_counts = {
            item: sum(1 for row in finding_rows if row["wave18_row_class"] == item)
            for item in (SOURCE_CONVERTER_VERIFIED, RUNTIME_REQUIRED, AUTHORITY_REQUIRED, SCIENTIFIC_REQUIRED)
        }
        source_fields = sorted(
            {
                str(field)
                for row in finding_rows
                if row["wave18_row_class"] in (SOURCE_CONVERTER_VERIFIED,)
                for field in row.get("required_field", [])
            }
        )
        unresolved_fields = sorted(
            {
                str(field)
                for row in finding_rows
                if row["wave18_row_class"] not in (SOURCE_CONVERTER_VERIFIED,)
                for field in row.get("required_field", [])
            }
        )
        finding_classes[finding_id] = {
            "primary_class": primary,
            "required_classes": required,
            "source_converter_closable": False,
            "closure_scope": CLOSURE_SCOPE[finding_id],
            "rationale": PRIMARY_RATIONALE[finding_id],
            "row_status_counts": row_counts,
            "source_converter_verified_row_indices": [
                row["row_index"] for row in finding_rows
                if row["wave18_row_class"] in (SOURCE_CONVERTER_VERIFIED,)
            ],
            "unresolved_row_indices": [
                row["row_index"] for row in finding_rows
                if row["wave18_row_class"] not in (SOURCE_CONVERTER_VERIFIED,)
            ],
            "source_converted_field_names": source_fields,
            "unresolved_field_names": unresolved_fields,
            "dependency_findings": DEPENDENCY_FINDINGS[finding_id],
            "closure_gate": next(iter(finding_rows), {}).get("closure_gate"),
        }

    finding_status = {}
    for finding_id in wave17["classification"]["finding_status"]:
        if finding_id in OPEN_FINDING_IDS:
            finding_status[finding_id] = "OPEN_RECLASSIFIED_NO_CLOSURE"
        elif finding_id == "LIGAND-REFERENCE-001":
            finding_status[finding_id] = "RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED"
        else:
            finding_status[finding_id] = "RESOLVED_WAVE14_PRESERVED"

    row_counts = {
        item: sum(1 for row in rows if row["wave18_row_class"] == item)
        for item in (SOURCE_CONVERTER_VERIFIED, RUNTIME_REQUIRED, AUTHORITY_REQUIRED, SCIENTIFIC_REQUIRED)
    }
    primary_counts = {
        item: sum(1 for value in finding_classes.values() if value["primary_class"] == item)
        for item in FOUR_CLASSES
    }
    required_counts = {
        item: sum(1 for value in finding_classes.values() if item in value["required_classes"])
        for item in (RUNTIME_REQUIRED, AUTHORITY_REQUIRED, SCIENTIFIC_REQUIRED)
    }
    classification = {
        "open_finding_ids": list(OPEN_FINDING_IDS),
        "remaining_before_wave18": {"blockers": 8, "gaps": 1, "total": 9},
        "remaining_after_wave18": {"blockers": 8, "gaps": 1, "total": 9},
        "closed_in_wave18": [],
        "source_converter_closable_open_finding_ids": [],
        "finding_status": finding_status,
        "finding_classes": finding_classes,
        "primary_class_counts": primary_counts,
        "required_class_counts": required_counts,
        "row_status_counts": row_counts,
        "total_rows": len(rows),
        "note": (
            "No open finding is closable by source conversion alone in Wave18. "
            "LIGAND-REFERENCE-001 remains closed at the Wave17 source-converter "
            "scope. Every remaining reader-independent row is already verified; "
            "all unresolved rows/gates require runtime observation, caller "
            "authority, or a scientific decision."
        ),
    }
    return classification, rows, by_finding


def _augment_findings(
    wave17: Mapping[str, Any],
    classification: Mapping[str, Any],
) -> dict[str, Any]:
    findings: dict[str, Any] = {}
    for finding_id, source in wave17["findings"].items():
        finding = dict(source)
        if finding_id in OPEN_FINDING_IDS:
            info = classification["finding_classes"][finding_id]
            finding.update(
                {
                    "wave18_primary_class": info["primary_class"],
                    "wave18_required_classes": info["required_classes"],
                    "wave18_source_converter_closable": False,
                    "wave18_closure_scope": info["closure_scope"],
                    "wave18_classification_rationale": info["rationale"],
                    "wave18_row_status_counts": info["row_status_counts"],
                    "wave18_unresolved_row_indices": info["unresolved_row_indices"],
                    "wave18_unresolved_field_names": info["unresolved_field_names"],
                    "wave18_source_converted_field_names": info["source_converted_field_names"],
                    "wave18_dependency_findings": info["dependency_findings"],
                    "wave18_closed": False,
                    "wave18_status": "OPEN_RECLASSIFIED_NO_CLOSURE",
                }
            )
        elif finding_id == "LIGAND-REFERENCE-001":
            finding.update(
                {
                    "wave18_primary_class": SOURCE_CONVERTER_VERIFIED,
                    "wave18_required_classes": [],
                    "wave18_source_converter_closable": True,
                    "wave18_closed": True,
                    "wave18_status": "RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED",
                    "wave18_closure_scope": (
                        "Wave17 closure preserved: ExternalReferenceBinding "
                        "fingerprint was materialized from pinned SF1A inputs; "
                        "no authorized SF1C execution is claimed."
                    ),
                }
            )
        else:
            finding.update(
                {
                    "wave18_primary_class": "PRIOR_WAVE_RESOLVED",
                    "wave18_required_classes": [],
                    "wave18_source_converter_closable": True,
                    "wave18_closed": True,
                    "wave18_status": "RESOLVED_PRIOR_WAVE_PRESERVED",
                    "wave18_closure_scope": "Prior Wave14 resolution preserved.",
                }
            )
        findings[finding_id] = finding
    return findings


def _build_request_rows(wave17: Mapping[str, Any], classification: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    classes = classification["finding_classes"]
    for source in wave17.get("request_blockers", []):
        row = dict(source)
        blocker_id = str(row.get("blocker_id", ""))
        if blocker_id in OPEN_FINDING_IDS:
            info = classes[blocker_id]
            row["wave18_class"] = info["primary_class"]
            row["wave18_required_classes"] = info["required_classes"]
            row["wave18_status"] = "OPEN_RECLASSIFIED_NO_CLOSURE"
            row["wave18_resolved"] = False
        elif blocker_id == "LIGAND-REFERENCE-001":
            row["wave18_class"] = SOURCE_CONVERTER_VERIFIED
            row["wave18_required_classes"] = []
            row["wave18_status"] = "RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED"
            row["wave18_resolved"] = True
        elif blocker_id in wave17["classification"]["finding_status"] and wave17[
            "classification"
        ]["finding_status"][blocker_id] == "OPEN":
            row["wave18_class"] = PRIMARY_CLASS.get(blocker_id)
            row["wave18_required_classes"] = classes.get(blocker_id, {}).get(
                "required_classes", []
            )
            row["wave18_status"] = "OPEN_RECLASSIFIED_NO_CLOSURE"
            row["wave18_resolved"] = False
        else:
            row["wave18_class"] = "REQUEST_LEVEL_OPEN_NOT_A_DATA_CONTRACT_FINDING"
            row["wave18_required_classes"] = []
            row["wave18_status"] = "OPEN_REQUEST_LEVEL_UNCHANGED"
            row["wave18_resolved"] = bool(row.get("resolved", False))
        rows.append(row)
    return rows


def _verify_wave18_evidence(classification: Mapping[str, Any]) -> list[str]:
    # The baseline manifest itself is verified by build_report().  Here only
    # structural invariants that must hold if the classification is coherent.
    problems = []
    for finding_id in OPEN_FINDING_IDS:
        info = classification["finding_classes"][finding_id]
        if info["primary_class"] == SOURCE_CONVERTER_VERIFIED:
            problems.append(f"{finding_id}: open finding has SOURCE_CONVERTER_VERIFIED primary")
        if not info["primary_class"] == PRIMARY_CLASS[finding_id]:
            problems.append(f"{finding_id}: primary class mismatch")
        if not info["required_classes"]:
            problems.append(f"{finding_id}: empty required_classes")
        if not info["primary_class"] in info["required_classes"]:
            problems.append(f"{finding_id}: primary class not in required classes")
        if info["source_converter_closable"]:
            problems.append(f"{finding_id}: marked source-converter closable")
    if sum(classification["row_status_counts"].values()) != 116:
        problems.append("row status counts do not sum to 116")
    if classification["row_status_counts"][SOURCE_CONVERTER_VERIFIED] != 58:
        problems.append("Wave17 B source-converter row count changed")
    if classification["row_status_counts"][RUNTIME_REQUIRED] != 33:
        problems.append("Wave17 C runtime row count changed")
    if classification["row_status_counts"][AUTHORITY_REQUIRED] != 21:
        problems.append("Wave18 authority row count changed")
    if classification["row_status_counts"][SCIENTIFIC_REQUIRED] != 4:
        problems.append("Wave18 scientific row count changed")
    if classification["remaining_after_wave18"] != {
        "blockers": 8, "gaps": 1, "total": 9,
    }:
        problems.append("remaining counts changed")
    return problems


def build_report() -> dict[str, Any]:
    wave17 = _read_json(WAVE17_REPORT)
    baseline_rows = _read_manifest(BASELINE)
    baseline_verify = _verify_manifest(BASELINE)
    classification, rows, _ = _build_classification(wave17)
    source_verification = _load_inputs_and_verify()
    integrity_problems = _verify_wave18_evidence(classification)
    if integrity_problems:
        raise ValueError("Wave18 classification integrity failure: " + "; ".join(integrity_problems))

    findings = _augment_findings(wave17, classification)
    request_rows = _build_request_rows(wave17, classification)
    request_columns = list(wave17.get("request_blocker_columns", [])) + [
        "wave18_class", "wave18_required_classes", "wave18_status", "wave18_resolved",
    ]

    wave18_info: dict[str, Any] = {
        "schema": SCHEMA,
        "schema_version": 18,
        "generated_by": "tools/r7/audit_sf1b_sf1c_data_contract_wave18.py",
        "mode": "read_only_classification_and_source_converter_verification",
        "scope": (
            "Wave18 SF-1B->SF-1C data-contract reclassification of the 8 "
            "remaining blockers and 1 gap; 116-row matrix and 15 findings "
            "preserved. Source-converter verification is in-memory only."
        ),
        "no_real_execution_statement": (
            "No scorer, evaluator, worker, native extension, CASF, docking, "
            "RDKit or molecular computation was executed. No authority, "
            "runtime identity, pocket geometry, charge model or "
            "scientific-validation value was created."
        ),
        "baseline": {
            "path": str(BASELINE.relative_to(REPO_ROOT)),
            "sha256": _sha_file(BASELINE),
            "expected_sha256": BASELINE_SHA256,
            "matches_expected": _sha_file(BASELINE) == BASELINE_SHA256,
            "entry_count": len(baseline_rows),
            "expected_entry_count": BASELINE_COUNT,
            "manifest_entries_all_match_current_bytes": baseline_verify["all_match"],
            "current_byte_mismatch_paths": [
                item["path"] for item in baseline_verify["mismatches"]
            ],
            "current_byte_mismatch_count": len(baseline_verify["mismatches"]),
        },
        "evidence_manifests": {
            "wave14": _verify_manifest(WAVE14_DIR / "FILE-SHA.tsv"),
            "wave15": _verify_manifest(WAVE15_DIR / "FILE-SHA.tsv"),
            "wave16": _verify_manifest(WAVE16_DIR / "FILE-SHA.tsv"),
            "wave17": _verify_manifest(WAVE17_DIR / "FILE-SHA.tsv"),
        },
        "wave17_reference": {
            "report_path": str(WAVE17_REPORT.relative_to(REPO_ROOT)),
            "report_sha256": _sha_file(WAVE17_REPORT),
            "tool_sha256": _sha_file(
                REPO_ROOT / "tools/r7/audit_sf1b_sf1c_data_contract_wave17.py"
            ),
            "classification": wave17.get("classification"),
            "finding_ids": list(wave17["findings"]),
            "reference_finding_closure_preserved": bool(
                source_verification["wave17_reference_closure_preserved"]
            ),
        },
        "classification": classification,
        "findings": findings,
        "provenance_matrix": rows,
        "request_blockers": request_rows,
        "request_blocker_columns": request_columns,
        "source_converter_verification": source_verification,
        "source_hashes": _source_hashes(),
        "input_hashes": _input_hashes(),
        "baseline_drift": {
            "note": (
                "Recomputed from current bytes vs the Wave18 baseline manifest; "
                "no path list is hardcoded. Agent A modifies none of these files."
            ),
            "mismatch_count": len(baseline_verify["mismatches"]),
            "mismatch_paths": [item["path"] for item in baseline_verify["mismatches"]],
        },
        "evidence_persistence_policy": (
            "No ExternalScoringContext, ExternalLigandTopology, "
            "ExternalReferenceBinding, ExternalPoseInput, product proposal, "
            "PreparedCandidateScoringInput, PreparedTargetScoringInputs, "
            "scorer, backend, native, pocket or authority full object shape is "
            "persisted in Wave18 evidence JSON. Only hashes, fingerprints, "
            "schema/contract id strings, counts, booleans, validation facts and "
            "field-name lists are persisted."
        ),
        "residual_risks": [
            "No open finding is closed in Wave18; the 8 blockers and 1 gap remain open with explicit primary/required classes.",
            "LIGAND-REFERENCE-001 remains a source-converter-scope closure from Wave17, not an authorized SF1C execution.",
            "Full product context, product topology system hash, product partial charges, product proposals, prepared inputs and worker requests remain unbuilt.",
            "Pocket, scorer, backend, batch and scientific authority remain unapproved.",
            "The frozen Wave16 scanner compatibility depends on the new Wave18 evidence containing no full product/authority object shapes; this report is self-scanned for those signatures.",
        ],
        "reported_to_main": [
            "No shared source, B/MAIN-owned file, existing test, baseline manifest or Wave14-17 evidence was modified; only new Wave18 files were created.",
            "Reclassification: 5 open findings are primarily AUTHORITY_REQUIRED, 3 RUNTIME_REQUIRED, 1 SCIENTIFIC_REQUIRED, 0 SOURCE_CONVERTER_VERIFIED; no new finding closure is justified.",
            "LIGAND-REFERENCE-001 remains closed at Wave17 source-converter scope.",
            "Current baseline byte drift is recomputed dynamically and is reported under baseline_drift; Agent A made no shared-source changes.",
            "Wave16 frozen scanner is expected to remain compatible; run the Wave16 test to verify after evidence generation.",
        ],
    }
    wave18_info["report_self_scan"] = _scan_objects(wave18_info)
    return wave18_info


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_matrix(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    columns = [
        "row_index", "finding_ids", "consumer_object", "required_field",
        "input_source", "identity_transformation", "missing_or_unverified",
        "closure_gate", "stored_value_present", "scientific_authority_required",
        "must_not_invent", "product_value_materialized", "scientifically_validated",
        "wave16_status", "wave17_category", "wave17_status", "wave17_treatment",
        "wave18_row_class", "wave18_row_treatment",
        "wave18_row_source_converter_verified", "wave18_row_finding_closure",
        "wave18_row_evidence_refs",
    ]
    lines = ["\t".join(columns)]
    for row in rows:
        values = []
        for col in columns:
            value = row.get(col, "")
            if isinstance(value, (list, tuple)):
                value = "|".join(str(item) for item in value)
            elif isinstance(value, bool):
                value = str(value).lower()
            elif value is None:
                value = ""
            else:
                value = str(value).replace("\t", " ").replace("\n", " ")
            values.append(value)
        lines.append("\t".join(values))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_finding_tsv(path: Path, report: Mapping[str, Any]) -> None:
    columns = [
        "finding_id", "severity", "wave18_status", "wave18_primary_class",
        "wave18_required_classes", "wave18_closed", "wave18_source_converter_closable",
    ]
    lines = ["\t".join(columns)]
    for finding_id, finding in report["findings"].items():
        row = {
            "finding_id": finding_id,
            "severity": finding.get("severity", ""),
            "wave18_status": finding.get("wave18_status", ""),
            "wave18_primary_class": finding.get("wave18_primary_class", ""),
            "wave18_required_classes": finding.get("wave18_required_classes", []),
            "wave18_closed": finding.get("wave18_closed", False),
            "wave18_source_converter_closable": finding.get(
                "wave18_source_converter_closable", False
            ),
        }
        rendered = []
        for col in columns:
            value = row[col]
            if isinstance(value, (list, tuple)):
                value = "|".join(str(item) for item in value)
            elif isinstance(value, bool):
                value = str(value).lower()
            rendered.append(str(value))
        lines.append("\t".join(rendered))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_request_tsv(path: Path, rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> None:
    lines = ["\t".join(columns)]
    for row in rows:
        values = []
        for col in columns:
            value = row.get(col, "")
            if isinstance(value, (list, tuple)):
                value = "|".join(str(item) for item in value)
            elif isinstance(value, bool):
                value = str(value).lower()
            elif value is None:
                value = ""
            else:
                value = str(value).replace("\t", " ").replace("\n", " ")
            values.append(value)
        lines.append("\t".join(values))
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
        WAVE18_DIR.mkdir(parents=True, exist_ok=True)
        _write_json(WAVE18_DIR / "audit-report.json", report)
        _write_matrix(WAVE18_DIR / "provenance-matrix.tsv", report["provenance_matrix"])
        _write_finding_tsv(WAVE18_DIR / "finding-status.tsv", report)
        _write_request_tsv(
            WAVE18_DIR / "request-blocker-status.tsv",
            report["request_blockers"],
            report["request_blocker_columns"],
        )
    if not args.write_evidence and args.out is None:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.write_evidence:
        print(json.dumps(
            {
                "ok": True,
                "row_count": len(report["provenance_matrix"]),
                "row_status_counts": report["classification"]["row_status_counts"],
                "primary_class_counts": report["classification"]["primary_class_counts"],
                "remaining_after_wave18": report["classification"]["remaining_after_wave18"],
                "report_self_scan": report["report_self_scan"],
            },
            indent=2,
            ensure_ascii=False,
        ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
