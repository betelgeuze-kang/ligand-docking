"""R6-7 coordinate carrier: opt-in preservation of post-refinement coordinates."""

from __future__ import annotations

import pytest
import torch

from betelgeuze_engine_v2.docking import DockingPipeline
from betelgeuze_engine_v2.docking.pipeline import DockingPipelineError
from betelgeuze_engine_v2.docking.identity import coordinate_fingerprint
from betelgeuze_engine_v2.docking.refinement_coordinate_carrier import (
    RefinementCoordinateCarrier,
    RefinementCoordinateCarrierError,
    RefinementCoordinateSnapshot,
)

_NUMBERS = (6, 7, 1, 8, 1)
_DIGEST = "a" * 64


def _carrier() -> RefinementCoordinateCarrier:
    return RefinementCoordinateCarrier(ligand_atomic_numbers=_NUMBERS)


def _coordinator() -> torch.Tensor:
    return torch.tensor(
        [
            [-2.0, 1.0, 0.0],
            [-1.0, 0.0, 0.0],
            [0.0, 0.0, 0.0],
            [-2.0, 0.0, 0.0],
            [-3.0, 0.0, 0.0],
        ],
        dtype=torch.float64,
    )


def test_carrier_rejects_bad_atomic_numbers() -> None:
    for numbers in ((), (6, 0, 1), (6, -1, 1)):
        with pytest.raises(RefinementCoordinateCarrierError):
            RefinementCoordinateCarrier(ligand_atomic_numbers=numbers)


def test_snapshot_binds_the_digest() -> None:
    coordinates = _coordinator()
    snapshot = RefinementCoordinateSnapshot(
        candidate_id="candidate-1",
        proposal_index=0,
        source_proposal_fingerprint_sha256=_DIGEST,
        result_proposal_fingerprint_sha256="b" * 64,
        search_row_sha256="c" * 64,
        refinement_post_coordinates_sha256=coordinate_fingerprint(coordinates),
        coordinates=coordinates,
        ligand_atomic_numbers=_NUMBERS,
    )

    assert snapshot.coordinates.dtype == torch.float64
    assert not snapshot.coordinates.requires_grad
    with pytest.raises(RefinementCoordinateCarrierError, match="refinement receipt"):
        RefinementCoordinateSnapshot(
            candidate_id="candidate-1",
            proposal_index=0,
            source_proposal_fingerprint_sha256=_DIGEST,
            result_proposal_fingerprint_sha256="b" * 64,
            search_row_sha256="c" * 64,
            refinement_post_coordinates_sha256="d" * 64,
            coordinates=coordinates,
            ligand_atomic_numbers=_NUMBERS,
        )


def test_carrier_refuses_duplicates_and_mutation_after_bind() -> None:
    carrier = _carrier()
    coordinates = _coordinator()
    carrier.record(
        candidate_id="candidate-1",
        proposal_index=0,
        source_proposal_fingerprint_sha256=_DIGEST,
        result_proposal_fingerprint_sha256="b" * 64,
        search_row_sha256="c" * 64,
        refinement_post_coordinates_sha256=coordinate_fingerprint(coordinates),
        coordinates=coordinates,
    )
    with pytest.raises(RefinementCoordinateCarrierError, match="twice"):
        carrier.record(
            candidate_id="candidate-1",
            proposal_index=0,
            source_proposal_fingerprint_sha256=_DIGEST,
            result_proposal_fingerprint_sha256="b" * 64,
            search_row_sha256="c" * 64,
            refinement_post_coordinates_sha256=coordinate_fingerprint(coordinates),
            coordinates=coordinates,
        )

    carrier.bind_result("e" * 64)
    assert carrier.result_receipt_sha256 == "e" * 64
    with pytest.raises(RefinementCoordinateCarrierError, match="already bound"):
        carrier.bind_result("f" * 64)
    with pytest.raises(RefinementCoordinateCarrierError, match="already bound"):
        carrier.record(
            candidate_id="candidate-2",
            proposal_index=1,
            source_proposal_fingerprint_sha256=_DIGEST,
            result_proposal_fingerprint_sha256="b" * 64,
            search_row_sha256="c" * 64,
            refinement_post_coordinates_sha256=coordinate_fingerprint(coordinates),
            coordinates=coordinates,
        )


def test_pipeline_carrier_preserves_the_sealed_receipt() -> None:
    from tests.unit.test_engine_v2_standalone_pipeline_core import _request

    pipeline = DockingPipeline()
    plain = pipeline.run(_request())
    carrier = _carrier()
    recorded = pipeline.run_with_coordinate_carrier(_request(), carrier)

    assert recorded.receipt_sha256 == plain.receipt_sha256
    assert carrier.result_receipt_sha256 == recorded.receipt_sha256
    snapshots = carrier.snapshots()
    assert snapshots, "a real run must record at least one refined candidate"
    assert [snapshot.proposal_index for snapshot in snapshots] == sorted(
        snapshot.proposal_index for snapshot in snapshots
    )
    for snapshot in snapshots:
        assert snapshot.ligand_atomic_numbers == _NUMBERS
        assert len(snapshot.coordinates) == len(_NUMBERS)
        assert (
            coordinate_fingerprint(snapshot.coordinates)
            == snapshot.refinement_post_coordinates_sha256
        )


def test_pipeline_requires_an_exact_carrier() -> None:
    from tests.unit.test_engine_v2_standalone_pipeline_core import _request

    class Subclass(RefinementCoordinateCarrier):
        pass

    with pytest.raises(TypeError, match="exact RefinementCoordinateCarrier"):
        DockingPipeline().run_with_coordinate_carrier(
            _request(), Subclass(ligand_atomic_numbers=_NUMBERS)
        )


def test_pipeline_rejects_ligand_atom_number_swap() -> None:
    from tests.unit.test_engine_v2_standalone_pipeline_core import _request

    swapped = (7, 6, 1, 8, 1)
    carrier = RefinementCoordinateCarrier(ligand_atomic_numbers=swapped)
    with pytest.raises(DockingPipelineError, match="atom numbers"):
        DockingPipeline().run_with_coordinate_carrier(_request(), carrier)
    assert len(carrier) == 0


def test_pipeline_rejects_carrier_reused_by_another_run() -> None:
    from tests.unit.test_engine_v2_standalone_pipeline_core import _request

    pipeline = DockingPipeline()
    carrier = _carrier()
    pipeline.run_with_coordinate_carrier(_request(), carrier)
    assert carrier.result_receipt_sha256 is not None

    with pytest.raises(RefinementCoordinateCarrierError, match="already used"):
        pipeline.run_with_coordinate_carrier(_request(), carrier)

    partial = _carrier()
    partial.record(
        candidate_id="candidate-1",
        proposal_index=0,
        source_proposal_fingerprint_sha256=_DIGEST,
        result_proposal_fingerprint_sha256="b" * 64,
        search_row_sha256="c" * 64,
        refinement_post_coordinates_sha256=coordinate_fingerprint(_coordinator()),
        coordinates=_coordinator(),
    )
    with pytest.raises(RefinementCoordinateCarrierError, match="already used"):
        pipeline.run_with_coordinate_carrier(_request(), partial)


def test_snapshots_hand_out_independent_copies() -> None:
    from tests.unit.test_engine_v2_standalone_pipeline_core import _request

    carrier = _carrier()
    DockingPipeline().run_with_coordinate_carrier(_request(), carrier)
    first = carrier.snapshots()[0]
    original = first.coordinates.clone()
    first.coordinates[0, 0] += 5.0
    assert torch.equal(carrier.snapshot(first.candidate_id).coordinates, original)

    again = carrier.snapshots()[0]
    again.coordinates[0, 0] += 5.0
    assert torch.equal(carrier.snapshots()[0].coordinates, original)
    assert (
        coordinate_fingerprint(carrier.snapshot(first.candidate_id).coordinates)
        == first.refinement_post_coordinates_sha256
    )
