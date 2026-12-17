"""R7-1A-1 static verification: frozen manifest vs stored CASF bytes (no unpickling)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from betelgeuze_engine_v2.docking.frozen_input_verifier import (  # noqa: E402
    FROZEN_MANIFEST_SHA256,
    load_frozen_manifest,
    report_json,
    verify_frozen_inputs,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)

    started = datetime.now(timezone.utc).isoformat()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    rows = load_frozen_manifest(args.manifest)
    report = verify_frozen_inputs(args.data_dir, args.manifest)

    (out / "report.json").write_text(report_json(report) + "\n")
    status = "PASS" if not report["mismatches"] else "FAIL"
    tsv = ["# target\tfile\tstatus"]
    for row in rows:
        bad = any(m["file"] == row.file_name for m in report["mismatches"])  # type: ignore[union-attr]
        tsv.append(f"{row.target}\t{row.file_name}\t{'FAIL' if bad else 'OK'}")
    (out / "rows.tsv").write_text("\n".join(tsv) + "\n")
    log = [
        f"started {started}",
        f"manifest_sha256 {FROZEN_MANIFEST_SHA256}",
        f"rows {report['rows']}",
        f"mismatches {len(report['mismatches'])}",
        f"status {status}",
    ]
    (out / "run.log").write_text("\n".join(log) + "\n")
    print("\n".join(log))
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
