"""Wave 3 tests for the per-target creator/receptor/ligand-reference context contract."""

from __future__ import annotations

from dataclasses import replace

import pytest

from betelgeuze_engine_v2.docking.external_scoring_context import (
    SharedExternalScoringContextRegistry,
)
from betelgeuze_engine_v2.docking.external_target_context_contract import (
    TARGET_CONTEXT_IDENTITY_MISMATCH,
    TARGET_CONTEXT_LOADER_CONTRACT,
    TARGET_CONTEXT_LOADER_RAISED,
    TARGET_CONTEXT_MIXING,
    TargetContextContractError,
    build_shared_target_context,
    assert_context_matches_inputs,
    create_target_scoring_context,
    register_target_scoring_context,
)

from tests.unit.r7_sf_fixtures import SHA_B
from tests.unit.r7_sf_wave3_fixtures import target_context_inputs, wave3_context


def test_context_loader_builds_shared_context_and_reuses_without_reload() -> None:
    context = wave3_context()
    inputs = target_context_inputs(context)
    registry = SharedExternalScoringContextRegistry()
    calls: list[str] = []

    def loader(target_id: str):
        calls.append(target_id)
        return inputs

    first = build_shared_target_context(
        context.target_id, loader=loader, registry=registry
    )
    assert first.loader_called is True
    assert first.reused is False
    assert first.inputs_sha256 == inputs.identity_sha256
    assert first.context.fingerprint_sha256 == context.fingerprint_sha256
    assert first.context.target_id == context.target_id
    assert calls == [context.target_id]

    second = build_shared_target_context(
        context.target_id, loader=loader, registry=registry
    )
    assert second.loader_called is False
    assert second.reused is True
    assert second.context is first.context
    assert calls == [context.target_id]
    assert registry.created_count == 1
    assert registry.reused_count == 1
    assert registry.get(context.target_id) is first.context


def test_loader_return_contract_failure_is_typed() -> None:
    context = wave3_context()
    registry = SharedExternalScoringContextRegistry()
    with pytest.raises(TargetContextContractError) as exc:
        build_shared_target_context(
            context.target_id,
            loader=lambda target_id: object(),  # type: ignore[return-value]
            registry=registry,
        )
    assert exc.value.code == TARGET_CONTEXT_LOADER_CONTRACT
    assert registry.target_ids == ()


def test_loader_exception_is_wrapped_without_creating_context() -> None:
    context = wave3_context()
    registry = SharedExternalScoringContextRegistry()

    def loader(target_id: str):
        raise RuntimeError("synthetic loader failure")

    with pytest.raises(TargetContextContractError) as exc:
        build_shared_target_context(
            context.target_id, loader=loader, registry=registry
        )
    assert exc.value.code == TARGET_CONTEXT_LOADER_RAISED
    assert registry.target_ids == ()


def test_loader_target_identity_mismatch_is_rejected() -> None:
    context = wave3_context()
    other = wave3_context(target_id="2xyz")
    registry = SharedExternalScoringContextRegistry()
    with pytest.raises(TargetContextContractError) as exc:
        build_shared_target_context(
            context.target_id,
            loader=lambda target_id: target_context_inputs(other),
            registry=registry,
        )
    assert exc.value.code == TARGET_CONTEXT_IDENTITY_MISMATCH
    assert registry.target_ids == ()


def test_inputs_reject_subrecord_target_identity_mismatch() -> None:
    inputs = target_context_inputs(wave3_context())
    with pytest.raises(TargetContextContractError) as exc:
        replace(
            inputs,
            receptor=replace(inputs.receptor, target_id="2xyz"),
        )
    assert exc.value.code == TARGET_CONTEXT_IDENTITY_MISMATCH


def test_explicit_register_rejects_mixed_target_context() -> None:
    context = wave3_context()
    inputs = target_context_inputs(context)
    registry = SharedExternalScoringContextRegistry()
    first = register_target_scoring_context(inputs, registry=registry)
    assert first.reused is False
    assert first.context.fingerprint_sha256 == context.fingerprint_sha256

    changed = replace(
        inputs,
        receptor=replace(
            inputs.receptor, receptor_system_sha256=SHA_B
        ),
    )
    with pytest.raises(TargetContextContractError) as exc:
        register_target_scoring_context(changed, registry=registry)
    assert exc.value.code == TARGET_CONTEXT_MIXING


def test_assert_context_matches_inputs_rejects_changed_bundle() -> None:
    context = wave3_context()
    inputs = target_context_inputs(context)
    assert assert_context_matches_inputs(context, inputs) is context

    changed = replace(
        inputs,
        receptor=replace(
            inputs.receptor, receptor_system_sha256=SHA_B
        ),
    )
    with pytest.raises(TargetContextContractError) as exc:
        assert_context_matches_inputs(context, changed)
    assert exc.value.code == TARGET_CONTEXT_IDENTITY_MISMATCH


def test_direct_factory_matches_context_fields_without_io() -> None:
    context = wave3_context()
    inputs = target_context_inputs(context)
    built = create_target_scoring_context(inputs)
    assert built.fingerprint_sha256 == context.fingerprint_sha256
    assert built.assert_same_context(context) is None
    assert inputs.identity_sha256 == inputs.identity_sha256
    assert inputs.to_factory_kwargs()["target_id"] == context.target_id
