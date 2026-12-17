"""R6-3 REV2 task A: the hydrogen-geometry gate is opt-in and legacy stays byte-identical."""

from __future__ import annotations

import json

import pytest

from betelgeuze_engine_v2.docking import conformers as conformers_module
from betelgeuze_engine_v2.docking.conformers import (
    ConformerPreparationConfig,
    ConformerPreparationError,
    prepare_deterministic_conformer_ensemble,
)


def _legacy_config(**overrides: object) -> ConformerPreparationConfig:
    values = {
        "candidate_count": 6,
        "selected_count": 2,
        "random_seed": 2024,
        "max_optimization_iterations": 150,
    }
    values.update(overrides)
    return ConformerPreparationConfig(**values)


def test_policy_defaults_to_legacy_and_is_not_serialized() -> None:
    config = ConformerPreparationConfig()

    assert config.hydrogen_geometry_policy == "legacy"
    # The config projection feeds every conformer id and receipt digest.  A new default
    # field there would change both without any behaviour change.
    assert "hydrogen_geometry_policy" not in config.to_dict()


def test_unknown_policy_is_rejected() -> None:
    with pytest.raises(ConformerPreparationError, match="hydrogen_geometry_policy"):
        ConformerPreparationConfig(hydrogen_geometry_policy="reject_everything")


def test_legacy_preparation_keeps_the_previous_receipt_payload() -> None:
    ensemble = prepare_deterministic_conformer_ensemble("CCCCCC", config=_legacy_config())
    receipt = ensemble.receipt

    # No gate key at all, and the energy count keeps its pre-R6-1 meaning: every
    # conformer that passed the energy status filter, before any selection.
    for key in receipt:
        assert not key.startswith("hydrogen_geometry_"), key
    admitted = sum(1 for row in receipt["optimization_rows"] if row["admitted_to_energy_filter"])
    assert receipt["energy_evaluated_count"] == admitted

    # The receipt must stay JSON-serializable exactly like the legacy one.
    json.dumps(conformers_module._thaw_json(receipt))


def test_legacy_preparation_does_not_run_the_gate(monkeypatch) -> None:
    calls: list[int] = []

    def _spy(molecule, *, conformer_id=0, **kwargs):
        calls.append(conformer_id)
        raise AssertionError("the gate must not run under the legacy policy")

    monkeypatch.setattr(conformers_module, "validate_hydrogen_geometry", _spy)

    prepare_deterministic_conformer_ensemble("CCCCCC", config=_legacy_config())

    assert calls == []


def test_policy_does_not_change_selected_conformers_when_nothing_is_rejected() -> None:
    legacy = prepare_deterministic_conformer_ensemble("CCCCCC", config=_legacy_config())
    gated = prepare_deterministic_conformer_ensemble(
        "CCCCCC", config=_legacy_config(hydrogen_geometry_policy="reject_invalid")
    )

    assert gated.receipt["hydrogen_geometry_rejected_count"] == 0
    assert legacy.receipt["selected_conformer_ids"] == gated.receipt["selected_conformer_ids"]
    assert legacy.receipt["energy_evaluated_count"] == gated.receipt["energy_evaluated_count"]
    # The opt-in run states what it checked and how much it admitted.
    assert gated.receipt["hydrogen_geometry_evaluated_count"] == gated.receipt["energy_evaluated_count"]
    assert gated.receipt["hydrogen_geometry_contract"]
