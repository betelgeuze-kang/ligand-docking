"""R7-SF Wave 5: deterministic synthetic 1gpk shared target context.

Everything in this module is synthetic.  It never reads a CASF input, a real
PDB file, a receptor file, or a real molecule; it builds one immutable shared
context per target from an explicit in-memory fixture, plus four candidate
pose inputs that reference that exact context.  The module exists to prove the
common-context contract (receptor atom order, ligand topology/atom order,
charge/protonation policy, ligand reference, pocket subset, candidate proposal
fingerprints, unit and chemistry parity) without any real preparation.

Mixing two targets or two contexts raises :class:`Sf1ContextError` before any
proposal or scorer is touched.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .external_pose_adapter import (
    ANGSTROM,
    ORIGINAL_POSE,
    SUCCESSOR,
)
from .external_pose_adapter import ExternalPoseInput
from .external_real_scorer_entry import Sf1ContextError
from .external_scoring_batch import make_external_pose_input
from .external_scoring_context import (
    ExternalLigandTopology,
    ExternalReferenceBinding,
    ExternalScoringContext,
)

__all__ = [
    "SF1_SYNTHETIC_CONTEXT_CONTRACT",
    "SF1_SYNTHETIC_FIXTURE_CONTRACT",
    "KNOWN_ELEMENTS",
    "SYNTHETIC_SCORER_ID",
    "SYNTHETIC_SCORER_VERSION",
    "SYNTHETIC_SCORER_CONFIG_SHA256",
    "SyntheticReceptorAtom",
    "SyntheticLigandAtom",
    "Sf1SyntheticProposal",
    "Sf1SyntheticFixture",
    "Sf1SyntheticSharedContext",
    "Sf1SyntheticContextRegistry",
    "default_1gpk_fixture",
    "build_synthetic_shared_context",
    "bind_candidates",
    "assert_candidates_bound",
    "assert_same_synthetic_context",
]

SF1_SYNTHETIC_CONTEXT_CONTRACT = "r7-sf1-synthetic-shared-context/1.0.0"
SF1_SYNTHETIC_FIXTURE_CONTRACT = "r7-sf1-synthetic-1gpk-fixture/1.0.0"

KNOWN_ELEMENTS = frozenset(
    {"H", "C", "N", "O", "F", "P", "S", "Cl", "Br", "I", "Mg", "Zn", "Ca", "Fe"}
)

SYNTHETIC_SCORER_ID = "chemistry-pose-scorer-v1"
SYNTHETIC_SCORER_VERSION = "1.0.0"
SYNTHETIC_SCORER_CONFIG_SHA256 = hashlib.sha256(
    b"r7-sf1-synthetic-chemistry-pose-scorer-config/1.0.0"
).hexdigest()

_SHA256_CHARS = frozenset("0123456789abcdef")


def _canonical_json(payload: object) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def _digest(payload: object) -> str:
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in _SHA256_CHARS for ch in value)
    )


def _require_sha256(value: object, *, name: str) -> str:
    if not _is_sha256(value):
        raise Sf1ContextError("INPUT_INVALID", f"{name} must be a sha256 hex digest")
    return value


def _require_text(value: object, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Sf1ContextError("INPUT_INVALID", f"{name} must be a non-empty string")
    return value


def _require_coordinate(value: object, *, name: str) -> tuple[float, float, float]:
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise Sf1ContextError("INPUT_INVALID", f"{name} must be an xyz triple")
    out: list[float] = []
    for item in value:
        if (
            not isinstance(item, (int, float))
            or isinstance(item, bool)
            or not math.isfinite(float(item))
        ):
            raise Sf1ContextError(
                "INPUT_INVALID", f"{name} must contain finite numbers"
            )
        out.append(float(item))
    return (out[0], out[1], out[2])


# ---------------------------------------------------------------------------
# Fixture records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SyntheticReceptorAtom:
    """One receptor atom in the fixed target atom order."""

    atom_name: str
    residue_name: str
    residue_number: int
    chain_id: str
    element: str
    coordinates: tuple[float, float, float]

    def __post_init__(self) -> None:
        _require_text(self.atom_name, name="receptor atom_name")
        _require_text(self.residue_name, name="receptor residue_name")
        _require_text(self.chain_id, name="receptor chain_id")
        if (
            not isinstance(self.residue_number, int)
            or isinstance(self.residue_number, bool)
            or self.residue_number <= 0
        ):
            raise Sf1ContextError("INPUT_INVALID", "residue_number must be positive")
        if self.element not in KNOWN_ELEMENTS:
            raise Sf1ContextError(
                "INPUT_INVALID", f"receptor element {self.element!r} is not supported"
            )
        object.__setattr__(
            self,
            "coordinates",
            _require_coordinate(self.coordinates, name="receptor coordinates"),
        )

    def key(self) -> tuple[str, int, str]:
        return (self.chain_id, self.residue_number, self.atom_name)

    def payload(self) -> dict[str, Any]:
        return {
            "atom_name": self.atom_name,
            "residue_name": self.residue_name,
            "residue_number": self.residue_number,
            "chain_id": self.chain_id,
            "element": self.element,
            "coordinates": list(self.coordinates),
        }


@dataclass(frozen=True)
class SyntheticLigandAtom:
    """One ligand atom in the fixed topology/atom order."""

    atom_name: str
    element: str
    formal_charge: int
    partial_charge: float

    def __post_init__(self) -> None:
        _require_text(self.atom_name, name="ligand atom_name")
        if self.element not in KNOWN_ELEMENTS:
            raise Sf1ContextError(
                "INPUT_INVALID", f"ligand element {self.element!r} is not supported"
            )
        if not isinstance(self.formal_charge, int) or isinstance(
            self.formal_charge, bool
        ):
            raise Sf1ContextError("INPUT_INVALID", "formal_charge must be an integer")
        if (
            not isinstance(self.partial_charge, (int, float))
            or isinstance(self.partial_charge, bool)
            or not math.isfinite(float(self.partial_charge))
        ):
            raise Sf1ContextError(
                "INPUT_INVALID", "partial_charge must be a finite number"
            )
        object.__setattr__(self, "partial_charge", float(self.partial_charge))

    def payload(self) -> dict[str, Any]:
        return {
            "atom_name": self.atom_name,
            "element": self.element,
            "formal_charge": self.formal_charge,
            "partial_charge": self.partial_charge,
        }


@dataclass(frozen=True)
class Sf1SyntheticProposal:
    """One synthetic candidate proposal tied to the fixture (not yet a pose input)."""

    candidate_id: str
    source_kind: str
    source_receipt_sha256: str | None
    coordinates: tuple[tuple[float, float, float], ...]
    proposal_seed: str
    proposal_fingerprint_sha256: str | None = None
    contract: str = SF1_SYNTHETIC_FIXTURE_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != SF1_SYNTHETIC_FIXTURE_CONTRACT:
            raise Sf1ContextError("INPUT_INVALID", "proposal contract is unknown")
        _require_text(self.candidate_id, name="proposal candidate_id")
        _require_text(self.proposal_seed, name="proposal_seed")
        if self.source_kind not in {ORIGINAL_POSE, SUCCESSOR}:
            raise Sf1ContextError("INPUT_INVALID", "proposal source_kind is unknown")
        if self.source_kind == ORIGINAL_POSE and self.source_receipt_sha256 is not None:
            raise Sf1ContextError(
                "INPUT_INVALID", "original proposals must not carry a search receipt"
            )
        if self.source_kind == SUCCESSOR:
            _require_sha256(
                self.source_receipt_sha256, name="proposal source_receipt_sha256"
            )
        if not self.coordinates:
            raise Sf1ContextError("INPUT_INVALID", "proposal needs coordinates")
        coords = tuple(
            _require_coordinate(row, name="proposal coordinate")
            for row in self.coordinates
        )
        object.__setattr__(self, "coordinates", coords)
        if self.proposal_fingerprint_sha256 is not None:
            _require_sha256(
                self.proposal_fingerprint_sha256,
                name="proposal_fingerprint_sha256",
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "source_kind": self.source_kind,
            "source_receipt_sha256": self.source_receipt_sha256,
            "coordinates": [list(row) for row in self.coordinates],
            "proposal_seed": self.proposal_seed,
        }


@dataclass(frozen=True)
class Sf1SyntheticFixture:
    """The complete synthetic 1gpk fixture; deterministic and self-contained."""

    receptor_atoms: tuple[SyntheticReceptorAtom, ...]
    ligand_atoms: tuple[SyntheticLigandAtom, ...]
    ligand_bonds: tuple[tuple[int, int], ...]
    pocket_receptor_indices: tuple[int, ...]
    proposals: tuple[Sf1SyntheticProposal, ...]
    protonation_policy: str
    charge_model: str
    coordinate_frame_id: str
    net_formal_charge: int = 0
    target_name: str = "1gpk-synthetic"
    contract: str = SF1_SYNTHETIC_FIXTURE_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != SF1_SYNTHETIC_FIXTURE_CONTRACT:
            raise Sf1ContextError("INPUT_INVALID", "fixture contract is unknown")
        if not self.receptor_atoms:
            raise Sf1ContextError("INPUT_INVALID", "fixture needs receptor atoms")
        if not self.ligand_atoms:
            raise Sf1ContextError("INPUT_INVALID", "fixture needs ligand atoms")
        if not self.proposals:
            raise Sf1ContextError("INPUT_INVALID", "fixture needs proposals")
        for atom in self.receptor_atoms:
            if not isinstance(atom, SyntheticReceptorAtom):
                raise Sf1ContextError(
                    "INPUT_INVALID", "receptor_atoms must be SyntheticReceptorAtom"
                )
        keys = [atom.key() for atom in self.receptor_atoms]
        if len(set(keys)) != len(keys):
            raise Sf1ContextError(
                "INPUT_INVALID", "receptor atom order keys must be unique"
            )
        for atom in self.ligand_atoms:
            if not isinstance(atom, SyntheticLigandAtom):
                raise Sf1ContextError(
                    "INPUT_INVALID", "ligand_atoms must be SyntheticLigandAtom"
                )
        names = [atom.atom_name for atom in self.ligand_atoms]
        if len(set(names)) != len(names):
            raise Sf1ContextError("INPUT_INVALID", "ligand atom names must be unique")
        count = len(self.ligand_atoms)
        seen_bonds: set[tuple[int, int]] = set()
        normalized_bonds: list[tuple[int, int]] = []
        for bond in self.ligand_bonds:
            if (
                not isinstance(bond, (tuple, list))
                or len(bond) != 2
                or not all(isinstance(i, int) and not isinstance(i, bool) for i in bond)
            ):
                raise Sf1ContextError("INPUT_INVALID", "bond must be two atom indices")
            left, right = bond
            if (
                left < 0
                or right < 0
                or left >= count
                or right >= count
                or left == right
            ):
                raise Sf1ContextError("INPUT_INVALID", "bond index is out of range")
            key = (min(left, right), max(left, right))
            if key in seen_bonds:
                raise Sf1ContextError("INPUT_INVALID", "bond is duplicated")
            seen_bonds.add(key)
            normalized_bonds.append(key)
        object.__setattr__(self, "ligand_bonds", tuple(normalized_bonds))
        indices = tuple(self.pocket_receptor_indices)
        if not indices:
            raise Sf1ContextError("INPUT_INVALID", "pocket subset is empty")
        for index in indices:
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or index < 0
                or index >= len(self.receptor_atoms)
            ):
                raise Sf1ContextError(
                    "INPUT_INVALID", "pocket receptor index is out of range"
                )
        if len(set(indices)) != len(indices):
            raise Sf1ContextError("INPUT_INVALID", "pocket indices must be unique")
        if list(indices) != sorted(indices):
            raise Sf1ContextError(
                "INPUT_INVALID", "pocket indices must be in receptor atom order"
            )
        object.__setattr__(self, "pocket_receptor_indices", indices)
        formal_sum = sum(atom.formal_charge for atom in self.ligand_atoms)
        if not isinstance(self.net_formal_charge, int) or isinstance(
            self.net_formal_charge, bool
        ):
            raise Sf1ContextError("INPUT_INVALID", "net_formal_charge must be an integer")
        if formal_sum != self.net_formal_charge:
            raise Sf1ContextError(
                "INPUT_INVALID",
                "ligand formal charges do not sum to the declared net charge",
            )
        partial_sum = sum(atom.partial_charge for atom in self.ligand_atoms)
        if abs(partial_sum - float(self.net_formal_charge)) > 1e-6:
            raise Sf1ContextError(
                "INPUT_INVALID",
                "ligand partial charges do not match the declared net charge",
            )
        _require_text(self.protonation_policy, name="protonation_policy")
        _require_text(self.charge_model, name="charge_model")
        _require_text(self.coordinate_frame_id, name="coordinate_frame_id")
        _require_text(self.target_name, name="target_name")
        for proposal in self.proposals:
            if not isinstance(proposal, Sf1SyntheticProposal):
                raise Sf1ContextError(
                    "INPUT_INVALID", "proposals must be Sf1SyntheticProposal"
                )
            if len(proposal.coordinates) != count:
                raise Sf1ContextError(
                    "INPUT_INVALID",
                    "proposal coordinate count does not match the ligand atom order",
                )
        candidate_ids = [proposal.candidate_id for proposal in self.proposals]
        if len(set(candidate_ids)) != len(candidate_ids):
            raise Sf1ContextError("INPUT_INVALID", "proposal candidate ids must be unique")
        coordinate_keys = [
            tuple(proposal.coordinates) for proposal in self.proposals
        ]
        if len(set(coordinate_keys)) != len(coordinate_keys):
            raise Sf1ContextError(
                "DUPLICATE_POSE", "two proposals carry the same synthetic pose"
            )

    # -- chemistry / unit parity -------------------------------------------

    def elements(self) -> tuple[str, ...]:
        return tuple(atom.element for atom in self.ligand_atoms)

    def formal_charges(self) -> tuple[int, ...]:
        return tuple(atom.formal_charge for atom in self.ligand_atoms)

    def partial_charges(self) -> tuple[float, ...]:
        return tuple(atom.partial_charge for atom in self.ligand_atoms)

    def receptor_payload(self) -> tuple[dict[str, Any], ...]:
        return tuple(atom.payload() for atom in self.receptor_atoms)

    def ligand_payload(self) -> tuple[dict[str, Any], ...]:
        return tuple(atom.payload() for atom in self.ligand_atoms)

    def pocket_payload(self) -> tuple[dict[str, Any], ...]:
        return tuple(
            {
                "index": index,
                "atom": self.receptor_atoms[index].payload(),
            }
            for index in self.pocket_receptor_indices
        )

    def parity_checks(self) -> dict[str, bool]:
        ligand_count = len(self.ligand_atoms)
        checks = {
            "receptor_atom_order_unique": len(
                {atom.key() for atom in self.receptor_atoms}
            )
            == len(self.receptor_atoms),
            "ligand_atom_order_unique": len(
                {atom.atom_name for atom in self.ligand_atoms}
            )
            == ligand_count,
            "ligand_topology_matches_atom_order": all(
                0 <= left < ligand_count and 0 <= right < ligand_count
                for left, right in self.ligand_bonds
            ),
            "formal_charge_policy_matches": sum(self.formal_charges())
            == self.net_formal_charge,
            "partial_charge_policy_matches": abs(
                sum(self.partial_charges()) - float(self.net_formal_charge)
            )
            <= 1e-6,
            "elements_are_supported": all(
                atom.element in KNOWN_ELEMENTS for atom in self.ligand_atoms
            )
            and all(atom.element in KNOWN_ELEMENTS for atom in self.receptor_atoms),
            "pocket_subset_in_receptor_order": list(self.pocket_receptor_indices)
            == sorted(self.pocket_receptor_indices),
            "candidate_count_is_four": len(self.proposals) == 4,
            "candidate_ids_unique": len(
                {proposal.candidate_id for proposal in self.proposals}
            )
            == len(self.proposals),
            "proposal_atom_counts_match": all(
                len(proposal.coordinates) == ligand_count
                for proposal in self.proposals
            ),
            "proposal_poses_unique": len(
                {tuple(proposal.coordinates) for proposal in self.proposals}
            )
            == len(self.proposals),
            "units_are_angstrom": ANGSTROM == "angstrom",
        }
        return checks

    def assert_parity(self) -> dict[str, bool]:
        checks = self.parity_checks()
        failed = sorted(name for name, ok in checks.items() if not ok)
        if failed:
            raise Sf1ContextError(
                "PARITY_FAILED",
                "synthetic chemistry/unit parity failed: " + ", ".join(failed),
            )
        return checks

    def parity_digest(self) -> str:
        return _digest(self.parity_checks())

    def ligand_topology(self) -> ExternalLigandTopology:
        elements = self.elements()
        topology_payload = {
            "elements": list(elements),
            "atom_names": [atom.atom_name for atom in self.ligand_atoms],
            "bonds": [list(bond) for bond in self.ligand_bonds],
            "formal_charges": list(self.formal_charges()),
        }
        return ExternalLigandTopology(
            elements=elements,
            bonds=self.ligand_bonds,
            formal_charges=self.formal_charges(),
            system_sha256=_digest(topology_payload),
        )

    def receptor_system_sha256(self) -> str:
        return _digest(
            {
                "target_name": self.target_name,
                "receptor_atoms": list(self.receptor_payload()),
            }
        )

    def ligand_partial_charges_sha256(self) -> str:
        return _digest(
            {
                "atom_names": [atom.atom_name for atom in self.ligand_atoms],
                "partial_charges": list(self.partial_charges()),
                "charge_model": self.charge_model,
                "protonation_policy": self.protonation_policy,
            }
        )

    def pocket_definition_sha256(self) -> str:
        return _digest(
            {
                "pocket_receptor_indices": list(self.pocket_receptor_indices),
                "pocket_atoms": list(self.pocket_payload()),
            }
        )

    def reference_binding(self) -> ExternalReferenceBinding:
        ligand_payload = {
            "ligand_atoms": list(self.ligand_payload()),
            "ligand_bonds": [list(bond) for bond in self.ligand_bonds],
            "protonation_policy": self.protonation_policy,
        }
        residue_payload = {
            "pocket_receptor_indices": list(self.pocket_receptor_indices),
            "residues": [
                self.receptor_atoms[index].payload()
                for index in self.pocket_receptor_indices
            ],
        }
        mapping_payload = {
            "reference_atom_names": [
                atom.atom_name for atom in self.ligand_atoms
            ],
            "candidate_atom_order": list(range(len(self.ligand_atoms))),
        }
        return ExternalReferenceBinding(
            reference_ligand_sha256=_digest(ligand_payload),
            reference_residue_sha256=_digest(residue_payload),
            mapping_sha256=_digest(mapping_payload),
            coordinate_frame_id=self.coordinate_frame_id,
        )

    def propose_fingerprint(self, proposal: Sf1SyntheticProposal) -> str:
        return _digest(
            {
                "contract": "r7-sf1-synthetic-candidate-proposal/1.0.0",
                "candidate_id": proposal.candidate_id,
                "source_kind": proposal.source_kind,
                "source_receipt_sha256": proposal.source_receipt_sha256,
                "proposal_seed": proposal.proposal_seed,
                "coordinates": [list(row) for row in proposal.coordinates],
                "elements": list(self.elements()),
                "atom_names": [atom.atom_name for atom in self.ligand_atoms],
                "formal_charges": list(self.formal_charges()),
                "partial_charges_sha256": self.ligand_partial_charges_sha256(),
                "topology_sha256": self.ligand_topology().system_sha256,
                "reference_fingerprint_sha256": (
                    self.reference_binding().fingerprint_sha256
                ),
                "pocket_definition_sha256": self.pocket_definition_sha256(),
                "protonation_policy": self.protonation_policy,
                "charge_model": self.charge_model,
                "coordinate_frame_id": self.coordinate_frame_id,
                "units": ANGSTROM,
            }
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_name": self.target_name,
            "receptor_atoms": list(self.receptor_payload()),
            "ligand_atoms": list(self.ligand_payload()),
            "ligand_bonds": [list(bond) for bond in self.ligand_bonds],
            "pocket_receptor_indices": list(self.pocket_receptor_indices),
            "proposals": [proposal.to_dict() for proposal in self.proposals],
            "protonation_policy": self.protonation_policy,
            "charge_model": self.charge_model,
            "coordinate_frame_id": self.coordinate_frame_id,
            "net_formal_charge": self.net_formal_charge,
            "parity_checks": self.parity_checks(),
            "parity_digest": self.parity_digest(),
        }


# ---------------------------------------------------------------------------
# Default synthetic 1gpk fixture
# ---------------------------------------------------------------------------


def default_1gpk_fixture() -> Sf1SyntheticFixture:
    """Return the deterministic synthetic 1gpk fixture (no real data)."""

    receptor_atoms = (
        SyntheticReceptorAtom("N", "ALA", 1, "A", "N", (-6.0, 4.0, 1.0)),
        SyntheticReceptorAtom("CA", "ALA", 1, "A", "C", (-5.0, 3.0, 1.0)),
        SyntheticReceptorAtom("C", "ALA", 1, "A", "C", (-4.5, 2.0, 0.2)),
        SyntheticReceptorAtom("O", "ALA", 1, "A", "O", (-4.9, 1.8, -0.9)),
        SyntheticReceptorAtom("CB", "ALA", 1, "A", "C", (-5.5, 4.1, 2.1)),
        SyntheticReceptorAtom("N", "GLY", 2, "A", "N", (-3.6, 1.2, 0.8)),
        SyntheticReceptorAtom("CA", "GLY", 2, "A", "C", (-3.0, 0.0, 0.0)),
        SyntheticReceptorAtom("OG", "SER", 3, "A", "O", (-1.4, 0.3, 0.4)),
    )
    ligand_atoms = (
        SyntheticLigandAtom("C1", "C", 0, -0.180),
        SyntheticLigandAtom("C2", "C", 0, 0.145),
        SyntheticLigandAtom("O1", "O", 0, -0.683),
        SyntheticLigandAtom("H1", "H", 0, 0.060),
        SyntheticLigandAtom("H2", "H", 0, 0.060),
        SyntheticLigandAtom("H3", "H", 0, 0.060),
        SyntheticLigandAtom("H4", "H", 0, 0.060),
        SyntheticLigandAtom("H5", "H", 0, 0.060),
        SyntheticLigandAtom("H6", "H", 0, 0.418),
    )
    base_pose = (
        (0.0, 0.0, 0.0),
        (1.52, 0.0, 0.0),
        (2.10, 1.20, 0.0),
        (-0.36, 1.03, 0.0),
        (-0.36, -0.51, 0.89),
        (-0.36, -0.51, -0.89),
        (1.88, 0.51, 0.89),
        (1.88, 0.51, -0.89),
        (2.60, 1.85, 0.0),
    )

    def translated(dx: float, dy: float, dz: float) -> tuple[tuple[float, float, float], ...]:
        return tuple(
            (round(x + dx, 6), round(y + dy, 6), round(z + dz, 6))
            for x, y, z in base_pose
        )

    proposals = (
        Sf1SyntheticProposal(
            candidate_id="1gpk_159",
            source_kind=ORIGINAL_POSE,
            source_receipt_sha256=None,
            coordinates=base_pose,
            proposal_seed="pose-a",
        ),
        Sf1SyntheticProposal(
            candidate_id="1gpk_182",
            source_kind=ORIGINAL_POSE,
            source_receipt_sha256=None,
            coordinates=translated(0.25, 0.10, -0.15),
            proposal_seed="pose-b",
        ),
        Sf1SyntheticProposal(
            candidate_id="1gpk_194",
            source_kind=SUCCESSOR,
            source_receipt_sha256=_digest(
                {"seed": "search-receipt-1", "pose": "pose-c"}
            ),
            coordinates=translated(-0.20, 0.35, 0.10),
            proposal_seed="pose-c",
        ),
        Sf1SyntheticProposal(
            candidate_id="1gpk_231",
            source_kind=SUCCESSOR,
            source_receipt_sha256=_digest(
                {"seed": "search-receipt-2", "pose": "pose-d"}
            ),
            coordinates=translated(0.40, -0.30, 0.20),
            proposal_seed="pose-d",
        ),
    )
    fixture = Sf1SyntheticFixture(
        receptor_atoms=receptor_atoms,
        ligand_atoms=ligand_atoms,
        ligand_bonds=(
            (0, 1),
            (1, 2),
            (0, 3),
            (0, 4),
            (0, 5),
            (1, 6),
            (1, 7),
            (2, 8),
        ),
        pocket_receptor_indices=(0, 1, 2, 3, 4, 5, 6, 7),
        proposals=proposals,
        protonation_policy="neutral-physiological-v1",
        charge_model="synthetic-gasteiger/1.0.0",
        coordinate_frame_id="r7-sf1-synthetic-frame",
        net_formal_charge=0,
        target_name="1gpk-synthetic",
    )
    return fixture


# ---------------------------------------------------------------------------
# Immutable shared context
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Sf1SyntheticSharedContext:
    """One immutable shared context for one target and its four candidates."""

    target_id: str
    fixture: Sf1SyntheticFixture
    context: ExternalScoringContext
    candidates: tuple[ExternalPoseInput, ...]
    proposal_fingerprints: tuple[str, ...]
    parity_checks: Mapping[str, bool]
    parity_digest: str
    digest_sha256: str
    contract: str = SF1_SYNTHETIC_CONTEXT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != SF1_SYNTHETIC_CONTEXT_CONTRACT:
            raise Sf1ContextError("INPUT_INVALID", "synthetic context contract is unknown")
        if not isinstance(self.fixture, Sf1SyntheticFixture):
            raise Sf1ContextError("INPUT_INVALID", "fixture must be Sf1SyntheticFixture")
        if not isinstance(self.context, ExternalScoringContext):
            raise Sf1ContextError("INPUT_INVALID", "context must be ExternalScoringContext")
        if self.context.target_id != self.target_id:
            raise Sf1ContextError(
                "TARGET_MISMATCH",
                "shared context target does not match the synthetic target",
            )
        if tuple(c.candidate_id for c in self.candidates) != tuple(
            proposal.candidate_id for proposal in self.fixture.proposals
        ):
            raise Sf1ContextError(
                "INPUT_INVALID", "candidates do not preserve the proposal order"
            )
        for candidate in self.candidates:
            assert_candidates_bound(self, (candidate,))
        if len(self.proposal_fingerprints) != len(self.candidates):
            raise Sf1ContextError(
                "INPUT_INVALID", "proposal fingerprints must cover every candidate"
            )
        if len(set(self.proposal_fingerprints)) != len(self.proposal_fingerprints):
            raise Sf1ContextError(
                "DUPLICATE_POSE", "proposal fingerprints must be unique"
            )
        _require_sha256(self.digest_sha256, name="digest_sha256")

    @property
    def external_context(self) -> ExternalScoringContext:
        return self.context

    @property
    def context_fingerprint_sha256(self) -> str:
        return self.context.fingerprint_sha256

    @property
    def external_context_digest_sha256(self) -> str:
        return self.context.fingerprint_sha256

    def pose_inputs(self) -> tuple[ExternalPoseInput, ...]:
        return self.candidates

    def candidate_inputs(self) -> tuple[ExternalPoseInput, ...]:
        return self.candidates

    def payload(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "fixture_digest_sha256": _digest(self.fixture.to_dict()),
            "external_context_digest_sha256": self.context.fingerprint_sha256,
            "external_context": self.context.to_dict(),
            "receptor_atom_order": [
                list(atom.key()) for atom in self.fixture.receptor_atoms
            ],
            "ligand_topology_sha256": self.fixture.ligand_topology().system_sha256,
            "ligand_atom_order": [
                atom.atom_name for atom in self.fixture.ligand_atoms
            ],
            "charge_model": self.fixture.charge_model,
            "protonation_policy": self.fixture.protonation_policy,
            "ligand_reference_fingerprint_sha256": (
                self.context.reference.fingerprint_sha256
            ),
            "pocket_receptor_indices": list(self.fixture.pocket_receptor_indices),
            "pocket_definition_sha256": self.context.pocket_definition_sha256,
            "proposal_fingerprints": list(self.proposal_fingerprints),
            "parity_checks": dict(self.parity_checks),
            "parity_digest": self.parity_digest,
        }

    def to_dict(self) -> dict[str, Any]:
        payload = self.payload()
        payload["digest_sha256"] = self.digest_sha256
        return payload

    def require_candidate(self, candidate: object) -> ExternalPoseInput:
        if not isinstance(candidate, ExternalPoseInput):
            raise Sf1ContextError(
                "INPUT_INVALID", "candidate must be a pre-bound ExternalPoseInput"
            )
        if candidate.target_id != self.target_id:
            raise Sf1ContextError(
                "TARGET_MISMATCH",
                "candidate target does not match this synthetic shared context",
            )
        if (
            candidate.context_fingerprint_sha256
            != self.context.fingerprint_sha256
        ):
            raise Sf1ContextError(
                "CONTEXT_MISMATCH",
                "candidate context fingerprint does not match this shared context",
            )
        if candidate.candidate_id not in {
            row.candidate_id for row in self.candidates
        }:
            raise Sf1ContextError(
                "CANDIDATE_SET_MISMATCH",
                "candidate is not one of the context's proposed candidates",
            )
        return candidate

    def proposal_fingerprint(self, candidate_id: str) -> str:
        for candidate, fingerprint in zip(
            self.candidates, self.proposal_fingerprints
        ):
            if candidate.candidate_id == candidate_id:
                return fingerprint
        raise Sf1ContextError(
            "CANDIDATE_SET_MISMATCH", f"unknown candidate {candidate_id!r}"
        )


def _build_candidates(
    *,
    target_id: str,
    fixture: Sf1SyntheticFixture,
    context: ExternalScoringContext,
) -> tuple[ExternalPoseInput, ...]:
    candidates: list[ExternalPoseInput] = []
    for index, proposal in enumerate(fixture.proposals):
        try:
            candidate = make_external_pose_input(
                context=context,
                candidate_id=proposal.candidate_id,
                coordinates=proposal.coordinates,
                elements=fixture.elements(),
                source_kind=proposal.source_kind,
                source_receipt_sha256=proposal.source_receipt_sha256,
                atom_mapping=tuple(range(len(fixture.ligand_atoms))),
                coordinate_frame_id=context.reference.coordinate_frame_id,
                proposal_index=index,
                units=ANGSTROM,
            )
        except Exception as exc:  # adapter/batch errors fail closed
            raise Sf1ContextError(
                "INPUT_INVALID",
                f"candidate {proposal.candidate_id!r} is invalid: {exc}",
            ) from exc
        if candidate.target_id != target_id:
            raise Sf1ContextError(
                "TARGET_MISMATCH", "candidate target drifted from the context target"
            )
        candidates.append(candidate)
    return tuple(candidates)


def build_synthetic_shared_context(
    target_id: str = "1gpk",
    *,
    fixture: Sf1SyntheticFixture | None = None,
) -> Sf1SyntheticSharedContext:
    """Deterministically build one immutable shared context for ``target_id``."""

    if not isinstance(target_id, str) or not target_id:
        raise Sf1ContextError("INPUT_INVALID", "target_id must be a non-empty string")
    if target_id != "1gpk":
        raise Sf1ContextError(
            "TARGET_MISMATCH",
            "the synthetic Wave 5 fixture is defined only for target 1gpk",
        )
    resolved = default_1gpk_fixture() if fixture is None else fixture
    if not isinstance(resolved, Sf1SyntheticFixture):
        raise Sf1ContextError("INPUT_INVALID", "fixture must be Sf1SyntheticFixture")
    parity = resolved.assert_parity()
    parity_digest = resolved.parity_digest()
    topology = resolved.ligand_topology()
    reference = resolved.reference_binding()
    receptor_sha = resolved.receptor_system_sha256()
    partial_sha = resolved.ligand_partial_charges_sha256()
    pocket_sha = resolved.pocket_definition_sha256()

    problem_payload = {
        "schema": "r7-sf1-synthetic-problem/1.0.0",
        "target_id": target_id,
        "receptor_system_sha256": receptor_sha,
        "receptor_atom_count": len(resolved.receptor_atoms),
        "ligand_topology_sha256": topology.system_sha256,
        "ligand_partial_charges_sha256": partial_sha,
        "charge_model": resolved.charge_model,
        "protonation_policy": resolved.protonation_policy,
        "reference_fingerprint_sha256": reference.fingerprint_sha256,
        "pocket_definition_sha256": pocket_sha,
        "scorer_id": SYNTHETIC_SCORER_ID,
        "scorer_version": SYNTHETIC_SCORER_VERSION,
        "scorer_config_sha256": SYNTHETIC_SCORER_CONFIG_SHA256,
    }
    problem_fingerprint = _digest(problem_payload)
    search_space_payload = {
        "schema": "r7-sf1-synthetic-search-space/1.0.0",
        "target_id": target_id,
        "problem_fingerprint_sha256": problem_fingerprint,
        "proposals": [
            {
                "candidate_id": proposal.candidate_id,
                "source_kind": proposal.source_kind,
                "source_receipt_sha256": proposal.source_receipt_sha256,
                "proposal_seed": proposal.proposal_seed,
                "coordinates": [list(row) for row in proposal.coordinates],
                "proposal_fingerprint_sha256": resolved.propose_fingerprint(
                    proposal
                ),
            }
            for proposal in resolved.proposals
        ],
    }
    search_space_fingerprint = _digest(search_space_payload)
    context = ExternalScoringContext(
        target_id=target_id,
        receptor_system_sha256=receptor_sha,
        receptor_atom_count=len(resolved.receptor_atoms),
        ligand_topology=topology,
        ligand_partial_charges_sha256=partial_sha,
        charge_model=resolved.charge_model,
        reference=reference,
        pocket_definition_sha256=pocket_sha,
        scorer_id=SYNTHETIC_SCORER_ID,
        scorer_version=SYNTHETIC_SCORER_VERSION,
        scorer_config_sha256=SYNTHETIC_SCORER_CONFIG_SHA256,
        problem_fingerprint_sha256=problem_fingerprint,
        search_space_fingerprint_sha256=search_space_fingerprint,
    )
    candidates = _build_candidates(
        target_id=target_id, fixture=resolved, context=context
    )
    proposal_fingerprints = tuple(
        resolved.propose_fingerprint(proposal) for proposal in resolved.proposals
    )
    wrapper_payload = {
        "contract": SF1_SYNTHETIC_CONTEXT_CONTRACT,
        "target_id": target_id,
        "fixture_digest_sha256": _digest(resolved.to_dict()),
        "external_context_fingerprint_sha256": context.fingerprint_sha256,
        "ligand_topology_sha256": topology.system_sha256,
        "charge_model": resolved.charge_model,
        "protonation_policy": resolved.protonation_policy,
        "ligand_reference_fingerprint_sha256": reference.fingerprint_sha256,
        "pocket_definition_sha256": pocket_sha,
        "proposal_fingerprints": list(proposal_fingerprints),
        "parity_checks": parity,
        "parity_digest": parity_digest,
    }
    wrapper_digest = _digest(wrapper_payload)
    return Sf1SyntheticSharedContext(
        target_id=target_id,
        fixture=resolved,
        context=context,
        candidates=candidates,
        proposal_fingerprints=proposal_fingerprints,
        parity_checks=dict(parity),
        parity_digest=parity_digest,
        digest_sha256=wrapper_digest,
    )


# ---------------------------------------------------------------------------
# Binding / mixing guards
# ---------------------------------------------------------------------------


def assert_candidates_bound(
    context: Sf1SyntheticSharedContext,
    candidates: Sequence[ExternalPoseInput],
) -> tuple[ExternalPoseInput, ...]:
    """Verify every candidate references this exact target/context pair."""

    if not isinstance(context, Sf1SyntheticSharedContext):
        raise TypeError("context must be Sf1SyntheticSharedContext")
    bound: list[ExternalPoseInput] = []
    seen: set[tuple[str, str]] = set()
    for candidate in candidates:
        if not isinstance(candidate, ExternalPoseInput):
            raise Sf1ContextError(
                "INPUT_INVALID", "candidates must be ExternalPoseInput objects"
            )
        if candidate.target_id != context.target_id:
            raise Sf1ContextError(
                "TARGET_MISMATCH",
                "candidate target does not match the shared synthetic context",
            )
        if candidate.context_fingerprint_sha256 != context.context.fingerprint_sha256:
            raise Sf1ContextError(
                "CONTEXT_MISMATCH",
                "candidate context fingerprint does not match the shared context",
            )
        key = (candidate.candidate_id, candidate.context_fingerprint_sha256)
        if key in seen:
            raise Sf1ContextError(
                "DUPLICATE_POSE", "candidate is repeated in this candidate set"
            )
        seen.add(key)
        bound.append(candidate)
    return tuple(bound)


def bind_candidates(
    context: Sf1SyntheticSharedContext,
    candidates: Sequence[ExternalPoseInput] | None = None,
) -> tuple[ExternalPoseInput, ...]:
    """Return this context's ordered candidates, or validate caller candidates."""

    if not isinstance(context, Sf1SyntheticSharedContext):
        raise TypeError("context must be Sf1SyntheticSharedContext")
    resolved = context.candidates if candidates is None else tuple(candidates)
    if len(resolved) != len(context.candidates):
        raise Sf1ContextError(
            "CANDIDATE_SET_MISMATCH",
            "candidate count does not match the shared context candidate set",
        )
    bound = assert_candidates_bound(context, resolved)
    if tuple(c.candidate_id for c in bound) != tuple(
        c.candidate_id for c in context.candidates
    ):
        raise Sf1ContextError(
            "SELECTION_MISMATCH",
            "candidate order does not match the shared context order",
        )
    return bound


def assert_same_synthetic_context(
    left: Sf1SyntheticSharedContext,
    right: Sf1SyntheticSharedContext,
) -> None:
    """Reject mixing two targets or two independently built contexts."""

    if not isinstance(left, Sf1SyntheticSharedContext) or not isinstance(
        right, Sf1SyntheticSharedContext
    ):
        raise TypeError("both arguments must be Sf1SyntheticSharedContext")
    if left.target_id != right.target_id:
        raise Sf1ContextError(
            "TARGET_MISMATCH", "two different targets cannot share one context"
        )
    if left.digest_sha256 != right.digest_sha256:
        raise Sf1ContextError(
            "CONTEXT_MISMATCH", "two different contexts cannot be mixed"
        )


class Sf1SyntheticContextRegistry:
    """One-context-per-target registry with deterministic reuse and mixing guards."""

    def __init__(self) -> None:
        self._contexts: dict[str, Sf1SyntheticSharedContext] = {}

    def get_or_build(
        self,
        target_id: str = "1gpk",
        *,
        fixture: Sf1SyntheticFixture | None = None,
    ) -> Sf1SyntheticSharedContext:
        built = build_synthetic_shared_context(target_id, fixture=fixture)
        existing = self._contexts.get(target_id)
        if existing is not None:
            if existing.digest_sha256 != built.digest_sha256:
                raise Sf1ContextError(
                    "CONTEXT_MISMATCH",
                    "target already has a different immutable shared context",
                )
            return existing
        self._contexts[target_id] = built
        return built

    def register(self, context: Sf1SyntheticSharedContext) -> Sf1SyntheticSharedContext:
        if not isinstance(context, Sf1SyntheticSharedContext):
            raise TypeError("context must be Sf1SyntheticSharedContext")
        existing = self._contexts.get(context.target_id)
        if existing is not None:
            if existing.digest_sha256 != context.digest_sha256:
                raise Sf1ContextError(
                    "CONTEXT_MISMATCH",
                    "target already has a different immutable shared context",
                )
            return existing
        self._contexts[context.target_id] = context
        return context

    def get(self, target_id: str) -> Sf1SyntheticSharedContext:
        try:
            return self._contexts[target_id]
        except KeyError as exc:
            raise Sf1ContextError(
                "TARGET_MISMATCH", f"no synthetic context for target {target_id!r}"
            ) from exc

    def __contains__(self, target_id: object) -> bool:
        return target_id in self._contexts

    def __len__(self) -> int:
        return len(self._contexts)

    def target_ids(self) -> tuple[str, ...]:
        return tuple(self._contexts)
