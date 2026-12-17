#!/usr/bin/env python3
"""Build the metadata-only SF-1A reference-mapping artifact.

The artifact exists to separate three identities that the earlier
``r7-sf1a-reference-mapping/1.0.0`` object conflated:

* ``rev7_reference_mapping_sha256`` -- the existing REV7 atom-correspondence
  *result* digest (``5ccb0142...6645``), which is also the digest pinned in the
  preparation approval contract;
* ``reference_mapping_artifact_sha256`` -- the byte SHA-256 of this derived
  JSON artifact (recorded in the manifest and in
  ``r7_1gpk_preparation.REFERENCE_MAPPING_ARTIFACT_SHA256``, not inside the
  artifact because it cannot hash itself);
* ``reference_coordinates_sha256`` -- the SHA-256 of actual reference
  coordinates, which remains ``null`` with status
  ``PENDING_COORDINATE_BINDING`` until an approved preparation step binds them.

Generation and validation are deterministic and metadata-only: the tool reads
the stored REV7 evidence TSVs (verifying their frozen SHAs) and frozen Python
metadata; it never opens a CASF ligand, a complex PDB, or any other real
molecular file, and it never calls RDKit, a scorer, docking, or minimisation.

Schema contract: ``r7-sf1a-reference-mapping-artifact/1.0.0``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep  # noqa: E402

__all__ = ["build_artifact", "artifact_bytes", "artifact_sha256"]

SCHEMA_VERSION = "1.0.0"
REV7_MAPPING_CONTRACT = "r7-1b7-correspondence/1.0.0"
ARTIFACT_STATUS = "METADATA_ONLY_PENDING_COORDINATE_BINDING"


class ArtifactBuildError(RuntimeError):
    """Raised when stored evidence does not match the frozen pins."""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_pinned_tsv(
    path: Path, *, expected_sha256: str, label: str
) -> list[dict[str, str]]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ArtifactBuildError(f"{label} is missing or unreadable: {exc}") from exc
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected_sha256:
        raise ArtifactBuildError(
            f"{label} SHA-256 mismatch: expected {expected_sha256}, got {actual}"
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ArtifactBuildError(f"{label} is not valid UTF-8") from exc
    reader = csv.DictReader(text.splitlines(), delimiter="\t")
    if reader.fieldnames is None:
        raise ArtifactBuildError(f"{label} has no header")
    rows = list(reader)
    if not rows:
        raise ArtifactBuildError(f"{label} has no data rows")
    return rows


def _reference_rows(rows: list[dict[str, str]], *, label: str) -> list[dict[str, str]]:
    selected = [
        row
        for row in rows
        if row.get("target") == prep.TARGET_ID and row.get("role") == "ligand_alias"
    ]
    if not selected:
        raise ArtifactBuildError(f"{label} has no 1gpk ligand_alias reference row")
    digests = {row.get("mapping_sha256") for row in selected}
    if digests != {prep.REFERENCE_MAPPING_SHA256}:
        raise ArtifactBuildError(
            f"{label} reference mapping_sha256 must be "
            f"{prep.REFERENCE_MAPPING_SHA256}; got {sorted(str(d) for d in digests)}"
        )
    return selected


def _preferred_reference_row(rows: list[dict[str, str]]) -> dict[str, str]:
    for row in rows:
        if row.get("file") == prep.REFERENCE_CASF_LIGAND_KEY:
            return row
    for row in rows:
        if row.get("file") == prep.TARGET_ID:
            return row
    return rows[0]


def build_artifact(
    *,
    rev7_rows_path: Path | None = None,
    eligibility_rows_path: Path | None = None,
) -> dict[str, Any]:
    rev7_path = rev7_rows_path or (REPO_ROOT / prep.REV7_ROWS_PATH)
    eligibility_path = eligibility_rows_path or (REPO_ROOT / prep.POPULATION_ROWS_PATH)
    rev7_rows = _read_pinned_tsv(
        rev7_path,
        expected_sha256=prep.REV7_ROWS_SHA256,
        label="REV7 results TSV",
    )
    eligibility_rows = _read_pinned_tsv(
        eligibility_path,
        expected_sha256=prep.POPULATION_ROWS_SHA256,
        label="REV7 eligibility TSV",
    )
    rev7_reference = _preferred_reference_row(
        _reference_rows(rev7_rows, label="REV7 results TSV")
    )
    eligibility_reference = _preferred_reference_row(
        _reference_rows(eligibility_rows, label="REV7 eligibility TSV")
    )

    if rev7_reference.get("ligand_key") != prep.REFERENCE_LIGAND_KEY:
        raise ArtifactBuildError(
            "REV7 reference ligand_key is not the frozen reference ligand"
        )
    if rev7_reference.get("atoms") != str(prep.REFERENCE_LIGAND_ATOM_COUNT):
        raise ArtifactBuildError("REV7 reference atom count is not 18")
    if rev7_reference.get("mapping_sha256") != prep.REFERENCE_MAPPING_SHA256:
        raise ArtifactBuildError("REV7 reference mapping SHA is not the frozen pin")
    if rev7_reference.get("metric_contract") != REV7_MAPPING_CONTRACT:
        raise ArtifactBuildError("REV7 reference mapping contract is not 1b7")
    if rev7_reference.get("frame_evidence_contract") != prep.REFERENCE_FRAME_CONTRACT:
        raise ArtifactBuildError("REV7 reference frame evidence contract is not 1b6")
    if rev7_reference.get("frame_coordinate_frame") != prep.REFERENCE_COORDINATE_FRAME:
        raise ArtifactBuildError("REV7 reference coordinate frame is not frozen")
    if rev7_reference.get("frame_complex_sha256") != prep.FRAME_COMPLEX_SHA256:
        raise ArtifactBuildError("REV7 reference frame complex SHA mismatch")
    if rev7_reference.get("frame_freeze_sha256") != prep.FRAME_FREEZE_SHA256:
        raise ArtifactBuildError("REV7 reference frame freeze SHA mismatch")
    if eligibility_reference.get("mapping_sha256") != prep.REFERENCE_MAPPING_SHA256:
        raise ArtifactBuildError("eligibility reference mapping SHA is not the pin")
    if eligibility_reference.get("metric_contract") != REV7_MAPPING_CONTRACT:
        raise ArtifactBuildError("eligibility reference mapping contract is not 1b7")

    artifact: dict[str, Any] = {
        "contract": prep.REFERENCE_MAPPING_ARTIFACT_CONTRACT,
        "schema_version": SCHEMA_VERSION,
        "status": ARTIFACT_STATUS,
        "target_id": prep.TARGET_ID,
        "rev7_mapping_contract": REV7_MAPPING_CONTRACT,
        "rev7_reference_mapping_sha256": prep.REFERENCE_MAPPING_SHA256,
        "rev7_reference_row": {
            "file": rev7_reference.get("file"),
            "role": rev7_reference.get("role"),
            "ligand_key": rev7_reference.get("ligand_key"),
            "atoms": prep.REFERENCE_LIGAND_ATOM_COUNT,
            "correspondence_status": rev7_reference.get("correspondence_status"),
        },
        "reference_ligand_key": prep.REFERENCE_LIGAND_KEY,
        "reference_heavy_atom_count": prep.REFERENCE_LIGAND_ATOM_COUNT,
        "reference_heavy_element_counts": {
            "C": 15,
            "N": 2,
            "O": 1,
        },
        "reference_coordinate_frame": prep.REFERENCE_COORDINATE_FRAME,
        "frame_evidence_contract": prep.REFERENCE_FRAME_CONTRACT,
        "frame_complex_sha256": prep.FRAME_COMPLEX_SHA256,
        "frame_freeze_sha256": prep.FRAME_FREEZE_SHA256,
        "reference_coordinates_sha256": None,
        "reference_coordinates_status": prep.REFERENCE_COORDINATES_STATUS,
        "candidate_rev7_mapping_sha256": dict(prep.APPROVED_REV7_MAPPING_SHAS),
        "source_evidence": {
            "rev7_rows": {
                "path": prep.REV7_ROWS_PATH,
                "sha256": prep.REV7_ROWS_SHA256,
            },
            "rev7_eligibility_rows": {
                "path": prep.POPULATION_ROWS_PATH,
                "sha256": prep.POPULATION_ROWS_SHA256,
            },
        },
        "pending_until_approval": [
            "reference_coordinates_sha256",
            "real CASF input loading",
            "real molecule preparation",
        ],
        "notes": (
            "Derived metadata-only artifact; generated from stored REV7 evidence "
            "and frozen Python pins. The artifact byte SHA is recorded in "
            "r7_1gpk_preparation.REFERENCE_MAPPING_ARTIFACT_SHA256, never inside "
            "the artifact itself."
        ),
    }
    return artifact


def artifact_bytes(artifact: dict[str, Any]) -> bytes:
    """Deterministic UTF-8 JSON serialization (sorted keys, trailing newline)."""

    return (
        json.dumps(artifact, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    ).encode("utf-8")


def artifact_sha256(artifact: dict[str, Any]) -> str:
    return hashlib.sha256(artifact_bytes(artifact)).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / prep.REFERENCE_MAPPING_ARTIFACT_PATH,
        help="artifact output path (default: frozen evidence location)",
    )
    parser.add_argument("--rev7-rows", type=Path, default=None)
    parser.add_argument("--eligibility-rows", type=Path, default=None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="verify the existing artifact bytes match the frozen artifact SHA pin",
    )
    mode.add_argument(
        "--print-sha",
        action="store_true",
        help="print the generated artifact byte SHA without writing",
    )
    args = parser.parse_args(argv)

    try:
        payload = artifact_bytes(
            build_artifact(
                rev7_rows_path=args.rev7_rows,
                eligibility_rows_path=args.eligibility_rows,
            )
        )
    except ArtifactBuildError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    digest = hashlib.sha256(payload).hexdigest()

    if args.check:
        pin = prep.REFERENCE_MAPPING_ARTIFACT_SHA256
        if len(pin) != 64:
            print(
                "ERROR: REFERENCE_MAPPING_ARTIFACT_SHA256 is not pinned yet",
                file=sys.stderr,
            )
            return 2
        try:
            existing = args.output.read_bytes()
        except OSError as exc:
            print(f"ERROR: artifact is missing or unreadable: {exc}", file=sys.stderr)
            return 2
        if existing != payload:
            print(
                "ERROR: artifact bytes differ from deterministic regeneration",
                file=sys.stderr,
            )
            return 2
        actual = hashlib.sha256(existing).hexdigest()
        if actual != pin:
            print(
                f"ERROR: artifact byte SHA {actual} does not match pin {pin}",
                file=sys.stderr,
            )
            return 2
        print(f"OK {actual} {args.output}")
        return 0

    if args.print_sha:
        print(digest)
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(payload)
    print(f"wrote {args.output} sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
