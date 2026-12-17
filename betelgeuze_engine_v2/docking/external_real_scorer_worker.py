"""Supervised native scorer worker for the R7-SF-1 production path.

This module is the concrete ``worker_module``/``worker_attr`` target used by the
SF-1 production adapter (``external_real_scorer_adapter``).  The supervisor
imports :func:`score_pose` in a separate resource-limited child process and
passes one strict-JSON request mapping to it.

Design constraints enforced here:

* Importing this module must stay lightweight.  It imports only the standard
  library at module import time; ``scorer_v1``, ``torch``, the molecular
  serialization helpers, and the native extension are imported lazily inside
  the call path.
* The production entry point (:func:`score_pose`) always resolves the reviewed
  ``ChemistryPoseScorerV1`` through the approved import path, verifies the
  pinned scorer source / native extension / Cargo.lock bytes, and validates the
  reconstructed target context and authority before calling the scorer.
* Tests that must not load the real scorer or the native extension use the
  private :func:`_run_worker` seam with an injected fake scorer module and
  ``verify_files=False``.  Production code never passes an injected module and
  never disables file verification.
* The returned response is strict JSON with an explicit contract marker and a
  canonical self digest.  The adapter independently re-validates it before a
  score can enter the call ledger.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
from collections.abc import Mapping
from typing import Any

WORKER_MODULE = "betelgeuze_engine_v2.docking.external_real_scorer_worker"
WORKER_ATTR = "score_pose"
WORKER_REQUEST_CONTRACT = "r7-sf1-native-scorer-worker-request/1.0.0"
WORKER_RESPONSE_CONTRACT = "r7-sf1-native-scorer-worker-response/1.0.0"

#: Worker names that may never be used on the production scoring path.  The
#: adapter applies the same rule so a test double cannot be smuggled in through
#: a loader session.
FORBIDDEN_WORKER_NAME_FRAGMENTS = ("mock", "fake", "synthetic", "stub", "dummy")

_SCORER_V1_TERMS_SCHEMA_ID = "betelgeuze.engine_v2_scorer_v1_terms/1.1.0"
_SCORER_V1_SCORE_ID = (
    "betelgeuze.engine_v2_chemistry_pose_scorer/1.0.0"
)
_CONTEXT_SCHEMA_ID = "betelgeuze.r7_sf_external_scoring_context/1.0.0"

_SCORER_CONFIG_FLOAT_FIELDS = (
    "typed_vdw_weight",
    "electrostatics_weight",
    "directional_hbond_weight",
    "hydrophobic_contact_weight",
    "desolvation_weight",
    "torsion_energy_weight",
    "ligand_strain_weight",
    "weak_pocket_prior_weight",
    "electrostatic_dielectric",
    "pair_cutoff_angstrom",
    "hbond_distance_max_angstrom",
    "polar_burial_distance_angstrom",
)
_SCORER_CONFIG_INT_FIELDS = (
    "max_receptor_candidate_pairs",
    "max_ligand_pair_checks",
)
_TERM_FLOAT_FIELDS = (
    "typed_vdw",
    "electrostatics",
    "directional_hbond",
    "hydrophobic_contact",
    "desolvation_proxy",
    "torsion_energy",
    "ligand_strain",
    "weak_pocket_prior",
    "total_score",
)
_TERM_COUNT_FIELDS = (
    "receptor_candidate_pair_count",
    "ligand_pair_count",
    "hbond_count",
    "hydrophobic_contact_count",
    "buried_polar_count",
)


class NativeScorerWorkerError(ValueError):
    """Fail-closed worker error with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _fail(code: str, message: str) -> NativeScorerWorkerError:
    return NativeScorerWorkerError(code, message)


def _canonical_json(payload: object) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def _sha256_json(payload: object) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _require_mapping(value: object, *, name: str, code: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise _fail(code, f"{name} must be a mapping")
    return value


def _require_text(value: object, *, name: str, code: str) -> str:
    if not isinstance(value, str) or not value:
        raise _fail(code, f"{name} must be a non-empty string")
    return value


def _require_sha256(value: object, *, name: str, code: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(ch not in "0123456789abcdef" for ch in value)
    ):
        raise _fail(code, f"{name} must be a lowercase sha256 digest")
    return value


def _require_number(value: object, *, name: str, code: str) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(float(value))
    ):
        raise _fail(code, f"{name} must be a finite number")
    return float(value)


def _require_binary64_hex(
    value: object, *, name: str, code: str, expected: float
) -> str:
    if not isinstance(value, str) or not value:
        raise _fail(code, f"{name} must be a binary64 hex string")
    try:
        parsed = float.fromhex(value)
    except ValueError as exc:
        raise _fail(code, f"{name} is not a valid binary64 hex string") from exc
    if not math.isfinite(parsed) or parsed != expected:
        raise _fail(code, f"{name} does not encode the returned numeric value")
    return value


def _document(value: object, *, name: str, code: str) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        payload = to_dict()
        if isinstance(payload, Mapping):
            return dict(payload)
    raise _fail(code, f"{name} has no mapping/document form")


# ---------------------------------------------------------------------------
# Strict-JSON document conversion helpers
# ---------------------------------------------------------------------------


def proposal_document(proposal: object) -> dict[str, Any]:
    """Serialize a ``DockingProposal`` to a strict-JSON document."""

    coordinates = getattr(proposal, "coordinates", None)
    tolist = getattr(coordinates, "tolist", None)
    if not callable(tolist):
        raise _fail("WORKER_REQUEST_INVALID", "proposal coordinates are invalid")
    dtype = str(getattr(coordinates, "dtype", ""))
    if dtype not in ("torch.float64",):
        raise _fail(
            "WORKER_REQUEST_INVALID",
            "SF-1 proposal coordinates must be float64",
        )
    return {
        "candidate_id": getattr(proposal, "candidate_id"),
        "coordinates": tolist(),
        "torsion_angles": getattr(proposal, "torsion_angles").tolist(),
        "rotation": getattr(proposal, "rotation").tolist(),
        "translation": getattr(proposal, "translation").tolist(),
        "proposal_index": int(getattr(proposal, "proposal_index")),
        "seed": int(getattr(proposal, "seed")),
        "fingerprint_sha256": getattr(proposal, "fingerprint_sha256"),
        "problem_fingerprint_sha256": getattr(
            proposal, "problem_fingerprint_sha256"
        ),
        "search_space_fingerprint_sha256": getattr(
            proposal, "search_space_fingerprint_sha256"
        ),
        "coordinate_fingerprint_sha256": getattr(
            proposal, "coordinate_fingerprint_sha256"
        ),
        "parent_proposal_fingerprint_sha256": getattr(
            proposal, "parent_proposal_fingerprint_sha256", ""
        ),
        "refiner_id": getattr(proposal, "refiner_id", ""),
        "refiner_version": getattr(proposal, "refiner_version", ""),
        "refinement_receipt_sha256": getattr(
            proposal, "refinement_receipt_sha256", ""
        ),
    }


def external_proposal_document(external_proposal: object) -> dict[str, Any]:
    """Serialize an ``ExternalProposal`` plus its wrapped proposal."""

    return {
        "candidate_id": getattr(external_proposal, "candidate_id"),
        "target_id": getattr(external_proposal, "target_id"),
        "source_kind": getattr(external_proposal, "source_kind"),
        "context_fingerprint_sha256": getattr(
            external_proposal, "context_fingerprint_sha256"
        ),
        "proposal": proposal_document(
            getattr(external_proposal, "proposal", None)
        ),
        "canonical_coordinates": [
            list(point)
            for point in getattr(external_proposal, "canonical_coordinates")
        ],
        "atom_mapping": list(getattr(external_proposal, "atom_mapping")),
        "mapping_sha256": getattr(external_proposal, "mapping_sha256"),
        "coordinate_evidence_sha256": getattr(
            external_proposal, "coordinate_evidence_sha256"
        ),
        "topology_structure_sha256": getattr(
            external_proposal, "topology_structure_sha256"
        ),
        "reference_fingerprint_sha256": getattr(
            external_proposal, "reference_fingerprint_sha256"
        ),
        "source_receipt_sha256": getattr(
            external_proposal, "source_receipt_sha256"
        ),
        "candidate_identity_sha256": getattr(
            external_proposal, "candidate_identity_sha256"
        ),
        "transform_kind": getattr(external_proposal, "transform_kind"),
        "contract": getattr(external_proposal, "contract"),
    }


def build_worker_payload(
    *,
    external_proposal: object,
    context: object,
    scorer_pin: object,
    scorer_config: object,
    scorer_backend: str,
    backend_options: object,
    backend_receipt: object,
    target: Mapping[str, Any],
    authority_input_receipt_sha256: str,
) -> dict[str, Any]:
    """Build one strict-JSON worker request from reviewed objects.

    ``target`` must contain ``receptor_system``/``ligand_system`` canonical JSON
    documents, ``pocket`` (a ``PocketDefinition`` document), and the model /
    margin selection used for authority reconstruction.  The builder is a pure
    serialization helper; the worker re-validates every field on receipt.
    """

    if not isinstance(target, Mapping):
        raise TypeError("target must be a mapping")
    context_doc = _document(context, name="context", code="WORKER_REQUEST_INVALID")
    pin_doc = _document(scorer_pin, name="scorer_pin", code="WORKER_REQUEST_INVALID")
    config_doc = _document(
        scorer_config, name="scorer_config", code="WORKER_REQUEST_INVALID"
    )
    options_doc = _document(
        backend_options, name="backend_options", code="WORKER_REQUEST_INVALID"
    )
    receipt_doc = _document(
        backend_receipt, name="backend_receipt", code="WORKER_REQUEST_INVALID"
    )
    return {
        "contract": WORKER_REQUEST_CONTRACT,
        "target_id": getattr(context, "target_id"),
        "context": context_doc,
        "context_fingerprint_sha256": getattr(context, "fingerprint_sha256"),
        "scorer_context_fingerprint_sha256": getattr(
            scorer_pin, "scorer_context_fingerprint_sha256"
        ),
        "authority_input_receipt_sha256": authority_input_receipt_sha256,
        "config_fingerprint_sha256": getattr(config_doc, "fingerprint_sha256", None)
        or getattr(scorer_config, "fingerprint_sha256", None),
        "proposal_fingerprint_sha256": getattr(
            external_proposal, "proposal_fingerprint_sha256"
        ),
        "backend_receipt_sha256": getattr(
            backend_receipt, "receipt_sha256", None
        ),
        "scorer_pin": pin_doc,
        "scorer_config": config_doc,
        "scorer_backend": scorer_backend,
        "backend_options": options_doc,
        "backend_receipt": receipt_doc,
        "external_proposal": external_proposal_document(external_proposal),
        "target": {
            "receptor_system": target.get("receptor_system"),
            "ligand_system": target.get("ligand_system"),
            "pocket": _document(
                target.get("pocket"),
                name="target pocket",
                code="WORKER_REQUEST_INVALID",
            ),
            "receptor_model_index": int(
                target.get("receptor_model_index", 0)
            ),
            "ligand_model_index": int(target.get("ligand_model_index", 0)),
            "receptor_margin_angstrom": float(
                target.get("receptor_margin_angstrom", 8.0)
            ),
        },
    }


# ---------------------------------------------------------------------------
# Reconstruction and validation
# ---------------------------------------------------------------------------


def _validate_context_ligand_identity(ligand: object, context: object) -> None:
    """Compare the ligand system with the product topology identity.

    SF-1B's 14-key ``AuthenticatedContext`` has no ``ligand_system_sha256``
    attribute.  A production SF-1C request carries ``ligand_topology`` instead,
    so the worker must compare against that product digest in both lanes.
    """

    from ..molecular.serialization import canonical_system_sha256

    if canonical_system_sha256(ligand) != context.ligand_topology.system_sha256:
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "ligand canonical identity does not match the shared context",
        )


def _reconstruct_context(context_doc: Mapping[str, Any]) -> object:
    from .external_scoring_context import (
        ExternalLigandTopology,
        ExternalReferenceBinding,
        ExternalScoringContext,
    )

    try:
        if context_doc.get("schema_id") != _CONTEXT_SCHEMA_ID:
            raise ValueError("unsupported context schema id")
        topology_doc = _require_mapping(
            context_doc.get("ligand_topology"),
            name="context ligand_topology",
            code="WORKER_REQUEST_INVALID",
        )
        reference_doc = _require_mapping(
            context_doc.get("reference"),
            name="context reference",
            code="WORKER_REQUEST_INVALID",
        )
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
        context = ExternalScoringContext(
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
            problem_fingerprint_sha256=context_doc[
                "problem_fingerprint_sha256"
            ],
            search_space_fingerprint_sha256=context_doc[
                "search_space_fingerprint_sha256"
            ],
            contract=context_doc["contract"],
        )
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, NativeScorerWorkerError):
            raise
        raise _fail(
            "WORKER_CONTEXT_INVALID",
            f"shared target context is invalid: {exc}",
        ) from exc
    if context.to_dict() != dict(context_doc):
        raise _fail(
            "WORKER_CONTEXT_INVALID",
            "shared target context document does not round-trip exactly",
        )
    return context


def _reconstruct_pin(pin_doc: Mapping[str, Any]) -> object:
    from .external_real_scorer_inputs import (
        NativeExtensionIdentityPin,
        ScorerBackendReceiptBinding,
        ScorerIdentityPin,
    )

    try:
        native_doc = _require_mapping(
            pin_doc.get("native_extension"),
            name="scorer_pin.native_extension",
            code="WORKER_IDENTITY_INVALID",
        )
        receipt_doc = _require_mapping(
            pin_doc.get("backend_receipt"),
            name="scorer_pin.backend_receipt",
            code="WORKER_IDENTITY_INVALID",
        )
        native = NativeExtensionIdentityPin(
            extension_module=native_doc["extension_module"],
            extension_path=native_doc["extension_path"],
            extension_sha256=native_doc["extension_sha256"],
            cargo_lock_path=native_doc["cargo_lock_path"],
            cargo_lock_sha256=native_doc["cargo_lock_sha256"],
            backend=native_doc["backend"],
            backend_version=native_doc["backend_version"],
            rustc_version=native_doc["rustc_version"],
            target_triple=native_doc["target_triple"],
            build_flags=tuple(native_doc.get("build_flags", ())),
            contract=native_doc["contract"],
        )
        receipt = ScorerBackendReceiptBinding(
            backend=receipt_doc["backend"],
            backend_version=receipt_doc["backend_version"],
            implementation_source_sha256=receipt_doc[
                "implementation_source_sha256"
            ],
            options_fingerprint_sha256=receipt_doc[
                "options_fingerprint_sha256"
            ],
            extension_sha256=receipt_doc["extension_sha256"],
            cargo_lock_sha256=receipt_doc["cargo_lock_sha256"],
            rustc_version=receipt_doc["rustc_version"],
            target_triple=receipt_doc["target_triple"],
            build_flags=tuple(receipt_doc.get("build_flags", ())),
            implicit_fallback_allowed=receipt_doc.get(
                "implicit_fallback_allowed", False
            ),
            contract=receipt_doc["contract"],
        )
        pin = ScorerIdentityPin(
            scorer_id=pin_doc["scorer_id"],
            scorer_version=pin_doc["scorer_version"],
            scorer_module=pin_doc["scorer_module"],
            scorer_qualname=pin_doc["scorer_qualname"],
            scorer_source_path=pin_doc["scorer_source_path"],
            implementation_source_sha256=pin_doc[
                "implementation_source_sha256"
            ],
            scorer_config_sha256=pin_doc["scorer_config_sha256"],
            scorer_context_fingerprint_sha256=pin_doc[
                "scorer_context_fingerprint_sha256"
            ],
            backend_id=pin_doc["backend_id"],
            native_extension=native,
            backend_receipt=receipt,
            contract=pin_doc["contract"],
        )
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, NativeScorerWorkerError):
            raise
        raise _fail(
            "WORKER_IDENTITY_INVALID",
            f"scorer identity pin is invalid: {exc}",
        ) from exc
    if native_doc.get("identity_sha256") != native.identity_sha256:
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "native extension pin identity digest is stale",
        )
    if receipt_doc.get("identity_sha256") != receipt.identity_sha256:
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "backend receipt binding identity digest is stale",
        )
    if pin_doc.get("identity_sha256") != pin.identity_sha256:
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "scorer identity pin identity digest is stale",
        )
    return pin


def _reconstruct_scorer_config(module: object, config_doc: Mapping[str, Any]) -> object:
    cls = getattr(module, "ScorerV1Config", None)
    if cls is None:
        raise _fail("WORKER_SCORER_UNAVAILABLE", "ScorerV1Config is unavailable")
    values: dict[str, Any] = {}
    try:
        for name in _SCORER_CONFIG_FLOAT_FIELDS:
            values[name] = float.fromhex(str(config_doc[f"{name}_binary64_hex"]))
        for name in _SCORER_CONFIG_INT_FIELDS:
            value = config_doc[name]
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an integer")
            values[name] = value
        config = cls(**values)
    except (KeyError, TypeError, ValueError) as exc:
        raise _fail(
            "WORKER_CONFIG_INVALID",
            f"scorer config cannot be reconstructed: {exc}",
        ) from exc
    expected = config_doc.get("fingerprint_sha256")
    if expected != getattr(config, "fingerprint_sha256", None):
        raise _fail(
            "WORKER_CONFIG_MISMATCH",
            "scorer config fingerprint does not match its canonical document",
        )
    return config


def _reconstruct_backend_objects(
    module: object,
    *,
    backend_value: str,
    options_doc: Mapping[str, Any],
    receipt_doc: Mapping[str, Any],
) -> tuple[object, object, object]:
    backend_enum = getattr(module, "ScorerBackend", None)
    options_cls = getattr(module, "ScorerBackendOptions", None)
    receipt_cls = getattr(module, "ScorerBackendReceipt", None)
    if backend_enum is None or options_cls is None or receipt_cls is None:
        raise _fail(
            "WORKER_SCORER_UNAVAILABLE",
            "scorer backend classes are unavailable",
        )
    try:
        backend = backend_enum(backend_value)
        options = options_cls(
            thread_count=options_doc["thread_count"],
            max_batch_size=options_doc["max_batch_size"],
        )
        receipt = receipt_cls(
            backend=backend,
            backend_version=receipt_doc["backend_version"],
            implementation_source_sha256=receipt_doc[
                "implementation_source_sha256"
            ],
            options_fingerprint_sha256=receipt_doc[
                "options_fingerprint_sha256"
            ],
            extension_sha256=receipt_doc["extension_sha256"],
            cargo_lock_sha256=receipt_doc["cargo_lock_sha256"],
            rustc_version=receipt_doc["rustc_version"],
            target_triple=receipt_doc["target_triple"],
            build_flags=tuple(receipt_doc.get("build_flags", ())),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise _fail(
            "WORKER_BACKEND_INVALID",
            f"scorer backend facts cannot be reconstructed: {exc}",
        ) from exc
    if options_doc.get("fingerprint_sha256") not in (
        None,
        getattr(options, "fingerprint_sha256", None),
    ):
        raise _fail(
            "WORKER_BACKEND_MISMATCH",
            "backend options fingerprint does not match its document",
        )
    return backend, options, receipt


def _reconstruct_pocket(pocket_doc: Mapping[str, Any]) -> object:
    import torch

    from .authority import DockingScope, PocketDefinition

    try:
        center = pocket_doc["center_angstrom"]
        if not isinstance(center, list) or len(center) != 3:
            raise ValueError("pocket center must contain three numbers")
        pocket = PocketDefinition(
            scope=DockingScope(str(pocket_doc["scope"])),
            method_id=pocket_doc["method_id"],
            method_version=pocket_doc["method_version"],
            coordinate_frame_id=pocket_doc["coordinate_frame_id"],
            center=torch.tensor(center, dtype=torch.float64),
            radius_angstrom=float(pocket_doc["radius_angstrom"]),
            source_artifact_sha256=pocket_doc["source_artifact_sha256"],
            implementation_source_sha256=pocket_doc[
                "implementation_source_sha256"
            ],
            metadata=pocket_doc.get("metadata", {}),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise _fail(
            "WORKER_TARGET_INVALID",
            f"pocket definition cannot be reconstructed: {exc}",
        ) from exc
    if pocket_doc.get("fingerprint_sha256") != pocket.fingerprint_sha256:
        raise _fail(
            "WORKER_TARGET_MISMATCH",
            "pocket fingerprint does not match its canonical document",
        )
    return pocket


def _reconstruct_systems(
    target_doc: Mapping[str, Any],
) -> tuple[object, object, object, Mapping[str, Any]]:
    from ..molecular.serialization import (
        all_atom_system_from_canonical_json,
        canonical_system_sha256,
    )
    from .authority import build_authenticated_known_pocket_docking_problem

    try:
        receptor_doc = target_doc["receptor_system"]
        ligand_doc = target_doc["ligand_system"]
        pocket_doc = _require_mapping(
            target_doc["pocket"],
            name="target.pocket",
            code="WORKER_TARGET_INVALID",
        )
        receptor = all_atom_system_from_canonical_json(
            _canonical_json(receptor_doc)
        )
        ligand = all_atom_system_from_canonical_json(_canonical_json(ligand_doc))
        pocket = _reconstruct_pocket(pocket_doc)
        authority = build_authenticated_known_pocket_docking_problem(
            receptor,
            ligand,
            pocket,
            receptor_model_index=int(target_doc.get("receptor_model_index", 0)),
            ligand_model_index=int(target_doc.get("ligand_model_index", 0)),
            receptor_margin_angstrom=float(
                target_doc.get("receptor_margin_angstrom", 8.0)
            ),
        )
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, NativeScorerWorkerError):
            raise
        raise _fail(
            "WORKER_TARGET_INVALID",
            f"target systems/authority cannot be reconstructed: {exc}",
        ) from exc
    if canonical_system_sha256(receptor) != authority.receptor_system_sha256:
        raise _fail(
            "WORKER_TARGET_MISMATCH",
            "receptor system identity does not match authority",
        )
    if canonical_system_sha256(ligand) != authority.ligand_system_sha256:
        raise _fail(
            "WORKER_TARGET_MISMATCH",
            "ligand system identity does not match authority",
        )
    return receptor, ligand, authority, pocket_doc


def _reconstruct_external_proposal(
    external_doc: Mapping[str, Any],
) -> object:
    import torch

    from .external_pose_adapter import ExternalProposal
    from .proposals import DockingProposal

    try:
        proposal_doc = _require_mapping(
            external_doc.get("proposal"),
            name="external_proposal.proposal",
            code="WORKER_PROPOSAL_INVALID",
        )
        if proposal_doc.get("candidate_id") != external_doc.get("candidate_id"):
            raise ValueError("proposal candidate id is cross-wired")
        proposal = DockingProposal(
            candidate_id=proposal_doc["candidate_id"],
            coordinates=torch.tensor(
                proposal_doc["coordinates"], dtype=torch.float64
            ),
            torsion_angles=torch.tensor(
                proposal_doc["torsion_angles"], dtype=torch.float64
            ),
            rotation=torch.tensor(
                proposal_doc["rotation"], dtype=torch.float64
            ),
            translation=torch.tensor(
                proposal_doc["translation"], dtype=torch.float64
            ),
            proposal_index=int(proposal_doc["proposal_index"]),
            seed=int(proposal_doc["seed"]),
            fingerprint_sha256=proposal_doc["fingerprint_sha256"],
            problem_fingerprint_sha256=proposal_doc[
                "problem_fingerprint_sha256"
            ],
            search_space_fingerprint_sha256=proposal_doc[
                "search_space_fingerprint_sha256"
            ],
            coordinate_fingerprint_sha256=proposal_doc[
                "coordinate_fingerprint_sha256"
            ],
            parent_proposal_fingerprint_sha256=proposal_doc.get(
                "parent_proposal_fingerprint_sha256", ""
            ),
            refiner_id=proposal_doc.get("refiner_id", ""),
            refiner_version=proposal_doc.get("refiner_version", ""),
            refinement_receipt_sha256=proposal_doc.get(
                "refinement_receipt_sha256", ""
            ),
        )
        external = ExternalProposal(
            candidate_id=external_doc["candidate_id"],
            target_id=external_doc["target_id"],
            source_kind=external_doc["source_kind"],
            context_fingerprint_sha256=external_doc[
                "context_fingerprint_sha256"
            ],
            proposal=proposal,
            canonical_coordinates=tuple(
                tuple(float(value) for value in point)
                for point in external_doc["canonical_coordinates"]
            ),
            atom_mapping=tuple(int(value) for value in external_doc["atom_mapping"]),
            mapping_sha256=external_doc["mapping_sha256"],
            coordinate_evidence_sha256=external_doc[
                "coordinate_evidence_sha256"
            ],
            topology_structure_sha256=external_doc[
                "topology_structure_sha256"
            ],
            reference_fingerprint_sha256=external_doc[
                "reference_fingerprint_sha256"
            ],
            source_receipt_sha256=external_doc.get("source_receipt_sha256"),
            candidate_identity_sha256=external_doc[
                "candidate_identity_sha256"
            ],
            transform_kind=external_doc["transform_kind"],
            contract=external_doc["contract"],
        )
        external.assert_binding()
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, NativeScorerWorkerError):
            raise
        raise _fail(
            "WORKER_PROPOSAL_INVALID",
            f"external proposal cannot be reconstructed: {exc}",
        ) from exc
    return external


def _terms_document(terms: object) -> dict[str, Any]:
    to_dict = getattr(terms, "to_dict", None)
    if callable(to_dict):
        payload = to_dict()
        if isinstance(payload, Mapping):
            return dict(payload)
    raise _fail(
        "WORKER_RETURN_CONTRACT_VIOLATION",
        "scorer score_terms returned no canonical document",
    )


def _verify_terms_document(
    terms_doc: Mapping[str, Any],
    *,
    proposal_fingerprint_sha256: str,
    context_fingerprint_sha256: str,
    config_fingerprint_sha256: str,
    backend_receipt_sha256: str,
    authority_input_receipt_sha256: str,
) -> str:
    expected_fields = {
        "proposal_fingerprint_sha256": proposal_fingerprint_sha256,
        "context_fingerprint_sha256": context_fingerprint_sha256,
        "config_fingerprint_sha256": config_fingerprint_sha256,
        "backend_receipt_sha256": backend_receipt_sha256,
        "authority_input_receipt_sha256": authority_input_receipt_sha256,
    }
    for field, expected in expected_fields.items():
        if terms_doc.get(field) != expected:
            raise _fail(
                "WORKER_RETURN_CONTRACT_VIOLATION",
                f"score_terms {field} does not match the call identity",
            )
    if terms_doc.get("schema_id") != _SCORER_V1_TERMS_SCHEMA_ID:
        raise _fail(
            "WORKER_RETURN_CONTRACT_VIOLATION",
            "score_terms schema id is not the reviewed scorer v1 terms schema",
        )
    if terms_doc.get("score_id") != _SCORER_V1_SCORE_ID:
        raise _fail(
            "WORKER_RETURN_CONTRACT_VIOLATION",
            "score_terms score id is not the reviewed scorer v1 score",
        )
    total = _require_number(
        terms_doc.get("total_score"),
        name="score_terms total_score",
        code="WORKER_RETURN_CONTRACT_VIOLATION",
    )
    decomposition = 0.0
    for name in _TERM_FLOAT_FIELDS:
        numeric = _require_number(
            terms_doc.get(name),
            name=f"score_terms {name}",
            code="WORKER_RETURN_CONTRACT_VIOLATION",
        )
        _require_binary64_hex(
            terms_doc.get(f"{name}_binary64_hex"),
            name=f"score_terms {name}_binary64_hex",
            code="WORKER_RETURN_CONTRACT_VIOLATION",
            expected=numeric,
        )
        if name != "total_score":
            decomposition += numeric
    if total != terms_doc["total_score"]:
        raise _fail(
            "WORKER_RETURN_CONTRACT_VIOLATION",
            "score_terms total value is inconsistent",
        )
    if not math.isclose(total, decomposition, rel_tol=0.0, abs_tol=1.0e-12):
        raise _fail(
            "WORKER_RETURN_CONTRACT_VIOLATION",
            "score_terms total does not equal its term decomposition",
        )
    for name in ("calibrated", "scientifically_validated", "claim_safe"):
        if terms_doc.get(name) is not False:
            raise _fail(
                "WORKER_RETURN_CONTRACT_VIOLATION",
                f"score_terms {name} must be false",
            )
    for name in _TERM_COUNT_FIELDS:
        value = terms_doc.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise _fail(
                "WORKER_RETURN_CONTRACT_VIOLATION",
                f"score_terms {name} must be a non-negative integer",
            )
    receipt = terms_doc.get("receipt_sha256")
    _require_sha256(
        receipt,
        name="score_terms receipt_sha256",
        code="WORKER_RETURN_CONTRACT_VIOLATION",
    )
    projection = {
        "schema_id": _SCORER_V1_TERMS_SCHEMA_ID,
        "score_id": _SCORER_V1_SCORE_ID,
        **{
            name: terms_doc[name]
            for name in (
                "proposal_fingerprint_sha256",
                "authority_input_receipt_sha256",
                "context_fingerprint_sha256",
                "config_fingerprint_sha256",
                "backend_receipt_sha256",
            )
        },
        **{
            f"{name}_binary64_hex": terms_doc[f"{name}_binary64_hex"]
            for name in _TERM_FLOAT_FIELDS
        },
        **{name: terms_doc[name] for name in _TERM_COUNT_FIELDS},
        "calibrated": False,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    if _sha256_json(projection) != receipt:
        raise _fail(
            "WORKER_RETURN_CONTRACT_VIOLATION",
            "score_terms receipt is not bound to the returned values",
        )
    return receipt


def _expected_identity_tuple(
    expected_identity: object | None,
) -> tuple[str, str, str]:
    if expected_identity is None:
        from . import external_real_scorer_adapter as adapter

        return (
            adapter.EXPECTED_SCORER_SOURCE_SHA256,
            adapter.EXPECTED_NATIVE_EXTENSION_SHA256,
            adapter.EXPECTED_CARGO_LOCK_SHA256,
        )
    if not isinstance(expected_identity, (tuple, list)) or len(expected_identity) != 3:
        raise _fail(
            "WORKER_IDENTITY_INVALID",
            "expected identity must be (source, extension, cargo_lock) digests",
        )
    return tuple(
        _require_sha256(
            value,
            name="expected identity",
            code="WORKER_IDENTITY_INVALID",
        )
        for value in expected_identity
    )


def _validate_identity(
    *,
    payload: Mapping[str, Any],
    context: object,
    scorer_module: object,
    verify_files: bool,
    expected_identity: tuple[str, str, str],
    config_obj: object,
    receipt_obj: object,
    options_obj: object,
) -> tuple[object, object]:
    expected_source, expected_extension, expected_cargo = expected_identity
    pin_doc = _require_mapping(
        payload.get("scorer_pin"),
        name="scorer_pin",
        code="WORKER_IDENTITY_INVALID",
    )
    pin = _reconstruct_pin(pin_doc)
    if pin.implementation_source_sha256 != expected_source:
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "scorer source sha256 does not match the reviewed pin",
        )
    if pin.native_extension.extension_sha256 != expected_extension:
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "native extension sha256 does not match the reviewed pin",
        )
    if pin.native_extension.cargo_lock_sha256 != expected_cargo:
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "Cargo.lock sha256 does not match the reviewed pin",
        )
    if verify_files:
        try:
            pin.verify()
        except Exception as exc:  # noqa: BLE001 - normalize the file-identity gate
            code = getattr(exc, "code", "WORKER_IDENTITY_UNAVAILABLE")
            raise _fail(
                "WORKER_IDENTITY_MISMATCH",
                f"reviewed scorer file identity failed ({code}): {exc}",
            ) from exc
    else:
        # Test seam: still enforce every in-memory identity relation while
        # skipping the real-file hash checks.
        if (
            pin.backend_receipt.implementation_source_sha256
            != pin.implementation_source_sha256
        ):
            raise _fail(
                "WORKER_IDENTITY_MISMATCH",
                "backend receipt implementation source does not match the pin",
            )
        if pin.native_extension.extension_module != (
            "betelgeuze_engine_v2_native"
        ):
            raise _fail(
                "WORKER_IDENTITY_MISMATCH",
                "native extension module is not the reviewed extension",
            )
    try:
        pin.backend_receipt.verify_against_native(pin.native_extension)
    except Exception as exc:  # noqa: BLE001 - normalize pin relation errors
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            f"backend receipt binding does not match the native pin: {exc}",
        ) from exc
    for name, expected, observed in (
        ("scorer_id", pin.scorer_id, context.scorer_id),
        ("scorer_version", pin.scorer_version, context.scorer_version),
        (
            "scorer_config_sha256",
            pin.scorer_config_sha256,
            context.scorer_config_sha256,
        ),
    ):
        if observed != expected:
            raise _fail(
                "WORKER_IDENTITY_MISMATCH",
                f"scorer pin {name} does not match the shared context",
            )
    if pin.scorer_context_fingerprint_sha256 != _require_sha256(
        payload.get("scorer_context_fingerprint_sha256"),
        name="scorer_context_fingerprint_sha256",
        code="WORKER_IDENTITY_INVALID",
    ):
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "scorer context fingerprint does not match the prepared pin",
        )
    expected_config = pin.scorer_config_sha256
    if payload.get("config_fingerprint_sha256") != expected_config:
        raise _fail(
            "WORKER_CONFIG_MISMATCH",
            "config fingerprint does not match the scorer pin",
        )
    if getattr(config_obj, "fingerprint_sha256", None) != expected_config:
        raise _fail(
            "WORKER_CONFIG_MISMATCH",
            "reconstructed scorer config fingerprint does not match the scorer pin",
        )
    if (
        pin.backend_receipt.options_fingerprint_sha256
        != getattr(options_obj, "fingerprint_sha256", None)
    ):
        raise _fail(
            "WORKER_BACKEND_MISMATCH",
            "backend options fingerprint does not match the receipt binding",
        )
    receipt_sha = getattr(receipt_obj, "receipt_sha256", None)
    if pin.backend_receipt.receipt_sha256 != receipt_sha:
        raise _fail(
            "WORKER_BACKEND_MISMATCH",
            "scorer backend receipt sha256 does not match the receipt binding",
        )
    if payload.get("backend_receipt_sha256") != receipt_sha:
        raise _fail(
            "WORKER_BACKEND_MISMATCH",
            "payload backend receipt sha256 does not match the rebuilt receipt",
        )
    for field_name in (
        "backend",
        "backend_version",
        "implementation_source_sha256",
        "options_fingerprint_sha256",
        "extension_sha256",
        "cargo_lock_sha256",
        "rustc_version",
        "target_triple",
    ):
        observed = getattr(receipt_obj, field_name)
        if field_name == "backend":
            observed = getattr(observed, "value", observed)
        expected = getattr(pin.backend_receipt, field_name)
        if observed != expected:
            raise _fail(
                "WORKER_BACKEND_MISMATCH",
                f"scorer backend receipt {field_name} does not match the binding",
            )
    if tuple(getattr(receipt_obj, "build_flags", ())) != tuple(
        pin.backend_receipt.build_flags
    ):
        raise _fail(
            "WORKER_BACKEND_MISMATCH",
            "scorer backend receipt build_flags do not match the binding",
        )
    if getattr(receipt_obj, "backend", None) is not getattr(
        scorer_module, "ScorerBackend", None
    ).RUST_CPU_REQUIRED:
        raise _fail(
            "WORKER_BACKEND_MISMATCH",
            "scorer backend receipt is not the required Rust CPU backend",
        )
    return pin, receipt_obj


def _validate_terms_against_context(
    *,
    terms: object,
    external_proposal: object,
    context: object,
    authority: object,
    pin: object,
    receipt: object,
    verify_files: bool,
) -> dict[str, Any]:
    terms_doc = _terms_document(terms)
    _verify_terms_document(
        terms_doc,
        proposal_fingerprint_sha256=external_proposal.proposal_fingerprint_sha256,
        context_fingerprint_sha256=context.fingerprint_sha256,
        config_fingerprint_sha256=pin.scorer_config_sha256,
        backend_receipt_sha256=receipt.receipt_sha256,
        authority_input_receipt_sha256=authority.input_receipt_sha256,
    )
    return terms_doc


def _run_worker(
    payload: object,
    *,
    scorer_module: object | None = None,
    verify_files: bool = True,
    expected_identity: object | None = None,
) -> dict[str, Any]:
    """Execute one validated worker request.

    ``score_pose`` calls this with the approved import path and file
    verification enabled.  Tests may pass ``scorer_module`` and
    ``verify_files=False``; that is the only supported synthetic-scorer seam.
    """

    if verify_files and scorer_module is not None:
        raise _fail(
            "WORKER_MODE_INVALID",
            "an injected scorer module is only allowed with file verification disabled",
        )
    if not verify_files and scorer_module is None:
        raise _fail(
            "WORKER_MODE_INVALID",
            "test seam requires an injected scorer module",
        )
    request = _require_mapping(
        payload, name="worker payload", code="WORKER_REQUEST_INVALID"
    )
    if request.get("contract") != WORKER_REQUEST_CONTRACT:
        raise _fail(
            "WORKER_REQUEST_CONTRACT_UNSUPPORTED",
            "worker request contract is unknown",
        )
    identity = _expected_identity_tuple(expected_identity)

    context_doc = _require_mapping(
        request.get("context"),
        name="context",
        code="WORKER_REQUEST_INVALID",
    )
    context = _reconstruct_context(context_doc)
    if request.get("target_id") != getattr(context, "target_id", None):
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "target_id does not match the shared context",
        )
    context_fp = _require_sha256(
        request.get("context_fingerprint_sha256"),
        name="context_fingerprint_sha256",
        code="WORKER_REQUEST_INVALID",
    )
    if context_fp != getattr(context, "fingerprint_sha256", None):
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "context fingerprint does not match the reconstructed context",
        )

    if scorer_module is None:
        from .external_scorer_connector import REAL_SCORER_MODULE

        try:
            scorer_module = importlib.import_module(REAL_SCORER_MODULE)
        except Exception as exc:  # noqa: BLE001 - fail closed on import failure
            raise _fail(
                "WORKER_SCORER_UNAVAILABLE",
                f"approved scorer module cannot be imported: {exc}",
            ) from exc
    from .external_scorer_connector import (
        REAL_SCORER_MODULE,
        REAL_SCORER_QUALNAME,
    )

    scorer_class = getattr(scorer_module, REAL_SCORER_QUALNAME, None)
    if not isinstance(scorer_class, type):
        raise _fail(
            "WORKER_SCORER_UNAVAILABLE",
            "approved ChemistryPoseScorerV1 class is unavailable",
        )
    if (
        getattr(scorer_class, "scorer_id", None),
        getattr(scorer_class, "scorer_version", None),
    ) != (context.scorer_id, context.scorer_version):
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "scorer class identity does not match the shared context",
        )

    config_doc = _require_mapping(
        request.get("scorer_config"),
        name="scorer_config",
        code="WORKER_REQUEST_INVALID",
    )
    backend_value = _require_text(
        request.get("scorer_backend"),
        name="scorer_backend",
        code="WORKER_REQUEST_INVALID",
    )
    options_doc = _require_mapping(
        request.get("backend_options"),
        name="backend_options",
        code="WORKER_REQUEST_INVALID",
    )
    receipt_doc = _require_mapping(
        request.get("backend_receipt"),
        name="backend_receipt",
        code="WORKER_REQUEST_INVALID",
    )
    config_obj = _reconstruct_scorer_config(scorer_module, config_doc)
    backend, options_obj, receipt_obj = _reconstruct_backend_objects(
        scorer_module,
        backend_value=backend_value,
        options_doc=options_doc,
        receipt_doc=receipt_doc,
    )
    pin, receipt_obj = _validate_identity(
        payload=request,
        context=context,
        scorer_module=scorer_module,
        verify_files=verify_files,
        expected_identity=identity,
        config_obj=config_obj,
        receipt_obj=receipt_obj,
        options_obj=options_obj,
    )
    # The backend must be the required native Rust CPU backend; no Python
    # reference fallback is permitted in the production worker path.
    if backend_value != "rust_cpu_required":
        raise _fail(
            "WORKER_BACKEND_MISMATCH",
            "worker production path requires the Rust CPU backend",
        )
    try:
        from .external_real_scorer_inputs import ScorerBackendReceiptBinding

        binding = ScorerBackendReceiptBinding(
            backend=backend_value,
            backend_version=receipt_doc["backend_version"],
            implementation_source_sha256=receipt_doc[
                "implementation_source_sha256"
            ],
            options_fingerprint_sha256=receipt_doc[
                "options_fingerprint_sha256"
            ],
            extension_sha256=receipt_doc["extension_sha256"],
            cargo_lock_sha256=receipt_doc["cargo_lock_sha256"],
            rustc_version=receipt_doc["rustc_version"],
            target_triple=receipt_doc["target_triple"],
            build_flags=tuple(receipt_doc.get("build_flags", ())),
            implicit_fallback_allowed=False,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise _fail(
            "WORKER_BACKEND_INVALID",
            f"backend receipt projection is invalid: {exc}",
        ) from exc
    if binding.receipt_sha256 != receipt_obj.receipt_sha256:
        raise _fail(
            "WORKER_BACKEND_MISMATCH",
            "backend receipt projection does not match the scorer receipt",
        )

    target_doc = _require_mapping(
        request.get("target"),
        name="target",
        code="WORKER_REQUEST_INVALID",
    )
    receptor, ligand, authority, pocket_doc = _reconstruct_systems(target_doc)
    external_doc = _require_mapping(
        request.get("external_proposal"),
        name="external_proposal",
        code="WORKER_REQUEST_INVALID",
    )
    external = _reconstruct_external_proposal(external_doc)
    proposal = external.proposal
    proposal_fp = _require_sha256(
        request.get("proposal_fingerprint_sha256"),
        name="proposal_fingerprint_sha256",
        code="WORKER_REQUEST_INVALID",
    )
    if proposal_fp != external.proposal_fingerprint_sha256:
        raise _fail(
            "WORKER_PROPOSAL_MISMATCH",
            "proposal fingerprint does not match the reconstructed proposal",
        )
    if external.context_fingerprint_sha256 != context.fingerprint_sha256:
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "external proposal context does not match the shared context",
        )
    if external.target_id != context.target_id:
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "external proposal target does not match the shared context",
        )
    if (
        proposal.problem_fingerprint_sha256
        != context.problem_fingerprint_sha256
        or proposal.search_space_fingerprint_sha256
        != context.search_space_fingerprint_sha256
    ):
        raise _fail(
            "WORKER_PROPOSAL_MISMATCH",
            "proposal problem/search space does not match the shared context",
        )
    from ..molecular.serialization import canonical_system_sha256

    receptor_sha = canonical_system_sha256(receptor)
    if receptor_sha != context.receptor_system_sha256:
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "receptor canonical identity does not match the shared context",
        )
    if receptor.atom_count != context.receptor_atom_count:
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "receptor atom count does not match the shared context",
        )
    _validate_context_ligand_identity(ligand, context)
    topology = context.ligand_topology
    if len(topology.elements) != ligand.atom_count:
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "ligand topology atom count does not match the ligand system",
        )
    if tuple(atom.element for atom in ligand.atoms) != tuple(topology.elements):
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "ligand topology elements do not match the ligand system",
        )
    if tuple(atom.formal_charge for atom in ligand.atoms) != tuple(
        topology.formal_charges
    ):
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "ligand topology formal charges do not match the ligand system",
        )
    def normalise_bonds(pairs: object) -> tuple[tuple[int, int], ...]:
        return tuple(
            sorted(
                (min(int(a), int(b)), max(int(a), int(b)))
                for a, b in pairs  # type: ignore[union-attr]
            )
        )

    if normalise_bonds(topology.bonds) != normalise_bonds(
        [(bond.atom_i, bond.atom_j) for bond in ligand.bonds]
    ):
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "ligand topology bonds do not match the ligand system",
        )
    if (
        pocket_doc.get("fingerprint_sha256")
        != context.pocket_definition_sha256
    ):
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "pocket definition does not match the shared context",
        )
    if authority.input_receipt_sha256 != _require_sha256(
        request.get("authority_input_receipt_sha256"),
        name="authority_input_receipt_sha256",
        code="WORKER_REQUEST_INVALID",
    ):
        raise _fail(
            "WORKER_AUTHORITY_MISMATCH",
            "authority input receipt does not match the reconstructed authority",
        )
    if (
        authority.problem.fingerprint_sha256
        != context.problem_fingerprint_sha256
        or authority.search_space.fingerprint_sha256
        != context.search_space_fingerprint_sha256
    ):
        raise _fail(
            "WORKER_CONTEXT_MISMATCH",
            "reconstructed authority problem/search space does not match the context",
        )

    scorer = scorer_class(
        authority,
        receptor,
        ligand,
        implementation_source_sha256=pin.implementation_source_sha256,
        config=config_obj,
        backend=backend_value,
        backend_options=options_obj,
        backend_receipt=receipt_obj,
    )
    if (
        getattr(scorer, "scorer_id", None),
        getattr(scorer, "scorer_version", None),
    ) != (context.scorer_id, context.scorer_version):
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "scorer instance identity does not match the shared context",
        )
    if getattr(scorer, "implementation_source_sha256", None) != (
        pin.implementation_source_sha256
    ):
        raise _fail(
            "WORKER_IDENTITY_MISMATCH",
            "scorer implementation source identity does not match the pin",
        )
    if getattr(scorer, "backend_receipt_sha256", None) != receipt_obj.receipt_sha256:
        raise _fail(
            "WORKER_BACKEND_MISMATCH",
            "scorer loaded backend receipt does not match the expected receipt",
        )
    score_terms = getattr(scorer, "score_terms", None)
    if not callable(score_terms):
        raise _fail(
            "WORKER_SCORER_UNAVAILABLE",
            "scorer does not implement score_terms",
        )
    try:
        terms = score_terms(proposal)
    except Exception as exc:  # noqa: BLE001 - normalize scorer failures
        raise _fail(
            "WORKER_SCORER_FAILED",
            f"score_terms raised {type(exc).__name__}: {exc}",
        ) from exc
    terms_doc = _validate_terms_against_context(
        terms=terms,
        external_proposal=external,
        context=context,
        authority=authority,
        pin=pin,
        receipt=receipt_obj,
        verify_files=verify_files,
    )

    response: dict[str, Any] = {
        "contract": WORKER_RESPONSE_CONTRACT,
        "worker_module": WORKER_MODULE,
        "worker_attr": WORKER_ATTR,
        "scorer_id": context.scorer_id,
        "scorer_version": context.scorer_version,
        "proposal_fingerprint_sha256": proposal_fp,
        "context_fingerprint_sha256": context.fingerprint_sha256,
        "config_fingerprint_sha256": pin.scorer_config_sha256,
        "backend_receipt_sha256": receipt_obj.receipt_sha256,
        "authority_input_receipt_sha256": authority.input_receipt_sha256,
        "scorer_context_fingerprint_sha256": (
            pin.scorer_context_fingerprint_sha256
        ),
        "score_terms": terms_doc,
        "total_score": float(terms_doc["total_score"]),
        "backend_receipt": receipt_obj.to_dict(),
    }
    response["result_digest_sha256"] = _sha256_json(response)
    return response



def score_pose(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Production worker entry required by the SF-1 supervisor.

    The approved scorer module is resolved through the reviewed connector
    import path (never environment-controlled), all three reviewed file hashes
    are verified, and the shared target context and authority are rebuilt
    before ``ChemistryPoseScorerV1.score_terms`` is called.
    """

    return _run_worker(payload, scorer_module=None, verify_files=True)
