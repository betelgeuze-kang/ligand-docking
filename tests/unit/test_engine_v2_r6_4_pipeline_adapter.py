"""R6-4 adapter tests: opt-in policy, pocket selector, successor scoring hand-off."""

from __future__ import annotations

import pytest
import torch

from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import JointRelaxationConfig
from betelgeuze_engine_v2.docking.joint_relaxation_stage import StagePose
from betelgeuze_engine_v2.docking.pipeline_joint_hydrogen import (
    JointHydrogenAdapterConfig,
    JointHydrogenAdapterError,
    POLICY_DISABLED,
    POLICY_JOINT_HYDROGEN,
    PocketHydrogenSelectionSettings,
    SCORE_STATUS_NOT_SCORED,
    SCORE_STATUS_SCORED,
    SourcePoseScore,
    SuccessorPoseScoringInput,
    apply_joint_hydrogen_policy,
    coordinates_sha256,
    select_pocket_hydrogens,
    validate_successor_geometry,
)

LIGAND_COORDINATES = ((0.0, 0.0, 0.0), (1.40, 0.0, 0.0))
LIGAND_ATOMIC_NUMBERS = (6, 1)
LIGAND_BONDS = ((0, 1),)
# C0--H1 near the ligand; C2--H3 far away; H4 bridges C0 and C2 (two heavy parents).
RECEPTOR_COORDINATES = (
    (2.60, 0.90, 0.0),
    (1.51, 0.90, 0.0),
    (9.00, 9.00, 0.0),
    (10.09, 9.00, 0.0),
    (5.80, 5.80, 0.0),
)
RECEPTOR_ATOMIC_NUMBERS = (6, 1, 6, 1, 1)
RECEPTOR_BONDS = ((0, 1), (2, 3), (0, 4), (2, 4))


def _pose(pose_id: str = "pose-1") -> StagePose:
    return StagePose(
        pose_id=pose_id,
        coordinates=_tensor(LIGAND_COORDINATES),
        atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        bonds=LIGAND_BONDS,
    )


def _tensor(values, dtype=torch.float64):
    if isinstance(values, torch.Tensor):
        return values.detach().to(dtype=dtype).clone()
    return torch.tensor(values, dtype=dtype)


def _source(pose: StagePose, score: float | None = -7.25) -> SourcePoseScore:
    return SourcePoseScore(
        pose_id=pose.pose_id,
        coordinates_sha256=coordinates_sha256(_tensor(pose.coordinates)),
        score=score,
    )


def _apply(policy: str = POLICY_JOINT_HYDROGEN, pose: StagePose | None = None):
    pose = pose or _pose()
    return apply_joint_hydrogen_policy(
        (pose,),
        (_source(pose),),
        receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_contact_atom_indices=(0, 1, 2, 3, 4),
        receptor_bonds=RECEPTOR_BONDS,
        config=JointHydrogenAdapterConfig(
            policy=policy,
            relaxation=JointRelaxationConfig(max_steps=200),
        ),
    )


def test_disabled_policy_is_the_default_and_touches_nothing() -> None:
    outcome = _apply(POLICY_DISABLED)
    assert outcome.policy == POLICY_DISABLED
    assert outcome.unchanged is True
    assert outcome.stage_receipt is None
    assert outcome.successors == ()
    assert outcome.selection is None
    payload = outcome.payload()
    assert payload["stage_receipt"] is None
    assert payload["successors"] == []


def test_pocket_selection_is_deterministic_and_parent_bound() -> None:
    selection = select_pocket_hydrogens(
        ligand_heavy_coordinates=_tensor(LIGAND_COORDINATES)[[0]],
        receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_bonds=RECEPTOR_BONDS,
    )
    # H1's parent C0 sits 2.6 A from the ligand carbon; H3 is 9 A away; H4 has two
    # heavy parents and is therefore not a selectable pocket hydrogen.
    assert selection.context_indices == (1,)
    assert selection.parent_heavy_atom_indices == (0,)
    assert selection.excluded_hydrogen_count == 1
    assert selection.selection_sha256.startswith("sha256:")
    again = select_pocket_hydrogens(
        ligand_heavy_coordinates=_tensor(LIGAND_COORDINATES)[[0]],
        receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_bonds=RECEPTOR_BONDS,
    )
    assert again.selection_sha256 == selection.selection_sha256


def test_system_indices_are_separate_from_context_indices() -> None:
    selection = select_pocket_hydrogens(
        ligand_heavy_coordinates=_tensor(LIGAND_COORDINATES)[[0]],
        receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_bonds=RECEPTOR_BONDS,
        receptor_system_indices=(100, 101, 102, 103, 104),
    )
    assert selection.context_indices == (1,)
    assert selection.system_indices == (101,)


def test_explicit_selection_requires_single_heavy_parent() -> None:
    settings = PocketHydrogenSelectionSettings(
        mode="explicit_context_indices", explicit_context_indices=(1,)
    )
    selection = select_pocket_hydrogens(
        ligand_heavy_coordinates=_tensor(LIGAND_COORDINATES)[[0]],
        receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_bonds=RECEPTOR_BONDS,
        settings=settings,
    )
    assert selection.context_indices == (1,)

    with pytest.raises(JointHydrogenAdapterError, match="exactly one heavy-atom parent"):
        select_pocket_hydrogens(
            ligand_heavy_coordinates=_tensor(LIGAND_COORDINATES)[[0]],
            receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
            receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
            receptor_bonds=RECEPTOR_BONDS,
            settings=PocketHydrogenSelectionSettings(
                mode="explicit_context_indices", explicit_context_indices=(4,)
            ),
        )
    with pytest.raises(JointHydrogenAdapterError, match="not a receptor hydrogen"):
        select_pocket_hydrogens(
            ligand_heavy_coordinates=_tensor(LIGAND_COORDINATES)[[0]],
            receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
            receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
            receptor_bonds=RECEPTOR_BONDS,
            settings=PocketHydrogenSelectionSettings(
                mode="explicit_context_indices", explicit_context_indices=(0,)
            ),
        )


def test_empty_selection_policy_is_explicit() -> None:
    far_ligand = _tensor(((50.0, 50.0, 50.0),))
    selection = select_pocket_hydrogens(
        ligand_heavy_coordinates=far_ligand,
        receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_bonds=RECEPTOR_BONDS,
    )
    assert selection.context_indices == ()
    with pytest.raises(JointHydrogenAdapterError, match="empty_selection='error'"):
        select_pocket_hydrogens(
            ligand_heavy_coordinates=far_ligand,
            receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
            receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
            receptor_bonds=RECEPTOR_BONDS,
            settings=PocketHydrogenSelectionSettings(empty_selection="error"),
        )


def test_joint_policy_produces_not_scored_successors() -> None:
    outcome = _apply()
    assert outcome.unchanged is False
    assert outcome.selection is not None and outcome.selection.context_indices == (1,)
    assert outcome.stage_receipt is not None
    assert outcome.stage_receipt.successor_scope == "ligand_and_pocket_hydrogens"
    assert len(outcome.successors) == 1

    successor = outcome.successors[0]
    assert successor.score_status == SCORE_STATUS_NOT_SCORED
    assert successor.inherited_score is False
    assert successor.original_score == -7.25
    assert successor.original_score_status == SCORE_STATUS_SCORED
    assert successor.successor_coordinates_sha256 != successor.original_coordinates_sha256
    payload = successor.payload()
    assert payload["score_status"] == "NOT_SCORED"
    # Identity separates the receptor the relaxation started from and the one it produced.
    identity = payload["successor_context_identity"]
    assert identity["source_receptor_coordinates_sha256"] == coordinates_sha256(
        _tensor(RECEPTOR_COORDINATES)
    )
    assert identity["successor_receptor_coordinates_sha256"].startswith("sha256:")
    assert identity["successor_ligand_coordinates_sha256"] == payload["successor_coordinates_sha256"]
    assert identity["selection_sha256"] == outcome.selection.selection_sha256
    assert identity["stage_receipt_sha256"] == "sha256:" + outcome.stage_receipt.payload_sha256()
    assert "score" not in {key for key in payload if key != "original_score"}


def test_successor_cannot_inherit_a_score() -> None:
    successor = _apply().successors[0]
    with pytest.raises(JointHydrogenAdapterError, match="must not inherit"):
        SuccessorPoseScoringInput(**{**successor.__dict__, "inherited_score": True})
    with pytest.raises(JointHydrogenAdapterError, match="starts NOT_SCORED"):
        SuccessorPoseScoringInput(**{**successor.__dict__, "score_status": "SCORED"})


def test_source_score_record_must_match_pose_coordinates() -> None:
    pose = _pose()
    foreign = SourcePoseScore(
        pose_id=pose.pose_id,
        coordinates_sha256=coordinates_sha256(_tensor(((9.0, 9.0, 9.0), (8.0, 9.0, 9.0)))),
        score=-1.0,
    )
    with pytest.raises(JointHydrogenAdapterError, match="bound to different coordinates"):
        apply_joint_hydrogen_policy(
            (pose,),
            (foreign,),
            receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
            receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
            receptor_contact_atom_indices=(0, 1, 2, 3, 4),
            receptor_bonds=RECEPTOR_BONDS,
            config=JointHydrogenAdapterConfig(policy=POLICY_JOINT_HYDROGEN),
        )


def test_adapter_accounting_covers_every_input_pose() -> None:
    payload = _apply().payload()
    accounting = payload["accounting"]
    assert accounting["input_pose_count"] == 1
    assert accounting["successor_count"] == 1
    assert accounting["adapter_rejected_count"] == 0
    assert accounting["stage_failed_count"] == 0
    assert payload["successor_pose_ids"] == ["pose-1"]
    assert payload["adapter_rejected_pose_ids"] == []


def test_unknown_policy_is_rejected() -> None:
    with pytest.raises(JointHydrogenAdapterError, match="policy must be one of"):
        JointHydrogenAdapterConfig(policy="sometimes")


def test_geometry_guard_refuses_moved_heavy_atoms_and_new_clashes() -> None:
    ligand = _tensor(((0.0, 0.0, 0.0), (1.4, 0.0, 0.0)))
    ok = validate_successor_geometry(
        ligand_initial=ligand,
        ligand_final=_tensor(((0.0, 0.0, 0.0), (1.09, 0.0, 0.0))),
        receptor_initial=_tensor(((2.6, 0.9, 0.0), (1.51, 0.9, 0.0), (5.0, 5.0, 5.0))),
        receptor_final=_tensor(((2.6, 0.9, 0.0), (1.51, 1.3, 0.0), (5.0, 5.0, 5.0))),
        receptor_atomic_numbers=(6, 1, 1),
        ligand_atomic_numbers=(6, 1),
        mobile_receptor_hydrogen_indices=(1,),
        maximum_hydrogen_displacement_angstrom=1.25,
        receptor_hydrogen_displacement_cap_angstrom=0.5,
        final_energy_kj_mol=-3.0,
    )
    assert ok == ()

    moved_heavy = validate_successor_geometry(
        ligand_initial=ligand,
        ligand_final=_tensor(((0.0, 0.0, 0.0), (1.09, 0.0, 0.0))),
        receptor_initial=_tensor(((2.6, 0.9, 0.0), (1.51, 0.9, 0.0), (5.0, 5.0, 5.0))),
        receptor_final=_tensor(((2.7, 0.9, 0.0), (1.51, 0.9, 0.0), (5.0, 5.0, 5.0))),
        receptor_atomic_numbers=(6, 1, 1),
        ligand_atomic_numbers=(6, 1),
        mobile_receptor_hydrogen_indices=(1,),
        maximum_hydrogen_displacement_angstrom=1.25,
        receptor_hydrogen_displacement_cap_angstrom=0.5,
        final_energy_kj_mol=-3.0,
    )
    assert any("heavy atom moved" in reason for reason in moved_heavy)

    clash = validate_successor_geometry(
        ligand_initial=ligand,
        ligand_final=_tensor(((0.0, 0.0, 0.0), (1.09, 0.0, 0.0))),
        receptor_initial=_tensor(((2.6, 0.9, 0.0), (1.51, 0.9, 0.0), (2.0, 0.9, 0.0))),
        receptor_final=_tensor(((2.6, 0.9, 0.0), (1.51, 0.9, 0.0), (1.60, 0.9, 0.0))),
        receptor_atomic_numbers=(6, 1, 1),
        ligand_atomic_numbers=(6, 1),
        mobile_receptor_hydrogen_indices=(1,),
        maximum_hydrogen_displacement_angstrom=1.25,
        receptor_hydrogen_displacement_cap_angstrom=0.5,
        final_energy_kj_mol=-3.0,
    )
    assert any("new receptor H-H clash" in reason for reason in clash)

    nonfinite = validate_successor_geometry(
        ligand_initial=ligand,
        ligand_final=_tensor(((0.0, 0.0, 0.0), (float("nan"), 0.0, 0.0))),
        receptor_initial=_tensor(((2.6, 0.9, 0.0), (1.51, 0.9, 0.0))),
        receptor_final=_tensor(((2.6, 0.9, 0.0), (1.51, 0.9, 0.0))),
        receptor_atomic_numbers=(6, 1),
        ligand_atomic_numbers=(6, 1),
        mobile_receptor_hydrogen_indices=(1,),
        maximum_hydrogen_displacement_angstrom=1.25,
        receptor_hydrogen_displacement_cap_angstrom=0.5,
        final_energy_kj_mol=-3.0,
    )
    assert any("non-finite" in reason for reason in nonfinite)


def test_refined_search_outcome_binds_to_not_scored_successors() -> None:
    from betelgeuze_engine_v2.docking.joint_hydrogen_refined_search import (
        JointHydrogenRefinedSearchOutcome,
    )
    from betelgeuze_engine_v2.docking.joint_relaxation_stage import run_joint_relaxation_stage
    from betelgeuze_engine_v2.docking.pipeline_joint_hydrogen import (
        successors_from_refined_search,
    )

    config = JointRelaxationConfig(max_steps=200)
    pose = _pose("search-row-1")
    receipt = run_joint_relaxation_stage(
        (pose,),
        config=config,
        receptor_coordinates=_tensor(RECEPTOR_COORDINATES),
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_contact_atom_indices=(0, 1, 2, 3, 4),
        receptor_bonds=RECEPTOR_BONDS,
        receptor_mobile_hydrogen_indices=(1,),
        fail_on_pose_error=False,
    )
    outcome = JointHydrogenRefinedSearchOutcome(
        energy_refined_result=object(),
        source_receipt_sha256="a" * 64,
        stage_receipt=receipt,
        joint_config=config,
        failed_search_pose_count=0,
    )
    bound = successors_from_refined_search(
        outcome,
        (
            SourcePoseScore(
                pose_id=pose.pose_id,
                coordinates_sha256=receipt.poses[0].result.initial_coordinates_sha256,
                score=-7.25,
            ),
        ),
        ligand_atomic_numbers=LIGAND_ATOMIC_NUMBERS,
        receptor_atomic_numbers=RECEPTOR_ATOMIC_NUMBERS,
        receptor_bonds=RECEPTOR_BONDS,
    )
    assert bound.successors[0].source_pose_id == "search-row-1"
    assert bound.successors[0].score_status == SCORE_STATUS_NOT_SCORED
    assert bound.successors[0].original_score == -7.25
    assert bound.successors[0].original_coordinates_sha256 == (
        receipt.poses[0].result.initial_coordinates_sha256
    )
    assert bound.successors[0].successor_context_identity["stage_receipt_sha256"] == (
        "sha256:" + receipt.payload_sha256()
    )
    payload = bound.payload()
    assert payload["accounting"] == {
        "input_pose_count": 1,
        "successor_count": 1,
        "adapter_rejected_count": 0,
        "stage_failed_count": 0,
    }
