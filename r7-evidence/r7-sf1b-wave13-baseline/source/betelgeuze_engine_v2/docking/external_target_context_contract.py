"""Per-target receptor / ligand-reference context creation contract (R7-SF Wave 3).

This module defines the identity bundle and the injection seam used to construct the
one shared :class:`ExternalScoringContext` for a target.  It never loads a receptor,
ligand, pocket, charge model, or reference structure: a caller supplies a loader that
returns already-authenticated identity digests and topology bindings.  The synthetic
tests inject a loader that returns hard-coded values.

Reuse is delegated to :class:`SharedExternalScoringContextRegistry` from
``external_scoring_context.py``.  A target whose context has already been registered
is returned without calling the loader again; explicitly registering a different
context for an occupied target fails closed with ``TARGET_CONTEXT_MIXING``.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Callable

from .external_scoring_context import (
    ExternalLigandTopology,
    ExternalReferenceBinding,
    ExternalScoringContext,
    ExternalScoringContextError,
    ExternalScoringContextMixError,
    ExternalScoringContextMismatch,
    SharedExternalScoringContextRegistry,
    create_external_scoring_context,
)

__all__ = [
    "TARGET_CONTEXT_CONTRACT",
    "TARGET_CONTEXT_IDENTITY_MISMATCH",
    "TARGET_CONTEXT_INVALID",
    "TARGET_CONTEXT_LOADER_CONTRACT",
    "TARGET_CONTEXT_LOADER_RAISED",
    "TARGET_CONTEXT_MIXING",
    "LigandReferenceIdentity",
    "ReceptorContextIdentity",
    "ScorerContextIdentity",
    "TargetContextBuildResult",
    "TargetContextContractError",
    "TargetContextInputs",
    "assert_context_matches_inputs",
    "build_shared_target_context",
    "create_target_scoring_context",
    "register_target_scoring_context",
]

TARGET_CONTEXT_CONTRACT = "r7-sf-external-target-context/1.0.0"

TARGET_CONTEXT_INVALID = "TARGET_CONTEXT_INVALID"
TARGET_CONTEXT_LOADER_RAISED = "TARGET_CONTEXT_LOADER_RAISED"
TARGET_CONTEXT_LOADER_CONTRACT = "TARGET_CONTEXT_LOADER_CONTRACT"
TARGET_CONTEXT_IDENTITY_MISMATCH = "TARGET_CONTEXT_IDENTITY_MISMATCH"
TARGET_CONTEXT_MIXING = "TARGET_CONTEXT_MIXING"

_TARGET_RE = re.compile(r"[0-9][0-9a-z]{3}\Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")


def _digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256_RE.fullmatch(value) is not None


def _is_token(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and not any(character.isspace() for character in value)
    )


def _require_sha256(value: object, *, name: str) -> str:
    if not _is_sha256(value):
        raise TargetContextContractError(
            TARGET_CONTEXT_INVALID,
            f"{name} must be lowercase 64-hex sha256",
        )
    return value  # type: ignore[return-value]


def _require_target_id(value: object, *, name: str = "target_id") -> str:
    if not isinstance(value, str) or _TARGET_RE.fullmatch(value) is None:
        raise TargetContextContractError(
            TARGET_CONTEXT_INVALID, f"{name} must be a lowercase pdb id"
        )
    return value


class TargetContextContractError(ValueError):
    """A per-target context creation input or reuse rule failed closed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ReceptorContextIdentity:
    """Identity of the shared receptor preparation and pocket definition."""

    target_id: str
    receptor_system_sha256: str
    receptor_atom_count: int
    pocket_definition_sha256: str
    contract: str = TARGET_CONTEXT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != TARGET_CONTEXT_CONTRACT:
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID, "receptor context contract is unknown"
            )
        _require_target_id(self.target_id)
        _require_sha256(
            self.receptor_system_sha256, name="receptor_system_sha256"
        )
        _require_sha256(
            self.pocket_definition_sha256, name="pocket_definition_sha256"
        )
        if type(self.receptor_atom_count) is not int or self.receptor_atom_count <= 0:
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID,
                "receptor_atom_count must be a positive integer",
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "receptor_system_sha256": self.receptor_system_sha256,
            "receptor_atom_count": self.receptor_atom_count,
            "pocket_definition_sha256": self.pocket_definition_sha256,
        }


@dataclass(frozen=True)
class LigandReferenceIdentity:
    """Identity of the shared ligand topology, charge model, and reference frame."""

    target_id: str
    ligand_topology: ExternalLigandTopology
    ligand_partial_charges_sha256: str
    charge_model: str
    reference: ExternalReferenceBinding
    contract: str = TARGET_CONTEXT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != TARGET_CONTEXT_CONTRACT:
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID, "ligand/reference context contract is unknown"
            )
        _require_target_id(self.target_id)
        if not isinstance(self.ligand_topology, ExternalLigandTopology):
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID,
                "ligand_topology must be ExternalLigandTopology",
            )
        if not isinstance(self.reference, ExternalReferenceBinding):
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID,
                "reference must be ExternalReferenceBinding",
            )
        _require_sha256(
            self.ligand_partial_charges_sha256,
            name="ligand_partial_charges_sha256",
        )
        if not _is_token(self.charge_model):
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID, "charge_model must be a non-empty token"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "ligand_topology": self.ligand_topology.to_dict(),
            "ligand_partial_charges_sha256": self.ligand_partial_charges_sha256,
            "charge_model": self.charge_model,
            "reference": self.reference.to_dict(),
        }


@dataclass(frozen=True)
class ScorerContextIdentity:
    """Scorer identity/config and problem/search-space identities for one target."""

    scorer_id: str
    scorer_version: str
    scorer_config_sha256: str
    problem_fingerprint_sha256: str
    search_space_fingerprint_sha256: str
    contract: str = TARGET_CONTEXT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != TARGET_CONTEXT_CONTRACT:
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID, "scorer context contract is unknown"
            )
        for name in ("scorer_id", "scorer_version"):
            if not _is_token(getattr(self, name)):
                raise TargetContextContractError(
                    TARGET_CONTEXT_INVALID,
                    f"{name} must be a non-empty token",
                )
        for name in (
            "scorer_config_sha256",
            "problem_fingerprint_sha256",
            "search_space_fingerprint_sha256",
        ):
            _require_sha256(getattr(self, name), name=name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "scorer_id": self.scorer_id,
            "scorer_version": self.scorer_version,
            "scorer_config_sha256": self.scorer_config_sha256,
            "problem_fingerprint_sha256": self.problem_fingerprint_sha256,
            "search_space_fingerprint_sha256": self.search_space_fingerprint_sha256,
        }


@dataclass(frozen=True)
class TargetContextInputs:
    """All identity inputs required to construct one target's shared context.

    The loader is expected to return this record after authenticating the receptor,
    ligand, pocket, charge and reference sources.  No coordinates are carried here;
    the ligand topology carries its system digest and local bond graph.
    """

    target_id: str
    receptor: ReceptorContextIdentity
    ligand_reference: LigandReferenceIdentity
    scorer: ScorerContextIdentity
    contract: str = TARGET_CONTEXT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != TARGET_CONTEXT_CONTRACT:
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID, "target context inputs contract is unknown"
            )
        _require_target_id(self.target_id)
        if not isinstance(self.receptor, ReceptorContextIdentity):
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID, "receptor must be ReceptorContextIdentity"
            )
        if not isinstance(self.ligand_reference, LigandReferenceIdentity):
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID,
                "ligand_reference must be LigandReferenceIdentity",
            )
        if not isinstance(self.scorer, ScorerContextIdentity):
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID, "scorer must be ScorerContextIdentity"
            )
        for name, part in (
            ("receptor", self.receptor),
            ("ligand_reference", self.ligand_reference),
        ):
            if part.target_id != self.target_id:
                raise TargetContextContractError(
                    TARGET_CONTEXT_IDENTITY_MISMATCH,
                    f"{name} target_id {part.target_id!r} does not match "
                    f"requested target {self.target_id!r}",
                )

    def to_factory_kwargs(self) -> dict[str, Any]:
        return {
            "target_id": self.target_id,
            "receptor_system_sha256": self.receptor.receptor_system_sha256,
            "receptor_atom_count": self.receptor.receptor_atom_count,
            "ligand_topology": self.ligand_reference.ligand_topology,
            "ligand_partial_charges_sha256": (
                self.ligand_reference.ligand_partial_charges_sha256
            ),
            "charge_model": self.ligand_reference.charge_model,
            "reference": self.ligand_reference.reference,
            "pocket_definition_sha256": (
                self.receptor.pocket_definition_sha256
            ),
            "scorer_id": self.scorer.scorer_id,
            "scorer_version": self.scorer.scorer_version,
            "scorer_config_sha256": self.scorer.scorer_config_sha256,
            "problem_fingerprint_sha256": (
                self.scorer.problem_fingerprint_sha256
            ),
            "search_space_fingerprint_sha256": (
                self.scorer.search_space_fingerprint_sha256
            ),
        }

    @property
    def identity_sha256(self) -> str:
        return _digest(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "receptor": self.receptor.to_dict(),
            "ligand_reference": self.ligand_reference.to_dict(),
            "scorer": self.scorer.to_dict(),
        }


@dataclass(frozen=True)
class TargetContextBuildResult:
    """Result of acquiring the per-target context; records whether it was reused."""

    context: ExternalScoringContext
    reused: bool
    loader_called: bool
    inputs_sha256: str | None
    contract: str = TARGET_CONTEXT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != TARGET_CONTEXT_CONTRACT:
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID, "target context build result contract is unknown"
            )
        if not isinstance(self.context, ExternalScoringContext):
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID,
                "context must be ExternalScoringContext",
            )
        if type(self.reused) is not bool or type(self.loader_called) is not bool:
            raise TargetContextContractError(
                TARGET_CONTEXT_INVALID, "reused/loader_called must be bool"
            )
        if self.inputs_sha256 is not None:
            _require_sha256(self.inputs_sha256, name="inputs_sha256")

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "context_fingerprint_sha256": self.context.fingerprint_sha256,
            "target_id": self.context.target_id,
            "reused": self.reused,
            "loader_called": self.loader_called,
            "inputs_sha256": self.inputs_sha256,
        }


def create_target_scoring_context(inputs: TargetContextInputs) -> ExternalScoringContext:
    """Construct the shared context from an already-authenticated identity bundle."""

    if not isinstance(inputs, TargetContextInputs):
        raise TypeError("inputs must be TargetContextInputs")
    try:
        return create_external_scoring_context(**inputs.to_factory_kwargs())
    except ExternalScoringContextError as exc:
        raise TargetContextContractError(
            TARGET_CONTEXT_INVALID,
            f"target context factory rejected identity bundle: {exc}",
        ) from exc


def assert_context_matches_inputs(
    context: ExternalScoringContext, inputs: TargetContextInputs
) -> ExternalScoringContext:
    """Return ``context`` after proving it was built from exactly ``inputs``."""

    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if not isinstance(inputs, TargetContextInputs):
        raise TypeError("inputs must be TargetContextInputs")
    expected = create_target_scoring_context(inputs)
    try:
        expected.assert_same_context(context)
    except ExternalScoringContextMismatch as exc:
        raise TargetContextContractError(
            TARGET_CONTEXT_IDENTITY_MISMATCH,
            "registered context does not match the supplied target identity bundle: "
            f"{exc}",
        ) from exc
    return context


def register_target_scoring_context(
    inputs: TargetContextInputs,
    *,
    registry: SharedExternalScoringContextRegistry,
) -> TargetContextBuildResult:
    """Explicitly create and register a target context, rejecting mixers."""

    if not isinstance(inputs, TargetContextInputs):
        raise TypeError("inputs must be TargetContextInputs")
    if not isinstance(registry, SharedExternalScoringContextRegistry):
        raise TypeError("registry must be SharedExternalScoringContextRegistry")
    context = create_target_scoring_context(inputs)
    try:
        acquired = registry.acquire(context)
    except ExternalScoringContextMixError as exc:
        raise TargetContextContractError(
            TARGET_CONTEXT_MIXING,
            "target already has a different shared context; refusing to mix "
            f"identity for {inputs.target_id!r}",
        ) from exc
    return TargetContextBuildResult(
        context=acquired,
        reused=acquired is not context,
        loader_called=False,
        inputs_sha256=inputs.identity_sha256,
    )


def build_shared_target_context(
    target_id: str,
    *,
    loader: Callable[[str], TargetContextInputs],
    registry: SharedExternalScoringContextRegistry,
) -> TargetContextBuildResult:
    """Return the target's one shared context, calling ``loader`` at most once.

    The injected loader is the only receptor/ligand/reference seam.  Once a target
    context exists in the registry it is returned without calling the loader again;
    an explicit attempt to register a different context uses
    :func:`register_target_scoring_context` and fails closed.
    """

    _require_target_id(target_id)
    if not callable(loader):
        raise TypeError("loader must be callable")
    if not isinstance(registry, SharedExternalScoringContextRegistry):
        raise TypeError("registry must be SharedExternalScoringContextRegistry")
    existing = registry.get(target_id)
    if existing is not None:
        # Re-acquire the identical object through the registry so its reuse
        # counters and fail-closed mixing check are the single source of truth.
        acquired = registry.acquire(existing)
        return TargetContextBuildResult(
            context=acquired,
            reused=True,
            loader_called=False,
            inputs_sha256=None,
        )
    try:
        inputs = loader(target_id)
    except Exception as exc:  # unchecked external identity source
        raise TargetContextContractError(
            TARGET_CONTEXT_LOADER_RAISED,
            f"injected target context loader raised {type(exc).__name__}: {exc}",
        ) from exc
    if not isinstance(inputs, TargetContextInputs):
        raise TargetContextContractError(
            TARGET_CONTEXT_LOADER_CONTRACT,
            "injected target context loader must return TargetContextInputs",
        )
    if inputs.target_id != target_id:
        raise TargetContextContractError(
            TARGET_CONTEXT_IDENTITY_MISMATCH,
            f"loader returned target {inputs.target_id!r} for requested {target_id!r}",
        )
    context = create_target_scoring_context(inputs)
    try:
        acquired = registry.acquire(context)
    except ExternalScoringContextMixError as exc:
        raise TargetContextContractError(
            TARGET_CONTEXT_MIXING,
            "target already has a different shared context; refusing to mix "
            f"identity for {target_id!r}",
        ) from exc
    return TargetContextBuildResult(
        context=acquired,
        reused=acquired is not context,
        loader_called=True,
        inputs_sha256=inputs.identity_sha256,
    )
