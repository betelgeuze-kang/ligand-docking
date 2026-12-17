"""R7-1B REV5 correspondence contract tests (synthetic, 16-29 heavy atoms)."""



from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract
from betelgeuze_engine_v2.docking import r7_selection_rules as rules


def _chain(carbons):
    elements = ["C"] * carbons
    bonds = [(i, i + 1) for i in range(carbons - 1)]
    coords = [(float(i), 0.0, 0.0) for i in range(carbons)]
    return elements, bonds, coords


def _carboxylate(carbons, symmetric=True):
    """``carbons`` chain carbons plus two oxygens on the terminal carbon."""
    elements, bonds, coords = _chain(carbons)
    oxygen_14 = (float(carbons - 1), 1.0, 0.0)
    oxygen_15 = (
        (float(carbons - 1), -1.0, 0.0)
        if symmetric
        else (float(carbons - 3), -1.2, 0.4)
    )
    elements = elements + ["O", "O"]
    bonds = bonds + [(carbons - 1, carbons), (carbons - 1, carbons + 1)]
    coords = coords + [oxygen_14, oxygen_15]
    return elements, bonds, coords


def test_contract_and_status_vocabulary_are_shared():
    assert contract.CONTRACT_ID == "r7-1b7-correspondence/1.0.0"
    assert rules.CORRESPONDENCE_CONTRACT == contract.CONTRACT_ID
    assert contract.UNIQUE_MAPPING == "UNIQUE_MAPPING"
    assert contract.AMBIGUOUS_MAPPING == "AMBIGUOUS_MAPPING"
    assert contract.UNIQUENESS_UNVERIFIED == "UNIQUENESS_UNVERIFIED"
    assert contract.INVALID_MAPPING == "INVALID_MAPPING"
    assert contract.ELEMENT_ONLY_MAPPING == "ELEMENT_ONLY_MAPPING"
    assert set(rules.MAPPING_STATUSES) == {
        "UNIQUE_MAPPING",
        "AMBIGUOUS_MAPPING",
        "UNIQUENESS_UNVERIFIED",
        "INVALID_MAPPING",
        "ELEMENT_ONLY_MAPPING",
    }


def test_symmetric_carboxylate_is_ambiguous_at_16_atoms():
    elements, bonds, coords = _carboxylate(14, symmetric=True)
    assert len(elements) == 16
    result = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.AMBIGUOUS_MAPPING
    assert result.gap_angstrom < contract.UNIQUE_MAPPING_GAP_ANGSTROM
    assert result.exhaustive is True
    assert result.candidates_examined == 2


def test_asymmetric_carboxylate_is_unique_at_16_atoms():
    elements, bonds, coords = _carboxylate(14, symmetric=False)
    result = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.UNIQUE_MAPPING
    assert result.gap_angstrom >= contract.UNIQUE_MAPPING_GAP_ANGSTROM
    assert result.mapping == tuple(range(16))


def test_symmetric_carboxylate_is_ambiguous_at_29_atoms():
    elements, bonds, coords = _carboxylate(27, symmetric=True)
    assert len(elements) == 29
    result = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.AMBIGUOUS_MAPPING
    assert result.candidates_examined == 2


def test_18_atom_symmetric_chain_is_ambiguous_under_aligned_rmsd():
    elements, bonds, coords = _chain(18)
    result = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    # identity and the reversed chain superimpose; aligned RMSD cannot separate them
    assert result.status == contract.AMBIGUOUS_MAPPING
    assert result.exhaustive is True
    assert result.candidates_examined == 2


def test_24_atom_symmetric_chain_is_ambiguous():
    elements, bonds, coords = _chain(24)
    result = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.AMBIGUOUS_MAPPING
    assert result.exhaustive is True


def test_29_atom_asymmetric_ligand_is_unique():
    elements, bonds, coords = _carboxylate(27, symmetric=False)
    assert len(elements) == 29
    result = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.UNIQUE_MAPPING
    assert result.exhaustive is True
    assert result.gap_angstrom >= contract.UNIQUE_MAPPING_GAP_ANGSTROM


def test_budget_exhaustion_is_not_reported_as_unique():
    elements, bonds, coords = _chain(18)
    result = contract.evaluate_correspondence(
        elements,
        coords,
        elements,
        coords,
        pose_bonds=bonds,
        ref_bonds=bonds,
        max_candidates=1,
    )
    assert result.status == contract.UNIQUENESS_UNVERIFIED
    assert result.exhaustive is False
    assert result.notes


def test_element_composition_mismatch_is_invalid():
    pose_elements, pose_bonds, pose_coords = _chain(14)
    pose_elements = pose_elements + ["O", "O"]
    pose_bonds = pose_bonds + [(13, 14), (13, 15)]
    pose_coords = pose_coords + [(14.0, 1.0, 0.0), (14.0, -1.0, 0.0)]
    ref_elements = ["C"] * 15 + ["O"]
    ref_coords = pose_coords
    result = contract.evaluate_correspondence(
        pose_elements,
        pose_coords,
        ref_elements,
        ref_coords,
        pose_bonds=pose_bonds,
        ref_bonds=pose_bonds,
    )
    assert result.status == contract.INVALID_MAPPING


def test_atom_order_permutation_is_resolved_through_the_contract():
    elements, bonds, coords = _carboxylate(14, symmetric=False)
    permutation = list(reversed(range(len(elements))))
    ref_elements = [elements[i] for i in permutation]
    ref_coords = [coords[i] for i in permutation]
    ref_bonds = [
        (permutation[i], permutation[j]) for i, j in bonds
    ]
    result = contract.evaluate_correspondence(
        elements,
        coords,
        ref_elements,
        ref_coords,
        pose_bonds=bonds,
        ref_bonds=ref_bonds,
    )
    assert result.status == contract.UNIQUE_MAPPING
    assert result.mapping == tuple(permutation)
    assert result.best_aligned_rmsd < 1e-9


def test_same_atom_count_different_elements_is_invalid():
    pose_elements = ["C"] * 22 + ["O", "O"]
    ref_elements = ["C"] * 22 + ["N", "N"]
    coords = [(float(i), 0.0, 0.0) for i in range(24)]
    bonds = [(i, i + 1) for i in range(23)]
    result = contract.evaluate_correspondence(
        pose_elements, coords, ref_elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.INVALID_MAPPING


def test_mapping_validation_rejects_wrong_pairs():
    elements = ["C", "O", "N"]
    assert (
        contract.validate_mapping([0, 1, 2], elements, elements) == "VALID_MAPPING"
    )
    assert (
        contract.validate_mapping([0, 1, 1], elements, elements)
        == contract.INVALID_MAPPING
    )
    assert (
        contract.validate_mapping([0, 1, 5], elements, elements)
        == contract.INVALID_MAPPING
    )
    other = ["C", "C", "N"]
    assert (
        contract.validate_mapping([0, 1, 2], elements, other)
        == contract.INVALID_MAPPING
    )


def test_half_bond_graph_is_rejected():
    elements, bonds, coords = _chain(16)
    result = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=None
    )
    assert result.status == contract.INVALID_MAPPING


def test_compute_to_eligibility_integration_is_fail_closed():
    elements, bonds, coords = _carboxylate(14, symmetric=False)
    unique = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    base = {
        "target": "1gpk",
        "file": "candidate",
        "role": "numbered_candidate",
        "status": "PASS",
        "copy_status": "NOT_APPLICABLE",
        "pocket_status": "SUBSET_VERIFIED",
        **contract.make_frame_evidence(
            kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
            source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
            fixture_id="synthetic-carboxylate-14",
        ),
    }
    row = {**base, **unique.row_status()}
    assert rules.decide(row).eligibility == rules.PRIMARY

    symmetric_elements, symmetric_bonds, symmetric_coords = _carboxylate(
        14, symmetric=True
    )
    ambiguous = contract.evaluate_correspondence(
        symmetric_elements,
        symmetric_coords,
        symmetric_elements,
        symmetric_coords,
        pose_bonds=symmetric_bonds,
        ref_bonds=symmetric_bonds,
    )
    assert ambiguous.status == contract.AMBIGUOUS_MAPPING
    row = {**base, **ambiguous.row_status()}
    assert rules.decide(row).eligibility == rules.SENSITIVITY_MAPPING_AMBIGUOUS

    chain_elements, chain_bonds, chain_coords = _chain(18)
    unverified = contract.evaluate_correspondence(
        chain_elements,
        chain_coords,
        chain_elements,
        chain_coords,
        pose_bonds=chain_bonds,
        ref_bonds=chain_bonds,
        max_candidates=1,
    )
    assert unverified.status == contract.UNIQUENESS_UNVERIFIED
    row = {**base, **unverified.row_status()}
    assert rules.decide(row).eligibility == rules.UNIQUENESS_UNVERIFIED

    invalid = {**base, **unique.row_status(), "correspondence_status": "INVALID_MAPPING"}
    assert rules.decide(invalid).eligibility == rules.EXCLUDED_INVALID_MAPPING

    missing = {k: v for k, v in {**base, **unique.row_status()}.items()}
    missing.pop("correspondence_status")
    assert (
        rules.decide(missing).eligibility
        == rules.EXCLUDED_MISSING_CORRESPONDENCE_STATUS
    )


def test_verdict_is_independent_of_visit_order():
    late_best = [1.00, 1.05, 0.10]
    orders = (
        late_best,
        list(reversed(late_best)),
        [1.05, 0.10, 1.00],
        [0.10, 1.05, 1.00],
    )
    summaries = [
        contract.summarize_samples(order, visited=len(order), total=len(order))
        for order in orders
    ]
    assert {summary["status"] for summary in summaries} == {contract.UNIQUE_MAPPING}
    assert {round(summary["gap"], 6) for summary in summaries} == {0.9}
    assert {summary["best"] for summary in summaries} == {0.10}

    near_tie = [0.50, 0.60]
    for order in (near_tie, list(reversed(near_tie))):
        summary = contract.summarize_samples(order, visited=2, total=2)
        assert summary["status"] == contract.AMBIGUOUS_MAPPING


def test_early_near_tie_does_not_mask_a_later_best_match():
    # first two assignments are a near tie (old code stopped here); the third is the best
    summary = contract.summarize_samples(
        (1.00, 1.05, 0.10), visited=3, total=3
    )
    assert summary["status"] == contract.UNIQUE_MAPPING
    assert summary["best"] == 0.10
    assert summary["second"] == 1.00
    assert summary["gap"] == 0.9


def test_exhaustive_requires_visited_to_equal_total():
    partial = contract.summarize_samples((0.10,), visited=1, total=3)
    assert partial["status"] == contract.UNIQUENESS_UNVERIFIED
    assert partial["exhaustive"] is False
    complete = contract.summarize_samples((0.10,), visited=3, total=3)
    assert complete["status"] == contract.UNIQUE_MAPPING
    assert complete["exhaustive"] is True


def test_complete_enumeration_without_a_valid_mapping_is_invalid():
    # C6 ring vs two C3 rings: WL colours coincide but no mapping preserves the graph
    pose_elements = ["C"] * 6
    pose_coords = [
        (float(i), float(i % 2), 0.0) for i in range(6)
    ]
    ref_elements = ["C"] * 6
    ref_coords = [(-float(i), 0.0, 0.0) for i in range(6)]
    pose_bonds = [(i, (i + 1) % 6) for i in range(6)]
    ref_bonds = [(0, 1), (1, 2), (0, 2), (3, 4), (4, 5), (3, 5)]
    result = contract.evaluate_correspondence(
        pose_elements,
        pose_coords,
        ref_elements,
        ref_coords,
        pose_bonds=pose_bonds,
        ref_bonds=ref_bonds,
    )
    assert result.status == contract.INVALID_MAPPING
    assert result.candidates_examined == 0


def test_element_only_input_is_never_reported_as_unique():
    elements, _bonds, coords = _carboxylate(14, symmetric=True)
    result = contract.evaluate_correspondence(elements, coords, elements, coords)
    assert result.status == contract.ELEMENT_ONLY_MAPPING
    assert result.graph_scope == "ELEMENTS_ONLY"
    eligibility = rules.decide(result.row_status())
    assert eligibility.eligibility == rules.SENSITIVITY_ELEMENT_ONLY
    assert eligibility.primary is False


def test_permuted_reference_atom_order_gives_the_same_verdict():
    elements, bonds, coords = _carboxylate(27, symmetric=False)
    remap = list(range(len(elements)))[::-1]
    inv = {old: new for new, old in enumerate(remap)}
    ref_elements = [elements[old] for old in remap]
    ref_coords = [coords[old] for old in remap]
    ref_bonds = [(inv[i], inv[j]) for i, j in bonds]
    direct = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    permuted = contract.evaluate_correspondence(
        elements,
        coords,
        ref_elements,
        ref_coords,
        pose_bonds=bonds,
        ref_bonds=ref_bonds,
    )
    assert direct.status == permuted.status == contract.UNIQUE_MAPPING
    assert round(direct.gap_angstrom, 4) == round(permuted.gap_angstrom, 4)
