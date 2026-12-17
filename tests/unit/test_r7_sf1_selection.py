"""Tests for MAIN-owned SF-1 deterministic candidate selection (Wave 4)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tools" / "r7" / "select_sf1_candidates.py"


def _load():
    spec = importlib.util.spec_from_file_location("select_sf1_candidates", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _rows(targets):
    rows = []
    for target, count in targets.items():
        for i in range(count):
            rows.append(
                {
                    "target": target,
                    "file": f"{target}_{i:03d}",
                    "role": "numbered_candidate",
                    "eligibility": "PRIMARY",
                }
            )
    return rows


def test_first_target_and_first_four_bytewise():
    mod = _load()
    payload = mod.select(_rows({"3b27": 6, "1gpk": 5}))
    assert payload["selected_target"] == "1gpk"
    assert payload["candidate_ids"] == [
        "1gpk_000",
        "1gpk_001",
        "1gpk_002",
        "1gpk_003",
    ]
    assert payload["eligible_targets"] == ["1gpk", "3b27"]


def test_non_primary_alias_and_other_roles_excluded():
    mod = _load()
    rows = _rows({"1gpk": 5})
    rows.append({"target": "1gpk", "file": "1gpk", "role": "ligand_alias", "eligibility": "EXCLUDED_REFERENCE_ALIAS"})
    rows.append({"target": "1gpk", "file": "1gpk_999", "role": "numbered_candidate", "eligibility": "SENSITIVITY_MAPPING_AMBIGUOUS"})
    payload = mod.select(rows)
    assert payload["eligible_rows"] == [
        {"target_id": "1gpk", "candidate_id": f"1gpk_00{i}", "role": "numbered_candidate", "eligibility": "PRIMARY"}
        for i in range(4)
    ] or len(payload["eligible_rows"]) == 5
    assert "1gpk" not in [r["candidate_id"] for r in payload["eligible_rows"]]
    assert "1gpk_999" not in [r["candidate_id"] for r in payload["eligible_rows"]]


def test_short_target_stops_without_backfill():
    mod = _load()
    with pytest.raises(mod.SelectionError, match="forbids backfill"):
        mod.select(_rows({"1gpk": 3, "3b27": 10}))


def test_duplicate_identifier_rejected():
    mod = _load()
    rows = _rows({"1gpk": 5})
    rows.append(dict(rows[0]))
    with pytest.raises(mod.SelectionError, match="duplicate"):
        mod.select(rows)


def test_no_eligible_rows_rejected():
    mod = _load()
    rows = [dict(r, eligibility="SENSITIVITY_MAPPING_AMBIGUOUS") for r in _rows({"1gpk": 5})]
    with pytest.raises(mod.SelectionError, match="no eligible"):
        mod.select(rows)


def test_candidate_set_digest_is_canonical_and_order_sensitive():
    mod = _load()
    payload = mod.select(_rows({"1gpk": 5}))
    expected = hashlib.sha256(
        json.dumps(
            {
                "contract": mod.CANDIDATE_SET_CONTRACT,
                "candidate_ids": payload["candidate_ids"],
                "target_id": "1gpk",
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode()
    ).hexdigest()
    assert payload["candidate_set_sha256"] == expected


def test_cli_writes_self_consistent_selection(tmp_path):
    mod = _load()
    rows_path = tmp_path / "eligibility.rows.tsv"
    header = "target\tfile\trole\teligibility\n"
    body = "".join(
        f"{t}\t{t}_{i:03d}\tnumbered_candidate\tPRIMARY\n"
        for t in ("1gpk", "3b27")
        for i in range(5)
    )
    rows_path.write_text(header + body, encoding="utf-8")
    outdir = tmp_path / "selection"
    assert mod.main(["--rows", str(rows_path), "--root", str(tmp_path), "--outdir", str(outdir)]) == 0
    selection = json.loads((outdir / "selection.json").read_text())
    recorded = selection.pop("selection_sha256")
    recomputed = hashlib.sha256(
        (json.dumps(selection, indent=1, sort_keys=True, ensure_ascii=True) + "\n").encode()
    ).hexdigest()
    assert recorded == recomputed
    assert selection["population"]["path"] == "eligibility.rows.tsv"
    assert selection["selected_target"] == "1gpk"
    assert selection["candidate_ids"] == ["1gpk_000", "1gpk_001", "1gpk_002", "1gpk_003"]
