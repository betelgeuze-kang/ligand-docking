"""R7-1A frozen input verification: static bytes only, no deserialization.

The frozen manifest (``docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv``) pins 370 CASF
pose-affinity pickles by SHA256, size and header.  This module re-derives the frozen
identity from the stored bytes and recomputes duplicate groups and denominators.  It
never imports RDKit, never unpickles, and never scores.

``inspect_posed_pickle`` from :mod:`external_candidate_contract` does the byte reading;
this module only orchestrates manifest, group and denominator checks.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import hashlib
import json

from .external_candidate_contract import (
    ExternalCandidateContractError,
    ExternalCandidateSource,
    inspect_posed_pickle,
)

FROZEN_MANIFEST_SHA256 = "182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c"
EXPECTED_ROWS = 370
EXPECTED_COLUMNS = (
    "target",
    "file",
    "sha256",
    "bytes",
    "header8",
    "sha_group",
    "duplicate_of",
    "role",
)
EXPECTED_TARGETS: dict[str, tuple[int, int]] = {
    # target: (original numbered denominator, byte-unique numbered denominator)
    "1gpk": (64, 64),
    "2xb8": (69, 69),
    "3b27": (71, 71),
    "4ivc": (71, 71),
    "3uo4": (85, 83),
}


class FrozenInputError(ValueError):
    """The frozen manifest or the stored bytes no longer match the freeze."""


@dataclass(frozen=True)
class ManifestRow:
    target: str
    file_name: str
    sha256: str
    size_bytes: int
    header8_hex: str
    sha_group: str
    duplicate_of: str
    role: str

    def source(self) -> ExternalCandidateSource:
        return ExternalCandidateSource(
            target_id=self.target,
            file_name=self.file_name,
            sha256=self.sha256,
            size_bytes=self.size_bytes,
            header8_hex=self.header8_hex,
            role=self.role,
        )


def _rows_from_text(text: str) -> list[ManifestRow]:
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    rows: list[ManifestRow] = []
    for line in lines:
        parts = line.split("\t")
        if len(parts) != len(EXPECTED_COLUMNS):
            raise FrozenInputError("manifest row does not have 8 columns")
        rows.append(
            ManifestRow(
                target=parts[0],
                file_name=parts[1],
                sha256=parts[2],
                size_bytes=int(parts[3]),
                header8_hex=parts[4],
                sha_group=parts[5],
                duplicate_of=parts[6],
                role=parts[7],
            )
        )
    return rows


def load_frozen_manifest(path: str | Path) -> tuple[ManifestRow, ...]:
    """Load and validate the frozen manifest against its pinned SHA256."""

    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != FROZEN_MANIFEST_SHA256:
        raise FrozenInputError("frozen manifest changed after the freeze")
    rows = _rows_from_text(data.decode("utf-8"))
    if len(rows) != EXPECTED_ROWS:
        raise FrozenInputError(f"frozen manifest must have {EXPECTED_ROWS} rows")
    if len({row.file_name for row in rows}) != len(rows):
        raise FrozenInputError("frozen manifest has duplicate file names")
    groups: dict[str, list[str]] = {}
    for row in rows:
        try:
            row.source()
        except ExternalCandidateContractError as exc:
            raise FrozenInputError(f"manifest row {row.file_name!r}: {exc}") from exc
        groups.setdefault(row.sha256, []).append(row.file_name)
    for row in rows:
        expected_duplicate = "-" if sorted(groups[row.sha256])[0] == row.file_name else sorted(
            groups[row.sha256]
        )[0]
        if row.duplicate_of != expected_duplicate:
            raise FrozenInputError(f"manifest duplicate_of is wrong for {row.file_name!r}")
    return tuple(rows)


def _denominators(rows: list[ManifestRow]) -> dict[str, tuple[int, int]]:
    result: dict[str, tuple[int, int]] = {}
    for target in EXPECTED_TARGETS:
        numbered = [
            row for row in rows if row.target == target and row.role == "numbered_candidate"
        ]
        result[target] = (len(numbered), len({row.sha256 for row in numbered}))
    return result


def verify_frozen_inputs(
    data_dir: str | Path,
    manifest_path: str | Path,
) -> dict[str, object]:
    """Verify the stored bytes against the frozen manifest and recompute the freeze."""

    rows = load_frozen_manifest(manifest_path)
    root = Path(data_dir)
    mismatches: list[dict[str, object]] = []
    actual: dict[str, list[str]] = {}
    for row in rows:
        path = root / row.file_name
        if not path.is_file():
            mismatches.append({"file": row.file_name, "reason": "missing"})
            continue
        try:
            info = inspect_posed_pickle(path)
        except ExternalCandidateContractError as exc:
            mismatches.append({"file": row.file_name, "reason": f"header:{exc}"})
            continue
        if info["sha256"] != row.sha256:
            mismatches.append({"file": row.file_name, "reason": "sha256"})
        if info["size_bytes"] != row.size_bytes:
            mismatches.append({"file": row.file_name, "reason": "size"})
        if info["header8_hex"] != row.header8_hex:
            mismatches.append({"file": row.file_name, "reason": "header8"})
        actual.setdefault(str(info["sha256"]), []).append(row.file_name)

    manifest_groups: dict[str, list[str]] = {}
    for row in rows:
        manifest_groups.setdefault(row.sha256, []).append(row.file_name)
    recomputed = {
        sha: tuple(sorted(names)) for sha, names in actual.items() if len(names) > 1
    }
    expected = {
        sha: tuple(sorted(names)) for sha, names in manifest_groups.items() if len(names) > 1
    }
    if recomputed != expected:
        mismatches.append({"file": "<groups>", "reason": "duplicate groups changed"})

    denominators = _denominators(rows)
    for target, (original, unique) in EXPECTED_TARGETS.items():
        if denominators[target] != (original, unique):
            mismatches.append({"file": target, "reason": "denominator"})

    return {
        "manifest_sha256": FROZEN_MANIFEST_SHA256,
        "rows": len(rows),
        "mismatches": mismatches,
        "duplicate_groups": {
            sha: names for sha, names in sorted(recomputed.items())
        },
        "denominators": denominators,
        "role_counts": {
            "numbered_candidate": sum(1 for r in rows if r.role == "numbered_candidate"),
            "ligand_alias": sum(1 for r in rows if r.role == "ligand_alias"),
        },
    }


def report_json(report: dict[str, object]) -> str:
    return json.dumps(report, indent=2, sort_keys=True)


__all__ = [
    "EXPECTED_ROWS",
    "EXPECTED_TARGETS",
    "FROZEN_MANIFEST_SHA256",
    "FrozenInputError",
    "ManifestRow",
    "load_frozen_manifest",
    "report_json",
    "verify_frozen_inputs",
]
