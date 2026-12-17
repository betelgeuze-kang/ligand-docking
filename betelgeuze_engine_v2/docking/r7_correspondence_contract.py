"""R7-1B REV8 correspondence contract (static)

REV8 fixes the P0 enumeration-accounting defect of REV7. ``evaluate_correspondence``
counted every enumeration visit in one variable (``visited += 1``) while the row
recorded only graph-valid correspondences (``candidates_examined = len(views)``),
so a row could store ``visited < total`` next to ``exhaustive == true``. The
enumeration accounting is now carried by :class:`EnumerationCounters` with six
explicit, separately validated fields (``enumeration_total``,
``enumeration_visited``, ``graph_valid_count``, ``graph_rejected_count``,
``rmsd_evaluated_count``, ``exhaustive``) and the invariants are enforced by
:class:`CounterInvariantError` (a ``ValueError``) instead of being silently
recomputed. The decision contract id is unchanged (``r7-1b7-correspondence/1.0.0``):
the defect was an implementation violation of the existing decision contract, and
the new row columns are an additive, self-identifying payload
(``r7-1b8-enumeration-counters/1.0.0``) that leaves stored REV7 rows readable.
``candidates_examined``/``candidates_total`` are kept as documented aliases of
``graph_valid_count``/``enumeration_total``; their stored meaning is unchanged.

REV7 bumps the contract id to ``r7-1b7-correspondence/1.0.0`` and adds an
optional ``require_kind`` argument to :func:`validate_frame_evidence` so the
real eligibility path can reject synthetic-fixture evidence outright. The
frame-evidence schema itself is unchanged (``r7-1b6-frame-evidence/1.0.0``).

REV6 added the explicit reference-frame evidence contract (see
``FRAME_EVIDENCE_CONTRACT`` below): a successful correspondence never proves a
shared coordinate frame, so ``SHARED_COMPLEX_FRAME`` is only ever produced from
validated provenance evidence, never from a mapping result.

REV3 fixed three defects from R7-1B REV2:

* P0-1 ``ref_elements`` was never used: groups were built from one element
  tuple. This module builds pose groups and reference groups separately,
  rejects per-element count mismatches, and validates every produced mapping
  (bijective, in range, element-identical).
* P0-2 uniqueness was claimed without a completeness guarantee. Assignments are
  now restricted to chemically allowed classes (Weisfeiler-Lehman colours from
  the bond graph, or the element when no bonds are supplied) and enumerated
  within a budget. A result is ``UNIQUE_MAPPING`` only when the enumeration is
  complete and the second-best aligned RMSD is at least the gap threshold;
  ``AMBIGUOUS_MAPPING`` as soon as two candidates are within the gap; otherwise
  ``UNIQUENESS_UNVERIFIED``.
* P0-3 eligibility must consume these statuses verbatim (fail-closed); see
  ``r7_selection_rules``.

No molecule I/O, scoring, docking, or minimisation is performed here.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import re
from dataclasses import dataclass, field
from typing import Mapping, Sequence

import numpy as np

CONTRACT_ID = "r7-1b7-correspondence/1.0.0"

#: REV8 counter payload contract (independent of the decision contract id).
COUNTER_CONTRACT = "r7-1b8-enumeration-counters/1.0.0"

#: Row columns that carry the REV8 enumeration accounting (``exhaustive`` is a
#: pre-existing column, re-validated against the counters).
COUNTER_COLUMNS = (
    "enumeration_total",
    "enumeration_visited",
    "graph_valid_count",
    "graph_rejected_count",
    "rmsd_evaluated_count",
)

#: Shared status vocabulary (imported by the eligibility rules as well).
UNIQUE_MAPPING = "UNIQUE_MAPPING"
AMBIGUOUS_MAPPING = "AMBIGUOUS_MAPPING"
UNIQUENESS_UNVERIFIED = "UNIQUENESS_UNVERIFIED"
INVALID_MAPPING = "INVALID_MAPPING"
ELEMENT_ONLY_MAPPING = "ELEMENT_ONLY_MAPPING"

#: Two candidates are interchangeable when their aligned RMSD differs by less.
UNIQUE_MAPPING_GAP_ANGSTROM = 0.25

#: Chemistry-preserving colour refinement passes (WL).
_COLOR_ITERATIONS = 12
#: Default enumeration budget per correspondence request.
DEFAULT_MAX_CANDIDATES = 20_000

# ---------------------------------------------------------------------------
# Reference-frame evidence contract (REV6)
# ---------------------------------------------------------------------------
#
# An atom correspondence proves that two atom sets can be put in one-to-one
# correspondence; it does NOT prove that the pose and the reference ligand live
# in the same coordinate frame. ``SHARED_COMPLEX_FRAME`` is therefore never
# derived from a correspondence result: a row (or a complex-freeze record) must
# carry explicit, self-checking provenance evidence that is validated field by
# field, fail-closed.

FRAME_EVIDENCE_CONTRACT = "r7-1b6-frame-evidence/1.0.0"

#: Successful frame evidence; the only value that may permit a PRIMARY row.
SHARED_COMPLEX_FRAME = "SHARED_COMPLEX_FRAME"

#: Fail-closed frame-evidence verdicts (never ``SHARED_COMPLEX_FRAME``).
FRAME_EVIDENCE_MISSING = "FRAME_EVIDENCE_MISSING"
FRAME_EVIDENCE_INVALID = "FRAME_EVIDENCE_INVALID"
FRAME_EVIDENCE_CONTRADICTORY = "FRAME_EVIDENCE_CONTRADICTORY"
FRAME_EVIDENCE_MISMATCH = "FRAME_EVIDENCE_MISMATCH"

#: Evidence kinds. Real runs use the frozen complex provenance; synthetic
#: verification rows use an explicit fixture declaration.
FRAME_KIND_FROZEN_COMPLEX = "FROZEN_COMPLEX_FREEZE"
FRAME_KIND_SYNTHETIC_FIXTURE = "SYNTHETIC_FIXTURE"
FRAME_SOURCE_FROZEN_COMPLEX = "FROZEN_COMPLEX_PDB"
FRAME_SOURCE_SYNTHETIC_FIXTURE = "SYNTHETIC_FIXTURE"
FRAME_COORDINATE_CARTESIAN = "CARTESIAN_FROZEN_COMPLEX"

#: Row columns carrying the frame evidence (plus ``reference_frame_status``).
FRAME_EVIDENCE_COLUMNS = (
    "frame_source",
    "frame_evidence_contract",
    "frame_evidence_kind",
    "frame_coordinate_frame",
    "frame_complex_sha256",
    "frame_freeze_sha256",
    "frame_fixture_id",
    "frame_evidence_sha256",
)

_FRAME_KIND_SOURCES = {
    FRAME_KIND_FROZEN_COMPLEX: FRAME_SOURCE_FROZEN_COMPLEX,
    FRAME_KIND_SYNTHETIC_FIXTURE: FRAME_SOURCE_SYNTHETIC_FIXTURE,
}
_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
_FIXTURE_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.:-]*\Z")


def frame_evidence_digest(
    *,
    kind: str,
    source: str,
    coordinate_frame: str,
    complex_sha256: str = "",
    freeze_sha256: str = "",
    fixture_id: str = "",
) -> str:
    """Deterministic sha256 over the declared frame provenance.

    Binding every declared field into the digest makes a partially edited or
    copied row detectable: changing any field without recomputing the digest
    yields ``FRAME_EVIDENCE_CONTRADICTORY``.
    """
    payload = {
        "contract": FRAME_EVIDENCE_CONTRACT,
        "kind": kind,
        "source": source,
        "coordinate_frame": coordinate_frame,
        "complex_sha256": complex_sha256,
        "freeze_sha256": freeze_sha256,
        "fixture_id": fixture_id,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class FrameEvidence:
    """Fail-closed verdict over a row's declared reference-frame evidence."""

    status: str = FRAME_EVIDENCE_MISSING
    reason: str = ""
    kind: str = ""
    source: str = ""
    coordinate_frame: str = ""
    complex_sha256: str = ""
    freeze_sha256: str = ""
    fixture_id: str = ""
    digest: str = ""

    @property
    def ok(self) -> bool:
        return self.status == SHARED_COMPLEX_FRAME

    def as_dict(self) -> dict[str, str]:
        return {
            "status": self.status,
            "ok": self.ok,
            "reason": self.reason,
            "kind": self.kind,
            "source": self.source,
            "coordinate_frame": self.coordinate_frame,
            "complex_sha256": self.complex_sha256,
            "freeze_sha256": self.freeze_sha256,
            "fixture_id": self.fixture_id,
            "digest": self.digest,
        }


def _frame_values(row: Mapping[str, object]) -> dict[str, str]:
    def _text(key: str) -> str:
        value = row.get(key, "")
        return "" if value is None else str(value)

    return {
        "status": _text("reference_frame_status"),
        "source": _text("frame_source"),
        "contract": _text("frame_evidence_contract"),
        "kind": _text("frame_evidence_kind"),
        "coordinate_frame": _text("frame_coordinate_frame"),
        "complex_sha256": _text("frame_complex_sha256"),
        "freeze_sha256": _text("frame_freeze_sha256"),
        "fixture_id": _text("frame_fixture_id"),
        "digest": _text("frame_evidence_sha256"),
    }


def _frame_failure(status: str, reason: str, values: Mapping[str, str]) -> FrameEvidence:
    return FrameEvidence(
        status=status,
        reason=reason,
        kind=values["kind"],
        source=values["source"],
        coordinate_frame=values["coordinate_frame"],
        complex_sha256=values["complex_sha256"],
        freeze_sha256=values["freeze_sha256"],
        fixture_id=values["fixture_id"],
        digest=values["digest"],
    )


def validate_frame_evidence(
    row: Mapping[str, object],
    *,
    expected_complex_sha256: str | None = None,
    expected_freeze_sha256: str | None = None,
    require_kind: str | None = None,
) -> FrameEvidence:
    """Validate declared reference-frame evidence, fail-closed.

    Absent, blank, malformed, contradictory or stale evidence never yields
    ``SHARED_COMPLEX_FRAME``. ``expected_*`` lets a runner pin the row to the
    provenance it actually read (provenance mismatch → ``*_MISMATCH``).
    ``require_kind`` rejects any evidence kind other than the required one;
    the real population requires ``FRAME_KIND_FROZEN_COMPLEX`` so a synthetic
    fixture declaration is never accepted there.
    """
    values = _frame_values(row)
    if not values["status"]:
        return _frame_failure(
            FRAME_EVIDENCE_MISSING, "row declares no reference_frame_status", values
        )
    if values["status"] != SHARED_COMPLEX_FRAME:
        return _frame_failure(
            FRAME_EVIDENCE_INVALID,
            f"reference_frame_status {values['status']!r} is not "
            f"{SHARED_COMPLEX_FRAME}",
            values,
        )
    required = (
        ("source", "frame_source"),
        ("contract", "frame_evidence_contract"),
        ("kind", "frame_evidence_kind"),
        ("coordinate_frame", "frame_coordinate_frame"),
        ("digest", "frame_evidence_sha256"),
    )
    missing = [label for key, label in required if not values[key]]
    if missing:
        return _frame_failure(
            FRAME_EVIDENCE_MISSING,
            "missing frame evidence field(s): " + ", ".join(missing),
            values,
        )
    if values["contract"] != FRAME_EVIDENCE_CONTRACT:
        return _frame_failure(
            FRAME_EVIDENCE_INVALID,
            f"unknown frame evidence contract {values['contract']!r}",
            values,
        )
    if values["kind"] not in _FRAME_KIND_SOURCES:
        return _frame_failure(
            FRAME_EVIDENCE_INVALID,
            f"unknown frame evidence kind {values['kind']!r}",
            values,
        )
    if require_kind is not None and values["kind"] != require_kind:
        return _frame_failure(
            FRAME_EVIDENCE_INVALID,
            f"frame evidence kind {values['kind']!r} is not accepted here; "
            f"required kind is {require_kind!r}",
            values,
        )
    if values["source"] != _FRAME_KIND_SOURCES[values["kind"]]:
        return _frame_failure(
            FRAME_EVIDENCE_CONTRADICTORY,
            f"frame source {values['source']!r} contradicts kind "
            f"{values['kind']!r}",
            values,
        )
    if values["coordinate_frame"] != FRAME_COORDINATE_CARTESIAN:
        return _frame_failure(
            FRAME_EVIDENCE_INVALID,
            f"unknown coordinate-frame declaration {values['coordinate_frame']!r}",
            values,
        )
    if values["kind"] == FRAME_KIND_FROZEN_COMPLEX:
        if not values["complex_sha256"] or not values["freeze_sha256"]:
            return _frame_failure(
                FRAME_EVIDENCE_MISSING,
                "frozen complex evidence carries no complex/freeze sha256",
                values,
            )
        if not _SHA256_RE.match(values["complex_sha256"]) or not _SHA256_RE.match(
            values["freeze_sha256"]
        ):
            return _frame_failure(
                FRAME_EVIDENCE_INVALID,
                "frozen complex provenance is not a lowercase sha256",
                values,
            )
        if values["fixture_id"]:
            return _frame_failure(
                FRAME_EVIDENCE_CONTRADICTORY,
                "frozen complex evidence carries a synthetic fixture id",
                values,
            )
    else:
        if not values["fixture_id"]:
            return _frame_failure(
                FRAME_EVIDENCE_MISSING,
                "synthetic fixture evidence carries no fixture id",
                values,
            )
        if not _FIXTURE_ID_RE.match(values["fixture_id"]):
            return _frame_failure(
                FRAME_EVIDENCE_INVALID,
                f"malformed synthetic fixture id {values['fixture_id']!r}",
                values,
            )
        if values["complex_sha256"] or values["freeze_sha256"]:
            return _frame_failure(
                FRAME_EVIDENCE_CONTRADICTORY,
                "synthetic fixture evidence carries frozen complex provenance",
                values,
            )
    if not _SHA256_RE.match(values["digest"]):
        return _frame_failure(
            FRAME_EVIDENCE_INVALID, "frame evidence digest is not a lowercase sha256", values
        )
    recomputed = frame_evidence_digest(
        kind=values["kind"],
        source=values["source"],
        coordinate_frame=values["coordinate_frame"],
        complex_sha256=values["complex_sha256"],
        freeze_sha256=values["freeze_sha256"],
        fixture_id=values["fixture_id"],
    )
    if recomputed != values["digest"]:
        return _frame_failure(
            FRAME_EVIDENCE_CONTRADICTORY,
            "frame evidence digest does not match the declared fields "
            "(tampered or stale evidence)",
            values,
        )
    if expected_complex_sha256 is not None and values["complex_sha256"] != expected_complex_sha256:
        return _frame_failure(
            FRAME_EVIDENCE_MISMATCH,
            "declared complex sha256 does not match the frozen provenance "
            "that was actually read",
            values,
        )
    if expected_freeze_sha256 is not None and values["freeze_sha256"] != expected_freeze_sha256:
        return _frame_failure(
            FRAME_EVIDENCE_MISMATCH,
            "declared freeze sha256 does not match the frozen freeze file "
            "that was actually read",
            values,
        )
    return FrameEvidence(
        status=SHARED_COMPLEX_FRAME,
        reason="",
        kind=values["kind"],
        source=values["source"],
        coordinate_frame=values["coordinate_frame"],
        complex_sha256=values["complex_sha256"],
        freeze_sha256=values["freeze_sha256"],
        fixture_id=values["fixture_id"],
        digest=values["digest"],
    )


def make_frame_evidence(
    *,
    kind: str,
    source: str,
    coordinate_frame: str = FRAME_COORDINATE_CARTESIAN,
    complex_sha256: str = "",
    freeze_sha256: str = "",
    fixture_id: str = "",
) -> dict[str, str]:
    """Build a row fragment of verified frame evidence.

    The fragment is validated by :func:`validate_frame_evidence` before it is
    returned, so an invalid declaration can never be emitted by construction.
    """
    digest = frame_evidence_digest(
        kind=kind,
        source=source,
        coordinate_frame=coordinate_frame,
        complex_sha256=complex_sha256,
        freeze_sha256=freeze_sha256,
        fixture_id=fixture_id,
    )
    row = {
        "reference_frame_status": SHARED_COMPLEX_FRAME,
        "frame_source": source,
        "frame_evidence_contract": FRAME_EVIDENCE_CONTRACT,
        "frame_evidence_kind": kind,
        "frame_coordinate_frame": coordinate_frame,
        "frame_complex_sha256": complex_sha256,
        "frame_freeze_sha256": freeze_sha256,
        "frame_fixture_id": fixture_id,
        "frame_evidence_sha256": digest,
    }
    verdict = validate_frame_evidence(row)
    if not verdict.ok:
        raise ValueError(
            f"frame evidence is not verifiable: {verdict.status}: {verdict.reason}"
        )
    return row


def _canon(element: str) -> str:
    text = str(element).strip().upper()
    return text[:1] + text[1:].lower() if len(text) > 1 else text


def _element_counts(elements: Sequence[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for element in elements:
        counts[_canon(element)] = counts.get(_canon(element), 0) + 1
    return counts


def _kabsch_rmsd(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape or a.shape[0] == 0:
        raise ValueError("aligned RMSD needs equally sized atom sets")
    ac = a - a.mean(axis=0)
    bc = b - b.mean(axis=0)
    u, _s, vt = np.linalg.svd(ac.T @ bc)
    sign = np.sign(np.linalg.det(vt.T @ u.T))
    rotation = vt.T @ np.diag([1.0, 1.0, sign]) @ u.T
    return float(np.sqrt((((ac @ rotation.T) - bc) ** 2).sum(axis=1).mean()))


def _adjacency(size: int, bonds: Sequence[tuple[int, int]] | None) -> list[list[int]]:
    adjacency: list[list[int]] = [[] for _ in range(size)]
    if not bonds:
        return adjacency
    for i, j in bonds:
        if not (0 <= i < size and 0 <= j < size) or i == j:
            raise ValueError("bond indices out of range or self-loop")
        adjacency[i].append(j)
        adjacency[j].append(i)
    return adjacency


def _wl_colors(
    elements: Sequence[str], bonds: Sequence[tuple[int, int]] | None
) -> tuple[object, ...]:
    """Weisfeiler-Lehman colours over element labels and the bond graph.

    Without bonds the colour is exactly the element string, which is the
    conservative (largest class) fallback: uniqueness cannot be obtained by
    geometry alone. Colours are compared by equality only, never hashed, so the
    result is deterministic across interpreter runs.
    """
    canon = tuple(_canon(element) for element in elements)
    if not bonds:
        return canon
    adjacency = _adjacency(len(canon), bonds)
    colors: list[object] = list(canon)
    for _ in range(_COLOR_ITERATIONS):
        signatures = [
            (colors[i], tuple(sorted(colors[j] for j in adjacency[i])))
            for i in range(len(canon))
        ]
        # Canonical ids: identical structures must receive identical colours even
        # when their atom order differs (this is what makes pose/ref colours
        # comparable across renumberings).
        canonical = {signature: index for index, signature in enumerate(
            sorted(set(signatures), key=repr)
        )}
        colors = [canonical[signature] for signature in signatures]
    return tuple(colors)


def _classes(
    pose_elements: Sequence[str],
    ref_elements: Sequence[str],
    pose_colors: Sequence[object],
    ref_colors: Sequence[object],
) -> list[tuple[tuple[int, ...], tuple[int, ...]]] | None:
    """Colour classes where at least one pose/ref permutation exists."""
    if _element_counts(pose_elements) != _element_counts(ref_elements):
        return None
    pose_by_color: dict[int, list[int]] = {}
    ref_by_color: dict[int, list[int]] = {}
    for index, color in enumerate(pose_colors):
        pose_by_color.setdefault(color, []).append(index)
    for index, color in enumerate(ref_colors):
        ref_by_color.setdefault(color, []).append(index)
    if set(pose_by_color) != set(ref_by_color):
        return None
    classes = []
    for color in sorted(pose_by_color):
        pose_indices = tuple(pose_by_color[color])
        ref_indices = tuple(ref_by_color[color])
        if len(pose_indices) != len(ref_indices):
            return None
        classes.append((pose_indices, ref_indices))
    return classes


def validate_mapping(
    mapping: Sequence[int],
    pose_elements: Sequence[str],
    ref_elements: Sequence[str],
) -> str:
    """Return ``INVALID_MAPPING`` unless the mapping is a valid correspondence."""
    if len(mapping) != len(pose_elements) or len(mapping) != len(ref_elements):
        return INVALID_MAPPING
    if sorted(mapping) != list(range(len(ref_elements))):
        return INVALID_MAPPING
    for pose_index, ref_index in enumerate(mapping):
        if not (0 <= ref_index < len(ref_elements)):
            return INVALID_MAPPING
        if _canon(pose_elements[pose_index]) != _canon(ref_elements[ref_index]):
            return INVALID_MAPPING
    return "VALID_MAPPING"


def _graph_automorphism(
    mapping: Sequence[int],
    pose_elements: Sequence[str],
    ref_elements: Sequence[str],
    pose_bonds: Sequence[tuple[int, int]] | None,
    ref_bonds: Sequence[tuple[int, int]] | None,
) -> bool:
    """Chemically allowed only if the bond graph is preserved.

    Without bond graphs no edge evidence exists, so the element/WL classes are
    the whole contract (conservative; uniqueness is then rarely established).
    """
    if pose_bonds is None or ref_bonds is None:
        return True
    pose_edges = {tuple(sorted((int(i), int(j)))) for i, j in pose_bonds}
    ref_edges = {tuple(sorted((int(i), int(j)))) for i, j in ref_bonds}
    if len(pose_edges) != len(ref_edges):
        return False
    for pose_i, pose_j in pose_edges:
        ref_edge = tuple(sorted((mapping[pose_i], mapping[pose_j])))
        if ref_edge not in ref_edges:
            return False
    return True


class CounterInvariantError(ValueError):
    """Typed fail-closed error for an inconsistent enumeration accounting.

    Raised at the producer side (result construction and
    :func:`summarize_samples`) and available to consumers through
    :meth:`EnumerationCounters.from_row`. It subclasses ``ValueError`` so the
    pre-REV8 ``visited exceeds total`` contract stays satisfied.
    """

    def __init__(
        self,
        message: str,
        *,
        invariant: str = "",
        values: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.invariant = invariant
        self.values = dict(values or {})


@dataclass(frozen=True)
class EnumerationCounters:
    """The six REV8 enumeration fields, validated as one unit.

    Invariants (all enforced in :meth:`__post_init__`):

    * ``enumeration_visited == graph_valid_count + graph_rejected_count``
    * ``enumeration_total >= enumeration_visited``
    * ``exhaustive == (enumeration_visited == enumeration_total)`` for every
      recorded enumeration (``enumeration_total > 0``); a request that never
      enumerated records all-zero counters and ``exhaustive == false`` because it
      proves nothing about completeness;
    * ``rmsd_evaluated_count <= graph_valid_count`` (graph validation precedes
      aligned-RMSD evaluation; not every graph-valid view has to be scored).
    """

    enumeration_total: int
    enumeration_visited: int
    graph_valid_count: int
    graph_rejected_count: int
    rmsd_evaluated_count: int
    exhaustive: bool

    def __post_init__(self) -> None:
        names = (
            "enumeration_total",
            "enumeration_visited",
            "graph_valid_count",
            "graph_rejected_count",
            "rmsd_evaluated_count",
        )
        values = {}
        for name in names:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise CounterInvariantError(
                    f"{name} must be a bare non-negative integer, got {value!r}",
                    invariant=f"{name} is an integer",
                )
            if value < 0:
                raise CounterInvariantError(
                    f"{name} must be non-negative, got {value!r}",
                    invariant=f"{name} >= 0",
                )
            values[name] = value
        if not isinstance(self.exhaustive, bool):
            raise CounterInvariantError(
                "exhaustive must be a bool", invariant="exhaustive is a bool"
            )
        if self.enumeration_visited != (
            self.graph_valid_count + self.graph_rejected_count
        ):
            raise CounterInvariantError(
                "enumeration_visited "
                f"({self.enumeration_visited}) != graph_valid_count "
                f"({self.graph_valid_count}) + graph_rejected_count "
                f"({self.graph_rejected_count})",
                invariant="enumeration_visited == graph_valid_count + graph_rejected_count",
                values=values,
            )
        if self.enumeration_total < self.enumeration_visited:
            raise CounterInvariantError(
                "visited exceeds total candidate assignments: "
                f"visited={self.enumeration_visited} total={self.enumeration_total}",
                invariant="enumeration_total >= enumeration_visited",
                values=values,
            )
        if self.rmsd_evaluated_count > self.graph_valid_count:
            raise CounterInvariantError(
                "rmsd_evaluated_count "
                f"({self.rmsd_evaluated_count}) exceeds graph_valid_count "
                f"({self.graph_valid_count})",
                invariant="rmsd_evaluated_count <= graph_valid_count",
                values=values,
            )
        if self.enumeration_total == 0:
            if self.enumeration_visited:
                raise CounterInvariantError(
                    "an empty enumeration cannot have visits: "
                    f"visited={self.enumeration_visited}",
                    invariant="enumeration_total == 0 requires enumeration_visited == 0",
                    values=values,
                )
            if self.exhaustive:
                raise CounterInvariantError(
                    "an empty enumeration cannot claim exhaustiveness",
                    invariant="enumeration_total == 0 requires exhaustive == false",
                    values=values,
                )
        elif self.exhaustive != (self.enumeration_visited == self.enumeration_total):
            raise CounterInvariantError(
                "exhaustive "
                f"({self.exhaustive}) disagrees with visited "
                f"({self.enumeration_visited}) / total ({self.enumeration_total})",
                invariant="exhaustive == (enumeration_visited == enumeration_total)",
                values=values,
            )

    @classmethod
    def from_row(
        cls, row: Mapping[str, object]
    ) -> "EnumerationCounters | None":
        """Strictly parse the counter columns of a TSV row.

        Returns ``None`` when no counter column is present (a stored REV7 row).
        Blank, partially filled or malformed counter columns raise
        :class:`CounterInvariantError`: a row either records the whole REV8
        accounting or none of it.
        """
        present = [name for name in COUNTER_COLUMNS if str(row.get(name, ""))]
        if not present:
            return None
        values: dict[str, int] = {}
        for name in COUNTER_COLUMNS:
            text = str(row.get(name, ""))
            if not text:
                raise CounterInvariantError(
                    f"counter column {name} is blank while other counters are "
                    f"present ({', '.join(present)})",
                    invariant="counter columns are all present or all absent",
                )
            if any(character not in "0123456789" for character in text):
                raise CounterInvariantError(
                    f"counter column {name} is not a bare non-negative integer: "
                    f"{text!r}",
                    invariant=f"{name} is a bare non-negative integer",
                )
            values[name] = int(text)
        exhaustive = str(row.get("exhaustive", ""))
        if exhaustive not in ("true", "false"):
            raise CounterInvariantError(
                "exhaustive must be the literal 'true' or 'false' beside the "
                f"REV8 counters, got {exhaustive!r}",
                invariant="exhaustive is the literal 'true' or 'false'",
            )
        return cls(**values, exhaustive=exhaustive == "true")

    def row_fields(self) -> dict[str, str]:
        """TSV cells for the counter columns (``exhaustive`` included)."""
        return {
            "enumeration_total": str(self.enumeration_total),
            "enumeration_visited": str(self.enumeration_visited),
            "graph_valid_count": str(self.graph_valid_count),
            "graph_rejected_count": str(self.graph_rejected_count),
            "rmsd_evaluated_count": str(self.rmsd_evaluated_count),
            "exhaustive": "true" if self.exhaustive else "false",
        }


@dataclass(frozen=True)
class CorrespondenceResult:
    contract: str = CONTRACT_ID
    status: str = INVALID_MAPPING
    atoms: int = 0
    best_aligned_rmsd: float = math.inf
    second_aligned_rmsd: float = math.inf
    gap_angstrom: float = math.inf
    mapping: tuple[int, ...] = ()
    enumeration_total: int = 0
    enumeration_visited: int = 0
    graph_valid_count: int = 0
    graph_rejected_count: int = 0
    rmsd_evaluated_count: int = 0
    exhaustive: bool = False
    graph_scope: str = "ELEMENTS_ONLY"
    notes: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        # A single validated counter unit; the legacy aliases below are not
        # stored, so they can never diverge from the REV8 accounting.
        EnumerationCounters(
            enumeration_total=self.enumeration_total,
            enumeration_visited=self.enumeration_visited,
            graph_valid_count=self.graph_valid_count,
            graph_rejected_count=self.graph_rejected_count,
            rmsd_evaluated_count=self.rmsd_evaluated_count,
            exhaustive=self.exhaustive,
        )

    @property
    def candidates_examined(self) -> int:
        """Legacy alias of :attr:`graph_valid_count` (REV8).

        Before REV8 the row column ``visited`` was written from this attribute
        and therefore held the graph-valid count, not the number of enumeration
        visits. The meaning is preserved; the name is documented here and the
        authoritative field is ``graph_valid_count``.
        """
        return self.graph_valid_count

    @property
    def candidates_total(self) -> int:
        """Legacy alias of :attr:`enumeration_total` (REV8)."""
        return self.enumeration_total

    @property
    def counters(self) -> EnumerationCounters:
        return EnumerationCounters(
            enumeration_total=self.enumeration_total,
            enumeration_visited=self.enumeration_visited,
            graph_valid_count=self.graph_valid_count,
            graph_rejected_count=self.graph_rejected_count,
            rmsd_evaluated_count=self.rmsd_evaluated_count,
            exhaustive=self.exhaustive,
        )

    def row_status(self) -> dict:
        """Row fields consumed verbatim by the eligibility rules (REV5/REV8)."""
        def _fmt(value: float) -> str:
            return f"{value:.6f}" if math.isfinite(value) else ""

        return {
            "correspondence_status": self.status,
            "metric_contract": self.contract,
            "aligned_conformer_rmsd": _fmt(self.best_aligned_rmsd),
            "best": _fmt(self.best_aligned_rmsd),
            "second": _fmt(self.second_aligned_rmsd),
            "gap": _fmt(self.gap_angstrom),
            "mapping_gap_angstrom": _fmt(self.gap_angstrom),
            # ``visited``/``total`` keep their REV7 meaning: graph-valid count
            # and enumeration total respectively.
            "visited": str(self.graph_valid_count),
            "total": str(self.enumeration_total),
            **self.counters.row_fields(),
            "graph_scope": self.graph_scope,
        }


def summarize_samples(
    samples: Sequence[float],
    *,
    visited: int,
    total: int,
    graph_valid_count: int | None = None,
    graph_rejected_count: int | None = None,
    rmsd_evaluated_count: int | None = None,
    gap_angstrom: float = UNIQUE_MAPPING_GAP_ANGSTROM,
) -> dict[str, object]:
    """Order-invariant verdict over every valid assignment of a complete/partial enumeration.

    The verdict depends only on the multiset of examined aligned RMSDs, not on the
    order in which the enumeration produced them, so a late best match cannot be
    masked by an early near-tie.

    ``visited`` is the number of enumeration visits (graph-valid *and*
    graph-rejected), ``total`` the number of candidate assignments the colour
    classes admit, and ``len(samples)`` the number of aligned RMSDs actually
    evaluated. The three optional counts default to the REV7 reading
    (``graph_valid_count == rmsd_evaluated_count == len(samples)``,
    ``graph_rejected_count == visited - len(samples)``) and are validated
    together, so a caller can never record counters whose sum does not match
    ``visited``.
    """
    ordered = sorted(float(value) for value in samples)
    best = ordered[0] if ordered else math.inf
    second = ordered[1] if len(ordered) > 1 else math.inf
    gap = second - best if math.isfinite(second) else math.inf
    if visited < 0 or total < 0:
        raise CounterInvariantError(
            f"negative candidate counters: visited={visited} total={total}",
            invariant="counters are non-negative",
        )
    if visited > total:
        raise CounterInvariantError(
            "visited exceeds total candidate assignments: "
            f"visited={visited} total={total}",
            invariant="enumeration_total >= enumeration_visited",
        )
    if graph_valid_count is None:
        graph_valid_count = len(ordered)
    if rmsd_evaluated_count is None:
        rmsd_evaluated_count = len(ordered)
    if graph_rejected_count is None:
        graph_rejected_count = visited - graph_valid_count
    if graph_valid_count > visited:
        raise CounterInvariantError(
            "graph_valid_count exceeds enumeration visits: "
            f"graph_valid_count={graph_valid_count} visited={visited}",
            invariant="graph_valid_count <= enumeration_visited",
        )
    if rmsd_evaluated_count != len(ordered):
        raise CounterInvariantError(
            "samples must carry one aligned RMSD per rmsd_evaluated_count: "
            f"samples={len(ordered)} rmsd_evaluated_count={rmsd_evaluated_count}",
            invariant="len(samples) == rmsd_evaluated_count",
        )
    counters = EnumerationCounters(
        enumeration_total=total,
        enumeration_visited=visited,
        graph_valid_count=graph_valid_count,
        graph_rejected_count=graph_rejected_count,
        rmsd_evaluated_count=rmsd_evaluated_count,
        exhaustive=total > 0 and visited == total,
    )
    exhaustive = counters.exhaustive
    if not exhaustive:
        status = UNIQUENESS_UNVERIFIED
    elif not ordered:
        status = INVALID_MAPPING
    elif len(ordered) == 1 or gap >= gap_angstrom:
        status = UNIQUE_MAPPING
    else:
        status = AMBIGUOUS_MAPPING
    return {
        "status": status,
        "best": best,
        "second": second,
        "gap": gap,
        "exhaustive": exhaustive,
        "enumeration_total": counters.enumeration_total,
        "enumeration_visited": counters.enumeration_visited,
        "graph_valid_count": counters.graph_valid_count,
        "graph_rejected_count": counters.graph_rejected_count,
        "rmsd_evaluated_count": counters.rmsd_evaluated_count,
    }


def evaluate_correspondence(
    pose_elements: Sequence[str],
    pose_xyz,
    ref_elements: Sequence[str],
    ref_xyz,
    *,
    pose_bonds: Sequence[tuple[int, int]] | None = None,
    ref_bonds: Sequence[tuple[int, int]] | None = None,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    gap_angstrom: float = UNIQUE_MAPPING_GAP_ANGSTROM,
) -> CorrespondenceResult:
    """Best chemically allowed correspondence plus an explicit uniqueness status."""
    pose_elements = tuple(pose_elements)
    ref_elements = tuple(ref_elements)
    if len(pose_elements) != len(ref_elements) or not pose_elements:
        return CorrespondenceResult(
            status=INVALID_MAPPING,
            atoms=len(pose_elements),
            notes=("pose/reference atom counts differ",),
        )
    for bonds, size in ((pose_bonds, len(pose_elements)), (ref_bonds, len(ref_elements))):
        if bonds is not None and any(
            not (0 <= i < size and 0 <= j < size) for i, j in bonds
        ):
            return CorrespondenceResult(
                status=INVALID_MAPPING,
                atoms=len(pose_elements),
                notes=("bond indices out of range",),
            )
    if _element_counts(pose_elements) != _element_counts(ref_elements):
        return CorrespondenceResult(
            status=INVALID_MAPPING,
            atoms=len(pose_elements),
            notes=("element composition differs between pose and reference",),
        )
    if (pose_bonds is None) != (ref_bonds is None):
        return CorrespondenceResult(
            status=INVALID_MAPPING,
            atoms=len(pose_elements),
            notes=("pose and reference bond graphs must be supplied together",),
        )
    pose = np.asarray(pose_xyz, dtype=float).reshape(-1, 3)
    ref = np.asarray(ref_xyz, dtype=float).reshape(-1, 3)
    if pose.shape[0] != len(pose_elements) or ref.shape[0] != len(ref_elements):
        return CorrespondenceResult(
            status=INVALID_MAPPING,
            atoms=len(pose_elements),
            notes=("coordinate counts do not match element counts",),
        )

    pose_colors = _wl_colors(pose_elements, pose_bonds)
    ref_colors = _wl_colors(ref_elements, ref_bonds)
    candidate_classes = _classes(pose_elements, ref_elements, pose_colors, ref_colors)
    if candidate_classes is None:
        return CorrespondenceResult(
            status=INVALID_MAPPING,
            atoms=len(pose_elements),
            notes=("colour classes cannot be matched one-to-one",),
        )

    total = 1
    for pose_indices, _ref_indices in candidate_classes:
        total *= math.factorial(len(pose_indices))
    budget = max(1, int(max_candidates))

    best_mapping: tuple[int, ...] = ()
    views: list[tuple[float, tuple[int, ...]]] = []
    visited = 0

    def _mappings():
        mapping = [0] * len(pose_elements)

        def recurse(class_index: int):
            if class_index == len(candidate_classes):
                yield tuple(mapping)
                return
            pose_indices, ref_indices = candidate_classes[class_index]
            for perm in itertools.permutations(ref_indices):
                for pose_index, ref_index in zip(pose_indices, perm):
                    mapping[pose_index] = ref_index
                yield from recurse(class_index + 1)

        yield from recurse(0)

    for candidate in _mappings():
        if visited >= budget:
            break
        visited += 1
        if not _graph_automorphism(
            candidate, pose_elements, ref_elements, pose_bonds, ref_bonds
        ):
            continue
        if validate_mapping(candidate, pose_elements, ref_elements) != "VALID_MAPPING":
            raise ValueError("internal mapping validation failed")
        value = _kabsch_rmsd(pose, ref[np.asarray(candidate, dtype=int)])
        views.append((value, candidate))

    samples = [value for value, _mapping in views]
    graph_valid_count = len(views)
    graph_rejected_count = visited - graph_valid_count
    summary = summarize_samples(
        samples,
        visited=visited,
        total=total,
        graph_valid_count=graph_valid_count,
        graph_rejected_count=graph_rejected_count,
        rmsd_evaluated_count=len(samples),
        gap_angstrom=gap_angstrom,
    )
    counters = EnumerationCounters(
        enumeration_total=int(summary["enumeration_total"]),
        enumeration_visited=int(summary["enumeration_visited"]),
        graph_valid_count=int(summary["graph_valid_count"]),
        graph_rejected_count=int(summary["graph_rejected_count"]),
        rmsd_evaluated_count=int(summary["rmsd_evaluated_count"]),
        exhaustive=bool(summary["exhaustive"]),
    )
    status = summary["status"]
    best_rmsd = float(summary["best"])
    second_rmsd = float(summary["second"])
    gap = float(summary["gap"])
    if views:
        best_mapping = min(views, key=lambda item: item[0])[1]
    element_only = pose_bonds is None and ref_bonds is None
    if element_only:
        # No graph, no uniqueness claim: even a complete element permutation
        # enumeration cannot establish chemical equivalence.
        status = ELEMENT_ONLY_MAPPING
    graph_scope = "ELEMENTS_ONLY" if element_only else "ELEMENT_CONNECTIVITY_PRESERVING"
    notes = []
    if not counters.exhaustive:
        notes.append(f"enumeration budget {budget} of {total} candidate assignments")
    if counters.graph_rejected_count:
        notes.append(
            f"{counters.graph_rejected_count} candidate assignment(s) rejected by "
            "the bond graph"
        )
    if element_only:
        notes.append("no bond graphs; uniqueness is not claimed")
    return CorrespondenceResult(
        status=status,
        atoms=len(pose_elements),
        best_aligned_rmsd=best_rmsd,
        second_aligned_rmsd=second_rmsd,
        gap_angstrom=gap,
        mapping=best_mapping,
        enumeration_total=counters.enumeration_total,
        enumeration_visited=counters.enumeration_visited,
        graph_valid_count=counters.graph_valid_count,
        graph_rejected_count=counters.graph_rejected_count,
        rmsd_evaluated_count=counters.rmsd_evaluated_count,
        exhaustive=counters.exhaustive,
        graph_scope=graph_scope,
        notes=tuple(notes),
    )
