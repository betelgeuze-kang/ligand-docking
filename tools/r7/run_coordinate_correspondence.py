#!/usr/bin/env python3
"""R7-1A-3B single-use coordinate-correspondence runner (370 frozen CASF files, 1 pass).

REV8 (run contract still ``r7-1b7-run/3.1.0``) appends the five
enumeration-accounting columns of ``r7-1b8-enumeration-counters/1.0.0``
(``enumeration_total``, ``enumeration_visited``, ``graph_valid_count``,
``graph_rejected_count``, ``rmsd_evaluated_count``) to the 35-column row
contract, so the row now records graph-rejected visits separately from
graph-valid correspondences and ``exhaustive`` is validated against the visit
count. The run id is unchanged because the payload is additive and
self-identifying (the new columns carry their own contract id in the run
record); ``load_rows_tsv`` still accepts the 35-column REV7 header.


REV7 (``r7-1b7-run/3.0.0``) fixes three reviewer P0 defects:

* the coordinate inspector actually executed (``tools/r7/coordinate_inspector.py``)
  now has its own path + SHA pin in ``loader_identity``; the parent verifies the
  file on disk and the child-reported inspector path/SHA against that pin;
* the complex-freeze file's own SHA is pinned
  (``a86603af...``) and the exact five-target set {1gpk, 2xb8, 3b27, 3uo4, 4ivc}
  is enforced (missing or extra targets abort); one shared ``validate_inputs``
  function runs for both ``--preflight-only`` and real execution **before** the
  single-use claim is created;
* rows record the pinned selection decision (``decide_with_pins`` over the
  approved target -> complex sha256 table and approved freeze sha), so synthetic
  fixture evidence or another target's transplanted evidence can never reach a
  real-population PRIMARY.

REV6 (``r7-1b6-run/3.0.0``): reference-frame status is written from validated
frozen-complex provenance, never from a successful correspondence. Each complex
row declares the complex PDB sha256, the complex-freeze sha256, the evidence
contract/kind/source, the coordinate-frame declaration and a digest binding all
of them; a row whose evidence is absent or unverifiable is fail-closed.

Guarantees
- the frozen manifest is validated through ``frozen_input_verifier.load_frozen_manifest``
  (pinned SHA, 370 rows, duplicate groups);
- every complex PDB SHA is checked against ``r7-evidence/r7-1a3b/complex-freeze.json``
  before any pickle is read;
- every frozen pickle is loaded through the pinned identity and bwrap-isolated child
  (bytes hashed by the parent, passed via stdin) with the coordinate inspector;
- one file -> one deserialization, one ligand correspondence, one frame check, one
  pocket subset check; nothing is prepared, minimised, docked or scored;
- single-use claim; 900 s budget (30 s per-file cap) with remaining-time timeout;
- preflight/claim/failure sidecars and run-id reuse are fail-closed;
- row accounting: PASS + AMBIGUOUS + FAILED + FORMAT_MISMATCH + NOT_RUN == total_rows,
  and eligibility buckets sum to total_rows (record contains the denominator check);
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping
import argparse
import csv
import hashlib
import json
import math
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking.frozen_input_verifier import (  # noqa: E402
    FROZEN_MANIFEST_SHA256,
    EXPECTED_ROWS,
    FrozenInputError,
    load_frozen_manifest,
)
from betelgeuze_engine_v2.docking.isolated_pickle_loader import (  # noqa: E402
    IsolatedPickleError,
    IsolationUnavailableError,
    LoadLimits,
    PayloadDigestMismatchError,
    PayloadFormatMismatchError,
    REAL_INPUT_ALLOWLIST,
    load_pickle_metadata,
    os_isolation_available,
)
from betelgeuze_engine_v2.docking.ligand_reference_connectivity import (  # noqa: E402
    parse_conect_bonds,
)
from betelgeuze_engine_v2.docking.r7_correspondence_contract import (  # noqa: E402
    CONTRACT_ID as CORRESPONDENCE_CONTRACT,
    COUNTER_COLUMNS,
    COUNTER_CONTRACT,
    FRAME_COORDINATE_CARTESIAN,
    FRAME_EVIDENCE_COLUMNS,
    FRAME_EVIDENCE_CONTRACT,
    FRAME_KIND_FROZEN_COMPLEX,
    FRAME_SOURCE_FROZEN_COMPLEX,
    INVALID_MAPPING,
    SHARED_COMPLEX_FRAME,
    evaluate_correspondence,
    make_frame_evidence,
    validate_frame_evidence,
)
from betelgeuze_engine_v2.docking.ligand_residue_correspondence import (  # noqa: E402
    match_ligand,
    parse_protein_atoms,
    parse_residue_coords,
    parse_residues,
    pocket_overlap,
    unit_plausibility,
)
from betelgeuze_engine_v2.docking.loader_identity import (  # noqa: E402
    COORDINATE_INSPECTOR_PATH,
    LoaderIdentityError,
    assert_runtime_matches,
    validate_coordinate_inspector_runtime,
    verify_coordinate_inspector_pin,
    verify_default_identity,
)
from betelgeuze_engine_v2.docking.r7_selection_rules import (  # noqa: E402
    APPROVED_COMPLEX_SHA256,
    APPROVED_FREEZE_SHA256,
    APPROVED_FRAME_PINS,  # noqa: F401 (re-exported for tests/tools patching)
    APPROVED_TARGETS,
    CONTRACT_ID as SELECTION_CONTRACT,
    decide as decide_unpinned,
    decide_with_pins,
    eligibility_denominator,
)

DEFAULT_MANIFEST = ROOT / "docs" / "r7" / "R7-0-INPUT-MANIFEST-FROZEN.tsv"
DEFAULT_COMPLEX_FREEZE = ROOT / "r7-evidence" / "r7-1a3b" / "complex-freeze.json"
DEFAULT_BUDGET_SECONDS = 900.0
PER_FILE_TIMEOUT_S = 30.0
INSPECTOR_PATH = COORDINATE_INSPECTOR_PATH
COMPLEX_FREEZE_CONTRACT = "r7-1a3b-correspondence/1.0.0"
COMPLEX_CONTRACT = CORRESPONDENCE_CONTRACT
RUN_CONTRACT = "r7-1b7-run/3.1.0"
REFERENCE_FRAME_SHARED = SHARED_COMPLEX_FRAME
_ROW_COLUMNS_REV7 = (
    "target", "file", "role", "status", "detail", "ligand_status", "ligand_key",
    "metric_contract", "aligned_conformer_rmsd", "docking_rmsd_to_reference",
    "reference_frame_status", *FRAME_EVIDENCE_COLUMNS, "best", "second", "gap",
    "visited", "total", "exhaustive", "candidates", "pocket_status",
    "pocket_fraction", "unit_status", "mapping_sha256", "atoms",
    "correspondence_status", "graph_scope", "copy_status", "eligibility",
)
#: REV8 appends the enumeration-accounting columns (self-identifying counter
#: contract) without reordering or renaming any REV7 column, so a REV7 rows file
#: is still readable by :func:`load_rows_tsv`.
ROW_COLUMNS = (*_ROW_COLUMNS_REV7, *COUNTER_COLUMNS)
#: The exact 35-column REV7 header, still accepted by :func:`load_rows_tsv`.
LEGACY_ROW_COLUMNS = _ROW_COLUMNS_REV7
#: Every file a run id may leave behind. A run id is single-use: if any of
#: these exists for a requested run id, the batch refuses before doing work.
RUN_ARTIFACT_SUFFIXES = (
    ".claim",
    ".json",
    ".rows.tsv",
    ".preflight.json",
    ".preflight-failure.json",
)
PREFLIGHT_RESULT_SUFFIX = ".preflight.json"
PREFLIGHT_FAILURE_SUFFIX = ".preflight-failure.json"
INTEGRITY_ERRORS = (PayloadDigestMismatchError, LoaderIdentityError, IsolationUnavailableError)


class PreflightError(RuntimeError):
    pass


class ClaimError(RuntimeError):
    """A run id was already claimed."""


def run_artifact_paths(out_dir: str | Path, run_id: str) -> dict[str, Path]:
    directory = Path(out_dir)
    return {
        suffix: directory / f"run-{run_id}{suffix}"
        for suffix in RUN_ARTIFACT_SUFFIXES
    }


def existing_run_artifacts(out_dir: str | Path, run_id: str) -> list[Path]:
    """Return any existing artifact (including dangling symlinks) for run_id."""
    return [
        path
        for path in run_artifact_paths(out_dir, run_id).values()
        if path.exists() or path.is_symlink()
    ]


def ensure_run_id_unused(out_dir: str | Path, run_id: str) -> None:
    existing = existing_run_artifacts(out_dir, run_id)
    if existing:
        names = ", ".join(path.name for path in existing)
        raise ClaimError(
            f"refusing to reuse run id {run_id!r}: existing artifact(s): {names}"
        )


def claim_run(out_dir: str | Path, run_id: str) -> Path:
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    for suffix in (".json", ".rows.tsv"):
        path = directory / f"run-{run_id}{suffix}"
        if path.exists() or path.is_symlink():
            raise ClaimError(
                f"run id {run_id!r} already has artifact {path}; refusing to claim"
            )
    claim = directory / f"run-{run_id}.claim"
    try:
        with claim.open("x", encoding="utf-8") as handle:
            handle.write(f"run_id={run_id}\n")
    except FileExistsError as exc:
        raise ClaimError(f"run id {run_id!r} is already claimed: {claim}") from exc
    return claim


def _write_preflight_result(out_dir: Path, run_id: str, payload: dict) -> Path:
    path = out_dir / f"run-{run_id}{PREFLIGHT_RESULT_SUFFIX}"
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    except FileExistsError as exc:
        raise ClaimError(
            f"refusing to overwrite existing preflight result: {path}"
        ) from exc
    return path


def _write_preflight_failure(out_dir: Path, run_id: str, payload: dict) -> Path:
    path = out_dir / f"run-{run_id}{PREFLIGHT_FAILURE_SUFFIX}"
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    except FileExistsError:
        # An existing failure record is never overwritten.
        pass
    return path


def _freeze_target(path: str) -> str:
    return Path(path).name.split("_")[0]


def validate_complex_freeze(
    freeze_path: str | Path,
    *,
    approved_freeze_sha: str | None = None,
    approved_complex_sha256: Mapping[str, str] | None = None,
) -> dict[str, Path]:
    """Validate the freeze file's own SHA, exact target set and PDB SHAs.

    ``approved_*`` default to the module pins (resolved at call time). Tests may
    pass synthetic pins to exercise the validation without touching real data.
    Returns target -> complex PDB path.
    """
    freeze_digest = APPROVED_FREEZE_SHA256 if approved_freeze_sha is None else approved_freeze_sha
    approved = APPROVED_COMPLEX_SHA256 if approved_complex_sha256 is None else approved_complex_sha256
    freeze = Path(freeze_path)
    if not freeze.is_file():
        raise PreflightError("complex freeze file is missing")
    raw = freeze.read_bytes()
    actual_freeze = hashlib.sha256(raw).hexdigest()
    if actual_freeze != freeze_digest:
        raise PreflightError(
            "complex freeze SHA256 does not match the approved freeze pin"
        )
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PreflightError("complex freeze file is not valid JSON") from exc
    if not isinstance(data, dict) or data.get("contract") != COMPLEX_FREEZE_CONTRACT:
        raise PreflightError("unexpected complex freeze contract")
    artifacts = data.get("artifacts")
    if not isinstance(artifacts, dict) or not artifacts:
        raise PreflightError("complex freeze carries no artifacts")
    by_target: dict[str, Path] = {}
    for path in artifacts:
        target = _freeze_target(path)
        if target in by_target:
            raise PreflightError(f"complex freeze has two PDBs for target {target}")
        by_target[target] = Path(path)
    expected_targets = set(approved)
    missing = sorted(expected_targets - set(by_target))
    extra = sorted(set(by_target) - expected_targets)
    if missing or extra:
        raise PreflightError(
            "complex freeze target set mismatch: "
            f"missing={missing} extra={extra} expected={sorted(expected_targets)}"
        )
    for target, path in sorted(by_target.items()):
        entry = artifacts[str(path)]
        if not isinstance(entry, dict) or entry.get("sha256") != approved[target]:
            raise PreflightError(
                f"complex freeze entry for target {target} does not match the approved complex sha256"
            )
        if not path.is_file():
            raise PreflightError(f"complex PDB is missing: {path}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != approved[target]:
            raise PreflightError(f"complex PDB SHA256 mismatch for target {target}: {path}")
    return by_target


def validate_inputs(
    manifest_path: str | Path,
    complex_freeze_path: str | Path,
    user_site: str,
    *,
    expected_manifest_sha: str = FROZEN_MANIFEST_SHA256,
) -> dict[str, object]:
    """Shared preflight/execution input validation (runs before any claim).

    Validates: frozen manifest SHA + 370 rows + exact target set; the complex
    freeze file's own approved SHA; the freeze contract; the exact five-target
    set (missing/extra rejected); every complex PDB SHA against the approved
    target pins; the pinned metadata/coordinate inspector identities, approved
    RDKit runtime and OS isolation.
    """
    manifest = Path(manifest_path)
    if not manifest.is_file():
        raise PreflightError("frozen manifest is missing")
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != expected_manifest_sha:
        raise PreflightError("frozen manifest SHA256 does not match the pinned digest")
    try:
        rows = load_frozen_manifest(manifest)
    except FrozenInputError as exc:
        raise PreflightError(str(exc)) from exc
    if len(rows) != EXPECTED_ROWS:
        raise PreflightError(f"frozen manifest must have {EXPECTED_ROWS} rows")
    manifest_targets = {row.target for row in rows}
    expected_targets = set(APPROVED_TARGETS)
    missing_rows = sorted(expected_targets - manifest_targets)
    extra_rows = sorted(manifest_targets - expected_targets)
    if missing_rows or extra_rows:
        raise PreflightError(
            "frozen manifest target set mismatch: "
            f"missing={missing_rows} extra={extra_rows}"
        )
    complex_by_target = validate_complex_freeze(complex_freeze_path)
    identity = verify_default_identity()
    inspector_identity = verify_coordinate_inspector_pin(INSPECTOR_PATH)
    approved = assert_runtime_matches(user_site)
    if not os_isolation_available():
        raise PreflightError("OS isolation (bubblewrap) is unavailable")
    block = {
        "identity": {
            **identity.as_dict(),
            **approved,
            "coordinate_inspector_path": inspector_identity["inspector_path"],
            "coordinate_inspector_sha256": inspector_identity["inspector_sha256"],
        },
        "complexes": len(complex_by_target),
        "complex_freeze_sha256": hashlib.sha256(
            Path(complex_freeze_path).read_bytes()
        ).hexdigest(),
        "frame_evidence_contract": FRAME_EVIDENCE_CONTRACT,
        "approved_targets": sorted(expected_targets),
        "approved_freeze_sha256": APPROVED_FREEZE_SHA256,
    }
    return {"rows": rows, "block": block, "complex_by_target": complex_by_target}


def preflight(
    manifest_path: str | Path,
    complex_freeze_path: str | Path,
    user_site: str,
    *,
    expected_manifest_sha: str = FROZEN_MANIFEST_SHA256,
) -> dict[str, object]:
    """Validate manifest, complex freezes, loader identity and OS isolation."""
    return validate_inputs(
        manifest_path,
        complex_freeze_path,
        user_site,
        expected_manifest_sha=expected_manifest_sha,
    )["block"]


def load_coordinate_metadata(
    path: str | Path,
    *,
    expected_sha256: str,
    user_site: str,
    timeout_seconds: float,
) -> dict[str, object]:
    """One isolated deserialization with the coordinate inspector.

    Mirrors ``isolated_pickle_loader.load_frozen_candidate`` (same identity pin, REAL
    allowlist, bwrap isolation, runtime report) but uses the coordinate inspector
    instead of the metadata inspector, because this stage needs atom coordinates.
    """
    identity = verify_default_identity()
    # P0-1: pin the coordinate inspector file actually executed, both before
    # and after the child run (never trust the child report as the only check).
    inspector = verify_coordinate_inspector_pin(INSPECTOR_PATH)
    approved = assert_runtime_matches(user_site)
    meta = load_pickle_metadata(
        path,
        expected_sha256=expected_sha256,
        allowed=REAL_INPUT_ALLOWLIST,
        extra_paths=(user_site,),
        limits=LoadLimits(timeout_s=float(timeout_seconds)),
        max_bytes=16 * 1024 * 1024,
        inspect_file=INSPECTOR_PATH,
        isolation="bwrap",
        identity=identity,
        report_runtime=True,
    )
    loaded = meta.get("runtime") or {}
    if loaded.get("rdkit_sha256") != approved["rdkit_init_sha256"]:
        raise LoaderIdentityError("child loaded a different rdkit __init__.py than the pinned runtime")
    if loaded.get("rdkit_rdchem_sha256") != approved["rdkit_rdchem_so_sha256"]:
        raise LoaderIdentityError("child loaded a different rdkit native module than the pinned runtime")
    if not str(loaded.get("rdkit_file", "")).startswith(str(Path(user_site).resolve())):
        raise LoaderIdentityError("child imported rdkit outside the approved user_site")
    validate_coordinate_inspector_runtime(meta, disk_path=INSPECTOR_PATH)
    meta["identity"] = {
        **identity.as_dict(),
        **approved,
        "coordinate_inspector_path": inspector["inspector_path"],
        "coordinate_inspector_sha256": inspector["inspector_sha256"],
    }
    return meta


class _ComplexCache:
    """Parsed complexes plus the frozen provenance that backs their frame."""

    def __init__(self, freeze_sha256: str = "") -> None:
        self._freeze_sha256 = str(freeze_sha256)
        self._cache: dict[str, dict] = {}

    def get(self, path: Path) -> dict:
        entry = self._cache.get(str(path))
        if entry is None:
            raw = path.read_bytes()
            pdb_text = raw.decode("utf-8", errors="replace")
            complex_sha256 = hashlib.sha256(raw).hexdigest()
            frame_evidence: dict[str, str] = {}
            if self._freeze_sha256:
                frame_evidence = make_frame_evidence(
                    kind=FRAME_KIND_FROZEN_COMPLEX,
                    source=FRAME_SOURCE_FROZEN_COMPLEX,
                    coordinate_frame=FRAME_COORDINATE_CARTESIAN,
                    complex_sha256=complex_sha256,
                    freeze_sha256=self._freeze_sha256,
                )
            entry = {
                "residues": parse_residues(pdb_text),
                "residue_coords": parse_residue_coords(pdb_text),
                "residue_bonds": parse_conect_bonds(pdb_text),
                "protein": parse_protein_atoms(pdb_text),
                "frame_evidence": frame_evidence,
            }
            self._cache[str(path)] = entry
        return entry


def _heavy_bonds(mol: dict, heavy_indices: list[int]) -> tuple[tuple[int, int], ...]:
    """Heavy-only bond pairs renumbered into the heavy-atom index space."""
    position = {full: local for local, full in enumerate(heavy_indices)}
    pairs = set()
    for pair in mol.get("bonds") or ():
        try:
            i, j = int(pair[0]), int(pair[1])
        except (TypeError, ValueError, IndexError):
            continue
        if i in position and j in position:
            pairs.add((min(position[i], position[j]), max(position[i], position[j])))
    return tuple(sorted(pairs))


def _direct_rmsd(pose_xyz, ref_xyz, mapping) -> float:
    """RMSD in the shared receptor/reference frame, without any superposition."""
    total = 0.0
    for pose_index, ref_index in enumerate(mapping):
        px, py, pz = (float(value) for value in pose_xyz[pose_index])
        rx, ry, rz = (float(value) for value in ref_xyz[ref_index])
        total += (px - rx) ** 2 + (py - ry) ** 2 + (pz - rz) ** 2
    return math.sqrt(total / len(mapping))


def evaluate_row(
    meta: dict,
    complex_data: dict,
    *,
    target: str | None = None,
    role: str = "numbered_candidate",
    file_name: str = "",
) -> dict[str, str]:
    """Decide ligand correspondence and record the REV7 row metrics.

    Correspondence success and reference-frame evidence are independent inputs:
    a resolved mapping never grants ``SHARED_COMPLEX_FRAME``. The frame status
    comes from ``validate_frame_evidence`` over the provenance carried by the
    complex cache and is fail-closed. When ``target`` is supplied (the runner's
    real row path) the frame evidence is additionally cross-checked against the
    approved target -> complex sha256 pin and approved freeze sha, synthetic
    fixture evidence is rejected, and the row records the strict pinned
    selection decision (``decide_with_pins``) in ``eligibility``. Copies are
    never selected by coordinates.
    """
    elements = meta.get("elements") or []
    if meta.get("shape") != "mol_pair" or len(elements) != 2:
        raise TypeError("inspector returned an unexpected shape")
    mol0, mol1 = elements
    heavy0 = [i for i, symbol in enumerate(mol0["elements"]) if symbol != "H"]
    heavy0_elements = tuple(mol0["elements"][i] for i in heavy0)
    heavy0_coords = [mol0["coords"][i] for i in heavy0]
    pose_bonds = _heavy_bonds(mol0, heavy0)
    counts: dict[str, int] = {}
    for symbol in heavy0_elements:
        counts[symbol] = counts.get(symbol, 0) + 1

    correspondence = match_ligand(counts, complex_data["residues"])
    candidates = list(correspondence.matched) or list(correspondence.candidates)
    resolution: list[dict] = []
    resolved: dict | None = None
    for key in candidates:
        residue_elements, residue_coords = complex_data["residue_coords"][key]
        reference_bonds = complex_data.get("residue_bonds", {}).get(key)
        if pose_bonds and reference_bonds:
            result = evaluate_correspondence(
                heavy0_elements,
                heavy0_coords,
                residue_elements,
                residue_coords,
                pose_bonds=pose_bonds,
                ref_bonds=reference_bonds,
            )
        else:
            result = evaluate_correspondence(
                heavy0_elements, heavy0_coords, residue_elements, residue_coords
            )
        docking_rmsd = None
        if result.mapping:
            docking_rmsd = _direct_rmsd(heavy0_coords, residue_coords, result.mapping)
        entry = {
            "key": key,
            "status": result.status,
            "best": result.best_aligned_rmsd,
            "second": result.second_aligned_rmsd,
            "gap": result.gap_angstrom,
            "visited": result.candidates_examined,
            "total": result.candidates_total,
            "enumeration_total": result.enumeration_total,
            "enumeration_visited": result.enumeration_visited,
            "graph_valid_count": result.graph_valid_count,
            "graph_rejected_count": result.graph_rejected_count,
            "rmsd_evaluated_count": result.rmsd_evaluated_count,
            "exhaustive": result.exhaustive,
            "docking_rmsd": docking_rmsd,
            "graph_scope": result.graph_scope,
            "mapping": [int(index) for index in result.mapping],
        }
        if result.status != INVALID_MAPPING and result.mapping:
            if resolved is None or entry["best"] < resolved["best"]:
                resolved = entry
        resolution.append(entry)

    ligand_status = correspondence.status
    resolved_key: str | None = None
    if ligand_status == "MATCHED_UNIQUE" and resolved is not None:
        resolved_key = correspondence.matched[0]
    elif ligand_status == "AMBIGUOUS":
        # Never pick a copy from coordinates: the numbered candidates of a
        # multi-copy ligand stay COPY_EQUIVALENCE_UNVERIFIED in the rules.
        resolved_key = None

    mapping_sha = hashlib.sha256(
        json.dumps(
            {
                "ligand_status": ligand_status,
                "correspondence_contract": COMPLEX_CONTRACT,
                "resolution": resolution,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()

    unit = unit_plausibility([tuple(xyz) for xyz in mol0["coords"]])
    pocket = pocket_overlap(
        tuple(mol1["elements"]),
        [tuple(xyz) for xyz in mol1["coords"]],
        complex_data["protein"][0],
        complex_data["protein"][1],
    )

    def _fmt(value) -> str:
        if value is None:
            return ""
        number = float(value)
        return f"{number:.6f}" if math.isfinite(number) else ""

    detail = correspondence.reason
    correspondence_status = resolved["status"] if resolved else ""
    copy_status = "AMBIGUOUS" if ligand_status == "AMBIGUOUS" else "NOT_APPLICABLE"
    if ligand_status == "NO_MATCH":
        status = "FAILED"
        detail = "no HETATM residue matches the ligand heavy-atom composition"
    elif ligand_status == "AMBIGUOUS":
        status = "AMBIGUOUS"
        detail = detail or "multiple residue copies; equivalence is unverified"
    elif resolved is None:
        status = "FAILED"
        detail = "no ligand residue produced a valid atom mapping"
    elif unit["status"] != "PLAUSIBLE_ANGSTROM":
        status = "FAILED"
        detail = f"unit {unit['status']}"
    elif pocket["status"] != "SUBSET_VERIFIED":
        status = "FAILED"
        detail = f"pocket {pocket['status']} ({pocket['fraction']:.2%} matched)"
    else:
        status = "PASS"
        detail = ""

    frame_evidence = dict(complex_data.get("frame_evidence") or {})
    if target is not None:
        expected_complex = APPROVED_COMPLEX_SHA256.get(target, "")
        frame = validate_frame_evidence(
            frame_evidence,
            expected_complex_sha256=expected_complex,
            expected_freeze_sha256=APPROVED_FREEZE_SHA256,
            require_kind=FRAME_KIND_FROZEN_COMPLEX,
        )
    else:
        frame = validate_frame_evidence(frame_evidence)
    frame_columns = {
        column: str(frame_evidence.get(column, "")) for column in FRAME_EVIDENCE_COLUMNS
    }

    row = {
        "status": status,
        "detail": detail,
        "ligand_status": ligand_status,
        "ligand_key": resolved_key or "",
        "metric_contract": COMPLEX_CONTRACT,
        "aligned_conformer_rmsd": _fmt(resolved["best"]) if resolved else "",
        "docking_rmsd_to_reference": _fmt(resolved["docking_rmsd"]) if resolved else "",
        "reference_frame_status": frame.status,
        **frame_columns,
        "best": _fmt(resolved["best"]) if resolved else "",
        "second": _fmt(resolved["second"]) if resolved else "",
        "gap": _fmt(resolved["gap"]) if resolved else "",
        "visited": str(resolved["visited"]) if resolved else "",
        "total": str(resolved["total"]) if resolved else "",
        "exhaustive": ("true" if resolved["exhaustive"] else "false") if resolved else "",
        "enumeration_total": str(resolved["enumeration_total"]) if resolved else "",
        "enumeration_visited": str(resolved["enumeration_visited"]) if resolved else "",
        "graph_valid_count": str(resolved["graph_valid_count"]) if resolved else "",
        "graph_rejected_count": str(resolved["graph_rejected_count"]) if resolved else "",
        "rmsd_evaluated_count": str(resolved["rmsd_evaluated_count"]) if resolved else "",
        "candidates": ",".join(candidates),
        "pocket_status": pocket["status"],
        "pocket_fraction": f"{pocket['fraction']:.4f}",
        "unit_status": unit["status"],
        "mapping_sha256": mapping_sha,
        "atoms": str(len(heavy0_elements)),
        "correspondence_status": correspondence_status,
        "graph_scope": resolved["graph_scope"] if resolved else "",
        "copy_status": copy_status,
    }
    decision_row = {
        "target": target or "",
        "file": file_name,
        "role": role,
        **row,
    }
    decision = (
        decide_with_pins(decision_row)
        if target is not None
        else decide_unpinned(decision_row)
    )
    row["eligibility"] = decision.eligibility
    return row


_TSV_ESCAPE_MAP = {"\\": "\\\\", "\t": "\\t", "\r": "\\r", "\n": "\\n"}
_TSV_UNESCAPE_MAP = {"\\": "\\", "t": "\t", "r": "\r", "n": "\n"}


def escape_tsv_cell(value: object) -> str:
    """Encode a cell so tabs/newlines can never split a TSV row."""
    text = "" if value is None else str(value)
    return "".join(_TSV_ESCAPE_MAP.get(char, char) for char in text)


def unescape_tsv_cell(value: str) -> str:
    """Strict inverse of :func:`escape_tsv_cell`."""
    text = "" if value is None else str(value)
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char != "\\":
            out.append(char)
            index += 1
            continue
        if index + 1 >= len(text):
            raise ValueError("dangling backslash in TSV cell")
        code = text[index + 1]
        mapped = _TSV_UNESCAPE_MAP.get(code)
        if mapped is None:
            raise ValueError(f"unsupported TSV escape \\{code}")
        out.append(mapped)
        index += 2
    return "".join(out)


def load_rows_tsv(path: str | Path) -> list[dict[str, str]]:
    """Read a rows TSV, accepting the REV8 header and the REV7 header.

    The REV8 header is the REV7 35 columns followed by the five counter columns,
    so a REV7 file still loads; its rows simply carry no counter columns and are
    consumed through the legacy (counter-free) eligibility path. Any other
    header, or a row whose field count does not match its header, fails closed.
    """
    with Path(path).open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        try:
            header = tuple(next(reader))
        except StopIteration as exc:
            raise ValueError("empty rows TSV (missing header)") from exc
        if header == ROW_COLUMNS:
            columns = ROW_COLUMNS
        elif header == LEGACY_ROW_COLUMNS:
            columns = LEGACY_ROW_COLUMNS
        else:
            raise ValueError(
                "rows TSV header matches neither the REV8 "
                f"{len(ROW_COLUMNS)}-column contract nor the REV7 "
                f"{len(LEGACY_ROW_COLUMNS)}-column contract"
            )
        rows: list[dict[str, str]] = []
        for line_number, values in enumerate(reader, start=2):
            if len(values) != len(columns):
                raise ValueError(
                    f"rows TSV line {line_number} has {len(values)} fields, "
                    f"expected {len(columns)}"
                )
            rows.append(
                {
                    name: unescape_tsv_cell(value)
                    for name, value in zip(columns, values)
                }
            )
    return rows


class _RowWriter:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.handle = path.open("w", encoding="utf-8")
        self.handle.write("\t".join(ROW_COLUMNS) + "\n")
        self.handle.flush()

    def write(self, row: dict[str, str]) -> None:
        self.handle.write(
            "\t".join(escape_tsv_cell(row.get(column, "")) for column in ROW_COLUMNS)
            + "\n"
        )
        self.handle.flush()

    def close(self) -> None:
        self.handle.close()


_FAILURE_ROW_STATUSES = frozenset({"FAILED", "FORMAT_MISMATCH", "NOT_RUN"})


def make_failure_row(
    target: str,
    file_name: str,
    role: str,
    status: str,
    detail: object,
) -> dict[str, str]:
    """Full-contract row for a file that has no correspondence evaluation.

    Every column except the identity/failure fields and the contract columns
    stays blank; ``metric_contract`` and ``eligibility`` are always populated so
    derivation and summary accounting can count the row.
    """
    if status not in _FAILURE_ROW_STATUSES:
        raise ValueError(f"unsupported failure row status: {status!r}")
    row = {column: "" for column in ROW_COLUMNS}
    row.update(
        {
            "target": str(target),
            "file": str(file_name),
            "role": str(role),
            "status": status,
            "detail": "" if detail is None else str(detail),
            "metric_contract": COMPLEX_CONTRACT,
        }
    )
    row["eligibility"] = decide_with_pins(row).eligibility
    return row


def _write_record(out_dir: Path, run_id: str, record: dict) -> None:
    path = out_dir / f"run-{run_id}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _complex_paths_by_target(complex_freeze_path: str | Path) -> dict[str, Path]:
    freeze = json.loads(Path(complex_freeze_path).read_text(encoding="utf-8"))
    result: dict[str, Path] = {}
    for path in freeze["artifacts"]:
        target = Path(path).name.split("_")[0]
        if target in result:
            raise PreflightError(f"complex freeze has two PDBs for target {target}")
        result[target] = Path(path)
    return result


def run_coordinate_batch(
    *,
    manifest_path: str | Path = DEFAULT_MANIFEST,
    data_dir: str | Path,
    out_dir: str | Path,
    run_id: str,
    user_site: str,
    complex_freeze_path: str | Path = DEFAULT_COMPLEX_FREEZE,
    budget_seconds: float = DEFAULT_BUDGET_SECONDS,
    loader=load_coordinate_metadata,
    clock=time.monotonic,
    expected_manifest_sha: str = FROZEN_MANIFEST_SHA256,
) -> dict[str, object]:
    out_path = Path(out_dir)
    # P0-1: a run id is single-use. Existing result, rows, claim or sidecar
    # files all refuse a retry *before* any validation, loader call or write.
    ensure_run_id_unused(out_path, run_id)
    out_path.mkdir(parents=True, exist_ok=True)
    started = clock()
    record: dict[str, object] = {
        "run_id": run_id,
        "contract": RUN_CONTRACT,
        "correspondence_contract": COMPLEX_CONTRACT,
        "selection_contract": SELECTION_CONTRACT,
        "frame_evidence_contract": FRAME_EVIDENCE_CONTRACT,
        "complex_freeze_contract": COMPLEX_FREEZE_CONTRACT,
        "counter_contract": COUNTER_CONTRACT,
        "manifest_sha256": expected_manifest_sha,
        "status": "RUNNING",
        "budget_seconds": budget_seconds,
        "total_rows": 0,
        "pass": 0,
        "ambiguous": 0,
        "failed": 0,
        "format_mismatch": 0,
        "not_run": 0,
        "eligibility": {},
        "denominator": {
            "total_rows": 0,
            "accounted_rows": 0,
            "unaccounted_rows": 0,
            "unexpected_eligibilities": [],
            "negative_counts": [],
            "ok": False,
        },
        "targets": {},
        "elapsed_seconds": 0.0,
    }

    def finish(status: str, reason: str | None = None) -> dict[str, object]:
        record["status"] = status
        if reason is not None:
            record["abort_reason"] = reason
        record["elapsed_seconds"] = round(clock() - started, 3)
        _write_record(out_path, run_id, record)
        return record

    def abort_preflight(reason: str) -> dict[str, object]:
        """Record a preflight failure without touching result/claim/rows files."""
        record["status"] = "ABORTED_PREFLIGHT"
        record["abort_reason"] = reason
        record["stage"] = "preflight"
        record["elapsed_seconds"] = round(clock() - started, 3)
        payload = {
            "run_id": run_id,
            "contract": RUN_CONTRACT,
            "correspondence_contract": COMPLEX_CONTRACT,
            "selection_contract": SELECTION_CONTRACT,
            "frame_evidence_contract": FRAME_EVIDENCE_CONTRACT,
            "complex_freeze_contract": COMPLEX_FREEZE_CONTRACT,
            "counter_contract": COUNTER_CONTRACT,
            "manifest_sha256": expected_manifest_sha,
            "budget_seconds": budget_seconds,
            "status": "ABORTED_PREFLIGHT",
            "stage": "preflight",
            "reason": reason,
            "elapsed_seconds": record["elapsed_seconds"],
        }
        _write_preflight_failure(out_path, run_id, payload)
        return record

    def count(target: str, field: str, n: int = 1) -> None:
        record[field] += n
        bucket = record["targets"].setdefault(target, {})
        bucket[field] = bucket.get(field, 0) + n

    # P0-2: one shared validation for --preflight-only and real execution,
    # run BEFORE the single-use claim is created. Missing/extra targets and a
    # freeze file whose own SHA differs from the approved pin abort here.
    try:
        validated = validate_inputs(
            manifest_path,
            complex_freeze_path,
            user_site,
            expected_manifest_sha=expected_manifest_sha,
        )
        rows = validated["rows"]
        preflight_block = validated["block"]
        complex_by_target = validated["complex_by_target"]
        targets = sorted({row.target for row in rows})
        cache = _ComplexCache(str(preflight_block.get("complex_freeze_sha256", "")))
        for target in targets:
            cache.get(complex_by_target[target])
    except (PreflightError, LoaderIdentityError, OSError, FrozenInputError, ValueError) as exc:
        return abort_preflight(f"{type(exc).__name__}: {exc}")

    preflight_payload = {
        "run_id": run_id,
        "contract": RUN_CONTRACT,
        "status": "PREFLIGHT_OK",
        "correspondence_contract": COMPLEX_CONTRACT,
        "selection_contract": SELECTION_CONTRACT,
        "frame_evidence_contract": FRAME_EVIDENCE_CONTRACT,
        "complex_freeze_contract": COMPLEX_FREEZE_CONTRACT,
        "counter_contract": COUNTER_CONTRACT,
        "manifest_sha256": expected_manifest_sha,
        "budget_seconds": budget_seconds,
        "total_rows": len(rows),
        **preflight_block,
    }
    # Successful preflight record exists before the claim and is never
    # overwritten (open "x").
    _write_preflight_result(out_path, run_id, preflight_payload)
    claim_run(out_path, run_id)
    record["total_rows"] = len(rows)
    record["preflight_result"] = f"run-{run_id}.preflight.json"
    record.update(preflight_block)

    writer = _RowWriter(out_path / f"run-{run_id}.rows.tsv")
    eligibility_counts: dict[str, int] = {}

    def write_row(row: dict[str, str]) -> None:
        writer.write(row)
        label = row.get("eligibility", "")
        eligibility_counts[label] = eligibility_counts.get(label, 0) + 1
        record["eligibility"] = dict(sorted(eligibility_counts.items()))
        record["denominator"] = eligibility_denominator(eligibility_counts, len(rows))

    abort_status: str | None = None
    abort_reason: str | None = None
    halted_targets: set[str] = set()
    try:
        for index, row in enumerate(rows):
            remaining = budget_seconds - (clock() - started)
            if remaining <= 0:
                abort_status, abort_reason = "ABORTED_BUDGET", "budget exhausted"
                for rest in rows[index:]:
                    count(rest.target, "not_run")
                    write_row(
                        make_failure_row(
                            rest.target, rest.file_name, rest.role, "NOT_RUN", abort_reason
                        )
                    )
                break
            target = row.target
            if target in halted_targets:
                count(target, "not_run")
                write_row(
                    make_failure_row(
                        target,
                        row.file_name,
                        row.role,
                        "NOT_RUN",
                        "target halted after format mismatch",
                    )
                )
                continue
            timeout = min(remaining, PER_FILE_TIMEOUT_S)
            try:
                meta = loader(Path(data_dir) / row.file_name, expected_sha256=row.sha256,
                              user_site=user_site, timeout_seconds=timeout)
            except PayloadFormatMismatchError as exc:
                halted_targets.add(target)
                count(target, "format_mismatch")
                write_row(
                    make_failure_row(
                        target, row.file_name, row.role, "FORMAT_MISMATCH", str(exc)
                    )
                )
                _write_record(out_path, run_id, record)
                continue
            except FileNotFoundError as exc:
                count(target, "failed")
                abort_status, abort_reason = "ABORTED_INTEGRITY", f"missing input: {exc}"
                write_row(
                    make_failure_row(
                        target, row.file_name, row.role, "FAILED", abort_reason
                    )
                )
                for rest in rows[index + 1:]:
                    count(rest.target, "not_run")
                    write_row(
                        make_failure_row(
                            rest.target, rest.file_name, rest.role, "NOT_RUN", abort_reason
                        )
                    )
                break
            except INTEGRITY_ERRORS as exc:
                count(target, "failed")
                abort_status = "ABORTED_INTEGRITY"
                abort_reason = f"{type(exc).__name__}: {exc}"
                write_row(
                    make_failure_row(
                        target, row.file_name, row.role, "FAILED", abort_reason
                    )
                )
                for rest in rows[index + 1:]:
                    count(rest.target, "not_run")
                    write_row(
                        make_failure_row(
                            rest.target, rest.file_name, rest.role, "NOT_RUN", abort_reason
                        )
                    )
                break
            except IsolatedPickleError as exc:
                if "timed out" in str(exc) and timeout < PER_FILE_TIMEOUT_S - 1e-9:
                    abort_status, abort_reason = "ABORTED_BUDGET", "budget exhausted (remaining-time timeout)"
                    count(target, "not_run")
                    write_row(
                        make_failure_row(
                            target, row.file_name, row.role, "NOT_RUN", abort_reason
                        )
                    )
                    for rest in rows[index + 1:]:
                        count(rest.target, "not_run")
                        write_row(
                            make_failure_row(
                                rest.target, rest.file_name, rest.role, "NOT_RUN", abort_reason
                            )
                        )
                    break
                count(target, "failed")
                write_row(
                    make_failure_row(
                        target, row.file_name, row.role, "FAILED", str(exc)
                    )
                )
                _write_record(out_path, run_id, record)
                continue
            except Exception as exc:  # noqa: BLE001 - a bad row must not crash the batch
                count(target, "failed")
                write_row(
                    make_failure_row(
                        target,
                        row.file_name,
                        row.role,
                        "FAILED",
                        f"{type(exc).__name__}: {exc}",
                    )
                )
                _write_record(out_path, run_id, record)
                continue

            try:
                evaluated = evaluate_row(
                    meta,
                    cache.get(complex_by_target[target]),
                    target=target,
                    role=row.role,
                    file_name=row.file_name,
                )
            except Exception as exc:  # noqa: BLE001
                count(target, "failed")
                write_row(
                    make_failure_row(
                        target,
                        row.file_name,
                        row.role,
                        "FAILED",
                        f"correspondence error: {type(exc).__name__}: {exc}",
                    )
                )
                _write_record(out_path, run_id, record)
                continue

            field = {"PASS": "pass", "AMBIGUOUS": "ambiguous", "FAILED": "failed"}[evaluated["status"]]
            count(target, field)
            write_row({"target": target, "file": row.file_name, "role": row.role, **evaluated})
            _write_record(out_path, run_id, record)
    finally:
        writer.close()

    record["eligibility"] = dict(sorted(eligibility_counts.items()))
    record["denominator"] = eligibility_denominator(eligibility_counts, len(rows))
    if not record["denominator"]["ok"]:
        return finish("ABORTED_ACCOUNTING", "eligibility denominator identity failed")
    if abort_status is not None:
        return finish(abort_status, abort_reason)
    if record["failed"] or record["format_mismatch"] or record["ambiguous"]:
        return finish("COMPLETED_WITH_FAILURES")
    return finish("COMPLETED")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--complex-freeze", default=str(DEFAULT_COMPLEX_FREEZE))
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--user-site", required=True)
    parser.add_argument("--budget-seconds", type=float, default=DEFAULT_BUDGET_SECONDS)
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="validate manifest, complex freezes, loader identity and OS isolation only",
    )
    args = parser.parse_args(argv)
    if args.preflight_only:
        try:
            block = preflight(
                args.manifest,
                args.complex_freeze,
                args.user_site,
                expected_manifest_sha=FROZEN_MANIFEST_SHA256,
            )
        except (PreflightError, LoaderIdentityError, OSError) as exc:
            print(json.dumps({"status": "ABORTED_PREFLIGHT",
                              "reason": f"{type(exc).__name__}: {exc}"}))
            return 2
        print(json.dumps({"status": "PREFLIGHT_OK",
                          "contracts": {
                              "run": RUN_CONTRACT,
                              "correspondence": COMPLEX_CONTRACT,
                              "selection": SELECTION_CONTRACT,
                              "complex_freeze": COMPLEX_FREEZE_CONTRACT,
                              "frame_evidence": FRAME_EVIDENCE_CONTRACT,
                          }, **block}, sort_keys=True))
        return 0
    if not args.run_id:
        parser.error("--run-id is required unless --preflight-only is set")
    try:
        record = run_coordinate_batch(
            manifest_path=args.manifest,
            data_dir=args.data_dir,
            out_dir=args.out_dir,
            run_id=args.run_id,
            user_site=args.user_site,
            complex_freeze_path=args.complex_freeze,
            budget_seconds=args.budget_seconds,
        )
    except ClaimError as exc:
        print(f"claim error: {exc}", file=sys.stderr)
        return 3
    print(json.dumps({key: record[key] for key in
                      ("run_id", "status", "total_rows", "pass", "ambiguous", "failed",
                       "format_mismatch", "not_run", "elapsed_seconds")}))
    return 0 if record["status"] == "COMPLETED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
