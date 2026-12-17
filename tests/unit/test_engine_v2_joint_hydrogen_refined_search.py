"""Tests for the opt-in joint relaxation composition over an energy-refined search."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking.joint_hydrogen_refined_search import (
    JOINT_HYDROGEN_REFINED_SEARCH_CONTRACT,
    JointHydrogenRefinedSearchError,
    refined_rows_to_stage_poses,
    relax_refined_poses_with_pocket_hydrogens,
)
from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import JointRelaxationConfig

C = 6
H = 1
_C_H = ([C, H], [(0, 1)])
_CLEAN = ((0.0, 0.0, 0.0), (1.09, 0.0, 0.0))
_STRETCHED = ((0.0, 0.0, 0.0), (1.05, 0.0, 0.0))


def _hex_rows(coordinates) -> tuple[tuple[str, str, str], ...]:
    return tuple(tuple(float(component).hex() for component in row) for row in coordinates)


def _row(
    candidate_id: str = "cand-1",
    *,
    status: str = "success",
    coordinates=_CLEAN,
) -> SimpleNamespace:
    return SimpleNamespace(
        candidate_id=candidate_id,
        search_status=status,
        attempt=SimpleNamespace(post_coordinates_binary64_hex=_hex_rows(coordinates)),
    )


def _result(rows, *, receipt: str = "a" * 64) -> SimpleNamespace:
    return SimpleNamespace(rows=tuple(rows), receipt_sha256=receipt)


def test_successful_rows_become_stage_poses_with_their_candidate_ids() -> None:
    poses, failed = refined_rows_to_stage_poses(
        _result([_row("cand-a"), _row("cand-b", coordinates=_STRETCHED)]),
        ligand_atomic_numbers=_C_H[0],
        ligand_bonds=_C_H[1],
    )

    assert [pose.pose_id for pose in poses] == ["cand-a", "cand-b"]
    assert failed == 0
    assert list(poses[0].coordinates[1]) == pytest.approx([1.09, 0.0, 0.0])
    assert list(poses[1].coordinates[1]) == pytest.approx([1.05, 0.0, 0.0])


def test_failed_search_rows_are_counted_not_silently_dropped() -> None:
    poses, failed = refined_rows_to_stage_poses(
        _result([_row("cand-a"), _row("cand-b", status="failure")]),
        ligand_atomic_numbers=_C_H[0],
        ligand_bonds=_C_H[1],
    )

    assert [pose.pose_id for pose in poses] == ["cand-a"]
    assert failed == 1


def test_result_without_a_successful_row_is_refused() -> None:
    with pytest.raises(JointHydrogenRefinedSearchError, match="no successful"):
        refined_rows_to_stage_poses(
            _result([_row("cand-b", status="failure")]),
            ligand_atomic_numbers=_C_H[0],
            ligand_bonds=_C_H[1],
        )


def test_unknown_search_status_is_refused() -> None:
    with pytest.raises(JointHydrogenRefinedSearchError, match="status is invalid"):
        refined_rows_to_stage_poses(
            _result([_row("cand-a", status="maybe")]),
            ligand_atomic_numbers=_C_H[0],
            ligand_bonds=_C_H[1],
        )


def test_coordinate_atom_count_mismatch_is_refused() -> None:
    with pytest.raises(JointHydrogenRefinedSearchError, match="atom count"):
        refined_rows_to_stage_poses(
            _result([_row("cand-a")]),
            ligand_atomic_numbers=[C, H, H],
            ligand_bonds=_C_H[1],
        )


def test_corrupt_hex_coordinates_are_refused() -> None:
    row = SimpleNamespace(
        candidate_id="cand-a",
        search_status="success",
        attempt=SimpleNamespace(
            post_coordinates_binary64_hex=(("0x0p+0", "0x0p+0", "0x0p+0"), ("nope", "x", "y"))
        ),
    )
    with pytest.raises(JointHydrogenRefinedSearchError, match="coordinates are invalid"):
        refined_rows_to_stage_poses(
            _result([row]),
            ligand_atomic_numbers=_C_H[0],
            ligand_bonds=_C_H[1],
        )


def test_outcome_declares_the_scope_upgrade_and_is_not_a_default_path() -> None:
    outcome = relax_refined_poses_with_pocket_hydrogens(
        _result([_row("cand-a"), _row("cand-b", coordinates=_STRETCHED)]),
        ligand_atomic_numbers=_C_H[0],
        ligand_bonds=_C_H[1],
    )

    assert outcome.contract == JOINT_HYDROGEN_REFINED_SEARCH_CONTRACT
    assert outcome.source_scope == "ligand_internal_coordinates_only"
    # The old constant claimed pocket hydrogens even when no receptor was supplied.
    # The scope now comes from the stage receipt, so a ligand-only call says so.
    assert outcome.successor_scope == "ligand_hydrogens_only"
    assert outcome.production_default is False
    assert outcome.source_receipt_sha256 == "a" * 64
    assert outcome.stage_receipt.accepted_pose_ids == ("cand-a", "cand-b")
    payload = outcome.payload()
    assert payload["production_default"] is False
    assert payload["joint_config"]["max_steps"] == JointRelaxationConfig().max_steps
    assert payload["joint_config"]["reject_on_receptor_contact_worsening"] is True
    assert len(outcome.payload_sha256()) == 64


def test_outcome_digest_is_deterministic_for_identical_input() -> None:
    first = relax_refined_poses_with_pocket_hydrogens(
        _result([_row("cand-a")]),
        ligand_atomic_numbers=_C_H[0],
        ligand_bonds=_C_H[1],
    )
    second = relax_refined_poses_with_pocket_hydrogens(
        _result([_row("cand-a")]),
        ligand_atomic_numbers=_C_H[0],
        ligand_bonds=_C_H[1],
    )

    assert first.payload_sha256() == second.payload_sha256()


def test_receptor_contact_worsening_rolls_the_pose_back_through_the_composition() -> None:
    outcome = relax_refined_poses_with_pocket_hydrogens(
        _result([_row("cand-clash", coordinates=_STRETCHED)]),
        ligand_atomic_numbers=_C_H[0],
        ligand_bonds=_C_H[1],
        receptor_coordinates=[(2.00, 0.0, 0.0)],
        receptor_atomic_numbers=[C],
        receptor_contact_atom_indices=[0],
        config=JointRelaxationConfig(position_restraint_kj_mol_angstrom2=0.0),
    )

    assert outcome.stage_receipt.rejected_pose_ids == ("cand-clash",)
    result = outcome.stage_receipt.poses[0].result
    assert list(result.coordinates[1]) == pytest.approx([1.05, 0.0, 0.0])


def test_result_without_a_receipt_digest_is_refused() -> None:
    result = SimpleNamespace(rows=(_row("cand-a"),))
    with pytest.raises(JointHydrogenRefinedSearchError, match="receipt digest"):
        relax_refined_poses_with_pocket_hydrogens(
            result,
            ligand_atomic_numbers=_C_H[0],
            ligand_bonds=_C_H[1],
        )
