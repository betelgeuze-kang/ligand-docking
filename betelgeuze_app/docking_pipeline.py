"""Single-call end-to-end docking pipeline (research prototype).

Composes the ported P0 modules into one deterministic execution path:

1. parse and validate real receptor/ligand inputs with Engine v2 I/O,
2. derive an explicit or ligand-auto pocket,
3. sample rigid-body poses with ``p0_search``,
4. score them with the uncalibrated chemistry-aware Engine v2 ``scorer_v1``,
5. refine the top candidates with ``p0_refinement`` (rigid L-BFGS plus
   detected ligand torsions) using a smooth chemistry-aware objective,
6. rescore refined coordinates with ``scorer_v1``,
7. diagnose pose validity with ``p0_validity``,

and writes ``summary.json``, ``top_poses.json``, ``top_poses.pdb`` and a
minimal ``receipt.json``.  This module deliberately makes no scientific
validity claim: ``claim_safe`` is always ``False`` and the score is an
uncalibrated chemistry-aware pose-ordering score with unvalidated proxy partial
charges, not a calibrated binding free energy or affinity estimate.
"""

from __future__ import annotations

from hashlib import sha256
import json
import math
from pathlib import Path
import time
from typing import Any, Mapping, Sequence
from uuid import uuid4

import torch

from betelgeuze_engine_v2.docking.p0_refinement import (
    P0RefinementConfig,
    P0RigidTorsionModel,
    minimize_rigid_torsion,
)
from betelgeuze_engine_v2.docking.p0_search import (
    BoxRegion,
    ExclusionSphere,
    SearchRequest,
    SearchScene,
    SearchSpec,
    Strategy,
    quaternion_to_rotation_matrix,
    run_global_search,
)
from betelgeuze_engine_v2.docking.p0_validity import (
    DEFAULT_RADII_ANGSTROM,
    diagnose_pose,
)
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000
from betelgeuze_engine_v2.molecular import AllAtomSystem

from betelgeuze_app.docking_interactions import analyze_pose_interactions
from betelgeuze_app.docking_scoring import (
    SCORER_BACKEND_ID,
    SCORER_SCORE_UNITS,
    build_chemistry_objective,
    build_pocket_definition,
    build_scoring_session,
    prepare_scoring_systems,
    score_pose_coordinates,
)
from betelgeuze_app.docking_torsions import detect_ligand_rotors, rotors_to_dicts

SEARCH_BUDGET = 64
SEARCH_SEED = 7
POCKET_PADDING_ANGSTROM = 4.0
MIN_POCKET_HALF_EXTENT_ANGSTROM = 6.0
MAX_SEARCH_EXCLUSIONS = 256
REFINEMENT_MAX_ITERATIONS = 60
REFINEMENT_MAX_EVALUATIONS = 1200
REFINEMENT_GRADIENT_TOLERANCE = 1.0e-4
CLAIM_SAFE_REASON = (
    "research prototype: pose score is an uncalibrated chemistry-aware "
    "scorer_v1 ordering score with unvalidated deterministic proxy partial "
    "charges, not a calibrated or validated binding affinity; p0_validity is "
    "a diagnostic, not a PoseBusters or production gate; no scientific "
    "validity, calibrated free-energy, or affinity claim is made"
)
DEFAULT_RADIUS_ANGSTROM = 1.70


def _sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, torch.Tensor):
        return _jsonable(value.detach().cpu().tolist())
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite float in pipeline output")
        return value
    if isinstance(value, (bool, int, str)) or value is None:
        return value
    return str(value)


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(_jsonable(payload), indent=2, sort_keys=True, allow_nan=False)
        + "\n",
        encoding="utf-8",
    )


def _load_structure(path: Path, kind: str) -> AllAtomSystem:
    if not path.is_file():
        raise FileNotFoundError(f"{kind} file not found: {path}")
    suffix = path.suffix.lower()
    text = path.read_text(encoding="utf-8")
    if suffix == ".pdb":
        system = parse_pdb(text, source_id=str(path))
    elif suffix in {".sdf", ".mol"}:
        system = parse_sdf_v2000(text, source_id=str(path))
    else:
        raise ValueError(
            f"unsupported {kind} extension {suffix!r}; expected .pdb, .sdf or .mol"
        )
    if system.model_count != 1:
        raise ValueError(
            f"{kind} must contain exactly one model, got {system.model_count}"
        )
    if system.atom_count == 0:
        raise ValueError(f"{kind} contains no atoms")
    coordinates = system.coordinates[0]
    if not bool(torch.isfinite(coordinates).all().item()):
        raise ValueError(f"{kind} contains non-finite coordinates")
    return system


def _radii(elements: Sequence[str]) -> torch.Tensor:
    return torch.tensor(
        [
            float(DEFAULT_RADII_ANGSTROM.get(str(element).upper(), DEFAULT_RADIUS_ANGSTROM))
            for element in elements
        ],
        dtype=torch.float64,
    )


def _parse_pocket(
    pocket: Mapping[str, Any] | str | Path | None,
    ligand_coordinates: torch.Tensor,
    ligand_elements: Sequence[str],
) -> dict[str, Any]:
    if pocket is None:
        heavy = [
            index
            for index, element in enumerate(ligand_elements)
            if str(element).upper() != "H"
        ]
        selected = heavy or list(range(len(ligand_elements)))
        heavy_coordinates = ligand_coordinates[selected]
        center = heavy_coordinates.mean(dim=0)
        half_extent = (heavy_coordinates - center).abs().max(dim=0).values
        half_extent = torch.clamp(
            half_extent + POCKET_PADDING_ANGSTROM,
            min=MIN_POCKET_HALF_EXTENT_ANGSTROM,
        )
        return {
            "source": "auto_ligand_heavy_atom_centroid",
            "center": center.tolist(),
            "size": (2.0 * half_extent).tolist(),
            "box_low": (center - half_extent).tolist(),
            "box_high": (center + half_extent).tolist(),
        }
    if isinstance(pocket, (str, Path)):
        pocket = _load_pocket_file(pocket)
    if not isinstance(pocket, Mapping):
        raise ValueError(
            "pocket must be None, a mapping with center and size, or a JSON file path"
        )
    if "center" not in pocket or "size" not in pocket:
        raise ValueError("explicit pocket requires 'center' and 'size'")
    center = pocket["center"]
    size = pocket["size"]
    if not isinstance(center, (list, tuple)) or not isinstance(size, (list, tuple)):
        raise ValueError("pocket center and size must each contain 3 numbers")
    if len(center) != 3 or len(size) != 3:
        raise ValueError("pocket center and size must each contain 3 numbers")
    try:
        center_values = [float(value) for value in center]
        size_values = [float(value) for value in size]
    except (TypeError, ValueError) as exc:
        raise ValueError("pocket center and size must contain numbers") from exc
    if not all(math.isfinite(value) for value in center_values + size_values):
        raise ValueError("pocket center and size must be finite")
    if any(value <= 0.0 for value in size_values):
        raise ValueError("pocket size must be strictly positive on every axis")
    half = [0.5 * value for value in size_values]
    return {
        "source": "explicit",
        "center": center_values,
        "size": size_values,
        "box_low": [center_values[i] - half[i] for i in range(3)],
        "box_high": [center_values[i] + half[i] for i in range(3)],
    }


def _load_pocket_file(pocket: str | Path) -> Mapping[str, Any]:
    if isinstance(pocket, str):
        path = Path(pocket)
        if not path.is_file():
            stripped = pocket.strip()
            if stripped.startswith("{"):
                try:
                    decoded = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"invalid inline pocket JSON: {exc}") from exc
                if not isinstance(decoded, Mapping):
                    raise ValueError(
                        "pocket JSON must decode to an object with 'center' and 'size'"
                    )
                return decoded
            raise ValueError(f"pocket JSON file not found: {pocket}")
    else:
        path = pocket
        if not path.is_file():
            raise ValueError(f"pocket JSON file not found: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"unable to read pocket JSON file {path}: {exc}") from exc
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid pocket JSON in {path}: {exc}") from exc
    if not isinstance(decoded, Mapping):
        raise ValueError(f"pocket JSON in {path} must decode to an object")
    return decoded


def _search_exclusions(
    receptor_coordinates: torch.Tensor,
    receptor_radii: torch.Tensor,
    pocket: Mapping[str, Any],
) -> tuple[ExclusionSphere, ...]:
    center = torch.tensor(pocket["center"], dtype=torch.float64)
    half = 0.5 * torch.tensor(pocket["size"], dtype=torch.float64)
    margin = 4.0
    low = center - half - margin
    high = center + half + margin
    mask = ((receptor_coordinates >= low) & (receptor_coordinates <= high)).all(dim=1)
    indices = torch.nonzero(mask, as_tuple=False).flatten().tolist()
    if len(indices) > MAX_SEARCH_EXCLUSIONS:
        distances = (
            (receptor_coordinates[indices] - center) ** 2
        ).sum(dim=1)
        order = torch.argsort(distances)[:MAX_SEARCH_EXCLUSIONS]
        indices = [indices[int(i)] for i in order.tolist()]
    return tuple(
        ExclusionSphere(
            name=f"receptor_atom_{index}",
            center=tuple(float(v) for v in receptor_coordinates[index].tolist()),
            radius=float(0.55 * receptor_radii[index].item()),
        )
        for index in indices
    )


def _validity_payload(diagnostic: Any) -> dict[str, Any]:
    payload = diagnostic.to_dict()
    keys = (
        "schema_id",
        "algorithm",
        "valid",
        "complete",
        "valid_within_evaluated_scope",
        "claim_safe",
        "clash_pair_count",
        "internal_clash_pair_count",
        "receptor_ligand_clash_pair_count",
        "ligand_ligand_contact_count",
        "receptor_ligand_contact_count",
        "min_atom_distance_angstrom",
        "receptor_ligand_min_distance_angstrom",
        "min_surface_gap_angstrom",
        "max_overlap_angstrom",
        "min_vdw_distance_ratio",
        "max_clash_severity",
        "minimum_distance_global",
        "blockers",
        "observability_limits",
    )
    result = {key: payload.get(key) for key in keys}
    result["valid"] = bool(diagnostic.valid)
    result["claim_safe"] = False
    return result


def _pdb_atom_line(
    record: str,
    serial: int,
    name: str,
    resname: str,
    chain: str,
    resseq: int,
    x: float,
    y: float,
    z: float,
    element: str,
) -> str:
    atom_name = str(name).strip()[:4]
    if len(atom_name) >= 4:
        name_field = atom_name[:4]
    else:
        name_field = f" {atom_name:<3}"
    return (
        f"{record:<6}{serial:>5} {name_field} {str(resname)[:3]:>3} {str(chain or 'A')[:1]}"
        f"{int(resseq):>4}    {x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{0.0:6.2f}"
        f"          {str(element).upper()[:2]:>2}"
    )


def _write_pose_pdb(
    path: Path,
    receptor: AllAtomSystem,
    ligand: AllAtomSystem,
    ranked_poses: Sequence[Mapping[str, Any]],
) -> None:
    receptor_atoms = receptor.atoms
    receptor_residues = receptor.residues
    chain_ids = {chain.index: chain.chain_id for chain in receptor.chains}
    ligand_resseq = max(
        (residue.sequence_number for residue in receptor_residues), default=0
    ) + 1
    lines: list[str] = ["REMARK top-ranked ligand poses in receptor frame"]
    for model_index, pose in enumerate(ranked_poses, start=1):
        rank = int(pose.get("rank", model_index))
        lines.append(f"MODEL     {model_index:>4}")
        lines.append(f"REMARK    RANK {rank} SCORE {pose['score']:.4f}")
        serial = 1
        for atom in receptor_atoms:
            residue = receptor_residues[atom.residue_index]
            x, y, z = (
                float(v) for v in receptor.coordinates[0, atom.index].tolist()
            )
            lines.append(
                _pdb_atom_line(
                    "ATOM",
                    serial,
                    atom.name,
                    residue.name,
                    chain_ids.get(residue.chain_index, "A"),
                    residue.sequence_number,
                    x,
                    y,
                    z,
                    atom.element,
                )
            )
            serial += 1
        lines.append("TER")
        for index, atom in enumerate(ligand.atoms):
            x, y, z = (float(v) for v in pose["coordinates"][index])
            lines.append(
                _pdb_atom_line(
                    "HETATM",
                    serial,
                    atom.name,
                    "LIG",
                    "L",
                    ligand_resseq,
                    x,
                    y,
                    z,
                    atom.element,
                )
            )
            serial += 1
        lines.extend(["TER", "ENDMDL"])
    lines.append("END")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _failed_result(
    out_dir: Path,
    run_id: str,
    started: float,
    inputs_sha256: Mapping[str, str | None],
    error: str,
) -> dict[str, Any]:
    elapsed = time.perf_counter() - started
    summary = {
        "run_id": run_id,
        "status": "failed",
        "claim_safe": False,
        "claim_safe_reason": CLAIM_SAFE_REASON,
        "error": error,
        "elapsed_sec": elapsed,
        "ranking": [],
        "counts": {},
        "outputs": {"summary": "summary.json"},
    }
    outputs: dict[str, str] = {}
    try:
        _write_json(out_dir / "summary.json", summary)
        outputs["summary"] = "summary.json"
    except Exception as exc:  # pragma: no cover - filesystem failure path
        error = f"{error}; summary write failed: {type(exc).__name__}: {exc}"
    receipt = {
        "run_id": run_id,
        "status": "failed",
        "inputs_sha256": dict(inputs_sha256),
        "outputs": outputs,
        "elapsed_sec": time.perf_counter() - started,
        "error": error,
    }
    try:
        _write_json(out_dir / "receipt.json", receipt)
    except Exception as exc:  # pragma: no cover - filesystem failure path
        return {
            **summary,
            "status": "failed",
            "error": f"{error}; receipt write failed: {type(exc).__name__}: {exc}",
            "receipt_path": None,
        }
    return {
        **summary,
        "status": "failed",
        "error": error,
        "summary_path": str(out_dir / "summary.json"),
        "receipt_path": str(out_dir / "receipt.json"),
    }


def run_docking_pipeline(
    receptor_path: str | Path,
    ligand_path: str | Path,
    out_dir: str | Path,
    pocket: Mapping[str, Any] | str | Path | None = None,
    top_k: int = 5,
    refine: bool = True,
) -> dict[str, Any]:
    """Run the full docking pipeline on real inputs and write artifacts.

    ``pocket`` is either ``None`` (box auto-derived from the ligand's heavy-atom
    centroid and extent; a redocking/pose-refinement scenario, not blind pocket
    prediction), a mapping ``{"center": [x, y, z], "size": [sx, sy, sz]}`` in
    Angstrom, or a path to a UTF-8 JSON file containing such a mapping.  Errors
    are reported as ``status="failed"`` with a receipt rather than raised.
    """

    started = time.perf_counter()
    run_id = f"dock-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{uuid4().hex[:8]}"
    out_path = Path(out_dir)
    receptor_file = Path(receptor_path)
    ligand_file = Path(ligand_path)
    inputs_sha256: dict[str, str | None] = {"receptor": None, "ligand": None}
    try:
        out_path.mkdir(parents=True, exist_ok=True)
        for name, file_path in (("receptor", receptor_file), ("ligand", ligand_file)):
            if file_path.is_file():
                inputs_sha256[name] = _sha256_file(file_path)
        if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1:
            raise ValueError("top_k must be a positive integer")
        if not isinstance(refine, bool):
            raise ValueError("refine must be a bool")

        timings: dict[str, float] = {}
        phase = time.perf_counter()
        receptor = _load_structure(receptor_file, "receptor")
        ligand = _load_structure(ligand_file, "ligand")
        rotors = detect_ligand_rotors(ligand)
        receptor, ligand, charge_metadata = prepare_scoring_systems(receptor, ligand)
        receptor_coordinates = receptor.coordinates[0].to(torch.float64)
        ligand_coordinates = ligand.coordinates[0].to(torch.float64)
        ligand_elements = [atom.element for atom in ligand.atoms]
        receptor_elements = [atom.element for atom in receptor.atoms]
        receptor_radii = _radii(receptor_elements)
        bond_pairs = tuple((bond.atom_i, bond.atom_j) for bond in ligand.bonds)
        timings["prepare"] = time.perf_counter() - phase

        phase = time.perf_counter()
        pocket_definition = _parse_pocket(pocket, ligand_coordinates, ligand_elements)
        timings["pocket"] = time.perf_counter() - phase

        phase = time.perf_counter()
        pocket_authenticated = build_pocket_definition(
            pocket_definition,
            source=str(pocket_definition.get("source", "")),
        )
        scoring_session = build_scoring_session(
            receptor,
            ligand,
            pocket_authenticated,
            charge_metadata=charge_metadata,
        )
        objective = (
            build_chemistry_objective(scoring_session) if refine else None
        )
        timings["scoring_setup"] = time.perf_counter() - phase

        phase = time.perf_counter()
        scene = SearchScene(
            regions=(
                BoxRegion(
                    "pocket",
                    tuple(pocket_definition["box_low"]),
                    tuple(pocket_definition["box_high"]),
                ),
            ),
            exclusions=_search_exclusions(
                receptor_coordinates, receptor_radii, pocket_definition
            ),
        )
        search_result = run_global_search(
            SearchRequest(
                SearchSpec(
                    budget=SEARCH_BUDGET,
                    seed=SEARCH_SEED,
                    scene=scene,
                ),
                Strategy.LOW_DISCREPANCY,
            )
        )
        timings["search"] = time.perf_counter() - phase
        if search_result.successful_count == 0:
            raise RuntimeError(
                "p0_search produced no feasible proposal: "
                f"{dict(search_result.failure_code_counts)}"
            )

        phase = time.perf_counter()
        ligand_center = ligand_coordinates.mean(dim=0)
        centered_ligand = ligand_coordinates - ligand_center
        scored: list[dict[str, Any]] = []
        scoring_failures: list[dict[str, Any]] = []
        for candidate in search_result.candidates:
            if candidate.position is None or candidate.quaternion is None:
                continue
            rotation = torch.tensor(
                quaternion_to_rotation_matrix(candidate.quaternion),
                dtype=torch.float64,
            )
            position = torch.tensor(candidate.position, dtype=torch.float64)
            coordinates = centered_ligand @ rotation.T + position
            try:
                score_terms = score_pose_coordinates(
                    scoring_session,
                    coordinates,
                    proposal_index=int(candidate.proposal_index),
                    seed=SEARCH_SEED,
                    rotation=rotation,
                    translation=position,
                )
            except Exception as exc:  # candidate-local scorer failure
                scoring_failures.append(
                    {
                        "candidate_id": candidate.candidate_id,
                        "proposal_index": int(candidate.proposal_index),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
                continue
            scored.append(
                {
                    "candidate": candidate,
                    "coordinates": coordinates,
                    "rotation": rotation,
                    "translation": position,
                    "score_terms": score_terms,
                    "total_score": float(score_terms["total_score"]),
                }
            )
        if not scored:
            detail = (
                f"; first failure: {scoring_failures[0]['error']}"
                if scoring_failures
                else ""
            )
            raise RuntimeError(
                "no pose candidate could be scored by scorer_v1" + detail
            )
        scored.sort(
            key=lambda item: (item["total_score"], item["candidate"].candidate_id)
        )
        selected = scored[:top_k]

        refinement_config = P0RefinementConfig(
            max_iterations=REFINEMENT_MAX_ITERATIONS,
            max_evaluations=REFINEMENT_MAX_EVALUATIONS,
            gradient_tolerance=REFINEMENT_GRADIENT_TOLERANCE,
        )
        evaluated: list[dict[str, Any]] = []
        for order, item in enumerate(selected, start=1):
            candidate = item["candidate"]
            coordinates = item["coordinates"].clone()
            rotation = item["rotation"]
            translation = item["translation"]
            initial_score = float(item["total_score"])
            score = initial_score
            score_terms = dict(item["score_terms"])
            refinement_info: dict[str, Any] | None = None
            refined = False
            if refine:
                try:
                    assert objective is not None
                    model = P0RigidTorsionModel(
                        base_coordinates=coordinates,
                        rotors=rotors,
                        rotation_pivot=coordinates.mean(dim=0),
                    )
                    result = minimize_rigid_torsion(model, objective, refinement_config)
                    refined_coordinates = result.coordinates.detach().to(torch.float64)
                    if not bool(torch.isfinite(refined_coordinates).all().item()):
                        raise ValueError("refinement produced non-finite coordinates")
                    final_terms = score_pose_coordinates(
                        scoring_session,
                        refined_coordinates,
                        proposal_index=int(candidate.proposal_index),
                        seed=SEARCH_SEED,
                        rotation=rotation,
                        translation=translation,
                    )
                    coordinates = refined_coordinates
                    score_terms = final_terms
                    score = float(final_terms["total_score"])
                    refined = True
                    refinement_info = {
                        "status": result.status,
                        "termination_reason": result.termination_reason,
                        "converged": result.converged,
                        "initial_objective": result.initial_objective,
                        "final_objective": result.final_objective,
                        "accepted_iterations": result.accepted_iterations,
                        "objective_evaluation_count": result.objective_evaluation_count,
                        "rollback_applied": result.rollback_applied,
                        "scientific_blockers": list(result.scientific_blockers),
                        "rotor_count": len(rotors),
                    }
                except Exception as exc:  # candidate-local failure keeps search pose
                    refinement_info = {
                        "status": "failed",
                        "error": f"{type(exc).__name__}: {exc}",
                        "rotor_count": len(rotors),
                    }
            diagnostic = diagnose_pose(
                coordinates,
                ligand_elements,
                receptor_coordinates,
                receptor_elements,
                bond_pairs=bond_pairs,
                algorithm="sparse",
            )
            interactions = analyze_pose_interactions(
                receptor,
                ligand,
                coordinates.detach().to(dtype=torch.float64, device="cpu"),
            )
            evaluated.append(
                {
                    "candidate_id": candidate.candidate_id,
                    "proposal_index": candidate.proposal_index,
                    "search_rank": order,
                    "search_score": initial_score,
                    "score": float(score),
                    "score_terms": score_terms,
                    "rotor_count": len(rotors),
                    "refined": refined,
                    "refinement": refinement_info,
                    "position": [float(v) for v in candidate.position],
                    "quaternion": [float(v) for v in candidate.quaternion],
                    "coordinates": coordinates.tolist(),
                    "validity": _validity_payload(diagnostic),
                    "interactions": interactions,
                }
            )
        timings["evaluate"] = time.perf_counter() - phase

        evaluated.sort(key=lambda item: (item["score"], item["candidate_id"]))
        ranking: list[dict[str, Any]] = []
        for rank, item in enumerate(evaluated, start=1):
            entry = {key: value for key, value in item.items() if key != "coordinates"}
            entry["rank"] = rank
            entry["score_units"] = SCORER_SCORE_UNITS
            ranking.append(entry)

        phase = time.perf_counter()
        pose_payload = {
            "run_id": run_id,
            "claim_safe": False,
            "claim_safe_reason": CLAIM_SAFE_REASON,
            "coordinate_unit": "angstrom",
            "score_units": SCORER_SCORE_UNITS,
            "rotor_count": len(rotors),
            "ligand_atoms": [
                {
                    "index": atom.index,
                    "name": atom.name,
                    "element": atom.element,
                }
                for atom in ligand.atoms
            ],
            "pose_count": len(evaluated),
            "poses": [
                {
                    "rank": index + 1,
                    "candidate_id": item["candidate_id"],
                    "score": item["score"],
                    "score_terms": item["score_terms"],
                    "rotor_count": item["rotor_count"],
                    "refined": item["refined"],
                    "coordinates": item["coordinates"],
                    "validity": item["validity"],
                }
                for index, item in enumerate(evaluated)
            ],
        }
        summary = {
            "run_id": run_id,
            "status": "ok",
            "claim_safe": False,
            "claim_safe_reason": CLAIM_SAFE_REASON,
            "receptor_path": str(receptor_file.resolve()),
            "ligand_path": str(ligand_file.resolve()),
            "inputs_sha256": inputs_sha256,
            "pocket": pocket_definition,
            "top_k": top_k,
            "refine": refine,
            "score_units": SCORER_SCORE_UNITS,
            "rotor_count": len(rotors),
            "rotors_detected": rotors_to_dicts(rotors),
            "backend": {
                "search": f"p0_search.{Strategy.LOW_DISCREPANCY.value}",
                "scoring": SCORER_BACKEND_ID,
                "refinement": "p0_refinement.rigid_lbfgs" if refine else None,
                "validity": "p0_validity.sparse",
                "io": "betelgeuze_engine_v2.io",
            },
            "scoring": {
                "backend": SCORER_BACKEND_ID,
                "score_units": SCORER_SCORE_UNITS,
                "scorer_id": scoring_session.scorer.scorer_id,
                "scorer_version": scoring_session.scorer.scorer_version,
                "validated_for_docking_ranking": False,
                "claim_safe": False,
                "charge_assignment": charge_metadata,
                "candidate_failure_count": len(scoring_failures),
                "candidate_failures": scoring_failures,
            },
            "search": {
                "budget": SEARCH_BUDGET,
                "seed": SEARCH_SEED,
                "strategy": Strategy.LOW_DISCREPANCY.value,
                "successful_count": search_result.successful_count,
                "failure_count": search_result.failure_count,
                "exclusion_count": len(scene.exclusions),
                "scene_fingerprint_sha256": search_result.scene_fingerprint_sha256,
            },
            "ranking": ranking,
            "counts": {
                "receptor_atoms": receptor.atom_count,
                "ligand_atoms": ligand.atom_count,
                "ligand_bonds": len(ligand.bonds),
                "rotor_count": len(rotors),
                "scored_candidates": len(scored),
                "scoring_failures": len(scoring_failures),
                "ranked_candidates": len(ranking),
                "refined_candidates": sum(1 for p in ranking if p["refined"]),
                "valid_poses": sum(
                    1 for p in ranking if p["validity"].get("valid")
                ),
            },
            "timings_sec": timings,
            "elapsed_sec": time.perf_counter() - started,
            "outputs": {
                "summary": "summary.json",
                "top_poses_json": "top_poses.json",
                "top_poses_pdb": "top_poses.pdb",
            },
        }
        _write_json(out_path / "top_poses.json", pose_payload)
        _write_pose_pdb(out_path / "top_poses.pdb", receptor, ligand, evaluated)
        timings["write"] = time.perf_counter() - phase
        _write_json(out_path / "summary.json", summary)
        receipt = {
            "run_id": run_id,
            "status": "ok",
            "inputs_sha256": inputs_sha256,
            "outputs": dict(summary["outputs"]),
            "elapsed_sec": time.perf_counter() - started,
            "error": None,
        }
        _write_json(out_path / "receipt.json", receipt)
        return {
            **summary,
            "summary_path": str(out_path / "summary.json"),
            "top_poses_json_path": str(out_path / "top_poses.json"),
            "top_poses_pdb_path": str(out_path / "top_poses.pdb"),
            "receipt_path": str(out_path / "receipt.json"),
            "receipt": receipt,
        }
    except Exception as exc:
        return _failed_result(
            out_path,
            run_id,
            started,
            inputs_sha256,
            f"{type(exc).__name__}: {exc}",
        )
