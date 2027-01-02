"""Independent P0 pose-validity diagnostics.

This module is a diagnostic-only supplement to the V7 validity and contact
contracts.  It deliberately does not monkeypatch, wrap, or change the existing
docking pipeline and it never claims PoseBusters equivalence.  Every metric is
computed from caller-supplied coordinates, element symbols, and optional role
labels; no element, topology, protonation, or water inference is performed.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping as _ABCMapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
import hashlib
import json
import math
import os
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Sequence

import numpy as np

from .stereochemistry import (
    StereochemistryCheckError,
    build_rdkit_molecule_from_system,
    check_stereochemistry_3d,
    validate_pose_against_reference,
)
from betelgeuze_engine_v2._array_backend import is_torch_tensor, to_numpy

_RECEPTOR_PREP_CACHE: OrderedDict[tuple[object, ...], tuple[object, ...]] = OrderedDict()
_RECEPTOR_CELL_CACHE: OrderedDict[tuple[str, float], dict[tuple[int, int, int], tuple[int, ...]]] = OrderedDict()
_RECEPTOR_CELL_KEYS_CACHE: OrderedDict[tuple[object, ...], np.ndarray] = OrderedDict()
_RECEPTOR_NEIGHBOR_CACHE: OrderedDict[tuple[object, ...], dict[tuple[int, int, int], np.ndarray]] = OrderedDict()
_DIAGNOSTIC_CACHE_MAX = 8
_DIAGNOSTIC_CACHE_LOCK = RLock()
_COORDINATE_DIGEST_CACHE: OrderedDict[tuple[object, ...], str] = OrderedDict()
_COORDINATE_DIGEST_CACHE_MAX = 1024
_POSEBUSTERS_RECEPTOR_CACHE: OrderedDict[tuple[object, ...], tuple[np.ndarray, np.ndarray]] = OrderedDict()
_POSEBUSTERS_RECEPTOR_CACHE_MAX = 32
_INTERNAL_DG_TOPOLOGY_CACHE: OrderedDict[tuple[object, ...], dict[str, object]] = OrderedDict()
_INTERNAL_DG_TOPOLOGY_CACHE_MAX = 256
_FLAT_SYSTEM_MATCHES_CACHE: OrderedDict[
    tuple[object, ...], tuple[tuple[int, ...], ...]
] = OrderedDict()
_FLAT_SYSTEM_MATCHES_CACHE_MAX = 256
_INTERNAL_DG_BOUND_MATRIX_PARAMS: Mapping[str, object] = MappingProxyType(
    {
        "set15bounds": True,
        "scaleVDW": True,
        "doTriangleSmoothing": True,
        "useMacrocycle14config": False,
    }
)
INTERNAL_DG_CLASH_THRESHOLD = 0.30
INTERNAL_DG_CLASH_RULE = (
    "posebusters_redock_dg_lower_bound_bound_percent_error_lt_-0.30_"
    "heavy_ignore_hydrogens_nonbonded_nonangle"
)
FLAT_SYSTEM_SMARTS: dict[str, str] = {
    "aromatic_5_membered_rings_sp2": (
        "[ar5^2]1[ar5^2][ar5^2][ar5^2][ar5^2]1"
    ),
    "aromatic_6_membered_rings_sp2": (
        "[ar6^2]1[ar6^2][ar6^2][ar6^2][ar6^2][ar6^2]1"
    ),
    "trigonal_planar_double_bonds": (
        "[C;X3;^2](*)(*)=[C;X3;^2](*)(*)"
    ),
}
FLAT_SYSTEM_THRESHOLD_ANGSTROM = 0.25
FLAT_SYSTEM_RULE = "posebusters_flat_systems_svd_max_abs_distance_le_0.25A"


def _tensor_bytes_sha256(tensor: Any) -> str:
    return hashlib.sha256(
        to_numpy(tensor, dtype=np.float64).tobytes()
    ).hexdigest()


P0_VALIDITY_SCHEMA_ID = "betelgeuze.docking.p0_pose_validity/1.0.0"
P0_CONFIG_SCHEMA_ID = "betelgeuze.docking.p0_pose_validity_config/1.0.0"
P0_COORDINATE_IDENTITY_SCHEMA_ID = "betelgeuze.docking.p0_coordinate_identity/1.0.0"
P0_POSE_PAIR_IDENTITY_SCHEMA_ID = "betelgeuze.docking.p0_pose_pair_identity/1.0.0"
P0_RADIUS_POLICY_ID = "p0.vdw.bondi_alvarez_common_bioelements_subset/1.0.0"
P0_RADII_TABLE_ID = "p0.radii.bondi_alvarez_common_bioelements_subset/1.1.0"
P0_SPARSE_ALGORITHM_ID = "p0.sparse_cell_map.chebyshev_neighborhood/1.0.0"
P0_BRUTEFORCE_ALGORITHM_ID = "p0.bruteforce_full_pair/1.0.0"

HARD_MAX_LIGAND_ATOMS = 512
HARD_MAX_RECEPTOR_ATOMS = 100_000
HARD_MAX_LIGAND_PAIR_CHECKS = 2_000_000
HARD_MAX_RECEPTOR_CANDIDATE_PAIRS = 4_000_000
HARD_MAX_REPORTED_PAIRS = 1024

DEFAULT_SEVERE_OVERLAP_SCALE = 0.55
DEFAULT_CONTACT_CUTOFF_ANGSTROM = 4.0
DEFAULT_CELL_SIZE_ANGSTROM = 3.5

DEFAULT_RADII_ANGSTROM: Mapping[str, float] = MappingProxyType(
    {
        "H": 1.20,
        "C": 1.70,
        "N": 1.55,
        "O": 1.52,
        "F": 1.47,
        "P": 1.80,
        "S": 1.80,
        "CL": 1.75,
        "BR": 1.85,
        "I": 1.98,
        "NA": 2.27,
        "MG": 1.73,
        "CA": 2.31,
        "CO": 2.00,
        "ZN": 2.01,
        "FE": 2.00,
        "MN": 2.05,
        "CU": 2.00,
        "NI": 2.00,
        "K": 2.80,
        "CD": 2.20,
        "HG": 2.05,
        "B": 1.80,
        "SI": 2.10,
        "SE": 1.90,
    }
)
# Exact RDKit/PoseBusters 0.3.1 periodic-table vdW radii used by
# posebusters.modules.intermolecular_distance (radius_type="vdw",
# radius_scale=1.0, clash_cutoff=0.75, redock config).  Kept separate from the
# legacy P0 radii table so the legacy V7/P0 diagnostics are not silently
# changed.
POSEBUSTERS_VDW_RADII_ANGSTROM: Mapping[str, float] = MappingProxyType(
    {
        "H": 1.20,
        "C": 1.70,
        "N": 1.60,
        "O": 1.55,
        "F": 1.50,
        "P": 1.95,
        "S": 1.80,
        "CL": 1.80,
        "BR": 1.90,
        "I": 2.10,
        "NA": 2.40,
        "MG": 2.20,
        "CA": 2.40,
        "CO": 2.00,
        "ZN": 2.10,
        "FE": 2.05,
        "MN": 2.05,
        "CU": 2.00,
        "K": 2.80,
        "SE": 1.90,
        "B": 1.80,
        "SI": 2.10,
        "AS": 2.05,
        "LI": 2.20,
        "BE": 1.90,
        "RB": 2.90,
        "MO": 2.10,
        "CD": 2.20,
        "NI": 2.00,
        "AL": 2.10,
        "GA": 2.10,
        "HG": 2.05,
    }
)
POSEBUSTERS_CLASH_CUTOFF = 0.75
POSEBUSTERS_INORGANIC_COFACTOR_ELEMENTS = frozenset(
    {
        "LI", "BE", "NA", "MG", "CL", "K", "CA", "MN", "FE",
        "CO", "NI", "CU", "ZN", "BR", "RB", "MO", "CD", "HG",
    }
)
METAL_ELEMENTS = frozenset(
    {
        "NA", "MG", "CA", "CO", "ZN", "FE",
        "MN", "CU", "NI", "K", "CD", "HG",
    }
)
RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_ELEMENTS = frozenset(METAL_ELEMENTS)
RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_DIRECTION = (
    "ligand_h_to_receptor_metal_only"
)
RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT = True
RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT_DIRECTION = (
    "ligand_h_to_receptor_h_only"
)
HYDROGEN_ELEMENTS = frozenset({"H", "D"})
ALLOWED_HYDROGEN_POLICIES = frozenset({"include", "exclude"})
ALLOWED_WATER_POLICIES = frozenset({"vdw", "exclude"})
ALLOWED_METAL_POLICIES = frozenset({"vdw", "exclude", "reject"})
ALLOWED_COFACTOR_POLICIES = frozenset({"vdw", "exclude", "reject"})
ALLOWED_MAPPING_POLICIES = frozenset({"strict", "skip_unknown"})
ALLOWED_ALGORITHMS = frozenset({"sparse", "brute_force"})

# V7 reference constants, recorded for comparison only.  This module does not
# mutate the V7 defaults or reuse the V7 context as a mutable singleton.
V7_REFERENCE_DEFAULTS: Mapping[str, Any] = MappingProxyType(
    {
        "ligand_self_clash_angstrom": 0.75,
        "receptor_ligand_clash_angstrom": 0.80,
        "severe_overlap_scale": 0.55,
        "cell_size_angstrom": 3.5,
        "max_ligand_pair_checks": 250_000,
        "max_receptor_candidate_pairs": 1_000_000,
        "ligand_metal_support": False,
        "receptor_ion_proxy_elements": ("NA", "MG", "CA", "CO", "ZN", "FE"),
    }
)

_ROLE_SEPARATOR = frozenset(".-_:/|,;()[]{} ")


class ValidityDiagnosticError(ValueError):
    """Typed, non-claiming diagnostic failure."""

    def __init__(self, code: str, message: str) -> None:
        self.code = str(code)
        self.message = str(message)
        super().__init__(f"{self.code}: {self.message}")


class ValidityCapError(ValidityDiagnosticError):
    """A documented compute or memory bound was exceeded."""

    def __init__(self, cap_name: str, limit: int, observed: int) -> None:
        self.cap_name = str(cap_name)
        self.limit = int(limit)
        self.observed = int(observed)
        super().__init__(
            "cap_exceeded",
            f"{self.cap_name} exceeded: limit={self.limit}, observed={self.observed}",
        )


def _canonical_sha256(value: object) -> str:
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=True,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise ValidityDiagnosticError(
            "noncanonical_identity",
            "diagnostic identity is not canonical JSON",
        ) from exc
    return hashlib.sha256(encoded).hexdigest()


def _jsonable(value: object) -> object:
    if isinstance(value, _ABCMapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _freeze(value: object) -> object:
    if isinstance(value, MappingProxyType):
        return value
    if isinstance(value, dict):
        return MappingProxyType(
            {str(key): _freeze(item) for key, item in value.items()}
        )
    if isinstance(value, _ABCMapping):
        return MappingProxyType(
            {str(key): _freeze(item) for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def evaluate_flat_systems_planarity(
    template_mol: Any,
    coordinates: Any,
    *,
    threshold_angstrom: float | None = None,
    chem: Any | None = None,
) -> dict[str, Any]:
    """PoseBusters-aligned SVD planarity check for aromatic/double-bond systems."""

    threshold = float(
        FLAT_SYSTEM_THRESHOLD_ANGSTROM
        if threshold_angstrom is None
        else threshold_angstrom
    )
    rule = str(FLAT_SYSTEM_RULE)
    result: dict[str, Any] = {
        "checked": False,
        "passed": None,
        "systems_checked": 0,
        "systems_passed": 0,
        "max_distance_angstrom": None,
        "threshold_angstrom": threshold,
        "rule": rule,
        "error": None,
    }
    try:
        if chem is None:
            try:
                from rdkit import Chem  # type: ignore[import-not-found]
            except Exception as exc:
                result["error"] = (
                    f"RDKit unavailable for flat-system planarity: "
                    f"{type(exc).__name__}: {exc}"
                )
                return result
        else:
            Chem = chem
        if template_mol is None:
            raise ValueError("template_mol is required for flat-system planarity")
        coords = to_numpy(coordinates, dtype=np.float64)
        if coords.ndim != 2 or int(coords.shape[1]) != 3:
            raise ValueError(
                f"coordinates must have shape [N,3], got {tuple(coords.shape)}"
            )
        if not bool(np.isfinite(coords).all()):
            raise ValueError("coordinates must be finite for flat-system planarity")
        atom_count = int(template_mol.GetNumAtoms())
        if atom_count != int(coords.shape[0]):
            raise ValueError(
                f"template atom count {atom_count} != coordinates atom count "
                f"{int(coords.shape[0])}"
            )
        atom_sig = tuple(
            (
                int(atom.GetAtomicNum()),
                int(atom.GetFormalCharge()),
                bool(atom.GetIsAromatic()),
                int(atom.GetHybridization()),
                int(atom.GetTotalNumHs()),
            )
            for atom in template_mol.GetAtoms()
        )
        bond_sig = tuple(
            sorted(
                (
                    min(int(bond.GetBeginAtomIdx()), int(bond.GetEndAtomIdx())),
                    max(int(bond.GetBeginAtomIdx()), int(bond.GetEndAtomIdx())),
                    int(round(float(bond.GetBondTypeAsDouble()) * 2.0)),
                    bool(bond.GetIsAromatic()),
                )
                for bond in template_mol.GetBonds()
            )
        )
        cache_key = (
            atom_count,
            atom_sig,
            bond_sig,
            tuple(sorted(FLAT_SYSTEM_SMARTS.items())),
        )
        groups: tuple[tuple[int, ...], ...] | None
        with _DIAGNOSTIC_CACHE_LOCK:
            groups = _FLAT_SYSTEM_MATCHES_CACHE.get(cache_key)
            if groups is not None:
                _FLAT_SYSTEM_MATCHES_CACHE.move_to_end(cache_key)
        if groups is None:
            collected: list[tuple[int, ...]] = []
            for name, smarts in FLAT_SYSTEM_SMARTS.items():
                pattern = Chem.MolFromSmarts(smarts)
                if pattern is None:
                    raise ValueError(
                        f"invalid flat-system SMARTS {name!r}: {smarts!r}"
                    )
                raw_matches = template_mol.GetSubstructMatches(pattern)
                for raw_group in raw_matches:
                    group = tuple(int(index) for index in raw_group)
                    if len(group) < 4:
                        raise ValueError(
                            f"flat-system match {name!r} has fewer than 4 atoms"
                        )
                    if any(index < 0 or index >= atom_count for index in group):
                        raise ValueError(
                            f"flat-system match {name!r} has an out-of-range index"
                        )
                    collected.append(group)
            groups = tuple(collected)
            with _DIAGNOSTIC_CACHE_LOCK:
                _FLAT_SYSTEM_MATCHES_CACHE[cache_key] = groups
                while (
                    len(_FLAT_SYSTEM_MATCHES_CACHE)
                    > _FLAT_SYSTEM_MATCHES_CACHE_MAX
                ):
                    _FLAT_SYSTEM_MATCHES_CACHE.popitem(last=False)
        distances: list[float] = []
        systems_passed = 0
        errors: list[str] = []
        for group in groups:
            points = coords[list(group)]
            centered = points - points.mean(axis=0, keepdims=True)
            try:
                _, _, vh = np.linalg.svd(centered, full_matrices=False)
                normal = vh[-1]
                max_abs_dev = float(
                    np.max(np.abs(centered @ normal))
                )
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
                continue
            if not math.isfinite(max_abs_dev):
                errors.append("non-finite flat-system planarity deviation")
                continue
            distances.append(max_abs_dev)
            if max_abs_dev <= threshold:
                systems_passed += 1
        parsed_error = "; ".join(errors) if errors else None
        return {
            "checked": True,
            "passed": bool(systems_passed == len(groups)),
            "systems_checked": len(groups),
            "systems_passed": systems_passed,
            "max_distance_angstrom": (
                float(max(distances)) if distances else None
            ),
            "threshold_angstrom": threshold,
            "rule": rule,
            "error": parsed_error,
        }
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result


def _exact_int(
    value: object,
    *,
    name: str,
    minimum: int,
    maximum: int,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidityDiagnosticError(
            "invalid_config",
            f"{name} must be an integer",
        )
    if value < minimum or value > maximum:
        raise ValidityDiagnosticError(
            "invalid_config",
            f"{name} must be in [{minimum}, {maximum}]",
        )
    return value


def _coords(
    value: object,
    *,
    name: str,
    require_nonempty: bool,
) -> np.ndarray:
    if is_torch_tensor(value):
        if not bool(value.is_floating_point()):
            raise ValidityDiagnosticError(
                "invalid_coordinates",
                f"{name} must be a floating-point tensor",
            )
        try:
            tensor = to_numpy(value, dtype=np.float64)
        except (TypeError, ValueError, RuntimeError) as exc:
            raise ValidityDiagnosticError(
                "invalid_coordinates",
                f"{name} is not convertible to coordinates",
            ) from exc
    else:
        try:
            tensor = np.ascontiguousarray(np.asarray(value, dtype=np.float64))
        except (TypeError, ValueError, RuntimeError) as exc:
            raise ValidityDiagnosticError(
                "invalid_coordinates",
                f"{name} is not convertible to coordinates",
            ) from exc
    if int(tensor.ndim) != 2 or int(tensor.shape[-1]) != 3:
        raise ValidityDiagnosticError(
            "invalid_coordinates",
            f"{name} must have shape [N,3]",
        )
    if require_nonempty and int(tensor.shape[0]) < 1:
        raise ValidityDiagnosticError(
            "empty_coordinates",
            f"{name} must contain at least one coordinate",
        )
    if not bool(np.isfinite(tensor).all()):
        raise ValidityDiagnosticError(
            "non_finite_coordinates",
            f"{name} must contain finite coordinates",
        )
    return np.ascontiguousarray(tensor, dtype=np.float64).copy(order="C")


def _normalize_element_text(value: object, *, name: str) -> str:
    if not isinstance(value, str):
        raise ValidityDiagnosticError(
            "invalid_element",
            f"{name} must be a string element symbol",
        )
    text = value.strip().upper()
    if not text:
        raise ValidityDiagnosticError(
            "invalid_element",
            f"{name} must be non-empty",
        )
    return text


def _normalize_role(value: object, *, name: str) -> str:
    if not isinstance(value, str):
        raise ValidityDiagnosticError(
            "invalid_role",
            f"{name} must be a string role label",
        )
    text = value.strip().lower()
    if not text:
        raise ValidityDiagnosticError(
            "invalid_role",
            f"{name} must be non-empty",
        )
    return text


@lru_cache(maxsize=4096)
def _role_tokens(role: str) -> frozenset[str]:
    return frozenset(
        token
        for token in "".join(
            character if character not in _ROLE_SEPARATOR else " "
            for character in role.lower()
        ).split()
        if token
    )


@lru_cache(maxsize=4096)
def _contains_water_role(role: str) -> bool:
    tokens = _role_tokens(role)
    return "water" in tokens or "hoh" in tokens or "solvent" in tokens


@lru_cache(maxsize=4096)
def _contains_cofactor_role(role: str) -> bool:
    tokens = _role_tokens(role)
    return "cofactor" in tokens or "cofactors" in tokens


@dataclass(frozen=True)
class CoordinateIdentity:
    """Identity of exact float64 coordinate values in input order."""

    schema_id: str
    coordinates_sha256: str
    shape: tuple[int, int]
    finite: bool
    dtype: str

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_id": self.schema_id,
            "coordinates_sha256": self.coordinates_sha256,
            "shape": list(self.shape),
            "finite": self.finite,
            "dtype": self.dtype,
        }


@dataclass(frozen=True)
class CoordinateIdentityDiagnostic:
    """Coordinate identity diagnostic with an explicit pose-pair digest."""

    schema_id: str
    ligand: CoordinateIdentity
    receptor: CoordinateIdentity | None
    pose_pair_sha256: str
    scope: str = "exact_float64_cpu_values_in_input_order"
    claim_safe: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_id": self.schema_id,
            "ligand": self.ligand.to_dict(),
            "receptor": (
                None if self.receptor is None else self.receptor.to_dict()
            ),
            "pose_pair_sha256": self.pose_pair_sha256,
            "scope": self.scope,
            "claim_safe": False,
        }


def _coordinate_identity_tensor(
    tensor: Any,
    *,
    schema_id: str,
) -> CoordinateIdentity:
    normalized = _coords(tensor, name="coordinates", require_nonempty=False)
    # Exact float64 values are the identity input.  Cache the slow canonical
    # JSON/hex digest by content hash (never by Python id()) so the static
    # receptor digest is computed once per complex across a 32/64-pose loop.
    cache_key = (
        str(schema_id),
        (int(normalized.shape[0]), 3),
        _tensor_bytes_sha256(normalized),
    )
    with _DIAGNOSTIC_CACHE_LOCK:
        digest = _COORDINATE_DIGEST_CACHE.get(cache_key)
        if digest is not None:
            _COORDINATE_DIGEST_CACHE.move_to_end(cache_key)
    if digest is None:
        values_hex = [
            float(item).hex() for item in normalized.reshape(-1).tolist()
        ]
        shape_json = "[" + ",".join(str(int(size)) for size in normalized.shape) + "]"
        payload = (
            "{\"schema_id\":"
            + json.dumps(str(schema_id), ensure_ascii=True)
            + ",\"shape\":"
            + shape_json
            + ",\"values_hex\":["
            + ",".join('"' + item + '"' for item in values_hex)
            + "]}"
        )
        digest = hashlib.sha256(payload.encode("ascii")).hexdigest()
        with _DIAGNOSTIC_CACHE_LOCK:
            _COORDINATE_DIGEST_CACHE[cache_key] = digest
            while len(_COORDINATE_DIGEST_CACHE) > _COORDINATE_DIGEST_CACHE_MAX:
                _COORDINATE_DIGEST_CACHE.popitem(last=False)
    return CoordinateIdentity(
        schema_id=str(schema_id),
        coordinates_sha256=digest,
        shape=(int(normalized.shape[0]), 3),
        finite=True,
        dtype="float64",
    )


def coordinate_identity_sha256(
    coordinates: object,
    *,
    schema_id: str = P0_COORDINATE_IDENTITY_SCHEMA_ID,
) -> str:
    """Return an order-sensitive digest of exact float64 coordinate values."""

    tensor = _coords(coordinates, name="coordinates", require_nonempty=False)
    return _coordinate_identity_tensor(tensor, schema_id=schema_id).coordinates_sha256


def diagnose_coordinate_identity(
    ligand_coordinates: object,
    receptor_coordinates: object | None = None,
    *,
    schema_id: str = P0_COORDINATE_IDENTITY_SCHEMA_ID,
) -> CoordinateIdentityDiagnostic:
    """Build order-sensitive ligand/receptor identities without inference."""

    ligand = _coordinate_identity_tensor(
        _coords(ligand_coordinates, name="ligand_coordinates", require_nonempty=False),
        schema_id=schema_id,
    )
    receptor: CoordinateIdentity | None = None
    if receptor_coordinates is not None:
        receptor = _coordinate_identity_tensor(
            _coords(
                receptor_coordinates,
                name="receptor_coordinates",
                require_nonempty=False,
            ),
            schema_id=schema_id,
        )
    pair_digest = _canonical_sha256(
        {
            "schema_id": P0_POSE_PAIR_IDENTITY_SCHEMA_ID,
            "ligand": ligand.to_dict(),
            "receptor": None if receptor is None else receptor.to_dict(),
        }
    )
    return CoordinateIdentityDiagnostic(
        schema_id=schema_id,
        ligand=ligand,
        receptor=receptor,
        pose_pair_sha256=pair_digest,
    )


@dataclass(frozen=True)
class RadiusPolicy:
    """Explicit radius, unit, and atom-inclusion policy for diagnostics.

    Defaults retain the V7 radii subset and severe-overlap scale, but this
    object is independent and never mutates the V7 policy.  Water, cofactor,
    hydrogen, and metal handling is explicit and must be selected by the
    caller; it is not inferred from PDB residue names.
    """

    policy_id: str = P0_RADIUS_POLICY_ID
    radii_table_id: str = P0_RADII_TABLE_ID
    units: str = "angstrom"
    radii_angstrom: Mapping[str, float] = field(
        default_factory=lambda: dict(DEFAULT_RADII_ANGSTROM)
    )
    hydrogen_policy: str = "include"
    water_policy: str = "vdw"
    metal_policy: str = "vdw"
    cofactor_policy: str = "vdw"
    mapping_policy: str = "strict"
    element_aliases: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.policy_id, str) or not self.policy_id.strip():
            raise ValidityDiagnosticError(
                "invalid_policy",
                "policy_id must be non-empty",
            )
        if not isinstance(self.radii_table_id, str) or not self.radii_table_id.strip():
            raise ValidityDiagnosticError(
                "invalid_policy",
                "radii_table_id must be non-empty",
            )
        if self.units != "angstrom":
            raise ValidityDiagnosticError(
                "unsupported_units",
                "only angstrom is supported; implicit unit conversion is forbidden",
            )
        for name, value, allowed in (
            ("hydrogen_policy", self.hydrogen_policy, ALLOWED_HYDROGEN_POLICIES),
            ("water_policy", self.water_policy, ALLOWED_WATER_POLICIES),
            ("metal_policy", self.metal_policy, ALLOWED_METAL_POLICIES),
            ("cofactor_policy", self.cofactor_policy, ALLOWED_COFACTOR_POLICIES),
            ("mapping_policy", self.mapping_policy, ALLOWED_MAPPING_POLICIES),
        ):
            if value not in allowed:
                raise ValidityDiagnosticError(
                    "invalid_policy",
                    f"{name} must be one of {sorted(allowed)}",
                )
        radii: dict[str, float] = {}
        for key, raw in dict(self.radii_angstrom).items():
            symbol = _normalize_element_text(key, name="radii_angstrom key")
            radius = float(raw)
            if not math.isfinite(radius) or radius <= 0.0:
                raise ValidityDiagnosticError(
                    "invalid_policy",
                    f"radius for {symbol} must be finite and positive",
                )
            if symbol in radii:
                raise ValidityDiagnosticError(
                    "invalid_policy",
                    f"duplicate radius after normalization for {symbol}",
                )
            radii[symbol] = radius
        if not radii:
            raise ValidityDiagnosticError(
                "invalid_policy",
                "at least one radius is required",
            )
        aliases: dict[str, str] = {}
        for raw_key, raw_value in dict(self.element_aliases).items():
            key = _normalize_element_text(raw_key, name="element_aliases key")
            value = _normalize_element_text(
                raw_value,
                name="element_aliases value",
            )
            if key in aliases:
                raise ValidityDiagnosticError(
                    "invalid_policy",
                    f"duplicate element alias for {key}",
                )
            aliases[key] = value
        object.__setattr__(self, "radii_angstrom", MappingProxyType(radii))
        object.__setattr__(self, "element_aliases", MappingProxyType(aliases))

    @property
    def max_radius_angstrom(self) -> float:
        return float(max(self.radii_angstrom.values()))

    def canonical_symbol(self, value: object, *, name: str = "element") -> str:
        symbol = _normalize_element_text(value, name=name)
        return self.element_aliases.get(symbol, symbol)

    def radius(self, element: str) -> float:
        symbol = self.canonical_symbol(element, name="element")
        try:
            return float(self.radii_angstrom[symbol])
        except KeyError as exc:
            if symbol == "D" and "H" in self.radii_angstrom:
                return float(self.radii_angstrom["H"])
            raise ValidityDiagnosticError(
                "unsupported_element",
                f"unsupported element {symbol!r}",
            ) from exc

    def _body(self) -> dict[str, object]:
        return {
            "schema_id": "betelgeuze.docking.p0_radius_policy/1.0.0",
            "policy_id": self.policy_id,
            "radii_table_id": self.radii_table_id,
            "units": self.units,
            "radii_angstrom": dict(self.radii_angstrom),
            "radii_angstrom_binary64_hex": {
                element: radius.hex()
                for element, radius in sorted(self.radii_angstrom.items())
            },
            "hydrogen_policy": self.hydrogen_policy,
            "water_policy": self.water_policy,
            "metal_policy": self.metal_policy,
            "cofactor_policy": self.cofactor_policy,
            "mapping_policy": self.mapping_policy,
            "element_aliases": dict(self.element_aliases),
            "ligand_hydrogen_receptor_metal_clash_exempt": True,
            "ligand_hydrogen_receptor_metal_clash_exempt_direction": (
                RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_DIRECTION
            ),
            "ligand_hydrogen_receptor_metal_clash_exempt_elements": sorted(
                RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_ELEMENTS
            ),
            "ligand_hydrogen_receptor_hydrogen_clash_exempt": bool(
                RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT
            ),
            "ligand_hydrogen_receptor_hydrogen_clash_exempt_direction": (
                RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT_DIRECTION
            ),
        }

    @property
    def fingerprint_sha256(self) -> str:
        return _canonical_sha256(self._body())

    def to_dict(self) -> dict[str, object]:
        return {**self._body(), "fingerprint_sha256": self.fingerprint_sha256}


@dataclass(frozen=True)
class ValidityDiagnosticConfig:
    """Bounded configuration for P0 validity diagnostics."""

    radius_policy: RadiusPolicy = field(default_factory=RadiusPolicy)
    severe_overlap_scale: float = DEFAULT_SEVERE_OVERLAP_SCALE
    contact_cutoff_angstrom: float = DEFAULT_CONTACT_CUTOFF_ANGSTROM
    cell_size_angstrom: float = DEFAULT_CELL_SIZE_ANGSTROM
    max_ligand_atoms: int = HARD_MAX_LIGAND_ATOMS
    max_receptor_atoms: int = HARD_MAX_RECEPTOR_ATOMS
    max_ligand_pair_checks: int = 250_000
    max_receptor_candidate_pairs: int = 1_000_000
    max_reported_pairs: int = 128

    def __post_init__(self) -> None:
        if not isinstance(self.radius_policy, RadiusPolicy):
            raise ValidityDiagnosticError(
                "invalid_config",
                "radius_policy must be a RadiusPolicy",
            )
        scale = float(self.severe_overlap_scale)
        if not math.isfinite(scale) or not 0.1 <= scale <= 1.0:
            raise ValidityDiagnosticError(
                "invalid_config",
                "severe_overlap_scale must be finite and in [0.1,1.0]",
            )
        cutoff = float(self.contact_cutoff_angstrom)
        if not math.isfinite(cutoff) or not 0.1 <= cutoff <= 10.0:
            raise ValidityDiagnosticError(
                "invalid_config",
                "contact_cutoff_angstrom must be finite and in [0.1,10.0]",
            )
        cell_size = float(self.cell_size_angstrom)
        if not math.isfinite(cell_size) or not 0.5 <= cell_size <= 10.0:
            raise ValidityDiagnosticError(
                "invalid_config",
                "cell_size_angstrom must be finite and in [0.5,10.0]",
            )
        required_cell = (
            2.0 * self.radius_policy.max_radius_angstrom * scale
        )
        if cell_size + 1.0e-12 < required_cell:
            raise ValidityDiagnosticError(
                "invalid_config",
                "cell_size_angstrom must cover the maximum severe-overlap cutoff",
            )
        ligand_atoms = _exact_int(
            self.max_ligand_atoms,
            name="max_ligand_atoms",
            minimum=1,
            maximum=HARD_MAX_LIGAND_ATOMS,
        )
        receptor_atoms = _exact_int(
            self.max_receptor_atoms,
            name="max_receptor_atoms",
            minimum=1,
            maximum=HARD_MAX_RECEPTOR_ATOMS,
        )
        ligand_pairs = _exact_int(
            self.max_ligand_pair_checks,
            name="max_ligand_pair_checks",
            minimum=0,
            maximum=HARD_MAX_LIGAND_PAIR_CHECKS,
        )
        receptor_pairs = _exact_int(
            self.max_receptor_candidate_pairs,
            name="max_receptor_candidate_pairs",
            minimum=0,
            maximum=HARD_MAX_RECEPTOR_CANDIDATE_PAIRS,
        )
        reported = _exact_int(
            self.max_reported_pairs,
            name="max_reported_pairs",
            minimum=0,
            maximum=HARD_MAX_REPORTED_PAIRS,
        )
        object.__setattr__(self, "severe_overlap_scale", scale)
        object.__setattr__(self, "contact_cutoff_angstrom", cutoff)
        object.__setattr__(self, "cell_size_angstrom", cell_size)
        object.__setattr__(self, "max_ligand_atoms", ligand_atoms)
        object.__setattr__(self, "max_receptor_atoms", receptor_atoms)
        object.__setattr__(self, "max_ligand_pair_checks", ligand_pairs)
        object.__setattr__(
            self,
            "max_receptor_candidate_pairs",
            receptor_pairs,
        )
        object.__setattr__(self, "max_reported_pairs", reported)

    @property
    def scan_radius_angstrom(self) -> float:
        # Any pair with nonzero vdW overlap is closer than 2 * max_radius.
        # Contact counting can extend farther.
        return max(
            2.0 * self.radius_policy.max_radius_angstrom,
            self.contact_cutoff_angstrom,
        )

    @property
    def neighbor_cell_radius(self) -> int:
        return int(
            math.floor(
                self.scan_radius_angstrom / self.cell_size_angstrom
            )
        ) + 1

    def _body(self) -> dict[str, object]:
        return {
            "schema_id": P0_CONFIG_SCHEMA_ID,
            "radius_policy_sha256": self.radius_policy.fingerprint_sha256,
            "severe_overlap_scale_binary64_hex": self.severe_overlap_scale.hex(),
            "contact_cutoff_angstrom_binary64_hex": (
                self.contact_cutoff_angstrom.hex()
            ),
            "cell_size_angstrom_binary64_hex": self.cell_size_angstrom.hex(),
            "max_ligand_atoms": self.max_ligand_atoms,
            "max_receptor_atoms": self.max_receptor_atoms,
            "max_ligand_pair_checks": self.max_ligand_pair_checks,
            "max_receptor_candidate_pairs": self.max_receptor_candidate_pairs,
            "max_reported_pairs": self.max_reported_pairs,
            "ligand_hydrogen_receptor_metal_clash_exempt": True,
            "ligand_hydrogen_receptor_metal_clash_exempt_direction": (
                RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_DIRECTION
            ),
            "ligand_hydrogen_receptor_metal_clash_exempt_elements": sorted(
                RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_ELEMENTS
            ),
            "ligand_hydrogen_receptor_hydrogen_clash_exempt": bool(
                RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT
            ),
            "ligand_hydrogen_receptor_hydrogen_clash_exempt_direction": (
                RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT_DIRECTION
            ),
            "flatness_threshold_angstrom": float(
                FLAT_SYSTEM_THRESHOLD_ANGSTROM
            ),
            "flatness_rule": str(FLAT_SYSTEM_RULE),
        }

    @property
    def fingerprint_sha256(self) -> str:
        return _canonical_sha256(self._body())

    def to_dict(self) -> dict[str, object]:
        return {
            **self._body(),
            "radius_policy": self.radius_policy.to_dict(),
            "fingerprint_sha256": self.fingerprint_sha256,
        }


@dataclass(frozen=True)
class ClashPair:
    scope: str
    first_index: int
    second_index: int
    first_element: str
    second_element: str
    first_role: str
    second_role: str
    distance_angstrom: float
    vdw_distance_ratio: float
    overlap_angstrom: float
    severity: float

    def to_dict(self) -> dict[str, object]:
        return {
            "scope": self.scope,
            "first_index": self.first_index,
            "second_index": self.second_index,
            "first_element": self.first_element,
            "second_element": self.second_element,
            "first_role": self.first_role,
            "second_role": self.second_role,
            "distance_angstrom": self.distance_angstrom,
            "vdw_distance_ratio": self.vdw_distance_ratio,
            "overlap_angstrom": self.overlap_angstrom,
            "severity": self.severity,
        }


@dataclass(frozen=True)
class _PreparedContext:
    ligand_coordinates: Any
    ligand_elements: tuple[str, ...]
    ligand_roles: tuple[str, ...]
    ligand_original_indices: tuple[int, ...]
    ligand_radii: Any
    ligand_excluded_matrix: Any
    ligand_excluded_pairs: frozenset[tuple[int, int]]
    ligand_ligand_full_pair_count: int
    ligand_role_ids: Any
    ligand_role_labels: tuple[str, ...]
    receptor_coordinates: Any | None
    receptor_elements: tuple[str, ...]
    receptor_roles: tuple[str, ...]
    receptor_original_indices: tuple[int, ...]
    receptor_radii: Any | None
    receptor_role_ids: Any | None
    receptor_role_labels: tuple[str, ...]
    receptor_ligand_full_pair_count: int
    skipped_atom_counts: Mapping[str, Mapping[str, int]]


def _normalize_pairs(
    values: Sequence[tuple[int, int]],
    *,
    atom_count: int,
    name: str,
) -> set[tuple[int, int]]:
    normalized: set[tuple[int, int]] = set()
    for row in values:
        try:
            first_raw, second_raw = row
            first = int(first_raw)
            second = int(second_raw)
        except (TypeError, ValueError) as exc:
            raise ValidityDiagnosticError(
                "invalid_excluded_pairs",
                f"{name} must contain integer index pairs",
            ) from exc
        if (
            isinstance(first_raw, bool)
            or isinstance(second_raw, bool)
            or first < 0
            or second < 0
            or first >= atom_count
            or second >= atom_count
            or first == second
        ):
            raise ValidityDiagnosticError(
                "invalid_excluded_pairs",
                f"{name} references invalid atom indices",
            )
        normalized.add(tuple(sorted((first, second))))
    return normalized


def _collect_roles(
    values: Sequence[str] | None,
    *,
    count: int,
    default: str,
    name: str,
) -> tuple[str, ...]:
    if values is None:
        return tuple(default for _ in range(count))
    if len(values) != count:
        raise ValidityDiagnosticError(
            "role_count_mismatch",
            f"{name} must have the same length as coordinates",
        )
    return tuple(
        _normalize_role(item, name=f"{name}[{index}]")
        for index, item in enumerate(values)
    )


def _collect_elements(
    values: Sequence[str] | None,
    *,
    count: int,
    name: str,
) -> tuple[object, ...]:
    if values is None:
        raise ValidityDiagnosticError(
            "element_count_mismatch",
            f"{name} is required",
        )
    if len(values) != count:
        raise ValidityDiagnosticError(
            "element_count_mismatch",
            f"{name} must have the same length as coordinates",
        )
    return tuple(values)


def _filter_atoms(
    raw_elements: Sequence[object],
    roles: Sequence[str],
    *,
    side: str,
    policy: RadiusPolicy,
) -> tuple[
    tuple[int, ...],
    tuple[str, ...],
    tuple[str, ...],
    dict[str, int],
]:
    active_indices: list[int] = []
    active_elements: list[str] = []
    active_roles: list[str] = []
    skipped: dict[str, int] = {}
    for index, (raw_element, role) in enumerate(zip(raw_elements, roles)):
        symbol = policy.canonical_symbol(
            raw_element,
            name=f"{side}_elements[{index}]",
        )
        reason: str | None = None
        if symbol in HYDROGEN_ELEMENTS and policy.hydrogen_policy == "exclude":
            reason = "hydrogen_policy"
        if reason is None and _contains_water_role(role) and policy.water_policy == "exclude":
            reason = "water_policy"
        if reason is None and _contains_cofactor_role(role):
            if policy.cofactor_policy == "exclude":
                reason = "cofactor_policy"
            elif policy.cofactor_policy == "reject":
                raise ValidityDiagnosticError(
                    "cofactor_not_allowed",
                    f"{side} atom {index} has role {role!r} "
                    "and cofactor_policy is reject",
                )
        if reason is None and symbol in METAL_ELEMENTS:
            if policy.metal_policy == "exclude":
                reason = "metal_policy"
            elif policy.metal_policy == "reject":
                raise ValidityDiagnosticError(
                    "metal_not_allowed",
                    f"{side} atom {index} is metal {symbol} "
                    "and metal_policy is reject",
                )
        has_radius = symbol in policy.radii_angstrom or (
            symbol == "D" and "H" in policy.radii_angstrom
        )
        if reason is None and not has_radius:
            if policy.mapping_policy == "strict":
                raise ValidityDiagnosticError(
                    "unsupported_element",
                    f"{side} atom {index} has unsupported element {symbol!r}",
                )
            reason = "unknown_element"
        if reason is not None:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        if not has_radius:
            raise ValidityDiagnosticError(
                "unsupported_element",
                f"{side} atom {index} has unsupported element {symbol!r}",
            )
        active_indices.append(index)
        active_elements.append(symbol)
        active_roles.append(role)
    return (
        tuple(active_indices),
        tuple(active_elements),
        tuple(active_roles),
        skipped,
    )


def _role_ids(roles: Sequence[str]) -> tuple[np.ndarray, tuple[str, ...]]:
    labels = tuple(sorted(set(roles)))
    index = {label: position for position, label in enumerate(labels)}
    ids = np.asarray(
        [index[role] for role in roles],
        dtype=np.int64,
    )
    return ids, labels


def _prepare_context(
    ligand_coordinates: object,
    ligand_elements: Sequence[str] | None,
    ligand_roles: Sequence[str] | None,
    receptor_coordinates: object | None,
    receptor_elements: Sequence[str] | None,
    receptor_roles: Sequence[str] | None,
    excluded_nonbonded_pairs: Sequence[tuple[int, int]],
    bond_pairs: Sequence[tuple[int, int]],
    config: ValidityDiagnosticConfig,
) -> _PreparedContext:
    ligand_tensor = _coords(
        ligand_coordinates,
        name="ligand_coordinates",
        require_nonempty=True,
    )
    ligand_count = int(ligand_tensor.shape[0])
    if ligand_count > config.max_ligand_atoms:
        raise ValidityCapError(
            "max_ligand_atoms",
            config.max_ligand_atoms,
            ligand_count,
        )
    raw_ligand_elements = _collect_elements(
        ligand_elements,
        count=ligand_count,
        name="ligand_elements",
    )
    ligand_roles_input = _collect_roles(
        ligand_roles,
        count=ligand_count,
        default="ligand",
        name="ligand_roles",
    )
    normalized_excluded = _normalize_pairs(
        tuple(excluded_nonbonded_pairs) + tuple(bond_pairs),
        atom_count=ligand_count,
        name="ligand excluded_pairs",
    )
    (
        ligand_active,
        ligand_active_elements,
        ligand_active_roles,
        ligand_skipped,
    ) = _filter_atoms(
        raw_ligand_elements,
        ligand_roles_input,
        side="ligand",
        policy=config.radius_policy,
    )
    if not ligand_active:
        raise ValidityDiagnosticError(
            "no_active_ligand_atoms",
            "ligand atom policy removed every ligand atom",
        )
    active_position = {
        original: position
        for position, original in enumerate(ligand_active)
    }
    active_excluded_pairs = frozenset(
        (min(active_position[first], active_position[second]),
         max(active_position[first], active_position[second]))
        for first, second in normalized_excluded
        if first in active_position and second in active_position
    )
    active_ligand_count = len(ligand_active)
    excluded_matrix = np.zeros(
        (active_ligand_count, active_ligand_count),
        dtype=bool,
    )
    for first, second in active_excluded_pairs:
        excluded_matrix[first, second] = True
        excluded_matrix[second, first] = True
    ligand_full_pairs = (
        active_ligand_count * (active_ligand_count - 1) // 2
        - len(active_excluded_pairs)
    )
    ligand_coordinates_active = ligand_tensor[
        np.asarray(ligand_active, dtype=np.int64)
    ]
    ligand_radii = np.asarray(
        [
            config.radius_policy.radius(element)
            for element in ligand_active_elements
        ],
        dtype=np.float64,
    )
    ligand_role_ids, ligand_role_labels = _role_ids(ligand_active_roles)

    skipped: dict[str, dict[str, int]] = {}
    if ligand_skipped:
        skipped["ligand"] = ligand_skipped

    receptor_coordinates_active: Any | None = None
    receptor_active_elements: tuple[str, ...] = ()
    receptor_active_roles: tuple[str, ...] = ()
    receptor_active_indices: tuple[int, ...] = ()
    receptor_radii: Any | None = None
    receptor_role_ids: Any | None = None
    receptor_role_labels: tuple[str, ...] = ()
    receptor_full_pairs = 0

    if receptor_coordinates is None:
        if receptor_elements is not None and len(receptor_elements) > 0:
            raise ValidityDiagnosticError(
                "element_count_mismatch",
                "receptor_elements must be empty when receptor_coordinates is None",
            )
        if receptor_roles is not None and len(receptor_roles) > 0:
            raise ValidityDiagnosticError(
                "role_count_mismatch",
                "receptor_roles must be empty when receptor_coordinates is None",
            )

    if receptor_coordinates is not None:
        receptor_tensor = _coords(
            receptor_coordinates,
            name="receptor_coordinates",
            require_nonempty=True,
        )
        receptor_count = int(receptor_tensor.shape[0])
        if receptor_count > config.max_receptor_atoms:
            raise ValidityCapError(
                "max_receptor_atoms",
                config.max_receptor_atoms,
                receptor_count,
            )
        rec_elements_key = (
            tuple(receptor_elements) if receptor_elements is not None else None
        )
        rec_roles_key = (
            tuple(receptor_roles) if receptor_roles is not None else None
        )
        rec_cache_key: tuple[object, ...] | None = None
        if rec_elements_key is not None and len(rec_elements_key) == receptor_count:
            rec_cache_key = (
                _tensor_bytes_sha256(receptor_tensor),
                rec_elements_key,
                rec_roles_key,
                config.radius_policy.fingerprint_sha256,
            )
        cached_rec = None
        if rec_cache_key is not None:
            with _DIAGNOSTIC_CACHE_LOCK:
                cached_rec = _RECEPTOR_PREP_CACHE.get(rec_cache_key)
                if cached_rec is not None:
                    _RECEPTOR_PREP_CACHE.move_to_end(rec_cache_key)
        if cached_rec is not None:
            (
                receptor_active,
                receptor_active_elements,
                receptor_active_roles,
                receptor_skipped,
                receptor_coordinates_active,
                receptor_radii,
                receptor_role_ids,
                receptor_role_labels,
            ) = cached_rec  # type: ignore[misc]
        else:
            raw_receptor_elements = _collect_elements(
                receptor_elements,
                count=receptor_count,
                name="receptor_elements",
            )
            receptor_roles_input = _collect_roles(
                receptor_roles,
                count=receptor_count,
                default="receptor",
                name="receptor_roles",
            )
            (
                receptor_active,
                receptor_active_elements,
                receptor_active_roles,
                receptor_skipped,
            ) = _filter_atoms(
                raw_receptor_elements,
                receptor_roles_input,
                side="receptor",
                policy=config.radius_policy,
            )
            if not receptor_active:
                raise ValidityDiagnosticError(
                    "no_active_receptor_atoms",
                    "receptor atom policy removed every receptor atom",
                )
            receptor_coordinates_active = receptor_tensor[
                np.asarray(receptor_active, dtype=np.int64)
            ]
            receptor_radii = np.asarray(
                [
                    config.radius_policy.radius(element)
                    for element in receptor_active_elements
                ],
                dtype=np.float64,
            )
            receptor_role_ids, receptor_role_labels = _role_ids(
                receptor_active_roles
            )
            if rec_cache_key is not None:
                with _DIAGNOSTIC_CACHE_LOCK:
                    _RECEPTOR_PREP_CACHE[rec_cache_key] = (
                        receptor_active,
                        receptor_active_elements,
                        receptor_active_roles,
                        dict(receptor_skipped),
                        receptor_coordinates_active,
                        receptor_radii,
                        receptor_role_ids,
                        receptor_role_labels,
                    )
                    while len(_RECEPTOR_PREP_CACHE) > _DIAGNOSTIC_CACHE_MAX:
                        _RECEPTOR_PREP_CACHE.popitem(last=False)
        if receptor_skipped:
            skipped["receptor"] = dict(receptor_skipped)
        receptor_active_indices = receptor_active
        receptor_full_pairs = (
            active_ligand_count * len(receptor_active)
        )

    return _PreparedContext(
        ligand_coordinates=ligand_coordinates_active,
        ligand_elements=ligand_active_elements,
        ligand_roles=ligand_active_roles,
        ligand_original_indices=ligand_active,
        ligand_radii=ligand_radii,
        ligand_excluded_matrix=excluded_matrix,
        ligand_excluded_pairs=active_excluded_pairs,
        ligand_ligand_full_pair_count=ligand_full_pairs,
        ligand_role_ids=ligand_role_ids,
        ligand_role_labels=ligand_role_labels,
        receptor_coordinates=receptor_coordinates_active,
        receptor_elements=receptor_active_elements,
        receptor_roles=receptor_active_roles,
        receptor_original_indices=receptor_active_indices,
        receptor_radii=receptor_radii,
        receptor_role_ids=receptor_role_ids,
        receptor_role_labels=receptor_role_labels,
        receptor_ligand_full_pair_count=receptor_full_pairs,
        skipped_atom_counts=skipped,
    )


class _MetricAccumulator:
    def __init__(
        self,
        *,
        scope: str,
        severe_scale: float,
        contact_cutoff: float,
        max_reported: int,
        first_elements: Sequence[str],
        second_elements: Sequence[str],
        first_roles: Sequence[str],
        second_roles: Sequence[str],
        first_original_indices: Sequence[int],
        second_original_indices: Sequence[int],
        role_labels_a: Sequence[str],
        role_labels_b: Sequence[str],
        unordered_role_pairs: bool,
    ) -> None:
        self.scope = scope
        self.severe_scale = float(severe_scale)
        self.contact_cutoff = float(contact_cutoff)
        self.max_reported = int(max_reported)
        self.first_elements = tuple(first_elements)
        self.second_elements = tuple(second_elements)
        self.first_roles = tuple(first_roles)
        self.second_roles = tuple(second_roles)
        self.first_original_indices = tuple(first_original_indices)
        self.second_original_indices = tuple(second_original_indices)
        self.role_labels_a = tuple(role_labels_a)
        self.role_labels_b = tuple(role_labels_b)
        self.unordered_role_pairs = bool(unordered_role_pairs)
        self._exempt_hydrogen_metal_clashes = self.scope == "receptor_ligand"
        self._exempt_hydrogen_hydrogen_clashes = (
            self.scope == "receptor_ligand"
        )
        self._first_is_hydrogen = (
            np.asarray(
                [element in HYDROGEN_ELEMENTS for element in self.first_elements],
                dtype=bool,
            )
            if self._exempt_hydrogen_metal_clashes
            or self._exempt_hydrogen_hydrogen_clashes
            else None
        )
        self._second_is_hydrogen = (
            np.asarray(
                [element in HYDROGEN_ELEMENTS for element in self.second_elements],
                dtype=bool,
            )
            if self._exempt_hydrogen_hydrogen_clashes
            else None
        )
        self._second_is_clash_exempt_metal = (
            np.asarray(
                [
                    element in RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_ELEMENTS
                    for element in self.second_elements
                ],
                dtype=bool,
            )
            if self._exempt_hydrogen_metal_clashes
            else None
        )
        self.evaluated_pair_count = 0
        self.clash_pair_count = 0
        self.contact_count = 0
        self.min_distance = float("inf")
        self.min_gap = float("inf")
        self.min_ratio = float("inf")
        self.max_overlap = 0.0
        self.max_clash_severity = 0.0
        self.role_counts: dict[int, int] = {}
        self._reported: list[tuple[tuple[object, ...], ClashPair]] = []

    def _record_pair(
        self,
        *,
        position_one: int,
        position_two: int,
        distance: float,
        ratio: float,
        overlap: float,
    ) -> None:
        severity = max(0.0, 1.0 - ratio)
        first_original = self.first_original_indices[position_one]
        second_original = self.second_original_indices[position_two]
        pair = ClashPair(
            scope=self.scope,
            first_index=int(first_original),
            second_index=int(second_original),
            first_element=self.first_elements[position_one],
            second_element=self.second_elements[position_two],
            first_role=self.first_roles[position_one],
            second_role=self.second_roles[position_two],
            distance_angstrom=float(distance),
            vdw_distance_ratio=float(ratio),
            overlap_angstrom=float(overlap),
            severity=float(severity),
        )
        key = (
            -float(severity),
            self.scope,
            int(first_original),
            int(second_original),
        )
        self._reported.append((key, pair))

    def add(
        self,
        distances: Any,
        radius_sums: Any,
        first_positions: Any,
        second_positions: Any,
        role_codes: Any,
    ) -> None:
        distances = to_numpy(distances, dtype=np.float64)
        radius_sums = to_numpy(radius_sums, dtype=np.float64)
        first_positions = to_numpy(first_positions, dtype=np.int64)
        second_positions = to_numpy(second_positions, dtype=np.int64)
        role_codes = to_numpy(role_codes, dtype=np.int64)
        if int(distances.size) == 0:
            return
        if not (
            int(distances.size)
            == int(radius_sums.size)
            == int(first_positions.size)
            == int(second_positions.size)
            == int(role_codes.size)
        ):
            raise ValidityDiagnosticError(
                "internal_inconsistent_batch",
                "pair metric batch arrays have inconsistent lengths",
            )
        if not bool(np.isfinite(distances).all()):
            raise ValidityDiagnosticError(
                "internal_nonfinite_distance",
                "pair distance batch contains non-finite values",
            )
        ratios = distances / radius_sums
        gaps = distances - radius_sums
        overlaps = np.maximum(radius_sums - distances, 0.0)
        severe = ratios < self.severe_scale
        if (
            self._exempt_hydrogen_metal_clashes
            and self._first_is_hydrogen is not None
            and self._second_is_clash_exempt_metal is not None
        ):
            exempt = (
                self._first_is_hydrogen[first_positions]
                & self._second_is_clash_exempt_metal[second_positions]
            )
            severe = severe & ~exempt
        if (
            self._exempt_hydrogen_hydrogen_clashes
            and bool(RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT)
            and self._first_is_hydrogen is not None
            and self._second_is_hydrogen is not None
        ):
            exempt_hh = (
                self._first_is_hydrogen[first_positions]
                & self._second_is_hydrogen[second_positions]
            )
            severe = severe & ~exempt_hh
        contacts = distances <= self.contact_cutoff
        count = int(distances.size)
        severe_count = int(severe.sum())
        self.evaluated_pair_count += count
        self.clash_pair_count += severe_count
        self.contact_count += int(contacts.sum())
        self.min_distance = min(self.min_distance, float(distances.min()))
        self.min_gap = min(self.min_gap, float(gaps.min()))
        self.min_ratio = min(self.min_ratio, float(ratios.min()))
        self.max_overlap = max(
            self.max_overlap,
            float(overlaps.max()),
        )
        if severe_count:
            self.max_clash_severity = max(
                self.max_clash_severity,
                float(1.0 - ratios[severe].min()),
            )
            codes = role_codes[severe]
            unique, frequencies = np.unique(
                codes,
                return_counts=True,
            )
            for code, frequency in zip(
                unique.tolist(),
                frequencies.tolist(),
            ):
                self.role_counts[int(code)] = (
                    self.role_counts.get(int(code), 0)
                    + int(frequency)
                )
        if self.max_reported > 0 and severe_count:
            severe_positions = np.flatnonzero(severe)
            if severe_count > self.max_reported:
                severity_values = 1.0 - ratios[severe_positions]
                order = np.argsort(-severity_values, kind="stable")
                selected_local = order[: self.max_reported]
                selected = severe_positions[selected_local]
            else:
                selected = severe_positions
            selected_positions = selected.tolist()
            distance_values = distances[selected].tolist()
            ratio_values = ratios[selected].tolist()
            overlap_values = overlaps[selected].tolist()
            first_values = first_positions[selected].tolist()
            second_values = second_positions[selected].tolist()
            for (
                position_one,
                position_two,
                distance,
                ratio,
                overlap,
            ) in zip(
                first_values,
                second_values,
                distance_values,
                ratio_values,
                overlap_values,
            ):
                self._record_pair(
                    position_one=int(position_one),
                    position_two=int(position_two),
                    distance=float(distance),
                    ratio=float(ratio),
                    overlap=float(overlap),
                )
            if len(self._reported) > self.max_reported:
                self._reported.sort(key=lambda item: item[0])
                del self._reported[self.max_reported:]

    def finalize(self) -> dict[str, object]:
        role_failures: dict[str, dict[str, int]] = {}
        size_b = len(self.role_labels_b)
        if size_b:
            for code, count in sorted(self.role_counts.items()):
                first = code // size_b
                second = code % size_b
                if self.unordered_role_pairs and first > second:
                    first, second = second, first
                first_label = self.role_labels_a[first]
                second_label = self.role_labels_b[second]
                role_failures.setdefault(first_label, {})[
                    second_label
                ] = role_failures.setdefault(first_label, {}).get(
                    second_label,
                    0,
                ) + int(count)
        self._reported.sort(key=lambda item: item[0])
        reported = tuple(pair for _, pair in self._reported)
        has_pairs = self.evaluated_pair_count > 0
        return {
            "evaluated_pair_count": self.evaluated_pair_count,
            "clash_pair_count": self.clash_pair_count,
            "contact_count": self.contact_count,
            "min_distance_angstrom": (
                self.min_distance if has_pairs else None
            ),
            "min_surface_gap_angstrom": self.min_gap if has_pairs else None,
            "min_vdw_distance_ratio": self.min_ratio if has_pairs else None,
            "max_overlap_angstrom": self.max_overlap,
            "max_clash_severity": self.max_clash_severity,
            "role_failure_counts": role_failures,
            "reported_clash_pairs": reported,
        }


_RUST_VALIDITY_TOGGLE_ENVS = (
    "BETELGEUZE_DISABLE_RUST_P0_VALIDITY",
    "BETELGEUZE_DISABLE_RUST_VALIDITY_DIAGNOSTICS",
)
_RUST_VALIDITY_BATCH_TOGGLE_ENVS = (
    "BETELGEUZE_DISABLE_RUST_P0_VALIDITY_BATCH",
    "BETELGEUZE_DISABLE_RUST_VALIDITY_BATCH",
    "BETELGEUZE_DISABLE_RUST_P0_VALIDITY_OUTER_BATCH",
)


def _native_validity_batch_function(name: str) -> Any | None:
    for env_name in _RUST_VALIDITY_BATCH_TOGGLE_ENVS:
        value = os.environ.get(env_name)
        if value is not None and value.strip().lower() in {"1", "true", "yes", "on"}:
            return None
    return _native_validity_function(name)


def _native_validity_function(name: str) -> Any | None:
    """Return an installed native validity kernel, or None for lossless fallback."""
    for env_name in _RUST_VALIDITY_TOGGLE_ENVS:
        value = os.environ.get(env_name)
        if value is not None and value.strip().lower() in {"1", "true", "yes", "on"}:
            return None
    try:
        import importlib

        native = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    function = getattr(native, name, None)
    return function if callable(function) else None


def _native_scope_result(
    raw: Mapping[str, Any],
    context: _PreparedContext,
    scope: str,
) -> dict[str, object]:
    if scope == "ligand_ligand":
        first_indices = context.ligand_original_indices
        second_indices = context.ligand_original_indices
        first_elements = context.ligand_elements
        second_elements = context.ligand_elements
        first_roles = context.ligand_roles
        second_roles = context.ligand_roles
        role_labels_a = context.ligand_role_labels
        role_labels_b = context.ligand_role_labels
        unordered = True
    else:
        first_indices = context.ligand_original_indices
        second_indices = context.receptor_original_indices
        first_elements = context.ligand_elements
        second_elements = context.receptor_elements
        first_roles = context.ligand_roles
        second_roles = context.receptor_roles
        role_labels_a = context.ligand_role_labels
        role_labels_b = context.receptor_role_labels
        unordered = False
    reported: list[ClashPair] = []
    for item in raw.get("reported_pairs", ()):
        first_pos_raw, second_pos_raw, distance, ratio, overlap = item
        first_pos = int(first_pos_raw)
        second_pos = int(second_pos_raw)
        ratio_f = float(ratio)
        reported.append(
            ClashPair(
                scope=scope,
                first_index=int(first_indices[first_pos]),
                second_index=int(second_indices[second_pos]),
                first_element=first_elements[first_pos],
                second_element=second_elements[second_pos],
                first_role=first_roles[first_pos],
                second_role=second_roles[second_pos],
                distance_angstrom=float(distance),
                vdw_distance_ratio=ratio_f,
                overlap_angstrom=float(overlap),
                severity=float(max(0.0, 1.0 - ratio_f)),
            )
        )
    role_failures: dict[str, dict[str, int]] = {}
    size_b = len(role_labels_b)
    if size_b:
        for code_raw, count_raw in sorted(
            (int(code), int(count)) for code, count in raw.get("role_counts", ())
        ):
            first = code_raw // size_b
            second = code_raw % size_b
            if unordered and first > second:
                first, second = second, first
            first_label = role_labels_a[first]
            second_label = role_labels_b[second]
            role_failures.setdefault(first_label, {})[second_label] = (
                role_failures.setdefault(first_label, {}).get(second_label, 0)
                + int(count_raw)
            )
    def _opt_float(value: Any) -> float | None:
        return None if value is None else float(value)

    return {
        "evaluated_pair_count": int(raw["evaluated_pair_count"]),
        "clash_pair_count": int(raw["clash_pair_count"]),
        "contact_count": int(raw["contact_count"]),
        "min_distance_angstrom": _opt_float(raw.get("min_distance_angstrom")),
        "min_surface_gap_angstrom": _opt_float(raw.get("min_surface_gap_angstrom")),
        "min_vdw_distance_ratio": _opt_float(raw.get("min_vdw_distance_ratio")),
        "max_overlap_angstrom": float(raw.get("max_overlap_angstrom", 0.0)),
        "max_clash_severity": float(raw.get("max_clash_severity", 0.0)),
        "role_failure_counts": role_failures,
        "reported_clash_pairs": tuple(reported),
    }


def _internal_accumulator(
    context: _PreparedContext,
    config: ValidityDiagnosticConfig,
) -> _MetricAccumulator:
    return _MetricAccumulator(
        scope="ligand_ligand",
        severe_scale=config.severe_overlap_scale,
        contact_cutoff=config.contact_cutoff_angstrom,
        max_reported=config.max_reported_pairs,
        first_elements=context.ligand_elements,
        second_elements=context.ligand_elements,
        first_roles=context.ligand_roles,
        second_roles=context.ligand_roles,
        first_original_indices=context.ligand_original_indices,
        second_original_indices=context.ligand_original_indices,
        role_labels_a=context.ligand_role_labels,
        role_labels_b=context.ligand_role_labels,
        unordered_role_pairs=True,
    )


def _cross_accumulator(
    context: _PreparedContext,
    config: ValidityDiagnosticConfig,
) -> _MetricAccumulator:
    return _MetricAccumulator(
        scope="receptor_ligand",
        severe_scale=config.severe_overlap_scale,
        contact_cutoff=config.contact_cutoff_angstrom,
        max_reported=config.max_reported_pairs,
        first_elements=context.ligand_elements,
        second_elements=context.receptor_elements,
        first_roles=context.ligand_roles,
        second_roles=context.receptor_roles,
        first_original_indices=context.ligand_original_indices,
        second_original_indices=context.receptor_original_indices,
        role_labels_a=context.ligand_role_labels,
        role_labels_b=context.receptor_role_labels,
        unordered_role_pairs=False,
    )


def _internal_role_codes(
    context: _PreparedContext,
    first_positions: Any,
    second_positions: Any,
) -> np.ndarray:
    ids = context.ligand_role_ids
    count = len(context.ligand_role_labels)
    first = ids[first_positions]
    second = ids[second_positions]
    lower = np.minimum(first, second)
    upper = np.maximum(first, second)
    return lower * count + upper


def _cross_role_codes(
    context: _PreparedContext,
    ligand_positions: Any,
    receptor_positions: Any,
) -> np.ndarray:
    assert context.receptor_role_ids is not None
    count = len(context.receptor_role_labels)
    return (
        context.ligand_role_ids[ligand_positions] * count
        + context.receptor_role_ids[receptor_positions]
    )


def _evaluate_internal_bruteforce(
    context: _PreparedContext,
    config: ValidityDiagnosticConfig,
) -> dict[str, object]:
    if (
        context.ligand_ligand_full_pair_count
        > config.max_ligand_pair_checks
    ):
        raise ValidityCapError(
            "max_ligand_pair_checks",
            config.max_ligand_pair_checks,
            context.ligand_ligand_full_pair_count,
        )
    native = _native_validity_function("p0_validity_internal_bruteforce")
    if native is not None:
        raw = native(
            np.ascontiguousarray(context.ligand_coordinates, dtype=np.float64),
            np.ascontiguousarray(context.ligand_radii, dtype=np.float64),
            np.ascontiguousarray(context.ligand_role_ids, dtype=np.int64),
            len(context.ligand_role_labels),
            np.ascontiguousarray(context.ligand_excluded_matrix, dtype=bool).view(np.uint8),
            float(config.severe_overlap_scale),
            float(config.contact_cutoff_angstrom),
            int(config.max_reported_pairs),
            np.asarray(context.ligand_original_indices, dtype=np.int64),
        )
        result = _native_scope_result(raw, context, "ligand_ligand")
        result["evaluated"] = context.ligand_ligand_full_pair_count > 0
        result["conclusive"] = True
        result["method"] = "bruteforce"
        return result
    accumulator = _internal_accumulator(context, config)
    if context.ligand_ligand_full_pair_count > 0:
        atom_count = int(context.ligand_coordinates.shape[0])
        pairs = np.triu_indices(atom_count, k=1)
        keep = ~context.ligand_excluded_matrix[pairs[0], pairs[1]]
        pair_first = pairs[0][keep]
        pair_second = pairs[1][keep]
        for start in range(0, int(pair_first.size), 131_072):
            first = pair_first[start : start + 131_072]
            second = pair_second[start : start + 131_072]
            if int(first.size) == 0:
                continue
            distances = np.linalg.norm(
                context.ligand_coordinates[first]
                - context.ligand_coordinates[second],
                axis=1,
            )
            radius_sums = (
                context.ligand_radii[first]
                + context.ligand_radii[second]
            )
            role_codes = _internal_role_codes(context, first, second)
            accumulator.add(
                distances,
                radius_sums,
                first,
                second,
                role_codes,
            )
    result = accumulator.finalize()
    result["evaluated"] = context.ligand_ligand_full_pair_count > 0
    result["conclusive"] = True
    result["method"] = "bruteforce"
    return result


def _cross_exemption_requires_python(context: _PreparedContext) -> bool:
    """Preserve origin/main H-H and ligand-H-to-metal exemption semantics.

    The native cross kernels predate PR #667/#669 and do not carry the
    hydrogen/metal clash exemption rules.  Such contexts use the Python
    reference path, which implements the origin/main exemptions exactly.
    """
    exempt = HYDROGEN_ELEMENTS | METAL_ELEMENTS
    if any(str(element).strip().upper() in exempt for element in context.ligand_elements):
        return True
    if any(str(element).strip().upper() in exempt for element in context.receptor_elements):
        return True
    return False


def _evaluate_cross_bruteforce(
    context: _PreparedContext,
    config: ValidityDiagnosticConfig,
) -> dict[str, object] | None:
    if context.receptor_coordinates is None or context.receptor_radii is None:
        return None
    full_pairs = context.receptor_ligand_full_pair_count
    if full_pairs > config.max_receptor_candidate_pairs:
        raise ValidityCapError(
            "max_receptor_candidate_pairs",
            config.max_receptor_candidate_pairs,
            full_pairs,
        )
    native = _native_validity_function("p0_validity_cross_bruteforce")
    if native is not None and not _cross_exemption_requires_python(context):
        assert context.receptor_coordinates is not None
        assert context.receptor_radii is not None
        assert context.receptor_role_ids is not None
        raw = native(
            np.ascontiguousarray(context.ligand_coordinates, dtype=np.float64),
            np.ascontiguousarray(context.ligand_radii, dtype=np.float64),
            np.ascontiguousarray(context.ligand_role_ids, dtype=np.int64),
            np.ascontiguousarray(context.receptor_coordinates, dtype=np.float64),
            np.ascontiguousarray(context.receptor_radii, dtype=np.float64),
            np.ascontiguousarray(context.receptor_role_ids, dtype=np.int64),
            len(context.receptor_role_labels),
            np.asarray(context.ligand_original_indices, dtype=np.int64),
            np.asarray(context.receptor_original_indices, dtype=np.int64),
            float(config.severe_overlap_scale),
            float(config.contact_cutoff_angstrom),
            int(config.max_reported_pairs),
        )
        result = _native_scope_result(raw, context, "receptor_ligand")
        result["evaluated"] = full_pairs > 0
        result["conclusive"] = True
        result["method"] = "bruteforce"
        result["occupied_receptor_cell_count"] = None
        result["full_cartesian_pair_count"] = full_pairs
        return result
    accumulator = _cross_accumulator(context, config)
    receptor_count = int(context.receptor_coordinates.shape[0])
    all_receptor = np.arange(receptor_count, dtype=np.int64)
    for ligand_position in range(int(context.ligand_coordinates.shape[0])):
        distances = np.linalg.norm(
            context.receptor_coordinates
            - context.ligand_coordinates[ligand_position],
            axis=1,
        )
        radius_sums = (
            context.ligand_radii[ligand_position]
            + context.receptor_radii
        )
        ligand_positions = np.full(
            (receptor_count,),
            ligand_position,
            dtype=np.int64,
        )
        role_codes = _cross_role_codes(
            context,
            ligand_positions,
            all_receptor,
        )
        accumulator.add(
            distances,
            radius_sums,
            ligand_positions,
            all_receptor,
            role_codes,
        )
    result = accumulator.finalize()
    result["evaluated"] = full_pairs > 0
    result["conclusive"] = True
    result["method"] = "bruteforce"
    result["occupied_receptor_cell_count"] = None
    result["full_cartesian_pair_count"] = full_pairs
    return result


def _cell_key(coords: Any, cell_size: float) -> tuple[int, int, int]:
    return (
        int(math.floor(float(coords[0]) / cell_size)),
        int(math.floor(float(coords[1]) / cell_size)),
        int(math.floor(float(coords[2]) / cell_size)),
    )


def _offset_list(reach: int) -> tuple[tuple[int, int, int], ...]:
    return tuple(
        (dx, dy, dz)
        for dx in range(-reach, reach + 1)
        for dy in range(-reach, reach + 1)
        for dz in range(-reach, reach + 1)
    )


def _evaluate_internal_sparse(
    context: _PreparedContext,
    config: ValidityDiagnosticConfig,
) -> dict[str, object]:
    if context.ligand_ligand_full_pair_count == 0:
        accumulator = _internal_accumulator(context, config)
        result = accumulator.finalize()
        result["evaluated"] = False
        result["conclusive"] = False
        result["method"] = "sparse"
        return result
    native = _native_validity_function("p0_validity_internal_sparse")
    if native is not None:
        raw = native(
            np.ascontiguousarray(context.ligand_coordinates, dtype=np.float64),
            np.ascontiguousarray(context.ligand_radii, dtype=np.float64),
            np.ascontiguousarray(context.ligand_role_ids, dtype=np.int64),
            len(context.ligand_role_labels),
            np.ascontiguousarray(context.ligand_excluded_matrix, dtype=bool).view(np.uint8),
            float(config.cell_size_angstrom),
            int(config.neighbor_cell_radius),
            int(config.max_ligand_pair_checks),
            float(config.severe_overlap_scale),
            float(config.contact_cutoff_angstrom),
            int(config.max_reported_pairs),
            np.asarray(context.ligand_original_indices, dtype=np.int64),
        )
        if raw.get("cap_exceeded") is not None:
            raise ValidityCapError(
                "max_ligand_pair_checks",
                config.max_ligand_pair_checks,
                int(raw["cap_exceeded"]),
            )
        result = _native_scope_result(raw, context, "ligand_ligand")
        result["evaluated"] = True
        result["conclusive"] = (
            result["min_surface_gap_angstrom"] is not None
            and float(result["min_surface_gap_angstrom"]) <= 0.0
        )
        result["method"] = "sparse"
        return result
    cell_size = config.cell_size_angstrom
    atom_count = int(context.ligand_coordinates.shape[0])
    # Vectorized equivalent of the sparse Chebyshev cell-neighborhood scan:
    # a pair is evaluated iff its cell coordinates differ by at most
    # neighbor_cell_radius in every axis, is non-excluded, and second > first.
    coords_np = np.asarray(context.ligand_coordinates, dtype=np.float64)
    cell_keys = np.floor(coords_np / cell_size).astype(np.int64)
    reach = int(config.neighbor_cell_radius)
    pair_i_all, pair_j_all = np.triu_indices(atom_count, k=1)
    excluded_np = np.asarray(context.ligand_excluded_matrix, dtype=bool)
    keep = ~excluded_np[pair_i_all, pair_j_all]
    if keep.any():
        pair_i_all = pair_i_all[keep]
        pair_j_all = pair_j_all[keep]
        cell_delta = np.abs(
            cell_keys[pair_i_all] - cell_keys[pair_j_all]
        )
        in_neighborhood = np.all(cell_delta <= reach, axis=1)
        pair_first_np = pair_i_all[in_neighborhood]
        pair_second_np = pair_j_all[in_neighborhood]
    else:
        pair_first_np = np.zeros((0,), dtype=np.int64)
        pair_second_np = np.zeros((0,), dtype=np.int64)
    if int(pair_first_np.size) > config.max_ligand_pair_checks:
        raise ValidityCapError(
            "max_ligand_pair_checks",
            config.max_ligand_pair_checks,
            int(pair_first_np.size),
        )
    accumulator = _internal_accumulator(context, config)
    if int(pair_first_np.size) > 0:
        first_tensor = pair_first_np.astype(np.int64)
        second_tensor = pair_second_np.astype(np.int64)
        for start in range(0, int(pair_first_np.size), 131_072):
            first = first_tensor[start : start + 131_072]
            second = second_tensor[start : start + 131_072]
            distances = np.linalg.norm(
                context.ligand_coordinates[first]
                - context.ligand_coordinates[second],
                axis=1,
            )
            radius_sums = (
                context.ligand_radii[first]
                + context.ligand_radii[second]
            )
            role_codes = _internal_role_codes(context, first, second)
            accumulator.add(
                distances,
                radius_sums,
                first,
                second,
                role_codes,
            )
    result = accumulator.finalize()
    result["evaluated"] = True
    result["conclusive"] = (
        result["min_surface_gap_angstrom"] is not None
        and float(result["min_surface_gap_angstrom"]) <= 0.0
    )
    result["method"] = "sparse"
    return result


def _evaluate_cross_sparse(
    context: _PreparedContext,
    config: ValidityDiagnosticConfig,
) -> dict[str, object] | None:
    if (
        context.receptor_coordinates is None
        or context.receptor_radii is None
    ):
        return None
    cell_size = config.cell_size_angstrom
    receptor_count = int(context.receptor_coordinates.shape[0])
    cell_cache_key = (
        _tensor_bytes_sha256(context.receptor_coordinates),
        float(cell_size),
    )
    with _DIAGNOSTIC_CACHE_LOCK:
        cells = _RECEPTOR_CELL_CACHE.get(cell_cache_key)
        rec_cell_keys = _RECEPTOR_CELL_KEYS_CACHE.get(cell_cache_key)
        if cells is not None:
            _RECEPTOR_CELL_CACHE.move_to_end(cell_cache_key)
        if rec_cell_keys is not None:
            _RECEPTOR_CELL_KEYS_CACHE.move_to_end(cell_cache_key)
    if cells is None:
        raw_cells: dict[tuple[int, int, int], list[int]] = {}
        rec_keys_np = np.zeros((0, 3), dtype=np.int64)
        if receptor_count > 0:
            rec_coords_np = np.asarray(context.receptor_coordinates, dtype=np.float64)
            rec_keys_np = np.floor(
                rec_coords_np / cell_size
            ).astype(np.int64)
            rec_keys = rec_keys_np.tolist()
            for position, (cx, cy, cz) in enumerate(rec_keys):
                raw_cells.setdefault((cx, cy, cz), []).append(position)
        cells = {key: tuple(value) for key, value in raw_cells.items()}
        with _DIAGNOSTIC_CACHE_LOCK:
            _RECEPTOR_CELL_CACHE[cell_cache_key] = cells
            _RECEPTOR_CELL_KEYS_CACHE[cell_cache_key] = rec_keys_np
            while len(_RECEPTOR_CELL_CACHE) > _DIAGNOSTIC_CACHE_MAX:
                _RECEPTOR_CELL_CACHE.popitem(last=False)
            while len(_RECEPTOR_CELL_KEYS_CACHE) > _DIAGNOSTIC_CACHE_MAX:
                _RECEPTOR_CELL_KEYS_CACHE.popitem(last=False)
    ligand_count = int(context.ligand_coordinates.shape[0])
    if rec_cell_keys is None:
        rec_cell_keys = np.zeros((receptor_count, 3), dtype=np.int64)
    native = _native_validity_function("p0_validity_cross_sparse")
    if native is not None and not _cross_exemption_requires_python(context):
        assert context.receptor_coordinates is not None
        assert context.receptor_radii is not None
        assert context.receptor_role_ids is not None
        raw = native(
            np.ascontiguousarray(context.ligand_coordinates, dtype=np.float64),
            np.ascontiguousarray(context.ligand_radii, dtype=np.float64),
            np.ascontiguousarray(context.ligand_role_ids, dtype=np.int64),
            np.ascontiguousarray(context.receptor_coordinates, dtype=np.float64),
            np.ascontiguousarray(context.receptor_radii, dtype=np.float64),
            np.ascontiguousarray(context.receptor_role_ids, dtype=np.int64),
            len(context.receptor_role_labels),
            np.asarray(context.ligand_original_indices, dtype=np.int64),
            np.asarray(context.receptor_original_indices, dtype=np.int64),
            float(cell_size),
            int(config.neighbor_cell_radius),
            int(config.max_receptor_candidate_pairs),
            float(config.severe_overlap_scale),
            float(config.contact_cutoff_angstrom),
            int(config.max_reported_pairs),
        )
        if raw.get("cap_exceeded") is not None:
            raise ValidityCapError(
                "max_receptor_candidate_pairs",
                config.max_receptor_candidate_pairs,
                int(raw["cap_exceeded"]),
            )
        result = _native_scope_result(raw, context, "receptor_ligand")
        result["evaluated"] = True
        result["conclusive"] = (
            result["min_surface_gap_angstrom"] is not None
            and float(result["min_surface_gap_angstrom"]) <= 0.0
        )
        result["method"] = "sparse"
        result["occupied_receptor_cell_count"] = len(cells)
        result["full_cartesian_pair_count"] = (
            context.receptor_ligand_full_pair_count
        )
        return result
    reach = int(config.neighbor_cell_radius)
    # Vectorized Chebyshev cell-neighborhood candidate selection (identical
    # pair set to the sparse cell lookup loop).
    lig_keys_np = (
        np.floor(
            np.asarray(context.ligand_coordinates, dtype=np.float64)
            / cell_size
        ).astype(np.int64)
        if ligand_count > 0
        else np.zeros((0, 3), dtype=np.int64)
    )
    offsets = _offset_list(reach)
    with _DIAGNOSTIC_CACHE_LOCK:
        neighbor_map = _RECEPTOR_NEIGHBOR_CACHE.get(cell_cache_key)
        if neighbor_map is not None:
            _RECEPTOR_NEIGHBOR_CACHE.move_to_end(cell_cache_key)
    if neighbor_map is None:
        neighbor_map = {}
        with _DIAGNOSTIC_CACHE_LOCK:
            _RECEPTOR_NEIGHBOR_CACHE[cell_cache_key] = neighbor_map
            while len(_RECEPTOR_NEIGHBOR_CACHE) > _DIAGNOSTIC_CACHE_MAX:
                _RECEPTOR_NEIGHBOR_CACHE.popitem(last=False)
    lig_keys_list = lig_keys_np.tolist() if ligand_count > 0 else []
    total_candidates = 0
    all_ligand_chunks: list[np.ndarray] = []
    all_receptor_chunks: list[np.ndarray] = []
    for ligand_position, (cx, cy, cz) in enumerate(lig_keys_list):
        cell_key = (int(cx), int(cy), int(cz))
        local = neighbor_map.get(cell_key)
        if local is None:
            pieces: list[tuple[int, ...]] = []
            for dx, dy, dz in offsets:
                bucket = cells.get(
                    (cell_key[0] + dx, cell_key[1] + dy, cell_key[2] + dz)
                )
                if bucket:
                    pieces.append(bucket)
            if pieces:
                local = np.fromiter(
                    (idx for piece in pieces for idx in piece),
                    dtype=np.int64,
                )
            else:
                local = np.zeros((0,), dtype=np.int64)
            neighbor_map[cell_key] = local
        local_size = int(local.size)
        if local_size == 0:
            continue
        total_candidates += local_size
        if total_candidates > config.max_receptor_candidate_pairs:
            raise ValidityCapError(
                "max_receptor_candidate_pairs",
                config.max_receptor_candidate_pairs,
                total_candidates,
            )
        all_receptor_chunks.append(local)
        all_ligand_chunks.append(
            np.full(local_size, ligand_position, dtype=np.int64)
        )
    accumulator = _cross_accumulator(context, config)
    if all_receptor_chunks:
        all_ligand_positions_np = np.concatenate(all_ligand_chunks)
        all_receptor_positions_np = np.concatenate(all_receptor_chunks)
        ligand_positions = all_ligand_positions_np.astype(np.int64)
        receptor_positions = all_receptor_positions_np.astype(np.int64)
        distances = np.linalg.norm(
            context.receptor_coordinates[receptor_positions]
            - context.ligand_coordinates[ligand_positions],
            axis=1,
        )
        radius_sums = (
            context.ligand_radii[ligand_positions]
            + context.receptor_radii[receptor_positions]
        )
        role_codes = _cross_role_codes(
            context,
            ligand_positions,
            receptor_positions,
        )
        accumulator.add(
            distances,
            radius_sums,
            ligand_positions,
            receptor_positions,
            role_codes,
        )
    result = accumulator.finalize()
    # A sparse scan of a present receptor is a complete severe-clash /
    # contact evaluation even when the neighborhood contains no candidate:
    # every severe-overlap or contact pair is inside the scanned radius.
    result["evaluated"] = True
    result["conclusive"] = (
        result["min_surface_gap_angstrom"] is not None
        and float(result["min_surface_gap_angstrom"]) <= 0.0
    )
    result["method"] = "sparse"
    result["occupied_receptor_cell_count"] = len(cells)
    result["full_cartesian_pair_count"] = (
        context.receptor_ligand_full_pair_count
    )
    return result


def _without_minimum_metrics(
    result: dict[str, object],
) -> dict[str, object]:
    updated = dict(result)
    updated["min_distance_angstrom"] = None
    updated["min_surface_gap_angstrom"] = None
    updated["min_vdw_distance_ratio"] = None
    updated["conclusive"] = False
    updated["method"] = "unresolved_above_cap"
    return updated


def _finish_scope(
    sparse_result: dict[str, object],
    *,
    full_pair_count: int,
    pair_cap: int,
    brute_force: bool,
    context: _PreparedContext,
    config: ValidityDiagnosticConfig,
    scope: str,
) -> dict[str, object]:
    if full_pair_count == 0:
        return sparse_result
    if brute_force:
        if scope == "ligand_ligand":
            return _evaluate_internal_bruteforce(context, config)
        cross = _evaluate_cross_bruteforce(context, config)
        assert cross is not None
        return cross
    if bool(sparse_result.get("conclusive")):
        return sparse_result
    if full_pair_count <= pair_cap:
        if scope == "ligand_ligand":
            fallback = _evaluate_internal_bruteforce(context, config)
        else:
            fallback = _evaluate_cross_bruteforce(context, config)
            assert fallback is not None
        fallback["method"] = "bruteforce_fallback"
        return fallback
    return _without_minimum_metrics(sparse_result)


@dataclass(frozen=True)
class PoseValidityDiagnostic:
    """Diagnostic-only pose validity result.

    ``valid`` is always False unless every validity check was evaluated, no
    severe clash was found, and the minimum distance/gap/ratio are globally
    resolved.  An above-cap minimum with no overlap therefore remains not
    valid.  ``claim_safe`` is always False: this is not a production gate, not
    a PoseBusters substitute, and not an internal-energy or valence-geometry
    evaluation.
    """

    schema_id: str
    algorithm: str
    config_fingerprint_sha256: str
    radius_policy: Mapping[str, object]
    ligand_coordinates_sha256: str | None
    receptor_coordinates_sha256: str | None
    ligand_atom_count: int
    receptor_atom_count: int
    active_ligand_atom_count: int
    active_receptor_atom_count: int
    skipped_atom_counts: Mapping[str, Mapping[str, int]]
    ligand_ligand_evaluated_pair_count: int
    receptor_ligand_evaluated_candidate_pair_count: int
    receptor_ligand_full_cartesian_pair_count: int
    occupied_receptor_cell_count: int | None
    sparse_scan_radius_angstrom: float | None
    sparse_neighbor_cell_radius: int | None
    ligand_ligand_min_distance_angstrom: float | None
    receptor_ligand_min_distance_angstrom: float | None
    min_atom_distance_angstrom: float | None
    ligand_ligand_min_surface_gap_angstrom: float | None
    receptor_ligand_min_surface_gap_angstrom: float | None
    min_surface_gap_angstrom: float | None
    max_overlap_angstrom: float
    min_vdw_distance_ratio: float | None
    max_clash_severity: float
    internal_clash_pair_count: int
    receptor_ligand_clash_pair_count: int
    clash_pair_count: int
    ligand_ligand_contact_count: int
    receptor_ligand_contact_count: int
    checks: Mapping[str, bool]
    evaluated_checks: Mapping[str, bool]
    complete: bool
    valid_within_evaluated_scope: bool
    blockers: tuple[str, ...]
    not_evaluated_reasons: Mapping[str, str]
    role_failure_counts: Mapping[str, Mapping[str, Mapping[str, int]]]
    reported_clash_pairs: tuple[ClashPair, ...]
    clash_pairs_truncated: bool
    minimum_distance_global: bool
    minimum_distance_scope: str
    observability_limits: tuple[str, ...]
    posebusters_equivalence_claimed: bool = False
    posebusters_version: str | None = None
    claim_safe: bool = False
    posebusters_minimum_distance_checked: bool = False
    posebusters_minimum_distance_angstrom: float | None = None
    posebusters_minimum_distance_ratio: float | None = None
    posebusters_minimum_distance_passed: bool | None = None
    posebusters_clash_pair_count: int = 0
    posebusters_ligand_atom_count: int = 0
    posebusters_receptor_atom_count: int = 0
    posebusters_minimum_distance_rule: str = (
        "posebusters_redock_vdw_ratio_ge_0.75"
    )
    internal_dg_clash_checked: bool = False
    internal_dg_clash_passed: bool | None = None
    internal_dg_clash_pair_count: int = 0
    internal_dg_min_bound_percent_error: float | None = None
    internal_dg_topology_sha256: str | None = None
    internal_dg_clash_rule: str = INTERNAL_DG_CLASH_RULE
    stereochemistry_checked: bool = False
    stereochemistry_matches: bool | None = None
    reference_isomeric_smiles: str | None = None
    pose_isomeric_smiles: str | None = None
    stereochemistry_error: str | None = None
    stereochemistry_method: str = (
        "rdkit_3d_reperceived_canonical_isomeric_smiles"
    )
    flatness_checked: bool = False
    flatness_passed: bool | None = None
    flatness_systems_checked: int = 0
    flatness_systems_passed: int = 0
    flatness_max_distance_angstrom: float | None = None
    flatness_threshold_angstrom: float = FLAT_SYSTEM_THRESHOLD_ANGSTROM
    flatness_rule: str = FLAT_SYSTEM_RULE
    flatness_error: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.radius_policy, MappingProxyType):
            object.__setattr__(
                self,
                "radius_policy",
                _freeze(self.radius_policy if isinstance(self.radius_policy, dict) else dict(self.radius_policy)),
            )
        if not isinstance(self.skipped_atom_counts, MappingProxyType):
            object.__setattr__(
                self,
                "skipped_atom_counts",
                _freeze(self.skipped_atom_counts if isinstance(self.skipped_atom_counts, dict) else dict(self.skipped_atom_counts)),
            )
        if not isinstance(self.role_failure_counts, MappingProxyType):
            object.__setattr__(
                self,
                "role_failure_counts",
                _freeze(self.role_failure_counts if isinstance(self.role_failure_counts, dict) else dict(self.role_failure_counts)),
            )
        if not isinstance(self.checks, MappingProxyType):
            object.__setattr__(
                self,
                "checks",
                MappingProxyType(self.checks if isinstance(self.checks, dict) else dict(self.checks)),
            )
        if not isinstance(self.evaluated_checks, MappingProxyType):
            object.__setattr__(
                self,
                "evaluated_checks",
                MappingProxyType(self.evaluated_checks if isinstance(self.evaluated_checks, dict) else dict(self.evaluated_checks)),
            )
        if not isinstance(self.not_evaluated_reasons, MappingProxyType):
            object.__setattr__(
                self,
                "not_evaluated_reasons",
                MappingProxyType(self.not_evaluated_reasons if isinstance(self.not_evaluated_reasons, dict) else dict(self.not_evaluated_reasons)),
            )
        if not isinstance(self.blockers, tuple):
            object.__setattr__(self, "blockers", tuple(self.blockers))
        if not isinstance(self.observability_limits, tuple):
            object.__setattr__(
                self,
                "observability_limits",
                tuple(self.observability_limits),
            )
        if not isinstance(self.reported_clash_pairs, tuple):
            object.__setattr__(
                self,
                "reported_clash_pairs",
                tuple(self.reported_clash_pairs),
            )

    @property
    def valid(self) -> bool:
        return bool(
            self.complete
            and self.valid_within_evaluated_scope
            and not self.blockers
            and self.minimum_distance_global
            and (
                not self.posebusters_minimum_distance_checked
                or self.posebusters_minimum_distance_passed is True
            )
            and (
                not self.stereochemistry_checked
                or (
                    self.stereochemistry_error is None
                    and self.stereochemistry_matches is True
                )
            )
            and (
                not self.flatness_checked
                or (
                    self.flatness_error is None
                    and self.flatness_passed is True
                )
            )
            and self.flatness_error is None
        )

    def _body(self) -> dict[str, object]:
        return {
            "schema_id": self.schema_id,
            "algorithm": self.algorithm,
            "config_fingerprint_sha256": self.config_fingerprint_sha256,
            "radius_policy": _jsonable(self.radius_policy),
            "ligand_coordinates_sha256": self.ligand_coordinates_sha256,
            "receptor_coordinates_sha256": self.receptor_coordinates_sha256,
            "ligand_atom_count": self.ligand_atom_count,
            "receptor_atom_count": self.receptor_atom_count,
            "active_ligand_atom_count": self.active_ligand_atom_count,
            "active_receptor_atom_count": self.active_receptor_atom_count,
            "skipped_atom_counts": _jsonable(self.skipped_atom_counts),
            "ligand_ligand_evaluated_pair_count": (
                self.ligand_ligand_evaluated_pair_count
            ),
            "receptor_ligand_evaluated_candidate_pair_count": (
                self.receptor_ligand_evaluated_candidate_pair_count
            ),
            "receptor_ligand_full_cartesian_pair_count": (
                self.receptor_ligand_full_cartesian_pair_count
            ),
            "occupied_receptor_cell_count": self.occupied_receptor_cell_count,
            "sparse_scan_radius_angstrom": self.sparse_scan_radius_angstrom,
            "sparse_neighbor_cell_radius": self.sparse_neighbor_cell_radius,
            "ligand_ligand_min_distance_angstrom": (
                self.ligand_ligand_min_distance_angstrom
            ),
            "receptor_ligand_min_distance_angstrom": (
                self.receptor_ligand_min_distance_angstrom
            ),
            "min_atom_distance_angstrom": self.min_atom_distance_angstrom,
            "ligand_ligand_min_surface_gap_angstrom": (
                self.ligand_ligand_min_surface_gap_angstrom
            ),
            "receptor_ligand_min_surface_gap_angstrom": (
                self.receptor_ligand_min_surface_gap_angstrom
            ),
            "min_surface_gap_angstrom": self.min_surface_gap_angstrom,
            "max_overlap_angstrom": self.max_overlap_angstrom,
            "min_vdw_distance_ratio": self.min_vdw_distance_ratio,
            "max_clash_severity": self.max_clash_severity,
            "internal_clash_pair_count": self.internal_clash_pair_count,
            "receptor_ligand_clash_pair_count": (
                self.receptor_ligand_clash_pair_count
            ),
            "clash_pair_count": self.clash_pair_count,
            "ligand_ligand_contact_count": self.ligand_ligand_contact_count,
            "receptor_ligand_contact_count": (
                self.receptor_ligand_contact_count
            ),
            "checks": dict(self.checks),
            "evaluated_checks": dict(self.evaluated_checks),
            "complete": self.complete,
            "valid": self.valid,
            "valid_within_evaluated_scope": self.valid_within_evaluated_scope,
            "blockers": list(self.blockers),
            "not_evaluated_reasons": dict(self.not_evaluated_reasons),
            "role_failure_counts": _jsonable(self.role_failure_counts),
            "reported_clash_pairs": [
                pair.to_dict() for pair in self.reported_clash_pairs
            ],
            "clash_pairs_truncated": self.clash_pairs_truncated,
            "minimum_distance_global": self.minimum_distance_global,
            "minimum_distance_scope": self.minimum_distance_scope,
            "observability_limits": list(self.observability_limits),
            "posebusters_equivalence_claimed": (
                self.posebusters_equivalence_claimed
            ),
            "posebusters_version": self.posebusters_version,
            "posebusters_minimum_distance_checked": (
                self.posebusters_minimum_distance_checked
            ),
            "posebusters_minimum_distance_angstrom": (
                self.posebusters_minimum_distance_angstrom
            ),
            "posebusters_minimum_distance_ratio": (
                self.posebusters_minimum_distance_ratio
            ),
            "posebusters_minimum_distance_passed": (
                self.posebusters_minimum_distance_passed
            ),
            "posebusters_clash_pair_count": self.posebusters_clash_pair_count,
            "posebusters_ligand_atom_count": self.posebusters_ligand_atom_count,
            "posebusters_receptor_atom_count": (
                self.posebusters_receptor_atom_count
            ),
            "posebusters_minimum_distance_rule": (
                self.posebusters_minimum_distance_rule
            ),
            "internal_dg_clash_checked": self.internal_dg_clash_checked,
            "internal_dg_clash_passed": self.internal_dg_clash_passed,
            "internal_dg_clash_pair_count": (
                self.internal_dg_clash_pair_count
            ),
            "internal_dg_min_bound_percent_error": (
                self.internal_dg_min_bound_percent_error
            ),
            "internal_dg_topology_sha256": self.internal_dg_topology_sha256,
            "internal_dg_clash_rule": self.internal_dg_clash_rule,
            "stereochemistry_checked": self.stereochemistry_checked,
            "stereochemistry_matches": self.stereochemistry_matches,
            "reference_isomeric_smiles": self.reference_isomeric_smiles,
            "pose_isomeric_smiles": self.pose_isomeric_smiles,
            "stereochemistry_error": self.stereochemistry_error,
            "stereochemistry_method": self.stereochemistry_method,
            "flatness_checked": self.flatness_checked,
            "flatness_passed": self.flatness_passed,
            "flatness_systems_checked": self.flatness_systems_checked,
            "flatness_systems_passed": self.flatness_systems_passed,
            "flatness_max_distance_angstrom": (
                self.flatness_max_distance_angstrom
            ),
            "flatness_threshold_angstrom": self.flatness_threshold_angstrom,
            "flatness_rule": self.flatness_rule,
            "flatness_error": self.flatness_error,
            "claim_safe": False,
        }

    @property
    def fingerprint_sha256(self) -> str:
        return _canonical_sha256(self._body())

    def to_dict(self) -> dict[str, object]:
        body = self._body()
        body["fingerprint_sha256"] = _canonical_sha256(body)
        return body


def _overall_minimum(
    scopes: Sequence[dict[str, object] | None],
    *,
    key: str,
    required_scope_present: Sequence[bool],
) -> float | None:
    values: list[float] = []
    for scope, required in zip(scopes, required_scope_present):
        if scope is None:
            if required:
                return None
            continue
        if not bool(scope.get("evaluated")):
            continue
        value = scope.get(key)
        if value is None:
            return None
        values.append(float(value))
    return min(values) if values else None


def _pb_vdw_radius(element: str) -> float:
    symbol = str(element).strip().upper()
    try:
        return float(POSEBUSTERS_VDW_RADII_ANGSTROM[symbol])
    except KeyError as exc:
        raise ValueError(
            f"unsupported element for PoseBusters vdW radius: {element!r}"
        ) from exc


def _posebusters_minimum_distance_check(
    ligand_coordinates: Any,
    ligand_elements: Sequence[str],
    receptor_coordinates: Any | None,
    receptor_elements: Sequence[str] | None,
    receptor_roles: Sequence[str] | None,
) -> dict[str, object]:
    """Reproduce PoseBusters 0.3.1 redock ``minimum_distance_to_protein``.

    Inspected from posebusters/config/redock.yml and
    posebusters/modules/intermolecular_distance.py:
      radius_type="vdw" (RDKit periodic table), radius_scale=1.0,
      clash_cutoff=0.75, ignore_types={"hydrogens","organic_cofactors",
      "inorganic_cofactors","waters"}.  A pose passes iff every ligand heavy
      atom / eligible protein atom pair has
      distance / (r_lig + r_prot) >= 0.75.
    """

    if receptor_coordinates is None or not receptor_elements:
        return {
            "checked": False,
            "passed": None,
            "min_distance_angstrom": None,
            "min_ratio": None,
            "clash_pair_count": 0,
            "ligand_atom_count": 0,
            "receptor_atom_count": 0,
            "rule": "posebusters_redock_vdw_ratio_ge_0.75",
        }
    lig_keep = [
        index
        for index, element in enumerate(ligand_elements)
        if str(element).strip().upper() not in {"H", "D"}
    ]
    rec_key = (
        _tensor_bytes_sha256(receptor_coordinates),
        tuple(receptor_elements),
        tuple(receptor_roles or ()),
    )
    with _DIAGNOSTIC_CACHE_LOCK:
        cached_receptor = _POSEBUSTERS_RECEPTOR_CACHE.get(rec_key)
        if cached_receptor is not None:
            _POSEBUSTERS_RECEPTOR_CACHE.move_to_end(rec_key)
    if cached_receptor is None:
        rec_roles = tuple(receptor_roles or ())
        rec_keep: list[int] = []
        for index, element in enumerate(receptor_elements):
            symbol = str(element).strip().upper()
            if symbol in {"H", "D"}:
                continue
            if symbol in POSEBUSTERS_INORGANIC_COFACTOR_ELEMENTS:
                continue
            if rec_roles:
                role = rec_roles[index] if index < len(rec_roles) else "receptor"
                if _contains_water_role(role) or _contains_cofactor_role(role):
                    continue
            rec_keep.append(index)
        rec_keep_arr = np.asarray(rec_keep, dtype=np.int64)
        rec_coords_np = (
            to_numpy(receptor_coordinates, dtype=np.float64)[rec_keep_arr]
            .astype(np.float64, copy=True)
            if rec_keep
            else np.zeros((0, 3), dtype=np.float64)
        )
        rec_radii_np = np.asarray(
            [_pb_vdw_radius(receptor_elements[i]) for i in rec_keep],
            dtype=np.float64,
        )
        cached_receptor = (rec_coords_np, rec_radii_np)
        with _DIAGNOSTIC_CACHE_LOCK:
            _POSEBUSTERS_RECEPTOR_CACHE[rec_key] = cached_receptor
            while (
                len(_POSEBUSTERS_RECEPTOR_CACHE)
                > _POSEBUSTERS_RECEPTOR_CACHE_MAX
            ):
                _POSEBUSTERS_RECEPTOR_CACHE.popitem(last=False)
    rec_coords_np, rec_radii_np = cached_receptor
    if not lig_keep or int(rec_coords_np.shape[0]) == 0:
        return {
            "checked": False,
            "passed": None,
            "min_distance_angstrom": None,
            "min_ratio": None,
            "clash_pair_count": 0,
            "ligand_atom_count": len(lig_keep),
            "receptor_atom_count": int(rec_coords_np.shape[0]),
            "rule": "posebusters_redock_vdw_ratio_ge_0.75",
        }
    lig_idx = np.asarray(lig_keep, dtype=np.int64)
    lig_coords = (
        to_numpy(ligand_coordinates, dtype=np.float64)[lig_idx]
        .astype(np.float64, copy=False)
    )
    lig_radii = np.asarray(
        [_pb_vdw_radius(ligand_elements[i]) for i in lig_keep],
        dtype=np.float64,
    )
    native = _native_validity_function("p0_validity_posebusters_minimum_distance")
    if native is not None:
        raw = native(
            np.ascontiguousarray(lig_coords, dtype=np.float64),
            np.ascontiguousarray(lig_radii, dtype=np.float64),
            np.ascontiguousarray(rec_coords_np, dtype=np.float64),
            np.ascontiguousarray(rec_radii_np, dtype=np.float64),
            float(POSEBUSTERS_CLASH_CUTOFF),
        )
        min_distance = float(raw["min_distance_angstrom"])
        min_ratio = float(raw["min_ratio"])
        clash_pair_count = int(raw["clash_pair_count"])
        return {
            "checked": True,
            "passed": bool(min_ratio >= POSEBUSTERS_CLASH_CUTOFF - 1.0e-12),
            "min_distance_angstrom": float(min_distance),
            "min_ratio": float(min_ratio),
            "clash_pair_count": int(clash_pair_count),
            "ligand_atom_count": len(lig_keep),
            "receptor_atom_count": int(rec_coords_np.shape[0]),
            "rule": "posebusters_redock_vdw_ratio_ge_0.75",
        }
    min_distance = float("inf")
    min_ratio = float("inf")
    clash_pair_count = 0
    for start in range(0, int(rec_coords_np.shape[0]), 4096):
        rec_chunk = rec_coords_np[start : start + 4096]
        rad_chunk = rec_radii_np[start : start + 4096]
        delta = lig_coords[:, None, :] - rec_chunk[None, :, :]
        distances = np.sqrt(np.einsum("ijk,ijk->ij", delta, delta))
        ratios = distances / (lig_radii[:, None] + rad_chunk[None, :])
        min_distance = min(min_distance, float(float(np.min(distances))))
        min_ratio = min(min_ratio, float(float(np.min(ratios))))
        clash_pair_count += int(
            np.count_nonzero(ratios < POSEBUSTERS_CLASH_CUTOFF)
        )
    return {
        "checked": True,
        "passed": bool(min_ratio >= POSEBUSTERS_CLASH_CUTOFF - 1.0e-12),
        "min_distance_angstrom": float(min_distance),
        "min_ratio": float(min_ratio),
        "clash_pair_count": int(clash_pair_count),
        "ligand_atom_count": len(lig_keep),
        "receptor_atom_count": int(rec_coords_np.shape[0]),
        "rule": "posebusters_redock_vdw_ratio_ge_0.75",
    }


def _internal_dg_topology_key(
    ligand_elements: Sequence[str],
    bond_pairs: Sequence[tuple[int, int]],
    reference_ligand_system: Any | None,
) -> tuple[object, ...] | None:
    """Content key for the ligand topology used by RDKit DG bounds.

    The key never depends on pose coordinates or Python object identity, so
    the bounds matrix is computed once per unique ligand topology and reused
    across all polished poses of a complex.
    """

    if (
        reference_ligand_system is not None
        and int(getattr(reference_ligand_system, "atom_count", -1))
        == len(ligand_elements)
    ):
        atoms = tuple(
            (
                int(atom.atomic_number),
                int(atom.formal_charge),
                bool(getattr(atom, "aromatic", False)),
            )
            for atom in reference_ligand_system.atoms
        )
        bonds = tuple(
            sorted(
                (
                    int(bond.atom_i),
                    int(bond.atom_j),
                    round(float(bond.order), 6),
                    bool(getattr(bond, "aromatic", False)),
                )
                for bond in reference_ligand_system.bonds
            )
        )
        payload: object = {
            "source": "all_atom_system",
            "atoms": atoms,
            "bonds": bonds,
        }
    elif bond_pairs:
        payload = {
            "source": "elements_plus_single_bonds",
            "elements": tuple(str(e).strip().upper() for e in ligand_elements),
            "bonds": tuple(
                sorted(
                    (int(min(a, b)), int(max(a, b)))
                    for a, b in bond_pairs
                )
            ),
        }
    else:
        return None
    return (
        "dg_internal_clash_v1",
        float(INTERNAL_DG_CLASH_THRESHOLD),
        tuple(sorted(_INTERNAL_DG_BOUND_MATRIX_PARAMS.items())),
        _canonical_sha256(payload),
    )


def _build_internal_dg_topology(
    key: tuple[object, ...],
    ligand_elements: Sequence[str],
    bond_pairs: Sequence[tuple[int, int]],
    reference_ligand_system: Any | None,
) -> dict[str, object]:
    Chem = __import__("rdkit.Chem", fromlist=["Chem"])
    from rdkit.Chem.rdDistGeom import GetMoleculeBoundsMatrix

    atom_count = len(ligand_elements)
    if (
        reference_ligand_system is not None
        and int(getattr(reference_ligand_system, "atom_count", -1))
        == atom_count
    ):
        from .stereochemistry import build_rdkit_molecule_from_system

        zeros = np.zeros((atom_count, 3), dtype=np.float64)
        mol = build_rdkit_molecule_from_system(
            reference_ligand_system,
            zeros,
            chem=Chem,
            include_stereo_dirs=False,
        )
    else:
        periodic_table = Chem.GetPeriodicTable()
        molecule = Chem.RWMol()
        for element in ligand_elements:
            symbol = str(element).strip().upper()
            if symbol == "D":
                symbol = "H"
            atomic_number = int(periodic_table.GetAtomicNumber(symbol))
            if atomic_number <= 0:
                return {"checked": False, "reason": "unsupported_element"}
            molecule.AddAtom(Chem.Atom(atomic_number))
        seen_bonds: set[tuple[int, int]] = set()
        for first_raw, second_raw in bond_pairs:
            first = int(first_raw)
            second = int(second_raw)
            if not (0 <= first < atom_count and 0 <= second < atom_count):
                return {"checked": False, "reason": "invalid_bond_index"}
            if first == second:
                continue
            pair = (min(first, second), max(first, second))
            if pair in seen_bonds:
                continue
            seen_bonds.add(pair)
            molecule.AddBond(pair[0], pair[1], Chem.BondType.SINGLE)
        mol = molecule.GetMol()
        try:
            Chem.SanitizeMol(mol)
        except Exception:
            try:
                Chem.SanitizeMol(
                    mol,
                    sanitizeOps=Chem.SanitizeFlags.SANITIZE_ALL
                    ^ Chem.SanitizeFlags.SANITIZE_PROPERTIES,
                )
            except Exception:
                return {"checked": False, "reason": "rdkit_sanitize_failed"}

    bond_set = sorted(
        (min(int(b.GetBeginAtomIdx()), int(b.GetEndAtomIdx())),
         max(int(b.GetBeginAtomIdx()), int(b.GetEndAtomIdx())))
        for b in mol.GetBonds()
    )
    bounds = np.asarray(
        GetMoleculeBoundsMatrix(mol, **_INTERNAL_DG_BOUND_MATRIX_PARAMS),
        dtype=np.float64,
    )
    native = _native_validity_function("p0_validity_dg_topology")
    if native is not None:
        atomic_numbers = np.asarray(
            [int(atom.GetAtomicNum()) for atom in mol.GetAtoms()],
            dtype=np.int64,
        )
        bond_array = (
            np.asarray(bond_set, dtype=np.int64).reshape((-1, 2))
            if bond_set
            else np.zeros((0, 2), dtype=np.int64)
        )
        return native(
            np.ascontiguousarray(bounds, dtype=np.float64),
            np.ascontiguousarray(atomic_numbers, dtype=np.int64),
            np.ascontiguousarray(bond_array, dtype=np.int64),
        )
    adjacency: dict[int, list[int]] = {}
    for first, second in bond_set:
        adjacency.setdefault(first, []).append(second)
        adjacency.setdefault(second, []).append(first)
    angle_pairs: set[tuple[int, int]] = set()
    for center, neighbors in adjacency.items():
        ordered = sorted(neighbors)
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                a, b = ordered[i], ordered[j]
                angle_pairs.add((min(a, b), max(a, b)))
    bond_lookup = set(bond_set)
    heavy = [
        int(atom.GetIdx())
        for atom in mol.GetAtoms()
        if int(atom.GetAtomicNum()) > 1
    ]
    pair_first: list[int] = []
    pair_second: list[int] = []
    lower: list[float] = []
    for i_index in range(len(heavy)):
        first = heavy[i_index]
        for j_index in range(i_index + 1, len(heavy)):
            second = heavy[j_index]
            pair = (first, second) if first < second else (second, first)
            if pair in bond_lookup or pair in angle_pairs:
                continue
            lb = float(bounds[pair[1], pair[0]])
            if not math.isfinite(lb) or lb <= 0.0:
                continue
            pair_first.append(pair[0])
            pair_second.append(pair[1])
            lower.append(lb)
    return {
        "checked": True,
        "pair_first": np.asarray(pair_first, dtype=np.int64),
        "pair_second": np.asarray(pair_second, dtype=np.int64),
        "lower_bounds": np.asarray(lower, dtype=np.float64),
        "heavy_atom_count": len(heavy),
        "bond_count": len(bond_set),
        "angle_pair_count": len(angle_pairs),
    }


def _get_internal_dg_topology(
    ligand_elements: Sequence[str],
    bond_pairs: Sequence[tuple[int, int]],
    reference_ligand_system: Any | None,
) -> tuple[tuple[object, ...] | None, dict[str, object] | None]:
    key = _internal_dg_topology_key(
        ligand_elements, bond_pairs, reference_ligand_system
    )
    if key is None:
        return None, None
    with _DIAGNOSTIC_CACHE_LOCK:
        topology = _INTERNAL_DG_TOPOLOGY_CACHE.get(key)
        if topology is not None:
            _INTERNAL_DG_TOPOLOGY_CACHE.move_to_end(key)
    if topology is None:
        topology = _build_internal_dg_topology(
            key, ligand_elements, bond_pairs, reference_ligand_system
        )
        with _DIAGNOSTIC_CACHE_LOCK:
            _INTERNAL_DG_TOPOLOGY_CACHE[key] = topology
            while (
                len(_INTERNAL_DG_TOPOLOGY_CACHE)
                > _INTERNAL_DG_TOPOLOGY_CACHE_MAX
            ):
                _INTERNAL_DG_TOPOLOGY_CACHE.popitem(last=False)
    return key, topology


def _evaluate_internal_dg_steric_clash(
    ligand_coordinates: Any,
    ligand_elements: Sequence[str],
    bond_pairs: Sequence[tuple[int, int]],
    reference_ligand_system: Any | None,
    *,
    topology_key: tuple[object, ...] | None = None,
) -> dict[str, object]:
    key = (
        _internal_dg_topology_key(
            ligand_elements, bond_pairs, reference_ligand_system
        )
        if topology_key is None
        else topology_key
    )
    if key is None:
        return {
            "checked": False,
            "passed": None,
            "clash_pair_count": 0,
            "min_bound_percent_error": None,
            "topology_sha256": None,
            "reason": "ligand_topology_unavailable",
        }
    with _DIAGNOSTIC_CACHE_LOCK:
        topology = _INTERNAL_DG_TOPOLOGY_CACHE.get(key)
        if topology is not None:
            _INTERNAL_DG_TOPOLOGY_CACHE.move_to_end(key)
    if topology is None:
        topology = _build_internal_dg_topology(
            key, ligand_elements, bond_pairs, reference_ligand_system
        )
        with _DIAGNOSTIC_CACHE_LOCK:
            _INTERNAL_DG_TOPOLOGY_CACHE[key] = topology
            while (
                len(_INTERNAL_DG_TOPOLOGY_CACHE)
                > _INTERNAL_DG_TOPOLOGY_CACHE_MAX
            ):
                _INTERNAL_DG_TOPOLOGY_CACHE.popitem(last=False)
    if not bool(topology.get("checked")):
        return {
            "checked": False,
            "passed": None,
            "clash_pair_count": 0,
            "min_bound_percent_error": None,
            "topology_sha256": str(key[-1]),
            "reason": str(topology.get("reason", "topology_build_failed")),
        }
    pair_first = topology["pair_first"]
    pair_second = topology["pair_second"]
    lower_bounds = topology["lower_bounds"]
    assert isinstance(pair_first, np.ndarray)
    assert isinstance(pair_second, np.ndarray)
    assert isinstance(lower_bounds, np.ndarray)
    if int(pair_first.size) == 0:
        return {
            "checked": True,
            "passed": True,
            "clash_pair_count": 0,
            "min_bound_percent_error": None,
            "topology_sha256": str(key[-1]),
            "heavy_atom_count": int(topology.get("heavy_atom_count", 0)),
            "evaluated_pair_count": 0,
        }
    native = _native_validity_function("p0_validity_dg_steric_clash")
    if native is not None:
        raw = native(
            np.ascontiguousarray(
                to_numpy(ligand_coordinates, dtype=np.float64),
                dtype=np.float64,
            ),
            np.ascontiguousarray(pair_first, dtype=np.int64),
            np.ascontiguousarray(pair_second, dtype=np.int64),
            np.ascontiguousarray(lower_bounds, dtype=np.float64),
            float(INTERNAL_DG_CLASH_THRESHOLD),
        )
        return {
            "checked": True,
            "passed": bool(raw["passed"]),
            "clash_pair_count": int(raw["clash_pair_count"]),
            "min_bound_percent_error": (
                None
                if raw.get("min_bound_percent_error") is None
                else float(raw["min_bound_percent_error"])
            ),
            "topology_sha256": str(key[-1]),
            "heavy_atom_count": int(topology.get("heavy_atom_count", 0)),
            "evaluated_pair_count": int(pair_first.size),
        }
    coords = to_numpy(ligand_coordinates, dtype=np.float64)
    delta = coords[pair_first] - coords[pair_second]
    distances = np.sqrt(np.einsum("ij,ij->i", delta, delta))
    bound_percent_error = np.where(
        distances >= lower_bounds,
        0.0,
        (distances - lower_bounds) / lower_bounds,
    )
    clash_mask = bound_percent_error < -float(INTERNAL_DG_CLASH_THRESHOLD)
    clash_count = int(np.count_nonzero(clash_mask))
    min_bpe = float(np.min(bound_percent_error))
    return {
        "checked": True,
        "passed": bool(clash_count == 0),
        "clash_pair_count": clash_count,
        "min_bound_percent_error": min_bpe,
        "topology_sha256": str(key[-1]),
        "heavy_atom_count": int(topology.get("heavy_atom_count", 0)),
        "evaluated_pair_count": int(pair_first.size),
    }


def diagnose_pose(
    ligand_coordinates: object,
    ligand_elements: Sequence[str] | None,
    receptor_coordinates: object | None = None,
    receptor_elements: Sequence[str] | None = None,
    *,
    ligand_roles: Sequence[str] | None = None,
    receptor_roles: Sequence[str] | None = None,
    excluded_nonbonded_pairs: Sequence[tuple[int, int]] = (),
    bond_pairs: Sequence[tuple[int, int]] = (),
    config: ValidityDiagnosticConfig | None = None,
    algorithm: str = "sparse",
    reference_ligand_system: Any | None = None,
    reference_ligand_coordinates: object | None = None,
    reference_stereochemistry_profile: Mapping[str, Any] | None = None,
    _precomputed_context: _PreparedContext | None = None,
    _precomputed_internal: Mapping[str, Any] | None = None,
    _precomputed_cross: Mapping[str, Any] | None = None,
    _precomputed_posebusters: Mapping[str, Any] | None = None,
    _precomputed_dg_internal: Mapping[str, Any] | None = None,
    _precomputed_ligand_input: np.ndarray | None = None,
    _precomputed_receptor_input: np.ndarray | None = None,
    _precomputed_receptor_identity: str | None = None,
    _precomputed_ligand_identity: str | None = None,
    _precomputed_config_fingerprint: str | None = None,
    _precomputed_radius_policy: Mapping[str, object] | None = None,
) -> PoseValidityDiagnostic:
    """Compute bounded P0 pose-validity diagnostics on caller-supplied data.

    Existing V7 thresholds and pipeline state are untouched.  The default
    sparse path scans a bounded Chebyshev neighborhood and falls back to a
    capped brute-force `minimum`-metric evaluation when no overlapping pair is
    present.  If that fallback would exceed the configured pair cap, the
    minimum distance, surface gap, and ratio are reported as None with an
    explicit ``minimum_distance_scope`` / ``observability_limits`` entry;
    clash counts, contact counts, and max-overlap remain exact within the
    scanned bound.
    """

    if algorithm not in ALLOWED_ALGORITHMS:
        raise ValidityDiagnosticError(
            "invalid_algorithm",
            "algorithm must be 'sparse' or 'brute_force'",
        )
    active_config = config or ValidityDiagnosticConfig()
    ligand_input = (
        _precomputed_ligand_input
        if _precomputed_ligand_input is not None
        else _coords(
            ligand_coordinates,
            name="ligand_coordinates",
            require_nonempty=True,
        )
    )
    if _precomputed_receptor_input is not None:
        receptor_input = _precomputed_receptor_input
    elif receptor_coordinates is None:
        receptor_input = None
    else:
        receptor_input = _coords(
            receptor_coordinates,
            name="receptor_coordinates",
            require_nonempty=True,
        )
    context = (
        _precomputed_context
        if _precomputed_context is not None
        else _prepare_context(
            ligand_coordinates,
            ligand_elements,
            ligand_roles,
            receptor_coordinates,
            receptor_elements,
            receptor_roles,
            excluded_nonbonded_pairs,
            bond_pairs,
            active_config,
        )
    )
    brute_force = algorithm == "brute_force"
    if _precomputed_internal is not None:
        internal = dict(_precomputed_internal)
        cross = (
            None
            if _precomputed_cross is None
            else dict(_precomputed_cross)
        )
    elif brute_force:
        internal = _evaluate_internal_bruteforce(context, active_config)
        cross = _evaluate_cross_bruteforce(context, active_config)
    else:
        internal_sparse = _evaluate_internal_sparse(context, active_config)
        cross_sparse = _evaluate_cross_sparse(context, active_config)
        internal = _finish_scope(
            internal_sparse,
            full_pair_count=context.ligand_ligand_full_pair_count,
            pair_cap=active_config.max_ligand_pair_checks,
            brute_force=False,
            context=context,
            config=active_config,
            scope="ligand_ligand",
        )
        if cross_sparse is None:
            cross = None
        else:
            cross = _finish_scope(
                cross_sparse,
                full_pair_count=context.receptor_ligand_full_pair_count,
                pair_cap=active_config.max_receptor_candidate_pairs,
                brute_force=False,
                context=context,
                config=active_config,
                scope="receptor_ligand",
            )

    receptor_present = context.receptor_coordinates is not None
    scopes: list[dict[str, object] | None] = [internal, cross]
    required = [True, receptor_present]
    min_distance = _overall_minimum(
        scopes,
        key="min_distance_angstrom",
        required_scope_present=required,
    )
    min_gap = _overall_minimum(
        scopes,
        key="min_surface_gap_angstrom",
        required_scope_present=required,
    )
    min_ratio = _overall_minimum(
        scopes,
        key="min_vdw_distance_ratio",
        required_scope_present=required,
    )
    unresolved = any(
        scope is not None
        and bool(scope.get("evaluated"))
        and str(scope.get("method")) == "unresolved_above_cap"
        for scope in scopes
    )
    any_fallback = any(
        scope is not None and str(scope.get("method")) == "bruteforce_fallback"
        for scope in scopes
    )
    if unresolved:
        minimum_distance_scope = "unresolved_above_cap"
    elif any_fallback:
        minimum_distance_scope = "exact_bruteforce_fallback"
    elif brute_force:
        minimum_distance_scope = "exact_bruteforce"
    else:
        minimum_distance_scope = "exact_sparse"
    minimum_distance_global = bool(
        min_distance is not None
        and min_gap is not None
        and min_ratio is not None
        and not unresolved
        and receptor_present
    )
    observability_limits: list[str] = [
        "no_posebusters_dependency_or_parity_claim",
        "internal_energy_valence_and_protonation_not_evaluated",
        "element_topology_water_and_role_metadata_are_caller_supplied",
        "diagnostic_not_production_gate_or_claim_safe_verdict",
    ]
    if not receptor_present:
        observability_limits.append("receptor_coordinates_not_provided")
    if unresolved:
        observability_limits.append(
            "minimum_distance_and_gap_fallback_exceeded_pair_cap"
        )
    if any(
        int(context.skipped_atom_counts.get(side, {}).get("unknown_element", 0))
        for side in ("ligand", "receptor")
    ):
        observability_limits.append("unknown_elements_skipped_by_policy")

    internal_evaluated = bool(internal.get("evaluated"))
    cross_evaluated = bool(
        cross is not None and cross.get("evaluated")
    )
    posebusters_check = (
        dict(_precomputed_posebusters)
        if _precomputed_posebusters is not None
        else _posebusters_minimum_distance_check(
            ligand_input,
            ligand_elements or (),
            receptor_input,
            receptor_elements,
            receptor_roles,
        )
    )
    posebusters_checked = bool(posebusters_check.get("checked"))
    posebusters_passed = (
        None
        if posebusters_check.get("passed") is None
        else bool(posebusters_check.get("passed"))
    )
    dg_internal = (
        dict(_precomputed_dg_internal)
        if _precomputed_dg_internal is not None
        else _evaluate_internal_dg_steric_clash(
            ligand_input,
            ligand_elements or (),
            bond_pairs,
            reference_ligand_system,
        )
    )
    dg_clash_checked = bool(dg_internal.get("checked"))
    dg_clash_passed = (
        None
        if dg_internal.get("passed") is None
        else bool(dg_internal.get("passed"))
    )
    stereo_checked = (
        reference_ligand_system is not None
        or reference_stereochemistry_profile is not None
    )
    stereo_matches: bool | None = None
    reference_smiles: str | None = None
    pose_smiles: str | None = None
    stereo_error: str | None = None
    if stereo_checked:
        try:
            if (
                reference_ligand_system is not None
                and int(
                    getattr(reference_ligand_system, "atom_count", -1)
                )
                != int(ligand_input.shape[0])
            ):
                raise StereochemistryCheckError(
                    "reference ligand atom count does not match pose coordinates"
                )
            if reference_stereochemistry_profile is not None:
                stereo_result = validate_pose_against_reference(
                    reference_stereochemistry_profile,
                    ligand_input,
                )
            else:
                ref_coords = (
                    reference_ligand_coordinates
                    if reference_ligand_coordinates is not None
                    else getattr(reference_ligand_system, "coordinates")[0]
                )
                stereo_result = check_stereochemistry_3d(
                    reference_ligand_system,
                    ref_coords,
                    ligand_input,
                )
            stereo_matches = bool(stereo_result.get("matches"))
            reference_smiles = stereo_result.get("reference_isomeric_smiles")
            pose_smiles = stereo_result.get("pose_isomeric_smiles")
        except Exception as exc:
            stereo_error = f"{type(exc).__name__}: {exc}"
            stereo_matches = False
    flatness_checked = False
    flatness_passed: bool | None = None
    flatness_systems_checked = 0
    flatness_systems_passed = 0
    flatness_max_distance: float | None = None
    flatness_threshold = float(FLAT_SYSTEM_THRESHOLD_ANGSTROM)
    flatness_rule = str(FLAT_SYSTEM_RULE)
    flatness_error: str | None = None
    if stereo_checked:
        try:
            template_for_flatness = None
            if reference_stereochemistry_profile is not None:
                template_for_flatness = reference_stereochemistry_profile.get(
                    "template"
                )
            if (
                template_for_flatness is None
                and reference_ligand_system is not None
            ):
                template_for_flatness = build_rdkit_molecule_from_system(
                    reference_ligand_system,
                    ligand_input,
                    include_stereo_dirs=False,
                )
            flatness_result = evaluate_flat_systems_planarity(
                template_for_flatness,
                ligand_input,
            )
            flatness_checked = bool(flatness_result.get("checked", False))
            flatness_passed = (
                None
                if flatness_result.get("passed") is None
                else bool(flatness_result.get("passed"))
            )
            flatness_systems_checked = int(
                flatness_result.get("systems_checked", 0) or 0
            )
            flatness_systems_passed = int(
                flatness_result.get("systems_passed", 0) or 0
            )
            flatness_max_distance = (
                None
                if flatness_result.get("max_distance_angstrom") is None
                else float(flatness_result["max_distance_angstrom"])
            )
            flatness_threshold = float(
                flatness_result.get(
                    "threshold_angstrom", FLAT_SYSTEM_THRESHOLD_ANGSTROM
                )
            )
            flatness_rule = str(
                flatness_result.get("rule", FLAT_SYSTEM_RULE)
            )
            flatness_error = flatness_result.get("error")
        except Exception as exc:
            flatness_error = f"{type(exc).__name__}: {exc}"
    checks = {
        "ligand_ligand_vdw_overlap_free": bool(
            internal_evaluated and int(internal.get("clash_pair_count", 0)) == 0
        ),
        "receptor_ligand_vdw_overlap_free": bool(
            cross_evaluated
            and int((cross or {}).get("clash_pair_count", 0)) == 0
        ),
    }
    evaluated_checks = {
        "ligand_ligand_vdw_overlap_free": internal_evaluated,
        "receptor_ligand_vdw_overlap_free": cross_evaluated,
    }
    checks["minimum_distance_to_protein"] = bool(
        posebusters_checked and posebusters_passed is True
    )
    evaluated_checks["minimum_distance_to_protein"] = posebusters_checked
    checks["internal_dg_steric_clash_free"] = bool(
        dg_clash_checked and dg_clash_passed is True
    )
    evaluated_checks["internal_dg_steric_clash_free"] = dg_clash_checked
    if stereo_checked:
        checks["stereochemistry_preserved"] = bool(
            stereo_error is None and stereo_matches is True
        )
        evaluated_checks["stereochemistry_preserved"] = True
        flatness_ok = bool(flatness_checked and flatness_error is None)
        checks["flat_systems_planar"] = bool(
            flatness_ok and flatness_passed is True
        )
        evaluated_checks["flat_systems_planar"] = flatness_ok
    not_evaluated_reasons: dict[str, str] = {}
    if not internal_evaluated:
        not_evaluated_reasons["ligand_ligand_vdw_overlap_free"] = (
            "no_eligible_ligand_ligand_pairs"
        )
    if not cross_evaluated:
        not_evaluated_reasons["receptor_ligand_vdw_overlap_free"] = (
            "receptor_coordinates_not_provided"
            if not receptor_present
            else "no_eligible_receptor_ligand_pairs"
        )
    if not posebusters_checked:
        not_evaluated_reasons["minimum_distance_to_protein"] = (
            "receptor_or_heavy_atoms_unavailable"
        )
    if stereo_checked and not (flatness_checked and flatness_error is None):
        not_evaluated_reasons["flat_systems_planar"] = "flatness_check_failed"
    blockers: list[str] = []
    if internal_evaluated and int(internal.get("clash_pair_count", 0)) > 0:
        blockers.append("internal_steric_clash")
    if (
        cross_evaluated
        and cross is not None
        and int(cross.get("clash_pair_count", 0)) > 0
    ):
        blockers.append("receptor_ligand_clash")
    if posebusters_checked and posebusters_passed is False:
        blockers.append("minimum_distance_to_protein")
    if dg_clash_checked and dg_clash_passed is False:
        if "internal_steric_clash" not in blockers:
            blockers.append("internal_steric_clash")
    if stereo_checked:
        if stereo_error is not None:
            blockers.append("stereochemistry_check_failed")
        elif stereo_matches is not True:
            blockers.append("stereochemistry_mismatch")
        if flatness_error is not None or not flatness_checked:
            blockers.append("flatness_check_failed")
        elif flatness_passed is not True:
            blockers.append("nonplanar_flat_system")
    valid_within_evaluated_scope = all(
        checks[name]
        for name, evaluated in evaluated_checks.items()
        if evaluated
    )
    complete = bool(
        internal_evaluated
        and cross_evaluated
        and (not stereo_checked or stereo_error is None)
        and (
            not stereo_checked
            or (flatness_checked and flatness_error is None)
        )
    )

    reported_pairs = list(internal.get("reported_clash_pairs", ()))
    if cross is not None:
        reported_pairs.extend(cross.get("reported_clash_pairs", ()))
    reported_pairs.sort(
        key=lambda pair: (
            -pair.severity,
            pair.scope,
            pair.first_index,
            pair.second_index,
            pair.first_element,
            pair.second_element,
        )
    )
    if len(reported_pairs) > active_config.max_reported_pairs:
        reported_pairs = reported_pairs[: active_config.max_reported_pairs]
    total_clashes = int(internal.get("clash_pair_count", 0)) + int(
        (cross or {}).get("clash_pair_count", 0)
    )
    clash_pairs_truncated = total_clashes > len(reported_pairs)

    internal_role_failures = dict(internal.get("role_failure_counts", {}))
    cross_role_failures = (
        dict(cross.get("role_failure_counts", {}))
        if cross is not None
        else {}
    )
    role_failure_counts = {
        "ligand_ligand": internal_role_failures,
        "receptor_ligand": cross_role_failures,
    }

    occupied_cell_count = None
    if cross is not None:
        occupied_cell_count = cross.get("occupied_receptor_cell_count")
    sparse_scan_radius = (
        None if brute_force else active_config.scan_radius_angstrom
    )
    sparse_neighbor_radius = (
        None if brute_force else active_config.neighbor_cell_radius
    )
    ligand_identity = (
        _precomputed_ligand_identity
        if _precomputed_ligand_identity is not None
        else coordinate_identity_sha256(ligand_input)
    )
    receptor_identity = (
        _precomputed_receptor_identity
        if _precomputed_receptor_identity is not None
        else (
            None
            if receptor_input is None
            else coordinate_identity_sha256(receptor_input)
        )
    )

    return PoseValidityDiagnostic(
        schema_id=P0_VALIDITY_SCHEMA_ID,
        algorithm=algorithm,
        config_fingerprint_sha256=(
            _precomputed_config_fingerprint
            if _precomputed_config_fingerprint is not None
            else active_config.fingerprint_sha256
        ),
        radius_policy=(
            _precomputed_radius_policy
            if _precomputed_radius_policy is not None
            else active_config.radius_policy.to_dict()
        ),
        ligand_coordinates_sha256=ligand_identity,
        receptor_coordinates_sha256=receptor_identity,
        ligand_atom_count=int(ligand_input.shape[0]),
        receptor_atom_count=(
            0 if receptor_input is None else int(receptor_input.shape[0])
        ),
        active_ligand_atom_count=int(context.ligand_coordinates.shape[0]),
        active_receptor_atom_count=(
            0
            if context.receptor_coordinates is None
            else int(context.receptor_coordinates.shape[0])
        ),
        skipped_atom_counts=context.skipped_atom_counts,
        ligand_ligand_evaluated_pair_count=int(
            internal.get("evaluated_pair_count", 0)
        ),
        receptor_ligand_evaluated_candidate_pair_count=int(
            (cross or {}).get("evaluated_pair_count", 0)
        ),
        receptor_ligand_full_cartesian_pair_count=int(
            (cross or {}).get(
                "full_cartesian_pair_count",
                context.receptor_ligand_full_pair_count
                if receptor_present
                else 0,
            )
        ),
        occupied_receptor_cell_count=occupied_cell_count,
        sparse_scan_radius_angstrom=sparse_scan_radius,
        sparse_neighbor_cell_radius=sparse_neighbor_radius,
        ligand_ligand_min_distance_angstrom=internal.get(
            "min_distance_angstrom"
        ),
        receptor_ligand_min_distance_angstrom=(
            None
            if cross is None
            else cross.get("min_distance_angstrom")
        ),
        min_atom_distance_angstrom=min_distance,
        ligand_ligand_min_surface_gap_angstrom=internal.get(
            "min_surface_gap_angstrom"
        ),
        receptor_ligand_min_surface_gap_angstrom=(
            None
            if cross is None
            else cross.get("min_surface_gap_angstrom")
        ),
        min_surface_gap_angstrom=min_gap,
        max_overlap_angstrom=max(
            float(internal.get("max_overlap_angstrom", 0.0)),
            float((cross or {}).get("max_overlap_angstrom", 0.0)),
        ),
        min_vdw_distance_ratio=min_ratio,
        max_clash_severity=max(
            float(internal.get("max_clash_severity", 0.0)),
            float((cross or {}).get("max_clash_severity", 0.0)),
        ),
        internal_clash_pair_count=int(
            internal.get("clash_pair_count", 0)
        ),
        receptor_ligand_clash_pair_count=int(
            (cross or {}).get("clash_pair_count", 0)
        ),
        clash_pair_count=total_clashes,
        ligand_ligand_contact_count=int(
            internal.get("contact_count", 0)
        ),
        receptor_ligand_contact_count=int(
            (cross or {}).get("contact_count", 0)
        ),
        checks=checks,
        evaluated_checks=evaluated_checks,
        complete=complete,
        valid_within_evaluated_scope=valid_within_evaluated_scope,
        blockers=tuple(blockers),
        not_evaluated_reasons=not_evaluated_reasons,
        role_failure_counts=role_failure_counts,
        reported_clash_pairs=tuple(reported_pairs),
        clash_pairs_truncated=clash_pairs_truncated,
        minimum_distance_global=minimum_distance_global,
        minimum_distance_scope=minimum_distance_scope,
        observability_limits=tuple(observability_limits),
        posebusters_minimum_distance_checked=posebusters_checked,
        posebusters_minimum_distance_angstrom=(
            posebusters_check.get("min_distance_angstrom")
            if posebusters_checked
            else None
        ),
        posebusters_minimum_distance_ratio=(
            posebusters_check.get("min_ratio") if posebusters_checked else None
        ),
        posebusters_minimum_distance_passed=posebusters_passed,
        posebusters_clash_pair_count=int(
            posebusters_check.get("clash_pair_count", 0)
        ),
        posebusters_ligand_atom_count=int(
            posebusters_check.get("ligand_atom_count", 0)
        ),
        posebusters_receptor_atom_count=int(
            posebusters_check.get("receptor_atom_count", 0)
        ),
        posebusters_minimum_distance_rule=str(
            posebusters_check.get(
                "rule", "posebusters_redock_vdw_ratio_ge_0.75"
            )
        ),
        internal_dg_clash_checked=dg_clash_checked,
        internal_dg_clash_passed=dg_clash_passed,
        internal_dg_clash_pair_count=int(
            dg_internal.get("clash_pair_count", 0)
        ),
        internal_dg_min_bound_percent_error=(
            None
            if dg_internal.get("min_bound_percent_error") is None
            else float(dg_internal["min_bound_percent_error"])
        ),
        internal_dg_topology_sha256=(
            None
            if dg_internal.get("topology_sha256") is None
            else str(dg_internal["topology_sha256"])
        ),
        stereochemistry_checked=stereo_checked,
        stereochemistry_matches=stereo_matches,
        reference_isomeric_smiles=reference_smiles,
        pose_isomeric_smiles=pose_smiles,
        stereochemistry_error=stereo_error,
        flatness_checked=flatness_checked,
        flatness_passed=flatness_passed,
        flatness_systems_checked=flatness_systems_checked,
        flatness_systems_passed=flatness_systems_passed,
        flatness_max_distance_angstrom=flatness_max_distance,
        flatness_threshold_angstrom=flatness_threshold,
        flatness_rule=flatness_rule,
        flatness_error=flatness_error,
    )



def _posebusters_batch_prepare(
    ligand_elements: Sequence[str] | None,
    receptor_coordinates: Any | None,
    receptor_elements: Sequence[str] | None,
    receptor_roles: Sequence[str] | None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None:
    if receptor_coordinates is None or not receptor_elements:
        return None
    lig_keep = [
        index
        for index, element in enumerate(ligand_elements or ())
        if str(element).strip().upper() not in {"H", "D"}
    ]
    rec_key = (
        _tensor_bytes_sha256(receptor_coordinates),
        tuple(receptor_elements),
        tuple(receptor_roles or ()),
    )
    with _DIAGNOSTIC_CACHE_LOCK:
        cached_receptor = _POSEBUSTERS_RECEPTOR_CACHE.get(rec_key)
        if cached_receptor is not None:
            _POSEBUSTERS_RECEPTOR_CACHE.move_to_end(rec_key)
    if cached_receptor is None:
        rec_roles = tuple(receptor_roles or ())
        rec_keep: list[int] = []
        for index, element in enumerate(receptor_elements):
            symbol = str(element).strip().upper()
            if symbol in {"H", "D"}:
                continue
            if symbol in POSEBUSTERS_INORGANIC_COFACTOR_ELEMENTS:
                continue
            if rec_roles:
                role = rec_roles[index] if index < len(rec_roles) else "receptor"
                if _contains_water_role(role) or _contains_cofactor_role(role):
                    continue
            rec_keep.append(index)
        rec_keep_arr = np.asarray(rec_keep, dtype=np.int64)
        rec_coords_np = (
            to_numpy(receptor_coordinates, dtype=np.float64)[rec_keep_arr]
            .astype(np.float64, copy=True)
            if rec_keep
            else np.zeros((0, 3), dtype=np.float64)
        )
        rec_radii_np = np.asarray(
            [_pb_vdw_radius(receptor_elements[i]) for i in rec_keep],
            dtype=np.float64,
        )
        cached_receptor = (rec_coords_np, rec_radii_np)
        with _DIAGNOSTIC_CACHE_LOCK:
            _POSEBUSTERS_RECEPTOR_CACHE[rec_key] = cached_receptor
            while (
                len(_POSEBUSTERS_RECEPTOR_CACHE)
                > _POSEBUSTERS_RECEPTOR_CACHE_MAX
            ):
                _POSEBUSTERS_RECEPTOR_CACHE.popitem(last=False)
    rec_coords_np, rec_radii_np = cached_receptor
    if not lig_keep or int(rec_coords_np.shape[0]) == 0:
        return None
    lig_radii = np.asarray(
        [_pb_vdw_radius(ligand_elements[i]) for i in lig_keep],
        dtype=np.float64,
    )
    return (
        np.asarray(lig_keep, dtype=np.int64),
        lig_radii,
        rec_coords_np,
        rec_radii_np,
    )


def _batch_finalize_scope(
    raw: Mapping[str, Any],
    method: str,
    evaluated: bool,
    context: _PreparedContext,
    config: ValidityDiagnosticConfig,
    scope: str,
    full_pair_count: int,
    occupied_cells: int | None,
) -> dict[str, object]:
    result = _native_scope_result(raw, context, scope)
    result["evaluated"] = bool(evaluated)
    if scope == "receptor_ligand":
        result["full_cartesian_pair_count"] = int(full_pair_count)
        result["occupied_receptor_cell_count"] = (
            int(occupied_cells)
            if occupied_cells is not None
            else None
        )
    if not evaluated:
        result["conclusive"] = False
        result["method"] = "sparse"
        return result
    if method in ("bruteforce_fallback", "bruteforce"):
        result["conclusive"] = True
        result["method"] = method
        return result
    if method == "unresolved_above_cap":
        return _without_minimum_metrics(result)
    result["conclusive"] = (
        result["min_surface_gap_angstrom"] is not None
        and float(result["min_surface_gap_angstrom"]) <= 0.0
    )
    result["method"] = "sparse"
    return result


def _diagnose_pose_batch_full_native(
    batch: np.ndarray,
    ligand_elements: Sequence[str] | None,
    receptor_coordinates: object | None,
    receptor_elements: Sequence[str] | None,
    *,
    ligand_roles: Sequence[str] | None,
    receptor_roles: Sequence[str] | None,
    excluded_nonbonded_pairs: Sequence[tuple[int, int]],
    bond_pairs: Sequence[tuple[int, int]],
    active_config: ValidityDiagnosticConfig,
    algorithm: str,
    reference_ligand_system: Any | None,
    reference_ligand_coordinates: object | None,
    reference_stereochemistry_profile: Mapping[str, Any] | None,
) -> list[PoseValidityDiagnostic] | None:
    native = _native_validity_batch_function("p0_validity_batch_full")
    if native is None:
        return None
    exempt = HYDROGEN_ELEMENTS | METAL_ELEMENTS
    if any(
        str(element).strip().upper() in exempt
        for element in (ligand_elements or ())
    ) or any(
        str(element).strip().upper() in exempt
        for element in (receptor_elements or ())
    ):
        return None
    pose_count = int(batch.shape[0])
    try:
        base_context = _prepare_context(
            batch[0],
            ligand_elements,
            ligand_roles,
            receptor_coordinates,
            receptor_elements,
            receptor_roles,
            excluded_nonbonded_pairs,
            bond_pairs,
            active_config,
        )
        active_indices = np.asarray(
            base_context.ligand_original_indices, dtype=np.int64
        )
        active_batch = np.ascontiguousarray(
            batch[:, active_indices, :], dtype=np.float64
        )
        receptor_present = base_context.receptor_coordinates is not None
        receptor_coords = np.ascontiguousarray(
            base_context.receptor_coordinates
            if receptor_present
            else np.zeros((0, 3), dtype=np.float64),
            dtype=np.float64,
        )
        receptor_radii = np.asarray(
            base_context.receptor_radii if receptor_present else [],
            dtype=np.float64,
        )
        receptor_role_ids = np.asarray(
            base_context.receptor_role_ids if receptor_present else [],
            dtype=np.int64,
        )
        receptor_original_indices = np.asarray(
            base_context.receptor_original_indices if receptor_present else [],
            dtype=np.int64,
        )
        prepared = _posebusters_batch_prepare(
            ligand_elements,
            receptor_coordinates,
            receptor_elements,
            receptor_roles,
        )
        if prepared is None:
            pb_lig_indices = np.zeros(0, dtype=np.int64)
            pb_lig_radii = np.zeros(0, dtype=np.float64)
            pb_rec_coords = np.zeros((0, 3), dtype=np.float64)
            pb_rec_radii = np.zeros(0, dtype=np.float64)
        else:
            lig_keep, lig_radii_pb, rec_coords_pb, rec_radii_pb = prepared
            pb_lig_indices = np.ascontiguousarray(lig_keep, dtype=np.int64)
            pb_lig_radii = np.ascontiguousarray(lig_radii_pb, dtype=np.float64)
            pb_rec_coords = np.ascontiguousarray(rec_coords_pb, dtype=np.float64)
            pb_rec_radii = np.ascontiguousarray(rec_radii_pb, dtype=np.float64)
        dg_first = np.zeros(0, dtype=np.int64)
        dg_second = np.zeros(0, dtype=np.int64)
        dg_bounds = np.zeros(0, dtype=np.float64)
        dg_topology = None
        dg_key = None
        try:
            dg_key, dg_topology = _get_internal_dg_topology(
                ligand_elements or (),
                bond_pairs,
                reference_ligand_system,
            )
            if (
                dg_key is not None
                and isinstance(dg_topology, Mapping)
                and bool(dg_topology.get("checked"))
                and int(np.asarray(dg_topology["pair_first"]).size) > 0
            ):
                dg_first = np.ascontiguousarray(
                    dg_topology["pair_first"], dtype=np.int64
                )
                dg_second = np.ascontiguousarray(
                    dg_topology["pair_second"], dtype=np.int64
                )
                dg_bounds = np.ascontiguousarray(
                    dg_topology["lower_bounds"], dtype=np.float64
                )
        except Exception:
            dg_first = np.zeros(0, dtype=np.int64)
            dg_second = np.zeros(0, dtype=np.int64)
            dg_bounds = np.zeros(0, dtype=np.float64)
            dg_topology = None
            dg_key = None
        receptor_input_batch = (
            None
            if receptor_coordinates is None
            else _coords(
                receptor_coordinates,
                name="receptor_coordinates",
                require_nonempty=True,
            )
        )
        receptor_identity_batch = (
            None
            if receptor_input_batch is None
            else coordinate_identity_sha256(receptor_input_batch)
        )
        precomputed_config_fingerprint = active_config.fingerprint_sha256
        precomputed_radius_policy = _freeze(active_config.radius_policy.to_dict())
        identity_native = _native_validity_batch_function(
            "p0_validity_batch_coordinate_identities"
        )
        ligand_identities_batch = (
            list(identity_native(batch, P0_COORDINATE_IDENTITY_SCHEMA_ID))
            if identity_native is not None
            else None
        )
        rows = native(
            active_batch,
            batch,
            np.ascontiguousarray(base_context.ligand_radii, dtype=np.float64),
            np.ascontiguousarray(base_context.ligand_role_ids, dtype=np.int64),
            len(base_context.ligand_role_labels),
            np.ascontiguousarray(
                base_context.ligand_excluded_matrix, dtype=bool
            ).view(np.uint8),
            receptor_coords,
            receptor_radii,
            receptor_role_ids,
            len(base_context.receptor_role_labels),
            np.asarray(base_context.ligand_original_indices, dtype=np.int64),
            receptor_original_indices,
            bool(receptor_present),
            float(active_config.cell_size_angstrom),
            int(active_config.neighbor_cell_radius),
            int(active_config.max_ligand_pair_checks),
            int(active_config.max_receptor_candidate_pairs),
            float(active_config.severe_overlap_scale),
            float(active_config.contact_cutoff_angstrom),
            int(active_config.max_reported_pairs),
            pb_lig_indices,
            pb_lig_radii,
            pb_rec_coords,
            pb_rec_radii,
            float(POSEBUSTERS_CLASH_CUTOFF),
            dg_first,
            dg_second,
            dg_bounds,
            float(INTERNAL_DG_CLASH_THRESHOLD),
        )
        results: list[PoseValidityDiagnostic] = []
        for pose_index in range(pose_count):
            row = rows[pose_index]
            internal_raw = row["internal"]
            cross_raw = row["cross"]
            if internal_raw.get("cap_exceeded") is not None:
                raise ValidityCapError(
                    "max_ligand_pair_checks",
                    active_config.max_ligand_pair_checks,
                    int(internal_raw["cap_exceeded"]),
                )
            if (
                cross_raw is not None
                and cross_raw.get("cap_exceeded") is not None
            ):
                raise ValidityCapError(
                    "max_receptor_candidate_pairs",
                    active_config.max_receptor_candidate_pairs,
                    int(cross_raw["cap_exceeded"]),
                )
            context_pose = replace(
                base_context,
                ligand_coordinates=np.ascontiguousarray(active_batch[pose_index]),
            )
            internal = _batch_finalize_scope(
                internal_raw,
                str(row["internal_method"]),
                bool(row["internal_evaluated"]),
                context_pose,
                active_config,
                "ligand_ligand",
                base_context.ligand_ligand_full_pair_count,
                None,
            )
            cross = None
            if cross_raw is not None:
                cross = _batch_finalize_scope(
                    cross_raw,
                    str(row["cross_method"]),
                    bool(row["cross_evaluated"]),
                    context_pose,
                    active_config,
                    "receptor_ligand",
                    base_context.receptor_ligand_full_pair_count,
                    row.get("cross_occupied_receptor_cell_count"),
                )
            pb_raw = row.get("posebusters")
            posebusters = None
            if pb_raw is not None and prepared is not None:
                md = float(pb_raw["min_distance_angstrom"])
                mr = float(pb_raw["min_ratio"])
                posebusters = {
                    "checked": True,
                    "passed": bool(mr >= POSEBUSTERS_CLASH_CUTOFF - 1.0e-12),
                    "min_distance_angstrom": md,
                    "min_ratio": mr,
                    "clash_pair_count": int(pb_raw["clash_pair_count"]),
                    "ligand_atom_count": int(prepared[0].size),
                    "receptor_atom_count": int(prepared[2].shape[0]),
                    "rule": "posebusters_redock_vdw_ratio_ge_0.75",
                }
            dg_raw = row.get("dg")
            dg_internal = None
            if dg_raw is not None and dg_key is not None and dg_topology is not None:
                dg_internal = {
                    "checked": True,
                    "passed": bool(dg_raw["passed"]),
                    "clash_pair_count": int(dg_raw["clash_pair_count"]),
                    "min_bound_percent_error": float(
                        dg_raw["min_bound_percent_error"]
                    ),
                    "topology_sha256": str(dg_key[-1]),
                    "heavy_atom_count": int(dg_topology.get("heavy_atom_count", 0)),
                    "evaluated_pair_count": int(dg_first.size),
                }
            results.append(
                diagnose_pose(
                    batch[pose_index],
                    ligand_elements,
                    receptor_coordinates,
                    receptor_elements,
                    ligand_roles=ligand_roles,
                    receptor_roles=receptor_roles,
                    excluded_nonbonded_pairs=excluded_nonbonded_pairs,
                    bond_pairs=bond_pairs,
                    config=active_config,
                    algorithm=algorithm,
                    reference_ligand_system=reference_ligand_system,
                    reference_ligand_coordinates=reference_ligand_coordinates,
                    reference_stereochemistry_profile=reference_stereochemistry_profile,
                    _precomputed_context=context_pose,
                    _precomputed_internal=internal,
                    _precomputed_cross=cross,
                    _precomputed_posebusters=posebusters,
                    _precomputed_dg_internal=dg_internal,
                    _precomputed_ligand_input=np.ascontiguousarray(batch[pose_index]),
                    _precomputed_receptor_input=receptor_input_batch,
                    _precomputed_receptor_identity=receptor_identity_batch,
                    _precomputed_ligand_identity=(
                        ligand_identities_batch[pose_index]
                        if ligand_identities_batch is not None
                        else None
                    ),
                    _precomputed_config_fingerprint=precomputed_config_fingerprint,
                    _precomputed_radius_policy=precomputed_radius_policy,
                )
            )
        return results
    except ValidityCapError:
        raise
    except Exception:
        return None


def diagnose_pose_batch(
    ligand_coordinates: object,
    ligand_elements: Sequence[str] | None,
    receptor_coordinates: object | None = None,
    receptor_elements: Sequence[str] | None = None,
    *,
    ligand_roles: Sequence[str] | None = None,
    receptor_roles: Sequence[str] | None = None,
    excluded_nonbonded_pairs: Sequence[tuple[int, int]] = (),
    bond_pairs: Sequence[tuple[int, int]] = (),
    config: ValidityDiagnosticConfig | None = None,
    algorithm: str = "sparse",
    reference_ligand_system: Any | None = None,
    reference_ligand_coordinates: object | None = None,
    reference_stereochemistry_profile: Mapping[str, Any] | None = None,
) -> list[PoseValidityDiagnostic]:
    """Batch form of ``diagnose_pose`` using a single Rust/Rayon call.

    The batch path computes the expensive internal/cross sparse and brute-force
    scope metrics for all poses in one native call, then assembles the same
    ``PoseValidityDiagnostic`` objects as the per-pose reference.  Missing
    native symbols, a disabled toggle, non-sparse algorithms, or any native
    error fall back losslessly to the per-pose Python loop.
    """
    if algorithm not in ALLOWED_ALGORITHMS:
        raise ValidityDiagnosticError(
            "invalid_algorithm",
            "algorithm must be 'sparse' or 'brute_force'",
        )
    active_config = config or ValidityDiagnosticConfig()
    try:
        batch = np.asarray(ligand_coordinates, dtype=np.float64)
    except Exception as exc:
        raise ValidityDiagnosticError(
            "invalid_coordinates",
            "ligand_coordinates batch is not convertible to coordinates",
        ) from exc
    if (
        batch.ndim != 3
        or int(batch.shape[-1]) != 3
        or int(batch.shape[1]) < 1
    ):
        raise ValidityDiagnosticError(
            "invalid_coordinates",
            "ligand_coordinates batch must have shape [P,N,3]",
        )
    if not bool(np.isfinite(batch).all()):
        raise ValidityDiagnosticError(
            "non_finite_coordinates",
            "ligand_coordinates batch must contain finite coordinates",
        )
    batch = np.ascontiguousarray(batch, dtype=np.float64)
    pose_count = int(batch.shape[0])
    if pose_count == 0:
        return []

    if algorithm == "sparse":
        full_results = _diagnose_pose_batch_full_native(
            batch,
            ligand_elements,
            receptor_coordinates,
            receptor_elements,
            ligand_roles=ligand_roles,
            receptor_roles=receptor_roles,
            excluded_nonbonded_pairs=excluded_nonbonded_pairs,
            bond_pairs=bond_pairs,
            active_config=active_config,
            algorithm=algorithm,
            reference_ligand_system=reference_ligand_system,
            reference_ligand_coordinates=reference_ligand_coordinates,
            reference_stereochemistry_profile=reference_stereochemistry_profile,
        )
        if full_results is not None:
            return full_results

    def _fallback() -> list[PoseValidityDiagnostic]:
        return [
            diagnose_pose(
                batch[index],
                ligand_elements,
                receptor_coordinates,
                receptor_elements,
                ligand_roles=ligand_roles,
                receptor_roles=receptor_roles,
                excluded_nonbonded_pairs=excluded_nonbonded_pairs,
                bond_pairs=bond_pairs,
                config=active_config,
                algorithm=algorithm,
                reference_ligand_system=reference_ligand_system,
                reference_ligand_coordinates=reference_ligand_coordinates,
                reference_stereochemistry_profile=reference_stereochemistry_profile,
            )
            for index in range(pose_count)
        ]

    native = _native_validity_function("p0_validity_batch_sparse")
    if native is None or algorithm != "sparse":
        return _fallback()
    try:
        base_context = _prepare_context(
            batch[0],
            ligand_elements,
            ligand_roles,
            receptor_coordinates,
            receptor_elements,
            receptor_roles,
            excluded_nonbonded_pairs,
            bond_pairs,
            active_config,
        )
        if _cross_exemption_requires_python(base_context):
            return _fallback()
        active_indices = np.asarray(
            base_context.ligand_original_indices, dtype=np.int64
        )
        active_batch = np.ascontiguousarray(
            batch[:, active_indices, :], dtype=np.float64
        )
        receptor_present = base_context.receptor_coordinates is not None
        receptor_coords = np.ascontiguousarray(
            base_context.receptor_coordinates
            if receptor_present
            else np.zeros((0, 3), dtype=np.float64),
            dtype=np.float64,
        )
        receptor_radii = np.asarray(
            base_context.receptor_radii
            if receptor_present
            else [],
            dtype=np.float64,
        )
        receptor_role_ids = np.asarray(
            base_context.receptor_role_ids
            if receptor_present
            else [],
            dtype=np.int64,
        )
        receptor_original_indices = np.asarray(
            base_context.receptor_original_indices
            if receptor_present
            else [],
            dtype=np.int64,
        )
        posebusters_batch: list[dict[str, object]] | None = None
        posebusters_native = _native_validity_function(
            "p0_validity_batch_posebusters"
        )
        if posebusters_native is not None:
            try:
                prepared = _posebusters_batch_prepare(
                    ligand_elements,
                    receptor_coordinates,
                    receptor_elements,
                    receptor_roles,
                )
                if prepared is not None:
                    lig_keep, lig_radii_pb, rec_coords_pb, rec_radii_pb = prepared
                    lig_coords_pb = np.ascontiguousarray(
                        batch[:, lig_keep, :], dtype=np.float64
                    )
                    min_d, min_r, clashes = posebusters_native(
                        lig_coords_pb,
                        lig_radii_pb,
                        rec_coords_pb,
                        rec_radii_pb,
                        float(POSEBUSTERS_CLASH_CUTOFF),
                    )
                    posebusters_batch = []
                    for pose_index in range(pose_count):
                        md = float(min_d[pose_index])
                        mr = float(min_r[pose_index])
                        posebusters_batch.append(
                            {
                                "checked": True,
                                "passed": bool(
                                    mr
                                    >= POSEBUSTERS_CLASH_CUTOFF - 1.0e-12
                                ),
                                "min_distance_angstrom": md,
                                "min_ratio": mr,
                                "clash_pair_count": int(clashes[pose_index]),
                                "ligand_atom_count": len(lig_keep),
                                "receptor_atom_count": int(rec_coords_pb.shape[0]),
                                "rule": "posebusters_redock_vdw_ratio_ge_0.75",
                            }
                        )
            except Exception:
                posebusters_batch = None
        receptor_input_batch = (
            None
            if receptor_coordinates is None
            else _coords(
                receptor_coordinates,
                name="receptor_coordinates",
                require_nonempty=True,
            )
        )
        receptor_identity_batch = (
            None
            if receptor_input_batch is None
            else coordinate_identity_sha256(receptor_input_batch)
        )
        dg_batch: list[dict[str, object]] | None = None
        dg_native = _native_validity_function(
            "p0_validity_batch_dg_steric_clash"
        )
        if dg_native is not None:
            try:
                dg_key, dg_topology = _get_internal_dg_topology(
                    ligand_elements or (),
                    bond_pairs,
                    reference_ligand_system,
                )
                if (
                    dg_key is not None
                    and isinstance(dg_topology, Mapping)
                    and bool(dg_topology.get("checked"))
                    and int(np.asarray(dg_topology["pair_first"]).size) > 0
                ):
                    pair_first_dg = np.ascontiguousarray(
                        dg_topology["pair_first"], dtype=np.int64
                    )
                    pair_second_dg = np.ascontiguousarray(
                        dg_topology["pair_second"], dtype=np.int64
                    )
                    lower_bounds_dg = np.ascontiguousarray(
                        dg_topology["lower_bounds"], dtype=np.float64
                    )
                    passed, clashes, min_bpes = dg_native(
                        batch,
                        pair_first_dg,
                        pair_second_dg,
                        lower_bounds_dg,
                        float(INTERNAL_DG_CLASH_THRESHOLD),
                    )
                    dg_batch = []
                    for pose_index in range(pose_count):
                        dg_batch.append(
                            {
                                "checked": True,
                                "passed": bool(passed[pose_index]),
                                "clash_pair_count": int(clashes[pose_index]),
                                "min_bound_percent_error": float(
                                    min_bpes[pose_index]
                                ),
                                "topology_sha256": str(dg_key[-1]),
                                "heavy_atom_count": int(
                                    dg_topology.get("heavy_atom_count", 0)
                                ),
                                "evaluated_pair_count": int(pair_first_dg.size),
                            }
                        )
            except Exception:
                dg_batch = None
        rows = native(
            active_batch,
            np.ascontiguousarray(
                base_context.ligand_radii, dtype=np.float64
            ),
            np.ascontiguousarray(
                base_context.ligand_role_ids, dtype=np.int64
            ),
            len(base_context.ligand_role_labels),
            np.ascontiguousarray(
                base_context.ligand_excluded_matrix, dtype=bool
            ).view(np.uint8),
            receptor_coords,
            receptor_radii,
            receptor_role_ids,
            len(base_context.receptor_role_labels),
            np.asarray(
                base_context.ligand_original_indices, dtype=np.int64
            ),
            receptor_original_indices,
            bool(receptor_present),
            float(active_config.cell_size_angstrom),
            int(active_config.neighbor_cell_radius),
            int(active_config.max_ligand_pair_checks),
            int(active_config.max_receptor_candidate_pairs),
            float(active_config.severe_overlap_scale),
            float(active_config.contact_cutoff_angstrom),
            int(active_config.max_reported_pairs),
        )
        results: list[PoseValidityDiagnostic] = []
        for pose_index in range(pose_count):
            row = rows[pose_index]
            internal_raw = row["internal"]
            cross_raw = row["cross"]
            if internal_raw.get("cap_exceeded") is not None:
                raise ValidityCapError(
                    "max_ligand_pair_checks",
                    active_config.max_ligand_pair_checks,
                    int(internal_raw["cap_exceeded"]),
                )
            if (
                cross_raw is not None
                and cross_raw.get("cap_exceeded") is not None
            ):
                raise ValidityCapError(
                    "max_receptor_candidate_pairs",
                    active_config.max_receptor_candidate_pairs,
                    int(cross_raw["cap_exceeded"]),
                )
            context_pose = replace(
                base_context,
                ligand_coordinates=np.ascontiguousarray(
                    active_batch[pose_index]
                ),
            )
            internal = _batch_finalize_scope(
                internal_raw,
                str(row["internal_method"]),
                bool(row["internal_evaluated"]),
                context_pose,
                active_config,
                "ligand_ligand",
                base_context.ligand_ligand_full_pair_count,
                None,
            )
            cross = None
            if cross_raw is not None:
                cross = _batch_finalize_scope(
                    cross_raw,
                    str(row["cross_method"]),
                    bool(row["cross_evaluated"]),
                    context_pose,
                    active_config,
                    "receptor_ligand",
                    base_context.receptor_ligand_full_pair_count,
                    row.get("cross_occupied_receptor_cell_count"),
                )
            results.append(
                diagnose_pose(
                    batch[pose_index],
                    ligand_elements,
                    receptor_coordinates,
                    receptor_elements,
                    ligand_roles=ligand_roles,
                    receptor_roles=receptor_roles,
                    excluded_nonbonded_pairs=excluded_nonbonded_pairs,
                    bond_pairs=bond_pairs,
                    config=active_config,
                    algorithm=algorithm,
                    reference_ligand_system=reference_ligand_system,
                    reference_ligand_coordinates=reference_ligand_coordinates,
                    reference_stereochemistry_profile=reference_stereochemistry_profile,
                    _precomputed_context=context_pose,
                    _precomputed_internal=internal,
                    _precomputed_cross=cross,
                    _precomputed_posebusters=(
                        posebusters_batch[pose_index]
                        if posebusters_batch is not None
                        else None
                    ),
                    _precomputed_ligand_input=np.ascontiguousarray(
                        batch[pose_index]
                    ),
                    _precomputed_receptor_input=receptor_input_batch,
                    _precomputed_receptor_identity=receptor_identity_batch,
                    _precomputed_dg_internal=(
                        dg_batch[pose_index]
                        if dg_batch is not None
                        else None
                    ),
                )
            )
        return results
    except ValidityCapError:
        raise
    except Exception:
        return _fallback()


_COMPARABLE_METRICS = (
    "active_ligand_atom_count",
    "active_receptor_atom_count",
    "internal_clash_pair_count",
    "receptor_ligand_clash_pair_count",
    "clash_pair_count",
    "ligand_ligand_contact_count",
    "receptor_ligand_contact_count",
    "min_atom_distance_angstrom",
    "min_surface_gap_angstrom",
    "max_overlap_angstrom",
    "min_vdw_distance_ratio",
    "max_clash_severity",
    "role_failure_counts",
)


def verify_sparse_against_bruteforce(
    ligand_coordinates: object,
    ligand_elements: Sequence[str] | None,
    receptor_coordinates: object | None = None,
    receptor_elements: Sequence[str] | None = None,
    *,
    ligand_roles: Sequence[str] | None = None,
    receptor_roles: Sequence[str] | None = None,
    excluded_nonbonded_pairs: Sequence[tuple[int, int]] = (),
    bond_pairs: Sequence[tuple[int, int]] = (),
    config: ValidityDiagnosticConfig | None = None,
) -> dict[str, object]:
    """Compare sparse and independent brute-force diagnostics on identical input.

    Algorithm-dependent work counters are intentionally excluded: a conclusive
    sparse scan evaluates only neighborhood candidates while brute force
    evaluates every pair.  The compared metrics cover the observable verdict
    inputs, not how many pairs each algorithm had to inspect.
    """

    active_config = config or ValidityDiagnosticConfig()
    sparse = diagnose_pose(
        ligand_coordinates,
        ligand_elements,
        receptor_coordinates,
        receptor_elements,
        ligand_roles=ligand_roles,
        receptor_roles=receptor_roles,
        excluded_nonbonded_pairs=excluded_nonbonded_pairs,
        bond_pairs=bond_pairs,
        config=active_config,
        algorithm="sparse",
    ).to_dict()
    brute_force = diagnose_pose(
        ligand_coordinates,
        ligand_elements,
        receptor_coordinates,
        receptor_elements,
        ligand_roles=ligand_roles,
        receptor_roles=receptor_roles,
        excluded_nonbonded_pairs=excluded_nonbonded_pairs,
        bond_pairs=bond_pairs,
        config=active_config,
        algorithm="brute_force",
    ).to_dict()
    mismatches: list[str] = []
    for name in _COMPARABLE_METRICS:
        left = sparse.get(name)
        right = brute_force.get(name)
        if isinstance(left, float) or isinstance(right, float):
            if left is None or right is None:
                if left != right:
                    mismatches.append(name)
            elif abs(float(left) - float(right)) > 1.0e-9:
                mismatches.append(name)
        elif left != right:
            mismatches.append(name)
    return {
        "agrees": not mismatches,
        "mismatches": mismatches,
        "compared_metrics": list(_COMPARABLE_METRICS),
        "sparse_fingerprint_sha256": sparse["fingerprint_sha256"],
        "brute_force_fingerprint_sha256": brute_force["fingerprint_sha256"],
        "sparse_minimum_distance_scope": sparse["minimum_distance_scope"],
        "brute_force_minimum_distance_scope": brute_force[
            "minimum_distance_scope"
        ],
    }
