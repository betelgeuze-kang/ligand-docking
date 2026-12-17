"""R7-SF-1A 1gpk input-preparation contract REV2 (static, synthetic-only).

This module turns a CASF-candidate record (a 37-atom explicit-H RDKit ligand
plus frozen REV7 metadata) into an immutable ligand-system record, builds a
common 1gpk target contract (receptor fingerprint + ATOM-universe pocket +
reference-ligand binding), and binds exactly the four approved candidates to
their frozen CASF file SHA and REV7 mapping SHA.

Nothing here loads a real CASF/PDB/SDF input, runs minimization or docking,
imports the native extension, or calls a scorer.  The only chemistry operations
are RDKit sanitization and, under an explicit opt-in policy only, hydrogen
addition (``AddHs(addCoords=True)``); the authoritative hydrogen-geometry gate
from ``docking.hydrogen_geometry`` is reused rather than re-implemented.

Policy summary
--------------
* ``PRESERVE_EXPLICIT_H`` is the default SF-1A policy.  The real frozen 1gpk
  CASF candidates contain explicit hydrogens (37 atoms = 18 heavy + 19 H,
  C15H19N2O); all 37 coordinates, atom indices, atom order, bond graph and
  formal charges are preserved.  Explicit hydrogens are never stripped, added
  or regenerated.
* ``REBUILD_H_FROM_HEAVY`` is explicit opt-in only for a separate comparison:
  all source hydrogens are stripped, then hydrogens are rebuilt through the
  validated ``AddHs(addCoords=True)`` path with heavy-atom coordinates
  bit-identical before and after.  It is never selected automatically.
* Invalid input under the selected policy fails closed: there is no automatic
  regeneration, geometry repair, fallback or policy switch.
* Proxy hydrogens are rejected under ``PRESERVE_EXPLICIT_H``; all hydrogens
  must be explicit and mapped to exactly one heavy parent.
* Protonation/charge policy is explicit: formal charges come from the input,
  net formal charge must equal the declared expectation, and no tautomer or
  pH-based protonation state is guessed.  Partial charges are not assigned.
* The REV7 results TSV has no ``rev7_proposal_sha256`` column.  No proposal
  SHA is required, created or backfilled.  Binding order is frozen CASF file
  SHA -> REV7 candidate ID + mapping SHA -> SF-1A preparation.
* The request/preflight descriptor is always PENDING_APPROVAL / HOLD with
  ``evaluator_budget_used = 0``; global evaluator calls stay at 104.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
import hashlib
import json
import math
import struct
from typing import Any, Mapping, Sequence

from .external_scoring_context import canonical_element
from .hydrogen_geometry import (
    H_GEOMETRY_CONTRACT,
    HydrogenGeometryError,
    validate_hydrogen_geometry,
)
from .ligand_reference_connectivity import validate_bond_graph

__all__ = [
    "APPROVED_CANDIDATE_IDS",
    "APPROVED_REV7_MAPPING_SHAS",
    "CANDIDATE_SET_SHA256",
    "CASF_FILE_SHA_MISMATCH",
    "DEFAULT_PREPARATION_POLICY",
    "DOCKING_PROPOSAL_FINGERPRINT_CONTRACT",
    "EVALUATOR_GLOBAL_CALLS_AT_AUTHORING",
    "EXPECTED_CANDIDATE_ATOM_COUNT",
    "EXPECTED_CANDIDATE_ELEMENT_COUNTS",
    "EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT",
    "EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT",
    "EXPECTED_NET_CHARGE",
    "FROZEN_CASF_CANDIDATE_FILENAMES",
    "FROZEN_CASF_FILE_SHA256",
    "FRAME_COMPLEX_SHA256",
    "FRAME_FREEZE_SHA256",
    "PRESERVE_EXPLICIT_H",
    "PREPARATION_CONTRACT",
    "HYDROGEN_GEOMETRY_CONTRACT",
    "POPULATION_ROWS_SHA256",
    "REBUILD_H_FROM_HEAVY",
    "REFERENCE_CASF_FILE_SHA256",
    "REFERENCE_COORDINATES_STATUS",
    "REFERENCE_LIGAND_KEY",
    "REFERENCE_MAPPING_ARTIFACT_CONTRACT",
    "REFERENCE_MAPPING_ARTIFACT_PATH",
    "REFERENCE_MAPPING_ARTIFACT_SHA256",
    "REFERENCE_MAPPING_SHA256",
    "REQUEST_CONTRACT",
    "REV7_ROWS_SHA256",
    "SELECTION_FILE_SHA256",
    "SELECTION_SHA256",
    "SUPPORTED_PREPARATION_POLICIES",
    "TARGET_ID",
    "ApprovedCandidatePin",
    "ApprovedCandidateSet",
    "BoundPreparationSet",
    "CASFCandidateRecord",
    "CandidateBinding",
    "CandidateRequestEntry",
    "CommonTargetRecord",
    "PreparationError",
    "PreparationRequestDescriptor",
    "PreparedLigandRecord",
    "ReceptorInput",
    "ReceptorRecord",
    "ReferenceLigandRecord",
    "RequiredInput",
    "approved_candidate_set_with_proposals",
    "bind_candidates",
    "build_common_target",
    "default_approved_candidate_set",
    "default_approved_candidate_pins",
    "default_1gpk_reference",
    "docking_proposal_fingerprint",
    "frozen_casf_candidate_bindings",
    "prevalidate_frozen_casf_candidate_binding",
    "verify_frozen_binding_pins",
    "expected_1gpk_candidate_expectations",
    "preflight_preparation_request",
    "prepare_common_receptor",
    "prepare_ligand",
    "hydrogen_geometry_evidence",
    "prepared_ligand_sha256",
    "validate_prepared_hydrogen_geometry",
    "verify_common_target",
    "verify_heavy_atom_invariance",
    "verify_prepared_ligand",
    "verify_receptor_record",
    "verify_source_preservation",
    # error codes (stable strings)
    "ATOM_COUNT_MISMATCH",
    "ATOM_ORDER_MISMATCH",
    "ATOM_TYPING_MISMATCH",
    "CANDIDATE_INVALID",
    "CANDIDATE_MISSING",
    "CANDIDATE_NOT_APPROVED",
    "CANDIDATE_ORDER_MISMATCH",
    "CHARGE_MISMATCH",
    "DUPLICATE_CANDIDATE",
    "ELEMENT_COMPOSITION_MISMATCH",
    "EXPLICIT_HYDROGEN_INPUT",
    "EXPLICIT_HYDROGEN_MISSING",
    "HEAVY_ATOM_COORDINATE_CHANGED",
    "HYDROGEN_ADDITION_FAILED",
    "HYDROGEN_GEOMETRY_INVALID",
    "HYDROGEN_PARENT_MAP_INVALID",
    "INVALID_FIELD",
    "INVALID_HEAVY_ATOM_GRAPH",
    "INVALID_MOLECULE",
    "INVALID_SHA256",
    "MISSING_CONFORMER",
    "NONFINITE_COORDINATE",
    "POCKET_INVALID",
    "POCKET_SHA_MISMATCH",
    "PREPARATION_POLICY_INVALID",
    "RADICAL_UNSUPPORTED",
    "RDKIT_UNAVAILABLE",
    "RECEPTOR_SHA_MISMATCH",
    "REFERENCE_MISMATCH",
    "REFERENCE_MISSING",
    "REV7_MAPPING_SHA_MISMATCH",
    "REV7_ROWS_SHA_MISMATCH",
    "SOURCE_COORDINATE_CHANGED",
    "SANITIZATION_FAILED",
    "TARGET_ID_MISMATCH",
    "TOPOLOGY_MISMATCH",
    "UNSUPPORTED_ELEMENT",
]

# ---------------------------------------------------------------------------
# Contracts, policies and pinned 1gpk evidence values
# ---------------------------------------------------------------------------

PREPARATION_CONTRACT = "r7-sf1a-input-preparation/2.0.0"
HYDROGEN_GEOMETRY_CONTRACT = H_GEOMETRY_CONTRACT
REQUEST_CONTRACT = "r7-sf1a-input-preparation-request/2.0.0"
CANDIDATE_SET_CONTRACT = "r7-sf1-candidate-set/1.0.0"
SELECTION_CONTRACT = "r7-sf1-selection/1.0.0"
COMMON_TARGET_CONTRACT = "r7-sf1a-common-target/1.0.0"
BOUND_SET_CONTRACT = "r7-sf1a-bound-candidate-set/2.0.0"
PROPOSAL_PIN_CONTRACT = "r7-sf1a-rev7-proposal-pin/1.0.0"  # legacy, unused
RECEPTOR_FINGERPRINT_CONTRACT = "r7-sf1a-receptor-fingerprint/1.0.0"
POCKET_CONTRACT = "r7-sf1a-pocket-definition/1.0.0"
TOPOLOGY_CONTRACT = "r7-sf1a-ligand-topology/1.0.0"
CHARGE_CONTRACT = "r7-sf1a-formal-charge/1.0.0"
ATOM_TYPING_CONTRACT = "r7-sf1a-atom-typing/1.0.0"

SANITIZATION_POLICY = "rdkit-sanitize-fail-closed/1.0.0"
HYDROGEN_POLICY = "r7-sf1a-addhs-geometry-gate/1.0.0"
PRESERVE_EXPLICIT_H = "r7-sf1a-preserve-explicit-h/1.0.0"
REBUILD_H_FROM_HEAVY = "r7-sf1a-rebuild-h-from-heavy/1.0.0"
DEFAULT_PREPARATION_POLICY = PRESERVE_EXPLICIT_H
SUPPORTED_PREPARATION_POLICIES = (PRESERVE_EXPLICIT_H, REBUILD_H_FROM_HEAVY)
DOCKING_PROPOSAL_FINGERPRINT_CONTRACT = "r7-sf1a-docking-proposal-fingerprint/1.0.0"
PROTONATION_POLICY = "r7-sf1a-explicit-formal-charge/1.0.0"
CHARGE_POLICY = "r7-sf1a-formal-charge-only/1.0.0"
CHARGE_MODEL = "formal-charge/1.0.0"
POCKET_UNIVERSE = "ATOM"

HEAVY_ATOM_COORDINATE_TOLERANCE_ANGSTROM = 0.0
HYDROGEN_BOND_TOLERANCE_ANGSTROM = 0.10
HYDROGEN_ANGLE_TOLERANCE_DEGREES = 12.0
HYDROGEN_MINIMUM_CONTACT_ANGSTROM = 1.20
HYDROGEN_PARENT_MAP_CONTRACT = "r7-sf1a-hydrogen-parent-map/1.0.0"

TARGET_ID = "1gpk"
APPROVED_CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
CANDIDATE_SET_SHA256 = (
    "948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489"
)
#: ``selection_sha256`` recorded inside the selection artifact.
SELECTION_SHA256 = "cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd"
#: SHA-256 of the selection.json bytes themselves (both values are pinned).
SELECTION_FILE_SHA256 = (
    "5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996"
)
POPULATION_ROWS_PATH = "r7-evidence/r7-1a3b-rev7/selection/eligibility.rows.tsv"
POPULATION_ROWS_SHA256 = (
    "21cde3350d29b6dff4b69cf6a27a2b45fb7fd6560d0d0242dda7e1b5947e9a18"
)
REV7_ROWS_PATH = "r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv"
#: SHA-256 of the real REV7 results TSV bytes (columns include ``mapping_sha256``,
#: ``frame_complex_sha256`` and ``frame_freeze_sha256``; there is no
#: ``rev7_proposal_sha256`` column, and none is created or backfilled).
REV7_ROWS_SHA256 = "0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a"
SELECTION_PATH = "r7-evidence/r7-sf-1-selection/selection.json"

APPROVED_REV7_MAPPING_SHAS: dict[str, str] = {
    "1gpk_159": "2f009ea8af34219c9432a2ee965617600e84b811f276c7b6b1ff93d2570dd0b4",
    "1gpk_182": "82edaf39883b51890b53bbd56277a23d1dc50b5b8309e72130ce2663bde0424f",
    "1gpk_194": "3163bc79687c292fbe78c81b216a458c9b220fe51b77131d827f6ba8c72a4967",
    "1gpk_231": "e626e7a6dd364b67f36471b072cf16600658fd3f074e2f1d86a275bf4edb402e",
}
#: Frozen CASF 1gpk input file SHA-256 values from
#: ``docs/r7/R7-0-INPUT-FILES.sha256.tsv`` and ``r7-evidence/r7-1a2``.  The
#: reference ligand file is labelled ``1gpk_ligand`` (also accepted as the
#: manifest file label ``1gpk``).
FROZEN_CASF_FILE_SHA256: dict[str, str] = {
    "1gpk_ligand": "48613c7f493e0a8d575d7545009b7fdae577ee568aece4aee9f1a277b111f72d",
    "1gpk_159": "4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad",
    "1gpk_182": "c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038",
    "1gpk_194": "7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72",
    "1gpk_231": "747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe",
}
REFERENCE_CASF_FILE_SHA256 = FROZEN_CASF_FILE_SHA256["1gpk_ligand"]
REFERENCE_CASF_LIGAND_KEY = "1gpk_ligand"
#: Frozen CASF manifest ``file`` values for the four approved candidates.
#: The frozen files are extensionless: never append ``.pickle``.
FROZEN_CASF_CANDIDATE_FILENAMES: dict[str, str] = {
    "1gpk_159": "1gpk_159",
    "1gpk_182": "1gpk_182",
    "1gpk_194": "1gpk_194",
    "1gpk_231": "1gpk_231",
}
APPROVED_HEAVY_ATOM_COUNT = 18
EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT = 18
EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT = 19
EXPECTED_CANDIDATE_ATOM_COUNT = 37
EXPECTED_CANDIDATE_ELEMENT_COUNTS: tuple[tuple[str, int], ...] = (
    ("C", 15),
    ("H", 19),
    ("N", 2),
    ("O", 1),
)
EXPECTED_NET_CHARGE = 1

REFERENCE_LIGAND_KEY = "HUP:A:1540 "
REFERENCE_MAPPING_SHA256 = (
    "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645"
)
#: SHA-256 of the REV7 atom-correspondence *result* for the 1gpk reference
#: ligand (``REFERENCE_MAPPING_SHA256`` above).  This is intentionally distinct
#: from the byte SHA of the derived JSON reference-mapping artifact below.
REFERENCE_MAPPING_ARTIFACT_CONTRACT = "r7-sf1a-reference-mapping-artifact/1.0.0"
REFERENCE_MAPPING_ARTIFACT_PATH = (
    "r7-evidence/r7-1gpk-loader-w9/sf1a-reference-mapping-artifact.json"
)
#: Byte SHA-256 of the derived metadata-only JSON artifact.  Pinned after
#: deterministic generation from the stored REV7 evidence; it is NOT the REV7
#: result digest.
REFERENCE_MAPPING_ARTIFACT_SHA256 = (
    "e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e"
)
REFERENCE_COORDINATES_STATUS = "PENDING_COORDINATE_BINDING"
REFERENCE_LIGAND_ATOM_COUNT = 18
REFERENCE_COORDINATE_FRAME = "CARTESIAN_FROZEN_COMPLEX"
REFERENCE_FRAME_CONTRACT = "r7-1b6-frame-evidence/1.0.0"
FRAME_COMPLEX_SHA256 = (
    "e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08"
)
FRAME_FREEZE_SHA256 = "a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30"

EVALUATOR_GLOBAL_CALLS_AT_AUTHORING = 104
EVALUATOR_CALLS_THIS_CONTRACT = 0
EVALUATOR_CALLS_ALLOWED = 0
REQUEST_STATUS = "PENDING_APPROVAL"
EXECUTION_STATUS = "HOLD"

SUPPORTED_ELEMENTS = frozenset(
    {"H", "C", "N", "O", "F", "P", "S", "Cl", "Br", "I", "Mg", "Zn", "Ca", "Fe"}
)

# Stable refusal / error codes.
ATOM_COUNT_MISMATCH = "ATOM_COUNT_MISMATCH"
ATOM_ORDER_MISMATCH = "ATOM_ORDER_MISMATCH"
ATOM_TYPING_MISMATCH = "ATOM_TYPING_MISMATCH"
CANDIDATE_INVALID = "CANDIDATE_INVALID"
CANDIDATE_MISSING = "CANDIDATE_MISSING"
CANDIDATE_NOT_APPROVED = "CANDIDATE_NOT_APPROVED"
CANDIDATE_ORDER_MISMATCH = "CANDIDATE_ORDER_MISMATCH"
CHARGE_MISMATCH = "CHARGE_MISMATCH"
DUPLICATE_CANDIDATE = "DUPLICATE_CANDIDATE"
ELEMENT_COMPOSITION_MISMATCH = "ELEMENT_COMPOSITION_MISMATCH"
EXPLICIT_HYDROGEN_INPUT = "EXPLICIT_HYDROGEN_INPUT"
EXPLICIT_HYDROGEN_MISSING = "EXPLICIT_HYDROGEN_MISSING"
CASF_FILE_SHA_MISMATCH = "CASF_FILE_SHA_MISMATCH"
HEAVY_ATOM_COORDINATE_CHANGED = "HEAVY_ATOM_COORDINATE_CHANGED"
HYDROGEN_ADDITION_FAILED = "HYDROGEN_ADDITION_FAILED"
HYDROGEN_GEOMETRY_INVALID = "HYDROGEN_GEOMETRY_INVALID"
HYDROGEN_PARENT_MAP_INVALID = "HYDROGEN_PARENT_MAP_INVALID"
PREPARATION_POLICY_INVALID = "PREPARATION_POLICY_INVALID"
REV7_ROWS_SHA_MISMATCH = "REV7_ROWS_SHA_MISMATCH"
SOURCE_COORDINATE_CHANGED = "SOURCE_COORDINATE_CHANGED"
INVALID_FIELD = "INVALID_FIELD"
INVALID_HEAVY_ATOM_GRAPH = "INVALID_HEAVY_ATOM_GRAPH"
INVALID_MOLECULE = "INVALID_MOLECULE"
INVALID_SHA256 = "INVALID_SHA256"
MISSING_CONFORMER = "MISSING_CONFORMER"
NONFINITE_COORDINATE = "NONFINITE_COORDINATE"
POCKET_INVALID = "POCKET_INVALID"
POCKET_SHA_MISMATCH = "POCKET_SHA_MISMATCH"
RADICAL_UNSUPPORTED = "RADICAL_UNSUPPORTED"
RDKIT_UNAVAILABLE = "RDKIT_UNAVAILABLE"
RECEPTOR_SHA_MISMATCH = "RECEPTOR_SHA_MISMATCH"
REFERENCE_MISMATCH = "REFERENCE_MISMATCH"
REFERENCE_MISSING = "REFERENCE_MISSING"
REV7_MAPPING_SHA_MISMATCH = "REV7_MAPPING_SHA_MISMATCH"
REV7_PROPOSAL_SHA_MISMATCH = "REV7_PROPOSAL_SHA_MISMATCH"
REV7_PROPOSAL_SHA_MISSING = "REV7_PROPOSAL_SHA_MISSING"
SANITIZATION_FAILED = "SANITIZATION_FAILED"
TARGET_ID_MISMATCH = "TARGET_ID_MISMATCH"
TOPOLOGY_MISMATCH = "TOPOLOGY_MISMATCH"
UNSUPPORTED_ELEMENT = "UNSUPPORTED_ELEMENT"


class PreparationError(ValueError):
    """Fail-closed refusal from the 1gpk input-preparation contract."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        candidate_id: str | None = None,
        hydrogen_geometry: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.candidate_id = candidate_id
        self.hydrogen_geometry = hydrogen_geometry
        super().__init__(f"{code}: {message}")


# ---------------------------------------------------------------------------
# Canonical serialization / validation helpers
# ---------------------------------------------------------------------------


def _canonical_json(payload: object) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _canonical_sha256(payload: object) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _require_text(value: object, name: str, *, code: str = INVALID_FIELD) -> str:
    if not isinstance(value, str) or not value:
        raise PreparationError(code, f"{name} must be a non-empty string")
    return value


def _require_sha256(value: object, name: str, *, code: str = INVALID_SHA256) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(ch not in "0123456789abcdef" for ch in value)
        or value == "0" * 64
    ):
        raise PreparationError(
            code, f"{name} must be a non-zero 64-character lowercase hex SHA-256"
        )
    return value


def _require_int(
    value: object, name: str, *, minimum: int | None = None, code: str = INVALID_FIELD
) -> int:
    if type(value) is not int:
        raise PreparationError(code, f"{name} must be an integer")
    if minimum is not None and value < minimum:
        raise PreparationError(code, f"{name} must be >= {minimum}")
    return value


def _rdkit_chem() -> Any:
    try:
        from rdkit import Chem
    except Exception as exc:  # pragma: no cover - environment without RDKit
        raise PreparationError(
            RDKIT_UNAVAILABLE, f"RDKit is unavailable: {exc}"
        ) from exc
    return Chem


def _exact_keys(payload: object, expected: set[str], name: str) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping):
        raise PreparationError(INVALID_FIELD, f"{name} must be a JSON object")
    if set(payload) != expected:
        missing = sorted(expected - set(payload))
        extra = sorted(set(payload) - expected)
        raise PreparationError(
            INVALID_FIELD,
            f"{name} fields do not match contract (missing={missing}, extra={extra})",
        )
    return payload


def _normalize_element_order(values: object, name: str) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise PreparationError(INVALID_FIELD, f"{name} must be a sequence of elements")
    result: list[str] = []
    for raw in values:
        try:
            element = canonical_element(raw, name=name)
        except Exception as exc:
            raise PreparationError(
                INVALID_FIELD, f"{name} contains an invalid element"
            ) from exc
        if element not in SUPPORTED_ELEMENTS:
            raise PreparationError(
                UNSUPPORTED_ELEMENT, f"element {element} is not supported"
            )
        result.append(element)
    return tuple(result)


def _normalize_element_counts(values: object) -> tuple[tuple[str, int], ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise PreparationError(
            INVALID_FIELD, "expected_element_counts must be a sequence"
        )
    counts: dict[str, int] = {}
    for pair in values:
        if (
            isinstance(pair, (str, bytes))
            or not isinstance(pair, Sequence)
            or len(pair) != 2
        ):
            raise PreparationError(
                INVALID_FIELD,
                "expected_element_counts entries must be (element, count)",
            )
        element = pair[0]
        if not isinstance(element, str):
            raise PreparationError(INVALID_FIELD, "element count key must be a string")
        element = canonical_element(element, name="expected_element_counts")
        if element not in SUPPORTED_ELEMENTS:
            raise PreparationError(
                UNSUPPORTED_ELEMENT, f"element {element} is not supported"
            )
        count = pair[1]
        if type(count) is not int or count < 1:
            raise PreparationError(
                INVALID_FIELD, "element count must be a positive integer"
            )
        if element in counts:
            raise PreparationError(INVALID_FIELD, "element count keys must be unique")
        counts[element] = count
    return tuple(sorted(counts.items()))


def _element_counts_by_order(order: Sequence[str]) -> tuple[tuple[str, int], ...]:
    counts: dict[str, int] = {}
    for element in order:
        counts[element] = counts.get(element, 0) + 1
    return tuple(sorted(counts.items()))


def _atom_element_order(molecule: Any) -> tuple[str, ...]:
    result = []
    for atom in molecule.GetAtoms():
        symbol = atom.GetSymbol()
        try:
            element = canonical_element(symbol, name="element")
        except Exception as exc:
            raise PreparationError(
                UNSUPPORTED_ELEMENT,
                f"atom {atom.GetIdx()} has unsupported element {symbol!r}",
            ) from exc
        if element not in SUPPORTED_ELEMENTS:
            raise PreparationError(
                UNSUPPORTED_ELEMENT,
                f"atom {atom.GetIdx()} element {element} is not supported",
            )
        result.append(element)
    return tuple(result)


def _formal_charges(molecule: Any) -> tuple[int, ...]:
    return tuple(int(atom.GetFormalCharge()) for atom in molecule.GetAtoms())


def _positions(
    molecule: Any, *, candidate_id: str | None = None
) -> tuple[tuple[float, float, float], ...]:
    if molecule.GetNumConformers() < 1:
        raise PreparationError(
            MISSING_CONFORMER,
            "molecule carries no conformer; coordinates are required",
            candidate_id=candidate_id,
        )
    conformer = molecule.GetConformer(0)
    positions: list[tuple[float, float, float]] = []
    for atom in molecule.GetAtoms():
        point = conformer.GetAtomPosition(atom.GetIdx())
        xyz = (float(point.x), float(point.y), float(point.z))
        if not all(math.isfinite(value) for value in xyz):
            raise PreparationError(
                NONFINITE_COORDINATE,
                f"atom {atom.GetIdx()} has a non-finite coordinate",
                candidate_id=candidate_id,
            )
        positions.append(xyz)
    return tuple(positions)


def _pack_coordinates(positions: Sequence[Sequence[float]]) -> bytes:
    return b"".join(
        struct.pack(">ddd", float(x), float(y), float(z)) for x, y, z in positions
    )


def _coordinates_digest(positions: Sequence[Sequence[float]]) -> str:
    return hashlib.sha256(
        b"r7-sf1a-coordinates/1.0.0\x00" + _pack_coordinates(positions)
    ).hexdigest()


def _bond_graph(
    molecule: Any, *, limit: int | None = None
) -> tuple[tuple[int, int], ...]:
    pairs = []
    for bond in molecule.GetBonds():
        begin = bond.GetBeginAtomIdx()
        end = bond.GetEndAtomIdx()
        if limit is not None and (begin >= limit or end >= limit):
            continue
        pairs.append((begin, end))
    normalized = validate_bond_graph(pairs, molecule.GetNumAtoms())
    if normalized is None:
        raise PreparationError(INVALID_HEAVY_ATOM_GRAPH, "atom bond graph is invalid")
    return normalized


def _topology_payload(
    molecule: Any, *, atom_limit: int | None = None
) -> dict[str, Any]:
    limit = molecule.GetNumAtoms() if atom_limit is None else atom_limit
    element_order = _atom_element_order(molecule)
    atoms = []
    for atom in molecule.GetAtoms():
        if atom.GetIdx() >= limit:
            break
        atoms.append(
            {
                "index": atom.GetIdx(),
                "element": element_order[atom.GetIdx()],
                "formal_charge": int(atom.GetFormalCharge()),
            }
        )
    bonds = []
    for bond in molecule.GetBonds():
        begin = bond.GetBeginAtomIdx()
        end = bond.GetEndAtomIdx()
        if begin >= limit or end >= limit:
            continue
        bonds.append(
            {
                "begin": min(begin, end),
                "end": max(begin, end),
                "order": str(bond.GetBondType()),
                "aromatic": bool(bond.GetIsAromatic()),
            }
        )
    bonds.sort(key=lambda row: (row["begin"], row["end"]))
    return {"contract": TOPOLOGY_CONTRACT, "atoms": atoms, "bonds": bonds}


def _topology_sha256(molecule: Any, *, atom_limit: int | None = None) -> str:
    return _canonical_sha256(_topology_payload(molecule, atom_limit=atom_limit))


def _charge_sha256(formal_charges: Sequence[int]) -> str:
    payload = {
        "contract": CHARGE_CONTRACT,
        "charge_model": CHARGE_MODEL,
        "formal_charges": [int(value) for value in formal_charges],
        "total_formal_charge": sum(int(value) for value in formal_charges),
    }
    return _canonical_sha256(payload)


def _atom_typing_sha256(molecule: Any) -> str:
    atoms = []
    for atom in molecule.GetAtoms():
        atoms.append(
            {
                "index": atom.GetIdx(),
                "element": canonical_element(atom.GetSymbol(), name="element"),
                "formal_charge": int(atom.GetFormalCharge()),
                "aromatic": bool(atom.GetIsAromatic()),
                "degree": int(atom.GetDegree()),
                "total_valence": int(atom.GetTotalValence()),
                "hybridization": str(atom.GetHybridization()),
                "radical_electrons": int(atom.GetNumRadicalElectrons()),
            }
        )
    return _canonical_sha256({"contract": ATOM_TYPING_CONTRACT, "atoms": atoms})


def _validate_preparation_policy(policy: object) -> str:
    if policy not in SUPPORTED_PREPARATION_POLICIES:
        raise PreparationError(
            PREPARATION_POLICY_INVALID,
            f"unsupported preparation policy {policy!r}; expected one of "
            f"{SUPPORTED_PREPARATION_POLICIES}",
        )
    return str(policy)


def _heavy_atom_indices(molecule: Any, *, candidate_id: str | None) -> tuple[int, ...]:
    indices = tuple(
        atom.GetIdx() for atom in molecule.GetAtoms() if atom.GetAtomicNum() != 1
    )
    if not indices:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "molecule has no heavy atoms",
            candidate_id=candidate_id,
        )
    return indices


def _hydrogen_parent_map(
    molecule: Any, *, candidate_id: str | None
) -> tuple[tuple[int, int], ...]:
    mapping: list[tuple[int, int]] = []
    for atom in molecule.GetAtoms():
        if atom.GetAtomicNum() != 1:
            continue
        neighbors = list(atom.GetNeighbors())
        if len(neighbors) != 1 or neighbors[0].GetAtomicNum() <= 1:
            raise PreparationError(
                HYDROGEN_PARENT_MAP_INVALID,
                f"hydrogen atom {atom.GetIdx()} must have exactly one heavy-atom parent",
                candidate_id=candidate_id,
            )
        mapping.append((atom.GetIdx(), neighbors[0].GetIdx()))
    mapping.sort(key=lambda pair: pair[0])
    return tuple(mapping)


def _hydrogen_parent_map_sha256(
    mapping: Sequence[Sequence[int]],
) -> str:
    return _canonical_sha256(
        {
            "contract": HYDROGEN_PARENT_MAP_CONTRACT,
            "pairs": [[int(hydrogen), int(parent)] for hydrogen, parent in mapping],
        }
    )


def _subgraph_topology_sha256(
    molecule: Any, indices: Sequence[int], *, candidate_id: str | None
) -> str:
    """Topology digest of the heavy subgraph remapped to heavy-atom order."""

    index_list = [int(index) for index in indices]
    if len(set(index_list)) != len(index_list):
        raise PreparationError(
            INVALID_HEAVY_ATOM_GRAPH,
            "duplicate atom indices in heavy-atom selection",
            candidate_id=candidate_id,
        )
    mapping = {old: new for new, old in enumerate(index_list)}
    elements = _atom_element_order(molecule)
    atoms = []
    for old in index_list:
        atom = molecule.GetAtomWithIdx(old)
        atoms.append(
            {
                "index": mapping[old],
                "element": elements[old],
                "formal_charge": int(atom.GetFormalCharge()),
            }
        )
    bonds = []
    for bond in molecule.GetBonds():
        begin = bond.GetBeginAtomIdx()
        end = bond.GetEndAtomIdx()
        if begin not in mapping or end not in mapping:
            continue
        mapped_begin, mapped_end = mapping[begin], mapping[end]
        bonds.append(
            {
                "begin": min(mapped_begin, mapped_end),
                "end": max(mapped_begin, mapped_end),
                "order": str(bond.GetBondType()),
                "aromatic": bool(bond.GetIsAromatic()),
            }
        )
    bonds.sort(key=lambda row: (row["begin"], row["end"]))
    return _canonical_sha256(
        {"contract": TOPOLOGY_CONTRACT, "atoms": atoms, "bonds": bonds}
    )


def _heavy_element_order(molecule: Any, *, candidate_id: str | None) -> tuple[str, ...]:
    elements = _atom_element_order(molecule)
    return tuple(
        elements[index]
        for index in _heavy_atom_indices(molecule, candidate_id=candidate_id)
    )


def _expected_heavy_element_counts(
    expected_element_counts: Sequence[tuple[str, int]],
) -> tuple[tuple[str, int], ...]:
    return tuple(
        (element, count) for element, count in expected_element_counts if element != "H"
    )


def _sanitization_copy(molecule: Any, *, candidate_id: str | None) -> Any:
    Chem = _rdkit_chem()
    work = Chem.Mol(molecule)
    try:
        Chem.SanitizeMol(work)
    except Exception as exc:
        raise PreparationError(
            SANITIZATION_FAILED,
            f"RDKit sanitization failed: {type(exc).__name__}: {exc}",
            candidate_id=candidate_id,
        ) from exc
    return work


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CASFCandidateRecord:
    """CASF candidate input with frozen SHAs and declared expectations.

    The molecule may carry explicit hydrogens (real 1gpk inputs have 37 atoms:
    18 heavy + 19 H, composition C15H19N2O, net charge +1).  Whether the input
    hydrogens are preserved or stripped/rebuilt is decided by the preparation
    policy passed to :func:`prepare_ligand`, not by this record.
    """

    candidate_id: str
    target_id: str
    molecule: Any
    rev7_mapping_sha256: str
    casf_file_sha256: str
    expected_heavy_atom_count: int
    expected_hydrogen_atom_count: int
    expected_total_atom_count: int
    expected_heavy_atom_order: tuple[str, ...]
    expected_element_counts: tuple[tuple[str, int], ...]
    expected_net_charge: int
    rev7_proposal_sha256: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.candidate_id, "candidate_id", code=CANDIDATE_INVALID)
        _require_text(self.target_id, "target_id", code=TARGET_ID_MISMATCH)
        _require_sha256(self.rev7_mapping_sha256, "rev7_mapping_sha256")
        _require_sha256(self.casf_file_sha256, "casf_file_sha256")
        if self.rev7_proposal_sha256 is not None:
            _require_sha256(self.rev7_proposal_sha256, "rev7_proposal_sha256")
        _require_int(
            self.expected_heavy_atom_count, "expected_heavy_atom_count", minimum=1
        )
        _require_int(
            self.expected_hydrogen_atom_count,
            "expected_hydrogen_atom_count",
            minimum=0,
        )
        _require_int(
            self.expected_total_atom_count, "expected_total_atom_count", minimum=1
        )
        _require_int(self.expected_net_charge, "expected_net_charge")
        if (
            self.expected_heavy_atom_count + self.expected_hydrogen_atom_count
            != self.expected_total_atom_count
        ):
            raise PreparationError(
                ATOM_COUNT_MISMATCH,
                "expected total atom count must equal heavy + hydrogen atom counts",
                candidate_id=self.candidate_id,
            )
        object.__setattr__(
            self,
            "expected_heavy_atom_order",
            _normalize_element_order(
                self.expected_heavy_atom_order, "expected_heavy_atom_order"
            ),
        )
        object.__setattr__(
            self,
            "expected_element_counts",
            _normalize_element_counts(self.expected_element_counts),
        )
        if self.candidate_id in APPROVED_CANDIDATE_IDS:
            if self.target_id != TARGET_ID:
                raise PreparationError(
                    TARGET_ID_MISMATCH,
                    f"approved candidate target must be {TARGET_ID}",
                    candidate_id=self.candidate_id,
                )
            if (
                self.rev7_mapping_sha256
                != APPROVED_REV7_MAPPING_SHAS[self.candidate_id]
            ):
                raise PreparationError(
                    REV7_MAPPING_SHA_MISMATCH,
                    f"candidate {self.candidate_id} mapping SHA does not match the frozen anchor",
                    candidate_id=self.candidate_id,
                )
            if self.casf_file_sha256 != FROZEN_CASF_FILE_SHA256[self.candidate_id]:
                raise PreparationError(
                    CASF_FILE_SHA_MISMATCH,
                    f"candidate {self.candidate_id} CASF file SHA does not match the frozen manifest",
                    candidate_id=self.candidate_id,
                )
            if (
                self.expected_heavy_atom_count != EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT
                or self.expected_hydrogen_atom_count
                != EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT
                or self.expected_total_atom_count != EXPECTED_CANDIDATE_ATOM_COUNT
            ):
                raise PreparationError(
                    ATOM_COUNT_MISMATCH,
                    "approved 1gpk candidates must declare 37 total = 18 heavy + 19 H atoms",
                    candidate_id=self.candidate_id,
                )
            if self.expected_element_counts != EXPECTED_CANDIDATE_ELEMENT_COUNTS:
                raise PreparationError(
                    ELEMENT_COMPOSITION_MISMATCH,
                    "approved 1gpk candidates must declare composition C15H19N2O",
                    candidate_id=self.candidate_id,
                )
            if self.expected_net_charge != EXPECTED_NET_CHARGE:
                raise PreparationError(
                    CHARGE_MISMATCH,
                    "approved 1gpk candidates must declare net formal charge +1",
                    candidate_id=self.candidate_id,
                )

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "target_id": self.target_id,
            "rev7_mapping_sha256": self.rev7_mapping_sha256,
            "casf_file_sha256": self.casf_file_sha256,
            "rev7_proposal_sha256": self.rev7_proposal_sha256,
            "expected_heavy_atom_count": self.expected_heavy_atom_count,
            "expected_hydrogen_atom_count": self.expected_hydrogen_atom_count,
            "expected_total_atom_count": self.expected_total_atom_count,
            "expected_heavy_atom_order": list(self.expected_heavy_atom_order),
            "expected_element_counts": [
                [element, count] for element, count in self.expected_element_counts
            ],
            "expected_net_charge": self.expected_net_charge,
        }


@dataclass(frozen=True, slots=True)
class PreparedLigandRecord:
    """Immutable prepared ligand system with digests and declared expectations."""

    contract: str
    candidate_id: str
    target_id: str
    rev7_mapping_sha256: str
    rev7_proposal_sha256: str | None
    casf_file_sha256: str
    preparation_policy: str
    explicit_hydrogens_preserved: bool
    molecule: Any
    heavy_atom_count: int
    hydrogen_count: int
    atom_count: int
    heavy_atom_indices: tuple[int, ...]
    heavy_atom_order: tuple[str, ...]
    atom_order: tuple[str, ...]
    source_atom_order: tuple[str, ...]
    source_atom_count: int
    source_hydrogen_count: int
    expected_heavy_atom_count: int
    expected_hydrogen_atom_count: int
    expected_total_atom_count: int
    expected_heavy_atom_order: tuple[str, ...]
    expected_element_counts: tuple[tuple[str, int], ...]
    expected_net_charge: int
    formal_charges: tuple[int, ...]
    total_formal_charge: int
    charge_model: str
    heavy_topology_sha256: str
    topology_sha256: str
    charge_sha256: str
    atom_typing_sha256: str
    heavy_coordinates_sha256_before: str
    heavy_coordinates_sha256_after: str
    source_coordinate_sha256: str
    prepared_coordinate_sha256: str
    coordinate_order_preserved: bool
    hydrogen_parent_map: tuple[tuple[int, int], ...]
    hydrogen_parent_map_sha256: str
    coordinate_tolerance_angstrom: float
    sanitization_policy: str
    hydrogen_policy: str
    protonation_policy: str
    charge_policy: str
    atom_typing_contract: str
    hydrogen_geometry: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for field in fields(self):
            if field.name == "molecule":
                continue
            value = getattr(self, field.name)
            if field.name == "hydrogen_geometry" and value is None:
                # Wave 11 records predate this additive evidence field; omitting
                # it keeps their canonical source_record bytes unchanged.
                continue
            if isinstance(value, tuple):
                value = [
                    list(item) if isinstance(item, tuple) else item for item in value
                ]
            payload[field.name] = value
        return payload

    def to_json(self) -> str:
        return _canonical_json(self.to_dict())

    @classmethod
    def from_dict(
        cls, payload: Mapping[str, Any], *, molecule: Any
    ) -> PreparedLigandRecord:
        names = {field.name for field in fields(cls)} - {"molecule"}
        if not isinstance(payload, Mapping):
            raise PreparationError(
                INVALID_FIELD, "prepared ligand record must be a JSON object"
            )
        required = names - {"hydrogen_geometry"}
        missing = sorted(required - set(payload))
        extra = sorted(set(payload) - names)
        if missing or extra:
            raise PreparationError(
                INVALID_FIELD,
                "prepared ligand record fields do not match contract "
                f"(missing={missing}, extra={extra})",
            )
        values: dict[str, Any] = dict(payload)
        if "hydrogen_geometry" in values:
            evidence = values["hydrogen_geometry"]
            if not isinstance(evidence, Mapping):
                raise PreparationError(
                    INVALID_FIELD,
                    "hydrogen_geometry evidence must be a JSON object",
                )
            values["hydrogen_geometry"] = dict(evidence)
        for name in ("heavy_atom_order", "atom_order", "source_atom_order"):
            values[name] = _normalize_element_order(values[name], name)
        values["expected_heavy_atom_order"] = _normalize_element_order(
            values["expected_heavy_atom_order"], "expected_heavy_atom_order"
        )
        values["expected_element_counts"] = _normalize_element_counts(
            values["expected_element_counts"]
        )
        formal_charges = values.get("formal_charges")
        if not isinstance(formal_charges, list) or any(
            type(item) is not int for item in formal_charges
        ):
            raise PreparationError(
                INVALID_FIELD, "formal_charges must be an integer list"
            )
        values["formal_charges"] = tuple(formal_charges)
        heavy_indices = values.get("heavy_atom_indices")
        if not isinstance(heavy_indices, list) or any(
            type(item) is not int for item in heavy_indices
        ):
            raise PreparationError(
                INVALID_FIELD, "heavy_atom_indices must be an integer list"
            )
        values["heavy_atom_indices"] = tuple(heavy_indices)
        parent_map = values.get("hydrogen_parent_map")
        if not isinstance(parent_map, list) or any(
            not isinstance(item, list)
            or len(item) != 2
            or any(type(value) is not int for value in item)
            for item in parent_map
        ):
            raise PreparationError(
                INVALID_FIELD, "hydrogen_parent_map must be a list of integer pairs"
            )
        values["hydrogen_parent_map"] = tuple(
            (int(item[0]), int(item[1])) for item in parent_map
        )
        record = cls(molecule=molecule, **values)
        if record.to_dict() != dict(payload):
            raise PreparationError(
                INVALID_FIELD, "prepared ligand payload is not canonical"
            )
        return record


@dataclass(frozen=True, slots=True)
class ReceptorInput:
    """Receptor molecule plus 0-based pocket selection (ATOM universe)."""

    target_id: str
    molecule: Any
    pocket_atom_indices: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ReceptorRecord:
    contract: str
    target_id: str
    molecule: Any
    receptor_system_sha256: str
    receptor_topology_sha256: str
    receptor_coordinates_sha256: str
    receptor_atom_count: int
    receptor_heavy_atom_count: int
    receptor_atom_order: tuple[str, ...]
    receptor_element_counts: tuple[tuple[str, int], ...]
    pocket_atom_indices: tuple[int, ...]
    pocket_atom_count: int
    pocket_definition_sha256: str
    pocket_universe: str
    sanitization_policy: str

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for field in fields(self):
            if field.name == "molecule":
                continue
            value = getattr(self, field.name)
            if isinstance(value, tuple):
                value = [
                    list(item) if isinstance(item, tuple) else item for item in value
                ]
            payload[field.name] = value
        return payload

    def to_json(self) -> str:
        return _canonical_json(self.to_dict())


@dataclass(frozen=True, slots=True)
class ReferenceLigandRecord:
    target_id: str
    ligand_key: str
    mapping_sha256: str
    atom_count: int
    coordinate_frame: str
    frame_complex_sha256: str
    frame_freeze_sha256: str
    frame_evidence_contract: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_id": self.target_id,
            "ligand_key": self.ligand_key,
            "mapping_sha256": self.mapping_sha256,
            "atom_count": self.atom_count,
            "coordinate_frame": self.coordinate_frame,
            "frame_complex_sha256": self.frame_complex_sha256,
            "frame_freeze_sha256": self.frame_freeze_sha256,
            "frame_evidence_contract": self.frame_evidence_contract,
        }

    def to_json(self) -> str:
        return _canonical_json(self.to_dict())


@dataclass(frozen=True, slots=True)
class CommonTargetRecord:
    contract: str
    target_id: str
    receptor: ReceptorRecord
    reference: ReferenceLigandRecord
    reference_sha256: str
    target_contract_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "receptor": self.receptor.to_dict(),
            "reference": self.reference.to_dict(),
            "reference_sha256": self.reference_sha256,
            "target_contract_sha256": self.target_contract_sha256,
        }

    def to_json(self) -> str:
        return _canonical_json(self.to_dict())


@dataclass(frozen=True, slots=True)
class ApprovedCandidatePin:
    candidate_id: str
    rev7_mapping_sha256: str
    heavy_atom_count: int
    rev7_proposal_sha256: str | None = None
    casf_file_sha256: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.candidate_id, "candidate_id", code=CANDIDATE_INVALID)
        _require_sha256(self.rev7_mapping_sha256, "rev7_mapping_sha256")
        _require_int(self.heavy_atom_count, "heavy_atom_count", minimum=1)
        if self.rev7_proposal_sha256 is not None:
            _require_sha256(self.rev7_proposal_sha256, "rev7_proposal_sha256")
        if self.casf_file_sha256 is not None:
            _require_sha256(self.casf_file_sha256, "casf_file_sha256")

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "rev7_mapping_sha256": self.rev7_mapping_sha256,
            "rev7_proposal_sha256": self.rev7_proposal_sha256,
            "heavy_atom_count": self.heavy_atom_count,
            "casf_file_sha256": self.casf_file_sha256,
        }


@dataclass(frozen=True, slots=True)
class ApprovedCandidateSet:
    contract: str
    target_id: str
    candidate_set_sha256: str
    selection_sha256: str
    selection_file_sha256: str
    pins: tuple[ApprovedCandidatePin, ...]

    def __post_init__(self) -> None:
        if self.contract != SELECTION_CONTRACT:
            raise PreparationError(
                INVALID_FIELD,
                f"approved candidate set contract must be {SELECTION_CONTRACT}",
            )
        if self.target_id != TARGET_ID:
            raise PreparationError(
                TARGET_ID_MISMATCH, f"approved target must be {TARGET_ID}"
            )
        if self.candidate_set_sha256 != CANDIDATE_SET_SHA256:
            raise PreparationError(
                INVALID_SHA256,
                "candidate_set_sha256 does not match the pinned selection",
            )
        if self.selection_sha256 != SELECTION_SHA256:
            raise PreparationError(
                INVALID_SHA256, "selection_sha256 does not match the pinned selection"
            )
        if self.selection_file_sha256 != SELECTION_FILE_SHA256:
            raise PreparationError(
                INVALID_SHA256, "selection_file_sha256 does not match the pinned file"
            )
        pins = tuple(self.pins)
        if len(pins) != len(APPROVED_CANDIDATE_IDS):
            raise PreparationError(
                CANDIDATE_MISSING,
                "approved candidate set must contain exactly the four selected candidates",
            )
        if tuple(pin.candidate_id for pin in pins) != APPROVED_CANDIDATE_IDS:
            raise PreparationError(
                CANDIDATE_ORDER_MISMATCH,
                "approved candidate pins must be in selected order",
            )
        for pin in pins:
            if pin.rev7_mapping_sha256 != APPROVED_REV7_MAPPING_SHAS[pin.candidate_id]:
                raise PreparationError(
                    REV7_MAPPING_SHA_MISMATCH,
                    f"pin mapping SHA for {pin.candidate_id} does not match the REV7 row",
                    candidate_id=pin.candidate_id,
                )
            if pin.heavy_atom_count != APPROVED_HEAVY_ATOM_COUNT:
                raise PreparationError(
                    ATOM_COUNT_MISMATCH,
                    f"pin heavy-atom count for {pin.candidate_id} does not match the REV7 row",
                    candidate_id=pin.candidate_id,
                )
            if pin.casf_file_sha256 != FROZEN_CASF_FILE_SHA256[pin.candidate_id]:
                raise PreparationError(
                    CASF_FILE_SHA_MISMATCH,
                    f"pin CASF file SHA for {pin.candidate_id} is missing or does not match the frozen manifest",
                    candidate_id=pin.candidate_id,
                )
        object.__setattr__(self, "pins", pins)

    @property
    def candidate_ids(self) -> tuple[str, ...]:
        return tuple(pin.candidate_id for pin in self.pins)

    @property
    def fully_pinned(self) -> bool:
        return all(pin.rev7_proposal_sha256 is not None for pin in self.pins)

    @property
    def proposal_pin_digest_sha256(self) -> str | None:
        if not self.fully_pinned:
            return None
        return _canonical_sha256(
            {
                "contract": PROPOSAL_PIN_CONTRACT,
                "target_id": self.target_id,
                "candidate_set_sha256": self.candidate_set_sha256,
                "proposal_sha256_by_candidate": {
                    pin.candidate_id: pin.rev7_proposal_sha256 for pin in self.pins
                },
            }
        )

    @property
    def binding_sha256(self) -> str:
        return _canonical_sha256(
            {
                "contract": CANDIDATE_SET_CONTRACT,
                "target_id": self.target_id,
                "candidate_set_sha256": self.candidate_set_sha256,
                "selection_sha256": self.selection_sha256,
                "selection_file_sha256": self.selection_file_sha256,
                "pins": [pin.to_dict() for pin in self.pins],
            }
        )

    def pin_for(self, candidate_id: str) -> ApprovedCandidatePin:
        for pin in self.pins:
            if pin.candidate_id == candidate_id:
                return pin
        raise PreparationError(
            CANDIDATE_NOT_APPROVED,
            f"candidate {candidate_id!r} is not in the approved candidate set",
            candidate_id=candidate_id,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "candidate_set_sha256": self.candidate_set_sha256,
            "selection_sha256": self.selection_sha256,
            "selection_file_sha256": self.selection_file_sha256,
            "pins": [pin.to_dict() for pin in self.pins],
            "fully_pinned": self.fully_pinned,
            "proposal_pin_digest_sha256": self.proposal_pin_digest_sha256,
            "binding_sha256": self.binding_sha256,
        }


@dataclass(frozen=True, slots=True)
class CandidateBinding:
    candidate_id: str
    candidate_set_sha256: str
    selection_sha256: str
    rev7_mapping_sha256: str
    rev7_proposal_sha256: str | None
    casf_file_sha256: str
    target_contract_sha256: str
    topology_sha256: str
    charge_sha256: str
    atom_typing_sha256: str
    heavy_atom_count: int
    atom_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "candidate_set_sha256": self.candidate_set_sha256,
            "selection_sha256": self.selection_sha256,
            "rev7_mapping_sha256": self.rev7_mapping_sha256,
            "rev7_proposal_sha256": self.rev7_proposal_sha256,
            "casf_file_sha256": self.casf_file_sha256,
            "target_contract_sha256": self.target_contract_sha256,
            "topology_sha256": self.topology_sha256,
            "charge_sha256": self.charge_sha256,
            "atom_typing_sha256": self.atom_typing_sha256,
            "heavy_atom_count": self.heavy_atom_count,
            "atom_count": self.atom_count,
        }


@dataclass(frozen=True, slots=True)
class BoundPreparationSet:
    contract: str
    target_id: str
    candidate_set: ApprovedCandidateSet
    common_target: CommonTargetRecord
    candidates: tuple[PreparedLigandRecord, ...]
    bindings: tuple[CandidateBinding, ...]
    digest_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "candidate_set": self.candidate_set.to_dict(),
            "common_target": self.common_target.to_dict(),
            "candidates": [candidate.to_dict() for candidate in self.candidates],
            "bindings": [binding.to_dict() for binding in self.bindings],
            "digest_sha256": self.digest_sha256,
        }

    def to_json(self) -> str:
        return _canonical_json(self.to_dict())


def docking_proposal_fingerprint(bound: BoundPreparationSet) -> str:
    """First-created DockingProposal fingerprint (after context, before scoring)."""

    if not isinstance(bound, BoundPreparationSet):
        raise PreparationError(INVALID_FIELD, "bound must be a BoundPreparationSet")
    if bound.contract != BOUND_SET_CONTRACT:
        raise PreparationError(INVALID_FIELD, "bound preparation set contract changed")
    if bound.target_id != TARGET_ID:
        raise PreparationError(TARGET_ID_MISMATCH, "bound target changed")
    for candidate, binding in zip(bound.candidates, bound.bindings, strict=True):
        verify_prepared_ligand(candidate)
        if (
            binding.candidate_id != candidate.candidate_id
            or binding.casf_file_sha256 != candidate.casf_file_sha256
            or binding.rev7_mapping_sha256 != candidate.rev7_mapping_sha256
            or binding.heavy_atom_count != candidate.heavy_atom_count
            or binding.atom_count != candidate.atom_count
        ):
            raise PreparationError(
                INVALID_FIELD,
                "bound binding does not match its prepared candidate",
                candidate_id=candidate.candidate_id,
            )
    return _canonical_sha256(
        {
            "contract": DOCKING_PROPOSAL_FINGERPRINT_CONTRACT,
            "bound_set_contract": bound.contract,
            "bound_set_digest_sha256": bound.digest_sha256,
            "target_id": bound.target_id,
            "candidate_set_sha256": bound.candidate_set.candidate_set_sha256,
            "common_target_sha256": bound.common_target.target_contract_sha256,
            "candidates": [
                {
                    "candidate_id": candidate.candidate_id,
                    "casf_file_sha256": candidate.casf_file_sha256,
                    "rev7_mapping_sha256": candidate.rev7_mapping_sha256,
                    "prepared_sha256": candidate.to_json(),
                }
                for candidate in bound.candidates
            ],
        }
    )


# ---------------------------------------------------------------------------
# Common target (receptor + pocket + reference ligand)
# ---------------------------------------------------------------------------


def _validate_pocket_indices(indices: object, atom_count: int) -> tuple[int, ...]:
    if isinstance(indices, (str, bytes)):
        raise PreparationError(POCKET_INVALID, "pocket indices must be integers")
    if not isinstance(indices, Sequence):
        raise PreparationError(POCKET_INVALID, "pocket indices must be a sequence")
    values = tuple(indices)
    if not values:
        raise PreparationError(POCKET_INVALID, "pocket selection must not be empty")
    if any(type(value) is not int for value in values):
        raise PreparationError(POCKET_INVALID, "pocket indices must be integers")
    if any(value < 0 or value >= atom_count for value in values):
        raise PreparationError(POCKET_INVALID, "pocket index is out of receptor range")
    if any(left >= right for left, right in zip(values, values[1:])):
        raise PreparationError(
            POCKET_INVALID,
            "pocket indices must be strictly increasing and unique",
        )
    return values


def prepare_common_receptor(
    record: ReceptorInput,
    *,
    expected_receptor_system_sha256: str | None = None,
    expected_pocket_definition_sha256: str | None = None,
) -> ReceptorRecord:
    """Validate/build the common 1gpk receptor contract from a mol + pocket."""

    if not isinstance(record, ReceptorInput):
        raise PreparationError(INVALID_FIELD, "record must be a ReceptorInput")
    if record.target_id != TARGET_ID:
        raise PreparationError(
            TARGET_ID_MISMATCH, f"receptor target must be {TARGET_ID}"
        )
    Chem = _rdkit_chem()
    if not isinstance(record.molecule, Chem.Mol):
        raise PreparationError(
            INVALID_MOLECULE, "receptor molecule must be an RDKit Mol"
        )
    molecule = record.molecule
    if molecule.GetNumAtoms() < 1:
        raise PreparationError(INVALID_MOLECULE, "receptor molecule has no atoms")
    atom_count = molecule.GetNumAtoms()
    positions_before = _positions(molecule)
    pocket = _validate_pocket_indices(record.pocket_atom_indices, atom_count)
    sanitized = _sanitization_copy(molecule, candidate_id=None)
    if sanitized.GetNumAtoms() != atom_count:
        raise PreparationError(
            TOPOLOGY_MISMATCH, "receptor sanitization changed the atom count"
        )
    if _pack_coordinates(_positions(sanitized)) != _pack_coordinates(positions_before):
        raise PreparationError(
            HEAVY_ATOM_COORDINATE_CHANGED,
            "receptor sanitization changed coordinates",
        )
    element_order = _atom_element_order(sanitized)
    heavy_atom_count = sum(
        1 for atom in sanitized.GetAtoms() if atom.GetAtomicNum() > 1
    )
    topology_sha = _topology_sha256(sanitized)
    coordinates_sha = _coordinates_digest(positions_before)
    system_sha = _canonical_sha256(
        {
            "contract": RECEPTOR_FINGERPRINT_CONTRACT,
            "target_id": record.target_id,
            "receptor_topology_sha256": topology_sha,
            "receptor_coordinates_sha256": coordinates_sha,
            "receptor_atom_count": atom_count,
            "receptor_heavy_atom_count": heavy_atom_count,
        }
    )
    pocket_sha = _canonical_sha256(
        {
            "contract": POCKET_CONTRACT,
            "target_id": record.target_id,
            "pocket_universe": POCKET_UNIVERSE,
            "pocket_atom_indices": list(pocket),
            "receptor_system_sha256": system_sha,
        }
    )
    if expected_receptor_system_sha256 is not None:
        _require_sha256(
            expected_receptor_system_sha256, "expected_receptor_system_sha256"
        )
        if expected_receptor_system_sha256 != system_sha:
            raise PreparationError(
                RECEPTOR_SHA_MISMATCH,
                "receptor_system_sha256 does not match the prepared receptor",
            )
    if expected_pocket_definition_sha256 is not None:
        _require_sha256(
            expected_pocket_definition_sha256, "expected_pocket_definition_sha256"
        )
        if expected_pocket_definition_sha256 != pocket_sha:
            raise PreparationError(
                POCKET_SHA_MISMATCH,
                "pocket_definition_sha256 does not match the prepared pocket",
            )
    return ReceptorRecord(
        contract=PREPARATION_CONTRACT,
        target_id=record.target_id,
        molecule=sanitized,
        receptor_system_sha256=system_sha,
        receptor_topology_sha256=topology_sha,
        receptor_coordinates_sha256=coordinates_sha,
        receptor_atom_count=atom_count,
        receptor_heavy_atom_count=heavy_atom_count,
        receptor_atom_order=element_order,
        receptor_element_counts=_element_counts_by_order(element_order),
        pocket_atom_indices=pocket,
        pocket_atom_count=len(pocket),
        pocket_definition_sha256=pocket_sha,
        pocket_universe=POCKET_UNIVERSE,
        sanitization_policy=SANITIZATION_POLICY,
    )


def verify_receptor_record(record: ReceptorRecord) -> None:
    """Recompute every receptor digest from the molecule and compare."""

    if not isinstance(record, ReceptorRecord):
        raise PreparationError(INVALID_FIELD, "record must be a ReceptorRecord")
    molecule = record.molecule
    positions = _positions(molecule)
    if record.receptor_atom_count != molecule.GetNumAtoms():
        raise PreparationError(ATOM_COUNT_MISMATCH, "receptor atom count changed")
    element_order = _atom_element_order(molecule)
    if element_order != record.receptor_atom_order:
        raise PreparationError(ATOM_ORDER_MISMATCH, "receptor atom order changed")
    if _element_counts_by_order(element_order) != record.receptor_element_counts:
        raise PreparationError(
            ELEMENT_COMPOSITION_MISMATCH, "receptor element composition changed"
        )
    heavy_count = sum(1 for atom in molecule.GetAtoms() if atom.GetAtomicNum() > 1)
    if heavy_count != record.receptor_heavy_atom_count:
        raise PreparationError(ATOM_COUNT_MISMATCH, "receptor heavy-atom count changed")
    topology_sha = _topology_sha256(molecule)
    coordinates_sha = _coordinates_digest(positions)
    if topology_sha != record.receptor_topology_sha256:
        raise PreparationError(TOPOLOGY_MISMATCH, "receptor topology digest changed")
    if coordinates_sha != record.receptor_coordinates_sha256:
        raise PreparationError(
            HEAVY_ATOM_COORDINATE_CHANGED, "receptor coordinate digest changed"
        )
    system_sha = _canonical_sha256(
        {
            "contract": RECEPTOR_FINGERPRINT_CONTRACT,
            "target_id": record.target_id,
            "receptor_topology_sha256": topology_sha,
            "receptor_coordinates_sha256": coordinates_sha,
            "receptor_atom_count": molecule.GetNumAtoms(),
            "receptor_heavy_atom_count": heavy_count,
        }
    )
    if system_sha != record.receptor_system_sha256:
        raise PreparationError(RECEPTOR_SHA_MISMATCH, "receptor system digest changed")
    pocket = _validate_pocket_indices(
        record.pocket_atom_indices, record.receptor_atom_count
    )
    if pocket != record.pocket_atom_indices or len(pocket) != record.pocket_atom_count:
        raise PreparationError(POCKET_INVALID, "pocket selection changed")
    pocket_sha = _canonical_sha256(
        {
            "contract": POCKET_CONTRACT,
            "target_id": record.target_id,
            "pocket_universe": POCKET_UNIVERSE,
            "pocket_atom_indices": list(pocket),
            "receptor_system_sha256": system_sha,
        }
    )
    if pocket_sha != record.pocket_definition_sha256:
        raise PreparationError(POCKET_SHA_MISMATCH, "pocket definition digest changed")


def default_1gpk_reference() -> ReferenceLigandRecord:
    """Pinned 1gpk reference-ligand/frame values from the REV7 row."""

    return ReferenceLigandRecord(
        target_id=TARGET_ID,
        ligand_key=REFERENCE_LIGAND_KEY,
        mapping_sha256=REFERENCE_MAPPING_SHA256,
        atom_count=REFERENCE_LIGAND_ATOM_COUNT,
        coordinate_frame=REFERENCE_COORDINATE_FRAME,
        frame_complex_sha256=FRAME_COMPLEX_SHA256,
        frame_freeze_sha256=FRAME_FREEZE_SHA256,
        frame_evidence_contract=REFERENCE_FRAME_CONTRACT,
    )


def _validate_reference(reference: object) -> ReferenceLigandRecord:
    if reference is None:
        raise PreparationError(
            REFERENCE_MISSING, "the pinned 1gpk reference ligand is required"
        )
    if not isinstance(reference, ReferenceLigandRecord):
        raise PreparationError(
            REFERENCE_MISSING, "reference must be a ReferenceLigandRecord"
        )
    pinned = default_1gpk_reference()
    if reference.to_dict() != pinned.to_dict():
        raise PreparationError(
            REFERENCE_MISMATCH,
            "reference ligand/frame binding does not match the pinned REV7 row",
        )
    return reference


def _reference_sha256(reference: ReferenceLigandRecord) -> str:
    return _canonical_sha256(
        {"contract": PREPARATION_CONTRACT, "reference": reference.to_dict()}
    )


def build_common_target(
    receptor: ReceptorRecord, reference: ReferenceLigandRecord | None
) -> CommonTargetRecord:
    """Bind the common receptor/pocket to the pinned reference ligand."""

    if not isinstance(receptor, ReceptorRecord):
        raise PreparationError(INVALID_FIELD, "receptor must be a ReceptorRecord")
    verify_receptor_record(receptor)
    if receptor.target_id != TARGET_ID:
        raise PreparationError(TARGET_ID_MISMATCH, f"common target must be {TARGET_ID}")
    validated_reference = _validate_reference(reference)
    reference_sha = _reference_sha256(validated_reference)
    target_sha = _canonical_sha256(
        {
            "contract": COMMON_TARGET_CONTRACT,
            "target_id": TARGET_ID,
            "receptor_system_sha256": receptor.receptor_system_sha256,
            "pocket_definition_sha256": receptor.pocket_definition_sha256,
            "reference_sha256": reference_sha,
        }
    )
    return CommonTargetRecord(
        contract=COMMON_TARGET_CONTRACT,
        target_id=TARGET_ID,
        receptor=receptor,
        reference=validated_reference,
        reference_sha256=reference_sha,
        target_contract_sha256=target_sha,
    )


def verify_common_target(record: CommonTargetRecord) -> None:
    if not isinstance(record, CommonTargetRecord):
        raise PreparationError(INVALID_FIELD, "record must be a CommonTargetRecord")
    if record.contract != COMMON_TARGET_CONTRACT or record.target_id != TARGET_ID:
        raise PreparationError(
            TARGET_ID_MISMATCH, "common target contract/target changed"
        )
    verify_receptor_record(record.receptor)
    validated_reference = _validate_reference(record.reference)
    reference_sha = _reference_sha256(validated_reference)
    if reference_sha != record.reference_sha256:
        raise PreparationError(REFERENCE_MISMATCH, "reference digest changed")
    target_sha = _canonical_sha256(
        {
            "contract": COMMON_TARGET_CONTRACT,
            "target_id": TARGET_ID,
            "receptor_system_sha256": record.receptor.receptor_system_sha256,
            "pocket_definition_sha256": record.receptor.pocket_definition_sha256,
            "reference_sha256": reference_sha,
        }
    )
    if target_sha != record.target_contract_sha256:
        raise PreparationError(TOPOLOGY_MISMATCH, "common target digest changed")


# ---------------------------------------------------------------------------
# Ligand preparation
# ---------------------------------------------------------------------------


def hydrogen_geometry_evidence(report: Any) -> dict[str, Any]:
    """Serialize an authoritative gate report as persisted audit evidence.

    The report body is the ``hydrogen-geometry/1.0.0`` schema emitted by the
    gate itself; ``status`` is the explicit PASS/FAIL projection required by
    the SF-1A audit.  No value is invented here: every count comes from the
    report returned by :func:`validate_hydrogen_geometry`.
    """

    payload = dict(report.to_dict())
    if payload.get("contract") != HYDROGEN_GEOMETRY_CONTRACT:
        raise PreparationError(
            HYDROGEN_GEOMETRY_INVALID, "hydrogen geometry report contract changed"
        )
    payload["status"] = "PASS" if payload.get("accepted") is True else "FAIL"
    return payload


def validate_prepared_hydrogen_geometry(
    molecule: Any, *, candidate_id: str | None = None
) -> Any:
    """Run the existing authoritative hydrogen-geometry gate under R7 policy."""

    try:
        report = validate_hydrogen_geometry(
            molecule,
            bond_length_tolerance_angstrom=HYDROGEN_BOND_TOLERANCE_ANGSTROM,
            angle_tolerance_degrees=HYDROGEN_ANGLE_TOLERANCE_DEGREES,
            minimum_hydrogen_contact_angstrom=HYDROGEN_MINIMUM_CONTACT_ANGSTROM,
            require_explicit_hydrogens=True,
        )
    except HydrogenGeometryError as exc:
        raise PreparationError(
            HYDROGEN_GEOMETRY_INVALID, str(exc), candidate_id=candidate_id
        ) from exc
    except PreparationError:
        raise
    except Exception as exc:
        raise PreparationError(
            HYDROGEN_GEOMETRY_INVALID,
            f"hydrogen geometry validation failed: {type(exc).__name__}: {exc}",
            candidate_id=candidate_id,
        ) from exc
    if not report.accepted:
        raise PreparationError(
            HYDROGEN_GEOMETRY_INVALID,
            report.describe(),
            candidate_id=candidate_id,
            hydrogen_geometry=hydrogen_geometry_evidence(report),
        )
    return report


def prepare_ligand(
    record: CASFCandidateRecord,
    *,
    policy: str = DEFAULT_PREPARATION_POLICY,
) -> PreparedLigandRecord:
    """Prepare a CASF candidate ligand under an explicit hydrogen policy.

    ``PRESERVE_EXPLICIT_H`` is the SF-1A default: explicit hydrogens present in
    the frozen input are preserved with all 37 atom coordinates and atom order
    bit-identical, and the existing hydrogen-geometry gate must accept them.
    ``REBUILD_H_FROM_HEAVY`` is an explicit opt-in comparison path: input
    hydrogens are stripped and regenerated through RDKit ``AddHs`` and the
    same hydrogen-geometry gate.  Invalid geometry always aborts; there is no
    automatic regeneration or fallback.
    """

    if not isinstance(record, CASFCandidateRecord):
        raise PreparationError(
            CANDIDATE_INVALID, "record must be a CASFCandidateRecord"
        )
    policy = _validate_preparation_policy(policy)
    candidate_id = record.candidate_id
    Chem = _rdkit_chem()
    molecule = record.molecule
    if not isinstance(molecule, Chem.Mol):
        raise PreparationError(
            INVALID_MOLECULE,
            "candidate molecule must be an RDKit Mol",
            candidate_id=candidate_id,
        )
    if molecule.GetNumAtoms() < 1:
        raise PreparationError(
            INVALID_MOLECULE,
            "candidate molecule has no atoms",
            candidate_id=candidate_id,
        )
    if record.target_id != TARGET_ID:
        raise PreparationError(
            TARGET_ID_MISMATCH,
            f"candidate target must be {TARGET_ID}",
            candidate_id=candidate_id,
        )
    source_positions = _positions(molecule, candidate_id=candidate_id)
    element_order = _atom_element_order(molecule)
    for atom in molecule.GetAtoms():
        if atom.GetAtomicNum() <= 0:
            raise PreparationError(
                INVALID_MOLECULE,
                f"atom {atom.GetIdx()} is a dummy/unsupported atom",
                candidate_id=candidate_id,
            )
    source_atom_count = molecule.GetNumAtoms()
    source_hydrogen_count = sum(
        1 for atom in molecule.GetAtoms() if atom.GetAtomicNum() == 1
    )
    source_heavy_indices = _heavy_atom_indices(molecule, candidate_id=candidate_id)
    source_heavy_count = len(source_heavy_indices)
    source_heavy_order = tuple(element_order[index] for index in source_heavy_indices)
    if source_heavy_count != record.expected_heavy_atom_count:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            f"candidate has {source_heavy_count} heavy atoms, expected "
            f"{record.expected_heavy_atom_count}",
            candidate_id=candidate_id,
        )
    if source_heavy_order != record.expected_heavy_atom_order:
        raise PreparationError(
            ATOM_ORDER_MISMATCH,
            "candidate heavy-atom order does not match the declared expectation",
            candidate_id=candidate_id,
        )
    formal_charges_before = _formal_charges(molecule)
    total_before = sum(formal_charges_before)
    if total_before != record.expected_net_charge:
        raise PreparationError(
            CHARGE_MISMATCH,
            f"candidate net formal charge is {total_before}, expected "
            f"{record.expected_net_charge}",
            candidate_id=candidate_id,
        )
    source_coordinate_sha256 = _coordinates_digest(source_positions)
    source_heavy_positions = tuple(
        source_positions[index] for index in source_heavy_indices
    )
    heavy_coordinates_before = _coordinates_digest(source_heavy_positions)

    if policy == PRESERVE_EXPLICIT_H:
        if source_hydrogen_count == 0:
            raise PreparationError(
                EXPLICIT_HYDROGEN_MISSING,
                "PRESERVE_EXPLICIT_H requires explicit hydrogens in the frozen input; "
                "heavy-only input must use the explicit REBUILD_H_FROM_HEAVY policy",
                candidate_id=candidate_id,
            )
        if source_atom_count != record.expected_total_atom_count:
            raise PreparationError(
                ATOM_COUNT_MISMATCH,
                f"explicit-H candidate has {source_atom_count} total atoms, expected "
                f"{record.expected_total_atom_count}",
                candidate_id=candidate_id,
            )
        if source_hydrogen_count != record.expected_hydrogen_atom_count:
            raise PreparationError(
                ATOM_COUNT_MISMATCH,
                f"explicit-H candidate has {source_hydrogen_count} hydrogens, expected "
                f"{record.expected_hydrogen_atom_count}",
                candidate_id=candidate_id,
            )
        element_counts = _element_counts_by_order(element_order)
        if element_counts != record.expected_element_counts:
            raise PreparationError(
                ELEMENT_COMPOSITION_MISMATCH,
                f"candidate element composition {element_counts} does not match "
                f"declared {record.expected_element_counts}",
                candidate_id=candidate_id,
            )
        parent_map = _hydrogen_parent_map(molecule, candidate_id=candidate_id)
        if len(parent_map) != source_hydrogen_count:
            raise PreparationError(
                HYDROGEN_PARENT_MAP_INVALID,
                "every hydrogen must map to exactly one heavy parent",
                candidate_id=candidate_id,
            )
        graph_before = _bond_graph(molecule)
        sanitized = _sanitization_copy(molecule, candidate_id=candidate_id)
        if sanitized.GetNumAtoms() != source_atom_count:
            raise PreparationError(
                ATOM_COUNT_MISMATCH,
                "sanitization changed the explicit-H atom count",
                candidate_id=candidate_id,
            )
        if _atom_element_order(sanitized) != element_order:
            raise PreparationError(
                ATOM_ORDER_MISMATCH,
                "sanitization changed the explicit atom order",
                candidate_id=candidate_id,
            )
        if _formal_charges(sanitized) != formal_charges_before:
            raise PreparationError(
                CHARGE_MISMATCH,
                "sanitization changed formal charges",
                candidate_id=candidate_id,
            )
        if _pack_coordinates(
            _positions(sanitized, candidate_id=candidate_id)
        ) != _pack_coordinates(source_positions):
            raise PreparationError(
                SOURCE_COORDINATE_CHANGED,
                "sanitization changed explicit-H coordinates",
                candidate_id=candidate_id,
            )
        if _bond_graph(sanitized) != graph_before:
            raise PreparationError(
                TOPOLOGY_MISMATCH,
                "sanitization changed the explicit-H bond graph",
                candidate_id=candidate_id,
            )
        prepared = Chem.Mol(sanitized)
        prepared_order = _atom_element_order(prepared)
        prepared_charges = _formal_charges(prepared)
        prepared_positions = _positions(prepared, candidate_id=candidate_id)
        if prepared_order != element_order:
            raise PreparationError(
                ATOM_ORDER_MISMATCH,
                "preparation changed the explicit atom order",
                candidate_id=candidate_id,
            )
        if prepared_charges != formal_charges_before:
            raise PreparationError(
                CHARGE_MISMATCH,
                "preparation changed formal charges",
                candidate_id=candidate_id,
            )
        if _pack_coordinates(prepared_positions) != _pack_coordinates(source_positions):
            raise PreparationError(
                SOURCE_COORDINATE_CHANGED,
                "preparation changed explicit-H coordinates (tolerance is 0.0 A)",
                candidate_id=candidate_id,
            )
        if _bond_graph(prepared) != graph_before:
            raise PreparationError(
                TOPOLOGY_MISMATCH,
                "preparation changed the explicit-H bond graph",
                candidate_id=candidate_id,
            )
        heavy_topology_before = _subgraph_topology_sha256(
            sanitized, source_heavy_indices, candidate_id=candidate_id
        )
        heavy_topology_after = _subgraph_topology_sha256(
            prepared, source_heavy_indices, candidate_id=candidate_id
        )
        if heavy_topology_after != heavy_topology_before:
            raise PreparationError(
                TOPOLOGY_MISMATCH,
                "preparation changed the heavy-atom topology digest",
                candidate_id=candidate_id,
            )
        prepared_parent_map = _hydrogen_parent_map(prepared, candidate_id=candidate_id)
        if prepared_parent_map != parent_map:
            raise PreparationError(
                HYDROGEN_PARENT_MAP_INVALID,
                "hydrogen heavy-parent mapping changed during preparation",
                candidate_id=candidate_id,
            )
        hydrogen_count = source_hydrogen_count
        atom_count = source_atom_count
        heavy_atom_indices = tuple(source_heavy_indices)
        explicit_hydrogens_preserved = True
        coordinate_order_preserved = True
        source_atom_order = element_order
        heavy_atom_order = element_order[:0] + tuple(
            element_order[index] for index in heavy_atom_indices
        )
    else:
        # REBUILD_H_FROM_HEAVY: explicit opt-in comparison path.  Strip any
        # input H, then rebuild them through the validated geometry gate.
        if source_hydrogen_count > 0:
            input_counts = _element_counts_by_order(element_order)
            if input_counts != record.expected_element_counts:
                raise PreparationError(
                    ELEMENT_COMPOSITION_MISMATCH,
                    f"candidate element composition {input_counts} does not match "
                    f"declared {record.expected_element_counts}",
                    candidate_id=candidate_id,
                )
            _hydrogen_parent_map(molecule, candidate_id=candidate_id)
        else:
            heavy_counts = _element_counts_by_order(source_heavy_order)
            if heavy_counts != _expected_heavy_element_counts(
                record.expected_element_counts
            ):
                raise PreparationError(
                    ELEMENT_COMPOSITION_MISMATCH,
                    f"heavy-atom composition {heavy_counts} does not match the "
                    "declared heavy-atom expectation",
                    candidate_id=candidate_id,
                )
        if source_hydrogen_count > 0:
            working = Chem.RemoveHs(Chem.Mol(molecule), sanitize=False)
        else:
            working = Chem.Mol(molecule)
        if working.GetNumAtoms() != source_heavy_count:
            raise PreparationError(
                ATOM_COUNT_MISMATCH,
                "hydrogen stripping did not yield the expected heavy-atom count",
                candidate_id=candidate_id,
            )
        heavy_only_order = _atom_element_order(working)
        if heavy_only_order != source_heavy_order:
            raise PreparationError(
                ATOM_ORDER_MISMATCH,
                "hydrogen stripping changed heavy-atom order",
                candidate_id=candidate_id,
            )
        heavy_charges = _formal_charges(working)
        source_heavy_charges = tuple(
            formal_charges_before[index] for index in source_heavy_indices
        )
        if heavy_charges != source_heavy_charges:
            raise PreparationError(
                CHARGE_MISMATCH,
                "hydrogen stripping changed heavy-atom formal charges",
                candidate_id=candidate_id,
            )
        heavy_only_positions = _positions(working, candidate_id=candidate_id)
        if _pack_coordinates(heavy_only_positions) != _pack_coordinates(
            source_heavy_positions
        ):
            raise PreparationError(
                HEAVY_ATOM_COORDINATE_CHANGED,
                "hydrogen stripping changed heavy-atom coordinates",
                candidate_id=candidate_id,
            )
        graph_before = _bond_graph(working)
        sanitized_heavy = _sanitization_copy(working, candidate_id=candidate_id)
        if sanitized_heavy.GetNumAtoms() != source_heavy_count:
            raise PreparationError(
                ATOM_COUNT_MISMATCH,
                "sanitization changed the heavy-atom count",
                candidate_id=candidate_id,
            )
        if _atom_element_order(sanitized_heavy) != heavy_only_order:
            raise PreparationError(
                ATOM_ORDER_MISMATCH,
                "sanitization changed heavy-atom element order",
                candidate_id=candidate_id,
            )
        if _formal_charges(sanitized_heavy) != heavy_charges:
            raise PreparationError(
                CHARGE_MISMATCH,
                "sanitization changed heavy-atom formal charges",
                candidate_id=candidate_id,
            )
        if _pack_coordinates(
            _positions(sanitized_heavy, candidate_id=candidate_id)
        ) != _pack_coordinates(heavy_only_positions):
            raise PreparationError(
                HEAVY_ATOM_COORDINATE_CHANGED,
                "sanitization changed heavy-atom coordinates",
                candidate_id=candidate_id,
            )
        if _bond_graph(sanitized_heavy) != graph_before:
            raise PreparationError(
                INVALID_HEAVY_ATOM_GRAPH,
                "sanitization changed heavy-atom connectivity",
                candidate_id=candidate_id,
            )
        heavy_topology_before = _topology_sha256(sanitized_heavy)
        try:
            prepared = Chem.AddHs(sanitized_heavy, addCoords=True)
        except Exception as exc:
            raise PreparationError(
                HYDROGEN_ADDITION_FAILED,
                f"RDKit AddHs failed: {type(exc).__name__}: {exc}",
                candidate_id=candidate_id,
            ) from exc
        prepared_order = _atom_element_order(prepared)
        prepared_charges = _formal_charges(prepared)
        prepared_positions = _positions(prepared, candidate_id=candidate_id)
        prepared_hydrogen_count = sum(
            1 for atom in prepared.GetAtoms() if atom.GetAtomicNum() == 1
        )
        if (
            prepared.GetNumAtoms() != record.expected_total_atom_count
            or prepared_hydrogen_count != record.expected_hydrogen_atom_count
        ):
            raise PreparationError(
                ATOM_COUNT_MISMATCH,
                f"rebuilt ligand has {prepared.GetNumAtoms()} total / "
                f"{prepared_hydrogen_count} H atoms; expected "
                f"{record.expected_total_atom_count} / "
                f"{record.expected_hydrogen_atom_count} (no double hydrogen addition)",
                candidate_id=candidate_id,
            )
        if prepared_order[:source_heavy_count] != heavy_only_order:
            raise PreparationError(
                ATOM_ORDER_MISMATCH,
                "hydrogen addition changed heavy-atom order",
                candidate_id=candidate_id,
            )
        if prepared_charges[:source_heavy_count] != heavy_charges:
            raise PreparationError(
                CHARGE_MISMATCH,
                "hydrogen addition changed heavy-atom formal charges",
                candidate_id=candidate_id,
            )
        if _bond_graph(prepared, limit=source_heavy_count) != graph_before:
            raise PreparationError(
                TOPOLOGY_MISMATCH,
                "hydrogen addition changed heavy-atom connectivity",
                candidate_id=candidate_id,
            )
        rebuilt_heavy_positions = prepared_positions[:source_heavy_count]
        if _pack_coordinates(rebuilt_heavy_positions) != _pack_coordinates(
            source_heavy_positions
        ):
            raise PreparationError(
                HEAVY_ATOM_COORDINATE_CHANGED,
                "hydrogen addition changed heavy-atom coordinates (tolerance is 0.0 A)",
                candidate_id=candidate_id,
            )
        heavy_topology_after = _topology_sha256(prepared, atom_limit=source_heavy_count)
        if heavy_topology_after != heavy_topology_before:
            raise PreparationError(
                TOPOLOGY_MISMATCH,
                "hydrogen addition changed the heavy-atom topology digest",
                candidate_id=candidate_id,
            )
        if _element_counts_by_order(prepared_order) != record.expected_element_counts:
            raise PreparationError(
                ELEMENT_COMPOSITION_MISMATCH,
                "rebuilt ligand element composition does not match the declared expectation",
                candidate_id=candidate_id,
            )
        parent_map = _hydrogen_parent_map(prepared, candidate_id=candidate_id)
        if len(parent_map) != prepared_hydrogen_count:
            raise PreparationError(
                HYDROGEN_PARENT_MAP_INVALID,
                "every rebuilt hydrogen must map to exactly one heavy parent",
                candidate_id=candidate_id,
            )
        hydrogen_count = prepared_hydrogen_count
        atom_count = prepared.GetNumAtoms()
        heavy_atom_indices = tuple(range(source_heavy_count))
        explicit_hydrogens_preserved = False
        coordinate_order_preserved = False
        source_atom_order = element_order
        heavy_atom_order = heavy_only_order

    for atom in prepared.GetAtoms():
        if atom.GetNumRadicalElectrons() != 0:
            raise PreparationError(
                RADICAL_UNSUPPORTED,
                f"atom {atom.GetIdx()} carries radical electrons",
                candidate_id=candidate_id,
            )
        if int(atom.GetNumImplicitHs()) != 0:
            raise PreparationError(
                HYDROGEN_ADDITION_FAILED,
                f"atom {atom.GetIdx()} still carries implicit hydrogens",
                candidate_id=candidate_id,
            )
    report = validate_prepared_hydrogen_geometry(prepared, candidate_id=candidate_id)
    if report.hydrogen_count < 1 or report.hydrogen_count != hydrogen_count:
        raise PreparationError(
            HYDROGEN_GEOMETRY_INVALID,
            f"prepared ligand reports {report.hydrogen_count} hydrogens, expected "
            f"{hydrogen_count}",
            candidate_id=candidate_id,
            hydrogen_geometry=hydrogen_geometry_evidence(report),
        )
    if (
        atom_count != record.expected_total_atom_count
        or hydrogen_count != record.expected_hydrogen_atom_count
    ):
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "prepared ligand atom counts differ from the declared 37/18/19 expectations",
            candidate_id=candidate_id,
        )
    if _element_counts_by_order(prepared_order) != record.expected_element_counts:
        raise PreparationError(
            ELEMENT_COMPOSITION_MISMATCH,
            "prepared element composition does not match the declared expectation",
            candidate_id=candidate_id,
        )
    total_charge = sum(prepared_charges)
    if total_charge != record.expected_net_charge:
        raise PreparationError(
            CHARGE_MISMATCH,
            f"prepared net formal charge is {total_charge}, expected "
            f"{record.expected_net_charge}",
            candidate_id=candidate_id,
        )
    heavy_coordinates_after = _coordinates_digest(
        tuple(prepared_positions[index] for index in heavy_atom_indices)
    )
    if heavy_coordinates_after != heavy_coordinates_before:
        raise PreparationError(
            HEAVY_ATOM_COORDINATE_CHANGED,
            "heavy-atom coordinate digest changed after preparation",
            candidate_id=candidate_id,
        )
    prepared_coordinate_sha256 = _coordinates_digest(prepared_positions)
    if policy == PRESERVE_EXPLICIT_H and (
        prepared_coordinate_sha256 != source_coordinate_sha256
        or source_atom_order != prepared_order
    ):
        raise PreparationError(
            SOURCE_COORDINATE_CHANGED,
            "PRESERVE_EXPLICIT_H did not preserve full coordinates and atom order",
            candidate_id=candidate_id,
        )
    return PreparedLigandRecord(
        contract=PREPARATION_CONTRACT,
        candidate_id=candidate_id,
        target_id=record.target_id,
        rev7_mapping_sha256=record.rev7_mapping_sha256,
        rev7_proposal_sha256=record.rev7_proposal_sha256,
        casf_file_sha256=record.casf_file_sha256,
        preparation_policy=policy,
        explicit_hydrogens_preserved=explicit_hydrogens_preserved,
        molecule=prepared,
        heavy_atom_count=source_heavy_count,
        hydrogen_count=hydrogen_count,
        atom_count=atom_count,
        heavy_atom_indices=heavy_atom_indices,
        heavy_atom_order=heavy_atom_order,
        atom_order=prepared_order,
        source_atom_order=source_atom_order,
        source_atom_count=source_atom_count,
        source_hydrogen_count=source_hydrogen_count,
        expected_heavy_atom_count=record.expected_heavy_atom_count,
        expected_hydrogen_atom_count=record.expected_hydrogen_atom_count,
        expected_total_atom_count=record.expected_total_atom_count,
        expected_heavy_atom_order=record.expected_heavy_atom_order,
        expected_element_counts=record.expected_element_counts,
        expected_net_charge=record.expected_net_charge,
        formal_charges=prepared_charges,
        total_formal_charge=total_charge,
        charge_model=CHARGE_MODEL,
        heavy_topology_sha256=heavy_topology_after,
        topology_sha256=_topology_sha256(prepared),
        charge_sha256=_charge_sha256(prepared_charges),
        atom_typing_sha256=_atom_typing_sha256(prepared),
        heavy_coordinates_sha256_before=heavy_coordinates_before,
        heavy_coordinates_sha256_after=heavy_coordinates_after,
        source_coordinate_sha256=source_coordinate_sha256,
        prepared_coordinate_sha256=prepared_coordinate_sha256,
        coordinate_order_preserved=coordinate_order_preserved,
        hydrogen_parent_map=parent_map,
        hydrogen_parent_map_sha256=_hydrogen_parent_map_sha256(parent_map),
        coordinate_tolerance_angstrom=HEAVY_ATOM_COORDINATE_TOLERANCE_ANGSTROM,
        sanitization_policy=SANITIZATION_POLICY,
        hydrogen_policy=policy,
        protonation_policy=PROTONATION_POLICY,
        charge_policy=CHARGE_POLICY,
        atom_typing_contract=ATOM_TYPING_CONTRACT,
        hydrogen_geometry=hydrogen_geometry_evidence(report),
    )


def verify_prepared_ligand(prepared: PreparedLigandRecord) -> None:
    """Recompute order/topology/charge/typing digests from the prepared mol."""

    if not isinstance(prepared, PreparedLigandRecord):
        raise PreparationError(
            CANDIDATE_INVALID, "record must be a PreparedLigandRecord"
        )
    candidate_id = prepared.candidate_id
    molecule = prepared.molecule
    Chem = _rdkit_chem()
    if not isinstance(molecule, Chem.Mol):
        raise PreparationError(
            INVALID_MOLECULE,
            "prepared molecule is not an RDKit Mol",
            candidate_id=candidate_id,
        )
    if prepared.contract != PREPARATION_CONTRACT:
        raise PreparationError(INVALID_FIELD, "prepared ligand contract changed")
    if prepared.target_id != TARGET_ID:
        raise PreparationError(
            TARGET_ID_MISMATCH,
            "prepared ligand target changed",
            candidate_id=candidate_id,
        )
    policy = _validate_preparation_policy(prepared.preparation_policy)
    if prepared.hydrogen_policy != policy:
        raise PreparationError(
            INVALID_FIELD,
            "hydrogen policy field does not match preparation policy",
            candidate_id=candidate_id,
        )
    atom_count = molecule.GetNumAtoms()
    if atom_count != prepared.atom_count:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "prepared atom count changed",
            candidate_id=candidate_id,
        )
    atom_order = _atom_element_order(molecule)
    heavy_count = prepared.heavy_atom_count
    if heavy_count < 1 or heavy_count > atom_count:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "prepared heavy-atom count is invalid",
            candidate_id=candidate_id,
        )
    if prepared.hydrogen_count != atom_count - heavy_count:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "prepared hydrogen count changed",
            candidate_id=candidate_id,
        )
    if atom_order != prepared.atom_order:
        raise PreparationError(
            ATOM_ORDER_MISMATCH,
            "prepared atom order changed",
            candidate_id=candidate_id,
        )
    actual_heavy_indices = _heavy_atom_indices(molecule, candidate_id=candidate_id)
    if actual_heavy_indices != prepared.heavy_atom_indices:
        raise PreparationError(
            ATOM_ORDER_MISMATCH,
            "prepared heavy-atom indices changed",
            candidate_id=candidate_id,
        )
    if len(actual_heavy_indices) != heavy_count:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "prepared heavy-atom count changed",
            candidate_id=candidate_id,
        )
    heavy_order = tuple(atom_order[index] for index in actual_heavy_indices)
    if heavy_order != prepared.heavy_atom_order:
        raise PreparationError(
            ATOM_ORDER_MISMATCH,
            "prepared heavy-atom order changed",
            candidate_id=candidate_id,
        )
    if (
        heavy_count != prepared.expected_heavy_atom_count
        or prepared.hydrogen_count != prepared.expected_hydrogen_atom_count
        or atom_count != prepared.expected_total_atom_count
        or prepared.expected_heavy_atom_count + prepared.expected_hydrogen_atom_count
        != prepared.expected_total_atom_count
    ):
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "prepared atom counts differ from declared expectations",
            candidate_id=candidate_id,
        )
    if heavy_order != prepared.expected_heavy_atom_order:
        raise PreparationError(
            ATOM_ORDER_MISMATCH,
            "prepared heavy-atom order differs from declared expectation",
            candidate_id=candidate_id,
        )
    if _element_counts_by_order(atom_order) != prepared.expected_element_counts:
        raise PreparationError(
            ELEMENT_COMPOSITION_MISMATCH,
            "prepared element composition differs from declared expectation",
            candidate_id=candidate_id,
        )
    formal_charges = _formal_charges(molecule)
    if formal_charges != prepared.formal_charges:
        raise PreparationError(
            CHARGE_MISMATCH,
            "prepared formal charges changed",
            candidate_id=candidate_id,
        )
    total_charge = sum(formal_charges)
    if (
        total_charge != prepared.total_formal_charge
        or total_charge != prepared.expected_net_charge
    ):
        raise PreparationError(
            CHARGE_MISMATCH,
            "prepared net formal charge changed",
            candidate_id=candidate_id,
        )
    if _charge_sha256(formal_charges) != prepared.charge_sha256:
        raise PreparationError(
            CHARGE_MISMATCH, "prepared charge digest changed", candidate_id=candidate_id
        )
    if prepared.charge_model != CHARGE_MODEL or prepared.charge_policy != CHARGE_POLICY:
        raise PreparationError(
            CHARGE_MISMATCH, "charge policy changed", candidate_id=candidate_id
        )
    topology_sha = _topology_sha256(molecule)
    if topology_sha != prepared.topology_sha256:
        raise PreparationError(
            TOPOLOGY_MISMATCH,
            "prepared topology digest changed",
            candidate_id=candidate_id,
        )
    heavy_topology_sha = _subgraph_topology_sha256(
        molecule, actual_heavy_indices, candidate_id=candidate_id
    )
    if heavy_topology_sha != prepared.heavy_topology_sha256:
        raise PreparationError(
            TOPOLOGY_MISMATCH,
            "prepared heavy-atom topology digest changed",
            candidate_id=candidate_id,
        )
    if _atom_typing_sha256(molecule) != prepared.atom_typing_sha256:
        raise PreparationError(
            ATOM_TYPING_MISMATCH,
            "prepared atom typing digest changed",
            candidate_id=candidate_id,
        )
    if prepared.atom_typing_contract != ATOM_TYPING_CONTRACT:
        raise PreparationError(
            ATOM_TYPING_MISMATCH,
            "atom typing contract changed",
            candidate_id=candidate_id,
        )
    if any(atom.GetNumRadicalElectrons() != 0 for atom in molecule.GetAtoms()):
        raise PreparationError(
            RADICAL_UNSUPPORTED,
            "prepared ligand carries radicals",
            candidate_id=candidate_id,
        )
    if any(int(atom.GetNumImplicitHs()) != 0 for atom in molecule.GetAtoms()):
        raise PreparationError(
            HYDROGEN_ADDITION_FAILED,
            "prepared ligand still carries implicit hydrogens",
            candidate_id=candidate_id,
        )
    hydrogen_count = sum(1 for atom in molecule.GetAtoms() if atom.GetAtomicNum() == 1)
    if hydrogen_count != prepared.hydrogen_count:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "prepared hydrogen count changed",
            candidate_id=candidate_id,
        )
    parent_map = _hydrogen_parent_map(molecule, candidate_id=candidate_id)
    if parent_map != prepared.hydrogen_parent_map:
        raise PreparationError(
            HYDROGEN_PARENT_MAP_INVALID,
            "prepared hydrogen heavy-parent mapping changed",
            candidate_id=candidate_id,
        )
    if _hydrogen_parent_map_sha256(parent_map) != prepared.hydrogen_parent_map_sha256:
        raise PreparationError(
            HYDROGEN_PARENT_MAP_INVALID,
            "prepared hydrogen parent-map digest changed",
            candidate_id=candidate_id,
        )
    positions = _positions(molecule, candidate_id=candidate_id)
    heavy_positions = tuple(positions[index] for index in actual_heavy_indices)
    after_digest = _coordinates_digest(heavy_positions)
    if after_digest != prepared.heavy_coordinates_sha256_after:
        raise PreparationError(
            HEAVY_ATOM_COORDINATE_CHANGED,
            "prepared heavy-atom coordinate digest changed",
            candidate_id=candidate_id,
        )
    if (
        prepared.heavy_coordinates_sha256_before
        != prepared.heavy_coordinates_sha256_after
        or prepared.coordinate_tolerance_angstrom
        != HEAVY_ATOM_COORDINATE_TOLERANCE_ANGSTROM
    ):
        raise PreparationError(
            HEAVY_ATOM_COORDINATE_CHANGED,
            "heavy-atom coordinate invariance record is inconsistent",
            candidate_id=candidate_id,
        )
    prepared_digest = _coordinates_digest(positions)
    if prepared_digest != prepared.prepared_coordinate_sha256:
        raise PreparationError(
            SOURCE_COORDINATE_CHANGED,
            "prepared coordinate digest changed",
            candidate_id=candidate_id,
        )
    if policy == PRESERVE_EXPLICIT_H:
        if (
            not prepared.explicit_hydrogens_preserved
            or not prepared.coordinate_order_preserved
        ):
            raise PreparationError(
                INVALID_FIELD,
                "PRESERVE_EXPLICIT_H record must mark preserved coordinates/order",
                candidate_id=candidate_id,
            )
        if (
            prepared.source_coordinate_sha256 != prepared.prepared_coordinate_sha256
            or prepared.source_atom_order != prepared.atom_order
            or prepared.source_atom_count != prepared.atom_count
            or prepared.source_hydrogen_count != prepared.hydrogen_count
        ):
            raise PreparationError(
                SOURCE_COORDINATE_CHANGED,
                "PRESERVE_EXPLICIT_H source/prepared projection is inconsistent",
                candidate_id=candidate_id,
            )
    else:
        if prepared.explicit_hydrogens_preserved or prepared.coordinate_order_preserved:
            raise PreparationError(
                INVALID_FIELD,
                "REBUILD_H_FROM_HEAVY record must not claim full coordinate/order preservation",
                candidate_id=candidate_id,
            )
    if (
        prepared.sanitization_policy != SANITIZATION_POLICY
        or prepared.protonation_policy != PROTONATION_POLICY
    ):
        raise PreparationError(
            INVALID_FIELD,
            "preparation policy fields changed",
            candidate_id=candidate_id,
        )
    report = validate_prepared_hydrogen_geometry(molecule, candidate_id=candidate_id)
    if report.hydrogen_count != prepared.hydrogen_count:
        raise PreparationError(
            HYDROGEN_GEOMETRY_INVALID,
            "hydrogen geometry report count differs from prepared record",
            candidate_id=candidate_id,
        )
    if prepared.hydrogen_geometry is not None:
        if not isinstance(prepared.hydrogen_geometry, Mapping):
            raise PreparationError(
                INVALID_FIELD,
                "hydrogen_geometry evidence must be a JSON object",
                candidate_id=candidate_id,
            )
        if dict(prepared.hydrogen_geometry) != hydrogen_geometry_evidence(report):
            raise PreparationError(
                HYDROGEN_GEOMETRY_INVALID,
                "persisted hydrogen geometry evidence differs from the recomputed "
                "gate report",
                candidate_id=candidate_id,
            )


def prepared_ligand_sha256(prepared: PreparedLigandRecord) -> str:
    """Verified canonical SHA-256 of a prepared ligand record."""

    verify_prepared_ligand(prepared)
    return _canonical_sha256(prepared.to_dict())


def verify_source_preservation(
    source_molecule: Any, prepared: PreparedLigandRecord
) -> bool:
    """Recompute the source-side evidence and compare it to the record."""

    if not isinstance(prepared, PreparedLigandRecord):
        raise PreparationError(
            CANDIDATE_INVALID, "prepared must be a PreparedLigandRecord"
        )
    verify_prepared_ligand(prepared)
    Chem = _rdkit_chem()
    if not isinstance(source_molecule, Chem.Mol):
        raise PreparationError(
            INVALID_MOLECULE,
            "source molecule must be an RDKit Mol",
            candidate_id=prepared.candidate_id,
        )
    candidate_id = prepared.candidate_id
    source_positions = _positions(source_molecule, candidate_id=candidate_id)
    source_elements = _atom_element_order(source_molecule)
    source_atom_count = source_molecule.GetNumAtoms()
    source_hydrogen_count = sum(
        1 for atom in source_molecule.GetAtoms() if atom.GetAtomicNum() == 1
    )
    source_heavy_indices = _heavy_atom_indices(
        source_molecule, candidate_id=candidate_id
    )
    source_heavy_order = tuple(source_elements[index] for index in source_heavy_indices)
    if source_atom_count != prepared.source_atom_count:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "source atom count differs from the recorded source count",
            candidate_id=candidate_id,
        )
    if source_hydrogen_count != prepared.source_hydrogen_count:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "source hydrogen count differs from the recorded source count",
            candidate_id=candidate_id,
        )
    if source_elements != prepared.source_atom_order:
        raise PreparationError(
            ATOM_ORDER_MISMATCH,
            "source atom order differs from the recorded source order",
            candidate_id=candidate_id,
        )
    if source_heavy_order != prepared.heavy_atom_order:
        raise PreparationError(
            ATOM_ORDER_MISMATCH,
            "source heavy-atom order differs from the prepared heavy-atom order",
            candidate_id=candidate_id,
        )
    if _coordinates_digest(source_positions) != prepared.source_coordinate_sha256:
        raise PreparationError(
            SOURCE_COORDINATE_CHANGED,
            "source coordinate digest differs from the recorded source digest",
            candidate_id=candidate_id,
        )
    source_heavy_positions = tuple(
        source_positions[index] for index in source_heavy_indices
    )
    if (
        _coordinates_digest(source_heavy_positions)
        != prepared.heavy_coordinates_sha256_after
    ):
        raise PreparationError(
            HEAVY_ATOM_COORDINATE_CHANGED,
            "source heavy-atom coordinates differ from the prepared heavy atoms",
            candidate_id=candidate_id,
        )
    if source_hydrogen_count > 0:
        source_parent_map = _hydrogen_parent_map(
            source_molecule, candidate_id=candidate_id
        )
        if prepared.preparation_policy == PRESERVE_EXPLICIT_H:
            if source_parent_map != prepared.hydrogen_parent_map:
                raise PreparationError(
                    HYDROGEN_PARENT_MAP_INVALID,
                    "source hydrogen heavy-parent mapping differs from the prepared mapping",
                    candidate_id=candidate_id,
                )
    if prepared.preparation_policy == PRESERVE_EXPLICIT_H:
        if source_positions != _positions(prepared.molecule, candidate_id=candidate_id):
            raise PreparationError(
                SOURCE_COORDINATE_CHANGED,
                "PRESERVE_EXPLICIT_H source/prepared coordinates are not bit-identical",
                candidate_id=candidate_id,
            )
        if source_heavy_indices != prepared.heavy_atom_indices:
            raise PreparationError(
                ATOM_ORDER_MISMATCH,
                "PRESERVE_EXPLICIT_H source/prepared heavy indices differ",
                candidate_id=candidate_id,
            )
    return True


def verify_heavy_atom_invariance(
    source_molecule: Any, prepared: PreparedLigandRecord
) -> bool:
    """Compare source heavy-atom coordinates to prepared heavy atoms bit-for-bit."""

    if not isinstance(prepared, PreparedLigandRecord):
        raise PreparationError(
            CANDIDATE_INVALID, "prepared must be a PreparedLigandRecord"
        )
    Chem = _rdkit_chem()
    if not isinstance(source_molecule, Chem.Mol):
        raise PreparationError(
            INVALID_MOLECULE,
            "source molecule must be an RDKit Mol",
            candidate_id=prepared.candidate_id,
        )
    source_positions = _positions(source_molecule, candidate_id=prepared.candidate_id)
    source_heavy_indices = _heavy_atom_indices(
        source_molecule, candidate_id=prepared.candidate_id
    )
    if len(source_heavy_indices) != prepared.heavy_atom_count:
        raise PreparationError(
            ATOM_COUNT_MISMATCH,
            "source heavy-atom count does not match the prepared heavy-atom count",
            candidate_id=prepared.candidate_id,
        )
    source_heavy = tuple(source_positions[index] for index in source_heavy_indices)
    prepared_positions = _positions(
        prepared.molecule, candidate_id=prepared.candidate_id
    )
    prepared_heavy = tuple(
        prepared_positions[index] for index in prepared.heavy_atom_indices
    )
    if _pack_coordinates(source_heavy) != _pack_coordinates(prepared_heavy):
        raise PreparationError(
            HEAVY_ATOM_COORDINATE_CHANGED,
            "source and prepared heavy-atom coordinates are not bit-identical",
            candidate_id=prepared.candidate_id,
        )
    return True


# ---------------------------------------------------------------------------
# Approved candidate sets and binding
# ---------------------------------------------------------------------------


def default_approved_candidate_pins() -> tuple[ApprovedCandidatePin, ...]:
    return tuple(
        ApprovedCandidatePin(
            candidate_id=candidate_id,
            rev7_mapping_sha256=APPROVED_REV7_MAPPING_SHAS[candidate_id],
            heavy_atom_count=APPROVED_HEAVY_ATOM_COUNT,
            rev7_proposal_sha256=None,
            casf_file_sha256=FROZEN_CASF_FILE_SHA256[candidate_id],
        )
        for candidate_id in APPROVED_CANDIDATE_IDS
    )


def default_approved_candidate_set() -> ApprovedCandidateSet:
    return ApprovedCandidateSet(
        contract=SELECTION_CONTRACT,
        target_id=TARGET_ID,
        candidate_set_sha256=CANDIDATE_SET_SHA256,
        selection_sha256=SELECTION_SHA256,
        selection_file_sha256=SELECTION_FILE_SHA256,
        pins=default_approved_candidate_pins(),
    )


def approved_candidate_set_with_proposals(
    proposal_sha256_by_candidate: Mapping[str, str],
) -> ApprovedCandidateSet:
    if not isinstance(proposal_sha256_by_candidate, Mapping):
        raise PreparationError(
            INVALID_FIELD, "proposal_sha256_by_candidate must be a mapping"
        )
    keys = set(proposal_sha256_by_candidate)
    approved = set(APPROVED_CANDIDATE_IDS)
    unknown = sorted(keys - approved)
    if unknown:
        raise PreparationError(
            CANDIDATE_NOT_APPROVED,
            f"proposal pins contain unapproved candidate ids: {unknown}",
        )
    missing = [
        candidate_id
        for candidate_id in APPROVED_CANDIDATE_IDS
        if candidate_id not in keys
    ]
    if missing:
        raise PreparationError(
            REV7_PROPOSAL_SHA_MISSING,
            f"proposal pins are missing candidates: {missing}",
        )
    pins = []
    for candidate_id in APPROVED_CANDIDATE_IDS:
        proposal_sha = _require_sha256(
            proposal_sha256_by_candidate[candidate_id],
            f"rev7_proposal_sha256[{candidate_id}]",
        )
        pins.append(
            ApprovedCandidatePin(
                candidate_id=candidate_id,
                rev7_mapping_sha256=APPROVED_REV7_MAPPING_SHAS[candidate_id],
                heavy_atom_count=APPROVED_HEAVY_ATOM_COUNT,
                rev7_proposal_sha256=proposal_sha,
                casf_file_sha256=FROZEN_CASF_FILE_SHA256[candidate_id],
            )
        )
    return ApprovedCandidateSet(
        contract=SELECTION_CONTRACT,
        target_id=TARGET_ID,
        candidate_set_sha256=CANDIDATE_SET_SHA256,
        selection_sha256=SELECTION_SHA256,
        selection_file_sha256=SELECTION_FILE_SHA256,
        pins=tuple(pins),
    )


def bind_candidates(
    prepared_candidates: Sequence[PreparedLigandRecord] | None,
    *,
    common_target: CommonTargetRecord | None,
    candidate_set: ApprovedCandidateSet | None = None,
    proposal_sha256_by_candidate: Mapping[str, str] | None = None,
) -> BoundPreparationSet:
    """Bind prepared ligands to the approved set, REV7 SHAs and common target."""

    if candidate_set is None:
        candidate_set = default_approved_candidate_set()
    if not isinstance(candidate_set, ApprovedCandidateSet):
        raise PreparationError(
            INVALID_FIELD, "candidate_set must be an ApprovedCandidateSet"
        )
    if common_target is None or not isinstance(common_target, CommonTargetRecord):
        raise PreparationError(
            REFERENCE_MISSING,
            "common target/reference ligand is required before binding",
        )
    verify_common_target(common_target)
    if common_target.target_id != candidate_set.target_id:
        raise PreparationError(
            TARGET_ID_MISMATCH, "common target and candidate set targets differ"
        )
    if prepared_candidates is None:
        raise PreparationError(
            CANDIDATE_MISSING, "no prepared candidates were supplied"
        )
    if isinstance(prepared_candidates, (str, bytes)) or not isinstance(
        prepared_candidates, Sequence
    ):
        raise PreparationError(
            CANDIDATE_INVALID, "prepared_candidates must be a sequence"
        )
    candidates = tuple(prepared_candidates)
    if not candidates:
        raise PreparationError(CANDIDATE_MISSING, "prepared candidate list is empty")
    if any(not isinstance(item, PreparedLigandRecord) for item in candidates):
        raise PreparationError(
            CANDIDATE_INVALID, "every prepared candidate must be a PreparedLigandRecord"
        )
    candidate_ids = tuple(item.candidate_id for item in candidates)
    seen: set[str] = set()
    for candidate_id in candidate_ids:
        if candidate_id in seen:
            raise PreparationError(
                DUPLICATE_CANDIDATE,
                f"duplicate candidate id {candidate_id!r}",
                candidate_id=candidate_id,
            )
        seen.add(candidate_id)
    approved_ids = candidate_set.candidate_ids
    for candidate_id in candidate_ids:
        if candidate_id not in approved_ids:
            raise PreparationError(
                CANDIDATE_NOT_APPROVED,
                f"candidate {candidate_id!r} is not approved",
                candidate_id=candidate_id,
            )
    missing = [
        candidate_id for candidate_id in approved_ids if candidate_id not in seen
    ]
    if missing:
        raise PreparationError(
            CANDIDATE_MISSING, f"approved candidates are missing: {missing}"
        )
    if candidate_ids != approved_ids:
        raise PreparationError(
            CANDIDATE_ORDER_MISMATCH,
            "prepared candidates must be in selected candidate order",
        )
    explicit_proposals: dict[str, str] = {}
    if proposal_sha256_by_candidate is not None:
        if not isinstance(proposal_sha256_by_candidate, Mapping):
            raise PreparationError(
                INVALID_FIELD, "proposal_sha256_by_candidate must be a mapping"
            )
        for candidate_id, proposal_sha in proposal_sha256_by_candidate.items():
            if candidate_id not in approved_ids:
                raise PreparationError(
                    CANDIDATE_NOT_APPROVED,
                    f"proposal override candidate {candidate_id!r} is not approved",
                    candidate_id=candidate_id,
                )
            explicit_proposals[candidate_id] = _require_sha256(
                proposal_sha, f"rev7_proposal_sha256[{candidate_id}]"
            )
    bindings: list[CandidateBinding] = []
    for prepared in candidates:
        candidate_id = prepared.candidate_id
        verify_prepared_ligand(prepared)
        if prepared.target_id != candidate_set.target_id:
            raise PreparationError(
                TARGET_ID_MISMATCH,
                "prepared candidate target differs from candidate set target",
                candidate_id=candidate_id,
            )
        pin = candidate_set.pin_for(candidate_id)
        if prepared.rev7_mapping_sha256 != pin.rev7_mapping_sha256:
            raise PreparationError(
                REV7_MAPPING_SHA_MISMATCH,
                f"candidate {candidate_id} mapping SHA {prepared.rev7_mapping_sha256} "
                f"does not match the REV7 pin {pin.rev7_mapping_sha256}",
                candidate_id=candidate_id,
            )
        if prepared.casf_file_sha256 != FROZEN_CASF_FILE_SHA256[candidate_id]:
            raise PreparationError(
                CASF_FILE_SHA_MISMATCH,
                f"candidate {candidate_id} CASF file SHA does not match the frozen manifest",
                candidate_id=candidate_id,
            )
        expected_proposal = pin.rev7_proposal_sha256
        if candidate_id in explicit_proposals:
            override = explicit_proposals[candidate_id]
            if expected_proposal is not None and expected_proposal != override:
                raise PreparationError(
                    REV7_PROPOSAL_SHA_MISMATCH,
                    "proposal pin override conflicts with the approved candidate pin",
                    candidate_id=candidate_id,
                )
            expected_proposal = override
        # The real REV7 output has no rev7_proposal_sha256 column.  A proposal
        # pin is never required and never backfilled; if one is explicitly
        # supplied it must still match the prepared record.
        if (
            expected_proposal is not None
            and prepared.rev7_proposal_sha256 != expected_proposal
        ):
            raise PreparationError(
                REV7_PROPOSAL_SHA_MISMATCH,
                f"candidate {candidate_id} proposal SHA {prepared.rev7_proposal_sha256} "
                f"does not match the approved pin {expected_proposal}",
                candidate_id=candidate_id,
            )
        if prepared.heavy_atom_count != pin.heavy_atom_count:
            raise PreparationError(
                ATOM_COUNT_MISMATCH,
                f"candidate {candidate_id} heavy-atom count does not match the approved pin",
                candidate_id=candidate_id,
            )
        bindings.append(
            CandidateBinding(
                candidate_id=candidate_id,
                candidate_set_sha256=candidate_set.candidate_set_sha256,
                selection_sha256=candidate_set.selection_sha256,
                rev7_mapping_sha256=prepared.rev7_mapping_sha256,
                rev7_proposal_sha256=prepared.rev7_proposal_sha256,
                casf_file_sha256=prepared.casf_file_sha256,
                target_contract_sha256=common_target.target_contract_sha256,
                topology_sha256=prepared.topology_sha256,
                charge_sha256=prepared.charge_sha256,
                atom_typing_sha256=prepared.atom_typing_sha256,
                heavy_atom_count=prepared.heavy_atom_count,
                atom_count=prepared.atom_count,
            )
        )
    digest = _canonical_sha256(
        {
            "contract": BOUND_SET_CONTRACT,
            "target_id": candidate_set.target_id,
            "candidate_set_sha256": candidate_set.binding_sha256,
            "common_target_sha256": common_target.target_contract_sha256,
            "prepared_sha256": [candidate.to_json() for candidate in candidates],
        }
    )
    return BoundPreparationSet(
        contract=BOUND_SET_CONTRACT,
        target_id=candidate_set.target_id,
        candidate_set=candidate_set,
        common_target=common_target,
        candidates=candidates,
        bindings=tuple(bindings),
        digest_sha256=digest,
    )


def expected_1gpk_candidate_expectations(candidate_id: str) -> dict[str, Any]:
    """Return the frozen SF-1A expectations for an approved 1gpk candidate."""

    if candidate_id == REFERENCE_CASF_LIGAND_KEY:
        casf_sha = REFERENCE_CASF_FILE_SHA256
        mapping_sha = REFERENCE_MAPPING_SHA256
    elif candidate_id in APPROVED_CANDIDATE_IDS:
        casf_sha = FROZEN_CASF_FILE_SHA256[candidate_id]
        mapping_sha = APPROVED_REV7_MAPPING_SHAS[candidate_id]
    else:
        raise PreparationError(
            INVALID_FIELD,
            f"candidate {candidate_id!r} is not an approved 1gpk candidate",
        )
    return {
        "candidate_id": candidate_id,
        "target_id": TARGET_ID,
        "rev7_mapping_sha256": mapping_sha,
        "rev7_mapping_sha256_reference": mapping_sha
        if candidate_id != REFERENCE_CASF_LIGAND_KEY
        else None,
        "casf_file_sha256": casf_sha,
        "expected_heavy_atom_count": EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT,
        "expected_hydrogen_atom_count": EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT,
        "expected_total_atom_count": EXPECTED_CANDIDATE_ATOM_COUNT,
        "expected_element_counts": EXPECTED_CANDIDATE_ELEMENT_COUNTS,
        "expected_net_charge": EXPECTED_NET_CHARGE,
        "rev7_proposal_sha256": None,
    }


def frozen_casf_candidate_bindings() -> dict[str, dict[str, str]]:
    """Return the frozen candidate_id -> {filename, sha256} contract map.

    The filename is the manifest ``file`` value (extensionless).  This is the
    single source of truth for the four approved 1gpk candidates; callers must
    use it for pre-validation before any file read.
    """

    bindings: dict[str, dict[str, str]] = {}
    for candidate_id in APPROVED_CANDIDATE_IDS:
        bindings[candidate_id] = {
            "candidate_id": candidate_id,
            "filename": FROZEN_CASF_CANDIDATE_FILENAMES[candidate_id],
            "sha256": FROZEN_CASF_FILE_SHA256[candidate_id],
        }
    return bindings


def prevalidate_frozen_casf_candidate_binding(
    candidate_id: str,
    *,
    filename: str,
    sha256: str,
) -> dict[str, str]:
    """Pre-validation contract for a frozen candidate binding (no file I/O).

    Rejects unknown candidates, filename mismatches (including ``.pickle`` or
    any other suffix), missing fields, and SHA mismatches.  Returns the
    normalized frozen ``{candidate_id, filename, sha256}`` binding.
    """

    if not isinstance(candidate_id, str) or not candidate_id.strip():
        raise PreparationError(INVALID_FIELD, "candidate_id must be a non-empty string")
    if candidate_id not in FROZEN_CASF_CANDIDATE_FILENAMES:
        raise PreparationError(
            CANDIDATE_NOT_APPROVED,
            f"candidate {candidate_id!r} is not one of the four approved 1gpk candidates",
        )
    if not isinstance(filename, str) or not filename.strip():
        raise PreparationError(
            INVALID_FIELD, "candidate filename must be a non-empty string"
        )
    expected_filename = FROZEN_CASF_CANDIDATE_FILENAMES[candidate_id]
    if filename != expected_filename or filename.endswith(".pickle"):
        raise PreparationError(
            INVALID_FIELD,
            f"candidate {candidate_id} frozen filename must be the extensionless "
            f"manifest file {expected_filename!r}; got {filename!r}",
        )
    pin = _require_sha256(
        sha256, f"candidate {candidate_id} CASF SHA-256", code=CASF_FILE_SHA_MISMATCH
    )
    expected_sha = FROZEN_CASF_FILE_SHA256[candidate_id]
    if pin != expected_sha:
        raise PreparationError(
            CASF_FILE_SHA_MISMATCH,
            f"candidate {candidate_id} CASF SHA-256 must be {expected_sha}; got {pin!r}",
        )
    return {
        "candidate_id": candidate_id,
        "filename": expected_filename,
        "sha256": expected_sha,
    }


def verify_frozen_binding_pins(
    *,
    rev7_rows_sha256: str | None = None,
    casf_file_sha256_by_candidate: Mapping[str, str] | None = None,
    mapping_sha256_by_candidate: Mapping[str, str] | None = None,
) -> None:
    """Verify the externally frozen binding pins; missing pins are errors."""

    if rev7_rows_sha256 is None or rev7_rows_sha256 != REV7_ROWS_SHA256:
        raise PreparationError(
            REV7_ROWS_SHA_MISMATCH,
            f"REV7 results TSV SHA must be {REV7_ROWS_SHA256}; got {rev7_rows_sha256!r}",
        )
    casf_map = casf_file_sha256_by_candidate or {}
    mapping_map = mapping_sha256_by_candidate or {}
    for candidate_id in APPROVED_CANDIDATE_IDS:
        expected_casf = FROZEN_CASF_FILE_SHA256[candidate_id]
        expected_mapping = APPROVED_REV7_MAPPING_SHAS[candidate_id]
        actual_casf = casf_map.get(candidate_id)
        if actual_casf != expected_casf:
            raise PreparationError(
                CASF_FILE_SHA_MISMATCH,
                f"candidate {candidate_id} CASF SHA must be {expected_casf}; "
                f"got {actual_casf!r}",
            )
        actual_mapping = mapping_map.get(candidate_id)
        if actual_mapping != expected_mapping:
            raise PreparationError(
                REV7_MAPPING_SHA_MISMATCH,
                f"candidate {candidate_id} mapping SHA must be {expected_mapping}; "
                f"got {actual_mapping!r}",
            )


# ---------------------------------------------------------------------------
# Dry-run / request descriptor
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CandidateRequestEntry:
    candidate_id: str
    rev7_mapping_sha256: str
    casf_file_sha256: str
    heavy_atom_count: int
    expected_hydrogen_atom_count: int
    expected_total_atom_count: int
    preparation_policy: str
    action: str
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "rev7_mapping_sha256": self.rev7_mapping_sha256,
            "casf_file_sha256": self.casf_file_sha256,
            "heavy_atom_count": self.heavy_atom_count,
            "expected_hydrogen_atom_count": self.expected_hydrogen_atom_count,
            "expected_total_atom_count": self.expected_total_atom_count,
            "preparation_policy": self.preparation_policy,
            "action": self.action,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> CandidateRequestEntry:
        checked = _exact_keys(
            payload,
            {
                "candidate_id",
                "rev7_mapping_sha256",
                "casf_file_sha256",
                "heavy_atom_count",
                "expected_hydrogen_atom_count",
                "expected_total_atom_count",
                "preparation_policy",
                "action",
                "status",
            },
            "candidate request entry",
        )
        return cls(
            candidate_id=checked["candidate_id"],
            rev7_mapping_sha256=checked["rev7_mapping_sha256"],
            casf_file_sha256=checked["casf_file_sha256"],
            heavy_atom_count=checked["heavy_atom_count"],
            expected_hydrogen_atom_count=checked["expected_hydrogen_atom_count"],
            expected_total_atom_count=checked["expected_total_atom_count"],
            preparation_policy=checked["preparation_policy"],
            action=checked["action"],
            status=checked["status"],
        )


@dataclass(frozen=True, slots=True)
class RequiredInput:
    kind: str
    role: str
    path: str | None
    sha256: str | None
    candidate_id: str | None
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "role": self.role,
            "path": self.path,
            "sha256": self.sha256,
            "candidate_id": self.candidate_id,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> RequiredInput:
        checked = _exact_keys(
            payload,
            {"kind", "role", "path", "sha256", "candidate_id", "status"},
            "required input entry",
        )
        return cls(
            kind=checked["kind"],
            role=checked["role"],
            path=checked["path"],
            sha256=checked["sha256"],
            candidate_id=checked["candidate_id"],
            status=checked["status"],
        )


@dataclass(frozen=True, slots=True)
class PreparationRequestDescriptor:
    contract: str
    status: str
    execution_status: str
    target_id: str
    candidate_set_sha256: str
    selection_sha256: str
    selection_file_sha256: str
    population_rows_sha256: str
    candidates: tuple[CandidateRequestEntry, ...]
    required_inputs: tuple[RequiredInput, ...]
    refusal_reasons: tuple[str, ...]
    evaluator_budget_used: int
    evaluator_calls_allowed: int
    evaluator_global_calls_at_authoring: int
    evaluator_global_calls_after_contract: int
    file_loading: bool
    molecule_preparation_executed: bool
    scorer_called: bool
    approval_required: bool
    region: str = "static-dry-run"

    @property
    def sha_fields(self) -> dict[str, Any]:
        return {
            "candidate_set_sha256": self.candidate_set_sha256,
            "selection_sha256": self.selection_sha256,
            "selection_file_sha256": self.selection_file_sha256,
            "population_rows_sha256": self.population_rows_sha256,
            "reference_mapping_sha256": REFERENCE_MAPPING_SHA256,
            "reference_ligand_key": REFERENCE_LIGAND_KEY,
            "frame_complex_sha256": FRAME_COMPLEX_SHA256,
            "frame_freeze_sha256": FRAME_FREEZE_SHA256,
            "rev7_rows_sha256": REV7_ROWS_SHA256,
            "rev7_mapping_sha256_by_candidate": {
                candidate.candidate_id: candidate.rev7_mapping_sha256
                for candidate in self.candidates
            },
            "casf_file_sha256_by_candidate": {
                candidate.candidate_id: candidate.casf_file_sha256
                for candidate in self.candidates
            },
            "expected_heavy_atom_count": EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT,
            "expected_hydrogen_atom_count": EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT,
            "expected_total_atom_count": EXPECTED_CANDIDATE_ATOM_COUNT,
            "expected_net_charge": EXPECTED_NET_CHARGE,
            "preparation_policy": DEFAULT_PREPARATION_POLICY,
            "rev7_proposal_sha256_required": False,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "status": self.status,
            "execution_status": self.execution_status,
            "target_id": self.target_id,
            "candidate_set_sha256": self.candidate_set_sha256,
            "selection_sha256": self.selection_sha256,
            "selection_file_sha256": self.selection_file_sha256,
            "population_rows_sha256": self.population_rows_sha256,
            "candidates": [candidate.to_dict() for candidate in self.candidates],
            "required_inputs": [item.to_dict() for item in self.required_inputs],
            "refusal_reasons": list(self.refusal_reasons),
            "sha_fields": self.sha_fields,
            "evaluator_budget_used": self.evaluator_budget_used,
            "evaluator_calls_allowed": self.evaluator_calls_allowed,
            "evaluator_global_calls_at_authoring": self.evaluator_global_calls_at_authoring,
            "evaluator_global_calls_after_contract": self.evaluator_global_calls_after_contract,
            "file_loading": self.file_loading,
            "molecule_preparation_executed": self.molecule_preparation_executed,
            "scorer_called": self.scorer_called,
            "approval_required": self.approval_required,
            "region": self.region,
        }

    def to_json(self) -> str:
        return _canonical_json(self.to_dict())

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> PreparationRequestDescriptor:
        expected = {
            "contract",
            "status",
            "execution_status",
            "target_id",
            "candidate_set_sha256",
            "selection_sha256",
            "selection_file_sha256",
            "population_rows_sha256",
            "candidates",
            "required_inputs",
            "refusal_reasons",
            "sha_fields",
            "evaluator_budget_used",
            "evaluator_calls_allowed",
            "evaluator_global_calls_at_authoring",
            "evaluator_global_calls_after_contract",
            "file_loading",
            "molecule_preparation_executed",
            "scorer_called",
            "approval_required",
            "region",
        }
        checked = _exact_keys(payload, expected, "preparation request descriptor")
        candidates = tuple(
            CandidateRequestEntry.from_dict(item) for item in checked["candidates"]
        )
        required_inputs = tuple(
            RequiredInput.from_dict(item) for item in checked["required_inputs"]
        )
        refusal_reasons = tuple(checked["refusal_reasons"])
        descriptor = cls(
            contract=checked["contract"],
            status=checked["status"],
            execution_status=checked["execution_status"],
            target_id=checked["target_id"],
            candidate_set_sha256=checked["candidate_set_sha256"],
            selection_sha256=checked["selection_sha256"],
            selection_file_sha256=checked["selection_file_sha256"],
            population_rows_sha256=checked["population_rows_sha256"],
            candidates=candidates,
            required_inputs=required_inputs,
            refusal_reasons=refusal_reasons,
            evaluator_budget_used=checked["evaluator_budget_used"],
            evaluator_calls_allowed=checked["evaluator_calls_allowed"],
            evaluator_global_calls_at_authoring=checked[
                "evaluator_global_calls_at_authoring"
            ],
            evaluator_global_calls_after_contract=checked[
                "evaluator_global_calls_after_contract"
            ],
            file_loading=checked["file_loading"],
            molecule_preparation_executed=checked["molecule_preparation_executed"],
            scorer_called=checked["scorer_called"],
            approval_required=checked["approval_required"],
            region=checked["region"],
        )
        if descriptor.to_dict() != dict(payload):
            raise PreparationError(
                INVALID_FIELD, "preparation request payload is not canonical"
            )
        return descriptor

    @classmethod
    def from_json(cls, text: str) -> PreparationRequestDescriptor:
        if not isinstance(text, str):
            raise PreparationError(INVALID_FIELD, "JSON payload must be a string")
        try:
            payload = json.loads(text)
        except Exception as exc:
            raise PreparationError(INVALID_FIELD, f"invalid JSON: {exc}") from exc
        if not isinstance(payload, Mapping):
            raise PreparationError(
                INVALID_FIELD, "request payload must be a JSON object"
            )
        return cls.from_dict(payload)


def preflight_preparation_request(
    *, candidate_set: ApprovedCandidateSet | None = None
) -> PreparationRequestDescriptor:
    """Build the HOLD/PENDING_APPROVAL request descriptor without file I/O."""

    if candidate_set is None:
        candidate_set = default_approved_candidate_set()
    if not isinstance(candidate_set, ApprovedCandidateSet):
        raise PreparationError(
            INVALID_FIELD, "candidate_set must be an ApprovedCandidateSet"
        )
    candidates = tuple(
        CandidateRequestEntry(
            candidate_id=pin.candidate_id,
            rev7_mapping_sha256=pin.rev7_mapping_sha256,
            casf_file_sha256=pin.casf_file_sha256 or "",
            heavy_atom_count=pin.heavy_atom_count,
            expected_hydrogen_atom_count=EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT,
            expected_total_atom_count=EXPECTED_CANDIDATE_ATOM_COUNT,
            preparation_policy=DEFAULT_PREPARATION_POLICY,
            action="CONVERT_APPROVED_CASF_CANDIDATE_TO_LIGAND_SYSTEM",
            status="HOLD_REAL_INPUT_LOADING",
        )
        for pin in candidate_set.pins
    )
    required_inputs: list[RequiredInput] = [
        RequiredInput(
            kind="approved_selection",
            role="selection_contract",
            path=SELECTION_PATH,
            sha256=SELECTION_FILE_SHA256,
            candidate_id=None,
            status="STATIC_PINNED_NOT_RELOADED",
        ),
        RequiredInput(
            kind="rev7_population_rows",
            role="population_manifest",
            path=POPULATION_ROWS_PATH,
            sha256=POPULATION_ROWS_SHA256,
            candidate_id=None,
            status="STATIC_PINNED_NOT_RELOADED",
        ),
        RequiredInput(
            kind="rev7_rows",
            role="candidate_reference_rows",
            path=REV7_ROWS_PATH,
            sha256=REV7_ROWS_SHA256,
            candidate_id=None,
            status="REQUIRED_FOR_APPROVAL",
        ),
    ]
    for candidate_id in APPROVED_CANDIDATE_IDS:
        required_inputs.append(
            RequiredInput(
                kind="casf_candidate_input",
                role="explicit_hydrogen_ligand_input",
                path=None,
                sha256=FROZEN_CASF_FILE_SHA256[candidate_id],
                candidate_id=candidate_id,
                status="REQUIRED_FOR_APPROVAL",
            )
        )
    required_inputs.extend(
        [
            RequiredInput(
                kind="common_receptor_atom_universe",
                role="receptor_and_pocket",
                path=None,
                sha256=FRAME_COMPLEX_SHA256,
                candidate_id=None,
                status="HOLD_REAL_INPUT_LOADING",
            ),
            RequiredInput(
                kind="reference_ligand",
                role="reference_ligand_and_frame",
                path=None,
                sha256=REFERENCE_MAPPING_SHA256,
                candidate_id=None,
                status="HOLD_REAL_INPUT_LOADING",
            ),
            RequiredInput(
                kind="preparation_approval",
                role="real_input_and_preparation_authorization",
                path=None,
                sha256=None,
                candidate_id=None,
                status="REQUIRED",
            ),
        ]
    )
    refusal_reasons: list[str] = [
        "REAL_1GPK_INPUT_LOADING_HOLD",
        "REAL_MOLECULE_PREPARATION_HOLD",
        "EVALUATOR_CALLS_NOT_AUTHORIZED_THIS_CONTRACT",
        "PREPARATION_APPROVAL_MISSING",
    ]
    return PreparationRequestDescriptor(
        contract=REQUEST_CONTRACT,
        status=REQUEST_STATUS,
        execution_status=EXECUTION_STATUS,
        target_id=TARGET_ID,
        candidate_set_sha256=candidate_set.candidate_set_sha256,
        selection_sha256=candidate_set.selection_sha256,
        selection_file_sha256=candidate_set.selection_file_sha256,
        population_rows_sha256=POPULATION_ROWS_SHA256,
        candidates=candidates,
        required_inputs=tuple(required_inputs),
        refusal_reasons=tuple(refusal_reasons),
        evaluator_budget_used=EVALUATOR_CALLS_THIS_CONTRACT,
        evaluator_calls_allowed=EVALUATOR_CALLS_ALLOWED,
        evaluator_global_calls_at_authoring=EVALUATOR_GLOBAL_CALLS_AT_AUTHORING,
        evaluator_global_calls_after_contract=EVALUATOR_GLOBAL_CALLS_AT_AUTHORING,
        file_loading=False,
        molecule_preparation_executed=False,
        scorer_called=False,
        approval_required=True,
    )
