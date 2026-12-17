"""Synthetic fixtures for the R7-SF Wave 3 runner/context-contract tests.

Everything is synthetic: six-atom methanol geometry, placeholder digests, mock
scorers, and synthetic interface facts.  No CASF file, receptor/ligand structure, or
real scorer instance is loaded, constructed, or invoked.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from betelgeuze_engine_v2.docking.external_pose_adapter import ORIGINAL_POSE, SUCCESSOR
from betelgeuze_engine_v2.docking.external_scorer_connector import (
    ChemistryPoseScorerV1InterfaceFacts,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    SEAM_CONTRACT,
    MockExternalScorer,
    build_external_scoring_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    ExternalScoringRunner,
    ScoringCallCancelled,
    ScoringRunApproval,
    binding_identity_sha256,
    candidate_set_sha256,
)
from betelgeuze_engine_v2.docking.external_target_context_contract import (
    LigandReferenceIdentity,
    ReceptorContextIdentity,
    ScorerContextIdentity,
    TargetContextInputs,
)

from tests.unit.r7_sf_fixtures import (
    METHANOL_COORDINATES,
    SHA_A,
    SHA_D,
    SHA_E,
    SHA_F,
    scoring_context,
)
from tests.unit.r7_sf_wave2_fixtures import connector_binding

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
ISSUED_AT_UTC = "2026-01-01T00:00:00Z"
EXPIRES_AT_UTC = "2026-01-02T00:00:00Z"


def shift_coordinates(
    coordinates=METHANOL_COORDINATES,
    *,
    dx: float = 0.0,
    dy: float = 0.0,
    dz: float = 0.0,
):
    return tuple(
        (float(x + dx), float(y + dy), float(z + dz)) for x, y, z in coordinates
    )


def synthetic_facts(context) -> ChemistryPoseScorerV1InterfaceFacts:
    """Synthetic reviewed-interface facts matching the context's scorer labels."""

    return ChemistryPoseScorerV1InterfaceFacts(
        module="betelgeuze_engine_v2.docking.scorer_v1",
        qualname="ChemistryPoseScorerV1",
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        validated_for_docking_ranking=False,
        score_parameters=("self", "proposal"),
        score_accepts_context=False,
        has_assert_proposal_identity=True,
        has_assert_bound_state=True,
    )


def wave3_context(**changes):
    return scoring_context(**changes)


def make_binding(context, **changes):
    defaults = {
        "backend_id": "mock-backend-r7",
        "implementation_source_sha256": SHA_A,
        "backend_options_fingerprint_sha256": SHA_D,
        "backend_receipt_sha256": SHA_E,
        "scorer_context_fingerprint_sha256": SHA_F,
    }
    defaults.update(changes)
    return connector_binding(context, **defaults)


def four_candidates(context):
    """2 original + 2 successor candidates with distinct canonical coordinates."""

    # Imports are local to keep fixture import order simple.
    from tests.unit.r7_sf_fixtures import pose_input

    return (
        pose_input(
            context,
            candidate_id="original-1",
            source_kind=ORIGINAL_POSE,
            proposal_index=0,
            coordinates=shift_coordinates(dx=0.0),
        ),
        pose_input(
            context,
            candidate_id="original-2",
            source_kind=ORIGINAL_POSE,
            proposal_index=1,
            coordinates=shift_coordinates(dx=0.5),
        ),
        pose_input(
            context,
            candidate_id="successor-1",
            source_kind=SUCCESSOR,
            source_receipt_sha256=SHA_F,
            proposal_index=2,
            coordinates=shift_coordinates(dx=1.0),
        ),
        pose_input(
            context,
            candidate_id="successor-2",
            source_kind=SUCCESSOR,
            source_receipt_sha256=SHA_F,
            proposal_index=3,
            coordinates=shift_coordinates(dx=1.5),
        ),
    )


def batch_for(context, candidates=None):
    return build_external_scoring_batch(
        context, four_candidates(context) if candidates is None else candidates
    )


def make_approval(
    batch,
    binding,
    *,
    scope: str = "SF-0",
    max_calls: int = 4,
    approval_id: str = "wave3-approval-1",
    issued_at_utc: str = ISSUED_AT_UTC,
    expires_at_utc: str = EXPIRES_AT_UTC,
) -> ScoringRunApproval:
    return ScoringRunApproval.create(
        approval_id=approval_id,
        scope=scope,
        target_id=batch.target_id,
        candidate_set_sha256=candidate_set_sha256(batch),
        context_fingerprint_sha256=batch.context.fingerprint_sha256,
        binding_sha256=binding_identity_sha256(binding),
        backend_id=binding.backend_id,
        implementation_source_sha256=binding.implementation_source_sha256,
        scorer_config_fingerprint_sha256=binding.scorer_config_fingerprint_sha256,
        max_calls=max_calls,
        issued_at_utc=issued_at_utc,
        expires_at_utc=expires_at_utc,
    )


def make_mock_scorer(context, binding, **kwargs):
    kwargs.setdefault("backend_id", binding.backend_id)
    return MockExternalScorer(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        config_fingerprint_sha256=context.scorer_config_sha256,
        **kwargs,
    )


def make_runner(
    context,
    binding,
    *,
    facts=None,
    scorer=None,
    ledger=None,
) -> ExternalScoringRunner:
    return ExternalScoringRunner(
        context=context,
        binding=binding,
        facts=facts,
        scorer=scorer,
        ledger=ledger,
    )


class RecordingCancellingScorer:
    """Seam-compatible mock that cancels selected proposal indices."""

    external_scorer_seam = SEAM_CONTRACT

    def __init__(self, context, binding, *, cancel_indices=()):
        self.scorer_id = context.scorer_id
        self.scorer_version = context.scorer_version
        self.config_fingerprint_sha256 = context.scorer_config_sha256
        self.backend_id = binding.backend_id
        self.receipt_sha256 = hashlib.sha256(
            json.dumps(
                {
                    "schema_id": "betelgeuze.r7_sf_recording_cancel_scorer/1.0.0",
                    "scorer_id": self.scorer_id,
                    "config": self.config_fingerprint_sha256,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        self.cancel_indices = frozenset(cancel_indices)
        self.calls: list[int] = []

    def score(self, proposal, *, context):
        self.calls.append(proposal.proposal_index)
        if proposal.proposal_index in self.cancel_indices:
            raise ScoringCallCancelled("test cancellation at proposal index")
        return -1.25


def target_context_inputs(context) -> TargetContextInputs:
    return TargetContextInputs(
        target_id=context.target_id,
        receptor=ReceptorContextIdentity(
            target_id=context.target_id,
            receptor_system_sha256=context.receptor_system_sha256,
            receptor_atom_count=context.receptor_atom_count,
            pocket_definition_sha256=context.pocket_definition_sha256,
        ),
        ligand_reference=LigandReferenceIdentity(
            target_id=context.target_id,
            ligand_topology=context.ligand_topology,
            ligand_partial_charges_sha256=context.ligand_partial_charges_sha256,
            charge_model=context.charge_model,
            reference=context.reference,
        ),
        scorer=ScorerContextIdentity(
            scorer_id=context.scorer_id,
            scorer_version=context.scorer_version,
            scorer_config_sha256=context.scorer_config_sha256,
            problem_fingerprint_sha256=context.problem_fingerprint_sha256,
            search_space_fingerprint_sha256=(
                context.search_space_fingerprint_sha256
            ),
        ),
    )
