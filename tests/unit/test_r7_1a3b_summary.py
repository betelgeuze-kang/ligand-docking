"""R7-1A-3B summary tests: aggregation only, no pickles or RDKit."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "r7"))

import summarize_coordinate_correspondence as summary_module  # noqa: E402


def _row(target: str, file: str, role: str, status: str, *, ligand_status: str = "MATCHED_UNIQUE",
         frame_status: str = "FRAME_CONSISTENT", pocket_status: str = "SUBSET_VERIFIED",
         frame_rmsd: str = "0.4000", pocket_fraction: str = "1.0000") -> dict[str, str]:
    return {
        "target": target,
        "file": file,
        "role": role,
        "status": status,
        "detail": "",
        "ligand_status": ligand_status,
        "ligand_key": "LIG:A:1 ",
        "frame_rmsd": frame_rmsd,
        "frame_status": frame_status,
        "candidates": "LIG:A:1 ",
        "pocket_status": pocket_status,
        "pocket_fraction": pocket_fraction,
        "unit_status": "PLAUSIBLE_ANGSTROM",
        "mapping_sha256": f"sha-{file}",
        "atoms": "20",
    }


def test_summarize_counts_every_row_once() -> None:
    rows = [
        _row("1gpk", "1gpk", "ligand_alias", "PASS"),
        _row("1gpk", "1gpk_159", "numbered_candidate", "PASS"),
        _row("1gpk", "1gpk_182", "numbered_candidate", "FAILED", frame_status="FRAME_INCONSISTENT"),
        _row("2xb8", "2xb8", "ligand_alias", "AMBIGUOUS", ligand_status="AMBIGUOUS"),
        _row("2xb8", "2xb8_7", "numbered_candidate", "NOT_RUN"),
    ]
    result = summary_module.summarize(rows, {"run_id": "t", "status": "COMPLETED"})
    assert result["total_rows"] == 5
    assert result["totals"] == {"PASS": 2, "AMBIGUOUS": 1, "FAILED": 1, "FORMAT_MISMATCH": 0, "NOT_RUN": 1}
    assert result["by_target"]["1gpk"]["rows"] == 3
    assert result["by_target"]["1gpk"]["FAILED"] == 1
    assert result["by_role"]["ligand_alias"]["rows"] == 2
    assert result["by_role"]["numbered_candidate"]["FAILED"] == 1
    assert sum(result["ligand_status"].values()) == 5
    assert result["frame_rmsd"]["median"] == 0.4
    assert result["mapping_sha256_unique"] == 5


def test_write_summary_round_trips(tmp_path: Path) -> None:
    rows_path = tmp_path / "rows.tsv"
    rows = [_row("3b27", "3b27", "ligand_alias", "PASS")]
    columns = list(rows[0])
    rows_path.write_text("\t".join(columns) + "\n" + "\t".join(rows[0][c] for c in columns) + "\n", encoding="utf-8")
    run_path = tmp_path / "run.json"
    run_path.write_text(json.dumps({"run_id": "t", "status": "COMPLETED"}), encoding="utf-8")
    out = tmp_path / "summary.json"
    result = summary_module.write_summary(rows_path, run_path, out)
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved == result
    assert result["totals"]["PASS"] == 1
    markdown = summary_module.markdown(result)
    assert "| 3b27 | 1 | 1 | 0 | 0 | 0 | 0 |" in markdown


def test_markdown_lists_every_target() -> None:
    rows = [
        _row("1gpk", "1gpk", "ligand_alias", "PASS"),
        _row("4ivc", "4ivc", "ligand_alias", "AMBIGUOUS", ligand_status="AMBIGUOUS"),
    ]
    result = summary_module.summarize(rows, {"run_id": "t", "status": "COMPLETED"})
    text = summary_module.markdown(result)
    assert "| 1gpk |" in text and "| 4ivc |" in text
    assert "rows: 2" in text
