"""R6-6 revision tests: canonical successors, lineage, refusal and opt-in connection."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import torch

from betelgeuze_engine_v2.docking.coordinate_digest import (
    canonical_coordinate_sha256,
    canonical_topology_sha256,
    coordinate_sha256_for_contract,
)
from betelgeuze_engine_v2.docking.identity import coordinate_fingerprint
from betelgeuze_engine_v2.docking.joint_hydrogen_post_search import (
    JointHydrogenPostSearchRequest,
    JointHydrogenPostSearchUnavailable,
    apply_joint_hydrogen_post_search,
    apply_joint_hydrogen_post_search_unsealed,
)
from betelgeuze_engine_v2.docking.search_coordinate_evidence import (
    SearchCoordinateEvidenceV1,
)
from betelgeuze_engine_v2.docking.joint_relaxation_stage import StagePose
from betelgeuze_engine_v2.docking.pipeline_joint_hydrogen import (
    EXPLICIT_MOBILE_INDICES,
    SCORE_STATUS_NOT_SCORED,
    SELECTOR_RECEIPT,
    JointHydrogenAdapterConfig,
    JointHydrogenAdapterError,
    PocketHydrogenSelectionSettings,
    SourcePoseScore,
    SuccessorPoseScoringInput,
    apply_joint_hydrogen_policy,
    coordinates_sha256,
)

LIGAND = ((0.0, 0.0, 0.0), (1.09, 0.0, 0.0))
RECEPTOR = ((2.60, 0.90, 0.0), (1.51, 0.90, 0.0), (9.0, 9.0, 0.0), (10.09, 9.0, 0.0))
LIGAND_NUMBERS = (6, 1)
LIGAND_BONDS = ((0, 1),)
RECEPTOR_NUMBERS = (6, 1, 6, 1)
RECEPTOR_BONDS = ((0, 1), (2, 3))


def _tensor(values):
    return torch.tensor(values, dtype=torch.float64)


def _pose():
    return StagePose("pose-1", _tensor(LIGAND), LIGAND_NUMBERS, LIGAND_BONDS)


def _config(**selection):
    return JointHydrogenAdapterConfig(
        policy="joint_hydrogen",
        selection=PocketHydrogenSelectionSettings(
            mode="explicit_context_indices",
            explicit_context_indices=(1,),
            **selection,
        ),
    )


def _apply(config=None):
    return apply_joint_hydrogen_policy(
        (_pose(),),
        (SourcePoseScore("pose-1", coordinates_sha256(_tensor(LIGAND)), -7.0),),
        receptor_coordinates=_tensor(RECEPTOR),
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_contact_atom_indices=(0, 1),
        receptor_bonds=RECEPTOR_BONDS,
        config=config or _config(),
    )


def test_successor_digests_are_recomputed_canonically() -> None:
    successor = _apply().successors[0]

    assert successor.successor_coordinates_sha256 == canonical_coordinate_sha256(
        successor.successor_coordinates
    )
    assert successor.successor_receptor_sha256 == canonical_coordinate_sha256(
        successor.successor_receptor_coordinates
    )
    assert successor.relaxation_receipt_sha256.startswith("sha256:")
    assert successor.selection_provenance == SELECTOR_RECEIPT
    assert successor.selection_sha256 is not None
    assert successor.ligand_topology_sha256 == canonical_topology_sha256(
        LIGAND_NUMBERS, LIGAND_BONDS
    )


def test_tampered_successor_coordinates_are_rejected() -> None:
    successor = _apply().successors[0]
    fields = dict(successor.__dict__)
    moved = successor.successor_coordinates.clone()
    moved[1, 0] = moved[1, 0] + 0.01
    fields["successor_coordinates"] = moved

    with pytest.raises(JointHydrogenAdapterError, match="recorded ligand digest"):
        SuccessorPoseScoringInput(**fields)


def test_tampered_context_identity_is_rejected() -> None:
    successor = _apply().successors[0]
    identity = dict(successor.successor_context_identity)
    identity["stage_receipt_sha256"] = "sha256:" + "0" * 64

    with pytest.raises(JointHydrogenAdapterError, match="stage_receipt_sha256"):
        SuccessorPoseScoringInput(
            **{**successor.__dict__, "successor_context_identity": identity}
        )


def test_explicit_mobile_indices_have_no_selector_digest() -> None:
    from betelgeuze_engine_v2.docking.joint_hydrogen_refined_search import (
        JointHydrogenRefinedSearchOutcome,
    )
    from betelgeuze_engine_v2.docking.joint_relaxation_stage import (
        JointRelaxationConfig,
        run_joint_relaxation_stage,
    )
    from betelgeuze_engine_v2.docking.pipeline_joint_hydrogen import (
        successors_from_refined_search,
    )

    receipt = run_joint_relaxation_stage(
        (_pose(),),
        config=JointRelaxationConfig(),
        receptor_coordinates=_tensor(RECEPTOR),
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_contact_atom_indices=(0, 1),
        receptor_bonds=RECEPTOR_BONDS,
        receptor_mobile_hydrogen_indices=(1,),
    )
    outcome = JointHydrogenRefinedSearchOutcome(
        energy_refined_result=object(),
        source_receipt_sha256="a" * 64,
        stage_receipt=receipt,
        joint_config=JointRelaxationConfig(),
        failed_search_pose_count=0,
        explicit_mobile_hydrogen_indices=(1,),
    )
    result = receipt.poses[0].result
    digest = coordinate_sha256_for_contract(result.initial_coordinates, result.contract)

    bound = successors_from_refined_search(
        outcome,
        (SourcePoseScore("pose-1", digest, -7.0),),
        ligand_atomic_numbers=LIGAND_NUMBERS,
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        ligand_bonds=LIGAND_BONDS,
        receptor_bonds=RECEPTOR_BONDS,
    )
    successor = bound.successors[0]
    assert successor.selection_provenance == EXPLICIT_MOBILE_INDICES
    assert successor.selection_sha256 is None


def test_accounting_covers_every_input_pose() -> None:
    outcome = _apply()
    accounting = outcome.payload()["accounting"]

    assert accounting["input_pose_count"] == 1
    assert (
        accounting["successor_count"]
        + accounting["adapter_rejected_count"]
        + accounting["stage_failed_count"]
        == accounting["input_pose_count"]
    )


def _sealed_result(
    coordinates=(), *, candidate_id="pose-1", score=-7.0, receipt=None
):
    """A sealed-result stand-in whose receipt is the production 64-hex format."""

    coordinate_tensor = _tensor(coordinates)
    post_digest = coordinate_fingerprint(coordinate_tensor)
    evidence = SimpleNamespace(
        candidate_id=candidate_id,
        proposal_index=0,
        status="success",
        selection_eligible=True,
        search_row_sha256="b" * 64,
        source_proposal_fingerprint_sha256="c" * 64,
        result_proposal_fingerprint_sha256="d" * 64,
        score_binary64_hex=score.hex(),
        refinement_receipt={
            "post_coordinates_sha256": post_digest,
            "receipt_sha256": "e" * 64,
        },
    )
    return SimpleNamespace(
        receipt_sha256=receipt or "1" * 64,
        candidates=(evidence,),
    )


def _carrier(result, coordinates, *, candidate_id="pose-1", score=-7.0):
    evidence = result.candidates[0]
    return SearchCoordinateEvidenceV1(
        result_receipt_sha256=result.receipt_sha256,
        candidate_id=candidate_id,
        proposal_index=evidence.proposal_index,
        search_row_sha256=evidence.search_row_sha256,
        source_proposal_fingerprint_sha256=evidence.source_proposal_fingerprint_sha256,
        result_proposal_fingerprint_sha256=evidence.result_proposal_fingerprint_sha256,
        coordinates=coordinates,
        score=score,
    )


def test_disabled_post_search_returns_none() -> None:
    sealed = SimpleNamespace(receipt_sha256="sha256:" + "a" * 64, row_count=0)
    request = JointHydrogenPostSearchRequest(
        search_result=sealed,
        candidates=(),
        ligand_atomic_numbers=LIGAND_NUMBERS,
        ligand_bonds=LIGAND_BONDS,
        receptor_coordinates=None,
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_contact_atom_indices=(0, 1),
        receptor_bonds=RECEPTOR_BONDS,
    )

    assert apply_joint_hydrogen_post_search(request) is None


def test_enabled_post_search_needs_the_search_coordinates() -> None:
    sealed = SimpleNamespace(receipt_sha256="a" * 64, candidates=())
    with pytest.raises(JointHydrogenPostSearchUnavailable):
        JointHydrogenPostSearchRequest(
            search_result=sealed,
            candidates=(),
            ligand_atomic_numbers=LIGAND_NUMBERS,
            ligand_bonds=LIGAND_BONDS,
            receptor_coordinates=_tensor(RECEPTOR),
            receptor_atomic_numbers=RECEPTOR_NUMBERS,
            receptor_contact_atom_indices=(0, 1),
            receptor_bonds=RECEPTOR_BONDS,
            config=_config(),
        )


def test_enabled_post_search_keeps_successors_out_of_the_result() -> None:
    sealed = _sealed_result(LIGAND)
    before = dict(sealed.__dict__)
    request = JointHydrogenPostSearchRequest(
        search_result=sealed,
        candidates=(_carrier(sealed, LIGAND),),
        ligand_atomic_numbers=LIGAND_NUMBERS,
        ligand_bonds=LIGAND_BONDS,
        receptor_coordinates=_tensor(RECEPTOR),
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_contact_atom_indices=(0, 1),
        receptor_bonds=RECEPTOR_BONDS,
        config=_config(),
    )
    outcome = apply_joint_hydrogen_post_search_unsealed(request)

    assert outcome is not None
    successor = outcome.successors[0]
    assert successor.score_status == SCORE_STATUS_NOT_SCORED
    assert successor.original_score == -7.0
    assert successor.source_receipt_sha256 == "sha256:" + sealed.receipt_sha256
    assert dict(sealed.__dict__) == before
