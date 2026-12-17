"""Independent checks that Wave 3 target contexts are built per target, not borrowed."""

from __future__ import annotations

from dataclasses import replace

import pytest

from betelgeuze_engine_v2.docking.external_scoring_context import (
    SharedExternalScoringContextRegistry,
)
from betelgeuze_engine_v2.docking.external_target_context_contract import (
    TARGET_CONTEXT_IDENTITY_MISMATCH,
    TARGET_CONTEXT_MIXING,
    TargetContextContractError,
    assert_context_matches_inputs,
    build_shared_target_context,
    create_target_scoring_context,
    register_target_scoring_context,
)
from tests.unit.r7_sf_fixtures import SHA_B
from tests.unit.r7_sf_wave3_fixtures import target_context_inputs, wave3_context


def test_distinct_targets_get_distinct_contexts_and_receptor_identities() -> None:
    first_context = wave3_context()
    second_context = wave3_context(
        target_id="2xyz",
        receptor_system_sha256=SHA_B,
    )
    first = create_target_scoring_context(target_context_inputs(first_context))
    second = create_target_scoring_context(target_context_inputs(second_context))

    assert first.target_id == "1abc"
    assert second.target_id == "2xyz"
    assert first.receptor_system_sha256 != second.receptor_system_sha256
    assert first.fingerprint_sha256 != second.fingerprint_sha256


def test_loader_must_return_the_requested_targets_inputs() -> None:
    first_context = wave3_context()
    foreign_context = wave3_context(target_id="2xyz")
    registry = SharedExternalScoringContextRegistry()

    with pytest.raises(TargetContextContractError) as exc:
        build_shared_target_context(
            first_context.target_id,
            loader=lambda _target_id: target_context_inputs(foreign_context),
            registry=registry,
        )
    assert exc.value.code == TARGET_CONTEXT_IDENTITY_MISMATCH
    assert registry.target_ids == ()


def test_registry_rejects_two_contexts_for_one_target() -> None:
    context = wave3_context()
    inputs = target_context_inputs(context)
    registry = SharedExternalScoringContextRegistry()

    register_target_scoring_context(inputs, registry=registry)
    changed = replace(
        inputs,
        receptor=replace(inputs.receptor, receptor_system_sha256=SHA_B),
    )
    with pytest.raises(TargetContextContractError) as exc:
        register_target_scoring_context(changed, registry=registry)
    assert exc.value.code == TARGET_CONTEXT_MIXING
    assert registry.target_ids == (context.target_id,)


def test_reference_and_ligand_changes_invalidate_inputs_identity() -> None:
    context = wave3_context()
    inputs = target_context_inputs(context)

    changed_ligand = replace(
        inputs,
        ligand_reference=replace(
            inputs.ligand_reference, ligand_partial_charges_sha256=SHA_B
        ),
    )
    assert changed_ligand.identity_sha256 != inputs.identity_sha256
    assert (
        create_target_scoring_context(changed_ligand).fingerprint_sha256
        != create_target_scoring_context(inputs).fingerprint_sha256
    )
    with pytest.raises(TargetContextContractError) as exc:
        assert_context_matches_inputs(context, changed_ligand)
    assert exc.value.code == TARGET_CONTEXT_IDENTITY_MISMATCH
