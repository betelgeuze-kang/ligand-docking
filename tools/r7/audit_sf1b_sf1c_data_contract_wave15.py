#!/usr/bin/env python3
"""Wave 15 Agent A: conservative SF-1B -> SF-1C data-contract audit.

Read-only with respect to product/scoring state.  This tool only reads source,
the Wave 14 audit report, and stored SF-1A/SF-1B evidence, and builds a
field-level provenance matrix plus synthetic contract checks.  It never builds
a real product bridge object and never invokes a scorer, worker, docking,
CASF, or molecular calculation.
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import hashlib
import inspect
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.r7 import audit_sf1b_sf1c_data_contract as wave14  # noqa: E402

WAVE14_DIR = ROOT / "r7-evidence/r7-wave14-agent-a-data-contract"
WAVE14_REPORT = WAVE14_DIR / "audit-report.json"
WAVE14_README = WAVE14_DIR / "README.md"
WAVE14_MANIFEST = WAVE14_DIR / "FILE-SHA.tsv"

# These are the exact SHA-256 values observed for the immutable Wave 14
# evidence at the start of Wave 15.  They are evidence pins, not a rewrite.
WAVE14_EVIDENCE_SHA256 = {
    "README.md": "f16886db996b386063e971dc64b44d10eca676fddf3ce7d2ca0ce16134d5689e",
    "audit-report.json": "50c8043bf8f7fb1a1274c5092e2f7e0d9da5d4d8dc529d724a33f41702209f9d",
    "FILE-SHA.tsv": "8807dcb2ed809e50b4dfb270be330073b926c95a57248f26c2b51dc4014cadbc",
}

REENTRY = ROOT / "r7-evidence/r7-sf1b-1gpk-001/reentry.json"

BRIDGE = "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py"
CONTEXT = "betelgeuze_engine_v2/docking/external_scoring_context.py"
POSE = "betelgeuze_engine_v2/docking/external_pose_adapter.py"
INPUTS = "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py"
WORKER = "betelgeuze_engine_v2/docking/external_real_scorer_worker.py"
CONNECTOR = "betelgeuze_engine_v2/docking/external_scorer_connector.py"
PROPOSALS = "betelgeuze_engine_v2/docking/proposals.py"
SF1B_CONTEXT = "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py"
SF1B_RUN = "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py"
AMENDMENT = "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md"
BRIDGE_TEST = "tests/unit/test_r7_sf1b_sf1c_product_bridge.py"
ENTRY = "betelgeuze_engine_v2/docking/external_real_scorer_entry.py"
RUNNER = "betelgeuze_engine_v2/docking/external_scoring_runner.py"
SCORER_ADAPTER = "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py"
WAVE15_EXECUTION_TEST = "tests/unit/test_r7_wave15_execution_controls.py"
WAVE15_QA_TEST = "tests/unit/test_r7_wave15_independent_qa.py"
WAVE15_DATA_CONTRACT_TEST = "tests/unit/test_r7_wave15_data_contract.py"

# Data-contract sources whose semantic content is the basis of this matrix.
# If one of these changes, the matrix must be re-audited rather than carried
# forward silently.  external_real_scorer_entry.py and
# external_scoring_runner.py are execution-control sources edited by another
# Wave 15 lane; they are pinned in source_hashes for drift detection but are
# not field sources for this data-contract matrix.
KEY_CONTRACT_SOURCES = (
    BRIDGE,
    CONTEXT,
    POSE,
    INPUTS,
    WORKER,
    PROPOSALS,
    SF1B_CONTEXT,
    SF1B_RUN,
    AMENDMENT,
)

# Current shared execution-control sources and Wave 15 test files.  Binding
# these hashes makes cross-lane drift visible without promoting them to
# data-contract field sources or re-baselining any historical evidence.
SHARED_EXECUTION_SOURCE_PINS = (ENTRY, RUNNER, SCORER_ADAPTER)
WAVE15_TEST_PINS = (
    WAVE15_EXECUTION_TEST,
    WAVE15_QA_TEST,
    WAVE15_DATA_CONTRACT_TEST,
)

CLASSIFICATION_GAP_FIELDS = (
    "severity",
    "requirement",
    "status",
    "resolved",
)

SYNTH = "synthetic verified"
IMPL = "source-implemented but not materialized"
UNRES = "unresolved"
CALLER = "requires caller or scientific authority"
VALID_STATUSES = (SYNTH, IMPL, UNRES, CALLER)

REMAINING_IDS = (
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
)

EXPECTED_MISSING_CONTEXT_FIELDS = sorted(
    [
        "charge_model",
        "ligand_partial_charges_sha256",
        "ligand_topology",
        "problem_fingerprint_sha256",
        "receptor_atom_count",
        "reference",
        "scorer_config_sha256",
        "scorer_id",
        "scorer_version",
        "search_space_fingerprint_sha256",
    ]
)

EXPECTED_WORKER_REQUEST_KEYS = [
    "contract",
    "target_id",
    "context",
    "context_fingerprint_sha256",
    "scorer_context_fingerprint_sha256",
    "authority_input_receipt_sha256",
    "config_fingerprint_sha256",
    "proposal_fingerprint_sha256",
    "backend_receipt_sha256",
    "scorer_pin",
    "scorer_config",
    "scorer_backend",
    "backend_options",
    "backend_receipt",
    "external_proposal",
    "target",
]

EXPECTED_STORED_DRYRUN_KEYS = [
    "candidate_ids",
    "contract",
    "evaluator_calls",
    "request_sha256",
    "scorer_called",
    "serialized_bytes",
]


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(value: object) -> str:
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _row(
    finding_ids: list[str],
    consumer_object: str,
    consumer_fields: list[str],
    stored_source_field: str,
    transformation: str,
    verification_status: str,
    must_not_invent: list[str],
    evidence: str,
    *,
    stored_value_present: bool,
    scientific_authority_required: bool = False,
    closure_gate: str = "real pinned inputs + stored product object; synthetic checks do not close a finding",
) -> dict[str, Any]:
    if verification_status not in VALID_STATUSES:
        raise ValueError(f"unknown status {verification_status!r}")
    if not must_not_invent:
        raise ValueError("must_not_invent cannot be empty")
    return {
        "finding_ids": list(finding_ids),
        "consumer_object": consumer_object,
        "consumer_fields": list(consumer_fields),
        "stored_sf1b_source_field": stored_source_field,
        "transformation": transformation,
        "verification_status": verification_status,
        "stored_value_present": stored_value_present,
        "product_value_materialized": False,
        "scientifically_validated": False,
        "scientific_authority_required": scientific_authority_required,
        "must_not_invent": list(must_not_invent),
        "closure_gate": closure_gate,
        "evidence": evidence,
    }


def _matrix_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    add = rows.append
    syn = (
        f"synthetic fixture: {BRIDGE_TEST}; Wave 15 scheme checks in this "
        "report; no real product artifact"
    )

    # --- ExternalScoringContext (CTX-SCHEMA-001 + downstream fields) --------
    add(
        _row(
            ["CTX-SCHEMA-001"],
            "ExternalScoringContext",
            ["schema_id"],
            "absent",
            "to_dict() adds the product schema_id constant "
            "'betelgeuze.r7_sf_external_scoring_context/1.0.0'; it is not a "
            "stored SF1B field and is not part of the dataclass fields.",
            SYNTH,
            ["an SF1B contract string presented as the product schema_id"],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CTX-SCHEMA-001"],
            "ExternalScoringContext",
            ["contract"],
            "reentry.context.contract = r7-sf1b-prepared-context/1.1.0",
            "Replace with EXTERNAL_SCORING_CONTEXT_CONTRACT "
            "'r7-sf-external-scoring-context/1.0.0'; never equate the two "
            "contract strings.",
            SYNTH,
            ["claiming the stored SF1B context contract is the product contract"],
            syn,
            stored_value_present=True,
        )
    )
    add(
        _row(
            ["CTX-SCHEMA-001"],
            "ExternalScoringContext",
            ["target_id"],
            "reentry.target_id / context.target_id = 1gpk",
            "Bridge copies target_id from the loaded SF1A run; no new target "
            "identity is synthesized.",
            SYNTH,
            ["a target id not present in the loaded SF1A run"],
            syn,
            stored_value_present=True,
        )
    )
    add(
        _row(
            ["CTX-SCHEMA-001"],
            "ExternalScoringContext",
            ["receptor_system_sha256"],
            "context.receptor_identity_sha256 (SF1A reference); NOT the "
            "same-named context.receptor_system_sha256",
            "Recompute canonical_system_sha256 over the all-atom receptor "
            "system reconstructed by the SF1B bridge; the product digest "
            "scheme is not the stored preparation provenance digest.",
            IMPL,
            [
                "copying context.receptor_system_sha256 as the product digest",
                "inventing a receptor system hash without loaded receptor data",
            ],
            f"source audit {BRIDGE} and {SF1B_CONTEXT}; no real product artifact",
            stored_value_present=True,
        )
    )
    add(
        _row(
            ["CTX-SCHEMA-001"],
            "ExternalScoringContext",
            ["receptor_atom_count"],
            "SF1A/SF1B receptor record atom count = 4162",
            "Bridge reads the loaded receptor record atom count.",
            SYNTH,
            ["an atom count not from the loaded receptor system"],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CTX-SCHEMA-001", "LIGAND-TOPOLOGY-001"],
            "ExternalScoringContext",
            ["ligand_topology"],
            "absent (SF1B has ligand_system_sha256, not a product topology)",
            "Build ExternalLigandTopology from the common prepared ligand "
            "system (elements, bonds, formal charges, canonical system hash).",
            SYNTH,
            [
                "deriving topology bonds/charges from pose coordinates",
                "using an SF1B binding digest as the topology object",
            ],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CTX-SCHEMA-001", "LIGAND-CHARGE-001"],
            "ExternalScoringContext",
            ["ligand_partial_charges_sha256"],
            "absent; SF1A candidate arrays store formal charges only",
            "Run the pinned Gasteiger charge computation in the bridge and "
            "hash the resulting partial charges under the product charge "
            "digest schema; do not substitute formal charges.",
            SYNTH,
            [
                "formal charges as partial charges",
                "zero/default partial charges",
                "an unverified charge model",
            ],
            syn,
            stored_value_present=False,
            scientific_authority_required=True,
        )
    )
    add(
        _row(
            ["CTX-SCHEMA-001", "LIGAND-CHARGE-001"],
            "ExternalScoringContext",
            ["charge_model"],
            "absent (stored SF1A charge model is formal-charge/1.0.0)",
            "Bridge records the actual RDKit Gasteiger model string from the "
            "pinned runtime; product charge model is not the SF1A formal "
            "charge placeholder.",
            CALLER,
            [
                "calling Gasteiger scientifically validated",
                "using formal-charge/1.0.0 as the product charge model",
                "inventing a charge model or RDKit version",
            ],
            f"source audit {BRIDGE}; charge evidence marks scientifically_validated=False",
            stored_value_present=False,
            scientific_authority_required=True,
        )
    )
    add(
        _row(
            ["CTX-SCHEMA-001", "LIGAND-REFERENCE-001"],
            "ExternalScoringContext",
            ["reference"],
            "absent (SF1B stores reference_identity_sha256/reference_sha256 "
            "schemes, not a product ExternalReferenceBinding)",
            "Bridge derives reference ligand/residue digests, mapping and "
            "coordinate frame under the documented product reference scheme.",
            SYNTH,
            [
                "reusing SF1B reference_identity_sha256 or reference_sha256",
                "constructing a reference binding without the SF1A reference",
            ],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CTX-SCHEMA-001"],
            "ExternalScoringContext",
            ["pocket_definition_sha256"],
            "context.pocket_definition_sha256 / SF1A receptor_reference.json "
            "pocket_definition_sha256 = 5c7a5ed3...",
            "Bridge takes the product value from the caller-supplied pocket "
            "fingerprint and checks its source artifact digest against the "
            "loaded receptor record; the stored digest is not a substitute "
            "for the pocket object.",
            CALLER,
            [
                "reconstructing pocket geometry from the stored digest",
                "inventing a pocket fingerprint without the caller pocket",
            ],
            f"source audit {BRIDGE} _validate_pocket; no real pocket supplied",
            stored_value_present=True,
        )
    )
    for field, source in (
        ("scorer_id", "absent"),
        ("scorer_version", "absent"),
        ("scorer_config_sha256", "absent"),
    ):
        add(
            _row(
                ["CTX-SCHEMA-001", "SCORER-IDENTITY-001"],
                "ExternalScoringContext",
                [field],
                source,
                "Bridge copies this value from the caller-supplied scorer "
                "identity pin/config and verifies the pin against the "
                "loaded scorer target; no scorer identity is synthesized.",
                CALLER,
                [
                    "a scorer id/version/config hash not supplied by the caller",
                    "a scorer identity borrowed from SF1A/SF1B or module names",
                ],
                f"source audit {BRIDGE} and {INPUTS}; no real scorer pin",
                stored_value_present=False,
            )
        )
    for field, source in (
        ("problem_fingerprint_sha256", "absent"),
        ("search_space_fingerprint_sha256", "absent"),
    ):
        add(
            _row(
                ["CTX-SCHEMA-001"],
                "ExternalScoringContext",
                [field],
                source,
                "Bridge computes the fingerprint from the authenticated "
                "target/problem/search-space factory; the value is part of "
                "the product context and is checked by the worker.",
                SYNTH,
                [
                    "a problem/search fingerprint not computed by the "
                    "authenticated target-context factory",
                ],
                syn,
                stored_value_present=False,
            )
        )
    add(
        _row(
            ["CTX-SCHEMA-001"],
            "ExternalScoringContext",
            ["fingerprint_sha256"],
            "absent; SF1B artifact_sha256 / bound_set_digest_sha256 / "
            "common_target_sha256 are different schemes",
            "Derived canonical hash of the full product context document "
            "(schema_id + all product fields).",
            SYNTH,
            [
                "using SF1B artifact_sha256 as context.fingerprint_sha256",
                "a fingerprint computed over only part of the context",
            ],
            syn,
            stored_value_present=False,
        )
    )

    # --- ExternalLigandTopology (LIGAND-TOPOLOGY-001) ----------------------
    add(
        _row(
            ["LIGAND-TOPOLOGY-001"],
            "ExternalLigandTopology",
            ["schema_id"],
            "absent",
            "Serialization uses the fixed product topology schema_id.",
            SYNTH,
            ["an SF1B binding schema id as the topology schema"],
            syn,
            stored_value_present=False,
        )
    )
    for field, source, transform in (
        (
            "elements",
            "SF1A candidate record atom_order / prepared ligand",
            "Bridge uses the common prepared ligand element sequence; it "
            "does not infer elements from pose geometry.",
        ),
        (
            "bonds",
            "SF1A prepared ligand bonds",
            "Bridge uses the representative ligand bond graph; bonds are not "
            "re-derived from coordinates.",
        ),
        (
            "formal_charges",
            "SF1A candidate record formal charges",
            "Bridge cross-checks the formal charge vector against the "
            "prepared ligand system; formal charges are not partial charges.",
        ),
    ):
        add(
            _row(
                ["LIGAND-TOPOLOGY-001"],
                "ExternalLigandTopology",
                [field],
                source,
                transform,
                IMPL,
                [
                    f"{field} guessed or regenerated from a different source",
                    "using partial charges as formal charges",
                ],
                f"source audit {BRIDGE}; no real topology object stored",
                stored_value_present=True,
            )
        )
    add(
        _row(
            ["LIGAND-TOPOLOGY-001"],
            "ExternalLigandTopology",
            ["system_sha256"],
            "SF1A prepared_ligand / prepared_topology digest provenance",
            "Bridge uses canonical_system_sha256 of the common charged "
            "ligand system; this is the system identity the scorer checks, "
            "not the SF1B binding digest.",
            SYNTH,
            [
                "the SF1B binding topology digest as this product value",
                "a digest of only the element list",
            ],
            syn,
            stored_value_present=True,
        )
    )
    add(
        _row(
            ["LIGAND-TOPOLOGY-001"],
            "ExternalLigandTopology",
            ["structure_sha256"],
            "derived product property",
            "Canonical digest of schema_id + elements + bonds + formal "
            "charges (no coordinates/charges beyond formal charges).",
            SYNTH,
            ["including coordinates or partial charges in this structure digest"],
            syn,
            stored_value_present=False,
        )
    )

    # --- ChargeModelEvidence (LIGAND-CHARGE-001) ---------------------------
    for field, source, transform, status, must_not, stored in (
        (
            "charge_model_schema_id",
            "absent",
            "Fixed product charge digest schema_id; not the SF1A "
            "formal-charge/1.0.0 scheme.",
            SYNTH,
            ["using formal-charge/1.0.0 as the product charge digest schema"],
            False,
        ),
        (
            "charge_model",
            "absent (SF1A formal-charge/1.0.0 placeholder)",
            "Actual RDKit Gasteiger model string recorded by the bridge.",
            CALLER,
            ["a model string not produced by the pinned runtime"],
            False,
        ),
        (
            "rdkit_version",
            "runtime environment, not stored SF1B",
            "Recorded from the runtime RDKit version used for Gasteiger.",
            IMPL,
            ["a guessed RDKit version"],
            False,
        ),
        (
            "ligand_partial_charges_sha256",
            "absent",
            "Digest of the product Gasteiger partial charges; same value "
            "carried in the shared context.",
            SYNTH,
            ["formal charges presented as partial-charge digest input"],
            False,
        ),
        (
            "total_charge_e_binary64_hex",
            "derived from formal charges and partial charges",
            "Sum of the computed partial charges serialized as binary64 hex; "
            "net charge is not independently asserted as scientific validation.",
            IMPL,
            ["a total charge not computed from the actual charge vector"],
            False,
        ),
        (
            "atom_count",
            "SF1A candidate atom count (37 for the stored 1gpk candidates)",
            "Atom count of the common ligand system.",
            IMPL,
            ["an atom count not matching the prepared ligand system"],
            True,
        ),
        (
            "scientifically_validated",
            "rationale text, not stored SF1B",
            "Product evidence must remain False until a scientific "
            "validation actually exists.",
            CALLER,
            [
                "setting scientifically_validated=True without scientific authority",
            ],
            False,
        ),
        (
            "claim_safe",
            "rationale text, not stored SF1B",
            "Product evidence must remain False absent scientific authority.",
            CALLER,
            ["setting claim_safe=True without authority"],
            False,
        ),
        (
            "scientific_limitation",
            "rationale text, not stored SF1B",
            "Explicit limitation string carried by the product evidence.",
            SYNTH,
            ["an empty limitation string"],
            False,
        ),
    ):
        add(
            _row(
                ["LIGAND-CHARGE-001"],
                "ChargeModelEvidence",
                [field],
                source,
                transform,
                status,
                must_not,
                f"source audit {BRIDGE}; {BRIDGE_TEST}",
                stored_value_present=stored,
                scientific_authority_required=field
                in ("scientifically_validated", "claim_safe", "charge_model"),
            )
        )

    # --- ExternalReferenceBinding (LIGAND-REFERENCE-001) -------------------
    add(
        _row(
            ["LIGAND-REFERENCE-001"],
            "ExternalReferenceBinding",
            ["schema_id"],
            "absent",
            "Fixed product reference schema_id.",
            SYNTH,
            ["SF1B reference digest scheme names as product schema ids"],
            syn,
            stored_value_present=False,
        )
    )
    for field, source, transform in (
        (
            "reference_ligand_sha256",
            "SF1A reference ligand coordinates/mapping (not stored as this digest)",
            "Digest over the product reference schema, target id, ligand key, "
            "reference coordinates/mapping/frame and canonical reference system.",
        ),
        (
            "reference_residue_sha256",
            "SF1A receptor_reference.json pocket atoms + reference coordinates",
            "Digest over the product residue schema, target id, ligand key, "
            "pocket atom indices/atoms, receptor system/coordinates and "
            "SF1A pocket definition digest.",
        ),
        (
            "mapping_sha256",
            "SF1A reference_mapping_sha256 = 5ccb0142...",
            "Bridge carries the stored correspondence mapping digest; it does "
            "not recompute a per-candidate mapping.",
        ),
        (
            "coordinate_frame_id",
            "derived from reference frame payload (not stored)",
            "Product frame schema/id computed from reference coordinates, "
            "mapping, frame evidence and freeze digests.",
        ),
    ):
        add(
            _row(
                ["LIGAND-REFERENCE-001"],
                "ExternalReferenceBinding",
                [field],
                source,
                transform,
                IMPL,
                [
                    "SF1B reference_identity_sha256/reference_sha256 reused here",
                    "a mapping or frame not derived from the SF1A reference",
                ],
                f"source audit {BRIDGE}; no real reference object stored",
                stored_value_present=field == "mapping_sha256",
            )
        )
    add(
        _row(
            ["LIGAND-REFERENCE-001"],
            "ExternalReferenceBinding",
            ["fingerprint_sha256"],
            "absent",
            "Derived canonical hash of the product reference binding document.",
            SYNTH,
            [
                "SF1B reference digest as the product reference fingerprint",
                "a fingerprint of only the reference ligand digest",
            ],
            syn,
            stored_value_present=False,
        )
    )

    # --- ExternalPoseInput (CANDIDATE-POSE-001) ----------------------------
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["schema_id"],
            "absent",
            "candidate identity payload uses the fixed product pose-input schema_id.",
            SYNTH,
            ["an SF1B candidate/proposal binding schema id"],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["candidate_id", "target_id"],
            "reentry candidate ids (1gpk_159, 1gpk_182, 1gpk_194, 1gpk_231) "
            "and target_id 1gpk",
            "Bridge copies the SF1A candidate token and uses the shared "
            "target id; it does not invent candidate identifiers.",
            IMPL,
            ["candidate ids not from the loaded SF1A candidate set"],
            f"source audit {BRIDGE}; {syn}",
            stored_value_present=True,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["source_kind", "source_receipt_sha256"],
            "absent; stored poses are original prepared coordinates",
            "Original poses must use source_kind='ORIGINAL_POSE' and "
            "source_receipt_sha256=None; successors require a real search "
            "receipt and must not be fabricated.",
            SYNTH,
            [
                "a search receipt for an original SF1A pose",
                "SUCCESSOR without a real search receipt",
            ],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["coordinates", "elements"],
            "SF1A candidate arrays/prepared ligand coordinates and atom order",
            "Bridge copies the first model coordinates and elements from the "
            "common prepared ligand; no coordinates are generated.",
            IMPL,
            [
                "coordinates not from the SF1A prepared ligand",
                "elements reordered relative to the topology",
            ],
            f"source audit {BRIDGE}; no real pose object stored",
            stored_value_present=True,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["topology_sha256", "partial_charges_sha256"],
            "context topology/charge digests",
            "Copies the product topology system digest and product partial "
            "charge digest from the shared context.",
            SYNTH,
            [
                "SF1B binding topology/charge digest copied instead of product digests",
            ],
            syn,
            stored_value_present=True,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["reference_sha256"],
            "context.reference.fingerprint_sha256 (product reference object)",
            "Copies the product reference fingerprint; the SF1B reference "
            "digest is not reused.",
            IMPL,
            ["SF1B reference_sha256 copied into the product pose input"],
            f"source audit {BRIDGE}; no real pose object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["context_fingerprint_sha256"],
            "context.fingerprint_sha256 (derived)",
            "Copies the shared product context fingerprint.",
            SYNTH,
            ["SF1B artifact_sha256 or bound_set_digest_sha256 as context fingerprint"],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["coordinate_frame_id"],
            "context.reference.coordinate_frame_id (product frame)",
            "Copies the product reference coordinate frame id.",
            IMPL,
            ["a frame id not derived from the SF1A reference frame evidence"],
            f"source audit {BRIDGE}; no real pose object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["units"],
            "absent",
            "Bridge explicitly passes units='angstrom'; class enforces the unit.",
            SYNTH,
            ["nanometer/other unit with a silent conversion"],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["atom_mapping", "resolved_atom_mapping", "mapping_sha256"],
            "bridge args (not stored); mapping is identity for SF1A prepared order",
            "Bridge explicitly passes the identity mapping tuple(range(atom_count)); "
            "resolved_atom_mapping/mapping_sha256 are derived from it.",
            SYNTH,
            [
                "using the class's implicit identity default without explicit bridge mapping",
                "a nontrivial mapping not present in SF1A evidence",
            ],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["proposal_index"],
            "bridge enumeration of SF1A candidates",
            "Bridge assigns the enumerate index (0..3) and must not use the "
            "class default 0 for every candidate.",
            IMPL,
            ["proposal_index=0 for every candidate", "a proposal index not from candidate order"],
            f"source audit {BRIDGE}; {syn}",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["CANDIDATE-POSE-001"],
            "ExternalPoseInput",
            ["candidate_identity_sha256"],
            "derived product property",
            "Canonical identity over the product pose-input schema and all "
            "explicit pose fields; synthetic checks verify index/mapping sensitivity.",
            SYNTH,
            ["candidate identity equal to the SF1B candidate-proposal-binding digest"],
            syn,
            stored_value_present=False,
        )
    )

    # --- ExternalProposal + DockingProposal (PROPOSAL-IDENTITY-001) --------
    add(
        _row(
            ["PROPOSAL-IDENTITY-001", "CANDIDATE-POSE-001"],
            "ExternalProposal",
            [
                "candidate_id",
                "target_id",
                "source_kind",
                "source_receipt_sha256",
                "context_fingerprint_sha256",
            ],
            "copied from ExternalPoseInput / shared context",
            "Adapter copies candidate/source/context identity from the "
            "product pose input; it does not create a new candidate identity.",
            IMPL,
            ["a candidate identity from SF1B binding digests"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "ExternalProposal",
            ["proposal"],
            "adapted DockingProposal object (not stored)",
            "Adapter wraps the DockingProposal built from the identity "
            "transform; no engine search or refinement is performed.",
            IMPL,
            ["a DockingProposal that was not produced by the adapter"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001", "CANDIDATE-POSE-001"],
            "ExternalProposal",
            ["canonical_coordinates", "atom_mapping", "mapping_sha256"],
            "adapted pose coordinates/mapping",
            "Adapter records canonical coordinates and the explicit identity "
            "mapping plus its product digest.",
            IMPL,
            ["a mapping or canonical coordinate set not from the pose input"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "ExternalProposal",
            [
                "coordinate_evidence_sha256",
                "topology_structure_sha256",
                "reference_fingerprint_sha256",
            ],
            "product context/pose evidence",
            "Adapter receipts bind the coordinate evidence, topology "
            "structure digest and reference fingerprint.",
            IMPL,
            ["invented evidence digests or a reference fingerprint not from the context"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "ExternalProposal",
            ["candidate_identity_sha256"],
            "ExternalPoseInput.candidate_identity_sha256",
            "Adapter copies the pose input candidate identity.",
            IMPL,
            ["an SF1B binding digest as candidate_identity_sha256"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "ExternalProposal",
            ["transform_kind", "contract"],
            "constants",
            "Adapter uses the fixed identity-transform marker and adapter contract.",
            SYNTH,
            ["an SF1B contract or a non-identity transform marker"],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "DockingProposal",
            ["schema_id"],
            "absent",
            "Fingerprint payload uses schema_id "
            "'betelgeuze.engine_v2_docking_proposal/2.1.0'.",
            SYNTH,
            ["an SF1B candidate-proposal-binding schema id"],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "DockingProposal",
            ["candidate_id"],
            "derived from proposal index/seed/problem/search identities",
            "Engine proposal candidate id is derived by the proposal factory; "
            "it is not the SF1B candidate token and must not be equated with it.",
            IMPL,
            ["using the SF1B candidate id as the product DockingProposal candidate id"],
            f"source audit {PROPOSALS}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "DockingProposal",
            ["coordinates"],
            "canonical pose coordinates through the identity transform",
            "Adapter sets proposal coordinates from the canonical pose; no "
            "search/inverse transform is introduced.",
            IMPL,
            ["coordinates from a search or a coordinate transform"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "DockingProposal",
            ["torsion_angles", "rotation", "translation"],
            "identity transform constants (not stored)",
            "Identity transform: zero torsion angles, identity rotation, zero "
            "translation.  These are not optimized search degrees of freedom.",
            IMPL,
            ["a real search pose/rotation/torsion vector for an original external pose"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "DockingProposal",
            ["proposal_index", "seed"],
            "bridge candidate index and identity seed",
            "Bridge/adaptor assigns candidate enumeration index and a fixed "
            "identity seed; these are not optimization results.",
            IMPL,
            ["a seed/index presented as a real search result", "duplicate proposal index"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "DockingProposal",
            ["fingerprint_sha256"],
            "absent",
            "Product proposal fingerprint over the schema_id 2.1.0 payload "
            "(proposal index, seed, problem/search/coordinate identities, "
            "refinement fields and tensor payloads).  It is not the SF1B "
            "candidate-proposal-binding digest.",
            SYNTH,
            [
                "SF1B proposal identity as the product fingerprint",
                "a fingerprint computed without the full payload",
            ],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "DockingProposal",
            ["problem_fingerprint_sha256", "search_space_fingerprint_sha256"],
            "shared context product identities",
            "Proposal must carry the exact problem/search fingerprints from "
            "the shared product context.",
            SYNTH,
            ["mismatched problem/search identities between proposal and context"],
            syn,
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "DockingProposal",
            ["coordinate_fingerprint_sha256"],
            "derived from the canonical product coordinates",
            "Product coordinate fingerprint over the canonical coordinates.",
            IMPL,
            ["a coordinate fingerprint from raw SF1A coordinates without canonicalization"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PROPOSAL-IDENTITY-001"],
            "DockingProposal",
            [
                "parent_proposal_fingerprint_sha256",
                "refiner_id",
                "refiner_version",
                "refinement_receipt_sha256",
            ],
            "absent",
            "Original external pose has no parent proposal or refinement: "
            "these fields must remain empty strings.",
            IMPL,
            ["a parent fingerprint, refiner id/version or refinement receipt for an original pose"],
            f"source audit {POSE}; no real proposal object stored",
            stored_value_present=False,
        )
    )

    # --- PreparedTargetScoringInputs / PreparedCandidate --------------------
    for field, source, transform, status, must_not in (
        (
            "target_id",
            "context.target_id / loaded SF1A target",
            "Bridge uses the target id from the shared product context.",
            IMPL,
            ["a target id not matching the context"],
        ),
        (
            "context",
            "bridge-built ExternalScoringContext",
            "Prepared target carries the bridge-built shared context object.",
            SYNTH,
            ["a separately fabricated context or SF1B context object"],
        ),
        (
            "context_build",
            "TargetContextBuildResult from the product target-context contract",
            "Records context, reused/loader flags and target-input identity; "
            "bridge asserts it matches the context.",
            IMPL,
            ["a build receipt that was not produced for this context"],
        ),
        (
            "scorer_pin",
            "caller-supplied ScorerIdentityPin",
            "Caller must supply the full scorer identity pin; bridge verifies "
            "it and never synthesizes one.",
            CALLER,
            ["a scorer pin from module names, SF1B, or guesses"],
        ),
        (
            "scorer_binding",
            "CandidateScorerBinding built from context + caller pin/config/receipt",
            "Bridge constructs the candidate binding after verification.",
            CALLER,
            ["a binding without a verified caller scorer pin/config/backend receipt"],
        ),
        (
            "context_inputs_sha256",
            "TargetContextInputs.identity_sha256 (derived)",
            "Prepared target records the target-context input identity.",
            IMPL,
            ["a target input identity not matched to the context build"],
        ),
        (
            "contract",
            "constant",
            "Fixed prepared-target-scoring-inputs contract.",
            SYNTH,
            ["an SF1B contract as the prepared-target contract"],
        ),
    ):
        add(
            _row(
                ["CANDIDATE-INGESTION-001", "SCORER-IDENTITY-001"]
                if field in ("scorer_pin", "scorer_binding")
                else ["CANDIDATE-INGESTION-001"],
                "PreparedTargetScoringInputs",
                [field],
                source,
                transform,
                status,
                must_not,
                f"source audit {INPUTS}/{BRIDGE}; {syn}",
                stored_value_present=False,
            )
        )

    for field, source, transform, status, must_not in (
        (
            "candidate_id",
            "ExternalPoseInput.candidate_id",
            "Prepared candidate copies the pose candidate id.",
            IMPL,
            ["a candidate id not matching the pose input"],
        ),
        (
            "target_id",
            "ExternalPoseInput.target_id",
            "Copies the pose target id.",
            IMPL,
            ["a target id not matching the shared context"],
        ),
        (
            "source_kind",
            "ExternalPoseInput.source_kind",
            "Copies ORIGINAL_POSE for stored original poses.",
            IMPL,
            ["a successor/source kind not present in the input"],
        ),
        (
            "source_receipt_sha256",
            "ExternalPoseInput.source_receipt_sha256",
            "Preserves the original-pose None policy; successors retain their receipt.",
            SYNTH,
            ["a fabricated search receipt"],
        ),
        (
            "candidate_identity_sha256",
            "ExternalPoseInput.candidate_identity_sha256",
            "Copies the product pose candidate identity.",
            IMPL,
            ["an SF1B binding digest as candidate identity"],
        ),
        (
            "topology_sha256",
            "context.ligand_topology.system_sha256",
            "Copies the product topology system digest.",
            SYNTH,
            ["the SF1B binding topology digest without verification"],
        ),
        (
            "topology_structure_sha256",
            "context.ligand_topology.structure_sha256",
            "Copies the product topology structure digest.",
            IMPL,
            ["a structure digest from pose coordinates"],
        ),
        (
            "partial_charges_sha256",
            "context.ligand_partial_charges_sha256",
            "Copies the product partial-charge digest.",
            SYNTH,
            ["formal charges as the product partial-charge digest"],
        ),
        (
            "reference_fingerprint_sha256",
            "context.reference.fingerprint_sha256",
            "Copies the product reference fingerprint.",
            IMPL,
            ["SF1B reference digest as the product reference fingerprint"],
        ),
        (
            "coordinate_frame_id",
            "context.reference.coordinate_frame_id",
            "Copies the product coordinate frame id.",
            IMPL,
            ["a frame id outside the product reference binding"],
        ),
        (
            "units",
            "ExternalPoseInput.units",
            "Copies angstrom units; no silent conversion.",
            IMPL,
            ["a unit conversion not explicitly recorded"],
        ),
        (
            "atom_count",
            "ExternalPoseInput.atom_count",
            "Atom count of the prepared pose.",
            IMPL,
            ["an atom count different from the pose/topology"],
        ),
        (
            "atom_mapping",
            "adapted ExternalProposal.atom_mapping",
            "Adapter's explicit identity mapping is carried through.",
            IMPL,
            ["an implicit mapping not recorded in the adapter object"],
        ),
        (
            "mapping_sha256",
            "adapted ExternalProposal.mapping_sha256",
            "Carries the product mapping digest.",
            IMPL,
            ["a mapping digest not matching atom_mapping"],
        ),
        (
            "coordinate_evidence_sha256",
            "adapted ExternalProposal.coordinate_evidence_sha256",
            "Carries the adapter coordinate-evidence digest.",
            IMPL,
            ["a coordinate evidence digest not from the adapted pose"],
        ),
        (
            "proposal_fingerprint_sha256",
            "adapted proposal.fingerprint_sha256",
            "Carries the product DockingProposal fingerprint.",
            SYNTH,
            ["the SF1B proposal identity as the product fingerprint"],
        ),
        (
            "context_fingerprint_sha256",
            "shared context.fingerprint_sha256",
            "Carries the product context fingerprint.",
            SYNTH,
            ["SF1B artifact/bound-set digest as the product context fingerprint"],
        ),
        (
            "context_inputs_sha256",
            "PreparedTargetScoringInputs.context_inputs_sha256",
            "Carries the prepared target context-input identity.",
            IMPL,
            ["a target input identity not matched to the prepared target"],
        ),
        (
            "scorer_binding_sha256",
            "PreparedTargetScoringInputs.scorer_binding_sha256",
            "Carries the prepared target scorer-binding digest.",
            IMPL,
            ["a scorer binding digest without a verified caller pin"],
        ),
        (
            "proposal",
            "adapted ExternalProposal",
            "Carries the product proposal adapter object.",
            IMPL,
            ["a proposal not derived from this pose input"],
        ),
        (
            "contract",
            "constant",
            "Fixed prepared-candidate-scoring-input contract.",
            SYNTH,
            ["an SF1B contract as the prepared-candidate contract"],
        ),
    ):
        add(
            _row(
                ["CANDIDATE-INGESTION-001"],
                "PreparedCandidateScoringInput",
                [field],
                source,
                transform,
                status,
                must_not,
                f"source audit {INPUTS}; {syn}",
                stored_value_present=False,
            )
        )

    # --- Scorer identity ---------------------------------------------------
    for fields, transform, must_not in (
        (
            ["scorer_id", "scorer_version"],
            "Caller supplies reviewed scorer tokens; bridge validates them "
            "against the context and pin.  No default identity exists.",
            ["a scorer token from SF1B, module names, or guesses"],
        ),
        (
            ["scorer_module", "scorer_qualname", "scorer_source_path"],
            "Caller pin must point at the reviewed ChemistryPoseScorerV1 "
            "module/qualname/source file; the bridge does not infer a path.",
            ["a scorer source path or qualname not supplied by the caller"],
        ),
        (
            ["implementation_source_sha256"],
            "Caller supplies the exact implementation source digest.",
            ["a fabricated or guessed implementation hash"],
        ),
        (
            ["scorer_config_sha256", "scorer_context_fingerprint_sha256"],
            "Caller pin binds the scorer config and context fingerprint; "
            "bridge verifies consistency with the actual config/context.",
            ["a config/context binding not derived from the caller objects"],
        ),
        (
            ["backend_id", "native_extension", "backend_receipt"],
            "Caller supplies native extension identity and backend receipt "
            "bindings; no runtime identity is fabricated.",
            ["a native extension build/triple/hash or receipt invented at runtime"],
        ),
    ):
        add(
            _row(
                ["SCORER-IDENTITY-001"],
                "ScorerIdentityPin",
                fields,
                "absent",
                transform,
                CALLER,
                must_not,
                f"source audit {INPUTS}/{BRIDGE}; no real scorer pin supplied",
                stored_value_present=False,
            )
        )
    add(
        _row(
            ["SCORER-IDENTITY-001"],
            "ScorerIdentityPin",
            ["contract"],
            "constant",
            "Fixed scorer identity pin contract.",
            SYNTH,
            ["an SF1B contract as the scorer pin contract"],
            syn,
            stored_value_present=False,
        )
    )
    for fields, source, transform, status, must_not in (
        (
            ["scorer_config", "scorer_config.fingerprint_sha256"],
            "caller-supplied ScorerV1Config",
            "Caller supplies a real scorer config; its fingerprint is used in "
            "context, pin and worker request.",
            CALLER,
            ["a default/synthetic scorer config presented as real"],
        ),
        (
            ["backend_options", "backend_options.fingerprint_sha256"],
            "caller-supplied ScorerBackendOptions",
            "Caller supplies backend options and their fingerprint; options "
            "are not silently defaulted for identity purposes.",
            CALLER,
            ["backend options not supplied/recorded by the caller"],
        ),
        (
            ["backend_receipt", "backend_receipt.receipt_sha256"],
            "caller-supplied ScorerBackendReceipt",
            "Caller supplies the backend receipt; its receipt digest is "
            "carried into the binding and worker request.",
            CALLER,
            ["a backend receipt invented without an actual backend execution"],
        ),
    ):
        add(
            _row(
                ["SCORER-IDENTITY-001"],
                "Scorer inputs",
                fields,
                source,
                transform,
                status,
                must_not,
                f"source audit {BRIDGE}; no real scorer inputs",
                stored_value_present=False,
            )
        )
    add(
        _row(
            ["SCORER-IDENTITY-001"],
            "CandidateScorerBinding",
            [
                "shared_context_fingerprint_sha256",
                "scorer_id",
                "scorer_version",
                "scorer_config_fingerprint_sha256",
                "problem_fingerprint_sha256",
                "search_space_fingerprint_sha256",
                "scorer_context_fingerprint_sha256",
            ],
            "context + verified caller pin",
            "create_candidate_scorer_binding copies context identities and "
            "the verified scorer pin fields; it does not mint them.",
            IMPL,
            ["a binding whose context-derived fields differ from the shared context"],
            f"source audit {CONNECTOR}/{BRIDGE}; {syn}",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["SCORER-IDENTITY-001"],
            "CandidateScorerBinding",
            [
                "backend_id",
                "implementation_source_sha256",
                "backend",
                "backend_version",
                "backend_options_fingerprint_sha256",
                "backend_receipt_sha256",
            ],
            "verified caller pin/config/options/receipt",
            "Binding backend fields come from the verified caller objects; "
            "no backend identity is fabricated.",
            CALLER,
            ["a backend identity or receipt not supplied and verified by the caller"],
            f"source audit {CONNECTOR}; no real scorer binding",
            stored_value_present=False,
        )
    )

    # --- Worker request (WORKER-REQUEST-001) -------------------------------
    for fields, transform, status, must_not, stored in (
        (
            ["contract"],
            "Product worker request contract "
            "r7-sf1-native-scorer-worker-request/1.0.0; stored dry-run "
            "contract is r7-sf1b-worker-serialization-dry-run/1.0.0.",
            SYNTH,
            ["equating the SF1B dry-run contract with the product worker request"],
            True,
        ),
        (
            ["target_id", "context", "context_fingerprint_sha256"],
            "Worker request carries the product target id, full serialized "
            "context document and context fingerprint from the bridge.",
            SYNTH,
            ["a context document or fingerprint not matching the bridge context"],
            False,
        ),
        (
            [
                "scorer_context_fingerprint_sha256",
                "authority_input_receipt_sha256",
                "config_fingerprint_sha256",
            ],
            "Caller/authority-supplied identities: scorer pin context, "
            "authority input receipt and scorer config fingerprint.",
            CALLER,
            [
                "a fabricated authority input receipt",
                "a scorer context/config fingerprint not from the caller objects",
            ],
            False,
        ),
        (
            ["proposal_fingerprint_sha256"],
            "Carried from the product adapted DockingProposal fingerprint.",
            SYNTH,
            ["the SF1B proposal identity as the worker proposal fingerprint"],
            False,
        ),
        (
            [
                "backend_receipt_sha256",
                "scorer_pin",
                "scorer_config",
                "scorer_backend",
                "backend_options",
                "backend_receipt",
            ],
            "Caller-supplied scorer/backend objects and their digests; the "
            "worker request only serializes them.",
            CALLER,
            ["scorer/backend payloads not supplied by the caller"],
            False,
        ),
        (
            ["external_proposal"],
            "Product ExternalProposal adapter document.",
            IMPL,
            ["a proposal document not produced by the product adapter"],
            False,
        ),
        (
            ["target.receptor_system", "target.ligand_system"],
            "Product receptor/ligand systems carried in the worker target "
            "document; ligand topology/identity is the product one.",
            SYNTH,
            ["SF1B artifact documents presented as product target systems"],
            False,
        ),
        (
            ["target.pocket"],
            "Caller-supplied product PocketDefinition document.",
            CALLER,
            ["pocket geometry reconstructed from the stored pocket digest only"],
            False,
        ),
        (
            ["target.receptor_model_index", "target.ligand_model_index"],
            "Model indices selected by the bridge/request (0 for stored "
            "prepared poses); they are not score results.",
            IMPL,
            ["model indices presented as a search result"],
            False,
        ),
        (
            ["target.receptor_margin_angstrom"],
            "Operational search margin; bridge default 4.0 is passed "
            "explicitly in the target document.",
            SYNTH,
            ["a pocket margin not recorded in the request", "a scientific claim from the margin default"],
            False,
        ),
    ):
        add(
            _row(
                ["WORKER-REQUEST-001"],
                "worker request body",
                fields,
                "absent (stored worker_dry_run is only a receipt)",
                transform,
                status,
                must_not,
                f"source audit {WORKER}/{BRIDGE}; stored evidence has no request body",
                stored_value_present=stored,
            )
        )
    add(
        _row(
            ["WORKER-REQUEST-001"],
            "stored worker_dry_run receipt",
            [
                "candidate_ids",
                "contract",
                "evaluator_calls",
                "request_sha256",
                "scorer_called",
                "serialized_bytes",
            ],
            "r7-evidence/r7-sf1b-1gpk-001/reentry.json worker_dry_run",
            "Receipt proves SF1B serialization dry run only: request hash and "
            "byte count, zero evaluator/scorer calls.  It is not a product "
            "worker request and contains no request body.",
            IMPL,
            [
                "treating request_sha256/serialized_bytes as a product worker request body",
                "claiming the dry run executed scoring",
            ],
            "Wave 14 actual_values_comparison.stored_worker_dry_run_vs_product_worker_request",
            stored_value_present=True,
        )
    )

    # --- Product integration gap -------------------------------------------
    add(
        _row(
            ["PRODUCT-INTEGRATION-001"],
            "ProductBridgeResult",
            [
                "ExternalScoringContext",
                "ExternalLigandTopology",
                "ExternalReferenceBinding",
                "ExternalPoseInput",
                "DockingProposal",
                "ExternalProposal",
                "PreparedTargetScoringInputs",
                "PreparedCandidateScoringInput",
                "worker_request_body",
            ],
            "absent: stored_product_object_presence is false for every object",
            "No real bridge run has been executed and no product object or "
            "worker request body is stored in the SF1B evidence.",
            UNRES,
            [
                "stored product objects",
                "a real end-to-end integration result",
                "any claim that the synthetic bridge test materialized real products",
            ],
            "Wave 14 stored_product_object_presence; Wave 15 recheck of the stored reentry",
            stored_value_present=False,
        )
    )
    add(
        _row(
            ["PRODUCT-INTEGRATION-001"],
            "ProductBridgeResult",
            ["real integration run / pinned authority / scorer / pocket"],
            "requires real caller inputs and approval",
            "Real integration requires caller-supplied authority receipt, "
            "scorer pin/config/backend receipt, pocket and a real SF1C run; "
            "no such run is authorized or performed here.",
            CALLER,
            [
                "an invented authority receipt",
                "an invented scorer pin",
                "a pocket reconstructed from a digest",
                "a real scoring result",
            ],
            "Wave 14 request package DRAFT_BLOCKED/executable=false; no real run",
            stored_value_present=False,
        )
    )
    return rows


def _coverage(rows: list[dict[str, Any]]) -> dict[str, Any]:
    coverage: dict[str, Any] = {}
    for finding_id in REMAINING_IDS:
        matching = [row for row in rows if finding_id in row["finding_ids"]]
        coverage[finding_id] = {
            "row_count": len(matching),
            "statuses": sorted({row["verification_status"] for row in matching}),
            "materialized_row_count": sum(
                1 for row in matching if row["product_value_materialized"]
            ),
        }
    return coverage


def _status_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = {status: 0 for status in VALID_STATUSES}
    for row in rows:
        counts[row["verification_status"]] += 1
    return counts


# ---------------------------------------------------------------------------
# Synthetic contract checks
# ---------------------------------------------------------------------------


def _check_wave14_evidence_hashes() -> dict[str, Any]:
    observed = {}
    manifest_ok = True
    for name, expected in WAVE14_EVIDENCE_SHA256.items():
        path = WAVE14_DIR / name
        actual = _sha256_file(path)
        observed[name] = {"expected": expected, "observed": actual}
        if actual != expected:
            manifest_ok = False
    manifest_lines = [
        line
        for line in WAVE14_MANIFEST.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    manifest_rows: list[str] = []
    for line in manifest_lines:
        parts = line.split("\t")
        if len(parts) != 2:
            manifest_ok = False
            manifest_rows.append(line)
            continue
        digest, name = parts
        manifest_rows.append(name)
        if name not in WAVE14_EVIDENCE_SHA256:
            manifest_ok = False
        elif _sha256_file(WAVE14_DIR / name) != digest:
            manifest_ok = False
    return {
        "passed": manifest_ok
        and sorted(manifest_rows) == ["README.md", "audit-report.json"]
        and sorted(observed) == sorted(WAVE14_EVIDENCE_SHA256),
        "observed": observed,
        "manifest_entries": manifest_rows,
        "manifest_expected_entries": ["README.md", "audit-report.json"],
        "wave14_immutable": manifest_ok,
    }


def _classification_view(
    gaps: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    return {
        item["id"]: {
            field: item.get(field)
            for field in CLASSIFICATION_GAP_FIELDS
        }
        for item in gaps
    }


def _gap_evidence_drift(
    baseline: list[dict[str, Any]], current: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Report text/evidence drift without treating it as classification drift."""

    base = {item["id"]: item for item in baseline}
    cur = {item["id"]: item for item in current}
    drift = []
    for finding_id in sorted(set(base) | set(cur)):
        if finding_id not in base or finding_id not in cur:
            continue
        for field in ("evidence", "bridge_mitigation"):
            if base[finding_id].get(field) != cur[finding_id].get(field):
                drift.append(
                    {
                        "id": finding_id,
                        "field": field,
                        "baseline": base[finding_id].get(field),
                        "current": cur[finding_id].get(field),
                    }
                )
    return drift


def _check_wave14_classification(
    baseline: dict[str, Any], current_wave14: dict[str, Any]
) -> dict[str, Any]:
    base = _classification_view(baseline["remaining_gaps"])
    current = _classification_view(current_wave14["remaining_gaps"])
    changed = []
    for finding_id in sorted(set(base) | set(current)):
        if finding_id not in base or finding_id not in current:
            changed.append(
                {
                    "id": finding_id,
                    "baseline": "present" if finding_id in base else "absent",
                    "current": "present" if finding_id in current else "absent",
                }
            )
            continue
        fields = {
            key: (base[finding_id].get(key), current[finding_id].get(key))
            for key in CLASSIFICATION_GAP_FIELDS
            if base[finding_id].get(key) != current[finding_id].get(key)
        }
        if fields:
            changed.append({"id": finding_id, "fields": fields})
    summary_equal = (
        baseline["classification_summary"]
        == current_wave14["classification_summary"]
    )
    return {
        "passed": not changed and summary_equal,
        "changed_remaining_gaps": changed,
        "evidence_drift_not_classification": _gap_evidence_drift(
            baseline["remaining_gaps"], current_wave14["remaining_gaps"]
        ),
        "baseline_summary": baseline["classification_summary"],
        "current_summary": current_wave14["classification_summary"],
        "classification_summary_equal": summary_equal,
    }


def _check_stored_evidence() -> dict[str, Any]:
    baseline = _load_json(WAVE14_REPORT)
    reentry = _load_json(REENTRY)
    comparison = baseline["actual_values_comparison"]["context_and_proposal"]
    stored_hash = _sha256_file(REENTRY)
    context = reentry["context"]
    dry_run = reentry["worker_dry_run"]
    product_top_keys = [
        key for key in reentry if key.startswith("product_")
    ]
    product_object_presence = comparison["stored_product_object_presence"]
    reviewed = baseline["reviewed_inputs_hashes"]
    reviewed_mismatches = []
    for relative, expected in reviewed.items():
        path = ROOT / relative
        if not path.exists() or _sha256_file(path) != expected:
            reviewed_mismatches.append(relative)
    return {
        "passed": stored_hash == comparison["stored_reentry_sha256"]
        and context.get("contract") == "r7-sf1b-prepared-context/1.1.0"
        and sorted(dry_run) == EXPECTED_STORED_DRYRUN_KEYS
        and dry_run.get("contract")
        == "r7-sf1b-worker-serialization-dry-run/1.0.0"
        and dry_run.get("evaluator_calls") == 0
        and dry_run.get("scorer_called") is False
        and not product_top_keys
        and not any(product_object_presence.values())
        and not reviewed_mismatches,
        "reentry_sha256": stored_hash,
        "stored_reentry_sha256_from_wave14": comparison["stored_reentry_sha256"],
        "context_contract": context.get("contract"),
        "worker_dry_run_keys": sorted(dry_run),
        "worker_dry_run_contract": dry_run.get("contract"),
        "worker_dry_run_evaluator_calls": dry_run.get("evaluator_calls"),
        "worker_dry_run_scorer_called": dry_run.get("scorer_called"),
        "stored_product_object_presence": product_object_presence,
        "product_top_level_keys": product_top_keys,
        "reviewed_inputs_checked": len(reviewed),
        "reviewed_inputs_mismatches": reviewed_mismatches,
        "reviewed_inputs_unchanged": not reviewed_mismatches,
    }


def _check_context_schema() -> dict[str, Any]:
    from betelgeuze_engine_v2.docking.external_scoring_context import (
        EXTERNAL_SCORING_CONTEXT_CONTRACT,
        ExternalLigandTopology,
        ExternalReferenceBinding,
        ExternalScoringContext,
    )

    stored_context = _load_json(REENTRY)["context"]
    topology = ExternalLigandTopology(
        elements=("C", "O"),
        bonds=((0, 1),),
        formal_charges=(0, 0),
        system_sha256="a" * 64,
    )
    reference = ExternalReferenceBinding(
        reference_ligand_sha256="b" * 64,
        reference_residue_sha256="c" * 64,
        mapping_sha256="d" * 64,
        coordinate_frame_id="synthetic-frame",
    )
    context = ExternalScoringContext(
        target_id="1gpk",
        receptor_system_sha256="e" * 64,
        receptor_atom_count=4162,
        ligand_topology=topology,
        ligand_partial_charges_sha256="f" * 64,
        charge_model="synthetic-charge-model",
        reference=reference,
        pocket_definition_sha256="1" * 64,
        scorer_id="synthetic-scorer",
        scorer_version="synthetic-1.0.0",
        scorer_config_sha256="2" * 64,
        problem_fingerprint_sha256="3" * 64,
        search_space_fingerprint_sha256="4" * 64,
    )
    document = context.to_dict()
    annotations = sorted(ExternalScoringContext.__annotations__)
    missing = sorted(set(document) - set(stored_context) - {"schema_id"})
    extra_non_schema = sorted(set(document) - set(annotations) - {"schema_id"})
    return {
        "passed": context.contract == EXTERNAL_SCORING_CONTEXT_CONTRACT
        and document.get("schema_id")
        == "betelgeuze.r7_sf_external_scoring_context/1.0.0"
        and EXTERNAL_SCORING_CONTEXT_CONTRACT
        == "r7-sf-external-scoring-context/1.0.0"
        and missing == EXPECTED_MISSING_CONTEXT_FIELDS
        and not extra_non_schema
        and sorted(document) == sorted(set(annotations) | {"schema_id"})
        and len(document) == 15
        and len(context.fingerprint_sha256) == 64,
        "product_contract": context.contract,
        "stored_sf1b_context_contract": stored_context["contract"],
        "stored_sf1b_context_keys": sorted(stored_context),
        "schema_id": document.get("schema_id"),
        "dataclass_field_count": len(annotations),
        "to_dict_key_count": len(document),
        "missing_product_context_fields": missing,
        "schema_id_present_only_in_product": "schema_id" in document
        and "schema_id" not in stored_context,
        "extra_non_schema_keys": extra_non_schema,
    }


def _check_charge_digest() -> dict[str, Any]:
    from betelgeuze_engine_v2.docking.r7_sf1b_sf1c_product_bridge import (
        CHARGE_MODEL_SCHEMA_ID,
        ChargeModelEvidence,
        _partial_charge_digest,
    )

    elements = ["C", "O"]
    formal = [0, 0]
    partial = [0.1, -0.1]
    charge_model = "synthetic-charge-model"
    rdkit_version = "synthetic-rdkit"
    digest = _partial_charge_digest(
        elements=elements,
        formal_charges=formal,
        partial_charges=partial,
        charge_model=charge_model,
        rdkit_version=rdkit_version,
    )
    expected = _sha(
        {
            "schema_id": "r7-sf1c-partial-charge-digest/1.0.0",
            "charge_model": charge_model,
            "rdkit_version": rdkit_version,
            "method": "gasteiger",
            "iterations": 12,
            "elements": elements,
            "formal_charges": formal,
            "partial_charges_e_binary64_hex": [float(value).hex() for value in partial],
            "atom_order": "sf1a_prepared_ligand_atom_order",
            "units": "elementary_charge",
        }
    )
    evidence = ChargeModelEvidence(
        charge_model=charge_model,
        rdkit_version=rdkit_version,
        digest_schema_id=CHARGE_MODEL_SCHEMA_ID,
        partial_charges_sha256=digest,
        total_charge_e=0.0,
        atom_count=2,
    )
    evidence_doc = evidence.to_dict()
    return {
        "passed": CHARGE_MODEL_SCHEMA_ID
        == "r7-sf1c-partial-charge-digest/1.0.0"
        and digest == expected
        and len(digest) == 64
        and digest
        != _partial_charge_digest(
            elements=elements,
            formal_charges=formal,
            partial_charges=[0.2, -0.2],
            charge_model=charge_model,
            rdkit_version=rdkit_version,
        )
        and digest
        != _partial_charge_digest(
            elements=elements,
            formal_charges=formal,
            partial_charges=partial,
            charge_model="different-model",
            rdkit_version=rdkit_version,
        )
        and evidence.scientifically_validated is False
        and evidence.claim_safe is False
        and evidence_doc["scientifically_validated"] is False
        and evidence_doc["claim_safe"] is False
        and evidence_doc["charge_model_schema_id"] == CHARGE_MODEL_SCHEMA_ID
        and sorted(evidence_doc)
        == sorted(
            [
                "charge_model",
                "rdkit_version",
                "charge_model_schema_id",
                "ligand_partial_charges_sha256",
                "total_charge_e_binary64_hex",
                "atom_count",
                "scientifically_validated",
                "claim_safe",
                "scientific_limitation",
            ]
        ),
        "digest_schema_id": CHARGE_MODEL_SCHEMA_ID,
        "digest": digest,
        "expected_digest": expected,
        "digest_matches_expected_payload": digest == expected,
        "model_sensitive": digest
        != _partial_charge_digest(
            elements=elements,
            formal_charges=formal,
            partial_charges=partial,
            charge_model="different-model",
            rdkit_version=rdkit_version,
        ),
        "scientifically_validated": evidence.scientifically_validated,
        "claim_safe": evidence.claim_safe,
        "evidence_to_dict_keys": sorted(evidence_doc),
    }


def _check_topology_identity() -> dict[str, Any]:
    from betelgeuze_engine_v2.docking.external_scoring_context import (
        ExternalLigandTopology,
    )

    topology = ExternalLigandTopology(
        elements=("C", "O"),
        bonds=((0, 1),),
        formal_charges=(0, 0),
        system_sha256="a" * 64,
    )
    same_structure_other_system = ExternalLigandTopology(
        elements=("C", "O"),
        bonds=((0, 1),),
        formal_charges=(0, 0),
        system_sha256="b" * 64,
    )
    other_charge = ExternalLigandTopology(
        elements=("C", "O"),
        bonds=((0, 1),),
        formal_charges=(0, 1),
        system_sha256="a" * 64,
    )
    expected_structure = _sha(
        {
            "schema_id": "betelgeuze.r7_sf_external_ligand_topology/1.0.0",
            "elements": ["C", "O"],
            "bonds": [[0, 1]],
            "formal_charges": [0, 0],
        }
    )
    document = topology.to_dict()
    return {
        "passed": topology.structure_sha256 == expected_structure
        and topology.structure_sha256 == same_structure_other_system.structure_sha256
        and topology.structure_sha256 != other_charge.structure_sha256
        and isinstance(topology.elements, tuple)
        and isinstance(topology.bonds, tuple)
        and isinstance(topology.formal_charges, tuple)
        and document["system_sha256"] == "a" * 64
        and document["schema_id"]
        == "betelgeuze.r7_sf_external_ligand_topology/1.0.0"
        and not any(
            key in document
            for key in ("coordinates", "partial_charges", "reference", "pocket")
        ),
        "schema_id": document["schema_id"],
        "structure_sha256": topology.structure_sha256,
        "expected_structure_sha256": expected_structure,
        "structure_independent_of_system_digest": topology.structure_sha256
        == same_structure_other_system.structure_sha256,
        "structure_sensitive_to_formal_charges": topology.structure_sha256
        != other_charge.structure_sha256,
        "to_dict_keys": sorted(document),
    }


def _check_reference_identity() -> dict[str, Any]:
    from betelgeuze_engine_v2.docking.external_scoring_context import (
        ExternalReferenceBinding,
    )

    reference = ExternalReferenceBinding(
        reference_ligand_sha256="a" * 64,
        reference_residue_sha256="b" * 64,
        mapping_sha256="c" * 64,
        coordinate_frame_id="synthetic-frame",
    )
    other_mapping = ExternalReferenceBinding(
        reference_ligand_sha256="a" * 64,
        reference_residue_sha256="b" * 64,
        mapping_sha256="d" * 64,
        coordinate_frame_id="synthetic-frame",
    )
    document = reference.to_dict()
    expected = _sha(document)
    return {
        "passed": reference.fingerprint_sha256 == expected
        and reference.fingerprint_sha256 != other_mapping.fingerprint_sha256
        and document.get("schema_id")
        == "betelgeuze.r7_sf_external_reference_binding/1.0.0"
        and sorted(document)
        == sorted(
            [
                "schema_id",
                "reference_ligand_sha256",
                "reference_residue_sha256",
                "mapping_sha256",
                "coordinate_frame_id",
            ]
        )
        and len(reference.fingerprint_sha256) == 64,
        "schema_id": document.get("schema_id"),
        "fingerprint_sha256": reference.fingerprint_sha256,
        "expected_fingerprint_from_to_dict": expected,
        "to_dict_keys": sorted(document),
        "mapping_sensitive": reference.fingerprint_sha256
        != other_mapping.fingerprint_sha256,
    }


def _check_pose_identity() -> dict[str, Any]:
    from betelgeuze_engine_v2.docking.external_pose_adapter import (
        ExternalPoseAdapterError,
        ExternalPoseInput,
    )

    common = dict(
        candidate_id="1gpk_159",
        target_id="1gpk",
        source_kind="ORIGINAL_POSE",
        coordinates=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),
        elements=("C", "O"),
        topology_sha256="a" * 64,
        partial_charges_sha256="b" * 64,
        reference_sha256="c" * 64,
        context_fingerprint_sha256="d" * 64,
        coordinate_frame_id="synthetic-frame",
    )
    original = ExternalPoseInput(**common, atom_mapping=(0, 1), proposal_index=0)
    original_without_explicit_mapping = ExternalPoseInput(**common, proposal_index=0)
    successor = ExternalPoseInput(
        **{**common, "source_kind": "SUCCESSOR"},
        source_receipt_sha256="e" * 64,
        proposal_index=1,
    )
    successor_without_receipt_rejected = False
    try:
        ExternalPoseInput(**{**common, "source_kind": "SUCCESSOR"})
    except ExternalPoseAdapterError:
        successor_without_receipt_rejected = True
    original_with_receipt_rejected = False
    try:
        ExternalPoseInput(
            **common,
            source_receipt_sha256="e" * 64,
        )
    except ExternalPoseAdapterError:
        original_with_receipt_rejected = True
    return {
        "passed": original.resolved_atom_mapping == (0, 1)
        and original.atom_mapping == (0, 1)
        and original_without_explicit_mapping.atom_mapping is None
        and original_without_explicit_mapping.resolved_atom_mapping == (0, 1)
        and original.source_receipt_sha256 is None
        and original.units == "angstrom"
        and original.candidate_identity_sha256
        != successor.candidate_identity_sha256
        and successor.source_receipt_sha256 == "e" * 64
        and successor_without_receipt_rejected
        and original_with_receipt_rejected
        and len(original.candidate_identity_sha256) == 64
        and len(original.mapping_sha256) == 64,
        "candidate_identity_sha256": original.candidate_identity_sha256,
        "mapping_sha256": original.mapping_sha256,
        "proposal_index_0_identity": original.candidate_identity_sha256,
        "successor_identity": successor.candidate_identity_sha256,
        "successor_without_receipt_rejected": successor_without_receipt_rejected,
        "original_with_receipt_rejected": original_with_receipt_rejected,
        "class_default_atom_mapping_is_none": True,
        "class_default_proposal_index": original_without_explicit_mapping.proposal_index,
    }


def _check_proposal_scheme_non_equivalence() -> dict[str, Any]:
    import torch

    from betelgeuze_engine_v2.docking.proposals import _proposal_fingerprint

    problem = "1" * 64
    search = "2" * 64
    coordinate = "3" * 64
    base = _proposal_fingerprint(
        proposal_index=0,
        seed=0,
        torsion_angles=torch.zeros((2, 3)),
        rotation=torch.eye(3, dtype=torch.float64),
        translation=torch.zeros((3,), dtype=torch.float64),
        problem_fingerprint_sha256=problem,
        search_space_fingerprint_sha256=search,
        coordinate_fingerprint_sha256=coordinate,
    )
    changed_index = _proposal_fingerprint(
        proposal_index=1,
        seed=0,
        torsion_angles=torch.zeros((2, 3)),
        rotation=torch.eye(3, dtype=torch.float64),
        translation=torch.zeros((3,), dtype=torch.float64),
        problem_fingerprint_sha256=problem,
        search_space_fingerprint_sha256=search,
        coordinate_fingerprint_sha256=coordinate,
    )
    sf1b_identity = _sha(
        {
            "contract": "r7-sf1b-candidate-proposal-binding/1.0.0",
            "candidate_id": "1gpk_159",
            "docking_proposal_fingerprint_sha256": base,
            "authenticated_context_sha256": "4" * 64,
            "topology_sha256": "5" * 64,
            "charge_sha256": "6" * 64,
            "prepared_ligand_sha256": "7" * 64,
            "atom_count": 2,
            "heavy_atom_count": 1,
        }
    )
    return {
        "passed": base != changed_index
        and base != sf1b_identity
        and len(base) == 64
        and len(sf1b_identity) == 64,
        "product_proposal_fingerprint": base,
        "product_proposal_fingerprint_changed_index": changed_index,
        "sf1b_candidate_proposal_identity": sf1b_identity,
        "product_fingerprint_sensitive_to_index": base != changed_index,
        "product_fingerprint_differs_from_sf1b_identity": base != sf1b_identity,
        "product_proposal_schema_id": "betelgeuze.engine_v2_docking_proposal/2.1.0",
        "sf1b_proposal_binding_contract": "r7-sf1b-candidate-proposal-binding/1.0.0",
    }


def _check_source_contract_constants() -> dict[str, Any]:
    from betelgeuze_engine_v2.docking.external_real_scorer_worker import (
        WORKER_REQUEST_CONTRACT,
    )
    from betelgeuze_engine_v2.docking.r7_sf1b_prepared_context import (
        CONTEXT_CONTRACT,
        PROPOSAL_BINDING_CONTRACT,
    )

    baseline = _load_json(WAVE14_REPORT)
    comparison = baseline["actual_values_comparison"]["context_and_proposal"]
    reentry = _load_json(REENTRY)
    return {
        "passed": WORKER_REQUEST_CONTRACT
        == comparison["stored_worker_dry_run_vs_product_worker_request"][
            "product_contract"
        ]
        and WORKER_REQUEST_CONTRACT
        == "r7-sf1-native-scorer-worker-request/1.0.0"
        and CONTEXT_CONTRACT == reentry["context"]["contract"]
        and PROPOSAL_BINDING_CONTRACT
        == "r7-sf1b-candidate-proposal-binding/1.0.0",
        "worker_request_contract": WORKER_REQUEST_CONTRACT,
        "wave14_product_worker_request_contract": comparison[
            "stored_worker_dry_run_vs_product_worker_request"
        ]["product_contract"],
        "stored_sf1b_context_contract": reentry["context"]["contract"],
        "sf1b_proposal_binding_contract": PROPOSAL_BINDING_CONTRACT,
    }


def _check_required_caller_signatures() -> dict[str, Any]:
    import inspect

    from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
        prepare_candidate_scoring_input,
        prepare_target_scoring_inputs,
    )
    from betelgeuze_engine_v2.docking.external_real_scorer_worker import (
        build_worker_payload,
    )
    from betelgeuze_engine_v2.docking.r7_sf1b_sf1c_product_bridge import (
        build_product_bridge,
    )

    bridge = inspect.signature(build_product_bridge)
    required = {
        name
        for name, parameter in bridge.parameters.items()
        if parameter.default is inspect.Parameter.empty
        and parameter.kind
        not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
    }
    worker_required = {
        name
        for name, parameter in inspect.signature(build_worker_payload).parameters.items()
        if parameter.default is inspect.Parameter.empty
    }
    target_required = {
        name
        for name, parameter in inspect.signature(
            prepare_target_scoring_inputs
        ).parameters.items()
        if parameter.default is inspect.Parameter.empty
    }
    candidate_required = {
        name
        for name, parameter in inspect.signature(
            prepare_candidate_scoring_input
        ).parameters.items()
        if parameter.default is inspect.Parameter.empty
    }
    return {
        "passed": required
        == {
            "loaded",
            "authority",
            "scorer_pin",
            "scorer_config",
            "backend_options",
            "backend_receipt",
            "pocket",
        }
        and bridge.parameters["receptor_margin_angstrom"].default == 4.0
        and worker_required
        == {
            "external_proposal",
            "context",
            "scorer_pin",
            "scorer_config",
            "scorer_backend",
            "backend_options",
            "backend_receipt",
            "target",
            "authority_input_receipt_sha256",
        }
        and target_required
        == {"target_id", "loader", "registry", "scorer_pin"}
        and candidate_required == {"candidate", "prepared_target"},
        "build_product_bridge_required": sorted(required),
        "receptor_margin_angstrom_default": bridge.parameters[
            "receptor_margin_angstrom"
        ].default,
        "build_worker_payload_required": sorted(worker_required),
        "prepare_target_scoring_inputs_required": sorted(target_required),
        "prepare_candidate_scoring_input_required": sorted(candidate_required),
    }


def _check_bridge_explicit_nondefaults() -> dict[str, Any]:
    bridge_source = (ROOT / BRIDGE).read_text(encoding="utf-8")
    worker_source = (ROOT / WORKER).read_text(encoding="utf-8")
    markers = {
        "explicit_identity_atom_mapping": "atom_mapping=tuple(range(" in bridge_source,
        "explicit_pose_proposal_index": "proposal_index=index" in bridge_source,
        "explicit_target_margin": '"receptor_margin_angstrom": margin' in bridge_source,
        "explicit_angle_units": 'units="angstrom"' in bridge_source,
        "worker_contract_current": "r7-sf1-native-scorer-worker-request/1.0.0"
        in worker_source,
        "stored_dryrun_contract_absent_from_worker": "r7-sf1b-worker-serialization-dry-run/1.0.0"
        not in worker_source,
    }
    return {"passed": all(markers.values()), "markers": markers}


def _check_key_source_hashes_unchanged(
    baseline: dict[str, Any],
) -> dict[str, Any]:
    expected = baseline["source_files_hashes"]
    mismatches = []
    for relative in KEY_CONTRACT_SOURCES:
        if relative not in expected:
            mismatches.append({"path": relative, "reason": "missing_from_wave14_baseline"})
            continue
        observed = _sha256_file(ROOT / relative)
        if observed != expected[relative]:
            mismatches.append(
                {
                    "path": relative,
                    "wave14": expected[relative],
                    "current": observed,
                }
            )
    return {
        "passed": not mismatches,
        "checked": list(KEY_CONTRACT_SOURCES),
        "mismatches": mismatches,
    }


def _run_checks(
    baseline: dict[str, Any], current_wave14: dict[str, Any]
) -> list[dict[str, Any]]:
    checks = [
        ("wave14_evidence_immutable", _check_wave14_evidence_hashes, ()),
        (
            "wave14_classification_no_drift",
            _check_wave14_classification,
            (baseline, current_wave14),
        ),
        ("stored_evidence_recheck", _check_stored_evidence, ()),
        ("context_schema", _check_context_schema, ()),
        ("charge_digest", _check_charge_digest, ()),
        ("topology_identity", _check_topology_identity, ()),
        ("reference_identity", _check_reference_identity, ()),
        ("pose_identity", _check_pose_identity, ()),
        ("proposal_scheme_non_equivalence", _check_proposal_scheme_non_equivalence, ()),
        ("source_contract_constants", _check_source_contract_constants, ()),
        ("required_caller_signatures", _check_required_caller_signatures, ()),
        ("bridge_explicit_nondefaults", _check_bridge_explicit_nondefaults, ()),
        (
            "key_source_hashes_unchanged",
            _check_key_source_hashes_unchanged,
            (baseline,),
        ),
    ]
    results = []
    for name, function, arguments in checks:
        try:
            detail = function(*arguments)
        except Exception as exc:  # noqa: BLE001 - audit reports every check failure
            detail = {
                "passed": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
        results.append({"name": name, **detail})
    return results


def _wave14_regeneration(
    baseline: dict[str, Any], current_wave14: dict[str, Any]
) -> dict[str, Any]:
    changed_sources = []
    for relative, expected in baseline["source_files_hashes"].items():
        path = ROOT / relative
        observed = _sha256_file(path) if path.exists() else None
        if observed != expected:
            changed_sources.append(
                {
                    "path": relative,
                    "wave14_sha256": expected,
                    "current_sha256": observed,
                }
            )
    return {
        "remaining_gaps_equal": _classification_view(baseline["remaining_gaps"])
        == _classification_view(current_wave14["remaining_gaps"]),
        "classification_fields_compared": list(CLASSIFICATION_GAP_FIELDS),
        "remaining_gap_evidence_drift": _gap_evidence_drift(
            baseline["remaining_gaps"], current_wave14["remaining_gaps"]
        ),
        "classification_summary_equal": baseline["classification_summary"]
        == current_wave14["classification_summary"],
        "changed_source_files_vs_wave14": changed_sources,
        "note": "Wave14 report is not byte-reproducible if another lane edits a "
        "tracked source; classification fields (severity, requirement, status, "
        "resolved) and the classification summary are compared separately and "
        "must remain equal. Evidence-text changes that embed a source hash are "
        "reported in remaining_gap_evidence_drift and are not classification "
        "changes. Current shared-source pins are recorded in this Wave15 "
        "report's source_hashes without rewriting the Wave14 evidence.",
    }


def build_report() -> dict[str, Any]:
    baseline = _load_json(WAVE14_REPORT)
    current_wave14 = wave14.build_report()
    rows = _matrix_rows()
    checks = _run_checks(baseline, current_wave14)
    coverage = _coverage(rows)
    statuses = _status_counts(rows)
    matrix_consistent = (
        all(row["verification_status"] in VALID_STATUSES for row in rows)
        and all(row["must_not_invent"] for row in rows)
        and all(not row["product_value_materialized"] for row in rows)
        and all(not row["scientifically_validated"] for row in rows)
        and all(coverage[finding_id]["row_count"] > 0 for finding_id in REMAINING_IDS)
    )
    baseline_classification = baseline["classification_summary"]
    resolved_this_wave: list[str] = []
    remaining = list(REMAINING_IDS)
    residual_risks = [
        "No real product object (ExternalScoringContext, topology, reference, "
        "pose, DockingProposal, ExternalProposal, prepared inputs) or product "
        "worker request body is materialized or stored. All 9 remaining "
        "blockers and the 1 integration gap are unresolved.",
        "Real Gasteiger partial charges and the charge model are not "
        "materialized or scientifically validated; synthetic digest checks "
        "do not establish scientific validation.",
        "A real scorer pin, native extension identity/backend receipt, scorer "
        "config and authority input receipt are not supplied. The bridge "
        "requires caller objects and must never synthesize them.",
        "A real pocket object is not supplied; the stored pocket digest is "
        "not pocket geometry and cannot be used as a substitute.",
        "The product reference binding/coordinate frame and ligand topology "
        "are source-implemented only; no real product reference/topology "
        "objects are stored.",
        "The worker request contract was confirmed from current source as "
        "r7-sf1-native-scorer-worker-request/1.0.0; the stored SF1B "
        "worker_dry_run receipt is not a product request body.",
        "Wave 14 evidence files are unchanged. Later Wave 15 execution-control "
        "edits changed external_real_scorer_entry.py and "
        "external_scoring_runner.py; both drifts against Wave 14 remain "
        "recorded in wave14_report_regeneration, and the current entry/runner "
        "hashes, external_real_scorer_adapter.py and the Wave 15 test files "
        "are pinned in source_hashes. The Wave 14 remaining-gap classification "
        "and definitions are unchanged.",
        "Execution-control fixes do not auto-approve SF-1C; SF-1B approval "
        "status remains HOLD and scientific limitations remain open.",
        "Documentation discrepancy reported to MAIN and intentionally left "
        "unedited: docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md lines 13 "
        "and 67 call the SF1B proposal identity '46-character', while "
        "current source candidate_proposal_identities() and stored SF1B "
        "identities are 64-hex sha256 strings. The Wave14-pinned document "
        "remains at SHA-256 490580b2...; the resolved baseline contract "
        "finding DOC-CONTRACT-001 is preserved, and Wave15 records the "
        "46-versus-64 wording mismatch as a residual documentation "
        "discrepancy only. Classification is unchanged.",
    ]
    report = {
        "schema_version": "r7-wave15-agent-a-data-contract/1.0",
        "generated_by": "tools/r7/audit_sf1b_sf1c_data_contract_wave15.py",
        "scope": "SF-1B -> SF-1C data contract, Wave 15 Agent A (Data Contract)",
        "mode": "synthetic contract validation only",
        "findings": {
            "wave14_remaining_ids": list(REMAINING_IDS),
            "wave14_remaining_count": len(REMAINING_IDS),
            "wave14_remaining_blocker_count": 9,
            "wave14_remaining_gap_count": 1,
            "resolved_in_wave15": resolved_this_wave,
            "remaining_after_wave15": remaining,
            "resolved_in_wave15_count": len(resolved_this_wave),
            "remaining_after_wave15_count": len(remaining),
            "resolved_count_total_preserved_from_wave14": baseline_classification[
                "resolved_count"
            ],
            "total_findings": baseline_classification["total_findings"],
            "wave14_resolved_ids_preserved": list(
                baseline_classification["resolved_ids"]
            ),
            "closure_criterion": "A finding is closed only if the current "
            "source and stored evidence materialize the real product field/body "
            "for that finding and the synthetic validation passes. Synthetic "
            "checks alone never close a finding. Source-only implementation "
            "remains a blocker/gap.",
        },
        "classification": {
            "resolved_in_wave15": resolved_this_wave,
            "remaining": remaining,
            "remaining_blockers": [
                finding_id
                for finding_id in remaining
                if finding_id != "PRODUCT-INTEGRATION-001"
            ],
            "remaining_gaps": ["PRODUCT-INTEGRATION-001"],
            "status_by_finding": coverage,
            "verification_status_counts": statuses,
            "matrix_row_count": len(rows),
            "matrix_consistent": matrix_consistent,
            "product_value_materialized_rows": 0,
            "scientifically_validated_rows": 0,
        },
        "wave14_evidence_integrity": {
            "directory": str(WAVE14_DIR.relative_to(ROOT)),
            "expected_sha256": WAVE14_EVIDENCE_SHA256,
            "checks": next(
                check
                for check in checks
                if check["name"] == "wave14_evidence_immutable"
            ),
        },
        "wave14_report_regeneration": _wave14_regeneration(
            baseline, current_wave14
        ),
        "stored_evidence_recheck": next(
            check for check in checks if check["name"] == "stored_evidence_recheck"
        ),
        "provenance_matrix": rows,
        "provenance_matrix_columns": [
            "finding_ids",
            "consumer_object",
            "consumer_fields",
            "stored_sf1b_source_field",
            "transformation",
            "verification_status",
            "stored_value_present",
            "product_value_materialized",
            "scientifically_validated",
            "scientific_authority_required",
            "must_not_invent",
            "closure_gate",
            "evidence",
        ],
        "synthetic_checks": checks,
        "synthetic_check_counts": {
            "total": len(checks),
            "passed": sum(1 for check in checks if check.get("passed")),
            "failed": sum(1 for check in checks if not check.get("passed")),
        },
        "source_hashes": {
            relative: _sha256_file(ROOT / relative)
            for relative in list(KEY_CONTRACT_SOURCES)
            + [
                BRIDGE_TEST,
                "tools/r7/audit_sf1b_sf1c_data_contract.py",
                "tools/r7/audit_sf1b_sf1c_data_contract_wave15.py",
                CONNECTOR,
            ]
            + list(SHARED_EXECUTION_SOURCE_PINS)
            + list(WAVE15_TEST_PINS)
        },
        "residual_risks": residual_risks,
        "no_real_execution_statement": (
            "Wave 15 Agent A performed no real scoring, no SP-1C execution, "
            "no docking, no CASF evaluation, no native-extension or molecular "
            "computation, no contributor-interface network operation and no "
            "worker invocation. No real product bridge object was built. The "
            "only checks are synthetic contract/digest transformations and "
            "read-only audits of source and stored evidence."
        ),
        "verification_scope": (
            "Synthetic contract checks verify schema names, field presence, "
            "identity/transformation sensitivity and no-silent-default "
            "properties. They do not materialize real product objects, do not "
            "prove scientific validity and do not approve SF-1C."
        ),
    }
    return report


def write_matrix_tsv(rows: list[dict[str, Any]], destination: Path) -> None:
    import csv

    destination.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "finding_ids",
        "consumer_object",
        "consumer_fields",
        "stored_sf1b_source_field",
        "transformation",
        "verification_status",
        "stored_value_present",
        "product_value_materialized",
        "scientifically_validated",
        "scientific_authority_required",
        "must_not_invent",
        "closure_gate",
        "evidence",
    ]
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    field: (
                        "; ".join(str(value) for value in row[field])
                        if isinstance(row[field], list)
                        else str(row[field]).lower()
                        if isinstance(row[field], bool)
                        else row[field]
                    )
                    for field in fields
                }
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default=str(
            ROOT / "r7-evidence/r7-wave15-agent-a-data-contract/audit-report.json"
        ),
        help="Audit report path, or '-' for stdout.",
    )
    parser.add_argument(
        "--matrix-tsv",
        default=str(
            ROOT
            / "r7-evidence/r7-wave15-agent-a-data-contract/provenance-matrix.tsv"
        ),
        help="Provenance matrix TSV path.",
    )
    parser.add_argument(
        "--no-matrix",
        action="store_true",
        help="Do not write the provenance matrix TSV.",
    )
    parser.add_argument(
        "--allow-failures",
        action="store_true",
        help="Write the report and exit 0 even if a synthetic check fails.",
    )
    args = parser.parse_args()
    report = build_report()
    if not args.no_matrix:
        write_matrix_tsv(report["provenance_matrix"], Path(args.matrix_tsv))
    encoded = json.dumps(report, indent=2, sort_keys=False) + "\n"
    if args.out == "-":
        print(encoded)
    else:
        destination = Path(args.out)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(encoded, encoding="utf-8")
    counts = report["synthetic_check_counts"]
    print(
        f"rows={report['classification']['matrix_row_count']} "
        f"checks={counts['passed']}/{counts['total']} "
        f"resolved_in_wave15={len(report['classification']['resolved_in_wave15'])} "
        f"remaining={len(report['classification']['remaining'])}"
    )
    if counts["failed"] and not args.allow_failures:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
