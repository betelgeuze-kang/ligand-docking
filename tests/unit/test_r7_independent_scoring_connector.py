"""Independent adversarial QA for the R7-SF external-scorer connector seam.

The tests use synthetic contexts, candidates, and interface facts only.  They
never construct or call the real chemistry scorer; interface facts are supplied
explicitly where required.  Agent B's modules are imported read-only and the
module skips when the connector seam is not present yet.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

pytest.importorskip("betelgeuze_engine_v2.docking.external_scorer_connector")

from betelgeuze_engine_v2.docking.external_pose_adapter import (  # noqa: E402
    ORIGINAL_POSE,
    SUCCESSOR,
    ExternalPoseAdapterError,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (  # noqa: E402
    build_external_scoring_batch,
    make_external_pose_input,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (  # noqa: E402
    ExternalLigandTopology,
    ExternalReferenceBinding,
    ExternalScoringContext,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (  # noqa: E402
    CONNECTOR_CONTRACT,
    DRY_RUN_CONTRACT,
    INTERFACE_FACTS_CONTRACT,
    REAL_SCORER_CALL_BLOCKED,
    REAL_SCORER_INTERFACE_MISMATCH,
    SCORER_CONFIG_MISMATCH,
    SCORER_IDENTITY_MISMATCH,
    BACKEND_IDENTITY_MISMATCH,
    CONTEXT_MISMATCH,
    ChemistryPoseScorerV1InterfaceFacts,
    ExternalScorerConnectorError,
    RealScorerCallBlockedError,
    build_real_scorer_call_plan,
    create_candidate_scorer_binding,
    dry_run_external_scorer_batch,
    request_real_scorer_call,
    verify_connector_backend_identity,
    verify_real_scorer_binding,
)

SHA_1 = "1" * 64
SHA_2 = "2" * 64
SHA_3 = "3" * 64
SHA_4 = "4" * 64
SHA_5 = "5" * 64
SHA_6 = "6" * 64
SHA_7 = "7" * 64
SHA_8 = "8" * 64
SHA_9 = "9" * 64
OTHER_SHA = "c" * 64
RECEIPT_SHA = "b" * 64
TOPOLOGY_COORDINATES = (
    (0.0, 0.0, 0.0),
    (1.43, 0.0, 0.0),
    (-0.36, 1.03, 0.0),
)
TOPOLOGY_ELEMENTS = ("C", "O", "H")
TOPOLOGY_BONDS = ((0, 1), (0, 2))


def _context(**overrides) -> ExternalScoringContext:
    payload = {
        "target_id": "1abc",
        "receptor_system_sha256": SHA_5,
        "receptor_atom_count": 100,
        "ligand_topology": ExternalLigandTopology(
            elements=TOPOLOGY_ELEMENTS,
            bonds=TOPOLOGY_BONDS,
            formal_charges=(0, 0, 0),
            system_sha256=SHA_1,
        ),
        "ligand_partial_charges_sha256": SHA_6,
        "charge_model": "gasteiger",
        "reference": ExternalReferenceBinding(
            reference_ligand_sha256=SHA_2,
            reference_residue_sha256=SHA_3,
            mapping_sha256=SHA_4,
            coordinate_frame_id="qa-frame",
        ),
        "pocket_definition_sha256": SHA_7,
        "scorer_id": "qa-mock-scorer",
        "scorer_version": "1.0.0",
        "scorer_config_sha256": SHA_8,
        "problem_fingerprint_sha256": SHA_9,
        "search_space_fingerprint_sha256": SHA_2,
    }
    payload.update(overrides)
    return ExternalScoringContext(**payload)


def _candidate(
    context: ExternalScoringContext,
    *,
    candidate_id: str = "candidate-1",
    source_kind: str = ORIGINAL_POSE,
    source_receipt_sha256: str | None = None,
    coordinates=TOPOLOGY_COORDINATES,
):
    return make_external_pose_input(
        context=context,
        candidate_id=candidate_id,
        source_kind=source_kind,
        source_receipt_sha256=source_receipt_sha256,
        coordinates=coordinates,
        elements=TOPOLOGY_ELEMENTS,
    )


def _binding(context: ExternalScoringContext):
    return create_candidate_scorer_binding(
        context=context,
        backend_id="qa-backend",
        implementation_source_sha256=SHA_4,
        backend="python_reference",
        backend_version="1.0.0",
        backend_options_fingerprint_sha256=SHA_5,
        backend_receipt_sha256=SHA_6,
        scorer_context_fingerprint_sha256=SHA_7,
    )


def _facts(context: ExternalScoringContext, **overrides):
    payload = {
        "module": "betelgeuze_engine_v2.docking.scorer_v1",
        "qualname": "ChemistryPoseScorerV1",
        "scorer_id": context.scorer_id,
        "scorer_version": context.scorer_version,
        "validated_for_docking_ranking": False,
        "score_parameters": ("self", "proposal"),
        "score_accepts_context": False,
        "has_assert_proposal_identity": True,
        "has_assert_bound_state": True,
    }
    payload.update(overrides)
    return ChemistryPoseScorerV1InterfaceFacts(**payload)


def test_connector_contract_identities_are_pinned() -> None:
    assert CONNECTOR_CONTRACT == "r7-sf-external-scorer-connector/1.0.0"
    assert DRY_RUN_CONTRACT == "r7-sf-external-scorer-dry-run/1.0.0"
    assert (
        INTERFACE_FACTS_CONTRACT
        == "r7-sf-chemistry-pose-scorer-v1-interface-facts/1.0.0"
    )
    assert BACKEND_IDENTITY_MISMATCH == "SCORER_BACKEND_MISMATCH"
    assert CONTEXT_MISMATCH == "SCORER_CONTEXT_MISMATCH"
    assert SCORER_CONFIG_MISMATCH == "SCORER_CONFIG_MISMATCH"
    assert SCORER_IDENTITY_MISMATCH == "SCORER_IDENTITY_MISMATCH"
    assert REAL_SCORER_CALL_BLOCKED == "REAL_SCORER_CALL_BLOCKED"
    assert REAL_SCORER_INTERFACE_MISMATCH == "REAL_SCORER_INTERFACE_MISMATCH"


def test_binding_is_drawn_from_context_and_backend_id_is_checked() -> None:
    context = _context()
    binding = _binding(context)
    facts = _facts(context)
    assert binding.shared_context_fingerprint_sha256 == context.fingerprint_sha256
    assert binding.scorer_id == context.scorer_id
    assert binding.scorer_version == context.scorer_version
    assert binding.scorer_config_fingerprint_sha256 == context.scorer_config_sha256
    assert binding.problem_fingerprint_sha256 == context.problem_fingerprint_sha256
    assert binding.search_space_fingerprint_sha256 == (
        context.search_space_fingerprint_sha256
    )
    assert verify_real_scorer_binding(context, binding, facts=facts) is facts
    assert verify_connector_backend_identity(
        binding, expected_backend_id="qa-backend"
    ) == "qa-backend"
    with pytest.raises(ExternalScorerConnectorError) as excinfo:
        verify_connector_backend_identity(binding, expected_backend_id="other-backend")
    assert excinfo.value.code == BACKEND_IDENTITY_MISMATCH


@pytest.mark.parametrize(
    "change,expected",
    [
        ({"shared_context_fingerprint_sha256": OTHER_SHA}, CONTEXT_MISMATCH),
        ({"scorer_id": "other-scorer"}, SCORER_IDENTITY_MISMATCH),
        ({"scorer_version": "9.9.9"}, SCORER_IDENTITY_MISMATCH),
        ({"problem_fingerprint_sha256": OTHER_SHA}, CONTEXT_MISMATCH),
        ({"search_space_fingerprint_sha256": OTHER_SHA}, CONTEXT_MISMATCH),
        ({"scorer_config_fingerprint_sha256": OTHER_SHA}, SCORER_CONFIG_MISMATCH),
    ],
)
def test_binding_context_identity_mismatch_fails_closed(
    change: dict, expected: str
) -> None:
    context = _context()
    binding = replace(_binding(context), **change)
    with pytest.raises(ExternalScorerConnectorError) as excinfo:
        verify_real_scorer_binding(context, binding, facts=_facts(context))
    assert excinfo.value.code == expected


def test_binding_for_other_context_is_rejected() -> None:
    context = _context()
    other = _context(pocket_definition_sha256=OTHER_SHA)
    with pytest.raises(ExternalScorerConnectorError) as excinfo:
        verify_real_scorer_binding(
            other, _binding(context), facts=_facts(context)
        )
    assert excinfo.value.code == CONTEXT_MISMATCH


@pytest.mark.parametrize(
    "change,expected",
    [
        ({"module": "another.module"}, REAL_SCORER_INTERFACE_MISMATCH),
        ({"qualname": "AnotherScorer"}, REAL_SCORER_INTERFACE_MISMATCH),
        ({"scorer_id": "other-scorer"}, SCORER_IDENTITY_MISMATCH),
        ({"scorer_version": "9.9.9"}, SCORER_IDENTITY_MISMATCH),
        (
            {"score_parameters": ("self", "proposal", "context")},
            REAL_SCORER_INTERFACE_MISMATCH,
        ),
        ({"score_accepts_context": True}, REAL_SCORER_INTERFACE_MISMATCH),
        ({"has_assert_proposal_identity": False}, REAL_SCORER_INTERFACE_MISMATCH),
        ({"has_assert_bound_state": False}, REAL_SCORER_INTERFACE_MISMATCH),
        ({"validated_for_docking_ranking": True}, REAL_SCORER_INTERFACE_MISMATCH),
    ],
)
def test_interface_fact_drift_fails_closed(change: dict, expected: str) -> None:
    context = _context()
    facts = replace(_facts(context), **change)
    with pytest.raises(ExternalScorerConnectorError) as excinfo:
        verify_real_scorer_binding(context, _binding(context), facts=facts)
    assert excinfo.value.code == expected


def test_candidate_from_foreign_context_cannot_build_a_call_plan() -> None:
    context = _context()
    other = _context(pocket_definition_sha256=OTHER_SHA)
    candidate = _candidate(other)
    binding = _binding(context)
    with pytest.raises(ExternalScorerConnectorError) as excinfo:
        build_real_scorer_call_plan(
            candidate,
            context=context,
            binding=binding,
            facts=_facts(context),
        )
    assert excinfo.value.code == CONTEXT_MISMATCH


def test_invalid_geometry_is_rejected_before_planning() -> None:
    context = _context()
    candidate = _candidate(
        context,
        coordinates=((0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (-0.36, 1.03, 0.0)),
    )
    with pytest.raises(ExternalPoseAdapterError) as excinfo:
        build_real_scorer_call_plan(
            candidate,
            context=context,
            binding=_binding(context),
            facts=_facts(context),
        )
    assert excinfo.value.code == "INVALID_CANDIDATE"


def test_call_plan_and_call_attempt_never_authorize_or_call_scorer() -> None:
    context = _context()
    candidate = _candidate(context)
    binding = _binding(context)
    facts = _facts(context)
    plan = build_real_scorer_call_plan(
        candidate,
        context=context,
        binding=binding,
        facts=facts,
    )
    assert plan.real_scorer_call_approved is False
    assert plan.call_attempted is False
    assert plan.real_scorer_called is False
    assert plan.authorization_status == "NOT_APPROVED"
    assert plan.invocation_target == "ChemistryPoseScorerV1.score(proposal)"
    assert len(plan.call_plan_sha256) == 64
    first_digest = plan.call_plan_sha256
    second = build_real_scorer_call_plan(
        candidate,
        context=context,
        binding=binding,
        facts=facts,
    )
    assert second.call_plan_sha256 == first_digest
    payload = plan.to_dict()
    assert payload["real_scorer_call_approved"] is False
    assert payload["real_scorer_called"] is False
    assert payload["call_attempted"] is False
    assert payload["blocked_reason"] == "blocked: real scorer call not approved"

    with pytest.raises(RealScorerCallBlockedError) as excinfo:
        request_real_scorer_call(
            candidate,
            context=context,
            binding=binding,
            facts=facts,
        )
    error = excinfo.value
    assert error.code == REAL_SCORER_CALL_BLOCKED
    assert error.call_plan_sha256 == first_digest
    assert error.call_attempted is False
    assert error.real_scorer_called is False
    assert str(error).startswith("blocked: real scorer call not approved")


def test_successor_plan_keeps_search_receipt_independent_of_scorer_identity() -> None:
    context = _context()
    candidate = _candidate(
        context,
        candidate_id="successor-1",
        source_kind=SUCCESSOR,
        source_receipt_sha256=RECEIPT_SHA,
    )
    plan = build_real_scorer_call_plan(
        candidate,
        context=context,
        binding=_binding(context),
        facts=_facts(context),
    )
    assert plan.source_kind == SUCCESSOR
    assert plan.source_receipt_sha256 == RECEIPT_SHA
    assert plan.backend_receipt_sha256 != plan.coordinate_evidence_sha256


def test_dry_run_preserves_denominator_and_never_attempts_calls() -> None:
    context = _context()
    valid = _candidate(context, candidate_id="valid-1")
    invalid = _candidate(
        context,
        candidate_id="invalid-1",
        coordinates=((0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (-0.36, 1.03, 0.0)),
    )
    batch = build_external_scoring_batch(context, (valid, invalid))
    result = dry_run_external_scorer_batch(
        batch,
        binding=_binding(context),
        facts=_facts(context),
    )
    assert result.requested_count == 2
    assert result.planned_count == 1
    assert result.failed_count == 1
    assert result.call_attempted_count == 0
    assert result.real_scorer_call_count == 0
    assert result.real_scorer_call_approved is False
    assert result.authorization_status == "NOT_APPROVED"
    assert result.summary() == {
        "requested": 2,
        "planned": 1,
        "failed": 1,
        "call_attempted": 0,
        "real_scorer_called": 0,
    }
    assert [row.candidate_id for row in result.rows] == ["valid-1", "invalid-1"]
    assert result.rows[0].row_status == "PLANNED"
    assert result.rows[1].row_status == "FAILED"
    assert result.rows[1].error_code == "INVALID_CANDIDATE"
    assert result.cost_estimate.requested_candidate_count == 2
    payload = result.to_dict()
    assert payload["real_scorer_call_count"] == 0
    assert payload["call_attempted_count"] == 0
    assert payload["real_scorer_call_approved"] is False
    assert payload["blocked_reason"] == "blocked: real scorer call not approved"
