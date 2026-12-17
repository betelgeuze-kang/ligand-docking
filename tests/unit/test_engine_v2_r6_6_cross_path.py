"""R6-6 prep: both opt-in entry points must produce the same successor contract.

The adapter (``apply_joint_hydrogen_policy``) and the refined-search composition
(``relax_refined_poses_with_pocket_hydrogens`` -> ``successors_from_refined_search``) are
fed the same receptor, pocket selection, ligand geometry and relaxation config.  Every
shared identity field must agree; only the fields that genuinely belong to one path may
differ (the adapter records ``selection_sha256`` from its selector, the refined path
reports ``None`` because selection happened inside the stage).
"""

from __future__ import annotations

from types import SimpleNamespace

import torch

from betelgeuze_engine_v2.docking.joint_hydrogen_refined_search import (
    relax_refined_poses_with_pocket_hydrogens,
)
from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import JointRelaxationConfig
from betelgeuze_engine_v2.docking.joint_relaxation_stage import StagePose
from betelgeuze_engine_v2.docking.pipeline_joint_hydrogen import (
    SCORE_STATUS_NOT_SCORED,
    JointHydrogenAdapterConfig,
    PocketHydrogenSelectionSettings,
    SourcePoseScore,
    apply_joint_hydrogen_policy,
    successors_from_refined_search,
)
from betelgeuze_engine_v2.docking.coordinate_digest import canonical_coordinate_sha256

LIGAND_ATOMIC_NUMBERS = (6, 1)
LIGAND_BONDS = ((0, 1),)
LIGAND_COORDINATES = torch.tensor(
    ((0.0, 0.0, 0.0), (1.40, 0.0, 0.0)), dtype=torch.float64
)
RECEPTOR_COORDINATES = torch.tensor(
    (
        (3.20, 0.00, 0.0),  # pocket carbon; both hydrogens ride on it
        (3.20, 1.09, 0.0),  # mobile receptor H bonded to atom 0
        (3.20, -1.09, 0.0),  # mobile receptor H bonded to atom 0
        (9.00, 9.00, 0.0),  # distant fixed carbon
    ),
    dtype=torch.float64,
)
RECEPTOR_ATOMIC_NUMBERS = (6, 1, 1, 6)
RECEPTOR_BONDS = ((0, 1), (0, 2))
MOBILE_RECEPTOR_H = (1, 2)
CONTACT_ATOM_INDICES = (0, 1, 2, 3)
CONFIG = JointRelaxationConfig(max_steps=200)


def _pose(pose_id: str) -> StagePose:
    return StagePose(
        pose_id=pose_id,
        coordinates=LIGAND_COORDINATES.clone(),
        atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        bonds=LIGAND_BONDS,
    )


def _score(pose_id: str) -> SourcePoseScore:
    return SourcePoseScore(
        pose_id=pose_id,
        coordinates_sha256=canonical_coordinate_sha256(LIGAND_COORDINATES),
        score=-7.25,
    )


def _hex_rows(coordinates: torch.Tensor) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        tuple(float(value).hex() for value in row) for row in coordinates.tolist()
    )


def _refined_successor():
    result = SimpleNamespace(
        receipt_sha256="a" * 64,
        rows=[
            SimpleNamespace(
                search_status="success",
                candidate_id="row-1",
                attempt=SimpleNamespace(
                    post_coordinates_binary64_hex=_hex_rows(LIGAND_COORDINATES)
                ),
            )
        ],
    )
    outcome = relax_refined_poses_with_pocket_hydrogens(
        result,
        ligand_atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        ligand_bonds=LIGAND_BONDS,
        receptor_coordinates=RECEPTOR_COORDINATES,
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        config=CONFIG,
        receptor_contact_atom_indices=CONTACT_ATOM_INDICES,
        receptor_bonds=RECEPTOR_BONDS,
        receptor_mobile_hydrogen_indices=MOBILE_RECEPTOR_H,
        fail_on_pose_error=False,
    )
    stage_pose = outcome.stage_receipt.poses[0]
    bound = successors_from_refined_search(
        outcome,
        (
            SourcePoseScore(
                pose_id=stage_pose.pose_id,
                coordinates_sha256=stage_pose.result.initial_coordinates_sha256,
                score=-7.25,
            ),
        ),
        ligand_atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_bonds=RECEPTOR_BONDS,
    )
    return bound.successors[0], outcome


def _adapter_successor():
    config = JointHydrogenAdapterConfig(
        policy="joint_hydrogen",
        relaxation=CONFIG,
        selection=PocketHydrogenSelectionSettings(
            mode="explicit_context_indices",
            explicit_context_indices=MOBILE_RECEPTOR_H,
            empty_selection="skip",
        ),
    )
    outcome = apply_joint_hydrogen_policy(
        (_pose("row-1"),),
        (_score("row-1"),),
        receptor_coordinates=RECEPTOR_COORDINATES,
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_contact_atom_indices=CONTACT_ATOM_INDICES,
        receptor_bonds=RECEPTOR_BONDS,
        receptor_system_indices=None,
        config=config,
    )
    return outcome.successors[0], outcome


def test_both_entry_points_share_the_successor_contract() -> None:
    adapter_successor, _ = _adapter_successor()
    refined_successor, _ = _refined_successor()

    assert adapter_successor.score_status == SCORE_STATUS_NOT_SCORED
    assert refined_successor.score_status == SCORE_STATUS_NOT_SCORED
    assert adapter_successor.inherited_score is False
    assert refined_successor.inherited_score is False
    assert adapter_successor.successor_coordinates_sha256 == (
        refined_successor.successor_coordinates_sha256
    )
    assert adapter_successor.successor_receptor_sha256 == (
        refined_successor.successor_receptor_sha256
    )
    # The original digest follows each path's documented encoding: the adapter binds
    # canonical digests, the 1.1.0 relaxation receipt keeps the legacy JSON digest.
    assert adapter_successor.original_coordinates_sha256 == canonical_coordinate_sha256(
        LIGAND_COORDINATES
    )
    from betelgeuze_engine_v2.docking.coordinate_digest import (
        legacy_json_coordinate_sha256,
    )

    assert refined_successor.original_coordinates_sha256 == (
        legacy_json_coordinate_sha256(LIGAND_COORDINATES)
    )
    assert adapter_successor.original_coordinates_sha256 != (
        refined_successor.original_coordinates_sha256
    )
    assert adapter_successor.successor_context_identity["successor_scope"] == (
        refined_successor.successor_context_identity["successor_scope"]
    )

    adapter_identity = dict(adapter_successor.successor_context_identity)
    refined_identity = dict(refined_successor.successor_context_identity)
    assert set(adapter_identity) == set(refined_identity)
    for key in adapter_identity:
        if key == "selection_sha256":
            continue
        assert adapter_identity[key] == refined_identity[key], key
    assert adapter_identity["selection_sha256"] is not None
    assert refined_identity["selection_sha256"] is None


def test_shared_stage_receipt_digest_agrees_across_paths() -> None:
    adapter_successor, adapter_outcome = _adapter_successor()
    refined_successor, refined_outcome = _refined_successor()

    assert adapter_outcome.stage_receipt is not None
    adapter_identity = adapter_successor.successor_context_identity
    refined_identity = refined_successor.successor_context_identity
    assert adapter_identity["stage_receipt_sha256"] == (
        "sha256:" + adapter_outcome.stage_receipt.payload_sha256()
    )
    assert refined_identity["stage_receipt_sha256"] == (
        "sha256:" + refined_outcome.stage_receipt.payload_sha256()
    )
    # Same poses, same config, same receptor -> identical stage receipt.
    assert adapter_identity["stage_receipt_sha256"] == refined_identity["stage_receipt_sha256"]


def test_different_pocket_changes_successor_receptor_identity() -> None:
    refined_successor, _ = _refined_successor()

    moved_receptor = RECEPTOR_COORDINATES.clone()
    moved_receptor[1, 0] = moved_receptor[1, 0] + 0.15
    result = SimpleNamespace(
        receipt_sha256="a" * 64,
        rows=[
            SimpleNamespace(
                search_status="success",
                candidate_id="row-1",
                attempt=SimpleNamespace(
                    post_coordinates_binary64_hex=_hex_rows(LIGAND_COORDINATES)
                ),
            )
        ],
    )
    other_pocket = relax_refined_poses_with_pocket_hydrogens(
        result,
        ligand_atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        ligand_bonds=LIGAND_BONDS,
        receptor_coordinates=moved_receptor,
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        config=CONFIG,
        receptor_contact_atom_indices=CONTACT_ATOM_INDICES,
        receptor_bonds=RECEPTOR_BONDS,
        receptor_mobile_hydrogen_indices=(1, 2),
        fail_on_pose_error=False,
    )
    stage_pose = other_pocket.stage_receipt.poses[0]
    bound = successors_from_refined_search(
        other_pocket,
        (
            SourcePoseScore(
                pose_id=stage_pose.pose_id,
                coordinates_sha256=stage_pose.result.initial_coordinates_sha256,
                score=-7.25,
            ),
        ),
        ligand_atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_bonds=RECEPTOR_BONDS,
    )
    assert bound.successors[0].successor_receptor_sha256 != (
        refined_successor.successor_receptor_sha256
    )
