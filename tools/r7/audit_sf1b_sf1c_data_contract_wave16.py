#!/usr/bin/env python3
"""Read-only Wave 16 audit for the SF-1B to SF-1C product data contract.

Agent A (Wave 16) is allowed to write only this audit tool, its report, its
synthetic test, and its evidence directory.  This module reads stored products
and source text; it never imports the scorer/native stack, never invokes the
product bridge, and never runs CASF, docking, scoring, or molecular computation.

A finding is closed only when a stored product artifact materializes the real
product field/body.  Source-only implementations and synthetic bridge checks do
not close a finding.  Wave 16 deliberately reports no new closures: the five
Wave 14 resolutions are preserved and the nine blockers plus one gap remain
open with precise evidence.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = "r7-wave16-agent-a-data-contract-audit/1.0.0"
MODE = "read_only_audit_with_synthetic_checks"
NO_EXECUTION_STATEMENT = (
    "No real scoring, CASF, docking, native extension, or molecular computation "
    "was run. Agent A only read stored files, computed SHA-256 digests, re-ran "
    "the read-only Wave 15 audit in memory, and ran synthetic unit tests. "
    "worker_calls=0; scorer_calls=0; evaluator_calls=0 in this work."
)

WAVE14_EVIDENCE_DIR = Path("r7-evidence/r7-wave14-agent-a-data-contract")
WAVE15_EVIDENCE_DIR = Path("r7-evidence/r7-wave15-agent-a-data-contract")
WAVE16_EVIDENCE_DIR = Path("r7-evidence/r7-wave16-agent-a-data-contract")
WAVE16_BASELINE_MANIFEST = Path("r7-evidence/r7-wave16-baseline/FILE-SHA.tsv")
WAVE15_REQUEST_REVALIDATION = Path(
    "r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json"
)
SF1A_RUN = Path("r7-evidence/r7-sf1a-1gpk-001/sf1a-run")
SF1B_ROOT = Path("r7-evidence/r7-sf1b-1gpk-001")
SF1B_REENTRY = SF1B_ROOT / "reentry.json"

WAVE14_EVIDENCE_SHA256 = {
    "README.md": "f16886db996b386063e971dc64b44d10eca676fddf3ce7d2ca0ce16134d5689e",
    "audit-report.json": "50c8043bf8f7fb1a1274c5092e2f7e0d9da5d4d8dc529d724a33f41702209f9d",
    "FILE-SHA.tsv": "8807dcb2ed809e50b4dfb270be330073b926c95a57248f26c2b51dc4014cadbc",
}
WAVE15_EVIDENCE_SHA256 = {
    "README.md": "efba4054f0a650fb165091ea7a5f2c981bccc333482e0a2875465171ddabd5d7",
    "audit-report.json": "7bc10a9132ef492da83a1adc9d61b77879e8ccfebcc6cd1a90dfa3eafa140423",
    "provenance-matrix.tsv": "b2c9feb8a3672f714a290cf670a94785d01543ce9a93e7b1dd412717bbba91bf",
    "FILE-SHA.tsv": "3803d2a286016b47403ee07d34f0a1d7a2cbd8d2db34a2ba8efb1e7d305f1698",
}
WAVE16_BASELINE_SHA256 = (
    "cd90d7d751acd319b1f8296e6aa03c6378c0bf9c73661edab673fedb8768b7e6"
)
WAVE16_BASELINE_ENTRY_COUNT = 490
WAVE15_REQUEST_REVALIDATION_SHA256 = (
    "329958497ddb86f75e52f8c7e11c7b69f50fe5a98b38a75b9030b68649b605d5"
)

# Declared Wave15-pinned-source drift owned by MAIN/other Wave16 lanes.  Any
# change outside this exact set fails the drift check.  MAIN owns the
# declared-drift allowance in tests/unit/test_r7_wave15_data_contract.py; Agent
# A never edits that file or any Wave15 evidence.
DECLARED_DRIFT = {
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py": {
        "owner": "MAIN",
        "reason": "Wave16 P0-2/P0-3 execution-entry lane",
    },
    "betelgeuze_engine_v2/docking/external_scoring_runner.py": {
        "owner": "Agent B",
        "reason": "Wave16 P0-1 execution-runner lane",
    },
    "tests/unit/test_r7_wave15_data_contract.py": {
        "owner": "MAIN",
        "reason": "explicit Wave16 declared-drift allowance (MAIN-owned edit)",
    },
    "tests/unit/test_r7_wave15_execution_controls.py": {
        "owner": "MAIN",
        "reason": "Wave16 declared drift for the execution-controls test (MAIN-confirmed)",
    },
}
DECLARED_DRIFT_PATHS = tuple(DECLARED_DRIFT)

WAVE15_MANIFEST_ENTRIES = {
    "r7-evidence/r7-wave15-agent-a-data-contract/README.md": (
        "efba4054f0a650fb165091ea7a5f2c981bccc333482e0a2875465171ddabd5d7"
    ),
    "r7-evidence/r7-wave15-agent-a-data-contract/audit-report.json": (
        "7bc10a9132ef492da83a1adc9d61b77879e8ccfebcc6cd1a90dfa3eafa140423"
    ),
    "r7-evidence/r7-wave15-agent-a-data-contract/provenance-matrix.tsv": (
        "b2c9feb8a3672f714a290cf670a94785d01543ce9a93e7b1dd412717bbba91bf"
    ),
    "docs/r7/R7-SF1C-DATA-CONTRACT-WAVE15.md": (
        "2f2103631df024214abdbed11aae3ce971a4d52459759207ed4e667010a74a12"
    ),
    "tools/r7/audit_sf1b_sf1c_data_contract_wave15.py": (
        "8b144dd2dbab2a0d729d753e6f72499ccbed9f63681458ca18a72051f369f2b3"
    ),
    "tests/unit/test_r7_wave15_data_contract.py": (
        "dc3102a7fed4311fd5c0cc24688547c60914e706213744480d8de56f8d0a57de"
    ),
}

WAVE15_SOURCE_PATHS = (
    "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py",
    "betelgeuze_engine_v2/docking/external_scoring_context.py",
    "betelgeuze_engine_v2/docking/external_pose_adapter.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "betelgeuze_engine_v2/docking/proposals.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py",
    "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md",
    "tests/unit/test_r7_sf1b_sf1c_product_bridge.py",
    "tools/r7/audit_sf1b_sf1c_data_contract.py",
    "tools/r7/audit_sf1b_sf1c_data_contract_wave15.py",
    "betelgeuze_engine_v2/docking/external_scorer_connector.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
    "betelgeuze_engine_v2/docking/external_scoring_runner.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
    "tests/unit/test_r7_wave15_execution_controls.py",
    "tests/unit/test_r7_wave15_independent_qa.py",
    "tests/unit/test_r7_wave15_data_contract.py",
)
KEY_CONTRACT_SOURCES = (
    "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py",
    "betelgeuze_engine_v2/docking/external_scoring_context.py",
    "betelgeuze_engine_v2/docking/external_pose_adapter.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "betelgeuze_engine_v2/docking/proposals.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py",
    "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md",
)
WAVE16_NEW_SOURCES = (
    "tools/r7/audit_sf1b_sf1c_data_contract_wave16.py",
    "docs/r7/R7-SF1C-DATA-CONTRACT-WAVE16.md",
    "tests/unit/test_r7_wave16_data_contract.py",
)

FINDING_ORDER = (
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "LIGAND-REFERENCE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
    "PRODUCT-INTEGRATION-001",
    "CONTRACT-CONFLICT-001",
    "PRODUCT-WORKER-BUG-001",
    "DOC-CONTRACT-001",
    "RECEPTOR-DIGEST-001",
    "CANDIDATE-SCOPE-001",
)

# These are the 16 rows of the Wave 15/16 SF-1C request blocker list.  The
# first seven are request-level rows; PRODUCT-INTEGRATION-001 is both a
# request-level row and the one data-contract gap.  The last nine are the
# data-contract blockers.  Row count must stay 16.
REQUEST_BLOCKER_IDS = (
    "PIN-RUNTIME-IDENTITY",
    "PIN-SCORER-IDENTITY",
    "POCKET-AUTHORITY-001",
    "SF1C-REQUEST-001",
    "SF1C-APPROVAL-001",
    "PRODUCT-INTEGRATION-001",
    "RUNTIME-METADATA-REVIEW",
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "LIGAND-REFERENCE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
)
REQUEST_ONLY_IDS = (
    "PIN-RUNTIME-IDENTITY",
    "PIN-SCORER-IDENTITY",
    "POCKET-AUTHORITY-001",
    "SF1C-REQUEST-001",
    "SF1C-APPROVAL-001",
    "RUNTIME-METADATA-REVIEW",
)

FINDING_DETAILS: dict[str, dict[str, Any]] = {
    "CTX-SCHEMA-001": {
        "input_source": (
            "r7-evidence/r7-sf1b-1gpk-001/reentry.json#/context "
            "(14 SF1B provenance keys, contract r7-sf1b-prepared-context/1.1.0); "
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/ligands/*/{record.json,topology.json}; "
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/receptor_reference.json; "
            "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py"
        ),
        "required_field": (
            "product ExternalScoringContext (schema_id, target_id, receptor_system_sha256, "
            "receptor_atom_count, ligand_topology, ligand_partial_charges_sha256, "
            "charge_model, reference, pocket_definition_sha256, scorer_id, scorer_version, "
            "scorer_config_sha256, problem_fingerprint_sha256, "
            "search_space_fingerprint_sha256, contract) and TargetContextInputs; "
            "SF1B context is provenance only"
        ),
        "identity_transformation": (
            "Bridge-constructed only: map product receptor_system_sha256 from SF1B "
            "context.receptor_identity_sha256 (canonical_system(receptor)); build ligand "
            "topology/charges and reference binding from loaded SF1A records; take scorer "
            "identity from the caller pin; add the product schema_id/contract constants. "
            "The 14 stored SF1B context keys are not a product context."
        ),
        "missing_or_unverified": (
            "No stored product ExternalScoringContext. Stored reentry context has exactly "
            "14 SF1B keys and no product schema_id, ligand_topology object, reference "
            "object, charge_model, scorer fields, or product problem/search fingerprints. "
            "Wave15 bridge coverage is synthetic only; no real product object exists."
        ),
        "closure_gate": (
            "An authorized SF1C bridge run must materialize and store the complete "
            "product ExternalScoringContext (and TargetContextInputs) for pinned "
            "SF1A/SF1B inputs with caller-supplied scorer authority. Synthetic bridge "
            "tests alone do not close this blocker."
        ),
        "partial_closure": "none; audited missing field and bridge requirement only",
        "wave16_source_change_required": False,
        "authority_required": True,
    },
    "PROPOSAL-IDENTITY-001": {
        "input_source": (
            "r7-evidence/r7-sf1b-1gpk-001/reentry.json#/proposal_identities (4 "
            "[candidate_id, sha256] pairs, contract "
            "r7-sf1b-candidate-proposal-binding/1.0.0) and #/worker_dry_run; "
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/candidate_arrays/*.json"
        ),
        "required_field": (
            "product proposal fingerprint/object (schema_id "
            "betelgeuze.engine_v2_docking_proposal/2.1.0) and ExternalProposal; "
            "SF1B proposal identities are provenance only"
        ),
        "identity_transformation": (
            "The bridge consumes SF1B identities as provenance-only and recomputes "
            "product proposal fingerprints from SF1A prepared coordinates through the "
            "product proposal path; an SF1B hash is never copied as a product "
            "fingerprint. A synthetic test asserts the identities differ."
        ),
        "missing_or_unverified": (
            "Stored reentry has only 4 SF1B candidate_id/sha256 pairs. There is no "
            "product proposal object, no product proposal fingerprint, and no stored "
            "product identity transformation for these inputs; bridge coverage is "
            "synthetic only."
        ),
        "closure_gate": (
            "Store product proposals/fingerprints derived from pinned SF1A candidates "
            "with the authorized bridge run, and demonstrate identity inequality "
            "against SF1B identities. Synthetic-only inequality does not close."
        ),
        "partial_closure": "none; audited missing product proposal objects only",
        "wave16_source_change_required": False,
        "authority_required": False,
    },
    "LIGAND-TOPOLOGY-001": {
        "input_source": (
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/ligands/1gpk_{159,182,194,231}/"
            "{record.json,topology.json}; each record atom_count=37, bond_count=39; "
            "bridge ExternalLigandTopology construction"
        ),
        "required_field": (
            "product ExternalLigandTopology (schema_id, elements, bonds, formal_charges, "
            "system_sha256) and AllAtomSystem topology body"
        ),
        "identity_transformation": (
            "Bridge converts SF1A ligand records to all-atom systems, verifies formal "
            "charges/atom order against the SF1A records, and builds ExternalLigandTopology "
            "from the charged representative system; elements are uppercased and bonds are "
            "integer endpoint pairs. The resulting topology is not persisted."
        ),
        "missing_or_unverified": (
            "Stored SF1A artifacts contain molecule records, topology graphs (37 atoms, "
            "39 bonds) and formal-charge digests, but no product ExternalLigandTopology "
            "object. No partial charges are stored in SF1A. The bridge topology builder "
            "has only synthetic test coverage in stored evidence."
        ),
        "closure_gate": (
            "Materialize and store the product ExternalLigandTopology object from a "
            "pinned SF1A load under the authorized SF1C run; verify shared topology "
            "scope. Source implementation alone does not close."
        ),
        "partial_closure": "none; audited stored molecule inputs only",
        "wave16_source_change_required": False,
        "authority_required": False,
    },
    "LIGAND-CHARGE-001": {
        "input_source": (
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/ligands/*/record.json "
            "source_record.charge_model='formal-charge/1.0.0', charge_policy="
            "'r7-sf1a-formal-charge-only/1.0.0', formal_charges[37]; bridge "
            "_gasteiger_partial_charges/_charge_model_name/_build_ligand_systems"
        ),
        "required_field": (
            "product ligand_partial_charges_sha256 and charge_model, plus "
            "ChargeModelEvidence (charge_model, rdkit_version, digest_schema_id, "
            "partial_charges_sha256, total_charge_e, atom_count, "
            "scientifically_validated, claim_safe, limitation)"
        ),
        "identity_transformation": (
            "Bridge computes RDKit Gasteiger partial charges from each loaded SF1A "
            "molecule (ComputeGasteigerCharges(copy, 12, throwOnParamFailure=True)), "
            "names the model rdkit-gasteiger-v1-iterations-12/rdkit-{rdkit_version}, "
            "and hashes elements/formal charges/partial-charge hex/atom order into "
            "the r7-sf1c-partial-charge-digest/1.0.0 payload. ChargeModelEvidence "
            "defaults scientifically_validated=False and claim_safe=False."
        ),
        "missing_or_unverified": (
            "No stored partial charges, charge_model, RDKit version, or "
            "ChargeModelEvidence in SF1A/SF1B. SF1A stores only formal-charge/1.0.0. "
            "The Gasteiger values are a bridge computation, not a stored scientific "
            "authority; the source explicitly marks them not scientifically validated."
        ),
        "closure_gate": (
            "A real authorized run must store the RDKit/Gasteiger evidence and product "
            "partial-charge digest with caller/scorer acceptance of the charge model. "
            "Wave 16 must not invent values or claim scientific authority; synthetic "
            "Gasteiger checks do not close."
        ),
        "partial_closure": "none; charge model and scientific validation remain caller-owned",
        "wave16_source_change_required": False,
        "authority_required": True,
    },
    "LIGAND-REFERENCE-001": {
        "input_source": (
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/receptor_reference.json "
            "(reference_atom_count=18, reference_mapping_sha256="
            "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645); "
            "reference/record.json; receptor/record.json; reentry context reference hashes"
        ),
        "required_field": (
            "product ExternalReferenceBinding (schema_id, reference_ligand_sha256, "
            "reference_residue_sha256, mapping_sha256, coordinate_frame_id) and "
            "reference fingerprint"
        ),
        "identity_transformation": (
            "Bridge derives the product reference binding from loaded SF1A reference/"
            "receptor records using its own reference scheme (reference ligand/residue "
            "digests, R7-1B mapping, frame), and carries its fingerprint into the "
            "product context. It does not treat an SF1B reference hash as a product "
            "ExternalReferenceBinding."
        ),
        "missing_or_unverified": (
            "No stored product ExternalReferenceBinding object or product reference "
            "fingerprint. SF1A has reference coordinates/atom order/mapping evidence "
            "only; SF1B has reference coordinate/identity/hash provenance values."
        ),
        "closure_gate": (
            "Store the product ExternalReferenceBinding from a pinned authorized bridge "
            "run and bind its fingerprint into the product context. Synthetic bridge "
            "checks do not close."
        ),
        "partial_closure": "none; audited missing product reference object only",
        "wave16_source_change_required": False,
        "authority_required": False,
    },
    "CANDIDATE-POSE-001": {
        "input_source": (
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/candidate_arrays/"
            "1gpk_{159,182,194,231}.json (prepared_coordinates[37], "
            "prepared_atom_order[37]); result.json candidate rows; bridge pose adapter"
        ),
        "required_field": (
            "product ExternalPoseInput/ExternalProposal objects (schema_id, target_id, "
            "candidate_id, source_kind, coordinates, elements, topology_sha256, "
            "partial_charges_sha256, reference_sha256, context fingerprint, frame, "
            "units, atom mapping, proposal index/fingerprint)"
        ),
        "identity_transformation": (
            "The bridge adapts SF1A preparared candidate coordinate/atom-order arrays "
            "into product pose inputs and proposals, using the product context binding "
            "and product proposal builder. The stored SF1A arrays remain SF1A inputs, "
            "not product pose/proposal objects."
        ),
        "missing_or_unverified": (
            "SF1A stores prepared coordinates and atom order only; SF1B reentry has no "
            "product pose input or proposal object. No stored file materializes the "
            "product transport/identity fields for a candidate."
        ),
        "closure_gate": (
            "Run the authorized bridge over the pinned SF1A candidates and store the "
            "product ExternalPoseInput/ExternalProposal objects or their complete "
            "product identity records. Synthetic adapter tests do not close."
        ),
        "partial_closure": "none; audited SF1A candidate arrays only",
        "wave16_source_change_required": False,
        "authority_required": False,
    },
    "CANDIDATE-INGESTION-001": {
        "input_source": (
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/candidate_arrays/*.json and "
            "result.json (4 completed candidates); bridge prepare_candidate_scoring_"
            "inputs/PreparedTargetScoringInputs"
        ),
        "required_field": (
            "product PreparedCandidateScoringInput and PreparedTargetScoringInputs "
            "(contracts r7-sf-external-prepared-candidate-scoring-input/1.0.0 and "
            "r7-sf-external-prepared-target-scoring-inputs/1.0.0; scorer binding, "
            "context identity, mapping digests, proposal fingerprints)"
        ),
        "identity_transformation": (
            "Bridge calls prepare_candidate_scoring_inputs and builds "
            "PreparedTargetScoringInputs through the product context/scorer binding "
            "path; it binds proposal fingerprints and mapping/coordinate evidence. "
            "Prepared inputs are not stored in SF1A or SF1B."
        ),
        "missing_or_unverified": (
            "No PreparedCandidateScoringInput or PreparedTargetScoringInputs are "
            "stored in SF1B reentry or SF1A. SF1A result.json has SF1A candidate rows "
            "only; SF1B worker receipt has no prepared product bodies."
        ),
        "closure_gate": (
            "Materialize and persist the prepared product inputs for all four pinned "
            "candidates from an authorized SF1C run with caller scorer authority. "
            "Synthetic construction tests do not close."
        ),
        "partial_closure": "none; audited SF1A completed rows only",
        "wave16_source_change_required": False,
        "authority_required": True,
    },
    "SCORER-IDENTITY-001": {
        "input_source": (
            "r7-evidence/r7-sf1b-1gpk-001/reentry.json context/worker_dry_run (no "
            "scorer identity fields); r7-evidence scan for scorer pin/config/backend/"
            "authority contract objects; bridge ProductBridgeAuthority and "
            "external_real_scorer_inputs pin contracts"
        ),
        "required_field": (
            "caller-supplied ScorerIdentityPin (scorer_id, scorer_version, module, "
            "qualname, source path/digest, config/context fingerprints, backend id, "
            "native pin/receipt, contract), scorer config schema "
            "betelgeuze.engine_v2_scorer_v1_config/1.0.0, backend receipt binding, and "
            "ProductBridgeAuthority"
        ),
        "identity_transformation": (
            "The bridge requires scorer identity/config/backend/authority as explicit "
            "caller inputs and wires them into the product context and worker request; "
            "it never invents pins or receipts. ProductBridgeAuthority verifies the "
            "SF1A manifest/approval/claim digests and records explicit scope. No stored "
            "SF1B value supplies these identities."
        ),
        "missing_or_unverified": (
            "Stored SF1B reentry has no scorer identity/config/backend/authority "
            "receipt fields. Wave16's JSON object scan found no stored product scorer "
            "pin, native extension pin, backend receipt binding, scorer config, or "
            "product authority object in r7-evidence (excluding Wave16 evidence). "
            "Caller authority is absent."
        ),
        "closure_gate": (
            "Obtain and store real caller/scorer authority documents with the scorer "
            "identity pin, native extension pin, backend receipt binding, config, and "
            "product authority, then run the authorized bridge. Wave 16 must not "
            "fabricate them; synthetic pins do not close."
        ),
        "partial_closure": "none; no caller/scorer authority documents exist",
        "wave16_source_change_required": False,
        "authority_required": True,
    },
    "WORKER-REQUEST-001": {
        "input_source": (
            "r7-evidence/r7-sf1b-1gpk-001/reentry.json#/worker_dry_run (contract "
            "r7-sf1b-worker-serialization-dry-run/1.0.0, request_sha256="
            "f68367c5481dc175c84017e1553eef28656f9263140ae36d246d59111c24e2b9, "
            "serialized_bytes=2662, evaluator_calls=0, scorer_called=false); "
            "bridge worker payload builder"
        ),
        "required_field": (
            "product worker request contract r7-sf1-native-scorer-worker-request/1.0.0 "
            "body (target_id, context, context_fingerprint_sha256, scorer pin/config/"
            "backend/receipt, proposal, target receptor/ligand/pocket, options)"
        ),
        "identity_transformation": (
            "The bridge builds one product worker payload per candidate via "
            "build_worker_payload over the prepared product context/proposal and "
            "caller scorer authority. The SF1B worker_dry_run receipt is only a "
            "serialization dry-run digest; it is not a product request body."
        ),
        "missing_or_unverified": (
            "Stored worker_dry_run has keys candidate_ids, contract, evaluator_calls, "
            "request_sha256, scorer_called, serialized_bytes only; no request body, "
            "context, scorer fields, or worker invocation. request_sha256 cannot "
            "substitute for the missing product request."
        ),
        "closure_gate": (
            "Produce and store the complete product worker request body under caller "
            "authority (without invoking a real scorer unless separately authorized) "
            "for the pinned candidates. A dry-run receipt or synthetic payload does "
            "not close."
        ),
        "partial_closure": "none; audited dry-run receipt only",
        "wave16_source_change_required": False,
        "authority_required": True,
    },
    "PRODUCT-INTEGRATION-001": {
        "input_source": (
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/** and "
            "r7-evidence/r7-sf1b-1gpk-001/reentry.json; Wave13/14/15 reports and "
            "bridge source. No stored SF1C product integration artifacts."
        ),
        "required_field": (
            "authorized end-to-end product bridge integration output: preserved "
            "product context/proposal/candidate-input/worker-request artifacts plus "
            "the product bridge result and execution/authority receipts"
        ),
        "identity_transformation": (
            "Requires an authorized SF1C run through the product bridge over the "
            "pinned SF1A and SF1B inputs; the bridge must transform stored SF1A "
            "records and SF1B provenance into the product objects. No such run or "
            "stored output exists in Wave16 evidence."
        ),
        "missing_or_unverified": (
            "Wave13/14/15 record synthetic bridge tests only; no real persisted "
            "product objects and no authorized SF1C integration run. Wave16 adds "
            "no source change and no run; all 116 provenance rows remain "
            "unmaterialized/unscientifically validated. worker_calls=0; scorer_calls=0."
        ),
        "closure_gate": (
            "Explicit authorized SF1C execution (SF1C approval/request separate from "
            "the development bridge; production HOLD and sf1c_real_scoring "
            "NOT_AUTHORIZED in Wave15 revalidation) must run and persist the product "
            "outputs. Wave16 cannot close this gap and runs no computation."
        ),
        "partial_closure": "none; gap requires authorized SF1C execution",
        "wave16_source_change_required": False,
        "authority_required": True,
    },
    "CONTRACT-CONFLICT-001": {
        "input_source": (
            "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md (sha "
            "490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778); "
            "bridge contract r7-sf1c-product-bridge/1.0.0"
        ),
        "required_field": (
            "written amendment plus bridge contract authorizing the development "
            "bridge only; separate SF1C execution approval"
        ),
        "identity_transformation": (
            "Resolution records that the amendment and bridge contract resolve the "
            "development-only contract conflict; they do not materialize data and do "
            "not authorize SF1C execution. Execution remains separate."
        ),
        "missing_or_unverified": (
            "No missing item in the resolved scope. The amendment still says "
            "'46-character proposal identity' at line 13 while stored identities are "
            "64 hex; that documentation discrepancy is tracked as a Wave16 residual "
            "and is not fixed in shared files. Execution approval remains absent."
        ),
        "closure_gate": (
            "Preserved resolution; re-open only if the amendment/bridge contract or "
            "development-only authorization scope changes. It cannot authorize real "
            "scoring or close any open data-contract finding."
        ),
        "partial_closure": "none; preserved Wave14 resolution only",
        "wave16_source_change_required": False,
        "authority_required": False,
    },
    "PRODUCT-WORKER-BUG-001": {
        "input_source": (
            "betelgeuze_engine_v2/docking/external_real_scorer_worker.py current "
            "source; _validate_context_ligand_identity checks "
            "context.ligand_topology.system_sha256 and canonical_system_sha256(ligand)"
        ),
        "required_field": (
            "worker must not expect the non-existent SF1B attribute "
            "context.ligand_system_sha256"
        ),
        "identity_transformation": (
            "Source fix verified statically: _validate_context_ligand_identity checks "
            "context.ligand_topology.system_sha256 and canonical_system_sha256(ligand). "
            "No worker execution, real scoring, or runtime validation is performed."
        ),
        "missing_or_unverified": (
            "Runtime execution is not performed in Wave16; the resolution is static "
            "source evidence only. Stored Wave15/16 evidence includes no worker "
            "invocation (worker_calls=0, scorer_calls=0) and no product worker "
            "request materialization."
        ),
        "closure_gate": (
            "Preserved source-resolution; runtime verification would require separate "
            "authorization and is outside Wave16. Static verification does not "
            "substitute for a real product run."
        ),
        "partial_closure": "none; preserved Wave14 source resolution only",
        "wave16_source_change_required": False,
        "authority_required": False,
    },
    "DOC-CONTRACT-001": {
        "input_source": (
            "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md exists and hashes to "
            "490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778; "
            "Wave15 documentation check"
        ),
        "required_field": (
            "written product bridge/amendment contract defining development-only "
            "bridge scope and separate SF1C execution approval"
        ),
        "identity_transformation": (
            "The document defines a development-only product bridge contract and keeps "
            "SF1C execution approval separate. It is written contract evidence, not a "
            "materialized product data value."
        ),
        "missing_or_unverified": (
            "Written contract exists. Residual discrepancy: amendment line 13 says "
            "'46-character proposal identity' while stored SF1B proposal identities "
            "and bridge proposal fingerprints are 64-character hex. Agent A cannot "
            "edit the shared amendment; Wave16 reports this to MAIN. Execution "
            "approval is still absent."
        ),
        "closure_gate": (
            "Preserved written-contract gap resolution; doc correction is a separate "
            "MAIN/docs action and does not close open data-contract findings."
        ),
        "partial_closure": "none; preserved Wave14 written-contract resolution only",
        "wave16_source_change_required": False,
        "authority_required": False,
    },
    "RECEPTOR-DIGEST-001": {
        "input_source": (
            "r7-evidence/r7-sf1b-1gpk-001/reentry.json context.receptor_identity_sha256="
            "bf38142c6efd353a74229da2b3304c50d9c6e27187ae5269eaba00ff5a160007, "
            "context.receptor_system_sha256="
            "fea26ee06e884946ae41ffaecb12be4971a8921d58b37b54ff4e8b797cc9b619; "
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/receptor/record.json; bridge"
        ),
        "required_field": (
            "product receptor_system_sha256 must be the canonical_system(receptor) "
            "digest, mapped from SF1B context.receptor_identity_sha256, not the "
            "same-named SF1B context.receptor_system_sha256 field"
        ),
        "identity_transformation": (
            "Mapping resolution: product receptor_system_sha256 <- SF1B "
            "context.receptor_identity_sha256 (bf38142c...), which equals the SF1A "
            "canonical receptor system digest; do not copy the same-named SF1B "
            "context.receptor_system_sha256 (fea26ee0...). The mapping still requires "
            "materialization in an actual product context."
        ),
        "missing_or_unverified": (
            "No product context is stored; the mapping is source-level resolution "
            "only. Both SF1B fields remain distinct, and the product field is not "
            "materialized in Wave16 evidence."
        ),
        "closure_gate": (
            "Preserved mapping resolution; product receptor_system_sha256 is closed "
            "for data-contract mapping purposes but materialization is tracked by "
            "CTX-SCHEMA-001. Re-open if the stored receptor/SF1B values change."
        ),
        "partial_closure": "none; preserved Wave14 mapping resolution only",
        "wave16_source_change_required": False,
        "authority_required": False,
    },
    "CANDIDATE-SCOPE-001": {
        "input_source": (
            "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/ligands/1gpk_{159,182,194,231}/"
            "{record.json,topology.json} and candidate_arrays/*.json; Wave14 stored "
            "candidate_count=4, unique topology digests=1, unique charge digests=1, "
            "unique prepared coordinate digests=4"
        ),
        "required_field": (
            "all stored candidates share one ligand topology and formal-charge scope; "
            "bridge enforces shared ligand topology/partial charges across all "
            "candidates"
        ),
        "identity_transformation": (
            "Stored data satisfy the common-scope condition (one topology/charge "
            "scope, four prepared coordinate identities). The bridge enforces the "
            "same shared topology/charge scope on the converted ligand systems "
            "before building the product context."
        ),
        "missing_or_unverified": (
            "The scope check is a source/data check; no product objects are "
            "materialized. Wave16 adds no new candidate data, partial charges, or "
            "product binding. Scope is preserved for the four stored candidates."
        ),
        "closure_gate": (
            "Preserved scope resolution; re-open if stored SF1A candidate/topology/"
            "charge scope changes. Materialization is tracked by CTX-SCHEMA-001."
        ),
        "partial_closure": "none; preserved Wave14 stored-data scope resolution only",
        "wave16_source_change_required": False,
        "authority_required": False,
    },
}

PRODUCT_SIGNATURES = (
    {
        "name": "ExternalScoringContext",
        "category": "product",
        "id_key": "schema_id",
        "id": "betelgeuze.r7_sf_external_scoring_context/1.0.0",
        "required_keys": {
            "schema_id",
            "target_id",
            "ligand_topology",
            "reference",
            "charge_model",
            "contract",
        },
    },
    {
        "name": "ExternalLigandTopology",
        "category": "product",
        "id_key": "schema_id",
        "id": "betelgeuze.r7_sf_external_ligand_topology/1.0.0",
        "required_keys": {"schema_id", "elements", "bonds", "formal_charges"},
    },
    {
        "name": "ExternalReferenceBinding",
        "category": "product",
        "id_key": "schema_id",
        "id": "betelgeuze.r7_sf_external_reference_binding/1.0.0",
        "required_keys": {
            "schema_id",
            "reference_ligand_sha256",
            "reference_residue_sha256",
            "mapping_sha256",
            "coordinate_frame_id",
        },
    },
    {
        "name": "ExternalPoseInput",
        "category": "product",
        "id_key": "schema_id",
        "id": "betelgeuze.r7_sf_external_pose_input/1.0.0",
        "required_keys": {
            "schema_id",
            "candidate_id",
            "coordinates",
            "elements",
            "topology_sha256",
            "partial_charges_sha256",
        },
    },
    {
        "name": "product_proposal",
        "category": "product",
        "id_key": "schema_id",
        "id": "betelgeuze.engine_v2_docking_proposal/2.1.0",
        "required_keys": {
            "schema_id",
            "proposal_index",
            "torsion_angles",
            "rotation",
            "translation",
        },
    },
    {
        "name": "PreparedCandidateScoringInput",
        "category": "product",
        "id_key": "contract",
        "id": "r7-sf-external-prepared-candidate-scoring-input/1.0.0",
        "required_keys": {
            "contract",
            "candidate_id",
            "target_id",
            "proposal_fingerprint_sha256",
            "context_fingerprint_sha256",
        },
    },
    {
        "name": "PreparedTargetScoringInputs",
        "category": "product",
        "id_key": "contract",
        "id": "r7-sf-external-prepared-target-scoring-inputs/1.0.0",
        "required_keys": {
            "contract",
            "target_id",
            "scorer_binding",
            "shared_identity",
        },
    },
    {
        "name": "partial_charge_digest",
        "category": "product",
        "id_key": "schema_id",
        "id": "r7-sf1c-partial-charge-digest/1.0.0",
        "required_keys": {
            "schema_id",
            "partial_charges_e_binary64_hex",
            "charge_model",
            "elements",
        },
    },
    {
        "name": "product_worker_request",
        "category": "product",
        "id_key": "contract",
        "id": "r7-sf1-native-scorer-worker-request/1.0.0",
        "required_keys": {
            "contract",
            "target_id",
            "context",
            "scorer_pin",
            "scorer_config",
            "external_proposal",
        },
    },
)

AUTHORITY_SIGNATURES = (
    {
        "name": "ScorerIdentityPin",
        "category": "authority",
        "id_key": "contract",
        "id": "r7-sf-external-scorer-identity-pin/1.0.0",
        "required_keys": {
            "contract",
            "scorer_id",
            "scorer_version",
            "backend_receipt",
            "native_extension",
            "scorer_source_path",
        },
    },
    {
        "name": "NativeExtensionIdentityPin",
        "category": "authority",
        "id_key": "contract",
        "id": "r7-sf-external-native-extension-pin/1.0.0",
        "required_keys": {
            "contract",
            "extension_module",
            "extension_path",
            "extension_sha256",
            "cargo_lock_sha256",
        },
    },
    {
        "name": "ScorerBackendReceiptBinding",
        "category": "authority",
        "id_key": "contract",
        "id": "r7-sf-external-scorer-backend-receipt-binding/1.0.0",
        "required_keys": {
            "contract",
            "backend",
            "backend_version",
            "implementation_source_sha256",
            "extension_sha256",
        },
    },
    {
        "name": "ProductBridgeAuthority",
        "category": "authority",
        "id_key": "contract",
        "id": "r7-sf1c-product-authority/1.0.0",
        "required_keys": {
            "contract",
            "manifest_sha256",
            "approval_id",
            "source_authority_id",
            "source_authority_sha256",
        },
    },
    {
        "name": "ScorerV1Config",
        "category": "authority",
        "id_key": "schema_id",
        "id": "betelgeuze.engine_v2_scorer_v1_config/1.0.0",
        "required_keys": {
            "schema_id",
            "typed_vdw_weight",
            "electrostatics_weight",
            "max_ligand_pair_checks",
        },
    },
    {
        "name": "PocketDefinition",
        "category": "authority",
        "id_key": None,
        "id": None,
        "required_keys": {
            "scope",
            "method_id",
            "method_version",
            "center",
            "radius_angstrom",
            "source_artifact_sha256",
            "implementation_source_sha256",
        },
    },
)

PRODUCT_OBJECT_TYPES = tuple(sig["name"] for sig in PRODUCT_SIGNATURES)
AUTHORITY_OBJECT_TYPES = tuple(sig["name"] for sig in AUTHORITY_SIGNATURES)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _line_number(path: Path, needle: str) -> int | None:
    text = path.read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    return None


def _tsv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def render_tsv(columns: Sequence[str], rows: Iterable[Mapping[str, Any]]) -> str:
    lines = ["\t".join(columns)]
    for row in rows:
        cells = []
        for column in columns:
            value = _tsv_value(row.get(column))
            value = value.replace("\t", " ").replace("\r", " ").replace("\n", " ")
            cells.append(value)
        lines.append("\t".join(cells))
    return "\n".join(lines) + "\n"


def _load_wave15_module() -> Any:
    path = REPO_ROOT / "tools/r7/audit_sf1b_sf1c_data_contract_wave15.py"
    spec = importlib.util.spec_from_file_location(
        "r7_wave15_data_contract_audit_for_wave16", path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load Wave15 audit tool: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.lru_cache(maxsize=1)
def _wave15_report() -> dict[str, Any]:
    # Read-only in-memory regeneration; the committed Wave15 report and evidence
    # are never written by this tool.
    return _load_wave15_module().build_report()


def _manifest_map(path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, relative = line.split("\t", 1)
        entries[relative] = digest
    return entries


def _walk_json(
    value: Any, *, file: str, json_path: tuple[Any, ...] = ()
) -> Iterable[tuple[str, tuple[Any, ...], dict[str, Any]]]:
    if isinstance(value, dict):
        yield file, json_path, value
        for key, child in value.items():
            yield from _walk_json(child, file=file, json_path=(*json_path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_json(child, file=file, json_path=(*json_path, index))


def _scan_stored_objects() -> dict[str, Any]:
    """Scan stored JSON objects for materialized product/authority objects.

    Textual mentions of a schema/contract string in audit reports are not
    objects: a hit requires the identifying key plus the object's structural
    keys.  This keeps the scan precise without reading product modules.
    """

    evidence_root = REPO_ROOT / "r7-evidence"
    wave16_prefix = WAVE16_EVIDENCE_DIR.as_posix() + "/"
    signatures = PRODUCT_SIGNATURES + AUTHORITY_SIGNATURES
    hits: list[dict[str, Any]] = []
    scanned_files = 0
    parse_errors: list[str] = []
    for path in sorted(evidence_root.rglob("*.json")):
        relative = path.relative_to(REPO_ROOT).as_posix()
        if relative.startswith(wave16_prefix):
            continue
        try:
            document = load_json(path)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            parse_errors.append(f"{relative}: {exc}")
            continue
        scanned_files += 1
        for source_file, json_path, node in _walk_json(document, file=relative):
            keys = set(node)
            for signature in signatures:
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
                        "file": source_file,
                        "json_path": "/".join(str(part) for part in json_path),
                        "object_type": signature["name"],
                        "category": signature["category"],
                        "identifier": (
                            node.get(id_key) if id_key is not None else node.get("scope")
                        ),
                    }
                )
    product_hits = [hit for hit in hits if hit["category"] == "product"]
    authority_hits = [hit for hit in hits if hit["category"] == "authority"]
    return {
        "scanned_json_files": scanned_files,
        "excluded_wave16_prefix": wave16_prefix,
        "parse_errors": parse_errors,
        "hits": hits,
        "product_object_hits": product_hits,
        "authority_object_hits": authority_hits,
        "product_object_types": PRODUCT_OBJECT_TYPES,
        "authority_object_types": AUTHORITY_OBJECT_TYPES,
        "no_product_objects_stored": not product_hits,
        "no_authority_objects_stored": not authority_hits,
    }


def _evidence_hashes() -> tuple[dict[str, Any], dict[str, Any]]:
    wave14 = {
        name: {
            "expected_sha256": expected,
            "observed_sha256": sha256_file(REPO_ROOT / WAVE14_EVIDENCE_DIR / name),
        }
        for name, expected in WAVE14_EVIDENCE_SHA256.items()
    }
    for entry in wave14.values():
        entry["matches"] = entry["expected_sha256"] == entry["observed_sha256"]
    wave15 = {
        name: {
            "expected_sha256": expected,
            "observed_sha256": sha256_file(REPO_ROOT / WAVE15_EVIDENCE_DIR / name),
        }
        for name, expected in WAVE15_EVIDENCE_SHA256.items()
    }
    for entry in wave15.values():
        entry["matches"] = entry["expected_sha256"] == entry["observed_sha256"]
    manifest_path = REPO_ROOT / WAVE15_EVIDENCE_DIR / "FILE-SHA.tsv"
    manifest = _manifest_map(manifest_path)
    wave15_integrity = {
        "files": wave15,
        "all_evidence_files_match": all(entry["matches"] for entry in wave15.values()),
        "manifest_path": (WAVE15_EVIDENCE_DIR / "FILE-SHA.tsv").as_posix(),
        "manifest_sha256": sha256_file(manifest_path),
        "manifest_entries": len(manifest),
        "manifest_entry_paths": sorted(manifest),
        "manifest_entries_hash_consistent_with_expected_files": (
            len(manifest) == len(WAVE15_MANIFEST_ENTRIES)
            and all(
                manifest.get(name) == expected
                for name, expected in WAVE15_MANIFEST_ENTRIES.items()
            )
        ),
    }
    return (
        {
            "files": wave14,
            "all_evidence_files_match": all(entry["matches"] for entry in wave14.values()),
        },
        wave15_integrity,
    )


def _source_drift(wave15: Mapping[str, Any]) -> dict[str, Any]:
    committed_hashes = dict(wave15["source_hashes"])
    baseline = _manifest_map(REPO_ROOT / WAVE16_BASELINE_MANIFEST)
    declared: list[dict[str, Any]] = []
    observed: list[str] = []
    additional: list[str] = []
    key_drift: list[str] = []
    for path in WAVE15_SOURCE_PATHS:
        pin = committed_hashes[path]
        baseline_hash = baseline.get(path)
        current = sha256_file(REPO_ROOT / path)
        changed = current != pin
        if changed:
            observed.append(path)
            if path not in DECLARED_DRIFT:
                additional.append(path)
        if path in KEY_CONTRACT_SOURCES and changed:
            key_drift.append(path)
        if path in DECLARED_DRIFT:
            declared.append(
                {
                    "path": path,
                    "wave15_pin_sha256": pin,
                    "wave16_baseline_sha256": baseline_hash,
                    "current_sha256": current,
                    "changed_since_wave15": changed,
                    "owner": DECLARED_DRIFT[path]["owner"],
                    "reason": DECLARED_DRIFT[path]["reason"],
                }
            )
    declared_observed = [path for path in observed if path in DECLARED_DRIFT]
    return {
        "declared_allowed_paths": list(DECLARED_DRIFT_PATHS),
        "declared_drift_metadata": declared,
        "observed_drift_paths": observed,
        "observed_declared_drift_paths": declared_observed,
        "declared_paths_not_yet_changed": [
            path for path in DECLARED_DRIFT_PATHS if path not in observed
        ],
        "additional_drift_paths": additional,
        "declared_drift_complete": sorted(observed) == sorted(DECLARED_DRIFT_PATHS),
        "only_declared_paths_drift": not additional,
        "wave15_report_sha256": sha256_file(
            REPO_ROOT / WAVE15_EVIDENCE_DIR / "audit-report.json"
        ),
        "wave16_baseline_manifest_sha256": sha256_file(
            REPO_ROOT / WAVE16_BASELINE_MANIFEST
        ),
        "wave15_report_modified_by_agent_a": False,
        "wave15_evidence_modified_by_agent_a": False,
        "wave15_test_modified_by_agent_a": False,
        "key_contract_sources": list(KEY_CONTRACT_SOURCES),
        "key_contract_source_drift": key_drift,
        "additional_drift_found": bool(additional),
        "drift_check_passed": not additional,
        "statement": (
            "Declared Wave16 drift is limited to exactly the four allowed paths: "
            "external_real_scorer_entry.py (MAIN), external_scoring_runner.py "
            "(Agent B), tests/unit/test_r7_wave15_data_contract.py (MAIN), and "
            "tests/unit/test_r7_wave15_execution_controls.py (MAIN). "
            "Any change outside that set fails the audit. Wave15 evidence and the "
            "committed Wave15 report are never rewritten; old and current SHA-256 "
            "values are recorded here and in the Wave16 report. The report records "
            "all four allowed paths' pins/current values even if a path has not "
            "changed yet."
        ),
    }


def _wave15_regeneration(wave15: Mapping[str, Any]) -> dict[str, Any]:
    regenerated = _wave15_report()
    committed_hashes = dict(wave15["source_hashes"])
    regenerated_hashes = dict(regenerated["source_hashes"])
    changed_paths = sorted(
        path
        for path in set(committed_hashes) | set(regenerated_hashes)
        if committed_hashes.get(path) != regenerated_hashes.get(path)
    )
    return {
        "classification_equal": wave15["classification"] == regenerated["classification"],
        "findings_summary_equal": wave15["findings"] == regenerated["findings"],
        "provenance_matrix_equal": (
            wave15["provenance_matrix"] == regenerated["provenance_matrix"]
        ),
        "source_hashes_equal_to_committed": committed_hashes == regenerated_hashes,
        "source_hash_drift_paths": changed_paths,
        "byte_identical_not_checked": True,
        "note": (
            "The Wave15 report was regenerated read-only in memory. The committed "
            "report remains untouched; source-hash drift is expected only for the "
            "declared Wave16 paths and is recorded by source_drift."
        ),
    }


def _stored_inputs() -> dict[str, Any]:
    reentry = load_json(REPO_ROOT / SF1B_REENTRY)
    sf1a_result = load_json(REPO_ROOT / SF1A_RUN / "result.json")
    receptor_reference = load_json(REPO_ROOT / SF1A_RUN / "receptor_reference.json")
    reference_record = load_json(REPO_ROOT / SF1A_RUN / "reference/record.json")
    receptor_record = load_json(REPO_ROOT / SF1A_RUN / "receptor/record.json")
    ligand_ids = sorted(
        path.name for path in (REPO_ROOT / SF1A_RUN / "ligands").iterdir() if path.is_dir()
    )
    ligands: dict[str, Any] = {}
    partial_charge_hits: list[str] = []
    sf1a_text_fields = ("partial_charge", "gasteiger", "rdkit-gasteiger")
    for ligand_id in ligand_ids:
        base = REPO_ROOT / SF1A_RUN / "ligands" / ligand_id
        record = load_json(base / "record.json")
        topology = load_json(base / "topology.json")
        source = record.get("source_record", {})
        ligands[ligand_id] = {
            "record_sha256": sha256_file(base / "record.json"),
            "topology_sha256": sha256_file(base / "topology.json"),
            "coordinates_npy_sha256": sha256_file(base / "coordinates.npy"),
            "atom_count": record.get("atom_count"),
            "bond_count": record.get("bond_count"),
            "explicit_hydrogen_count": record.get("explicit_hydrogen_count"),
            "heavy_atom_count": record.get("heavy_atom_count"),
            "topology_atoms": len(topology.get("atoms", [])),
            "topology_bonds": len(topology.get("bonds", [])),
            "charge_model": source.get("charge_model"),
            "charge_policy": source.get("charge_policy"),
            "formal_charge_count": len(source.get("formal_charges", [])),
            "source_record_names": sorted(source),
            "product_charge_fields_present": sorted(
                key
                for key in source
                if "partial" in key.lower() or "charge_model" in key.lower()
            ),
        }
        for path in (base / "record.json", base / "topology.json"):
            text = path.read_text(encoding="utf-8").lower()
            for token in sf1a_text_fields:
                if token in text:
                    partial_charge_hits.append(f"{path.relative_to(REPO_ROOT)}:{token}")
    arrays: dict[str, Any] = {}
    for array_path in sorted((REPO_ROOT / SF1A_RUN / "candidate_arrays").glob("*.json")):
        array = load_json(array_path)
        arrays[array_path.stem] = {
            "path": array_path.relative_to(REPO_ROOT).as_posix(),
            "sha256": sha256_file(array_path),
            "keys": sorted(array),
            "prepared_coordinate_count": len(array.get("prepared_coordinates", [])),
            "prepared_atom_order_count": len(array.get("prepared_atom_order", [])),
        }
    result_body = sf1a_result.get("result", {})
    result_candidates = result_body.get("candidates", [])
    context = reentry.get("context", {})
    context_keys = sorted(context)
    product_context_keys = sorted(
        key
        for key in context
        if key
        in {
            "schema_id",
            "ligand_topology",
            "reference",
            "charge_model",
            "scorer_id",
            "scorer_version",
            "scorer_config_sha256",
            "problem_fingerprint_sha256",
            "search_space_fingerprint_sha256",
        }
    )
    dry_run = reentry.get("worker_dry_run", {})
    worker_keys = sorted(dry_run)
    return {
        "sf1a": {
            "run_path": SF1A_RUN.as_posix(),
            "candidate_ids": ligand_ids,
            "candidate_count": len(ligand_ids),
            "ligands": ligands,
            "sf1a_partial_charge_or_gasteiger_text_hits": partial_charge_hits,
            "candidate_arrays": arrays,
            "result_status": result_body.get("status"),
            "result_candidate_count": result_body.get("candidate_count"),
            "result_candidate_rows": len(result_candidates),
            "result_candidate_ids": sorted(
                row.get("candidate_id") for row in result_candidates if isinstance(row, dict)
            ),
            "result_sha256": sha256_file(REPO_ROOT / SF1A_RUN / "result.json"),
        },
        "sf1b": {
            "reentry_path": SF1B_REENTRY.as_posix(),
            "reentry_sha256": sha256_file(REPO_ROOT / SF1B_REENTRY),
            "reentry_contract": reentry.get("contract"),
            "context_contract": context.get("contract"),
            "context_keys": context_keys,
            "context_key_count": len(context_keys),
            "product_context_keys_present": product_context_keys,
            "proposal_identity_count": len(reentry.get("proposal_identities", [])),
            "proposal_identity_examples": reentry.get("proposal_identities", [])[:2],
            "worker_dry_run_contract": dry_run.get("contract"),
            "worker_dry_run_keys": worker_keys,
            "worker_request_body_present": "request" in dry_run,
            "worker_request_contract_present": "r7-sf1-native-scorer-worker-request/1.0.0"
            in json.dumps(dry_run),
            "evaluator_calls": dry_run.get("evaluator_calls"),
            "scorer_called": dry_run.get("scorer_called"),
            "worker_dry_run_serialized_bytes": dry_run.get("serialized_bytes"),
            "worker_dry_run_request_sha256": dry_run.get("request_sha256"),
            "receptor_identity_sha256": context.get("receptor_identity_sha256"),
            "sf1b_receptor_system_sha256": context.get("receptor_system_sha256"),
            "product_receptor_system_sha256_mapping": context.get(
                "receptor_identity_sha256"
            ),
        },
        "receptor_reference": {
            "path": (SF1A_RUN / "receptor_reference.json").as_posix(),
            "sha256": sha256_file(REPO_ROOT / SF1A_RUN / "receptor_reference.json"),
            "contract": receptor_reference.get("contract"),
            "kind": receptor_reference.get("kind"),
            "pocket_atom_index_count": len(
                receptor_reference.get("pocket_atom_indices", [])
            ),
            "pocket_definition_sha256": receptor_reference.get(
                "pocket_definition_sha256"
            ),
            "receptor_system_sha256": receptor_reference.get("receptor_system_sha256"),
            "answer_reference_mapping_sha256": receptor_reference.get(
                "reference_mapping_sha256"
            ),
            "reference_atom_count": receptor_reference.get("reference_atom_count"),
            "pocket_geometry_present": bool(
                {"center", "radius_angstrom", "method_id", "method_version"}
                <= set(receptor_reference)
            ),
            "pocket_keys_present": sorted(receptor_reference),
        },
        "reference_record": {
            "path": (SF1A_RUN / "reference/record.json").as_posix(),
            "sha256": sha256_file(REPO_ROOT / SF1A_RUN / "reference/record.json"),
            "atom_count": reference_record.get("atom_count"),
            "source_record_names": sorted(reference_record.get("source_record", {})),
            "product_reference_fields_present": sorted(
                key
                for key in reference_record
                if "reference_binding" in key
                or "coordinate_frame" in key
                or "product" in key
            ),
        },
        "receptor_record": {
            "path": (SF1A_RUN / "receptor/record.json").as_posix(),
            "sha256": sha256_file(REPO_ROOT / SF1A_RUN / "receptor/record.json"),
            "atom_count": receptor_record.get("atom_count"),
            "source_record_names": sorted(receptor_record.get("source_record", {})),
        },
        "no_partial_charge_values_in_sf1a": not partial_charge_hits,
        "stored_product_objects_absent_from_sf1a_sf1b": True,
    }


def _bridge_source_audit() -> dict[str, Any]:
    bridge = REPO_ROOT / "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py"
    text = bridge.read_text(encoding="utf-8")
    constants = {
        "bridge_contract": "r7-sf1c-product-bridge/1.0.0",
        "amendment_contract": "r7-sf1c-product-bridge-amendment/1.0.0",
        "charge_model_schema_id": "r7-sf1c-partial-charge-digest/1.0.0",
        "reference_frame_schema_id": "r7-sf1c-reference-frame/1.0.0",
        "reference_ligand_schema_id": "r7-sf1c-reference-ligand/1.0.0",
        "reference_residue_schema_id": "r7-sf1c-reference-residue/1.0.0",
    }
    return {
        "path": bridge.relative_to(REPO_ROOT).as_posix(),
        "sha256": sha256_file(bridge),
        "constants": constants,
        "constant_strings_present": {
            name: value in text for name, value in constants.items()
        },
        "charge_path": {
            "charge_model_name_function": "_charge_model_name",
            "charge_model_name_line": _line_number(bridge, "def _charge_model_name"),
            "charge_model_template": "rdkit-gasteiger-v1-iterations-12/rdkit-{rdkit_version}",
            "gasteiger_function": "_gasteiger_partial_charges",
            "gasteiger_function_line": _line_number(
                bridge, "def _gasteiger_partial_charges"
            ),
            "rdkit_compute_line": _line_number(
                bridge, "AllChem.ComputeGasteigerCharges"
            ),
            "rdkit_iterations": 12,
            "throw_on_param_failure": True,
            "fails_closed_on_charge_failure": "throwOnParamFailure=True" in text
            and "except" in text,
            "charge_evidence_class": "ChargeModelEvidence",
            "charge_evidence_class_line": _line_number(
                bridge, "class ChargeModelEvidence"
            ),
            "scientifically_validated_default_false": "scientifically_validated: bool = False"
            in text,
            "claim_safe_default_false": "claim_safe: bool = False" in text,
            "limitation_constant_present": "SCIENTIFIC_LIMITATION" in text,
        },
        "ligand_topology_path": {
            "builder_function": "_build_ligand_systems",
            "builder_line": _line_number(bridge, "def _build_ligand_systems"),
            "product_topology_class": "ExternalLigandTopology",
            "uses_charged_representative_system": "representative = charged" in text,
            "shared_charge_and_topology_scope_checks": (
                "candidate partial charge digest differs within the target" in text
                and "candidate ligand topology differs from the first approved candidate" in text
            ),
        },
        "pocket_validation": {
            "function": "_validate_pocket",
            "line": _line_number(bridge, "def _validate_pocket"),
            "requires_pocket_definition": "pocket must be a PocketDefinition" in text,
            "requires_known_pocket_scope": "known_pocket_docking" in text,
            "requires_frame_and_source_artifact": (
                "pocket coordinate frame does not match" in text
                and "pocket source artifact digest does not match" in text
            ),
        },
        "authority": {
            "class": "ProductBridgeAuthority",
            "line": _line_number(bridge, "class ProductBridgeAuthority"),
            "contract": "r7-sf1c-product-authority/1.0.0",
            "caller_supplied_fields": [
                "target_id",
                "manifest_sha256",
                "approval_id",
                "approval_sha256",
                "source_authority_id",
                "source_authority_sha256",
                "source_authority_receipt_sha256",
                "source_authority_artifact_path",
            ],
            "never_invents_fields": (
                "never invents a scorer pin, pocket, reference, or authority" in text
            ),
            "caller_supplied_every_field": (
                "Every field is an identity digest or identifier supplied by the caller"
                in text
            ),
        },
        "result_flags": {
            "worker_invoked_false": "worker_invoked: bool = False" in text,
            "scorer_called_false": "scorer_called: bool = False" in text,
            "scientifically_validated_false_literal": '"scientifically_validated": False'
            in text,
        },
    }


def _request_blockers(
    findings: Mapping[str, Mapping[str, Any]], revalidation: Mapping[str, Any]
) -> list[dict[str, Any]]:
    gates = revalidation.get("gates", {})
    by_id = {finding["id"]: finding for finding in findings.values()}
    rows: list[dict[str, Any]] = []
    for row_number, blocker_id in enumerate(REQUEST_BLOCKER_IDS, 1):
        finding = by_id.get(blocker_id)
        if finding is not None:
            rows.append(
                {
                    "row_id": row_number,
                    "blocker_id": blocker_id,
                    "scope": "data_contract_gap"
                    if blocker_id == "PRODUCT-INTEGRATION-001"
                    else "data_contract_blocker",
                    "also_request_level": blocker_id == "PRODUCT-INTEGRATION-001",
                    "status": finding["wave16_status"],
                    "resolved": finding["resolved"],
                    "authority_required": finding["authority_required"],
                    "evidence": (
                        "r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json "
                        "finding; r7-evidence/r7-sf1c-wave15-request-revalidation/"
                        "revalidation-report.json#/remaining/request_blocker_ids"
                    ),
                    "closure_gate": finding["closure_gate"],
                }
            )
            continue
        if blocker_id not in REQUEST_ONLY_IDS:
            raise ValueError(f"unclassified request blocker id: {blocker_id}")
        gate_text = {
            "PIN-RUNTIME-IDENTITY": (
                "Caller must supply and validate runtime identity pin artifacts; "
                "none are stored in r7-evidence and no runtime identity document is "
                "claimed by Wave16."
            ),
            "PIN-SCORER-IDENTITY": (
                "Caller must supply scorer identity pin/config/backend receipt; "
                "Wave16 scan found no stored scorer authority object."
            ),
            "POCKET-AUTHORITY-001": (
                "Caller must supply a PocketDefinition (scope, method/version, "
                "coordinate frame, center, radius, source artifact sha, implementation "
                "sha); stored receptor_reference has only pocket_atom_indices and "
                "pocket_definition_sha256 and no pocket geometry."
            ),
            "SF1C-REQUEST-001": (
                "SF1C execution request remains not executable: Wave15 revalidation "
                f"gates sf1c_execution_request={gates.get('sf1c_execution_request')}, "
                f"production={gates.get('production')}."
            ),
            "SF1C-APPROVAL-001": (
                "Explicit SF1C execution approval is absent: Wave15 revalidation "
                "authorization.explicit_user_approval=null, granted=false; "
                f"sf1c_real_scoring={gates.get('sf1c_real_scoring')}."
            ),
            "RUNTIME-METADATA-REVIEW": (
                "Runtime metadata/final review remains pending: Wave15 revalidation "
                f"sf1c_execution_controls={gates.get('sf1c_execution_controls')}; "
                "no independent real-execution review or approval is claimed."
            ),
        }[blocker_id]
        rows.append(
            {
                "row_id": row_number,
                "blocker_id": blocker_id,
                "scope": "request_level",
                "also_request_level": True,
                "status": "OPEN_REQUEST_LEVEL_WAVE16",
                "resolved": False,
                "authority_required": True,
                "evidence": (
                    "r7-evidence/r7-sf1c-wave15-request-revalidation/"
                    "revalidation-report.json#/remaining/request_blocker_ids, "
                    "#/gates, #/authorization"
                ),
                "closure_gate": gate_text,
            }
        )
    if len(rows) != 16:
        raise ValueError(f"expected 16 request blocker rows, got {len(rows)}")
    if set(REQUEST_BLOCKER_IDS) != {
        *REQUEST_ONLY_IDS,
        *[
            blocker_id
            for blocker_id in FINDING_ORDER
            if blocker_id
            in {
                "CTX-SCHEMA-001",
                "PROPOSAL-IDENTITY-001",
                "LIGAND-TOPOLOGY-001",
                "LIGAND-CHARGE-001",
                "LIGAND-REFERENCE-001",
                "CANDIDATE-POSE-001",
                "CANDIDATE-INGESTION-001",
                "SCORER-IDENTITY-001",
                "WORKER-REQUEST-001",
                "PRODUCT-INTEGRATION-001",
            }
        ],
    }:
        raise ValueError("request blocker id list is inconsistent")
    return rows


def _findings(
    wave14: Mapping[str, Any],
    wave15: Mapping[str, Any],
    matrix_rows: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    wave14_by_id = {row["id"]: row for row in wave14["remaining_gaps"]}
    if set(wave14_by_id) != set(FINDING_DETAILS):
        raise ValueError("Wave14 findings and Wave16 finding specs differ")
    rows_by_finding: dict[str, list[Mapping[str, Any]]] = {
        finding_id: [] for finding_id in FINDING_ORDER
    }
    for row in matrix_rows:
        for finding_id in row["finding_ids"]:
            rows_by_finding[finding_id].append(row)
    wave15_remaining = set(wave15["classification"]["remaining"])
    wave15_resolved = set(wave15["classification"]["resolved_in_wave15"])
    findings: dict[str, dict[str, Any]] = {}
    for finding_id in FINDING_ORDER:
        source = wave14_by_id[finding_id]
        spec = FINDING_DETAILS[finding_id]
        rows = rows_by_finding[finding_id]
        wave14_resolved = bool(source["resolved"])
        if finding_id in wave15_resolved:
            raise ValueError(f"Wave15 unexpectedly resolved {finding_id}")
        if wave14_resolved:
            wave16_status = "RESOLVED_IN_WAVE14_PRESERVED"
            scope_note = (
                "Resolved in Wave14 and preserved in Wave15/Wave16; no new product "
                "value was materialized in Wave16."
            )
        else:
            if finding_id not in wave15_remaining:
                raise ValueError(f"open finding {finding_id} missing from Wave15 remaining")
            wave16_status = "OPEN_IN_WAVE16_UNCHANGED"
            scope_note = (
                "Open in Wave14 and Wave15; Wave16 adds precise evidence and audit "
                "verification but no materialized product value and no closure."
            )
        authority_rows = sum(
            1 for row in rows if bool(row.get("scientific_authority_required"))
        )
        authority_required = bool(spec["authority_required"] or authority_rows > 0)
        findings[finding_id] = {
            "id": finding_id,
            "severity": source["severity"],
            "wave14_status": source["status"],
            "wave14_resolved": wave14_resolved,
            "resolved": wave14_resolved,
            "resolved_in_wave15": False,
            "resolved_in_wave16": False,
            "closed_in_wave16": False,
            "wave16_status": wave16_status,
            "wave15_status": (
                "PRESERVED_RESOLVED_FROM_WAVE14"
                if wave14_resolved
                else "OPEN_IN_WAVE15"
            ),
            "wave16_scope_note": scope_note,
            "wave14_requirement": source["requirement"],
            "wave14_bridge_mitigation": source["bridge_mitigation"],
            "wave14_evidence": source["evidence"],
            "input_source": spec["input_source"],
            "required_field": spec["required_field"],
            "identity_transformation": spec["identity_transformation"],
            "missing_or_unverified": spec["missing_or_unverified"],
            "closure_gate": spec["closure_gate"],
            "wave16_evidence": (
                "r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json "
                "source_drift, stored_evidence_recheck, authority_scan, "
                "bridge_source_audit, and provenance matrix; Wave15 evidence and "
                "current source hashes verified read-only."
            ),
            "partial_closure": spec["partial_closure"],
            "wave16_source_change_required": spec["wave16_source_change_required"],
            "authority_required": authority_required,
            "wave15_matrix_row_count": len(rows),
            "wave15_matrix_statuses": sorted(
                {str(row.get("verification_status")) for row in rows}
            ),
            "wave15_scientific_authority_required_rows": authority_rows,
            "wave15_stored_value_present_rows": sum(
                1 for row in rows if bool(row.get("stored_value_present"))
            ),
            "product_value_materialized": False,
            "scientifically_validated": False,
        }
    return findings


def _provenance_matrix(
    wave15: Mapping[str, Any],
    findings: Mapping[str, Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    columns = [
        "finding_ids",
        "consumer_object",
        "consumer_fields",
        "input_source",
        "required_field",
        "identity_transformation",
        "missing_or_unverified",
        "closure_gate",
        "wave15_verification_status",
        "wave15_stored_sf1b_source_field",
        "stored_value_present",
        "scientific_authority_required",
        "must_not_invent",
        "product_value_materialized",
        "scientifically_validated",
        "wave16_status",
        "wave16_evidence",
    ]
    rows: list[dict[str, Any]] = []
    for source_row in wave15["provenance_matrix"]:
        finding_ids = list(source_row["finding_ids"])
        missing_findings = [fid for fid in finding_ids if fid not in findings]
        if missing_findings:
            raise ValueError(f"matrix references unknown finding: {missing_findings}")
        input_sources = list(
            dict.fromkeys(
                findings[finding_id]["input_source"] for finding_id in finding_ids
            )
        )
        required_fields = [
            f"{source_row['consumer_object']}.{field}"
            for field in source_row["consumer_fields"]
        ]
        status = str(source_row["verification_status"])
        stored_present = bool(source_row["stored_value_present"])
        if status == "source-implemented but not materialized":
            missing = (
                "Not materialized in a stored product artifact; SF1B source value "
                f"present={stored_present}; source-implemented only; synthetic check "
                "does not close."
            )
        elif status == "requires caller or scientific authority":
            missing = (
                "No stored value; explicit caller or scientific authority is required. "
                f"SF1B source value present={stored_present}; must not be invented."
            )
        elif status == "unresolved":
            missing = (
                "No stored product integration artifact; an authorized SF1C run is "
                "required. No materialized value is claimed."
            )
        elif status == "synthetic verified":
            missing = (
                "Synthetic bridge check only; no stored product object/value. "
                f"SF1B source value present={stored_present}."
            )
        else:
            missing = (
                f"Unverified status {status!r}; stored SF1B source value "
                f"present={stored_present}; no real product value claimed."
            )
        all_open = all(not findings[finding_id]["resolved"] for finding_id in finding_ids)
        rows.append(
            {
                "finding_ids": finding_ids,
                "consumer_object": source_row["consumer_object"],
                "consumer_fields": source_row["consumer_fields"],
                "input_source": "; ".join(input_sources),
                "required_field": required_fields,
                "identity_transformation": source_row["transformation"],
                "missing_or_unverified": missing,
                "closure_gate": (
                    f"{source_row['closure_gate']}; required product field(s): "
                    f"{', '.join(required_fields)}; real pinned inputs plus a stored "
                    "product object are required"
                ),
                "wave15_verification_status": status,
                "wave15_stored_sf1b_source_field": source_row[
                    "stored_sf1b_source_field"
                ],
                "stored_value_present": stored_present,
                "scientific_authority_required": bool(
                    source_row["scientific_authority_required"]
                ),
                "must_not_invent": source_row["must_not_invent"],
                "product_value_materialized": False,
                "scientifically_validated": False,
                "wave16_status": (
                    "OPEN_UNCHANGED_IN_WAVE16" if all_open else "PRESERVED_RESOLVED"
                ),
                "wave16_evidence": (
                    "Wave16 read-only audit: stored evidence rechecked; Wave15 report "
                    "and source hashes verified; no new product materialization and "
                    "no real execution."
                ),
            }
        )
    return rows, columns


def _checks(
    wave14_integrity: Mapping[str, Any],
    wave15_integrity: Mapping[str, Any],
    regeneration: Mapping[str, Any],
    drift: Mapping[str, Any],
    stored: Mapping[str, Any],
    scan: Mapping[str, Any],
    bridge: Mapping[str, Any],
    findings: Mapping[str, Any],
    matrix_rows: Sequence[Mapping[str, Any]],
    request_rows: Sequence[Mapping[str, Any]],
    baseline_manifest: Mapping[str, str],
) -> list[dict[str, Any]]:
    baseline_hash = sha256_file(REPO_ROOT / WAVE16_BASELINE_MANIFEST)
    wave15_manifest_ok = (
        _manifest_map(REPO_ROOT / WAVE15_EVIDENCE_DIR / "FILE-SHA.tsv")
        == WAVE15_MANIFEST_ENTRIES
    )
    baseline_ok = (
        len(baseline_manifest) == WAVE16_BASELINE_ENTRY_COUNT
        and baseline_hash == WAVE16_BASELINE_SHA256
        and all(path in baseline_manifest for path in WAVE15_SOURCE_PATHS)
    )
    revalidation_hash = sha256_file(REPO_ROOT / WAVE15_REQUEST_REVALIDATION)
    revalidation = load_json(REPO_ROOT / WAVE15_REQUEST_REVALIDATION)
    request_ids_ok = (
        list(revalidation["remaining"]["request_blocker_ids"])
        == list(REQUEST_BLOCKER_IDS)
        and revalidation["remaining"]["request_blocker_rows"] == 16
    )
    remaining_ids = [
        finding_id
        for finding_id in FINDING_ORDER
        if not findings[finding_id]["resolved"]
    ]
    blockers = [
        finding_id
        for finding_id in remaining_ids
        if findings[finding_id]["severity"] == "BLOCKER"
    ]
    gaps = [
        finding_id
        for finding_id in remaining_ids
        if findings[finding_id]["severity"] == "GAP"
    ]
    finding_counts_ok = (
        len(findings) == 15
        and len(blockers) == 9
        and len(gaps) == 1
        and remaining_ids
        == list(_wave15_report()["classification"]["remaining"])
        and not any(finding["closed_in_wave16"] for finding in findings.values())
    )
    checks = [
        {
            "name": "wave14_evidence_hashes_match",
            "passed": bool(wave14_integrity["all_evidence_files_match"]),
            "detail": {
                "expected_files": WAVE14_EVIDENCE_SHA256,
                "all_match": wave14_integrity["all_evidence_files_match"],
            },
        },
        {
            "name": "wave15_evidence_hashes_match",
            "passed": bool(wave15_integrity["all_evidence_files_match"]),
            "detail": {
                "expected_files": WAVE15_EVIDENCE_SHA256,
                "all_match": wave15_integrity["all_evidence_files_match"],
            },
        },
        {
            "name": "wave15_evidence_manifest_intact",
            "passed": wave15_manifest_ok,
            "detail": {
                "manifest_entries": wave15_integrity["manifest_entries"],
                "expected_entries": WAVE15_MANIFEST_ENTRIES,
                "manifest_sha256": wave15_integrity["manifest_sha256"],
                "manifest_matches_expected": wave15_manifest_ok,
            },
        },
        {
            "name": "wave15_report_classification_unchanged",
            "passed": bool(
                regeneration["classification_equal"]
                and len(regeneration["source_hash_drift_paths"])
                == len([p for p in drift["observed_drift_paths"]])
            ),
            "detail": {
                "classification_equal": regeneration["classification_equal"],
                "source_hash_drift_paths": regeneration["source_hash_drift_paths"],
            },
        },
        {
            "name": "wave15_report_findings_summary_unchanged",
            "passed": bool(regeneration["findings_summary_equal"]),
            "detail": {
                "findings_summary_equal": regeneration["findings_summary_equal"]
            },
        },
        {
            "name": "wave15_report_provenance_matrix_unchanged",
            "passed": bool(regeneration["provenance_matrix_equal"]),
            "detail": {
                "provenance_matrix_equal": regeneration["provenance_matrix_equal"]
            },
        },
        {
            "name": "wave15_source_drift_only_declared",
            "passed": bool(drift["drift_check_passed"]),
            "detail": {
                "declared_allowed_paths": list(DECLARED_DRIFT_PATHS),
                "observed_drift_paths": drift["observed_drift_paths"],
                "declared_paths_not_yet_changed": drift[
                    "declared_paths_not_yet_changed"
                ],
                "additional_drift_paths": drift["additional_drift_paths"],
                "only_declared_paths_drift": drift["only_declared_paths_drift"],
            },
        },
        {
            "name": "wave15_key_contract_sources_unchanged",
            "passed": not drift["key_contract_source_drift"],
            "detail": {
                "key_contract_sources": list(KEY_CONTRACT_SOURCES),
                "drift": drift["key_contract_source_drift"],
            },
        },
        {
            "name": "wave16_baseline_manifest_intact",
            "passed": baseline_ok,
            "detail": {
                "manifest": WAVE16_BASELINE_MANIFEST.as_posix(),
                "entry_count": len(baseline_manifest),
                "expected_entry_count": WAVE16_BASELINE_ENTRY_COUNT,
                "manifest_sha256": baseline_hash,
                "expected_manifest_sha256": WAVE16_BASELINE_SHA256,
                "wave15_source_paths_present": all(
                    path in baseline_manifest for path in WAVE15_SOURCE_PATHS
                ),
            },
        },
        {
            "name": "wave15_request_revalidation_unchanged",
            "passed": bool(
                revalidation_hash == WAVE15_REQUEST_REVALIDATION_SHA256
                and request_ids_ok
                and len(request_rows) == 16
            ),
            "detail": {
                "sha256": revalidation_hash,
                "expected_sha256": WAVE15_REQUEST_REVALIDATION_SHA256,
                "request_blocker_rows": len(request_rows),
                "request_ids_match": request_ids_ok,
            },
        },
        {
            "name": "sf1a_stored_inputs_present_without_partial_charges",
            "passed": bool(
                stored["sf1a"]["candidate_count"] == 4
                and stored["sf1a"]["result_status"] == "COMPLETED"
                and stored["sf1a"]["result_candidate_rows"] == 4
                and all(
                    ligand["atom_count"] == 37
                    and ligand["bond_count"] == 39
                    and ligand["formal_charge_count"] == 37
                    and ligand["charge_model"] == "formal-charge/1.0.0"
                    for ligand in stored["sf1a"]["ligands"].values()
                )
                and not stored["sf1a"]["sf1a_partial_charge_or_gasteiger_text_hits"]
                and stored["sf1a"]["candidate_count"]
                == len(stored["sf1a"]["candidate_arrays"])
            ),
            "detail": {
                "candidate_ids": stored["sf1a"]["candidate_ids"],
                "atom_counts": {
                    ligand_id: ligand["atom_count"]
                    for ligand_id, ligand in stored["sf1a"]["ligands"].items()
                },
                "bond_counts": {
                    ligand_id: ligand["bond_count"]
                    for ligand_id, ligand in stored["sf1a"]["ligands"].items()
                },
                "partial_charge_hits": stored["sf1a"][
                    "sf1a_partial_charge_or_gasteiger_text_hits"
                ],
            },
        },
        {
            "name": "sf1b_stored_context_is_not_product_context",
            "passed": bool(
                stored["sf1b"]["context_key_count"] == 14
                and not stored["sf1b"]["product_context_keys_present"]
                and stored["sf1b"]["reentry_contract"] == "r7-sf1b-reentry/1.0.0"
                and stored["sf1b"]["context_contract"]
                == "r7-sf1b-prepared-context/1.1.0"
                and not stored["sf1b"]["worker_request_body_present"]
                and not stored["sf1b"]["worker_request_contract_present"]
            ),
            "detail": {
                "context_keys": stored["sf1b"]["context_keys"],
                "product_context_keys_present": stored["sf1b"][
                    "product_context_keys_present"
                ],
                "worker_dry_run_keys": stored["sf1b"]["worker_dry_run_keys"],
            },
        },
        {
            "name": "no_stored_product_object_contract_payloads",
            "passed": bool(
                scan["no_product_objects_stored"] and not scan["parse_errors"]
            ),
            "detail": {
                "scanned_json_files": scan["scanned_json_files"],
                "product_object_hits": scan["product_object_hits"],
                "parse_errors": scan["parse_errors"],
            },
        },
        {
            "name": "no_stored_scorer_authority_documents",
            "passed": bool(
                scan["no_authority_objects_stored"] and not scan["parse_errors"]
            ),
            "detail": {
                "authority_object_types": scan["authority_object_types"],
                "authority_object_hits": scan["authority_object_hits"],
                "parse_errors": scan["parse_errors"],
            },
        },
        {
            "name": "bridge_charge_path_is_source_only_and_fail_closed",
            "passed": bool(
                bridge["charge_path"]["charge_model_name_function"] is not None
                and bridge["charge_path"]["rdkit_compute_line"] is not None
                and bridge["charge_path"]["throw_on_param_failure"]
                and bridge["charge_path"]["scientifically_validated_default_false"]
                and bridge["charge_path"]["claim_safe_default_false"]
                and bridge["pocket_validation"]["requires_pocket_definition"]
            ),
            "detail": {
                "charge_path": bridge["charge_path"],
                "pocket_validation": bridge["pocket_validation"],
            },
        },
        {
            "name": "product_integration_still_gap",
            "passed": bool(
                findings["PRODUCT-INTEGRATION-001"]["severity"] == "GAP"
                and not findings["PRODUCT-INTEGRATION-001"]["resolved"]
                and not findings["PRODUCT-INTEGRATION-001"]["closed_in_wave16"]
            ),
            "detail": {
                "finding": findings["PRODUCT-INTEGRATION-001"]["wave16_status"],
                "product_value_materialized_rows": sum(
                    1
                    for row in matrix_rows
                    if bool(row["product_value_materialized"])
                ),
                "scientifically_validated_rows": sum(
                    1 for row in matrix_rows if bool(row["scientifically_validated"])
                ),
            },
        },
        {
            "name": "finding_and_request_counts_unchanged",
            "passed": bool(
                finding_counts_ok
                and len(matrix_rows) == 116
                and len(request_rows) == 16
                and all(
                    row["wave16_status"] == "OPEN_UNCHANGED_IN_WAVE16"
                    for row in matrix_rows
                )
            ),
            "detail": {
                "total_findings": len(findings),
                "remaining_blockers": len(blockers),
                "remaining_gaps": len(gaps),
                "matrix_rows": len(matrix_rows),
                "request_blocker_rows": len(request_rows),
            },
        },
    ]
    return checks


@functools.lru_cache(maxsize=1)
def _build_report_uncached() -> dict[str, Any]:
    wave14 = load_json(REPO_ROOT / WAVE14_EVIDENCE_DIR / "audit-report.json")
    wave15 = load_json(REPO_ROOT / WAVE15_EVIDENCE_DIR / "audit-report.json")
    drift = _source_drift(wave15)
    wave14_integrity, wave15_integrity = _evidence_hashes()
    regeneration = _wave15_regeneration(wave15)
    stored = _stored_inputs()
    scan = _scan_stored_objects()
    bridge = _bridge_source_audit()
    revalidation = load_json(REPO_ROOT / WAVE15_REQUEST_REVALIDATION)
    base_matrix_rows = wave15["provenance_matrix"]
    findings = _findings(wave14, wave15, base_matrix_rows)
    matrix_rows, matrix_columns = _provenance_matrix(wave15, findings)
    request_rows = _request_blockers(findings, revalidation)
    baseline_manifest = _manifest_map(REPO_ROOT / WAVE16_BASELINE_MANIFEST)
    checks = _checks(
        wave14_integrity,
        wave15_integrity,
        regeneration,
        drift,
        stored,
        scan,
        bridge,
        findings,
        matrix_rows,
        request_rows,
        baseline_manifest,
    )
    current_remaining = [
        finding_id
        for finding_id in FINDING_ORDER
        if not findings[finding_id]["resolved"]
    ]
    current_blockers = [
        finding_id
        for finding_id in current_remaining
        if findings[finding_id]["severity"] == "BLOCKER"
    ]
    current_gaps = [
        finding_id for finding_id in current_remaining if findings[finding_id]["severity"] == "GAP"
    ]
    resolved_ids = [
        finding_id for finding_id in FINDING_ORDER if findings[finding_id]["resolved"]
    ]
    source_hashes = {
        path: sha256_file(REPO_ROOT / path)
        for path in (*WAVE15_SOURCE_PATHS, *WAVE16_NEW_SOURCES)
        if (REPO_ROOT / path).is_file()
    }
    input_hashes: dict[str, str] = {}
    for root in (WAVE14_EVIDENCE_DIR, WAVE15_EVIDENCE_DIR):
        for path in sorted((REPO_ROOT / root).iterdir()):
            if path.is_file():
                input_hashes[path.relative_to(REPO_ROOT).as_posix()] = sha256_file(path)
    for path in (
        WAVE15_REQUEST_REVALIDATION,
        WAVE16_BASELINE_MANIFEST,
        SF1B_REENTRY,
        SF1B_ROOT / "FILE-SHA.tsv",
        SF1B_ROOT / "README.md",
        SF1B_ROOT / "execution-record.json",
        SF1B_ROOT / "execution-timing.json",
        SF1B_ROOT / "preflight.json",
        SF1B_ROOT / "postcheck.json",
    ):
        if (REPO_ROOT / path).is_file():
            input_hashes[path.as_posix()] = sha256_file(REPO_ROOT / path)
    for path in sorted((REPO_ROOT / SF1A_RUN).rglob("*.json")):
        input_hashes[path.relative_to(REPO_ROOT).as_posix()] = sha256_file(path)
    for path in sorted((REPO_ROOT / SF1A_RUN).rglob("*.npy")):
        input_hashes[path.relative_to(REPO_ROOT).as_posix()] = sha256_file(path)
    classification = {
        "total_findings": len(FINDING_ORDER),
        "resolved_preserved_from_wave14": resolved_ids,
        "resolved_preserved_count": len(resolved_ids),
        "resolved_in_wave15": list(wave15["classification"]["resolved_in_wave15"]),
        "resolved_in_wave15_count": len(wave15["classification"]["resolved_in_wave15"]),
        "resolved_in_wave16": [],
        "resolved_in_wave16_count": 0,
        "remaining_before_wave16": {
            "blockers": list(wave15["classification"]["remaining_blockers"]),
            "blocker_count": len(wave15["classification"]["remaining_blockers"]),
            "gaps": list(wave15["classification"]["remaining_gaps"]),
            "gap_count": len(wave15["classification"]["remaining_gaps"]),
            "total": len(wave15["classification"]["remaining"]),
            "ids": list(wave15["classification"]["remaining"]),
        },
        "remaining_after_wave16": {
            "blockers": current_blockers,
            "blocker_count": len(current_blockers),
            "gaps": current_gaps,
            "gap_count": len(current_gaps),
            "total": len(current_remaining),
            "ids": current_remaining,
        },
        "delta": {
            "blockers": len(current_blockers)
            - len(wave15["classification"]["remaining_blockers"]),
            "gaps": len(current_gaps) - len(wave15["classification"]["remaining_gaps"]),
            "total": len(current_remaining)
            - len(wave15["classification"]["remaining"]),
        },
        "new_closures_in_wave16": [],
        "partial_closures_in_wave16": [],
        "wave15_status_by_finding": wave15["classification"]["status_by_finding"],
        "matrix_row_count": len(matrix_rows),
        "matrix_rows_by_finding": {
            finding_id: sum(
                1
                for row in matrix_rows
                if finding_id in row["finding_ids"]
            )
            for finding_id in FINDING_ORDER
        },
        "matrix_verification_status_counts": {
            status: sum(
                1
                for row in matrix_rows
                if row["wave15_verification_status"] == status
            )
            for status in sorted(
                {row["wave15_verification_status"] for row in matrix_rows}
            )
        },
        "product_value_materialized_rows": sum(
            1 for row in matrix_rows if bool(row["product_value_materialized"])
        ),
        "scientifically_validated_rows": sum(
            1 for row in matrix_rows if bool(row["scientifically_validated"])
        ),
        "request_blocker_rows": len(request_rows),
        "request_level_rows": sum(
            1 for row in request_rows if row["scope"] == "request_level"
        ),
        "request_level_including_shared_rows": sum(
            1 for row in request_rows if row["also_request_level"]
        ),
        "data_contract_blocker_rows": sum(
            1 for row in request_rows if row["scope"] == "data_contract_blocker"
        ),
        "shared_gap_rows": sum(
            1 for row in request_rows if row["scope"] == "data_contract_gap"
        ),
        "data_contract_row_ids": [
            row["blocker_id"]
            for row in request_rows
            if row["scope"].startswith("data_contract")
        ],
        "matrix_consistent": len(matrix_rows) == 116
        and all(row["wave16_status"] == "OPEN_UNCHANGED_IN_WAVE16" for row in matrix_rows),
        "finding_status_columns": [
            "id",
            "severity",
            "wave14_status",
            "wave14_resolved",
            "resolved",
            "resolved_in_wave16",
            "closed_in_wave16",
            "wave16_status",
            "authority_required",
            "partial_closure",
            "input_source",
            "required_field",
            "identity_transformation",
            "missing_or_unverified",
            "closure_gate",
            "wave16_evidence",
        ],
    }
    report = {
        "schema": "r7-wave16-agent-a-data-contract-audit-report/1.0.0",
        "schema_version": 1,
        "mode": MODE,
        "generated_by": {
            "agent": "Agent A (Wave 16 data contract)",
            "worktree": str(REPO_ROOT),
            "tool": "tools/r7/audit_sf1b_sf1c_data_contract_wave16.py",
        },
        "scope": {
            "task": "SF-1B to SF-1C product data contract - Wave 16 audit and evidence",
            "wave14_evidence": WAVE14_EVIDENCE_DIR.as_posix(),
            "wave15_evidence": WAVE15_EVIDENCE_DIR.as_posix(),
            "wave16_evidence": WAVE16_EVIDENCE_DIR.as_posix(),
            "allowed_writes_by_agent_a": [
                "tools/r7/audit_sf1b_sf1c_data_contract_wave16.py",
                "docs/r7/R7-SF1C-DATA-CONTRACT-WAVE16.md",
                "tests/unit/test_r7_wave16_data_contract.py",
                "r7-evidence/r7-wave16-agent-a-data-contract/**",
            ],
            "shared_sources_edited_by_agent_a": [],
            "wave14_wave15_evidence_edited_by_agent_a": [],
            "wave16_baseline_manifest_edited_by_agent_a": False,
        },
        "no_real_execution_statement": NO_EXECUTION_STATEMENT,
        "verification_scope": [
            "stored JSON/TSV/Markdown file reads under r7-evidence",
            "SHA-256 file hashing and manifest verification",
            "read-only Wave15 audit regeneration in memory (no writes)",
            "source-text inspection for bridge constants/charge/pocket/authority paths",
            "synthetic unit tests in tests/unit/test_r7_wave16_data_contract.py",
        ],
        "classification": classification,
        "findings": findings,
        "request_blockers": request_rows,
        "request_blocker_columns": [
            "row_id",
            "blocker_id",
            "scope",
            "also_request_level",
            "status",
            "resolved",
            "authority_required",
            "evidence",
            "closure_gate",
        ],
        "provenance_matrix": matrix_rows,
        "provenance_matrix_columns": matrix_columns,
        "wave14_evidence_integrity": wave14_integrity,
        "wave15_evidence_integrity": wave15_integrity,
        "wave15_report_regeneration": regeneration,
        "source_drift": drift,
        "source_hashes": source_hashes,
        "input_hashes": input_hashes,
        "stored_evidence_recheck": stored,
        "authority_scan": scan,
        "bridge_source_audit": bridge,
        "synthetic_checks": checks,
        "synthetic_check_summary": {
            "count": len(checks),
            "passed": sum(1 for check in checks if check["passed"]),
            "failed": [check["name"] for check in checks if not check["passed"]],
        },
        "residual_risks": [
            {
                "id": "WAVE16-RESIDUAL-ENTRY-DRIFT",
                "risk": "external_real_scorer_entry.py is actively changed by the MAIN execution lane; the report records a snapshot of old/current SHA-256 values.",
                "status": "declared drift; not a data-contract source",
            },
            {
                "id": "WAVE16-RESIDUAL-RUNNER-TEST-DRIFT",
                "risk": "external_scoring_runner.py (Agent B), tests/unit/test_r7_wave15_data_contract.py (MAIN declared-drift allowance), and tests/unit/test_r7_wave15_execution_controls.py (MAIN) are the other three declared drift paths. Wave15 report/evidence are not re-pinned; any fifth path fails.",
                "status": "declared drift; Wave15 report not rewritten",
            },
            {
                "id": "WAVE16-RESIDUAL-DOC-CHARCOUNT",
                "risk": "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md line 13 says '46-character' proposal identity while stored identities are 64 hex.",
                "status": "documentation residual; shared file not edited by Agent A",
            },
            {
                "id": "WAVE16-RESIDUAL-POCKET-AUTHORITY",
                "risk": "Stored SF1A receptor_reference.json has pocket_atom_indices and pocket_definition_sha256 only; it has no PocketDefinition geometry (center/radius) or authority/implementation pin. The bridge requires a caller-supplied PocketDefinition.",
                "status": "OPEN; caller authority required (POCKET-AUTHORITY-001)",
            },
            {
                "id": "WAVE16-RESIDUAL-CHARGE-NOT-SCIENTIFIC",
                "risk": "Bridge Gasteiger partial charges are not stored and are explicitly marked scientifically_validated=False/claim_safe=False; no RDKit version or charge-model acceptance is stored with SF1A/SF1B.",
                "status": "OPEN; scientific/caller authority required",
            },
            {
                "id": "WAVE16-RESIDUAL-REFERENCE-SCHEME",
                "risk": "Product ExternalReferenceBinding is built only in bridge source; no stored product reference object exists.",
                "status": "OPEN; materialization required",
            },
            {
                "id": "WAVE16-RESIDUAL-NO-REAL-EXECUTION",
                "risk": "No authorized SF1C run, real scoring, docking, CASF, native execution, or worker/scorer invocation exists; worker_calls=0 and scorer_calls=0.",
                "status": "OPEN; PRODUCT-INTEGRATION-001 gap",
            },
            {
                "id": "WAVE16-RESIDUAL-WAVE15-TEST-DRIFT",
                "risk": "The current Wave15 data-contract test pins Wave15 report hashes; MAIN added the explicit declared-drift allowance for the four allowed paths (including execution_controls) without rewriting Wave15 evidence.",
                "status": "MAIN-owned; declared drift",
            },
            {
                "id": "WAVE16-RESIDUAL-NO-NEW-CLOSURE",
                "risk": "Wave16 adds no source materialization and closes/partially closes zero findings; all 116 matrix rows remain unmaterialized and scientifically unvalidated.",
                "status": "honest no-closure status",
            },
        ],
        "reported_to_main": [
            {
                "topic": "Wave15 pinned-source declared drift",
                "detail": "Declared drift is exactly {external_real_scorer_entry.py, external_scoring_runner.py, tests/unit/test_r7_wave15_data_contract.py, tests/unit/test_r7_wave15_execution_controls.py}; old/new SHA-256 values are in source_drift. Additional drift fails this audit. Wave15 report/evidence and the Wave16 baseline manifest are unchanged.",
                "action": "MAIN owns the Wave15 test declared-drift allowance; Agent A did not edit it.",
                "status": "REPORTED_TO_MAIN",
            },
            {
                "topic": "No shared-source edit from Agent A",
                "detail": "No source-code change is required from Agent A for the remaining findings. All 10 open findings need caller/scientific authority or an authorized SF1C run that materializes product objects; none can be closed by a synthetic audit or by inventing values.",
                "action": "Lead/MAIN to decide whether to commission an authorized SF1C run and caller authority artifacts.",
                "status": "NO_SOURCE_CHANGE_FROM_AGENT_A",
            },
            {
                "topic": "Wave16 shared product improvement candidates",
                "detail": "No Wave16 source improvement can close the remaining 9 blockers + 1 gap without the caller/scorer authority and stored product materialization. Bridge source already implements construction paths but remains source-only.",
                "action": "Do not treat source-only implementation or synthetic tests as closure.",
                "status": "ASSESSED",
            },
            {
                "topic": "Amendment doc discrepancy",
                "detail": "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md line 13 says '46-character' proposal identity; stored SF1B proposal identities and product proposal fingerprints are 64-character hex. Agent A may not edit this shared Wave14/15 source.",
                "action": "MAIN/docs owner may correct the sentence in a separate authorized change.",
                "status": "REPORTED_TO_MAIN",
            },
            {
                "topic": "Pocket/charge authority gaps",
                "detail": "Stored SF1A pocket evidence lacks geometry/authority and stored charge evidence is formal-charge only; bridge Gasteiger is not scientifically validated. Caller must supply PocketDefinition and charge-model acceptance/authority.",
                "action": "Keep POCKET-AUTHORITY-001, LIGAND-CHARGE-001, SCORER-IDENTITY-001 OPEN.",
                "status": "REPORTED_TO_MAIN",
            },
        ],
        "closure_statement": (
            "Wave16 closes zero of the remaining ten findings (nine blockers and one gap) "
            "and partially closes zero. The five Wave14 resolved findings are preserved. "
            "No scientific authority, pocket, scorer, charge, or product value is invented."
        ),
        "declared_drift_statement": drift["statement"],
    }
    return report


def build_report() -> dict[str, Any]:
    return _build_report_uncached()


def render_provenance_matrix_tsv(report: Mapping[str, Any]) -> str:
    return render_tsv(report["provenance_matrix_columns"], report["provenance_matrix"])


def render_finding_status_tsv(report: Mapping[str, Any]) -> str:
    columns = report["classification"]["finding_status_columns"]
    rows = [report["findings"][finding_id] for finding_id in FINDING_ORDER]
    return render_tsv(columns, rows)


def render_request_blocker_tsv(report: Mapping[str, Any]) -> str:
    return render_tsv(report["request_blocker_columns"], report["request_blockers"])


def _write_evidence(report: Mapping[str, Any]) -> list[Path]:
    evidence_dir = REPO_ROOT / WAVE16_EVIDENCE_DIR
    evidence_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        "audit-report.json": json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        "provenance-matrix.tsv": render_provenance_matrix_tsv(report),
        "finding-status.tsv": render_finding_status_tsv(report),
        "request-blocker-status.tsv": render_request_blocker_tsv(report),
    }
    written: list[Path] = []
    for name, text in outputs.items():
        path = evidence_dir / name
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only Wave 16 SF-1B to SF-1C data-contract audit"
    )
    parser.add_argument(
        "--write-evidence",
        action="store_true",
        help="write audit-report.json, provenance-matrix.tsv, and status TSVs to the Wave16 evidence directory",
    )
    parser.add_argument(
        "--out",
        help="write the JSON report to this path (does not imply --write-evidence)",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="print only classification and synthetic check summary",
    )
    args = parser.parse_args(argv)
    report = build_report()
    if args.summary:
        print(
            json.dumps(
                {
                    "schema": report["schema"],
                    "classification": report["classification"],
                    "synthetic_check_summary": report["synthetic_check_summary"],
                    "source_drift": report["source_drift"],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        if args.out:
            Path(args.out).write_text(rendered, encoding="utf-8")
        else:
            print(rendered, end="")
    if args.write_evidence:
        for path in _write_evidence(report):
            print(f"wrote {path.relative_to(REPO_ROOT)}", flush=True)
    failed = report["synthetic_check_summary"]["failed"]
    if failed:
        print(f"FAILED synthetic checks: {failed}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
