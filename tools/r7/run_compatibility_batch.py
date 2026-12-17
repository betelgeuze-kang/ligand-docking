"""R7-1A-2 REV4: single-use batch runner for real input compatibility checks.

Every frozen pickle is loaded through :func:`load_frozen_candidate`, which enforces
OS isolation (bubblewrap), the frozen SHA256, the pinned RDKit/inspector identity and
the REAL allowlist.  This module owns the *execution control contract*:

- single-use claim per ``run_id`` — a second execution is refused (exit code 3);
- global abort before any load when the frozen manifest SHA, inspector identity,
  RDKit runtime or OS isolation do not match;
- global immediate abort when a consumed payload, the loader identity or the
  isolation itself turns out to be wrong mid-run;
- target-level stop on tuple-contract violations (``FORMAT_MISMATCH``);
- every loaded file's verified metadata is persisted per row (molecule objects and
  coordinates are never stored);
- row results are written and flushed one row at a time, so a crash or an abort
  keeps the partial evidence; the run record is replaced atomically;
- a total budget (default 600 s) is enforced with the *remaining* time as the
  per-file timeout, so the last file can never overrun the budget.

No molecule is prepared, minimized, docked or scored here.
"""

from __future__ import annotations

from pathlib import Path
import hashlib
import json
import os
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # allow running as a script
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking.frozen_input_verifier import (  # noqa: E402
    EXPECTED_COLUMNS,
    FROZEN_MANIFEST_SHA256,
)
from betelgeuze_engine_v2.docking.isolated_pickle_loader import (  # noqa: E402
    IsolatedPickleError,
    IsolationUnavailableError,
    PayloadDigestMismatchError,
    PayloadFormatMismatchError,
    load_frozen_candidate,
    os_isolation_available,
)
from betelgeuze_engine_v2.docking.loader_identity import (  # noqa: E402
    LoaderIdentityError,
    assert_runtime_matches,
    verify_default_identity,
)

DEFAULT_BUDGET_SECONDS = 600.0
PER_FILE_TIMEOUT_S = 30.0
RUN_ROW_COLUMNS = ("target", "file", "status", "detail", "metadata_json")
INTEGRITY_ERRORS = (PayloadDigestMismatchError, LoaderIdentityError, IsolationUnavailableError)


class ClaimError(RuntimeError):
    """The run id was already claimed; re-execution is refused."""


class PreflightError(RuntimeError):
    """A global precondition failed; no input may be read."""


def _manifest_sha(manifest_path: Path) -> str:
    return hashlib.sha256(manifest_path.read_bytes()).hexdigest()


def load_rows(manifest_path: str | Path) -> list[dict[str, str]]:
    path = Path(manifest_path)
    rows: list[dict[str, str]] = []
    for line in path.read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        values = line.split("\t")
        if len(values) != len(EXPECTED_COLUMNS):
            raise PreflightError(f"manifest row has {len(values)} columns: {line[:40]}")
        rows.append(dict(zip(EXPECTED_COLUMNS, values)))
    if not rows:
        raise PreflightError("manifest has no rows")
    return rows


def claim_run(out_dir: str | Path, run_id: str) -> Path:
    """Atomically create the single-use claim; raise ClaimError if it exists."""

    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    claim = directory / f"run-{run_id}.claim"
    try:
        fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as exc:
        raise ClaimError(f"run id {run_id!r} was already claimed") from exc
    with os.fdopen(fd, "w") as handle:
        handle.write(json.dumps({"run_id": run_id, "pid": os.getpid(), "claimed_at": time.time()}))
    return claim


def preflight(
    manifest_path: str | Path,
    user_site: str,
    *,
    identity_check: object = None,
    runtime_check: object = None,
    isolation_check: object = None,
    expected_manifest_sha: str = FROZEN_MANIFEST_SHA256,
) -> dict[str, object]:
    """Verify every global precondition; raise PreflightError before any load."""

    sha = _manifest_sha(Path(manifest_path))
    if sha != expected_manifest_sha:
        raise PreflightError("frozen manifest SHA does not match the pinned value")
    check_identity = identity_check or verify_default_identity
    check_runtime = runtime_check or assert_runtime_matches
    check_isolation = isolation_check or os_isolation_available
    try:
        identity = check_identity()  # type: ignore[operator]
        runtime = check_runtime(user_site)  # type: ignore[operator]
        isolated = check_isolation()  # type: ignore[operator]
    except (LoaderIdentityError, OSError) as exc:
        raise PreflightError(str(exc)) from exc
    if not isolated:
        raise PreflightError("OS isolation (bubblewrap) is unavailable")
    return {
        "manifest_sha256": sha,
        "inspector_sha256": identity.inspector_sha256,  # type: ignore[union-attr]
        "rdkit_init_sha256": runtime["rdkit_init_sha256"],  # type: ignore[index]
        "rdkit_rdchem_so_sha256": runtime["rdkit_rdchem_so_sha256"],  # type: ignore[index]
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
    }


def validate_metadata(meta: object) -> list[str]:
    """Explicit compatibility conditions for one loaded 2-Mol tuple."""

    if not isinstance(meta, dict):
        return ["metadata is not an object"]
    defects: list[str] = []
    if meta.get("shape") != "mol_pair":
        defects.append(f"shape is {meta.get('shape')!r}, expected 'mol_pair'")
    elements = meta.get("elements")
    if not isinstance(elements, list) or len(elements) != 2:
        defects.append("expected exactly two inspected Mol objects")
    else:
        for index, element in enumerate(elements):
            prefix = f"element[{index}]"
            if not isinstance(element, dict):
                defects.append(f"{prefix} is not an object")
                continue
            if int(element.get("atoms") or 0) <= 0:
                defects.append(f"{prefix} has no atoms")
            if int(element.get("conformers") or 0) < 1:
                defects.append(f"{prefix} has no conformer")
            if element.get("all_conformers_3d") is not True:
                defects.append(f"{prefix} is not fully 3D")
            if element.get("coords_finite") is not True:
                defects.append(f"{prefix} has non-finite coordinates")
            if element.get("coords_shape_ok") is not True:
                defects.append(f"{prefix} has malformed coordinate arrays")
            if not isinstance(element.get("has_hydrogens"), bool):
                defects.append(f"{prefix} is missing the hydrogen flag")
    if meta.get("roles") != ["UNVERIFIED", "UNVERIFIED"]:
        defects.append("roles must stay [UNVERIFIED, UNVERIFIED]")
    return defects


class _RowWriter:
    """Row-per-line writer that flushes and fsyncs every row."""

    def __init__(self, path: Path) -> None:
        self._handle = path.open("w")
        self._handle.write("\t".join(RUN_ROW_COLUMNS) + "\n")
        self._flush()

    def write(self, row: dict[str, str], *, metadata: object = None) -> None:
        values = {
            "target": row["target"],
            "file": row["file"],
            "status": row["status"],
            "detail": str(row.get("detail", "")).replace("\t", " ").replace("\n", " "),
            "metadata_json": _compact_metadata(metadata),
        }
        self._handle.write("\t".join(values[column] for column in RUN_ROW_COLUMNS) + "\n")
        self._flush()

    def _flush(self) -> None:
        self._handle.flush()
        os.fsync(self._handle.fileno())

    def close(self) -> None:
        self._handle.close()


def _compact_metadata(metadata: object) -> str:
    if metadata is None:
        return ""
    text = json.dumps(metadata, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return text.replace("\t", " ").replace("\n", " ")


def _write_record(out_dir: str | Path, run_id: str, record: dict[str, object]) -> None:
    path = Path(out_dir) / f"run-{run_id}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, indent=2, sort_keys=True, default=str) + "\n")
    os.replace(tmp, path)


def _count_target(record: dict[str, object], target: str, field: str) -> None:
    targets = record["targets"]
    assert isinstance(targets, dict)
    entry = targets.setdefault(target, {"started": 0, "completed": 0, "failed": 0,
                                        "format_mismatch": 0, "not_run": 0})
    entry[field] += 1


def _not_run(record: dict[str, object], target: str) -> None:
    record["not_run"] = int(record["not_run"]) + 1  # type: ignore[arg-type]
    entry = record["targets"].setdefault(  # type: ignore[union-attr]
        target, {"started": 0, "completed": 0, "failed": 0, "format_mismatch": 0, "not_run": 0})
    entry["not_run"] += 1


def run_batch(
    *,
    manifest_path: str | Path,
    data_dir: str | Path,
    out_dir: str | Path,
    run_id: str,
    user_site: str,
    budget_seconds: float = DEFAULT_BUDGET_SECONDS,
    loader=load_frozen_candidate,
    clock=time.monotonic,
    identity_check: object = None,
    runtime_check: object = None,
    isolation_check: object = None,
    expected_manifest_sha: str = FROZEN_MANIFEST_SHA256,
) -> dict[str, object]:
    """Run one single-use compatibility pass and return the run record."""

    claim_run(out_dir, run_id)
    started = clock()
    record: dict[str, object] = {
        "run_id": run_id,
        "status": "RUNNING",
        "budget_seconds": budget_seconds,
        "total_rows": 0,
        "started": 0,
        "completed": 0,
        "failed": 0,
        "format_mismatch": 0,
        "not_run": 0,
        "targets": {},
        "elapsed_seconds": 0.0,
    }
    data_path = Path(data_dir)

    def finish(status: str, reason: str | None = None) -> dict[str, object]:
        record["status"] = status
        if reason is not None:
            record["abort_reason"] = reason
        record["elapsed_seconds"] = round(clock() - started, 3)
        _write_record(out_dir, run_id, record)
        return record

    try:
        rows = load_rows(manifest_path)
    except PreflightError as exc:
        record.update(status="ABORTED_PREFLIGHT", abort_reason=str(exc))
        return finish("ABORTED_PREFLIGHT", str(exc))
    record["total_rows"] = len(rows)

    try:
        identity_block = preflight(
            manifest_path,
            user_site,
            identity_check=identity_check,
            runtime_check=runtime_check,
            isolation_check=isolation_check,
            expected_manifest_sha=expected_manifest_sha,
        )
    except PreflightError as exc:
        writer = _RowWriter(Path(out_dir) / f"run-{run_id}.rows.tsv")
        for row in rows:
            _not_run(record, row["target"])
            writer.write({"target": row["target"], "file": row["file"],
                          "status": "NOT_RUN", "detail": "preflight aborted"})
        writer.close()
        record["abort_reason"] = str(exc)
        return finish("ABORTED_PREFLIGHT")
    record["identity"] = identity_block

    writer = _RowWriter(Path(out_dir) / f"run-{run_id}.rows.tsv")
    halted_targets: set[str] = set()
    index = 0
    status_reason: str | None = None
    try:
        for index, row in enumerate(rows):
            remaining = budget_seconds - (clock() - started)
            if remaining <= 0:
                status_reason = "budget exhausted"
                for rest in rows[index:]:
                    _not_run(record, rest["target"])
                    writer.write({"target": rest["target"], "file": rest["file"],
                                  "status": "NOT_RUN", "detail": "budget exhausted"})
                break
            target = row["target"]
            if target in halted_targets:
                _not_run(record, target)
                writer.write({"target": target, "file": row["file"], "status": "NOT_RUN",
                              "detail": "target halted after format mismatch"})
                continue
            record["started"] += 1
            _count_target(record, target, "started")
            timeout = min(remaining, PER_FILE_TIMEOUT_S)
            try:
                metadata = loader(
                    data_path / row["file"],
                    expected_sha256=row["sha256"],
                    user_site=user_site,
                    timeout_seconds=timeout,
                )
            except PayloadFormatMismatchError as exc:
                halted_targets.add(target)
                record["format_mismatch"] += 1
                _count_target(record, target, "format_mismatch")
                writer.write({"target": target, "file": row["file"],
                              "status": "FORMAT_MISMATCH", "detail": str(exc)})
                _write_record(out_dir, run_id, record)
                continue
            except FileNotFoundError as exc:
                record["failed"] += 1
                _count_target(record, target, "failed")
                writer.write({"target": target, "file": row["file"], "status": "FAILED",
                              "detail": f"missing input: {exc}"})
                status_reason = f"global abort: missing input: {exc}"
                for rest in rows[index + 1:]:
                    _not_run(record, rest["target"])
                    writer.write({"target": rest["target"], "file": rest["file"],
                                  "status": "NOT_RUN", "detail": status_reason})
                break
            except INTEGRITY_ERRORS as exc:
                record["failed"] += 1
                _count_target(record, target, "failed")
                writer.write({"target": target, "file": row["file"], "status": "FAILED",
                              "detail": f"{type(exc).__name__}: {exc}"})
                status_reason = f"global abort: {type(exc).__name__}: {exc}"
                for rest in rows[index + 1:]:
                    _not_run(record, rest["target"])
                    writer.write({"target": rest["target"], "file": rest["file"],
                                  "status": "NOT_RUN", "detail": status_reason})
                break
            except IsolatedPickleError as exc:
                timed_out = "timed out" in str(exc)
                if timed_out and timeout < PER_FILE_TIMEOUT_S - 1e-9:
                    status_reason = "budget exhausted (remaining-time timeout)"
                    _not_run(record, target)
                    writer.write({"target": target, "file": row["file"],
                                  "status": "NOT_RUN", "detail": status_reason})
                    for rest in rows[index + 1:]:
                        _not_run(record, rest["target"])
                        writer.write({"target": rest["target"], "file": rest["file"],
                                      "status": "NOT_RUN", "detail": status_reason})
                    break
                record["failed"] += 1
                _count_target(record, target, "failed")
                writer.write({"target": target, "file": row["file"], "status": "FAILED",
                              "detail": str(exc)})
                _write_record(out_dir, run_id, record)
                continue
            except Exception as exc:  # noqa: BLE001 - one row must never crash the batch
                record["failed"] += 1
                _count_target(record, target, "failed")
                writer.write({"target": target, "file": row["file"], "status": "FAILED",
                              "detail": f"{type(exc).__name__}: {exc}"})
                _write_record(out_dir, run_id, record)
                continue
            defects = validate_metadata(metadata)
            if defects:
                record["failed"] += 1
                _count_target(record, target, "failed")
                writer.write({"target": target, "file": row["file"], "status": "FAILED",
                              "detail": "metadata: " + "; ".join(defects)},
                             metadata=metadata)
            else:
                record["completed"] += 1
                _count_target(record, target, "completed")
                writer.write({"target": target, "file": row["file"], "status": "PASS",
                              "detail": ""}, metadata=metadata)
            _write_record(out_dir, run_id, record)
    finally:
        writer.close()

    if status_reason:
        if status_reason.startswith("global abort"):
            return finish("ABORTED_INTEGRITY", status_reason)
        return finish("ABORTED_BUDGET", status_reason)
    if record["failed"] or record["format_mismatch"]:
        return finish("COMPLETED_WITH_FAILURES")
    return finish("COMPLETED")


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--user-site", required=True)
    parser.add_argument("--budget-seconds", type=float, default=DEFAULT_BUDGET_SECONDS)
    args = parser.parse_args(argv)
    try:
        record = run_batch(
            manifest_path=args.manifest,
            data_dir=args.data_dir,
            out_dir=args.out_dir,
            run_id=args.run_id,
            user_site=args.user_site,
            budget_seconds=args.budget_seconds,
        )
    except ClaimError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 3
    summary_keys = ("status", "total_rows", "started", "completed", "failed",
                    "format_mismatch", "not_run", "elapsed_seconds")
    print(json.dumps({key: record.get(key) for key in summary_keys}, indent=2))
    return 0 if record["status"] == "COMPLETED" else 2


if __name__ == "__main__":
    sys.exit(main())
