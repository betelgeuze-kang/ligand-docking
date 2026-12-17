"""R6-6 REV2 tests: production receipt binding and selection provenance."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import torch

from betelgeuze_engine_v2.docking.coordinate_digest import canonical_coordinate_sha256
from betelgeuze_engine_v2.docking.identity import coordinate_fingerprint
from betelgeuze_engine_v2.docking.joint_relaxation_stage import StagePose
from betelgeuze_engine_v2.docking.pipeline_joint_hydrogen import (
    EXPLICIT_MOBILE_INDICES,
    PocketHydrogenSelectionSettings,
    JointHydrogenAdapterConfig,
    JointHydrogenAdapterError,
    SCORE_STATUS_NOT_SCORED,
    SELECTOR_RECEIPT,
    SourcePoseScore,
    UNVERIFIED_MOBILE_INDICES,
    _resolve_source_receipt,
    apply_joint_hydrogen_policy,
    coordinates_sha256,
    selection_provenance_for,
)
from betelgeuze_engine_v2.docking.search_coordinate_evidence import (
    SearchCoordinateBindingError,
    SearchCoordinateEvidenceV1,
    SearchCoordinateUnavailable,
    verify_search_coordinates_unsealed,
)

LIGAND = ((0.0, 0.0, 0.0), (1.09, 0.0, 0.0))
RECEPTOR = ((2.60, 0.90, 0.0), (1.51, 0.90, 0.0), (9.0, 9.0, 0.0), (10.09, 9.0, 0.0))
LIGAND_NUMBERS = (6, 1)
LIGAND_BONDS = ((0, 1),)
RECEPTOR_NUMBERS = (6, 1, 6, 1)
RECEPTOR_BONDS = ((0, 1), (2, 3))


def _config() -> JointHydrogenAdapterConfig:
    return JointHydrogenAdapterConfig(
        policy="joint_hydrogen",
        selection=PocketHydrogenSelectionSettings(
            mode="explicit_context_indices",
            explicit_context_indices=(1,),
        ),
    )


def _tensor(values):
    return torch.tensor(values, dtype=torch.float64)


def _evidence(candidate_id: str, coordinates, *, score: float = -7.0) -> SimpleNamespace:
    tensor = _tensor(coordinates)
    return SimpleNamespace(
        candidate_id=candidate_id,
        proposal_index=0,
        status="success",
        selection_eligible=True,
        search_row_sha256="b" * 64,
        source_proposal_fingerprint_sha256="c" * 64,
        result_proposal_fingerprint_sha256="d" * 64,
        score_binary64_hex=float(score).hex(),
        refinement_receipt={
            "post_coordinates_sha256": coordinate_fingerprint(tensor),
            "receipt_sha256": "e" * 64,
        },
    )


def _result(*entries: tuple[str, object], receipt: str = "1" * 64) -> SimpleNamespace:
    return SimpleNamespace(
        receipt_sha256=receipt,
        candidates=tuple(_evidence(*entry) for entry in entries),
    )


def _carrier(
    result: SimpleNamespace,
    coordinates,
    *,
    candidate_id: str | None = None,
    receipt: str | None = None,
    score: float = -7.0,
    proposal_index: int = 0,
    search_row_sha256: str | None = None,
) -> SearchCoordinateEvidenceV1:
    evidence = result.candidates[0]
    return SearchCoordinateEvidenceV1(
        result_receipt_sha256=receipt or result.receipt_sha256,
        candidate_id=candidate_id or evidence.candidate_id,
        proposal_index=proposal_index,
        search_row_sha256=search_row_sha256 or evidence.search_row_sha256,
        source_proposal_fingerprint_sha256=evidence.source_proposal_fingerprint_sha256,
        result_proposal_fingerprint_sha256=evidence.result_proposal_fingerprint_sha256,
        coordinates=coordinates,
        score=score,
    )


def test_production_hex_receipts_are_normalized_at_the_boundary() -> None:
    result = _result(("pose-1", LIGAND))
    verified = verify_search_coordinates_unsealed(result, (_carrier(result, LIGAND),))

    assert verified[0].result_receipt_sha256 == "sha256:" + "1" * 64
    assert coordinate_fingerprint(verified[0].coordinates) == coordinate_fingerprint(
        _tensor(LIGAND)
    )

    policy = apply_joint_hydrogen_policy(
        (StagePose("pose-1", _tensor(LIGAND), LIGAND_NUMBERS, LIGAND_BONDS),),
        (SourcePoseScore("pose-1", coordinates_sha256(_tensor(LIGAND)), -7.0),),
        receptor_coordinates=_tensor(RECEPTOR),
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_contact_atom_indices=(0, 1),
        receptor_bonds=RECEPTOR_BONDS,
        config=_config(),
        source_receipt_sha256="1" * 64,
    )
    assert policy.successors[0].source_receipt_sha256 == "sha256:" + "1" * 64


def test_another_runs_receipt_is_unavailable() -> None:
    result = _result(("pose-1", LIGAND))

    with pytest.raises(SearchCoordinateUnavailable, match="different sealed result run"):
        verify_search_coordinates_unsealed(result, (_carrier(result, LIGAND, receipt="2" * 64),))


def test_swapping_the_candidate_id_is_refused() -> None:
    result = SimpleNamespace(
        receipt_sha256="1" * 64,
        candidates=(
            _evidence("pose-1", LIGAND),
            _evidence("pose-2", ((2.0, 0.0, 0.0), (3.09, 0.0, 0.0))),
        ),
    )
    carrier = SearchCoordinateEvidenceV1(
        result_receipt_sha256=result.receipt_sha256,
        candidate_id="pose-2",
        proposal_index=0,
        search_row_sha256="b" * 64,
        source_proposal_fingerprint_sha256="c" * 64,
        result_proposal_fingerprint_sha256="d" * 64,
        coordinates=LIGAND,
        score=-7.0,
    )

    with pytest.raises(SearchCoordinateBindingError, match="coordinates"):
        verify_search_coordinates_unsealed(result, (carrier,))


def test_tampering_with_coordinates_is_refused() -> None:
    result = _result(("pose-1", LIGAND))
    moved = torch.tensor(LIGAND, dtype=torch.float64) + torch.tensor([0.0, 0.0, 0.5])

    with pytest.raises(SearchCoordinateBindingError, match="coordinates"):
        verify_search_coordinates_unsealed(result, (_carrier(result, moved),))


def test_swapping_the_score_is_refused() -> None:
    result = _result(("pose-1", LIGAND))

    with pytest.raises(SearchCoordinateBindingError, match="score"):
        verify_search_coordinates_unsealed(result, (_carrier(result, LIGAND, score=-6.0),))


def test_proposal_index_mismatch_is_refused() -> None:
    result = _result(("pose-1", LIGAND))

    with pytest.raises(SearchCoordinateBindingError, match="proposal index does not match"):
        verify_search_coordinates_unsealed(result, (_carrier(result, LIGAND, proposal_index=1),))


def test_search_row_mismatch_is_refused() -> None:
    result = _result(("pose-1", LIGAND))

    with pytest.raises(SearchCoordinateBindingError, match="search row does not match"):
        verify_search_coordinates_unsealed(result, (_carrier(result, LIGAND, search_row_sha256="f" * 64),))


def test_empty_carriers_are_unavailable() -> None:
    result = _result(("pose-1", LIGAND))

    with pytest.raises(SearchCoordinateUnavailable, match="at least one carried"):
        verify_search_coordinates_unsealed(result, ())


def test_selection_provenance_matrix() -> None:
    assert (
        selection_provenance_for((1,), None) == EXPLICIT_MOBILE_INDICES
    )
    assert selection_provenance_for(None, "a" * 64) == SELECTOR_RECEIPT
    assert selection_provenance_for(None, None) == UNVERIFIED_MOBILE_INDICES


def test_source_receipt_conflict_is_refused() -> None:
    with pytest.raises(JointHydrogenAdapterError, match="disagrees"):
        _resolve_source_receipt("a" * 64, "sha256:" + "b" * 64)


def test_missing_source_receipt_is_refused() -> None:
    with pytest.raises(JointHydrogenAdapterError, match="need the authenticated search receipt"):
        _resolve_source_receipt(None, None)


def test_bound_successor_keeps_the_verified_receipt() -> None:
    result = _result(("pose-1", LIGAND))
    verified = verify_search_coordinates_unsealed(result, (_carrier(result, LIGAND),))
    policy = apply_joint_hydrogen_policy(
        (StagePose("pose-1", _tensor(LIGAND), LIGAND_NUMBERS, LIGAND_BONDS),),
        (SourcePoseScore("pose-1", coordinates_sha256(_tensor(LIGAND)), -7.0),),
        receptor_coordinates=_tensor(RECEPTOR),
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_contact_atom_indices=(0, 1),
        receptor_bonds=RECEPTOR_BONDS,
        config=_config(),
        source_receipt_sha256=verified[0].result_receipt_sha256,
    )
    successor = policy.successors[0]

    assert successor.source_pose_id == verified[0].candidate_id
    assert successor.original_coordinates_sha256 == coordinates_sha256(_tensor(LIGAND))
    assert successor.score_status == SCORE_STATUS_NOT_SCORED
    assert successor.source_receipt_sha256 == verified[0].result_receipt_sha256
    assert successor.successor_coordinates_sha256 == canonical_coordinate_sha256(
        successor.successor_coordinates
    )
