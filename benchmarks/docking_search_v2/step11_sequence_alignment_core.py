"""Step 11 Stage 1.1 shared sequence-alignment core (Zero-Torch, pure stdlib).

This module is the single canonical implementation imported by G4 (w1),
governance (w2), and G6 (w3) so that alignment parsing, span-based
full-chain coverage, hit predicates, and connected-component clustering can
never diverge between pipelines.

Key remediation invariants:
- Span-based coverage is computed ONLY from aligned residue spans
  ``abs(end - start) + 1`` divided by the full sequence length; never from
  gap-inflated ``alnlen / seq_len``.
- ``alnlen / seq_len`` is exposed only as a legacy diagnostic
  (``alnlen_query_ratio`` / ``alnlen_target_ratio`` / ``alnlen_ratio``) and
  ``is_legacy_alnlen_full_chain_hit`` must never drive canonical splits or
  clustering.
- Missing or invalid span metadata fails closed: ``is_full_chain_hit``
  returns ``False`` (it never silently falls back to ``alnlen`` coverage).
- Union-Find / connected components and the multi-modal typed-edge builder
  are deterministic and fail closed on unknown edge types or nodes.

MMseqs2 column layouts handled by the parser (all headerless unless a header
line ``query\\ttarget\\t...`` is present):

1. ``CANONICAL_COLUMNS`` (14 columns):
   ``query target fident alnlen mismatch gapopen qstart qend tstart tend
   evalue bits qlen tlen``
2. ``LEGACY_ALIGN_COLUMNS`` (12 columns, G4/RR7 raw ``search.m8``):
   ``query target fident alnlen qlen tlen qstart qend tstart tend evalue
   bits``
3. ``LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS`` (14 columns, G4 aligned search):
   layout (2) plus trailing ``qseq tseq``
4. ``CLASSIC_M8_COLUMNS`` (12 columns without qlen/tlen):
   ``query target fident alnlen mismatch gapopen qstart qend tstart tend
   evalue bits`` (span length can be validated, coverage is UNKNOWN and
   full-chain predicates fail closed)
5. ``LEGACY_LENGTH_ONLY_COLUMNS`` (7 columns, G6 raw ``mm_*.tsv``):
   ``query target fident alnlen qlen tlen evalue`` (no spans: span coverage
   is UNKNOWN and full-chain predicates fail closed; local identity
   predicates and local clustering still work)

Callers may always pass ``columns=(...)`` to force an explicit layout for
raw files that do not match the auto-detected layouts.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_ID = "betelgeuze.step11_stage1_1_sequence_alignment_core/1.0.0"

# Frozen thresholds (Stage 1 contract).
FULL_CHAIN_MIN_FIDENT = 0.30
FULL_CHAIN_MIN_COVERAGE = 0.80
LOCAL_MIN_FIDENT = 0.30
BINDING_SITE_MIN_IDENTITY = 0.40
MORGAN_TANIMOTO_MIN = 0.85

SPLIT_NAMES = ("train", "dev", "calibration", "independent_eval")

TYPED_EDGE_TYPES = (
    "sequence_full_chain",
    "binding_site",
    "ligand_exact_inchikey",
    "ligand_exact_smiles",
    "ligand_ecfp4_tanimoto",
)

REQUIRED_CLAIM_FLAGS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)

ALL_CLAIM_FLAGS_FALSE: dict[str, bool] = {
    key: False for key in REQUIRED_CLAIM_FLAGS
}

G6_REQUIRED_RUN_KEYS = (
    "docking_runs_executed",
    "model_inferences_executed",
    "rmsd_evaluations_executed",
)

BINDING_SITE_STATUS_VERIFIED = "VERIFIED_3D_COMPLETE"
BINDING_SITE_STATUS_PARTIAL = "PARTIAL_3D_SITE_UNVERIFIED"
BINDING_SITE_STATUS_UNKNOWN = "UNKNOWN"

# Explicit column layouts.
CANONICAL_COLUMNS = (
    "query",
    "target",
    "fident",
    "alnlen",
    "mismatch",
    "gapopen",
    "qstart",
    "qend",
    "tstart",
    "tend",
    "evalue",
    "bits",
    "qlen",
    "tlen",
)
LEGACY_ALIGN_COLUMNS = (
    "query",
    "target",
    "fident",
    "alnlen",
    "qlen",
    "tlen",
    "qstart",
    "qend",
    "tstart",
    "tend",
    "evalue",
    "bits",
)
LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS = LEGACY_ALIGN_COLUMNS + ("qseq", "tseq")
CLASSIC_M8_COLUMNS = (
    "query",
    "target",
    "fident",
    "alnlen",
    "mismatch",
    "gapopen",
    "qstart",
    "qend",
    "tstart",
    "tend",
    "evalue",
    "bits",
)
LEGACY_LENGTH_ONLY_COLUMNS = (
    "query",
    "target",
    "fident",
    "alnlen",
    "qlen",
    "tlen",
    "evalue",
)


class SequenceAlignmentError(ValueError):
    """Base error for fail-closed sequence alignment parsing/geometry."""


class MmseqsFormatError(SequenceAlignmentError):
    """Malformed or unsupported MMseqs2 output row/layout."""


class AlignmentSpanError(SequenceAlignmentError):
    """Invalid alignment span coordinates or sequence length."""


# ---------------------------------------------------------------------------
# Small parsing helpers
# ---------------------------------------------------------------------------


def _is_int_text(text: Any) -> bool:
    value = str(text).strip()
    if not value:
        return False
    if value[0] in "+-":
        value = value[1:]
    return value.isdigit()


def _parse_int(value: Any, field: str, *, context: str) -> int:
    if isinstance(value, bool):
        raise MmseqsFormatError(f"{context}: boolean is not a valid int for {field}")
    try:
        text = str(value).strip()
        if not _is_int_text(text):
            raise ValueError(text)
        return int(text)
    except (TypeError, ValueError) as exc:
        raise MmseqsFormatError(
            f"{context}: invalid integer for {field}: {value!r}"
        ) from exc


def _parse_float(value: Any, field: str, *, context: str) -> float:
    if isinstance(value, bool):
        raise MmseqsFormatError(f"{context}: boolean is not a valid float for {field}")
    try:
        result = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise MmseqsFormatError(
            f"{context}: invalid float for {field}: {value!r}"
        ) from exc
    if not math.isfinite(result):
        raise MmseqsFormatError(
            f"{context}: non-finite float for {field}: {value!r}"
        )
    return result


def detect_columns(parts: Sequence[Any]) -> tuple[str, ...]:
    """Auto-detect the exact MMseqs2 column layout for one headerless row.

    Explicit ``columns=`` should be preferred whenever a raw file uses a
    non-standard layout. Auto-detection is fail-closed and raises
    ``MmseqsFormatError`` for unknown shapes.
    """

    values = [str(v).strip() for v in parts]
    n = len(values)
    if n == len(LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS):
        if not _is_int_text(values[12]) and not _is_int_text(values[13]):
            return LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS
        return CANONICAL_COLUMNS
    if n == len(LEGACY_ALIGN_COLUMNS):
        try:
            c4 = int(values[4])
            c5 = int(values[5])
            qs, qe, ts, te = (int(values[i]) for i in (6, 7, 8, 9))
        except ValueError:
            return CLASSIC_M8_COLUMNS
        # In LEGACY_ALIGN_COLUMNS, cols 4-5 are (qlen, tlen) which must cover
        # the 1-based aligned coordinates even when gaps make alnlen > qlen/tlen.
        if (
            min(qs, qe, ts, te) > 0
            and c4 >= max(qs, qe)
            and c5 >= max(ts, te)
        ):
            return LEGACY_ALIGN_COLUMNS
        return CLASSIC_M8_COLUMNS
    if n == len(LEGACY_LENGTH_ONLY_COLUMNS):
        return LEGACY_LENGTH_ONLY_COLUMNS
    raise MmseqsFormatError(
        f"unsupported headerless MMseqs2 column count {n}; pass explicit columns="
    )


# ---------------------------------------------------------------------------
# Canonical span coverage (P0-03)
# ---------------------------------------------------------------------------


def aligned_span(start: Any, end: Any, seq_len: Any = None) -> int:
    """Return inclusive 1-based aligned residue span ``abs(end - start) + 1``.

    Fails closed (``AlignmentSpanError``) when ``start <= 0``, ``end <= 0``,
    coordinates are not integers, or when ``seq_len`` is supplied and the
    span exceeds ``seq_len`` or ``seq_len <= 0``.
    """

    if isinstance(start, bool) or isinstance(end, bool):
        raise AlignmentSpanError("start/end must be integers, not booleans")
    try:
        s = int(start)
        e = int(end)
    except (TypeError, ValueError) as exc:
        raise AlignmentSpanError(
            f"invalid alignment coordinates start={start!r} end={end!r}"
        ) from exc
    if s <= 0 or e <= 0:
        raise AlignmentSpanError(
            f"alignment coordinates must be positive 1-based: start={s} end={e}"
        )
    span = abs(e - s) + 1
    if seq_len is not None:
        if isinstance(seq_len, bool):
            raise AlignmentSpanError("seq_len must be an integer, not a boolean")
        try:
            length = int(seq_len)
        except (TypeError, ValueError) as exc:
            raise AlignmentSpanError(f"invalid seq_len={seq_len!r}") from exc
        if length <= 0:
            raise AlignmentSpanError(f"seq_len must be positive: {length}")
        if span > length:
            raise AlignmentSpanError(
                f"aligned span {span} exceeds sequence length {length} "
                f"(start={s}, end={e})"
            )
    return span


def span_coverage(start: Any, end: Any, seq_len: Any) -> float:
    """Return exact span-based coverage ``aligned_span / seq_len``.

    Always requires a positive ``seq_len`` (fail-closed).
    """

    if isinstance(seq_len, bool):
        raise AlignmentSpanError("seq_len must be an integer, not a boolean")
    try:
        length = int(seq_len)
    except (TypeError, ValueError) as exc:
        raise AlignmentSpanError(f"invalid seq_len={seq_len!r}") from exc
    if length <= 0:
        raise AlignmentSpanError(f"seq_len must be positive: {length}")
    span = aligned_span(start, end, length)
    return span / float(length)


def _number_or_none(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _annotate_hit(hit: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
    """Attach span coverage + legacy alnlen diagnostics to one parsed hit."""

    qstart = hit.get("qstart")
    qend = hit.get("qend")
    tstart = hit.get("tstart")
    tend = hit.get("tend")
    qlen = hit.get("qlen")
    tlen = hit.get("tlen")
    alnlen = hit.get("alnlen")

    has_span = all(v is not None for v in (qstart, qend, tstart, tend))
    has_lengths = (
        qlen is not None
        and tlen is not None
        and int(qlen) > 0
        and int(tlen) > 0
    )
    hit["has_span"] = bool(has_span)
    hit["has_lengths"] = bool(has_lengths)
    hit["span_valid"] = False
    hit["query_aligned_span"] = None
    hit["target_aligned_span"] = None
    hit["query_span_coverage"] = None
    hit["target_span_coverage"] = None
    if has_lengths:
        hit["alnlen_query_ratio"] = (
            int(alnlen) / float(int(qlen)) if alnlen is not None else None
        )
        hit["alnlen_target_ratio"] = (
            int(alnlen) / float(int(tlen)) if alnlen is not None else None
        )
        hit["alnlen_ratio"] = hit["alnlen_query_ratio"]
    else:
        hit["alnlen_query_ratio"] = None
        hit["alnlen_target_ratio"] = None
        hit["alnlen_ratio"] = None

    if not has_span:
        hit["coverage_basis"] = "unavailable_missing_span"
        return hit
    try:
        if has_lengths:
            q_span = aligned_span(qstart, qend, qlen)
            t_span = aligned_span(tstart, tend, tlen)
            hit["query_aligned_span"] = q_span
            hit["target_aligned_span"] = t_span
            hit["query_span_coverage"] = q_span / float(int(qlen))
            hit["target_span_coverage"] = t_span / float(int(tlen))
            hit["span_valid"] = True
            hit["coverage_basis"] = "span"
        else:
            # Span geometry can be validated without lengths, but coverage
            # remains UNKNOWN and full-chain predicates fail closed.
            hit["query_aligned_span"] = aligned_span(qstart, qend, None)
            hit["target_aligned_span"] = aligned_span(tstart, tend, None)
            hit["span_valid"] = True
            hit["coverage_basis"] = "unavailable_missing_lengths"
    except AlignmentSpanError:
        if strict:
            raise
        hit["span_valid"] = False
        hit["coverage_basis"] = "invalid_span"
    return hit


# ---------------------------------------------------------------------------
# Canonical MMseqs2 .m8/.tsv parser
# ---------------------------------------------------------------------------


def _row_is_header(parts: Sequence[str]) -> bool:
    if len(parts) < 2:
        return False
    first = str(parts[0]).strip().lower().lstrip("\ufeff")
    second = str(parts[1]).strip().lower()
    return first == "query" and second == "target"


def _coerce_row_parts(row: Any) -> list[str]:
    if isinstance(row, str):
        line = row.rstrip("\r\n")
        if not line.strip():
            return []
        return line.split("\t")
    if isinstance(row, (list, tuple)):
        return [str(v).strip() for v in row]
    raise MmseqsFormatError(f"unsupported row type: {type(row).__name__}")


def parse_mmseqs_rows(
    rows: Iterable[Any],
    *,
    columns: Sequence[str] | None = None,
    strict: bool = True,
) -> list[dict[str, Any]]:
    """Parse MMseqs2 rows/lines into canonical hit dictionaries.

    ``rows`` may be raw lines (strings) or pre-split field sequences. A header
    line ``query\\ttarget\\t...`` is detected and used as explicit columns and
    skipped. If ``columns`` is supplied it overrides all auto-detection.

    Every returned hit has the normalized keys:
    ``query, target, fident, alnlen, mismatch, gapopen, qstart, qend, tstart,
    tend, evalue, bits, qlen, tlen, has_span, has_lengths, span_valid,
    query_aligned_span, target_aligned_span, query_span_coverage,
    target_span_coverage, alnlen_query_ratio, alnlen_target_ratio,
    alnlen_ratio, coverage_basis`` (plus ``qseq/tseq`` when present).
    """

    explicit = tuple(str(c).strip() for c in columns) if columns is not None else None
    if explicit is not None:
        for required in ("query", "target", "fident", "alnlen"):
            if required not in explicit:
                raise MmseqsFormatError(
                    f"explicit columns missing required field {required!r}"
                )
    resolved_columns: tuple[str, ...] | None = explicit
    hits: list[dict[str, Any]] = []
    row_index = 0
    for raw_row in rows:
        parts = _coerce_row_parts(raw_row)
        if not parts:
            continue
        row_index += 1
        if _row_is_header(parts):
            header = tuple(
                str(p).strip().lower().lstrip("\ufeff") for p in parts
            )
            if resolved_columns is None:
                resolved_columns = header
            continue
        if resolved_columns is None:
            resolved_columns = detect_columns(parts)
        if len(parts) != len(resolved_columns):
            raise MmseqsFormatError(
                f"row {row_index}: expected {len(resolved_columns)} columns "
                f"({resolved_columns}), got {len(parts)}"
            )
        raw = dict(zip(resolved_columns, parts))
        context = f"row {row_index}"
        query = str(raw.get("query", "")).strip()
        target = str(raw.get("target", "")).strip()
        if not query or not target:
            raise MmseqsFormatError(f"{context}: empty query/target identifier")
        fident = _parse_float(raw.get("fident"), "fident", context=context)
        if fident > 1.5:
            # Percent-scale tolerance matching the Stage 1 G4 parser.
            fident = fident / 100.0
        if fident < 0.0:
            raise MmseqsFormatError(f"{context}: negative fident {fident}")
        alnlen = _parse_int(raw.get("alnlen"), "alnlen", context=context)
        if alnlen < 0:
            raise MmseqsFormatError(f"{context}: negative alnlen {alnlen}")
        hit: dict[str, Any] = {
            "query": query,
            "target": target,
            "fident": fident,
            "alnlen": alnlen,
            "mismatch": None,
            "gapopen": None,
            "qstart": None,
            "qend": None,
            "tstart": None,
            "tend": None,
            "evalue": None,
            "bits": None,
            "qlen": None,
            "tlen": None,
        }
        for field in ("mismatch", "gapopen", "qstart", "qend", "tstart", "tend"):
            if field in raw and str(raw[field]).strip() != "":
                hit[field] = _parse_int(raw[field], field, context=context)
        for field in ("evalue", "bits"):
            if field in raw and str(raw[field]).strip() != "":
                hit[field] = _parse_float(raw[field], field, context=context)
        for field in ("qlen", "tlen"):
            if field in raw and str(raw[field]).strip() != "":
                value = _parse_int(raw[field], field, context=context)
                if value <= 0:
                    raise MmseqsFormatError(
                        f"{context}: {field} must be positive, got {value}"
                    )
                hit[field] = value
        for field in ("qseq", "tseq"):
            if field in raw:
                hit[field] = str(raw[field]).strip()
        if strict:
            _annotate_hit(hit, strict=True)
        else:
            try:
                _annotate_hit(hit, strict=True)
            except AlignmentSpanError:
                hit["span_valid"] = False
                hit["coverage_basis"] = "invalid_span"
                hit["query_span_coverage"] = None
                hit["target_span_coverage"] = None
        hits.append(hit)
    return hits


def parse_mmseqs_file(
    path: str | Path,
    *,
    columns: Sequence[str] | None = None,
    strict: bool = True,
) -> list[dict[str, Any]]:
    """Parse a raw MMseqs2 ``.m8`` / ``.tsv`` file into canonical hits."""

    file_path = Path(path)
    with file_path.open(encoding="utf-8", errors="replace") as handle:
        return parse_mmseqs_rows(handle, columns=columns, strict=strict)


# Backwards-friendly alias used by some callers.
parse_mmseqs_m8 = parse_mmseqs_file


# ---------------------------------------------------------------------------
# Canonical hit predicates (P0-03 + P1-01)
# ---------------------------------------------------------------------------


def is_local_hit(hit: Any, min_fident: float = LOCAL_MIN_FIDENT) -> bool:
    """Canonical local identity predicate: ``fident >= min_fident``."""

    if not isinstance(hit, Mapping):
        return False
    fident = _number_or_none(hit.get("fident"))
    threshold = _number_or_none(min_fident)
    if fident is None or threshold is None:
        return False
    return fident >= threshold


def _hit_span_coverages(hit: Mapping[str, Any]) -> tuple[float, float] | None:
    qc = _number_or_none(hit.get("query_span_coverage"))
    tc = _number_or_none(hit.get("target_span_coverage"))
    if qc is not None and tc is not None:
        if 0.0 <= qc <= 1.0 and 0.0 <= tc <= 1.0:
            return qc, tc
        return None
    # Fail closed, but allow raw mapping inputs carrying span coordinates.
    try:
        qstart, qend = hit["qstart"], hit["qend"]
        tstart, tend = hit["tstart"], hit["tend"]
        qlen, tlen = hit["qlen"], hit["tlen"]
        return (
            span_coverage(qstart, qend, qlen),
            span_coverage(tstart, tend, tlen),
        )
    except (KeyError, AlignmentSpanError, TypeError, ValueError):
        return None


def is_full_chain_hit(
    hit: Any,
    min_fident: float = FULL_CHAIN_MIN_FIDENT,
    min_cov: float = FULL_CHAIN_MIN_COVERAGE,
) -> bool:
    """Canonical full-chain match predicate shared by G4 and G6.

    Requires ``fident >= min_fident`` AND span-based query coverage
    ``>= min_cov`` AND span-based target coverage ``>= min_cov``.
    Fails closed (returns ``False``) when spans/lengths are missing or
    invalid; NEVER falls back to gap-inflated ``alnlen / seq_len``.
    """

    if not isinstance(hit, Mapping):
        return False
    if not is_local_hit(hit, min_fident):
        return False
    coverages = _hit_span_coverages(hit)
    if coverages is None:
        return False
    qc, tc = coverages
    cov = _number_or_none(min_cov)
    if cov is None:
        return False
    return qc >= cov and tc >= cov


def is_legacy_alnlen_full_chain_hit(
    hit: Any,
    min_fident: float = FULL_CHAIN_MIN_FIDENT,
    min_cov: float = FULL_CHAIN_MIN_COVERAGE,
) -> bool:
    """Diagnostic-only legacy predicate using ``alnlen / seq_len``.

    Used solely to report legacy comparison counts (e.g. RR7 611 vs 597).
    MUST NOT be used for canonical split or cluster assignment.
    """

    if not isinstance(hit, Mapping):
        return False
    if not is_local_hit(hit, min_fident):
        return False
    alnlen = hit.get("alnlen")
    qlen = hit.get("qlen")
    tlen = hit.get("tlen")
    if isinstance(alnlen, bool) or isinstance(qlen, bool) or isinstance(tlen, bool):
        return False
    try:
        aln = int(alnlen)
        ql = int(qlen)
        tl = int(tlen)
    except (TypeError, ValueError):
        return False
    if aln < 0 or ql <= 0 or tl <= 0:
        return False
    cov = _number_or_none(min_cov)
    if cov is None:
        return False
    return (aln / float(ql)) >= cov and (aln / float(tl)) >= cov


# ---------------------------------------------------------------------------
# Deterministic Union-Find / connected components + multi-modal edges
# ---------------------------------------------------------------------------


def _component_id(members: Sequence[str]) -> str:
    digest = hashlib.sha256("|".join(sorted(members)).encode("utf-8")).hexdigest()
    return "comp_" + digest[:16]


def _coerce_edge_pair(edge: Any, *, context: str) -> tuple[str, str]:
    if isinstance(edge, Mapping):
        source = edge.get("source", edge.get("a", edge.get("node_a")))
        target = edge.get("target", edge.get("b", edge.get("node_b")))
        if source is None or target is None:
            raise ValueError(f"{context}: edge mapping missing source/target")
        return str(source), str(target)
    if isinstance(edge, (list, tuple)) and len(edge) == 2:
        return str(edge[0]), str(edge[1])
    raise ValueError(f"{context}: edge must be a 2-tuple or mapping")


def build_connected_components(
    nodes: Iterable[str],
    edges: Iterable[Any],
) -> dict[str, Any]:
    """Deterministic connected components over declared nodes.

    Raises ``ValueError`` if any edge endpoint is not a declared node
    (fail-closed against hidden/unresolved nodes). Returns sorted component
    member lists, deterministic ``comp_<sha256[:16]>`` ids, and
    ``node_to_component``.
    """

    node_list = sorted({str(node) for node in nodes})
    node_set = set(node_list)
    pairs: list[tuple[str, str]] = []
    for index, edge in enumerate(edges):
        a, b = _coerce_edge_pair(edge, context=f"edge {index}")
        if a not in node_set or b not in node_set:
            missing = sorted({n for n in (a, b) if n not in node_set})
            raise ValueError(
                f"edge {index} references undeclared node(s): {missing}"
            )
        pairs.append((a, b))

    parent = {node: node for node in node_list}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if ra < rb:
            parent[rb] = ra
        else:
            parent[ra] = rb

    for a, b in pairs:
        union(a, b)

    grouped: dict[str, list[str]] = {}
    for node in node_list:
        grouped.setdefault(find(node), []).append(node)
    member_lists = sorted(
        (sorted(members) for members in grouped.values()),
        key=lambda members: tuple(members),
    )
    components_by_id = {
        _component_id(members): list(members) for members in member_lists
    }
    node_to_component = {
        node: _component_id(members)
        for members in member_lists
        for node in members
    }
    return {
        "components": member_lists,
        "components_by_id": components_by_id,
        "node_to_component": node_to_component,
        "component_count": len(member_lists),
        "edge_count": len(pairs),
    }


def connected_components(
    nodes: Iterable[str],
    edges: Iterable[Any],
) -> list[list[str]]:
    """Convenience wrapper returning only the deterministic component lists."""

    return build_connected_components(nodes, edges)["components"]


def build_multimodal_components(
    nodes: Iterable[str],
    typed_edges: Iterable[Any],
) -> dict[str, Any]:
    """Build unified components from typed multi-modal edges (P0-01 helper).

    Accepted edge types are exactly ``TYPED_EDGE_TYPES``:
    ``sequence_full_chain``, ``binding_site``, ``ligand_exact_inchikey``,
    ``ligand_exact_smiles``, ``ligand_ecfp4_tanimoto``.

    Each edge may be a mapping with ``edge_type``/``source``/``target`` (any
    additional metadata is preserved) or a 3-tuple ``(edge_type, source,
    target)``. Unknown types or undeclared nodes fail closed with
    ``ValueError``. Returns the component result plus ``edge_audit`` and
    ``edge_counts_by_type``.
    """

    node_list = sorted({str(node) for node in nodes})
    node_set = set(node_list)
    simple_edges: list[tuple[str, str]] = []
    audit: list[dict[str, Any]] = []
    counts: dict[str, int] = {edge_type: 0 for edge_type in TYPED_EDGE_TYPES}
    for index, raw_edge in enumerate(typed_edges):
        if isinstance(raw_edge, Mapping):
            entry = dict(raw_edge)
            edge_type = entry.get("edge_type")
            source = entry.get("source", entry.get("a"))
            target = entry.get("target", entry.get("b"))
        elif isinstance(raw_edge, (list, tuple)) and len(raw_edge) == 3:
            edge_type, source, target = raw_edge
            entry = {}
        else:
            raise ValueError(
                f"typed edge {index}: expected mapping or 3-tuple, "
                f"got {type(raw_edge).__name__}"
            )
        if edge_type not in TYPED_EDGE_TYPES:
            raise ValueError(
                f"typed edge {index}: unknown edge_type {edge_type!r}; "
                f"allowed={TYPED_EDGE_TYPES}"
            )
        if source is None or target is None:
            raise ValueError(f"typed edge {index}: missing source/target")
        source = str(source)
        target = str(target)
        if source not in node_set or target not in node_set:
            missing = sorted({n for n in (source, target) if n not in node_set})
            raise ValueError(
                f"typed edge {index} references undeclared node(s): {missing}"
            )
        audit_entry = {
            **entry,
            "edge_index": index,
            "edge_type": str(edge_type),
            "source": source,
            "target": target,
            "self_loop": source == target,
        }
        audit.append(audit_entry)
        counts[str(edge_type)] += 1
        if source != target:
            simple_edges.append((source, target))

    base = build_connected_components(node_list, simple_edges)
    return {
        **base,
        "edge_audit": audit,
        "edge_counts_by_type": counts,
    }


__all__ = [
    "SCHEMA_ID",
    "FULL_CHAIN_MIN_FIDENT",
    "FULL_CHAIN_MIN_COVERAGE",
    "LOCAL_MIN_FIDENT",
    "BINDING_SITE_MIN_IDENTITY",
    "MORGAN_TANIMOTO_MIN",
    "SPLIT_NAMES",
    "TYPED_EDGE_TYPES",
    "REQUIRED_CLAIM_FLAGS",
    "ALL_CLAIM_FLAGS_FALSE",
    "G6_REQUIRED_RUN_KEYS",
    "BINDING_SITE_STATUS_VERIFIED",
    "BINDING_SITE_STATUS_PARTIAL",
    "BINDING_SITE_STATUS_UNKNOWN",
    "CANONICAL_COLUMNS",
    "LEGACY_ALIGN_COLUMNS",
    "LEGACY_ALIGN_WITH_ALIGNMENT_COLUMNS",
    "CLASSIC_M8_COLUMNS",
    "LEGACY_LENGTH_ONLY_COLUMNS",
    "SequenceAlignmentError",
    "MmseqsFormatError",
    "AlignmentSpanError",
    "detect_columns",
    "aligned_span",
    "span_coverage",
    "parse_mmseqs_rows",
    "parse_mmseqs_file",
    "parse_mmseqs_m8",
    "is_local_hit",
    "is_full_chain_hit",
    "is_legacy_alnlen_full_chain_hit",
    "build_connected_components",
    "connected_components",
    "build_multimodal_components",
]
