"""Static opcode structure scan of frozen pose pickles (no deserialization)."""

from __future__ import annotations

import json
from pathlib import Path
import pickletools
import sys

import hashlib


def scan(path: Path) -> dict[str, object]:
    data = path.read_bytes()
    ops = []
    last_end = 0
    for opcode, _, pos in pickletools.genops(data):
        ops.append(opcode.name)
        last_end = pos + 1
    return {
        "file": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "opcodes": len(ops),
        "reduce_count": ops.count("REDUCE"),
        "tuple2_at_end": len(ops) >= 3 and ops[-3:-1].count("TUPLE2") == 1 and ops[-1] == "STOP",
        "trailing_bytes": len(data) - last_end,
        "last_ops": ops[-6:],
    }


def main() -> int:
    manifest = Path(sys.argv[1])
    data_dir = Path(sys.argv[2])
    out = Path(sys.argv[3])
    rows = [line.split("\t") for line in manifest.read_text().splitlines() if line and not line.startswith("#")]
    scans = []
    for row in rows:
        scans.append(scan(data_dir / row[1]))
    summary = {
        "files": len(scans),
        "reduce2_all": all(s["reduce_count"] == 2 for s in scans),
        "trailing_zero_all": all(s["trailing_bytes"] == 0 for s in scans),
        "tuple2_at_end_all": all(s["tuple2_at_end"] for s in scans),
        "last_ops": scans[0]["last_ops"],
        "files_scan": scans,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({k: summary[k] for k in ("files", "reduce2_all", "trailing_zero_all", "tuple2_at_end_all", "last_ops")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
