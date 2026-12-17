from __future__ import annotations

# Torch is optional for collection, so imports depending on it intentionally follow
# the importorskip guard below.
# ruff: noqa: E402

import pytest


torch = pytest.importorskip("torch")

from betelgeuze_engine_v2.docking.metrics import PoseMetricError
from betelgeuze_engine_v2.docking.pose_metrics import (
    CONTRACT_VERSION,
    DockingPoseMetrics,
    ReferenceIdentity,
    docking_pose_metrics,
    relaxation_displacement,
)


def _native_identity(kind: str = "original_native") -> ReferenceIdentity:
    return ReferenceIdentity(
        kind=kind,
        frame_id="receptor-frame-v1",
        topology_sha256="a" * 64,
        coordinates_sha256="b" * 64,
    )


def _pose() -> torch.Tensor:
    return torch.tensor(
        [
            [0.0, 0.0, 0.0],
            [1.50, 0.0, 0.0],
            [0.0, 1.50, 0.0],
            [0.0, 0.0, 1.50],
            [-1.40, 0.30, 0.0],
        ],
        dtype=torch.float64,
    )


def _translated(dx: float, dy: float = 0.0, dz: float = 0.0) -> torch.Tensor:
    shift = torch.tensor([[dx, dy, dz]], dtype=torch.float64)
    return _pose() + shift


# --- the G2-3B failure, encoded as a test -------------------------------


def test_displacement_is_a_docking_error_not_a_conformer_error() -> None:
    """A rigidly displaced pose is the same conformer and a different docked pose."""

    metrics = docking_pose_metrics(
        _pose(),
        _translated(2.84),
        reference_identity=_native_identity(),
    )

    assert metrics.docking_rmsd_angstrom == pytest.approx(2.84, abs=1e-9)
    assert metrics.aligned_conformer_rmsd_angstrom == pytest.approx(0.0, abs=1e-9)
    # The number that hid the 6YQW finding must not be mistaken for placement quality.
    assert not metrics.is_native_like(2.0)
    assert metrics.aligned_understates_docking(factor=2.0)


def test_native_like_threshold_reads_the_docking_number() -> None:
    near = docking_pose_metrics(_pose(), _translated(0.37), reference_identity=_native_identity())
    far = docking_pose_metrics(_pose(), _translated(3.50), reference_identity=_native_identity())

    assert near.is_native_like(2.0)
    assert not far.is_native_like(2.0)


def test_relaxation_drift_is_measured_without_superposition() -> None:
    """A whole-ligand drift during relaxation is displacement, not noise to be aligned away."""

    before = _pose()
    after = _translated(0.5)

    metrics = docking_pose_metrics(
        _pose(),
        after,
        reference_identity=_native_identity(),
        pre_relaxation=before,
    )

    assert metrics.relaxation_displacement_angstrom == pytest.approx(0.5, abs=1e-9)
    assert metrics.max_atom_displacement_angstrom == pytest.approx(0.5, abs=1e-9)
    assert metrics.aligned_conformer_rmsd_angstrom == pytest.approx(0.0, abs=1e-9)
    assert metrics.docking_rmsd_angstrom == pytest.approx(0.5, abs=1e-9)


def test_relaxation_displacement_reports_per_atom_magnitudes() -> None:
    before = torch.tensor([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=torch.float64)
    after = torch.tensor([[0.0, 0.0, 0.0], [3.0, 0.0, 0.0]], dtype=torch.float64)

    report = relaxation_displacement(before, after)

    assert report["per_atom_displacement"] == pytest.approx([0.0, 2.0])
    assert report["max_atom_displacement_angstrom"] == pytest.approx(2.0)
    assert report["relaxation_displacement_angstrom"] == pytest.approx(
        (2.0 ** 2 / 2) ** 0.5, abs=1e-12
    )


# --- reference identity -------------------------------------------------


def test_reference_identity_rejects_unknown_kind() -> None:
    with pytest.raises(PoseMetricError, match="reference kind"):
        ReferenceIdentity(kind="whatever", frame_id="frame")


def test_reference_identity_requires_a_frame_label() -> None:
    with pytest.raises(PoseMetricError, match="frame_id"):
        ReferenceIdentity(kind="original_native", frame_id="   ")


def test_reference_identity_rejects_a_malformed_digest() -> None:
    with pytest.raises(PoseMetricError, match="sha256"):
        ReferenceIdentity(kind="original_native", frame_id="frame", topology_sha256="deadbeef")


def test_two_references_do_not_share_an_identity_key() -> None:
    original = _native_identity("original_native")
    relaxed = _native_identity("relaxed_native")

    assert original.identity_key() != relaxed.identity_key()
    assert original.identity_key() == _native_identity("original_native").identity_key()


def test_result_records_the_reference_it_was_measured_against() -> None:
    relaxed = _native_identity("relaxed_native")

    metrics = docking_pose_metrics(_pose(), _translated(0.4), reference_identity=relaxed)
    payload = metrics.to_dict()

    assert payload["contract"] == CONTRACT_VERSION
    assert payload["reference_identity"]["kind"] == "relaxed_native"
    assert payload["reference_identity"]["frame_id"] == "receptor-frame-v1"
    assert payload["docking_rmsd_angstrom"] == pytest.approx(0.4, abs=1e-9)
    assert "relaxed_native" in metrics.describe()


# --- symmetry ----------------------------------------------------------


def test_symmetry_slot_indexes_the_supplied_permutation_order() -> None:
    """``symmetry_aware_rmsd`` keeps input order; this pins that assumption."""

    reference = torch.tensor([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=torch.float64)
    # The candidate's two atoms are swapped relative to the reference.
    candidate = torch.tensor([[1.0, 0.0, 0.0], [0.0, 0.0, 0.0]], dtype=torch.float64)

    metrics = docking_pose_metrics(
        reference,
        candidate,
        reference_identity=_native_identity(),
        permutations=[(0, 1), (1, 0)],
    )

    assert metrics.symmetry_slot == 1
    assert metrics.permutation == (1, 0)
    assert metrics.docking_rmsd_angstrom == pytest.approx(0.0, abs=1e-12)
    # Displacement is expressed in the selected correspondence, not in atom index order.
    assert metrics.per_atom_displacement == pytest.approx([0.0, 0.0])


def test_identity_permutation_is_always_offered() -> None:
    metrics = docking_pose_metrics(_pose(), _pose(), reference_identity=_native_identity())

    assert metrics.permutation == tuple(range(5))
    assert metrics.docking_rmsd_angstrom == pytest.approx(0.0, abs=1e-12)


# --- atom subsets ------------------------------------------------------


def test_atom_subset_is_recorded_and_applied_consistently() -> None:
    reference = _pose()
    candidate = _translated(1.0)
    candidate[2] = candidate[2] + torch.tensor([5.0, 0.0, 0.0], dtype=torch.float64)

    metrics = docking_pose_metrics(
        reference,
        candidate,
        reference_identity=_native_identity(),
        atom_indices=[0, 1, 3],
        atom_subset="heavy",
    )

    assert metrics.atom_subset == "heavy"
    assert metrics.atom_count == 3
    assert len(metrics.permutation) == 3
    assert metrics.docking_rmsd_angstrom == pytest.approx(1.0, abs=1e-9)


def test_atom_subset_rejects_invalid_indices() -> None:
    with pytest.raises(PoseMetricError, match="repeat"):
        docking_pose_metrics(
            _pose(),
            _pose(),
            reference_identity=_native_identity(),
            atom_indices=[0, 0],
        )
    with pytest.raises(PoseMetricError, match="inside the pose"):
        docking_pose_metrics(
            _pose(),
            _pose(),
            reference_identity=_native_identity(),
            atom_indices=[0, 99],
        )
    with pytest.raises(PoseMetricError, match="at least one atom"):
        docking_pose_metrics(
            _pose(), _pose(), reference_identity=_native_identity(), atom_indices=[]
        )


# --- input validation --------------------------------------------------


def test_mismatched_atom_counts_are_rejected() -> None:
    with pytest.raises(PoseMetricError, match="selection differ"):
        docking_pose_metrics(
            _pose(),
            _pose()[:3],
            reference_identity=_native_identity(),
        )


def test_non_finite_coordinates_are_rejected() -> None:
    broken = _pose()
    broken[0, 0] = float("nan")

    with pytest.raises(PoseMetricError, match="finite"):
        docking_pose_metrics(broken, _pose(), reference_identity=_native_identity())


def test_reference_identity_must_be_the_value_object() -> None:
    with pytest.raises(PoseMetricError, match="ReferenceIdentity"):
        docking_pose_metrics(_pose(), _pose(), reference_identity={"kind": "original_native"})


def test_result_rejects_a_permutation_that_is_not_a_bijection() -> None:
    with pytest.raises(PoseMetricError, match="bijection"):
        DockingPoseMetrics(
            docking_rmsd_angstrom=0.0,
            aligned_conformer_rmsd_angstrom=0.0,
            reference_identity=_native_identity(),
            atom_subset="heavy",
            atom_count=2,
            symmetry_slot=0,
            permutation=(0, 0),
            per_atom_displacement=(0.0, 0.0),
        )


def test_result_rejects_negative_rmsd() -> None:
    with pytest.raises(PoseMetricError, match="non-negative"):
        DockingPoseMetrics(
            docking_rmsd_angstrom=-1.0,
            aligned_conformer_rmsd_angstrom=0.0,
            reference_identity=_native_identity(),
            atom_subset="heavy",
            atom_count=2,
            symmetry_slot=0,
            permutation=(0, 1),
            per_atom_displacement=(0.0, 0.0),
        )
