"""Zero-PyTorch NumPy-compatible molecular model, validation, and serialization."""

from __future__ import annotations

from .models import (
    _ATOMIC_NUMBER_BY_SYMBOL,
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    UnitCell,
    atomic_number_for_element,
)
from .serialization import (
    CanonicalSerializationError,
    canonical_coordinates_sha256,
    canonical_json_bytes,
    canonical_system_document,
    canonical_system_json_bytes,
    canonical_system_sha256,
    canonical_topology_sha256,
)
from .validation import (
    MolecularValidationError,
    ValidationIssue,
    ValidationReport,
    require_valid_all_atom_system,
    validate_all_atom_system,
)


def molecular_types_for(system: object):
    """Return the matching models module for a NumPy or Torch AllAtomSystem."""
    if type(system).__module__ == "betelgeuze_engine_v2.molecular.models":
        from betelgeuze_engine_v2.molecular import models as torch_models
        return torch_models
    from . import models as numpy_models
    return numpy_models


__all__ = [
    "_ATOMIC_NUMBER_BY_SYMBOL",
    "AllAtomSystem",
    "Atom",
    "Bond",
    "CanonicalSerializationError",
    "Chain",
    "MolecularValidationError",
    "Residue",
    "StructureProvenance",
    "UnitCell",
    "ValidationIssue",
    "ValidationReport",
    "canonical_coordinates_sha256",
    "canonical_json_bytes",
    "canonical_system_document",
    "canonical_system_json_bytes",
    "canonical_system_sha256",
    "canonical_topology_sha256",
    "molecular_types_for",
    "require_valid_all_atom_system",
    "validate_all_atom_system",
]
