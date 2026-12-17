"""SF-1B prepared-artifact hand-off: context, proposal identities, worker dry-run.

This MAIN-owned integration layer connects the SF-1A prepared artifact
(loaded through ``r7_sf1a_artifact_store.load_sf1a_run`` or supplied in memory)
to the SF-1B common context and the native-worker request dry-run.  It never
reads the original CASF inputs, never calls a scorer and never imports the
native extension.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b
from betelgeuze_engine_v2.molecular.models import AllAtomSystem

PREPARED_RUN_CONTEXT_CONTRACT = "r7-sf1b-prepared-run-context/1.0.0"
NATIVE_WORKER_REQUEST_CONTRACT = "r7-sf1b-native-worker-request/1.0.0"
NATIVE_WORKER_DRY_RUN_STATUS = "HOLD"


@dataclass(frozen=True, slots=True)
class PreparedRunContext:
    """Digest-bound SF-1B context plus per-candidate proposal identities."""

    contract: str
    context: sf1b.AuthenticatedContext
    proposal_identities: tuple[tuple[str, str], ...]
    worker_dry_run: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "context": self.context.to_dict(),
            "proposal_identities": [
                [candidate_id, digest]
                for candidate_id, digest in self.proposal_identities
            ],
            "worker_dry_run": dict(self.worker_dry_run),
        }


def _native_worker_request_payload(
    *,
    context: sf1b.AuthenticatedContext,
    proposal_identities: Mapping[str, str],
    bound: prep.BoundPreparationSet,
) -> dict[str, Any]:
    candidates = []
    for candidate_id, digest in proposal_identities.items():
        candidates.append(
            {
                "candidate_id": candidate_id,
                "proposal_identity_sha256": digest,
            }
        )
    return {
        "contract": NATIVE_WORKER_REQUEST_CONTRACT,
        "target_id": context.target_id,
        "context": context.to_dict(),
        "candidates": candidates,
        "bound_set_digest_sha256": bound.digest_sha256,
        "scorer_called": False,
        "evaluator_calls": 0,
    }


def build_prepared_run_context(
    *,
    bound: prep.BoundPreparationSet,
    receptor_system: AllAtomSystem,
    ligand_systems: Mapping[str, AllAtomSystem],
    reference_system: AllAtomSystem,
    reference_coordinates_sha256: str,
    expected_candidates: Sequence[str] | None = None,
) -> PreparedRunContext:
    """Build the SF-1B context, proposal identities and worker dry-run."""

    context = sf1b.build_authenticated_context(
        bound=bound,
        receptor_system=receptor_system,
        ligand_systems=ligand_systems,
        reference_system=reference_system,
        reference_coordinates_sha256=reference_coordinates_sha256,
    )
    identities = sf1b.candidate_proposal_identities(bound=bound, context=context)
    ordered = tuple(identities.items())
    payload = _native_worker_request_payload(
        context=context,
        proposal_identities=identities,
        bound=bound,
    )
    dry_run = sf1b.dry_run_worker_serialization(
        lambda: payload,
        expected_candidates=expected_candidates,
    )
    return PreparedRunContext(
        contract=PREPARED_RUN_CONTEXT_CONTRACT,
        context=context,
        proposal_identities=ordered,
        worker_dry_run=dry_run,
    )


__all__ = [
    "PREPARED_RUN_CONTEXT_CONTRACT",
    "NATIVE_WORKER_REQUEST_CONTRACT",
    "NATIVE_WORKER_DRY_RUN_STATUS",
    "PreparedRunContext",
    "build_prepared_run_context",
]
