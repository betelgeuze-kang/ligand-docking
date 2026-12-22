"""Read-only reconciliation of the available historical P0 evidence.

The numbers below are historical.  Most are verified in current documents,
while the V1.1 archive checks were verified in the base repository without
executing the archive or rerunning a cohort.  Status labels keep those prior
observations separate from remaining causal or fresh-cohort uncertainties.

This module returns a static declaration from that prior evidence.  It does not
read the archive and does not execute or recompute the historical cohort.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .diagnostics import ValidityDiagnosticError


HISTORICAL_SCHEMA_ID = "betelgeuze.docking.p0_historical_reconciliation/1.0.0"
V11_ARCHIVE_NAME = (
    "v7-source-paired-clearance-v11-6a749540-ab.tar.zst"
)
V11_ARCHIVE_SHA256 = (
    "7a2561f646f3cf5434de6c79ed797073ac1b7e034e4fcd2291755a58128f5e98"
)


@dataclass(frozen=True)
class HistoricalCount:
    name: str
    value: int
    status: str
    source: str
    note: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "value": self.value,
            "status": self.status,
            "source": self.source,
            "note": self.note,
        }


@dataclass(frozen=True)
class HistoricalReconciliation:
    schema_id: str
    fixed_case_count: int
    scored_case_count: int
    candidates_per_scored_case: int
    scored_candidate_count: int
    preprocessing_failure_count: int
    counts: tuple[HistoricalCount, ...]
    unknown: tuple[str, ...]
    archive_name: str
    archive_sha256: str
    archive_present_in_worktree: bool
    archive_member_count: int | None
    archive_compressed_bytes: int | None
    archive_expanded_bytes: int | None
    notes: tuple[str, ...]
    claim_safe: bool = False
    archive_present_in_base_repo: bool = False
    evidence_mode: str = "static_declaration_not_runtime_recomputation"
    runtime_recomputed: bool = False

    def get(self, name: str) -> HistoricalCount:
        for item in self.counts:
            if item.name == name:
                return item
        raise ValidityDiagnosticError(
            "unknown_historical_count",
            f"historical count {name!r} is not recorded",
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_id": self.schema_id,
            "evidence_mode": self.evidence_mode,
            "runtime_recomputed": self.runtime_recomputed,
            "fixed_case_count": self.fixed_case_count,
            "scored_case_count": self.scored_case_count,
            "candidates_per_scored_case": self.candidates_per_scored_case,
            "scored_candidate_count": self.scored_candidate_count,
            "preprocessing_failure_count": self.preprocessing_failure_count,
            "counts": [item.to_dict() for item in self.counts],
            "unknown": list(self.unknown),
            "archive": {
                "name": self.archive_name,
                "sha256": self.archive_sha256,
                "present_in_worktree": self.archive_present_in_worktree,
                "present_in_base_repo": self.archive_present_in_base_repo,
                "member_count": self.archive_member_count,
                "compressed_bytes": self.archive_compressed_bytes,
                "expanded_bytes": self.archive_expanded_bytes,
            },
            "notes": list(self.notes),
            "claim_safe": False,
        }


def reconcile_historical_cohort() -> HistoricalReconciliation:
    """Return the static historical reconciliation without rerunning a cohort.

    ``evidence_mode`` and ``runtime_recomputed`` distinguish this static
    declaration from a live archive read or cohort recomputation.  The
    ``verified_in_*`` count statuses describe prior documentary/archive checks.
    """

    counts = (
        HistoricalCount(
            name="fixed_cases",
            value=9,
            status="verified_in_current_docs",
            source="docs/engine_v2_stage0_status.md; docs/engine_v2_true_conformer_development_ab.md",
            note="eight scored cases plus one preparation failure",
        ),
        HistoricalCount(
            name="scored_cases",
            value=8,
            status="verified_in_current_docs",
            source="docs/engine_v2_true_conformer_development_ab.md",
            note="6M73_FNR retained as the ninth case",
        ),
        HistoricalCount(
            name="candidates_per_scored_case",
            value=64,
            status="verified_in_current_docs",
            source="docs/engine_v2_true_conformer_development_ab.md",
        ),
        HistoricalCount(
            name="scored_candidates",
            value=512,
            status="verified_arithmetic",
            source="8 scored cases x 64 candidates",
            note="the one preparation failure contributes zero candidates",
        ),
        HistoricalCount(
            name="preprocessing_failures",
            value=1,
            status="verified_in_current_docs",
            source="docs/engine_v2_stage0_status.md; docs/engine_v2_true_conformer_development_ab.md",
            note="6M73_FNR unsupported_large_ring_system",
        ),
        HistoricalCount(
            name="v7_exact_valid",
            value=7,
            status="verified_in_current_docs",
            source="docs/engine_v2_true_conformer_development_ab.md; docs/engine_v2_source_paired_torsion_rescue_development_ab.md",
            note="exact-valid candidate count across the 512-candidate denominator",
        ),
        HistoricalCount(
            name="v7_selection_eligible_baseline",
            value=31,
            status="verified_in_current_docs",
            source="docs/engine_v2_source_paired_torsion_rescue_development_ab.md",
            note="selection-eligible count before torsion rescue",
        ),
        HistoricalCount(
            name="v7_selection_eligible_after_torsion_rescue",
            value=30,
            status="verified_in_current_docs",
            source="docs/engine_v2_source_paired_torsion_rescue_development_ab.md",
        ),
        HistoricalCount(
            name="v7_selection_eligible_not_exact_valid",
            value=24,
            status="verified_in_v11_archive",
            source="V1.1 archive baseline nine summary and per-candidate selection_eligible/posebusters_failed_check_ids",
            note="31 selection-eligible minus 7 exact-valid; direct recount confirms all 7 exact-valid candidates are selection-eligible; rescue is 30 minus 7 = 23",
        ),
        HistoricalCount(
            name="v7_protein_min_distance_failure",
            value=502,
            status="verified_in_current_docs",
            source="docs/engine_v2_v8_clearance_development_ab.md",
        ),
        HistoricalCount(
            name="v7_volume_overlap_failure",
            value=449,
            status="verified_in_current_docs",
            source="docs/engine_v2_v8_clearance_development_ab.md",
        ),
        HistoricalCount(
            name="v8_protein_min_distance_failure",
            value=500,
            status="verified_in_current_docs",
            source="docs/engine_v2_v8_clearance_development_ab.md",
        ),
        HistoricalCount(
            name="v8_volume_overlap_failure",
            value=445,
            status="verified_in_current_docs",
            source="docs/engine_v2_v8_clearance_development_ab.md",
        ),
        HistoricalCount(
            name="v7_posebusters_failure_labels",
            value=1573,
            status="verified_in_current_docs",
            source="docs/engine_v2_v8_clearance_development_ab.md",
            note="sum of multi-label failure findings; not a count of unique candidates",
        ),
        HistoricalCount(
            name="v8_posebusters_failure_labels",
            value=1564,
            status="verified_in_current_docs",
            source="docs/engine_v2_v8_clearance_development_ab.md",
        ),
        HistoricalCount(
            name="task_supplied_internal_energy_failure",
            value=185,
            status="verified_in_v11_archive",
            source="V1.1 archive baseline/rescue nine summaries and per-candidate posebusters_failed_check_ids recount",
            note="confirmed 185 in both baseline and rescue; count name retained for API compatibility",
        ),
        HistoricalCount(
            name="task_supplied_internal_steric_clash_failure",
            value=157,
            status="verified_in_v11_archive",
            source="V1.1 archive baseline/rescue nine summaries and per-candidate posebusters_failed_check_ids recount",
            note="confirmed 157 in both baseline and rescue; count name retained for API compatibility",
        ),
    )
    return HistoricalReconciliation(
        schema_id=HISTORICAL_SCHEMA_ID,
        fixed_case_count=9,
        scored_case_count=8,
        candidates_per_scored_case=64,
        scored_candidate_count=8 * 64,
        preprocessing_failure_count=1,
        counts=counts,
        unknown=(
            "causal attribution of failure counts from static, multi-label selection tables",
            "exact PoseBusters version and rule-by-rule equivalence mapping",
            "fresh uncontaminated cohort performance; HOLD_ALL_ARMS unchanged",
        ),
        archive_name=V11_ARCHIVE_NAME,
        archive_sha256=V11_ARCHIVE_SHA256,
        archive_present_in_worktree=False,
        archive_member_count=59,
        archive_compressed_bytes=505_161,
        archive_expanded_bytes=21_367_212,
        archive_present_in_base_repo=True,
        notes=(
            "V1.1 archive exists in the base repository at .betelgeuze/stage0-development/archives; its SHA-256, 59 members, 505161 bytes, and 21367212 unpacked bytes were verified locally without executing archive contents",
            "internal-energy 185, internal-steric-clash 157, and selection-eligible-not-exact-valid 24 were reverified from V1.1 archive summaries and per-candidate failed-check IDs",
            "all counts are historical and contaminated; no fresh docking, scoring, evaluation, or MD call was made",
            "HOLD_ALL_ARMS remains in force; scientific performance is UNKNOWN",
        ),
    )
