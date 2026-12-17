"""R6-4 REV2: one canonical coordinate digest, pair-level clashes, split identity."""

from __future__ import annotations

import pytest
import torch

from betelgeuze_engine_v2.docking.coordinate_digest import (
    LEGACY_JSON_COORDINATE_CONTRACTS,
    canonical_coordinate_sha256,
    coordinate_sha256_for_contract,
    legacy_json_coordinate_sha256,
)
from betelgeuze_engine_v2.docking.joint_hydrogen_refined_search import (
    JointHydrogenRefinedSearchOutcome,
)
from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import JointRelaxationConfig
from betelgeuze_engine_v2.docking.joint_relaxation_stage import (
    StagePose,
    run_joint_relaxation_stage,
)
from betelgeuze_engine_v2.docking.coordinate_digest import canonical_topology_sha256
from betelgeuze_engine_v2.docking.pipeline_joint_hydrogen import (
    JointHydrogenAdapterConfig,
    JointHydrogenAdapterError,
    PocketHydrogenSelectionSettings,
    SCORE_STATUS_NOT_SCORED,
    SourcePoseScore,
    SuccessorPoseScoringInput,
    SELECTOR_RECEIPT,
    apply_joint_hydrogen_policy,
    coordinates_sha256,
    successors_from_refined_search,
    validate_successor_geometry,
)

LIGAND = ((0.0, 0.0, 0.0), (1.40, 0.0, 0.0))
RECEPTOR = ((2.60, 0.90, 0.0), (1.51, 0.90, 0.0), (9.0, 9.0, 0.0), (10.09, 9.0, 0.0))
RECEPTOR_NUMBERS = (6, 1, 6, 1)
RECEPTOR_BONDS = ((0, 1), (2, 3))


def _tensor(values) -> torch.Tensor:
    return torch.tensor(values, dtype=torch.float64)


def _pose(pose_id: str = "pose-1") -> StagePose:
    return StagePose(
        pose_id=pose_id,
        coordinates=_tensor(LIGAND),
        atomic_numbers=(6, 1),
        bonds=((0, 1),),
    )


def _config(**overrides) -> JointHydrogenAdapterConfig:
    return JointHydrogenAdapterConfig(
        policy="joint_hydrogen",
        relaxation=JointRelaxationConfig(max_steps=200),
        **overrides,
    )


def test_canonical_and_legacy_digests_are_distinct_and_versioned() -> None:
    coordinates = _tensor(((0.1, -2.0, 3.25), (4.0, 5.5, -6.125)))

    assert canonical_coordinate_sha256(coordinates) != legacy_json_coordinate_sha256(coordinates)
    # The public adapter helper is the canonical one, not a third encoding.
    assert coordinates_sha256(coordinates) == canonical_coordinate_sha256(coordinates)
    # Legacy contracts keep the exact JSON encoding the stored receipts used.
    for contract in LEGACY_JSON_COORDINATE_CONTRACTS:
        assert coordinate_sha256_for_contract(coordinates, contract) == (
            legacy_json_coordinate_sha256(coordinates)
        )
    assert coordinate_sha256_for_contract(
        coordinates, "joint-hydrogen-relaxation/1.2.0"
    ) == canonical_coordinate_sha256(coordinates)


def test_one_bit_coordinate_change_breaks_the_source_binding() -> None:
    pose = _pose()
    canonical = coordinates_sha256(_tensor(LIGAND))
    nudged = _tensor(LIGAND)
    nudged[0, 0] = torch.nextafter(nudged[0, 0], torch.tensor(torch.inf, dtype=torch.float64))
    assert coordinates_sha256(nudged) != canonical

    with pytest.raises(JointHydrogenAdapterError, match="bound to different coordinates"):
        apply_joint_hydrogen_policy(
            (pose,),
            (SourcePoseScore("pose-1", coordinates_sha256(nudged), -7.0),),
            receptor_coordinates=_tensor(RECEPTOR),
            receptor_atomic_numbers=RECEPTOR_NUMBERS,
            receptor_contact_atom_indices=(0, 1, 2, 3),
            receptor_bonds=RECEPTOR_BONDS,
            config=_config(selection=PocketHydrogenSelectionSettings(
                mode="explicit_context_indices", explicit_context_indices=(1,)
            )),
        )


def test_legacy_digest_is_rejected_by_the_canonical_adapter_binding() -> None:
    pose = _pose()
    with pytest.raises(JointHydrogenAdapterError, match="bound to different coordinates"):
        apply_joint_hydrogen_policy(
            (pose,),
            (
                SourcePoseScore(
                    "pose-1",
                    legacy_json_coordinate_sha256(_tensor(LIGAND)),
                    -7.0,
                ),
            ),
            receptor_coordinates=_tensor(RECEPTOR),
            receptor_atomic_numbers=RECEPTOR_NUMBERS,
            receptor_contact_atom_indices=(0, 1, 2, 3),
            receptor_bonds=RECEPTOR_BONDS,
            config=_config(selection=PocketHydrogenSelectionSettings(
                mode="explicit_context_indices", explicit_context_indices=(1,)
            )),
        )


def test_pocket_selector_accepts_canonical_digest() -> None:
    pose = _pose()
    outcome = apply_joint_hydrogen_policy(
        (pose,),
        (SourcePoseScore("pose-1", coordinates_sha256(_tensor(LIGAND)), -7.0),),
        receptor_coordinates=_tensor(RECEPTOR),
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_contact_atom_indices=(0, 1, 2, 3),
        receptor_bonds=RECEPTOR_BONDS,
        config=_config(selection=PocketHydrogenSelectionSettings(
            mode="explicit_context_indices", explicit_context_indices=(1,)
        )),
    )

    assert len(outcome.successors) >= 1
    identity = outcome.successors[0].payload()["successor_context_identity"]
    assert identity["selection_sha256"] == outcome.selection.selection_sha256
    assert identity["successor_ligand_coordinates_sha256"].startswith("sha256:")


def test_new_clash_behind_an_old_one_is_still_detected() -> None:
    # Pair 1-2 is already clashing at 1.20 A and does not change; pair 3-4 moves
    # 2.50 -> 1.30 A. The global minimum is 1.20 before and after, so only a pair-level
    # comparison can see the new clash.
    reasons = validate_successor_geometry(
        ligand_initial=_tensor(((0.0, 20.0, 0.0), (1.09, 20.0, 0.0))),
        ligand_final=_tensor(((0.0, 20.0, 0.0), (1.09, 20.0, 0.0))),
        receptor_initial=_tensor(
            ((0.0, 5.0, 0.0), (0.0, 0.0, 0.0), (0.0, 1.2, 0.0), (0.0, 10.0, 0.0), (2.5, 10.0, 0.0))
        ),
        receptor_final=_tensor(
            ((0.0, 5.0, 0.0), (0.0, 0.0, 0.0), (0.0, 1.2, 0.0), (0.0, 10.0, 0.0), (1.3, 10.0, 0.0))
        ),
        receptor_atomic_numbers=(6, 1, 1, 1, 1),
        ligand_atomic_numbers=(6, 1),
        mobile_receptor_hydrogen_indices=(1, 2),
        maximum_hydrogen_displacement_angstrom=1.25,
        receptor_hydrogen_displacement_cap_angstrom=0.5,
        final_energy_kj_mol=-3.0,
    )

    clashes = [reason for reason in reasons if "new receptor H-H clash" in reason]
    assert clashes, reasons
    assert "3-4" in clashes[0]
    assert "2.500 -> 1.300" in clashes[0]


def test_successor_identity_separates_source_and_successor_receptors() -> None:
    identity = {
        "source_receptor_coordinates_sha256": canonical_coordinate_sha256(_tensor(RECEPTOR)),
        "successor_receptor_coordinates_sha256": canonical_coordinate_sha256(_tensor(RECEPTOR)),
        "successor_ligand_coordinates_sha256": canonical_coordinate_sha256(_tensor(LIGAND)),
        "selection_sha256": "sha256:" + "0" * 64,
        "stage_receipt_sha256": "sha256:" + "1" * 64,
        "relaxation_contract": "joint-hydrogen-relaxation/1.0.0",
        "receptor_atom_count": len(RECEPTOR),
        "successor_scope": "ligand_hydrogens_only",
    }
    common = dict(
        original_coordinates_sha256=canonical_coordinate_sha256(_tensor(LIGAND)),
        original_score=-7.0,
        original_score_status="SCORED",
        successor_coordinates=_tensor(LIGAND),
        successor_coordinates_sha256=canonical_coordinate_sha256(_tensor(LIGAND)),
        successor_receptor_coordinates=_tensor(RECEPTOR),
        successor_receptor_sha256=canonical_coordinate_sha256(_tensor(RECEPTOR)),
        successor_context_identity=identity,
        selection_provenance=SELECTOR_RECEIPT,
        selection_sha256=identity["selection_sha256"],
        selection_context_indices=(1,),
        selection_system_indices=(),
        selection_parent_heavy_atom_indices=(0,),
        relaxation_receipt_sha256=identity["stage_receipt_sha256"],
        source_receipt_sha256=None,
        ligand_topology_sha256=canonical_topology_sha256((6, 1), ((0, 1),)),
        receptor_topology_sha256=canonical_topology_sha256(RECEPTOR_NUMBERS, RECEPTOR_BONDS),
        ligand_atom_count=len(LIGAND),
        receptor_atom_count=len(RECEPTOR),
    )
    first = SuccessorPoseScoringInput(source_pose_id="pose-1", **common)
    other_receptor = _tensor(RECEPTOR)
    other_receptor[1, 0] = other_receptor[1, 0] + 0.1
    second_identity = dict(common["successor_context_identity"])
    second_identity["successor_receptor_coordinates_sha256"] = canonical_coordinate_sha256(
        other_receptor
    )
    second = SuccessorPoseScoringInput(
        source_pose_id="pose-2",
        **{
            **common,
            "successor_receptor_coordinates": other_receptor,
            "successor_receptor_sha256": canonical_coordinate_sha256(other_receptor),
            "successor_context_identity": second_identity,
        },
    )

    assert first.payload()["successor_context_identity"] != second.payload()[
        "successor_context_identity"
    ]
    assert first.score_status == SCORE_STATUS_NOT_SCORED


def test_empty_pocket_selection_skip_keeps_the_original_and_records_the_reason() -> None:
    outcome = apply_joint_hydrogen_policy(
        (_pose(),),
        (SourcePoseScore("pose-1", coordinates_sha256(_tensor(LIGAND)), -7.0),),
        receptor_coordinates=_tensor(RECEPTOR),
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_contact_atom_indices=(0, 1, 2, 3),
        receptor_bonds=RECEPTOR_BONDS,
        config=_config(selection=PocketHydrogenSelectionSettings(contact_cutoff_angstrom=0.1)),
    )

    assert outcome.unchanged is True
    assert outcome.successors == ()
    assert outcome.stage_receipt is None
    assert outcome.skip_reason == "empty_pocket_selection"
    assert outcome.payload()["skip_reason"] == "empty_pocket_selection"


def test_empty_pocket_selection_error_refuses() -> None:
    with pytest.raises(JointHydrogenAdapterError, match="empty_selection='error'"):
        apply_joint_hydrogen_policy(
            (_pose(),),
            (SourcePoseScore("pose-1", coordinates_sha256(_tensor(LIGAND)), -7.0),),
            receptor_coordinates=_tensor(RECEPTOR),
            receptor_atomic_numbers=RECEPTOR_NUMBERS,
            receptor_contact_atom_indices=(0, 1, 2, 3),
            receptor_bonds=RECEPTOR_BONDS,
            config=_config(
                selection=PocketHydrogenSelectionSettings(
                    contact_cutoff_angstrom=0.1, empty_selection="error"
                )
            ),
        )


def _stage_receipt():
    return run_joint_relaxation_stage(
        (_pose(),),
        config=JointRelaxationConfig(max_steps=50),
        receptor_coordinates=_tensor(RECEPTOR),
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_contact_atom_indices=(0, 1, 2, 3),
        receptor_bonds=RECEPTOR_BONDS,
        receptor_mobile_hydrogen_indices=(1,),
        fail_on_pose_error=False,
    )


def test_refined_search_binding_uses_the_receipts_own_encoding() -> None:
    receipt = _stage_receipt()
    outcome = JointHydrogenRefinedSearchOutcome(
        energy_refined_result=object(),
        source_receipt_sha256="a" * 64,
        stage_receipt=receipt,
        joint_config=JointRelaxationConfig(),
        failed_search_pose_count=0,
    )
    result = receipt.poses[0].result
    legacy_digest = coordinate_sha256_for_contract(result.initial_coordinates, result.contract)

    bound = successors_from_refined_search(
        outcome,
        (SourcePoseScore("pose-1", legacy_digest, -7.0),),
        ligand_atomic_numbers=(6, 1),
        receptor_atomic_numbers=RECEPTOR_NUMBERS,
        receptor_bonds=RECEPTOR_BONDS,
    )
    assert len(bound.successors) == 1
    identity = bound.successors[0].payload()["successor_context_identity"]
    assert identity["stage_receipt_sha256"] == "sha256:" + receipt.payload_sha256()
    assert identity["successor_ligand_coordinates_sha256"] == (
        bound.successors[0].successor_coordinates_sha256
    )

    with pytest.raises(JointHydrogenAdapterError, match="bound to different coordinates"):
        successors_from_refined_search(
            outcome,
            (SourcePoseScore("pose-1", canonical_coordinate_sha256(result.initial_coordinates), -7.0),),
            ligand_atomic_numbers=(6, 1),
            receptor_atomic_numbers=RECEPTOR_NUMBERS,
            receptor_bonds=RECEPTOR_BONDS,
        )
