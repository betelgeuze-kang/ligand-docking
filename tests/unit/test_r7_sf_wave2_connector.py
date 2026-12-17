"""Wave 2 tests for the real scorer interface connector (calls stay blocked)."""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.external_pose_adapter import (
    INVALID_CANDIDATE,
    ORIGINAL_POSE,
    SUCCESSOR,
    ExternalPoseAdapterError,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (
    BACKEND_IDENTITY_MISMATCH,
    CONTEXT_MISMATCH,
    DRY_RUN_CONTRACT,
    PROPOSAL_MISMATCH,
    REAL_SCORER_INTERFACE_MISMATCH,
    REAL_SCORER_CALL_BLOCKED,
    REAL_SCORER_MODULE,
    REAL_SCORER_QUALNAME,
    REAL_SCORER_SCORE_PARAMETERS,
    SCORER_CONFIG_MISMATCH,
    SCORER_IDENTITY_MISMATCH,
    ExternalScorerConnectorError,
    RealScorerCallBlockedError,
    build_real_scorer_call_plan,
    create_candidate_scorer_binding,
    dry_run_external_scorer_batch,
    request_real_scorer_call,
    verify_connector_backend_identity,
    verify_proposal_for_real_scorer,
    verify_real_scorer_binding,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    ExternalScoringBatchError,
    build_external_scoring_batch,
)
from tests.unit.r7_sf_fixtures import SHA_A, SHA_B, SHA_E, scoring_context
from tests.unit.r7_sf_wave2_fixtures import (
    connector_binding,
    connector_candidate,
    adapted_proposal,
    perturbed_facts,
    real_scorer_context,
    real_scorer_facts,
)

BROKEN_COORDINATES = (
    (0.0, 0.0, 0.0),
    (5.0, 0.0, 0.0),
    (-0.36, 1.03, 0.0),
    (-0.36, -0.51, 0.89),
    (-0.36, -0.51, -0.89),
    (5.0, 2.0, 0.0),
)

MODULES = (
    "external_candidate_ingestion.py",
    "external_scorer_connector.py",
    "external_pose_adapter.py",
    "external_scoring_context.py",
    "external_scoring_batch.py",
    "successor_score_record.py",
)
FORBIDDEN_CALLS = frozenset(
    {
        "score",
        "score_terms",
        "score_terms_batch",
        "score_batch",
        "score_descriptor",
        "qualification_document",
    }
)
FORBIDDEN_NAMES = frozenset({"NativeScorerV1", "ChemistryPoseScorerV1"})


def test_real_interface_facts_are_reviewed_and_lazy() -> None:
    facts = real_scorer_facts()
    assert facts.module == REAL_SCORER_MODULE
    assert facts.qualname == REAL_SCORER_QUALNAME
    assert facts.scorer_id
    assert facts.scorer_version
    assert facts.validated_for_docking_ranking is False
    assert facts.score_parameters == REAL_SCORER_SCORE_PARAMETERS
    assert facts.score_accepts_context is False
    assert facts.has_assert_proposal_identity is True
    assert facts.has_assert_bound_state is True
    assert facts.to_dict()["score_parameters"] == list(REAL_SCORER_SCORE_PARAMETERS)
    assert facts.to_dict()["contract"].startswith("r7-sf-chemistry-pose-scorer")


def test_valid_binding_and_backend_identity_helper() -> None:
    context = real_scorer_context()
    binding = connector_binding(context)
    facts = real_scorer_facts()
    assert verify_real_scorer_binding(context, binding, facts=facts) == facts
    assert verify_connector_backend_identity(
        binding, expected_backend_id="mock-backend-r7"
    ) == "mock-backend-r7"
    with pytest.raises(ExternalScorerConnectorError) as exc:
        verify_connector_backend_identity(
            binding, expected_backend_id="mock-backend-other"
        )
    assert exc.value.code == BACKEND_IDENTITY_MISMATCH
    assert exc.value.field_name == "backend_id"
    with pytest.raises(TypeError):
        verify_connector_backend_identity(object(), expected_backend_id="mock-backend-r7")
    with pytest.raises(ValueError):
        verify_connector_backend_identity(binding, expected_backend_id="bad id")


def test_binding_rejects_shared_context_and_scorer_config_mismatch() -> None:
    context = real_scorer_context()
    base = connector_binding(context)
    facts = real_scorer_facts()
    other_context = real_scorer_context(receptor_system_sha256=SHA_B)
    cases = (
        (
            {"shared_context_fingerprint_sha256": other_context.fingerprint_sha256},
            CONTEXT_MISMATCH,
            "shared_context_fingerprint_sha256",
        ),
        ({"scorer_id": "other-scorer"}, SCORER_IDENTITY_MISMATCH, "scorer_id"),
        (
            {"scorer_version": "9.9.9"},
            SCORER_IDENTITY_MISMATCH,
            "scorer_version",
        ),
        (
            {"scorer_config_fingerprint_sha256": SHA_A},
            SCORER_CONFIG_MISMATCH,
            "scorer_config_fingerprint_sha256",
        ),
        (
            {"problem_fingerprint_sha256": SHA_A},
            CONTEXT_MISMATCH,
            "problem_fingerprint_sha256",
        ),
        (
            {"search_space_fingerprint_sha256": SHA_A},
            CONTEXT_MISMATCH,
            "search_space_fingerprint_sha256",
        ),
    )
    for changes, code, field_name in cases:
        with pytest.raises(ExternalScorerConnectorError) as exc:
            verify_real_scorer_binding(
                context, replace(base, **changes), facts=facts
            )
        assert exc.value.code == code
        assert exc.value.field_name == field_name


def test_binding_rejects_changed_real_interface_facts() -> None:
    context = real_scorer_context()
    binding = connector_binding(context)
    facts = real_scorer_facts()
    cases = (
        ({"module": "another.module"}, REAL_SCORER_INTERFACE_MISMATCH),
        ({"qualname": "NativeScorerV1"}, REAL_SCORER_INTERFACE_MISMATCH),
        ({"scorer_id": "other-scorer"}, SCORER_IDENTITY_MISMATCH),
        ({"scorer_version": "9.9.9"}, SCORER_IDENTITY_MISMATCH),
        (
            {"score_parameters": ("self", "proposal", "context")},
            REAL_SCORER_INTERFACE_MISMATCH,
        ),
        ({"score_accepts_context": True}, REAL_SCORER_INTERFACE_MISMATCH),
        (
            {"has_assert_proposal_identity": False},
            REAL_SCORER_INTERFACE_MISMATCH,
        ),
        ({"has_assert_bound_state": False}, REAL_SCORER_INTERFACE_MISMATCH),
        (
            {"validated_for_docking_ranking": True},
            REAL_SCORER_INTERFACE_MISMATCH,
        ),
    )
    for changes, code in cases:
        with pytest.raises(ExternalScorerConnectorError) as exc:
            verify_real_scorer_binding(
                context,
                binding,
                facts=perturbed_facts(facts, **changes),
            )
        assert exc.value.code == code


def test_proposal_verification_accepts_adapted_and_rejects_mismatches() -> None:
    context = real_scorer_context()
    binding = connector_binding(context)
    proposal = adapted_proposal(context)
    fingerprint = verify_proposal_for_real_scorer(
        proposal, context=context, binding=binding
    )
    assert fingerprint == proposal.fingerprint_sha256
    assert (
        verify_proposal_for_real_scorer(
            proposal,
            context=context,
            binding=binding,
            expected_proposal_fingerprint_sha256=fingerprint,
        )
        == fingerprint
    )
    with pytest.raises(ExternalScorerConnectorError) as exc:
        verify_proposal_for_real_scorer(
            proposal,
            context=context,
            binding=binding,
            expected_proposal_fingerprint_sha256=SHA_A,
        )
    assert exc.value.code == PROPOSAL_MISMATCH
    with pytest.raises(ExternalScorerConnectorError) as exc:
        verify_proposal_for_real_scorer(object(), context=context, binding=binding)
    assert exc.value.code == PROPOSAL_MISMATCH

    other_context = real_scorer_context(problem_fingerprint_sha256=SHA_A)
    other_proposal = adapted_proposal(other_context)
    with pytest.raises(ExternalScorerConnectorError) as exc:
        verify_proposal_for_real_scorer(
            other_proposal, context=context, binding=binding
        )
    assert exc.value.code == PROPOSAL_MISMATCH

    tampered = replace(proposal)
    object.__setattr__(tampered, "coordinates", proposal.coordinates + 1.0)
    with pytest.raises(ExternalScorerConnectorError) as exc:
        verify_proposal_for_real_scorer(tampered, context=context, binding=binding)
    assert exc.value.code == PROPOSAL_MISMATCH


def test_call_plan_records_identities_and_never_authorizes_a_call() -> None:
    context = real_scorer_context()
    binding = connector_binding(context)
    facts = real_scorer_facts()
    original = connector_candidate(context, candidate_id="original-1")
    successor = connector_candidate(
        context,
        candidate_id="successor-1",
        source_kind=SUCCESSOR,
        source_receipt_sha256=SHA_E,
    )
    original_plan = build_real_scorer_call_plan(
        original, context=context, binding=binding, facts=facts
    )
    successor_plan = build_real_scorer_call_plan(
        successor, context=context, binding=binding, facts=facts
    )
    assert original_plan.source_kind == ORIGINAL_POSE
    assert original_plan.source_receipt_sha256 is None
    assert successor_plan.source_kind == SUCCESSOR
    assert successor_plan.source_receipt_sha256 == SHA_E
    for plan in (original_plan, successor_plan):
        assert plan.context_fingerprint_sha256 == context.fingerprint_sha256
        assert plan.backend_id == binding.backend_id
        assert plan.scorer_config_fingerprint_sha256 == (
            binding.scorer_config_fingerprint_sha256
        )
        assert plan.scorer_context_fingerprint_sha256 == (
            binding.scorer_context_fingerprint_sha256
        )
        assert plan.problem_fingerprint_sha256 == context.problem_fingerprint_sha256
        assert plan.proposal_fingerprint_sha256
        assert plan.coordinate_evidence_sha256
        assert plan.interface_module == facts.module
        assert plan.interface_qualname == facts.qualname
        assert plan.score_parameters == REAL_SCORER_SCORE_PARAMETERS
        assert plan.score_accepts_context is False
        assert plan.validated_for_docking_ranking is False
        assert plan.real_scorer_call_approved is False
        assert plan.authorization_status == "NOT_APPROVED"
        assert plan.real_scorer_called is False
        assert plan.call_attempted is False
        payload = plan.to_dict()
        assert payload["call_plan_sha256"] == plan.call_plan_sha256
        assert payload["blocked_reason"] == "blocked: real scorer call not approved"
        assert payload["invocation_target"] == "ChemistryPoseScorerV1.score(proposal)"
        assert payload["call_attempted"] is False
        assert payload["real_scorer_called"] is False
    assert original_plan.coordinate_evidence_sha256 == (
        successor_plan.coordinate_evidence_sha256
    )
    rebuilt = build_real_scorer_call_plan(
        original, context=context, binding=binding, facts=facts
    )
    assert rebuilt.call_plan_sha256 == original_plan.call_plan_sha256

    foreign = connector_candidate(
        real_scorer_context(receptor_system_sha256=SHA_B),
        candidate_id="foreign",
    )
    with pytest.raises(ExternalScorerConnectorError) as exc:
        build_real_scorer_call_plan(
            foreign, context=context, binding=binding, facts=facts
        )
    assert exc.value.code == CONTEXT_MISMATCH

    broken = connector_candidate(
        context, candidate_id="broken", coordinates=BROKEN_COORDINATES
    )
    with pytest.raises(ExternalPoseAdapterError) as exc:
        build_real_scorer_call_plan(
            broken, context=context, binding=binding, facts=facts
        )
    assert exc.value.code == INVALID_CANDIDATE


def test_blocked_guard_raises_with_the_plan_hash_and_no_call() -> None:
    context = real_scorer_context()
    binding = connector_binding(context)
    facts = real_scorer_facts()
    candidate = connector_candidate(context, candidate_id="blocked-1")
    plan = build_real_scorer_call_plan(
        candidate, context=context, binding=binding, facts=facts
    )
    with pytest.raises(RealScorerCallBlockedError) as exc:
        request_real_scorer_call(
            candidate, context=context, binding=binding, facts=facts
        )
    assert exc.value.code == REAL_SCORER_CALL_BLOCKED
    assert str(exc.value) == (
        f"blocked: real scorer call not approved (call plan {plan.call_plan_sha256})"
    )
    assert exc.value.call_plan_sha256 == plan.call_plan_sha256
    assert exc.value.real_scorer_called is False
    assert exc.value.call_attempted is False


def test_dry_run_plans_original_and_successor_and_accounts_failures() -> None:
    context = real_scorer_context()
    binding = connector_binding(context)
    facts = real_scorer_facts()
    original = connector_candidate(context, candidate_id="original-1")
    successor = connector_candidate(
        context,
        candidate_id="successor-1",
        source_kind=SUCCESSOR,
        source_receipt_sha256=SHA_E,
    )
    broken = connector_candidate(
        context, candidate_id="broken-1", coordinates=BROKEN_COORDINATES
    )
    foreign = connector_candidate(
        real_scorer_context(receptor_system_sha256=SHA_B),
        candidate_id="foreign-1",
    )
    with pytest.raises(ExternalScoringBatchError) as exc:
        build_external_scoring_batch(
            context, (original, successor, broken, foreign)
        )
    assert exc.value.code == "POCKET_CONTEXT_MISMATCH"
    batch = build_external_scoring_batch(
        context, (original, successor, broken)
    )
    result = dry_run_external_scorer_batch(batch, binding=binding, facts=facts)
    assert result.contract == DRY_RUN_CONTRACT
    assert result.binding == binding
    assert result.context_fingerprint_sha256 == context.fingerprint_sha256
    assert result.summary() == {
        "requested": 3,
        "planned": 2,
        "failed": 1,
        "call_attempted": 0,
        "real_scorer_called": 0,
    }
    assert result.planned_count == 2
    assert result.failed_count == 1
    assert result.real_scorer_call_approved is False
    assert result.authorization_status == "NOT_APPROVED"
    assert result.call_attempted_count == 0
    assert result.real_scorer_call_count == 0
    rows = {row.candidate_id: row for row in result.rows}
    assert rows["original-1"].row_status == "PLANNED"
    assert rows["original-1"].source_kind == ORIGINAL_POSE
    assert rows["original-1"].source_receipt_sha256 is None
    assert rows["original-1"].call_attempted is False
    assert rows["successor-1"].row_status == "PLANNED"
    assert rows["successor-1"].source_kind == SUCCESSOR
    assert rows["successor-1"].source_receipt_sha256 == SHA_E
    assert rows["successor-1"].call_attempted is False
    assert rows["broken-1"].row_status == "FAILED"
    assert rows["broken-1"].error_code == INVALID_CANDIDATE
    assert rows["broken-1"].call_attempted is False
    for row in rows.values():
        if row.row_status == "PLANNED":
            assert row.call_plan_sha256
            assert row.proposal_fingerprint_sha256
            assert row.coordinate_evidence_sha256
            assert row.backend_id == binding.backend_id
            assert row.scorer_config_fingerprint_sha256 == (
                binding.scorer_config_fingerprint_sha256
            )
    cost = result.cost_estimate
    assert cost.requested_candidate_count == 3
    assert cost.eligible_score_call_count == 3
    assert cost.ligand_atom_count == context.atom_count
    assert cost.coordinate_values_total == 3 * context.atom_count * 3
    pair_checks = context.atom_count * (context.atom_count - 1) // 2 - (
        cost.ligand_bond_count
    )
    assert pair_checks >= 0
    assert cost.ligand_pair_count == pair_checks
    assert cost.per_candidate_units == (
        1 + context.atom_count + 3 * context.atom_count + pair_checks
    )
    assert cost.proposed_cost_units == (
        cost.target_context_units + 3 * cost.per_candidate_units
    )
    payload = result.to_dict()
    assert payload["result_sha256"] == result.result_sha256
    assert payload["blocked_reason"] == "blocked: real scorer call not approved"
    assert payload["summary"] == result.summary()
    repeated = dry_run_external_scorer_batch(batch, binding=binding, facts=facts)
    assert repeated.result_sha256 == result.result_sha256


def test_dry_run_rejects_bad_binding_before_producing_rows() -> None:
    context = real_scorer_context()
    binding = connector_binding(context)
    facts = real_scorer_facts()
    batch = build_external_scoring_batch(
        context, (connector_candidate(context, candidate_id="original-1"),)
    )
    with pytest.raises(ExternalScorerConnectorError) as exc:
        dry_run_external_scorer_batch(
            batch,
            binding=replace(binding, scorer_config_fingerprint_sha256=SHA_A),
            facts=facts,
        )
    assert exc.value.code == SCORER_CONFIG_MISMATCH
    with pytest.raises(ExternalScorerConnectorError) as exc:
        dry_run_external_scorer_batch(
            batch,
            binding=binding,
            facts=perturbed_facts(
                facts, validated_for_docking_ranking=True
            ),
        )
    assert exc.value.code == REAL_SCORER_INTERFACE_MISMATCH


def test_create_binding_validates_inputs_and_copies_context_identities() -> None:
    context = real_scorer_context()
    binding = create_candidate_scorer_binding(
        context=context,
        backend_id="mock-backend-r7",
        implementation_source_sha256=SHA_A,
        backend_options_fingerprint_sha256=SHA_B,
        backend_receipt_sha256=SHA_E,
        scorer_context_fingerprint_sha256=SHA_E,
    )
    assert binding.shared_context_fingerprint_sha256 == context.fingerprint_sha256
    assert binding.scorer_id == context.scorer_id
    assert binding.scorer_version == context.scorer_version
    assert binding.problem_fingerprint_sha256 == context.problem_fingerprint_sha256
    assert binding.search_space_fingerprint_sha256 == (
        context.search_space_fingerprint_sha256
    )
    with pytest.raises(TypeError):
        create_candidate_scorer_binding(
            context=object(),  # type: ignore[arg-type]
            backend_id="mock-backend-r7",
            implementation_source_sha256=SHA_A,
            backend_options_fingerprint_sha256=SHA_B,
            backend_receipt_sha256=SHA_E,
            scorer_context_fingerprint_sha256=SHA_E,
        )
    with pytest.raises(ValueError):
        create_candidate_scorer_binding(
            context=scoring_context(),
            backend_id="mock-backend-r7",
            implementation_source_sha256="not-a-digest",
            backend_options_fingerprint_sha256=SHA_B,
            backend_receipt_sha256=SHA_E,
            scorer_context_fingerprint_sha256=SHA_E,
        )


def test_wave2_modules_contain_no_real_scorer_call_syntax() -> None:
    root = Path(__file__).resolve().parents[2] / "betelgeuze_engine_v2" / "docking"
    assert root.is_dir()
    for module_name in MODULES:
        tree = ast.parse((root / module_name).read_text(encoding="utf-8"))
        allowed_calls = (
            {"score"}
            if module_name == "external_scoring_batch.py"
            else set()
        )
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "scorer_v1" not in alias.name, (
                        f"{module_name} imports the real scorer module"
                    )
            if isinstance(node, ast.ImportFrom):
                assert "scorer_v1" not in (node.module or ""), (
                    f"{module_name} imports from the real scorer module"
                )
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    assert (
                        node.func.attr not in FORBIDDEN_CALLS - allowed_calls
                    ), (
                        f"{module_name} calls forbidden method {node.func.attr}"
                    )
                if isinstance(node.func, ast.Name):
                    assert node.func.id not in FORBIDDEN_NAMES, (
                        f"{module_name} calls forbidden name {node.func.id}"
                    )
            if isinstance(node, ast.Name):
                assert node.id not in FORBIDDEN_NAMES, (
                    f"{module_name} references forbidden name {node.id}"
                )
