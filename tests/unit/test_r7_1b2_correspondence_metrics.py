"""Tests for the R7-1B REV2 correspondence metric contract."""

import math

import numpy as np
import pytest

from betelgeuze_engine_v2.docking import r7_correspondence_metrics as metrics


def _rotation_z(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def _peptide_ref():
    xyz = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.5, 0.0, 0.0],
            [0.0, 1.5, 0.0],
            [1.5, 1.5, 0.0],
            [0.0, 0.0, 1.5],
        ]
    )
    elements = ("C", "C", "N", "O", "C")
    return elements, xyz


def test_contract_id_and_gap_threshold():
    assert metrics.CONTRACT_ID == "r7-1b2-correspondence/1.0.0"
    assert metrics.UNIQUE_MAPPING_GAP_ANGSTROM == 0.25


def test_aligned_rmsd_ignores_pose_displacement_but_docking_rmsd_does_not():
    elements, ref = _peptide_ref()
    pose = (ref @ _rotation_z(math.radians(37.0)).T) + np.array([6.0, -2.0, 3.0])
    identity = tuple(range(len(elements)))

    aligned = metrics.aligned_conformer_rmsd(pose, ref)
    docking = metrics.docking_rmsd(pose, ref, identity)

    assert aligned < 1e-9, "superposition removes rigid displacement"
    assert docking > 6.0, "frame displacement must remain visible"
    assert metrics.centroid_offset(pose, ref, identity) > 6.0


def test_pure_translation_keeps_aligned_zero_and_docking_at_translation():
    elements, ref = _peptide_ref()
    pose = ref + np.array([0.0, 4.0, 0.0])
    identity = tuple(range(len(elements)))
    assert metrics.aligned_conformer_rmsd(pose, ref) < 1e-9
    assert metrics.docking_rmsd(pose, ref, identity) == pytest.approx(4.0)


def test_best_correspondence_reports_three_separate_quantities():
    elements, ref = _peptide_ref()
    pose = ref + np.array([2.0, 0.0, 0.0])
    score = metrics.best_correspondence(
        elements,
        pose,
        elements,
        ref,
        reference_frame_status="ASSUMED_SHARED",
        frame_reason="synthetic shared frame",
    )
    assert score.contract == metrics.CONTRACT_ID
    assert score.best.aligned_conformer_rmsd < 1e-9
    assert score.best.docking_rmsd_to_reference == pytest.approx(2.0)
    assert score.best.reference_frame_status == "ASSUMED_SHARED"
    assert score.uniqueness in (metrics.UNIQUE, metrics.AMBIGUOUS)


def test_symmetric_assignment_is_reported_ambiguous():
    # Four identical atoms on a square: a 90-degree relabeling leaves the
    # superposed RMSD unchanged, so a unique mapping cannot be claimed.
    ref = np.array(
        [
            [0.0, 0.0, 0.0],
            [2.0, 0.0, 0.0],
            [2.0, 2.0, 0.0],
            [0.0, 2.0, 0.0],
        ]
    )
    elements = ("C", "C", "C", "C")
    score = metrics.best_correspondence(elements, ref.copy(), elements, ref.copy())
    assert score.uniqueness == metrics.AMBIGUOUS
    assert score.gap_angstrom < metrics.UNIQUE_MAPPING_GAP_ANGSTROM


def test_distinct_element_geometry_is_unique():
    elements, ref = _peptide_ref()
    score = metrics.best_correspondence(elements, ref.copy(), elements, ref.copy())
    assert score.uniqueness == metrics.UNIQUE
    assert score.best.aligned_conformer_rmsd < 1e-9
    assert score.best.docking_rmsd_to_reference < 1e-9


def test_alternative_that_only_two_swaps_reach_is_considered():
    # Without exhaustive enumeration the forbid-one-pair search still reaches
    # alternatives that change several atoms, because forbidding one optimal
    # pair forces the solver to re-solve the whole assignment.
    ref = np.array(
        [
            [0.0, 0.0, 0.0],
            [2.0, 0.0, 0.0],
            [5.0, 0.0, 0.0],
            [7.0, 0.0, 0.0],
        ]
    )
    pose = ref + np.array([0.0, 0.0, 0.05])
    elements = ("C", "C", "C", "C")
    score = metrics.best_correspondence(elements, pose, elements, ref)
    assert score.alternatives_examined > 0
    assert score.second_aligned_rmsd >= score.best.aligned_conformer_rmsd


def test_element_mismatch_is_rejected():
    with pytest.raises(ValueError):
        metrics.best_correspondence(
            ("C", "N"), np.zeros((2, 3)), ("C", "O"), np.zeros((2, 3))
        )
