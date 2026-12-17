"""Wave 5 SF-1 synthetic 1gpk shared-context tests."""

from __future__ import annotations

import dataclasses

import pytest

from betelgeuze_engine_v2.docking.external_synthetic_target_context import (
    Sf1ContextError,
    Sf1SyntheticContextRegistry,
    Sf1SyntheticProposal,
    assert_candidates_bound,
    assert_same_synthetic_context,
    bind_candidates,
    build_synthetic_shared_context,
    default_1gpk_fixture,
)

SELECTION_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")


def test_build_is_deterministic_across_independent_calls():
    first = build_synthetic_shared_context("1gpk")
    second = build_synthetic_shared_context("1gpk")
    assert first.digest_sha256 == second.digest_sha256
    assert first.context.fingerprint_sha256 == second.context.fingerprint_sha256
    assert first.context.to_dict() == second.context.to_dict()
    assert first.proposal_fingerprints == second.proposal_fingerprints
    assert tuple(c.candidate_id for c in first.candidates) == SELECTION_IDS


def test_context_digest_is_recorded_in_payload():
    shared = build_synthetic_shared_context("1gpk")
    payload = shared.to_dict()
    assert payload["digest_sha256"] == shared.digest_sha256
    assert payload["external_context_digest_sha256"] == shared.context.fingerprint_sha256
    assert payload["receptor_atom_order"] == [
        ["A", 1, "N"],
        ["A", 1, "CA"],
        ["A", 1, "C"],
        ["A", 1, "O"],
        ["A", 1, "CB"],
        ["A", 2, "N"],
        ["A", 2, "CA"],
        ["A", 3, "OG"],
    ]
    assert payload["ligand_atom_order"] == [
        "C1",
        "C2",
        "O1",
        "H1",
        "H2",
        "H3",
        "H4",
        "H5",
        "H6",
    ]
    assert payload["pocket_receptor_indices"] == list(range(8))
    assert payload["proposal_fingerprints"] == list(shared.proposal_fingerprints)


def test_shared_context_and_context_are_immutable():
    shared = build_synthetic_shared_context("1gpk")
    with pytest.raises(dataclasses.FrozenInstanceError):
        shared.digest_sha256 = "0" * 64
    with pytest.raises(dataclasses.FrozenInstanceError):
        shared.context.pocket_definition_sha256 = "0" * 64


def test_chemistry_and_unit_parity_checks_all_pass():
    fixture = default_1gpk_fixture()
    checks = fixture.assert_parity()
    assert checks
    assert all(checks.values()), [name for name, ok in checks.items() if not ok]
    assert fixture.parity_digest() == default_1gpk_fixture().parity_digest()
    ligand = fixture.ligand_atoms
    assert sum(atom.formal_charge for atom in ligand) == 0
    assert abs(sum(atom.partial_charge for atom in ligand)) <= 1e-6
    assert {atom.element for atom in fixture.receptor_atoms} <= {"N", "C", "O"}
    assert {atom.element for atom in ligand} == {"C", "O", "H"}
    assert fixture.coordinate_frame_id
    assert fixture.charge_model
    assert fixture.protonation_policy


def test_one_context_per_target_registry_reuses_immutable_context():
    registry = Sf1SyntheticContextRegistry()
    first = registry.get_or_build("1gpk")
    second = registry.get_or_build("1gpk")
    assert first is second
    assert registry.get("1gpk") is first
    assert "1gpk" in registry
    assert registry.target_ids() == ("1gpk",)
    assert len(registry) == 1


def test_registry_rejects_second_different_context_for_same_target():
    registry = Sf1SyntheticContextRegistry()
    shared = registry.get_or_build("1gpk")
    base = default_1gpk_fixture()
    translated = dataclasses.replace(
        base,
        proposals=tuple(
            Sf1SyntheticProposal(
                proposal.candidate_id,
                proposal.source_kind,
                proposal.source_receipt_sha256,
                tuple(
                    (x + 1.0, y, z) for x, y, z in proposal.coordinates
                ),
                proposal.proposal_seed,
            )
            for proposal in base.proposals
        ),
    )
    other = build_synthetic_shared_context("1gpk", fixture=translated)
    assert other.digest_sha256 != shared.digest_sha256
    with pytest.raises(Sf1ContextError) as info:
        registry.register(other)
    assert info.value.code == "CONTEXT_MISMATCH"


def test_registry_unknown_target_raises():
    registry = Sf1SyntheticContextRegistry()
    with pytest.raises(Sf1ContextError) as info:
        registry.get("2xyz")
    assert info.value.code == "TARGET_MISMATCH"


def test_non_1gpk_target_is_refused():
    with pytest.raises(Sf1ContextError) as info:
        build_synthetic_shared_context("1abc")
    assert info.value.code == "TARGET_MISMATCH"


def test_receptor_ligand_pocket_and_reference_identity_are_pinned():
    fixture = default_1gpk_fixture()
    shared = build_synthetic_shared_context("1gpk")
    context = shared.context
    assert context.target_id == "1gpk"
    assert context.receptor_atom_count == len(fixture.receptor_atoms) == 8
    assert context.receptor_system_sha256 == fixture.receptor_system_sha256()
    assert context.pocket_definition_sha256 == fixture.pocket_definition_sha256()
    assert context.ligand_partial_charges_sha256 == (
        fixture.ligand_partial_charges_sha256()
    )
    topology = context.ligand_topology
    assert topology.elements == fixture.elements()
    assert topology.formal_charges == tuple(
        atom.formal_charge for atom in fixture.ligand_atoms
    )
    assert topology.bonds == tuple(sorted(fixture.ligand_bonds))
    assert topology.system_sha256 == fixture.ligand_topology().system_sha256
    reference = context.reference
    assert reference.coordinate_frame_id == fixture.coordinate_frame_id
    assert reference.mapping_sha256
    assert reference.fingerprint_sha256 == fixture.reference_binding().fingerprint_sha256


def test_candidates_reference_the_exact_context_and_proposal_order():
    shared = build_synthetic_shared_context("1gpk")
    bound = assert_candidates_bound(shared, shared.candidates)
    assert bound == shared.candidates
    for index, candidate in enumerate(bound):
        assert candidate.target_id == "1gpk"
        assert (
            candidate.context_fingerprint_sha256
            == shared.context.fingerprint_sha256
        )
        assert candidate.candidate_id == SELECTION_IDS[index]
        assert candidate.proposal_index == index
        assert candidate.units == "angstrom"
        assert (
            shared.proposal_fingerprint(candidate.candidate_id)
            == shared.proposal_fingerprints[index]
        )


def test_bind_candidates_default_and_explicit():
    shared = build_synthetic_shared_context("1gpk")
    assert bind_candidates(shared) == shared.candidates
    assert bind_candidates(shared, shared.candidates) == shared.candidates


def test_bind_candidates_rejects_reordered_candidate_set():
    shared = build_synthetic_shared_context("1gpk")
    reordered = tuple(reversed(shared.candidates))
    with pytest.raises(Sf1ContextError) as info:
        bind_candidates(shared, reordered)
    assert info.value.code == "SELECTION_MISMATCH"


def test_bind_candidates_rejects_duplicate_candidate():
    shared = build_synthetic_shared_context("1gpk")
    duplicated = (
        shared.candidates[0],
        shared.candidates[0],
        shared.candidates[2],
        shared.candidates[3],
    )
    with pytest.raises(Sf1ContextError) as info:
        bind_candidates(shared, duplicated)
    assert info.value.code == "DUPLICATE_POSE"


def test_bind_candidates_rejects_wrong_candidate_count():
    shared = build_synthetic_shared_context("1gpk")
    with pytest.raises(Sf1ContextError) as info:
        bind_candidates(shared, shared.candidates[:3])
    assert info.value.code == "CANDIDATE_SET_MISMATCH"


def test_mixing_two_contexts_raises():
    shared = build_synthetic_shared_context("1gpk")
    other = _translated_context()
    assert other.digest_sha256 != shared.digest_sha256
    with pytest.raises(Sf1ContextError) as info:
        assert_same_synthetic_context(shared, other)
    assert info.value.code == "CONTEXT_MISMATCH"
    with pytest.raises(Sf1ContextError) as info:
        bind_candidates(shared, other.candidates)
    assert info.value.code == "CONTEXT_MISMATCH"
    with pytest.raises(Sf1ContextError) as info:
        shared.require_candidate(other.candidates[0])
    assert info.value.code == "CONTEXT_MISMATCH"


def test_candidate_swap_between_contexts_is_refused():
    shared = build_synthetic_shared_context("1gpk")
    other = _translated_context()
    mixed = (
        shared.candidates[0],
        other.candidates[1],
        shared.candidates[2],
        shared.candidates[3],
    )
    with pytest.raises(Sf1ContextError) as info:
        assert_candidates_bound(shared, mixed)
    assert info.value.code == "CONTEXT_MISMATCH"


def test_require_candidate_rejects_unknown_and_foreign_ids():
    shared = build_synthetic_shared_context("1gpk")
    with pytest.raises(Sf1ContextError) as info:
        shared.proposal_fingerprint("1gpk_999")
    assert info.value.code == "CANDIDATE_SET_MISMATCH"
    with pytest.raises(Sf1ContextError) as info:
        shared.require_candidate("1gpk_159")
    assert info.value.code == "INPUT_INVALID"


def test_fixture_with_broken_charge_parity_is_rejected():
    base = default_1gpk_fixture()
    broken = tuple(
        atom
        if atom.atom_name != "H6"
        else type(atom)(
            atom.atom_name,
            atom.element,
            atom.formal_charge,
            atom.partial_charge + 0.001,
        )
        for atom in base.ligand_atoms
    )
    with pytest.raises(Sf1ContextError) as info:
        dataclasses.replace(base, ligand_atoms=broken)
    assert info.value.code == "INPUT_INVALID"


def test_fixture_with_duplicate_receptor_atom_key_is_rejected():
    base = default_1gpk_fixture()
    duplicated = base.receptor_atoms + (base.receptor_atoms[0],)
    with pytest.raises(Sf1ContextError) as info:
        dataclasses.replace(base, receptor_atoms=duplicated)
    assert info.value.code == "INPUT_INVALID"


def test_proposal_fingerprints_are_unique_and_cover_every_candidate():
    shared = build_synthetic_shared_context("1gpk")
    assert len(shared.proposal_fingerprints) == 4
    assert len(set(shared.proposal_fingerprints)) == 4
    assert [
        shared.proposal_fingerprint(candidate.candidate_id)
        for candidate in shared.candidates
    ] == list(shared.proposal_fingerprints)


def _translated_context():
    base = default_1gpk_fixture()
    translated = dataclasses.replace(
        base,
        proposals=tuple(
            Sf1SyntheticProposal(
                proposal.candidate_id,
                proposal.source_kind,
                proposal.source_receipt_sha256,
                tuple((x + 5.0, y, z) for x, y, z in proposal.coordinates),
                proposal.proposal_seed,
            )
            for proposal in base.proposals
        ),
    )
    return build_synthetic_shared_context("1gpk", fixture=translated)
