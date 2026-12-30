"""Stage 2.8.0 offline integration harness for Path-A expansion and annex stats.

Pure Python standard library plus sibling Stage 2.8.0 stdlib-only modules.
This harness performs zero network, model, docking, RMSD, or sealing work; all
outputs remain synthetic/offline diagnostics and preserve every governance gate.
"""

from __future__ import annotations

import copy
import re
from typing import Any, Mapping, Sequence

from betelgeuze_app import lock1_expansion_audit as expansion_audit
from betelgeuze_app import lock1_geometry_intake as geometry_intake
from betelgeuze_app import pose_score_annex_stats as annex_stats

HARNESS_SCHEMA_ID = "betelgeuze.stage2_8_0.offline_eval_harness/1.0.0"
PREFLIGHT_SCHEMA_ID = "betelgeuze.stage2_8_0.path_a_expansion_preflight/1.0.0"
ANNEX_ANALYSIS_SCHEMA_ID = "betelgeuze.stage2_8_0.offline_annex_geometry_analysis/1.0.0"
INTEGRATION_BASE_COMMIT = "4b96ef7098e892d0b171c86374d1d17c0ac370b9"
OWNER_DECISION_SHA256 = (
    "6ce6db0b19c09dc05a57f7d8644c84adf7891655d8dce0c5c161807aa5540982"
)
C3_SATISFIED_EVIDENCE_SHA256 = (
    "88e6c145590e1b6007335ece85b78a628a409aa99a417445a2f05ceb3984c16a"
)
FORBIDDEN_EXPOSURE_TOKENS = ("4PCI", "2NJ")
CLAIM_FLAGS_ALL_FALSE = {
    "calibrated": False,
    "claim_safe": False,
    "product_qualified": False,
    "scientific_validity_green": False,
    "scientifically_validated": False,
}
NON_EXECUTION_ATTESTATION = {
    "offline_only": True,
    "synthetic_only": True,
    "network_access_performed": False,
    "network_download_allowed": False,
    "real_model_execution_performed": False,
    "real_weight_loading_performed": False,
    "real_docking_performed": False,
    "rmsd_computation_performed": False,
    "reference_ligand_access_performed": False,
    "opt_v22_primary_227_101_access_performed": False,
    "lock1_sealed_truth_access_performed": False,
    "lock1_sealing_executed": False,
    "real_execution_authorized": False,
    "actor": "offline_synthetic_eval_harness",
    "statement": (
        "All inputs and outputs are synthetic/offline; no network, real model "
        "or weight execution, real docking, RMSD, reference ligand, sealed truth, "
        "or Lock-1 sealing occurred or is authorized by this module."
    ),
}


class OfflineHarnessError(ValueError):
    """Fail-closed offline harness error with stable code and message."""

    def __init__(self, code: str, message: str = "") -> None:
        self.code = str(code)
        self.message = str(message)
        super().__init__(f"{self.code}: {self.message}" if self.message else self.code)


def build_preserved_gate_snapshot() -> dict[str, Any]:
    """Return a fresh deep copy of exact preserved gates and attestations."""
    return {
        "schema_id": "betelgeuze.stage2_8_0.preserved_gate_snapshot/1.0.0",
        "main_merged": True,
        "merged_main_commit": INTEGRATION_BASE_COMMIT,
        "owner_v2_3_8_digest_signed": True,
        "owner_decision_record_s2612_sha256": OWNER_DECISION_SHA256,
        "c3_satisfied": True,
        "c3_satisfied_evidence_sha256": C3_SATISFIED_EVIDENCE_SHA256,
        "G4": "BLOCKED",
        "G6": "BLOCKED",
        "R4.1": "BLOCKED",
        "R4_1_retraining_and_affinity_claims": "PERMANENTLY_BLOCKED",
        "G_POSE_DIAG": False,
        "lock1_sealing_allowed": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "real_execution_authorized": False,
        "authorized_independent_evaluation_units": 0,
        "claim_flags": copy.deepcopy(CLAIM_FLAGS_ALL_FALSE),
        "sealing_executed": False,
        "non_execution_attestation": copy.deepcopy(NON_EXECUTION_ATTESTATION),
    }


def _scan_forbidden_tokens(value: Any, path: str = "$") -> list[tuple[str, str]]:
    hits: list[tuple[str, str]] = []
    if isinstance(value, str):
        lower = value.lower()
        for token in FORBIDDEN_EXPOSURE_TOKENS:
            if token.lower() in lower:
                hits.append((path, token))
    elif isinstance(value, Mapping):
        for key, item in value.items():
            if isinstance(key, str):
                lower = key.lower()
                for token in FORBIDDEN_EXPOSURE_TOKENS:
                    if token.lower() in lower:
                        hits.append((f"{path}.{key}(key)", token))
            hits.extend(_scan_forbidden_tokens(item, f"{path}.{key}"))
    elif isinstance(value, (list, tuple, set, frozenset)):
        for index, item in enumerate(value):
            hits.extend(_scan_forbidden_tokens(item, f"{path}[{index}]"))
    return hits


def _reject_forbidden_tokens(*inputs: Any) -> None:
    for label, value in inputs:
        hits = _scan_forbidden_tokens(value, f"${label}")
        if hits:
            detail = ", ".join(f"{p}:{t}" for p, t in hits[:6])
            raise OfflineHarnessError(
                "FORBIDDEN_EXPOSURE_TOKEN",
                f"4PCI/2NJ exposure token rejected ({detail})",
            )


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)):
        return [value]
    if isinstance(value, Mapping):
        return [value]
    if isinstance(value, Sequence):
        return list(value)
    return [value]


def _normalize_ledger(
    exposure_ledger: Any = None,
    ledger_entries: Sequence[Any] | None = None,
) -> expansion_audit.ExposureAccessLedger:
    if isinstance(exposure_ledger, expansion_audit.ExposureAccessLedger):
        return expansion_audit.ExposureAccessLedger.from_entries(
            exposure_ledger.to_entries()
        )
    if exposure_ledger is not None:
        return expansion_audit.ExposureAccessLedger.from_entries(exposure_ledger)
    if ledger_entries is not None:
        return expansion_audit.ExposureAccessLedger.from_entries(ledger_entries)
    return expansion_audit.ExposureAccessLedger()


def _candidate_rows(
    primary: Any = None,
    sequence_value: Any = None,
    label: str = "candidates",
) -> list[dict[str, Any]]:
    if sequence_value is not None:
        rows = _as_list(sequence_value)
    elif primary is not None:
        rows = [primary] if isinstance(primary, Mapping) else _as_list(primary)
    else:
        rows = []
    result = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            result.append({"invalid_input_index": index, "invalid_input": row})
            continue
        result.append(copy.deepcopy(dict(row)))
    return result


def _population_node_id_text(item: Any) -> str | None:
    """Normalize a reclustering/exposure identifier to a stable string ID."""
    if isinstance(item, Mapping):
        for key in ("candidate_id", "cluster_id", "id", "node_id"):
            value = item.get(key)
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                return str(value)
        return None
    if isinstance(item, (str, int)) and not isinstance(item, bool):
        return str(item)
    return None


def _reclustering_component_members(
    reclustering_result: Mapping[str, Any],
) -> list[list[str]]:
    """Extract every merged-component member list from clustering output."""
    components: list[list[str]] = []
    raw_components = reclustering_result.get("component_members", [])
    if not isinstance(raw_components, Sequence) or isinstance(
        raw_components, (str, bytes)
    ):
        return components
    for entry in raw_components:
        if isinstance(entry, Mapping):
            raw_members = entry.get("members", [])
        else:
            raw_members = entry
        if not isinstance(raw_members, Sequence) or isinstance(
            raw_members, (str, bytes)
        ):
            continue
        members = sorted(
            {
                node_id
                for node_id in (
                    _population_node_id_text(item) for item in raw_members
                )
                if node_id is not None
            }
        )
        if members:
            components.append(members)
    return components


def _population_recheck_binding(
    *,
    existing: Sequence[Any],
    new_nodes: Sequence[Any],
    reclustering_result: Mapping[str, Any],
    recheck: Mapping[str, Any],
    ledger_snapshot: Mapping[str, Any],
    sealed_ids: Any,
    exposed_ids: Any,
    recheck_ok: bool,
) -> dict[str, Any]:
    """Bind the counted reclustering population to recheck-eligible IDs."""
    components = _reclustering_component_members(reclustering_result)
    population: set[str] = set()
    for item in list(existing) + list(new_nodes):
        node_id = _population_node_id_text(item)
        if node_id is not None:
            population.add(node_id)
    for members in components:
        population.update(members)
    reclustered_population_ids = sorted(population)
    merged_components = [
        members for members in components if len(members) > 1
    ]

    ledger_entries: list[Mapping[str, Any]] = []
    raw_entries = (
        ledger_snapshot.get("entries", [])
        if isinstance(ledger_snapshot, Mapping)
        else []
    )
    if isinstance(raw_entries, Sequence) and not isinstance(
        raw_entries, (str, bytes)
    ):
        ledger_entries = [
            entry for entry in raw_entries if isinstance(entry, Mapping)
        ]
    ledger_by_id: dict[str, Mapping[str, Any]] = {}
    ledger_ineligible_ids: set[str] = set()
    for entry in ledger_entries:
        cid = _population_node_id_text(entry.get("cluster_id"))
        if cid is None:
            continue
        ledger_by_id[cid] = entry
        if entry.get("path_a_reuse_eligible") is False:
            ledger_ineligible_ids.add(cid)

    exposed_input_ids: set[str] = set()
    for item in _as_list(exposed_ids):
        cid = _population_node_id_text(item)
        if cid is not None:
            exposed_input_ids.add(cid)

    disqualified_ids: set[str] = set()
    for key in ("disqualified_cluster_ids", "disqualified_clusters"):
        raw = recheck.get(key, [])
        if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
            for item in raw:
                cid = _population_node_id_text(item)
                if cid is not None:
                    disqualified_ids.add(cid)
    missing_ids: set[str] = set()
    for key in ("missing_from_ledger_cluster_ids", "missing_ledger_clusters"):
        raw = recheck.get(key, [])
        if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
            for item in raw:
                cid = _population_node_id_text(item)
                if cid is not None:
                    missing_ids.add(cid)

    exposed_or_disqualified_ids = (
        exposed_input_ids
        | disqualified_ids
        | missing_ids
        | ledger_ineligible_ids
    )

    if sealed_ids is None:
        derived_sealed = recheck.get("sealed_eligible_clusters")
        if not isinstance(derived_sealed, Sequence) or isinstance(
            derived_sealed, (str, bytes)
        ):
            derived_sealed = recheck.get("sealed_eligible_cluster_ids", [])
        sealed_source: Any = derived_sealed
    else:
        sealed_source = sealed_ids
    sealed_input_ids: list[str] = []
    for item in _as_list(sealed_source):
        cid = _population_node_id_text(item)
        if cid is not None:
            sealed_input_ids.append(cid)
    surviving_set: set[str] | None = None
    for key in (
        "surviving_eligible_clusters",
        "surviving_independent_cluster_ids",
    ):
        raw = recheck.get(key)
        if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
            surviving_set = {
                cid
                for cid in (_population_node_id_text(item) for item in raw)
                if cid is not None
            }
            break
    rechecked_eligible_ids: set[str] = set()
    for cid in sealed_input_ids:
        if cid in exposed_or_disqualified_ids:
            continue
        if cid in disqualified_ids or cid in missing_ids:
            continue
        entry = ledger_by_id.get(cid)
        if not isinstance(entry, Mapping):
            continue
        if entry.get("path_a_reuse_eligible") is not True:
            continue
        if surviving_set is not None and cid not in surviving_set:
            continue
        rechecked_eligible_ids.add(cid)

    uncovered_ids = sorted(population - rechecked_eligible_ids)
    exposed_ids_in_population = sorted(
        population & exposed_or_disqualified_ids
    )
    contaminated_components = sorted(
        [
            members
            for members in merged_components
            if any(member in exposed_or_disqualified_ids for member in members)
        ],
        key=lambda members: members,
    )
    ok = bool(
        reclustered_population_ids
        and not uncovered_ids
        and not exposed_ids_in_population
        and not contaminated_components
        and recheck_ok
    )
    return {
        "ok": ok,
        "reclustered_population_count": len(reclustered_population_ids),
        "rechecked_eligible_count": len(rechecked_eligible_ids),
        "uncovered_reclustered_cluster_ids": uncovered_ids,
        "exposed_reclustered_cluster_ids": exposed_ids_in_population,
        "contaminated_merged_components": contaminated_components,
    }


_NEW_NODE_ID_PRIORITY = ("candidate_id", "cluster_id", "id", "node_id")
_AUDIT_ROW_ID_PRIORITY = (
    "cluster_id",
    "candidate_id",
    "node_id",
    "id",
    "pdb_id",
)
_NEW_NODE_PURE_ID_KEYS = frozenset(
    {"cluster_id", "candidate_id", "node_id", "id", "kind", "role"}
)


def _candidate_id_text(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = str(value)
    if not text.strip():
        return None
    return text


def _extract_new_node_identifier(item: Any) -> tuple[str | None, str | None]:
    """Extract canonical new-node ID mirroring W2 union-find normalization."""
    if isinstance(item, Mapping):
        for key in _NEW_NODE_ID_PRIORITY:
            if key not in item:
                continue
            value = item.get(key)
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                continue
            if isinstance(value, str) and not value.strip():
                return None, "empty"
            return str(value), None
        return None, "missing"
    if isinstance(item, bool) or not isinstance(item, (str, int)):
        return None, "missing"
    if isinstance(item, str) and not item.strip():
        return None, "empty"
    return str(item), None


def _extract_audit_candidate_id(row: Mapping[str, Any]) -> str | None:
    for key in _AUDIT_ROW_ID_PRIORITY:
        if key not in row:
            continue
        text = _candidate_id_text(row.get(key))
        if text is not None:
            return text
        return None
    return None


def _binding_values_equal(left: Any, right: Any) -> bool:
    if type(left) is not type(right):
        return False
    try:
        return bool(left == right)
    except Exception:  # noqa: BLE001 - fail closed on hostile equality
        return False


def _audit_population_side(
    rows: Sequence[Mapping[str, Any]],
    results: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    row_ids: list[str | None] = []
    missing_indices: list[int] = []
    id_counts: dict[str, int] = {}
    for index, row in enumerate(rows):
        cid = _extract_audit_candidate_id(row)
        row_ids.append(cid)
        if cid is None:
            missing_indices.append(index)
        else:
            id_counts[cid] = id_counts.get(cid, 0) + 1
    duplicate_ids = sorted(
        cid for cid, count in id_counts.items() if count > 1
    )
    accepted_ids: set[str] = set()
    for index, result in enumerate(results):
        if index >= len(row_ids):
            continue
        cid = row_ids[index]
        if (
            cid is not None
            and isinstance(result, Mapping)
            and result.get("accepted") is True
        ):
            accepted_ids.add(cid)
    return {
        "row_ids": row_ids,
        "rows_by_id": {
            cid: [
                rows[index]
                for index, row_id in enumerate(row_ids)
                if row_id == cid
            ]
            for cid in sorted(id_counts)
        },
        "missing_id_indices": missing_indices,
        "duplicate_ids": duplicate_ids,
        "accepted_ids": accepted_ids,
    }


_ELIGIBILITY_ALIAS_GROUPS: dict[str, tuple[str, ...]] = {
    "source": (
        "source",
        "data_source",
        "provenance_source",
        "dataset_source",
        "source_database",
        "origin_source",
    ),
    "license": (
        "license",
        "data_license",
        "license_id",
        "license_name",
        "spdx_license",
    ),
    "release_date": (
        "release_date",
        "release_date_utc",
        "released_at_utc",
        "pdb_release_date",
        "release_timestamp",
        "date_utc",
        "timestamp",
        "date",
    ),
    "deposition_date": (
        "deposition_date",
        "deposition_date_utc",
    ),
    "publication_date": (
        "publication_date",
        "publication_date_utc",
    ),
    "method": ("experimental_method", "method", "structure_method"),
    "resolution": (
        "resolution",
        "resolution_angstrom",
        "resolution_A",
        "resolution_a",
    ),
    "r_free": ("r_free", "rfree"),
    "r_work": ("r_work", "rwork"),
    "posebusters_dock": ("posebusters_0_3_1_dock_passed",),
    "posebusters_redock": ("posebusters_0_3_1_redock_passed",),
    "rdkit_prefilter": ("rdkit_prefilter_passed",),
    "non_polymer_ligand": ("is_non_polymer_ligand",),
}
_ELIGIBILITY_ALIAS_TO_GROUP: dict[str, str] = {
    alias: group
    for group, aliases in _ELIGIBILITY_ALIAS_GROUPS.items()
    for alias in aliases
}
_SHARED_ALIAS_GROUPS: dict[str, tuple[str, ...]] = {
    "pdb_id": ("pdb_id", "pdb", "structure_id"),
    "inchikey": ("inchikey", "inchi_key"),
    "canonical_smiles": (
        "canonical_smiles",
        "smiles",
        "ligand_canonical_smiles",
    ),
}
_SHARED_ALIAS_TO_GROUP: dict[str, str] = {
    alias: group
    for group, aliases in _SHARED_ALIAS_GROUPS.items()
    for alias in aliases
}
_LEAKAGE_CONTAINER_GROUPS: dict[int, tuple[str, ...]] = {
    1: (
        "channel_1_exact_duplicates_and_ligand_overlap",
        "1_exact_duplicates_and_ligand_overlap",
        "channel_1",
    ),
    2: (
        "channel_2_full_chain_paired_global",
        "2_full_chain_paired_global",
        "channel_2",
    ),
    3: (
        "channel_3_local_domain_alignment",
        "channel_3_mmseqs2_span_b",
        "3_mmseqs2_span_b",
        "local_domain_alignment",
        "mmseqs2_span_b",
        "channel_3",
    ),
    4: (
        "channel_4_pocket_similarity",
        "channel_4_local_high_identity_domain",
        "4_local_high_identity_domain",
        "local_high_identity_domain",
        "pocket_similarity",
        "channel_4",
    ),
    5: (
        "channel_5_structure_tm_score",
        "channel_5_binding_site_gapped_identity",
        "5_binding_site_gapped_identity",
        "structure_tm_score",
        "binding_site_gapped_identity",
        "channel_5",
    ),
}
_LEAKAGE_CONTAINER_CHANNEL: dict[str, int] = {
    key: channel
    for channel, keys in _LEAKAGE_CONTAINER_GROUPS.items()
    for key in keys
}
_ALL_LEAKAGE_CONTAINER_KEYS = frozenset(_LEAKAGE_CONTAINER_CHANNEL)
_CHANNEL_NO_HIT_KEYS: dict[int, str] = {
    channel: f"channel_{channel}_no_hit" for channel in range(1, 6)
}
_CHANNEL_NO_HIT_KEY_TO_CHANNEL: dict[str, int] = {
    key: channel for channel, key in _CHANNEL_NO_HIT_KEYS.items()
}
_LEAKAGE_METRIC_GROUPS: dict[str, tuple[str, ...]] = {
    "tanimoto": (
        "ligand_ecfp4_tanimoto",
        "ecfp4_tanimoto",
        "ligand_ligand_ecfp4_tanimoto",
        "max_ligand_ecfp4_tanimoto",
        "tanimoto",
    ),
    "exact_pdb_id_duplicate": (
        "exact_pdb_id_duplicate",
        "pdb_id_duplicate",
        "known_pdb_id_match",
        "exact_pdb_overlap",
    ),
    "exact_inchikey_duplicate": (
        "exact_inchikey_duplicate",
        "inchikey_duplicate",
        "exact_inchi_key_overlap",
        "exact_inchikey_overlap",
    ),
    "exact_smiles_duplicate": (
        "exact_smiles_duplicate",
        "canonical_smiles_duplicate",
        "smiles_duplicate",
        "exact_smiles_overlap",
    ),
    "P": ("P", "p", "paired_identical_residues"),
    "A": ("A", "a", "aligned_length_a", "paired_global_A"),
    "B": ("B", "b", "aligned_length_b", "paired_global_B"),
    "I": ("I", "i", "identical_residues", "paired_global_I"),
    "explicit_local_identity": (
        "local_alignment_identity",
        "local_alignment_fident",
        "local_domain_identity",
        "local_domain_fident",
        "local_fident",
        "local_identity_fident",
        "local_sequence_identity",
        "local_alignment_identity_score",
        "local_domain_sequence_identity",
        "local_identity",
        "local_high_identity_fident",
    ),
    "explicit_local_length": (
        "local_alignment_length",
        "local_domain_length",
        "local_alignment_alnlen",
        "local_domain_alnlen",
        "local_alnlen",
        "local_length",
        "local_alignment_len",
        "aln_length",
        "local_high_identity_alnlen",
    ),
    "legacy_local_identity": (
        "fident",
        "mmseqs2_fident",
        "identity",
        "sequence_identity",
    ),
    "legacy_local_length": (
        "alnlen",
        "alignment_length",
        "alignment_len",
        "length",
    ),
    "mmseqs2_qcov": (
        "qcov",
        "query_span_coverage",
        "mmseqs2_qcov",
    ),
    "mmseqs2_tcov": (
        "tcov",
        "target_span_coverage",
        "mmseqs2_tcov",
    ),
    "pocket_similarity": (
        "pocket_similarity",
        "pocket_identity",
        "pocket_similarity_score",
        "binding_pocket_similarity",
        "binding_pocket_identity",
        "binding_site_similarity",
        "binding_site_identity",
        "binding_pocket_score",
        "pocket_identity_score",
        "pocket_similarity_ratio",
        "pocket_tanimoto",
        "pocket_fident",
        "pocket_similarity_max",
        "binding_site_pocket_similarity",
        "pocket_similarity_value",
        "pocket_score",
        "similarity",
        "identity",
        "score",
    ),
    "tm_score": (
        "tm_score",
        "structure_tm_score",
        "structural_tm_score",
        "max_tm_score",
        "tm_score_max",
        "tm_score_value",
        "structure_tm",
        "tm_score_global",
        "max_tm",
        "tmscore",
        "tm",
        "score",
        "value",
    ),
    "binding_site_gapped_identity": (
        "binding_site_gapped_identity",
        "binding_site_gapped",
        "gapped_identity",
        "identity",
    ),
}
_LEAKAGE_METRIC_GROUP_CHANNEL: dict[str, int] = {
    "tanimoto": 1,
    "exact_pdb_id_duplicate": 1,
    "exact_inchikey_duplicate": 1,
    "exact_smiles_duplicate": 1,
    "P": 2,
    "A": 2,
    "B": 2,
    "I": 2,
    "explicit_local_identity": 3,
    "explicit_local_length": 3,
    "legacy_local_identity": 3,
    "legacy_local_length": 3,
    "mmseqs2_qcov": 3,
    "mmseqs2_tcov": 3,
    "pocket_similarity": 4,
    "tm_score": 5,
    "binding_site_gapped_identity": 5,
}
assert set(_LEAKAGE_METRIC_GROUP_CHANNEL) == set(_LEAKAGE_METRIC_GROUPS)
_LEAKAGE_ALIAS_TO_GROUPS: dict[str, tuple[str, ...]] = {}
for _group_name, _group_aliases in _LEAKAGE_METRIC_GROUPS.items():
    for _alias in _group_aliases:
        _existing = list(_LEAKAGE_ALIAS_TO_GROUPS.get(_alias, ()))
        if _group_name not in _existing:
            _existing.append(_group_name)
        _LEAKAGE_ALIAS_TO_GROUPS[_alias] = tuple(_existing)
_LEAKAGE_ALL_ALIAS_KEYS = frozenset(_LEAKAGE_ALIAS_TO_GROUPS)


def _distinct_binding_values(values: Sequence[Any]) -> list[Any]:
    distinct: list[Any] = []
    for value in values:
        if not any(
            _binding_values_equal(value, existing) for existing in distinct
        ):
            distinct.append(value)
    return distinct


def _eligibility_group_values(
    mapping: Mapping[str, Any], group: str
) -> list[Any]:
    return [
        mapping[alias]
        for alias in _ELIGIBILITY_ALIAS_GROUPS[group]
        if alias in mapping
    ]


def _shared_group_values(
    mapping: Mapping[str, Any], group: str
) -> list[Any]:
    return [
        mapping[alias]
        for alias in _SHARED_ALIAS_GROUPS[group]
        if alias in mapping
    ]


def _leakage_metric_group_values(
    mapping: Mapping[str, Any], group: str
) -> list[Any]:
    aliases = _LEAKAGE_METRIC_GROUPS[group]
    channel = _LEAKAGE_METRIC_GROUP_CHANNEL[group]
    values: list[Any] = []
    for container_key in _LEAKAGE_CONTAINER_GROUPS[channel]:
        section = mapping.get(container_key)
        if isinstance(section, Mapping):
            for alias in aliases:
                if alias in section:
                    values.append(section.get(alias))
    for alias in aliases:
        if alias not in mapping:
            continue
        value = mapping.get(alias)
        if (
            isinstance(value, Mapping)
            and alias in _ALL_LEAKAGE_CONTAINER_KEYS
            and (
                any(nested_alias in value for nested_alias in aliases)
                or "no_hit" in value
            )
        ):
            continue
        values.append(value)
    return values


def _leakage_no_hit_values(
    mapping: Mapping[str, Any], channel: int
) -> list[Any]:
    values: list[Any] = []
    top_key = _CHANNEL_NO_HIT_KEYS[channel]
    if top_key in mapping:
        values.append(mapping.get(top_key))
    for container_key in _LEAKAGE_CONTAINER_GROUPS[channel]:
        section = mapping.get(container_key)
        if isinstance(section, Mapping) and "no_hit" in section:
            values.append(section.get("no_hit"))
    return values


def _eligibility_mapping_alias_conflict(mapping: Mapping[str, Any]) -> bool:
    for group in _ELIGIBILITY_ALIAS_GROUPS:
        values = _eligibility_group_values(mapping, group)
        if len(_distinct_binding_values(values)) > 1:
            return True
    return False


def _shared_mapping_alias_conflict(mapping: Mapping[str, Any]) -> bool:
    for group in _SHARED_ALIAS_GROUPS:
        values = _shared_group_values(mapping, group)
        if len(_distinct_binding_values(values)) > 1:
            return True
    return False


def _leakage_mapping_alias_conflict(mapping: Mapping[str, Any]) -> bool:
    for group in _LEAKAGE_METRIC_GROUPS:
        values = _leakage_metric_group_values(mapping, group)
        if len(_distinct_binding_values(values)) > 1:
            return True
    for channel in _CHANNEL_NO_HIT_KEYS:
        values = _leakage_no_hit_values(mapping, channel)
        if len(_distinct_binding_values(values)) > 1:
            return True
    return False


def _metadata_binding_matches(
    metadata: Mapping[str, Any],
    eligibility_row: Mapping[str, Any],
    leakage_row: Mapping[str, Any],
    *,
    known_pdb_ids: Sequence[str] | None,
    known_inchikeys: Sequence[str] | None,
    known_canonical_smiles: Sequence[str] | None,
) -> bool:
    eligibility_touched: set[str] = set()
    shared_touched: set[str] = set()
    leakage_touched_groups: set[str] = set()
    leakage_touched_nohit: set[int] = set()
    malformed = False
    unknown_nested_mismatch = False

    for key in metadata:
        if key in _ELIGIBILITY_ALIAS_TO_GROUP:
            eligibility_touched.add(_ELIGIBILITY_ALIAS_TO_GROUP[key])
        elif key in _SHARED_ALIAS_TO_GROUP:
            shared_touched.add(_SHARED_ALIAS_TO_GROUP[key])
        elif key in _LEAKAGE_ALIAS_TO_GROUPS:
            leakage_touched_groups.update(_LEAKAGE_ALIAS_TO_GROUPS[key])
        elif key in _CHANNEL_NO_HIT_KEY_TO_CHANNEL:
            leakage_touched_nohit.add(_CHANNEL_NO_HIT_KEY_TO_CHANNEL[key])
        elif key in _ALL_LEAKAGE_CONTAINER_KEYS:
            if not isinstance(metadata.get(key), Mapping):
                malformed = True
        else:
            # Unknown/shared metadata key must match BOTH audit streams.
            if key not in eligibility_row or key not in leakage_row:
                malformed = True
            elif not (
                _binding_values_equal(metadata.get(key), eligibility_row.get(key))
                and _binding_values_equal(metadata.get(key), leakage_row.get(key))
            ):
                malformed = True

    for group in eligibility_touched:
        meta_values = _eligibility_group_values(metadata, group)
        elig_values = _eligibility_group_values(eligibility_row, group)
        if not meta_values or not elig_values:
            malformed = True
        elif len(_distinct_binding_values(meta_values + elig_values)) > 1:
            malformed = True

    for group in shared_touched:
        meta_values = _shared_group_values(metadata, group)
        elig_values = _shared_group_values(eligibility_row, group)
        leak_values = _shared_group_values(leakage_row, group)
        if not meta_values or not elig_values or not leak_values:
            malformed = True
        elif len(
            _distinct_binding_values(meta_values + elig_values + leak_values)
        ) > 1:
            malformed = True

    for key, value in metadata.items():
        if not isinstance(value, Mapping) or key not in _ALL_LEAKAGE_CONTAINER_KEYS:
            continue
        channel = _LEAKAGE_CONTAINER_CHANNEL[key]
        if not value:
            leak_section = leakage_row.get(key)
            if not (
                isinstance(leak_section, Mapping)
                and _binding_values_equal(dict(value), dict(leak_section))
            ):
                malformed = True
            continue
        for nested_key, nested_value in value.items():
            if nested_key == "no_hit":
                leakage_touched_nohit.add(channel)
            elif nested_key in _LEAKAGE_ALIAS_TO_GROUPS:
                leakage_touched_groups.update(
                    _LEAKAGE_ALIAS_TO_GROUPS[nested_key]
                )
            elif nested_key in _CHANNEL_NO_HIT_KEY_TO_CHANNEL:
                leakage_touched_nohit.add(
                    _CHANNEL_NO_HIT_KEY_TO_CHANNEL[nested_key]
                )
            elif nested_key in _ALL_LEAKAGE_CONTAINER_KEYS and isinstance(
                nested_value, Mapping
            ):
                for inner_key, _inner_value in nested_value.items():
                    if inner_key in _LEAKAGE_ALIAS_TO_GROUPS:
                        leakage_touched_groups.update(
                            _LEAKAGE_ALIAS_TO_GROUPS[inner_key]
                        )
                    elif inner_key == "no_hit":
                        leakage_touched_nohit.add(channel)
                    elif inner_key in _CHANNEL_NO_HIT_KEY_TO_CHANNEL:
                        leakage_touched_nohit.add(
                            _CHANNEL_NO_HIT_KEY_TO_CHANNEL[inner_key]
                        )
                    else:
                        unknown_nested_mismatch = True
            else:
                if not (
                    nested_key in eligibility_row
                    and nested_key in leakage_row
                    and _binding_values_equal(
                        nested_value, eligibility_row.get(nested_key)
                    )
                    and _binding_values_equal(
                        nested_value, leakage_row.get(nested_key)
                    )
                ):
                    unknown_nested_mismatch = True

    for group in leakage_touched_groups:
        meta_values = _leakage_metric_group_values(metadata, group)
        leak_values = _leakage_metric_group_values(leakage_row, group)
        if not meta_values or not leak_values:
            malformed = True
        elif len(_distinct_binding_values(meta_values + leak_values)) > 1:
            malformed = True

    for channel in leakage_touched_nohit:
        meta_values = _leakage_no_hit_values(metadata, channel)
        leak_values = _leakage_no_hit_values(leakage_row, channel)
        if not meta_values or not leak_values:
            malformed = True
        elif len(_distinct_binding_values(meta_values + leak_values)) > 1:
            malformed = True

    if malformed or unknown_nested_mismatch:
        return False
    if _eligibility_mapping_alias_conflict(eligibility_row):
        return False
    if _shared_mapping_alias_conflict(eligibility_row):
        return False
    if _leakage_mapping_alias_conflict(leakage_row):
        return False
    if _shared_mapping_alias_conflict(leakage_row):
        return False
    if _eligibility_mapping_alias_conflict(metadata):
        return False
    if _leakage_mapping_alias_conflict(metadata):
        return False

    # Defense-in-depth: merged audited rows + new-node metadata must pass
    # their respective audits and contain no same-semantic alias conflict.
    merged_eligibility = dict(eligibility_row)
    merged_eligibility.update(dict(metadata))
    if _eligibility_mapping_alias_conflict(merged_eligibility):
        return False
    if _shared_mapping_alias_conflict(merged_eligibility):
        return False
    try:
        eligibility_reaudit = expansion_audit.audit_candidate_eligibility(
            merged_eligibility
        )
    except Exception:  # noqa: BLE001 - fail closed on audit error
        return False
    if eligibility_reaudit.get("accepted") is not True:
        return False

    merged_leakage = dict(leakage_row)
    merged_leakage.update(dict(metadata))
    if _leakage_mapping_alias_conflict(merged_leakage):
        return False
    if _shared_mapping_alias_conflict(merged_leakage):
        return False
    try:
        leakage_reaudit = expansion_audit.audit_five_channel_leakage(
            merged_leakage,
            known_pdb_ids=known_pdb_ids,
            known_inchikeys=known_inchikeys,
            known_canonical_smiles=known_canonical_smiles,
        )
    except Exception:  # noqa: BLE001 - fail closed on audit error
        return False
    if leakage_reaudit.get("accepted") is not True:
        return False
    return True


def _candidate_audit_binding(
    *,
    new_nodes: Sequence[Any],
    eligibility_rows: Sequence[Mapping[str, Any]],
    eligibility_results: Sequence[Mapping[str, Any]],
    leakage_rows: Sequence[Mapping[str, Any]],
    leakage_results: Sequence[Mapping[str, Any]],
    eligibility_ok: bool,
    leakage_ok: bool,
    known_pdb_ids: Sequence[str] | None = None,
    known_inchikeys: Sequence[str] | None = None,
    known_canonical_smiles: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Bind every new reclustering node ID and metadata to audited rows."""
    new_node_ids: set[str] = set()
    new_node_id_counts: dict[str, int] = {}
    missing_new_node_id_indices: list[int] = []
    empty_new_node_id_indices: list[int] = []
    new_node_metadata: list[tuple[str, Mapping[str, Any]]] = []
    for index, item in enumerate(new_nodes):
        cid, issue = _extract_new_node_identifier(item)
        if cid is None:
            if issue == "empty":
                empty_new_node_id_indices.append(index)
            else:
                missing_new_node_id_indices.append(index)
            continue
        new_node_ids.add(cid)
        new_node_id_counts[cid] = new_node_id_counts.get(cid, 0) + 1
        metadata: dict[str, Any] = {}
        if isinstance(item, Mapping):
            metadata = {
                key: value
                for key, value in item.items()
                if key not in _NEW_NODE_PURE_ID_KEYS
            }
        new_node_metadata.append((cid, metadata))
    duplicate_new_node_ids = sorted(
        cid for cid, count in new_node_id_counts.items() if count > 1
    )

    eligibility_side = _audit_population_side(
        eligibility_rows, eligibility_results
    )
    leakage_side = _audit_population_side(leakage_rows, leakage_results)
    accepted_eligibility_ids = eligibility_side["accepted_ids"]
    accepted_leakage_ids = leakage_side["accepted_ids"]

    mismatched_metadata_ids: set[str] = set()
    for cid, metadata in new_node_metadata:
        eligibility_matches = eligibility_side["rows_by_id"].get(cid, [])
        leakage_matches = leakage_side["rows_by_id"].get(cid, [])
        if not eligibility_matches or not leakage_matches:
            mismatched_metadata_ids.add(cid)
            continue
        if not _metadata_binding_matches(
            metadata,
            eligibility_matches[0],
            leakage_matches[0],
            known_pdb_ids=known_pdb_ids,
            known_inchikeys=known_inchikeys,
            known_canonical_smiles=known_canonical_smiles,
        ):
            mismatched_metadata_ids.add(cid)

    uncovered_eligibility_new_ids = sorted(
        new_node_ids - accepted_eligibility_ids
    )
    uncovered_leakage_new_ids = sorted(new_node_ids - accepted_leakage_ids)
    duplicate_eligibility_ids = eligibility_side["duplicate_ids"]
    duplicate_leakage_ids = leakage_side["duplicate_ids"]
    missing_eligibility_id_indices = eligibility_side["missing_id_indices"]
    missing_leakage_id_indices = leakage_side["missing_id_indices"]
    mismatched_new_node_metadata_ids = sorted(mismatched_metadata_ids)
    ok = bool(
        new_node_ids
        and not uncovered_eligibility_new_ids
        and not uncovered_leakage_new_ids
        and not duplicate_eligibility_ids
        and not duplicate_leakage_ids
        and not missing_eligibility_id_indices
        and not missing_leakage_id_indices
        and not mismatched_new_node_metadata_ids
        and not missing_new_node_id_indices
        and not empty_new_node_id_indices
        and not duplicate_new_node_ids
        and eligibility_ok
        and leakage_ok
    )
    return {
        "ok": ok,
        "new_node_count": len(new_nodes),
        "new_node_ids": sorted(new_node_ids),
        "eligibility_audit_row_count": len(eligibility_rows),
        "leakage_audit_row_count": len(leakage_rows),
        "accepted_eligibility_ids": sorted(accepted_eligibility_ids),
        "accepted_leakage_ids": sorted(accepted_leakage_ids),
        "uncovered_eligibility_new_ids": uncovered_eligibility_new_ids,
        "uncovered_leakage_new_ids": uncovered_leakage_new_ids,
        "duplicate_eligibility_ids": list(duplicate_eligibility_ids),
        "duplicate_leakage_ids": list(duplicate_leakage_ids),
        "missing_eligibility_id_indices": list(
            missing_eligibility_id_indices
        ),
        "missing_leakage_id_indices": list(missing_leakage_id_indices),
        "mismatched_new_node_metadata_ids": (
            mismatched_new_node_metadata_ids
        ),
        "missing_new_node_id_indices": list(
            missing_new_node_id_indices
        ),
        "empty_new_node_id_indices": list(empty_new_node_id_indices),
        "duplicate_new_node_ids": list(duplicate_new_node_ids),
    }


def _geometry_receipt_cluster_id_state(
    receipt: Mapping[str, Any],
) -> tuple[str | None, str | None]:
    """Read ONLY the single canonical cluster_id from a W3 receipt."""
    values: list[str] = []
    record = receipt.get("representative_geometry_record")
    if isinstance(record, Mapping) and "cluster_id" in record:
        value = record.get("cluster_id")
        if not isinstance(value, str) or not value.strip():
            return None, "invalid_cluster_id"
        values.append(value.strip())
    if "cluster_id" in receipt:
        value = receipt.get("cluster_id")
        if not isinstance(value, str) or not value.strip():
            return None, "invalid_cluster_id"
        values.append(value.strip())
    if not values:
        return None, "missing_cluster_id"
    if len(set(values)) > 1:
        return None, "conflicting_cluster_id"
    return values[0], None


def _geometry_validated_cluster_id(
    receipt: Mapping[str, Any],
) -> str | None:
    """Return the single W3-validated canonical cluster_id (fail closed)."""
    cluster_id, _issue = _geometry_receipt_cluster_id_state(receipt)
    return cluster_id


def run_path_a_expansion_preflight(
    *,
    candidate: Mapping[str, Any] | None = None,
    candidates: Sequence[Mapping[str, Any]] | None = None,
    eligibility_candidate: Mapping[str, Any] | None = None,
    eligibility_candidates: Sequence[Mapping[str, Any]] | None = None,
    leakage_candidate: Mapping[str, Any] | None = None,
    leakage_candidates: Sequence[Mapping[str, Any]] | None = None,
    known_pdb_ids: Sequence[str] | None = None,
    known_inchikeys: Sequence[str] | None = None,
    known_canonical_smiles: Sequence[str] | None = None,
    existing_clusters: Sequence[Any] | None = None,
    existing_cluster_ids: Sequence[Any] | None = None,
    new_candidates: Sequence[Any] | None = None,
    new_candidate_ids: Sequence[Any] | None = None,
    merge_edges: Sequence[Any] | None = None,
    edges: Sequence[Any] | None = None,
    exposure_ledger: Any = None,
    ledger: Any = None,
    ledger_entries: Sequence[Any] | None = None,
    sealed_eligible_cluster_ids: Sequence[str] | None = None,
    sealed_cluster_ids: Sequence[str] | None = None,
    path_b_exposed_cluster_ids: Sequence[str] | None = None,
    exposed_cluster_ids: Sequence[str] | None = None,
    geometry_package: Mapping[str, Any] | None = None,
    geometry_packages: Sequence[Mapping[str, Any]] | None = None,
    existing_ledger_ids: Sequence[str] | None = None,
    checklist_evidence: Mapping[str, Any] | None = None,
    sealing_requested: bool = False,
    request_live_sealing: bool = False,
    seal_now: bool = False,
    target_clusters: int = 150,
    required_additional_clusters: int = 49,
) -> dict[str, Any]:
    """Run offline Path-A expansion preflight orchestration (non-sealing)."""
    eligibility_rows = _candidate_rows(
        eligibility_candidate if eligibility_candidate is not None else candidate,
        eligibility_candidates if eligibility_candidates is not None else candidates,
        "eligibility",
    )
    leakage_rows = _candidate_rows(
        leakage_candidate if leakage_candidate is not None else candidate,
        leakage_candidates if leakage_candidates is not None else candidates,
        "leakage",
    )
    existing = list(
        existing_clusters
        if existing_clusters is not None
        else (existing_cluster_ids or [])
    )
    new_nodes = list(
        new_candidates
        if new_candidates is not None
        else (new_candidate_ids or [])
    )
    edge_list = list(merge_edges if merge_edges is not None else (edges or []))
    ledger_input = exposure_ledger if exposure_ledger is not None else ledger
    sealed_ids = (
        sealed_eligible_cluster_ids
        if sealed_eligible_cluster_ids is not None
        else sealed_cluster_ids
    )
    exposed_ids = (
        path_b_exposed_cluster_ids
        if path_b_exposed_cluster_ids is not None
        else exposed_cluster_ids
    )
    packages = (
        list(geometry_packages)
        if geometry_packages is not None
        else ([geometry_package] if geometry_package is not None else [])
    )
    _reject_forbidden_tokens(
        ("eligibility_candidates", eligibility_rows),
        ("leakage_candidates", leakage_rows),
        ("existing_clusters", existing),
        ("new_candidates", new_nodes),
        ("merge_edges", edge_list),
        ("ledger_input", ledger_input),
        ("ledger_entries", ledger_entries),
        ("sealed_cluster_ids", sealed_ids),
        ("path_b_exposed_cluster_ids", exposed_ids),
        ("checklist_evidence", checklist_evidence),
    )
    failure_codes: list[str] = []
    failure_reasons: list[str] = []
    live_requested = bool(sealing_requested or request_live_sealing or seal_now)

    eligibility_results = [
        expansion_audit.audit_candidate_eligibility(row)
        for row in eligibility_rows
    ]
    eligibility_ok = bool(
        eligibility_results
        and len(eligibility_results) == len(eligibility_rows)
        and all(item.get("accepted") is True for item in eligibility_results)
    )
    if not eligibility_ok:
        failure_codes.append("CANDIDATE_ELIGIBILITY_FAILED")
        failure_reasons.append(
            "one or more candidates failed W2 eligibility/license/time/quality gates"
        )

    leakage_results = []
    for row in leakage_rows:
        leakage_results.append(
            expansion_audit.audit_five_channel_leakage(
                row,
                known_pdb_ids=known_pdb_ids,
                known_inchikeys=known_inchikeys,
                known_canonical_smiles=known_canonical_smiles,
            )
        )
    leakage_ok = bool(
        leakage_results
        and len(leakage_results) == len(leakage_rows)
        and all(item.get("accepted") is True for item in leakage_results)
    )
    if not leakage_ok:
        failure_codes.append("FIVE_CHANNEL_LEAKAGE_FAILED")
        failure_reasons.append(
            "one or more candidates failed W2 five-channel leakage re-audit"
        )

    candidate_audit_binding = _candidate_audit_binding(
        new_nodes=new_nodes,
        eligibility_rows=eligibility_rows,
        eligibility_results=eligibility_results,
        leakage_rows=leakage_rows,
        leakage_results=leakage_results,
        eligibility_ok=eligibility_ok,
        leakage_ok=leakage_ok,
        known_pdb_ids=known_pdb_ids,
        known_inchikeys=known_inchikeys,
        known_canonical_smiles=known_canonical_smiles,
    )
    candidate_audit_binding_ok = bool(candidate_audit_binding["ok"])
    if not candidate_audit_binding_ok:
        failure_codes.append("CANDIDATE_AUDIT_POPULATION_MISMATCH")
        failure_reasons.append(
            "new reclustering node IDs are not strictly covered by accepted "
            "eligibility and leakage audits, contain duplicate/missing IDs, "
            "or carry new-node metadata absent/conflicting with audited records"
        )

    frozen_floor_violation = not (
        type(target_clusters) is int
        and target_clusters >= expansion_audit.TARGET_CLUSTERS
        and type(required_additional_clusters) is int
        and required_additional_clusters
        >= expansion_audit.REQUIRED_ADDITIONAL_CLUSTERS
    )

    reclustering_result: dict[str, Any]
    reclustering_error: str | None = None
    try:
        reclustering_result = expansion_audit.compute_joint_reclustering_net_gain(
            existing,
            new_nodes,
            edge_list,
            target_clusters=target_clusters,
            required_additional_clusters=required_additional_clusters,
        )
    except Exception as exc:  # noqa: BLE001 - fail-closed component result
        reclustering_result = {
            "status": "FAIL_CLOSED",
            "error": f"{type(exc).__name__}: {exc}",
            "meets_target_150": False,
            "meets_required_additional_49": False,
            "lock1_sealing_allowed": False,
        }
        reclustering_error = f"{type(exc).__name__}: {exc}"
    if isinstance(reclustering_result, dict) and "total_joint_clusters" not in reclustering_result:
        reclustering_result["total_joint_clusters"] = reclustering_result.get(
            "joint_total_clusters"
        )
    if frozen_floor_violation:
        reclustering_result["meets_target_150"] = False
        reclustering_result["meets_required_additional_49"] = False
        reclustering_result["frozen_path_a_floor_violated"] = True
        reclustering_result["frozen_target_clusters_required"] = (
            expansion_audit.TARGET_CLUSTERS
        )
        reclustering_result["frozen_required_additional_clusters_required"] = (
            expansion_audit.REQUIRED_ADDITIONAL_CLUSTERS
        )
        failure_codes.append("FROZEN_PATH_A_FLOOR_VIOLATED")
        failure_reasons.append(
            "target_clusters must be an exact int >= 150 and "
            "required_additional_clusters must be an exact int >= 49 "
            "(frozen Path-A floor)"
        )
    joint_total_values = [
        reclustering_result.get(key)
        for key in ("joint_total_clusters", "total_joint_clusters")
        if key in reclustering_result
    ]
    joint_total_floor_ok = bool(joint_total_values) and all(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value >= expansion_audit.TARGET_CLUSTERS
        for value in joint_total_values
    )
    net_new_value = reclustering_result.get("net_new_clusters", 0)
    net_new_floor_ok = bool(
        isinstance(net_new_value, (int, float))
        and not isinstance(net_new_value, bool)
        and net_new_value >= expansion_audit.REQUIRED_ADDITIONAL_CLUSTERS
    )
    reclustering_ok = bool(
        reclustering_error is None
        and not frozen_floor_violation
        and reclustering_result.get("meets_target_150") is True
        and reclustering_result.get("net_new_clusters", 0)
        >= required_additional_clusters
        and reclustering_result.get("meets_required_additional_49") is True
        and joint_total_floor_ok
        and net_new_floor_ok
        and reclustering_result.get("lock1_sealing_allowed") is False
        and reclustering_result.get("meeting_150_alone_sufficient_for_sealing") is False
    )
    if not reclustering_ok:
        failure_codes.append("JOINT_RECLUSTERING_NET_GAIN_INSUFFICIENT")
        failure_reasons.append(
            "W2 deterministic Union-Find joint reclustering did not meet target/net-gain threshold"
        )

    ledger_error: str | None = None
    try:
        ledger_obj = _normalize_ledger(
            ledger_input,
            ledger_entries,
        )
        ledger_snapshot = ledger_obj.snapshot()
    except Exception as exc:  # noqa: BLE001
        ledger_snapshot = {
            "status": "FAIL_CLOSED",
            "error": f"{type(exc).__name__}: {exc}",
            "entry_count": 0,
        }
        ledger_error = f"{type(exc).__name__}: {exc}"
    if ledger_error is not None:
        failure_codes.append("EXPOSURE_LEDGER_INVALID")
        failure_reasons.append(ledger_error)
        recheck = {
            "status": "FAIL_CLOSED",
            "recheck_passed": False,
            "accepted": False,
            "scenario_2_fallback_triggered": True,
            "lock1_sealing_allowed": False,
            "sealing_executed": False,
            "error": ledger_error,
        }
    else:
        try:
            recheck = expansion_audit.run_pre_evaluation_non_exposure_recheck(
                ledger_obj,
                sealed_ids,
                path_b_exposed_cluster_ids=exposed_ids,
            )
        except Exception as exc:  # noqa: BLE001
            recheck = {
                "status": "FAIL_CLOSED",
                "recheck_passed": False,
                "accepted": False,
                "scenario_2_fallback_triggered": True,
                "lock1_sealing_allowed": False,
                "sealing_executed": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
    recheck_ok = bool(
        recheck.get("recheck_passed") is True
        and recheck.get("accepted") is True
        and recheck.get("scenario_2_fallback_triggered") is False
        and recheck.get("lock1_sealing_allowed") is False
        and recheck.get("sealing_executed") is False
    )
    if not recheck_ok:
        failure_codes.append("PRE_EVALUATION_NON_EXPOSURE_RECHECK_FAILED")
        failure_reasons.append(
            "Astra line-117 pre-evaluation non-exposure recheck failed or Scenario-2 fallback triggered"
        )

    population_recheck_binding = _population_recheck_binding(
        existing=existing,
        new_nodes=new_nodes,
        reclustering_result=reclustering_result,
        recheck=recheck,
        ledger_snapshot=ledger_snapshot if isinstance(ledger_snapshot, Mapping) else {},
        sealed_ids=sealed_ids,
        exposed_ids=exposed_ids,
        recheck_ok=recheck_ok,
    )
    population_recheck_binding_ok = bool(population_recheck_binding["ok"])
    if not population_recheck_binding_ok:
        failure_codes.append("EXPOSURE_RECHECK_POPULATION_MISMATCH")
        failure_reasons.append(
            "counted reclustering population is not fully covered by the "
            "non-exposure recheck eligible population or intersects "
            "exposed/disqualified clusters or contaminated merged components"
        )

    checklist = expansion_audit.evaluate_path_a_lock1_checklist(
        copy.deepcopy(dict(checklist_evidence or {}))
    )
    checklist_ok = bool(
        checklist.get("required_count") == 6
        and checklist.get("all_conditions_satisfied") is True
        and checklist.get("satisfied_count") == 6
        and checklist.get("sealing_executed") is False
        and checklist.get("lock1_sealing_allowed") is False
    )
    if not checklist_ok:
        failure_codes.append("PATH_A_LOCK1_CHECKLIST_INCOMPLETE")
        failure_reasons.append(
            "W2 six-condition Path-A Lock-1 checklist is not fully satisfied"
        )

    geometry_results: list[dict[str, Any]] = []
    geometry_failures: list[dict[str, Any]] = []
    if not packages:
        geometry_failures.append(
            {
                "status": "REJECTED_FAIL_CLOSED",
                "code": "GEOMETRY_PACKAGE_MISSING",
                "check_id": "RCPT-01_required_fields",
                "message": "at least one geometry intake package is required",
            }
        )
    for index, package in enumerate(packages):
        try:
            receipt = geometry_intake.evaluate_geometry_intake_package(
                package,
                existing_ledger_ids=existing_ledger_ids,
            )
        except geometry_intake.IntakeGateFailure as exc:
            failure = {
                "package_index": index,
                "status": "REJECTED_FAIL_CLOSED",
                "code": exc.code,
                "check_id": exc.check_id,
                "message": exc.message,
                "receipt": exc.to_receipt(),
            }
            geometry_results.append(failure)
            geometry_failures.append(failure)
        except Exception as exc:  # noqa: BLE001
            failure = {
                "package_index": index,
                "status": "REJECTED_FAIL_CLOSED",
                "code": "GEOMETRY_INTAKE_ERROR",
                "check_id": None,
                "message": f"{type(exc).__name__}: {exc}",
            }
            geometry_results.append(failure)
            geometry_failures.append(failure)
        else:
            passed_receipt = bool(
                receipt.get("status") == "ADMITTED_NON_SEALING_AUDIT_PASS"
                and list(receipt.get("required_checks_evaluated", []))
                == list(geometry_intake.REQUIRED_CHECKS_21)
                and len(receipt.get("check_results", [])) == 21
                and all(
                    item.get("passed") is True
                    for item in receipt.get("check_results", [])
                )
                and receipt.get("fail_closed_codes_triggered") == []
                and receipt.get("lock1_sealing_allowed") is False
                and receipt.get("vault_sealed") is False
                and receipt.get("locked_v1_exists") is False
                and receipt.get("real_execution_authorized") is False
            )
            if passed_receipt:
                validated_cluster_id, geometry_cluster_id_issue = (
                    _geometry_receipt_cluster_id_state(receipt)
                )
            else:
                validated_cluster_id, geometry_cluster_id_issue = None, None
            item = {
                "package_index": index,
                "status": receipt.get("status"),
                "accepted": passed_receipt,
                "receipt": receipt,
                "validated_geometry_cluster_id": validated_cluster_id,
                "geometry_cluster_id_issue": geometry_cluster_id_issue,
            }
            if not passed_receipt:
                item.update(
                    {
                        "status": "REJECTED_FAIL_CLOSED",
                        "code": "INTAKE_GATE_DID_NOT_PASS",
                    }
                )
                geometry_failures.append(item)
            geometry_results.append(item)
    geometry_intake_ok = bool(
        packages
        and not geometry_failures
        and len(geometry_results) == len(packages)
        and all(
            item.get("accepted") is True
            and item.get("status") == "ADMITTED_NON_SEALING_AUDIT_PASS"
            for item in geometry_results
        )
    )
    if not geometry_intake_ok:
        failure_codes.append("W3_GEOMETRY_INTAKE_FAILED")
        failure_reasons.append(
            "one or more W3 21-check geometry intake packages failed or were missing"
        )

    geometry_new_ids = sorted(
        {
            node_id
            for node_id in (
                _extract_new_node_identifier(item)[0] for item in new_nodes
            )
            if node_id is not None
        }
    )
    geometry_cluster_id_counts: dict[str, int] = {}
    invalid_geometry_cluster_id_package_indices: list[int] = []
    for entry in geometry_results:
        if not isinstance(entry, Mapping):
            continue
        if (
            entry.get("accepted") is not True
            or entry.get("status") != "ADMITTED_NON_SEALING_AUDIT_PASS"
        ):
            continue
        issue = entry.get("geometry_cluster_id_issue")
        cluster_id = entry.get("validated_geometry_cluster_id")
        if issue is not None or not isinstance(cluster_id, str) or not cluster_id:
            if isinstance(entry.get("package_index"), int):
                invalid_geometry_cluster_id_package_indices.append(
                    entry.get("package_index")
                )
            continue
        geometry_cluster_id_counts[cluster_id] = (
            geometry_cluster_id_counts.get(cluster_id, 0) + 1
        )
    duplicate_geometry_cluster_ids = sorted(
        cluster_id
        for cluster_id, count in geometry_cluster_id_counts.items()
        if count > 1
    )
    covered_geometry_ids = set(geometry_cluster_id_counts)
    uncovered_geometry_new_ids = sorted(
        set(geometry_new_ids) - covered_geometry_ids
    )
    extra_geometry_cluster_ids = sorted(
        covered_geometry_ids - set(geometry_new_ids)
    )
    geometry_population_binding = {
        "ok": bool(
            geometry_new_ids
            and geometry_results
            and not geometry_failures
            and not uncovered_geometry_new_ids
            and not extra_geometry_cluster_ids
            and not duplicate_geometry_cluster_ids
            and not invalid_geometry_cluster_id_package_indices
        ),
        "new_candidates_count": len(geometry_new_ids),
        "covered_geometry_new_count": len(
            set(geometry_new_ids) & covered_geometry_ids
        ),
        "uncovered_geometry_new_ids": uncovered_geometry_new_ids,
        "extra_geometry_cluster_ids": extra_geometry_cluster_ids,
        "duplicate_geometry_cluster_ids": duplicate_geometry_cluster_ids,
        "invalid_geometry_cluster_id_package_indices": (
            invalid_geometry_cluster_id_package_indices
        ),
    }
    geometry_population_binding_ok = bool(
        geometry_population_binding["ok"]
    )
    if not geometry_population_binding_ok:
        failure_codes.append("GEOMETRY_INTAKE_POPULATION_MISMATCH")
        failure_reasons.append(
            "accepted W3 geometry intake receipts do not strictly cover all "
            "new reclustering candidate IDs"
        )
    geometry_ok = bool(
        geometry_intake_ok and geometry_population_binding_ok
    )

    if live_requested:
        failure_codes.append("LIVE_SEALING_REQUEST_PROHIBITED")
        failure_reasons.append(
            "live Lock-1 sealing request rejected; offline harness never seals"
        )

    passed = bool(
        eligibility_ok
        and leakage_ok
        and candidate_audit_binding_ok
        and reclustering_ok
        and recheck_ok
        and population_recheck_binding_ok
        and checklist_ok
        and geometry_ok
        and not live_requested
    )
    preserved = build_preserved_gate_snapshot()
    return {
        "schema_id": PREFLIGHT_SCHEMA_ID,
        "status": "PASS" if passed else "FAIL_CLOSED",
        "passed": passed,
        "failure_codes": failure_codes,
        "failure_reasons": failure_reasons,
        "sealing_requested": live_requested,
        "sealing_executed": False,
        "lock1_sealing_allowed": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "real_execution_authorized": False,
        "authorized_independent_evaluation_units": 0,
        "eligibility": {
            "results": eligibility_results,
            "count": len(eligibility_rows),
            "all_accepted": eligibility_ok,
        },
        "leakage": {
            "results": leakage_results,
            "count": len(leakage_rows),
            "all_accepted": leakage_ok,
        },
        "candidate_audit_binding": candidate_audit_binding,
        "candidate_audit_binding_ok": candidate_audit_binding_ok,
        "joint_reclustering": reclustering_result,
        "joint_reclustering_ok": reclustering_ok,
        "exposure_ledger": ledger_snapshot,
        "pre_evaluation_non_exposure_recheck": recheck,
        "pre_evaluation_recheck_ok": recheck_ok,
        "population_recheck_binding": population_recheck_binding,
        "population_recheck_binding_ok": population_recheck_binding_ok,
        "checklist": checklist,
        "checklist_ok": checklist_ok,
        "geometry_intake": {
            "evaluations": geometry_results,
            "failure_count": len(geometry_failures),
            "all_accepted": geometry_ok,
            "required_checks_count": len(geometry_intake.REQUIRED_CHECKS_21),
            "required_checks": list(geometry_intake.REQUIRED_CHECKS_21),
            "geometry_population_binding": geometry_population_binding,
            "geometry_population_binding_ok": geometry_population_binding_ok,
        },
        "geometry_intake_ok": geometry_ok,
        "geometry_population_binding": geometry_population_binding,
        "geometry_population_binding_ok": geometry_population_binding_ok,
        "preserved_gates": preserved,
        "non_execution_attestation": copy.deepcopy(NON_EXECUTION_ATTESTATION),
        "claim_flags": copy.deepcopy(CLAIM_FLAGS_ALL_FALSE),
        "synthetic_only": True,
        "real_execution_performed": False,
    }


def _is_compact_execution_spec(record: Mapping[str, Any]) -> bool:
    arm = record.get("arm")
    if isinstance(arm, str) and arm.strip():
        return False
    for flag in (
        "baseline_top5",
        "baseline",
        "residual_only",
        "reused_arm",
        "reused",
        "r4_response_reused",
        "shared_response_reuse",
        "shared_batch_calls",
        "r4_call_count",
    ):
        if flag in record and record.get(flag) is not None:
            return False
    return True


def _normalize_execution_record(record: Mapping[str, Any]) -> dict[str, Any]:
    cluster_id = record.get("cluster_id", record.get("target_id"))
    seed = record.get("seed", record.get("seed_value"))
    m = record.get(
        "m",
        record.get("total_candidate_count", record.get("observed_m")),
    )
    v = record.get(
        "v",
        record.get("valid_candidate_count", record.get("observed_v")),
    )
    raw_arm = record.get("arm")
    arm_text = raw_arm if isinstance(raw_arm, str) and raw_arm.strip() else None
    baseline = bool(
        record.get("baseline_top5")
        or record.get("baseline")
        or arm_text in ("baseline_top5", "baseline")
    )
    residual = bool(
        record.get("residual_only")
        or arm_text in ("residual_only", "residual_only_input_reused")
    )
    reused = bool(
        record.get("reused_arm")
        or record.get("reused")
        or record.get("r4_response_reused")
        or record.get("shared_response_reuse")
        or arm_text
        in (
            "reused_arm",
            "shared_response_reuse",
            "shared_response_reused",
            "reuse",
            "reused",
        )
    )
    if arm_text is None:
        if baseline:
            arm_text = "baseline_top5"
        elif residual:
            arm_text = "residual_only"
        elif reused:
            arm_text = "shared_response_reused"
        else:
            arm_text = "pose_score_top5"
    return {
        "cluster_id": cluster_id,
        "seed": seed,
        "m": m,
        "v": v,
        "arm": arm_text,
        "baseline_top5": baseline,
        "residual_only": residual,
        "reused_arm": reused,
        "r4_call_count": record.get("r4_call_count"),
        "shared_batch_calls": record.get("shared_batch_calls"),
        "shared_response_key_present": bool(
            record.get("shared_response_key")
            or record.get("r4_shared_response_key")
            or record.get("r4_response_reused")
            or record.get("reused_arm")
            or record.get("shared_response_reuse")
            or reused
        ),
    }


def _expand_compact_execution_spec(spec: Mapping[str, Any]) -> list[dict[str, Any]]:
    base = {
        "cluster_id": spec.get("cluster_id"),
        "seed": spec.get("seed"),
        "m": spec.get("m"),
        "v": spec.get("v"),
    }
    return [
        {
            **base,
            "arm": "baseline_top5",
            "baseline_top5": True,
            "residual_only": False,
            "reused_arm": False,
            "r4_call_count": None,
            "shared_batch_calls": None,
            "shared_response_key_present": False,
        },
        {
            **base,
            "arm": "pose_score_top5",
            "baseline_top5": False,
            "residual_only": False,
            "reused_arm": False,
            "r4_call_count": None,
            "shared_batch_calls": None,
            "shared_response_key_present": True,
        },
        {
            **base,
            "arm": "vs_rank_top5",
            "baseline_top5": False,
            "residual_only": False,
            "reused_arm": True,
            "r4_call_count": None,
            "shared_batch_calls": None,
            "shared_response_key_present": True,
        },
        {
            **base,
            "arm": "residual_only",
            "baseline_top5": False,
            "residual_only": True,
            "reused_arm": False,
            "r4_call_count": None,
            "shared_batch_calls": None,
            "shared_response_key_present": True,
        },
    ]


def _derive_compact_specs_from_runs(
    target_runs: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for run in target_runs:
        if not isinstance(run, Mapping):
            continue
        target_id = run.get("target_id", run.get("cluster_id"))
        seed = run.get("seed", run.get("seed_value"))
        candidates = run.get("candidates", [])
        if (
            isinstance(target_id, str)
            and target_id
            and isinstance(seed, int)
            and not isinstance(seed, bool)
            and isinstance(candidates, Sequence)
            and not isinstance(candidates, (str, bytes))
        ):
            specs.append(
                {
                    "cluster_id": target_id,
                    "seed": seed,
                    "m": len(candidates),
                    "v": sum(
                        1
                        for item in candidates
                        if isinstance(item, Mapping) and item.get("valid") is True
                    ),
                }
            )
    return specs


def _sanitize_result_claims(result: Mapping[str, Any]) -> dict[str, Any]:
    safe = copy.deepcopy(dict(result))
    safe["raw_w1_confirmatory_claim_allowed"] = safe.get(
        "confirmatory_claim_allowed"
    )
    safe["confirmatory_claim_allowed"] = False
    safe["synthetic_non_authoritative"] = True
    safe["claim_flags"] = copy.deepcopy(CLAIM_FLAGS_ALL_FALSE)
    return safe


def run_offline_annex_and_geometry_analysis(
    *,
    score_direction: str = annex_stats.SCORE_DIRECTION,
    path: str = annex_stats.PATH_B_UNSEALED_101["path"],
    target_runs: Sequence[Mapping[str, Any]] | None = None,
    geometry_runs: Sequence[Mapping[str, Any]] | None = None,
    execution_records: Sequence[Mapping[str, Any]] | None = None,
    budget_records: Sequence[Mapping[str, Any]] | None = None,
    cluster_outcomes: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
    primary_differences: Sequence[Any] | None = None,
    secondary_differences: Mapping[str, Sequence[Any]] | None = None,
    primary_alternative: str = "two-sided",
    scale: int = 1,
    alpha: float = annex_stats.ALPHA_DEFAULT,
    path_a_activation_approved: bool = False,
    sec_top1_separately_approved: bool = False,
    max_r4_candidate_evaluations: int | None = None,
    max_shared_batch_calls: int | None = None,
    max_clusters: int | None = None,
) -> dict[str, Any]:
    """Run W1 budget/stats + W3 geometry controls with fail-closed consistency."""
    annex_stats.require_score_direction(score_direction)
    runs = list(
        target_runs if target_runs is not None else (geometry_runs or [])
    )
    explicit_provided = execution_records is not None or budget_records is not None
    explicit_records = (
        execution_records
        if execution_records is not None
        else budget_records
    )
    _reject_forbidden_tokens(
        ("target_runs", runs),
        ("execution_records", explicit_records),
        ("cluster_outcomes", cluster_outcomes),
        ("primary_differences", primary_differences),
        ("secondary_differences", secondary_differences),
    )
    if not runs:
        raise OfflineHarnessError(
            "EMPTY_CROSS_MODULE_KEYS",
            "no W3 target runs; cannot perform cross-module denominator check",
        )
    seen_w3_keys: set[tuple[str, int]] = set()
    w3_pre_map: dict[tuple[str, int], tuple[int, int]] = {}
    for run in runs:
        if not isinstance(run, Mapping):
            continue
        target_id = run.get("target_id", run.get("cluster_id"))
        seed = run.get("seed", run.get("seed_value"))
        if (
            isinstance(target_id, str)
            and target_id
            and isinstance(seed, int)
            and not isinstance(seed, bool)
        ):
            key = (target_id, seed)
            if key in seen_w3_keys:
                raise OfflineHarnessError(
                    "DUPLICATE_W3_TARGET_SEED",
                    f"duplicate W3 (target_id, seed) key: {key}",
                )
            seen_w3_keys.add(key)
            candidates = run.get("candidates", [])
            if isinstance(candidates, Sequence) and not isinstance(
                candidates, (str, bytes)
            ):
                w3_pre_map[key] = (
                    len(candidates),
                    sum(
                        1
                        for item in candidates
                        if isinstance(item, Mapping)
                        and item.get("valid") is True
                    ),
                )
    normalized_records: list[dict[str, Any]] = []
    if explicit_provided:
        if isinstance(explicit_records, Mapping):
            raw_records = [explicit_records]
        elif isinstance(explicit_records, Sequence) and not isinstance(
            explicit_records, (str, bytes)
        ):
            raw_records = list(explicit_records)
        else:
            raise OfflineHarnessError(
                "INVALID_EXECUTION_RECORDS",
                "execution records must be a sequence of mappings",
            )
        if len(raw_records) == 0:
            raise OfflineHarnessError(
                "EMPTY_CROSS_MODULE_KEYS",
                "no W1 budget execution records supplied",
            )
        for item in raw_records:
            if not isinstance(item, Mapping):
                raise OfflineHarnessError(
                    "INVALID_EXECUTION_RECORDS",
                    "each W1 execution record must be a mapping",
                )
            if _is_compact_execution_spec(item):
                base = _normalize_execution_record(item)
                pref_key = (str(base.get("cluster_id")), base.get("seed"))
                if pref_key in w3_pre_map:
                    if base.get("m") is None:
                        base["m"] = w3_pre_map[pref_key][0]
                    if base.get("v") is None:
                        base["v"] = w3_pre_map[pref_key][1]
                normalized_records.extend(
                    _expand_compact_execution_spec(base)
                )
            else:
                record = _normalize_execution_record(item)
                pref_key = (str(record.get("cluster_id")), record.get("seed"))
                if pref_key in w3_pre_map:
                    if record.get("m") is None:
                        record["m"] = w3_pre_map[pref_key][0]
                    if record.get("v") is None:
                        record["v"] = w3_pre_map[pref_key][1]
                normalized_records.append(record)
    else:
        compact_specs = _derive_compact_specs_from_runs(runs)
        for spec in compact_specs:
            normalized_records.extend(_expand_compact_execution_spec(spec))
    if not normalized_records:
        raise OfflineHarnessError(
            "EMPTY_CROSS_MODULE_KEYS",
            "no W1 budget execution records available for cross-check",
        )
    tracker = annex_stats.AnnexBudgetTracker(
        path,
        score_direction=score_direction,
        max_r4_candidate_evaluations=max_r4_candidate_evaluations,
        max_shared_batch_calls=max_shared_batch_calls,
        max_clusters=max_clusters,
    )
    for record in normalized_records:
        kwargs: dict[str, Any] = {"arm": record["arm"]}
        if record.get("r4_call_count") is not None:
            kwargs["r4_call_count"] = record["r4_call_count"]
        if record.get("shared_batch_calls") is not None:
            kwargs["shared_batch_calls"] = record["shared_batch_calls"]
        if record.get("baseline_top5") is True:
            kwargs["baseline_top5"] = True
        if record.get("residual_only") is True:
            kwargs["residual_only"] = True
        if record.get("reused_arm") is True:
            kwargs["reused_arm"] = True
        tracker.record_execution(
            record["cluster_id"],
            record["seed"],
            record["m"],
            record["v"],
            **kwargs,
        )
    budget_summary = tracker.summary()
    executions = copy.deepcopy(tracker.executions)
    w1_map: dict[tuple[str, int], tuple[int, int]] = {}
    for record in executions:
        key = (str(record.get("cluster_id")), int(record.get("seed")))
        denom = (record.get("m"), record.get("v"))
        if key in w1_map and w1_map[key] != denom:
            raise OfflineHarnessError(
                "W1_ARM_DENOMINATOR_MISMATCH",
                f"W1 arm records for {key} disagree on (m, v): {w1_map[key]} vs {denom}",
            )
        if not (
            type(denom[0]) is int
            and type(denom[1]) is int
            and denom[0] >= 0
            and 0 <= denom[1] <= denom[0]
        ):
            raise OfflineHarnessError(
                "W1_ARM_DENOMINATOR_INVALID",
                f"W1 arm record for {key} has invalid strict-int (m, v): {denom}",
            )
        w1_map[key] = denom
    if not w1_map:
        raise OfflineHarnessError(
            "EMPTY_CROSS_MODULE_KEYS",
            "W1 execution records yielded no (cluster_id, seed) keys",
        )
    baseline_records = [r for r in executions if r.get("baseline_top5") is True]
    residual_records = [r for r in executions if r.get("residual_only") is True]
    reused_records = [r for r in executions if r.get("reused_arm") is True]
    initial_records = [
        r
        for r in executions
        if not r.get("baseline_top5")
        and not r.get("residual_only")
        and not r.get("reused_arm")
    ]
    per_key_arm_counts: dict[tuple[str, int], int] = {}
    for record in executions:
        key = (str(record.get("cluster_id")), int(record.get("seed")))
        per_key_arm_counts[key] = per_key_arm_counts.get(key, 0) + 1
    budget_result = {
        "summary": budget_summary,
        "executions": executions,
        "baseline_top5_r4_call_count_total": sum(
            int(r.get("r4_call_count", 0)) for r in baseline_records
        ),
        "residual_only_r4_call_count_total": sum(
            int(r.get("r4_call_count", 0)) for r in residual_records
        ),
        "shared_response_reuse_r4_call_count_total": sum(
            int(r.get("r4_call_count", 0)) for r in reused_records
        ),
        "initial_r4_call_count_total": sum(
            int(r.get("r4_call_count", 0)) for r in initial_records
        ),
        "initial_shared_batch_calls_total": sum(
            int(r.get("shared_batch_calls", 0)) for r in initial_records
        ),
        "baseline_top5_zero_r4_calls": all(
            r.get("r4_call_count") == 0 for r in baseline_records
        ),
        "residual_only_zero_r4_calls": all(
            r.get("r4_call_count") == 0 for r in residual_records
        ),
        "shared_response_reuse_zero_r4_calls": all(
            r.get("r4_call_count") == 0 for r in reused_records
        ),
        "baseline_top5_record_count": len(baseline_records),
        "residual_only_record_count": len(residual_records),
        "shared_response_reuse_record_count": len(reused_records),
        "initial_record_count": len(initial_records),
        "shared_response_reuse_present": bool(reused_records),
        "multi_arm_same_cluster_seed_present": bool(
            per_key_arm_counts
            and max(per_key_arm_counts.values()) > 1
        ),
        "max_arm_records_per_cluster_seed": max(
            per_key_arm_counts.values(), default=0
        ),
        "residual_only_additional_r4_calls": annex_stats.RESIDUAL_ONLY_ADDITIONAL_R4_CALLS,
        "all_structure_sensitivity_budget_status": annex_stats.ALL_STRUCTURE_SENSITIVITY_BUDGET_STATUS,
    }

    if cluster_outcomes is None:
        outcomes_input: Any = {}
    elif isinstance(cluster_outcomes, Mapping):
        outcomes_input = copy.deepcopy(dict(cluster_outcomes))
    else:
        outcomes_input = copy.deepcopy(list(cluster_outcomes))
    outcome_aggregation = annex_stats.aggregate_cluster_outcomes(
        outcomes_input,
        path=path,
        score_direction=score_direction,
        path_a_activation_approved=path_a_activation_approved,
    )
    reasons_acc: set[str] = set()
    raw_reasons = outcome_aggregation.get("r02_failure_reasons", [])
    if isinstance(raw_reasons, Sequence) and not isinstance(raw_reasons, (str, bytes)):
        reasons_acc.update(str(item) for item in raw_reasons)
    for container_key in (
        "raw_state_table",
        "primary_table",
        "per_variant",
    ):
        container = outcome_aggregation.get(container_key, {})
        if isinstance(container, Mapping):
            for variant_row in container.values():
                if not isinstance(variant_row, Mapping):
                    continue
                variant_reasons = variant_row.get("r02_failure_reasons", [])
                if isinstance(variant_reasons, Sequence) and not isinstance(
                    variant_reasons, (str, bytes)
                ):
                    reasons_acc.update(str(item) for item in variant_reasons)
    reason_order = getattr(
        annex_stats,
        "R02_FAILURE_REASON_ORDER",
        (
            "no_valid_candidates",
            "candidate_pool_shortfall",
            "coverage_partial",
            "coverage_unavailable",
            "invalid_pose_score",
        ),
    )
    ordered_reasons = [reason for reason in reason_order if reason in reasons_acc]
    ordered_reasons.extend(sorted(reasons_acc - set(ordered_reasons)))
    r02_failure_reasons = ordered_reasons
    missing_paired_clusters = outcome_aggregation.get(
        "missing_paired_counterpart_clusters", []
    )
    if not isinstance(missing_paired_clusters, Sequence) or isinstance(
        missing_paired_clusters, (str, bytes)
    ):
        missing_paired_clusters = []
    missing_paired_clusters = [
        str(item) for item in missing_paired_clusters
    ]
    raw_missing_count = outcome_aggregation.get(
        "missing_paired_counterpart_count"
    )
    if type(raw_missing_count) is int and raw_missing_count >= 0:
        missing_paired_counterpart_count = raw_missing_count
    else:
        missing_paired_counterpart_count = len(missing_paired_clusters)
    fail_closed_stop = bool(
        outcome_aggregation.get("fail_closed_stop") is True
        or outcome_aggregation.get("immediate_fail_closed_stop") is True
    )
    partial_with_failures = bool(
        outcome_aggregation.get("partial_with_failures") is True
        or outcome_aggregation.get("total_unknown_count", 0) > 0
        or missing_paired_counterpart_count > 0
        or bool(r02_failure_reasons)
        or fail_closed_stop
        or any(
            isinstance(variant, Mapping)
            and variant.get("partial_with_failures") is True
            for variant in outcome_aggregation.get(
                "primary_table", {}
            ).values()
        )
    )
    for container_key in ("raw_state_table", "primary_table", "per_variant"):
        container = outcome_aggregation.get(container_key, {})
        if isinstance(container, Mapping):
            for variant_row in container.values():
                if (
                    isinstance(variant_row, Mapping)
                    and variant_row.get("fail_closed_stop") is True
                ):
                    fail_closed_stop = True
    aggregate_confirmatory_test_eligible = outcome_aggregation.get(
        "confirmatory_test_eligible"
    )
    if isinstance(aggregate_confirmatory_test_eligible, bool):
        confirmatory_test_eligible = aggregate_confirmatory_test_eligible
    else:
        min_clusters = getattr(
            annex_stats, "MIN_CONFIRMATORY_CLUSTERS", 100
        )
        evaluable = outcome_aggregation.get(
            "evaluable_count",
            outcome_aggregation.get(
                "primary_paired_complete_cluster_count", 0
            ),
        )
        confirmatory_test_eligible = bool(
            path == annex_stats.PATH_A_LOCK1_150["path"]
            and path_a_activation_approved is True
            and partial_with_failures is False
            and fail_closed_stop is False
            and isinstance(evaluable, int)
            and not isinstance(evaluable, bool)
            and evaluable >= min_clusters
            and not r02_failure_reasons
        )
    if primary_differences is None:
        paired = outcome_aggregation.get("primary_paired_differences", {})
        primary_diffs = [paired[key] for key in sorted(paired)]
    else:
        primary_diffs = list(primary_differences)
    secondary_input = (
        {
            str(key): list(value)
            for key, value in secondary_differences.items()
        }
        if secondary_differences is not None
        else {}
    )
    hypothesis_family = annex_stats.evaluate_annex_hypothesis_family(
        primary_diffs,
        secondary_differences=secondary_input,
        path=path,
        scale=scale,
        primary_alternative=primary_alternative,
        alpha=alpha,
        score_direction=score_direction,
        path_a_activation_approved=path_a_activation_approved,
        sec_top1_separately_approved=sec_top1_separately_approved,
        partial_with_failures=partial_with_failures,
        r02_failure_reasons=r02_failure_reasons,
        fail_closed_stop=fail_closed_stop,
    )

    geometry_controls = geometry_intake.evaluate_multitarget_geometry_controls(runs)
    w3_map: dict[tuple[str, int], tuple[int, int]] = {}
    for run in geometry_controls.get("runs", []):
        key = (str(run.get("target_id")), int(run.get("seed")))
        if key in w3_map:
            raise OfflineHarnessError(
                "DUPLICATE_W3_TARGET_SEED",
                f"duplicate W3 (target_id, seed) key in controls result: {key}",
            )
        w3_map[key] = (
            run.get("total_candidate_count_m"),
            run.get("valid_candidate_count_v"),
        )
    if not w3_map:
        raise OfflineHarnessError(
            "EMPTY_CROSS_MODULE_KEYS",
            "W3 geometry controls yielded no (target_id, seed) keys",
        )
    w1_keys = set(w1_map)
    w3_keys = set(w3_map)
    missing_in_w1 = sorted(w3_keys - w1_keys)
    missing_in_w3 = sorted(w1_keys - w3_keys)
    if missing_in_w1 or missing_in_w3:
        raise OfflineHarnessError(
            "CROSS_MODULE_KEY_SET_MISMATCH",
            f"W1/W3 key sets differ: missing_in_w1={missing_in_w1}; "
            f"missing_in_w3={missing_in_w3}",
        )
    common_keys = sorted(w1_keys)
    if not common_keys or len(common_keys) != len(w1_map) or len(common_keys) != len(w3_map):
        raise OfflineHarnessError(
            "EMPTY_CROSS_MODULE_KEYS",
            "no comparable W1/W3 (target_id, seed) keys",
        )
    mismatches: list[dict[str, Any]] = []
    for key in common_keys:
        w1_m, w1_v = w1_map[key]
        w3_m, w3_v = w3_map[key]
        if not (
            type(w1_m) is int
            and type(w1_v) is int
            and type(w3_m) is int
            and type(w3_v) is int
            and w1_m == w3_m
            and w1_v == w3_v
        ):
            mismatches.append(
                {
                    "target_id": key[0],
                    "seed": key[1],
                    "w1_m_v": [w1_m, w1_v],
                    "w3_m_v": [w3_m, w3_v],
                }
            )
    if mismatches:
        details = "; ".join(
            f"({m['target_id']}, seed={m['seed']}): W1={m['w1_m_v']} vs W3={m['w3_m_v']}"
            for m in mismatches[:5]
        )
        raise OfflineHarnessError(
            "CROSS_MODULE_DENOMINATOR_MISMATCH",
            f"W1/W3 (m, v) mismatch: {details}",
        )

    safe_aggregation = _sanitize_result_claims(outcome_aggregation)
    safe_aggregation["partial_with_failures"] = partial_with_failures
    safe_aggregation["r02_failure_reasons"] = list(r02_failure_reasons)
    safe_aggregation["fail_closed_stop"] = bool(fail_closed_stop)
    safe_aggregation["confirmatory_test_eligible"] = bool(
        confirmatory_test_eligible
    )
    safe_aggregation["missing_paired_counterpart_count"] = int(
        missing_paired_counterpart_count
    )
    safe_aggregation["missing_paired_counterpart_clusters"] = list(
        missing_paired_clusters
    )
    safe_hypothesis = _sanitize_result_claims(hypothesis_family)
    safe_hypothesis["confirmatory_test_eligible"] = bool(
        confirmatory_test_eligible
    )
    safe_hypothesis["missing_paired_counterpart_count"] = int(
        missing_paired_counterpart_count
    )
    safe_hypothesis["missing_paired_counterpart_clusters"] = list(
        missing_paired_clusters
    )
    preserved = build_preserved_gate_snapshot()
    return {
        "schema_id": ANNEX_ANALYSIS_SCHEMA_ID,
        "status": "OFFLINE_SYNTHETIC_ANALYSIS_ONLY",
        "execution_performed": False,
        "synthetic_only": True,
        "score_direction": annex_stats.SCORE_DIRECTION,
        "path": path,
        "partial_with_failures": partial_with_failures,
        "missing_paired_counterpart_count": int(
            missing_paired_counterpart_count
        ),
        "missing_paired_counterpart_clusters": list(
            missing_paired_clusters
        ),
        "r02_failure_reasons": list(r02_failure_reasons),
        "fail_closed_stop": bool(fail_closed_stop),
        "confirmatory_test_eligible": bool(confirmatory_test_eligible),
        "budget": budget_result,
        "outcome_aggregation": safe_aggregation,
        "hypothesis_family": safe_hypothesis,
        "geometry_controls": geometry_controls,
        "cross_module_consistency": {
            "compared_key_count": len(common_keys),
            "w1_key_count": len(w1_map),
            "w3_key_count": len(w3_map),
            "matched_key_count": len(common_keys),
            "mismatch_count": 0,
            "missing_in_w1": [],
            "missing_in_w3": [],
            "mismatches": [],
            "common_keys": [
                {"target_id": key[0], "seed": key[1]} for key in common_keys
            ],
            "w1_records": [
                {"cluster_id": key[0], "seed": key[1], "m": value[0], "v": value[1]}
                for key, value in sorted(w1_map.items())
            ],
            "w3_runs": [
                {"target_id": key[0], "seed": key[1], "m": value[0], "v": value[1]}
                for key, value in sorted(w3_map.items())
            ],
            "passed": True,
        },
        "preserved_gates": preserved,
        "non_execution_attestation": copy.deepcopy(NON_EXECUTION_ATTESTATION),
        "sealing_executed": False,
        "lock1_sealing_allowed": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "real_execution_authorized": False,
        "authorized_independent_evaluation_units": 0,
        "claim_flags": copy.deepcopy(CLAIM_FLAGS_ALL_FALSE),
        "confirmatory_claim_allowed": False,
    }


__all__ = [
    "HARNESS_SCHEMA_ID",
    "PREFLIGHT_SCHEMA_ID",
    "ANNEX_ANALYSIS_SCHEMA_ID",
    "INTEGRATION_BASE_COMMIT",
    "FORBIDDEN_EXPOSURE_TOKENS",
    "NON_EXECUTION_ATTESTATION",
    "CLAIM_FLAGS_ALL_FALSE",
    "OfflineHarnessError",
    "build_preserved_gate_snapshot",
    "run_path_a_expansion_preflight",
    "run_offline_annex_and_geometry_analysis",
]
