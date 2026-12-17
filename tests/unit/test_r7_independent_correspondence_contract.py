"""Independent adversarial tests for the R7 correspondence contract.

These tests are written from the published contract documents, not from the
implementation's own test suite.  They are intentionally read-only: nothing in
this file writes to ``r7-evidence/`` or to the engine package.

The contract under test is whatever revision is currently checked out (the
module constants are used, never a hard-coded contract string), so the suite
follows a REV bump without silently weakening any assertion.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract


# ---------------------------------------------------------------------------
# Synthetic geometries (no RDKit, no file I/O)
# ---------------------------------------------------------------------------


def _ring(n: int = 6, radius: float = 1.4, z: float = 0.0) -> np.ndarray:
    angles = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    return np.stack(
        [radius * np.cos(angles), radius * np.sin(angles), np.full(n, z)], axis=1
    )


def _ring_bonds(n: int = 6) -> list[tuple[int, int]]:
    return [(index, (index + 1) % n) for index in range(n)]


def _rotation(axis, degrees: float) -> np.ndarray:
    vector = np.asarray(axis, dtype=float)
    vector = vector / np.linalg.norm(vector)
    angle = math.radians(degrees)
    skew = np.array(
        [
            [0.0, -vector[2], vector[1]],
            [vector[2], 0.0, -vector[0]],
            [-vector[1], vector[0], 0.0],
        ]
    )
    return np.eye(3) + math.sin(angle) * skew + (1.0 - math.cos(angle)) * (skew @ skew)


def _benzene() -> tuple[list[str], np.ndarray, list[tuple[int, int]]]:
    return ["C"] * 6, _ring(6), _ring_bonds(6)


def _disubstituted_ring() -> tuple[list[str], np.ndarray, list[tuple[int, int]]]:
    """1-oxa-3-aza ring: no graph symmetry, so the only colours are singletons."""

    elements = ["C"] * 6 + ["O", "N"]
    xyz = np.vstack([_ring(6), [[2.8, 0.0, 0.0]], [[-1.4, 2.4, 0.0]]])
    bonds = _ring_bonds(6) + [(0, 6), (2, 7)]
    return elements, xyz, bonds


def _tetra_chain() -> tuple[list[str], np.ndarray, list[tuple[int, int]]]:
    """Four distinct elements in a non-planar chain: identity is the only colour map."""

    elements = ["C", "N", "O", "S"]
    xyz = np.array(
        [[0.0, 0.0, 0.0], [1.2, 0.3, 0.1], [0.4, 1.5, 0.6], [0.2, 0.3, 1.7]]
    )
    bonds = [(0, 1), (1, 2), (2, 3)]
    return elements, xyz, bonds


def _permute(
    elements: list[str],
    xyz: np.ndarray,
    bonds: list[tuple[int, int]] | None,
    order: list[int],
) -> tuple[list[str], np.ndarray, list[tuple[int, int]] | None]:
    inverse = np.argsort(np.asarray(order))
    new_elements = [elements[index] for index in order]
    new_xyz = xyz[np.asarray(order)]
    if bonds is None:
        return new_elements, new_xyz, None
    new_bonds = [tuple(int(v) for v in inverse[list(edge)]) for edge in bonds]
    return new_elements, new_xyz, new_bonds


# ---------------------------------------------------------------------------
# 1. Rigid motions: translation removal, rotation equivariance, no reflection
# ---------------------------------------------------------------------------


def test_translation_is_removed_by_alignment():
    elements, xyz, bonds = _tetra_chain()
    shifted = xyz + np.array([5.0, -3.0, 2.0])
    result = contract.evaluate_correspondence(
        elements, shifted, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.UNIQUE_MAPPING
    assert result.exhaustive is True
    assert result.best_aligned_rmsd == pytest.approx(0.0, abs=1e-9)
    assert result.mapping == (0, 1, 2, 3)


def test_rotation_is_equivariant():
    elements, xyz, bonds = _tetra_chain()
    rotated = xyz @ _rotation([1.0, 2.0, 3.0], 77.0).T + np.array([1.0, -2.0, 0.5])
    result = contract.evaluate_correspondence(
        elements, rotated, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.UNIQUE_MAPPING
    assert result.best_aligned_rmsd == pytest.approx(0.0, abs=1e-9)


def test_reflection_is_not_a_proper_rotation():
    """Kabsch alignment must stay in SO(3); a mirrored pose cannot align to zero."""

    elements, xyz, bonds = _tetra_chain()
    mirrored = xyz * np.array([-1.0, 1.0, 1.0])
    result = contract.evaluate_correspondence(
        elements, mirrored, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    # The element labels fix the only mapping, so the status can still be UNIQUE;
    # the geometry, however, is not superimposable by a proper rotation.
    assert result.status == contract.UNIQUE_MAPPING
    assert result.best_aligned_rmsd > 0.5


def test_pose_atom_order_permutation_is_invariant():
    elements, xyz, bonds = _disubstituted_ring()
    order = [4, 7, 0, 3, 6, 1, 5, 2]
    perm_elements, perm_xyz, perm_bonds = _permute(elements, xyz, bonds, order)
    straight = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    permuted = contract.evaluate_correspondence(
        perm_elements,
        perm_xyz,
        elements,
        xyz,
        pose_bonds=perm_bonds,
        ref_bonds=bonds,
    )
    assert straight.status == contract.UNIQUE_MAPPING
    assert permuted.status == straight.status
    assert permuted.candidates_examined == straight.candidates_examined
    assert permuted.candidates_total == straight.candidates_total
    assert permuted.best_aligned_rmsd == pytest.approx(
        straight.best_aligned_rmsd, abs=1e-12
    )
    assert contract.validate_mapping(
        permuted.mapping, perm_elements, elements
    ) == "VALID_MAPPING"


def test_symmetry_is_preserved_under_rotation():
    elements, xyz, bonds = _benzene()
    rotated = xyz @ _rotation([0.0, 1.0, 0.0], 35.0).T
    straight = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    turned = contract.evaluate_correspondence(
        elements, rotated, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    assert straight.status == contract.AMBIGUOUS_MAPPING
    assert turned.status == contract.AMBIGUOUS_MAPPING
    assert turned.candidates_examined == straight.candidates_examined == 12
    assert turned.candidates_total == straight.candidates_total == math.factorial(6)


# ---------------------------------------------------------------------------
# 2. Composition, mapping validity and graph mismatches
# ---------------------------------------------------------------------------


def test_element_composition_mismatch_is_invalid():
    elements, xyz, bonds = _benzene()
    result = contract.evaluate_correspondence(
        ["C"] * 5 + ["N"],
        xyz,
        elements,
        xyz,
        pose_bonds=bonds,
        ref_bonds=bonds,
    )
    assert result.status == contract.INVALID_MAPPING
    assert result.candidates_examined == 0
    assert result.candidates_total == 0
    assert result.exhaustive is False
    assert "element composition" in " ".join(result.notes)


def test_atom_count_mismatch_is_invalid():
    elements, xyz, bonds = _benzene()
    result = contract.evaluate_correspondence(
        ["C"] * 5,
        xyz[:5],
        elements,
        xyz,
        pose_bonds=[(index, (index + 1) % 5) for index in range(5)],
        ref_bonds=bonds,
    )
    assert result.status == contract.INVALID_MAPPING
    assert "counts differ" in " ".join(result.notes)


def test_equal_composition_but_different_connectivity_is_invalid():
    elements, xyz, _bonds = _benzene()
    chain = [(index, index + 1) for index in range(5)]
    result = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=chain, ref_bonds=_ring_bonds(6)
    )
    assert result.status == contract.INVALID_MAPPING
    assert result.candidates_total == 0


def test_bond_graphs_must_be_supplied_together():
    elements, xyz, bonds = _benzene()
    result = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds, ref_bonds=None
    )
    assert result.status == contract.INVALID_MAPPING
    assert "supplied together" in " ".join(result.notes)


def test_out_of_range_bond_is_invalid():
    elements, xyz, bonds = _benzene()
    result = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds + [(0, 99)], ref_bonds=bonds
    )
    assert result.status == contract.INVALID_MAPPING
    assert "bond indices" in " ".join(result.notes)


def test_coordinate_count_mismatch_is_invalid():
    elements, xyz, bonds = _tetra_chain()
    result = contract.evaluate_correspondence(
        elements, xyz[:3], elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.INVALID_MAPPING
    assert "coordinate counts" in " ".join(result.notes)


def test_empty_pose_is_invalid():
    result = contract.evaluate_correspondence([], np.zeros((0, 3)), [], np.zeros((0, 3)))
    assert result.status == contract.INVALID_MAPPING


def test_validate_mapping_rejects_malformed_permutations():
    elements = ["C", "N", "O"]
    assert contract.validate_mapping([0, 1, 2], elements, elements) == "VALID_MAPPING"
    assert contract.validate_mapping([0, 1], elements, elements) == contract.INVALID_MAPPING
    assert contract.validate_mapping([0, 0, 2], elements, elements) == contract.INVALID_MAPPING
    assert contract.validate_mapping([0, 1, 9], elements, elements) == contract.INVALID_MAPPING
    assert contract.validate_mapping([-1, 1, 2], elements, elements) == contract.INVALID_MAPPING
    # chemically wrong label pairing
    assert (
        contract.validate_mapping([0, 1, 2], ["C", "C", "C"], elements)
        == contract.INVALID_MAPPING
    )


# ---------------------------------------------------------------------------
# 3. Symmetry: symmetric versus asymmetric cases
# ---------------------------------------------------------------------------


def test_benzene_is_ambiguous_under_full_enumeration():
    elements, xyz, bonds = _benzene()
    result = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.AMBIGUOUS_MAPPING
    assert result.exhaustive is True
    assert result.candidates_total == math.factorial(6)
    assert result.candidates_examined > 1
    assert result.second_aligned_rmsd - result.best_aligned_rmsd < 0.25
    row = result.row_status()
    assert row["correspondence_status"] == contract.AMBIGUOUS_MAPPING
    assert row["exhaustive"] == "true"
    assert row["total"] == str(math.factorial(6))
    assert row["visited"] == str(result.candidates_examined)


def test_asymmetric_molecule_is_unique():
    elements, xyz, bonds = _disubstituted_ring()
    result = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    assert result.status == contract.UNIQUE_MAPPING
    assert result.exhaustive is True
    assert result.candidates_examined == result.candidates_total == 1
    assert result.gap_angstrom == math.inf


@pytest.mark.parametrize(
    "samples, expected",
    [
        ([0.0, 0.25], contract.UNIQUE_MAPPING),
        ([0.0, 0.2499], contract.AMBIGUOUS_MAPPING),
        ([0.0], contract.UNIQUE_MAPPING),
        ([1.0], contract.UNIQUE_MAPPING),
    ],
)
def test_gap_threshold_boundary_is_inclusive(samples, expected):
    summary = contract.summarize_samples(samples, visited=len(samples), total=len(samples))
    assert summary["status"] == expected


def test_summarize_samples_is_order_invariant():
    forward = contract.summarize_samples([0.4, 0.1, 1.2], visited=3, total=3)
    backward = contract.summarize_samples([1.2, 0.4, 0.1], visited=3, total=3)
    assert forward == backward
    assert forward["best"] == pytest.approx(0.1)
    assert forward["second"] == pytest.approx(0.4)


def test_summarize_rejects_visited_above_total():
    with pytest.raises(ValueError):
        contract.summarize_samples([0.0], visited=2, total=1)


# ---------------------------------------------------------------------------
# 4. Exhaustive budget exhaustion
# ---------------------------------------------------------------------------


def test_budget_exhaustion_is_explicitly_unverified():
    elements, xyz, bonds = _benzene()
    result = contract.evaluate_correspondence(
        elements,
        xyz,
        elements,
        xyz,
        pose_bonds=bonds,
        ref_bonds=bonds,
        max_candidates=10,
    )
    assert result.status == contract.UNIQUENESS_UNVERIFIED
    assert result.exhaustive is False
    assert result.candidates_examined < result.candidates_total
    assert result.candidates_total == math.factorial(6)
    assert result.notes and "enumeration budget" in result.notes[0]
    row = result.row_status()
    assert row["exhaustive"] == "false"
    assert int(row["visited"]) < int(row["total"])


def test_budget_exactly_at_total_is_exhaustive():
    elements, xyz, bonds = _tetra_chain()
    result = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds, ref_bonds=bonds, max_candidates=1
    )
    assert result.status == contract.UNIQUE_MAPPING
    assert result.exhaustive is True


def test_budget_below_total_is_not_exhaustive():
    elements, xyz, bonds = _benzene()
    result = contract.evaluate_correspondence(
        elements,
        xyz,
        elements,
        xyz,
        pose_bonds=bonds,
        ref_bonds=bonds,
        max_candidates=math.factorial(6) - 1,
    )
    assert result.status == contract.UNIQUENESS_UNVERIFIED
    assert result.exhaustive is False


def test_zero_budget_is_clamped_to_one_candidate():
    """Documented REV6 behaviour: ``max(1, int(max_candidates))``.

    A zero/negative budget cannot examine zero assignments; it examines exactly
    one and must remain explicitly non-exhaustive.
    """

    elements, xyz, bonds = _benzene()
    for budget in (0, -5):
        result = contract.evaluate_correspondence(
            elements,
            xyz,
            elements,
            xyz,
            pose_bonds=bonds,
            ref_bonds=bonds,
            max_candidates=budget,
        )
        assert result.status == contract.UNIQUENESS_UNVERIFIED
        assert result.exhaustive is False
        assert result.candidates_examined == 1


# ---------------------------------------------------------------------------
# 5. Element-only scope and row integration
# ---------------------------------------------------------------------------


def test_element_only_never_claims_uniqueness():
    elements = ["C", "C"]
    xyz = np.array([[0.0, 0.0, 0.0], [1.5, 0.0, 0.0]])
    result = contract.evaluate_correspondence(elements, xyz, elements, xyz)
    assert result.status == contract.ELEMENT_ONLY_MAPPING
    assert result.graph_scope == "ELEMENTS_ONLY"
    assert any("no bond graphs" in note for note in result.notes)
    row = result.row_status()
    assert row["correspondence_status"] == contract.ELEMENT_ONLY_MAPPING
    assert row["graph_scope"] == "ELEMENTS_ONLY"


def test_row_status_declares_the_current_contract():
    elements, xyz, bonds = _disubstituted_ring()
    result = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    row = result.row_status()
    assert row["metric_contract"] == contract.CONTRACT_ID
    assert row["exhaustive"] in {"true", "false"}
    for key in ("visited", "total"):
        assert row[key].isdigit()


def test_result_is_deterministic():
    elements, xyz, bonds = _disubstituted_ring()
    first = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    second = contract.evaluate_correspondence(
        elements, xyz, elements, xyz, pose_bonds=bonds, ref_bonds=bonds
    )
    assert first == second


# ---------------------------------------------------------------------------
# 6. Frame-evidence validation (REV6 provenance contract)
# ---------------------------------------------------------------------------


def test_frame_evidence_roundtrip_is_verifiable():
    row = contract.make_frame_evidence(
        kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id="fixture-1",
    )
    verdict = contract.validate_frame_evidence(row)
    assert verdict.ok
    assert verdict.status == contract.SHARED_COMPLEX_FRAME


def test_frame_evidence_detects_digest_tampering():
    row = contract.make_frame_evidence(
        kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id="fixture-1",
    )
    row["frame_fixture_id"] = "fixture-2"
    verdict = contract.validate_frame_evidence(row)
    assert not verdict.ok
    assert verdict.status == contract.FRAME_EVIDENCE_CONTRADICTORY


def test_frame_evidence_detects_frozen_digest_mismatch():
    row = contract.make_frame_evidence(
        kind=contract.FRAME_KIND_FROZEN_COMPLEX,
        source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
        complex_sha256="a" * 64,
        freeze_sha256="b" * 64,
    )
    assert contract.validate_frame_evidence(row).ok
    verdict = contract.validate_frame_evidence(
        row, expected_complex_sha256="c" * 64
    )
    assert verdict.status == contract.FRAME_EVIDENCE_MISMATCH
    verdict = contract.validate_frame_evidence(
        row, expected_freeze_sha256="c" * 64
    )
    assert verdict.status == contract.FRAME_EVIDENCE_MISMATCH


def test_make_frame_evidence_refuses_invalid_declarations():
    with pytest.raises(ValueError):
        contract.make_frame_evidence(
            kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
            source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
            fixture_id="fixture-1",
        )
    with pytest.raises(ValueError):
        contract.make_frame_evidence(
            kind=contract.FRAME_KIND_FROZEN_COMPLEX,
            source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
            complex_sha256="not-a-sha",
            freeze_sha256="b" * 64,
        )
