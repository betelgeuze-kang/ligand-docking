"""R7-1B REV8 selection rules (static, fail-closed)

REV8 consumes the corrected enumeration accounting of the correspondence
contract. A row that carries the REV8 counter columns must satisfy the typed
counter invariants (``enumeration_visited == graph_valid_count +
graph_rejected_count``, ``exhaustive == (visited == total)`` for a recorded
enumeration, ``rmsd_evaluated_count <= graph_valid_count``); a violated counter
set is never promoted, it becomes ``UNIQUENESS_UNVERIFIED`` with
``FLAG_UNIQUENESS_EVIDENCE_INVALID``. Because ``enumeration_visited`` now counts
graph-rejected visits too, the completeness of an enumeration is read from the
counters instead of from the graph-valid ``visited`` column. Stored REV7 rows
carry no counter columns and keep the exact REV7 reading, so every stored REV7
eligibility outcome is unchanged. The decision contract id stays
``r7-1b7-selection-rules/1.0.0``: the status table did not change, only the
validation of the row input did.

REV7 fixes the reviewer P0-3 frame-evidence external cross-check: the real
eligibility path (:func:`decide_with_pins`, used by the runner's real row path)
compares a row's declared frame provenance against the approved table
(target -> complex PDB sha256) and the approved complex-freeze sha256, rejects
synthetic-fixture evidence in the real population, and rejects a row that
transplants another target's otherwise valid evidence. The simpler
:func:`decide` with no pins remains for isolated synthetic checks; supplying
pins is fail-closed (unknown target / absent pin / malformed pins reject).

REV6 fixed the two reviewer P0 defects of REV5:

* frame evidence is never inferred from a correspondence result. ``PRIMARY``
  requires validated reference-frame provenance (``validate_frame_evidence``)
  in addition to a unique mapping, the exact shared status vocabulary, the
  correspondence contract ID and a ``PASS`` numbered role. A missing, blank,
  contradictory or tampered declaration is rejected with
  ``EXCLUDED_REFERENCE_FRAME_EVIDENCE`` and
  ``FLAG_REFERENCE_FRAME_EVIDENCE_MISSING`` - never silently promoted.
* a unique-mapping claim is only accepted when ``exhaustive`` is exactly the
  literal ``"true"`` and ``visited``/``total`` are non-negative integers with
  ``visited == total > 0``. Any malformed value (empty string, ``false``,
  ``True``, ``yes``, ``-1``, ``1.0``, missing) yields ``UNIQUENESS_UNVERIFIED``
  with ``FLAG_UNIQUENESS_EVIDENCE_INVALID``.

REV3 fixed the eligibility/compute mismatch the reviewer found:

* The correspondence module returns authoritative statuses that must be passed
  through verbatim. ``UNIQUE_MAPPING`` is the only status that may become
  ``PRIMARY``; ``AMBIGUOUS_MAPPING`` becomes a sensitivity row,
  ``UNIQUENESS_UNVERIFIED`` stays explicitly unverified, and
  ``INVALID_MAPPING`` is excluded. A row that claims the REV3 metric contract
  but carries no status is rejected, never defaulted to eligible.
* Copy equivalence is no longer assumed from a 0.5 Å aligned-RMSD gap: numbered
  rows of 4ivc are retained as ``COPY_EQUIVALENCE_UNVERIFIED`` and cannot enter
  the primary population. Chain selection never happens here.

Legacy rows (any older correspondence contract, including the R7-1B2 one) are
preserved as ``LEGACY_DIAGNOSTIC``. No molecule I/O, scoring, docking or
minimisation happens in this module.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from betelgeuze_engine_v2.docking import r7_correspondence_contract as correspondence

CONTRACT_ID = "r7-1b7-selection-rules/1.0.0"

CORRESPONDENCE_CONTRACT = correspondence.CONTRACT_ID
LEGACY_CORRESPONDENCE_CONTRACTS = frozenset(
    {
        "r7-1a3b-correspondence/1.0.0",
        "r7-1b-selection-rules/1.0.0",
        "r7-1b2-correspondence/1.0.0",
        "r7-1b3-correspondence/1.0.0",
        "r7-1b3-selection-rules/1.2.0",
        "r7-1b4-correspondence/1.0.0",
        "r7-1b4-selection-rules/1.3.0",
        "r7-1b5-correspondence/1.0.0",
        "r7-1b5-selection-rules/1.4.0",
        "r7-1b6-correspondence/1.0.0",
        "r7-1b6-selection-rules/1.0.0",
    }
)

#: Statuses that may appear in a row's ``correspondence_status``.
MAPPING_STATUSES = frozenset(
    {
        correspondence.UNIQUE_MAPPING,
        correspondence.AMBIGUOUS_MAPPING,
        correspondence.UNIQUENESS_UNVERIFIED,
        correspondence.INVALID_MAPPING,
        correspondence.ELEMENT_ONLY_MAPPING,
    }
)

PRIMARY = "PRIMARY"
SENSITIVITY_MAPPING_AMBIGUOUS = "SENSITIVITY_MAPPING_AMBIGUOUS"
SENSITIVITY_ELEMENT_ONLY = "SENSITIVITY_ELEMENT_ONLY"
UNIQUENESS_UNVERIFIED = "UNIQUENESS_UNVERIFIED"
COPY_EQUIVALENCE_UNVERIFIED = "COPY_EQUIVALENCE_UNVERIFIED"
LEGACY_DIAGNOSTIC = "LEGACY_DIAGNOSTIC"
EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS = "EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS"
EXCLUDED_COPY_AMBIGUOUS = "EXCLUDED_COPY_AMBIGUOUS"
EXCLUDED_INVALID_MAPPING = "EXCLUDED_INVALID_MAPPING"
EXCLUDED_MISSING_CORRESPONDENCE_STATUS = "EXCLUDED_MISSING_CORRESPONDENCE_STATUS"
EXCLUDED_REFERENCE_ALIAS = "EXCLUDED_REFERENCE_ALIAS"
EXCLUDED_FORMAT_MISMATCH = "EXCLUDED_FORMAT_MISMATCH"
EXCLUDED_NOT_RUN = "EXCLUDED_NOT_RUN"
EXCLUDED_NO_EVIDENCE = "EXCLUDED_NO_EVIDENCE"
EXCLUDED_REFERENCE_FRAME_EVIDENCE = "EXCLUDED_REFERENCE_FRAME_EVIDENCE"
EXCLUDED_POCKET_EVIDENCE = "EXCLUDED_POCKET_EVIDENCE"

#: Diagnostic flags that never change eligibility.
FLAG_FRAME_OFFSET = "FRAME_OFFSET_DIAGNOSTIC"
FLAG_REFERENCE_FRAME_EVIDENCE_MISSING = "REFERENCE_FRAME_EVIDENCE_MISSING"
#: Backwards-compatible alias (REV5 name).
FLAG_REFERENCE_FRAME = FLAG_REFERENCE_FRAME_EVIDENCE_MISSING
FLAG_UNIQUENESS_EVIDENCE_INVALID = "UNIQUENESS_EVIDENCE_INVALID"
FLAG_POCKET_EVIDENCE_INVALID = "POCKET_EVIDENCE_INVALID"
FLAG_LEGACY_COPY_EQUIVALENT = "SYMMETRIC_COPY_EQUIVALENT"
FLAG_MARGINAL_MAPPING = "MARGINAL_MAPPING_GAP"
SHARED_REFERENCE_FRAME = correspondence.SHARED_COMPLEX_FRAME
#: The only receptor-pocket status that may back a PRIMARY row.
POCKET_SUBSET_VERIFIED = "SUBSET_VERIFIED"

#: Non-excluded eligibilities. Together with ``EXCLUDED_ELIGIBILITIES`` they
#: must account for every input row exactly once (denominator identity).
COUNTED_ELIGIBILITIES = frozenset(
    {
        PRIMARY,
        SENSITIVITY_MAPPING_AMBIGUOUS,
        SENSITIVITY_ELEMENT_ONLY,
        UNIQUENESS_UNVERIFIED,
        COPY_EQUIVALENCE_UNVERIFIED,
        LEGACY_DIAGNOSTIC,
    }
)
EXCLUDED_ELIGIBILITIES = frozenset(
    {
        EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS,
        EXCLUDED_COPY_AMBIGUOUS,
        EXCLUDED_INVALID_MAPPING,
        EXCLUDED_MISSING_CORRESPONDENCE_STATUS,
        EXCLUDED_REFERENCE_ALIAS,
        EXCLUDED_FORMAT_MISMATCH,
        EXCLUDED_NOT_RUN,
        EXCLUDED_NO_EVIDENCE,
        EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        EXCLUDED_POCKET_EVIDENCE,
    }
)


def eligibility_denominator(
    counts: Mapping[str, int], total_rows: int
) -> dict:
    """Check that every input row is accounted for exactly once.

    ``EXCLUDED_*`` statuses and every counted/non-excluded status are valid
    buckets. Unknown statuses, negative counts, or a sum different from
    ``total_rows`` make the accounting fail closed.
    """
    accounted = 0
    unexpected: list[str] = []
    negative: list[str] = []
    for eligibility, count in sorted(counts.items()):
        if isinstance(count, bool) or not isinstance(count, int):
            unexpected.append(str(eligibility))
            continue
        if count < 0:
            negative.append(str(eligibility))
            continue
        if eligibility in COUNTED_ELIGIBILITIES or eligibility in EXCLUDED_ELIGIBILITIES:
            accounted += count
        else:
            unexpected.append(str(eligibility))
    if isinstance(total_rows, bool) or not isinstance(total_rows, int):
        total = 0
        unexpected.append("total_rows")
    else:
        total = total_rows
    return {
        "total_rows": total,
        "accounted_rows": accounted,
        "unaccounted_rows": total - accounted,
        "unexpected_eligibilities": unexpected,
        "negative_counts": negative,
        "ok": accounted == total and not unexpected and not negative,
    }


#: Approved real-population frame pins (Wave 2). A row's target selects the
#: approved complex PDB sha256; the freeze file itself is pinned separately.
APPROVED_COMPLEX_SHA256: dict[str, str] = {
    "1gpk": "e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08",
    "2xb8": "72cf49407f23d6649d7f67c505cc0a5f6ea774a059b9265a8faba331bbb8d652",
    "3b27": "27c68d5b56c8dc62c91dd057b8c4bff3cb405aac35a9165caada7b1ff1324361",
    "3uo4": "c3d819db7b24e3be4306cec4ce15b2765c9eaad350fdd6b7f14ccb29f693d372",
    "4ivc": "c1a395e4f3d53078b1ac56dd93fd09dd83db35f9a18637e05717a918e60a8d6f",
}
APPROVED_FREEZE_SHA256 = (
    "a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30"
)
APPROVED_TARGETS = frozenset(APPROVED_COMPLEX_SHA256)
APPROVED_FRAME_PINS = {
    "complex_sha256_by_target": APPROVED_COMPLEX_SHA256,
    "freeze_sha256": APPROVED_FREEZE_SHA256,
    "frame_evidence_contract": correspondence.FRAME_EVIDENCE_CONTRACT,
    "required_kind": correspondence.FRAME_KIND_FROZEN_COMPLEX,
}


@dataclass(frozen=True)
class Eligibility:
    file: str
    target: str
    role: str
    eligibility: str
    metric_contract: str = ""
    correspondence_status: str = ""
    frame_offset_angstrom: str = ""
    mapping_gap_angstrom: str = ""
    mapping_sha256: str = ""
    copy_status: str = ""
    reason: str = ""
    flags: tuple[str, ...] = field(default_factory=tuple)

    @property
    def primary(self) -> bool:
        return self.eligibility == PRIMARY

    @property
    def sensitivity(self) -> bool:
        return self.eligibility in (PRIMARY, SENSITIVITY_MAPPING_AMBIGUOUS)

    def as_dict(self) -> dict:
        return {
            "file": self.file,
            "target": self.target,
            "role": self.role,
            "eligibility": self.eligibility,
            "metric_contract": self.metric_contract,
            "correspondence_status": self.correspondence_status,
            "frame_offset_angstrom": self.frame_offset_angstrom,
            "mapping_gap_angstrom": self.mapping_gap_angstrom,
            "mapping_sha256": self.mapping_sha256,
            "copy_status": self.copy_status,
            "reason": self.reason,
            "flags": list(self.flags),
        }


def _float(text: str) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _strict_int(text: object) -> int | None:
    """Parse a bare non-negative decimal integer, or ``None``.

    Signs, decimal points, exponents and whitespace are all rejected: evidence
    fields are TSV text, and anything that is not exactly digits is malformed.
    """
    if not isinstance(text, str) or not text:
        return None
    if any(character not in "0123456789" for character in text):
        return None
    return int(text)


def _strict_float(text: object) -> float | None:
    """Parse a finite, non-negative decimal number, or ``None``."""
    if not isinstance(text, str) or not text:
        return None
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0.0:
        return None
    return value


def _unique_claim_problems(
    row: Mapping[str, str],
    *,
    counters: "correspondence.EnumerationCounters | None" = None,
) -> list[str]:
    """Reasons why a row may not claim a unique, complete enumeration.

    Two input shapes are accepted. A stored REV7 row carries only the legacy
    ``visited``/``total``/``exhaustive`` columns; there ``exhaustive`` must be
    exactly the literal ``"true"``, the counters must be bare decimal integers
    and a complete enumeration must have examined exactly the total:
    ``visited == total`` and both positive. A REV8 row additionally carries the
    validated :class:`~betelgeuze_engine_v2.docking.r7_correspondence_contract.EnumerationCounters`
    columns; then ``enumeration_visited`` (graph-valid *and* graph-rejected
    visits) is authoritative for completeness, ``exhaustive`` must be true, and
    the legacy columns must agree with the counters (``visited`` is the
    graph-valid count, ``total`` the enumeration total). A truncated
    enumeration is recorded as ``exhaustive == "false"``, but a row whose
    counters disagree is rejected even when it claims ``"true"``. Best/second
    aligned RMSDs must be finite non-negative numbers when present (blank
    second/gap means infinity for a single examined assignment, which is
    legitimate).
    """
    problems: list[str] = []
    if counters is None:
        exhaustive = row.get("exhaustive", "")
        if not (isinstance(exhaustive, str) and exhaustive == "true"):
            problems.append(f"exhaustive is {exhaustive!r}, not the literal 'true'")
        visited = _strict_int(row.get("visited"))
        total = _strict_int(row.get("total"))
        if visited is None:
            problems.append("visited is not a bare non-negative integer")
        if total is None:
            problems.append("total is not a bare non-negative integer")
    else:
        visited = counters.enumeration_visited
        total = counters.enumeration_total
        if not counters.exhaustive:
            problems.append(
                f"exhaustive is false: enumeration visited {visited} of {total} "
                "candidate assignments"
            )
        legacy_visited = _strict_int(row.get("visited"))
        if legacy_visited is None or legacy_visited != counters.graph_valid_count:
            problems.append(
                f"visited column {row.get('visited')!r} does not equal "
                f"graph_valid_count {counters.graph_valid_count}"
            )
        legacy_total = _strict_int(row.get("total"))
        if legacy_total is None or legacy_total != counters.enumeration_total:
            problems.append(
                f"total column {row.get('total')!r} does not equal "
                f"enumeration_total {counters.enumeration_total}"
            )
    if visited is not None and total is not None:
        if visited <= 0 or total <= 0:
            problems.append(
                "zero candidates: visited and total must both be positive"
            )
        elif visited != total:
            problems.append(f"visited ({visited}) != total ({total})")
    best = _strict_float(row.get("best"))
    if best is None:
        problems.append(
            "best aligned RMSD is missing or not a finite non-negative number"
        )
    for name in ("second", "gap"):
        text = row.get(name, "")
        if text in (None, ""):
            continue
        if _strict_float(text) is None:
            problems.append(f"{name} is not a finite non-negative number")
    if best is not None:
        second = _strict_float(row.get("second"))
        if second is not None and second + 1e-9 < best:
            problems.append("second aligned RMSD is smaller than the best")
    return problems


def _flag_tuple(flags: Sequence[str]) -> tuple[str, ...]:
    """De-duplicate flags while preserving their first-seen order."""
    return tuple(dict.fromkeys(flags))


def _pinned_frame_check(row: Mapping[str, str], pins: object) -> str:
    """Cross-check frame evidence against approved pins; return '' when valid."""
    if not isinstance(pins, Mapping):
        return "approved frame pins are not a mapping"
    complex_pins = pins.get("complex_sha256_by_target")
    freeze_sha = pins.get("freeze_sha256")
    if not isinstance(complex_pins, Mapping) or not complex_pins:
        return "approved frame pins carry no target -> complex sha256 table"
    if not isinstance(freeze_sha, str) or not freeze_sha:
        return "approved frame pins carry no freeze sha256"
    target = row.get("target", "")
    target = str(target) if target is not None else ""
    if target not in complex_pins:
        return f"target {target!r} has no approved complex sha256 pin"
    expected_complex = complex_pins[target]
    if not isinstance(expected_complex, str) or not expected_complex:
        return f"approved complex sha256 pin for target {target!r} is malformed"
    required_kind = pins.get("required_kind", correspondence.FRAME_KIND_FROZEN_COMPLEX)
    frame = correspondence.validate_frame_evidence(
        row,
        expected_complex_sha256=expected_complex,
        expected_freeze_sha256=freeze_sha,
        require_kind=str(required_kind) if required_kind else None,
    )
    if not frame.ok:
        return f"reference-frame evidence {frame.status}: {frame.reason}"
    approved_contract = pins.get("frame_evidence_contract")
    if approved_contract is not None and str(
        row.get("frame_evidence_contract", "")
    ) != str(approved_contract):
        return (
            f"frame evidence contract {row.get('frame_evidence_contract', '')!r} "
            f"is not the approved {approved_contract!r}"
        )
    return ""


def decide(
    row: Mapping[str, str],
    *,
    approved_pins: object | None = None,
) -> Eligibility:
    """Apply the REV7 fail-closed contract to one row (strings from a TSV).

    ``approved_pins`` is the strict real-population mode (target -> approved
    complex sha256 + approved freeze sha256, frozen-complex evidence kind
    only). When omitted, :func:`decide` keeps the isolated synthetic-check
    behavior; the runner's real row path calls :func:`decide_with_pins`.
    """
    role = row.get("role", "")
    status = row.get("status", "")
    metric = row.get("metric_contract", "") or row.get("correspondence_contract", "")
    correspondence_status = row.get("correspondence_status", "") or row.get(
        "mapping_uniqueness_status", ""
    )
    copy_status = row.get("copy_status", "")
    frame_offset = row.get("docking_rmsd_to_reference", "") or row.get(
        "docking_rmsd_angstrom", ""
    )
    gap = row.get("mapping_gap_angstrom", "") or row.get("gap", "")
    base = dict(
        file=row.get("file", ""),
        target=row.get("target", ""),
        role=role,
        metric_contract=metric,
        correspondence_status=correspondence_status,
        frame_offset_angstrom=frame_offset,
        mapping_gap_angstrom=gap,
        mapping_sha256=row.get("mapping_sha256", ""),
        copy_status=copy_status,
    )

    if role == "ligand_alias":
        return Eligibility(
            eligibility=EXCLUDED_REFERENCE_ALIAS,
            reason="reference alias row; not a numbered candidate",
            **base,
        )
    if status == "FORMAT_MISMATCH":
        return Eligibility(
            eligibility=EXCLUDED_FORMAT_MISMATCH, reason="file format mismatch", **base
        )
    if status == "NOT_RUN":
        return Eligibility(eligibility=EXCLUDED_NOT_RUN, reason="not evaluated", **base)
    if status == "AMBIGUOUS" or row.get("ligand_status") == "AMBIGUOUS":
        return Eligibility(
            eligibility=COPY_EQUIVALENCE_UNVERIFIED,
            reason=(
                "ligand identity has more than one residue copy; equivalence is "
                "unverified and the row is retained without a copy selection"
            ),
            **base,
        )
    if metric != CORRESPONDENCE_CONTRACT:
        return Eligibility(
            eligibility=LEGACY_DIAGNOSTIC,
            reason="row predates the R7-1B3 correspondence contract; diagnostic only",
            **base,
        )
    if copy_status == "AMBIGUOUS":
        return Eligibility(
            eligibility=EXCLUDED_COPY_AMBIGUOUS,
            reason="ligand copies disagree and are not interchangeable",
            **base,
        )
    if copy_status in (COPY_EQUIVALENCE_UNVERIFIED, "EQUIVALENT"):
        return Eligibility(
            eligibility=COPY_EQUIVALENCE_UNVERIFIED,
            reason=(
                "copy equivalence is not part of the R7-1B3 contract; a numbered "
                "candidate is never promoted through a copy assumption"
            ),
            **base,
        )
    if correspondence_status not in MAPPING_STATUSES:
        return Eligibility(
            eligibility=EXCLUDED_MISSING_CORRESPONDENCE_STATUS,
            reason="R7-1B3 row carries no recognised correspondence status",
            **base,
        )
    flags: list[str] = []
    value = _float(frame_offset)
    if value is not None and value > 1.0:
        flags.append(FLAG_FRAME_OFFSET)
    reference_frame = row.get("reference_frame_status", "")
    if reference_frame and reference_frame != SHARED_REFERENCE_FRAME:
        flags.append(FLAG_REFERENCE_FRAME_EVIDENCE_MISSING)
    if correspondence_status == correspondence.ELEMENT_ONLY_MAPPING:
        return Eligibility(
            eligibility=SENSITIVITY_ELEMENT_ONLY,
            reason="no bond graph; element-only correspondence is not a uniqueness proof",
            flags=tuple(flags),
            **base,
        )
    if correspondence_status == correspondence.AMBIGUOUS_MAPPING:
        if (gap_value := _float(gap)) is not None and gap_value < 0.25:
            flags.append(FLAG_MARGINAL_MAPPING)
        return Eligibility(
            eligibility=SENSITIVITY_MAPPING_AMBIGUOUS,
            reason="atom mapping is not unique under the R7-1B3 contract",
            flags=tuple(flags),
            **base,
        )
    if correspondence_status == correspondence.UNIQUENESS_UNVERIFIED:
        return Eligibility(
            eligibility=UNIQUENESS_UNVERIFIED,
            reason="enumeration budget was exhausted; uniqueness is not established",
            flags=tuple(flags),
            **base,
        )
    if correspondence_status == correspondence.INVALID_MAPPING:
        return Eligibility(
            eligibility=EXCLUDED_INVALID_MAPPING,
            reason="correspondence contract violation (counts, elements or mapping)",
            **base,
        )
    if correspondence_status == correspondence.UNIQUE_MAPPING:
        try:
            counters = correspondence.EnumerationCounters.from_row(row)
        except correspondence.CounterInvariantError as exc:
            return Eligibility(
                eligibility=UNIQUENESS_UNVERIFIED,
                reason=(
                    "row carries REV8 enumeration counters that violate the "
                    f"counter contract ({exc.invariant or exc}); uniqueness is "
                    "not established"
                ),
                flags=_flag_tuple(list(flags) + [FLAG_UNIQUENESS_EVIDENCE_INVALID]),
                **base,
            )
        problems = _unique_claim_problems(row, counters=counters)
        if problems:
            return Eligibility(
                eligibility=UNIQUENESS_UNVERIFIED,
                reason=(
                    "row claims a unique mapping with malformed or incomplete "
                    "enumeration evidence: " + "; ".join(problems)
                ),
                flags=_flag_tuple(list(flags) + [FLAG_UNIQUENESS_EVIDENCE_INVALID]),
                **base,
            )
    if approved_pins is not None:
        pinned_problem = _pinned_frame_check(row, approved_pins)
        if pinned_problem:
            return Eligibility(
                eligibility=EXCLUDED_REFERENCE_FRAME_EVIDENCE,
                reason=(
                    f"pinned reference-frame cross-check rejected the row: "
                    f"{pinned_problem}; an atom correspondence alone never "
                    "proves a shared coordinate frame"
                ),
                flags=_flag_tuple(
                    list(flags) + [FLAG_REFERENCE_FRAME_EVIDENCE_MISSING]
                ),
                **base,
            )
    else:
        frame = correspondence.validate_frame_evidence(row)
        if not frame.ok:
            return Eligibility(
                eligibility=EXCLUDED_REFERENCE_FRAME_EVIDENCE,
                reason=(
                    f"reference-frame evidence {frame.status}: {frame.reason}; an "
                    "atom correspondence alone never proves a shared coordinate frame"
                ),
                flags=_flag_tuple(
                    list(flags) + [FLAG_REFERENCE_FRAME_EVIDENCE_MISSING]
                ),
                **base,
            )
    pocket_status = row.get("pocket_status", "")
    if pocket_status != POCKET_SUBSET_VERIFIED:
        return Eligibility(
            eligibility=EXCLUDED_POCKET_EVIDENCE,
            reason=(
                f"pocket status {pocket_status!r} is not the verified "
                f"{POCKET_SUBSET_VERIFIED!r}; partial, unknown or missing "
                "receptor-pocket evidence may not become PRIMARY"
            ),
            flags=_flag_tuple(
                list(flags) + [FLAG_POCKET_EVIDENCE_INVALID]
            ),
            **base,
        )
    if status == "PASS" and role == "numbered_candidate":
        return Eligibility(
            eligibility=PRIMARY,
            reason=(
                "identity, mapping and reference-frame provenance verified; "
                "pose offset reported, never excluding"
            ),
            flags=tuple(flags),
            **base,
        )
    return Eligibility(
        eligibility=EXCLUDED_NO_EVIDENCE,
        reason=f"status {status!r} has no eligibility rule",
        flags=tuple(flags),
        **base,
    )


def decide_with_pins(
    row: Mapping[str, str],
    pins: object | None = None,
) -> Eligibility:
    """Strict real-population decision using the approved pin table."""
    return decide(
        row,
        approved_pins=APPROVED_FRAME_PINS if pins is None else pins,
    )


@dataclass
class SelectionSummary:
    contract: str = CONTRACT_ID
    correspondence_contract: str = CORRESPONDENCE_CONTRACT
    frame_evidence_contract: str = correspondence.FRAME_EVIDENCE_CONTRACT
    total_rows: int = 0
    primary: int = 0
    sensitivity_mapping_ambiguous: int = 0
    sensitivity_element_only: int = 0
    uniqueness_unverified: int = 0
    copy_equivalence_unverified: int = 0
    legacy_diagnostic: int = 0
    exclusions: dict[str, int] = field(default_factory=dict)
    flags: dict[str, int] = field(default_factory=dict)
    by_target: dict[str, dict[str, int]] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "contract": self.contract,
            "correspondence_contract": self.correspondence_contract,
            "frame_evidence_contract": self.frame_evidence_contract,
            "total_rows": self.total_rows,
            "primary": self.primary,
            "sensitivity_mapping_ambiguous": self.sensitivity_mapping_ambiguous,
            "sensitivity_element_only": self.sensitivity_element_only,
            "uniqueness_unverified": self.uniqueness_unverified,
            "copy_equivalence_unverified": self.copy_equivalence_unverified,
            "legacy_diagnostic": self.legacy_diagnostic,
            "exclusions": dict(sorted(self.exclusions.items())),
            "flags": dict(sorted(self.flags.items())),
            "by_target": {
                k: dict(sorted(v.items())) for k, v in sorted(self.by_target.items())
            },
            "eligibility_counts": self.eligibility_counts(),
            "denominator": self.denominator(),
        }

    def eligibility_counts(self) -> dict[str, int]:
        """All observed eligibility buckets, sorted, including exclusions."""
        counts = {
            PRIMARY: self.primary,
            SENSITIVITY_MAPPING_AMBIGUOUS: self.sensitivity_mapping_ambiguous,
            SENSITIVITY_ELEMENT_ONLY: self.sensitivity_element_only,
            UNIQUENESS_UNVERIFIED: self.uniqueness_unverified,
            COPY_EQUIVALENCE_UNVERIFIED: self.copy_equivalence_unverified,
            LEGACY_DIAGNOSTIC: self.legacy_diagnostic,
        }
        counts = {key: value for key, value in counts.items() if value}
        for status, value in self.exclusions.items():
            if value:
                counts[status] = counts.get(status, 0) + value
        return dict(sorted(counts.items()))

    def denominator(self) -> dict:
        return eligibility_denominator(self.eligibility_counts(), self.total_rows)


def evaluate_rows(
    rows: Sequence[Mapping[str, str]],
    *,
    approved_pins: object | None = None,
) -> tuple[list[Eligibility], SelectionSummary]:
    ordered = sorted(rows, key=lambda r: r.get("file", ""))
    outcomes = [decide(row, approved_pins=approved_pins) for row in ordered]
    summary = SelectionSummary(total_rows=len(outcomes))
    buckets = {
        PRIMARY: "primary",
        SENSITIVITY_MAPPING_AMBIGUOUS: "sensitivity_mapping_ambiguous",
        SENSITIVITY_ELEMENT_ONLY: "sensitivity_element_only",
        UNIQUENESS_UNVERIFIED: "uniqueness_unverified",
        COPY_EQUIVALENCE_UNVERIFIED: "copy_equivalence_unverified",
        LEGACY_DIAGNOSTIC: "legacy_diagnostic",
    }
    for outcome in outcomes:
        attribute = buckets.get(outcome.eligibility)
        if attribute is not None:
            setattr(summary, attribute, getattr(summary, attribute) + 1)
        else:
            summary.exclusions[outcome.eligibility] = (
                summary.exclusions.get(outcome.eligibility, 0) + 1
            )
        for flag in outcome.flags:
            summary.flags[flag] = summary.flags.get(flag, 0) + 1
        target = summary.by_target.setdefault(outcome.target, {})
        target[outcome.eligibility] = target.get(outcome.eligibility, 0) + 1
    return outcomes, summary


# ---------------------------------------------------------------------------
# Audit helpers for the legacy R7-1A-3B rows (static only)
# ---------------------------------------------------------------------------


def audit_legacy_rows(rows: Sequence[Mapping[str, str]]) -> dict:
    """Recompute the duplicate/pocket/4ivc facts the reviewer found.

    These are diagnostics over already-recorded rows; no coordinates are read.
    """
    numbered = [r for r in rows if r.get("role") == "numbered_candidate"]
    primary = [r for r in numbered if r.get("status") == "PASS"]
    shas = [r.get("mapping_sha256", "") for r in primary]
    aliases = [r for r in rows if r.get("role") == "ligand_alias"]
    ivc = [r for r in numbered if r.get("target") == "4ivc"]
    ivc_frames = [
        value for r in ivc if (value := _float(r.get("frame_rmsd", ""))) is not None
    ]
    ivc_aliases = [r for r in aliases if r.get("target") == "4ivc"]
    return {
        "contract": "r7-1b3-legacy-audit/1.0.0",
        "legacy_primary_rows": len(primary),
        "legacy_primary_unique_mapping_sha": len(set(shas)),
        "legacy_primary_duplicate_rows": len(shas) - len(set(shas)),
        "legacy_primary_partial_subset": sum(
            1 for r in primary if r.get("pocket_status") == "PARTIAL_SUBSET"
        ),
        "legacy_primary_subset_verified": sum(
            1 for r in primary if r.get("pocket_status") == "SUBSET_VERIFIED"
        ),
        "known_duplicate_pair_in_legacy_primary": sorted(
            r.get("file", "")
            for r in primary
            if r.get("file") in {"3uo4_822", "3uo4_950"}
        ),
        "4ivc_numbered_rows": len(ivc),
        "4ivc_numbered_frame_rmsd_min": min(ivc_frames) if ivc_frames else None,
        "4ivc_numbered_frame_rmsd_max": max(ivc_frames) if ivc_frames else None,
        "4ivc_numbered_exact_zero": sum(1 for value in ivc_frames if value == 0.0),
        "alias_rows": len(aliases),
        "alias_exact_zero": sum(
            1 for r in aliases if _float(r.get("frame_rmsd", "")) == 0.0
        ),
        "4ivc_alias_rows": len(ivc_aliases),
        "4ivc_alias_exact_zero": sum(
            1 for r in ivc_aliases if _float(r.get("frame_rmsd", "")) == 0.0
        ),
    }
