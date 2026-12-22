"""Bridge between the docking pipeline and Engine v2 ``scorer_v1``.

This module keeps scientific claims honest:

* partial charges are deterministic pure-Python *proxy* charges (element and
  standard-residue aware) assigned only so ``scorer_v1`` can consume complete
  explicit finite charges; they are not calibrated force-field charges;
* ``ChemistryPoseScorerV1`` is an uncalibrated pose-ordering score, not an
  affinity or free-energy estimate;
* the differentiable objective below is only used to drive ``p0_refinement``;
  final ranking always uses the real ``ChemistryPoseScorerV1.score_terms``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import torch

from betelgeuze_engine_v2.docking.authority import (
    AuthenticatedDockingProblem,
    DockingScope,
    PocketDefinition,
)
from betelgeuze_engine_v2.docking.contact_validity import (
    ElementAwarePoseValidityContext,
    build_element_aware_authenticated_known_pocket_docking_problem,
)
from betelgeuze_engine_v2.docking.p0_refinement import P0ObjectiveSample
from betelgeuze_engine_v2.docking.proposals import (
    DockingProposal,
    bind_docking_proposal_state,
)
from betelgeuze_engine_v2.docking.scorer_v1 import (
    SCORER_V1_ID,
    SCORER_V1_VERSION,
    ChemistryPoseScorerV1,
    ScorerV1Config,
    ScorerV1Context,
    ScorerV1Terms,
)
from betelgeuze_engine_v2.molecular import AllAtomSystem

SCORER_BACKEND_ID = "betelgeuze_engine_v2.docking.scorer_v1"
SCORER_SCORE_UNITS = f"{SCORER_V1_ID}/{SCORER_V1_VERSION}"
CHARGE_METHOD_ID = (
    "betelgeuze.app.docking_scoring.unvalidated_element_residue_proxy/1.0.0"
)
POCKET_METHOD_ID = "pipeline_pocket_center_and_size"
POCKET_METHOD_VERSION = "1.0.0"
POCKET_COORDINATE_FRAME_ID = "receptor_cartesian_angstrom"
MIN_POCKET_RADIUS_ANGSTROM = 3.0
MAX_POCKET_RADIUS_ANGSTROM = 100.0
MAX_SCORER_PAIR_CUTOFF_ANGSTROM = 8.0

_CORE_TERM_NAMES = (
    "typed_vdw",
    "electrostatics",
    "directional_hbond",
    "hydrophobic_contact",
    "desolvation_proxy",
    "torsion_energy",
    "ligand_strain",
    "weak_pocket_prior",
)
_SCORE_TERM_ALIASES = {
    "vdw": "typed_vdw",
    "steric_vdw": "typed_vdw",
    "polar_electrostatic": "electrostatics",
    "hbond": "directional_hbond",
    "hydrophobic": "hydrophobic_contact",
    "internal_clash": "ligand_strain",
}
_ELEMENT_BASELINE_CHARGE = {
    "C": 0.0,
    "N": -0.10,
    "O": -0.20,
    "S": -0.04,
    "P": 0.10,
    "F": -0.05,
    "Cl": -0.05,
    "Br": -0.05,
    "I": -0.05,
}
_H_POLAR_ELEMENTS = frozenset({"N", "O", "S", "F"})
_RESIDUE_CHARGE_RULES = {
    "ASP": (("OD1", "OD2"), -1),
    "GLU": (("OE1", "OE2"), -1),
    "LYS": (("NZ",), 1),
    "ARG": (("NH1", "NH2"), 1),
    "HIP": (("ND1", "NE2"), 1),
    "HSP": (("ND1", "NE2"), 1),
}
_EPSILON_BY_ELEMENT = {
    "H": 0.02,
    "C": 0.12,
    "N": 0.17,
    "O": 0.20,
    "F": 0.06,
    "P": 0.20,
    "S": 0.25,
    "Cl": 0.15,
    "Br": 0.18,
    "I": 0.22,
    "Na": 0.03,
    "Mg": 0.06,
    "Ca": 0.08,
    "Co": 0.15,
    "Zn": 0.12,
    "Fe": 0.15,
}
_POLAR_ELEMENTS = frozenset({"N", "O", "S"})


@dataclass(frozen=True, slots=True)
class DockingScoringSession:
    """Prepared scorer, authenticated problem, and charged molecular systems."""

    authority: AuthenticatedDockingProblem
    receptor_system: AllAtomSystem
    ligand_system: AllAtomSystem
    scorer: ChemistryPoseScorerV1
    context: ScorerV1Context
    pocket: PocketDefinition
    charge_metadata: Mapping[str, Any] = field(default_factory=dict)


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_json(value: object) -> str:
    encoded = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("ascii")
    return _sha256_bytes(encoded)


@lru_cache(maxsize=1)
def _module_source_sha256() -> str:
    return _sha256_bytes(Path(__file__).resolve().read_bytes())


@lru_cache(maxsize=1)
def _scorer_source_sha256() -> str:
    import betelgeuze_engine_v2.docking.scorer_v1 as scorer_module

    return _sha256_bytes(Path(scorer_module.__file__).resolve().read_bytes())


def _adjacency(system: AllAtomSystem) -> tuple[tuple[int, ...], ...]:
    rows: list[set[int]] = [set() for _ in range(system.atom_count)]
    for bond in system.bonds:
        first, second = int(bond.atom_i), int(bond.atom_j)
        if not (0 <= first < system.atom_count and 0 <= second < system.atom_count):
            raise ValueError("system bond references an unknown atom")
        rows[first].add(second)
        rows[second].add(first)
    return tuple(tuple(sorted(row)) for row in rows)


def assign_partial_charges(
    system: AllAtomSystem,
    *,
    role: str = "receptor",
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Return a cloned system with complete deterministic proxy charges.

    The input system is never mutated.  Proxy charges combine small element
    baselines, standard receptor residue formal-charge rules, and a uniform
    residual correction so that ``sum(partial_charge_e)`` equals the sum of
    formal charges to near machine precision.  These are explicitly
    unvalidated proxy charges, not a force field.
    """

    if not isinstance(system, AllAtomSystem):
        raise TypeError("system must be an AllAtomSystem")
    normalized_role = str(role).strip().lower()
    if normalized_role not in {"receptor", "ligand"}:
        raise ValueError("role must be 'receptor' or 'ligand'")
    if system.atom_count < 1:
        raise ValueError("system must contain at least one atom")
    adjacency = _adjacency(system)
    formal_charges = [int(atom.formal_charge) for atom in system.atoms]
    raw_charges: list[float] = []
    for index, atom in enumerate(system.atoms):
        element = atom.element
        if element == "H":
            base = 0.0
            if any(
                system.atoms[neighbour].element in _H_POLAR_ELEMENTS
                for neighbour in adjacency[index]
            ):
                base = 0.10
        else:
            base = float(_ELEMENT_BASELINE_CHARGE.get(element, 0.0))
        raw_charges.append(base + float(atom.formal_charge))

    residue_rule_count = 0
    if normalized_role == "receptor":
        for residue in system.residues:
            rule = _RESIDUE_CHARGE_RULES.get(str(residue.name).upper())
            if rule is None:
                continue
            atom_names, total_charge = rule
            indices = [
                index
                for index in residue.atom_indices
                if system.atoms[index].name.upper() in atom_names
            ]
            if not indices:
                continue
            residue_rule_count += 1
            for index in indices:
                raw_charges[index] = float(total_charge) / len(indices)
                formal_charges[index] = 0
            formal_charges[indices[0]] = int(total_charge)

    target = float(sum(formal_charges))
    residual = target - math.fsum(raw_charges)
    delta = residual / len(raw_charges)
    charges = [value + delta for value in raw_charges]
    rounding = target - math.fsum(charges)
    correction_index = max(
        range(len(charges)),
        key=lambda index: (abs(charges[index]), -index),
    )
    charges[correction_index] += rounding
    if any(not math.isfinite(value) for value in charges):
        raise ValueError("proxy partial charge assignment produced non-finite values")
    observed_sum = math.fsum(charges)
    if not math.isclose(observed_sum, target, rel_tol=0.0, abs_tol=1.0e-8):
        raise ValueError("proxy partial charges do not conserve formal charge")
    assignment_sha256 = _sha256_json(
        {
            "method_id": CHARGE_METHOD_ID,
            "role": normalized_role,
            "formal_charges": formal_charges,
            "partial_charge_binary64_hex": [value.hex() for value in charges],
        }
    )
    atoms = tuple(
        replace(
            atom,
            formal_charge=int(formal_charge),
            partial_charge_e=float(charge),
            metadata={
                **dict(atom.metadata),
                "partial_charge_method_id": CHARGE_METHOD_ID,
                "partial_charge_assignment_sha256": assignment_sha256,
                "partial_charge_scientifically_validated": False,
            },
        )
        for atom, charge, formal_charge in zip(
            system.atoms, charges, formal_charges, strict=True
        )
    )
    provenance_metadata = {
        **dict(system.provenance.metadata),
        "partial_charge_method_id": CHARGE_METHOD_ID,
        "partial_charge_assignment_sha256": assignment_sha256,
        "partial_charge_scientifically_validated": False,
    }
    updated = replace(
        system,
        atoms=atoms,
        provenance=replace(
            system.provenance,
            operations=(*system.provenance.operations, CHARGE_METHOD_ID),
            transformation_chain_verified=False,
            chemistry_validated=False,
            scientifically_validated=False,
            product_qualified=False,
            metadata=provenance_metadata,
        ),
        metadata={
            **dict(system.metadata),
            "partial_charge_method_id": CHARGE_METHOD_ID,
            "partial_charge_assignment_sha256": assignment_sha256,
            "partial_charge_scientifically_validated": False,
        },
    )
    info = {
        "method_id": CHARGE_METHOD_ID,
        "role": normalized_role,
        "atom_count": system.atom_count,
        "residue_rule_count": residue_rule_count,
        "formal_charge_total": int(sum(formal_charges)),
        "partial_charge_sum": float(observed_sum),
        "partial_charge_assignment_sha256": assignment_sha256,
        "scientifically_validated": False,
        "claim_safe": False,
        "description": (
            "unvalidated deterministic element/residue-aware proxy partial "
            "charges; not calibrated force-field charges and not a scientific "
            "chemistry validation claim"
        ),
    }
    return updated, info


def prepare_scoring_systems(
    receptor: AllAtomSystem,
    ligand: AllAtomSystem,
) -> tuple[AllAtomSystem, AllAtomSystem, dict[str, Any]]:
    """Return cloned charged receptor/ligand systems plus method metadata."""

    charged_receptor, receptor_info = assign_partial_charges(
        receptor, role="receptor"
    )
    charged_ligand, ligand_info = assign_partial_charges(ligand, role="ligand")
    metadata = {
        "method_id": CHARGE_METHOD_ID,
        "receptor": receptor_info,
        "ligand": ligand_info,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    return charged_receptor, charged_ligand, metadata


def build_pocket_definition(
    pocket: Mapping[str, Any],
    *,
    source: str = "",
) -> PocketDefinition:
    """Build an authenticated ``PocketDefinition`` from a pipeline pocket."""

    if not isinstance(pocket, Mapping):
        raise ValueError("pocket must be a mapping with center and size")
    if "center" not in pocket or "size" not in pocket:
        raise ValueError("explicit pocket requires 'center' and 'size'")
    center_values = [float(value) for value in pocket["center"]]
    size_values = [float(value) for value in pocket["size"]]
    if len(center_values) != 3 or len(size_values) != 3:
        raise ValueError("pocket center and size must each contain 3 numbers")
    if not all(math.isfinite(value) for value in center_values + size_values):
        raise ValueError("pocket center and size must be finite")
    if any(value <= 0.0 for value in size_values):
        raise ValueError("pocket size must be strictly positive on every axis")
    half_diagonal = 0.5 * math.sqrt(sum(value * value for value in size_values))
    radius = min(
        MAX_POCKET_RADIUS_ANGSTROM,
        max(MIN_POCKET_RADIUS_ANGSTROM, half_diagonal),
    )
    source_artifact_sha256 = _sha256_json(
        {
            "center": center_values,
            "size": size_values,
            "source": str(source or pocket.get("source", "")),
            "pipeline_pocket_method": f"{POCKET_METHOD_ID}/{POCKET_METHOD_VERSION}",
        }
    )
    return PocketDefinition(
        scope=DockingScope.KNOWN_POCKET,
        method_id=POCKET_METHOD_ID,
        method_version=POCKET_METHOD_VERSION,
        coordinate_frame_id=POCKET_COORDINATE_FRAME_ID,
        center=torch.tensor(center_values, dtype=torch.float64),
        radius_angstrom=float(radius),
        source_artifact_sha256=source_artifact_sha256,
        implementation_source_sha256=_module_source_sha256(),
        metadata={
            "source": str(source or pocket.get("source", "")),
            "pipeline_box_size": size_values,
            "unvalidated_proxy": True,
            "scientifically_validated": False,
            "claim_safe": False,
        },
    )


def build_scoring_session(
    receptor_system: AllAtomSystem,
    ligand_system: AllAtomSystem,
    pocket_definition: PocketDefinition,
    *,
    config: ScorerV1Config | None = None,
    charge_metadata: Mapping[str, Any] | None = None,
) -> DockingScoringSession:
    """Build the authenticated problem and chemistry scorer for charged systems."""

    if not isinstance(pocket_definition, PocketDefinition):
        raise TypeError("pocket_definition must be PocketDefinition")
    selected_config = ScorerV1Config() if config is None else config
    if not isinstance(selected_config, ScorerV1Config):
        raise TypeError("config must be ScorerV1Config")
    authority = build_element_aware_authenticated_known_pocket_docking_problem(
        receptor_system,
        ligand_system,
        pocket_definition,
        receptor_margin_angstrom=4.0,
    )
    scorer = ChemistryPoseScorerV1(
        authority,
        receptor_system,
        ligand_system,
        implementation_source_sha256=_scorer_source_sha256(),
        config=selected_config,
        backend="python_reference",
    )
    return DockingScoringSession(
        authority=authority,
        receptor_system=receptor_system,
        ligand_system=ligand_system,
        scorer=scorer,
        context=scorer.context,
        pocket=pocket_definition,
        charge_metadata=dict(charge_metadata or {}),
    )


def build_docking_proposal(
    session: DockingScoringSession,
    coordinates: torch.Tensor,
    *,
    proposal_index: int = 0,
    seed: int = 0,
    rotation: torch.Tensor | None = None,
    translation: torch.Tensor | None = None,
) -> DockingProposal:
    """Bind pose coordinates into a complete authenticated proposal state."""

    if not isinstance(session, DockingScoringSession):
        raise TypeError("session must be DockingScoringSession")
    if not isinstance(coordinates, torch.Tensor):
        raise TypeError("coordinates must be a torch.Tensor")
    atom_count = session.ligand_system.atom_count
    coords = (
        coordinates.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    if tuple(coords.shape) != (atom_count, 3):
        raise ValueError(
            f"coordinates must have shape ({atom_count},3), got {tuple(coords.shape)}"
        )
    if not bool(torch.isfinite(coords).all().item()):
        raise ValueError("coordinates must be finite")
    if rotation is None:
        rotation_tensor = torch.eye(3, dtype=torch.float64, device="cpu")
    else:
        rotation_tensor = (
            torch.as_tensor(rotation, dtype=torch.float64, device="cpu")
            .detach()
            .clone()
            .contiguous()
        )
    if tuple(rotation_tensor.shape) != (3, 3):
        raise ValueError("rotation must have shape (3,3)")
    if not bool(torch.isfinite(rotation_tensor).all().item()):
        raise ValueError("rotation must be finite")
    if translation is None:
        translation_tensor = torch.zeros(3, dtype=torch.float64, device="cpu")
    else:
        translation_tensor = (
            torch.as_tensor(translation, dtype=torch.float64, device="cpu")
            .detach()
            .clone()
            .contiguous()
        )
    if tuple(translation_tensor.shape) != (3,):
        raise ValueError("translation must have shape (3,)")
    if not bool(torch.isfinite(translation_tensor).all().item()):
        raise ValueError("translation must be finite")
    torsion_angles = torch.zeros(atom_count, dtype=torch.float64, device="cpu")
    return bind_docking_proposal_state(
        coordinates=coords,
        torsion_angles=torsion_angles,
        rotation=rotation_tensor,
        translation=translation_tensor,
        proposal_index=int(proposal_index),
        seed=int(seed),
        problem_fingerprint_sha256=session.authority.problem.fingerprint_sha256,
        search_space_fingerprint_sha256=(
            session.authority.search_space.fingerprint_sha256
        ),
    )


def scorer_terms_to_dict(terms: ScorerV1Terms) -> dict[str, Any]:
    """Convert ``ScorerV1Terms`` into a clean JSON-ready term decomposition."""

    if not isinstance(terms, ScorerV1Terms):
        raise TypeError("terms must be ScorerV1Terms")
    core = {name: float(getattr(terms, name)) for name in _CORE_TERM_NAMES}
    total = float(terms.total_score)
    for name, value in (*core.items(), ("total_score", total)):
        if not math.isfinite(value):
            raise ValueError(f"score term {name!r} is not finite")
    if not math.isclose(
        total,
        math.fsum(core.values()),
        rel_tol=0.0,
        abs_tol=1.0e-8,
    ):
        raise ValueError("scorer total_score does not match its term decomposition")
    result: dict[str, Any] = dict(core)
    result["total_score"] = total
    for alias, target in _SCORE_TERM_ALIASES.items():
        result[alias] = core[target]
    for name in (
        "hbond_count",
        "hydrophobic_contact_count",
        "buried_polar_count",
        "receptor_candidate_pair_count",
        "ligand_pair_count",
    ):
        value = int(getattr(terms, name))
        if value < 0:
            raise ValueError(f"score count {name!r} must be non-negative")
        result[name] = value
    return result


def score_pose_terms(
    session: DockingScoringSession,
    coordinates: torch.Tensor,
    *,
    proposal_index: int = 0,
    seed: int = 0,
    rotation: torch.Tensor | None = None,
    translation: torch.Tensor | None = None,
) -> ScorerV1Terms:
    """Score one pose with the real ``ChemistryPoseScorerV1.score_terms``."""

    proposal = build_docking_proposal(
        session,
        coordinates,
        proposal_index=proposal_index,
        seed=seed,
        rotation=rotation,
        translation=translation,
    )
    return session.scorer.score_terms(proposal)


def score_pose_coordinates(
    session: DockingScoringSession,
    coordinates: torch.Tensor,
    *,
    proposal_index: int = 0,
    seed: int = 0,
    rotation: torch.Tensor | None = None,
    translation: torch.Tensor | None = None,
) -> dict[str, Any]:
    """Score one pose and return the clean score-term decomposition dict."""

    terms = score_pose_terms(
        session,
        coordinates,
        proposal_index=proposal_index,
        seed=seed,
        rotation=rotation,
        translation=translation,
    )
    return scorer_terms_to_dict(terms)


def _epsilon_from_atom_type(atom_type: str) -> float:
    element, geometry, charge_class = str(atom_type).split(":")
    base = float(_EPSILON_BY_ELEMENT.get(element, 0.12))
    geometry_scale = 1.05 if geometry == "aromatic" else 1.0
    charge_scale = 0.9 if charge_class != "neutral" else 1.0
    return base * geometry_scale * charge_scale


def _feature_tensor(
    rows: Sequence[Sequence[int]],
    *,
    width: int,
) -> tuple[torch.Tensor, ...]:
    if not rows:
        return tuple(
            torch.empty((0,), dtype=torch.long)
            for _ in range(width)
        )
    columns = tuple(
        torch.tensor([int(row[column]) for row in rows], dtype=torch.long)
        for column in range(width)
    )
    return columns


def build_chemistry_objective(
    session: DockingScoringSession,
) -> Callable[[torch.Tensor], P0ObjectiveSample]:
    """Return a vectorized differentiable refinement objective for a session.

    The returned callable accepts ligand coordinates ``(N,3)`` and returns a
    ``P0ObjectiveSample`` carrying the smooth chemistry-aware objective value
    and its Cartesian gradient.  It reflects the scorer-v1 feature context
    (typed LJ/steric, screened electrostatics, directional hydrogen bonds,
    hydrophobic and polar contacts, ligand internal nonbonded strain, and a
    weak pocket prior), but is only a refinement guide; final ranking uses
    ``ChemistryPoseScorerV1.score_terms``.
    """

    if not isinstance(session, DockingScoringSession):
        raise TypeError("session must be DockingScoringSession")
    validity = session.authority.validity_context
    if not isinstance(validity, ElementAwarePoseValidityContext):
        raise TypeError("scoring session requires element-aware validity context")
    context = session.context
    config = session.scorer.config
    receptor_coordinates = (
        validity.receptor_coordinates.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    receptor_count = int(receptor_coordinates.shape[0])
    ligand_count = session.ligand_system.atom_count
    if len(context.receptor_atom_types) != receptor_count:
        raise ValueError("scorer receptor context dimensions do not match validity")
    if len(context.ligand_atom_types) != ligand_count:
        raise ValueError("scorer ligand context dimensions do not match ligand")
    ligand_elements = tuple(str(value).upper() for value in validity.ligand_elements)
    receptor_elements = tuple(
        str(value).upper() for value in validity.receptor_elements
    )
    policy = validity.contact_policy
    ligand_radii = torch.tensor(
        [float(policy.radius(element)) for element in validity.ligand_elements],
        dtype=torch.float64,
    )
    receptor_radii = torch.tensor(
        [float(policy.radius(element)) for element in validity.receptor_elements],
        dtype=torch.float64,
    )
    ligand_eps = torch.tensor(
        [_epsilon_from_atom_type(value) for value in context.ligand_atom_types],
        dtype=torch.float64,
    )
    receptor_eps = torch.tensor(
        [_epsilon_from_atom_type(value) for value in context.receptor_atom_types],
        dtype=torch.float64,
    )
    ligand_charges = torch.tensor(
        [float(value) for value in context.ligand_partial_charges_e],
        dtype=torch.float64,
    )
    receptor_charges = torch.tensor(
        [float(value) for value in context.receptor_partial_charges_e],
        dtype=torch.float64,
    )
    sigma = ligand_radii[:, None] + receptor_radii[None, :]
    eps_mix = torch.sqrt(ligand_eps[:, None] * receptor_eps[None, :])

    ligand_hydrophobic = torch.zeros(ligand_count, dtype=torch.float64)
    if context.ligand_hydrophobic:
        ligand_hydrophobic[list(context.ligand_hydrophobic)] = 1.0
    receptor_hydrophobic = torch.zeros(receptor_count, dtype=torch.float64)
    if context.receptor_hydrophobic:
        receptor_hydrophobic[list(context.receptor_hydrophobic)] = 1.0
    hydrophobic_mask = ligand_hydrophobic[:, None] * receptor_hydrophobic[None, :]

    ligand_polar = torch.tensor(
        [1.0 if element in _POLAR_ELEMENTS else 0.0 for element in ligand_elements],
        dtype=torch.float64,
    )
    receptor_polar = torch.tensor(
        [
            1.0 if element in _POLAR_ELEMENTS else 0.0
            for element in receptor_elements
        ],
        dtype=torch.float64,
    )
    polar_mask = ligand_polar[:, None] * receptor_polar[None, :]

    ligand_donor_heavy, ligand_donor_hydrogen = _feature_tensor(
        context.ligand_donors, width=2
    )
    receptor_donor_heavy, receptor_donor_hydrogen = _feature_tensor(
        context.receptor_donors, width=2
    )
    receptor_acceptors = torch.tensor(
        [int(value) for value in context.receptor_acceptors], dtype=torch.long
    )
    ligand_acceptors = torch.tensor(
        [int(value) for value in context.ligand_acceptors], dtype=torch.long
    )

    excluded_pairs = {
        tuple(sorted((int(first), int(second))))
        for first, second in validity.excluded_nonbonded_pairs
    }
    nonbonded_mask = torch.zeros((ligand_count, ligand_count), dtype=torch.float64)
    for first in range(ligand_count):
        for second in range(first + 1, ligand_count):
            if (first, second) not in excluded_pairs:
                nonbonded_mask[first, second] = 1.0
    ligand_sigma = ligand_radii[:, None] + ligand_radii[None, :]
    ligand_eps_mix = torch.sqrt(ligand_eps[:, None] * ligand_eps[None, :])

    cutoff = float(config.pair_cutoff_angstrom)
    hbond_max = float(config.hbond_distance_max_angstrom)
    dielectric = float(config.electrostatic_dielectric)
    pocket_center = (
        session.authority.pocket.center.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    pocket_radius = float(session.authority.pocket.radius_angstrom)

    def smooth_window(distance: torch.Tensor) -> torch.Tensor:
        # Keep the scorer's short-range behaviour untouched and only taper
        # smoothly in the outer part of the scorer pair cutoff.
        outer_start = 0.6 * cutoff
        scaled = torch.clamp(
            (distance - outer_start) / (cutoff - outer_start), 0.0, 1.0
        )
        return 0.5 * (1.0 + torch.cos(math.pi * scaled))

    def directional_hbond_rewards(
        coordinates: torch.Tensor,
        donor_heavy: torch.Tensor,
        donor_hydrogen: torch.Tensor,
        acceptors: torch.Tensor,
        receptor_side: bool,
    ) -> torch.Tensor:
        if (
            donor_heavy.numel() == 0
            or donor_hydrogen.numel() == 0
            or acceptors.numel() == 0
        ):
            return torch.zeros((), dtype=torch.float64)
        if receptor_side:
            hydrogen = receptor_coordinates[donor_hydrogen]
            donor = receptor_coordinates[donor_heavy]
            acceptor = coordinates[acceptors]
        else:
            hydrogen = coordinates[donor_hydrogen]
            donor = coordinates[donor_heavy]
            acceptor = receptor_coordinates[acceptors]
        vector = acceptor[None, :, :] - hydrogen[:, None, :]
        distance = torch.sqrt((vector * vector).sum(dim=-1) + 1.0e-12)
        first = donor - hydrogen
        first_norm = torch.sqrt((first * first).sum(dim=-1) + 1.0e-12)
        denominator = first_norm[:, None] * distance + 1.0e-12
        cosine = (vector * first[:, None, :]).sum(dim=-1) / denominator
        angular = torch.clamp((-cosine - 0.5) / 0.5, min=0.0, max=1.0)
        radial = torch.clamp(1.0 - distance / hbond_max, min=0.0, max=1.0)
        return (angular * radial).sum()

    def objective(coordinates: torch.Tensor) -> P0ObjectiveSample:
        if not isinstance(coordinates, torch.Tensor):
            raise TypeError("objective coordinates must be a torch.Tensor")
        if tuple(coordinates.shape) != (ligand_count, 3):
            raise ValueError(
                f"objective coordinates must have shape ({ligand_count},3)"
            )
        working = (
            coordinates.detach()
            .to(dtype=torch.float64, device="cpu")
            .requires_grad_(True)
        )
        delta = working[:, None, :] - receptor_coordinates[None, :, :]
        distance_squared = (delta * delta).sum(dim=-1)
        distance = torch.sqrt(distance_squared + 1.0e-12)
        window = smooth_window(distance)
        ratio = torch.clamp(sigma / distance, max=2.0)
        ratio6 = ratio**6
        lj = eps_mix * (ratio6 * ratio6 - 2.0 * ratio6)
        penetration = torch.clamp(0.80 * sigma - distance, min=0.0)
        vdw_term = float(config.typed_vdw_weight) * (
            lj * window + 20.0 * penetration * penetration
        ).sum()

        electrostatic_distance = torch.sqrt(distance_squared + 0.25)
        electrostatic_raw = (
            ligand_charges[:, None] * receptor_charges[None, :]
        ) / (dielectric * electrostatic_distance)
        electrostatic_term = float(config.electrostatics_weight) * (
            electrostatic_raw * window
        ).sum()

        hydrophobic_contact = torch.clamp(
            1.0 - distance / (1.25 * sigma), min=0.0, max=1.0
        )
        hydrophobic_term = -float(config.hydrophobic_contact_weight) * (
            hydrophobic_mask * hydrophobic_contact * window
        ).sum()

        polar_contact = torch.clamp(
            1.0 - distance / (1.35 * sigma), min=0.0, max=1.0
        )
        polar_term = -0.25 * float(config.directional_hbond_weight) * (
            polar_mask * polar_contact * window
        ).sum()

        hbond_reward = directional_hbond_rewards(
            working,
            ligand_donor_heavy,
            ligand_donor_hydrogen,
            receptor_acceptors,
            receptor_side=False,
        ) + directional_hbond_rewards(
            working,
            receptor_donor_heavy,
            receptor_donor_hydrogen,
            ligand_acceptors,
            receptor_side=True,
        )
        hbond_term = -float(config.directional_hbond_weight) * hbond_reward

        ligand_delta = working[:, None, :] - working[None, :, :]
        ligand_distance_squared = (ligand_delta * ligand_delta).sum(dim=-1)
        ligand_distance = torch.sqrt(ligand_distance_squared + 1.0e-12)
        ligand_ratio = torch.clamp(ligand_sigma / ligand_distance, max=2.0)
        ligand_ratio6 = ligand_ratio**6
        ligand_lj = ligand_eps_mix * (
            ligand_ratio6 * ligand_ratio6 - 2.0 * ligand_ratio6
        )
        ligand_penetration = torch.clamp(
            0.80 * ligand_sigma - ligand_distance, min=0.0
        )
        ligand_strain_term = float(config.ligand_strain_weight) * (
            ligand_lj * nonbonded_mask
            + 20.0 * ligand_penetration * ligand_penetration * nonbonded_mask
        ).sum()

        centroid = working.mean(dim=0)
        centroid_distance = torch.sqrt(
            ((centroid - pocket_center) ** 2).sum() + 1.0e-12
        )
        pocket_term = float(config.weak_pocket_prior_weight) * (
            centroid_distance / pocket_radius
        ) ** 2

        energy = (
            vdw_term
            + electrostatic_term
            + hydrophobic_term
            + polar_term
            + hbond_term
            + ligand_strain_term
            + pocket_term
        )
        if not bool(torch.isfinite(energy).detach().all().item()):
            raise ValueError("chemistry refinement objective is not finite")
        (gradient,) = torch.autograd.grad(energy, working)
        if not bool(torch.isfinite(gradient).detach().all().item()):
            raise ValueError("chemistry refinement gradient is not finite")
        return P0ObjectiveSample(
            value=float(energy.detach().item()),
            gradient=gradient.detach().to(dtype=torch.float64, device="cpu"),
        )

    return objective


__all__ = [
    "CHARGE_METHOD_ID",
    "DockingScoringSession",
    "SCORER_BACKEND_ID",
    "SCORER_SCORE_UNITS",
    "assign_partial_charges",
    "build_chemistry_objective",
    "build_docking_proposal",
    "build_pocket_definition",
    "build_scoring_session",
    "prepare_scoring_systems",
    "score_pose_coordinates",
    "score_pose_terms",
    "scorer_terms_to_dict",
]
