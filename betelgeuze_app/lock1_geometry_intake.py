#!/usr/bin/env python3
"""Stage 2.8.0 W3 offline Lock-1 geometry intake gate v2 and multitarget controls.

Part A implements the W3 geometry intake gate
``stage265_w3_expansion_49_geometry_intake_v2``: 21 required checks
(RCPT-01..RCPT-21) and 22 fail-closed codes, all enforced by real logic.

Part B implements an offline multitarget geometry control evaluator using the
W1 preregistered operational seed set ``annex_pose_score_seed_set_v1`` and
variable observed candidate denominators (m, v). It computes RMSD-free
geometry descriptors (heavy-atom centroid distances and internal pairwise
distance signatures), preserves invalid candidates in the ledger, and records
non-independence, clustering order dependence and 3.0 A filter prohibitions.

Pure Python standard library only. No network, no real structure/model access,
no reference ligand or sealed truth access, no RMSD computation and no
sealing execution. No local absolute paths are hard-coded.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from typing import Any, Iterable, Mapping, Sequence

INTAKE_GATE_ID = "stage265_w3_expansion_49_geometry_intake_v2"
INTAKE_SCHEMA_ID = "betelgeuze.stage2_6_5.w3.expansion_49_geometry_intake_spec/2.0.0"
MULTITARGET_PROTOCOL_SCHEMA_ID = "betelgeuze.stage2_6_5.w3.multitarget_geometry_control_protocol/2.0.0"
RESULT_SCHEMA_ID = "betelgeuze.stage2_8_0.w3.lock1_geometry_intake_results/1.0.0"

REQUIRED_CHECKS_21 = (
    "RCPT-01_required_fields",
    "RCPT-02_unique_ids",
    "RCPT-03_exposure_token_exclusion",
    "RCPT-04_receptor_heavy_atom_parse",
    "RCPT-05_ligand_heavy_atom_parse",
    "RCPT-06_altloc_highest_occupancy",
    "RCPT-07_element_order_match",
    "RCPT-08_coordinate_finiteness_and_dimension",
    "RCPT-09_atom_count_match",
    "RCPT-10_format_rounding_tolerance",
    "RCPT-11_contact_definition_inclusive_le_4_0",
    "RCPT-12_distance_bins_recording_only",
    "RCPT-13_cluster_representative_integrity",
    "RCPT-14_invalid_candidate_ledger_retention",
    "RCPT-15_continuous_metrics_order_invariance",
    "RCPT-16_pair_non_independence_disclosure",
    "RCPT-17_no_reference_or_rmsd_evidence",
    "RCPT-18_non_sealing_attestation",
    "RCPT-19_w1_plan_interface_fields",
    "RCPT-20_path_b_exposure_exclusion",
    "RCPT-21_variable_denominator_no_coercion",
)

FAIL_CLOSED_CODES_22 = (
    "INTAKE_MISSING_REQUIRED_FIELD",
    "INTAKE_DUPLICATE_ID",
    "INTAKE_FORBIDDEN_EXPOSURE_TOKEN",
    "INTAKE_MALFORMED_PDB_RECORD",
    "INTAKE_MALFORMED_LIGAND_RECORD",
    "INTAKE_ALTLOC_OCCUPANCY_TIE",
    "INTAKE_ELEMENT_ORDER_MISMATCH",
    "INTAKE_NONFINITE_COORDINATE",
    "INTAKE_WRONG_DIMENSION",
    "INTAKE_WRONG_ATOM_COUNT",
    "INTAKE_ROUNDING_TOLERANCE_EXCEEDED",
    "INTAKE_CONTACT_DEFINITION_VIOLATION",
    "INTAKE_THREE_ANGSTROM_FILTER_PROHIBITED",
    "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
    "INTAKE_INVALID_LEDGER_VIOLATION",
    "INTAKE_ORDER_SEMANTICS_VIOLATION",
    "INTAKE_PAIR_INDEPENDENCE_VIOLATION",
    "INTAKE_REFERENCE_OR_RMSD_ACCESS_VIOLATION",
    "INTAKE_NON_SEALING_ATTESTATION_VIOLATION",
    "INTAKE_W1_INTERFACE_MISMATCH",
    "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED",
    "INVALID_CANDIDATE_DENOMINATOR_COERCION",
)

CHECK_TO_FAILURE_CODES = {
    "RCPT-01_required_fields": ("INTAKE_MISSING_REQUIRED_FIELD",),
    "RCPT-02_unique_ids": ("INTAKE_DUPLICATE_ID",),
    "RCPT-03_exposure_token_exclusion": ("INTAKE_FORBIDDEN_EXPOSURE_TOKEN",),
    "RCPT-04_receptor_heavy_atom_parse": ("INTAKE_MALFORMED_PDB_RECORD",),
    "RCPT-05_ligand_heavy_atom_parse": ("INTAKE_MALFORMED_LIGAND_RECORD",),
    "RCPT-06_altloc_highest_occupancy": ("INTAKE_ALTLOC_OCCUPANCY_TIE",),
    "RCPT-07_element_order_match": ("INTAKE_ELEMENT_ORDER_MISMATCH",),
    "RCPT-08_coordinate_finiteness_and_dimension": (
        "INTAKE_NONFINITE_COORDINATE",
        "INTAKE_WRONG_DIMENSION",
    ),
    "RCPT-09_atom_count_match": ("INTAKE_WRONG_ATOM_COUNT",),
    "RCPT-10_format_rounding_tolerance": ("INTAKE_ROUNDING_TOLERANCE_EXCEEDED",),
    "RCPT-11_contact_definition_inclusive_le_4_0": ("INTAKE_CONTACT_DEFINITION_VIOLATION",),
    "RCPT-12_distance_bins_recording_only": ("INTAKE_THREE_ANGSTROM_FILTER_PROHIBITED",),
    "RCPT-13_cluster_representative_integrity": ("INTAKE_CLUSTER_REPRESENTATIVE_INVALID",),
    "RCPT-14_invalid_candidate_ledger_retention": ("INTAKE_INVALID_LEDGER_VIOLATION",),
    "RCPT-15_continuous_metrics_order_invariance": ("INTAKE_ORDER_SEMANTICS_VIOLATION",),
    "RCPT-16_pair_non_independence_disclosure": ("INTAKE_PAIR_INDEPENDENCE_VIOLATION",),
    "RCPT-17_no_reference_or_rmsd_evidence": ("INTAKE_REFERENCE_OR_RMSD_ACCESS_VIOLATION",),
    "RCPT-18_non_sealing_attestation": ("INTAKE_NON_SEALING_ATTESTATION_VIOLATION",),
    "RCPT-19_w1_plan_interface_fields": ("INTAKE_W1_INTERFACE_MISMATCH",),
    "RCPT-20_path_b_exposure_exclusion": ("INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED",),
    "RCPT-21_variable_denominator_no_coercion": ("INVALID_CANDIDATE_DENOMINATOR_COERCION",),
}

REQUIRED_PACKAGE_FIELDS = (
    "intake_gate_id",
    "cluster_id",
    "representative_pdb_id",
    "cluster_member_pdb_ids",
    "cluster_member_count",
    "representative_selection_rule",
    "candidate_id",
    "pdb_id",
    "ligand_atoms",
    "coordinates",
    "receptor_atoms",
    "receptor_pdb_records",
    "ligand_element_order",
    "pdb_coordinates",
    "sdf_coordinates",
    "contact_definition",
    "ledger_rows",
    "invalid_candidate_ids",
    "selected_candidate_ids",
    "pair_non_independence_disclosed",
    "continuous_metrics_order_invariant",
    "clusterings_primary",
    "reference_ligand_access_count",
    "new_rmsd_computation_count",
    "three_angstrom_filter_used",
    "w1_plan_linkage",
    "observed_candidate_ids",
    "total_candidate_count",
    "valid_candidate_count",
    "invalid_candidate_count",
    "total_pair_count",
    "valid_pair_count",
    "coercion_to_32_30_2_performed",
    "path_b_exposed",
    "path_b_exposed_cluster_ids",
    "non_sealing_attestation",
)

NON_SEALING_ATTESTATION = {
    "required_fields": {
        "lock1_sealing_allowed": False,
        "vault_sealed": False,
        "locked_v1_exists": False,
        "real_execution_authorized": False,
        "network_download_allowed": False,
        "claim_flags": {
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "scientific_validity_green": False,
            "product_qualified": False,
        },
    },
    "attestation_status": "NON_SEALING_OFFLINE_INTAKE_ONLY",
    "attestation_statement": (
        "Geometry intake audit is an offline non-sealing prerequisite. Passing "
        "intake checks does not seal Lock-1, does not create locked_v1, does not "
        "authorize real execution, does not grant product/claim status, and does "
        "not substitute for the remaining sealing gates."
    ),
    "sealing_remaining_gates": [
        "150 independent clusters reached (currently 101, shortfall 49; reaching 150 alone is not sufficient)",
        "full leakage-channel re-audit and zero unresolved overlap",
        "sealed truth manifest locked_v1 present and vault_sealed true via separate owner authorization",
        "explicit owner sealing approval and protocol amendment digest sign-off",
        "G4/G6/R4.1 status reconciled only as explicitly authorized; G4 affinity and R4.1 remain BLOCKED",
    ],
    "gate_validation_rule": (
        "if any required boolean is not exactly false or any claim flag is not "
        "exactly false, raise INTAKE_NON_SEALING_ATTESTATION_VIOLATION and reject package"
    ),
}

ANNEX_POSE_SCORE_SEED_SET_V1 = (20260101, 20260102, 20260103, 20260104, 20260105)
OPERATIONAL_SEED_SET_ID = "annex_pose_score_seed_set_v1"
SYNTHETIC_VERIFICATION_ONLY_SEEDS = (9001, 9002, 9003, 9004, 9005)

CONTACT_LE_4_0_A = 4.0
DISTANCE_LT_2_0_A = 2.0
DISTANCE_LT_2_5_A = 2.5
DISTANCE_LT_3_0_A = 3.0
TOP_K_REFERENCE = 5
PDB_ROUNDING_TOLERANCE_A = 0.0005
SDF_ROUNDING_TOLERANCE_A = 0.00005
ROUNDING_EPSILON_A = 1e-9
REPRESENTATIVE_SELECTION_RULE = "frozen_cluster_inventory_representative_pdb_id"
EXPECTED_EXPOSURE_TOKEN_PATTERN = re.compile(r"4PCI|2NJ", re.IGNORECASE)
STRICT_LESS_CONTACT_PATTERN = re.compile(r"<\s*4\.0")


class IntakeGateFailure(ValueError):
    """Fail-closed intake gate rejection carrying exact check and code IDs."""

    def __init__(self, code: str, check_id: str, message: str) -> None:
        if code not in FAIL_CLOSED_CODES_22:
            raise ValueError(f"unknown fail-closed code: {code}")
        if check_id not in REQUIRED_CHECKS_21:
            raise ValueError(f"unknown check id: {check_id}")
        super().__init__(f"{code} [{check_id}]: {message}")
        self.code = code
        self.check_id = check_id
        self.message = message

    def to_receipt(self) -> dict[str, Any]:
        return {
            "status": "REJECTED_FAIL_CLOSED",
            "intake_gate_id": INTAKE_GATE_ID,
            "fail_closed_codes": [self.code],
            "failed_check_ids": [self.check_id],
            "no_normal_output_emitted": True,
            "message": self.message,
            "non_sealing_attestation": copy.deepcopy(NON_SEALING_ATTESTATION),
            "reference_ligand_access_count": 0,
            "network_access_count": 0,
            "new_rmsd_computation_count": 0,
        }


class GeometryControlError(ValueError):
    """Fail-closed multitarget geometry control error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class IntakeGateFailureError(IntakeGateFailure):
    """Backward-friendly alias name kept for callers."""


# ---------------------------------------------------------------------------
# Small utility and geometry helpers
# ---------------------------------------------------------------------------


def _fail(code: str, check_id: str, message: str) -> None:
    raise IntakeGateFailure(code, check_id, message)


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_strict_int(value: Any) -> bool:
    """Return True only for exact built-in int values (rejects bool/float)."""
    return type(value) is int


def _normalize_element(value: Any) -> str:
    """Single centralized element normalization: strip whitespace and uppercase."""
    return str(value).strip().upper()


def _canonical_coordinate_float(value: Any) -> float:
    """Return exact finite float coordinate with negative zero normalized to 0.0."""
    coordinate = float(value)
    if not math.isfinite(coordinate):
        raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", "non-finite coordinate in geometry digest")
    return 0.0 if coordinate == 0.0 else coordinate


def _canonical_json_sha256(obj: Any) -> str:
    text = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _dist3(a: Sequence[float], b: Sequence[float]) -> float:
    dx = float(a[0]) - float(b[0])
    dy = float(a[1]) - float(b[1])
    dz = float(a[2]) - float(b[2])
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _classify_distance(distance_A: float) -> dict[str, bool]:
    value = float(distance_A)
    return {
        "lt_2_0": value < DISTANCE_LT_2_0_A,
        "lt_2_5": value < DISTANCE_LT_2_5_A,
        "lt_3_0": value < DISTANCE_LT_3_0_A,
        "le_4_0": value <= CONTACT_LE_4_0_A,
    }


def _contact_jaccard(set_a: Iterable[str], set_b: Iterable[str]) -> float:
    a = set(set_a)
    b = set(set_b)
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def _shape_signature(heavy_coords: Sequence[Sequence[float]]) -> list[float]:
    count = len(heavy_coords)
    if count < 2:
        raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", "at least 2 heavy atoms required")
    return [_dist3(heavy_coords[i], heavy_coords[j]) for i in range(count) for j in range(i + 1, count)]


def _shape_delta(sig_a: Sequence[float], sig_b: Sequence[float]) -> float:
    if len(sig_a) != len(sig_b) or not sig_a:
        raise GeometryControlError(
            "INVALID_CANDIDATE_PAYLOAD",
            "candidate heavy-atom counts must match for RMSD-free pairwise geometry",
        )
    return max(abs(float(a) - float(b)) for a, b in zip(sig_a, sig_b))


def _validate_coordinate_row(row: Any, *, check_id: str) -> tuple[float, float, float]:
    if not isinstance(row, (list, tuple)) or len(row) != 3:
        _fail("INTAKE_WRONG_DIMENSION", check_id, "coordinate row must contain exactly 3 values")
    if not all(_is_finite_number(value) for value in row):
        _fail("INTAKE_NONFINITE_COORDINATE", check_id, "coordinate contains non-finite or non-numeric value")
    return (float(row[0]), float(row[1]), float(row[2]))


def _validate_coordinate_matrix(
    coords: Any,
    *,
    expected_rows: int | None = None,
    check_id: str,
    row_count_failure: tuple[str, str] = ("INTAKE_WRONG_ATOM_COUNT", "RCPT-09_atom_count_match"),
) -> list[tuple[float, float, float]]:
    if not isinstance(coords, (list, tuple)):
        _fail("INTAKE_WRONG_DIMENSION", check_id, "coordinates must be a list of 3-vectors")
    if expected_rows is not None and len(coords) != expected_rows:
        code, fail_check = row_count_failure
        _fail(code, fail_check, f"coordinate rows {len(coords)} != expected {expected_rows}")
    return [_validate_coordinate_row(row, check_id=check_id) for row in coords]


# ---------------------------------------------------------------------------
# Part A: geometry intake gate v2
# ---------------------------------------------------------------------------


def _scan_exposure_tokens(obj: Any, path: str = "$") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if EXPECTED_EXPOSURE_TOKEN_PATTERN.search(str(key)):
                hits.append(f"{path}.{key}")
            hits.extend(_scan_exposure_tokens(value, f"{path}.{key}"))
    elif isinstance(obj, (list, tuple)):
        for index, value in enumerate(obj):
            hits.extend(_scan_exposure_tokens(value, f"{path}[{index}]"))
    elif isinstance(obj, str):
        if EXPECTED_EXPOSURE_TOKEN_PATTERN.search(obj):
            hits.append(f"{path}={obj[:120]}")
    return hits


def _parse_pdb_atom_line(line: Any, index: int) -> dict[str, Any]:
    check = "RCPT-04_receptor_heavy_atom_parse"
    if not isinstance(line, str):
        _fail("INTAKE_MALFORMED_PDB_RECORD", check, f"PDB record {index} is not a string")
    if not (line.startswith("ATOM  ") or line.startswith("HETATM")):
        _fail("INTAKE_MALFORMED_PDB_RECORD", check, f"PDB record {index} is not ATOM/HETATM")
    try:
        x = float(line[30:38])
        y = float(line[38:46])
        z = float(line[46:54])
        atom_name = line[12:16].strip()
        altloc = line[16:17]
        residue_name = line[17:20].strip()
        chain = line[21:22]
        residue_number = int(line[22:26])
        insertion_code = line[26:27].strip()
        occupancy_text = line[54:60].strip()
        occupancy = float(occupancy_text) if occupancy_text else 1.0
        element = _normalize_element(line[76:78])
    except (ValueError, IndexError) as exc:
        raise IntakeGateFailure(
            "INTAKE_MALFORMED_PDB_RECORD",
            check,
            f"malformed PDB record {index}",
        ) from exc
    if not atom_name or not residue_name:
        _fail("INTAKE_MALFORMED_PDB_RECORD", check, f"empty atom or residue name at record {index}")
    if not element:
        letters = "".join(ch for ch in atom_name if ch.isalpha())
        element = _normalize_element(letters[0]) if letters else ""
    if not element:
        _fail("INTAKE_MALFORMED_PDB_RECORD", check, f"missing element at record {index}")
    if not all(_is_finite_number(value) for value in (x, y, z, occupancy)):
        _fail("INTAKE_NONFINITE_COORDINATE", check, f"non-finite PDB value at record {index}")
    return {
        "atom_name": atom_name,
        "altloc": altloc,
        "residue_name": residue_name,
        "chain": chain,
        "residue_number": residue_number,
        "insertion_code": insertion_code,
        "occupancy": occupancy,
        "element": element,
        "coordinates": (x, y, z),
        "residue_key": f"{chain}:{residue_name}{residue_number}{insertion_code}",
    }


def parse_receptor_pdb_records(records: Any) -> list[dict[str, Any]]:
    if not isinstance(records, (list, tuple)):
        _fail("INTAKE_MALFORMED_PDB_RECORD", "RCPT-04_receptor_heavy_atom_parse", "receptor_pdb_records must be a list")
    atoms = []
    for index, line in enumerate(records):
        if isinstance(line, str) and not (line.startswith("ATOM  ") or line.startswith("HETATM")):
            # Ignore non-atom annotation lines only if clearly blank/header text without token tricks.
            if not line.strip() or line.startswith(("HEADER", "REMARK", "TER", "END")):
                continue
            _fail(
                "INTAKE_MALFORMED_PDB_RECORD",
                "RCPT-04_receptor_heavy_atom_parse",
                f"unexpected non-atom PDB record {index}",
            )
        atoms.append(_parse_pdb_atom_line(line, index))
    if not atoms:
        _fail("INTAKE_MALFORMED_PDB_RECORD", "RCPT-04_receptor_heavy_atom_parse", "no receptor atom records")
    return atoms


def resolve_altloc_fallback(records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Documented geometry-evaluation fallback: max occupancy, tie blank then alphabetical.

    The new-cluster intake gate itself fails closed on any exact occupancy tie;
    this helper only documents/provides the inherited geometry fallback.
    """
    grouped: dict[tuple[Any, ...], list[Mapping[str, Any]]] = {}
    for atom in records:
        key = (
            atom.get("chain"),
            atom.get("residue_number"),
            atom.get("insertion_code"),
            atom.get("residue_name"),
            atom.get("atom_name"),
        )
        grouped.setdefault(key, []).append(atom)
    selected: list[dict[str, Any]] = []
    for entries in grouped.values():
        ranked = sorted(
            entries,
            key=lambda atom: (
                -float(atom["occupancy"]),
                0 if not str(atom["altloc"]).strip() else 1,
                str(atom["altloc"]).strip(),
            ),
        )
        selected.append(dict(ranked[0]))
    return selected


def select_receptor_heavy_atoms(records: Any) -> dict[str, Any]:
    atoms = parse_receptor_pdb_records(records)
    grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for atom in atoms:
        key = (
            atom["chain"],
            atom["residue_number"],
            atom["insertion_code"],
            atom["residue_name"],
            atom["atom_name"],
        )
        grouped.setdefault(key, []).append(atom)
    selected: list[dict[str, Any]] = []
    altloc_counts: dict[str, int] = {}
    for entries in grouped.values():
        if len(entries) == 1:
            chosen = entries[0]
        else:
            max_occupancy = max(entry["occupancy"] for entry in entries)
            top = [entry for entry in entries if entry["occupancy"] == max_occupancy]
            if len(top) != 1:
                labels = [entry["altloc"] if entry["altloc"].strip() else " " for entry in top]
                _fail(
                    "INTAKE_ALTLOC_OCCUPANCY_TIE",
                    "RCPT-06_altloc_highest_occupancy",
                    f"exact occupancy tie for {entries[0]['residue_key']} {entries[0]['atom_name']}: {labels}",
                )
            chosen = top[0]
        selected.append(chosen)
        label = chosen["altloc"] if chosen["altloc"].strip() else " "
        altloc_counts[label] = altloc_counts.get(label, 0) + 1
    heavy = [atom for atom in selected if _normalize_element(atom["element"]) != "H"]
    if not heavy:
        _fail(
            "INTAKE_MALFORMED_PDB_RECORD",
            "RCPT-04_receptor_heavy_atom_parse",
            "no receptor heavy atoms after hydrogen exclusion",
        )
    return {
        "all_selected_atoms": selected,
        "heavy_atoms": heavy,
        "heavy_count": len(heavy),
        "altloc_selected_counts": dict(sorted(altloc_counts.items())),
    }


def _validate_ligand_atoms_and_coordinates(package: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[tuple[float, float, float]], list[str], list[int]]:
    ligand_atoms = package.get("ligand_atoms")
    if not isinstance(ligand_atoms, list) or not ligand_atoms:
        _fail(
            "INTAKE_MALFORMED_LIGAND_RECORD",
            "RCPT-05_ligand_heavy_atom_parse",
            "ligand_atoms must be a non-empty list",
        )
    elements: list[str] = []
    for index, atom in enumerate(ligand_atoms):
        if not isinstance(atom, Mapping):
            _fail(
                "INTAKE_MALFORMED_LIGAND_RECORD",
                "RCPT-05_ligand_heavy_atom_parse",
                f"ligand atom {index} is not a mapping",
            )
        element = atom.get("element")
        if not isinstance(element, str) or not _normalize_element(element):
            _fail(
                "INTAKE_ELEMENT_ORDER_MISMATCH",
                "RCPT-07_element_order_match",
                f"blank or missing ligand element at atom {index}",
            )
        elements.append(_normalize_element(element))
    heavy_indices = [index for index, element in enumerate(elements) if _normalize_element(element) != "H"]
    if len(heavy_indices) < 2:
        _fail(
            "INTAKE_MALFORMED_LIGAND_RECORD",
            "RCPT-05_ligand_heavy_atom_parse",
            "ligand requires at least 2 heavy atoms",
        )
    element_order = package.get("ligand_element_order")
    if not isinstance(element_order, list) or len(element_order) != len(elements):
        _fail(
            "INTAKE_ELEMENT_ORDER_MISMATCH",
            "RCPT-07_element_order_match",
            "ligand_element_order length does not match ligand_atoms",
        )
    normalized_order = [_normalize_element(element) for element in element_order]
    if normalized_order != elements:
        _fail(
            "INTAKE_ELEMENT_ORDER_MISMATCH",
            "RCPT-07_element_order_match",
            "ligand element order mismatch",
        )
    coordinates = package.get("coordinates")
    if not isinstance(coordinates, (list, tuple)):
        _fail(
            "INTAKE_WRONG_DIMENSION",
            "RCPT-08_coordinate_finiteness_and_dimension",
            "coordinates must be a list",
        )
    if len(coordinates) != len(ligand_atoms):
        _fail(
            "INTAKE_WRONG_ATOM_COUNT",
            "RCPT-09_atom_count_match",
            "ligand coordinate row count does not match ligand_atoms count",
        )
    parsed_coords = []
    for index, row in enumerate(coordinates):
        parsed_coords.append(
            _validate_coordinate_row(row, check_id="RCPT-08_coordinate_finiteness_and_dimension")
        )
    return ligand_atoms, parsed_coords, elements, heavy_indices


def _validate_serialized_coordinates(
    serialized: Any,
    json_coords: Sequence[Sequence[float]],
    tolerance_A: float,
    label: str,
) -> float:
    if not isinstance(serialized, (list, tuple)) or len(serialized) != len(json_coords):
        _fail(
            "INTAKE_ROUNDING_TOLERANCE_EXCEEDED",
            "RCPT-10_format_rounding_tolerance",
            f"{label} coordinate shape mismatch",
        )
    max_diff = 0.0
    for index, (reference, row) in enumerate(zip(json_coords, serialized)):
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            _fail(
                "INTAKE_ROUNDING_TOLERANCE_EXCEEDED",
                "RCPT-10_format_rounding_tolerance",
                f"{label} row {index} shape mismatch",
            )
        if not all(_is_finite_number(value) for value in row):
            _fail(
                "INTAKE_ROUNDING_TOLERANCE_EXCEEDED",
                "RCPT-10_format_rounding_tolerance",
                f"{label} row {index} non-finite",
            )
        for ref_value, serialized_value in zip(reference, row):
            max_diff = max(max_diff, abs(float(ref_value) - float(serialized_value)))
    if max_diff > tolerance_A + ROUNDING_EPSILON_A:
        _fail(
            "INTAKE_ROUNDING_TOLERANCE_EXCEEDED",
            "RCPT-10_format_rounding_tolerance",
            f"{label} max coordinate difference {max_diff} exceeds tolerance {tolerance_A + ROUNDING_EPSILON_A}",
        )
    return max_diff


def _validate_attestation(attestation: Any, *, check_id: str) -> dict[str, Any]:
    if not isinstance(attestation, Mapping):
        _fail(
            "INTAKE_NON_SEALING_ATTESTATION_VIOLATION",
            check_id,
            "non_sealing_attestation must be a mapping",
        )
    required = attestation.get("required_fields")
    if isinstance(required, Mapping):
        flat = required
    else:
        flat = attestation
    if attestation.get("attestation_status") != "NON_SEALING_OFFLINE_INTAKE_ONLY":
        _fail(
            "INTAKE_NON_SEALING_ATTESTATION_VIOLATION",
            check_id,
            "attestation_status must be NON_SEALING_OFFLINE_INTAKE_ONLY",
        )
    for key in (
        "lock1_sealing_allowed",
        "vault_sealed",
        "locked_v1_exists",
        "real_execution_authorized",
        "network_download_allowed",
    ):
        if flat.get(key) is not False:
            _fail(
                "INTAKE_NON_SEALING_ATTESTATION_VIOLATION",
                check_id,
                f"{key} must be exactly false",
            )
    claim_flags = flat.get("claim_flags")
    required_claim_flags = {
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    }
    if not isinstance(claim_flags, Mapping) or set(claim_flags.keys()) != required_claim_flags:
        _fail(
            "INTAKE_NON_SEALING_ATTESTATION_VIOLATION",
            check_id,
            "claim_flags mapping incomplete or malformed",
        )
    if any(value is not False for value in claim_flags.values()):
        _fail(
            "INTAKE_NON_SEALING_ATTESTATION_VIOLATION",
            check_id,
            "all claim_flags must be exactly false",
        )
    return copy.deepcopy(dict(attestation))


def _validate_w1_linkage(linkage: Any) -> dict[str, Any]:
    check = "RCPT-19_w1_plan_interface_fields"
    if not isinstance(linkage, Mapping):
        _fail("INTAKE_W1_INTERFACE_MISMATCH", check, "w1_plan_linkage must be a mapping")
    required_keys = (
        "intake_gate_id",
        "required_checks",
        "fail_closed_codes",
        "non_sealing_attestation",
    )
    for key in required_keys:
        if key not in linkage or linkage[key] in (None, "", [], {}):
            _fail("INTAKE_W1_INTERFACE_MISMATCH", check, f"missing w1_plan_linkage key: {key}")
    if linkage.get("intake_gate_id") != INTAKE_GATE_ID:
        _fail("INTAKE_W1_INTERFACE_MISMATCH", check, "w1 intake_gate_id mismatch")
    if list(linkage.get("required_checks", [])) != list(REQUIRED_CHECKS_21):
        _fail("INTAKE_W1_INTERFACE_MISMATCH", check, "w1 required_checks list mismatch")
    if list(linkage.get("fail_closed_codes", [])) != list(FAIL_CLOSED_CODES_22):
        _fail("INTAKE_W1_INTERFACE_MISMATCH", check, "w1 fail_closed_codes list mismatch")
    _validate_attestation(linkage.get("non_sealing_attestation"), check_id=check)
    return {
        "intake_gate_id": linkage["intake_gate_id"],
        "required_checks": list(linkage["required_checks"]),
        "fail_closed_codes": list(linkage["fail_closed_codes"]),
        "non_sealing_attestation": copy.deepcopy(linkage["non_sealing_attestation"]),
    }


def compute_variable_denominator(ledger_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Compute observed variable (m, v) denominator and pair counts."""
    if not isinstance(ledger_rows, (list, tuple)) or not ledger_rows:
        raise GeometryControlError("INVALID_CANDIDATE_DENOMINATOR_COERCION", "ledger_rows must be non-empty")
    seen: set[str] = set()
    valid_count = 0
    for row in ledger_rows:
        candidate_id = row.get("candidate_id") if isinstance(row, Mapping) else None
        valid = row.get("valid") if isinstance(row, Mapping) else None
        if not isinstance(candidate_id, str) or not candidate_id or not isinstance(valid, bool):
            raise GeometryControlError("INVALID_CANDIDATE_DENOMINATOR_COERCION", "malformed ledger row")
        if candidate_id in seen:
            raise GeometryControlError("INVALID_CANDIDATE_DENOMINATOR_COERCION", "duplicate ledger candidate_id")
        seen.add(candidate_id)
        if valid:
            valid_count += 1
    m = len(ledger_rows)
    v = valid_count
    if m > 32 or v < 0 or v > m:
        raise GeometryControlError(
            "INVALID_CANDIDATE_DENOMINATOR_COERCION",
            f"observed denominator out of bounds: m={m}, v={v}",
        )
    invalid = m - v
    total_pair_count = m * (m - 1) // 2
    valid_pair_count = v * (v - 1) // 2
    if v == 0:
        status = "BLOCKED_NO_VALID_CANDIDATES"
        codes = ["no_valid_candidates"]
    elif v < TOP_K_REFERENCE:
        status = "BLOCKED_CANDIDATE_POOL_SHORTFALL"
        codes = ["candidate_pool_shortfall"]
    else:
        status = "OK"
        codes = []
    return {
        "total_candidate_count": m,
        "valid_candidate_count": v,
        "invalid_candidate_count": invalid,
        "total_pair_count": total_pair_count,
        "valid_pair_count": valid_pair_count,
        "ledger_rows_retained": m,
        "invalid_rows_retained": invalid,
        "status": status,
        "fail_closed_codes": codes,
        "top_k_reference": TOP_K_REFERENCE,
        "forbid_coercing_observed_denominator_to_32_30_2": True,
        "denominator_coercion_fail_closed_code": "INVALID_CANDIDATE_DENOMINATOR_COERCION",
    }


def validate_declared_denominator(
    observed_candidate_ids: Sequence[str],
    ledger_rows: Sequence[Mapping[str, Any]],
    declared: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if len(set(observed_candidate_ids)) != len(observed_candidate_ids):
        raise GeometryControlError("INVALID_CANDIDATE_DENOMINATOR_COERCION", "duplicate observed_candidate_ids")
    ledger_ids = [row.get("candidate_id") for row in ledger_rows]
    if set(ledger_ids) != set(observed_candidate_ids) or len(ledger_ids) != len(observed_candidate_ids):
        raise GeometryControlError(
            "INVALID_CANDIDATE_DENOMINATOR_COERCION",
            "ledger candidate IDs differ from observed_candidate_ids (deletion or padding detected)",
        )
    record = compute_variable_denominator(ledger_rows)
    if declared is None:
        return record
    if not isinstance(declared, Mapping):
        raise GeometryControlError("INVALID_CANDIDATE_DENOMINATOR_COERCION", "declared denominator must be mapping")
    aliases = {
        "total_candidate_count": ("total_candidate_count", "m", "candidate_count"),
        "valid_candidate_count": ("valid_candidate_count", "v"),
        "invalid_candidate_count": ("invalid_candidate_count", "invalid_count", "invalid"),
        "total_pair_count": ("total_pair_count", "all_pair_count"),
        "valid_pair_count": ("valid_pair_count",),
    }
    for key, names in aliases.items():
        for name in names:
            if name in declared:
                value = declared[name]
                if not _is_strict_int(value):
                    raise GeometryControlError(
                        "INVALID_CANDIDATE_DENOMINATOR_COERCION",
                        f"declared integer denominator field {name} must be strict int, got {type(value).__name__}",
                    )
                if value != record[key]:
                    raise GeometryControlError(
                        "INVALID_CANDIDATE_DENOMINATOR_COERCION",
                        f"declared {name}={value!r} differs from observed {record[key]}",
                    )
    if "coercion_to_32_30_2_performed" in declared:
        coercion_flag = declared["coercion_to_32_30_2_performed"]
        if type(coercion_flag) is not bool or coercion_flag is not False:
            raise GeometryControlError(
                "INVALID_CANDIDATE_DENOMINATOR_COERCION",
                "coercion_to_32_30_2_performed must be exact bool false",
            )
    return record


def validate_selected_candidate_ids(
    selected_candidate_ids: Any,
    ledger_rows: Sequence[Mapping[str, Any]],
) -> list[str]:
    """Validate selected_candidate_ids against valid candidate ledger IDs.

    Accepts only list/tuple of non-empty unique string IDs where every ID
    exists in the candidate ledger with valid=True. Raises GeometryControlError
    fail-closed for str/bytes/dict input, duplicates, unknown or invalid IDs.
    """
    if isinstance(selected_candidate_ids, (str, bytes, dict, set, frozenset)) or not isinstance(
        selected_candidate_ids, (list, tuple)
    ):
        raise GeometryControlError(
            "INVALID_SELECTED_CANDIDATE_IDS",
            "selected_candidate_ids must be a list or tuple of non-empty strings",
        )
    valid_ledger_ids: set[str] = set()
    all_ledger_ids: set[str] = set()
    for row in ledger_rows:
        if not isinstance(row, Mapping):
            raise GeometryControlError(
                "INVALID_SELECTED_CANDIDATE_IDS",
                "ledger row malformed while validating selected_candidate_ids",
            )
        candidate_id = row.get("candidate_id")
        valid = row.get("valid")
        if isinstance(candidate_id, str) and candidate_id:
            all_ledger_ids.add(candidate_id)
            if valid is True:
                valid_ledger_ids.add(candidate_id)
    selected: list[str] = []
    seen: set[str] = set()
    for item in selected_candidate_ids:
        if not isinstance(item, str) or not item.strip():
            raise GeometryControlError(
                "INVALID_SELECTED_CANDIDATE_IDS",
                "selected_candidate_ids entries must be non-empty strings",
            )
        if item in seen:
            raise GeometryControlError(
                "INVALID_SELECTED_CANDIDATE_IDS",
                f"duplicate selected_candidate_ids entry: {item}",
            )
        if item not in all_ledger_ids:
            raise GeometryControlError(
                "INVALID_SELECTED_CANDIDATE_IDS",
                f"selected_candidate_ids entry absent from ledger: {item}",
            )
        if item not in valid_ledger_ids:
            raise GeometryControlError(
                "INVALID_SELECTED_CANDIDATE_IDS",
                f"selected_candidate_ids entry refers to invalid candidate: {item}",
            )
        seen.add(item)
        selected.append(item)
    return selected


def _validate_geometry_descriptor(
    coords: Sequence[tuple[float, float, float]],
    receptor_heavy: Sequence[Mapping[str, Any]],
    ligand_atoms: Sequence[Mapping[str, Any]],
    normalized_elements: Sequence[str] | None = None,
) -> dict[str, Any]:
    if normalized_elements is None:
        elements = [_normalize_element(atom.get("element", "")) for atom in ligand_atoms]
    else:
        elements = [_normalize_element(element) for element in normalized_elements]
    if len(elements) != len(coords):
        raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", "normalized element/coordinate count mismatch")
    heavy_indices = [index for index, element in enumerate(elements) if _normalize_element(element) != "H"]
    min_distance = math.inf
    counts = {"lt_2_0": 0, "lt_2_5": 0, "lt_3_0": 0, "le_4_0": 0}
    contact_pair_count = 0
    contact_residues: dict[str, dict[str, Any]] = {}
    for ligand_index in heavy_indices:
        ligand_coord = coords[ligand_index]
        for receptor_atom in receptor_heavy:
            distance = _dist3(ligand_coord, receptor_atom["coordinates"])
            if distance < min_distance:
                min_distance = distance
            classification = _classify_distance(distance)
            for key in counts:
                if classification[key]:
                    counts[key] += 1
            if distance <= CONTACT_LE_4_0_A:
                contact_pair_count += 1
                key = str(receptor_atom["residue_key"])
                record = contact_residues.setdefault(
                    key,
                    {"residue_key": key, "min_distance_A": distance, "ligand_heavy_atom_indices": set()},
                )
                record["min_distance_A"] = min(record["min_distance_A"], distance)
                record["ligand_heavy_atom_indices"].add(ligand_index)
    return {
        "lig_rec_min_distance_A": min_distance,
        "pair_count_lt_2_0": counts["lt_2_0"],
        "pair_count_lt_2_5": counts["lt_2_5"],
        "pair_count_lt_3_0": counts["lt_3_0"],
        "pair_count_le_4_0": counts["le_4_0"],
        "contact_pair_count_le_4_0": contact_pair_count,
        "contact_residue_count_le_4_0": len(contact_residues),
        "contact_residue_keys": sorted(contact_residues),
    }


def _build_representative_geometry_record(
    package: Mapping[str, Any],
    ligand_atoms: Sequence[Mapping[str, Any]],
    coordinates: Sequence[tuple[float, float, float]],
    elements: Sequence[str],
    receptor_heavy: Sequence[Mapping[str, Any]],
    altloc_counts: Mapping[str, int],
    pdb_diff: float,
    sdf_diff: float,
) -> dict[str, Any]:
    geometry = _validate_geometry_descriptor(coordinates, receptor_heavy, ligand_atoms, elements)
    heavy_count = len([element for element in elements if _normalize_element(element) != "H"])
    if len(ligand_atoms) != len(coordinates) or len(elements) != len(coordinates):
        raise GeometryControlError(
            "INVALID_CANDIDATE_PAYLOAD",
            "validated ligand atom/coordinate/element counts differ for geometry digest",
        )
    canonical_ligand_atoms = [
        {
            "index": index,
            "element": _normalize_element(elements[index]),
            "coordinates": [
                _canonical_coordinate_float(component) for component in coordinates[index]
            ],
        }
        for index in range(len(ligand_atoms))
    ]
    canonical_receptor_heavy_atoms = [
        {
            "residue_key": str(atom["residue_key"]),
            "atom_name": str(atom.get("atom_name", "")).strip(),
            "element": _normalize_element(atom["element"]),
            "coordinates": [
                _canonical_coordinate_float(component) for component in atom["coordinates"]
            ],
        }
        for atom in receptor_heavy
    ]
    canonical_receptor_heavy_atoms.sort(
        key=lambda atom: (
            atom["residue_key"],
            atom["atom_name"],
            atom["element"],
            tuple(atom["coordinates"]),
        )
    )
    validated_geometry_coordinates_sha256 = _canonical_json_sha256(
        {
            "ligand_atoms": canonical_ligand_atoms,
            "receptor_heavy_atoms": canonical_receptor_heavy_atoms,
        }
    )
    record = {
        "cluster_id": package["cluster_id"],
        "representative_pdb_id": package["representative_pdb_id"],
        "cluster_member_pdb_ids": sorted(str(member) for member in package["cluster_member_pdb_ids"]),
        "cluster_member_count": package["cluster_member_count"],
        "representative_selection_rule": package["representative_selection_rule"],
        "ligand_heavy_atom_count": heavy_count,
        "ligand_hydrogen_excluded_count": len(elements) - heavy_count,
        "receptor_heavy_atom_count": len(receptor_heavy),
        "altloc_selected_counts": dict(sorted(altloc_counts.items())),
        "altloc_tie_records": [],
        "rounding_max_abs_diff_pdb_A": pdb_diff,
        "rounding_max_abs_diff_sdf_A": sdf_diff,
        "contact_definition": "heavy-atom distance <= 4.0 A inclusive",
        "pair_count_lt_2_0": geometry["pair_count_lt_2_0"],
        "pair_count_lt_2_5": geometry["pair_count_lt_2_5"],
        "pair_count_lt_3_0": geometry["pair_count_lt_3_0"],
        "pair_count_le_4_0": geometry["pair_count_le_4_0"],
        "contact_pair_count_le_4_0": geometry["contact_pair_count_le_4_0"],
        "contact_residue_count_le_4_0": geometry["contact_residue_count_le_4_0"],
        "lig_rec_min_distance_A": geometry["lig_rec_min_distance_A"],
        "contact_residue_keys": geometry["contact_residue_keys"],
        "validated_geometry_coordinates_sha256": validated_geometry_coordinates_sha256,
        "continuous_metrics_object": copy.deepcopy(package.get("continuous_metrics_object", {})),
    }
    record["geometry_integrity_sha256"] = _canonical_json_sha256(record)
    return record


def evaluate_geometry_intake_package(
    package: Any,
    *,
    existing_ledger_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Evaluate a +49 expansion geometry intake package (fail-closed).

    Raises IntakeGateFailure carrying exact code and check_id on any failure.
    Returns ADMITTED_NON_SEALING_AUDIT_PASS receipt on success.
    """
    if not isinstance(package, Mapping):
        _fail("INTAKE_MISSING_REQUIRED_FIELD", "RCPT-01_required_fields", "package must be a mapping")
    # RCPT-01 required fields present and non-null.
    for field in REQUIRED_PACKAGE_FIELDS:
        if field not in package or package[field] is None:
            _fail(
                "INTAKE_MISSING_REQUIRED_FIELD",
                "RCPT-01_required_fields",
                f"missing required field: {field}",
            )
    # RCPT-03 exposure token block (case-insensitive recursive scan).
    token_hits = _scan_exposure_tokens(package)
    if token_hits:
        _fail(
            "INTAKE_FORBIDDEN_EXPOSURE_TOKEN",
            "RCPT-03_exposure_token_exclusion",
            f"exposure token detected: {token_hits[:3]}",
        )
    # RCPT-19 W1 interface contract.
    if package.get("intake_gate_id") != INTAKE_GATE_ID:
        _fail(
            "INTAKE_W1_INTERFACE_MISMATCH",
            "RCPT-19_w1_plan_interface_fields",
            "package intake_gate_id mismatch",
        )
    validated_linkage = _validate_w1_linkage(package.get("w1_plan_linkage"))
    # RCPT-18 non-sealing attestation.
    validated_attestation = _validate_attestation(
        package.get("non_sealing_attestation"), check_id="RCPT-18_non_sealing_attestation"
    )
    # RCPT-11 contact definition.
    contact_definition = package.get("contact_definition")
    if not isinstance(contact_definition, str):
        _fail(
            "INTAKE_CONTACT_DEFINITION_VIOLATION",
            "RCPT-11_contact_definition_inclusive_le_4_0",
            "contact_definition must be a string",
        )
    if "<= 4.0" not in contact_definition or STRICT_LESS_CONTACT_PATTERN.search(contact_definition):
        _fail(
            "INTAKE_CONTACT_DEFINITION_VIOLATION",
            "RCPT-11_contact_definition_inclusive_le_4_0",
            "contact_definition must be inclusive heavy-atom distance <= 4.0 A",
        )
    # RCPT-12 3.0 A filter prohibition.
    if package.get("three_angstrom_filter_used") is not False:
        _fail(
            "INTAKE_THREE_ANGSTROM_FILTER_PROHIBITED",
            "RCPT-12_distance_bins_recording_only",
            "three_angstrom_filter_used must be false; bins are recording-only",
        )
    # RCPT-15 order semantics.
    if package.get("continuous_metrics_order_invariant") is not True or package.get("clusterings_primary") is not False:
        _fail(
            "INTAKE_ORDER_SEMANTICS_VIOLATION",
            "RCPT-15_continuous_metrics_order_invariance",
            "continuous metrics must be primary/order-invariant and clusterings auxiliary",
        )
    # RCPT-16 pair non-independence disclosure.
    if package.get("pair_non_independence_disclosed") is not True:
        _fail(
            "INTAKE_PAIR_INDEPENDENCE_VIOLATION",
            "RCPT-16_pair_non_independence_disclosure",
            "pair non-independence disclosure required",
        )
    # RCPT-17 no reference ligand/RMSD evidence.
    if (
        not _is_strict_int(package.get("reference_ligand_access_count"))
        or package["reference_ligand_access_count"] != 0
        or not _is_strict_int(package.get("new_rmsd_computation_count"))
        or package["new_rmsd_computation_count"] != 0
    ):
        _fail(
            "INTAKE_REFERENCE_OR_RMSD_ACCESS_VIOLATION",
            "RCPT-17_no_reference_or_rmsd_evidence",
            "reference_ligand_access_count and new_rmsd_computation_count must be 0",
        )
    for forbidden_key in ("reference_ligand_coordinates", "sealed_truth", "reference_rmsd"):
        if forbidden_key in package and package[forbidden_key] not in (None, [], {}):
            _fail(
                "INTAKE_REFERENCE_OR_RMSD_ACCESS_VIOLATION",
                "RCPT-17_no_reference_or_rmsd_evidence",
                f"{forbidden_key} must not be present",
            )
    # RCPT-20 path B exposure exclusion.
    if package.get("path_b_exposed") is not False:
        _fail(
            "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED",
            "RCPT-20_path_b_exposure_exclusion",
            "path_b_exposed must be false for path A unexposed intake",
        )
    exposed_ids = package.get("path_b_exposed_cluster_ids")
    if not isinstance(exposed_ids, list) or not all(isinstance(item, str) for item in exposed_ids):
        _fail(
            "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED",
            "RCPT-20_path_b_exposure_exclusion",
            "path_b_exposed_cluster_ids must be a list of strings",
        )
    exposed_exact = {str(item).strip() for item in exposed_ids}
    exposed_pdb_normalized = {str(item).strip().upper() for item in exposed_ids}
    general_ids = (package.get("cluster_id"), package.get("candidate_id"))
    pdb_identifiers = [package.get("pdb_id"), package.get("representative_pdb_id")]
    members = package.get("cluster_member_pdb_ids")
    if isinstance(members, list):
        pdb_identifiers.extend(members)
    if any(
        isinstance(value, str) and value.strip() in exposed_exact
        for value in general_ids
    ) or any(
        isinstance(value, str) and value.strip().upper() in exposed_pdb_normalized
        for value in pdb_identifiers
    ):
        _fail(
            "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED",
            "RCPT-20_path_b_exposure_exclusion",
            "cluster or candidate has path B diagnostic exposure history",
        )
    # RCPT-02 IDs and uniqueness.
    candidate_id = package.get("candidate_id")
    pdb_id = package.get("pdb_id")
    cluster_id = package.get("cluster_id")
    for label, value in (("candidate_id", candidate_id), ("pdb_id", pdb_id), ("cluster_id", cluster_id)):
        if not isinstance(value, str) or not value.strip():
            _fail("INTAKE_DUPLICATE_ID", "RCPT-02_unique_ids", f"{label} must be a non-empty string")
    existing_items = list(existing_ledger_ids or ())
    existing_exact = {str(item).strip() for item in existing_items}
    existing_pdb_normalized = {str(item).strip().upper() for item in existing_items}
    if (
        pdb_id.strip().upper() in existing_pdb_normalized
        or candidate_id.strip() in existing_exact
        or cluster_id.strip() in existing_exact
    ):
        _fail(
            "INTAKE_DUPLICATE_ID",
            "RCPT-02_unique_ids",
            "candidate/pdb/cluster ID duplicates an existing ledger ID",
        )
    # RCPT-13 cluster representative integrity (structural part).
    if not isinstance(members, list) or not members:
        _fail(
            "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
            "RCPT-13_cluster_representative_integrity",
            "cluster_member_pdb_ids must be a non-empty unique list",
        )
    normalized_members: list[str] = []
    for member in members:
        if not isinstance(member, str) or not member.strip():
            _fail(
                "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
                "RCPT-13_cluster_representative_integrity",
                "cluster_member_pdb_ids entries must be non-empty strings",
            )
        normalized_members.append(member.strip().upper())
    if len(set(members)) != len(members) or len(set(normalized_members)) != len(normalized_members):
        _fail(
            "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
            "RCPT-13_cluster_representative_integrity",
            "cluster_member_pdb_ids must be a non-empty unique list",
        )
    representative_pdb_id = package.get("representative_pdb_id")
    if not isinstance(representative_pdb_id, str) or not representative_pdb_id.strip():
        _fail(
            "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
            "RCPT-13_cluster_representative_integrity",
            "representative_pdb_id must be a non-empty string",
        )
    if representative_pdb_id.strip().upper() not in set(normalized_members):
        _fail(
            "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
            "RCPT-13_cluster_representative_integrity",
            "representative_pdb_id is not a cluster member",
        )
    if not isinstance(pdb_id, str) or pdb_id.strip().upper() != representative_pdb_id.strip().upper():
        _fail(
            "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
            "RCPT-13_cluster_representative_integrity",
            "supplied structure pdb_id does not match declared representative_pdb_id",
        )
    if not _is_strict_int(package.get("cluster_member_count")) or package["cluster_member_count"] != len(members):
        _fail(
            "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
            "RCPT-13_cluster_representative_integrity",
            "cluster_member_count does not match member list",
        )
    if package.get("representative_selection_rule") != REPRESENTATIVE_SELECTION_RULE:
        _fail(
            "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
            "RCPT-13_cluster_representative_integrity",
            "unexpected representative_selection_rule",
        )
    # RCPT-14 ledger and invalid candidate retention (structure/selection first).
    ledger_rows = package.get("ledger_rows")
    if not isinstance(ledger_rows, list) or not ledger_rows:
        _fail(
            "INTAKE_INVALID_LEDGER_VIOLATION",
            "RCPT-14_invalid_candidate_ledger_retention",
            "ledger_rows must be a non-empty list",
        )
    ledger_map: dict[str, bool] = {}
    for index, row in enumerate(ledger_rows):
        if not isinstance(row, Mapping):
            _fail(
                "INTAKE_INVALID_LEDGER_VIOLATION",
                "RCPT-14_invalid_candidate_ledger_retention",
                f"ledger row {index} malformed",
            )
        row_id = row.get("candidate_id")
        row_valid = row.get("valid")
        if not isinstance(row_id, str) or not row_id or not isinstance(row_valid, bool):
            _fail(
                "INTAKE_INVALID_LEDGER_VIOLATION",
                "RCPT-14_invalid_candidate_ledger_retention",
                f"ledger row {index} candidate_id/valid malformed",
            )
        if row_id in ledger_map:
            _fail("INTAKE_DUPLICATE_ID", "RCPT-02_unique_ids", f"duplicate ledger candidate_id: {row_id}")
        ledger_map[row_id] = row_valid
    invalid_ids = package.get("invalid_candidate_ids")
    if not isinstance(invalid_ids, list):
        _fail(
            "INTAKE_INVALID_LEDGER_VIOLATION",
            "RCPT-14_invalid_candidate_ledger_retention",
            "invalid_candidate_ids must be a list",
        )
    try:
        selected_ids = validate_selected_candidate_ids(package.get("selected_candidate_ids"), ledger_rows)
    except GeometryControlError as exc:
        raise IntakeGateFailure(
            "INTAKE_INVALID_LEDGER_VIOLATION",
            "RCPT-14_invalid_candidate_ledger_retention",
            str(exc),
        ) from exc
    ledger_invalid_set = {cid for cid, valid in ledger_map.items() if valid is False}
    if set(invalid_ids) != ledger_invalid_set:
        _fail(
            "INTAKE_INVALID_LEDGER_VIOLATION",
            "RCPT-14_invalid_candidate_ledger_retention",
            "invalid_candidate_ids must exactly match stored valid=false ledger rows",
        )
    for invalid_id in invalid_ids:
        if ledger_map.get(invalid_id) is not False:
            _fail(
                "INTAKE_INVALID_LEDGER_VIOLATION",
                "RCPT-14_invalid_candidate_ledger_retention",
                f"invalid candidate label altered or missing: {invalid_id}",
            )
        if invalid_id in selected_ids:
            _fail(
                "INTAKE_INVALID_LEDGER_VIOLATION",
                "RCPT-14_invalid_candidate_ledger_retention",
                f"invalid candidate entered selected set: {invalid_id}",
            )
    if ledger_map.get(candidate_id) is not True:
        _fail(
            "INTAKE_INVALID_LEDGER_VIOLATION",
            "RCPT-14_invalid_candidate_ledger_retention",
            "candidate_id must be present as valid=true in ledger",
        )
    if candidate_id in selected_ids and ledger_map.get(candidate_id) is not True:
        _fail(
            "INTAKE_INVALID_LEDGER_VIOLATION",
            "RCPT-14_invalid_candidate_ledger_retention",
            "selected candidate must be valid",
        )
    # RCPT-21 variable denominator no coercion.
    observed_ids = package.get("observed_candidate_ids")
    if not isinstance(observed_ids, list) or not observed_ids or not all(isinstance(x, str) for x in observed_ids):
        _fail(
            "INVALID_CANDIDATE_DENOMINATOR_COERCION",
            "RCPT-21_variable_denominator_no_coercion",
            "observed_candidate_ids must be a non-empty string list",
        )
    if package.get("coercion_to_32_30_2_performed") is not False:
        _fail(
            "INVALID_CANDIDATE_DENOMINATOR_COERCION",
            "RCPT-21_variable_denominator_no_coercion",
            "coercion_to_32_30_2_performed must be false",
        )
    declared = {
        "total_candidate_count": package.get("total_candidate_count"),
        "valid_candidate_count": package.get("valid_candidate_count"),
        "invalid_candidate_count": package.get("invalid_candidate_count"),
        "total_pair_count": package.get("total_pair_count"),
        "valid_pair_count": package.get("valid_pair_count"),
    }
    try:
        denominator = validate_declared_denominator(observed_ids, ledger_rows, declared)
    except GeometryControlError as exc:
        raise IntakeGateFailure(
            "INVALID_CANDIDATE_DENOMINATOR_COERCION",
            "RCPT-21_variable_denominator_no_coercion",
            str(exc),
        ) from exc
    # RCPT-05/07/08/09 ligand atom, element, coordinate and count validation.
    ligand_atoms, parsed_coords, elements, _heavy_indices = _validate_ligand_atoms_and_coordinates(package)
    # RCPT-10 format rounding tolerance.
    pdb_diff = _validate_serialized_coordinates(
        package.get("pdb_coordinates"), parsed_coords, PDB_ROUNDING_TOLERANCE_A, "pdb"
    )
    sdf_diff = _validate_serialized_coordinates(
        package.get("sdf_coordinates"), parsed_coords, SDF_ROUNDING_TOLERANCE_A, "sdf"
    )
    # RCPT-04/06 receptor heavy atoms and altloc.
    receptor_result = select_receptor_heavy_atoms(package.get("receptor_pdb_records"))
    receptor_atoms = package.get("receptor_atoms")
    if not isinstance(receptor_atoms, list) or not receptor_atoms:
        _fail(
            "INTAKE_MALFORMED_PDB_RECORD",
            "RCPT-04_receptor_heavy_atom_parse",
            "receptor_atoms must be a non-empty list",
        )
    if len(receptor_atoms) != receptor_result["heavy_count"]:
        _fail(
            "INTAKE_WRONG_ATOM_COUNT",
            "RCPT-09_atom_count_match",
            "receptor_atoms count does not match parsed heavy atom count",
        )
    # RCPT-13 deterministic representative geometry integrity record.
    record = _build_representative_geometry_record(
        package,
        ligand_atoms,
        parsed_coords,
        elements,
        receptor_result["heavy_atoms"],
        receptor_result["altloc_selected_counts"],
        pdb_diff,
        sdf_diff,
    )
    expected_hash = package.get("expected_geometry_integrity_sha256")
    if expected_hash is not None and expected_hash != record["geometry_integrity_sha256"]:
        _fail(
            "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
            "RCPT-13_cluster_representative_integrity",
            "expected_geometry_integrity_sha256 mismatch",
        )
    check_results = [
        {
            "check_id": check_id,
            "passed": True,
            "failure_codes": list(CHECK_TO_FAILURE_CODES[check_id]),
        }
        for check_id in REQUIRED_CHECKS_21
    ]
    return {
        "schema_id": RESULT_SCHEMA_ID,
        "intake_gate_id": INTAKE_GATE_ID,
        "intake_schema_id": INTAKE_SCHEMA_ID,
        "status": "ADMITTED_NON_SEALING_AUDIT_PASS",
        "required_checks_evaluated": list(REQUIRED_CHECKS_21),
        "check_results": check_results,
        "fail_closed_codes_triggered": [],
        "geometry_integrity_sha256": record["geometry_integrity_sha256"],
        "representative_geometry_record": record,
        "denominator_record": denominator,
        "w1_linkage_contract": validated_linkage,
        "non_sealing_attestation": validated_attestation,
        "reference_ligand_access_count": 0,
        "network_access_count": 0,
        "new_rmsd_computation_count": 0,
        "ligand_heavy_atom_count": record["ligand_heavy_atom_count"],
        "receptor_heavy_atom_count": record["receptor_heavy_atom_count"],
        "rounding_max_abs_diff_pdb_A": pdb_diff,
        "rounding_max_abs_diff_sdf_A": sdf_diff,
        "path_b_exposed": False,
        "lock1_sealing_allowed": False,
        "vault_sealed": False,
        "locked_v1_exists": False,
        "real_execution_authorized": False,
        "claim_flags": {
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "scientific_validity_green": False,
            "product_qualified": False,
        },
    }


# ---------------------------------------------------------------------------
# Part B: multitarget geometry controls (offline)
# ---------------------------------------------------------------------------


def _heavy_atom_coordinates(candidate: Mapping[str, Any]) -> list[tuple[float, float, float]]:
    coords = candidate.get("coordinates")
    if not isinstance(coords, (list, tuple)) or len(coords) < 2:
        raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", "candidate requires at least 2 coordinate rows")
    ligand_atoms = candidate.get("ligand_atoms")
    elements = candidate.get("elements")
    if ligand_atoms is not None:
        if not isinstance(ligand_atoms, list) or len(ligand_atoms) != len(coords):
            raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", "ligand_atoms length mismatch")
        heavy_indices = [
            index for index, atom in enumerate(ligand_atoms)
            if not (isinstance(atom, Mapping) and _normalize_element(atom.get("element", "")) == "H")
        ]
    elif elements is not None:
        if not isinstance(elements, list) or len(elements) != len(coords):
            raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", "elements length mismatch")
        heavy_indices = [
            index for index, element in enumerate(elements)
            if _normalize_element(element) != "H"
        ]
    else:
        heavy_indices = list(range(len(coords)))
    parsed = []
    for index, row in enumerate(coords):
        if not isinstance(row, (list, tuple)) or len(row) != 3 or not all(_is_finite_number(value) for value in row):
            raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", f"coordinate row {index} malformed or non-finite")
        parsed.append((float(row[0]), float(row[1]), float(row[2])))
    heavy = [parsed[index] for index in heavy_indices]
    if len(heavy) < 2:
        raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", "candidate requires at least 2 heavy atoms")
    return heavy


def _candidate_descriptor(candidate: Mapping[str, Any]) -> dict[str, Any]:
    candidate_id = candidate.get("candidate_id")
    valid = candidate.get("valid")
    if not isinstance(candidate_id, str) or not candidate_id:
        raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", "candidate_id must be non-empty string")
    if not isinstance(valid, bool):
        raise GeometryControlError("INVALID_CANDIDATE_PAYLOAD", "candidate valid must be boolean")
    heavy = _heavy_atom_coordinates(candidate)
    centroid = (
        sum(coord[0] for coord in heavy) / len(heavy),
        sum(coord[1] for coord in heavy) / len(heavy),
        sum(coord[2] for coord in heavy) / len(heavy),
    )
    signature = _shape_signature(heavy)
    return {
        "candidate_id": candidate_id,
        "valid": valid,
        "heavy_atom_count": len(heavy),
        "centroid_A": list(centroid),
        "shape_signature": signature,
    }


def _normalize_target_runs(target_runs: Any) -> list[dict[str, Any]]:
    if not isinstance(target_runs, (list, tuple)) or not target_runs:
        raise GeometryControlError("INVALID_TARGET_RUN_PAYLOAD", "target_runs must be a non-empty list")
    normalized = []
    for index, run in enumerate(target_runs):
        if not isinstance(run, Mapping):
            raise GeometryControlError("INVALID_TARGET_RUN_PAYLOAD", f"run {index} must be a mapping")
        target_id = run.get("target_id", run.get("cluster_id"))
        if not isinstance(target_id, str) or not target_id:
            raise GeometryControlError("INVALID_TARGET_RUN_PAYLOAD", f"run {index} missing target_id/cluster_id")
        seed = run.get("seed", run.get("seed_value"))
        if not _is_strict_int(seed):
            raise GeometryControlError("INVALID_TARGET_RUN_PAYLOAD", f"run {index} seed must be integer")
        candidates = run.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise GeometryControlError("INVALID_TARGET_RUN_PAYLOAD", f"run {index} candidates must be non-empty list")
        declared_denominator = run.get("declared_denominator", run.get("denominator"))
        if declared_denominator is None:
            top_level_denominator_keys = (
                "total_candidate_count",
                "valid_candidate_count",
                "invalid_candidate_count",
                "total_pair_count",
                "valid_pair_count",
                "candidate_count",
                "m",
                "v",
                "invalid_count",
                "all_pair_count",
                "coercion_to_32_30_2_performed",
            )
            if any(key in run for key in top_level_denominator_keys):
                declared_denominator = {
                    key: run[key] for key in top_level_denominator_keys if key in run
                }
        normalized.append(
            {
                "target_id": target_id,
                "seed": seed,
                "candidates": candidates,
                "declared_denominator": declared_denominator,
                "coercion_to_32_30_2_performed": run.get("coercion_to_32_30_2_performed"),
                "complex_id": run.get("complex_id", target_id),
                "selected_candidate_ids": run.get("selected_candidate_ids"),
                "selected_candidate_ids_provided": "selected_candidate_ids" in run,
            }
        )
    return normalized


def _pairwise_summary(values: Sequence[float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0, "min": None, "median": None, "max": None}
    ordered = sorted(float(value) for value in values)
    return {
        "count": len(ordered),
        "min": ordered[0],
        "median": ordered[len(ordered) // 2] if len(ordered) % 2 == 1 else 0.5 * (ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]),
        "max": ordered[-1],
    }


def evaluate_multitarget_geometry_controls(target_runs: Any) -> dict[str, Any]:
    """Evaluate offline multitarget geometry controls with variable (m, v).

    Each run dict provides target_id/cluster_id, integer seed (must be one of
    ANNEX_POSE_SCORE_SEED_SET_V1) and candidates (candidate_id, valid,
    coordinates[, ligand_atoms/elements]). For every target, all five
    operational seeds must be present exactly once.
    """
    runs = _normalize_target_runs(target_runs)
    seeds_seen = [run["seed"] for run in runs]
    unknown_seeds = [seed for seed in seeds_seen if seed not in ANNEX_POSE_SCORE_SEED_SET_V1]
    if unknown_seeds:
        raise GeometryControlError(
            "INVALID_OPERATIONAL_SEED_SET",
            f"seed(s) outside annex_pose_score_seed_set_v1: {sorted(set(unknown_seeds))}",
        )
    runs_by_target: dict[str, list[dict[str, Any]]] = {}
    for run in runs:
        runs_by_target.setdefault(run["target_id"], []).append(run)
    for target_id, target_run_list in runs_by_target.items():
        target_seeds = [run["seed"] for run in target_run_list]
        if sorted(target_seeds) != list(ANNEX_POSE_SCORE_SEED_SET_V1):
            raise GeometryControlError(
                "INVALID_OPERATIONAL_SEED_SET",
                f"target {target_id} must contain exactly the five operational seeds once each",
            )

    evaluated_runs: list[dict[str, Any]] = []
    total_candidates = 0
    total_valid = 0
    total_invalid = 0
    total_pairs = 0
    total_valid_pairs = 0
    for run in sorted(runs, key=lambda item: (item["target_id"], item["seed"])):
        candidates = run["candidates"]
        if len(candidates) > 32:
            raise GeometryControlError(
                "INVALID_CANDIDATE_DENOMINATOR_COERCION",
                f"total candidates {len(candidates)} exceeds m<=32",
            )
        ledger_rows = []
        descriptors = []
        for candidate in candidates:
            descriptor = _candidate_descriptor(candidate)
            descriptors.append(descriptor)
            ledger_rows.append({"candidate_id": descriptor["candidate_id"], "valid": descriptor["valid"]})
        if run["selected_candidate_ids_provided"]:
            selected_ids = validate_selected_candidate_ids(run["selected_candidate_ids"], ledger_rows)
        else:
            selected_ids = None
        if run["coercion_to_32_30_2_performed"] is True:
            raise GeometryControlError(
                "INVALID_CANDIDATE_DENOMINATOR_COERCION",
                "coercion_to_32_30_2_performed must be false",
            )
        declared = run["declared_denominator"]
        if run.get("coercion_to_32_30_2_performed") is not None and run["coercion_to_32_30_2_performed"] is not False:
            raise GeometryControlError(
                "INVALID_CANDIDATE_DENOMINATOR_COERCION",
                "coercion_to_32_30_2_performed must be false",
            )
        try:
            denominator = validate_declared_denominator(
                [descriptor["candidate_id"] for descriptor in descriptors],
                ledger_rows,
                declared,
            )
        except GeometryControlError:
            raise
        m = denominator["total_candidate_count"]
        v = denominator["valid_candidate_count"]
        # Pairwise RMSD-free geometry descriptors over all m ledger candidates.
        pairwise = []
        centroid_distances = []
        shape_deltas = []
        valid_pair_rows = 0
        for i in range(m):
            for j in range(i + 1, m):
                left = descriptors[i]
                right = descriptors[j]
                centroid_distance = _dist3(left["centroid_A"], right["centroid_A"])
                shape_delta = _shape_delta(left["shape_signature"], right["shape_signature"])
                both_valid = bool(left["valid"] and right["valid"])
                valid_pair_rows += int(both_valid)
                centroid_distances.append(centroid_distance)
                shape_deltas.append(shape_delta)
                pairwise.append(
                    {
                        "candidate_id_a": left["candidate_id"],
                        "candidate_id_b": right["candidate_id"],
                        "valid_a": left["valid"],
                        "valid_b": right["valid"],
                        "centroid_distance_A": centroid_distance,
                        "shape_signature_delta_max_A": shape_delta,
                    }
                )
        if len(pairwise) != m * (m - 1) // 2 or valid_pair_rows != v * (v - 1) // 2:
            raise GeometryControlError(
                "INVALID_CANDIDATE_DENOMINATOR_COERCION",
                "pairwise geometry counts do not match variable denominator formulas",
            )
        ledger_candidates = [
            {
                "candidate_id": descriptor["candidate_id"],
                "valid": descriptor["valid"],
                "heavy_atom_count": descriptor["heavy_atom_count"],
                "centroid_A": descriptor["centroid_A"],
                "shape_signature": descriptor["shape_signature"],
            }
            for descriptor in descriptors
        ]
        invalid_candidates = [descriptor["candidate_id"] for descriptor in descriptors if not descriptor["valid"]]
        evaluated_runs.append(
            {
                "target_id": run["target_id"],
                "complex_id": run["complex_id"],
                "seed": run["seed"],
                "total_candidate_count_m": m,
                "valid_candidate_count_v": v,
                "invalid_candidate_count": m - v,
                "total_pair_count": denominator["total_pair_count"],
                "valid_pair_count": denominator["valid_pair_count"],
                "denominator_status": denominator["status"],
                "denominator_fail_closed_codes": denominator["fail_closed_codes"],
                "invalid_candidates_retained_in_ledger": True,
                "invalid_candidate_ids": invalid_candidates,
                "selected_candidate_ids_provided": run["selected_candidate_ids_provided"],
                "selected_candidate_ids": selected_ids,
                "selected_candidate_ids_validated": run["selected_candidate_ids_provided"],
                "ledger_candidates": ledger_candidates,
                "pairwise_geometry": pairwise,
                "pairwise_geometry_summary": {
                    "pair_count": len(pairwise),
                    "valid_pair_count": valid_pair_rows,
                    "centroid_distance_A": _pairwise_summary(centroid_distances),
                    "shape_signature_delta_max_A": _pairwise_summary(shape_deltas),
                },
                "pairwise_non_independence_warning": True,
                "cluster_partition_order_dependence_warning": True,
                "three_angstrom_hard_filter_prohibited": True,
            }
        )
        total_candidates += m
        total_valid += v
        total_invalid += m - v
        total_pairs += denominator["total_pair_count"]
        total_valid_pairs += denominator["valid_pair_count"]

    return {
        "schema_id": RESULT_SCHEMA_ID,
        "intake_gate_id": INTAKE_GATE_ID,
        "protocol_schema_id": MULTITARGET_PROTOCOL_SCHEMA_ID,
        "status": "OFFLINE_GEOMETRY_CONTROL_ANALYSIS_ONLY_NO_EXECUTION",
        "execution_performed": False,
        "operational_seed_set_id": OPERATIONAL_SEED_SET_ID,
        "operational_seed_set": list(ANNEX_POSE_SCORE_SEED_SET_V1),
        "operational_seed_set_validated": True,
        "variable_denominator_formulas": {
            "total_candidate_count_symbol": "m",
            "valid_candidate_count_symbol": "v",
            "total_candidate_count_max": 32,
            "invalid_candidate_count_formula": "m - v",
            "total_pair_count_formula": "m*(m-1)//2",
            "valid_pair_count_formula": "v*(v-1)//2",
        },
        "forbid_coercing_observed_denominator_to_32_30_2": True,
        "denominator_coercion_fail_closed_code": "INVALID_CANDIDATE_DENOMINATOR_COERCION",
        "invalid_candidates_retained_in_ledger": True,
        "pairwise_non_independence_warning": True,
        "pairwise_non_independence_note": (
            "All m*(m-1)/2 and v*(v-1)/2 candidate pairs are repeated-measure, "
            "non-independent descriptive statistics; each candidate appears in m-1 "
            "(or v-1 valid) pairs and candidate pairs must not be used as independent "
            "samples for confidence intervals, p-values or significance tests."
        ),
        "cluster_partition_order_dependence_warning": True,
        "cluster_partition_order_dependence_note": (
            "Continuous geometry descriptors use lexicographic candidate_id tie-break "
            "and are order-invariant primary descriptors. Complete-linkage partitions "
            "are tie-order-sensitive and order-anchored diameter-constrained greedy "
            "clusters are inherently order-dependent; both are auxiliary diagnostic "
            "partitions only."
        ),
        "continuous_metrics_order_invariant_primary": True,
        "cluster_partitions_auxiliary_only": True,
        "three_angstrom_hard_filter_prohibited": True,
        "three_angstrom_policy": {
            "selection_filter": False,
            "exclusion_filter": False,
            "threshold_or_gate": False,
            "recording_bins_only": ["lt_2_0", "lt_2_5", "lt_3_0", "le_4_0"],
            "prohibited_interpretation": "3.0 A is never a selection/exclusion/gate threshold or filter",
        },
        "contact_definition": "heavy-atom distance <= 4.0 A inclusive",
        "gates": {
            "G4": "BLOCKED",
            "G6": "BLOCKED",
            "G6_LOCK1": "BLOCKED",
            "R4.1": "BLOCKED",
            "G_POSE_DIAG": False,
        },
        "claim_flags": {
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "scientific_validity_green": False,
            "product_qualified": False,
        },
        "authorized_independent_evaluation_units": 0,
        "reference_ligand_access_count": 0,
        "network_access_count": 0,
        "new_rmsd_computation_count": 0,
        "lock1_sealing_allowed": False,
        "vault_sealed": False,
        "locked_v1_exists": False,
        "real_execution_authorized": False,
        "control_protocol_offline_scope": {
            "control_ids": [
                "non_near_geometric_control",
                "invalid_candidate_gate_control",
                "rigid_placement_pocket_null_control",
            ],
            "execution_status": "OFFLINE_GEOMETRY_ONLY_NOT_EXECUTED",
        },
        "runs": evaluated_runs,
        "summary": {
            "target_count": len(runs_by_target),
            "run_count": len(evaluated_runs),
            "total_candidate_rows": total_candidates,
            "total_valid_candidate_rows": total_valid,
            "total_invalid_candidate_rows_retained": total_invalid,
            "total_pair_count": total_pairs,
            "total_valid_pair_count": total_valid_pairs,
            "invalid_candidates_retained_in_ledger": True,
            "pairs_are_mutually_independent": False,
            "statistical_inference_performed": False,
            "structure_rows_are_not_independent_replicates": True,
        },
    }


__all__ = [
    "INTAKE_GATE_ID",
    "INTAKE_SCHEMA_ID",
    "MULTITARGET_PROTOCOL_SCHEMA_ID",
    "RESULT_SCHEMA_ID",
    "REQUIRED_CHECKS_21",
    "FAIL_CLOSED_CODES_22",
    "CHECK_TO_FAILURE_CODES",
    "REQUIRED_PACKAGE_FIELDS",
    "NON_SEALING_ATTESTATION",
    "ANNEX_POSE_SCORE_SEED_SET_V1",
    "OPERATIONAL_SEED_SET_ID",
    "SYNTHETIC_VERIFICATION_ONLY_SEEDS",
    "CONTACT_LE_4_0_A",
    "PDB_ROUNDING_TOLERANCE_A",
    "SDF_ROUNDING_TOLERANCE_A",
    "IntakeGateFailure",
    "IntakeGateFailureError",
    "GeometryControlError",
    "parse_receptor_pdb_records",
    "resolve_altloc_fallback",
    "select_receptor_heavy_atoms",
    "compute_variable_denominator",
    "validate_declared_denominator",
    "validate_selected_candidate_ids",
    "evaluate_geometry_intake_package",
    "evaluate_multitarget_geometry_controls",
]
