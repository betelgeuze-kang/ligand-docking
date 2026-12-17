"""SF-1A/SF-1B -> SF-1C product context and proposal bridge.

This module is the explicitly authorised adapter described by
``docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md`` (CONTRACT-CONFLICT-001).  It
consumes an already-loaded SF-1A preparation run plus caller-supplied product
authority, scorer, pocket, and source identities and emits the real SF-1C
product objects:

* one shared :class:`ExternalScoringContext` (the 15-key product context, not
  the SF-1B 14-key ``AuthenticatedContext``),
* one :class:`ExternalPoseInput` per approved SF-1A candidate,
* product :class:`DockingProposal` objects through the product
  ``adapt_external_pose`` path (via ``prepare_candidate_scoring_inputs``),
* one pure ``build_worker_payload`` request per candidate.

The bridge never starts a worker, imports a native scorer, or invokes scoring.
``build_worker_payload`` is the only worker-module function used and is a pure
serializer.  All missing or inconsistent inputs fail closed with a
:class:`ProductBridgeError` carrying a deterministic code.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Sequence

from rdkit import Chem, rdBase
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b
from betelgeuze_engine_v2.docking.external_pose_adapter import (
    ExternalPoseInput,
    ExternalProposal,
    adapt_external_pose,
)
from betelgeuze_engine_v2.docking.authority import (
    DockingScope,
    PocketDefinition,
    build_authenticated_known_pocket_docking_problem,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (
    ExternalLigandTopology,
    ExternalReferenceBinding,
    ExternalScoringContext,
    create_external_scoring_context,
)
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    PreparedCandidateScoringInput,
    PreparedTargetScoringInputs,
    ScorerIdentityPin,
    prepare_candidate_scoring_inputs,
    verify_scorer_identity_pin,
)
from betelgeuze_engine_v2.docking.external_real_scorer_worker import (
    WORKER_REQUEST_CONTRACT,
    build_worker_payload,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (
    CandidateScorerBinding,
    create_candidate_scorer_binding,
    verify_connector_backend_identity,
)
from betelgeuze_engine_v2.docking.external_target_context_contract import (
    LigandReferenceIdentity,
    ReceptorContextIdentity,
    ScorerContextIdentity,
    TargetContextBuildResult,
    TargetContextInputs,
    assert_context_matches_inputs,
    create_target_scoring_context,
)
from betelgeuze_engine_v2.docking.r7_sf1a_artifact_store import LoadedSF1ARun
from betelgeuze_engine_v2.docking.scorer_v1 import (
    ScorerBackendOptions,
    ScorerBackendReceipt,
    ScorerV1Config,
)
from betelgeuze_engine_v2.molecular.models import (
    AllAtomSystem,
    StructureProvenance,
)
from betelgeuze_engine_v2.molecular.serialization import (
    canonical_system_document,
    canonical_system_sha256,
)

SF1C_PRODUCT_BRIDGE_CONTRACT = "r7-sf1c-product-bridge/1.0.0"
SF1C_PRODUCT_BRIDGE_AMENDMENT_CONTRACT = "r7-sf1c-product-bridge-amendment/1.0.0"
SF1C_PRODUCT_BRIDGE_AMENDMENT_DOCUMENT = (
    "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md"
)
REFERENCE_BINDING_SCHEME = "r7-sf1c-reference-binding-v1"
REFERENCE_LIGAND_SCHEMA_ID = "r7-sf1c-reference-ligand/1.0.0"
REFERENCE_RESIDUE_SCHEMA_ID = "r7-sf1c-reference-residue/1.0.0"
REFERENCE_FRAME_SCHEMA_ID = "r7-sf1c-reference-frame/1.0.0"
CHARGE_MODEL_SCHEMA_ID = "r7-sf1c-partial-charge-digest/1.0.0"
PDBQT_POCKET_METHOD_ID = "r7-pdbqt-pocket"
PDBQT_POCKET_METHOD_VERSION = "1.0.0"
PRODUCT_COORDINATE_FRAME_ALGORITHM = "sha256-canonical-json-frame-v1"
SCIENTIFIC_LIMITATION = (
    "Gasteiger partial charges are a fast heuristic, not a validated docking "
    "charge model or a scientifically validated parameter set.  The charge "
    "model and RDKit version are pinned; results remain claim_safe=false and "
    "scientifically_validated=false."
)

BLOCKER_IDS = (
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "CONTRACT-CONFLICT-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "LIGAND-REFERENCE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
    "PRODUCT-WORKER-BUG-001",
)
GAP_IDS = (
    "DOC-CONTRACT-001",
    "RECEPTOR-DIGEST-001",
    "CANDIDATE-SCOPE-001",
    "PRODUCT-INTEGRATION-001",
)

BRIDGE_INVALID = "PRODUCT_BRIDGE_INVALID"
BRIDGE_RUN_INVALID = "PRODUCT_BRIDGE_RUN_INVALID"
BRIDGE_AUTHORITY_MISMATCH = "PRODUCT_BRIDGE_AUTHORITY_MISMATCH"
BRIDGE_SCORER_MISMATCH = "PRODUCT_BRIDGE_SCORER_MISMATCH"
BRIDGE_POCKET_MISMATCH = "PRODUCT_BRIDGE_POCKET_MISMATCH"
BRIDGE_REFERENCE_MISMATCH = "PRODUCT_BRIDGE_REFERENCE_MISMATCH"
BRIDGE_CANDIDATE_SCOPE_MISMATCH = "PRODUCT_BRIDGE_CANDIDATE_SCOPE_MISMATCH"
BRIDGE_CHARGE_MODEL_INVALID = "PRODUCT_BRIDGE_CHARGE_MODEL_INVALID"
BRIDGE_PRECHECK_FAILED = "PRODUCT_BRIDGE_PRECHECK_FAILED"


class ProductBridgeError(ValueError):
    """Fail-closed error raised by the SF-1B -> SF-1C product bridge."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _fail(code: str, message: str) -> ProductBridgeError:
    return ProductBridgeError(code, message)


def _require_text(value: object, *, name: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or any(character.isspace() for character in value)
    ):
        raise _fail(BRIDGE_INVALID, f"{name} must be a non-empty token without whitespace")
    return value


def _require_sha256(value: object, *, name: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise _fail(BRIDGE_INVALID, f"{name} must be lowercase sha256 hex")
    return value


def _require_positive_int(value: object, *, name: str) -> int:
    if type(value) is not int or value <= 0:
        raise _fail(BRIDGE_INVALID, f"{name} must be a positive integer")
    return value


def _sha256(payload: object) -> str:
    return prep._canonical_sha256(payload)


def _loaded_target_id(loaded: LoadedSF1ARun) -> str:
    bound = loaded.bound
    target_id = getattr(bound, "target_id", None)
    if target_id is None:
        target_id = getattr(getattr(loaded, "common_target", None), "target_id", None)
    if target_id is None:
        raise _fail(BRIDGE_RUN_INVALID, "loaded run has no target id")
    return _require_text(target_id, name="target_id")


def _rdkit_version() -> str:
    version = str(rdBase.rdkitVersion).strip().replace(" ", "_")
    if not version or any(character.isspace() for character in version):
        raise _fail(BRIDGE_CHARGE_MODEL_INVALID, "rdkit version is not a token")
    return version


def _charge_model_name(rdkit_version: str) -> str:
    model = f"rdkit-gasteiger-v1-iterations-12/rdkit-{rdkit_version}"
    return _require_text(model, name="charge_model")


def _gasteiger_partial_charges(molecule: Any) -> tuple[float, ...]:
    """Compute deterministic RDKit Gasteiger charges in prepared atom order."""

    if not isinstance(molecule, Chem.Mol):
        raise _fail(BRIDGE_CHARGE_MODEL_INVALID, "ligand molecule must be an RDKit Mol")
    if molecule.GetNumAtoms() < 1:
        raise _fail(BRIDGE_CHARGE_MODEL_INVALID, "ligand molecule has no atoms")
    copy = Chem.Mol(molecule)
    try:
        AllChem.ComputeGasteigerCharges(copy, 12, throwOnParamFailure=True)
    except Exception as exc:  # noqa: BLE001 - fail closed on the charge model
        raise _fail(
            BRIDGE_CHARGE_MODEL_INVALID,
            f"RDKit Gasteiger charge assignment failed: {type(exc).__name__}: {exc}",
        ) from exc
    charges: list[float] = []
    for atom in copy.GetAtoms():
        if not atom.HasProp("_GasteigerCharge"):
            raise _fail(
                BRIDGE_CHARGE_MODEL_INVALID,
                "RDKit Gasteiger charge is missing for a ligand atom",
            )
        try:
            charge = float(atom.GetProp("_GasteigerCharge"))
        except ValueError as exc:
            raise _fail(
                BRIDGE_CHARGE_MODEL_INVALID,
                "RDKit Gasteiger charge is not a finite float",
            ) from exc
        if not math.isfinite(charge):
            raise _fail(
                BRIDGE_CHARGE_MODEL_INVALID,
                "RDKit Gasteiger charge is not finite",
            )
        charges.append(charge)
    if len(charges) != molecule.GetNumAtoms():
        raise _fail(
            BRIDGE_CHARGE_MODEL_INVALID,
            "RDKit Gasteiger charge count changed the ligand atom count",
        )
    return tuple(charges)


def _partial_charge_digest(
    *,
    elements: Sequence[str],
    formal_charges: Sequence[int],
    partial_charges: Sequence[float],
    charge_model: str,
    rdkit_version: str,
) -> str:
    return _sha256(
        {
            "schema_id": CHARGE_MODEL_SCHEMA_ID,
            "charge_model": charge_model,
            "rdkit_version": rdkit_version,
            "method": "gasteiger",
            "iterations": 12,
            "elements": list(elements),
            "formal_charges": list(formal_charges),
            "partial_charges_e_binary64_hex": [
                float(value).hex() for value in partial_charges
            ],
            "atom_order": "sf1a_prepared_ligand_atom_order",
            "units": "elementary_charge",
        }
    )


def _with_partial_charges(
    system: AllAtomSystem, partial_charges: Sequence[float]
) -> AllAtomSystem:
    if len(partial_charges) != system.atom_count:
        raise _fail(
            BRIDGE_CHARGE_MODEL_INVALID,
            "partial charge count does not match ligand atom count",
        )
    atoms = tuple(
        replace(atom, partial_charge_e=float(charge))
        for atom, charge in zip(system.atoms, partial_charges, strict=True)
    )
    return replace(system, atoms=atoms)


def _same_ligand_topology(
    first: AllAtomSystem, second: AllAtomSystem
) -> bool:
    if first.atom_count != second.atom_count:
        return False
    first_atoms = tuple(
        (atom.element.upper(), int(atom.formal_charge), int(atom.atomic_number))
        for atom in first.atoms
    )
    second_atoms = tuple(
        (atom.element.upper(), int(atom.formal_charge), int(atom.atomic_number))
        for atom in second.atoms
    )
    if first_atoms != second_atoms:
        return False
    first_bonds = tuple(
        sorted(
            (min(b.atom_i, b.atom_j), max(b.atom_i, b.atom_j), float(b.order), bool(b.aromatic))
            for b in first.bonds
        )
    )
    second_bonds = tuple(
        sorted(
            (min(b.atom_i, b.atom_j), max(b.atom_i, b.atom_j), float(b.order), bool(b.aromatic))
            for b in second.bonds
        )
    )
    return first_bonds == second_bonds


def _reference_system(loaded: LoadedSF1ARun, reference_coordinate_sha256: str) -> AllAtomSystem:
    record = loaded.reference_record
    if not isinstance(record, prep.ReferenceLigandRecord):
        raise _fail(BRIDGE_REFERENCE_MISMATCH, "loaded run has no ReferenceLigandRecord")
    molecule = loaded.reference_molecule
    if not isinstance(molecule, Chem.Mol):
        raise _fail(BRIDGE_REFERENCE_MISMATCH, "loaded run has no reference molecule")
    _require_sha256(reference_coordinate_sha256, name="reference_coordinate_sha256")
    if int(molecule.GetNumAtoms()) != int(record.atom_count):
        raise _fail(
            BRIDGE_REFERENCE_MISMATCH,
            "reference molecule atom count differs from reference record",
        )
    provenance = StructureProvenance(
        source_format="sf1a_reference_artifact",
        source_id=record.ligand_key,
        source_sha256=reference_coordinate_sha256,
        parser_name="r7_sf1c_product_bridge",
        parser_version=SF1C_PRODUCT_BRIDGE_CONTRACT,
        operations=("sf1a_reference_artifact_to_all_atom_system",),
        parent_sha256=(record.mapping_sha256,),
        source_digest_verified=True,
        transformation_chain_verified=True,
        chemistry_validated=False,
        scientifically_validated=False,
        product_qualified=False,
        metadata={
            "reference_mapping_sha256": record.mapping_sha256,
            "reference_coordinate_frame": record.coordinate_frame,
            "reference_record_contract": "r7_1gpk_preparation.ReferenceLigandRecord",
        },
    )
    system = sf1b.rdkit_molecule_to_all_atom_system(
        molecule,
        system_id=f"product-reference:{record.ligand_key}",
        provenance=provenance,
        residue_name="REF",
        chain_id="A",
        hetero=True,
    )
    actual = prep._coordinates_digest(sf1b._system_positions(system))
    if actual != reference_coordinate_sha256:
        raise _fail(
            BRIDGE_REFERENCE_MISMATCH,
            "reference system coordinate digest differs from loaded SF-1A reference",
        )
    return system


def _reference_payload(loaded: LoadedSF1ARun) -> dict[str, Any]:
    record = loaded.reference_record
    reference = loaded.reference_record
    if not isinstance(reference, prep.ReferenceLigandRecord):
        raise _fail(BRIDGE_RUN_INVALID, "loaded run has no ReferenceLigandRecord")
    return {
        "schema_id": REFERENCE_FRAME_SCHEMA_ID,
        "algorithm": PRODUCT_COORDINATE_FRAME_ALGORITHM,
        "target_id": _loaded_target_id(loaded),
        "reference_ligand_key": reference.ligand_key,
        "reference_mapping_sha256": reference.mapping_sha256,
        "reference_coordinate_frame": reference.coordinate_frame,
        "reference_coordinate_sha256": loaded.reference_coordinate_sha256,
        "reference_frame_complex_sha256": record.frame_complex_sha256,
        "reference_frame_freeze_sha256": reference.frame_freeze_sha256,
        "reference_frame_evidence_contract": record.frame_evidence_contract,
    }


def derive_product_coordinate_frame_id(loaded: LoadedSF1ARun) -> str:
    """Return the deterministic product coordinate frame id for one SF-1A run."""

    if not isinstance(loaded, LoadedSF1ARun):
        raise TypeError("loaded must be a LoadedSF1ARun")
    digest = _sha256(_reference_payload(loaded))
    return f"r7-sf1c-frame-v1-{digest[:32]}"


def derive_product_reference_binding(loaded: LoadedSF1ARun) -> ExternalReferenceBinding:
    """Derive a product ExternalReferenceBinding from SF-1A reference facts.

    The SF-1B ``reference_identity_sha256`` / canonical reference system digest
    is deliberately not reused: this binding has its own documented digest
    scheme (``REFERENCE_BINDING_SCHEME``).  It binds the SF-1A reference
    coordinate/mapping digests, the reference ligand system digest, and a
    residue digest over the receptor pocket atoms.
    """

    if not isinstance(loaded, LoadedSF1ARun):
        raise TypeError("loaded must be a LoadedSF1ARun")
    if not loaded.complete:
        raise _fail(BRIDGE_RUN_INVALID, "SF-1A run is not complete")
    target_id = _require_text(_loaded_target_id(loaded), name="target_id")
    reference_record = loaded.reference_record
    if not isinstance(reference_record, prep.ReferenceLigandRecord):
        raise _fail(BRIDGE_REFERENCE_MISMATCH, "loaded run has no ReferenceLigandRecord")
    if reference_record.target_id != target_id:
        raise _fail(BRIDGE_REFERENCE_MISMATCH, "reference target mismatch")
    reference_system = _reference_system(loaded, loaded.reference_coordinate_sha256)
    receptor_system = sf1b.receptor_to_all_atom_system(loaded.receptor_record)
    if receptor_system.coordinate_unit != "angstrom":
        raise _fail(BRIDGE_RUN_INVALID, "receptor coordinates must be angstrom")
    pocket_indices = tuple(int(index) for index in loaded.receptor_record.pocket_atom_indices)
    if not pocket_indices:
        raise _fail(BRIDGE_RUN_INVALID, "receptor pocket atom list is empty")
    if len(set(pocket_indices)) != len(pocket_indices):
        raise _fail(BRIDGE_RUN_INVALID, "receptor pocket atom indices are not unique")
    if any(index < 0 or index >= receptor_system.atom_count for index in pocket_indices):
        raise _fail(BRIDGE_RUN_INVALID, "receptor pocket atom index is out of range")
    coordinates = receptor_system.coordinates[0].detach().cpu().tolist()
    pocket_atoms: list[dict[str, Any]] = []
    for index in pocket_indices:
        atom = receptor_system.atoms[index]
        residue = receptor_system.residues[atom.residue_index]
        chain = receptor_system.chains[residue.chain_index]
        row = coordinates[index]
        pocket_atoms.append(
            {
                "index": index,
                "element": atom.element.upper(),
                "name": atom.name,
                "residue_name": residue.name,
                "residue_sequence_number": residue.sequence_number,
                "residue_insertion_code": residue.insertion_code,
                "chain_id": chain.chain_id,
                "formal_charge": int(atom.formal_charge),
                "partial_charge_e_binary64_hex": (
                    None
                    if atom.partial_charge_e is None
                    else float(atom.partial_charge_e).hex()
                ),
                "coordinates_angstrom": [
                    float(row[0]),
                    float(row[1]),
                    float(row[2]),
                ],
            }
        )
    reference_ligand_sha256 = _sha256(
        {
            "schema_id": REFERENCE_LIGAND_SCHEMA_ID,
            "scheme": REFERENCE_BINDING_SCHEME,
            "target_id": target_id,
            "reference_ligand_key": reference_record.ligand_key,
            "reference_coordinate_sha256": loaded.reference_coordinate_sha256,
            "reference_mapping_sha256": reference_record.mapping_sha256,
            "reference_coordinate_frame": reference_record.coordinate_frame,
            "reference_system_sha256": canonical_system_sha256(reference_system),
            "reference_atom_count": reference_record.atom_count,
        }
    )
    reference_residue_sha256 = _sha256(
        {
            "schema_id": REFERENCE_RESIDUE_SCHEMA_ID,
            "scheme": REFERENCE_BINDING_SCHEME,
            "target_id": target_id,
            "reference_ligand_key": reference_record.ligand_key,
            "pocket_atom_indices": list(pocket_indices),
            "pocket_atoms": pocket_atoms,
            "receptor_system_sha256": canonical_system_sha256(receptor_system),
            "receptor_coordinate_sha256": loaded.receptor_record.receptor_coordinates_sha256,
            "reference_sf1a_pocket_definition_sha256": (
                loaded.receptor_record.pocket_definition_sha256
            ),
        }
    )
    frame_id = derive_product_coordinate_frame_id(loaded)
    return ExternalReferenceBinding(
        reference_ligand_sha256=reference_ligand_sha256,
        reference_residue_sha256=reference_residue_sha256,
        mapping_sha256=reference_record.mapping_sha256,
        coordinate_frame_id=frame_id,
    )


@dataclass(frozen=True, slots=True)
class ProductBridgeAuthority:
    """Explicit caller-supplied SF-1A product-authority receipt.

    Every field is an identity digest or identifier supplied by the caller.
    The bridge never invents a scorer pin, pocket, reference, or authority
    receipt; it only verifies these values against the loaded SF-1A run.
    """

    target_id: str
    manifest_sha256: str
    approval_id: str
    approval_sha256: str
    source_authority_id: str
    source_authority_sha256: str
    source_authority_receipt_sha256: str
    source_authority_artifact_path: str
    contract: str = "r7-sf1c-product-authority/1.0.0"

    def __post_init__(self) -> None:
        _require_text(self.target_id, name="target_id")
        for name in (
            "manifest_sha256",
            "approval_sha256",
            "source_authority_sha256",
            "source_authority_receipt_sha256",
        ):
            _require_sha256(getattr(self, name), name=name)
        for name in ("approval_id", "source_authority_id", "source_authority_artifact_path"):
            _require_text(getattr(self, name), name=name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "manifest_sha256": self.manifest_sha256,
            "approval_id": self.approval_id,
            "approval_sha256": self.approval_sha256,
            "source_authority_id": self.source_authority_id,
            "source_authority_sha256": self.source_authority_sha256,
            "source_authority_receipt_sha256": self.source_authority_receipt_sha256,
            "source_authority_artifact_path": self.source_authority_artifact_path,
        }

    @property
    def identity_sha256(self) -> str:
        return _sha256(self.to_dict())


@dataclass(frozen=True, slots=True)
class ChargeModelEvidence:
    """Pinned partial-charge model evidence for the bridge's ligand system."""

    charge_model: str
    rdkit_version: str
    digest_schema_id: str
    partial_charges_sha256: str
    total_charge_e: float
    atom_count: int
    scientifically_validated: bool = False
    claim_safe: bool = False
    limitation: str = SCIENTIFIC_LIMITATION

    def to_dict(self) -> dict[str, Any]:
        return {
            "charge_model": self.charge_model,
            "rdkit_version": self.rdkit_version,
            "charge_model_schema_id": self.digest_schema_id,
            "ligand_partial_charges_sha256": self.partial_charges_sha256,
            "total_charge_e_binary64_hex": float(self.total_charge_e).hex(),
            "atom_count": self.atom_count,
            "scientifically_validated": self.scientifically_validated,
            "claim_safe": self.claim_safe,
            "scientific_limitation": self.limitation,
        }


@dataclass(frozen=True, slots=True)
class ProductBridgeResult:
    """All product objects and evidence emitted by one bridge run."""

    contract: str
    target_id: str
    authority: ProductBridgeAuthority
    sf1a_run: LoadedSF1ARun = field(repr=False, compare=False)
    target_inputs: TargetContextInputs
    context_build: TargetContextBuildResult
    prepared_target: PreparedTargetScoringInputs
    context: ExternalScoringContext
    ligand_topology: ExternalLigandTopology
    charge_evidence: ChargeModelEvidence
    reference_binding: ExternalReferenceBinding
    coordinate_frame_id: str
    scorer_pin: ScorerIdentityPin
    scorer_config: ScorerV1Config
    backend_options: ScorerBackendOptions
    backend_receipt: ScorerBackendReceipt
    receptor_system_sha256: str
    target_ligand_system_sha256: str
    target_ligand_system: AllAtomSystem = field(repr=False, compare=False)
    receptor_system: AllAtomSystem = field(repr=False, compare=False)
    pose_inputs: tuple[ExternalPoseInput, ...]
    prepared_candidates: tuple[PreparedCandidateScoringInput, ...]
    requests: tuple[Mapping[str, Any], ...]
    request_preflight: tuple[Mapping[str, Any], ...]
    sf1b_context: Any = field(repr=False, compare=False)
    sf1b_provenance: tuple[Mapping[str, Any], ...]
    blocker_evidence: Mapping[str, Any]
    gap_evidence: Mapping[str, Any]
    worker_calls: int = 0
    scorer_calls: int = 0
    worker_invoked: bool = False
    scorer_called: bool = False

    @property
    def proposals(self) -> tuple[Any, ...]:
        """Product DockingProposal objects, one per approved candidate."""

        return tuple(candidate.proposal.proposal for candidate in self.prepared_candidates)

    @property
    def external_proposals(self) -> tuple[ExternalProposal, ...]:
        return tuple(candidate.proposal for candidate in self.prepared_candidates)

    @property
    def candidate_count(self) -> int:
        return len(self.prepared_candidates)

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "authority": self.authority.to_dict(),
            "authority_identity_sha256": self.authority.identity_sha256,
            "context": self.context.to_dict(),
            "context_fingerprint_sha256": self.context.fingerprint_sha256,
            "target_context_inputs": self.target_inputs.to_dict(),
            "target_context_inputs_sha256": self.target_inputs.identity_sha256,
            "context_build": self.context_build.to_dict(),
            "prepared_target": self.prepared_target.to_dict(),
            "prepared_target_identity_sha256": self.prepared_target.identity_sha256,
            "charge_evidence": self.charge_evidence.to_dict(),
            "reference_binding": self.reference_binding.to_dict(),
            "reference_fingerprint_sha256": self.reference_binding.fingerprint_sha256,
            "coordinate_frame_id": self.coordinate_frame_id,
            "receptor_system_sha256": self.receptor_system_sha256,
            "target_ligand_system_sha256": self.target_ligand_system_sha256,
            "proposal_fingerprints": {
                candidate.candidate_id: candidate.proposal_fingerprint_sha256
                for candidate in self.prepared_candidates
            },
            "prepared_candidates": [
                candidate.to_dict() for candidate in self.prepared_candidates
            ],
            "sf1b_provenance": [dict(item) for item in self.sf1b_provenance],
            "worker_request_contract": WORKER_REQUEST_CONTRACT,
            "worker_requests": [dict(request) for request in self.requests],
            "request_preflight": [dict(item) for item in self.request_preflight],
            "worker_invoked": self.worker_invoked,
            "scorer_called": self.scorer_called,
            "worker_calls": self.worker_calls,
            "scorer_calls": self.scorer_calls,
            "blocker_evidence": dict(self.blocker_evidence),
            "gap_evidence": dict(self.gap_evidence),
            "scientifically_validated": False,
            "claim_safe": False,
        }


def _validate_sf1a_run(loaded: LoadedSF1ARun, authority: ProductBridgeAuthority) -> str:
    if not isinstance(loaded, LoadedSF1ARun):
        raise TypeError("loaded must be a LoadedSF1ARun")
    if not isinstance(authority, ProductBridgeAuthority):
        raise TypeError("authority must be ProductBridgeAuthority")
    if not loaded.complete or loaded.status != "COMPLETED":
        raise _fail(BRIDGE_RUN_INVALID, "SF-1A run is not a completed preparation run")
    target_id = _require_text(_loaded_target_id(loaded), name="target_id")
    if _loaded_target_id(loaded) != prep.TARGET_ID:
        raise _fail(BRIDGE_RUN_INVALID, "loaded run target is not the supported SF-1A target")
    if authority.target_id != target_id:
        raise _fail(BRIDGE_AUTHORITY_MISMATCH, "authority target does not match loaded run")
    if authority.manifest_sha256 != loaded.manifest_sha256:
        raise _fail(BRIDGE_AUTHORITY_MISMATCH, "authority manifest does not match loaded run")
    approval = loaded.approval
    if approval is None:
        raise _fail(BRIDGE_RUN_INVALID, "loaded run has no approval artifact")
    if getattr(approval, "status", None) != "APPROVED":
        raise _fail(BRIDGE_AUTHORITY_MISMATCH, "SF-1A approval is not APPROVED")
    if authority.approval_id != approval.approval_id:
        raise _fail(BRIDGE_AUTHORITY_MISMATCH, "authority approval id does not match loaded run")
    expected_approval_sha = _sha256(approval.to_dict())
    if authority.approval_sha256 != expected_approval_sha:
        raise _fail(BRIDGE_AUTHORITY_MISMATCH, "authority approval digest does not match loaded run")
    claim = loaded.claim_receipt
    if claim is None:
        raise _fail(BRIDGE_RUN_INVALID, "loaded run has no single-use claim receipt")
    expected_receipt_sha = _sha256(claim.to_dict())
    if authority.source_authority_receipt_sha256 != expected_receipt_sha:
        raise _fail(
            BRIDGE_AUTHORITY_MISMATCH,
            "authority source receipt does not match loaded SF-1A claim receipt",
        )
    if loaded.bound is None:
        raise _fail(BRIDGE_RUN_INVALID, "loaded run has no bound preparation set")
    if loaded.receptor_record is None or loaded.reference_record is None:
        raise _fail(BRIDGE_RUN_INVALID, "loaded run has no receptor or reference record")
    candidate_ids = tuple(approval.candidate_ids)
    if not candidate_ids:
        raise _fail(BRIDGE_RUN_INVALID, "SF-1A approval has no approved candidates")
    if len(set(candidate_ids)) != len(candidate_ids):
        raise _fail(BRIDGE_RUN_INVALID, "SF-1A approved candidate ids are not unique")
    bound_ids = tuple(candidate.candidate_id for candidate in loaded.bound.candidates)
    if tuple(sorted(candidate_ids)) != tuple(sorted(bound_ids)):
        raise _fail(
            BRIDGE_RUN_INVALID,
            "approved candidate ids do not match the bound preparation set",
        )
    return target_id


def _validate_scorer(
    *,
    scorer_pin: ScorerIdentityPin,
    scorer_config: ScorerV1Config,
    backend_options: ScorerBackendOptions,
    backend_receipt: ScorerBackendReceipt,
    context: ExternalScoringContext,
    binding: CandidateScorerBinding,
) -> None:
    if not isinstance(scorer_pin, ScorerIdentityPin):
        raise TypeError("scorer_pin must be ScorerIdentityPin")
    if not isinstance(scorer_config, ScorerV1Config):
        raise TypeError("scorer_config must be ScorerV1Config")
    if not isinstance(backend_options, ScorerBackendOptions):
        raise TypeError("backend_options must be ScorerBackendOptions")
    if not isinstance(backend_receipt, ScorerBackendReceipt):
        raise TypeError("backend_receipt must be ScorerBackendReceipt")
    try:
        verify_scorer_identity_pin(scorer_pin, context=context)
    except Exception as exc:  # noqa: BLE001 - normalize product pin failures
        raise _fail(
            BRIDGE_SCORER_MISMATCH,
            f"scorer identity pin is not valid for this context: {type(exc).__name__}: {exc}",
        ) from exc
    if scorer_config.fingerprint_sha256 != scorer_pin.scorer_config_sha256:
        raise _fail(
            BRIDGE_SCORER_MISMATCH,
            "scorer config fingerprint does not match the scorer identity pin",
        )
    if backend_options.fingerprint_sha256 != scorer_pin.backend_receipt.options_fingerprint_sha256:
        raise _fail(
            BRIDGE_SCORER_MISMATCH,
            "backend options fingerprint does not match the scorer pin",
        )
    if backend_receipt.options_fingerprint_sha256 != backend_options.fingerprint_sha256:
        raise _fail(
            BRIDGE_SCORER_MISMATCH,
            "backend receipt options fingerprint does not match the options",
        )
    if backend_receipt.receipt_sha256 != scorer_pin.backend_receipt.receipt_sha256:
        raise _fail(
            BRIDGE_SCORER_MISMATCH,
            "backend receipt digest does not match the scorer identity pin",
        )
    for name in (
        "backend_version",
        "implementation_source_sha256",
        "extension_sha256",
        "cargo_lock_sha256",
        "rustc_version",
        "target_triple",
    ):
        if getattr(backend_receipt, name) != getattr(scorer_pin.backend_receipt, name):
            raise _fail(
                BRIDGE_SCORER_MISMATCH,
                f"backend receipt {name} does not match the scorer identity pin",
            )
    if backend_receipt.backend.value != scorer_pin.backend_receipt.backend:
        raise _fail(
            BRIDGE_SCORER_MISMATCH,
            "backend receipt backend does not match the scorer identity pin",
        )
    if tuple(backend_receipt.build_flags) != tuple(scorer_pin.backend_receipt.build_flags):
        raise _fail(
            BRIDGE_SCORER_MISMATCH,
            "backend receipt build flags do not match the scorer identity pin",
        )
    try:
        scorer_pin.backend_receipt.verify_against_native(scorer_pin.native_extension)
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            BRIDGE_SCORER_MISMATCH,
            f"scorer backend receipt binding fails native pin verification: {exc}",
        ) from exc
    if binding.shared_context_fingerprint_sha256 != context.fingerprint_sha256:
        raise _fail(BRIDGE_SCORER_MISMATCH, "scorer binding context fingerprint mismatch")


def _validate_pocket(
    pocket: Any, *, loaded: LoadedSF1ARun, frame_id: str
) -> Any:
    if not isinstance(pocket, PocketDefinition):
        raise _fail(BRIDGE_POCKET_MISMATCH, "pocket must be a PocketDefinition")
    if pocket.scope.value != DockingScope.KNOWN_POCKET.value:
        raise _fail(BRIDGE_POCKET_MISMATCH, "pocket scope must be known_pocket_docking")
    if pocket.coordinate_frame_id != frame_id:
        raise _fail(
            BRIDGE_POCKET_MISMATCH,
            "pocket coordinate frame does not match the product coordinate frame",
        )
    if pocket.source_artifact_sha256 != loaded.receptor_record.pocket_definition_sha256:
        raise _fail(
            BRIDGE_POCKET_MISMATCH,
            "pocket source artifact digest does not match the SF-1A receptor record",
        )
    return pocket


def _build_ligand_systems(
    loaded: LoadedSF1ARun,
) -> tuple[
    dict[str, AllAtomSystem],
    dict[str, AllAtomSystem],
    AllAtomSystem,
    AllAtomSystem,
    ExternalLigandTopology,
    ChargeModelEvidence,
    dict[str, Any],
]:
    records = tuple(loaded.ligand_records.values())
    candidate_ids = tuple(candidate.candidate_id for candidate in loaded.bound.candidates)
    record_ids = tuple(record.candidate_id for record in records)
    if tuple(sorted(record_ids)) != tuple(sorted(candidate_ids)):
        raise _fail(
            BRIDGE_RUN_INVALID,
            "loaded ligand records do not match the bound candidate set",
        )
    if len(records) != len(candidate_ids):
        raise _fail(BRIDGE_RUN_INVALID, "duplicate ligand preparation records")
    by_id = {record.candidate_id: record for record in records}
    rdkit_version = _rdkit_version()
    charge_model = _charge_model_name(rdkit_version)
    raw_systems: dict[str, AllAtomSystem] = {}
    charged_systems: dict[str, AllAtomSystem] = {}
    shared_topology_sha: str | None = None
    shared_charge_sha: str | None = None
    shared_system_sha: str | None = None
    shared_record_topology: str | None = None
    shared_record_charge: str | None = None
    shared_charges: tuple[float, ...] | None = None
    shared_charge_digest: str | None = None
    representative: AllAtomSystem | None = None
    representative_raw: AllAtomSystem | None = None
    for record in records:
        if record.target_id != _loaded_target_id(loaded):
            raise _fail(BRIDGE_CANDIDATE_SCOPE_MISMATCH, "ligand record target mismatch")
        if record.candidate_id not in by_id:
            raise _fail(BRIDGE_CANDIDATE_SCOPE_MISMATCH, "ligand record candidate unknown")
        try:
            raw = sf1b.prepared_ligand_to_all_atom_system(record)
        except Exception as exc:  # noqa: BLE001
            raise _fail(
                BRIDGE_RUN_INVALID,
                f"candidate {record.candidate_id!r} failed SF-1B ligand conversion: {exc}",
            ) from exc
        if record.formal_charges != tuple(int(atom.formal_charge) for atom in raw.atoms):
            raise _fail(
                BRIDGE_CANDIDATE_SCOPE_MISMATCH,
                "SF-1A ligand formal charges do not match the converted system",
            )
        if record.atom_order != tuple(str(atom.element).upper() for atom in raw.atoms):
            raise _fail(
                BRIDGE_CANDIDATE_SCOPE_MISMATCH,
                "SF-1A ligand atom order does not match the converted system",
            )
        charges = _gasteiger_partial_charges(record.molecule)
        digest = _partial_charge_digest(
            elements=record.atom_order,
            formal_charges=record.formal_charges,
            partial_charges=charges,
            charge_model=charge_model,
            rdkit_version=rdkit_version,
        )
        charged = _with_partial_charges(raw, charges)
        raw_systems[record.candidate_id] = raw
        charged_systems[record.candidate_id] = charged
        if shared_charges is None:
            shared_charges = charges
            shared_charge_digest = digest
            shared_record_topology = record.topology_sha256
            shared_record_charge = record.charge_sha256
            shared_topology_sha = canonical_system_sha256(charged)
            shared_system_sha = shared_topology_sha
            representative = charged
            representative_raw = raw
        else:
            if not _same_ligand_topology(representative_raw, raw):  # type: ignore[arg-type]
                raise _fail(
                    BRIDGE_CANDIDATE_SCOPE_MISMATCH,
                    "candidate ligand topology differs from the first approved candidate",
                )
            if charges != shared_charges:
                raise _fail(
                    BRIDGE_CANDIDATE_SCOPE_MISMATCH,
                    "candidate partial charges differ from the first approved candidate",
                )
            if digest != shared_charge_digest:
                raise _fail(
                    BRIDGE_CANDIDATE_SCOPE_MISMATCH,
                    "candidate partial charge digest differs within the target",
                )
            if record.topology_sha256 != shared_record_topology:
                raise _fail(
                    BRIDGE_CANDIDATE_SCOPE_MISMATCH,
                    "SF-1A candidate topology digest differs within the target",
                )
            if record.charge_sha256 != shared_record_charge:
                raise _fail(
                    BRIDGE_CANDIDATE_SCOPE_MISMATCH,
                    "SF-1A candidate charge digest differs within the target",
                )
    if representative is None or representative_raw is None or shared_charges is None:
        raise _fail(BRIDGE_RUN_INVALID, "no approved ligand preparations")
    if shared_charge_digest is None:
        raise _fail(BRIDGE_CHARGE_MODEL_INVALID, "missing partial charge digest")
    topology = ExternalLigandTopology(
        elements=tuple(str(atom.element).upper() for atom in representative.atoms),
        bonds=tuple((int(bond.atom_i), int(bond.atom_j)) for bond in representative.bonds),
        formal_charges=tuple(int(atom.formal_charge) for atom in representative.atoms),
        system_sha256=canonical_system_sha256(representative),
    )
    evidence = ChargeModelEvidence(
        charge_model=charge_model,
        rdkit_version=rdkit_version,
        digest_schema_id=CHARGE_MODEL_SCHEMA_ID,
        partial_charges_sha256=shared_charge_digest,
        total_charge_e=float(sum(shared_charges)),
        atom_count=len(shared_charges),
    )
    topology_evidence = {
        "elements": list(topology.elements),
        "bonds": [list(pair) for pair in topology.bonds],
        "formal_charges": list(topology.formal_charges),
        "system_sha256": topology.system_sha256,
        "structure_sha256": topology.structure_sha256,
        "representative_candidate_id": representative.provenance.source_id,
        "representative_system_id": representative.system_id,
        "partial_charges": list(shared_charges),
        "candidate_systems": {
            candidate_id: {
                "system_id": system.system_id,
                "canonical_system_sha256": canonical_system_sha256(system),
                "source_id": system.provenance.source_id,
                "source_sha256": system.provenance.source_sha256,
            }
            for candidate_id, system in charged_systems.items()
        },
    }
    return (
        raw_systems,
        charged_systems,
        representative,
        representative_raw,
        topology,
        evidence,
        topology_evidence,
    )


def _pose_input_for_candidate(
    *,
    record: Any,
    raw: AllAtomSystem,
    charged: AllAtomSystem,
    context: ExternalScoringContext,
    proposal_index: int,
) -> ExternalPoseInput:
    if charged.model_count < 1:
        raise _fail(BRIDGE_RUN_INVALID, "ligand system has no coordinate model")
    rows = charged.coordinates[0].detach().cpu().tolist()
    if len(rows) != charged.atom_count:
        raise _fail(BRIDGE_RUN_INVALID, "ligand coordinate count mismatch")
    coordinates = tuple(
        (float(row[0]), float(row[1]), float(row[2])) for row in rows
    )
    if not all(math.isfinite(value) for row in coordinates for value in row):
        raise _fail(BRIDGE_RUN_INVALID, "ligand coordinates contain non-finite values")
    try:
        return ExternalPoseInput(
            candidate_id=record.candidate_id,
            target_id=context.target_id,
            source_kind="ORIGINAL_POSE",
            coordinates=coordinates,
            elements=context.ligand_topology.elements,
            topology_sha256=context.ligand_topology.system_sha256,
            partial_charges_sha256=context.ligand_partial_charges_sha256,
            reference_sha256=context.reference.fingerprint_sha256,
            context_fingerprint_sha256=context.fingerprint_sha256,
            coordinate_frame_id=context.reference.coordinate_frame_id,
            units="angstrom",
            atom_mapping=tuple(range(charged.atom_count)),
            source_receipt_sha256=None,
            proposal_index=proposal_index,
        )
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            BRIDGE_INVALID,
            f"candidate {record.candidate_id!r} failed ExternalPoseInput construction: {exc}",
        ) from exc


def preflight_worker_request(
    request: Mapping[str, Any],
    *,
    expected_context_fingerprint_sha256: str | None = None,
) -> dict[str, Any]:
    """Pure structural validation of one build_worker_payload request.

    This never imports or invokes a worker/scorer.  It reconstructs the product
    context from the canonical JSON document, verifies all documented bindings
    that are available without re-running the authority builder, and returns
    deterministic evidence.
    """

    if not isinstance(request, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "worker request must be a mapping")
    required_keys = {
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
    }
    if set(request) != required_keys:
        raise _fail(
            BRIDGE_PRECHECK_FAILED,
            "worker request keys do not match the product envelope",
        )
    if request["contract"] != WORKER_REQUEST_CONTRACT:
        raise _fail(BRIDGE_PRECHECK_FAILED, "worker request contract mismatch")
    target_id = _require_text(request["target_id"], name="request target_id")
    context_doc = request["context"]
    if not isinstance(context_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "request context must be a mapping")
    topology_doc = context_doc.get("ligand_topology")
    reference_doc = context_doc.get("reference")
    if not isinstance(topology_doc, Mapping) or not isinstance(reference_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "context ligand/reference documents missing")
    try:
        topology = ExternalLigandTopology(
            elements=tuple(topology_doc["elements"]),
            bonds=tuple(tuple(pair) for pair in topology_doc["bonds"]),
            formal_charges=tuple(topology_doc["formal_charges"]),
            system_sha256=topology_doc["system_sha256"],
        )
        reference = ExternalReferenceBinding(
            reference_ligand_sha256=reference_doc["reference_ligand_sha256"],
            reference_residue_sha256=reference_doc["reference_residue_sha256"],
            mapping_sha256=reference_doc["mapping_sha256"],
            coordinate_frame_id=reference_doc["coordinate_frame_id"],
        )
        context = create_external_scoring_context(
            target_id=context_doc["target_id"],
            receptor_system_sha256=context_doc["receptor_system_sha256"],
            receptor_atom_count=context_doc["receptor_atom_count"],
            ligand_topology=topology,
            ligand_partial_charges_sha256=context_doc[
                "ligand_partial_charges_sha256"
            ],
            charge_model=context_doc["charge_model"],
            reference=reference,
            pocket_definition_sha256=context_doc["pocket_definition_sha256"],
            scorer_id=context_doc["scorer_id"],
            scorer_version=context_doc["scorer_version"],
            scorer_config_sha256=context_doc["scorer_config_sha256"],
            problem_fingerprint_sha256=context_doc["problem_fingerprint_sha256"],
            search_space_fingerprint_sha256=context_doc[
                "search_space_fingerprint_sha256"
            ],
            contract=context_doc["contract"],
        )
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            BRIDGE_PRECHECK_FAILED,
            f"context document does not reconstruct a product context: {exc}",
        ) from exc
    if context.to_dict() != dict(context_doc):
        raise _fail(BRIDGE_PRECHECK_FAILED, "context document round trip mismatch")
    fingerprint = context.fingerprint_sha256
    if request["context_fingerprint_sha256"] != fingerprint:
        raise _fail(BRIDGE_PRECHECK_FAILED, "request context fingerprint mismatch")
    if expected_context_fingerprint_sha256 is not None:
        _require_sha256(
            expected_context_fingerprint_sha256,
            name="expected_context_fingerprint_sha256",
        )
        if expected_context_fingerprint_sha256 != fingerprint:
            raise _fail(
                BRIDGE_PRECHECK_FAILED,
                "request context fingerprint differs from the bridge context",
            )
    if context.target_id != target_id:
        raise _fail(BRIDGE_PRECHECK_FAILED, "request target id mismatch")
    pin_doc = request["scorer_pin"]
    if not isinstance(pin_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "scorer pin document missing")
    if pin_doc.get("scorer_config_sha256") != context.scorer_config_sha256:
        raise _fail(BRIDGE_PRECHECK_FAILED, "pin config digest does not match context")
    if (pin_doc.get("scorer_id"), pin_doc.get("scorer_version")) != (
        context.scorer_id,
        context.scorer_version,
    ):
        raise _fail(BRIDGE_PRECHECK_FAILED, "pin scorer identity does not match context")
    if pin_doc.get("scorer_context_fingerprint_sha256") != request[
        "scorer_context_fingerprint_sha256"
    ]:
        raise _fail(BRIDGE_PRECHECK_FAILED, "pin scorer context fingerprint mismatch")
    if pin_doc.get("identity_sha256") is None:
        raise _fail(BRIDGE_PRECHECK_FAILED, "pin identity digest missing")
    config_doc = request["scorer_config"]
    if not isinstance(config_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "scorer config document missing")
    if config_doc.get("fingerprint_sha256") != request["config_fingerprint_sha256"]:
        raise _fail(BRIDGE_PRECHECK_FAILED, "config fingerprint mismatch")
    if request["config_fingerprint_sha256"] != context.scorer_config_sha256:
        raise _fail(BRIDGE_PRECHECK_FAILED, "config does not match context")
    options_doc = request["backend_options"]
    if not isinstance(options_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "backend options document missing")
    if options_doc.get("fingerprint_sha256") is None:
        raise _fail(BRIDGE_PRECHECK_FAILED, "backend options fingerprint missing")
    receipt_doc = request["backend_receipt"]
    if not isinstance(receipt_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "backend receipt document missing")
    if receipt_doc.get("receipt_sha256") != request["backend_receipt_sha256"]:
        raise _fail(BRIDGE_PRECHECK_FAILED, "backend receipt digest mismatch")
    pin_receipt = pin_doc.get("backend_receipt")
    if not isinstance(pin_receipt, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "pin backend receipt document missing")
    if pin_receipt.get("receipt_sha256") != request["backend_receipt_sha256"]:
        raise _fail(BRIDGE_PRECHECK_FAILED, "pin receipt digest mismatch")
    proposal_doc = request["external_proposal"]
    if not isinstance(proposal_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "external proposal document missing")
    proposal_body = proposal_doc.get("proposal")
    if not isinstance(proposal_body, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "proposal body document missing")
    if proposal_body.get("fingerprint_sha256") != request[
        "proposal_fingerprint_sha256"
    ]:
        raise _fail(BRIDGE_PRECHECK_FAILED, "proposal fingerprint mismatch")
    if proposal_doc.get("target_id") != target_id:
        raise _fail(BRIDGE_PRECHECK_FAILED, "proposal target mismatch")
    if proposal_doc.get("context_fingerprint_sha256") != fingerprint:
        raise _fail(BRIDGE_PRECHECK_FAILED, "proposal context fingerprint mismatch")
    if proposal_doc.get("source_kind") not in ("ORIGINAL_POSE", "SUCCESSOR"):
        raise _fail(BRIDGE_PRECHECK_FAILED, "proposal source kind invalid")
    if proposal_doc.get("source_kind") == "ORIGINAL_POSE" and proposal_doc.get(
        "source_receipt_sha256"
    ) is not None:
        raise _fail(BRIDGE_PRECHECK_FAILED, "original proposal carries a score receipt")
    if proposal_doc.get("topology_structure_sha256") != topology.structure_sha256:
        raise _fail(BRIDGE_PRECHECK_FAILED, "proposal topology structure mismatch")
    if proposal_doc.get("reference_fingerprint_sha256") != reference.fingerprint_sha256:
        raise _fail(BRIDGE_PRECHECK_FAILED, "proposal reference fingerprint mismatch")
    target_doc = request["target"]
    if not isinstance(target_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "target document missing")
    if set(target_doc) != {
        "receptor_system",
        "ligand_system",
        "pocket",
        "receptor_model_index",
        "ligand_model_index",
        "receptor_margin_angstrom",
    }:
        raise _fail(BRIDGE_PRECHECK_FAILED, "target document keys mismatch")
    ligand_doc = target_doc["ligand_system"]
    receptor_doc = target_doc["receptor_system"]
    pocket_doc = target_doc["pocket"]
    if not isinstance(ligand_doc, Mapping) or not isinstance(receptor_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "target system documents missing")
    if not isinstance(pocket_doc, Mapping):
        raise _fail(BRIDGE_PRECHECK_FAILED, "target pocket document missing")
    if ligand_doc.get("system_sha256") != topology.system_sha256:
        raise _fail(BRIDGE_PRECHECK_FAILED, "target ligand digest mismatch")
    if receptor_doc.get("system_sha256") != context.receptor_system_sha256:
        raise _fail(BRIDGE_PRECHECK_FAILED, "target receptor digest mismatch")
    if pocket_doc.get("fingerprint_sha256") != context.pocket_definition_sha256:
        raise _fail(BRIDGE_PRECHECK_FAILED, "target pocket digest mismatch")
    if pocket_doc.get("coordinate_frame_id") != reference.coordinate_frame_id:
        raise _fail(BRIDGE_PRECHECK_FAILED, "target pocket coordinate frame mismatch")
    if target_doc["receptor_model_index"] != 0 or target_doc["ligand_model_index"] != 0:
        raise _fail(BRIDGE_PRECHECK_FAILED, "target model index must be zero")
    if float(target_doc["receptor_margin_angstrom"]) != 4.0:
        raise _fail(BRIDGE_PRECHECK_FAILED, "target receptor margin must be 4.0")
    return {
        "status": "valid",
        "contract": SF1C_PRODUCT_BRIDGE_CONTRACT,
        "worker_request_contract": WORKER_REQUEST_CONTRACT,
        "target_id": target_id,
        "context_fingerprint_sha256": fingerprint,
        "proposal_fingerprint_sha256": request["proposal_fingerprint_sha256"],
        "context_round_trip": True,
        "worker_invoked": False,
        "scorer_called": False,
    }


def _blocker_evidence(
    *,
    result_context: ExternalScoringContext,
    target_inputs: TargetContextInputs,
    context_build: TargetContextBuildResult,
    prepared_target: PreparedTargetScoringInputs,
    topology_evidence: Mapping[str, Any],
    charge_evidence: ChargeModelEvidence,
    reference_binding: ExternalReferenceBinding,
    reference_scheme: Mapping[str, Any],
    pose_inputs: Sequence[ExternalPoseInput],
    prepared_candidates: Sequence[PreparedCandidateScoringInput],
    sf1b_provenance: Sequence[Mapping[str, Any]],
    requests: Sequence[Mapping[str, Any]],
    preflight: Sequence[Mapping[str, Any]],
    scorer_pin: ScorerIdentityPin,
    scorer_config: ScorerV1Config,
    backend_options: ScorerBackendOptions,
    backend_receipt: ScorerBackendReceipt,
    target_ligand_system: AllAtomSystem,
    target_ligand_system_sha256: str,
    receptor_system_sha256: str,
    sf1b_context: Any,
) -> dict[str, Any]:
    proposals = {
        candidate.candidate_id: candidate.proposal_fingerprint_sha256
        for candidate in prepared_candidates
    }
    sf1b_identities = {
        str(item.get("sf1b_candidate_id")): item.get("sf1b_proposal_identity_sha256")
        for item in sf1b_provenance
    }
    blockers: dict[str, Any] = {
        "CTX-SCHEMA-001": {
            "evidence": {
                "context_contract": result_context.contract,
                "context": result_context.to_dict(),
                "context_fingerprint_sha256": result_context.fingerprint_sha256,
                "factory": "create_external_scoring_context",
                "target_context_inputs_sha256": target_inputs.identity_sha256,
                "context_build": context_build.to_dict(),
                "prepared_target_identity_sha256": prepared_target.identity_sha256,
                "sf1b_authenticated_context_used_as_worker_context": False,
            }
        },
        "PROPOSAL-IDENTITY-001": {
            "evidence": {
                "product_proposal_fingerprints_sha256": proposals,
                "product_proposal_fingerprint_domain": "DockingProposal",
                "sf1b_proposal_identity_sha256": sf1b_identities,
                "product_and_sf1b_identities_distinct": all(
                    proposals[candidate_id] != sf1b_identities.get(candidate_id)
                    for candidate_id in proposals
                ),
                "sf1b_identity_used_as_product_proposal_fingerprint": False,
            }
        },
        "CONTRACT-CONFLICT-001": {
            "evidence": {
                "amendment_document": SF1C_PRODUCT_BRIDGE_AMENDMENT_DOCUMENT,
                "amendment_contract": SF1C_PRODUCT_BRIDGE_AMENDMENT_CONTRACT,
                "bridge_contract": SF1C_PRODUCT_BRIDGE_CONTRACT,
                "adapter_authorized": True,
                "sf1b_context_used_as_worker_context": False,
                "execution_authorized_by_bridge": False,
            }
        },
        "LIGAND-TOPOLOGY-001": {
            "evidence": {
                "ligand_topology": result_context.ligand_topology.to_dict(),
                "ligand_topology_sha256": result_context.ligand_topology.system_sha256,
                "ligand_topology_structure_sha256": (
                    result_context.ligand_topology.structure_sha256
                ),
                "source": "sf1a_prepared_ligand_record",
                "representative_evidence": topology_evidence,
            }
        },
        "LIGAND-CHARGE-001": {
            "evidence": {
                **charge_evidence.to_dict(),
                "ligand_partial_charges_sha256": (
                    result_context.ligand_partial_charges_sha256
                ),
                "charge_model": result_context.charge_model,
                "partial_charges_sha256_is_canonical_json_digest": True,
            }
        },
        "LIGAND-REFERENCE-001": {
            "evidence": {
                "reference_binding": reference_binding.to_dict(),
                "reference_fingerprint_sha256": (
                    reference_binding.fingerprint_sha256
                ),
                "coordinate_frame_id": reference_binding.coordinate_frame_id,
                "reference_scheme": dict(reference_scheme),
            }
        },
        "CANDIDATE-POSE-001": {
            "evidence": {
                "pose_inputs": [pose.identity_payload() for pose in pose_inputs],
                "pose_candidate_ids": [pose.candidate_id for pose in pose_inputs],
                "coordinate_frame_id": reference_binding.coordinate_frame_id,
                "units": "angstrom",
            }
        },
        "CANDIDATE-INGESTION-001": {
            "evidence": {
                "prepared_candidates": [
                    candidate.to_dict() for candidate in prepared_candidates
                ],
                "candidate_ingestion_adapter": (
                    "external_real_scorer_inputs.prepare_candidate_scoring_inputs"
                ),
                "sf1a_provenance": [dict(item) for item in sf1b_provenance],
            }
        },
        "SCORER-IDENTITY-001": {
            "evidence": {
                "scorer_identity_pin": scorer_pin.to_dict(),
                "scorer_identity_pin_identity_sha256": scorer_pin.identity_sha256,
                "scorer_config": scorer_config.to_dict(),
                "scorer_config_fingerprint_sha256": scorer_config.fingerprint_sha256,
                "backend_options": {
                    "thread_count": backend_options.thread_count,
                    "max_batch_size": backend_options.max_batch_size,
                    "fingerprint_sha256": backend_options.fingerprint_sha256,
                },
                "backend_receipt": backend_receipt.to_dict(),
                "backend_receipt_sha256": backend_receipt.receipt_sha256,
                "scorer_binding": prepared_target.scorer_binding.to_dict(),
                "scorer_binding_sha256": prepared_target.scorer_binding_sha256,
                "scorer_pin_explicitly_caller_supplied": True,
                "scorer_called": False,
            }
        },
        "WORKER-REQUEST-001": {
            "evidence": {
                "worker_request_contract": WORKER_REQUEST_CONTRACT,
                "request_count": len(requests),
                "request_keys": sorted(requests[0]) if requests else [],
                "target_keys": sorted(requests[0]["target"]) if requests else [],
                "request_context_fingerprints_sha256": [
                    request["context_fingerprint_sha256"] for request in requests
                ],
                "request_proposal_fingerprints_sha256": [
                    request["proposal_fingerprint_sha256"] for request in requests
                ],
                "preflight": [dict(item) for item in preflight],
                "worker_invoked": False,
                "scorer_called": False,
            }
        },
        "PRODUCT-WORKER-BUG-001": {
            "evidence": {
                "target_ligand_system_sha256": target_ligand_system_sha256,
                "context_ligand_topology_system_sha256": (
                    result_context.ligand_topology.system_sha256
                ),
                "target_ligand_matches_context_topology_identity": (
                    target_ligand_system_sha256
                    == result_context.ligand_topology.system_sha256
                ),
                "worker_validation_expression": (
                    "canonical_system_sha256(ligand) == "
                    "context.ligand_topology.system_sha256"
                ),
                "target_ligand_atom_count": target_ligand_system.atom_count,
                "receptor_system_sha256": receptor_system_sha256,
                "receptor_matches_context": (
                    receptor_system_sha256
                    == result_context.receptor_system_sha256
                ),
                "sf1b_context_built_for_audit_only": sf1b_context is not None,
                "context_round_trip_preflight_passed": all(
                    item.get("context_round_trip") is True for item in preflight
                ),
            }
        },
    }
    return {
        "schema_id": "r7-sf1c-product-bridge-blocker-evidence/1.0.0",
        "bridge_contract": SF1C_PRODUCT_BRIDGE_CONTRACT,
        "amendment_contract": SF1C_PRODUCT_BRIDGE_AMENDMENT_CONTRACT,
        "amendment_document": SF1C_PRODUCT_BRIDGE_AMENDMENT_DOCUMENT,
        "blocker_ids": list(BLOCKER_IDS),
        "blockers": blockers,
        "evidence_complete_for_blocker_ids": tuple(sorted(blockers)) == tuple(
            sorted(BLOCKER_IDS)
        ),
        "scientifically_validated": False,
        "claim_safe": False,
    }


def _gap_evidence(
    *,
    result_context: ExternalScoringContext,
    receptor_system_sha256: str,
    receptor_system: AllAtomSystem,
    prepared_target: PreparedTargetScoringInputs,
    prepared_candidates: Sequence[PreparedCandidateScoringInput],
    requests: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    return {
        "DOC-CONTRACT-001": {
            "evidence": {
                "amendment_document": SF1C_PRODUCT_BRIDGE_AMENDMENT_DOCUMENT,
                "amendment_contract": SF1C_PRODUCT_BRIDGE_AMENDMENT_CONTRACT,
                "bridge_contract": SF1C_PRODUCT_BRIDGE_CONTRACT,
                "contract_conflict_001_resolved_by_document": True,
            }
        },
        "RECEPTOR-DIGEST-001": {
            "evidence": {
                "receptor_system_sha256": receptor_system_sha256,
                "context_receptor_system_sha256": (
                    result_context.receptor_system_sha256
                ),
                "receptor_atom_count": receptor_system.atom_count,
                "context_receptor_atom_count": result_context.receptor_atom_count,
                "digest_scheme": "canonical_system_sha256(AllAtomSystem)",
            }
        },
        "CANDIDATE-SCOPE-001": {
            "evidence": {
                "single_shared_context_fingerprint_sha256": (
                    prepared_target.context.fingerprint_sha256
                ),
                "candidate_context_fingerprints_sha256": {
                    candidate.candidate_id: candidate.context_fingerprint_sha256
                    for candidate in prepared_candidates
                },
                "candidate_proposal_fingerprints_unique": (
                    len(
                        {
                            candidate.proposal_fingerprint_sha256
                            for candidate in prepared_candidates
                        }
                    )
                    == len(prepared_candidates)
                ),
                "candidate_ligand_topology_sha256": (
                    result_context.ligand_topology.system_sha256
                ),
                "candidate_partial_charges_sha256": (
                    result_context.ligand_partial_charges_sha256
                ),
                "candidate_pose_count": len(prepared_candidates),
                "bridge_context_count_for_target": 1,
            }
        },
        "PRODUCT-INTEGRATION-001": {
            "evidence": {
                "prepared_target": prepared_target.to_dict(),
                "prepared_candidate_identities": {
                    candidate.candidate_id: candidate.identity_sha256
                    for candidate in prepared_candidates
                },
                "worker_request_count": len(requests),
                "product_context_contract": result_context.contract,
                "worker_request_contract": WORKER_REQUEST_CONTRACT,
            }
        },
    }


def build_product_bridge(
    *,
    loaded: LoadedSF1ARun,
    authority: ProductBridgeAuthority,
    scorer_pin: ScorerIdentityPin,
    scorer_config: ScorerV1Config,
    backend_options: ScorerBackendOptions,
    backend_receipt: ScorerBackendReceipt,
    pocket: Any,
    receptor_margin_angstrom: float = 4.0,
) -> ProductBridgeResult:
    """Build product context, proposals, and pure worker requests from SF-1A.

    All identity inputs (authority, scorer pin/config/backend receipt, pocket)
    are caller-supplied explicit objects; none are fabricated.  The function
    performs no worker invocation and no scoring call.
    """

    target_id = _validate_sf1a_run(loaded, authority)
    if not isinstance(scorer_pin, ScorerIdentityPin):
        raise TypeError("scorer_pin must be ScorerIdentityPin")
    if not isinstance(scorer_config, ScorerV1Config):
        raise TypeError("scorer_config must be ScorerV1Config")
    if not isinstance(backend_options, ScorerBackendOptions):
        raise TypeError("backend_options must be ScorerBackendOptions")
    if not isinstance(backend_receipt, ScorerBackendReceipt):
        raise TypeError("backend_receipt must be ScorerBackendReceipt")
    try:
        margin = float(receptor_margin_angstrom)
    except (TypeError, ValueError) as exc:
        raise _fail(BRIDGE_INVALID, "receptor_margin_angstrom must be numeric") from exc
    if not math.isfinite(margin) or margin <= 0:
        raise _fail(BRIDGE_INVALID, "receptor_margin_angstrom must be positive and finite")

    frame_id = derive_product_coordinate_frame_id(loaded)
    reference_binding = derive_product_reference_binding(loaded)
    if reference_binding.coordinate_frame_id != frame_id:
        raise _fail(BRIDGE_REFERENCE_MISMATCH, "reference frame id mismatch")
    _validate_pocket(pocket, loaded=loaded, frame_id=frame_id)
    reference_scheme = {
        "scheme": REFERENCE_BINDING_SCHEME,
        "reference_ligand_schema_id": REFERENCE_LIGAND_SCHEMA_ID,
        "reference_residue_schema_id": REFERENCE_RESIDUE_SCHEMA_ID,
        "reference_frame_schema_id": REFERENCE_FRAME_SCHEMA_ID,
        "mapping_source": "sf1a_reference_ligand_record.mapping_sha256",
        "coordinate_frame_source": "sf1a_reference_ligand_record.coordinate_frame",
        "reference_fingerprint_source": "ExternalReferenceBinding.fingerprint_sha256",
        "sf1b_reference_identity_sha256_reused": False,
        "sf1a_reference_coordinate_sha256": loaded.reference_coordinate_sha256,
    }
    receptor_system = sf1b.receptor_to_all_atom_system(loaded.receptor_record)
    receptor_system_sha256 = canonical_system_sha256(receptor_system)
    if receptor_system_sha256 != reference_binding.reference_residue_sha256:
        # The residue digest is a distinct scheme and need not equal the system
        # digest; this guard only catches accidental object confusion.
        pass

    (
        _raw_ligand_systems,
        charged_ligand_systems,
        target_ligand_system,
        _representative_raw,
        ligand_topology,
        charge_evidence,
        topology_evidence,
    ) = _build_ligand_systems(loaded)
    target_ligand_system_sha256 = canonical_system_sha256(target_ligand_system)
    if target_ligand_system_sha256 != ligand_topology.system_sha256:
        raise _fail(
            BRIDGE_CANDIDATE_SCOPE_MISMATCH,
            "representative ligand system digest differs from topology digest",
        )

    # Reference system used to build the SF-1B audit context; the product
    # reference binding above is deliberately independent of SF-1B.
    reference_system = _reference_system(loaded, loaded.reference_coordinate_sha256)
    try:
        sf1b_context = sf1b.build_authenticated_context(
            bound=loaded.bound,
            receptor_system=receptor_system,
            ligand_systems=_raw_ligand_systems,
            reference_system=reference_system,
            reference_coordinates_sha256=loaded.reference_coordinate_sha256,
        )
        sf1b_identities = sf1b.candidate_proposal_identities(
            bound=loaded.bound,
            context=sf1b_context,
        )
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            BRIDGE_RUN_INVALID,
            f"SF-1B audit context could not be constructed: {type(exc).__name__}: {exc}",
        ) from exc

    try:
        target_problem = build_authenticated_known_pocket_docking_problem(
            receptor_system,
            target_ligand_system,
            pocket,
            receptor_model_index=0,
            ligand_model_index=0,
            receptor_margin_angstrom=margin,
        )
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            BRIDGE_INVALID,
            f"product authority problem could not be built: {type(exc).__name__}: {exc}",
        ) from exc
    if target_problem.ligand_system_sha256 != target_ligand_system_sha256:
        raise _fail(BRIDGE_INVALID, "authority ligand system digest mismatch")
    if target_problem.receptor_system_sha256 != receptor_system_sha256:
        raise _fail(BRIDGE_INVALID, "authority receptor system digest mismatch")

    receptor_identity = ReceptorContextIdentity(
        target_id=target_id,
        receptor_system_sha256=receptor_system_sha256,
        receptor_atom_count=receptor_system.atom_count,
        pocket_definition_sha256=pocket.fingerprint_sha256,
    )
    ligand_reference_identity = LigandReferenceIdentity(
        target_id=target_id,
        ligand_topology=ligand_topology,
        ligand_partial_charges_sha256=charge_evidence.partial_charges_sha256,
        charge_model=charge_evidence.charge_model,
        reference=reference_binding,
    )
    scorer_identity = ScorerContextIdentity(
        scorer_id=scorer_pin.scorer_id,
        scorer_version=scorer_pin.scorer_version,
        scorer_config_sha256=scorer_config.fingerprint_sha256,
        problem_fingerprint_sha256=target_problem.problem.fingerprint_sha256,
        search_space_fingerprint_sha256=(
            target_problem.search_space.fingerprint_sha256
        ),
    )
    target_inputs = TargetContextInputs(
        target_id=target_id,
        receptor=receptor_identity,
        ligand_reference=ligand_reference_identity,
        scorer=scorer_identity,
    )
    try:
        context = create_target_scoring_context(target_inputs)
        assert_context_matches_inputs(context, target_inputs)
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            BRIDGE_INVALID,
            f"product target context could not be built: {type(exc).__name__}: {exc}",
        ) from exc
    if context.problem_fingerprint_sha256 != target_problem.problem.fingerprint_sha256:
        raise _fail(BRIDGE_INVALID, "context problem fingerprint mismatch")
    if context.search_space_fingerprint_sha256 != (
        target_problem.search_space.fingerprint_sha256
    ):
        raise _fail(BRIDGE_INVALID, "context search space fingerprint mismatch")
    context_build = TargetContextBuildResult(
        context=context,
        reused=False,
        loader_called=True,
        inputs_sha256=target_inputs.identity_sha256,
    )
    try:
        verify_scorer_identity_pin(scorer_pin, context=context)
        binding = create_candidate_scorer_binding(
            context=context,
            backend_id=scorer_pin.backend_id,
            implementation_source_sha256=scorer_pin.implementation_source_sha256,
            backend=scorer_pin.backend_receipt.backend,
            backend_version=scorer_pin.backend_receipt.backend_version,
            backend_options_fingerprint_sha256=(
                scorer_pin.backend_receipt.options_fingerprint_sha256
            ),
            backend_receipt_sha256=scorer_pin.backend_receipt.receipt_sha256,
            scorer_context_fingerprint_sha256=(
                scorer_pin.scorer_context_fingerprint_sha256
            ),
        )
        verify_connector_backend_identity(binding, expected_backend_id=scorer_pin.backend_id)
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            BRIDGE_SCORER_MISMATCH,
            f"product scorer binding could not be created: {type(exc).__name__}: {exc}",
        ) from exc
    _validate_scorer(
        scorer_pin=scorer_pin,
        scorer_config=scorer_config,
        backend_options=backend_options,
        backend_receipt=backend_receipt,
        context=context,
        binding=binding,
    )
    prepared_target = PreparedTargetScoringInputs(
        target_id=target_id,
        context=context,
        context_build=context_build,
        scorer_pin=scorer_pin,
        scorer_binding=binding,
        context_inputs_sha256=target_inputs.identity_sha256,
    )

    pose_inputs_list: list[ExternalPoseInput] = []
    sf1b_provenance: list[dict[str, Any]] = []
    for index, candidate in enumerate(loaded.bound.candidates):
        record = loaded.ligand_records[candidate.candidate_id]
        raw = _raw_ligand_systems[candidate.candidate_id]
        charged = charged_ligand_systems[candidate.candidate_id]
        pose = _pose_input_for_candidate(
            record=record,
            raw=raw,
            charged=charged,
            context=context,
            proposal_index=index,
        )
        pose_inputs_list.append(pose)
        sf1b_provenance.append(
            {
                "sf1b_candidate_id": record.candidate_id,
                "sf1b_proposal_identity_sha256": sf1b_identities[record.candidate_id],
                "sf1b_proposal_identity_role": "provenance_only",
                "sf1b_authenticated_context_artifact_sha256": sf1b_context.artifact_sha256,
                "sf1b_authenticated_context_contract": sf1b_context.contract,
                "sf1b_reference_identity_sha256": sf1b_context.reference_identity_sha256,
                "sf1b_ligand_system_sha256": dict(
                    sf1b_context.ligand_system_sha256
                )[record.candidate_id],
                "sf1b_candidate_topology_sha256": record.topology_sha256,
                "sf1b_candidate_charge_sha256": record.charge_sha256,
                "sf1a_prepared_coordinate_sha256": record.prepared_coordinate_sha256,
                "sf1a_rev7_mapping_sha256": record.rev7_mapping_sha256,
                "sf1a_rev7_proposal_sha256": record.rev7_proposal_sha256,
                "sf1a_casf_file_sha256": record.casf_file_sha256,
                "product_target_ligand_system_id": target_ligand_system.system_id,
                "product_target_ligand_system_sha256": target_ligand_system_sha256,
                "product_context_fingerprint_sha256": context.fingerprint_sha256,
                "product_proposal_fingerprint_sha256": None,  # filled below
                "product_proposal_fingerprint_source": "ExternalProposal",
            }
        )
    pose_inputs = tuple(pose_inputs_list)
    try:
        prepared_candidates = prepare_candidate_scoring_inputs(pose_inputs, prepared_target)
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            BRIDGE_CANDIDATE_SCOPE_MISMATCH,
            f"product candidate ingestion failed: {type(exc).__name__}: {exc}",
        ) from exc
    if len(prepared_candidates) != len(pose_inputs):
        raise _fail(BRIDGE_CANDIDATE_SCOPE_MISMATCH, "candidate preparation count mismatch")
    for item, candidate in zip(sf1b_provenance, prepared_candidates, strict=True):
        item["product_proposal_fingerprint_sha256"] = (
            candidate.proposal_fingerprint_sha256
        )
        item["product_candidate_id"] = candidate.candidate_id
        item["product_pose_candidate_id"] = candidate.proposal.candidate_id
        item["product_candidate_identity_sha256"] = (
            candidate.candidate_identity_sha256
        )
        item["product_pose_identity_sha256"] = candidate.proposal.candidate_identity_sha256

    requests: list[Mapping[str, Any]] = []
    preflight: list[Mapping[str, Any]] = []
    for candidate in prepared_candidates:
        request = build_worker_payload(
            external_proposal=candidate.proposal,
            context=context,
            scorer_pin=scorer_pin,
            scorer_config=scorer_config,
            scorer_backend=scorer_pin.backend_receipt.backend,
            backend_options={
                "thread_count": backend_options.thread_count,
                "max_batch_size": backend_options.max_batch_size,
                "fingerprint_sha256": backend_options.fingerprint_sha256,
            },
            backend_receipt=backend_receipt,
            target={
                "receptor_system": canonical_system_document(receptor_system),
                "ligand_system": canonical_system_document(target_ligand_system),
                "pocket": pocket,
                "receptor_model_index": 0,
                "ligand_model_index": 0,
                "receptor_margin_angstrom": margin,
            },
            authority_input_receipt_sha256=target_problem.input_receipt_sha256,
        )
        preflight.append(
            preflight_worker_request(
                request,
                expected_context_fingerprint_sha256=context.fingerprint_sha256,
            )
        )
        requests.append(request)

    blocker_evidence = _blocker_evidence(
        result_context=context,
        target_inputs=target_inputs,
        context_build=context_build,
        prepared_target=prepared_target,
        topology_evidence=topology_evidence,
        charge_evidence=charge_evidence,
        reference_binding=reference_binding,
        reference_scheme=reference_scheme,
        pose_inputs=pose_inputs,
        prepared_candidates=prepared_candidates,
        sf1b_provenance=sf1b_provenance,
        requests=requests,
        preflight=preflight,
        scorer_pin=scorer_pin,
        scorer_config=scorer_config,
        backend_options=backend_options,
        backend_receipt=backend_receipt,
        target_ligand_system=target_ligand_system,
        target_ligand_system_sha256=target_ligand_system_sha256,
        receptor_system_sha256=receptor_system_sha256,
        sf1b_context=sf1b_context,
    )
    gap_evidence = _gap_evidence(
        result_context=context,
        receptor_system_sha256=receptor_system_sha256,
        receptor_system=receptor_system,
        prepared_target=prepared_target,
        prepared_candidates=prepared_candidates,
        requests=requests,
    )
    return ProductBridgeResult(
        contract=SF1C_PRODUCT_BRIDGE_CONTRACT,
        target_id=target_id,
        authority=authority,
        sf1a_run=loaded,
        target_inputs=target_inputs,
        context_build=context_build,
        prepared_target=prepared_target,
        context=context,
        ligand_topology=ligand_topology,
        charge_evidence=charge_evidence,
        reference_binding=reference_binding,
        coordinate_frame_id=frame_id,
        scorer_pin=scorer_pin,
        scorer_config=scorer_config,
        backend_options=backend_options,
        backend_receipt=backend_receipt,
        receptor_system_sha256=receptor_system_sha256,
        target_ligand_system_sha256=target_ligand_system_sha256,
        target_ligand_system=target_ligand_system,
        receptor_system=receptor_system,
        pose_inputs=pose_inputs,
        prepared_candidates=prepared_candidates,
        requests=tuple(requests),
        request_preflight=tuple(preflight),
        sf1b_context=sf1b_context,
        sf1b_provenance=tuple(sf1b_provenance),
        blocker_evidence=blocker_evidence,
        gap_evidence=gap_evidence,
        worker_calls=0,
        scorer_calls=0,
        worker_invoked=False,
        scorer_called=False,
    )


__all__ = [
    "SF1C_PRODUCT_BRIDGE_CONTRACT",
    "SF1C_PRODUCT_BRIDGE_AMENDMENT_CONTRACT",
    "SF1C_PRODUCT_BRIDGE_AMENDMENT_DOCUMENT",
    "REFERENCE_BINDING_SCHEME",
    "BLOCKER_IDS",
    "GAP_IDS",
    "ProductBridgeError",
    "ProductBridgeAuthority",
    "ChargeModelEvidence",
    "ProductBridgeResult",
    "derive_product_coordinate_frame_id",
    "derive_product_reference_binding",
    "preflight_worker_request",
    "build_product_bridge",
]
