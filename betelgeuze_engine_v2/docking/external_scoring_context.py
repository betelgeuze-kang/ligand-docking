"""Shared per-target scoring context for frozen external candidates (R7-SF).

Every scorer identity the engine checks is a property of the target context, not of
one pose: receptor preparation, pocket definition, ligand topology, reference frame,
charge model, and scorer identity/config.  External candidates of one target must
share exactly one :class:`ExternalScoringContext`; mixing a different context is
rejected rather than silently re-bound.

The context is immutable.  Its fingerprint is a deterministic SHA-256 over the
canonical JSON projection, so any identity change changes the fingerprint.  This
module performs no molecule I/O, imports no scorer, and executes no scoring.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from typing import Any

__all__ = [
    "EXTERNAL_SCORING_CONTEXT_CONTRACT",
    "ExternalLigandTopology",
    "ExternalReferenceBinding",
    "ExternalScoringContext",
    "ExternalScoringContextError",
    "ExternalScoringContextMixError",
    "ExternalScoringContextMismatch",
    "SharedExternalScoringContextRegistry",
    "canonical_element",
    "create_external_scoring_context",
    "require_same_context",
]

EXTERNAL_SCORING_CONTEXT_CONTRACT = "r7-sf-external-scoring-context/1.0.0"

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_TARGET_RE = re.compile(r"[0-9][0-9a-z]{3}\Z")
_ELEMENT_RE = re.compile(r"[A-Za-z]{1,2}\Z")

_CONTEXT_SCHEMA = "betelgeuze.r7_sf_external_scoring_context/1.0.0"
_TOPOLOGY_SCHEMA = "betelgeuze.r7_sf_external_ligand_topology/1.0.0"
_REFERENCE_SCHEMA = "betelgeuze.r7_sf_external_reference_binding/1.0.0"


class ExternalScoringContextError(ValueError):
    """An external scoring context or its nested identity is malformed."""


class ExternalScoringContextMismatch(ExternalScoringContextError):
    """Two target contexts, or a candidate binding and its context, disagree."""

    def __init__(self, field_name: str, message: str) -> None:
        super().__init__(message)
        self.field_name = field_name


def _canonical_sha256(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _require_sha256(value: object, *, name: str) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise ExternalScoringContextError(f"{name} must be lowercase sha256 hex")
    return value


def _require_text(value: object, *, name: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or any(character.isspace() for character in value)
    ):
        raise ExternalScoringContextError(
            f"{name} must be a non-empty token without whitespace"
        )
    return value


def canonical_element(value: object, *, name: str = "element") -> str:
    """Canonicalize one element symbol without silently repairing its spelling."""

    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or _ELEMENT_RE.fullmatch(value) is None
    ):
        raise ExternalScoringContextError(f"{name} is not an element symbol")
    return value[0].upper() + value[1:].lower()


@dataclass(frozen=True)
class ExternalLigandTopology:
    """Coordinate-independent ligand identity used by the external pose adapter.

    ``system_sha256`` binds the prepared ligand system (the identity the scorer
    checks); ``elements``, ``bonds`` and ``formal_charges`` are the local bond graph
    used for element/order compatibility and geometry checks.  Bounds and charges are
    never re-derived from pose coordinates.
    """

    elements: tuple[str, ...]
    bonds: tuple[tuple[int, int], ...]
    formal_charges: tuple[int, ...]
    system_sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.elements, (tuple, list)) or not self.elements:
            raise ExternalScoringContextError(
                "ligand topology needs a non-empty element sequence"
            )
        elements = tuple(
            canonical_element(value, name="ligand element")
            for value in self.elements
        )
        atom_count = len(elements)
        if not isinstance(self.formal_charges, (tuple, list)) or len(
            self.formal_charges
        ) != atom_count:
            raise ExternalScoringContextError(
                "ligand formal charges must have one integer per atom"
            )
        charges: list[int] = []
        for charge in self.formal_charges:
            if type(charge) is not int:
                raise ExternalScoringContextError(
                    "ligand formal charges must be integers"
                )
            charges.append(charge)
        if not isinstance(self.bonds, (tuple, list)):
            raise ExternalScoringContextError("ligand bonds must be a sequence")
        bonds: list[tuple[int, int]] = []
        seen: set[tuple[int, int]] = set()
        for bond in self.bonds:
            if not isinstance(bond, (tuple, list)) or len(bond) != 2:
                raise ExternalScoringContextError("each ligand bond must be a pair")
            first, second = bond
            if type(first) is not int or type(second) is not int:
                raise ExternalScoringContextError(
                    "ligand bond atom indices must be integers"
                )
            if not (0 <= first < atom_count and 0 <= second < atom_count):
                raise ExternalScoringContextError(
                    "ligand bond atom index is out of range"
                )
            if first == second:
                raise ExternalScoringContextError("ligand topology has a self bond")
            pair = (first, second) if first < second else (second, first)
            if pair in seen:
                raise ExternalScoringContextError("ligand topology has a duplicate bond")
            seen.add(pair)
            bonds.append(pair)
        system_sha256 = _require_sha256(
            self.system_sha256, name="ligand topology system_sha256"
        )
        object.__setattr__(self, "elements", elements)
        object.__setattr__(self, "bonds", tuple(sorted(bonds)))
        object.__setattr__(self, "formal_charges", tuple(charges))
        object.__setattr__(self, "system_sha256", system_sha256)

    @property
    def atom_count(self) -> int:
        return len(self.elements)

    def _structure_payload(self) -> dict[str, Any]:
        return {
            "schema_id": _TOPOLOGY_SCHEMA,
            "elements": list(self.elements),
            "bonds": [[first, second] for first, second in self.bonds],
            "formal_charges": list(self.formal_charges),
        }

    @property
    def elements_sha256(self) -> str:
        return _canonical_sha256(
            {
                "schema_id": _TOPOLOGY_SCHEMA + "/elements",
                "elements": list(self.elements),
            }
        )

    @property
    def bonds_sha256(self) -> str:
        return _canonical_sha256(
            {
                "schema_id": _TOPOLOGY_SCHEMA + "/bonds",
                "bonds": [[first, second] for first, second in self.bonds],
            }
        )

    @property
    def formal_charges_sha256(self) -> str:
        return _canonical_sha256(
            {
                "schema_id": _TOPOLOGY_SCHEMA + "/formal_charges",
                "formal_charges": list(self.formal_charges),
            }
        )

    @property
    def structure_sha256(self) -> str:
        """Digest of the local bond graph (elements, bonds, formal charges)."""

        return _canonical_sha256(self._structure_payload())

    def to_dict(self) -> dict[str, Any]:
        return {
            **self._structure_payload(),
            "system_sha256": self.system_sha256,
        }


@dataclass(frozen=True)
class ExternalReferenceBinding:
    """Reference ligand/residue and coordinate frame of one target.

    ``mapping_sha256`` is the R7-1B correspondence mapping digest; it binds the
    reference atom order to the ligand topology atom order.  It is carried here and
    never recomputed per candidate.
    """

    reference_ligand_sha256: str
    reference_residue_sha256: str
    mapping_sha256: str
    coordinate_frame_id: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "reference_ligand_sha256",
            _require_sha256(
                self.reference_ligand_sha256, name="reference ligand sha256"
            ),
        )
        object.__setattr__(
            self,
            "reference_residue_sha256",
            _require_sha256(
                self.reference_residue_sha256, name="reference residue sha256"
            ),
        )
        object.__setattr__(
            self,
            "mapping_sha256",
            _require_sha256(self.mapping_sha256, name="reference mapping sha256"),
        )
        object.__setattr__(
            self,
            "coordinate_frame_id",
            _require_text(
                self.coordinate_frame_id, name="coordinate_frame_id"
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_id": _REFERENCE_SCHEMA,
            "reference_ligand_sha256": self.reference_ligand_sha256,
            "reference_residue_sha256": self.reference_residue_sha256,
            "mapping_sha256": self.mapping_sha256,
            "coordinate_frame_id": self.coordinate_frame_id,
        }

    @property
    def fingerprint_sha256(self) -> str:
        return _canonical_sha256(self.to_dict())


@dataclass(frozen=True)
class ExternalScoringContext:
    """One immutable scoring context shared by every candidate of a target.

    ``problem_fingerprint_sha256`` and ``search_space_fingerprint_sha256`` are the
    exact identities the real scorer checks on a proposal.  No proposal may carry a
    different value for this context, and a candidate from a different context is
    rejected before proposal construction.
    """

    target_id: str
    receptor_system_sha256: str
    receptor_atom_count: int
    ligand_topology: ExternalLigandTopology
    ligand_partial_charges_sha256: str
    charge_model: str
    reference: ExternalReferenceBinding
    pocket_definition_sha256: str
    scorer_id: str
    scorer_version: str
    scorer_config_sha256: str
    problem_fingerprint_sha256: str
    search_space_fingerprint_sha256: str
    contract: str = EXTERNAL_SCORING_CONTEXT_CONTRACT

    def __post_init__(self) -> None:
        if not isinstance(self.target_id, str) or _TARGET_RE.fullmatch(
            self.target_id
        ) is None:
            raise ExternalScoringContextError(
                "external scoring target_id must be a pdb id"
            )
        _require_sha256(
            self.receptor_system_sha256, name="receptor_system_sha256"
        )
        if type(self.receptor_atom_count) is not int or self.receptor_atom_count <= 0:
            raise ExternalScoringContextError(
                "receptor_atom_count must be a positive integer"
            )
        if not isinstance(self.ligand_topology, ExternalLigandTopology):
            raise ExternalScoringContextError(
                "ligand_topology must be ExternalLigandTopology"
            )
        _require_sha256(
            self.ligand_partial_charges_sha256,
            name="ligand_partial_charges_sha256",
        )
        _require_text(self.charge_model, name="charge_model")
        if not isinstance(self.reference, ExternalReferenceBinding):
            raise ExternalScoringContextError(
                "reference must be ExternalReferenceBinding"
            )
        _require_sha256(
            self.pocket_definition_sha256, name="pocket_definition_sha256"
        )
        _require_text(self.scorer_id, name="scorer_id")
        _require_text(self.scorer_version, name="scorer_version")
        _require_sha256(self.scorer_config_sha256, name="scorer_config_sha256")
        _require_sha256(
            self.problem_fingerprint_sha256, name="problem_fingerprint_sha256"
        )
        _require_sha256(
            self.search_space_fingerprint_sha256,
            name="search_space_fingerprint_sha256",
        )
        if self.contract != EXTERNAL_SCORING_CONTEXT_CONTRACT:
            raise ExternalScoringContextError(
                "external scoring context contract is unknown"
            )

    @property
    def atom_count(self) -> int:
        return self.ligand_topology.atom_count

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_id": _CONTEXT_SCHEMA,
            "target_id": self.target_id,
            "receptor_system_sha256": self.receptor_system_sha256,
            "receptor_atom_count": self.receptor_atom_count,
            "ligand_topology": self.ligand_topology.to_dict(),
            "ligand_partial_charges_sha256": self.ligand_partial_charges_sha256,
            "charge_model": self.charge_model,
            "reference": self.reference.to_dict(),
            "pocket_definition_sha256": self.pocket_definition_sha256,
            "scorer_id": self.scorer_id,
            "scorer_version": self.scorer_version,
            "scorer_config_sha256": self.scorer_config_sha256,
            "problem_fingerprint_sha256": self.problem_fingerprint_sha256,
            "search_space_fingerprint_sha256": self.search_space_fingerprint_sha256,
            "contract": self.contract,
        }

    @property
    def fingerprint_sha256(self) -> str:
        return _canonical_sha256(self.to_dict())

    def assert_same_context(self, other: "ExternalScoringContext") -> None:
        """Raise unless ``other`` is field-for-field this exact target context."""

        if not isinstance(other, ExternalScoringContext):
            raise TypeError("other must be ExternalScoringContext")
        for field_name in (
            "target_id",
            "receptor_system_sha256",
            "receptor_atom_count",
            "ligand_topology",
            "ligand_partial_charges_sha256",
            "charge_model",
            "reference",
            "pocket_definition_sha256",
            "scorer_id",
            "scorer_version",
            "scorer_config_sha256",
            "problem_fingerprint_sha256",
            "search_space_fingerprint_sha256",
            "contract",
        ):
            expected = getattr(self, field_name)
            observed = getattr(other, field_name)
            if expected != observed:
                raise ExternalScoringContextMismatch(
                    field_name,
                    f"external scoring context mismatch in {field_name}: "
                    f"{expected!r} != {observed!r}",
                )
        if self.fingerprint_sha256 != other.fingerprint_sha256:
            raise ExternalScoringContextMismatch(
                "fingerprint_sha256",
                "external scoring context fingerprints disagree",
            )

    def require_context_fingerprint(self, value: object) -> None:
        """Reject a candidate bound to any other context fingerprint."""

        digest = _require_sha256(
            value, name="candidate context_fingerprint_sha256"
        )
        if digest != self.fingerprint_sha256:
            raise ExternalScoringContextMismatch(
                "context_fingerprint_sha256",
                "candidate context fingerprint is not this target context",
            )

    def assert_scorer_identity(
        self,
        *,
        scorer_id: object,
        scorer_version: object,
        config_fingerprint_sha256: object,
    ) -> None:
        """Verify the scorer seam identity against the shared context."""

        for field_name, expected in (
            ("scorer_id", self.scorer_id),
            ("scorer_version", self.scorer_version),
            ("scorer_config_sha256", self.scorer_config_sha256),
        ):
            if field_name == "scorer_id":
                observed = scorer_id
            elif field_name == "scorer_version":
                observed = scorer_version
            else:
                observed = config_fingerprint_sha256
            if observed != expected:
                raise ExternalScoringContextMismatch(
                    field_name,
                    f"scorer {field_name} does not match the shared context",
                )


def require_same_context(
    first: ExternalScoringContext,
    second: ExternalScoringContext,
) -> ExternalScoringContext:
    """Return ``first`` after proving both contexts are identical."""

    if not isinstance(first, ExternalScoringContext) or not isinstance(
        second, ExternalScoringContext
    ):
        raise TypeError("both contexts must be ExternalScoringContext")
    first.assert_same_context(second)
    return first

class ExternalScoringContextMixError(ExternalScoringContextMismatch):
    """A target already has a different shared context; mixing is rejected."""

    code = "CONTEXT_MIXING"


def create_external_scoring_context(
    *,
    target_id: str,
    receptor_system_sha256: str,
    receptor_atom_count: int,
    ligand_topology: ExternalLigandTopology,
    ligand_partial_charges_sha256: str,
    charge_model: str,
    reference: ExternalReferenceBinding,
    pocket_definition_sha256: str,
    scorer_id: str,
    scorer_version: str,
    scorer_config_sha256: str,
    problem_fingerprint_sha256: str,
    search_space_fingerprint_sha256: str,
    contract: str = EXTERNAL_SCORING_CONTEXT_CONTRACT,
) -> ExternalScoringContext:
    """Construction interface for one target's common scoring context.

    This is a thin, explicit constructor: every input is an already-authenticated
    identity digest or binding supplied by the caller.  It performs no receptor or
    ligand I/O and never contacts a scorer.
    """

    return ExternalScoringContext(
        target_id=target_id,
        receptor_system_sha256=receptor_system_sha256,
        receptor_atom_count=receptor_atom_count,
        ligand_topology=ligand_topology,
        ligand_partial_charges_sha256=ligand_partial_charges_sha256,
        charge_model=charge_model,
        reference=reference,
        pocket_definition_sha256=pocket_definition_sha256,
        scorer_id=scorer_id,
        scorer_version=scorer_version,
        scorer_config_sha256=scorer_config_sha256,
        problem_fingerprint_sha256=problem_fingerprint_sha256,
        search_space_fingerprint_sha256=search_space_fingerprint_sha256,
        contract=contract,
    )


class SharedExternalScoringContextRegistry:
    """Per-target context reuse with fail-closed mixing rejection.

    The registry never derives or reloads receptor/preparation state.  It accepts
    constructed contexts and returns the already-registered identical context for
    the same target, so every candidate in a target shares the very same object
    and fingerprint.  A different context for an occupied target is rejected with
    :class:`ExternalScoringContextMixError` rather than replacing the shared one.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._contexts: dict[str, ExternalScoringContext] = {}
        self._created = 0
        self._reused = 0

    @property
    def target_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._contexts)

    @property
    def created_count(self) -> int:
        with self._lock:
            return self._created

    @property
    def reused_count(self) -> int:
        with self._lock:
            return self._reused

    def get(self, target_id: str) -> ExternalScoringContext | None:
        with self._lock:
            return self._contexts.get(target_id)

    def acquire(self, context: ExternalScoringContext) -> ExternalScoringContext:
        if not isinstance(context, ExternalScoringContext):
            raise TypeError("context must be ExternalScoringContext")
        with self._lock:
            existing = self._contexts.get(context.target_id)
            if existing is None:
                self._contexts[context.target_id] = context
                self._created += 1
                return context
            try:
                existing.assert_same_context(context)
            except ExternalScoringContextMismatch as exc:
                raise ExternalScoringContextMixError(
                    context.target_id,
                    "target already has a different shared scoring context; "
                    "mixing contexts is rejected",
                ) from exc
            self._reused += 1
            return existing

