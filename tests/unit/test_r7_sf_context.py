"""Tests for the immutable R7-SF per-target scoring context."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace

import pytest

from betelgeuze_engine_v2.docking.external_scoring_context import (
    EXTERNAL_SCORING_CONTEXT_CONTRACT,
    ExternalScoringContextError,
    ExternalScoringContextMismatch,
    require_same_context,
)

from tests.unit.r7_sf_fixtures import (
    SHA_A,
    SHA_B,
    context_with,
    ligand_topology,
    reference_binding,
    scoring_context,
)


def test_fingerprint_is_canonical_and_deterministic() -> None:
    context = scoring_context()
    other = scoring_context()
    assert context == other
    assert context.fingerprint_sha256 == other.fingerprint_sha256
    payload = context.to_dict()
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    assert context.fingerprint_sha256 == hashlib.sha256(encoded).hexdigest()
    assert len(context.fingerprint_sha256) == 64
    assert payload["contract"] == EXTERNAL_SCORING_CONTEXT_CONTRACT
    assert payload["target_id"] == "1abc"
    assert payload["ligand_topology"]["system_sha256"] == SHA_A
    assert payload["scorer_id"] == "mock-external-scorer"
    assert "coordinates" not in json.dumps(payload)


def test_same_context_returns_the_shared_instance() -> None:
    context = scoring_context()
    identical = scoring_context()
    assert require_same_context(context, identical) is context
    context.assert_same_context(identical)


@pytest.mark.parametrize(
    ("changes", "field_name"),
    [
        ({"target_id": "9xyz"}, "target_id"),
        ({"receptor_system_sha256": SHA_A}, "receptor_system_sha256"),
        ({"receptor_atom_count": 101}, "receptor_atom_count"),
        (
            {"ligand_topology": ligand_topology(system_sha256=SHA_B)},
            "ligand_topology",
        ),
        (
            {"ligand_partial_charges_sha256": SHA_A},
            "ligand_partial_charges_sha256",
        ),
        ({"charge_model": "am1bcc"}, "charge_model"),
        (
            {"reference": reference_binding(coordinate_frame_id="other-frame")},
            "reference",
        ),
        ({"pocket_definition_sha256": SHA_B}, "pocket_definition_sha256"),
        ({"scorer_id": "other-scorer"}, "scorer_id"),
        ({"scorer_version": "2.0.0"}, "scorer_version"),
        ({"scorer_config_sha256": SHA_A}, "scorer_config_sha256"),
        ({"problem_fingerprint_sha256": SHA_A}, "problem_fingerprint_sha256"),
        (
            {"search_space_fingerprint_sha256": SHA_A},
            "search_space_fingerprint_sha256",
        ),
    ],
)
def test_every_context_field_is_load_bearing(changes, field_name) -> None:
    base = scoring_context()
    changed = context_with(**changes)
    assert changed.fingerprint_sha256 != base.fingerprint_sha256
    with pytest.raises(ExternalScoringContextMismatch) as excinfo:
        base.assert_same_context(changed)
    assert excinfo.value.field_name == field_name
    if field_name == "target_id":
        with pytest.raises(ExternalScoringContextMismatch):
            base.require_context_fingerprint(changed.fingerprint_sha256)


def test_scorer_identity_is_bound_to_context() -> None:
    context = scoring_context()
    context.assert_scorer_identity(
        scorer_id="mock-external-scorer",
        scorer_version="1.0.0",
        config_fingerprint_sha256=SHA_B,
    )
    with pytest.raises(ExternalScoringContextMismatch):
        context.assert_scorer_identity(
            scorer_id="other",
            scorer_version="1.0.0",
            config_fingerprint_sha256=SHA_B,
        )
    with pytest.raises(ExternalScoringContextMismatch):
        context.assert_scorer_identity(
            scorer_id="mock-external-scorer",
            scorer_version="1.0.0",
            config_fingerprint_sha256=SHA_A,
        )


def test_require_context_fingerprint_fails_closed() -> None:
    context = scoring_context()
    context.require_context_fingerprint(context.fingerprint_sha256)
    with pytest.raises(ExternalScoringContextMismatch):
        context.require_context_fingerprint(SHA_A)
    with pytest.raises(ExternalScoringContextError):
        context.require_context_fingerprint("not-a-digest")


def test_context_rejects_invalid_identity_fields() -> None:
    with pytest.raises(ExternalScoringContextError):
        scoring_context(target_id="abcd")
    with pytest.raises(ExternalScoringContextError):
        scoring_context(receptor_system_sha256="A" * 64)
    with pytest.raises(ExternalScoringContextError):
        scoring_context(receptor_atom_count=True)
    with pytest.raises(ExternalScoringContextError):
        scoring_context(receptor_atom_count=0)
    with pytest.raises(ExternalScoringContextError):
        scoring_context(charge_model="")
    with pytest.raises(ExternalScoringContextError):
        scoring_context(scorer_id="has space")
    with pytest.raises(ExternalScoringContextError):
        replace(scoring_context(), contract="unknown")
    with pytest.raises(ExternalScoringContextError):
        scoring_context(reference=object())  # type: ignore[arg-type]


def test_topology_normalizes_and_rejects_invalid_bonds() -> None:
    topology = ligand_topology(
        elements=("c", "o", "h"),
        bonds=((1, 0), (1, 2)),
        formal_charges=(0, 0, 0),
    )
    assert topology.elements == ("C", "O", "H")
    assert topology.bonds == ((0, 1), (1, 2))
    assert topology.atom_count == 3
    assert len(topology.structure_sha256) == 64
    assert topology.structure_sha256 != ligand_topology().structure_sha256

    bad_cases = (
        {"elements": (), "bonds": (), "formal_charges": ()},
        {"bonds": ((0, 0),)},
        {"bonds": ((0, 1), (1, 0))},
        {"bonds": ((0, 9),)},
        {"formal_charges": (0, 0, 0, 0, 0)},
        {"formal_charges": (0, 0, 0, 0, 0, 0.5)},
        {"system_sha256": "not-a-digest"},
    )
    for kwargs in bad_cases:
        with pytest.raises(ExternalScoringContextError):
            ligand_topology(**kwargs)


def test_topology_structure_digest_excludes_system_binding() -> None:
    first = ligand_topology(system_sha256=SHA_A)
    second = ligand_topology(system_sha256=SHA_B)
    # structure_sha256 is over the bond graph only; the prepared-system digest is
    # bound separately so the same topology can be shared across ligand systems.
    assert first.structure_sha256 == second.structure_sha256
    assert first.system_sha256 == SHA_A
    assert second.system_sha256 == SHA_B
    assert scoring_context(topology=first).fingerprint_sha256 != (
        scoring_context(topology=second).fingerprint_sha256
    )


def test_reference_binding_is_immutable_and_validated() -> None:
    reference = reference_binding()
    assert reference.coordinate_frame_id == "r7-fixture-frame"
    assert len(reference.fingerprint_sha256) == 64
    assert reference.fingerprint_sha256 == reference_binding().fingerprint_sha256
    bad_cases = (
        {"reference_ligand_sha256": "x"},
        {"reference_residue_sha256": ""},
        {"mapping_sha256": SHA_A.upper()},
        {"coordinate_frame_id": ""},
    )
    for kwargs in bad_cases:
        with pytest.raises(ExternalScoringContextError):
            reference_binding(**kwargs)
    with pytest.raises(AttributeError):
        reference.coordinate_frame_id = "other"  # type: ignore[misc]


def test_context_is_frozen() -> None:
    context = scoring_context()
    with pytest.raises(AttributeError):
        context.target_id = "9xyz"  # type: ignore[misc]
