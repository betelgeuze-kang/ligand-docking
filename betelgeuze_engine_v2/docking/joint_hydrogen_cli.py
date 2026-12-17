"""R6-5: opt-in command line surface for the R6 hydrogen policies.

The production default is unchanged: ``hydrogen_geometry_policy=legacy`` and
``joint_hydrogen_policy=disabled``.  A researcher opts in explicitly:

    python -m betelgeuze_engine_v2.docking.joint_hydrogen_cli \
        --input spec.json \
        --hydrogen-geometry-policy reject_invalid \
        --policy joint_hydrogen

The command only reads coordinates and writes a JSON report; it never scores a molecule,
never runs a docking search, and never touches the production profile.

Report sections per candidate: original pose (coordinates, score, candidate id), relaxed
pose and displacement, selected pocket hydrogens, geometry guard verdict, the successor
(always ``NOT_SCORED``), and provenance digests.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

import torch

from betelgeuze_engine_v2.docking.coordinate_digest import canonical_coordinate_sha256
from betelgeuze_engine_v2.docking.hydrogen_geometry import (
    preflight_hydrogen_geometry,
)
from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import JointRelaxationConfig
from betelgeuze_engine_v2.docking.joint_relaxation_stage import StagePose
from betelgeuze_engine_v2.docking.pipeline_joint_hydrogen import (
    POLICY_DISABLED,
    POLICY_JOINT_HYDROGEN,
    SCORE_STATUS_NOT_SCORED,
    JointHydrogenAdapterConfig,
    JointHydrogenAdapterError,
    PocketHydrogenSelectionSettings,
    SourcePoseScore,
    apply_joint_hydrogen_policy,
)

__all__ = ["CLI_CONTRACT", "HYDROGEN_GEOMETRY_POLICIES", "build_parser", "main"]

CLI_CONTRACT = "joint-hydrogen-cli/1.0.0"
HYDROGEN_GEOMETRY_POLICIES: tuple[str, ...] = ("legacy", "reject_invalid")


class CliError(ValueError):
    """Raised for a malformed request; the CLI turns it into exit code 2."""


def _sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _tensor(rows: Any, *, label: str) -> torch.Tensor:
    try:
        return torch.tensor(rows, dtype=torch.float64)
    except (TypeError, ValueError, RuntimeError) as exc:
        raise CliError(f"{label} must be a list of [x, y, z] rows") from exc


def _poses_and_scores(
    spec: dict[str, Any],
) -> tuple[tuple[StagePose, ...], tuple[SourcePoseScore, ...]]:
    ligand = spec.get("ligand")
    if not isinstance(ligand, dict):
        raise CliError("spec.ligand must be an object")
    numbers = ligand.get("atomic_numbers")
    if not isinstance(numbers, list):
        raise CliError("spec.ligand.atomic_numbers must be a list")
    bonds = ligand.get("bonds", [])
    poses_spec = ligand.get("poses")
    if not isinstance(poses_spec, list) or not poses_spec:
        raise CliError("spec.ligand.poses must be a non-empty list")
    poses: list[StagePose] = []
    scores: list[SourcePoseScore] = []
    seen: set[str] = set()
    for index, entry in enumerate(poses_spec):
        if not isinstance(entry, dict):
            raise CliError(f"spec.ligand.poses[{index}] must be an object")
        pose_id = entry.get("pose_id")
        if not isinstance(pose_id, str) or not pose_id:
            raise CliError(f"spec.ligand.poses[{index}].pose_id must be a non-empty string")
        if pose_id in seen:
            raise CliError(f"duplicate pose_id {pose_id!r}")
        seen.add(pose_id)
        coordinates = _tensor(entry.get("coordinates"), label=f"poses[{index}].coordinates")
        if coordinates.ndim != 2 or coordinates.shape[1] != 3 or coordinates.shape[0] != len(numbers):
            raise CliError(f"poses[{index}].coordinates must match {len(numbers)} atoms")
        poses.append(
            StagePose(
                pose_id=pose_id,
                coordinates=coordinates,
                atomic_numbers=tuple(int(number) for number in numbers),
                bonds=tuple(tuple(int(item) for item in bond) for bond in bonds),
            )
        )
        score = entry.get("score")
        if score is not None and not isinstance(score, (int, float)):
            raise CliError(f"poses[{index}].score must be a number or null")
        scores.append(
            SourcePoseScore(
                pose_id=pose_id,
                coordinates_sha256=canonical_coordinate_sha256(coordinates),
                score=None if score is None else float(score),
            )
        )
    return tuple(poses), tuple(scores)


def _receptor(spec: dict[str, Any]) -> dict[str, Any]:
    receptor = spec.get("receptor")
    if not isinstance(receptor, dict):
        raise CliError("spec.receptor must be an object for the joint policy")
    return receptor


def _candidate_report(
    spec: dict[str, Any],
    poses: Sequence[StagePose],
    scores: Sequence[SourcePoseScore],
    *,
    policy: str,
    geometry_policy: str,
    spec_path: Path,
) -> dict[str, Any]:
    if geometry_policy == "reject_invalid":
        reasons: list[str] = []
        for pose, score in zip(poses, scores, strict=True):
            reasons.extend(
                f"{pose.pose_id}: {reason}"
                for reason in preflight_hydrogen_geometry(
                    atomic_numbers=pose.atomic_numbers,
                    coordinates=pose.coordinates.tolist(),
                    bonds=pose.bonds,
                )
            )
        if reasons:
            raise CliError("hydrogen geometry refused: " + "; ".join(reasons))

    config = JointHydrogenAdapterConfig(
        policy=policy,
        relaxation=JointRelaxationConfig(max_steps=200),
        selection=PocketHydrogenSelectionSettings(
            mode="ligand_contact_cutoff", contact_cutoff_angstrom=4.0
        ),
    )
    if policy == POLICY_DISABLED:
        outcome = apply_joint_hydrogen_policy(
            poses,
            scores,
            receptor_coordinates=torch.zeros(0, 3, dtype=torch.float64),
            receptor_atomic_numbers=(),
            receptor_contact_atom_indices=(),
            receptor_bonds=(),
            config=config,
        )
    else:
        receptor = _receptor(spec)
        receptor_coordinates = _tensor(receptor.get("coordinates"), label="receptor.coordinates")
        numbers = receptor.get("atomic_numbers")
        if not isinstance(numbers, list) or len(numbers) != receptor_coordinates.shape[0]:
            raise CliError("receptor.atomic_numbers must match receptor.coordinates")
        outcome = apply_joint_hydrogen_policy(
            poses,
            scores,
            receptor_coordinates=receptor_coordinates,
            receptor_atomic_numbers=tuple(int(number) for number in numbers),
            receptor_contact_atom_indices=tuple(
                int(index) for index in receptor.get("contact_atom_indices", range(len(numbers)))
            ),
            receptor_bonds=tuple(
                tuple(int(item) for item in bond) for bond in receptor.get("bonds", ())
            ),
            receptor_system_indices=(
                tuple(int(index) for index in receptor["system_indices"])
                if "system_indices" in receptor
                else None
            ),
            config=config,
        )

    receipt = outcome.stage_receipt
    relaxed_by_id = {}
    if receipt is not None:
        relaxed_by_id = {entry.pose_id: entry for entry in receipt.poses}
    successor_by_id = {successor.source_pose_id: successor for successor in outcome.successors}
    candidates: list[dict[str, Any]] = []
    for pose, score in zip(poses, scores, strict=True):
        successor = successor_by_id.get(pose.pose_id)
        relaxed = relaxed_by_id.get(pose.pose_id)
        stage_failed = (
            receipt is not None and pose.pose_id in receipt.failed_pose_ids
        )
        guard_reasons = outcome.rejection_reasons.get(pose.pose_id, ())
        candidate = {
            "candidate_id": pose.pose_id,
            "original": {
                "coordinates": pose.coordinates.tolist(),
                "score": score.score,
                "score_status": score.score_status,
                "coordinates_sha256": score.coordinates_sha256,
            },
            "relaxed": None,
            "pocket_hydrogens": (
                None
                if outcome.selection is None
                else {
                    "selected_count": len(outcome.selection.context_indices),
                    "context_indices": list(outcome.selection.context_indices),
                    "system_indices": list(outcome.selection.system_indices or ()),
                    "selection_sha256": outcome.selection.selection_sha256,
                }
            ),
            "geometry_guard": {
                "passed": not guard_reasons and not stage_failed,
                "reasons": list(guard_reasons),
                "stage_failed": stage_failed,
            },
            "successor": None,
            "provenance": {
                "adapter_contract": outcome.contract,
                "relaxation_contract": None if receipt is None else receipt.contract,
                "stage_receipt_sha256": None
                if receipt is None
                else "sha256:" + receipt.payload_sha256(),
                "source_coordinates_sha256": score.coordinates_sha256,
                "input_file_sha256": _sha256_file(spec_path),
            },
        }
        if relaxed is not None:
            result = relaxed.result
            displacement = float(
                (result.coordinates - result.initial_coordinates).norm(dim=1).max()
            )
            candidate["relaxed"] = {
                "coordinates": result.coordinates.tolist(),
                "maximum_ligand_displacement_angstrom": displacement,
                "coordinates_sha256": result.final_coordinates_sha256,
                "termination_status": result.termination_status,
            }
        if successor is not None:
            candidate["successor"] = {
                "score_status": SCORE_STATUS_NOT_SCORED,
                "coordinates_sha256": successor.successor_coordinates_sha256,
                "receptor_coordinates_sha256": successor.successor_receptor_sha256,
                "inherited_score": successor.inherited_score,
                "context_identity": dict(sorted(successor.successor_context_identity.items())),
            }
        candidates.append(candidate)

    return {
        "contract": CLI_CONTRACT,
        "policy": policy,
        "hydrogen_geometry_policy": geometry_policy,
        "production_default": policy == POLICY_DISABLED and geometry_policy == "legacy",
        "skip_reason": outcome.skip_reason,
        "summary": {
            "candidate_count": len(candidates),
            "successor_count": len(outcome.successors),
            "geometry_guard_rejected_count": len(outcome.rejection_reasons),
            "stage_failed_count": 0 if receipt is None else len(receipt.failed_pose_ids),
        },
        "candidates": candidates,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="joint-hydrogen-cli",
        description="R6 opt-in hydrogen policies; defaults keep the legacy, disabled path.",
    )
    parser.add_argument("--input", required=True, type=Path, help="request JSON")
    parser.add_argument(
        "--policy",
        default=POLICY_DISABLED,
        choices=(POLICY_DISABLED, POLICY_JOINT_HYDROGEN),
        help="joint_hydrogen_policy (default: disabled)",
    )
    parser.add_argument(
        "--hydrogen-geometry-policy",
        default="legacy",
        choices=HYDROGEN_GEOMETRY_POLICIES,
        help="hydrogen_geometry_policy (default: legacy)",
    )
    parser.add_argument("--out", default="-", help="report path or '-' for stdout")
    return parser


def main(argv: Sequence[str] | None = None, *, stdout: TextIO | None = None) -> int:
    stdout = stdout or sys.stdout
    parser = build_parser()
    args = parser.parse_args(argv)
    spec_path: Path = args.input
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        if not isinstance(spec, dict):
            raise CliError("spec root must be an object")
        poses, scores = _poses_and_scores(spec)
        report = _candidate_report(
            spec,
            poses,
            scores,
            policy=args.policy,
            geometry_policy=args.hydrogen_geometry_policy,
            spec_path=spec_path,
        )
    except CliError as exc:
        payload = {"contract": CLI_CONTRACT, "ok": False, "error": str(exc)}
        if args.out == "-":
            stdout.write(json.dumps(payload, sort_keys=True) + "\n")
        else:
            Path(args.out).write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        return 2
    except (OSError, json.JSONDecodeError) as exc:
        payload = {"contract": CLI_CONTRACT, "ok": False, "error": f"cannot read request: {exc}"}
        stdout.write(json.dumps(payload, sort_keys=True) + "\n")
        return 2
    except JointHydrogenAdapterError as exc:
        payload = {"contract": CLI_CONTRACT, "ok": False, "error": str(exc)}
        if args.out == "-":
            stdout.write(json.dumps(payload, sort_keys=True) + "\n")
        else:
            Path(args.out).write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        return 2

    payload = {"ok": True, **report}
    text = json.dumps(payload, sort_keys=True)
    if args.out == "-":
        stdout.write(text + "\n")
    else:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through ``main`` in tests
    raise SystemExit(main())
